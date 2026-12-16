"""Run or verify a single fixed 18207 policy comparison.

--official is always the full-trial and parent tree. --peer-official is always
the practice tree. Verification only reads the copied run and release inputs.
"""
import argparse
from dataclasses import dataclass
import fcntl
import json
import math
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import approach_host, approach_publish, approach_sim, check_zip, measured_package
from . import offline_publish, offline_trial, wrist_verify
from .check_zip import digest


# Pin the parent launch, opaque receipt and public calibration independently.
PARENTS = {
    "r12": dict(parent="dev18207_1e00441e8c8b", parent_step=884,
                parent_launch_sha256="142a4139168b06e3529380d6a43ddd839c4e4a9e410951272a3cedc765cd3aac",
                receipt_sha256="037a32edbacb803bc9aa1b62050947cb6ba9279797f6014d33b7d03f49e76b31",
                reference_sha256="22d403b4693b0c98dc6a68a32fe9d3025daab313e66d2d0351a4c9174f80c45e"),
    "r13": dict(parent="dev18207_c35e72c44632", parent_step=904,
                parent_launch_sha256="6e4021afd810f7012d51f3c79e8508006b375da50dbadd7193010da82415324f",
                receipt_sha256="b81159984d8ca12c6d3b74e7722c286eba0ac71f6af3acee382e82eb8b749347",
                reference_sha256="2f0a899c85d293a88f02b09405bddc198e18353f900551a5e0fe0f63c9bb4d8b"),
    "r70": dict(parent="dev18207_56ad4fbf4e27", parent_step=420,
                parent_launch_sha256="b5a8720c637d06e6222bf0d1c9670023e4bf83a1a5ff2de94c63babf04202eac",
                receipt_sha256="6d8226eb004366a67747f1ba551cb32364e21e3cbb083a53206ecdc26ec97664",
                reference_sha256="22d403b4693b0c98dc6a68a32fe9d3025daab313e66d2d0351a4c9174f80c45e"),
}
LABELS = dict(geometry="RGB-D", mlp="RGB-D + MLP", act="RGB-D + ACT", smol="RGB-D + SmolVLA")


@dataclass(frozen=True)
class Comparison:
    ordinal: int
    model: str
    variant: str
    code: str
    checkpoint: Path | None = None

    def __post_init__(self):
        if (type(self.ordinal) is not int or self.ordinal < 14 or self.model not in measured_package.MODELS
                or self.variant not in approach_sim.MEASURED or not re.fullmatch("[a-f0-9]{40}", self.code)
                or self.ordinal < 18 and (self.variant != "measured" or
                                         self.model != measured_package.MODELS[self.ordinal-14])):
            raise ValueError("Invalid fixed comparison release, variant or revision")

    @property
    def chunk(self):
        return self.model if self.model in ("act", "smol") else None

    @property
    def image(self):
        return offline_trial.CHUNK_IMAGE if self.chunk else check_zip.BASE

    def metadata(self):
        return dict(ordinal=self.ordinal, model=self.model, variant=self.variant, code=self.code,
                    comparison_sha256=digest(Path(__file__)))

    def rebuild(self, dest, candidate):
        sha = measured_package.build(dest, self.model, self.checkpoint, self.variant)
        if sha != digest(candidate):
            raise ValueError("Comparison ZIP differs from frozen sources or weights")
        return sha

    def check_ledgers(self, trees, sha, parent=None):
        """Under both reservation locks bind one ordinal to one policy across lanes."""
        for tree in trees:
            for dirname, pattern in (("output/score-first", "dev18207_*"), (approach_host.RUNS, "approach-*")):
                for path in (tree/dirname).glob(pattern+"/launch.json"):
                    prior = wrist_verify._read(path)
                    if prior.get("ordinal") == self.ordinal:
                        if (prior["zip_sha256"] != sha or prior.get("parent") == parent
                                or any(prior.get(k) != v for k, v in self.metadata().items())):
                            raise FileExistsError(f"Comparison ID already bound at {path.parent}")
                    elif prior.get("zip_sha256") == sha:
                        raise FileExistsError(f"Candidate already bound at {path.parent}")


def carry_parent(variant):
    """The two lanes share camera calibration, but only B restores the left milestone."""
    return "r70" if measured_package.CARRY.index(variant) % 2 else "r12"


