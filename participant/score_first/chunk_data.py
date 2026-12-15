"""Shared public observation encoding and 20 Hz wrist demonstration windows."""
import numpy as np
from PIL import Image

from . import wrist_mlp as mlp


HORIZON = 10


def observation(obs, limbs, front):
    """Overview, R0 wrist, R1 wrist and 32 scalars for both training and inference.

    First 30 channels are current wearer-relative wrist features, including
    depth visibility. Last two are commanded R0 and R1 wrist pitches / pi.
    No action history, decision metadata, clock or episode identity is emitted.
    """
    rgb = np.asarray(obs["rgb"])
    if rgb.shape != (5, 256, 256, 3) or rgb.dtype != np.uint8:
        raise ValueError("Expected the five public RGB frames")
    images = np.stack([np.asarray(Image.fromarray(a).resize((224, 224), Image.Resampling.BILINEAR))
                       for a in rgb[:3]])
    current = mlp.History(limbs, front).update(obs)[:mlp.WIDTH]
    pitch = np.asarray(obs["controller_target"], float)[:, 3]/np.pi
    state = np.concatenate((current, pitch)).astype(np.float32)
    if state.shape != (32,) or not np.isfinite(state).all():
        raise ValueError("Invalid public wrist state")
    return images, state


def _training(manifest, catalog, gallery):
    """The reviewed 157 starts have been checked against the full dispatch log.

    For each of them the next catalog boundary is exactly the end of that
    dispatch. This would not hold for arbitrary selections or other logs.
    """
    import hashlib
    import json
    from . import wrist_prior_fit as prior

    sources = prior._catalog(catalog, gallery)
    review = json.loads(manifest)
    approved = prior._approved(review, sources)
    canonical = json.dumps(review, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != REVIEW_SHA256:
        raise ValueError("Expected the reviewed wrist chunk selection")
    return sources, approved


REVIEW_SHA256 = "ba17222132e46421adf575875170c7430dd7e8a5361be20fc68a67eb6cec3382"
STRIDE = 3


def _anchors(trace):
    from . import hands

    for k in range(12):
        frame = {key: trace[key][k] for key in ("base_pose_world", "rgb", "depth", "depth_valid")}
        limbs, pair = hands.estimate_limbs(frame), hands.estimate_hands(frame)
        if limbs is not None and pair is not None:
            axis = np.cross(pair[1]-pair[0], [0., 0., 1.])
            if np.linalg.norm(axis) > .01:
                return limbs, axis/np.linalg.norm(axis)
    raise ValueError("Missing visible hand anchors at reset")


def _windows(trace, start, stop):
    """Targets begin at action k, which takes observation k to observation k+1."""
    from . import policy, transfer

    actions = trace["actions"][start:stop]
    times = trace["simulation_time_s"][start:stop+1]
    if (actions.shape != (stop-start, 2, 9) or actions.dtype != np.float32
            or not np.all(np.abs(actions) <= 1)
            or not np.array_equal(actions, trace["previous_action"][start+1:stop+1])
            or not np.allclose(np.diff(times), .05, rtol=0, atol=1e-7)
            or not np.all(trace["gripper_close_command"][start:stop+1])
            or np.any(actions[:, :, 8] < -.5)):
        raise ValueError("Inconsistent clock, action alignment or grip during reviewed entry")
    poses = {key: trace[key][start:stop+1] for key in ("base_pose_world", "grasp_pose_base")}
    jaws = np.stack([transfer.grasp_positions({k: v[i] for k, v in poses.items()}, policy)
                     for i in range(stop-start+1)])
    if not np.isfinite(jaws).all():
        raise ValueError("Missing measured gripper motion")
    # Use at least three valid commands. Omit pure holds and windows in
    # which neither gripper moved a millimetre over the commanded interval.
    for i in range(0, stop-start-2, STRIDE):
        part = actions[i:i+HORIZON]
        travel = np.linalg.norm(jaws[i+1:i+len(part)+1]-jaws[i], axis=2)
        if np.max(np.abs(part[:, :, :8])) < 1e-4 or travel.max() < .001:
            continue
        valid = np.arange(HORIZON) < len(part)
        target = np.zeros((HORIZON, 18), dtype=np.float32)
        target[valid] = part.reshape(-1, 18)
        yield start+i, target, valid


def prepare(manifest, catalog, root, gallery):
    """Extract only approved windows. Retain the source index and public step."""
    from pathlib import Path
    from . import wrist_prior_fit as prior

    sources, approved = _training(Path(manifest).read_bytes(), Path(catalog).read_bytes(),
                                  Path(gallery).read_bytes())
    runs = {name: prior._trace(Path(root), source) for name, source in sources.items()}
    return _prepare_reviewed(runs, approved, _dispatch_ends(sources))


def _dispatch_ends(sources):
    return {name: dict(zip(s["boundaries"], s["boundaries"][1:]+[s["steps"]]))
            for name, s in sources.items()}


def _prepare_reviewed(runs, approved, stops, groups=None):
    import h5py
    from . import wrist_prior_fit as prior

    names = sorted(runs)
    rows = []
    counts = np.zeros((len(names), len(mlp.INTENTS)), dtype=int)
    for index, name in enumerate(names):
        ends = stops[name]
        with h5py.File(runs[name]/"result/rgbd.hdf5", "r") as trace:
            limbs, front = _anchors(trace)
            for start, intent in sorted(approved[name].items()):
                windows = list(_windows(trace, start, ends[start]))
                if windows:
                    counts[index, intent] += 1
                for step, actions, valid in windows:
                    frame = {key: trace[key][step] for key in mlp.PUBLIC}
                    images, state = observation(frame, limbs, front)
                    rows.append((images, state, actions, valid, index, step, intent, len(windows)))

    # Equal mass per intent, source group and decision, shared across its starts.
    eligible, weight = prior._group_weights(counts, [groups[n] for n in names] if groups else names)
    rows = [r for r in rows if eligible[r[6]]]
    if not rows:
        raise ValueError("No eligible moving decisions from distinct recordings")
    images, states, actions, valid, runs, steps, intents, copies = map(np.stack, zip(*rows))
    return dict(images=images, states=states, actions=actions, valid=valid, run_index=runs,
                steps=steps, weights=(weight[runs, intents]/copies).astype(np.float32))


def main(argv=None):
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("manifest", "catalog", "root", "gallery", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists():
        raise FileExistsError(args.out)
    data = prepare(args.manifest, args.catalog, args.root, args.gallery)
    with args.out.open("xb") as stream:
        np.savez(stream, **data)
    print(json.dumps(dict(chunks=len(data["steps"]), valid_targets=int(data["valid"].sum()),
                          by_recording=np.bincount(data["run_index"]).tolist())))


if __name__ == "__main__":
    main()
