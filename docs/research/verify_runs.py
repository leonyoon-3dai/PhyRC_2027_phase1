#!/usr/bin/env python3
"""Reproduce the Phase 1 report tables with Python 3.9+ and no dependencies.

From the repository root:
    python docs/research/verify_runs.py
    python docs/research/verify_runs.py --selection docs/initial-experiment/selection.json

The ledger covers November 6 through the December 16 submission. October
keyboard trials and the December 24 RSI archive have separate inventories.
This checks public metadata only. It does not replay physics or read HDF5.
"""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


def table(title, header, rows):
    """Print an aligned Markdown table that can also be read in a terminal."""
    lines = [header.split()] + [[str(value) for value in row] for row in rows]
    widths = [max(map(len, col)) for col in zip(*lines)]
    print("\n" + title)
    lines.insert(1, ["-" * width for width in widths])
    for row in lines:
        print("| " + " | ".join(x.ljust(w) for x, w in zip(row, widths)) + " |")


def read_ledger(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    refs = Counter(r["ref"] for r in rows)
    if not refs or "" in refs or max(refs.values()) > 1:
        raise ValueError("Expected one unique, nonempty ref per ledger row")
    print(f"{len(rows)} rows, SHA-256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    groups = defaultdict(list)
    for row in rows:
        groups[row["series"]].append(row)
    summary = []
    for series, batch in groups.items():
        dates = [r["date_kst"] for r in batch]
        summary.append((series, len(batch), min(dates), max(dates)))
    table("Inventory", "Series Rows First_KST Last_KST", summary)
    return groups


def lineage(batch, passed, measure):
    # Some accepted Atlas runs descend through rows with zero transitions.
    # Resolve parent names from the full series, then weight only passed rows.
    lookup = {}
    for row in batch:
        for key in (row["ref"], row["run_id"]):
            if key and lookup.setdefault(key, row) is not row:
                raise ValueError(f"Ambiguous identifier {key}")
    counts, weights = Counter(), Counter()
    for row in passed:
        node, seen = row, set()
        while node["parent_run"]:
            if node["ref"] in seen:
                raise ValueError(f"Cycle at {node['ref']}")
            seen.add(node["ref"])
            node = lookup[node["parent_run"]]
        if node["start"] not in ("fresh", "reset"):
            raise ValueError(f"Unresolved root for {row['ref']}")
        counts[node["ref"]] += 1
        weights[node["ref"]] += int(row[measure])
    if not weights:
        raise ValueError(f"No QC-passed records in {batch[0]['series']}")
    root, weight = weights.most_common(1)[0]
    total = sum(weights.values())
    return (batch[0]["series"], len(counts), root, f"{counts[root]}/{len(passed)}",
            measure, f"{weight}/{total}", f"{weight / total:.1%}")


def captures(groups):
    totals, roots = [], []
    for name in ("E", "Guided", "Pilot", "Atlas", "Studio"):
        batch = groups[name]  # Pilot-retry is a separate inventory category.
        passed = [r for r in batch if r["capture_qc"] == "pass"]
        recorded = sum(int(r["steps"]) for r in passed)
        replay = new = "-"
        measure = "steps"
        if name in ("E", "Guided", "Pilot"):
            measure = "new_steps"
            replay = new = 0
            for row in passed:
                # A slot starts at its parent state without re-executing the prefix.
                prefix = int(row["parent_step"]) if row["start"] == "replay" else 0
                if prefix + int(row["new_steps"]) != int(row["steps"]):
                    raise ValueError(f"Inconsistent transition totals for {row['ref']}")
                replay += prefix
                new += int(row["new_steps"])
        totals.append((name, len(batch), len(passed), recorded, replay, new))
        roots.append(lineage(batch, passed, measure))
    table("Capture QC (transitions from passing rows only)",
          "Series Rows Pass Recorded Replay New", totals)
    print("A dash means new_steps was unavailable. New includes settling.")
    table("Largest lineage by transition count (root included)",
          "Series Roots Root Rows Basis Transitions Share", roots)
    studio = [r for r in groups["Studio"] if r["capture_qc"] == "pass"]
    splits = []
    for label in ("train", "val"):
        steps = [int(r["steps"]) for r in studio if r["method"].endswith("-" + label)]
        splits.append((label, len(steps), sum(steps), f"{max(steps) / sum(steps):.1%}"))
    table("Studio BC split", "Split Episodes Steps Longest_share", splits)


def evaluations(groups):
    demo, policy = groups["CP3-demo"], groups["CP3-policy"]
    cp3 = demo + policy
    starts = sorted({r["start"] for r in cp3})
    table("CP3 by start mode", "Start Demo Policy", [
        (s, sum(r["start"] == s for r in demo), sum(r["start"] == s for r in policy))
        for s in starts
    ])
    seeds = Counter(r["seed"] for r in cp3)
    print("CP3 rows by seed:", dict(seeds.most_common()))
    print("CP3 unscored:", sum(not r["local_raw"] for r in cp3))

    def fresh(rows):
        return [r for r in rows if r["start"] == "fresh"]

    v9 = [r for r in fresh(demo) if r["method"] == "v9"]
    direct = [r for r in v9 if int(r["ref"].split("-")[1]) >= 17]
    s02 = [r for r in fresh(policy) if r["method"] == "s02"]
    tests = []
    for name, rows in (("Atlas", fresh(groups["Atlas"])), ("BC", fresh(groups["BC"])),
                       ("Table", fresh(groups["Table"])), ("CP3", fresh(cp3)),
                       ("V9", v9), ("V9.17+", direct), ("S02", s02)):
        scores = Counter(r["local_raw"] for r in rows)
        sim = sum(float(r["sim_s"]) for r in rows) if all(r["sim_s"] for r in rows) else None
        tests.append((name, len(rows), len({r["seed"] for r in rows if r["seed"]}),
                      scores["0"], scores["5"], round(20 * sim) if sim is not None else "-"))
    table("Fresh local runs (V9 and S02 are CP3 subsets)",
          "Series Rows CSV_seeds Raw_0 Raw_5 Ticks_at_20Hz", tests)


def selection(path):
    """Count half-open source windows using the manifest's own family IDs."""
    windows = json.loads(path.read_text(encoding="utf-8"))["windows"]
    families = {}
    counts = Counter()
    lengths = Counter()
    for item in windows:
        split, family = item["split"], item["family"]
        if families.setdefault(family, split) != split:
            raise ValueError(f"Family {family} crosses splits")
        start, stop = item["interval"]
        if not 0 <= start < stop <= item["source_transitions"]:
            raise ValueError(f"Invalid interval for {item['source']}")
        source = item["source"].split("-")[0]
        counts[split, source] += 1
        lengths[split, source] += stop - start
    table("Pickup experiment A", "Split Source Windows Steps", [
        (s, k, counts[s, k], lengths[s, k]) for s, k in sorted(counts)
    ])
    for split, n in Counter(families.values()).items():
        steps = sum(count for (s, _), count in lengths.items() if s == split)
        print(f"{split}: families={n}, transitions={steps}")


def main():
    default = Path(__file__).resolve().parents[2] / "phase1" / "runs.csv"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", nargs="?", type=Path, default=default)
    parser.add_argument("--selection", type=Path, help="Also audit experiment A windows")
    args = parser.parse_args()
    groups = read_ledger(args.ledger)
    captures(groups)
    evaluations(groups)
    if args.selection:
        selection(args.selection)


if __name__ == "__main__":
    main()
