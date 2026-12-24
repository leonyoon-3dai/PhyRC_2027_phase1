"""Public-observation comparisons only. No controller, replay or support authority.

The private refs/build.py extracts the selected frames from the historical traces
and checks the rounded measurements against a separate jaw reconstruction.
V9.26/28/29 are selected development examples, not reliability estimates.
"""
from hashlib import sha256
from pathlib import Path
import os

_DEFAULT = Path('/home/shadeform/PhyRC-RSI-50-plan/ultra-ab-20261222/wrist-v16/refs')
_SHEETS = {
    'entry': ('V9.29 low, rise, left test | legacy pre-Ultra A006 low, no wrap',
              'd80cecd5f7e4012626550d1e1654dca4c54c81e099ac3c74a92e25ae524bd03c'),
    'transfer': ('V9.28 left test, R1 low crossing, spread, lift, bilateral observation',
                 'b212b1b521048a1b0e024ff23c61798ffd78677ea4b1c635faf9f7488a100818'),
    'contrast': ('V9.26 low, spread, bilateral cues | S02 stall, retreat',
                 'd818c649a5664be6ae51a592d39b8444b325169f91aa1eb2df627bf7fbe0bd4f'),
}

_SCOPE = ('Archive only. CP3 18207 friction 0.5, same hem, left first. Observations in mm, '
          'never targets, thresholds, commands or live evidence. Recheck grips and same loop '
          'through opposite motion and settling in fresh views. No sleeve exit established.')
_ENTRY = ('Low sweep to paired rise, observed R0/R1 height changes. V9.26 +147/+174, '
          'V9.28 +210/+146, V9.29 +139/+148. At similar R0 height 142 below left tip, '
          'legacy pre-Ultra A006 stayed low without wrapping. S02 lifted both and retained left. '
          'Check clearance and curl. Avoid lifting a blocked fold.')
# Left test to lateral crossing, not commands. refs/axial.py independently
# checks wrist-relative probe candidates, distinct from fingertip samples.
_FOLLOW = ('V9.26/28/29 respectively. Left test to R1 reaching fingertip lateral line, '
           'travel W [wearer right,away,up] R0 [87,82,24] [136,82,-18] [91,90,54], '
           'R1 [144,195,-142] [163,242,-176] [228,245,-116]. '
           'R1 crossed tip depth 31/60/34 inboard, 160/161/161 down, roll -65/-64/-65 deg. '
           'R0 followed without fixing the left jaw.')
_SPREAD = ('R1 spread to 76/89/87 outboard as R0 roll eased to 8/17/4 deg. R1 rose then drew '
           'toward wearer. Right upper yellow [+along toward wrist,+normal up] from TIP, '
           'lift to bilateral observation [-22,34] to [101,47], [-17,45] to [86,44], '
           '[-2,57] to [122,40]. Patches may switch. V9.28/29 visually corroborated, V9.26 weaker.')
_SEAT = ('Left forearm probe upper/lower mm past WRIST toward elbow. Around R1 crossing '
         'V9.29 +56/+143 to +95/+104 vs Ultra A006 +22/+126 to +24/+88. '
         'At lateral crossing V9.28 +80/+93, V9.26 +106/+107. S02 later stall median +55/+70. '
         'Lower withdrawal alone can narrow skew. Check upper follow and opposite passage separately.')
_RETREAT = ('S02 also crossed low. At spread both jaws retreated left, R1 from 52 outboard '
            'to 9 inboard. No bilateral confirmation. Recheck layers and protect the loop before retreat.')


def brief() -> str:
    """Compact paired comparison for offline selection or post-run analysis."""
    return ' '.join((_SCOPE, _ENTRY, _FOLLOW, _SEAT, _SPREAD, _RETREAT))


def _phase(packet):
    stage = packet.get('stage')
    src = packet.get('restore_from')
    if stage=='check' and isinstance(src,dict):
        stage = src.get('stage') or stage
    if stage not in ('check','align','enter','wrists','arms'):
        return None
    h = packet.get('history')
    last = h[-1] if isinstance(h,list) and h and isinstance(h[-1],dict) else {}
    controller = packet.get('first_wrist_controller') or {}
    memory = packet.get('memory') or {}
    recent = packet.get('relevant_experience') or {}
    # Only choose a comparison. A lack of confirmation must not hide what
    # happened immediately before a successful transfer in the archive.
    transferring = (stage in ('check','wrists','arms') or last.get('wrap_started')
                    or controller.get('phase') in ('trajectory_seat','recovery_view','trajectory_cross')
                    or last.get('left_state') in ('held','enveloped')
                    or memory.get('held_at_last_decision') in ('left','both','arms')
                    or recent.get('status') in ('left','both','arms')
                    or bool(packet.get('last_confirmed_views')))
    if not transferring:
        return 'entry'
    if last.get('goal_delta') in ('regressed','stalled') or last.get('effect') in ('ineffective','slipped'):
        return 'contrast'
    return 'transfer'


def live(packet:dict):
    """Return a new, observation-scoped comparison even before support is confirmed."""
    phase = _phase(packet)
    if phase is None:
        return None
    if phase=='entry':
        return dict(scope=_SCOPE, low_to_curl=_ENTRY,
                    next='During right lowering, let R0 follow across and relieve roll while protecting the left pocket.')
    return dict(scope=_SCOPE, left_to_right=_FOLLOW, seating=_SEAT, spread_and_draw=_SPREAD,
                counterexample=_RETREAT)


def references(packet=None, directory=None):
    """At most one labeled private sheet. None selects the planning overview.

    Keep these separate from live images and independent verification.
    Absence or corruption of private evidence never blocks control.
    """
    key = 'transfer' if packet is None else _phase(packet)
    if key is None:
        return []
    title, expected = _SHEETS[key]
    base = Path(directory or os.environ.get('PHYRC_WRIST_CASE_DIR') or _DEFAULT)
    p = base/(key+'.png')
    try:
        if (p.is_symlink() or not p.is_file() or p.stat().st_size>1024*1024
                or sha256(p.read_bytes()).hexdigest()!=expected):
            return []
    except OSError:
        return []
    return [('ARCHIVE ONLY. Exclude from live checks. Columns left to right. '+title,p)]
