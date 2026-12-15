"""Fit the optional wrist prior from reviewed V9.17–25 decisions on layout 18207.

This single-layout study has no internal validation split. It is separate from
the fresh-episode protocol in wrist_mlp.fit. Only public measurements enter
the network. The catalog pins eligible boundaries and exact trace hashes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

import h5py
import numpy as np

from . import wrist_mlp as mlp


STUDY = "wrist-18207-v1"
CATALOG_SHA256 = "1cbe9b9ed806623ba66ec7843cfd58d283117bd214a635b423a3448c4a7ef248"
GALLERY = Path(__file__).resolve().parents[2]/"docs/initial-experiment/cp3-dec14/latest.json"
IDS = {f"v9-{i}-18207" for i in range(17, 26)}
SPLIT = dict(study=STUDY, train_seed=18207, development_seeds=[42, 26385],
             holdout_seeds=[80131, 92821])
UNITS = 8
DECAY = .015
EPOCHS = 300


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _catalog(raw, gallery):
    if hashlib.sha256(raw).hexdigest() != CATALOG_SHA256:
        raise ValueError("Untrusted wrist boundary catalog")
    catalog = json.loads(raw)
    entries = {r["id"]: r for r in catalog["runs"]}
    if (catalog["study"] != STUDY or set(entries) != IDS or len(catalog["runs"]) != len(IDS)
            or len({r["run"] for r in entries.values()}) != len(IDS)
            or len({r["rgbd_sha256"] for r in entries.values()}) != len(IDS)):
        raise ValueError("Expected nine distinct source recordings")
    public = [r for r in json.loads(gallery)["runs"] if r["id"] in IDS]
    if len(public) != len(IDS) or {r["id"] for r in public} != IDS:
        raise ValueError("Incomplete or duplicate gallery records")
    for row in public:
        source = entries[row["id"]]
        if (row["seed"] != 18207 or row["valid"] is not True or row["run"] != source["run"]
                or not re.fullmatch(r"dev18207_[0-9a-f]{12}", source["run"])
                or row["sim_s"]*20 != source["steps"]):
            raise ValueError("Source disagrees with the public gallery")
    return entries


def _approved(manifest, sources):
    if (set(manifest) != set(SPLIT) | {"runs"} or not manifest["runs"]
            or any(manifest[k] != v for k, v in SPLIT.items())):
        raise ValueError("Expected the approved single-layout study split")
    approved = {}
    for row in manifest["runs"]:
        name = row["id"]
        if name not in sources or name in approved:
            raise ValueError("Unknown or repeated recording")
        source = sources[name]
        if (row["review"] != "accepted" or not row["labels"]
                or row["run"] != source["run"] or row["rgbd_sha256"] != source["rgbd_sha256"]):
            raise ValueError("Review must approve the exact source trace")
        labels = {}
        for label in row["labels"]:
            k, intent = label["step"], label["intent"]
            if (type(k) is not int or not 600 <= k < source["steps"] or k in labels
                    or k not in source["boundaries"] or intent not in mlp.INTENTS):
                raise ValueError("Expected unique reviewed wrist decision boundaries")
            labels[k] = mlp.INTENTS.index(intent)
        approved[name] = labels
    return approved


def _trace(root, source):
    run = root/source["run"]
    path = run/"result/rgbd.hdf5"
    if _sha(path) != source["rgbd_sha256"]:
        raise ValueError("Public trace SHA-256 mismatch")
    with h5py.File(path, "r") as f:
        steps = source["steps"]
        if (not f.attrs["complete"] or f.attrs["policy_hz"] != 20
                or f.attrs["n_actions"] != steps or f.attrs["n_obs"] != steps+1
                or any(len(f[key]) != steps+1 for key in mlp.PUBLIC)):
            raise ValueError("Incomplete public wrist recording")
    return run


def _weights(counts):
    """Equal mass per eligible intent, then per recording exhibiting that intent."""
    runs = (counts > 0).sum(axis=0)
    eligible = runs >= 2
    mass = np.zeros_like(counts, dtype=float)
    mass[:, eligible] = 1/(eligible.sum()*runs[eligible]*np.maximum(counts[:, eligible], 1))
    return eligible, mass


def _group_weights(counts, groups):
    """A branch and its parent share one recording's mass and eligibility."""
    _, index = np.unique(groups, return_inverse=True)
    totals = np.zeros_like(counts)
    np.add.at(totals, index, counts)
    eligible, mass = _weights(totals)
    return eligible, mass[index]


