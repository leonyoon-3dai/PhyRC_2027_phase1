"""V9.16. A corner support and a second pinch near the middle of the hem."""
import numpy as np
from scipy.spatial import cKDTree


def rot2(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s], [s, c]])


def table_edge(obs, geo, axes, center):
    """Front table edge from grey returns on the measured tabletop plane."""
    values = []
    for c in (3, 4):
        points = geo.cloud(obs, c, geo.colors(obs, c)[2]) @ axes
        x, y, z = (points-center).T
        band = (abs(y) < .35) & (abs(z) < .006) & (abs(x) < .28)
        if band.sum() < 80 or np.ptp(y[band]) < .25:
            return None
        values.append(np.percentile(points[band, 0], 1))
    if not np.isfinite(values).all() or np.ptp(values) > .012:
        return None
    return float(min(values))


def hem_cloud(obs, geo, axes, ref):
    parts = []
    for cam in (1, 2, 3, 4):
        p = geo.cloud(obs, cam, geo.colors(obs, cam)[1]) @ axes
        x, y, z = (p-ref).T
        p = p[(x > -.34) & (x < .12) & (abs(y) < .35) & (z > -.14) & (z < .185)]
        parts.append(np.column_stack([p, np.full(len(p), cam % 2)]))
    return np.vstack(parts)


def matched(p):
    a, b = (p[p[:, 3] == side, :3] for side in (0, 1))
    if min(len(a), len(b)) < 3:
        return False
    return (np.count_nonzero(cKDTree(a).query(b)[0] < .012) >= 3 and
            np.count_nonzero(cKDTree(b).query(a)[0] < .012) >= 3)


def bands(cloud, y):
    """Estimate the two visible leading edges across a 60 mm strip."""
    bounds = []
    for pos in (y-.020, y, y+.020):
        m = cloud[abs(cloud[:, 1]-pos) < .010]
        if len(m) < 12:
            return None
        m = m[m[:, 2].argsort()]
        k = np.argmax(np.diff(m[:, 2]))+1
        a, b = m[:k], m[k:]
        if (min(len(a),len(b)) < 6 or b[0, 2]-a[-1, 2] < .012
                or np.ptp(a[:, 0]) > .094 or np.ptp(b[:, 0]) > .094
                or not matched(a) or not matched(b)):
            return None
        # Use a conservative upper edge estimate for a front pinch. A few
        # yellow pixels cannot establish clearance below a folded layer.
        bounds.append([np.percentile(a[:, 0], 5), np.percentile(b[:, 0], 1),
                       np.median(a[:, 2]), np.median(b[:, 2]), a[-1, 2], b[0, 2]])
    rows = np.array(bounds)
    if not np.isfinite(rows).all() or (np.ptp(rows[:, :4], axis=0) > .030).any():
        return None
    lx, ux, lz, uz, *_ = np.median(rows, axis=0)
    return dict(y=y, lx=lx, ux=ux, lz=lz, uz=uz, gap=rows[:,5].min()-rows[:,4].max(),
                exposure=rows[:,1].min()-rows[:,0].max(), low_max=rows[:,4].max(),
                high_min=rows[:,5].min(), end=rows[:,0].max())


def contact(b, top, edge, fallback=False):
    """Pinch from the front of an exposed lip without pushing under a table."""
    if b is None or edge is None:
        return None
    free = edge-b["end"]
    lower = b["lz"]-top
    # At the overhang move in from outside with both pads at the height
    # of the lower rim. Over the table require the upper lip to be recessed.
    if free >= .065 and b["gap"] >= .045 and -.085 < lower < .055:
        return "overhang", np.array([b["lx"]+.004, b["y"], b["lz"]+.001])
    if (b["exposure"] >= .035 and b["gap"] >= .023 and -.002 <= lower <= .030
            and b["lx"] >= edge+.025):
        return "lower", np.array([b["end"]+.004, b["y"], max(top+.009, b["lz"]+.002)])
    if fallback and b["gap"] >= .022 and .025 <= b["uz"]-top <= .118:
        depth = max(top+.023, b["high_min"]-.011, b["low_max"]+.017)
        if depth <= b["uz"]-.004:
            return "upper", np.array([b["ux"]+.013, b["y"], depth])
    return None


