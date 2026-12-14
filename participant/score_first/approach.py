"""Compare approach timing and candidate openings using the public 20 Hz trace.

This reports geometry visible before hand contact. A positive result only
supports alignment for a short probe. See wrist.py for actual crossing evidence.
"""
import argparse
import json
from pathlib import Path

import h5py
import numpy as np

from participant.score_first import facing, guide, hands, policy
from participant.score_first.check_zip import digest
from participant.table_pickup_pilot.eval_isaac import verify_rgbd

KEYS = ("rgb", "depth", "depth_valid", "base_pose_world", "grasp_pose_base")
HZ = 20


def windows(rows):
    """Consecutive geometrically consistent candidates, without bridging misses."""
    spans = []
    previous = None
    for item in rows:
        if not item.get("probe_ok"):
            previous = None
            continue
        if (previous is None or item["step"] != previous["step"]+1
                or np.linalg.norm(np.subtract(item["center_m"], previous["center_m"])) > .024
                or abs(item["angle"]-previous["angle"]) > np.deg2rad(15)+1e-6):
            spans.append([item["step"], item["step"]])
        else:
            spans[-1][1] = item["step"]
        previous = item
    return spans


def summarize(rows):
    close = [item for item in rows if 0 <= item["stand_off_mm"] <= 200 and item["aligned"]]
    oblique = next((item["step"]/HZ for item in rows if item.get("oblique")
                    and 0 <= item["stand_off_mm"] <= 200), None)
    spans = windows(rows)
    confirmed = [item for item in rows if item.get("probe_ok")]
    raw = [item["unfiltered"] for item in rows if "unfiltered" in item]
    raw_spans = windows(raw)
    return dict(observations=len(rows),
                first_within_200mm_s=close[0]["step"]/HZ if close else None,
                first_oblique_within_200mm_s=oblique,
                measured=sum("gap" in item for item in rows),
                probe_candidates=len(confirmed),
                unfiltered_candidates=len(raw),
                unfiltered_longest_s=max((b-a for a, b in raw_spans), default=0)/HZ,
                resolved_sections=sum(r.get("resolved_sections", 0) for r in rows),
                inward_sections=sum(r.get("inward_sections", 0) for r in rows),
                straight_candidates=sum(bool(r.get("straight_ok")) for r in rows),
                longest_consistent_s=max((b-a for a, b in spans), default=0)/HZ,
                windows_steps=spans)