def _learn(x, y, weight, eligible):
    # Full-batch, fixed initialization. Pad the small hidden layer to retain
    # the existing WristMLP checkpoint format. Disabled logits stay masked.
    rng = np.random.default_rng(0)
    w = rng.normal(size=(mlp.INPUTS, UNITS))/np.sqrt(mlp.INPUTS)
    v = rng.normal(size=(UNITS, len(mlp.INTENTS)))/np.sqrt(UNITS)
    v[:, ~eligible] = 0
    b = np.zeros(UNITS)
    c = np.where(eligible, 0., -1000.)
    for _ in range(EPOCHS):
        h, delta = mlp._forward(x, (w, b, v, c))
        delta[np.arange(len(y)), y] -= 1
        delta *= weight[:, None]
        hidden = (delta @ v.T)*(1-h*h)
        w -= .15*(x.T @ hidden + DECAY*w)
        v -= .15*(h.T @ delta + DECAY*v)
        b -= .15*hidden.sum(0)
        c -= .15*delta.sum(0)
    pad = (0, mlp.HIDDEN-UNITS)
    return mlp.WristMLP(np.pad(w, ((0, 0), pad)), np.pad(b, pad),
                        np.pad(v, (pad, (0, 0))), c)


def fit(manifest, root, catalog, gallery=GALLERY):
    """Return the model or None on insufficient support, plus a training receipt."""
    raw, listing = Path(manifest).read_bytes(), Path(gallery).read_bytes()
    sources = _catalog(Path(catalog).read_bytes(), listing)
    approved = _approved(json.loads(raw), sources)
    runs = {name: _trace(Path(root), sources[name]) for name in sorted(approved)}
    report = dict(SPLIT, manifest_sha256=hashlib.sha256(raw).hexdigest(),
                  catalog_sha256=CATALOG_SHA256, gallery_sha256=hashlib.sha256(listing).hexdigest())
    return _fit_reviewed(runs, approved, report)


def _fit_reviewed(runs, approved, report, groups=None):
    names = sorted(approved)
    counts = np.array([np.bincount(list(approved[name].values()), minlength=len(mlp.INTENTS))
                       for name in names])
    eligible, weight = _group_weights(counts, [groups[n] for n in names] if groups else names)
    mix = {intent: dict(reviewed=int(column.sum()), recordings=int((column > 0).sum()),
                        used=int(column.sum()) if ok else 0)
           for intent, column, ok in zip(mlp.INTENTS, counts.T, eligible)}
    report = dict(report, reviewed_recordings=len(names), reviewed_decisions=int(counts.sum()),
                  class_mix=mix, distinct_layouts=1, validation=None)
    if eligible.sum() < 2:
        for row in mix.values():
            row["used"] = 0
        return None, dict(report, status="abstain", trained_decisions=0)

    data = []
    for i, name in enumerate(names):
        labels = {k: t for k, t in approved[name].items() if eligible[t]}
        if labels:
            x, y = mlp._examples(runs[name], labels)
            data.append((x, y, weight[i, y]))
    x, y, weights = (np.concatenate(col) for col in zip(*data))
    model = _learn(x, y, weights, eligible)
    return model, dict(report, status="trained", trained_decisions=len(y),
                       trained_recordings=len(data), units=UNITS, l2=DECAY, epochs=EPOCHS)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "root", "catalog", "out"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--gallery", type=Path, default=GALLERY)
    args = parser.parse_args(argv)
    if args.out.exists():
        raise FileExistsError(args.out)
    model, report = fit(args.manifest, args.root, args.catalog, args.gallery)
    args.out.mkdir(parents=True)
    if model is not None:
        model.save(args.out/"model.npz")
        report["model_sha256"] = _sha(args.out/"model.npz")
    with (args.out/"report.json").open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