def heading(jaw, base, angle, target, neighbor):
    """Solve for the base yaw that leaves 51 cm between the platforms."""
    arm = rot2(-angle) @ (jaw-base)
    span = np.linalg.norm(arm)
    if not .50 <= span <= .70:
        return None
    ratio = (target[1]-neighbor[1]+.510)/span
    if not -1. < ratio < 1.:
        return None
    yaw = float(np.arcsin(ratio)-np.arctan2(arm[1], arm[0]))
    return yaw if .04 <= yaw <= .56 else None


def align(geo, a, jaw, base, angle, goal, yaw, neighbor):
    """Yaw toward the new grip while steering the base to its final position."""
    arm = rot2(-angle) @ (jaw-base)
    delta = goal-rot2(yaw)@arm-base
    margin = neighbor[1]-base[1]
    if margin < .475:
        delta[1] = min(delta[1], margin-.485)
    a[:2] = np.clip(geo.drive(rot2(-angle)@delta), -.15, .15)
    a[2] = np.clip(1.1*(yaw-angle), -.18, .18)
    return (np.max(abs(jaw-goal)) < .006 and abs(angle-yaw) < .010
            and margin >= .470)


class Middle:
    """Keep R1 closed, expose the middle and sample a second grip before transport."""

    def __init__(self, geo):
        self.geo = geo
        self.reset()

    def reset(self):
        self.yaw = 0.
        self.ref = self.origin = self.edge = self.last = None
        self.stage = self.stable = self.retries = self.bad = 0
        self.side = None
        self.previous_edge = self.progress = None
        self.stationary = None
        self.raised = False
        self.check_height = None
        self.measured = None
        self.support = np.zeros(2, dtype=int)
        self.empty = np.zeros(2, dtype=int)
        self.resume = None
        self.goal = self.pick = None

    def choose(self, obs, ctl, jaw, base, err, fallback):
        cloud = hem_cloud(obs, self.geo, ctl.axes, self.ref)
        self.progress = self.measured = None
        if len(cloud) < 40:
            return None
        middle = cloud[abs(cloud[:, 1]-self.ref[1]) < .045]
        if len(middle) >= 20 and matched(middle):
            self.progress = float(np.percentile(middle[:, 0], 10))
        # Re-estimate the free end after drawing the corner; the cloth can pivot.
        left = np.percentile(cloud[:, 1], 1)
        width = jaw[1, 1]-left
        if not .320 <= width <= .610:
            return None
        options = []
        for fraction in (.50, .46, .54, .42, .38, .34):
            y = left+fraction*width
            if jaw[1, 1]-y < .208:
                continue
            sample = bands(cloud, y)
            if self.measured is None and sample is not None:
                self.measured = sample
            chosen = contact(sample, self.ref[2], self.edge, fallback)
            if chosen is None:
                continue
            side, goal = chosen
            yaw = heading(jaw[0,:2], base[0,:2], err[0], goal, base[1,:2])
            if yaw is None or np.linalg.norm(goal-jaw[1]) > .37:
                continue
            if side == "lower" and sample["exposure"] < .025+.030*np.tan(yaw):
                # A rotated pad travels deeper toward the far side of a strip.
                continue
            rank = (side == "upper", abs(fraction-.5), -sample["gap"])
            options.append((rank, (side,goal,yaw,sample)))
        return min(options, key=lambda x:x[0])[1] if options else None

    def repeat(self, found):
        old, self.last = self.last, found
        return (found is not None and old is not None and old[0] == found[0]
                and np.linalg.norm(old[1]-found[1]) < .012)

    def recover(self, ctl):
        self.stable = 0
        self.retries += 1
        self.last = None
        ctl.enter("middle_release")

    def __call__(self, ctl, obs, a, base, jaw, err):
        geo, age = self.geo, ctl.age
        top = ctl.goals[0, 2]
        phase = ctl.phase
        target = obs["controller_target"][0]

        def lift(z, speed):
            geo.joints(a[0], target, z-base[0,2], speed=speed)

        def aim(point, angle):
            return align(geo, a[0], jaw[0,:2], base[0,:2], err[0], point,
                         angle, base[1,:2])

        if phase == "middle_recheck":
            # The corner is the only support during the draw. Neither move
            # nor open it on a missing wrist image.
            if geo.follows(obs,1):
                self.stable += 1
                self.bad = 0
                if self.stable >= 3:
                    self.stable = 0
                    ctl.enter(self.resume)
            else:
                self.stable = 0
                if obs["fingertip_origin_distance"][1,0] < .047:
                    self.bad += 1
                    if self.bad >= 10:
                        ctl.held[1] = False
                        ctl.confirm[1] = 0
                        ctl.middle = None
                        ctl.enter("recover")
                else:
                    self.bad = 0
            return a
        if phase == "refine":
            if self.ref is None:
                self.ref = ctl.goals.mean(0)
                self.origin = jaw[1].copy()
                self.edge = table_edge(obs, geo, ctl.axes, self.ref)
                if self.edge is None:
                    if age > 8:
                        ctl.middle = None
                        ctl.enter("refine")
                    else:
                        self.ref = None
                    return a
                print(f"Pickup step={ctl.t} table_edge_m={self.edge:.4f}", flush=True)
            ctl.enter("middle_draw")
        elif phase == "middle_raise":
            # A short, vertical-only change can separate the lips without
            # pulling farther once the centre has stopped following.
            if not geo.follows(obs,1):
                self.resume = phase
                self.bad = self.stable = 0
                ctl.enter("middle_recheck")
                return a
            z = min(top+.150, self.origin[2]+.045)
            geo.joints(a[1], obs["controller_target"][1], z-base[1,2], speed=.040)
            if (age > 12 and abs(z-jaw[1,2]) < .003) or age >= 25:
                self.raised = True
                self.last = None
                ctl.enter("middle_draw")
        elif phase == "middle_draw":
            # Brief, measured pulls. Stop increasing the draw if the centre
            # stops following. Never use the distance pulled as grasp evidence.
            if age % 4 == 0:
                self.bad = 0 if geo.follows(obs,1) else self.bad+1
                if self.bad >= 3:
                    self.resume = phase
                    self.bad = self.stable = 0
                    ctl.enter("middle_recheck")
                    return a
            distance = (.0, .045, .09, .135, .180)[self.stage]
            desired = self.origin[:2]-[distance,0.]
            delta = desired-jaw[1,:2]
            if age <= 44 and np.max(abs(delta)) > .006:
                a[1,:2] = np.clip(geo.drive(rot2(-err[1])@delta), -.15, .15)
                return a
            if age % 4 or age < 4:
                return a
            fallback = (self.stage == 4 or age > 44 or self.retries > 0 or
                        self.stationary == self.stage)
            found = self.choose(obs,ctl,jaw,base,err,fallback)
            if not fallback and (self.progress is None or (self.stage and (
                    self.previous_edge is None or self.previous_edge-self.progress < .010))):
                # Another pull on the held corner would mainly rotate or
                # stretch the garment. Prefer a remaining visible top lip.
                fallback = True
                found = self.choose(obs,ctl,jaw,base,err,True)
                self.stationary = self.stage
            if self.measured is not None:
                m = self.measured
                print(f"Pickup step={ctl.t} stage={self.stage} probe_y_m={m['y']:.3f} "
                      f"gap_mm={m['gap']*1000:.1f} exposed_mm={m['exposure']*1000:.1f} "
                      f"overhang_mm={(self.edge-m['end'])*1000:.1f} fallback={fallback}", flush=True)
            if (fallback and not self.raised and not self.retries and age <= 44
                    and self.measured is not None and (not found or found[0] == "upper")):
                self.stationary = self.stage
                self.last = None
                ctl.enter("middle_raise")
                return a
            if self.repeat(found):
                self.side, self.goal, self.yaw, b = found
                self.pick = self.goal.copy()
                if self.side == "overhang":
                    self.pick[0] -= .053
                print(f"Pickup step={ctl.t} center_target={self.side} "
                      f"gap_mm={b['gap']*1000:.1f} exposed_mm={b['exposure']*1000:.1f} "
                      f"overhang_mm={(self.edge-b['end'])*1000:.1f} "
                      f"lateral_mm={(jaw[1,1]-b['y'])*1000:.1f} yaw={self.yaw:.3f}", flush=True)
                self.stable = 0
                ctl.enter("middle_aim")
            elif found is None or age >= 52:
                print(f"Pickup step={ctl.t} draw_mm={(self.origin[0]-jaw[1,0])*1000:.0f} "
                      f"center_unresolved={found is None}", flush=True)
                if fallback:
                    if self.stage and not self.retries:
                        self.stage = max(0, self.stage-2)
                        self.retries = 1
                        ctl.enter("middle_draw")
                    else:
                        ctl.enter("middle_return")
                else:
                    self.previous_edge = self.progress
                    self.stage += 1
                    ctl.enter("middle_draw")
        elif phase == "middle_aim":
            self.stable = self.stable+1 if aim(self.pick[:2],self.yaw) else 0
            if self.stable >= 3:
                # Re-check after pivoting. Never descend at a stale mouth.
                found = self.choose(obs,ctl,jaw,base,err,True)
                if (found and self.side == found[0] and
                        np.linalg.norm(found[1]-self.goal) < .018):
                    self.goal = found[1]
                    relative = (self.goal-[self.ref[0],self.ref[1],top])*1000
                    print(f"Pickup step={ctl.t} final_target={self.side} "
                          f"xyz_mm={relative.round(1).tolist()}", flush=True)
                    self.pick = self.goal.copy()
                    if self.side == "overhang":
                        self.pick[0] -= .053
                    self.stable = 0
                    ctl.enter("middle_lower")
                elif age >= 48:
                    self.recover(ctl)
            elif age >= 68:
                self.recover(ctl)
        elif phase == "middle_lower":
            arrived = aim(self.pick[:2], self.yaw)
            lift(self.pick[2], .105 if jaw[0,2] > self.pick[2]+.055 else .043)
            if arrived and abs(self.pick[2]-jaw[0,2]) < .003 and abs(a[0,3]) < .002:
                ctl.enter("middle_slide" if self.side == "overhang" else "middle_close")
            elif age > 60:
                self.recover(ctl)
        elif phase == "middle_slide":
            # Do not come in over the table from underneath.
            if age == 1:
                fresh = bands(hem_cloud(obs,geo,ctl.axes,self.ref),self.goal[1])
                check = contact(fresh,top,self.edge)
                if (check is None or check[0] != "overhang" or
                        np.linalg.norm(check[1]-self.goal) > .012 or
                        self.edge-self.goal[0] < .055):
                    self.recover(ctl)
                    return a
            reached = aim(self.goal[:2],self.yaw)
            a[0,:2] = np.clip(a[0,:2], -.085, .085)
            if reached:
                ctl.enter("middle_close")
            elif age > 44:
                self.recover(ctl)
        elif phase == "middle_close":
            a[0,8] = 1.
            if age >= 26:
                self.stable = 0
                ctl.enter("middle_sample")
        elif phase == "middle_sample":
            lift(self.goal[2]+.025, .026)
            if age % 4 == 0:
                cloud = hem_cloud(obs, geo, ctl.axes, self.ref)
                for dy in (-.070, .070):
                    v = bands(cloud,self.goal[1]+dy)
                    if v is not None:
                        print(f"Pickup step={ctl.t} sample_y_mm={dy*1000:.0f} "
                              f"layers_mm={(v['lz']-top)*1000:.1f},{(v['uz']-top)*1000:.1f}", flush=True)
            if age >= 22:
                ctl.enter("middle_lift")
        elif phase == "middle_lift":
            # A low centre is tested first. For a top grip, exchange heights.
            z = top+(.148 if self.side == "upper" else .068)
            lift(z,.059)
            if age >= 35:
                self.support[:] = self.empty[:] = 0
                self.check_height = None
                ctl.enter("middle_verify")
        elif phase == "middle_verify":
            distance = obs["fingertip_origin_distance"][:,0]
            visible = np.array([geo.follows(obs,i) for i in (0,1)])
            current = visible & (distance > .044) & (distance < .135)
            vacant = ~visible & ((distance < .047) | (distance > .158))
            self.support += current
            self.empty += vacant
            if self.check_height is not None and current[1]:
                lift(self.check_height,.035)
            if age % 10 == 0:
                print(f"Pickup step={ctl.t} middle_support={self.support.tolist()}/10 "
                      f"tip_separation_mm={(distance*1000).round(1).tolist()}", flush=True)
                secure = (self.support >= 7) & current
                absent = (self.empty >= 7) & vacant
                self.support[:] = self.empty[:] = 0
                if secure.all():
                    ctl.held[:] = True
                    ctl.confirm[:] = 10
                    ctl.enter("support")
                elif absent[0] and secure[1]:
                    self.recover(ctl)
                elif absent[1] and (secure[0] or absent[0]):
                    # Only release a failed gripper. If the centre is the
                    # surviving grip the standard recovery retries R1.
                    ctl.held[:] = secure
                    ctl.confirm[:] = secure.astype(int)*10
                    if not secure[0]:
                        ctl.middle = None
                    ctl.enter("recover")
                elif age >= 20 and secure[1] and self.check_height is None:
                    # If the cloth stays near a fully closed R0, test whether
                    # it follows an extra 25 mm before treating R0 as empty.
                    self.check_height = min(top+.184,jaw[0,2]+.025)
                    print(f"Pickup step={ctl.t} recheck_center_lift", flush=True)
        elif phase == "middle_release":
            a[0,8] = -1.
            lift(top+.205,.12)
            if age >= 32:
                if self.retries > 1:
                    ctl.enter("middle_return")
                else:
                    self.stage = max(0,self.stage-1)
                    ctl.enter("middle_draw")
        elif phase == "middle_return":
            # Retract to the original hover before using ordinary corner recovery.
            # R1 keeps supporting the first end, undoing its staging displacement.
            lift(top+.205,.115)
            a[0,8] = -1.
            if jaw[0,2] > top+.153:
                home = ctl.goals[0,:2].copy()
                home[1] = min(home[1], base[1,1]-.570)
                done = aim(home,0.)
                delta = self.origin[:2]-jaw[1,:2]
                if not geo.follows(obs,1):
                    self.resume = phase
                    self.bad = self.stable = 0
                    ctl.enter("middle_recheck")
                    return a
                a[1,:2] = np.clip(geo.drive(rot2(-err[1])@delta), -.15, .15)
                if self.raised:
                    geo.joints(a[1],obs["controller_target"][1],self.origin[2]-base[1,2],speed=.045)
                if (done and np.max(abs(delta)) < .010) or age >= 100:
                    # Refresh the corner estimate after a single-end drag.
                    pts = hem_cloud(obs,geo,ctl.axes,self.ref)
                    band = pts[(pts[:,1] < self.ref[1]-.055) & (abs(pts[:,2]-top) < .070)]
                    if len(band) >= 24:
                        free = np.percentile(band[:,1],2)
                        region = band[band[:,1] < free+.06]
                        if matched(region):
                            guess = np.array([np.median(region[:,0]),free-.014])
                            if np.linalg.norm(guess-ctl.goals[0,:2]) < .21:
                                ctl.goals[0,:2] = guess
                    ctl.middle = None
                    ctl.fine[0] = False
                    ctl.enter("refine")
        return a


