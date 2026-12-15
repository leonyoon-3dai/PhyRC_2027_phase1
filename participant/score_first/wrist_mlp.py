"""Optional NumPy wrist intent advisor. No baseline or action dependencies.

Call History.update once per public 20 Hz frame. Pass the resulting vector
and the controller's independently allowed intents to WristMLP.suggest. A
suggestion cannot authorize a grip change, a retention test or an elbow pull.

fit takes two lists of (run_dir, review_json_path) pairs, both drawn from
independent training captures. Each external review contains
{"review":"accepted", "capture_manifest_sha256":"...", "labels":[
    {"step":1042, "intent":"align"}, {"step":1054, "intent":"lift"}]}.
Use only individually reviewed wrist decisions. Here lift means raising the
far lip at a fingertip. Preserve means maintaining the current support.
"""
from collections import deque
import hashlib
import json
from pathlib import Path

import numpy as np

from . import policy, tip_sections, transfer


INTENTS = ("align", "lift", "preserve", "recover")
PUBLIC = ("rgb", "depth", "depth_valid", "base_pose_world", "grasp_pose_base",
          "gripper_close_command", "controller_target", "fingertip_origin_distance",
          "simulation_time_s")
LAG = 4
WIDTH = 2*15  # two anatomical hands
INPUTS = WIDTH*2 + 1
HIDDEN = 16


def _hand(obs, row):
    """Dimensionless features in wearer coordinates, with explicit visibility."""
    robot = int(row["jaw"][1])
    band = row["at_tip20"] or row["nearest_40_80"]
    x = np.zeros(15)
    x[:3] = np.asarray(row["jaw_minus_tip_W"])/200
    x[3] = obs["gripper_close_command"][robot, 0]
    x[4] = obs["controller_target"][robot, 4]/np.pi
    x[5] = obs["fingertip_origin_distance"][robot, 0]/.12
    if band:
        lips = np.asarray(band["lips_minus_tip_W"])
        x[6:11] = [1, row["at_tip20"] is not None, lips[0, 0]/100,
                   band["signed_gap_30deg"]/100, band["two_robot_fraction"]]
        x[11:] = lips[:, 1:].ravel()/150
    return x


class History:
    """One per episode, using the same frozen public arm estimates as Entry."""

    def __init__(self, limbs, front):
        self.limbs, self.front = np.asarray(limbs, float), np.asarray(front, float)
        if (self.limbs.shape != (2, 3, 3) or not np.isfinite(self.limbs).all()
                or self.front.shape != (3,) or not np.isclose(np.linalg.norm(self.front), 1.)):
            raise ValueError("Need visible reset arms and a unit wearer direction")
        self.frames = deque(maxlen=LAG)
        self.clock = None

    def update(self, obs):
        clock = float(np.asarray(obs["simulation_time_s"]).item())
        jaws = transfer.grasp_positions(obs, policy)
        rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
        if rows is None or not np.isfinite(clock):
            raise ValueError("Missing public poses or time")
        x = np.concatenate([_hand(obs, rows[s]) for s in ("left", "right")])
        if not np.isfinite(x).all():
            raise ValueError("Nonfinite wrist observation")
        if self.clock is None or abs(clock-self.clock-.05) > 1e-7:
            self.frames.clear()
        self.clock = clock
        x = np.clip(x, -3, 3)
        valid = len(self.frames) == LAG
        delta = x-self.frames[0] if valid else np.zeros_like(x)
        self.frames.append(x)
        return np.r_[x, delta, float(valid)].astype(np.float32)


def _forward(x, params):
    w, b, v, c = params
    h = np.tanh(x @ w + b)
    scores = h @ v + c
    p = np.exp(scores-scores.max(axis=-1, keepdims=True))
    return h, p/p.sum(axis=-1, keepdims=True)


class WristMLP:
    def __init__(self, w, b, v, c):
        self.params = tuple(np.asarray(a, float) for a in (w, b, v, c))
        shapes = ((INPUTS, HIDDEN), (HIDDEN,), (HIDDEN, len(INTENTS)), (len(INTENTS),))
        for a, shape in zip(self.params, shapes):
            if a.shape != shape or not np.isfinite(a).all() or abs(a).max() > 1e6:
                raise ValueError("Invalid wrist model parameters")

    def suggest(self, features, *, allowed, minimum=.60):
        """Abstain on weak or forbidden predictions. Never reassign their mass."""
        x = np.asarray(features, float)
        if (x.shape != (INPUTS,) or not np.isfinite(x).all() or abs(x).max() > 6
                or not 0 <= minimum <= 1):
            raise ValueError("Invalid features or confidence threshold")
        _, p = _forward(x, self.params)
        k = int(p.argmax())
        return INTENTS[k] if p[k] >= minimum and INTENTS[k] in allowed else None

    def save(self, path):
        with Path(path).open("xb") as stream:
            np.savez(stream, intents=INTENTS, w=self.params[0], b=self.params[1],
                     v=self.params[2], c=self.params[3])

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as data:
            if tuple(data["intents"]) != INTENTS:
                raise ValueError("Unexpected wrist intent order")
            return cls(*(data[k] for k in ("w", "b", "v", "c")))