def measure(obs, geo, front, tips, k, lift=False, diagonal=False, scoop=False, middle=False):
    jaws = np.stack([geo.world(g[:3], pose) for g, pose in zip(
        obs["grasp_pose_base"], obs["base_pose_world"])])
    # Signed distance from the jaw midpoint to the fingertip plane is an
    # approach metric, not the gap between cloth and either hand.
    delta = jaws[1]-jaws[0]
    result = dict(step=k, stand_off_mm=float((jaws.mean(0)-tips.mean(0)) @ front*1000),
                  aligned=bool(abs(delta @ np.cross(front, guide.UP)) >= .27
                               and abs(delta @ front) <= .1))
    if diagonal:
        # Retain the original flat alignment measure above, including its
        # 270 mm minimum. Read narrower openings during oblique holds too.
        result["jaw_delta_mm"] = np.round(1000*delta @ np.column_stack(
            (np.cross(front, guide.UP), front, guide.UP)), 2).tolist()
        result["jaw_span_mm"] = float(1000*np.linalg.norm(delta))
        result["oblique"] = bool(abs(result["jaw_delta_mm"][0]) >= (180 if middle else 210)
                                 and abs(delta @ front) <= .100)
    if result["aligned"] or result.get("oblique", False):
        # Preserve the historical tilted search as a separate measurement.
        # A directionally correct section does not establish a complete path.
        parts = list(facing.sections(obs, geo, jaws, front, short=True) if middle
                     else facing.sections(obs, geo, jaws, front))
        visible = [p for p in parts if p is not None]
        result.update(resolved_sections=len(visible),
                      inward_sections=sum(int(p.normal @ facing.RAY < 0) for p in visible))
        straight = facing.select(parts, jaws, front)
        if straight is not None:
            result.update(straight_gap_mm=1000*straight["gap"],
                          straight_span_mm=1000*straight["span"],
                          straight_center_m=straight["center"].tolist(),
                          straight_ok=bool(guide.viable(straight) and
                                           guide.clear_probe(obs, geo, straight, front)))
        # Apply the V9.09 fit to exactly the same observations. This
        # separates a change in detection from a change in visible shape.
        raw = guide.slot(obs, geo, jaws, front, False)
        if guide.viable(raw) and guide.clear_probe(obs, geo, raw, front):
            result["unfiltered"] = dict(step=k, probe_ok=True, angle=raw["angle"],
                                         center_m=raw["center"].tolist())
        detector = guide.lift_slot if lift else guide.slot
        target = detector(obs, geo, jaws, front)
        if scoop:
            # Retain the earlier ranking for comparison, and apply the
            # same visibility and depth checks to the new scan choice.
            if guide.viable(target) and guide.clear_probe(obs, geo, target, front):
                result["lift_ok"] = True
            target = guide.scoop_slot(obs, geo, jaws, front, tips, short=middle)
        if target is not None:
            center = target["center"]
            to_tips = np.linalg.norm(tips-center, axis=1)
            result.update({key: float(target[key]) for key in ("gap", "span", "angle", "support", "tilted")})
            result.update(center_m=center.tolist(),
                          nearest_hand=guide.SIDES[int(to_tips.argmin())],
                          nearest_tip_mm=float(to_tips.min()*1000),
                          probe_ok=bool(guide.viable(target) and guide.clear_probe(obs, geo, target, front)))
    return result


def analyze(trace, start, stop=None, lift=False, diagonal=False, scoop=False, middle=False):
    with h5py.File(trace, "r") as f:
        verify_rgbd(trace, f["actions"][:])
        end = len(f["actions"]) if stop is None else stop
        if not 0 <= start <= end <= len(f["actions"]):
            raise ValueError("Invalid public observation interval")

        def row(k):
            return {name: f[name][k] for name in KEYS}

        pair = limbs = None
        for k in range(min(12, start+1)):
            if pair is None:
                pair = hands.estimate_hands(row(k))
            if limbs is None:
                limbs = hands.estimate_limbs(row(k))
            if pair is not None and limbs is not None:
                break
        if pair is None or limbs is None:
            raise ValueError("Fingertip estimates unavailable")
        front = np.cross(pair[1]-pair[0], guide.UP)
        front /= np.linalg.norm(front)
        frames = [measure(row(k), policy, front, limbs[:, 0], k, lift, diagonal, scoop, middle)
                  for k in range(start, end+1)]
    summary = summarize(frames)
    if scoop:
        summary["lift_candidates"] = sum(r.get("lift_ok", False) for r in frames)
    return dict(hz=HZ, prefer_viable=lift, diagonal=diagonal, scoop=scoop, middle=middle,
                start=start, stop=end, public_trace_sha256=digest(trace),
                facing_sha256=digest(Path(facing.__file__)),
                guide_sha256=digest(Path(guide.__file__)), reader_sha256=digest(Path(__file__)),
                summary=summary, frames=frames)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=int, default=900)
    parser.add_argument("--stop", type=int)
    parser.add_argument("--lift", action="store_true", help="Use V9.12 geometry ranking")
    parser.add_argument("--diagonal", action="store_true", help="Include V9.14 oblique holds")
    parser.add_argument("--scoop", action="store_true", help="Use V9.15 wrist-aware scan ranking")
    parser.add_argument("--middle", action="store_true", help="Include V9.16 short supported spans")
    args = parser.parse_args()
    scoop = args.scoop or args.middle
    report = analyze(args.trace, args.start, args.stop, args.lift or args.diagonal or scoop,
                     args.diagonal or scoop, scoop, args.middle)
    serialized = json.dumps(report, allow_nan=False)
    with args.output.open("x") as dest:
        dest.write(serialized + "\n")
    print(json.dumps(report["summary"]))
