"""Select an unused wrist practice on the secondary CP3 checkout.

A manifest authorizes development parents, never individual simulator commands.
Only the primary runner can create a reference. It renames the file after
closing it. A live parent trace must never be opened for selection.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import random
import re
import time

import numpy as np

from . import approach_host, approach_sim, check_zip, offline_trial, policy, transfer, wrist_slot
from .approach_start import rim


def geometry(data):
    """Group sources by approach geometry using just the captured public view."""
    obs = {key: data[key][-1] for key in ("rgb", "depth", "depth_valid", "base_pose_world", "grasp_pose_base")}
    jaws = transfer.grasp_positions(obs, policy)
    delta = jaws[1]-jaws[0]
    _, band = rim(obs, jaws)
    return (round(float(np.linalg.norm(delta))/.025), round(float(delta[2])/.040),
            None if band is None else round(float(band[2])/.030))


def choose(pool, history, rng, *, retain=False):
    """Prefer untried origins and underrepresented geometries. Exclude bad resets."""
    used = {(r["receipt"], r["variant"]) for r in history}
    rejected = {r["receipt"] for r in history if r["status"] == "rejected"}
    counts = Counter(r["parent"] for r in history)
    groups = Counter(tuple(r["geometry"]) for r in history)
    by_slot = Counter(r["receipt"] for r in history)
    choices = []
    for s in pool:
        if s["receipt"] in rejected or retain and s["kind"] != "before-entry":
            continue
        # The first trial at a new pre-entry state changes the approach path,
        # not merely a speed. Other variations isolate height, width and rise.
        if retain:
            variants = approach_sim.RETENTION
        else:
            variants = (["alternate", "lower", "wide", "slower"] if s["kind"] == "before-entry"
                        else ["alternate", "wide"])
        new = [v for v in variants if (s["receipt"], v) not in used]
        if not new:
            continue
        score = (s["kind"] != "before-entry", counts[s["parent"]],
                 groups[tuple(s["geometry"])], by_slot[s["receipt"]])
        if retain:
            score = (variants.index(new[0]), *score)
        choices.append((score, s, new))
    if not choices:
        return None
    best = min(c[0] for c in choices)
    _, source, variants = rng.choice([c for c in choices if c[0] == best])
    variant = variants[0] if retain or "alternate" in variants else rng.choice(variants)
    return dict(source, variant=variant)


def discover(primary, manifest, cache, *, retain=False):
    sources = []
    waiting = False
    for row in manifest:
        name = row["parent"]
        if not re.fullmatch(r"dev18207_[0-9a-f]{12}", name):
            raise ValueError("Development 18207 only")
        folder = primary/"output/score-first"/name
        launch = check_zip.read(folder/"launch.json")
        offline_trial.validate_launch(folder, launch)
        candidate = Path(row["candidate"])
        if (launch["zip_sha256"] != check_zip.digest(candidate) or "--save-approach" not in launch["command"]
                or check_zip.digest(folder/"launch.json") != row["launch_sha256"]):
            raise ValueError("Unexpected practice parent")
        # Prefer the hand-adjacent slot. Do not consume the turn fallback
        # during the short window before the primary reaches the second pose.
        complete = (folder/"trial.json").is_file()
        if not (folder/"before-entry.npz").is_file() and not complete:
            waiting = True
            continue
        for kind in (("before-entry",) if retain else approach_host.KINDS):
            path = folder/(kind+".npz")
            if not path.is_file():
                continue
            if path not in cache:
                slot = folder/kind
                receipt = wrist_slot.verify_slot(slot/"slot_wrist.npz", parent=name)
                with np.load(path, allow_pickle=False) as data:
                    group = geometry(data)
                cache[path] = dict(parent=name, kind=kind, receipt=check_zip.digest(slot/"receipt.json"),
                                   parent_step=receipt["step"], geometry=list(group), candidate=str(candidate))
            sources.append(cache[path])
    return sources, waiting


def ledger(root):
    records = []
    for launch_file in (root/approach_host.RUNS).glob("approach-*/launch.json"):
        run = launch_file.parent
        launch = check_zip.read(launch_file)
        if launch.get("purpose") != "development-approach":
            raise ValueError("Unexpected practice ledger")
        selection = check_zip.read(run/"selection.json") if (run/"selection.json").is_file() else {}
        result = check_zip.read(run/"trial.json") if (run/"trial.json").is_file() else {}
        records.append(dict(parent=launch["parent"], receipt=launch["receipt_sha256"],
                            variant=launch["variant"], geometry=selection.get("geometry", []),
                            status=result.get("status", "reserved")))
    return records


@contextmanager
def locked(path):
    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary", required=True, type=Path)
    parser.add_argument("--secondary", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--code", required=True)
    parser.add_argument("--retain", action="store_true",
                        help="Only 60–90 s retention practices from before-entry captures")
    args = parser.parse_args()
    if any(k.startswith(check_zip.OVERRIDES) for k in os.environ):
        raise ValueError("Simulator overrides must be absent")
    first, second = [path.resolve(strict=True) for path in (args.primary, args.secondary)]
    if (first/"output").samefile(second/"output") or not re.fullmatch("[0-9a-f]{40}", args.code):
        raise ValueError("Independent CP3 trees and a frozen runner are required")
    check_zip.check_source(first)
    check_zip.check_source(second)
    cache = {}
    with locked(second/"output/approach-queue.lock"):
        print("Watching public approach captures", flush=True)
        while not args.manifest.with_suffix(".pause").exists():
            pool, waiting = discover(first, check_zip.read(args.manifest), cache, retain=args.retain)
            rng = random.SystemRandom()
            choice = choose(pool, ledger(first) + ledger(second), rng, retain=args.retain)
            if choice is None:
                if not waiting:
                    print("No remaining unique conditions", flush=True)
                    break
                time.sleep(6)
                continue
            with locked(second/"output/score-first.lock"):
                parent = first/"output/score-first"/choice["parent"]
                run = approach_host.reserve(second, parent, choice["kind"], choice["variant"],
                                            Path(choice["candidate"]), args.code)
                if check_zip.read(run/"launch.json")["receipt_sha256"] != choice["receipt"]:
                    raise ValueError("Selected receipt changed")
                offline_trial.write(run/"selection.json", dict(
                    time=datetime.now(timezone.utc).isoformat(), eligible_sources=len(pool),
                    **{k: v for k, v in choice.items() if k != "candidate"}))
                print("Starting", run.name, choice["kind"], choice["variant"], flush=True)
                report = approach_host.execute(second, run)
                print("Finished", run.name, report["status"], report["steps"], flush=True)


if __name__ == "__main__":
    main()
