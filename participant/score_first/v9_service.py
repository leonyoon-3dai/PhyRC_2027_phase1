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
from participant.score_first.v9_host import Decisions, _decision, RGBD_FIELDS, _usage, _observation
from participant.score_first import (astra63, direct, hands, history, operator_host, operator_identity,
                                     policy, transfer, v9_port)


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


def _actor_horizon(operator, steps):
    if direct.horizon(steps) != direct.HORIZON and not operator:
        raise ValueError("v9-astra requires a 90 second episode")
    return steps


def operator_manifest(horizon=direct.HORIZON, plan="pocket"):
    operator_identity.check_plan(plan, horizon)
    manifest = dict(signal="direct R0 R1", window=operator_host.WINDOW,
                    files=operator_identity.source_hashes(plan))
    if plan != "pocket":
        manifest["plan"] = plan
    if direct.horizon(horizon) != direct.HORIZON:
        manifest["steps"] = horizon
    return manifest


def identify_operator(candidate, horizon):
    """Select a reviewed briefing by the exact packaged bytes, independent of the seed."""
    plans = operator_identity.PLANS if horizon == 3000 else operator_identity.WRIST_PLANS
    for plan in plans:
        manifest = operator_manifest(horizon, plan)
        _, expected = operator_identity.bundle(manifest["files"], horizon, plan)
        if candidate.get("files") == expected:
            return manifest
    raise ValueError("Operator bundle does not match current host sources")


def check_operator_launch(run, entry, manifest=None):
    launch = json.loads((run/"launch.json").read_bytes())
    horizon = direct.horizon(launch.get("steps", direct.HORIZON))
    if not isinstance(launch.get("operator"), dict):
        raise ValueError("Missing operator manifest")
    current = operator_manifest(horizon, launch["operator"].get("plan", "pocket"))
    if manifest is not None and current != manifest:
        raise ValueError("Direct operator changed during dispatch")
    if (launch.get("operator") != current
            or type(launch["operator"].get("steps", direct.HORIZON)) is not int):
        raise ValueError("Direct operator differs from launch")
    plan = current.get("plan", "pocket")
    operator_identity.check_bundle(current["files"], launch, horizon, plan)
    if plan in operator_identity.CUFF_PLANS:
        runner = current["files"]["participant/table_pickup_pilot/eval_isaac.py"]
        if (launch.get("guide_model") != astra63.MODEL or launch.get("guide_effort") != astra63.EFFORT
                or launch.get("runner_sha256") != runner or digest(entry/"pilot.py") != runner):
            raise ValueError("Operator model or simulator runner differs from launch")
    bundle = entry/"bundle"
    copied = {str(p.relative_to(bundle)): digest(p) for p in bundle.rglob("*")
              if p.is_file() and "__pycache__" not in p.parts}
    if copied != launch["files"]:
        raise ValueError("Direct operator bundle changed after launch")
    return horizon, current


def validate_dispatch(item, n, expected, previous, horizon=direct.HORIZON):
    k = item["step"]
    window, index = divmod(n, operator_host.WINDOW)
    actions = direct.decode(item["decision"], k, horizon)
    requested = sum(s["steps"] for s in item["decision"]["segments"])
    if (k != expected or (item["window"], item["index"]) != (window, index)
            or item["ticks"] != len(actions) or item["horizon_cut"] != requested-len(actions)
            or item["commanded_sha256"] != hashlib.sha256(actions.tobytes()).hexdigest()
            or item["binary_sha256"] not in astra63.CLI
            or any(len(item[key]) != 64 or any(c not in "0123456789abcdef" for c in item[key])
                   for key in ("prompt_sha256", "events_sha256"))):
        raise ValueError("Unverified direct dispatch")
    return actions, _usage(item["usage"], previous if index else {})


