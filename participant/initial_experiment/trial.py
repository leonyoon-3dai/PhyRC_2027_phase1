"""Run one fixed-horizon local stage on clean CP3 with a frozen VLA bundle or an Astra actor."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--official", type=Path, required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--stage", type=int, choices=[1, 2, 3, 5, 6], required=True)
    p.add_argument("--condition", choices=["A", "B"], required=True)
    p.add_argument("--model", choices=["pi05", "smolvla", "astra"], required=True)
    p.add_argument("--bundle", type=Path, help="Frozen VLA bundle, copied to official research staging")
    p.add_argument("--examples", type=Path, help="Reviewed Astra training examples")
    p.add_argument("--prefix", type=Path, help="Reviewed public action prefix for this seed/stage")
    p.add_argument("--collect-family", help="Opt in to post-diagnosis training data collection")
    p.add_argument("--training-prefix-review", type=Path, help="Approved start and source capture for a training prefix")
    p.add_argument("--diagnosis", type=Path, help="Round A development diagnosis for this training collection")
    p.add_argument("--image", default="phyrc-2027:isaac-6.0.1")
    args = p.parse_args()
    if ((args.model == "astra") != bool(args.examples) or (args.model != "astra") != bool(args.bundle)
            or (args.stage != 1) != bool(args.prefix)):
        p.error("select the matching policy assets and a verified action prefix for stages 2,3,5,6")
    from participant.initial_experiment.training_capture import ACTOR_CONFIG, collection_plan, finish_capture
    try:
        collection = collection_plan(args)
    except (ValueError, OSError, KeyError) as e:
        p.error(str(e))
    official = args.official.resolve()
    def git(*cmd):
        return subprocess.check_output(["git", "-C", str(official), *cmd], text=True).strip()
    if git("rev-parse", "HEAD") != CP3 or git("status", "--porcelain", "--untracked-files=no"):
        p.error("use a clean official CP3 checkout")
    ident = uuid4().hex[:12]
    run = f"initial_{args.condition}_{args.model}_t{args.stage}_s{args.seed}_{ident}"
    entry = official / "participant" / run
    lane = "initial-collection" if collection else "initial-runs"
    paths = official / "output" / lane / run
    entry.mkdir(parents=True)
    paths.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Isaac runs as UID 1234 in the operator's group. It needs traversal even under umask 077.
    paths.parent.chmod(paths.parent.stat().st_mode | 0o010)
    paths.mkdir()
    paths.chmod(0o770)
    runner = entry / "eval_isaac.py"
    shutil.copyfile(HERE.parent / "table_pickup_pilot/eval_isaac.py", runner)
    gate_files = []
    if args.stage in (2, 3):
        for source in (HERE / "probe_starts.py", HERE.parent / "table_pickup_pilot/eval_visibility.py"):
            destination = entry / source.name
            shutil.copyfile(source, destination)
            gate_files.append(destination)
    inside = Path("/project/participant") / run
    mount = Path("/output") / lane / run
    text = json.loads((HERE / "stage_instructions.json").read_bytes())[str(args.stage)]
    cmd = ["./run.sh", "python", str(inside / runner.name), "--bundle", str(inside / "bundle"),
           "--output", str(mount / "result"), "--steps", "1200", "--seed", str(args.seed),
           "--instruction", text, "--stage", str(args.stage)]
    if args.prefix:
        shutil.copyfile(args.prefix, entry / "prefix.npy")
        cmd.extend(["--prefix", str(inside / "prefix.npy")])
    if collection:
        collection["source"] = run
        (entry / "training-origin.json").write_text(json.dumps(collection))
        cmd.extend(["--training-origin", str(inside / "training-origin.json")])
        if args.prefix:
            shutil.copyfile(entry / "prefix.npy", paths / "replayed-prefix.npy")
    actor = None
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("PHYRC_", "STRETCH4_", "HUMAN_", "BOX_", "ROBOT_", "ROBOT1_", "ROBOT2_", "GARMENT_X_OFFSETS"))}
    env["PHYRC_IMAGE"] = args.image
    bundle = entry / "bundle"
    if args.bundle:
        shutil.copytree(args.bundle, bundle)
    else:
        bundle.mkdir()
        shutil.copyfile(HERE / "bridge_policy.py", bundle / "policy.py")
        (bundle / "bridge.json").write_text(json.dumps({"mailbox": str(mount / "mailbox")}))
        box = paths / "mailbox"
        box.mkdir()
        box.chmod(0o770)
    for file in [entry, *entry.rglob("*")]:
        file.chmod(file.stat().st_mode | (0o050 if file.is_dir() else 0o040))
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = {str(path.relative_to(bundle)): digest(path) for path in sorted(bundle.rglob("*")) if path.is_file()}
    actor_fields = {}
    if args.examples:
        actor_fields = dict(requested_model=ACTOR_CONFIG["model"], effort=ACTOR_CONFIG["effort"],
                            cli_version=ACTOR_CONFIG["cli_version"], harness_sha256=digest(HERE / "astra.py"))
    (paths / "launch.json").write_text(json.dumps(dict(run=run, seed=args.seed, stage=args.stage,
        purpose="training_collection" if collection else "evaluation",
        condition=args.condition, model=args.model, instruction=text, steps=1200, cp3=CP3, command=cmd,
        image_id=subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", args.image], text=True).strip(),
        runner_sha256=digest(runner), start_gate_sha256={p.name: digest(p) for p in gate_files}, bundle_files=manifest, prefix_sha256=digest(args.prefix) if args.prefix else None,
        examples_sha256=digest(args.examples) if args.examples else None, **actor_fields), indent=2))
    print(paths, flush=True)
    try:
        if args.examples:
            actor = subprocess.Popen([sys.executable, "-m", "participant.initial_experiment.astra",
                "--mailbox", str(box), "--private", str(paths / "private"), "--examples", str(args.examples.resolve()),
                "--stage", str(args.stage)], cwd=ROOT)
        with (paths / "sim.log").open("w") as log:
            subprocess.run(cmd, cwd=official, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        if actor and actor.wait(timeout=60):
            raise RuntimeError("Astra controller failed")
        if collection:
            replay = json.loads((paths / "result/timing.json").read_bytes())["prefix_steps"]
            qc = finish_capture(paths, collection, 1200, replay)
            print(f"Training capture validated: {qc['validated_transitions']} new transitions", flush=True)
    finally:
        if actor and actor.poll() is None:
            actor.terminate()
            actor.wait(timeout=30)


if __name__ == "__main__":
    main()
