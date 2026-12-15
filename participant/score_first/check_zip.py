"""Check a reviewed local candidate ZIP in a fresh official checkout. Never uploads.

python -m participant.score_first.check_zip smoke --zip candidate.zip --check ~/phyrc-check-01
python -m participant.score_first.check_zip dev --check ~/phyrc-check-01
python -m participant.score_first.check_zip validation --check ~/phyrc-check-01
"""

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import stat
import subprocess
import time
from uuid import uuid4
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from participant.initial_experiment.clean_host import CP3, PRIMARY


ORIGIN = "https://github.com/rirolab/PhyRC_2027_Challenge.git"
BASE = "phyrc-2027:isaac-6.0.1"
# Development pilots at 20 Hz. Official ZIP checks below keep their own limits.
V9_STEPS = (1200, 1800, 2400, 3000)
STAGES = {
    "smoke": (10, [42], None),
    "dev": (900, [42], "smoke"),
    "validation": (900, [80131, 92821], "dev"),
}
OVERRIDES = ("STRETCH4_", "HUMAN_", "BOX_", "ROBOT_", "ROBOT1_", "ROBOT2_",
             "GARMENT_X_OFFSETS", "PHYRC_IMAGE", "PHYRC_STUDY_")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def capture(cwd, *args):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def check_source(root):
    if (capture(root, "git", "rev-parse", "HEAD") != CP3
            or capture(root, "git", "status", "--porcelain", "--untracked-files=no")):
        raise ValueError("Expected the clean official CP3 commit")


def extract(archive, dest):
    with ZipFile(archive) as z:
        seen = set()
        for entry in z.infolist():
            name = entry.filename.rstrip("/")
            path = Path(name)
            if (not name or path.is_absolute() or ".." in path.parts or str(path) != name
                    or "\\" in name or name in seen or stat.S_ISLNK(entry.external_attr >> 16)):
                raise ValueError(f"Unsafe or repeated ZIP entry {name!r}")
            seen.add(name)
        if "policy.py" not in seen or not z.getinfo("policy.py").file_size:
            raise ValueError("Expected a nonempty policy.py at ZIP root")
        z.extractall(dest)
    subprocess.run(["chmod", "-R", "g+rX", dest], check=True)
    dockerfile = dest / "Dockerfile"
    if dockerfile.exists():
        lines = dockerfile.read_text().splitlines()
        if not lines or lines[0].strip() != f"FROM {BASE}":
            raise ValueError("Unexpected Docker base image")


def candidate(root, image):
    directory = root / "participant"
    files = {p.relative_to(directory).as_posix(): digest(p)
             for p in sorted(directory.rglob("*")) if p.is_file()}
    checkpoints = [f for f in files if "/" not in f and f.startswith("checkpoint.")]
    if len(checkpoints) > 1:
        raise ValueError("More than one checkpoint.* at ZIP root")
    checkpoint = next(iter(checkpoints), None)
    return dict(files=files, image=image, checkpoint=checkpoint,
                image_id=capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", image))


def prepare(root, archive, log):
    def run(*args):
        subprocess.run(args, cwd=root, check=True, stdout=log, stderr=subprocess.STDOUT,
                       env=dict(os.environ, GIT_LFS_SKIP_SMUDGE="1"))

    root.mkdir(mode=0o750)
    run("git", "init", "-q")
    run("git", "remote", "add", "origin", ORIGIN)
    run("git", "fetch", "--depth=1", "origin", CP3)
    run("git", "checkout", "--detach", CP3)
    check_source(root)
    # Reuse only locked downloaded assets. Official prepare checks the hashes again.
    for asset in read(root / "config/assets.lock.json")["assets"]:
        name = asset["path"]
        if name.startswith("assets/downloads/") and (PRIMARY / name).is_file():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PRIMARY / name, root / name)
    run("./run.sh", "prepare")
    extract(archive, root / "participant")
    image = BASE
    if (root / "participant/Dockerfile").exists():
        image = f"phyrc-check-{uuid4().hex[:12]}:cp3"
        run("docker", "build", "-t", image, "participant")
    return image