# Side of wearer, roll R0/R1 in degrees, R1 height and depth relative to
# R0, slack reserved in the measured grasp length, tip offset in Z and
# minimum steps. Reverse the initial split for a confirmed upper target.
POSES = (
    (0,  78, -68,  .100, -.038, .000, -.046, 58),
    (0,  77, -64,  .055,  .005, .016, -.075, 24),
    (0,   5, -10, -.060,  .025, .004, -.030, 58),
    (0, -45, -65,  .095, -.065, .000, -.040, 56),
    (0, -45, -55,  .072,  .000, .025, -.066, 30),
    (0, -67, -38,  .038,  .032, .018, -.093, 26),
    (2,   0,   0,  .000,  .000, .006, -.040, 62),
    (1,  65,  45, -.085,  .050, .000, -.044, 62),
    (1,  55,  45, -.055,  .000, .021, -.075, 29),
    (1,  32, -55,  .050, -.040, .010, -.064, 88),
    (1,  74, -69,  .090,  .020, .000, -.034, 52),
    (1,  78, -64,  .032,  .000, .024, -.082, 32),
)


def present(stage, limbs, front, flip, limit, side):
    """At a short span use a height split only if there is lateral room."""
    hand, a, b, dz, depth, reserve, z, n = POSES[stage-1]
    if stage <= 2 and side == "upper":
        dz, depth = -dz, -depth
    up = np.array([0., 0., 1.])
    right = np.cross(front, up)
    sign = 1 if flip else -1
    tips = limbs[:,0]
    tip = tips.mean(0) if hand == 2 else tips[hand]
    stand = .180 if hand == 2 else .130
    mid = tip+stand*front+z*up
    span = min(.410, limit)
    width_floor = min(.192, span)
    span = max(width_floor, span-reserve)
    capacity = np.sqrt(max(0.,span**2-width_floor**2))
    scale = min(1.,capacity/max(1e-8,np.hypot(depth,dz)))
    dz, depth = scale*dz, scale*depth
    width = np.sqrt(max(0.,span**2-depth**2-dz**2))
    jaws = mid+np.outer([-.5,.5],sign*width*right+depth*front+dz*up)
    margin = min(jaws@front)-max(tips@front)
    jaws += max(0.,.101-margin)*front
    a, b = np.deg2rad([a,b])
    return jaws,sign*(a-b)/2,(a+b)/2,n


