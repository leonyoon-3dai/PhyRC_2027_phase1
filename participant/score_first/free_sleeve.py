"""One-wrist cooperative practice after the ordinary bilateral start check.

Only public decision boundaries enter this observer. The operator chooses
all movements, both sites and the decision to verify each purchase.
"""
from collections import deque

import numpy as np

from . import center_layer, cuff_window, direct, hands, operator_progress, policy, sleeve_views
from .upper_entry import _bands


BAND = ("band-left", "band-right")
LIFT = ("lift-left", "lift-right")
VARIANTS = ("free-left", "free-right", *BAND, *LIFT)

_RIGHT_PLAN = """

Right sleeve strategy after release. Use the live views to choose the two
sites afresh. R1 first anchors the outer upper edge beside the knuckles.
After verifying R1, look toward the fingertips for a distinct inner lower
lip for R0. Inspect from below or change the view if the fold hides it.
Avoid grabbing the same top panel twice. Keep the tools clear of the hand.

In thread, hold R1 still and use one 5–8 mm R0 stroke down and toward the
wearer's midline to open a diagonal gap. Trace that same edge in two views.
When it clears the knuckles, let R0 catch up along the forearm while R1
stays put. Reduce the forearm offset between jaws without closing the gap.
Then alternate short strokes toward the elbow, moving one jaw at a time.

If both jaws press the top fold or the rim disappears, stop pulling
immediately. A jump to a different blue patch is not progress. Use review
to change the viewing angle and locate the lower lip again. If the R0
purchase failed, keep R1 secure. Never release in thread. Only in
verify_second, reassess or recover, use recover at rest to reopen R0 alone,
wait for separation, then choose a different visible edge. Respect allowed,
close_jaw and the two-view checks."""


