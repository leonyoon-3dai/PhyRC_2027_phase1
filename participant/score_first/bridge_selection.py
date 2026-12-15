"""Offline selection from closed bridge jobs, never part of a policy bundle.

Call promote with the verified.json dictionaries from the job's ZIP verifier,
in completion order. Pin the returned selection_sha256 outside the export.
Only verify_selection with that trusted pin is suitable for later transport.
A checkpoint is an approximate restart, not proof that support survives reset.
"""
from datetime import datetime
import hashlib
from pathlib import Path
import re
import shutil

from . import approach_host, approach_publish, approach_sim, measured_trial, wrist_slot, wrist_verify
from .check_zip import digest


FILES = {"receipt.json", "reference.npz", "boundary.npz", "slot_wrist.npz", "manifest.json"}
STAGES = approach_sim.MILESTONES


def _case(run, verified):
    run = Path(run).absolute()
    if (run.resolve() != run or not re.fullmatch("approach-[0-9a-f]{12}", run.name)
            or not isinstance(verified, dict)):
        raise ValueError("Expected an original closed bridge run and its job verification")
    launch = wrist_verify._read(run/"launch.json")
    plan = measured_trial.validate(launch, practice=True)
    if (launch["run"] != run.name or plan.model != "mlp" or plan.variant not in approach_sim.BRIDGES
            or plan.ordinal < 29 or not re.fullmatch("[0-9a-f]{64}", launch["zip_sha256"])):
        raise ValueError("Not a paired bridge job")
    report = approach_host._completion(run)
    if report["status"] != "complete" or report["steps"] != approach_sim.FIXED:
        raise ValueError("Incomplete practice")
    seals = dict(**measured_trial.evidence(run), completion_sha256=digest(run/"result/completion.json"),
                 trace_sha256=digest(run/"result/rgbd.hdf5"))
    finish = approach_publish._finished(run, launch, report, seals)
    marks = approach_sim.verify_milestones(run, wrist_slot, approach_host.pilot)
    expected = dict(run=run.name, ordinal=plan.ordinal, model=plan.model, variant=plan.variant,
                    steps=report["steps"], zip_sha256=launch["zip_sha256"], practice=True, verified=True,
                    milestones=marks, **measured_trial.activity(run/"sim.log", plan.model, report["steps"]))
    canonical = wrist_verify._canonical(verified)
    if canonical != wrist_verify._canonical(expected):
        raise ValueError("Job verification differs from closed run")
    return dict(run=run.name, parent=launch["parent"], variant=plan.variant, ordinal=plan.ordinal,
                code=plan.code, zip_sha256=launch["zip_sha256"], milestones=marks, finished_kst=finish.isoformat(),
                trial_sha256=digest(run/"trial.json"), verification_sha256=hashlib.sha256(canonical.encode()).hexdigest(),
                **seals)


def _decision(rows):
    dates = [datetime.fromisoformat(r["finished_kst"]) for r in rows]
    if (not 2 <= len(rows) <= 4 or dates != sorted(dates)
            or len({r["run"] for r in rows}) != len(rows)
            or len({(r["parent"], r["variant"]) for r in rows}) != len(rows)
            or len({r["code"] for r in rows}) != 1):
        raise ValueError("Expected chronological, distinct parent/variant jobs from one release")
    for left in rows:
        for right in rows:
            same = left["variant"] == right["variant"]
            if same != (left["ordinal"] == right["ordinal"]) or same != (left["zip_sha256"] == right["zip_sha256"]):
                raise ValueError("Conflicting bridge variant or candidate identity")
    recent = rows[-3:]
    successes = {s: [r["run"] for r in recent if s in r["milestones"]] for s in STAGES}
    stage = "entry"
    for name in STAGES:
        if len(successes[name]) < 2:
            break
        stage = name
    return dict(schema="cp3-bridge-selection-v1", stage=stage, eligible=stage != "entry", cases=rows,
                window=[r["run"] for r in recent], successes=successes, selected=successes.get(stage, [])[-2:],
                restore_validated=False, requires_fresh_observations=True)


def _check(folder, stage, row):
    if (folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o227
            or {p.name for p in folder.iterdir()} != FILES
            or any(p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_mode & 0o337
                   for p in folder.iterdir())):
        raise ValueError("Expected sealed private copies")
    path = folder/"manifest.json"
    data = wrist_verify._read(path)
    alias = approach_sim.milestone_parent(row["run"], stage)
    receipt = wrist_slot.verify_slot(folder/"slot_wrist.npz", parent=alias)
    if (digest(path) != row["milestones"][stage] or data["slot_parent"] != alias or data["name"] != stage
            or data["run"] != row["run"] or data["launch_sha256"] != row["launch_sha256"]
            or data["source_parent"] != row["parent"] or data["variant"] != row["variant"]
            or any(receipt[k] != data[k] for k in ("step", "simulation_time_s", "observation_sha256"))
            or any(digest(folder/f) != data[k+"_sha256"] for k, f in (
                ("reference", "reference.npz"), ("boundary", "boundary.npz"), ("receipt", "receipt.json")))):
        raise ValueError("Changed bridge slot, boundary or reference")


def verify_selection(destination, expected_sha256):
    """Verify standalone sealed copies against an independently retained selection digest."""
    root = Path(destination).absolute()
    path = root/"selection.json"
    if (root.resolve() != root or root.stat().st_mode & 0o227 or path.is_symlink() or not path.is_file()
            or path.stat().st_mode & 0o337 or path.stat().st_nlink != 1 or digest(path) != expected_sha256):
        raise ValueError("Untrusted bridge selection")
    data = wrist_verify._read(path)
    if (data != _decision(data["cases"])
            or {p.name for p in root.iterdir()} != {"selection.json", *data["selected"]}):
        raise ValueError("Selection or inventory changed")
    for row in data["cases"]:
        if row["run"] in data["selected"]:
            _check(root/row["run"], data["stage"], row)
    return dict(data, selection_sha256=expected_sha256)


def promote(cases, destination):
    """Check two to four closed jobs, then export the newest qualifying pair once."""
    cases = list(cases)
    if not 2 <= len(cases) <= 4:
        raise ValueError("Expected two to four bridge outcomes")
    result = _decision([_case(*pair) for pair in cases])
    root = Path(destination).absolute()
    if root.resolve() != root:
        raise ValueError("Unsafe selection path")
    root.mkdir(mode=0o700)
    # A failed copy never gets a selection manifest. Never reuse a partial export.
    for row, (run, _) in zip(result["cases"], cases):
        if row["run"] not in result["selected"]:
            continue
        source = Path(run)/"milestones"/result["stage"]
        folder = root/row["run"]
        folder.mkdir(mode=0o700)
        for key in FILES:
            shutil.copyfile(source/key, folder/key, follow_symlinks=False)
            (folder/key).chmod(0o440, follow_symlinks=False)
        folder.chmod(0o550)
        _check(folder, result["stage"], row)
    path = root/"selection.json"
    with path.open("xb") as stream:
        stream.write(approach_sim._encoded(result))
    path.chmod(0o440)
    root.chmod(0o550)
    return verify_selection(root, digest(path))
