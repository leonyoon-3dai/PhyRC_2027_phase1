"""Recheck a settled development slot using only public CP3 sensor readings.

The parent supplies geometric calibration only. A positive diagnostic allows
the caller to start a fresh wrist test, never to skip one or claim passage.
"""
import numpy as np

from participant.score_first import forearm_live as live, forearm_review as review, guide, hands, policy
from participant.score_first.operator_progress import OperatorProgress
from participant.score_first.retention import Retention
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS


def _public(obs, name, *, grips=False):
    required = set(review.PUBLIC)
    if grips:
        required.add("gripper_close_command")
    if not isinstance(obs, dict) or not required <= obs.keys() <= RGBD_FIELDS.keys():
        raise ValueError(f"{name}: expected public camera and pose fields")
    for key, value in obs.items():
        dtype, shape = RGBD_FIELDS[key]
        a = np.asarray(value)
        if a.shape != shape or a.dtype != dtype or not np.isfinite(a).all():
            raise ValueError(f"{name}: invalid {key}")
    if np.any(obs["depth"] < 0):
        raise ValueError(f"{name}: negative depth")
    for key in ("base_pose_world", "grasp_pose_base"):
        norm = np.linalg.norm(obs[key][:, 3:].astype(float), axis=1)
        if np.any(abs(norm-1) > .001):
            raise ValueError(f"{name}: invalid {key} quaternion")


def _calibrate(progress, initial, references):
    _public(initial, "initial")
    limbs = hands.estimate_limbs(initial)
    pair = hands.estimate_hands(initial)
    if limbs is None or pair is None:
        raise ValueError("Missing reset hand geometry")
    axis = np.cross(np.cross(pair[1]-pair[0], guide.UP), guide.UP)
    if np.linalg.norm(axis) <= .01 or (limbs[0, 0]-limbs[1, 0]) @ axis <= 0:
        raise ValueError("Ambiguous reset hand order")
    axes = [review._axis(limb) for limb in limbs]
    samples, steps = [], []
    if not 3 <= len(references) <= progress.depth._samples.maxlen:
        raise ValueError("Expected three to eight public reference frames")
    for step, obs in references:
        if type(step) is not int or step < 0 or (steps and step-steps[-1] < 10):
            raise ValueError("Invalid reference order or spacing")
        _public(obs, f"reference {step}")
        if "simulation_time_s" in initial and "simulation_time_s" in obs:
            dt = float(obs["simulation_time_s"])-float(initial["simulation_time_s"])
            if abs(dt-step/20) > 1e-4:
                raise ValueError(f"reference {step}: time disagrees with absolute step")
        points = live._reference_points(dict(review._views(obs)), axes)
        if points is None:
            raise ValueError(f"reference {step}: bare hands not visible")
        samples.append(points)
        steps.append(step)
    # Use the exact frames chosen on approach. Replaying the distance trigger
    # at a late, already covered hand could collect a different calibration.
    profiles = [review._profile(np.vstack([p[i] for p in samples])) for i in range(2)]
    progress.axis = axis/np.linalg.norm(axis)
    progress.reference = {key: np.asarray(value).copy() for key, value in initial.items()}
    progress.depth._axes = axes
    progress.depth._profiles = profiles
    progress.depth._reference_steps = steps


def _jaws(obs):
    return np.stack([policy.world(g[:3].astype(float), b.astype(float))
                     for g, b in zip(obs["grasp_pose_base"], obs["base_pose_world"])])


def _base_angles(before, restored):
    def unit(obs):
        q = obs["base_pose_world"][:, 3:].astype(float)
        return q/np.linalg.norm(q, axis=1, keepdims=True)
    dot = np.sum(unit(before)*unit(restored), axis=1)
    return np.rad2deg(2*np.arccos(np.clip(abs(dot), 0., 1.)))


def _wrist(side, cameras):
    # Report even a one-sided or inconclusive view to help diagnose a retry.
    result = dict(multi_view=bool(live._supported(side, cameras)), wrist_mm=side["wrist"],
                  upper=[], lower=[], required_views=list(cameras))
    for patch in side["patches"]:
        along, normal = patch["yz"]
        if (along >= max(70, side["wrist"]) and abs(normal) >= 18
                and patch["x"][0] <= -10 and patch["x"][1] >= 10):
            result["upper" if normal > 0 else "lower"].append(
                dict(along_mm=along, normal_mm=normal, views=sorted(patch["cameras"]),
                     overlap=patch["overlap"]))
    return result


