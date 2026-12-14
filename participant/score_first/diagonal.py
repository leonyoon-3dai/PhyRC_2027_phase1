"""Roll while level, separate vertically, then relax the horizontal span."""
import numpy as np

UP = np.array([0., 0., 1.])
# Each cycle starts away from the fingers. A level pose avoids sweeping
# a high corner across the hands while the robots exchange roles.
# Pinch axes horizontal first, then close to vertical (opposed roll).
CYCLES = ((1, 0., 0.), (0, 0., 0.), (1, 80., -64.), (0, 80., -64.))


def target(stage, limbs, front, flip, limit):
    """Use measured tip coordinates. Side 1 is the wearer's left hand."""
    side, roll0, roll1 = CYCLES[(stage-1)//3]
    axis = np.cross(front, UP)
    part = (stage-1) % 3
    tips = limbs[:, 0]
    center = tips.mean(0)+.17*front-.04*UP
    if part == 0:
        width, height, n = .360, 0., 32
    else:
        # Centre a lower pocket near the leading hand. The high jaw is
        # opposite it. Keep the target both ahead of and below the tip.
        toward_other = 1 if side == 1 else -1
        center = tips[side]+.155*front-.045*UP+toward_other*.050*axis
        height = toward_other*.200
        width, n = (.330, 48) if part == 1 else (.260, 24)
    width = min(width, np.sqrt(limit**2-height**2))
    line = width*axis+height*UP
    sign = 1 if flip else -1
    jaws = center+np.outer([-.5*sign, .5*sign], line)
    margin = np.min(jaws@front)-np.max(tips@front)
    jaws += max(.150-margin, 0.)*front
    a, b = np.deg2rad([roll0, roll1])
    return jaws, sign*(a-b)/2, (a+b)/2, n


def ease(jaws, front):
    """Reduce the tilt while maintaining the previous jaw distance."""
    axis = np.cross(front, UP)
    line = jaws[1]-jaws[0]
    high = np.copysign(.075, line[2])
    width = np.copysign(np.sqrt(np.dot(line,line)-high**2-(line@front)**2), line@axis)
    new = width*axis+high*UP+(line@front)*front
    return jaws.mean(0)+np.outer([-.5, .5], new)


def room(obs, geo, jaws, target, limbs):
    """Check the whole translation of each fingertip and jaw against both hands.

    The wrist roll is held fixed during a probe. These points can veto an
    approach, but they cannot establish collision-free passage of the cloth.
    """
    tips = np.stack([geo.world(pair, base) for pair, base in zip(
        obs["fingertip_position_base"], obs["base_pose_world"])])
    points = np.concatenate((jaws[:, None], tips), axis=1)
    travel = target-jaws
    t = np.linspace(0., 1., 21)
    path = (points[:, :, None]+travel[:, None, None]*t[:, None]).reshape(-1, 3)
    for tip, wrist, elbow in limbs:
        for start, end in ((tip, wrist), (wrist, elbow)):
            v = end-start
            if v@v < 1e-6:
                return False
            nearest = start+np.outer(np.clip((path-start)@v/(v@v), 0., 1.), v)
            if not np.all(np.linalg.norm(nearest-path, axis=1) >= .060):
                return False
    return True


# Target coordinates in mm relative to the leading fingertip. The local
# x-axis runs toward that side, y points away from the wearer. Height and
# depth differences are leading minus trailing. Rolls are in local degrees.
# Side, x, y, z, span, depth, height, R0, R1, minimum number of steps.
SCOOP = (
    (0, -60, 115,  36, 323, -30, -50,  25,  10, 82),
    (0, -15, 115,  35, 350, -30, -15,  60,  55, 50),
    (0, -30, 125,  25, 425, -50, -98,  35, -40, 84),
    (0, -60, 104,  15, 447,  -8, -95,   5, -10, 40),
    (0, -60, 140,  20, 405, -80, 110, -45, -65, 70),
    (0,   5, 100, -50, 355,   0, 100, -45, -55, 48),
    (0,  10, 115, -90, 340,  25,  55, -55, -40, 32),
    (0, -30, 155, -45, 390,  70, 140, -75, -15, 44),
    (0,  10, 115, -75, 330,   0,  65, -45, -35, 40),
    (0,-185, 165, -40, 380,   0,   0,   0,   0, 60),
    (1, -55, 145,  10, 400, -85, 105,  65,  45, 78),
    (1,   5, 105, -65, 350,   0,  85,  55,  45, 46),
)


def scoop_target(stage, limbs, front, flip):
    """Reverse which corner is high, then bring the lower edge under a tip."""
    side, x, y, z, span, depth, height, a, b, steps = SCOOP[stage-1]
    right = np.cross(front, UP)
    outward = right*(1-2*side)
    tips = limbs[:, 0]
    center = tips[side]+.001*(x*outward+y*front+z*UP)
    line = .001*(span*outward+depth*front+height*UP)
    sign = 1 if flip else -1
    jaws = center+np.outer([-.5, .5], sign*(1-2*side)*line)
    stand = np.min(jaws@front)-np.max(tips@front)
    jaws += max(.095-stand, 0.)*front
    a, b = np.deg2rad([a, b])
    return jaws, sign*(a-b)/2, (a+b)/2, steps
