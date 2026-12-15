"""Pinned 18207 wrist study. Training only, with no validation split.

Extend in a new version after checking the closed recording, dispatch log,
reviewed boundaries and parentage. Keep v1 and v2 immutable. The grouping
key must be inherited by any descendants. A new recording does not establish
an independent validation layout.
"""
import argparse
import hashlib
import json
from pathlib import Path

import h5py
import numpy as np

from . import chunk_data as chunks, wrist_prior_fit as prior

STUDY = "wrist-18207-v2"
V26 = "v9-26-18207"
PARENT = "v9-25-18207"
CAPTURE = "wrist-capture-79ec4d983d7b"
REPLAY = 1360
VERIFIED = "e9b653fa5e977277594c7e81b07cc1251fb35f64d4b5a967bc7e15626a7fd5d8"
GUIDE = "9d179c37a85c34f9d7604f4f99a8990718b08aa26e393f66823fc08a646fbf37"
SOURCES = {
    V26: dict(run="dev18207_4a5ac755d0f6", steps=3000, wrist_end=1913,
              rgbd_sha256="51b0a49ae6ebacacee277697c8d497f8d37c37072744eb172ae62d9ccd18b955"),
    CAPTURE: dict(run=CAPTURE, steps=2895, wrist_end=2895,
                  rgbd_sha256="7fbaa5bf0a8eb131687297620e7c82d28a0e13e1c949c64c87745164a9e6f26f"),
}

# Every adjacent pair is one complete [start, stop) dispatch. Gaps are
# intentionally unlabelled. Numbers are absolute public observation indices.
REVIEW = {
    V26: [
        ("lift", (908, 916, 924, 932), "Far edge rises over left fingers, lower rim stays under fist."),
        ("recover", (1260, 1267), "Correct test overshoot. Left test registers 7.60 mm."),
        ("preserve", (1297, 1307, 1317, 1327, 1337, 1347, 1357),
         "Sweep R1 low toward the right tip with left support observed."),
        ("recover", (1367, 1377), "Brake after crossing. Left lower center recovers 169 to 182 mm."),
        ("align", (1667, 1683, 1693), "Right borders diverge, then straddle the tip by 25 and 54 mm."),
        ("lift", (1693, 1703, 1713, 1723, 1731), "Far rim rises from 116 to 49 mm below the right tip."),
        ("lift", (1775, 1783), "Upper rim clears right fingers by 47 mm with lower rim beneath."),
        ("preserve", (1783, 1791, 1799, 1807, 1815, 1823, 1831, 1840, 1846),
         "Draw over knuckles. Upper rim advances past the 67 mm right wrist to 82 mm."),
        ("preserve", (1846, 1852, 1857), "Two pulses complete 6.30 mm right retention test."),
        ("recover", (1885, 1894), "Recover view of right underside and both support flags."),
        ("preserve", (1901, 1909, 1913), "Settle into ten intervals of bilateral support before elbow."),
    ],
    CAPTURE: [
        ("align", (1383, 1396, 1407), "Left split reaches center with 66 and 27 mm on opposite sides."),
        ("lift", (1445, 1455, 1466), "Lift separated left lips toward the fingertips."),
        ("preserve", (1785, 1791, 1796), "First left retention test reaches 5.17 mm."),
        ("recover", (1815, 1825), "Reseat left rim from 65 to 76 mm along the arm past the 71 mm wrist."),
        ("preserve", (1898, 1911, 1924), "Sweep R1 low and restore left support in two views."),
        ("recover", (2121, 2132), "After R0 drift, bring left lower border back into view at 126 mm."),
        ("align", (2585, 2597, 2609), "Move R1 outward. Two views resolve both sides of right tip."),
        ("recover", (2637, 2653), "Reopen adjacent right sections after split retreated 44 mm inboard."),
        ("lift", (2653, 2665, 2677, 2689, 2701, 2713, 2725, 2737),
         "Raise right far lip from below to 51 mm above tip. Near lip remains 75 mm below."),
        ("preserve", (2737, 2749, 2761, 2773, 2785, 2797),
         "Draw right upper lip over knuckles to within 7 mm of wrist. Left support returns."),
        ("preserve", (2797, 2807), "Fresh left retention test reaches 5.13 mm with continued support."),
        ("preserve", (2807, 2817, 2827), "Draw past 65 mm right wrist to 84 mm while left stays supported."),
        ("recover", (2841, 2853), "Reverse 18 mm jaw drift. Right upper lip advances from 75 to 86 mm."),
        ("preserve", (2853, 2867), "Reveal right underside. Both support flags present."),
        ("preserve", (2867, 2877), "Right retention test reaches 6.26 mm with both borders beyond wrist."),
        ("recover", (2877, 2887), "Ease R1 outward and regain observed bilateral support."),
        ("preserve", (2887, 2895), "Hold for ten continuous intervals of bilateral support before save."),
    ],
}


def selection(name):
    labels, ends = {}, {}
    first = REPLAY + prior.mlp.LAG if name == CAPTURE else 600
    for intent, boundaries, why in REVIEW[name]:
        for start, stop in zip(boundaries, boundaries[1:]):
            if not why or not first <= start < stop <= SOURCES[name]["wrist_end"]:
                raise ValueError("Unreviewed or out-of-range wrist dispatch")
            labels[start] = prior.mlp.INTENTS.index(intent)
            ends[start] = stop
            first = stop
    return labels, ends