def _snapshot(progress, obs, jaws):
    views = dict(review._views(obs))
    wrists = {}
    for name, axis, profile, cameras in zip(review.SIDES, progress.depth._axes,
                                            progress.depth._profiles, live.CAMERAS):
        wrists[name] = _wrist(review._side(views, axis, profile), cameras)
    # As in operator_sensors._wrist, measure colored surfaces within 63 mm
    # of the jaw. Require six returns in a view to reject isolated pixels.
    cloth = {name: dict(views=[], nearest_mm=None) for name in ("R0", "R1")}
    for cam, (_, _, world, valid, *_) in views.items():
        blue, yellow, _ = policy.colors(obs, cam)
        points = world[(blue | yellow)[valid]]
        if not len(points):
            continue
        for jaw, row in zip(jaws, cloth.values()):
            d = np.linalg.norm(points-jaw, axis=1)
            nearest = round(float(d.min())*1000, 2)
            if row["nearest_mm"] is None or nearest < row["nearest_mm"]:
                row["nearest_mm"] = nearest
            if np.count_nonzero(d < .063) >= 6:
                row["views"].append(cam)
    # Hands may be hidden. Keep the original wearer axis, compare jaw order
    # in that frame and demand evidence at BOTH fixed anatomical locations.
    along = jaws @ progress.axis
    order = [] if along[0] == along[1] else [f"R{i}" for i in np.argsort(along)]
    return dict(closed=np.asarray(obs["gripper_close_command"]).reshape(2).tolist(),
                jaw_order_left_to_right=order, cloth=cloth, wrists=wrists)


def restored_progress(initial, references, before, restored):
    """Return (fresh OperatorProgress, JSON diagnostic). Gate use on accepted.

    references are the original (absolute step, public observation) pairs in
    ForearmLive.reference_steps order. Supply the reset frame for initial.
    On acceptance the next call is progress.observe(restored, 0).
    """
    progress = OperatorProgress()
    reasons = []
    diagnostic = dict(accepted=False, reasons=reasons)
    try:
        _public(before, "before", grips=True)
        _public(restored, "restored", grips=True)
        _calibrate(progress, initial, references)
    except ValueError as exc:
        reasons.append(str(exc))
        return progress, diagnostic
    old, new = _jaws(before), _jaws(restored)
    movement = np.linalg.norm(new-old, axis=1)*1000
    angles = _base_angles(before, restored)
    a, b = _snapshot(progress, before, old), _snapshot(progress, restored, new)
    diagnostic.update(reference_steps=progress.depth._reference_steps.copy(),
                      jaw_delta_mm=movement.tolist(), base_angle_deg=angles.tolist(),
                      before=a, restored=b)
    if not a["jaw_order_left_to_right"] or a["jaw_order_left_to_right"] != b["jaw_order_left_to_right"]:
        reasons.append("Jaw order changed or ambiguous")
    for i, name in enumerate(("R0", "R1")):
        if not (a["closed"][i] and b["closed"][i]):
            reasons.append(f"{name} grip command open")
        if movement[i] > 20:
            reasons.append(f"{name} jaw moved over 20 mm")
        if angles[i] > 5:
            reasons.append(f"{name} base rotated over 5 degrees")
        if len(b["cloth"][name]["views"]) < 2:
            reasons.append(f"{name} missing multi-view cloth near grip")
    for side, wrist in b["wrists"].items():
        if not wrist["multi_view"]:
            reasons.append(f"{side} wrist missing multi-view support")
    diagnostic["accepted"] = not reasons
    return progress, diagnostic


def supported_start(state):
    """Check a live retention report before the first new elbow dispatch.

    A pre-elbow report can contain two tests only while both commands remain
    closed. Opening either jaw clears Retention.tests. Never use the later
    elbow_started latch as evidence of a fresh 0.50 s hold.
    """
    if isinstance(state, Retention):
        if state.step < 0 or not state.closed:
            return False
        state = state.report()
    if (not isinstance(state, dict) or state.get("status") != "tracking"
            or state.get("elbow_started") is not None or "dressing" in state
            or not all(state.get(k) for k in ("right", "left", "sustained", "elbow_allowed"))):
        return False
    for key in ("closed", "gripper_close_command"):
        if key in state:
            closed = np.asarray(state[key])
            if closed.dtype != bool or closed.size not in (1, 2) or not closed.all():
                return False
    since, intervals, tests = (state.get(k) for k in ("both_since", "intervals", "tests"))
    if (type(since) is not int or since < 0 or type(intervals) is not int or intervals < 10
            or not isinstance(tests, dict) or set(tests) != set(review.SIDES)):
        return False
    step = since+intervals
    for test in tests.values():
        if not isinstance(test, dict):
            return False
        start, end, travel = (test.get(k) for k in ("start", "end", "inward_mm"))
        if (test.get("jaw") not in ("R0", "R1")
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= step-10
                or type(travel) not in (int, float) or not 5 <= travel <= 10):
            return False
    return {t.get("jaw") for t in tests.values()} == {"R0", "R1"}
