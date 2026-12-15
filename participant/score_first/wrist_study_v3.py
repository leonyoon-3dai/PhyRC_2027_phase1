"""Fit v3 from the frozen v2 review and two verified full wrist episodes.

The private review supplies selection boundaries and evidence. Only the
public observation features at those boundaries enter the classifier.
"""
import argparse
import hashlib
import json
from pathlib import Path

import h5py
import numpy as np

from . import wrist_prior_fit as prior, wrist_study_v2 as base

STUDY = "wrist-18207-v3"
REVIEW_SHA256 = "e1fb20c20429dfed6f15e0019aed482446e398390a5a2580ed5ce0ced1b2d673"
ADDITIONS = {"v9-28-18207": (1636, 33), "v9-29-18207": (1883, 44)}


def selection(name, review):
    limit, total = ADDITIONS[name]
    labels, ends = {}, {}
    previous = 600
    for intent, points, reason in review:
        if not reason.strip() or len(points) < 2:
            raise ValueError("Incomplete dispatch review")
        for start, end in zip(points, points[1:]):
            if not (type(start) is type(end) is int and previous <= start < end <= limit):
                raise ValueError("Overlapping or post-wrist training target")
            labels[start] = prior.mlp.INTENTS.index(intent)
            ends[start] = previous = end
    if len(labels) != total:
        raise ValueError("Wrong number of reviewed dispatches")
    return labels, ends


def check_review(raw, listing):
    if hashlib.sha256(raw).hexdigest() != REVIEW_SHA256:
        raise ValueError("Unrecognized wrist label set")
    review = json.loads(raw)
    if (set(review) != {"SOURCES", "GUIDE", "PROOF", "REVIEW", "EXTRACTS"} or
            any(set(values) != set(ADDITIONS) for values in review.values())):
        raise ValueError("Unexpected training sources")
    rows = [r for r in json.loads(listing)["runs"] if r["id"] in ADDITIONS]
    if len(rows) != 2 or len({r["run"] for r in rows}) != 2 or {r["id"] for r in rows} != set(ADDITIONS):
        raise ValueError("Expected two distinct 150-second development runs")
    for row in rows:
        name = row["id"]
        src = review["SOURCES"][name]
        stop = ADDITIONS[name][0]
        if (row["seed"] != 18207 or row["run"] != src["run"] or row["valid"] is not True
                or row["sim_s"]*20 != src["steps"] or src["steps"] != 3000 or src["wrist_end"] != stop):
            raise ValueError("Source disagrees with wrist trial")
        evidence = review["PROOF"][name]
        if evidence["intervals"] < 10 or set(evidence["tests"]) != {"left", "right"}:
            raise ValueError("Bilateral wrist tests required")
        for side, jaw in (("left", "R1"), ("right", "R0")):
            test = evidence["tests"][side]
            if not (test["jaw"] == jaw and 5 <= test["inward_mm"] <= 10 and
                    0 <= test["start"] < test["end"] <= stop-10):
                raise ValueError("Bad opposite-jaw proof")
    return review


def _trace(root, review, name, ends):
    src = review["SOURCES"][name]
    run = root/src["run"]
    path = run/"result/rgbd.hdf5"
    if prior._sha(path) != review["EXTRACTS"][name]:
        return prior._trace(root, src)
    frames = set(range(12))
    for k, stop in ends.items():
        frames.update(range(k-prior.mlp.LAG, k+1))
        frames.update(range(k, stop-2, base.chunks.STRIDE))
    with h5py.File(path, "r") as file:
        a = file.attrs
        if (a["complete"] or not a["source_complete"] or a["source_sha256"] != src["rgbd_sha256"]
                or a["policy_hz"] != 20 or a["n_actions"] != src["steps"]
                or a["n_obs"] != src["steps"]+1 or not np.array_equal(file["reviewed_frames"][:], sorted(frames))
                or any(len(file[key]) != src["steps"]+1 for key in prior.mlp.PUBLIC)):
            raise ValueError("Changed partial public observation trace")
    return run


def reviewed(root, manifest, catalog, gallery, review_file):
    review = check_review(review_file.read_bytes(), gallery.read_bytes())
    runs, labels, ends, groups, report = base.reviewed(root, manifest, catalog, gallery)
    if (len(runs) != 11 or len(set(groups.values())) != 10 or sum(map(len, labels.values())) != 221
            or report["gallery_sha256"] != prior._sha(gallery)):
        raise ValueError("Incomplete base review")
    for name in ADDITIONS:
        labels[name], ends[name] = selection(name, review["REVIEW"][name])
        runs[name] = _trace(root, review, name, ends[name])
        groups[name] = name
        report["recordings"][name] = dict(group=name, decisions=len(labels[name]),
                                           commands=sum(stop-k for k, stop in ends[name].items()))
    if len({p.resolve() for p in runs.values()}) != 13 or len(set(groups.values())) != 12:
        raise ValueError("Overlapping recordings or lost parent grouping")
    report.update(study=STUDY, base_study=base.STUDY, source_groups=12, v3_review_sha256=REVIEW_SHA256,
                  v3_sources=review["SOURCES"], v3_guide_sha256=review["GUIDE"], v3_review=review["REVIEW"])
    return runs, labels, groups, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "manifest", "catalog", "gallery", "review", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    runs, labels, groups, report = reviewed(args.root, args.manifest, args.catalog, args.gallery, args.review)
    model, report = prior._fit_reviewed(runs, labels, report, groups)
    if model is None or report["trained_decisions"] != 298 or report["trained_recordings"] != 13:
        raise ValueError("Missing reviewed wrist features")
    args.out.mkdir()
    model.save(args.out/"model.npz")
    report["model_sha256"] = prior._sha(args.out/"model.npz")
    with (args.out/"report.json").open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(STUDY, report["trained_recordings"], report["trained_decisions"])


if __name__ == "__main__":
    main()