class Samples:
    """Consume each intervening frame exactly once. The simulator never waits for a sample reply."""
    def __init__(self, plan="pocket"):
        from participant.score_first.operator_progress import OperatorProgress
        if plan not in operator_identity.PLANS:
            raise ValueError("Unknown operator plan")
        self.support = OperatorProgress()
        if plan in operator_identity.CUFF_PLANS:
            from participant.score_first.cuff_search import ResponseDressing, guard_entry

            def check_elbow(choice, evidence):
                # Pickup requires open jaws. Enforce the closed-grip gate on
                # the first elbow dispatch, including after a loss and retest.
                if choice["stage"] == "elbow":
                    guard_entry(choice, evidence)

            self.support.entry_guard = check_elbow
            self.support.dressing_factory = lambda: ResponseDressing(self.support.reference, strategy=plan)

    def receive(self, port, obs, step):
        start = self.support.step+1
        if not start <= step < start+80:
            raise ValueError("Unexpected observation interval")
        sha = hashlib.sha256()
        for k in range(start, step):
            path = port/f"sample-{k:04d}.npz"
            value = _observation(read_public(path))
            self.support.observe(value, k)
            sha.update(bytes.fromhex(obs_hash(value)))
            path.unlink()
        self.support.observe(_observation(obs), step)
        return self.support.report(), sha.hexdigest()


def serve(port, private, stop, records, operator=False, horizon=direct.HORIZON, plan="pocket"):
    try:
        _actor_horizon(operator, horizon)
        session = operator_host.OperatorDecisions(private, horizon) if operator else Decisions(private)
        samples = Samples(plan) if operator else None
        if operator:
            session.set_plan(plan)
        expected, usage = 0, {}
        with session as actor:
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
                if operator:
                    print(f"Request at {step}/{horizon}", flush=True)
                    state, sha = samples.receive(port, obs, step)
                    actor.retention = state
                record = actor.decide(obs, step)
                if stop.is_set():
                    return
                check_decision_identity(record)
                if operator:
                    actions, usage = validate_dispatch(record, len(records), expected, usage, horizon)
                    expected += len(actions)
                    choice = record["decision"]
                    samples.support.command(choice, state)
                    record.update(support_20hz=state, sample_sha256=sha)
                else:
                    choice = _decision(record["decision"])
                record.update(initial_sha256=initial_sha, observation_sha256=obs_hash(obs), actor_seconds=monotonic()-before)
                if record["step"] != step:
                    raise ValueError("Wrong response boundary")
                if operator:
                    atomic(private / f"record-{step:04d}.json", record)
                    print(f"Direct [{step},{expected}) {choice['stage']} in {record['actor_seconds']:.1f}s"
                          f" | {choice['observation']} | {choice['intent']} | {choice['check']}", flush=True)
                records.append(record)
                frame.unlink()
                atomic(port/f"{step:04d}.json", dict(step=step, decision=choice))
    except Exception:
        (port/"failed").touch()
        raise


