"""V9.16 RGB-D hem opening, first fingertip probe and retention tests."""
import numpy as np
from scipy.spatial import cKDTree

UP = np.array([0., 0., 1.])


def rim_samples(points):
    """Discard isolated yellow returns only while fitting the two lips.

    Count neighbours across slice boundaries. Retain a sparse pair when
    both robots see it, even if there is no third return. The independent
    depth veto still uses every original pixel.
    """
    if len(points) < 2:
        return points[:0]
    xyz = points[:, :3]
    dist, idx = cKDTree(xyz).query(xyz, k=3)
    # When a pair coincides exactly, the tree may return self second.
    paired = np.any(points[idx[:, :2], 3] != points[:, None, 3], axis=1)
    keep = (dist[:, 2] <= .017) | (paired & (dist[:, 1] <= .012))
    return points[keep]


def _rim_section(p, normals):
    """Find two patches in a 20 mm slice. Keep the full thickness of each."""
    if len(p) < 10:
        return None
    # A rolled mouth can separate along depth, height or an oblique axis.
    proj = p[:, 1:3] @ normals
    steps = np.diff(np.sort(proj, axis=0), axis=0)
    k, d = np.unravel_index(steps.argmax(), steps.shape)
    if steps[k, d] < .016:
        return None
    order = proj[:, d].argsort()
    pair = [p[order[k+1:]], p[order[:k+1]]]
    if any(len(a) < 5 or np.ptp(a[:, 0]) < .011 for a in pair):
        return None
    # Prefer wearer-facing first. For a vertical mouth keep the high rim first.
    mid = np.stack([np.median(a[:, 1:3], axis=0) for a in pair])
    if mid[0, 0] > mid[1, 0] + .012:
        pair.reverse()
        mid = mid[::-1]
    cross = True
    for a in pair:
        # A third patch or abrupt break on either ribbon is ambiguous.
        if np.max(np.diff(np.sort(a[:, 1:3], axis=0), axis=0)) > .017:
            return None
        u, v = [a[a[:, 3] == i, :3] for i in (0, 1)]
        # Subsample dense wrist pixels when checking agreement on each lip.
        u, v = u[::1+len(u)//48], v[::1+len(v)//48]
        match = np.sum((u[:, None]-v)**2, axis=2) < .012**2
        if min(match.any(0).sum(), match.any(1).sum()) < 3:
            cross = False
    bounds = np.stack([(pair[0][:, 1:3] @ normals).min(0),
                       (pair[1][:, 1:3] @ normals).max(0)])
    return mid, bounds, cross


def slot(obs, geo, jaws, front, filtered=True, prefer_viable=False, anchor=None, remove_slope=False, options=None, short=False):
    """Rank visible hem targets. No inference of penetration or a clear swept path.

    Positive x is front x UP. For incline t the garment moves toward the wrist
    along -cos(t)*front -sin(t)*UP. Gap is signed clearance at 30 degrees,
    tilted is clearance at the recommended angle. Support is the fraction of
    slices where both robots resolve both lips. All distances in metres.
    """
    axes = np.column_stack((np.cross(front, UP), front, UP))
    origin = jaws.mean(0)
    ends = (jaws-origin) @ axes
    half = abs(ends[1, 0])
    if half < (.090 if short else .105):
        return None
    clouds = []
    for cam in (1, 2, 3, 4):
        yellow = geo.colors(obs, cam)[1]
        pts = (geo.cloud(obs, cam, yellow)-origin) @ axes
        clouds.append(np.column_stack((pts, np.full(len(pts), cam % 2))))
    p = np.vstack(clouds)
    x, y, z = p[:, :3].T
    # Follow the jaw line to allow asymmetric height and fore-aft adjustments.
    p = p[(abs(x) < half+.035) & (abs(y-x*ends[1, 1]/ends[1, 0]) < .205)
          & (abs(z-x*ends[1, 2]/ends[1, 0]) < .155)]
    if any(np.sum(np.sum((p[:, :3]-end)**2, axis=1) < .038**2) < 5 for end in ends):
        return None

    theta = np.deg2rad([0, 15, 30, 40, 50, 60, 65, 90])
    normals = np.stack((-np.sin(theta), np.cos(theta)))
    run = []
    best, result = (False, -np.inf), None
    if filtered:
        p = rim_samples(p)
    # A sheared profile is ONLY a cue to ease a steep tilt. Its apparent
    # gap does not represent physical clearance for a hand.
    slope = ends[1, 2]/ends[1, 0] if remove_slope else 0.
    if remove_slope:
        p = p.copy()
        p[:, 2] -= slope*p[:, 0]
    bins = np.floor(p[:, 0]/.020+.5)
    n = int((half-.035)/.020)
    for i in range(-n, n+1):
        section = _rim_section(p[bins == i], normals)
        if section is None:
            run.clear()
            continue
        mid, bounds, _ = section
        if run and np.max(np.linalg.norm(mid-run[-1][0], axis=1)) > .053:
            run.clear()
        run.append(section)
        # Rank contiguous 40–120 mm windows. Intersect the intervals BEFORE
        # measuring clearance, so a narrow or tilted pocket cannot inflate it.
        upper, lower = bounds
        corroborated = 0
        for count, (_, bound, agree) in enumerate(reversed(run[-6:]), 1):
            upper = np.minimum(upper, bound[0])
            lower = np.maximum(lower, bound[1])
            corroborated += agree
            if count < 2:
                continue
            span = count*.020
            support = corroborated/count
            gaps = upper-lower
            k = 1+np.argmax(gaps[1:-1]-.012*abs(theta[1:-1]-theta[2]))
            score = (.45*gaps[2] + .55*min(gaps[k], .080)
                     + .88*min(span, .100) + .018*support + .005*(support == 1.))
            # A wider but unusable window can mask a smaller one that
            # meets every geometry threshold. Depth still has a veto.
            qualified = prefer_viable and viable(dict(
                span=span, support=support, gap=gaps[2], tilted=gaps[k], angle=theta[k]))
            priority = (qualified, score)
            if priority > best or ((anchor is not None or options is not None) and qualified):
                # Use mean edge position along entry, midpoint of the two
                # limiting inner edges across it. Weight each slice equally.
                yz = np.mean([a[0] for a in run[-count:]], (0, 1))
                normal = normals[:, k]
                yz += normal*((upper[k]+lower[k])*.5 - yz @ normal)
                center = np.array([(i-(count-1)*.5)*.020, *yz])
                if remove_slope:
                    center[2] += slope*center[0]
                relative = axes @ center
                if anchor is not None:
                    # Follow the same part of a broad opening. A neighbouring
                    # peak can move more than the cloth when the view shifts.
                    distance = np.linalg.norm(relative-anchor)
                    if not qualified or distance > .035:
                        continue
                    priority = (qualified, score-3.0*distance)
                    if priority <= best:
                        continue
                window = dict(center=origin + relative, span=span,
                              cross=support == 1., support=support,
                              gap=float(gaps[2]), angle=float(theta[k]), tilted=float(gaps[k]))
                if options is not None and qualified:
                    options.append((window, score))
                if priority > best:
                    best, result = priority, window
    if remove_slope and result is not None:
        return dict(center=result["center"], level_cue=bool(viable(result)))
    return result


def lift_slot(obs, geo, jaws, front, anchor=None):
    return slot(obs, geo, jaws, front, prefer_viable=True, anchor=anchor)


def scoop_slot(obs, geo, jaws, front, tips, anchor=None, lead=None, short=False):
    """Find a visible route inside the wrist reader's supported neighbourhood."""
    options = []
    best = slot(obs, geo, jaws, front, prefer_viable=True, options=options, short=short)
    if not options:
        return best
    # The reader follows a band connected to the anatomical-side gripper
    # within 230 mm. Keep some margin for the radius of the cross section.
    right = np.cross(front, UP)
    origin = jaws.mean(0)
    choices = []
    for window, score in options:
        center = window["center"]
        relative = center-origin
        side = int(np.argmin(np.linalg.norm(tips-center, axis=1))) if lead is None else lead
        jaw = np.argmax((1-2*side)*(jaws@right))
        distance = np.linalg.norm(jaws[jaw]-center)
        if distance > .215:
            continue
        drift = abs(relative @ right) if anchor is None else np.linalg.norm(relative-anchor)
        if anchor is not None and drift > .035:
            continue
        choices.append((score-3.*drift, window))
    for _, window in sorted(choices, key=lambda pair: -pair[0]):
        if clear_probe(obs, geo, window, front):
            return window
    return None


def lift_offset(limb):
    """Aim between the visible tip and wrist, below the estimated upper skin."""
    tip, wrist, elbow = limb
    along = np.asarray(elbow-tip, float)
    if not np.isfinite(limb).all() or np.linalg.norm(along) < .05:
        return None
    along /= np.linalg.norm(along)
    normal = UP-along[2]*along
    if np.linalg.norm(normal) < .1:
        return None
    normal /= np.linalg.norm(normal)
    # Both directions are from the public initial RGB-D landmarks.
    offset = .45*(wrist-tip)-.016*normal
    if np.linalg.norm(offset) > .055 or offset @ along < .012:
        return None
    return offset


def clear_probe(obs, geo, slot, front):
    """Check rays around a proposed tilted target using public depth only."""
    if slot is None:
        return False
    up = np.array([0., 0., 1.])
    a = slot['angle']
    axes = np.stack([np.cross(front, up), front*np.cos(a)+up*np.sin(a),
                     up*np.cos(a)-front*np.sin(a)])
    grid = np.stack(np.meshgrid(np.arange(-.04, .041, .02), [-.030, -.015, 0., .015, .030, .045],
                                np.arange(-.02, .021, .02)), axis=-1)
    world = grid.reshape(-1, 3) @ axes + slot['center']
    hit = np.zeros(len(world), bool)
    clear = np.zeros(len(world), bool)
    for c in (1, 2, 3, 4):
        i = (c-1) % 2
        w = world
        poses = [obs['base_pose_world'][i]]
        if c < 3:
            poses.append(obs['grasp_pose_base'][i])
        for pose in poses:
            w = (w-pose[:3]) @ geo.rot(pose)
        tf = geo.WRIST if c < 3 else geo.HEAD
        x, y, z = ((w-tf[:, 3]) @ tf[:, :3]).T
        u, v = np.rint(np.stack([x,y])*geo.FOCAL/np.maximum(z,.001)+127.5).astype(int)
        ok = (u >= 1) & (u < 255) & (v >= 1) & (v < 255) & (z > .05) & (z < 3)
        dr, dc = np.indices((3,3)).reshape(2,-1)-1
        idx = (c, v[ok,None]+dr, u[ok,None]+dc, 0)
        d = obs['depth'][idx]
        valid = obs['depth_valid'][idx].astype(bool) & np.isfinite(d) & (d > .05) & (d < 3)
        clear[ok] |= np.all(valid & (d > z[ok,None]+.008), axis=1)
        hit[ok] |= valid[:,4] & (abs(d[:,4]-z[ok]) < .006)
    # A single matching surface vetoes the probe, even if other robots see
    # behind it. Require the centerline and at least 13/15 rays per station.
    seen = clear.reshape(grid.shape[:-1])
    return bool(not hit.any() and seen[:, 2, 1].all() and (seen.sum((1, 2)) >= 13).all())


# Hand stand-off, span, height difference, right-side lead (metres),
# opposed and shared local roll (radians), duration (20 Hz).
SEARCH = (
    (.17, .395,  .020,  .000,  1.40,  .00, 40),  # Tilt the mouth
    (.17, .438, -.018, -.020,  1.17,  .06, 44),  # Widen before relaxing
    (.16, .360, -.045,  .035,  1.05, -.28, 50),  # Relax the leading side
    (.19, .380,  .075, -.055,   .70,  .65, 51),  # Roll only one side
    (.18, .390,  .070, -.055,  1.27,  .17, 56),  # Draw the right corner back
    (.16, .350, -.035,  .075,   .83, -.25, 46),  # Lead with the right corner
    (.17, .435, -.010,  .010,  1.15,  .03, 48),  # Tension both lips
    (.20, .360,  .000,  .000,   .45,  .65, 72),  # Unwind R1
    (.18, .450, -.040, -.025,  1.23,  .10, 64),
    (.14, .370,  .020,  .080,  1.30,  .00, 42),
    (.17, .375, -.100, -.060,   .55,  .80, 90),
    (.16, .410,  .000,  .000,  -.25, 1.10, 68),
    (.15, .355,  .105,  .030,  -.80, -.55, 110),
    (.17, .405, -.050,  .000,   .70, -.50, 90),
)
SIDES = ("right", "left")


def viable(reading):
    """A candidate for a small probe, never a verdict on either wrist."""
    return (reading is not None and reading["angle"] >= np.deg2rad(30) and reading["span"] >= .080 and reading["support"] >= .60
            and reading["tilted"] >= .065 and reading["gap"] >= .012)


def near_panel(obs, geo, tip):
    """Veto an approach if the visible blue fabric already covers the tip."""
    for cam in (1, 2, 3, 4):
        blue = geo.colors(obs, cam)[0]
        cloud = geo.cloud(obs, cam, blue)
        if np.count_nonzero(np.sum((cloud-tip)**2, axis=1) < .030**2) >= 4:
            return True
    return False


class Guide:
    """Search under visual feedback, then align one hand and test retention."""

    def __init__(self, hands, limbs, tracker, facing=None):
        self.hands = hands
        self.limbs = limbs
        self.tracker = tracker
        self.facing = facing
        self.direct = False
        self.roll, self.twist = .96, 0.
        self.started = False
        self.port = None
        self.lift = False
        self.span_limit = None
        self.diagonal = None
        self.scoop = None
        self.middle = self.middle_side = None
        self.lag = self.rebases = 0
        self.eased = False
        self.level_cue = None
        self.mode = "scan"
        self.stage = self.age = self.ready = 0
        self.previous = self.angle = None
        self.lead = None
        self.tries = 0
        self.last_tick = None

    def move(self, ctl, tick, name, end, steps):
        # Preserve both grasp commands, yaw and reach throughout. Keep each
        # actuator below 4 mm/tick and avoid saturation of the vertical lift.
        end = np.array(end, float)
        end[:, 2] -= max(0., end[:, 2].max()-1.28)
        steps = max(steps, int(np.ceil(np.max(np.linalg.norm(end-ctl.goal, axis=1))/.004)))
        ctl.end = end
        ctl.label, ctl.remaining, ctl.finished = name, steps, False
        self.age = self.ready = 0
        self.previous = None
        print(f"Transfer step={tick} phase={name} ticks={steps} roll={self.roll:.2f} twist={self.twist:.2f}", flush=True)

    def reshape(self, ctl, tick, obs=None):
        if (self.stage == len(SEARCH) or tick > 1780 or
                (self.middle and self.stage == len(self.middle.POSES))):
            self.mode = "hold"
            print(f"Hem step={tick} search_complete probes={self.tries}", flush=True)
            return
        if self.port is not None and tick <= 1650:
            # A decision is a target pose. The local policy still checks
            # support and generates a separate control action at every tick.
            choice = self.port.request(obs, tick-1)
            target, self.roll, self.twist, n = self.port.reshape(choice, self.hands, ctl.front)
            if self.limbs is not None:
                # Keep both jaws ahead until alignment is authorized.
                clearance = np.min(target @ ctl.front) - np.max(self.limbs[:, 0] @ ctl.front)
                target += max(0., .095-clearance)*ctl.front
            current = obs["controller_target"][:, 4]
            travel = np.abs([self.roll+self.twist, -self.roll+self.twist]-current)
            n = max(n, int(np.ceil(np.max(travel)/(.065*.275))))
            self.stage += 1
            self.move(ctl, tick, f"astra_{self.stage}_{choice['method']}", target, n)
            xyz = np.column_stack((np.cross(ctl.front, UP), ctl.front, UP))
            mm = np.round((ctl.end-self.hands.mean(0)) @ xyz*1000, 1)
            print(f"Hem step={tick} astra_target_mm={mm.tolist()}", flush=True)
            return
        if self.limbs is not None and (
                self.middle or (self.scoop and self.stage < len(self.scoop.SCOOP)) or
                (self.diagonal and self.stage < 3*len(self.diagonal.CYCLES))):
            self.stage += 1
            if self.middle:
                name = "middle"
                target, self.roll, self.twist, n = self.middle.present(
                    self.stage, self.limbs, ctl.front, ctl.flip, self.span_limit, self.middle_side)
            elif self.scoop:
                name = "scoop"
                target, self.roll, self.twist, n = self.scoop.scoop_target(
                    self.stage, self.limbs, ctl.front, ctl.flip)
            else:
                name = "diagonal"
                self.eased = False
                self.level_cue = None
                target, self.roll, self.twist, n = self.diagonal.target(
                    self.stage, self.limbs, ctl.front, ctl.flip, self.span_limit)
            if obs is not None:
                sign = 1 if ctl.flip else -1
                rolls = self.twist+np.array([sign, -sign])*self.roll
                travel = np.abs(rolls-obs["controller_target"][:, 4])
                n = max(n, int(np.ceil(np.max(travel)/(.065*.275))))
            self.move(ctl, tick, f"{name}_{self.stage}", target, n)
            return
        distance, width, dz, lead, self.roll, self.twist, n = SEARCH[self.stage]
        self.stage += 1
        right = np.cross(ctl.front, UP)
        center = self.hands.mean(0)+distance*ctl.front+.064*UP
        if self.limbs is not None and self.stage in (1, 2, 3, 5, 6, 7):
            # Register near a tip before selecting an opening. After the
            # first three left-hand shapes, retract through the middle and
            # try the right side without reversing both wrist rolls.
            side = 1 if self.stage <= 3 else 0
            tip = self.limbs[side, 0]
            center += ((tip-center) @ right+(2*side-1)*.025)*right
            center[2] = tip[2]-.065
        if self.limbs is not None and ctl.flip and self.stage == (1 if self.lift else 2):
            # During V9.08 the broadest supported left opening was about
            # 60 mm left of the two jaws' midpoint. Lower it before closing
            # the distance to the hand. Keep both jaws at least 95 mm ahead.
            center = self.limbs[1, 0]+.060*right+.115*ctl.front-.090*UP
            width, dz, lead = .450, -.035, -.025
            if self.lift:
                # Raise the far corner, keeping the leading one below the tip.
                dz, lead = -.075, -.035
            self.roll, self.twist = 1.23, .10
        elif self.lift and self.limbs is not None and ctl.flip and self.stage == 2:
            # Relax the hem along one oblique edge while staying low.
            center = self.limbs[1, 0]+.020*right+.130*ctl.front-.085*UP
            width, dz, lead = .350, .020, .045
            self.roll, self.twist = 1.38, .00
        elif self.lift and self.limbs is not None and ctl.flip and self.stage in (3, 4, 5, 6):
            # The V9.11 right opening appeared when the raised corner
            # relaxed after an asymmetric roll. Reorient away from the hands.
            tip = self.limbs[0, 0]
            if self.stage == 3:
                center = self.hands.mean(0)+.20*ctl.front-.025*UP
                width, lead, dz, n = .380, .008, .095, 76
                self.roll, self.twist = .13, -.04
            elif self.stage == 4:
                center = tip-.055*right+.145*ctl.front+.025*UP
                width, lead, dz, n = .405, .080, -.110, 70
                self.roll, self.twist = np.deg2rad([10., -55.])
            elif self.stage == 5:
                center = tip-.005*right+.105*ctl.front-.025*UP
                width, lead, dz, n = .355, 0., -.100, 48
                self.roll, self.twist = np.deg2rad([5., -50.])
            else:
                center = tip-.035*right+.115*ctl.front-.090*UP
                width, lead, dz, n = .340, -.025, -.055, 36
                self.roll, self.twist = np.deg2rad([5., -50.])
        if self.span_limit is not None:
            width = min(width, np.sqrt(self.span_limit**2 - dz**2 - lead**2))
        axis = width*right-dz*UP-lead*ctl.front
        sign = 1 if ctl.flip else -1
        target = center+np.outer([-.5*sign, .5*sign], axis)
        if self.lift and self.limbs is not None:
            stand = np.min(target @ ctl.front)-np.max(self.limbs[:, 0] @ ctl.front)
            target += max(0., .095-stand)*ctl.front
            if obs is not None:
                rolls = self.twist+np.array([sign, -sign])*self.roll
                travel = np.abs(rolls-obs["controller_target"][:, 4])
                n = max(n, int(np.ceil(np.max(travel)/(.065*.275))))
        self.move(ctl, tick, f"spread_{self.stage}", target, n)

    def observe(self, ctl, obs, tick, jaws):
        tilted = lift_slot if self.lift else slot
        # A wearer-facing opening can have its far lip ABOVE its near
        # lip. Check both the direction of the opening and signed clearance.
        if self.mode == "scan":
            if self.facing and self.middle:
                candidate = self.facing.slot(obs, ctl.geo, jaws, ctl.front, short=True)
            else:
                candidate = self.facing.slot(obs, ctl.geo, jaws, ctl.front) if self.facing else None
            direct = viable(candidate) and clear_probe(obs, ctl.geo, candidate, ctl.front)
            if direct != self.direct:
                self.ready = 0
                self.previous = None
                self.direct = direct
            if direct:
                reading = candidate
            elif self.scoop and self.limbs is not None:
                reading = scoop_slot(obs, ctl.geo, jaws, ctl.front, self.limbs[:, 0],
                                     short=self.middle is not None)
            else:
                reading = tilted(obs, ctl.geo, jaws, ctl.front)
        elif self.scoop and not self.direct:
            reading = scoop_slot(obs, ctl.geo, jaws, ctl.front, self.limbs[:, 0],
                                 self.anchor, self.lead, short=self.middle is not None)
        elif self.lift and not self.direct:
            reading = lift_slot(obs, ctl.geo, jaws, ctl.front, anchor=self.anchor)
        elif self.direct and self.middle:
            reading = self.facing.slot(obs, ctl.geo, jaws, ctl.front, short=True)
        else:
            detector = self.facing.slot if self.direct else tilted
            reading = detector(obs, ctl.geo, jaws, ctl.front)
        if reading is not None:
            if self.previous is not None and (
                    np.linalg.norm(self.previous-reading["center"]) > .024
                    or abs(self.angle-reading["angle"]) > np.deg2rad(15)+1e-6):
                self.ready = 0
            self.previous = reading["center"]
            self.angle = reading["angle"]
        visible = ((self.mode == "scan" and self.direct)
                   or (viable(reading) and clear_probe(obs, ctl.geo, reading, ctl.front)))
        self.ready = self.ready+1 if visible else 0
        if tick % 20 == 0 or self.ready == 3:
            details = "unknown"
            if reading is not None:
                details = " ".join(f"{k}={reading[k]:.3f}" for k in ("span", "gap", "tilted", "angle", "support"))
            print(f"Hem step={tick} mode={self.mode} direct={self.direct} slot={details} probe_ok={visible} consecutive={self.ready}", flush=True)
        return reading

    def try_easing(self, ctl, obs, tick, jaws):
        # Two independent readings can request a less oblique pose. Recheck
        # the ordinary world-space geometry and raw depth after the move.
        cue = slot(obs, ctl.geo, jaws, ctl.front, prefer_viable=True, remove_slope=True)
        if not cue or not cue["level_cue"]:
            self.level_cue = None
            return False
        previous = self.level_cue
        self.level_cue = (tick, cue["center"])
        if (previous is None or previous[0] != tick-4
                or np.linalg.norm(previous[1]-cue["center"]) > .024):
            return False
        self.eased = True
        self.level_cue = None
        self.move(ctl, tick, "ease_diagonal", self.diagonal.ease(ctl.goal, ctl.front), 25)
        return True

    def line_up(self, ctl, tick, jaws, opening):
        # Match the closest fingertip to the visible opening, not to the jaw.
        tips = self.limbs[:, 0]
        self.lead = int(np.argmin(np.linalg.norm(tips-opening["center"], axis=1)))
        self.tip = tips[self.lead]
        self.start = ctl.goal.copy()
        self.tries += 1
        self.lag = self.rebases = 0
        self.mode = "align"
        self.anchor = opening["center"]-jaws.mean(0)
        self.blocked = self.waiting = 0
        self.suspended = None
        self.aligned = self.under = None
        if self.direct:
            self.face_axis = np.cos(opening["angle"])*ctl.front+np.sin(opening["angle"])*UP
            # The overview tip is on the visible upper hand surface.
            self.aim = self.tip-.018*UP
            offset = self.aim-opening["center"]
            stand = np.min((jaws+offset-self.tip) @ ctl.front)
            reach = max(.120, (.085-stand)/(self.face_axis @ ctl.front))
            target = ctl.goal+offset+reach*self.face_axis
            if reach > .235 or target[:, 2].max() > 1.28:
                self.retreat(ctl, tick)
                return
            print(f"Hem step={tick} first={SIDES[self.lead]} direct={self.tries}", flush=True)
            if self.middle:
                print(f"Hem step={tick} center_grip={self.middle_side}", flush=True)
            self.move(ctl, tick, "face_tip", target, 24)
            return
        # Register laterally and lower the upward-facing mouth before
        # bringing the hanging blue panel anywhere near the hand.
        self.drop = np.clip(self.tip[2]-self.limbs[self.lead, 1, 2]+.055, .080, .110)
        offset = self.tip+.115*ctl.front-self.drop*UP-opening["center"]
        stand = np.min((jaws-self.tip) @ ctl.front)
        # On a short grip keep the roll that produced the opening.
        # Changing it during a correction can fold the near rim again.
        if self.scoop and ctl.flip and not self.middle:
            # A steep opening can put its two lips at different distances
            # along the forearm. Turn it toward the arm while still outside.
            # Freeze roll again before the under-tip sweep. The geometry
            # must still pass follow() on the next three observations.
            turn = np.clip(opening["angle"]-np.deg2rad(40), 0., np.deg2rad(14))
            self.roll -= min(turn, max(0., self.roll+1.40-abs(self.twist)))
        offset += max(0., .095-stand-offset @ ctl.front)*ctl.front
        print(f"Hem step={tick} first={SIDES[self.lead]} probe={self.tries}", flush=True)
        self.move(ctl, tick, "align_first", ctl.goal+offset, 16)

    def retreat(self, ctl, tick):
        # Follow the low approach in reverse. Lifting straight back to
        # start from underneath the tip would sweep across the same hand.
        if self.under is not None:
            self.mode = "unwind"
            label = "reverse_probe" if self.direct else "lower_clear"
            self.move(ctl, tick, label, self.under, 22)
        elif self.aligned is not None:
            self.mode = "extract"
            self.move(ctl, tick, "pull_clear", self.aligned, 28)
        else:
            self.mode = "recover"
            self.move(ctl, tick, "back_away", self.start, 16)

    def room(self, ctl, obs, jaws, target, tick):
        guard = self.scoop or self.diagonal
        if not guard.room(obs, ctl.geo, jaws, target, self.limbs):
            return False
        if self.middle:
            clearance = self.middle.wrist_clearance(obs, ctl.geo, jaws, target, self.limbs)
            if clearance < .080:
                print(f"Hem step={tick} tool_clearance_mm={1000*clearance:.1f} veto", flush=True)
                return False
        return True

    def check_lag(self, ctl, tick, jaws, state):
        # Before a crossing only. At a seated wrist the retention checks
        # govern motion. The translation gate in Opening is 55 mm.
        if (not self.middle or self.mode not in ("align", "under", "extract", "recover")
                or state in ("partial", "entered", "seated")):
            self.lag = 0
            return False
        error = np.linalg.norm(ctl.goal-jaws,axis=1).max()
        self.lag = self.lag+1 if error >= .030 else 0
        if self.lag < 3 and error < .052:
            return False
        self.lag = 0
        self.rebases += 1
        ctl.goal = jaws.copy()
        ctl.end = jaws.copy()
        ctl.remaining, ctl.finished = 0, True
        self.aligned = self.under = self.suspended = None
        self.mode = "recover"
        target = self.middle.retract(jaws,self.limbs[:,0],ctl.front,self.span_limit)
        print(f"Hem step={tick} rebase={self.rebases} lag_mm={error*1000:.1f}", flush=True)
        self.move(ctl,tick,"clear_lag",target,20 if self.rebases == 1 else 42)
        return True

    def follow(self, ctl, obs, tick, jaws, settled):
        """Check the same mouth during motion, including the low approach."""
        if tick % 4:
            return
        if self.suspended is not None:
            self.waiting += 1
            if self.waiting >= 6:
                self.retreat(ctl, tick)
                return
        opening = self.observe(ctl, obs, tick, jaws)
        relative = None if opening is None else opening["center"]-jaws.mean(0)
        if (relative is None or np.linalg.norm(relative-self.anchor) > .035
                or ((self.direct or self.mode == "under") and near_panel(obs, ctl.geo, self.tip))):
            self.ready = 0
        if not self.ready:
            if self.suspended is None:
                self.suspended = (ctl.end.copy(), ctl.remaining)
                if self.middle:
                    ctl.goal = jaws.copy()
                    ctl.end = jaws.copy()
                ctl.remaining, ctl.finished = 0, True
                print(f"Hem step={tick} pause={self.mode}", flush=True)
            self.blocked += 1
            if self.blocked >= 3:
                self.retreat(ctl, tick)
            return
        self.blocked = 0
        if self.suspended is not None:
            if self.ready < 2:
                return
            ctl.end, ctl.remaining = self.suspended
            if self.middle:
                length = np.max(np.linalg.norm(ctl.end-ctl.goal,axis=1))
                ctl.remaining = max(ctl.remaining,int(np.ceil(length/.004)))
            ctl.finished = not ctl.remaining
            self.suspended = None
            return
        if not settled or self.ready < 3:
            return
        delta = self.tip-opening["center"]
        side_error = abs(delta @ np.cross(ctl.front, UP))
        if side_error > min(.030, opening["span"]/2-.022):
            self.retreat(ctl, tick)
            return
        if self.direct:
            # Stay on the same observed 30-degree ray. Stop short of
            # the fingers before committing to a short crossing.
            to_aim = self.aim-opening["center"]
            distance = -to_aim @ self.face_axis
            residual = np.linalg.norm(to_aim+distance*self.face_axis)
            if residual > .022 or not .045 <= distance <= .265:
                self.retreat(ctl, tick)
                return
            if self.mode == "align":
                if distance < .090:
                    self.retreat(ctl, tick)
                    return
                target = ctl.goal+to_aim+.075*self.face_axis
                if self.middle and not self.room(ctl, obs, jaws, target, tick):
                    self.retreat(ctl, tick)
                    return
                self.mode = "under"
                self.aligned = ctl.goal.copy()
                self.move(ctl, tick, "face_close", target, 18)
            elif distance <= .095:
                target = ctl.goal+to_aim-.024*self.face_axis
                if self.middle and not self.room(ctl, obs, jaws, target, tick):
                    self.retreat(ctl, tick)
                    return
                self.mode = "probe"
                self.under = ctl.goal.copy()
                self.move(ctl, tick, "touch_first", target, 32)
            else:
                self.retreat(ctl, tick)
            return
        guard = self.scoop or self.diagonal
        if self.mode == "align":
            # Place the mouth under the leading fingertip, far enough
            # below that its rear lip can pass under the wrist.
            shift = delta+.010*ctl.front-self.drop*UP
            if guard and not self.room(ctl, obs, jaws, ctl.goal+shift, tick):
                self.retreat(ctl, tick)
                return
            self.mode = "under"
            self.aligned = ctl.goal.copy()
            self.move(ctl, tick, "under_tip", ctl.goal+shift, 31)
        else:
            if abs(delta @ ctl.front) > .040 or not .055 <= delta[2] <= .140:
                self.retreat(ctl, tick)
                return
            self.under = ctl.goal.copy()
            # Lift the far lip around the fingertip. Only the tracker
            # can authorize further movement along the forearm.
            if self.lift:
                offset = lift_offset(self.limbs[self.lead])
                if offset is None:
                    self.retreat(ctl, tick)
                    return
                shift = delta+offset
            else:
                shift = delta-.006*ctl.front+.015*UP
            if ((ctl.goal+shift)[:, 2].max() > 1.28 or (guard
                    and not self.room(ctl, obs, jaws, ctl.goal+shift, tick))):
                self.retreat(ctl, tick)
                return
            self.mode = "probe"
            self.move(ctl, tick, "touch_first", ctl.goal+shift, 38)

    def update(self, ctl, obs, tick, jaws):
        self.started = True
        if self.mode == "hold":
            return
        if self.last_tick != tick-1:
            self.ready = 0
            self.previous = None
        self.last_tick = tick
        states = self.tracker.observe(tick-1, obs)
        state = states[SIDES[self.lead]] if self.lead is not None else None
        if self.mode in ("probe", "thread") and state in ("miss", "withdrawn"):
            self.retreat(ctl, tick)
            return
        if self.check_lag(ctl, tick, jaws, state):
            return
        if self.mode == "recheck_first":
            if state != "seated" or states["first"] != SIDES[self.lead]:
                self.ready = 0
                return
            self.ready += 1
            if self.ready >= 3:
                self.ready = self.age = 0
                self.mode = "test_first"
            return
        if self.mode in ("second", "test_second") and state != "seated":
            # Never continue pulling the other arm after losing first-hand evidence.
            ctl.remaining, ctl.finished = 0, True
            if self.middle:
                ctl.goal = jaws.copy()
                ctl.end = jaws.copy()
                self.ready = 0
                self.mode = "recheck_first"
            else:
                self.mode = "hold"
            print(f"Hem step={tick} lost_first={state}", flush=True)
            return

        if self.lift and not ctl.finished and (
                (self.mode in ("probe", "thread") and state == "entered")
                or (self.mode == "second" and states[SIDES[1-self.lead]] == "entered")):
            # Brake at the measured entry, so remaining common travel
            # does not mask the 7 mm opposite-hand retention test.
            ctl.goal = jaws.copy()
            ctl.end = jaws.copy()
            ctl.remaining, ctl.finished = 0, True
            print(f"Hem step={tick} brake={self.mode}", flush=True)

        settled = ctl.finished and np.max(np.linalg.norm(jaws-ctl.goal, axis=1)) < .025
        self.age = self.age+1 if settled else 0
        if self.mode == "scan":
            if tick % 4 == 0:
                opening = self.observe(ctl, obs, tick, jaws)
                # First move the raised hem below the tip. Readings from
                # the central presentation cannot authorize a low probe.
                if self.lift and ctl.flip and self.stage == 0 and not self.direct:
                    self.ready = 0
                    self.previous = None
                if self.diagonal and (self.stage == 0 or self.stage % 3 == 1):
                    # Complete sideways rotation before testing a high-low shape.
                    self.ready = 0
                    self.previous = None
                if (self.diagonal and self.limbs is not None and self.stage in (3, 6, 9, 12)
                        and settled and 1 <= self.age <= 15 and not self.ready and not self.eased
                        and not self.direct and abs(ctl.goal[1, 2]-ctl.goal[0, 2]) >= .16
                        and self.try_easing(ctl, obs, tick, jaws)):
                    return
                if (self.ready >= 3 and self.limbs is not None
                        and tick <= 1650 and np.linalg.norm(ctl.goal-jaws, axis=1).max() < .020):
                    # Start alignment at the observed rolls, even mid-motion.
                    current = obs["controller_target"][:, 4]
                    self.roll = float((current[0]-current[1])*.5*(1 if ctl.flip else -1))
                    self.twist = float(current.mean())
                    self.line_up(ctl, tick, jaws, opening)
                    return
            # Finish a just-started three-sample check before changing
            # shape, for at most two further observations (0.4 seconds).
            pending = (self.limbs is not None and tick <= 1650
                       and 0 < self.ready < 3 and self.age < 24)
            if self.age >= 16 and not pending:
                self.reshape(ctl, tick, obs)
            return
        if self.mode in ("align", "under"):
            self.follow(ctl, obs, tick, jaws, settled)
            return
        if not settled:
            return
        if self.mode == "unwind":
            self.under = None
            self.retreat(ctl, tick)
        elif self.mode == "extract":
            self.aligned = None
            self.retreat(ctl, tick)
        elif self.mode == "recover" and self.age >= 6:
            self.mode = "scan"
            self.lead = None
            self.reshape(ctl, tick, obs)
        elif self.mode == "probe" and self.age >= 4:
            if state == "partial":
                target = ctl.goal+self.limbs[self.lead, 1]-self.tip
                if self.middle and not self.room(ctl, obs, jaws, target, tick):
                    self.retreat(ctl, tick)
                    return
                self.mode = "thread"
                self.move(ctl, tick, "first_wrist", target, 40)
            elif state == "entered":
                self.mode = "thread"
            elif self.age >= 16:
                self.retreat(ctl, tick)
        elif self.mode == "thread" and self.age >= 4:
            if state == "entered":
                self.mode = "test_first"
                self.probe_other(ctl, tick, self.lead)
            elif self.age >= 18:
                self.retreat(ctl, tick)
        elif self.mode == "test_first" and self.age >= 6:
            if state == "seated" and states["first"] == SIDES[self.lead]:
                self.mode = "second"
                end = ctl.goal.copy()
                other = 1-self.lead
                other_jaw = 1-other if ctl.flip else other
                outward = self.hands[other]-self.hands[self.lead]
                outward /= np.linalg.norm(outward)
                target = self.limbs[other, 1]+.045*outward-.025*ctl.front
                # Reach toward the opposite wrist with the first jaw fixed.
                delta = target-end[other_jaw]
                end[other_jaw] += delta*min(1., .16/max(1e-6, np.linalg.norm(delta)))
                if self.middle:
                    fixed = end[1-other_jaw]
                    vec = end[other_jaw]-fixed
                    end[other_jaw] = fixed+vec*min(1., self.span_limit/max(1e-6,np.linalg.norm(vec)))
                    if not self.room(ctl, obs, jaws, end, tick):
                        self.mode = "hold"
                        print(f"Hem step={tick} second_path_blocked", flush=True)
                        return
                self.move(ctl, tick, "second_wrist", end, 80)
            elif self.age >= 20:
                self.mode = "hold"
        elif self.mode == "second" and self.age >= 4:
            if states[SIDES[1-self.lead]] == "entered":
                self.mode = "test_second"
                self.probe_other(ctl, tick, 1-self.lead)
            elif self.age >= 16:
                self.mode = "hold"
        elif self.mode == "test_second" and (states["confirmed"] or self.age >= 30):
            self.mode = "hold"
            print(f"Hem step={tick} bilateral_intervals={states['hold_intervals']}", flush=True)

    def probe_other(self, ctl, tick, side):
        fixed = 1-side if ctl.flip else side
        end = ctl.goal.copy()
        direction = end[fixed]-end[1-fixed]
        end[1-fixed] += .007*direction/np.linalg.norm(direction)
        self.move(ctl, tick, "test_retention", end, 6)