def validate(launch, *, practice):
    """No simulator or parent copy is required to verify the frozen identities."""
    comparison = Comparison(*(launch[k] for k in ("ordinal", "model", "variant", "code")))
    if "local_sleeve_diagnostic" in launch and (launch["local_sleeve_diagnostic"] is not True
            or not practice or comparison.variant not in approach_sim.CARRY):
        raise ValueError("Local diagnostic cannot be attached to this launch")
    if (launch.get("image") != comparison.image or not launch.get("image_id")
            or launch.get("comparison_sha256") != digest(Path(__file__))):
        raise ValueError("Comparison source or image mismatch")
    if comparison.variant in measured_package.TWIN:
        if (not practice or comparison.model != "mlp"
                or any(launch.get(k) != v for k, v in PARENTS["r12"].items())):
            raise ValueError("Matched practice requires the verified R12 parent")
    if comparison.variant in measured_package.CARRY:
        parent = PARENTS[carry_parent(comparison.variant)]
        if (not practice or comparison.model != "mlp"
                or any(launch.get(k) != value for k, value in parent.items())):
            raise ValueError("Unexpected release or pose for elbow practice")
    elif launch.get("parent") == PARENTS["r70"]["parent"]:
        raise ValueError("Left milestone is reserved for elbow practice")
    if practice:
        if (launch.get("kind") != "before-entry" or launch.get("steps") != approach_sim.FIXED
                or not any(all(launch.get(k) == v for k, v in row.items()) for row in PARENTS.values())
                or launch.get("launcher_sha256") != digest(Path(approach_host.__file__))
                or launch.get("command") != approach_host._command(launch["run"])
                or any(launch["files"].get(name) != digest(source) for name, source in approach_host.RUNNERS.items())):
            raise ValueError("Unexpected comparison practice, parent or runner")
    elif (launch.get("seed") != 18207 or launch.get("steps") != offline_trial.REVIEW
          or launch.get("chunk") != comparison.chunk or launch.get("review_wrists")
          or launch.get("launcher_sha256") != digest(Path(offline_trial.__file__))
          or launch.get("runner_sha256") != digest(offline_trial.RUNNER)):
        raise ValueError("Unexpected comparison full trial")
    return comparison


def evidence(run):
    """Seal the launch and the two policy records that encode applied corrections and latency."""
    return dict(launch_sha256=digest(run/"launch.json"), log_sha256=digest(run/"sim.log"),
                actions_sha256=digest(run/"result/actions.npz"))


def activity(log, model, steps):
    """Count fresh inferences, admitted commands and effective changes separately."""
    windows, phases = {}, {}
    previous = -1
    with log.open("rb") as stream:
        for line in stream:
            label, _, data = line.partition(b" ")
            if label == b"WristEvidence":
                event = json.loads(data, object_pairs_hook=offline_trial._unique)
                if "boundary" in event["event"].split("+"):
                    step = event["steps"]
                    if step in windows or step not in (1200, 1800) or step > steps:
                        raise ValueError("Unexpected wrist evidence boundary")
                    windows[step] = event
            if label != b"WristCorrection":
                continue
            event = json.loads(data, object_pairs_hook=offline_trial._unique)
            step, phase = event["step"], event["phase"]
            if (model == "geometry" or event["kind"] != model or type(step) is not int
                    or not previous < step < steps or not isinstance(phase, str) or not phase
                    or not math.isfinite(event["change"]) or not 0 <= event["change"] <= 2
                    or any(type(event[key]) is not bool for key in ("called", "applied", "used"))
                    or event["used"] and not event["applied"]):
                raise ValueError("Invalid wrist correction log")
            previous = step
            counts = phases.setdefault(phase, dict(called=0, applied=0, used=0))
            for key in counts:
                counts[key] += int(event[key])
    if list(windows) != [n for n in (1200, 1800) if n <= steps]:
        raise ValueError("Missing wrist evidence boundary")
    return dict(wrist=windows, corrections=phases)


