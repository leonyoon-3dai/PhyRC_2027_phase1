"""Conservative 20 Hz body-hem crossing evidence from public RGB-D only.

Each observation needs a visible hand and two separate lips of the supported
yellow hem in the near wrist AND opposite head camera. Treat estimates as
review cues. They do not prove sleeve passage or replace independent review.
"""
import numpy as np
from scipy import ndimage


SIDES = ("right", "left")  # wearer, independent of the current robot order
HZ = 20


def _anchored(points, jaw):
    """Keep yellow patches connected to the gripped corner in a 1 cm grid."""
    delta = points - jaw
    near = delta[np.linalg.norm(delta, axis=1) < .23]
    if len(near) < 8:
        return np.empty((0, 3))
    bins = tuple((np.rint(near/.01).astype(int)+23).T)
    occupied = np.zeros((47, 47, 47), bool)
    occupied[bins] = True
    labels, _ = ndimage.label(occupied, structure=np.ones((3, 3, 3)))
    ids = labels[bins]
    supported = ids[np.linalg.norm(near, axis=1) < .065]
    return near[np.isin(ids, supported)] + jaw


def _view(obs, geometry, cam, jaw, limb):
    """Return two lip coordinates (elbowward, up) relative to the fingertip."""
    tip, wrist, elbow = limb
    along = elbow-tip
    along /= np.linalg.norm(along)
    across = np.cross([0., 0., 1.], along)
    across /= np.linalg.norm(across)
    frame = np.column_stack((across, along, np.cross(along, across)))
    depth = obs["depth"][cam, ..., 0]
    lo, hi = (.03, 3.) if cam < 3 else (.05, 5.)
    valid = obs["depth_valid"][cam, ..., 0].astype(bool) & (depth > lo) & (depth < hi)
    r, g, b = obs["rgb"][cam].astype(np.int16).transpose(2, 0, 1)
    skin = valid & (r > 165) & (r-g > 3) & (r-b > 1) & (r-b < 40)
    hand = (geometry.cloud(obs, cam, skin)-tip) @ frame
    length = np.linalg.norm(wrist-tip)
    hand = hand[(abs(hand[:, 0]) < .045) & (abs(hand[:, 2]) < .045)
                & (hand[:, 1] > -.015) & (hand[:, 1] < length+.015)]
    if len(hand) < 6:
        return "hand_hidden", None
    _, yellow, _ = geometry.colors(obs, cam)
    pts = _anchored(geometry.cloud(obs, cam, valid & yellow), jaw)
    section = (pts-tip) @ frame
    section = section[(abs(section[:, 0]) < .035) & (section[:, 1] > -.14)
                      & (section[:, 1] < np.linalg.norm(elbow-tip)) & (abs(section[:, 2]) < .18)]
    if len(section) < 8:
        return "no_supported_band", None
    # Two distinct ribbons crossing this arm, not several folds or a
    # vertically continuous band split into artificial upper/lower halves.
    section = section[section[:, 2].argsort()]
    gaps, = np.nonzero(np.diff(section[:, 2]) > .016)
    if len(gaps) != 1:
        return "inseparable", None
    lips = np.split(section, gaps+1)
    for lip in lips:
        if len(lip) < 4 or lip[:, 0].min() > -.012 or lip[:, 0].max() < .012:
            return "fold_or_partial_band", None
    edges = np.array([np.median(lip[:, 1:], axis=0) for lip in lips])
    if abs(edges[0, 0]-edges[1, 0]) > .09:
        return "different_depths", None
    # Require clearance at both inner edges, including a depth-error margin.
    # The visible patch may sample only one surface of the hand.
    low, high = lips[0][-1, 2], lips[1][0, 2]
    if low > .025:
        relation = "above"
    elif high < -.025:
        relation = "below"
    elif low < min(-.030, hand[:, 2].min()-.008) and high > max(.030, hand[:, 2].max()+.008):
        relation = "open"
    else:
        return "no_clearance", None
    return relation, edges


def _consensus(near, opposite, length):
    if near[1] is None or opposite[1] is None or near[0] != opposite[0]:
        return "unknown"
    if np.max(np.abs(near[1]-opposite[1])) > .025:
        return "unknown"
    progress = np.array([near[1][:, 0], opposite[1][:, 0]])
    if progress.max() < -.008:
        return "outside"
    if near[0] != "open":
        return "miss" if progress.min() > .008 else "unknown"
    if progress.min() > length+.008:
        return "wrist"
    if progress.min() > .008 and progress.max() < length-.008:
        return "partial"
    # A lip is crossing a landmark. Keep following this same visible gap,
    # without counting it as a completed crossing.
    return "crossing"


