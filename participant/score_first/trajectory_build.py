"""Select geometric landmarks from verified public demonstrations for R11.

Run with the two JSON files from trajectory_extract. Seconds are used only
for offline selection. The packaged controller receives poses, never actions,
timestamps, batch identities, scores or simulator state.
"""
import argparse
import json
from pathlib import Path

# Time labels refer to the public observations. Each segment ends at a useful
# change in direction, base pivot, opening, rise or draw along an arm.
LANDMARKS = {
    "LEFT": (26, [
        ("present", 39.65), ("spread", 40.55), ("under", 41.70),
        ("under", 42.5), ("pocket", 43.6), ("rise", 44.6),
        ("rise", 45.8), ("rise", 46.6), ("draw", 47.4),
        ("draw", 48.0), ("seat", 49.4), ("seat", 51),
        ("pocket", 52.45), ("rise", 53.5), ("rise", 54.5),
        ("draw", 56.5), ("draw", 58), ("seat", 60),
        ("pivot", 61), ("seat", 62), ("seat", 63),
    ]),
    "OTHER_LEFT": (25, [
        ("spread", 40.65), ("under", 41.55), ("pocket", 43.05),
        ("rise", 44), ("rise", 45.4), ("draw", 46.5), ("seat", 49),
    ]),
    "RIGHT": (26, [
        ("pivot", 63), ("pivot", 64.5), ("lower", 65),
        ("lower", 66), ("cross", 67), ("cross", 68),
        ("cross", 69), ("cross", 71), ("spread", 73.2),
        ("spread", 74.1), ("spread", 78.5), ("spread", 82),
        ("pocket", 84.65), ("rise", 85.8), ("rise", 87),
        ("rise", 88), ("rise", 90), ("draw", 91.35),
        ("draw", 92.3), ("seat", 93), ("seat", 95.65),
    ]),
}


def build(sources):
    lines = ['"""Fingertip-relative jaw targets in mm, base headings and wrist rolls in degrees.',
             '', 'Order is wearer left then right. Regenerate with trajectory_build.py.', '"""', '']
    for name, (template, points) in LANDMARKS.items():
        source = sources[template]
        if source["template"] != template or source["order"] != [0, 1]:
            raise ValueError("Unexpected demonstration or jaw order")
        rows = {r["tick"]: r for r in source["rows"]}
        lines.append(name + " = (")
        for label, t in points:
            row = rows[round(t*20)]
            positions = [tuple(map(round, xyz)) for xyz in row["jaws"]]
            if not 210 < row["span"] < 500 or any(abs(x) > 360 for p in positions for x in p):
                raise ValueError("Check landmark and units")
            lines.append("    " + repr((label, *positions, tuple(map(round, row["yaw"])),
                                       tuple(map(round, row["roll"])))) + ",")
        lines.extend([")", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    args = ap.parse_args()
    print(build({i: json.loads((args.folder/f"{i}.json").read_text()) for i in (25, 26)}), end="")


def presentation(source):
    """R12 pre-entry landmarks. The last pose is LEFT[0], selected above."""
    if source["template"] != 26 or source["order"] != [0, 1]:
        raise ValueError("Expected the approved main approach")
    rows = {r["tick"]: r for r in source["rows"]}
    poses = []
    for t in (36.4, 36.8, 37.6, 38.4, 39.2):
        r = rows[round(t*20)]
        if not 350 < r["span"] < 400 or min(p[1] for p in r["jaws"]) < 180:
            raise ValueError("Check the clear approach and units")
        poses.append(tuple(tuple(map(round, p)) for p in (*r["jaws"], r["yaw"], r["roll"])))
    return tuple(poses)