def _verify(run):
    # Training-only dependencies stay out of the inference path.
    from .train_wrist import verify_run
    return verify_run(run)


def _review(run, path):
    from participant.initial_experiment.training_capture import CAPTURE_IDENTITY, RESERVED_SEEDS

    manifest = _verify(run)
    seed = manifest["root_seed"]
    expected = dict(CAPTURE_IDENTITY, cli_usage_model=CAPTURE_IDENTITY["model_id"],
                    purpose="training_collection", split="train", source=run.name,
                    source_group=f"astra-training-seed-{seed}", operator_source="gpt",
                    complete=True, steps=3000, first_new_action=0, replayed_before_capture=0)
    if (type(seed) is not int or seed < 0 or seed in RESERVED_SEEDS
            or manifest.get("parent") is not None
            or any(manifest.get(k) != v for k, v in expected.items())):
        raise ValueError("Expected an independent training capture with verified ancestry")
    digest = hashlib.sha256((run/"capture/capture.json").read_bytes()).hexdigest()
    review = json.loads(path.read_bytes())
    if review.get("review") != "accepted" or review.get("capture_manifest_sha256") != digest:
        raise ValueError("Review must accept this exact capture")
    decisions = json.loads((run/"guide-decisions.json").read_bytes())
    boundaries = {d["step"] for d in decisions["choices"]
                  if d["decision"]["stage"] in ("open", "align", "thread", "retain", "recover")}
    labels = {}
    for row in review["labels"]:
        k, intent = row["step"], row["intent"]
        if type(k) is not int or k not in boundaries or k in labels or intent not in INTENTS:
            raise ValueError("Expected unique, reviewed wrist decision boundaries")
        labels[k] = INTENTS.index(intent)
    if not labels:
        raise ValueError("Missing reviewed wrist intents")
    return manifest, labels


def _examples(run, labels):
    import h5py
    from . import hands

    with h5py.File(run/"result/rgbd.hdf5", "r") as trace:
        def frame(k):
            return {key: trace[key][k] for key in PUBLIC}

        for k in range(min(12, min(labels)+1)):
            obs = frame(k)
            limbs = hands.estimate_limbs(obs)
            pair = hands.estimate_hands(obs)
            if limbs is not None and pair is not None:
                front = np.cross(pair[1]-pair[0], [0., 0., 1.])
                history = History(limbs, front/np.linalg.norm(front))
                break
        else:
            raise ValueError("Missing public reset anchors")
        # Read only the causal windows. Labels never enter the observations.
        needed = {k for end in labels for k in range(max(0, end-LAG), end+1)}
        x, y = [], []
        for k in sorted(needed):
            features = history.update(frame(k))
            if k in labels:
                x.append(features)
                y.append(labels[k])
    return np.asarray(x, float), np.asarray(y)


def fit(train, validation, *, epochs=200):
    """Fit on reviewed roots only. Evaluate once on disjoint training roots."""
    if not train or not validation or type(epochs) is not int or epochs < 1:
        raise ValueError("Need separate fit and validation episodes and positive epochs")
    roots, sources, traces = set(), set(), set()
    folds = []
    for split in (train, validation):
        fold = []
        for run, review in split:
            run = Path(run)
            m, labels = _review(run, Path(review))
            if (m["source_group"] in roots or m["source"] in sources
                    or m["rgbd_sha256"] in traces):
                raise ValueError("Repeated training family, source or trace")
            roots.add(m["source_group"])
            sources.add(m["source"])
            traces.add(m["rgbd_sha256"])
            fold.append((run, labels))
        folds.append(fold)

    # Give each independent episode equal total weight.
    data = [_examples(*item) for item in folds[0]]
    x, y = (np.concatenate(column) for column in zip(*data))
    if len(np.unique(y)) < 2:
        raise ValueError("Need distinct reviewed intents to learn a decision")
    weights = np.concatenate([np.full(len(t), 1/(len(data)*len(t))) for _, t in data])
    rng = np.random.default_rng(0)
    w = rng.normal(size=(INPUTS, HIDDEN))/np.sqrt(INPUTS)
    v = rng.normal(size=(HIDDEN, len(INTENTS)))/np.sqrt(HIDDEN)
    b, c = np.zeros(HIDDEN), np.zeros(len(INTENTS))
    for _ in range(epochs):
        h, grad = _forward(x, (w, b, v, c))
        grad[np.arange(len(y)), y] -= 1
        grad *= weights[:, None]
        hidden = (grad @ v.T)*(1-h*h)
        w -= .1*(x.T @ hidden + 1e-4*w)
        b -= .1*hidden.sum(0)
        v -= .1*(h.T @ grad + 1e-4*v)
        c -= .1*grad.sum(0)

    model = WristMLP(w, b, v, c)
    accuracy = []
    for item in folds[1]:
        inputs, targets = _examples(*item)
        _, p = _forward(inputs, model.params)
        accuracy.append(np.mean(p.argmax(axis=1) == targets))
    return model, dict(train_episodes=len(data), train_decisions=len(y),
                       validation_episodes=len(accuracy), validation_top1=float(np.mean(accuracy)))
