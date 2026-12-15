"""Local train-only wrist demonstration from reset. Never publishes or fits a model.

python -m participant.score_first.train_wrist --official CP3 --peer-official CP3_OTHER \
  --seed 61001 --plan pocket --diagnosis PATH

The regular CP3 DatasetWriter captures public observations. After the run, pack
only those fields for V9 verification and offline features. A verified run still
requires a separate review of the proposed training windows.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory, mkdtemp
from threading import Event
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import h5py
import numpy as np

from participant.collection import codex_actor
from participant.collection.boundary import CONTRACT
from participant.collection.validate_capture import validate_capture
from participant.initial_experiment import training_capture as training
from participant.score_first import (astra63, check_zip, direct, operator_identity, performance,
                                     pilot, sampler, v9_service)
from participant.score_first.check_zip import digest, read
from participant.score_first.v9_service import atomic
from participant.table_pickup_pilot import eval_isaac

STEPS = 3000
SOURCE = "V9 wrist training"
CAMERAS = CONTRACT["competition_access"]["allowed_cameras"]
RUNNER = Path(eval_isaac.__file__)
HERE = Path(__file__).parent


def family(seed):
    if type(seed) is not int or seed < 0 or seed in training.RESERVED_SEEDS:
        raise ValueError("A fresh, non-reserved training seed is required")
    return f"astra-training-seed-{seed}"


def operator_digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def available(seed, roots):
    """Call under the same ordered two-tree reservation locks as pilot.main."""
    group = family(seed)
    for root in roots:
        output = root / "output"
        if any((output / "initial-collection").glob(f"wrist_s{seed}_*")):
            raise FileExistsError(f"Training seed {seed} already reserved")
        for pattern in ("*/*/launch.json", "*/*/capture/capture.json"):
            for path in output.glob(pattern):
                previous = read(path)
                if (any(previous.get(k) in (seed, str(seed)) for k in ("seed", "root_seed"))
                        or previous.get("source_group") == group):
                    raise FileExistsError(f"Previously used training layout {seed} at {path.parent}")


def command(name, seed):
    inside = Path("/project/participant") / name
    return ["./run.sh", "python", str(inside/"pilot.py"), "--bundle", str(inside/"bundle"),
            "--output", f"/output/initial-collection/{name}/result",
            "--seed", str(seed), "--steps", str(STEPS), "--stage", "5",
            "--training-origin", str(inside/"training-origin.json")]


def reserve(root, peer, seed, diagnosis, plan, image_id):
    """Allocate one immutable training lineage, including on interrupted attempts."""
    if plan not in operator_identity.WRIST_PLANS:
        raise ValueError("Unreviewed operator plan")
    # Stage 5 identifies the wrist task. The operator gets its pinned V9 briefing
    # from observation zero. Neither the A/B stage prompt nor a prefix is used.
    examples = HERE / ("operator_slack.md" if plan == "slack" else "operator_context.md")
    origin = training.collection_plan(SimpleNamespace(
        model="astra", condition="B", seed=seed, collect_family=family(seed), stage=5,
        diagnosis=diagnosis, examples=examples, prefix=None, training_prefix_review=None))
    manifest = v9_service.operator_manifest(STEPS, plan)
    data, files = operator_identity.bundle(manifest["files"], STEPS)
    name = f"wrist_s{seed}_{uuid4().hex[:12]}"
    cmd = command(name, seed)
    entry = root / "participant" / name
    run = root / "output/initial-collection" / name
    origin.update(source=name, task="bottom_hem_wrists", zip_sha256=hashlib.sha256(data).hexdigest(),
                  operator_sha256=operator_digest(manifest))
    with ExitStack() as locks:
        for tree in sorted([root, peer]):
            lock = locks.enter_context((tree / "output/score-first-reserve.lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX)
        available(seed, (root, peer))
        run.parent.mkdir(exist_ok=True, mode=0o710)
        run.parent.chmod(run.parent.stat().st_mode | 0o010)
        run.mkdir()
        run.chmod(0o770)
        entry.mkdir(parents=True)
        entry.chmod(0o750)
        archive = run / "operator.zip"
        with archive.open("xb") as stream:
            stream.write(data)
        check_zip.extract(archive, entry/"bundle")
        shutil.copyfile(RUNNER, entry/"pilot.py")
        (entry/"pilot.py").chmod(0o640)
        atomic(entry/"training-origin.json", origin)
        launch = dict(**origin, seed=seed, steps=STEPS, command=cmd, run=name, cp3=check_zip.CP3,
                      operator=manifest, files=files, image_id=image_id, condition="B",
                      started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
                      runner_sha256=digest(entry/"pilot.py"), launcher_sha256=digest(Path(__file__)),
                      guide_model=astra63.MODEL, guide_effort=astra63.EFFORT, origin=origin)
        atomic(run/"launch.json", launch)
    return run, entry, launch


def observation(group, index):
    """Reverse DatasetWriter's camera split and state flattening without any casts."""
    obs = {}
    for key, (dtype, shape) in eval_isaac.RGBD_FIELDS.items():
        if key in ("rgb", "depth", "depth_valid"):
            values = [group[f"{camera}_{key}"][index] for camera in CAMERAS]
            if any(v.dtype != dtype or v.shape != shape[1:] for v in values):
                raise ValueError(f"Unexpected camera shape or precision for {key}")
            value = np.stack(values)
        else:
            value = group[key][index]
            if value.dtype != dtype or value.shape != (int(np.prod(shape)),):
                raise ValueError(f"Unexpected state shape or precision for {key}")
            value = value.reshape(shape)
        obs[key] = value
    return obs


