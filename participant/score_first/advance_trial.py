"""Fresh 18207 development continuations from pinned wrist or stable elbow poses.

Launch with --official SECONDARY --peer-official PRIMARY --source r82 --ordinal 87
--variant advance-00 --zip ZIP --weights NPZ --code REV. Use --verify RUN and
the same --zip, --weights and --code for read-only local reanalysis.
Use --source r70 with the practice-only advance-26 through advance-29 or advance-32 profiles.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

import h5py
import numpy as np

from participant.table_pickup_pilot import eval_isaac as pilot
from . import (advance_entry, advance_package, advance_score, advance_sim, approach_host, approach_score,
               approach_sim, check_zip, measured_trial, offline_publish, offline_trial, performance,
               sampler, sleeve_score, wrist_publish, wrist_slot, wrist_verify)
from .check_zip import digest
from .wrist_verify import _canonical, _check, _read, _seconds


RUNS = Path("output/approach-practice")
KST = ZoneInfo("Asia/Seoul")
STEPS = advance_sim.STEPS
HERE = Path(__file__).resolve().parent
# The existing sampler identifies the container by the standalone script path.
RUNNERS = {"approach_sim.py": HERE / "advance_sim.py", "bridge_tools.py": HERE / "approach_sim.py",
           "bridge_profiles.py": HERE / "bridge_profiles.py",
           "pilot.py": offline_trial.RUNNER, "wrist_slot.py": offline_trial.SLOT_HELPER}
IMAGE_ID = "sha256:638bdac8d11519472c34d73ca4ad9cc2e978952ad2112504e05a0bde7c6ec57c"
TRIAL_PINS = {
    "r70": "e30e06c0e7b4510af24952dcd60f163eb985ec26b3fedc13877fbf7a9f174ed2",
    "r82": "1419379e2c117df774a65491183e0b14d39d6cfb959f1159114b2ff1f4df1fa7",
    "r80": "7b847fee682c028f398ee54ac446754ec824e2ef944696fbfb3a1d45b97675f5",
}
SETUP = (*advance_sim.SOURCE_KEYS, "run", "steps", "local_sleeve_diagnostic", "ordinal", "model",
         "variant", "code", "zip_sha256", "weights_sha256")
FIELDS = {*SETUP, "purpose", "cp3", "started_kst", "command", "image", "image_id", "files", "launcher_sha256"}


def sources():
    return sorted({*advance_package.sources(), *RUNNERS.values(), Path(__file__),
                   *(Path(m.__file__) for m in (advance_score, approach_host, approach_score, check_zip,
                                                offline_trial, offline_publish, measured_trial, performance,
                                                sampler, sleeve_score, wrist_publish, wrist_verify))})


def rebuild(dest, archive, weights, variant):
    sha = advance_package.build(dest, weights, variant, practice=True)
    _check(sha == digest(dest) == digest(archive), "Changed or non-practice advance ZIP")
    return sha


def _identity(ordinal, variant, code):
    _check(type(ordinal) is int and 87 <= ordinal <= 999999 and variant in advance_package.VARIANTS
           and isinstance(code, str) and re.fullmatch("[0-9a-f]{40}", code), "Invalid continuation identity")


def _setup(launch):
    return {key: launch[key] for key in SETUP}


def validate(launch):
    _check(set(launch) == FIELDS, "Unexpected advance launch fields")
    _identity(launch["ordinal"], launch["variant"], launch["code"])
    name, source = launch["run"], launch["source"]
    _check(re.fullmatch(r"approach-[0-9a-f]{12}", name) and launch["source_run"] != name
           and re.fullmatch(r"approach-[0-9a-f]{12}", launch["source_run"])
           and re.fullmatch(r"r[1-9][0-9]{1,5}", source) and int(source[1:]) < launch["ordinal"]
           and re.fullmatch(r"dev18207_[0-9a-f]{12}", launch["parent"])
           and type(launch["parent_step"]) is int and 0 < launch["parent_step"] < STEPS
           and launch["parent"] == approach_sim.milestone_parent(launch["source_run"], launch["kind"]),
           "Invalid continuation parent")
    advance_sim.check_profile(launch)
    if source == "r70":
        _check(launch["kind"] == "left", "Wrong single-wrist start")
    elif source in advance_sim.WRISTS:
        _check(launch["kind"] == "wrists" and advance_sim.WRISTS[source] == (
            launch["source_run"], launch["parent_step"], launch["manifest_sha256"]), "Wrong wrist start")
    else:
        _check(launch["kind"] == "elbows" and int(source[1:]) >= 87, "Wrong elbow start")
    _check(launch["purpose"] == "development-approach" and launch["cp3"] == check_zip.CP3
           and launch["local_sleeve_diagnostic"] is True and type(launch["steps"]) is int and launch["steps"] == STEPS
           and launch["command"] == approach_host._command(name) and launch["model"] == "mlp"
           and launch["image"] == check_zip.BASE and launch["image_id"] == IMAGE_ID
           and launch["launcher_sha256"] == digest(Path(__file__))
           and launch["weights_sha256"] == advance_package.WEIGHTS_SHA256
           and launch["reference_sha256"] == advance_sim.REFERENCE_SHA256
           and datetime.fromisoformat(launch["started_kst"]).utcoffset() == timedelta(hours=9),
           "Changed CP3 continuation command, model, image or launcher")
    files = launch["files"]
    continuous = launch["variant"] in advance_sim.CONTINUOUS
    final = launch["variant"] in advance_package.FINAL_VARIANTS
    reseat = final or continuous or launch["variant"] in advance_package.RESEAT_VARIANTS
    runners = {key: digest(path) for key, path in RUNNERS.items()}
    runners["setup.json"] = hashlib.sha256(approach_sim._encoded(_setup(launch))).hexdigest()
    _check(isinstance(files, dict) and {k: h for k, h in files.items() if not k.startswith("bundle/")} == runners
           and {"bundle/policy.py", "bundle/wrist_control/advance_entry.py",
                "bundle/wrist_control/advisor_weights.py"} <= files.keys()
           and ("bundle/wrist_control/cuff_entry.py" in files) == (reseat or launch["variant"] in advance_package.CUFF_VARIANTS)
           and ("bundle/wrist_control/reseat_entry.py" in files) == reseat
           and ("bundle/wrist_control/continuous_entry.py" in files) == (continuous or final)
           and ("bundle/wrist_control/carry82.py" in files) == (continuous or final)
           and ("bundle/wrist_control/final_entry.py" in files) == final
           and ("bundle/wrist_control/regrasp_entry.py" in files) == (launch["variant"] in advance_package.REGRASP_VARIANTS)
           and files["bundle/policy.py"] == hashlib.sha256(
               advance_package.loader(launch["variant"], practice=True).encode()).hexdigest()
           and all(re.fullmatch("[a-f0-9]{64}", h) for h in
                   (*files.values(), *(launch[k] for k in SETUP if k.endswith("_sha256")))),
           "Unexpected continuation files")


def _verify_zip(launch, candidate, weights, code):
    validate(launch)
    _check(launch["code"] == code, "Continuation code mismatch")
    with TemporaryDirectory() as tmp:
        expected = Path(tmp) / "policy.zip"
        sha = rebuild(expected, candidate, weights, launch["variant"])
        files = {k.removeprefix("bundle/"): h for k, h in launch["files"].items() if k.startswith("bundle/")}
        offline_publish._match_zip(expected, sha, candidate, dict(launch, files=files))


def verify_source(launch, revision, source_archive, candidate, checkpoint):
    """Validate the relevant code in git archive without importing the archived ZIP."""
    with tarfile.open(source_archive) as archive:
        _check(archive.pax_headers.get("comment") == revision, "Wrong advance source revision")
        members = archive.getmembers()
        for path in sources():
            name = path.resolve().relative_to(HERE.parents[1]).as_posix()
            matching = [item for item in members if item.name == name]
            _check(len(matching) == 1 and matching[0].isfile()
                   and archive.extractfile(matching[0]).read() == path.read_bytes(), f"Changed source {name}")
    _verify_zip(launch, candidate, checkpoint, revision)


def _recorded(parent, source):
    launch = _read(parent / "launch.json")
    trial = _read(parent / "trial.json")
    _check(parent.resolve() == parent and launch["run"] == parent.name and launch["ordinal"] == int(source[1:])
           and launch["purpose"] == "development-approach" and launch["cp3"] == check_zip.CP3
           and launch["image"] == check_zip.BASE and launch["image_id"] == IMAGE_ID
           and trial["complete"] is True and trial["status"] == "complete" and trial["steps"] == STEPS
           and trial["launch_sha256"] == digest(parent / "launch.json"), "Changed continuation source")
    if source in TRIAL_PINS:
        _check(digest(parent / "trial.json") == TRIAL_PINS[source], "Changed wrist source trial")
        kind = "left" if source == "r70" else "wrists"
        if kind == "left":
            _check(trial["launch_sha256"] == advance_sim.LEFT_LAUNCH_SHA256,
                   "Changed R70 single-wrist launch")
    else:
        validate(launch)
        proof = _closed(parent, launch)
        _check(proof["diagnostic"]["valid"] and "elbows" in proof["milestones"],
               "No verified stable elbow posture in this continuation")
        kind = "elbows"
    folder = parent / "milestones" / kind
    _check(folder.resolve() == folder and {p.name for p in folder.iterdir()} ==
           advance_sim.SLOT_FILES | {"reference.npz"}, "Missing or changed source files")
    info = advance_sim.source_info(folder, source, wrist_slot, pilot)
    _check(info["source_run"] == parent.name and info["parent_launch_sha256"] == trial["launch_sha256"]
           and info["source_variant"] == launch["variant"], "Mismatched source run or receipt")
    advance_sim.observations(folder, folder / "reference.npz", info, wrist_slot, pilot)
    return info


def _parent(peer, source, secondary):
    if source == "r70":
        return peer / RUNS / approach_sim.R70
    if source in advance_sim.WRISTS:
        return peer / RUNS / advance_sim.WRISTS[source][0]
    _check(re.fullmatch(r"r[1-9][0-9]{1,5}", source) and int(source[1:]) >= 87,
           "Expected r70, r80, r82 or a prior stable elbow trial")
    matches = [p.parent for p in ((secondary or peer) / RUNS).glob("approach-*/launch.json")
               if _read(p).get("ordinal") == int(source[1:])]
    _check(len(matches) == 1, "Expected exactly one prior continuation")
    return matches[0]


def check_source(peer, source, *, secondary=None):
    """Read-only check of a pinned wrist pose or a previously closed elbow capture."""
    if secondary is not None:
        secondary = Path(secondary).resolve(strict=True)
    return _recorded(_parent(Path(peer).resolve(strict=True), source, secondary), source)


def _duplicate(trees, setup):
    for tree in trees:
        for folder, pattern in (("score-first", "dev*"), ("approach-practice", "approach-*")):
            for path in (tree / "output" / folder).glob(pattern+"/launch.json"):
                prior = _read(path)
                same_pose = (prior.get("receipt_sha256") == setup["receipt_sha256"]
                             or prior.get("source_run") == setup["source_run"] and prior.get("kind") == setup["kind"])
                if (prior.get("ordinal") == setup["ordinal"] or same_pose and prior.get("variant") == setup["variant"]
                        or prior.get("zip_sha256") == setup["zip_sha256"] and
                        (same_pose or prior.get("kind") not in ("wrists", "elbows"))):
                    raise FileExistsError(f"Already reserved {path.parent.name}")


def _image(root):
    return check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", check_zip.BASE)


def reserve(root, peer, source, ordinal, variant, archive, weights, code):
    _identity(ordinal, variant, code)
    _check((source == "r70") == (variant in advance_sim.CONTINUOUS),
           "Only the continuous practice profiles start at R70")
    _check(advance_sim.RECOVERY_SOURCES.get(variant, source) == source, "Wrong recovery source")
    root, peer = root.resolve(strict=True), peer.resolve(strict=True)
    _check(not (root / "output").samefile(peer / "output"), "Two independent CP3 trees are required")
    parent = _parent(peer, source, root)
    info = _recorded(parent, source)
    folder = parent / "milestones" / info["kind"]
    _check(ordinal > int(source[1:]) and _image(root) == IMAGE_ID, "Wrong parent order or CP3 image")
    name = "approach-" + uuid4().hex[:12]
    for path in (root / "participant", root / RUNS):
        path.mkdir(exist_ok=True, mode=0o750)
        _check(path.resolve() == path, "Unexpected output or runner path")
        path.chmod(path.stat().st_mode | 0o050)
    with ExitStack() as stack:
        entry = Path(stack.enter_context(TemporaryDirectory(dir=root / "participant"))) / name
        run = Path(stack.enter_context(TemporaryDirectory(dir=root / RUNS))) / name
        candidate = entry.parent / "rebuilt.zip"
        sha = rebuild(candidate, archive, weights, variant)
        setup = dict(**info, run=name, steps=STEPS, local_sleeve_diagnostic=True, model="mlp", ordinal=ordinal,
                     variant=variant, code=code, zip_sha256=sha, weights_sha256=digest(weights))
        entry.mkdir()
        entry.chmod(0o750)
        check_zip.extract(candidate, entry / "bundle")
        for path in [entry / "bundle", *(entry / "bundle").rglob("*")]:
            path.chmod(0o750 if path.is_dir() else 0o440)
        for key, path in RUNNERS.items():
            approach_host._copy(path, entry / key)
        (entry / "setup.json").write_bytes(approach_sim._encoded(setup))
        (entry / "setup.json").chmod(0o440)
        run.mkdir()
        run.chmod(0o770)
        (run / "slot").mkdir()
        (run / "slot").chmod(0o750)
        for key in advance_sim.SLOT_FILES:
            approach_host._copy(folder / key, run / "slot" / key)
        approach_host._copy(folder / "reference.npz", run / "reference.npz")
        advance_sim.inputs(entry, run, wrist_slot, pilot)
        launch = dict(**setup, purpose="development-approach", cp3=check_zip.CP3,
                      command=approach_host._command(name), image=check_zip.BASE, image_id=IMAGE_ID,
                      started_kst=datetime.now(KST).isoformat(), launcher_sha256=digest(Path(__file__)),
                      files=approach_host._manifest(entry))
        validate(launch)
        offline_trial.write(run / "launch.json", launch)
        (run / "launch.json").chmod(0o440)
        trees = sorted((root, peer))
        for tree in trees:
            guard = stack.enter_context((tree / "output/score-first-reserve.lock").open("a"))
            fcntl.flock(guard, fcntl.LOCK_EX)
        _duplicate(trees, setup)
        _check(sha == digest(archive) and info["parent_launch_sha256"] == digest(parent / "launch.json"),
               "Source or candidate changed during reservation")
        entry.rename(root / "participant" / name)
        return run.rename(root / RUNS / name)


def _dispatch(root, run, launch):
    validate(launch)
    entry = root / "participant" / run.name
    _check(run.parent == root / RUNS and run.name == launch["run"]
           and _image(root) == launch["image_id"] and _read(run / "launch.json") == launch
           and approach_host._manifest(entry) == launch["files"], "Changed runner, image or launch")
    meta, _, _ = advance_sim.inputs(entry, run, wrist_slot, pilot)
    _check(_canonical(meta) == _canonical(_setup(launch)), "Changed continuation setup")


def _completion(run, launch):
    result = run / "result"
    end = _read(result / "completion.json")
    n, check, summary = end["steps"], end["check"], end["summary"]
    _check(set(end) == {"status", "steps", "sim_s", "elapsed_s", "check", "summary", "observation_sha256"}
           and type(n) is int and ((end["status"] == "complete" and n == STEPS)
                                   or (end["status"] == "rejected" and n == 0))
           and _seconds(end["sim_s"]) == n/20 and check["accepted"] is (n > 0)
           and isinstance(check["reasons"], list) and bool(check["reasons"]) is (n == 0)
           and summary["steps"] == n and summary["variant"] == launch["variant"],
           "Invalid restore, action horizon or summary")
    _seconds(end["elapsed_s"])
    _check({p.name for p in (run / "slot").iterdir()} == advance_sim.SLOT_FILES,
           "Unexpected private slot files")
    _, before = advance_sim.observations(run / "slot", run / "reference.npz", launch, wrist_slot, pilot)
    with h5py.File(result / "rgbd.hdf5", "r") as trace, np.load(result / "actions.npz", allow_pickle=False) as data:
        fields, actions = wrist_verify._trace(trace, n, STEPS)
        timing, recorded = data["inference_s"], data["actions"]
        _check(set(data.files) == {"actions", "inference_s"} and recorded.dtype == np.float32
               and np.array_equal(actions, recorded) and timing.shape == (n,) and timing.dtype == np.float64
               and np.isfinite(timing).all() and np.all(timing >= 0), "Changed actions or timing")
        final = {k: v[n] for k, v in fields.items()}
        _check(wrist_slot.obs_hash(final) == end["observation_sha256"], "Changed terminal observation")
        # Re-measure jaw and cloth drift from the public restore observation.
        fresh = advance_entry._compare(before, {k: v[0] for k, v in fields.items()})
        _check((not n or fresh["accepted"]) and fresh["cloth_views"] == check["cloth_views"]
               and np.allclose(fresh["jaw_delta_mm"], check["jaw_delta_mm"], atol=1e-5, rtol=0)
               and np.allclose(fresh["base_angle_deg"], check["base_angle_deg"], atol=1e-5, rtol=0)
               and (fresh["rim_delta_mm"] == check["rim_delta_mm"] or
                    fresh["rim_delta_mm"] is not None and check["rim_delta_mm"] is not None
                    and abs(fresh["rim_delta_mm"]-check["rim_delta_mm"]) <= 1e-4),
               "Changed public restore check")
    _check(sum(1 for _ in wrist_publish._frames(run, n)) == n//4+1, "Incomplete public camera frames")
    return end


def _activity(run, end):
    n, summary = end["steps"], end["summary"]
    log = run / "sim.log"
    data = measured_trial.activity(log, "mlp", n)
    summaries, markers, notices = [], {}, []
    with log.open("rb") as stream:
        for line in stream:
            label, _, raw = line.partition(b" ")
            if label not in (b"AdvanceEvidence", b"WristStage", b"BridgeMilestone"):
                continue
            row = json.loads(raw, object_pairs_hook=offline_trial._unique)
            if label == b"AdvanceEvidence":
                summaries.append(row)
            elif label == b"WristStage":
                name = row.pop("stage")
                _check(name in ("wrists", "elbows") and name not in markers, "Unexpected milestone log")
                markers[name] = row
            else:
                notices.append(row)
    _check([r["steps"] for r in summaries] == list(range(100, n+1, 100))
           and all(r["variant"] == summary["variant"] for r in summaries)
           and (not n or _canonical(summaries[-1]) == _canonical(summary)), "Changed continuation log")
    if n:
        window = data["wrist"][n]
        _check(all(summary[k] == window[k] for k in
                   ("first_tests", "first_elbow", "max_visible_intervals", "max_tested_intervals"))
               and summary["dual_s"] == window["max_tested_intervals"][2]/20,
               "Continuation does not match wrist evidence")
    return data, markers, notices


def _milestones(run, summary, markers, notices):
    root = run / "milestones"
    if "wrists" in markers:
        approach_sim._proof("wrists", markers["wrists"]["step"], markers["wrists"], None)
    if summary["first_elbows"] is None:
        _check("elbows" not in markers and not notices and not root.exists() and not root.is_symlink(),
               "Unconfirmed elbow capture")
        return {}
    step = summary["first_elbows"]
    _check(type(step) is int and 0 < step < STEPS and set(markers) == {"wrists", "elbows"}
           and summary["dual_s"] >= .5 and root.resolve() == root and {p.name for p in root.iterdir()} == {"elbows"},
           "Missing elbow evidence")
    folder = root / "elbows"
    _check(folder.resolve() == folder and {p.name for p in folder.iterdir()} ==
           advance_sim.SLOT_FILES | {"reference.npz"} and not any(p.is_symlink() for p in folder.iterdir()),
           "Unexpected elbow files")
    start = approach_sim._proof("elbows", step, markers["elbows"], markers["wrists"]["step"])
    manifest = advance_sim.elbow_manifest(run, folder, markers["wrists"], markers["elbows"], wrist_slot, pilot)
    path = folder / "manifest.json"
    sha = digest(path)
    _check(path.read_bytes() == approach_sim._encoded(manifest)
           and notices == [dict(name="elbows", step=step, manifest_sha256=sha)], "Changed elbow manifest")
    info = advance_sim.source_info(folder, f"r{manifest['ordinal']}", wrist_slot, pilot)
    _, boundary = advance_sim.observations(folder, folder / "reference.npz", info, wrist_slot, pilot)
    with h5py.File(run / "result/rgbd.hdf5", "r") as trace:
        _check(trace["gripper_close_command"][start:step+1].all()
               and all(np.array_equal(trace[k][step], value) for k, value in boundary.items()),
               "Elbow capture differs from the held observation")
    return {"elbows": sha}


def _closed(run, launch):
    trial = _read(run / "trial.json")
    _check(run.name == launch["run"] and trial["complete"] is True
           and all(trial.get(k) == h for k, h in measured_trial.evidence(run).items())
           and trial["trace_sha256"] == digest(run / "result/rgbd.hdf5")
           and trial["completion_sha256"] == digest(run / "result/completion.json"),
           "Changed continuation trial")
    end = _completion(run, launch)
    finish = datetime.fromisoformat(trial["finished_kst"])
    _check(_canonical(end) == _canonical({k: trial[k] for k in end})
           and finish.utcoffset() == timedelta(hours=9) and finish >= datetime.fromisoformat(launch["started_kst"])
           and _seconds(trial["wall_s"]) >= end["elapsed_s"], "Changed completion record or timing")
    diagnostic = advance_score.audit(run)
    _check(_canonical(diagnostic) == _canonical(_read(run / "sleeve-score.json")), "Changed CP3 diagnosis")
    activity, markers, notices = _activity(run, end)
    summary = end["summary"]
    milestones = _milestones(run, summary, markers, notices)
    return dict(run=run.name, ordinal=launch["ordinal"], model=launch["model"], variant=launch["variant"],
                zip_sha256=launch["zip_sha256"], source=launch["source"], source_run=launch["source_run"],
                practice=True, verified=True, steps=end["steps"], status=end["status"], summary=summary,
                wrist={str(k): v for k, v in activity["wrist"].items()}, corrections=activity["corrections"],
                milestones=milestones, diagnostic=diagnostic, score_sha256=digest(run / "sleeve-score.json"))


def verify(run, archive, weights, code):
    """Verify the frozen archive and its complete self-contained local evidence."""
    run = Path(run).absolute()
    _check(run.resolve() == run and not any(p.is_symlink() for p in run.rglob("*")), "Linked continuation input")
    launch = _read(run / "launch.json")
    _verify_zip(launch, archive, weights, code)
    return _closed(run, launch)


def execute(root, run):
    """Run exactly one reserved slot. A failed launch or rejected reset is never retried here."""
    root = root.resolve(strict=True)
    _check(run.resolve(strict=True) == run and run.parent == root / RUNS
           and {p.name for p in run.iterdir()} == {"launch.json", "slot", "reference.npz"}
           and not any(k.startswith(check_zip.OVERRIDES) for k in os.environ),
           "Expected a clean, unstarted continuation in the chosen tree")
    launch = _read(run / "launch.json")
    start = monotonic()
    status = dict(complete=False, status="failed", launch_sha256=digest(run / "launch.json"))
    with (run / "sim.log").open("x") as log:
        try:
            _dispatch(root, run, launch)
            with TemporaryDirectory(dir=run) as tmp:
                scratch = Path(tmp)
                token = uuid4().hex
                (scratch / "port.txt").write_text(token)
                (scratch / ("v9port-" + token)).mkdir()
                with sampler.monitor(run, scratch, scratch):
                    subprocess.run(launch["command"], cwd=root, env=dict(os.environ, PHYRC_IMAGE=launch["image"]),
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
            _dispatch(root, run, launch)
            end = _completion(run, launch)
            status.update(measured_trial.evidence(run))
            status.update(complete=True, **end, completion_sha256=digest(run / "result/completion.json"),
                          trace_sha256=digest(run / "result/rgbd.hdf5"))
        except BaseException as exc:
            status.update(complete=False, status="failed", error=type(exc).__name__)
            raise
        finally:
            status.update(wall_s=monotonic()-start, finished_kst=datetime.now(KST).isoformat())
            try:
                samples = [json.loads(line) for line in (run / "performance-samples.jsonl").read_bytes().splitlines()]
                with (run / "performance-gpu.csv").open() as gpu:
                    metrics = performance.summarize(samples, performance.gpu_rows(gpu), status.get("steps", STEPS))
                offline_trial.write(run / "performance.json", metrics)
            except Exception as exc:
                status["telemetry_error"] = type(exc).__name__
            offline_trial.write(run / "trial.json", status)
    offline_trial.write(run / "sleeve-score.json", advance_score.audit(run))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path)
    parser.add_argument("--peer-official", type=Path)
    parser.add_argument("--source")
    parser.add_argument("--ordinal", type=int)
    parser.add_argument("--variant", choices=advance_package.VARIANTS)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--code", required=True)
    args = parser.parse_args(argv)
    start = (args.official, args.peer_official, args.source, args.ordinal, args.variant)
    if args.verify:
        if any(value is not None for value in start):
            parser.error("--verify accepts only the archived run and frozen release arguments")
        run = args.verify
    else:
        if not all(start):
            parser.error("Specify both official trees, --source, --ordinal and --variant")
        if any(k.startswith(check_zip.OVERRIDES) for k in os.environ):
            raise ValueError("Expected no launcher overrides")
        root, peer = args.official.resolve(strict=True), args.peer_official.resolve(strict=True)
        check_zip.check_source(root)
        check_zip.check_source(peer)
        with (root / "output/score-first.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run = reserve(root, peer, args.source, args.ordinal, args.variant, args.zip, args.weights, args.code)
            print(run, flush=True)
            execute(root, run)
    print(json.dumps(verify(run, args.zip, args.weights, args.code), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
