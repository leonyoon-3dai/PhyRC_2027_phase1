"""Host-side metric observations from the current and reset public frames only.

Positions are estimates of visible surfaces or measured robot origins. Neither
cloth proximity nor an apparent gap establishes grasp, clearance or insertion.
"""
import numpy as np

from participant.score_first import (facing, guide, hand_evidence, hands, hem, middle,
                                     policy, rim_observation, tip_sections)


def _mm(m):
    return None if m is None else np.round(np.asarray(m, float)*1000, 1).tolist()


def _deg(rad):
    return np.rad2deg(np.asarray(rad, float)).round(1).tolist()


def _edge(obs, axes, center):
    """Allow a single visible head at reset. Require a broad, unclipped edge."""
    estimates = []
    for cam in (3, 4):
        mask = policy.colors(obs, cam)[2]
        points = policy.cloud(obs, cam, mask) @ axes
        x, y, z = (points-center).T
        band = (abs(y) < .35) & (abs(z) < .006) & (abs(x) < .28)
        if band.sum() < 80:
            continue
        edge = np.percentile(x[band], 1)
        v, u = np.nonzero(mask)
        near = band & (abs(x-edge) < .012) & (v < 253) & (u > 2) & (u < 253)
        if near.sum() >= 12 and np.ptp(y[near]) > .25 and edge > -.27:
            estimates.append(center[0]+edge)
    if estimates and np.ptp(estimates) <= .012:
        return np.mean(estimates)
    return None


def _table(obs, axes, source):
    for i in range(2):
        ends = policy.find_hem(obs, i, axes)
        if ends is None:
            continue
        notch = hem.neckline(obs, i, axes, ends, policy.colors, policy.cloud)
        center = ends.mean(0)
        # find_hem pads each side by 14 mm and sets Z to table height.
        # Undo that padding and recover the observed band surface heights.
        ends[:, 1] += [.014, -.014]
        yellow = policy.cloud(obs, i+3, policy.colors(obs, i+3)[1]) @ axes
        for end in ends:
            near = yellow[np.linalg.norm(yellow-end, axis=1) < .065]
            if len(near) < 3:
                break
            end[2] = np.median(near[:, 2])
        else:
            estimate = dict(source=f"{source}_R{i}_head", top_z_T=_mm(center[2]),
                            front_edge_x_T=_mm(_edge(obs, axes, center)),
                            hem_ends_low_high_y_T=_mm(ends), collar_V_up=notch)
            return estimate, center, ends
    return None


def _table_band(obs, axes, center):
    """Live yellow returns around the reference hem. Require both views for a gap."""
    cloud = middle.hem_cloud(obs, policy, axes, center)
    strip = cloud[abs(cloud[:, 1]-center[1]) < .030, :3]
    result = dict(center_strip_median_T=_mm(np.median(strip, axis=0)) if len(strip) >= 8 else None,
                  two_lips=None)
    # Report the resolved 60 mm strip closest to the observed hem midline.
    for offset in sorted(range(-180, 181, 20), key=abs):
        b = middle.bands(cloud, center[1]+.001*offset)
        if b is not None:
            result["two_lips"] = dict(lower_T=_mm([b["lx"], b["y"], b["lz"]]),
                                      upper_T=_mm([b["ux"], b["y"], b["uz"]]),
                                      vertical_gap=_mm(b["gap"]),
                                      lower_exposure=_mm(b["exposure"]))
            break
    return result


def _wrist(obs, i, axes, jaw, base_axes, end):
    """Describe nearby cloth independently of whether the corner is visible."""
    cam = i+1
    blue, yellow, _ = policy.colors(obs, cam)
    cloth = policy.cloud(obs, cam, blue | yellow)
    d = np.linalg.norm(cloth-jaw, axis=1)
    result = dict(cloth_px_within63mm=int(np.sum(d < .063)),
                  cloth_25th_nearest=_mm(np.partition(d, 24)[24]) if len(d) >= 25 else None,
                  yellow_minus_jaw_B=None, corner_minus_jaw_B=None)
    if yellow.sum() < 8:
        return result
    points = policy.cloud(obs, cam, yellow)
    distance = np.linalg.norm(points-jaw, axis=1)
    if np.sum(distance < .10) >= 8:
        nearest = points[np.argpartition(distance, 7)[:8]]
        result["yellow_minus_jaw_B"] = _mm((np.median(nearest, axis=0)-jaw) @ base_axes)
    if end is None or blue.sum() < 100:
        return result
    p = points @ axes
    x, y, z = (p-end).T
    near = (abs(x) < .105) & (abs(y) < .16) & (abs(z) < .18)
    if near.sum() < 30:
        return result
    side = np.percentile(p[near, 1], 2 if i == 0 else 98)
    edge = near & (abs(p[:, 1]-side) < .025)
    v, u = np.nonzero(yellow)
    if edge.sum() >= 8 and np.mean((v[edge] < 3) | (v[edge] > 252) |
                                   (u[edge] < 3) | (u[edge] > 252)) < .25:
        corner = np.median(p[edge], axis=0)
        corner[1] = side
        result["corner_minus_jaw_B"] = _mm((axes @ corner-jaw) @ base_axes)
    return result