def _index(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown free sleeve trial")
    return cuff_window.SIDES.index(variant[5:])


def briefing(variant):
    i = _index(variant)
    side = cuff_window.SIDES[i]
    if variant in LIFT:
        return _lift_brief(i, side)
    if variant in BAND:
        return _band_brief(i, side)
    common = f"""This exercise supersedes the earlier transfer, wrist, neckline and
closed-grip rules. Both robots work ONLY on the wearer's {side} wrist through
its OWN blue sleeve. Read support_20hz.free_sleeve on every turn. Do not infer
support from the earlier grasp. Report hand states honestly. Keep the original
lead name. dressing.release is always none. The action grip value directly
controls each jaw here. R0 cameras are 1,3 and R1 cameras 2,4.

release: stage regrasp. Hold both tools stationary with each first eight
values zero. Open BOTH at once (-1 each) and wait for physical separation.
separate: stay still and keep both open. Compare before_release and
after_release. Check the shirt still hangs from both arms. If it dropped,
report what changed and recover before continuing.
travel: back both jaws away OPEN, then bring both to opposite sides of this
same wrist with clearance. Grip 0 preserves intent. Keep both open throughout
travel. Do not choose sites from the old pose. Review or recover while moving.
Use geometry.offset_mm (right, along forearm, upward), jaw_mm, gap_mm and
base_mm. Avoid crossing tools. Obtain distinct local views and brake.
choose / choose_second: inspect the actual fist, fingertips, wrist and sleeve
edge NOW. A blue patch may be a fold. Select facing points on an open rim,
or the caught lip and neighboring sleeve material that frees a fold. Use
review to adjust the open jaw. Only when close_jaw is set AND you see the
intended purchase, cite two supporting IDs in {side}_views, describe the
site, then regrasp at rest with +1 ONLY on that jaw. R{i} first. Keep
R{1-i} open until the first grip is verified. Select the second site afresh.
verify_first / verify_second: check actual closure and visible purchase. In
review, cite two pinch_views for that jaw in {side}_views and begin check
with HOLD-R0 or HOLD-R1 only when physically holding the chosen sleeve.
If missed, recover at rest by opening only the failed jaw. Keep the other
grip secure. Do not report a purchase from closure or proximity alone.
Wait for actual separation before attempting another grip. If an earlier
grip disappears, inspect it again before moving the other jaw.
thread: with both verified make room and guide the opening over fingertips
and wrist toward the elbow. Use sleeve for one short 5–10 mm movement per
decision. Compare cloth and jaw motion. After two stalls stop pulling.
reassess: change angle or inspect different material with review. Re-evaluate
the grip and never repeat a stalled tug. In recover secure the garment first.
Report through only for visible fingertips AND wrist outside the same sleeve,
cloth continuing up that arm, in two cited views at two decisions. A hand
visible through the hem or neck cannot count. Protect an exit. No other sleeve."""
    return common + _RIGHT_PLAN if variant == "free-right" else common


def _band_brief(i, side):
    return f"""This exercise supersedes the earlier transfer and closed-grip rules.
Both robots serve the wearer's {side} arm. Read support_20hz.free_sleeve and
its band packet each turn. Keep the original lead name and dressing.release
none. Zero grip action preserves intent. Camera pairs are R0 1,3 and R1 2,4.

release / separate: regrasp at rest with BOTH grip actions -1 and all other
values zero. Keep both open until physical separation. Check both forearms
after release. Recover a slipped garment before pulling. In travel use review
to approach the same {side} forearm from opposite sides OPEN. Keep clearance.

hem: band.rim_along_mm estimates where to look along the forearm from the
wrist, positive toward the elbow. Compare geometry.offset_mm in wearer
right, along, up order. Trace ONE continuous yellow bottom stripe in two views, checking
its continuity with the blue body. Exclude the neck, reflections and doubled
folds. R{i} first anchors blue immediately beside that stripe. R{1-i} then
selects a separate fold beside the SAME stripe. In choose / choose_second
inspect the live edge from a new angle if needed. Only when close_jaw matches
and two listed band.close_views support the site, cite them in {side}_views,
describe the edge, then regrasp at rest with +1 on that jaw alone.
In verify_first / verify_second confirm actual closure AND cloth purchase.
Use stationary review citing two pinch_views, check beginning HOLD-R0 or
HOLD-R1 only if truly caught. Recover a miss by reopening only the pending
jaw at rest. Wait for physical separation and select a fresh site.

In thread use sleeve for ONE 5–10 mm stroke at a time. Keep R{i} steady.
R{1-i} separates the fold outward and below, then feeds the freed stripe
toward the elbow. Recheck the same line after each move. Protect the other
arm. Stop feeding if it slips. Never drag both jaws over the top of the fist.
band net distances compare recent decisions. Positive rim and arm blue gains
mean closer to elbow. Yellow points, blue patches and clear depth alone never
identify an opening or skin. Missing cues mean unknown. Change the view now
if occluded. No idle waits or repeated failed tugs.

When band.switch is set, stop pulling. Keep R{i} closed. If release_helper
is true and the anchor is secure, use recover at rest to open ONLY R{1-i}
with -1, all else zero. Otherwise review from another angle to see the
anchor. Do not reopen a good anchor. In sleeve mode find the real blue
sleeve around the fingertips, separate from the yellow hem. Approach its
opposite lip with R{1-i} open, choose a different site, regrasp and verify
as above. R{i} holds the garment up while R{1-i} opens the lip and guides
it over the knuckles toward the wrist. Respect allowed. Report through only
when fingertips AND wrist lie outside that sleeve with cloth continuing up
the arm in two cited views at two decisions. Protect a real exit."""


def _coverage(obs, arms):
    """Track bilateral near-elbow cloth independently of the travelling jaws."""
    if not arms:
        return {}
    views = []
    for cam in (1, 2, 3, 4):
        blue, yellow, _ = policy.colors(obs, cam)
        views.append((policy.cloud(obs, cam, blue, 2), policy.cloud(obs, cam, yellow)))
    result = {}
    for side, (tip, basis, length, wrist) in zip(cuff_window.SIDES, arms):
        # Use the elbow as a local search centre. Never use this point for grip evidence.
        reading = _bands(views, tip, basis, tip+length*basis[:, 1], length, wrist)
        result[side] = {k+"_mm": None if reading[k] is None else
                        round(float((reading[k]-length)*1000), 1) for k in ("rim", "blue")}
    return result


def _tips(obs, arms, i):
    if not arms:
        return []
    ids = []
    for cam in (1, 2, 3, 4):
        depth = obs["depth"][cam, ..., 0]
        valid = obs["depth_valid"][cam, ..., 0] & np.isfinite(depth) & (depth > 0)
        skin = policy.cloud(obs, cam, hands._warm_patch(obs["rgb"][cam], valid))
        if np.count_nonzero(np.linalg.norm(skin-arms[i][0], axis=1) < .045) >= 3:
            ids.append(cam)
    return ids


def _distance(a, b):
    if a is None or b is None:
        return None
    return round(float(np.linalg.norm(np.subtract(a, b))), 1)


def _sites(g, i):
    return set(g["pinch_views"][i]) if g else set()


def _edge_views(obs, arm, rim):
    """Local yellow and adjacent blue candidates. The operator checks stripe identity."""
    result = [[], []]
    if arm is None or rim is None:
        return result
    tip, basis, length, wrist = arm
    jaws = [policy.world(g[:3], b) for g, b in zip(obs["grasp_pose_base"], obs["base_pose_world"])]
    for cam in (1, 2, 3, 4):
        blue, yellow, _ = policy.colors(obs, cam)
        points = policy.cloud(obs, cam, yellow)
        x, y, z = ((points-tip) @ basis).T
        local = points[(abs(x) < .155) & (abs(z) < .180) & (y >= wrist-.050)
                       & (abs(y-length-rim*.001) <= .075)]
        cloth = policy.cloud(obs, cam, blue)
        for i, jaw in enumerate(jaws):
            if (np.count_nonzero(np.linalg.norm(local-jaw, axis=1) < .070) >= 3 and
                    np.count_nonzero(np.linalg.norm(cloth-jaw, axis=1) < .045) >= 4):
                result[i].append(cam)
    return result


def _net(values, limit=35):
    """Compare two pairs, rejecting gaps and discontinuous depth patches."""
    if len(values) < 4 or None in values or np.any(abs(np.diff(values)) > limit):
        return None
    return round(float(sum(values[-2:])-sum(values[:2]))/2, 1)


class _Band:
    """Use distinct hem and sleeve purchases. Never move either tool here."""

    def __init__(self, i, arms):
        self.i = i
        self.arm = arms[i] if arms else None
        self.mode = "hem"
        self.switch = self.avoid = None
        self.rows = deque(maxlen=6)

    def observe(self, obs, g, coverage, f, held, stalls):
        side = cuff_window.SIDES[self.i]
        target = coverage.get(side, {})
        other = coverage.get(cuff_window.SIDES[1-self.i], {})
        rim, blue = target.get("rim_mm"), target.get("blue_mm")
        self.edges = _edge_views(obs, self.arm, rim) if g else [[], []]
        self.anchor = bool(g and held[self.i] and len(_sites(g, self.i)) >= 2)
        active = g and all(held)
        if not active:
            self.rows.clear()
        else:
            self.rows.append((rim, blue, other.get("rim_mm"), f["alignment_mm"],
                              tuple(g.get("blue_pair", [])), len(f["tip_views"]) >= 2,
                              len(g.get("clear", [])) >= 2, f["jaw_motion_mm"]))
        n = len(self.rows)
        gains = [_net([r[k] for r in self.rows]) for k in range(3)]
        same = n >= 4 and self.rows[0][4] and len({r[4] for r in self.rows}) == 1
        align = _net([r[3] for r in self.rows], 25) if same else None
        tips = sum(r[5] for r in self.rows)
        clear = sum(r[6] for r in self.rows)
        if active and self.switch is None and len(f["tip_views"]) < 2:
            if stalls >= 2:
                self.switch = "stalled"
            elif n >= 4:
                if gains[2] is not None and gains[2] <= -20:
                    self.switch = "protect_other_arm"
                elif self.mode == "hem":
                    if all(a is not None and a >= -90 and b is not None and b >= -140
                           for a, b, *_ in list(self.rows)[-2:]):
                        self.switch = "near_elbow"
                    elif gains[0] is None or gains[0] < 4:
                        self.switch = "check_edge" if gains[0] is None else "no_hem_gain"
                elif align is None or align > -3:
                    self.switch = "change_view_and_site" if align is None else "no_centering"
        along = None if self.arm is None or rim is None else round(float(
            (self.arm[2]-self.arm[3])*1000 + rim), 1)
        self.packet = dict(mode=self.mode, switch=self.switch, samples=n, yellow_near_views=self.edges,
                           rim_along_mm=along,
                           rim_net_mm=gains[0], arm_blue_net_mm=gains[1], other_rim_net_mm=gains[2],
                           wrist_centering_mm=None if align is None else -align,
                           wrist_depth_two_views=clear, tips_two_views=tips,
                           jaw_path_mm=round(sum(r[7] or 0 for r in list(self.rows)[1:]), 1),
                           release_helper=bool(active and self.switch and self.anchor),
                           avoid_helper_mm=self.avoid, close_views=[])

    def reopen(self, i, g):
        if self.switch and g and i == 1-self.i and self.anchor:
            self.mode = "sleeve"
            self.avoid = list(g["offset_mm"][i])
            self.switch = None
        self.rows.clear()


def _lift_brief(i, side):
    return f"""This exercise replaces the earlier two-jaw hem feed. Both robots
serve the wearer's {side} wrist. Read support_20hz.free_sleeve including
center and band on each decision. Keep the original lead name. Always set
dressing.release to none. Zero gripper action preserves intent. R0 uses
views 1,3 and R1 2,4. Follow allowed. No idle waits or repeated failed pulls.

At release / separate use regrasp at rest, BOTH jaw commands -1, every other
component zero until physical separation. Keep both jaws open during travel.
R{1-i} approaches the upper BLUE panel between the two wrists from above.
R{i} moves toward the {side} wrist from outside, staying clear of the first
jaw. Center.jaw_delta_mm gives world xyz from each jaw to the candidate,
not an action vector. If missing or ambiguous, change viewpoint. Check the
same upper fold in two views. Avoid the lower panel and the neckline.

At choose / choose_second close ONLY close_jaw. Name the site, cite two
band.close_views in {side}_views and use regrasp motionless, +1 only on that
jaw. In verify_first / verify_second check the new grasp in two pinch_views.
Confirm only a real purchase with stationary review, check starting HOLD-R0
or HOLD-R1 for that jaw. Reopen a miss via recover, only the pending jaw
at rest with -1. Confirm separation and select a different visible fold.

Once R{1-i} holds the center, R{i} stays open. Use review for ONE gentle
5–10 mm upward test, biasing a few mm toward the elbows if the cloth folds
over the knuckles. Reinspect immediately. Lift only the top layer enough to
unload the drape. Do not pull the entire shirt taut. A clear depth signal
alone is not skin or an opening. Require a visible gap at the {side} hand.
When center.ready, hold R{1-i} there. R{i} approaches a distinct blue sleeve
lip at the wrist, not a smooth panel. Verify the new grip as above.

Use sleeve in thread only. R{1-i} supports without a further upward tug.
R{i} separates the lip, then feeds it over the knuckles in 5–8 mm strokes.
If band.switch is set stop pulling, ease the tension and inspect another
angle. If release_helper is true, keep the center closed, use recover at
rest to open ONLY R{i}, and find a different edge. When center.reset_center
is true with no wrist grasp, ease down first and reopen only R{1-i} at rest.
Protect the opposite arm. Never count a lifted fold as an exit. Report
through only for fingertips and wrist outside their own sleeve with cloth
continuing up the arm in two views twice. A prolonged stall can end this
60 s trial at 30 or 45 s. A fresh gain can earn up to two 30 s extensions."""


class _CenterLift:
    """Support the middle with the opposite jaw before choosing a wrist lip."""

    def __init__(self, i, arms):
        self.i, self.arms = i, arms
        self.arm = arms[i] if arms else None
        self.anchor_jaw = 1-i
        self.mode = "center"
        self.base = self.switch = self.avoid = None
        self.anchor = self.ready = self.reset = False
        self.attempts = 0
        self.rows = deque(maxlen=6)

    def observe(self, obs, g, coverage, f, held, stalls):
        c = self.center = center_layer.measure(obs, self.arms, self.i)
        a = self.anchor_jaw
        other = coverage.get(cuff_window.SIDES[a], {}).get("rim_mm")
        self.anchor = bool(g and held[a] and len(_sites(g, a)) >= 2)
        good = c["upper_mm"] is not None and len(c["upper_views"]) >= 2 and not c["ambiguous"]
        height = c["upper_mm"] if good else None
        lower = c["lower_mm"]
        clear = len(c["wrist_clear_views"])
        self.reset = False
        z = float(policy.world(obs["grasp_pose_base"][a, :3], obs["base_pose_world"][a])[2])*1000
        if not held[a]:
            self.attempts = 0
            self.base = None
            self.ready = False
            self.rows.clear()
        if self.anchor and self.base is None and good:
            self.base = height, lower, other, clear, z
        rise = width = retreat = jaw_rise = None
        if self.base is not None:
            h, low, rim, visible, initial_z = self.base
            jaw_rise = round(z-initial_z, 1)
            rise = None if height is None else round(height-h, 1)
            if rise is not None and lower is not None and low is not None:
                width = round(rise-(lower-low), 1)
            if rim is not None and other is not None:
                retreat = round(rim-other, 1)
            risk = None
            if retreat is not None and retreat >= 15:
                risk = "protect_other_arm"
            elif (width is not None and width <= -5) or (visible >= 2 and clear == 0):
                risk = "gap_narrowed"
            elif jaw_rise > 20 or (rise is not None and rise > 20):
                risk = "too_high"
            if risk:
                self.ready = False
                self.switch = risk
            else:
                # A change in visible cloth alone can be a new patch. Require
                # actual motion of the supporting jaw as well.
                self.ready = bool(self.anchor and rise is not None and 3 <= rise <= 20
                                  and 2 <= jaw_rise <= 20 and abs(rise-jaw_rise) <= 10)
        if held[a] and not held[self.i] and not self.ready:
            self.attempts += 1
            if self.attempts >= 6 and self.switch is None:
                self.switch = "reselect_center"
        else:
            self.attempts = 0
        if all(held):
            self.rows.append(f["alignment_mm"])
            if self.switch is None and len(f["tip_views"]) < 2:
                change = _net(list(self.rows), 25)
                if stalls >= 2:
                    self.switch = "stalled"
                elif len(self.rows) == 6 and (change is None or change > -3):
                    self.switch = "change_view_and_site"
        else:
            self.rows.clear()
        if self.switch and held[a] and not held[self.i]:
            self.reset = True
        self.center.update(ready=self.ready and self.anchor and not self.switch,
                           reset_center=self.reset, rise_mm=rise, jaw_rise_mm=jaw_rise,
                           attempts=self.attempts, layer_gap_change_mm=width,
                           other_retreat_mm=retreat, center_jaw=f"R{a}", wrist_jaw=f"R{self.i}")
        self.packet = dict(mode=self.mode, switch=self.switch, samples=len(self.rows),
                           release_helper=bool(all(held) and self.switch and self.anchor),
                           close_views=[], avoid_helper_mm=self.avoid)

    def selection(self, i, g):
        if i == self.anchor_jaw:
            if self.center["ambiguous"] or self.center["upper_mm"] is None:
                return []
            return sorted(set(self.center["near_views"][i]) & set(self.center["upper_views"]))
        if (not self.center["ready"] or g["jaw_mm"][i] > 140
                or self.avoid is not None and _distance(g["offset_mm"][i], self.avoid) < 12):
            return []
        return sorted(set(g["blue_views"]) & set(g["grip_views"][i]))

    def reopen(self, i, g):
        if i == self.i and g:
            self.avoid = list(g["offset_mm"][i])
        self.switch = None
        self.rows.clear()


class FreeSleeve:
    def __init__(self, progress, variant):
        self.i = _index(variant)
        self.side = cuff_window.SIDES[self.i]
        self.reference = progress.reference
        self.arms = cuff_window._arms(self.reference)
        self.lift = variant in LIFT
        self.first = 1-self.i if self.lift else self.i
        self.band = (_CenterLift(self.i, self.arms) if self.lift else
                     _Band(self.i, self.arms) if variant in BAND else None)
        self.before = self.after = self.origin = None
        self.step = self.command_step = self.last_stage = None
        self.geometry = self.pending = self.released = None
        self.reopening = None
        self.grasped = [False, False]
        self.peak = np.zeros(2)
        self.stalls = self.exits = self.tip_count = 0
        self.threaded = self.tip_hidden = False

    def _feedback(self, g, tips, coverage=None):
        old = self.geometry
        blue = g and g["blue_mm"]
        alignment = _distance([blue[0], blue[2]], [0., 0.]) if blue is not None else None
        prev = old and old["blue_mm"]
        gain = None if prev is None or alignment is None else round(
            _distance([prev[0], prev[2]], [0., 0.])-alignment, 1)
        shift = _distance(blue, prev)
        travel = (max(_distance(a, b) for a, b in zip(g["offset_mm"], old["offset_mm"]))
                  if old and g else None)
        if self.last_stage == "sleeve":
            # The wrist patch may stay still while the hem moves up the arm.
            # During hem work use only a continuous yellow displacement here.
            response = shift
            if self.band and self.band.mode == "hem":
                prev_rim = self.band.rows[-1][0] if self.band.rows else None
                rim = (coverage or {}).get(self.side, {}).get("rim_mm")
                response = None if prev_rim is None or rim is None else abs(rim-prev_rim)
                if response is not None and response > 35:
                    response = None
            weak = travel is None or travel < 2 or response is None or response < 2
            self.stalls = self.stalls+1 if weak else 0
        elif self.stalls >= 2 and old and g and self.last_stage == "review":
            changed = any(_distance(a["dir"], b["dir"]) >= .1
                          for a, b in zip(old["cameras"], g["cameras"]))
            if changed or (travel >= 3 and shift is not None and shift >= 2):
                self.stalls = 0
        if self.threaded and all(self.grasped):
            if len(tips) < 2:
                self.tip_hidden = True
            self.tip_count = self.tip_count+1 if len(tips) >= 2 else 0
        return dict(alignment_mm=alignment, centering_mm=gain, blue_shift_mm=shift,
                    jaw_motion_mm=travel, tip_views=tips,
                    new_tip=self.tip_hidden and self.tip_count == 2,
                    regression=gain is not None and gain <= -5)

    def _phase(self, g, coverage, step):
        self.close = None
        self.verify = False
        if self.released is None:
            return "release"
        if self.after is None:
            if any(self.closed) or not np.all(self.gaps-self.initial >= 5):
                return "separate"
            self.after = dict(step=step, arms=coverage, gap_mm=self.gaps.tolist())
        if not g:
            return "recover"
        if self.reopening is not None:
            i, gap = self.reopening
            if self.closed[i] or self.gaps[i]-gap < 5:
                return "recover"
            self.reopening = None
        if self.origin is None:
            self.origin = g["offset_mm"]
        if self.exits >= 2:
            return "exit"
        if self.pending is not None:
            i = self.pending
            self.verify = bool(self.closed[i] and self.peak[i]-self.gaps[i] >= 5
                               and len(_sites(g, i)) >= 2
                               and all(not held or len(_sites(g, j)) >= 2
                                       for j, held in enumerate(self.grasped)))
            return "verify_first" if i == self.first else "verify_second"
        if self.lift and self.band.reset:
            return "reassess"
        if self.stalls >= 2 or (self.band and self.band.switch and all(self.grasped)) or any(
                                   held and len(_sites(g, i)) < 2
                                   for i, held in enumerate(self.grasped)):
            return "reassess"
        if all(self.grasped):
            return "thread"
        i = self.first if not self.grasped[self.first] else 1-self.first
        if any(self.closed[j] != self.grasped[j] for j in (0, 1)):
            return "recover"
        radius = 200
        if self.band and self.band.arm:
            _, _, length, wrist = self.band.arm
            radius = max(radius, (length-wrist)*1000+120)
        if self.lift:
            # The center jaw can be farther from the target wrist than the
            # sleeve search radius. Its own midpoint gate remains local.
            radius = 450
        if (max(g["jaw_mm"]) > radius or
                any(_distance(p, q) < 20 for p, q in zip(g["offset_mm"], self.origin))):
            return "travel"
        views, reach = g["blue_views"], 140
        if self.band:
            if self.lift:
                views, reach = self.band.selection(i, g), radius
            elif self.band.mode == "hem" or i == self.i:
                views, reach = self.band.edges[i], radius
            elif self.band.avoid is not None and _distance(g["offset_mm"][i], self.band.avoid) < 12:
                views = []
            self.band.packet["close_views"] = list(views)
        if (g["jaw_mm"][i] <= reach and g["near_blue_mm"][i] is not None
                and g["near_blue_mm"][i] <= 45 and len(views) >= 2
                and len(g["grip_views"][i]) >= 2 and g["gap_mm"] >= 55
                and g["base_mm"] >= 460 and (i == self.first or len(_sites(g, self.first)) >= 2)):
            self.close = i
        return "choose" if i == self.first else "choose_second"

    def observe(self, obs, step, state):
        """One fresh decision boundary, without importing any prior visual report."""
        if self.step is not None and step <= self.step:
            raise ValueError("Repeated or reversed free-sleeve boundary")
        self.step = step
        g = sleeve_views.measure(obs, self.reference, self.side)
        self.views = operator_progress.visible(obs, self.reference)
        self.closed = obs["gripper_close_command"].reshape(2).astype(bool).tolist()
        self.gaps = np.round(obs["fingertip_origin_distance"].reshape(2).astype(float)*1000, 1)
        if not np.isfinite(self.gaps).all():
            raise ValueError("Invalid public jaw gap")
        coverage = _coverage(obs, self.arms)
        if self.before is None:
            if not all(self.closed):
                raise ValueError("Expected a closed bilateral start")
            self.before = dict(step=step, arms=coverage, gap_mm=self.gaps.tolist())
        for i in (0, 1):
            if not self.closed[i]:
                self.peak[i] = max(self.peak[i], self.gaps[i])
                if self.grasped[i]:
                    self.grasped[i] = False
                    self.exits = 0
                    self.threaded = False
        feedback = self._feedback(g, _tips(obs, self.arms, self.i), coverage)
        if self.band:
            self.band.observe(obs, g, coverage, feedback, self.grasped, self.stalls)
        self.geometry = g
        self.phase = self._phase(g, coverage, step)
        allowed = ["review", "recover"]
        if self.phase in ("release", "separate"):
            allowed = ["regrasp"]
        elif self.close is not None:
            allowed.append("regrasp")
        elif self.phase == "thread":
            allowed.append("sleeve")
        self.allowed = allowed
        packet = dict(side=self.side, phase=self.phase, allowed=allowed, lead_jaw=f"R{self.first}",
                      helper_jaw=f"R{1-self.first}", closed=self.closed.copy(), grasped=self.grasped.copy(),
                      close_jaw=None if self.close is None else f"R{self.close}",
                      verify_jaw=None if self.pending is None else f"R{self.pending}",
                      purchase_visible=self.verify, gap_mm=self.gaps.tolist(), stalls=self.stalls,
                      exit_confirmed=self.exits >= 2, exit_reports=self.exits,
                      before_release=self.before, after_release=self.after, arms=coverage,
                      progress=feedback, geometry=g)
        if self.band:
            packet["band"] = self.band.packet
        if self.lift:
            packet["center"] = self.band.center
        return dict(state, free_sleeve=packet, dressing=dict(allowed=allowed, release_options=[],
                    visible=self.views, confirmed={}, pending={}, transfer=None, last=None),
                    tests={}, elbow_allowed=False, elbow_started=None, sustained=False)

    def command(self, choice, obs, step):
        direct.validate_live(choice)
        if step != self.step or self.command_step == step or choice["stage"] not in self.allowed:
            raise ValueError("Free sleeve phase or decision boundary mismatch")
        report = choice.get("dressing")
        if not report or report["release"] != "none":
            raise ValueError("A neckline transfer is unavailable here")
        rows = np.asarray([s["action"] for s in choice["segments"]], np.float32)
        close = set(np.where(rows[:, :, 8] > .5)[1])
        opening = set(np.where(rows[:, :, 8] < -.5)[1])
        moving = np.any(rows[:, :, :8])
        stage = choice["stage"]
        cited = set(report[self.side+"_views"]).intersection(self.views["cloth"])
        if self.phase in ("release", "separate"):
            if moving or close or not np.all(rows[0, :, 8] < -.5):
                raise ValueError("Open both stationary jaws simultaneously")
            if self.released is None:
                self.released, self.initial = step, self.gaps.copy()
        elif opening.intersection(close):
            raise ValueError("Observe before changing grip intent again")
        elif opening.intersection(i for i in (0, 1) if self.closed[i]):
            if (stage != "recover" or moving or len(opening) != 1 or close
                    or self.phase not in ("verify_first", "verify_second", "reassess", "recover")):
                raise ValueError("Only one failed purchase may be reopened at rest")
            i = next(iter(opening))
            if self.pending is not None and self.pending != i:
                raise ValueError("Protect the verified purchase")
            if self.band:
                if self.lift and i == self.first and self.grasped[self.i]:
                    raise ValueError("Preserve central support while the wrist is held")
                reset = self.lift and i == self.first and self.band.reset
                if self.band.switch and not reset and (i == self.first or not self.band.anchor):
                    raise ValueError("Reacquire the anchor before opening the helper")
                self.band.reopen(i, self.geometry)
            self.pending = None
            self.grasped[i] = False
            self.reopening = i, self.gaps[i]
            self.peak[i] = 0.
            self.stalls = self.exits = 0
            self.threaded = False
            self.tip_hidden, self.tip_count = False, 0
        elif any(not self.closed[i] for i in close):
            views = self.band.packet["close_views"] if self.band else (self.geometry or {}).get("blue_views", [])
            if (moving or stage != "regrasp" or self.close is None
                    or close != {self.close} or len(cited.intersection(views)) < 2):
                raise ValueError("Fresh two-view selection and ordered stationary close required")
            self.pending = self.close
        elif self.pending is not None:
            i = self.pending
            if (self.verify and stage == "review" and not moving
                    and choice["check"].split()[:1] == [f"HOLD-R{i}"]
                    and len(cited.intersection(_sites(self.geometry, i))) >= 2):
                self.grasped[i] = True
                self.pending = None
        exit_ = report[self.side+"_exit"]
        if self.phase in ("thread", "exit") and self.threaded and all(self.grasped):
            if exit_ == "through" and len(cited.intersection(self.views[self.side+"_hand"])) >= 2:
                self.exits = min(2, self.exits+1)
            elif exit_ in ("inside", "tip") or self.exits < 2:
                self.exits = 0
        elif self.exits < 2:
            self.exits = 0
        if stage == "sleeve" and moving:
            self.threaded = True
        self.command_step = step
        self.last_stage = stage