class WristTracker:
    def __init__(self, limbs, geometry):
        self.limbs = limbs
        self.geo = geometry
        self.last = None
        self._reset()

    def _reset(self):
        self.state = ["unknown", "unknown"]
        self.baseline = [None, None]
        self.probe = [None, None]
        self.first = None
        self.intervals = 0
        self.mapping = None
        self.edges = [None, None]

    def observe(self, step, obs):
        jaws = np.stack([self.geo.world(g[:3], p) for g, p in zip(
            obs["grasp_pose_base"], obs["base_pose_world"])])
        # A deliberate half turn can swap the robots. Keep anatomical
        # order fixed and reject ambiguous assignments or discontinuities.
        readings = ["unknown", "unknown"]
        views = {}
        if self.last is not None and step <= self.last:
            raise ValueError("Expected strictly increasing observation steps")
        if self.last != step-1:
            self._reset()
        if self.limbs is not None:
            distance = np.linalg.norm(jaws[None, :, :]-self.limbs[:, None, 1], axis=-1)
            margin = distance.trace() - distance[:, ::-1].trace()
            if abs(margin) >= .04:
                mapping = (1, 0) if margin > 0 else (0, 1)
                if self.mapping != mapping:
                    self._reset()
                    self.mapping = mapping
                jaws = jaws[list(mapping)]
                for i, robot in enumerate(mapping):
                    views[SIDES[i]] = dict(robot=robot, distance_m=round(float(distance[i, robot]), 4))
                    if distance[i, robot] > .38:
                        self.edges[i] = None
                        continue
                    limb = self.limbs[i]
                    near = _view(obs, self.geo, robot+1, jaws[i], limb)
                    opposite = _view(obs, self.geo, 4-robot, jaws[i], limb)
                    cue = _consensus(near, opposite, np.linalg.norm(limb[1]-limb[0]))
                    edge = None if cue == "unknown" else (near[1]+opposite[1])/2
                    if (edge is not None and self.edges[i] is not None
                            and np.max(np.abs(edge-self.edges[i])) > .04):
                        # Do not stitch two different folds into one passage.
                        cue, edge = "unknown", None
                    self.edges[i] = edge
                    readings[i] = cue
                    views[SIDES[i]].update(wrist=near[0], opposite_head=opposite[0], cue=cue,
                                           lips_m=None if edge is None else edge.round(4).tolist())
        return dict(self._update(step, readings, jaws), views=views)

    def _advance(self, step, i, cue, jaws):
        old = self.state[i]
        inside = old in ("entered", "seated")
        if cue in ("outside", "miss", "unknown"):
            return "withdrawn" if inside and cue != "unknown" else cue
        if cue == "crossing":
            return "unknown" if inside else old
        if cue == "partial":
            if inside:
                return "withdrawn"
            return "partial" if old in ("outside", "partial") else "unknown"
        if cue != "wrist":
            raise ValueError("Unrecognized wrist observation")
        if old == "partial":
            self.baseline[i] = jaws.copy()
            self.probe[i] = None
            return "entered"
        if not inside:
            return "unknown"
        if old == "seated":
            return old
        # Verify actual opposite motion and a reduction in jaw separation.
        # Never infer seating from elapsed time, held commands or stillness.
        start = self.baseline[i]
        moved = np.linalg.norm(jaws[1-i]-start[1-i])
        slack = np.linalg.norm(start[1]-start[0])-np.linalg.norm(jaws[1]-jaws[0])
        if .005 <= moved <= .010 and slack > .002:
            trial = self.probe[i]
            if trial is None or np.linalg.norm(jaws[1-i]-trial[1]) > .002:
                self.probe[i] = (step, jaws[1-i].copy())
            elif step-trial[0] >= 2:
                return "seated"
        else:
            self.probe[i] = None
        return old

    def _update(self, step, readings, jaws):
        """Advance once per observation. Ten intervals require eleven samples."""
        self.last = step
        was_both = self.state == ["seated", "seated"]
        current = [self._advance(step, i, cue, jaws) for i, cue in enumerate(readings)]
        if self.first is not None and current[self.first] != "seated":
            self.first = None
        if self.first is None:
            for i in range(2):
                if current[i] == "seated" and readings[1-i] == "outside":
                    self.first = i
        self.state = current
        both = current == ["seated", "seated"] and self.first is not None
        self.intervals = self.intervals+1 if both and was_both else 0
        return dict(step=step, right=current[0], left=current[1],
                    first=None if self.first is None else SIDES[self.first],
                    hold_intervals=self.intervals, confirmed=self.intervals >= 10)


def analyze(path):
    """Read only the public trace, never results, simulator logs or metadata."""
    import h5py
    from participant.score_first import hands, policy
    from participant.table_pickup_pilot.eval_isaac import verify_rgbd

    with h5py.File(path, "r") as f:
        verify_rgbd(path, f["actions"][:])
        n = int(f.attrs["n_obs"])
        keys = ("base_pose_world", "grasp_pose_base", "depth", "depth_valid", "rgb")
        # Read large images just in time, only if a gripper approaches
        # its assigned hand. The initial overview is needed for registration.
        class Observation(dict):
            def __missing__(self, key):
                if key not in keys:
                    raise KeyError(key)
                self[key] = f[key][step]
                return self[key]

        limbs = None
        for step in range(min(n, 12)):
            limbs = hands.estimate_limbs({k: f[k][step] for k in keys})
            if limbs is not None:
                break
        tracker = WristTracker(limbs, policy)
        frames = []
        for step in range(n):
            frames.append(tracker.observe(step, Observation()))
    return dict(reader="wrist-rgbd-v1", hz=HZ, limbs=None if limbs is None else limbs.tolist(),
                max_hold_s=max(r["hold_intervals"] for r in frames)/HZ, frames=frames)


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = analyze(args.trace)
    with args.output.open("x") as dest:
        json.dump(report, dest, allow_nan=False)
    print(report["frames"][-1], "maximum hold (s)", report["max_hold_s"])
