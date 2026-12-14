"""Build a private A cache from selected windows or add reviewed training-only rollouts for B."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import tempfile


from participant.collection.validate_capture import validate_capture
from participant.initial_experiment.select_existing import SELECTION, check_selection
from participant.initial_experiment.training_plan import PROMPT, SCHEMA
from participant.initial_experiment.training_capture import ACTOR_CONFIG, CAPTURE_IDENTITY, RESERVED_SEEDS
from participant.table_pickup_pilot.data import CAMERAS, read, sha256, source_metadata, write_clip

PILOT_MANIFEST_SHA256 = "13309eabcdf5f8ef5e6d7eaff867464809467bf8fcf53e0948218d6443896ff5"


def copy_clip(record, root, dest):
    path = (root / record["path"]).resolve()
    if not path.is_relative_to(root.resolve()) or sha256(path) != record["sha256"]:
        raise ValueError(f"Changed source clip {record['id']}")
    target = dest / path.name
    if target.exists():
        raise ValueError(f"Duplicate clip {target.name}")
    try:
        target.hardlink_to(path)
    except OSError:
        shutil.copyfile(path, target)
    return dict(record, path=target.name, instruction=PROMPT)


def existing(args, dest):
    plan = read(args.selection)
    check_selection(plan)
    compact = {}
    if args.pilot_cache:
        pilot_manifest = args.pilot_cache / "manifest.json"
        if sha256(pilot_manifest) != PILOT_MANIFEST_SHA256:
            raise ValueError("Changed archived pilot manifest")
        compact = {r["source"]: r for r in read(pilot_manifest)["episodes"]}
    rows = []
    for w in plan["windows"]:
        start, stop = w["interval"]
        source = w["source"]
        row = dict(source=source, split=w["split"], start=start, stop=stop, seed=w.get("seed"))
        if source in compact:
            record = copy_clip(compact[source], args.pilot_cache, dest)
        else:
            raw, info = source_metadata(row, args.studio, args.historic)
            record = write_clip(row, raw, info, dest, PROMPT)
        if (record["revision"] != w["revision"] or record["repo"] != w["repo"]
                or record["source_group"] != w["family"]
                or record["source_transitions"] != w["source_transitions"]
                or [record["source_start"], record["source_stop"]] != w["interval"]
                or record["split"] != w["split"]
                or (w.get("policy_sha256") and record["source_policy_sha256"] != w["policy_sha256"])):
            raise ValueError(f"Source provenance mismatch for {source}")
        record.update(source_id=record["source_policy_sha256"], tasks=w["tasks"], origin="selected-existing")
        rows.append(record)
    return rows, {"round": "A", "selection_sha256": sha256(args.selection)}


def verify_recorded_origin(capture, window, diagnosis_sha):
    import h5py

    receipt = read(capture / "capture.json")
    if sha256(capture / "capture.json") != window["capture_manifest_sha256"]:
        raise ValueError("Changed capture receipt since visual review")
    if (window.get("model") != ACTOR_CONFIG["model"] or window.get("effort") != ACTOR_CONFIG["effort"]
            or receipt.get("cli_usage_model") != ACTOR_CONFIG["model"]):
        raise ValueError("Correction requires matching Astra model, effort and usage evidence")
    with h5py.File(capture / "audit.hdf5") as audit:
        recorded = json.loads(audit["demo_0"].attrs["metadata_json"])
    seed = window["seed"]
    if (type(seed) is not int or seed < 0 or seed in RESERVED_SEEDS
            or window["family"] != f"astra-training-seed-{seed}" or window["stage"] not in window["tasks"]):
        raise ValueError("Selected correction must belong to its training reset and requested stage")
    expected = dict(purpose="training_collection", split="train", operator_source="gpt",
                    root_seed=seed, source_group=window["family"], source=window["source"],
                    **CAPTURE_IDENTITY, stage=window["stage"],
                    first_new_action=window["first_new_action"], friction=window["friction"],
                    diagnosis_sha256=diagnosis_sha)
    if any(receipt.get(k) != value or recorded.get(k) != value for k, value in expected.items()):
        raise ValueError(f"Reviewed labels differ from recorded collection origin: {window['source']}")


def augmented(args, dest):
    parent_path = args.base_cache / "manifest.json"
    parent = read(parent_path)
    if parent["round"] != "A" or parent["schema"] != SCHEMA or parent["instruction"] != PROMPT:
        raise ValueError("B requires the exact A cache")
    plan = read(args.augmentation)
    if (plan["base_manifest_sha256"] != sha256(parent_path)
            or plan["diagnosis_sha256"] != sha256(args.diagnosis) or not plan["windows"]):
        raise ValueError("Missing reviewed corrections, changed A data, or changed diagnosis")
    rows = [copy_clip(record, args.base_cache, dest) for record in parent["episodes"]]
    existing_hashes = {r["source_policy_sha256"] for r in rows}
    held_out = {r["source_group"] for r in rows if r["split"] == "val"}
    summaries = {}
    for w in plan["windows"]:
        source, family = w["source"], w["family"]
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", source) or w["split"] != "train" or family in held_out
                or not family
                or w["review"] != "accepted" or not w["tasks"] or not set(w["tasks"]) <= {1, 2, 3, 5, 6}):
            raise ValueError(f"Invalid reviewed correction or lineage: {source}")
        capture = (args.augmentation.parent / w["capture_dir"]).resolve()
        if capture not in summaries:
            summaries[capture] = validate_capture(capture)
        qc = summaries[capture]
        verify_recorded_origin(capture, w, plan["diagnosis_sha256"])
        digest = qc["sha256"].get("policy.hdf5")
        if (not qc["quality_passed"] or len(qc["episodes"]) != 1 or digest in existing_hashes
                or digest != w["policy_sha256"] or qc["sha256"]["audit.hdf5"] != w["audit_sha256"]):
            raise ValueError(f"Changed, duplicate or unverified execution: {source}")
        start, stop = w["interval"]
        if not 0 <= w["first_new_action"] <= start < stop <= qc["validated_transitions"]:
            raise ValueError(f"Selected interval includes replay or extends beyond capture: {source}")
        if any(r["source_policy_sha256"] == digest and (
                r["source_group"] != family or max(start, r["source_start"]) < min(stop, r["source_stop"]))
                for r in rows):
            raise ValueError(f"Inconsistent family or duplicate action window: {source}")
        row = dict(source=source, split="train", start=start, stop=stop, clip_id=f"{source}-{start}-{stop}",
                   tasks=w["tasks"], origin="astra-correction")
        if (dest / f"{row['clip_id']}.h5").exists():
            raise ValueError(f"Duplicate clip ID: {row['clip_id']}")
        info = dict(source_id=digest, source_group=family, source_policy_sha256=digest, qc_passed=True,
                    source_transitions=qc["validated_transitions"], friction=w["friction"],
                    source_audit_sha256=w["audit_sha256"], first_new_action=w["first_new_action"],
                    **CAPTURE_IDENTITY, cli_usage_model=w["model"],
                    root_seed=w["seed"], stage=w["stage"], capture_manifest_sha256=w["capture_manifest_sha256"])
        rows.append(write_clip(row, capture / "policy.hdf5", info, dest, PROMPT))
    return rows, {"round": "B", "base_manifest_sha256": sha256(parent_path), "augmentation_sha256": sha256(args.augmentation),
                  "diagnosis_sha256": plan["diagnosis_sha256"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    group = p.add_subparsers(dest="phase", required=True)
    first = group.add_parser("existing")
    first.add_argument("--selection", type=Path, default=SELECTION)
    first.add_argument("--studio", type=Path, required=True)
    first.add_argument("--historic", type=Path, required=True)
    first.add_argument("--pilot-cache", type=Path)
    second = group.add_parser("augmented")
    second.add_argument("--base-cache", type=Path, required=True)
    second.add_argument("--augmentation", type=Path, required=True)
    second.add_argument("--diagnosis", type=Path, required=True)
    args = p.parse_args()
    os.umask(0o077)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        raise FileExistsError(f"Choose an unused output directory: {args.out}")
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        staged = Path(tmp) / "cache"
        staged.mkdir()
        rows, provenance = existing(args, staged) if args.phase == "existing" else augmented(args, staged)
        from participant.table_pickup_pilot.cnn import read_clips
        manifest = dict(schema=SCHEMA, instruction=PROMPT, cameras=CAMERAS, episodes=rows, **provenance)
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        read_clips(staged)
        staged.rename(args.out)
    print(f"Verified {len(rows)} clips, manifest {sha256(args.out / 'manifest.json')}", flush=True)


if __name__ == "__main__":
    main()