def pack_public(run):
    """Only policy.hdf5 supplies observations. Keep the final next_obs boundary."""
    result = run / "result"
    with np.load(result/"actions.npz", allow_pickle=False) as raw:
        actions = raw["actions"]
    with h5py.File(run/"capture/policy.hdf5", "r") as f:
        episode = f["data/demo_0"]
        stored = episode["actions"]
        if (actions.dtype != np.float32 or actions.shape != (STEPS, 2, 9)
                or stored.shape != (STEPS, 18) or stored.dtype != np.float32
                or stored[:].tobytes() != actions.tobytes()):
            raise ValueError("Applied commands differ from the writer capture")
        before = dict(episode["obs"].items())
        with eval_isaac.rgbd_file(result/"rgbd.hdf5", STEPS) as trace:
            for k in range(STEPS+1):
                obs = observation(before, k) if k < STEPS else observation(episode["next_obs"], -1)
                eval_isaac.record_boundary(trace, k, obs, actions[k-1] if k else None)
    eval_isaac.verify_rgbd(result/"rgbd.hdf5", actions)


def _check_origin(run, launch):
    seed = launch["seed"]
    name = run.name
    expected = dict(purpose="training_collection", split="train", operator_source="gpt",
                    source_group=family(seed), root_seed=seed, stage=5, source=name,
                    task="bottom_hem_wrists", friction=.5, parent=None, first_new_action=0,
                    **training.CAPTURE_IDENTITY, zip_sha256=digest(run/"operator.zip"),
                    operator_sha256=operator_digest(launch["operator"]))
    origin = launch["origin"]
    if (not name.startswith(f"wrist_s{seed}_") or launch["run"] != name
            or launch["condition"] != "B" or launch["steps"] != STEPS
            or launch["cp3"] != check_zip.CP3 or launch["command"] != command(name, seed)
            or launch["guide_model"] != astra63.MODEL or launch["guide_effort"] != astra63.EFFORT
            or launch["operator"].get("plan", "pocket") not in operator_identity.WRIST_PLANS
            or launch["operator"]["steps"] != STEPS
            or any(k not in origin or origin[k] != v for k, v in expected.items())
            or any(launch[k] != v for k, v in origin.items())):
        raise ValueError("Invalid train-only wrist lineage")
    with h5py.File(run/"capture/audit.hdf5", "r") as f:
        meta = json.loads(f["demo_0"].attrs["metadata_json"])
        if meta.get("replayed_before_capture") != 0 or any(meta[k] != v for k, v in origin.items()):
            raise ValueError("Capture lineage or replay mismatch")
    return origin


def _manifest(run):
    launch = read(run/"launch.json")
    origin = _check_origin(run, launch)
    decisions = read(run/"guide-decisions.json")
    if (decisions["verified"] is not True or decisions["outcome"] != "verified"
            or decisions["source"] != SOURCE
            or decisions["operator"] != launch["operator"] or not decisions["choices"]):
        raise ValueError("Operator verification is incomplete")
    # Also bind the reviewed action boundaries on every downstream load.
    expected, usage = 0, {}
    with h5py.File(run/"capture/policy.hdf5", "r") as f:
        actions = f["data/demo_0/actions"][:]
    if actions.shape != (STEPS, 18) or actions.dtype != np.float32:
        raise ValueError("Incomplete wrist actions")
    for n, item in enumerate(decisions["choices"]):
        training.check_decision_identity(item)
        direct.validate_live(item["decision"])
        rows, usage = v9_service.validate_dispatch(item, n, expected, usage, STEPS)
        stop = expected + len(rows)
        if (item["next_boundary"] != stop or actions[expected:stop].tobytes() != rows.tobytes()
                or not item.get("sample_sha256") or not item.get("observation_sha256")
                or item["initial_sha256"] != decisions["choices"][0]["observation_sha256"]
                or item["interval_actions_sha256"] != item["commanded_sha256"]):
            raise ValueError("Training commands do not match operator decisions")
        expected = stop
    if expected != STEPS:
        raise ValueError("Missing operator actions")
    return dict(**origin, schema="participant-live-capture-v2", raw_archive=False,
                complete=True, steps=STEPS, episodes=1, model_decisions=len(decisions["choices"]),
                cli_usage_model=astra63.MODEL, replayed_before_capture=0, training_approval="unreviewed",
                launch_sha256=digest(run/"launch.json"), decisions_sha256=digest(run/"guide-decisions.json"),
                rgbd_sha256=digest(run/"result/rgbd.hdf5"),
                files={name: digest(run/"capture"/name) for name in ("policy.hdf5", "audit.hdf5")})


