"""Check small, one-sided sleeve motions against the latest settled camera evidence."""
import numpy as np

from participant.collection.atlas import CAMERAS
from participant.collection import atlas_forearm_draw as forearm

VERSION = 'alternating-wrist-micro-v1'
SIDES = ('left_wrist', 'right_wrist')
TARGETS = ('one_wrist', 'both_wrists')
MAX_STEPS = 2
MAX_DECISIONS = 8
LIMIT = .12
RECOVERY_LIMIT = .06
GUIDE = ('For cuff work this policy takes precedence over earlier approach, reveal and regrasp suggestions. '
         'Use only the current two-view clearance of the actual sleeve mouth and its corresponding fingertips. '
         'Bring one side through by a single straight increment of 1 or 2 policy steps, then stop for two '
         'neutral steps and compare both wrists. Keep the other pad stationary and its grip unchanged. '
         'When both sides have safe clearance, alternate anatomical sides. Leave a seated, secure cuff alone. '
         'A covered wrist is not proof of entry. Do not push an ambiguous hem, yaw, roll or sweep both pads. '
         'For stationary observe, name the anatomical side you want to inspect (or none), use all eighteen '
         'commands zero, and choose one step. This can inspect the head and wrist views when uncertain. For a two-view documented '
         'occluded lip or loose supporting fold only, recover with one tiny single-axis step; preserve every '
         'secure grip. Stop on actual withdrawal or unsafe tension. Name the anatomical side separately '
         'from the robot, predict the visible change and identify both checked camera views.')
REVIEW_PROMPT = (' At this settled boundary report safe_next_sides: independently trace each true sleeve mouth '
                 'and its corresponding fingertips in at least two views. Include sides where a small straight '
                 'insertion would help without disturbing the other cuff; omit already secure sides, ambiguous '
                 'hems and covered but untraceable fingertips. Mark contact_issue as slipped_wrist only when a '
                 'previously seated or visibly entering wrist actually withdrew across panels, unsafe on unsafe '
                 'tension, loose_support for a verified slipping fabric support, or occluded_lip if a true lip '
                 'is hidden. Use stable otherwise. Describe the observations for both sides.')
CUE_FIELDS = {
    'safe_next_sides': {'type':'array', 'items':{'type':'string', 'enum':list(SIDES)}},
    'contact_issue': {'type':'string', 'enum':['stable','occluded_lip','loose_support','slipped_wrist','unsafe']},
}
ACTION_FIELDS = {
    'purpose': {'type':'string', 'enum':['insert','observe','recover']},
    'side': {'type':'string', 'enum':[*SIDES,'none']},
}


def measured_insertion(action, purpose, displacement):
    if purpose != 'insert':
        return False
    robot, = np.flatnonzero(np.any(action, axis=1))
    return any(np.linalg.norm(np.asarray(displacement[key])[robot]) >= .0002
               for key in ('base_pose_world','grasp_pose_base') if key in displacement)


def validate(action, steps, *, purpose, side, cue, previous_side=None, closed_grips=None, draw_enabled=False,extended_draw=False):
    """Reject invalid commands before dispatch. Side refers to the wearer, not the robot."""
    a = np.asarray(action, dtype=float)
    limit=forearm.EXTENDED_STEPS if draw_enabled and extended_draw and purpose==forearm.PURPOSE else MAX_STEPS
    if (type(steps) is not int or not 1 <= steps <= limit or a.shape != (2, 9)
            or not np.isfinite(a).all() or np.max(np.abs(a)) > 1):
        raise ValueError(f'This motion needs between one and {limit} bounded policy transitions')
    if cue.get('contact_issue') in ('slipped_wrist', 'unsafe'):
        raise ValueError('The settled review reports an actual withdrawal or unsafe tension')
    if purpose == 'observe':
        if side not in (*SIDES,'none') or np.any(a):
            raise ValueError('Use purpose=observe, side=left_wrist, right_wrist or none, steps=1, and all 18 commands zero')
        return
    views = set(cue.get('views') or ())
    if side not in SIDES or len(views & set(CAMERAS)) < 2 or not (cue.get('evidence') or '').strip():
        raise ValueError('Motion requires a localized anatomical side and two current views')
    moving, channels = np.nonzero(a)
    if len(moving) != 1:
        if purpose==forearm.PURPOSE and np.any(a[:,8]):
            raise ValueError('The jaws are already closed. Set BOTH numeric gripper channels to 0, keep the other robot fully zero, and send only the one reviewed signed translation.')
        raise ValueError('Change just one axis on one working robot; keep the opposite support stationary')
    if draw_enabled and purpose==forearm.PURPOSE:
        return forearm.validate(a,steps,side,cue,previous_side,closed_grips,extended_draw)
    robot, channel = moving[0], channels[0]
    if purpose == 'recover':
        issue = cue.get('contact_issue')
        if issue not in ('loose_support','occluded_lip') or steps != 1:
            raise ValueError('Only one small recovery is permitted for a documented loose fold or occluded lip')
        if channel == 8:
            if (issue != 'loose_support' or closed_grips is None or len(closed_grips) != 2
                    or bool(closed_grips[robot]) or a[robot,channel] <= .5):
                raise ValueError('Only an already open working gripper at a documented loose support may close')
        elif abs(a[robot,channel]) > RECOVERY_LIMIT + 1e-7:
            raise ValueError('A single recovery axis is limited to 0.06')
        return
    clear = set(cue.get('safe_next_sides') or ())
    if purpose != 'insert' or side not in clear or not clear <= set(SIDES):
        raise ValueError('A straight insertion requires current two-view clearance at the true cuff')
    if previous_side == side and clear == set(SIDES):
        raise ValueError('Alternate anatomical sides when both have clearance')
    if channel not in (0,1,3,4) or abs(a[robot,channel]) > LIMIT + 1e-7:
        raise ValueError('Use only a straight base, lift or extension increment up to 0.12')
