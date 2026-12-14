"""Run a V9 development actor separately from the local CP3 simulator."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
from threading import Event
from time import monotonic
from tempfile import mkdtemp
from uuid import uuid4

import h5py
import numpy as np

from participant.initial_experiment.training_capture import check_decision_identity
from participant.score_first.check_zip import digest
from participant.score_first.v9_host import Decisions, _decision, RGBD_FIELDS, _usage
from participant.score_first import astra63, hands, history, policy, transfer, v9_port


def obs_hash(obs):
    sha = hashlib.sha256()
    for key in sorted(RGBD_FIELDS):
        sha.update(np.asarray(obs[key]).tobytes())
    return sha.hexdigest()


def atomic(path, data):
    tmp = path.with_suffix(".tmp")
    if path.exists():
        raise FileExistsError(path)
    with tmp.open("x") as f:
        json.dump(data, f, allow_nan=False)
    tmp.chmod(0o640)
    tmp.replace(path)


def read_public(path):
    with np.load(path, allow_pickle=False) as data:
        if len(data.files) != len(RGBD_FIELDS) or set(data.files) != set(RGBD_FIELDS):
            raise ValueError("Wrong observation fields")
        return {key: data[key] for key in data.files}


def serve(port, private, stop, records):
    try:
        with Decisions(private) as actor:
            while not stop.wait(.1):
                frame = next(port.glob("[0-9][0-9][0-9][0-9].npz"), None)
                if frame is None:
                    continue
                step = int(frame.stem)
                if not records:
                    actor.initial = read_public(port/"initial.npz")
                    initial_sha = obs_hash(actor.initial)
                obs = read_public(frame)
                before = monotonic()
                record = actor.decide(obs, step)
                if stop.is_set():
                    return
                check_decision_identity(record)
                choice = _decision(record["decision"])
                record.update(initial_sha256=initial_sha, observation_sha256=obs_hash(obs), actor_seconds=monotonic()-before)
                if record["step"] != step:
                    raise ValueError("Wrong response boundary")
                records.append(record)
                frame.unlink()
                atomic(port/f"{step:04d}.json", dict(step=step, decision=choice))
    except Exception:
        (port/"failed").touch()
        raise


class Replay:
    """Reproduce dispatch inside the original controller from recorded choices."""

    reshape = staticmethod(v9_port.reshape)

    def __init__(self, records):
        self.records = records
        self.index = 0

    def reference(self, obs):
        if any(rec.get("initial_sha256") != obs_hash(obs) for rec in self.records):
            raise ValueError("Mismatched public reference frame")

    def request(self, obs, step):
        if self.index >= len(self.records):
            raise ValueError("Missing recorded decision")
        rec = self.records[self.index]
        if rec["step"] != step or rec["observation_sha256"] != obs_hash(obs):
            raise ValueError("Recorded decision at wrong policy boundary")
        self.index += 1
        return _decision(rec["decision"])

    def controller(self):
        actor = transfer.Transfer(policy, hands.estimate_hands, entry="v9-astra")
        actor.port = self
        return actor

    def verify(self, result):
        history.reconstruct(result, 1800, self.controller)
        if self.index != len(self.records):
            raise ValueError("Controller did not request all recorded decisions")


def verify(records, run):
    """Bind each choice to its actual public observation and resulting action segment."""
    if not records:
        raise ValueError("No GPT command was requested")
    result = run/"result"
    with np.load(result/"actions.npz", allow_pickle=False) as trace, h5py.File(result/"rgbd.hdf5", "r") as f:
        actions = trace["actions"]
        if actions.shape != (1800, 2, 9) or not np.array_equal(f["actions"][:], actions):
            raise ValueError("Unexpected V9 actions")
        usage = {}
        for n, item in enumerate(records):
            check_decision_identity(item)
            _decision(item["decision"])
            usage = _usage(item["usage"], usage)
            k = item["step"]
            end = records[n+1]["step"] if n+1 < len(records) else len(actions)
            if (item["binary_sha256"] not in astra63.CLI or type(k) is not int
                    or not 0 <= k < end <= len(actions)
                    or obs_hash({name: f[name][k] for name in RGBD_FIELDS}) != item["observation_sha256"]):
                raise ValueError("GPT decision and recorded trace disagree")
            # The local controller can interrupt for a fingertip or a lost grip.
            # This hashes the whole interval and does not attribute each tick to GPT.
            item["next_boundary"] = end
            item["interval_actions_sha256"] = hashlib.sha256(actions[k:end].tobytes()).hexdigest()
    Replay(records).verify(result)


@contextmanager
def actor_service(run, entry, output):
    # Keep CLI credentials and session state outside every CP3 bind mount.
    private = Path(mkdtemp(prefix="phyrc-v9-actor-", dir="/var/tmp"))/"session"
    token = uuid4().hex
    port = output/("v9port-"+token)
    port.mkdir(mode=0o770)
    port.chmod(0o770)
    config = entry/"port.txt"
    with config.open("x") as f:
        f.write(token)
    config.chmod(0o640)
    stop = Event()
    records = []
    complete = False
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(serve, port, private, stop, records)
            try:
                yield
            finally:
                stop.set()
                future.result()
        if records:
            verify(records, run)
            complete = True
    finally:
        atomic(run/"guide-decisions.json", dict(source="V9 development", verified=complete,
               outcome="verified" if complete else ("unverified" if records else "no_dispatch"),
               host_sha256=digest(Path(__file__).with_name("v9_host.py")),
               service_sha256=digest(Path(__file__)), choices=records))
