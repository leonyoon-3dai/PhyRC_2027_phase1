"""Audit the existing-only selection, or restore its pinned private source recordings."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SELECTION = ROOT / "docs/initial-experiment/selection.json"
PRIOR = ROOT / "docs/table-pickup-pilot/media/data-audit.json"


def read(path):
    return json.loads(path.read_bytes())


def summarize(rows):
    result = {}
    for split in ("train", "val"):
        subset = [row for row in rows if row["split"] == split]
        result[f"{split}_sources"] = len({row["source"] for row in subset})
        result[f"{split}_families"] = len({row["family"] for row in subset})
        result[f"{split}_transitions"] = sum(b - a for a, b in (row["interval"] for row in subset))
    return result


def check_selection(plan):
    rows = plan["windows"]
    by_source = {row["source"]: row for row in rows}
    if len(rows) != len(by_source):
        raise ValueError("This selection expects one prefix per source episode")
    family_splits = {}
    for row in rows:
        start, stop = row["interval"]
        if start != 0 or not 0 < stop <= row["source_transitions"]:
            raise ValueError(f"Invalid source prefix for {row['source']}")
        if row["split"] not in {"train", "val"} or not re.fullmatch(r"[a-f0-9]{40}", row["revision"]):
            raise ValueError(f"Unpinned source or unknown split for {row['source']}")
        if not (ROOT / row["evidence"]).is_file():
            raise ValueError(f"Missing selection evidence for {row['source']}")
        family_splits.setdefault(row["family"], set()).add(row["split"])
    if any(len(splits) != 1 for splits in family_splits.values()):
        raise ValueError("A source family crosses dataset splits")
    # The seven previously published windows carry a raw hash and a reviewed split.
    for previous in read(PRIOR)["episodes"]:
        row = by_source[previous["source"]]
        if (row["policy_sha256"], row["revision"], row["split"], row["interval"], row["family"]) != (
            previous["source_policy_sha256"], previous["revision"], previous["split"],
            previous["interval"], previous["group"]
        ):
            raise ValueError(f"Pilot source pin mismatch for {row['source']}")
    train = [row for row in rows if row["split"] == "train"]
    for stage in plan["coverage"]:
        count = sum(stage["task"] in row["tasks"] for row in train)
        if count != stage["selected_source_count"]:
            raise ValueError(f"Source count mismatch for task {stage['task']}")
    if summarize(rows) != plan["summary"]:
        raise ValueError("Published selection totals disagree with source prefixes")


def restore_sources(plan, studio_root, historic_root):
    from huggingface_hub import HfApi
    from participant.first_submission.stage import stage
    from participant.table_pickup_pilot.data_restore import restore

    # The Studio staging routine verifies all six captures and produces its source index.
    os.umask(0o077)
    api = HfApi(token=True)
    studio_index = stage(studio_root, api=api)
    studio_hashes = {row["id"]: row["policy_sha256"] for row in studio_index["episodes"]}
    historic_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for row in plan["windows"]:
        if row["source"].startswith("studio-"):
            actual_hash = studio_hashes[row["family"]]
        else:
            entry = (row["source"], row["repo"], row["revision"], row["archive_path"])
            restore(historic_root, api, entry)
            raw = historic_root / row["source"]
            qc = read(raw / "qc.json")
            actual_hash = qc["sha256"]["policy.hdf5"]
            if qc["validated_transitions"] != row["source_transitions"]:
                raise ValueError(f"Unexpected original episode length for {row['source']}")
        if row.get("policy_sha256") and actual_hash != row["policy_sha256"]:
            raise ValueError(f"Restored source differs from selection pin for {row['source']}")


def prepare_probe_prefixes(output):
    """Re-create the exact private action fixtures documented in start-states.json."""
    import h5py
    import numpy as np
    from huggingface_hub import HfApi
    from participant.table_pickup_pilot.data_restore import ATLAS, restore

    os.umask(0o077)
    public = read(SELECTION.parent / "start-states.json")
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    sources = output / "sources"
    sources.mkdir(exist_ok=True, mode=0o700)
    api = HfApi(token=True)
    rows = []
    checked_sources = set()
    for trial in public["atlas_cp3_probes"]:
        name = trial["source"]
        if not re.fullmatch(r"atlas-demo[0-9]{4}-a[0-9]{2}", name):
            raise ValueError("Unexpected historical source name")
        if name not in checked_sources:
            restore(sources, api, (name, ATLAS, trial["source_revision"], f"runs/{name}/capture.tar.gz"))
            checked_sources.add(name)
        prov = read(sources / name / "provenance.json")
        if prov["revision"] != trial["source_revision"] or prov["policy_sha256"] != trial["source_raw_hash"]:
            raise ValueError(f"Source pin differs for {name}")
        start, stop = trial["interval"]
        if start != 0 or stop <= 0:
            raise ValueError("Probe requires a fresh-reset prefix")
        with h5py.File(sources / name / "policy.hdf5") as f:
            actions = f["data/demo_0/actions"][:stop].reshape(stop, 2, 9)
        filename = f"{name}-t{trial['task']}-b{stop}.npy"
        if filename != trial["prefix_file"]:
            raise ValueError("Unexpected proposal filename")
        with tempfile.TemporaryDirectory(dir=output) as temp:
            prefix = Path(temp) / filename
            np.save(prefix, actions, allow_pickle=False)
            if hashlib.sha256(prefix.read_bytes()).hexdigest() != trial["prefix_sha256"]:
                raise ValueError(f"Changed action prefix for {name}")
            os.replace(prefix, output / filename)
        rows.append(dict(stage=trial["task"], seed=trial["seed"], source=name, start=start, stop=stop,
                         public_action_file=filename, action_npy_sha256=trial["prefix_sha256"]))
    with tempfile.TemporaryDirectory(dir=output) as temp:
        path = Path(temp) / "candidates.json"
        path.write_text(json.dumps({"rows": rows}, indent=2) + "\n")
        os.replace(path, output / path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true", help="Verify private raw captures and HF revisions")
    parser.add_argument("--studio", type=Path, default=Path("output/bc-data"))
    parser.add_argument("--historic", type=Path, default=Path("output/initial-experiment/data-sources"))
    parser.add_argument("--prepare-probe", type=Path, help="Restore documented private replay prefixes into this folder")
    args = parser.parse_args()
    plan = read(SELECTION)
    check_selection(plan)
    if args.restore:
        restore_sources(plan, args.studio, args.historic)
    if args.prepare_probe:
        prepare_probe_prefixes(args.prepare_probe)
    print(json.dumps({"selection_sha256": hashlib.sha256(SELECTION.read_bytes()).hexdigest(),
                      "raw_restore_verified": args.restore, **plan["summary"]}, indent=2))


if __name__ == "__main__":
    main()
