"""Motion constants shared by the practice runner and the frozen policy.

Each release selects one row. Distances in the table are millimetres,
angular changes are degrees, speeds are metres/second.
"""

# Anatomical x points right, y away and z up.
_ROWS = {
    # Initial split: x, y, z, roll, speed limit, first yaw, gap change.
    "left": ((-6, 4, 10, 0, .078, 0, 0), (7, 6, -7, -4, .076, 0, 0),
             (9, -6, 5, -8, .081, 0, 0), (-8, -5, -4, -6, .073, 0, 0),
             (-4, -6, 7, -3, .075, -3, 8), (4, 5, 8, -7, .079, 3, -8),
             (-5, 5, -6, -8, .074, 2, -6), (5, -4, -5, -2, .080, -2, 6)),
    # Low spread: inset, fore/aft offset, roll, lateral component of draw.
    "right": ((6, -7, 4, -3), (2, 8, -5, 4),
              (9, 5, 7, 2), (4, -10, -7, -4)),
    # Supporting jaw: rear offset, height limit, inspection pivots.
    "slip": ((5, 4, (-3, 6, -3)), (9, 7, (5, -8, 3)),
             (7, 2, (-5, 8, -3)), (3, 5, (3, -6, 3))),
    # Forearm: primary and opposite stroke fractions, flank cap, speed.
    "elbow": ((.65, 0., 0, .021), (.8, .5, 2, .025),
              (.9, 0., 3, .028), (.75, 1., 4, .023)),
}
ADAPTIVE = {f"bridge-{family}{i}": (family, row)
            for family, rows in _ROWS.items() for i, row in enumerate(rows)}
ANCHOR = tuple(f"bridge-anchor{i}" for i in range(6))
ALIGN = tuple(f"bridge-align{i}" for i in range(8))
TWIN = tuple(f"bridge-twin{i}" for i in range(4))
CARRY = tuple(f"bridge-carry{i}" for i in range(8))
BRIDGES = ("bridge", "bridge-soft", *ADAPTIVE, *ANCHOR, *ALIGN, *TWIN, *CARRY)
MEASURED = ("measured", "measured-low", "measured-roll", "measured-wide", *BRIDGES)