def wrist_clearance(obs, geo, jaws, target, limbs):
    """Minimum projected wrist axis and camera distance to either arm.

    These points approximate the hand-side tool behind a grasp. They can
    veto a planned translation, never establish that there is no collision.
    """
    axis = np.outer(np.linspace(0.,-.295358,31), [1.,0.,0.])
    local = np.vstack([axis, geo.WRIST[:,3]])
    centers = np.stack([geo.world(geo.world(local,g),b) for g,b in zip(
        obs["grasp_pose_base"],obs["base_pose_world"])])
    ray = (target-jaws)[:,None,:]*np.linspace(0.,1.,21)[None,:,None]
    samples = (centers[:,:,None,:]+ray[:,None,:,:]).reshape(-1,3)
    if not np.isfinite(samples).all() or not np.isfinite(limbs).all():
        return 0.
    least = np.inf
    for tip,wrist,elbow in limbs:
        for start,end in ((tip,wrist),(wrist,elbow)):
            v = end-start
            if v@v < 1.e-6:
                return 0.
            d = samples-start
            closest = np.outer(np.clip(d@v/(v@v),0.,1.),v)
            least = min(least, np.linalg.norm(d-closest,axis=1).min())
    return float(least)


def retract(jaws, tips, front, limit):
    """Back out along the horizontal approach axis from the observed jaws."""
    pair = jaws.copy()
    delta = jaws[1]-jaws[0]
    length = np.linalg.norm(delta)
    if length > limit:
        pair = jaws.mean(0)+np.outer([-.5,.5],delta*(limit/length))
    clearance = min(pair@front)-max(tips@front)
    return pair+np.clip(.135-clearance,.025,.200)*front
