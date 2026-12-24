"""A approach guard. All measurements are current public RGB-D, in wearer mm.

A usable reference is a visible pre-contact opening, never a support claim.
The caller owns any matching RGB image. Tick indices are local to this run.
"""
import math

import numpy as np

from participant.score_first import guide, tip_sections


def _read(obs, jaw, limbs):
    if limbs is None:
        return {}
    right, left = limbs[:, 0]
    if np.linalg.norm(jaw.mean(0) - (right + left) / 2) > .48:
        return {}
    front = np.cross(left - right, guide.UP)
    length = np.linalg.norm(front)
    if not length or not np.isfinite(length):
        return {}
    return tip_sections.observe(obs, jaw, limbs, front / length) or {}


def _flanks(section):
    # Medians only, distinct from the signed inner-edge clearance at the tip.
    # Compare each band to its own jaw so a coordinated low scoop is free
    # to translate both lips down and forward with the same separation.
    jaw_y = section['jaw_minus_tip_W'][1]
    return {dx: (.5 * (y2 - y1) + math.sqrt(.75) * (z1 - z2), y1 - jaw_y)
            for dx, y1, z1, y2, z2, agreed in section['nearby20'] if agreed}


class _Opening:
    def __init__(self):
        self.last = None
        self.peak = 0.
        self.flanks = {}
        self.risk = None
        self.summary = {}
        self.near = False
        self.free_reference = None

    def update(self, tick, sec, reach=None):
        direct = sec.get('at_tip20')
        gap = float(direct['signed_gap_30deg']) if direct else None
        flanks = _flanks(sec) if sec else {}
        window = sec.get('nearest_40_80')
        centered = bool(window and not window['edge_minus_tip_x_W']
                        and window['two_robot_fraction'] and window['inclined_gap'] > 0)
        # An off-centre window cannot replace a lost fingertip section. Look
        # for a shrinking adjacent split *and* the leading edge peeling away
        # from its jaw by more than one slice. Ignore isolated missing pixels.
        peeling = [dx for dx, (width, offset) in flanks.items()
                   if abs(dx) == 20 and dx in self.flanks
                   and width < .65 * self.flanks[dx][0]
                   and offset > self.flanks[dx][1] + 20]
        useful = False
        if direct and direct['two_robot_fraction'] and gap > 0:
            z1, z2 = (p[2] for p in direct['lips_minus_tip_W'])
            useful = min(z1, z2) < 0 < max(z1, z2) and (
                centered or any(abs(dx) == 20 and v[0] > 0 for dx, v in flanks.items()))

        # A changed projection near a hand cannot be judged against the
        # largest free-space gap. Re-anchor only with corroborated direct and
        # adjacent lips, including the upper edge within a hand length.
        local = bool(useful and centered and reach and window['two_robot_fraction']==1
                     and any(z>0 and math.hypot(y,z)<=reach
                             for _,y,z in direct['lips_minus_tip_W']))
        if local and not self.near:
            self.free_reference = dict(at=self.last,peak_mm=self.peak)
            self.near = True
            self.peak = 0.
            self.flanks.clear()
            peeling = []

        risk = None
        if self.last is not None:
            if self.near and not local:
                risk = 'near-hand lips obscured, overlapping or no longer centered'
            elif not direct and not centered and not any(
                    abs(dx) == 20 and v[0] > 0 for dx, v in flanks.items()):
                risk = 'opening no longer observable across the tip and adjacent slices'
            elif peeling and (not direct or gap < .65 * self.peak):
                risk = 'leading lip receding relative to jaw as adjacent opening narrows'
            elif direct and gap < .5 * self.peak and (
                    not centered or window['inclined_gap'] < .65 * self.peak):
                risk = 'projected tip clearance collapsed without a comparable inclined opening'

        # Latch the incident until geometry is rebuilt. Continued occlusion,
        # single-view flicker and changes of stage must allow deliberate recovery.
        alert = risk if risk and self.risk is None else None
        if alert:
            self.risk = alert
        if useful and not risk and (local or gap >= .65 * self.peak):
            self.last = int(tick)
            self.peak = max(self.peak, gap)
            self.risk = None
            for dx, pair in flanks.items():
                if pair[0] > self.flanks.get(dx, (0.,))[0]:
                    self.flanks[dx] = pair
        self.summary = dict(last_useful=self.last, tip_gap30_mm=gap,
                            peak_mm=self.peak or None, dual_slice_x_mm=sorted(flanks),
                            incident=self.risk)
        if self.near:
            self.summary.update(reference='near hand, recheck actual passage',
                                free_space=self.free_reference)
        if peeling:
            self.summary['peeling'] = [
                dict(x_mm=dx, projected_split_mm=[round(self.flanks[dx][0], 1),
                                                 round(flanks[dx][0], 1)],
                     retreat_vs_jaw_mm=round(flanks[dx][1] - self.flanks[dx][1], 1))
                for dx in peeling]
        return alert


class Watch:
    def __init__(self):
        self.hands = {side: _Opening() for side in ('left', 'right')}
        self.focus = None
        self.sections = None

    def observe(self, i, obs, jaw, limbs, stage, held):
        self.sections = None
        if stage not in ('check', 'carry', 'align', 'enter', 'wrists') or held in ('both', 'arms'):
            return None
        self.sections = _read(obs, jaw, limbs)
        cues = []
        for side, hand in self.hands.items():
            if side == held:
                continue
            reach = None
            if limbs is not None:
                tip,wrist = limbs[int(side=='left')][:2]
                reach = float(np.linalg.norm(wrist-tip)*1000)
            issue = hand.update(i, self.sections.get(side) or {}, reach)
            if issue:
                if not cues:
                    self.focus = side
                cues.append(side + ': ' + issue)
        if cues:
            return ('Hold approach. ' + ' / '.join(cues) +
                    '. Recheck the same lips in both views before advancing. '
                    'Missing slices do not prove closure. Protect or recover the opening.')
        if not self.focus or not self.hands[self.focus].risk:
            self.focus = max(self.hands, key=lambda k: (
                -1 if self.hands[k].last is None else self.hands[k].last))
        return None

    def reference(self):
        return self.hands[self.focus].last if self.focus else None

    def packet(self):
        return dict(last_useful=self.reference(), side=self.focus if self.reference() is not None else None,
                    **{k: h.summary for k, h in self.hands.items() if h.last is not None})