def verify(run, candidate, comparison):
    launch = wrist_verify._read(run/"launch.json")
    practice = launch.get("purpose") == "development-approach"
    validate(launch, practice=practice)
    if any(launch.get(k) != v for k, v in comparison.metadata().items()):
        raise ValueError("Requested release differs from the launch")
    trial = wrist_verify._read(run/"trial.json")
    if any(trial.get(k) != v for k, v in evidence(run).items()):
        raise ValueError("Changed comparison launch, inference trace or log")
    with TemporaryDirectory() as tmp:
        expected = Path(tmp)/"expected.zip"
        sha = comparison.rebuild(expected, candidate)
        files = launch["files"]
        if practice:
            files = {k.removeprefix("bundle/"): v for k, v in files.items() if k.startswith("bundle/")}
        offline_publish._match_zip(expected, sha, candidate, dict(launch, files=files))
    if practice:
        completion = approach_host._completion(run)
        if completion["status"] != "complete":
            raise ValueError("Practice reset rejected, no comparison result")
        if launch.get("local_sleeve_diagnostic"):
            from .approach_score import audit
            if wrist_verify._read(run/"sleeve-score.json") != audit(run):
                raise ValueError("Restored sleeve diagnostic changed")
        approach_publish._row(run)
    else:
        offline_publish.check_run(run, launch)
    extra = {}
    if practice and comparison.variant in measured_package.BRIDGE:
        extra["milestones"] = approach_sim.verify_milestones(run, approach_host.wrist_slot, approach_host.pilot)
    return dict(**extra, run=run.name, ordinal=comparison.ordinal, model=comparison.model, variant=comparison.variant,
                steps=launch["steps"], zip_sha256=sha, practice=practice, verified=True,
                **activity(run/"sim.log", comparison.model, launch["steps"]))


def practice_root(mode, variant, local_parent):
    """Select the execution tree independently of the saved pose for the matched trials."""
    if variant in measured_package.CARRY:
        if local_parent or mode != carry_parent(variant):
            raise ValueError("Expected designated R12 or R70 source for elbow practice")
        return mode == "r70"
    if mode == "r70":
        raise ValueError("R70 is only a source for elbow practice")
    if variant in measured_package.TWIN:
        if mode != "r12":
            raise ValueError("Matched practice requires the verified R12 parent")
        return local_parent
    if local_parent:
        raise ValueError("An explicit local parent is reserved for matched R12 practice")
    return mode == "r13" and variant in measured_package.BRIDGE


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-sleeve-diagnostic", action="store_true",
                        help="Record a separate local CP3 session during restored elbow practice")
    parser.add_argument("--local-parent", action="store_true", help="Run matched R12 on the parent tree")
    parser.add_argument("mode", choices=("full", *PARENTS, "verify"))
    parser.add_argument("--official", type=Path)
    parser.add_argument("--peer-official", type=Path)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--code", required=True)
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--model", choices=measured_package.MODELS, required=True)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--variant", choices=measured_package.VARIANTS, default="measured")
    args = parser.parse_args(argv)
    plan = Comparison(args.version, args.model, args.variant, args.code, args.checkpoint)
    if args.local_sleeve_diagnostic and (args.mode not in ("r12", "r70") or plan.variant not in approach_sim.CARRY):
        parser.error("Local diagnostics are only for restored elbow trials")
    if args.mode == "verify":
        if not args.run or args.official or args.peer_official or args.local_parent:
            parser.error("Verification requires --run only, without official trees")
        print(json.dumps(verify(args.run.resolve(strict=True), args.zip, plan)))
        return
    if args.run or not args.official or not args.peer_official:
        parser.error("Launch requires --official and --peer-official, without --run")
    primary, secondary = (p.resolve(strict=True) for p in (args.official, args.peer_official))
    if ((primary/"output").samefile(secondary/"output")
            or any(key.startswith(check_zip.OVERRIDES) for key in os.environ)):
        raise ValueError("Expected independent official trees and no simulator overrides")
    local_parent = practice_root(args.mode, args.variant, args.local_parent)
    root = primary if args.mode == "full" or local_parent else secondary
    check_zip.check_source(root)
    with (root/"output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.mode == "full":
            run, command = offline_trial.reserve(root, secondary, args.zip, 18207,
                                                 steps=offline_trial.REVIEW, comparison=plan)
            offline_trial.execute(root, run, command, chunk=plan.chunk)
        else:
            # For B, reserve verifies the base calibration at R12 and
            # obtains the separate R70 receipt and boundary from its own run.
            base = "r12" if args.mode == "r70" else args.mode
            parent = primary/"output/score-first"/PARENTS[base]["parent"]
            run = approach_host.reserve(root, parent, "before-entry", plan.variant, args.zip, plan.code,
                                        comparison=plan,
                                        reservation_peer=secondary if local_parent else None,
                                        local_sleeve_diagnostic=args.local_sleeve_diagnostic)
            print(run, flush=True)
            report = approach_host.execute(root, run)
            if args.local_sleeve_diagnostic:
                from .approach_score import audit
                offline_trial.write(run/"sleeve-score.json", audit(run))
            print(json.dumps(dict(status=report["status"], steps=report["steps"])), flush=True)
            if report["status"] != "complete":
                raise ValueError("Rejected practice reset, no actions dispatched")


if __name__ == "__main__":
    main()