class Replay:
    """Reproduce dispatch inside the original controller from recorded choices."""

    reshape = staticmethod(v9_port.reshape)

    def __init__(self, records, operator=False, horizon=direct.HORIZON, plan="pocket"):
        operator_identity.check_plan(plan, horizon)
        self.operator = operator
        self.horizon = _actor_horizon(operator, horizon)
        self.records = records
        self.index = 0
        self.samples = hashlib.sha256()
        self.live = operator and any("sample_sha256" in item for item in records)
        self.support = None
        # The new plans verify public evidence from tick zero even when
        # support is never attained or the final command begins at the gate.
        if operator and (plan in operator_identity.CUFF_PLANS
                         or any("dressing" in item["decision"] for item in records)):
            if not self.live:
                raise ValueError("Missing intervening observations for dressing")
            self.support = Samples(plan).support

    def sample(self, obs, step):
        self.samples.update(bytes.fromhex(obs_hash(obs)))
        if self.support is not None:
            self.support.observe(obs, step)

    def reference(self, obs):
        if any(rec.get("initial_sha256") != obs_hash(obs) for rec in self.records):
            raise ValueError("Mismatched public reference frame")

    def request(self, obs, step):
        if self.index >= len(self.records):
            raise ValueError("Missing recorded decision")
        rec = self.records[self.index]
        if rec["step"] != step or rec["observation_sha256"] != obs_hash(obs):
            raise ValueError("Recorded decision at wrong policy boundary")
        if self.live:
            if rec.get("sample_sha256") != self.samples.hexdigest():
                raise ValueError("Intervening observations differ from public recording")
            self.samples = hashlib.sha256()
        if self.support is not None:
            self.support.observe(obs, step)
            evidence = self.support.report()
            if evidence != rec.get("support_20hz"):
                raise ValueError("Dressing evidence differs from public recording")
            self.support.command(direct.validate_live(rec["decision"]), evidence)
        self.index += 1
        return (direct.validate if self.operator else _decision)(rec["decision"])

    def controller(self):
        if self.operator:
            return direct.Direct(self, self.horizon, samples=self.live)
        actor = transfer.Transfer(policy, hands.estimate_hands, entry="v9-astra")
        actor.port = self
        return actor

    def verify(self, result):
        history.reconstruct(result, self.horizon, self.controller)
        if self.index != len(self.records):
            raise ValueError("Controller did not request all recorded decisions")


def verify(records, run, operator=False, horizon=direct.HORIZON, plan="pocket"):
    """Bind each choice to its actual public observation and resulting action segment."""
    _actor_horizon(operator, horizon)
    if not records:
        raise ValueError("No GPT command was requested")
    result = run/"result"
    with np.load(result/"actions.npz", allow_pickle=False) as trace, h5py.File(result/"rgbd.hdf5", "r") as f:
        actions = trace["actions"]
        if (actions.shape != (horizon, 2, 9) or actions.dtype != np.float32
                or not np.array_equal(f["actions"][:], actions)):
            raise ValueError("Unexpected V9 actions")
        expected, usage = 0, {}
        for n, item in enumerate(records):
            check_decision_identity(item)
            k = item["step"]
            end = records[n+1]["step"] if n+1 < len(records) else len(actions)
            if (item["binary_sha256"] not in astra63.CLI or type(k) is not int
                    or not 0 <= k < end <= len(actions)
                    or obs_hash({name: f[name][k] for name in RGBD_FIELDS}) != item["observation_sha256"]):
                raise ValueError("GPT decision and recorded trace disagree")
            if operator:
                commanded, usage = validate_dispatch(item, n, expected, usage, horizon)
                expected += len(commanded)
                if expected != end or actions[k:end].tobytes() != commanded.tobytes():
                    raise ValueError("Direct operator does not cover the recorded actions")
            else:
                # The original guided controller can interrupt at a fingertip or a lost grip.
                _decision(item["decision"])
                usage = _usage(item["usage"], usage)
            item["next_boundary"] = end
            item["interval_actions_sha256"] = hashlib.sha256(actions[k:end].tobytes()).hexdigest()
    Replay(records, operator, horizon, plan).verify(result)


@contextmanager
def actor_service(run, entry, output, operator=False):
    horizon, manifest = direct.HORIZON, None
    if operator:
        horizon, manifest = check_operator_launch(run, entry)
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
            plan = manifest.get("plan", "pocket") if operator else "pocket"
            future = executor.submit(serve, port, private, stop, records, operator, horizon, plan)
            try:
                yield
            finally:
                stop.set()
                future.result()
        if operator:
            check_operator_launch(run, entry, manifest)
        if records or operator:
            verify(records, run, operator, horizon, plan)
            complete = True
    finally:
        atomic(run/"guide-decisions.json", dict(source="V9 development", verified=complete,
               outcome="verified" if complete else ("unverified" if records else "no_dispatch"),
               host_sha256=digest(Path(__file__).with_name("operator_host.py" if operator else "v9_host.py")),
               operator=manifest,
               service_sha256=digest(Path(__file__)), choices=records))