def frames(name):
    labels, ends = selection(name)
    needed = set(range(12))  # reset anchors only
    for k in labels:
        needed.update(range(k-prior.mlp.LAG, k+1))
        needed.update(range(k, ends[k]-2, chunks.STRIDE))
    return sorted(needed)


# Optional transfer copies keep the public clock, commands, poses, and only
# the camera frames consumed by this particular review. Never a full episode.
EXTRACTS = {
    V26: "20ac0f0323c9b20132777db18a53a0115c9d02283e309642fc23176ea68e3555",
    CAPTURE: "8b3557df5f9a6205bb554625f96472ed31ba894bde5c2760c98f153d17b394c5",
}


def _extra_trace(root, name):
    source = SOURCES[name]
    run = root/source["run"]
    path = run/"result/rgbd.hdf5"
    if prior._sha(path) != EXTRACTS[name]:
        return prior._trace(root, source)
    with h5py.File(path, "r") as trace:
        attrs = trace.attrs
        if (attrs["complete"] or not attrs["source_complete"] or attrs["policy_hz"] != 20
                or attrs["source_sha256"] != source["rgbd_sha256"]
                or attrs["n_actions"] != source["steps"] or attrs["n_obs"] != source["steps"]+1
                or not np.array_equal(trace["reviewed_frames"][:], frames(name))):
            raise ValueError("Partial copy disagrees with reviewed public frames")
    return run


def _gallery(listing, parent_run):
    rows = [r for r in json.loads(listing)["runs"] if r["id"] in SOURCES]
    by_id = {r["id"]: r for r in rows}
    if len(rows) != 2 or set(by_id) != set(SOURCES):
        raise ValueError("Missing or duplicate wrist study sources")
    for name, row in by_id.items():
        if row["seed"] != 18207 or row["run"] != SOURCES[name]["run"]:
            raise ValueError("Unexpected wrist source or layout")
    trial, branch = by_id[V26], by_id[CAPTURE]
    if (trial["valid"] is not True or trial["sim_s"]*20 != SOURCES[V26]["steps"]
            or branch["parent"] != parent_run or branch["branch"] != "capture"
            or branch["branch_status"] != "save" or branch["scored"] is not False
            or branch["verified"] is not True or branch["verified_sha256"] != VERIFIED
            or branch["replay_steps"] != REPLAY or branch["steps"] != SOURCES[CAPTURE]["steps"]):
        raise ValueError("Unverified wrist recording or replay ancestry")


def reviewed(root, manifest, catalog, gallery):
    """Require the entire, unchanged v1 review before admitting either addition."""
    listing = gallery.read_bytes()
    sources, approved = chunks._training(manifest.read_bytes(), catalog.read_bytes(), listing)
    _gallery(listing, sources[PARENT]["run"])
    ends = chunks._dispatch_ends(sources)
    runs = {name: prior._trace(root, row) for name, row in sources.items()}
    for name in SOURCES:
        approved[name], ends[name] = selection(name)
        runs[name] = _extra_trace(root, name)
    groups = {name: PARENT if name == CAPTURE else name for name in runs}
    receipts = {}
    for name in sorted(runs):
        receipts[name] = dict(group=groups[name], decisions=len(approved[name]),
                              commands=sum(ends[name][k]-k for k in approved[name]))
    report = dict(prior.SPLIT, study=STUDY, base_study=prior.STUDY,
                  base_review_sha256=chunks.REVIEW_SHA256, base_catalog_sha256=prior.CATALOG_SHA256,
                  gallery_sha256=hashlib.sha256(listing).hexdigest(),
                  source_groups=len(set(groups.values())), recordings=receipts,
                  new_sources=SOURCES, review=REVIEW, guide_sha256=GUIDE,
                  capture_verified_sha256=VERIFIED, replay_excluded=REPLAY)
    return runs, approved, ends, groups, report


def chunk_receipt(data, names):
    unique = {(int(i), int(k+j)) for i, k, mask in
              zip(data["run_index"], data["steps"], data["valid"]) for j in np.flatnonzero(mask)}
    return dict(chunks=len(data["steps"]), valid_targets=int(data["valid"].sum()),
                unique_commands=len(unique), run_index=sorted(names),
                by_recording=np.bincount(data["run_index"], minlength=len(names)).tolist())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=("mlp", "chunks"))
    for key in ("manifest", "catalog", "gallery", "root", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists():
        raise FileExistsError(args.out)
    runs, approved, ends, groups, report = reviewed(args.root, args.manifest, args.catalog, args.gallery)
    if args.job == "mlp":
        model, report = prior._fit_reviewed(runs, approved, report, groups)
        if model is None:
            raise ValueError("Insufficient wrist observations")
        args.out.mkdir()
        model.save(args.out/"model.npz")
        report["model_sha256"] = prior._sha(args.out/"model.npz")
        with (args.out/"report.json").open("x") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
    else:
        data = chunks._prepare_reviewed(runs, approved, ends, groups)
        with args.out.open("xb") as stream:
            np.savez(stream, **data)
        report.update(chunk_receipt(data, runs), dataset_sha256=prior._sha(args.out))
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
