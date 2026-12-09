"""Index public PhyRC evidence offline. No credentials, raw recordings or training grants."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

from participant.ops.atlas_branch_campaign import AUTONOMOUS_GUIDANCE_STARTS

ROOT = Path(__file__).resolve().parents[2]
INDEX = "docs/first-submission/history.json"
STUDIO = "docs/first-submission/studio.json"
CATALOG = "docs/collection/catalog/catalog.v1.json"
PILOT = "docs/gallery/pilot45/catalog.json"
LATE = "docs/gallery/20261127-demo37-45-videos/provenance.json"
ARCHIVE = "docs/archive/atlas-collection-history.ko.md"
CAMPAIGN = "output/atlas/campaign.json"
ATLAS = "leonayoon/phyrc-dressing-atlas"
PRIVATE = "leonayoon/phyrc-2027-phase1-private-backup"
REVISION = "d9264e8cc2f5890b8a9cd196eca303a4535a0b3d"
RUN = re.compile(r"atlas-demo\d{4}-a\d{2}")
# Hand-curated direct parents from the first-submission data guide's Pilot closeouts.
# Values are source boundaries, not necessarily replay lengths in the child.
REPLAY = {8: (7, 521), 10: (9, 419), 11: (9, 419), 12: (10, 419), 13: (10, 419),
          15: (13, 419), 16: (15, 637), 17: (13, 419), 18: (17, 541), 19: (18, 577),
          20: (13, 419), 21: (20, 1300), 22: (21, 1500), 23: (21, 1500),
          24: (20, 1300), 25: (20, 1300), 26: (25, 2346), 27: (25, 2346)}
SLOT = {28: (25, 1200), 29: (28, 299), 30: (28, 299), 31: (28, 299), 32: (28, 299),
        35: (25, 1200), 36: (25, 1200), 37: (35, 263), 38: (25, 1200),
        39: (37, 400), 40: (38, 399), 41: (37, 400), 42: (38, 399),
        43: (40, 400), 44: (40, 400), 45: (42, 400)}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def early(root):
    session = "docs/project/sessions/"
    keyboard = read(root / session / "20261026-final-preservation.json")
    live = read(root / session / "20261103-runtime-summary.json")
    return {
        "keyboard": [
            dict(source=session + "20261023-clean-start.md", raw_transitions=2419,
                 rendered_prefix=364, format_only_ranges=[[206, 208], [225, 231], [295, 299]],
                 raw_revision="32fc6d21c5d358caefd17c6aadfc4f25a843e368"),
            dict(source=session + "20261026-final-preservation.json",
                 collections=keyboard["human_complete_collections"],
                 episodes=keyboard["human_complete_episodes"],
                 raw_transitions=keyboard["human_complete_transitions"],
                 rgbd_export_complete=keyboard["rgbd_training_export_complete"],
                 raw_revision=keyboard["hf_revision"], path=keyboard["hf_path"],
                 manifest_sha256=keyboard["sha256_manifest_sha256"],
                 wide="20261026T060349_758865Z_8bb3da", transport="20261026T061140_546693Z_ab9e06"),
        ],
        "local_only": [
            dict(source=session + "20261103-a10-to-l40s.ko.md", control="rule_text", transitions=265),
            *[dict(source=session + "20261103-runtime-summary.json", control=r["kind"],
                   id=r["capture_id"], transitions=r["transitions"]) for r in live["runs"]],
        ],
        "pipeline_only": [
            {k: r[k] for k in ("run_id", "phase", "status", "score_scope", "report_path")}
            for r in csv.DictReader((root / "experiments/index.csv").read_text().splitlines())
            if r["run_id"].startswith("20261022")
        ],
    }


def evidence_links(root):
    """Index fixed HF URLs, keeping model and dataset revisions separate from Git SHAs."""
    sources = ["docs/project/sessions/20261022-bootstrap.md", "docs/project/sessions/20261023-clean-start.md",
               "docs/project/END_20261026.ko.md", ARCHIVE]
    sources += sorted(p.relative_to(root).as_posix() for p in (root / "docs/active").glob("*atlas*.md"))
    pattern = r"huggingface\.co/(datasets/)?(leonayoon/[\w-]+)/(?:blob|tree|commit)/([0-9a-f]{40})([^\s)#?]*)"
    pins = {}
    for source in sources:
        for dataset, repo, revision, path in re.findall(pattern, (root / source).read_text()):
            pin = pins.setdefault(revision, dict(repo=repo, kind="dataset" if dataset else "model",
                                                 revision=revision, source=source))
            if path and repo != ATLAS:
                pin["path"] = path.lstrip("/")
    return list(pins.values())


def catalog_rows(root, catalog):
    labels = {"20261106-astra-coordinated-branch700-001": "E08",
              "20261113-astra-central380-001": "E32",
              "20261116-astra-m1-checkpoint-001": "M1",
              "20261116-astra-right-hand-hold10-001": "B"}
    for line in (root / "docs/EPISODES.md").read_text().splitlines():
        match = re.match(r"\| (E\d\d) .*?collection/attempts/([^/]+)/", line)
        if match:
            labels[match[2]] = match[1]
    attempts = {a["run_id"]: a for a in catalog["attempts"] if a["run_id"]}
    # E02 was an incompatible protocol probe. No physical run ID was assigned in the catalog.
    rows = [dict(label="E02", id=None, control="probe", qc="unknown", source="docs/EPISODES.md")]
    for run in catalog["runs"]:
        rid = run["id"]
        label = labels.get(rid)
        demo = run["kind"] == "demonstration"
        guided = label in ("M1", "B")
        control = ("guided_astra" if guided else "astra") if demo else run["kind"]
        att = attempts.get(rid, {})
        n, prefix = run["recorded_transitions"], run["replay_prefix_steps"]
        good = demo and run["qc_status"] == "passed"
        result = att.get("result", {}) if good else {}
        rows.append(dict(label=label, id=rid, control=control, method=att.get("method_id"),
                         group=run["source_group"], catalog_parent=run["parent_run_id"],
                         replay_target=prefix, replay_completed=run["replay_completed_steps"],
                         transitions=n, new=n - prefix if good else None, qc=run["qc_status"],
                         raw=result.get("raw_points"), success=result.get("success"),
                         receipt=run["backup"]["receipt"]))
    if {row["label"] for row in rows if (row["label"] or "").startswith("E")} != {
            f"E{i:02d}" for i in range(37)}:
        raise ValueError("Unmapped E-series record")
    return sorted(rows, key=lambda r: (r["label"] or "Z", r["id"] or ""))


def pilot_rows(root, receipts):
    gallery = {r["number"]: r for r in read(root / PILOT)["demos"]}
    late = {r["demo"]: r for r in read(root / LATE)["episodes"]}
    # Match to the actual source frames rather than guessing the demo number from a filename.
    frames = {r["source_sha256"]: r["demo"]
              for r in read(root / "docs/gallery/pilot45/provenance.json")["recordings"]}
    links, extras = {}, []
    for source, receipt in receipts.items():
        if "interrupted_attempt" in receipt:
            r = receipt["interrupted_attempt"]
            extras.append(dict(number=18, id=r["run_id"], status="interrupted", transitions=r["transitions"],
                               receipt=source, qc=None, raw=None))
        for run in receipt.get("runs", []):
            if "demo7-sol-max" in run["run_id"]:
                if not any(r["id"] == run["run_id"] for r in extras):
                    qc = run["qc"]
                    extras.append(dict(number=7, id=run["run_id"], status="timeout", receipt=source,
                                       transitions=qc["transitions"], qc=qc["quality_passed"],
                                       raw=qc["raw_points"], success=qc["success"]))
                continue
            n = run.get("demonstration") or frames[run["review_frames"]["sha256"]]
            if n in links and links[n][1]["run_id"] != run["run_id"]:
                raise ValueError(f"Pilot {n}: conflicting source IDs")
            links[n] = source, run
    rows = []
    for n, demo in gallery.items():
        if demo["status"] == "planned":
            rows.append(dict(number=n, status="planned", id=None, transitions=None))
            continue
        source, run = links.get(n, (None, {}))
        qc = run.get("qc", {})
        steps = demo["boundaries"] - 1
        evidence = late.get(n, {})
        if (run and (run["review_frame_count"] != steps + 1
                     or run.get("transitions", qc.get("transitions")) != steps)
                or evidence and evidence["public_rgb_boundary_source"]["frames"] != steps + 1
                or qc.get("raw_points", demo["score"]) != demo["score"]):
            raise ValueError(f"Pilot {n}: inconsistent public evidence")
        parent, boundary = REPLAY.get(n, SLOT.get(n, (None, 0)))
        prefix = boundary if n in REPLAY else 0
        if qc.get("replay_prefix_steps", prefix) != prefix or prefix > steps:
            raise ValueError(f"Pilot {n}: invalid replay")
        # For 14–18 the capture QC is recorded in the closeout prose, not in the receipt.
        passed = evidence.get("capture_qc_passed", qc.get("quality_passed", True if 14 <= n <= 18 else None))
        rows.append(dict(number=n, id=run.get("run_id"), status=demo["status"],
                         actor="gpt-6.2-astra" if n <= 6 else "gpt-6.2-sol" if n <= 36 else None,
                         control="guided" if n == 1 else "autonomous" if n <= 6 else "model",
                         start="replay" if n in REPLAY else "slot" if n in SLOT else "reset",
                         parent=parent, boundary=boundary, transitions=steps, new=steps - prefix if passed else None,
                         qc=passed, raw=demo["score"], success=qc.get("success", False if passed else None),
                         receipt=source))
    return rows, extras


def atlas_rows(root):
    """Extract only published rows with an identifiable attempt and transition count."""
    rows = []

    def add(rid, steps, source, *, actor=None, reviewer=None, qc=True, score=None,
            start=None, parent=None, boundary=None):
        rows.append(dict(id=rid, steps=steps, qc=qc, raw=score, actor=actor, reviewer=reviewer,
                         start=start, parent=parent, boundary=boundary, source=source))

    for day in ("20261130", "20261201", "20261202"):
        source = f"docs/active/{day}-atlas-review.ko.md"
        for line in (root / source).read_text().splitlines():
            fields = [s.strip() for s in line.split("|")[1:-1]]
            if day == "20261130":
                if len(fields) == 8 and (run := RUN.search(fields[2])):
                    add(run[0], int(fields[3].split()[0]), source, actor="gpt-6.2-astra",
                        start="reset", score=int(fields[6]))
                continue
            if len(fields) != 11 or not (run := RUN.search(fields[0])):
                continue
            parent = RUN.search(fields[4])
            boundary = re.search(r"부모 (\d+)전이", fields[4])
            score = re.search(r"(\d+)/50", fields[9])
            method = "reset" if not parent else "replay" if "원본 동작 재생" in fields[4] else "slot"
            add(run[0], int(re.search(r"\d+", fields[5])[0]), source, actor=fields[2].split()[0],
                reviewer="gpt-6.2-sol" if 105 <= int(run[0].split("-")[1][4:]) <= 108 else None,
                qc=True if "QC 통과" in fields[9] else None, score=int(score[1]) if score else None,
                start=method, parent=parent and parent[0], boundary=boundary and int(boundary[1]))
    for number, n in [(179, 64), (182, 40), (263, 48), (266, 256), (265, 48), (268, 256),
                      (267, 40), (270, 40), (295, 52), (304, 102)]:
        if number < 200:
            source = "docs/active/20261203-atlas-review.ko.md"
        elif number < 295:
            source = "docs/active/20261204-atlas-review.ko.md"
        else:
            source = "docs/active/atlas-recovery-20261205.md"
        model = "gpt-6.2-sol" if number < 200 else None
        origin = {265: (261, 392), 268: (264, 160), 267: (265, 48), 270: (268, 256)}.get(number)
        add(f"atlas-demo{number:04d}-a01", n, source, actor=model, reviewer=model,
            start="slot" if origin else None, boundary=origin[1] if origin else None,
            parent=f"atlas-demo{origin[0]:04d}-a01" if origin else None)
    for line in (root / ARCHIVE).read_text().splitlines():
        if not line.startswith(("| 좌측 ·", "| 우측 ·")):
            continue
        rid, parent = RUN.findall(line)
        n = int(re.search(r"· (\d+) · (?:QC 통과|출발 관측)", line)[1])
        add(rid, n, ARCHIVE, actor="gpt-6.2-sol", reviewer="gpt-6.2-sol", qc=n > 0,
            start="slot", parent=parent, boundary=int(re.search(r"@(\d+)", line)[1]))
    if len(rows) != len({r["id"] for r in rows}):
        raise ValueError("Repeated public Atlas attempt")
    return sorted(rows, key=lambda r: r["id"])


def guidance_profiles():
    """Branch configuration is evidence of a selected start, never of execution or QC."""
    return [dict(id=rid, lane=row["lane"], previous=row["previous"], donor=row["donor"],
                 step=row["step"], display=row.get("source_display_step"),
                 operator_note="operator_note_id" in row)
            for rid, row in sorted(AUTONOMOUS_GUIDANCE_STARTS.items())]


def build(root=ROOT):
    catalog = read(root / CATALOG)
    early_receipts = sorted(p.relative_to(root).as_posix()
                            for sub in ("docs/project/sessions", "docs/collection/reviews")
                            for p in (root / sub).glob("*-backup-verification.json"))
    series = {p.relative_to(root).as_posix(): read(p)
              for p in sorted((root / "docs/active").glob("*-private-backup.json"))}
    pilot, extras = pilot_rows(root, series)
    receipts = []
    for path in early_receipts + list(series) + ["docs/active/20261127-demo35-36-handoff-receipt.json"]:
        item = read(root / path)
        if item["repo_id"] != PRIVATE or not re.fullmatch(r"[0-9a-f]{40}", item["revision"]):
            raise ValueError(f"Invalid receipt {path}")
        info = dict(source=path, revision=item["revision"])
        if path in early_receipts:
            info.update(id=item.get("run_id"), path=item.get("archive_path") or item["path"],
                        sha256=item["archive_sha256"], bytes=item["archive_bytes"])
        elif path in series:
            info.update(runs=len(item["runs"]), assets=item["asset_count"])
        receipts.append(info)
    studio = read(root / STUDIO)
    totals = {}
    for row in studio["episodes"]:
        group = totals.setdefault(row["control_mode"], dict(episodes=0, transitions=0))
        group["episodes"] += 1
        group["transitions"] += row["transitions"]
    pins = evidence_links(root)
    # First closeout's physical snapshot is in plain text, distinct from its handoff URL.
    pins.append(dict(repo=ATLAS, kind="dataset", revision="d313f66c6c1b88d2add00cc0bb42f368b50da361",
                     source="docs/active/20261202-atlas-review.ko.md"))
    atlas = atlas_rows(root)
    latest = [r for r in atlas if r["source"] == ARCHIVE]
    return dict(
        schema="phyrc-public-history-v1", cutoff="2026-12-09", training_authorization=False,
        studio=dict(manifest=STUDIO, control_modes=totals),
        **early(root), catalog=CATALOG,
        catalog_counts={k: len(catalog[k]) for k in ("runs", "methods", "startpoints", "attempts")},
        catalog_plans=[a["id"] for a in catalog["attempts"] if a["status"] == "planned"],
        catalog_records=catalog_rows(root, catalog), pilot_catalog=PILOT, pilot_late_evidence=LATE,
        pilot=pilot, pilot_other_attempts=extras, receipt_repo=PRIVATE, receipts=receipts, hf_links=pins,
        atlas=dict(repo=ATLAS, revision=REVISION, source=ARCHIVE, ledger=CAMPAIGN,
                   snapshot="snapshot.json", files=41891, closed=350, qc_passed=292),
        atlas_public_subset=atlas,
        atlas_profile_source="participant/ops/atlas_branch_campaign.py",
        atlas_guidance_starts=guidance_profiles(),
        atlas_dec7_discrepancy=dict(source=ARCHIVE, reported_transitions=300,
                                    row_sum=sum(r["steps"] for r in latest),
                                    resolution="pending_pinned_campaign_check"))


def private_ledger(folder, expected):
    """Check two locally downloaded metadata files only. Never embed in the public index."""
    files = read(folder / expected["snapshot"])["files"]
    payload = (folder / expected["ledger"]).read_bytes()
    entry = files[expected["ledger"]]
    if (len(files) != expected["files"] or len(payload) != entry["bytes"]
            or hashlib.sha256(payload).hexdigest() != entry["sha256"]):
        raise ValueError("Atlas ledger does not match snapshot or expected manifest size")
    rows = json.loads(payload)["completed"]
    ids = {r["run_id"] for r in rows}
    if (len(ids) != len(rows) or len(rows) != expected["closed"]
            or not all(RUN.fullmatch(rid) for rid in ids)
            or sum(r.get("qc") is True for r in rows) != expected["qc_passed"]):
        raise ValueError("Atlas closeout totals or IDs differ")
    return [{key: row.get(key) for key in ("run_id", "parent_run_id", "step", "qc", "model",
                                           "review_model", "effort", "review_effort", "evaluation_valid",
                                           "score", "dressing_success", "start_only_observation")}
            for row in rows]


def serialize(index):
    # One attempt/receipt per line keeps the generated diff searchable.
    def dump(obj):
        return json.dumps(obj, ensure_ascii=False, allow_nan=False)
    fields = []
    for name, value in index.items():
        body = ("[\n    " + ",\n    ".join(map(dump, value)) + "\n  ]"
                if isinstance(value, list) else dump(value))
        fields.append(f"  {dump(name)}: {body}")
    return "{\n" + ",\n".join(fields) + "\n}\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_mutually_exclusive_group()
    actions.add_argument("--write", action="store_true", help="Regenerate the public JSON index")
    actions.add_argument("--atlas", type=Path, help="Check an owner-local snapshot and emit its ledger to stdout")
    actions.add_argument("--check", action="store_true", help="Check the public index (default)")
    args = cli.parse_args()
    data = build()
    if args.atlas:
        print(json.dumps(private_ledger(args.atlas, data["atlas"]), ensure_ascii=False, indent=2))
    elif args.write:
        (ROOT / INDEX).write_text(serialize(data), encoding="utf-8")
    elif (ROOT / INDEX).read_text(encoding="utf-8") != serialize(data):
        cli.error("Public evidence changed. Review it and regenerate with --write.")
    else:
        print(f"{INDEX} matches public evidence. No remote objects downloaded.")


if __name__ == "__main__":
    main()
