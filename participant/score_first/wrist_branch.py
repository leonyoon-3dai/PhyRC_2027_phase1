"""Development only. Rebuild one 18207 wrist start, or test a new V10 continuation."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import mkdtemp
from threading import Event
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

import h5py
import numpy as np

from . import astra63, check_zip, operator_identity, sampler, v9_service, wrist_slot, wrist_stream
from .check_zip import digest, read
from .v9_host import _observation, RGBD_FIELDS
from .v9_service import atomic, obs_hash
from .wrist_recheck import supported_start

HERE = Path(__file__).resolve().parent
LOCAL = ("center_layer.py", "free_sleeve.py", "free_clock.py", "sleeve_pair.py", "sleeve_views.py",
         "sleeve_score.py", "sleeve_time.py", "elbow_source.py", "elbow_resume.py", "exit_focus.py",
         "advance_time.py", "side_balance.py", "balance_dressing.py", "cuff_window.py", "cuff_search.py", "upper_entry.py", "offline_entry.py",
         "wrist_branch.py", "wrist_slot.py", "wrist_sim.py", "wrist_stream.py", "wrist_verify.py",
         "wrist_recheck.py", "operator_identity.py", "sampler.py", "transfer.py", "check_zip.py")
BUNDLE = {"wrist_sim.py": HERE/"wrist_sim.py", "wrist_slot.py": HERE/"wrist_slot.py",
          "pilot.py": HERE.parent/"table_pickup_pilot/eval_isaac.py", "bundle/v9_port.py": HERE/"v9_port.py"}
GRASP = ("grasp_pose_base", "base_pose_world", "gripper_close_command")
VARIANTS = wrist_stream.VARIANTS


def source_hashes():
    return {**operator_identity.source_hashes(), **{k: digest(HERE/k) for k in LOCAL}}


def _frame(f, step):
    return _observation({k: f[k][step] for k in RGBD_FIELDS})


def _check_trace(f, total):
    if (not f.attrs["complete"] or f.attrs["n_actions"] != total or f.attrs["n_obs"] != total+1
            or f.attrs["policy_hz"] != 20 or len(f["actions"]) != total
            or not np.allclose(np.diff(f["simulation_time_s"][:]), .05, rtol=0, atol=1e-7)):
        raise ValueError("Incomplete public 20 Hz trace")


def source_inputs(source):
    """Replay through the first qualified boundary, excluding the first elbow action."""
    launch = read(source/"launch.json")
    if (not re.fullmatch("dev18207_[0-9a-f]{12}", source.name) or launch["run"] != source.name
            or launch["purpose"] != "development" or launch["seed"] != 18207
            or launch["cp3"] != wrist_slot.CP3 or launch.get("guide_model") != astra63.MODEL
            or launch.get("guide_effort") != astra63.EFFORT or launch["steps"] not in (2400, 3000)
            or not (source/"result/timing.json").is_file()):
        raise ValueError("Expected a completed 18207 development trial")
    guide = read(source/"guide-decisions.json")
    if guide["verified"] is not True:
        raise ValueError("Unverified operator")
    for rec in guide["choices"]:
        v9_service.check_decision_identity(rec)
    boundary = next((r for r in guide["choices"] if r["decision"]["stage"] == "elbow"
                     and supported_start(r.get("support_20hz"))), None)
    if boundary is None or boundary["decision"]["lead"] not in ("right", "left"):
        raise ValueError("No supported wrist boundary")
    k = boundary["step"]
    if (type(k) is not int or not 10 <= k < launch["steps"]
            or k != boundary["support_20hz"]["both_since"] + boundary["support_20hz"]["intervals"]):
        raise ValueError("Invalid first elbow step")
    with h5py.File(source/"result/rgbd.hdf5", "r") as f, np.load(
            source/"result/actions.npz", allow_pickle=False) as a:
        _check_trace(f, launch["steps"])
        prefix = f["actions"][:k]
        if (prefix.shape != (k, 2, 9) or prefix.dtype != np.float32 or not np.isfinite(prefix).all()
                or np.abs(prefix).max() > 1 or not np.array_equal(a["actions"][:k], prefix)
                or not np.array_equal(f["previous_action"][1:k+1], prefix)
                or not f["gripper_close_command"][k-10:k+1].all()
                or obs_hash(_frame(f, k)) != boundary["observation_sha256"]):
            raise ValueError("Invalid approach prefix")
        reference = {key: f[key][:k+1] for key in GRASP}
    meta = dict(mode="capture", parent=source.name, limit=wrist_stream.CAPTURE,
                variant="rebuild", lead=boundary["decision"]["lead"])
    proof = dict(prefix_steps=k, prefix_sha256=hashlib.sha256(prefix.tobytes()).hexdigest(),
                 guide_sha256=digest(source/"guide-decisions.json"), version=launch["version"])
    return meta, dict(prefix=prefix, reference=lambda i: {key: a[i] for key, a in reference.items()}), proof


def restored_inputs(saved, variant):
    if variant not in VARIANTS or not re.fullmatch("wrist-capture-[0-9a-f]{12}", saved.name):
        raise ValueError("Expected a named wrist start and continuation strategy")
    launch, qc = read(saved/"launch.json"), read(saved/"verified.json")
    meta = launch["meta"]
    if (qc["verified"] is not True or qc["status"] != "save" or meta["mode"] != "capture"
            or launch["run"] != saved.name or qc["launch_sha256"] != digest(saved/"launch.json")):
        raise ValueError("Expected a verified wrist start")
    path = saved/"slot"/"slot_wrist.npz"
    receipt = wrist_slot.verify_slot(path, parent=meta["parent"])
    sha = digest(path.parent/"receipt.json")
    k = qc["steps"]
    event_path = saved/"events"/f"{k:04d}.json"
    end = read(event_path)
    if (receipt["step"] != k or qc["receipt_sha256"] != sha or end["stop"] != "save"
            or qc["boundary_sha256"] != digest(event_path) or end["absolute_step"] != k
            or end["lead"] not in ("left", "right") or not supported_start(end["support_20hz"])):
        raise ValueError("Saved wrist proof mismatch")
    trace = saved/"result/rgbd.hdf5"
    if digest(trace) != qc["trace_sha256"]:
        raise ValueError("Calibration trace changed")
    with h5py.File(trace, "r") as f:
        _check_trace(f, k)
        before = _frame(f, k)
        if not receipt["observation_sha256"] == obs_hash(before) == end["observation_sha256"]:
            raise ValueError("Wrong public wrist frame")
        steps = end["support_20hz"]["reference_steps"]
        if not all(type(j) is int and 0 <= j < k-10 for j in steps):
            raise ValueError("Invalid bare hand calibration")
        inputs = dict(initial=_frame(f, 0), refs=[(j, _frame(f, j)) for j in steps], before=before)
    return (dict(mode="advance", parent=meta["parent"], variant=variant, capture=saved.name,
                 receipt_sha256=sha, limit=wrist_stream.TEST+wrist_stream.horizon(variant), lead=end["lead"]),
            inputs, dict(capture_verification_sha256=digest(saved/"verified.json")))


def _key(meta):
    key = meta["mode"], meta["parent"], meta["variant"], meta.get("capture")
    if meta["variant"] in wrist_stream.FOCUS:
        return (*key, meta["resume"], meta["prefix_steps"])
    return key


def reserve(roots, meta, proof, code, image):
    for tree in roots:
        for prior in (tree/"output/wrist-branches").glob("wrist-*/launch.json"):
            if _key(read(prior)["meta"]) == _key(meta):
                raise FileExistsError("Duplicate wrist exercise")
    root = roots[0]
    name = "wrist-"+meta["mode"]+"-"+uuid4().hex[:12]
    run, entry = root/"output/wrist-branches"/name, root/"participant"/name
    run.parent.mkdir(exist_ok=True)
    run.parent.chmod(0o750)
    run.mkdir()
    run.chmod(0o770)
    entry.mkdir()
    (entry/"bundle").mkdir()
    for folder in (entry, entry/"bundle"):
        folder.chmod(0o750)
    for dest, src in BUNDLE.items():
        shutil.copyfile(src, entry/dest)
        (entry/dest).chmod(0o640)
    setup = {k: meta[k] for k in ("mode", "parent", "limit", "capture", "receipt_sha256") if k in meta}
    if meta["variant"] in wrist_stream.FOCUS:
        setup.update(focus_steps=wrist_stream.FOCUS_STEPS, variant=meta["variant"],
                     resume=meta["resume"], prefix_steps=meta["prefix_steps"])
    atomic(entry/"setup.json", setup)
    files = {file: digest(entry/file) for file in (*BUNDLE, "setup.json")}
    command = ["./run.sh", "python", f"/project/participant/{name}/wrist_sim.py"]
    launch = dict(run=name, purpose="development-wrist-reset", meta=meta, proof=proof, code=code,
                  started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(), cp3=wrist_slot.CP3,
                  files=files, sources=source_hashes(), image_id=image, command=command,
                  guide_model=astra63.MODEL, guide_effort=astra63.EFFORT)
    atomic(run/"launch.json", launch)
    return run, entry, launch


def simulate(root, run, entry, launch, inputs):
    private = Path(mkdtemp(prefix="phyrc-v10-", dir="/var/tmp"))/"session"
    token = uuid4().hex
    port = root/"output"/("v9port-"+token)
    port.mkdir()
    port.chmod(0o770)
    with (entry/"port.txt").open("x") as f:
        f.write(token)
    (entry/"port.txt").chmod(0o640)
    stop = Event()

    def dispatch():
        try:
            wrist_stream.serve(port, private, stop, run, inputs, launch["meta"])
        except BaseException:
            (port/"failed").touch()
            raise

    start = monotonic()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            service = executor.submit(dispatch)
            try:
                with sampler.monitor(run, entry, root/"output"), (run/"sim.log").open("x") as log:
                    subprocess.run(launch["command"], cwd=root, env=dict(os.environ, PHYRC_IMAGE=check_zip.BASE),
                                   check=True, stdout=log, stderr=subprocess.STDOUT)
            finally:
                stop.set()
                service.result()
    finally:
        atomic(run/"wall.json", dict(seconds=monotonic()-start))
        shutil.rmtree(port)


def verify(run, entry, launch, inputs):
    from .wrist_verify import verify_branch
    if (read(run/"launch.json") != launch or source_hashes() != launch["sources"]
            or any(digest(entry/k) != sha for k, sha in launch["files"].items())):
        raise ValueError("Launch or source changed during the exercise")
    qc = verify_branch(run, launch["meta"], inputs)
    qc.update(launch_sha256=digest(run/"launch.json"), trace_sha256=digest(run/"result/rgbd.hdf5"))
    if qc["status"] == "save":
        qc["receipt_sha256"] = digest(run/"slot/receipt.json")
        qc["boundary_sha256"] = digest(run/"events"/f"{qc['steps']:04d}.json")
    atomic(run/"verified.json", qc)
    if launch["meta"]["variant"] in wrist_stream.FOCUS:
        from .sleeve_score import audit
        atomic(run/"sleeve-score.json", audit(run))
    return qc


def _load(args, roots):
    resume = getattr(args, "resume", None)
    count = getattr(args, "prefix_steps", None)
    if (args.variant in wrist_stream.FOCUS) != (resume is not None) or (count is None) != (resume is None):
        raise ValueError("Specify a recorded advance and its boundary only for a focused exit")
    source = (args.source or args.capture).resolve(strict=True)
    if args.capture:
        if (source.parent != roots[0]/"output/wrist-branches" or args.variant is None
                or args.capture.is_symlink()):
            raise ValueError("Restore a local verified start with an explicit variant")
        data = restored_inputs(source, args.variant)
        if resume is None:
            return data
        from .elbow_source import extend
        prior = resume.resolve(strict=True)
        if resume.is_symlink() or prior.parent not in {r/"output/wrist-branches" for r in roots}:
            raise ValueError("Expected a verified local wrist exercise")
        return extend(prior, count, *data)
    if (source.parent not in {r/"output/score-first" for r in roots}
            or args.variant or args.source.is_symlink()):
        raise ValueError("Expected an existing 18207 trial in a CP3 lane")
    return source_inputs(source)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("official", "peer-official"):
        parser.add_argument("--"+name, required=True, type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--source", type=Path)
    group.add_argument("--capture", type=Path)
    parser.add_argument("--variant", choices=VARIANTS)
    parser.add_argument("--resume", type=Path, help="Verified advance from the same wrist slot")
    parser.add_argument("--prefix-steps", type=int, help="Reconstruct up to this observation, exclusive of its command")
    parser.add_argument("--check-only", action="store_true", help="Validate inputs without reserving or starting")
    args = parser.parse_args(argv)
    roots = [r.resolve(strict=True) for r in (args.official, args.peer_official)]
    root = roots[0]
    if (root/"output").samefile(roots[1]/"output") or any(k.startswith(check_zip.OVERRIDES) for k in os.environ):
        raise ValueError("Require two separate clean CP3 lanes")
    for repo in roots:
        check_zip.check_source(repo)
    meta, inputs, proof = _load(args, roots)
    code = check_zip.capture(HERE, "git", "rev-parse", "HEAD")
    image = check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", check_zip.BASE)
    if args.check_only:
        print("Ready", meta["mode"], meta["lead"], proof.get("prefix_steps", "restore"), len(source_hashes()))
        return
    with (root/"output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with ExitStack() as stack:
            for repo in sorted(roots):
                guard = stack.enter_context((repo/"output/score-first-reserve.lock").open("a"))
                fcntl.flock(guard, fcntl.LOCK_EX)
            run, entry, launch = reserve(roots, meta, proof, code, image)
        print(run, flush=True)
        simulate(root, run, entry, launch, inputs)
        result = verify(run, entry, launch, inputs)
        print("Verified", result["status"], result["steps"], result["actors"], flush=True)


if __name__ == "__main__":
    main()