def summarize(root, stage, bundle):
    """Re-score the measurements with CP3, then match each live result by seed."""
    folder = root / "output/evaluation" / stage
    scores_file, = folder.glob("summary_*/scores.json")
    measurements = scores_file.with_name("measurements.json")
    scores = read(scores_file)
    files = bundle["files"]
    metadata = dict(mode="policy", zero_policy=False, profile="actor_rgbd",
                    policy_sha256=files["policy.py"], checkpoint_sha256=files.get(bundle["checkpoint"]))
    if scores.pop("run_metadata") != metadata or scores["schema_version"] != "phase1-scores-v9":
        raise ValueError("Wrong evaluator or candidate")
    scorer = runpy.run_path(str(root / "src/PhyRC_Sim/Policy/evaluation.py"))
    if scores != scorer["evaluate_submissions"](read(measurements)):
        raise ValueError("Official scores disagree with measurements")
    submission, = scores["submissions"]
    seeds = STAGES[stage][1]
    if [row["seed"] for row in submission["episodes"]] != seeds:
        raise ValueError("Unexpected seeds")
    live = {}
    for path in folder.glob("episodes/*/result.json"):
        record = read(path)
        meta = record["metadata"]
        seed = meta["seed"]
        if (record["valid"] is not True or record["reason"] != "policy_horizon"
                or meta["source_commit"] != CP3 or seed in live
                or any(meta[key] != val for key, val in metadata.items())):
            raise ValueError(f"Invalid or duplicate episode {path}")
        live[seed] = record["result"]
    if set(live) != set(seeds):
        raise ValueError("Missing or extra live episode")
    fields = ("raw_points", "score_items", "score_status", "success", "success_evaluated",
              "final_score", "elapsed_episode_time_s", "sample_count", "milestone_times_s")
    rows = []
    for row in submission["episodes"]:
        seed = row["seed"]
        if any(live[seed][key] != row[key] for key in fields):
            raise ValueError(f"Live score disagreement for seed {seed}")
        rows.append(dict(seed=seed, valid=True, ranking_score=row["ranking_score"],
                         **{key: row[key] for key in fields}))
    return dict(episodes=rows, mean_raw_points=submission["mean_raw_points"],
                mean_points_per_s=submission["final_score"], scores=str(scores_file),
                scores_sha256=digest(scores_file), measurements_sha256=digest(measurements))


def evaluate(root, stage, bundle, log, report):
    budget, seeds, _ = STAGES[stage]
    command = ["./run.sh", "python", "/scripts/evaluate_policy.py",
               "--policy", "/project/participant/policy.py"]
    if bundle["checkpoint"]:
        command.extend(["--checkpoint", "/project/participant/" + bundle["checkpoint"]])
    command.extend(["--seeds", *map(str, seeds), "--seconds", str(budget),
                    "--output", f"/output/evaluation/{stage}"])
    gpu_file = root.parent / f"{stage}.gpu.csv"
    report.update(command=command, gpu_csv=str(gpu_file), gpu_peak_mib=None)
    started = time.monotonic()
    with gpu_file.open("x") as gpu:
        monitor = subprocess.Popen(["stdbuf", "-oL", "nvidia-smi", "--query-gpu=timestamp,name,memory.used",
                                    "--format=csv,noheader,nounits", "-l", "1"], stdout=gpu)
        try:
            subprocess.run(command, cwd=root, check=True, stdout=log, stderr=subprocess.STDOUT,
                           env=dict(os.environ, PHYRC_IMAGE=bundle["image"]))
        finally:
            report["evaluation_wall_s"] = time.monotonic() - started
            monitor.terminate()
            monitor.wait()
            samples = [line.rsplit(",", 1) for line in gpu_file.read_text().splitlines()]
            report["gpu_peak_mib"] = max((int(v[-1]) for v in samples if v[-1].strip().isdigit()),
                                          default=None)


def run_stage(stage, check, archive):
    if any(key.startswith(OVERRIDES) for key in os.environ):
        raise ValueError("Use a clean shell without simulator overrides")
    root = check / "cp3"
    previous = STAGES[stage][2]
    if previous:
        prior = read(check / f"{previous}.json")
        if prior["stage"] != previous or prior["valid"] is not True:
            raise ValueError(f"Run a valid {previous} first")
        archive = Path(prior["zip"])
        image = prior["bundle"]["image"]
    else:
        check.mkdir(mode=0o750)
    if (root / "output/evaluation" / stage).exists() or (check / f"{stage}.json").exists():
        raise FileExistsError(f"Refusing to repeat {stage}")
    report = dict(valid=False, stage=stage, cp3=CP3, zip=str(archive), zip_sha256=digest(archive),
                  started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat())
    start = time.monotonic()
    with (check / f"{stage}.log").open("xb") as log:
        try:
            if not previous:
                image = prepare(root, archive, log)
                if digest(archive) != report["zip_sha256"]:
                    raise ValueError("Candidate ZIP changed during preparation")
            check_source(root)
            bundle = candidate(root, image)
            report["bundle"] = bundle
            if previous and (report["zip_sha256"] != prior["zip_sha256"] or bundle != prior["bundle"]):
                raise ValueError("ZIP, participant files or Docker image changed")
            evaluate(root, stage, bundle, log, report)
            report.update(summarize(root, stage, bundle))
            report["valid"] = True
        except BaseException as exc:
            report["error"] = repr(exc)
            raise
        finally:
            report["wall_s"] = time.monotonic() - start
            with (check / f"{stage}.json").open("x") as file:
                json.dump(report, file, indent=2, allow_nan=False)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--check", required=True, type=Path, help="New directory for smoke, reuse for later stages")
    parser.add_argument("--zip", type=Path, help="Reviewed ZIP file for smoke")
    args = parser.parse_args()
    if (args.stage == "smoke") != (args.zip is not None):
        parser.error("Pass --zip only and always with smoke")
    os.umask(0o027)
    print(json.dumps(run_stage(args.stage, args.check.resolve(), args.zip and args.zip.resolve()), indent=2))


if __name__ == "__main__":
    main()