def _wearer(obs, initial, jaws, axes):
    pair = hands.estimate_hands(initial)
    ref = initial if pair is not None else obs
    if pair is None:
        pair = hands.estimate_hands(obs)
    if pair is None:
        return None
    limbs = hands.estimate_limbs(ref)
    front = np.cross(pair[1]-pair[0], guide.UP)
    front /= np.linalg.norm(front)
    wearer = np.column_stack((np.cross(front, guide.UP), front, guide.UP))
    origin = pair.mean(0)

    def xyz(p):
        return _mm((p-origin) @ wearer)

    forward = np.stack([policy.rot(b)[:, 0] for b in obs["base_pose_world"]]) @ wearer
    frame = dict(source="reset" if ref is initial else "live", midpoint_T=_mm(origin @ axes),
                 front_yaw_T_deg=_deg(np.arctan2(front @ axes[:, 1], front @ axes[:, 0])),
                 base_yaw_W_deg=_deg(np.arctan2(forward[:, 1], forward[:, 0])),
                 jaw_W=xyz(jaws), hands_right_left_W=xyz(pair))
    if limbs is not None:
        frame.update(tips_right_left_W=xyz(limbs[:, 0]), wrists_right_left_W=xyz(limbs[:, 1]),
                     elbows_right_left_W=xyz(limbs[:, 2]))
    if np.linalg.norm(jaws.mean(0)-origin) > .65:
        return frame

    def opening(reading):
        if reading is None:
            return None
        center = reading["center"]
        data = dict(center_W=xyz(center), span=_mm(reading["span"]),
                    signed_gap_30deg=_mm(reading["gap"]), incline_deg=_deg(reading["angle"]),
                    inclined_gap=_mm(reading["tilted"]), two_robot_fraction=round(float(reading["support"]), 2),
                    depth_probe_clear=bool(guide.clear_probe(obs, policy, reading, front)))
        if limbs is not None:
            i = int(np.argmin(np.linalg.norm(limbs[:, 0]-center, axis=1)))
            data.update(nearest_tip=guide.SIDES[i], center_minus_tip_W=_mm((center-limbs[i, 0]) @ wearer),
                        center_minus_wrist_W=_mm((center-limbs[i, 1]) @ wearer))
        return data

    frame.update(jaw_R1_minus_R0_W=_mm((jaws[1]-jaws[0]) @ wearer),
                 yellow_slot=opening(guide.slot(obs, policy, jaws, front, short=True)),
                 wearer_facing_slot=opening(facing.slot(obs, policy, jaws, front, short=True)))
    if limbs is not None:
        frame["rim"] = rim_observation.observe(obs, jaws, limbs, front)
        frame["tip_sections"] = tip_sections.observe(obs, jaws, limbs, front)
        frame["hand_surfaces"] = hand_evidence.observe(obs, jaws, limbs, front, initial=ref)
        frame["min_tool_axis_or_camera_to_arm_axis"] = _mm(
            middle.wrist_clearance(obs, policy, jaws, jaws, limbs))
    return frame


def telemetry(public, initial):
    """Provide JSON-ready observations in mm and degrees. Missing evidence is null."""
    reset_bases = initial["base_pose_world"].astype(float)
    forward = policy.rot(reset_bases[0])[:, 0]
    forward[2] = 0
    forward /= np.linalg.norm(forward)
    axes = np.column_stack((forward, np.cross(guide.UP, forward), guide.UP))
    bases = public["base_pose_world"].astype(float)
    rotations = np.stack([policy.rot(b) for b in bases])
    headings = rotations[:, :, 0] @ axes
    grips = public["grasp_pose_base"]
    jaws = np.stack([policy.world(g[:3], b) for g, b in zip(grips, bases)])
    joints = public["joint_position"]
    data = dict(units="mm and deg, rows R0,R1",
                T="world origin, reset R0 forward,left,up", B="own live base forward,left,up",
                W="hand midpoint, wearer right,front away,up",
                reset_base_midpoint_T=_mm(reset_bases[:, :3].mean(0) @ axes),
                base_T=_mm(bases[:, :3] @ axes), base_yaw_T_deg=_deg(np.arctan2(headings[:, 1], headings[:, 0])),
                base_xy_separation=_mm(np.linalg.norm(bases[1, :2]-bases[0, :2])),
                jaw_T=_mm(jaws @ axes), jaw_B=_mm(grips[:, :3]),
                jaw_separation_3d=_mm(np.linalg.norm(jaws[1]-jaws[0])),
                lift=_mm(joints[:, 3]), arm_extension=_mm(joints[:, 4:8].sum(axis=1)),
                wrist_yaw_pitch_roll_deg=_deg(joints[:, 8:11]),
                finger_origin_spacing=_mm(public["fingertip_origin_distance"][:, 0]),
                table=None, wearer=_wearer(public, initial, jaws, axes))
    table = _table(initial, axes, "reset")
    if table is None and public is not initial:
        table = _table(public, axes, "live")
    ends = [None, None]
    if table is not None:
        data["table"], center, ends = table
        fingers = np.stack([policy.world(t, b) for t, b in zip(public["fingertip_position_base"], bases)])
        data["table"].update(jaw_z_minus_top=_mm(jaws[:, 2]-center[2]),
                             finger_origin_z_minus_top=_mm(fingers[:, :, 2]-center[2]),
                             hem_end_minus_jaw_B=_mm([(axes @ e-j) @ r for e, j, r in zip(ends, jaws, rotations)]))
        if np.min(np.linalg.norm(jaws-center @ axes.T, axis=1)) < .65:
            data["live_table_band"] = _table_band(public, axes, center)
    data["wrist_view"] = [_wrist(public, i, axes, jaws[i], rotations[i], ends[i]) for i in range(2)]
    return data