def verify_run(run):
    """Return a verified training origin. Window approval must be checked separately."""
    run = Path(run)
    cap = run / "capture"
    receipt = read(cap/"capture.json")
    qc = read(cap/"qc.json")
    if (receipt != _manifest(run) or qc["quality_passed"] is not True
            or qc["validated_transitions"] != STEPS or len(qc["episodes"]) != 1
            or qc["sha256"] != receipt["files"]
            or qc["capture_sha256"] != digest(cap/"capture.json")):
        raise ValueError("Missing or changed wrist training evidence")
    return receipt


def finish(run):
    cap = run / "capture"
    receipt = _manifest(run)
    # The validator expects a complete manifest. Keep it provisional until all
    # transitions pass, without copying either large HDF5 file.
    with TemporaryDirectory(dir=cap) as tmp:
        review = Path(tmp)
        for name in receipt["files"]:
            (review/name).symlink_to(Path("..")/name)
        atomic(review/"capture.json", receipt)
        qc = validate_capture(review)
        qc["capture_sha256"] = digest(review/"capture.json")
        qc["actor"] = dict(**training.CAPTURE_IDENTITY, cli_usage_model=astra63.MODEL,
                           model_decisions=receipt["model_decisions"])
        atomic(cap/"qc.json", qc)
        if not qc["quality_passed"] or len(qc["episodes"]) != 1 or qc["validated_transitions"] != STEPS:
            raise ValueError(f"Wrist capture validation failed: {qc['errors']}")
        atomic(cap/"capture.json", receipt)


def execute(root, run, entry, launch):
    print(run, flush=True)
    steps, manifest = v9_service.check_operator_launch(run, entry)
    if steps != STEPS or read(entry/"training-origin.json") != launch["origin"]:
        raise ValueError("Unexpected operator or capture")
    # Use the V9 service directly so even an interrupted receipt identifies
    # this independent training run correctly. No gallery or publication.
    output = root / "output"
    private = Path(mkdtemp(prefix="phyrc-wrist-actor-", dir="/var/tmp")) / "session"
    token = uuid4().hex
    port = output / ("v9port-" + token)
    port.mkdir()
    port.chmod(0o770)
    with (entry/"port.txt").open("x") as stream:
        stream.write(token)
    (entry/"port.txt").chmod(0o640)
    stop, records, verified = Event(), [], False
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            actor = pool.submit(v9_service.serve, port, private, stop, records, True, STEPS,
                                manifest.get("plan", "pocket"))
            try:
                with sampler.monitor(run, entry, output):
                    pilot.simulate(root, run, launch["command"], check_zip.BASE)
            finally:
                stop.set()
                actor.result()
        v9_service.check_operator_launch(run, entry, manifest)
        if read(run/"launch.json") != launch or digest(entry/"pilot.py") != launch["runner_sha256"]:
            raise ValueError("Training launch changed")
        pack_public(run)
        v9_service.verify(records, run, operator=True, horizon=STEPS)
        verified = True
    finally:
        atomic(run/"guide-decisions.json", dict(source=SOURCE, verified=verified, operator=manifest,
               outcome="verified" if verified else "unverified",
               host_sha256=manifest["files"]["operator_host.py"],
               service_sha256=manifest["files"]["v9_service.py"], choices=records))
    finish(run)
    performance.save(run)
    print(f"Wrist training capture passed QC, awaiting review: {run}", flush=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--official", type=Path, required=True)
    cli.add_argument("--peer-official", type=Path, required=True)
    cli.add_argument("--seed", type=int, required=True)
    cli.add_argument("--diagnosis", type=Path, required=True)
    cli.add_argument("--plan", choices=operator_identity.WRIST_PLANS, required=True)
    args = cli.parse_args(argv)
    root, peer = (p.resolve(strict=True) for p in (args.official, args.peer_official))
    if (root/"output").samefile(peer/"output") or any(k.startswith(check_zip.OVERRIDES) for k in os.environ):
        cli.error("Expected two separate CP3 output directories and no simulator overrides")
    family(args.seed)
    check_zip.check_source(root)
    binary = codex_actor.project_binary(v9_service.operator_host.ROOT)
    astra63.adapter(digest(binary))
    with (root/"output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        image = check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", check_zip.BASE)
        run, entry, launch = reserve(root, peer, args.seed, args.diagnosis, args.plan, image)
        execute(root, run, entry, launch)


if __name__ == "__main__":
    main()
