"""Bounded R1 camera positioning while R0 holds the garment."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from participant.collection import atlas_skills, named_actions
from participant.collection.atlas import CAMERAS
from participant.collection.boundary import validate_action
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice
from participant.ops.atlas_overview_orbit import project_base_motion


TRANSLATE = 'r1_side_view_translate'
YAW = 'r1_side_view_yaw'
PHASES = (TRANSLATE, YAW)
TRANSLATE_SPEED = .08
YAW_LIMIT = .06
REQUIRED_VIEWS = frozenset(('overview', 'robot_0_wrist', 'robot_1_head', 'robot_1_wrist'))


def _enum(*choices):
    return dict(type='string', enum=list(choices))


def _object(**fields):
    return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)


def _pixel():
    return dict(type='integer', minimum=0, maximum=255)


def _last_motion(report, phase):
    return report.get('r1_side_view_motion', {}).get(phase, {})


def _translation_action(geometry, obs):
    basis = [project_base_motion(geometry, obs, 1, direction) for direction in ((1, 0), (0, 1))]
    velocity = np.array([p['clockwise_projection'] + .16*p['radial_projection'] for p in basis])
    action = np.zeros((2, 9), dtype=np.float32)
    action[1, :2] = TRANSLATE_SPEED*velocity/np.linalg.norm(velocity)
    return action


def plan(folder, actor, obs, phase, steps, report, previous):
    if phase == TRANSLATE:
        choices = ('center', 'stop') if _last_motion(report, TRANSLATE).get('verified_direction') else ('move', 'stop')
    elif phase == YAW:
        choices = ('turn', 'park', 'stop')
    else:
        raise ValueError('Unknown R1 side-view phase')
    fields = dict(purpose=_enum(*choices), views=dict(type='array', items=_enum(*CAMERAS)),
                  support=_enum('anchor_only', 'lost', 'unclear'), route=_enum('clear', 'blocked', 'unclear'),
                  evidence=dict(type='string'))
    if phase == YAW:
        fields['head_target'] = _object(kind=_enum('left_shoulder', 'hem_path', 'none'),
                                        u=_pixel(), v=_pixel(), usable=dict(type='boolean'))
        fields['action'] = {}
    schema = _object(**fields)
    if phase == YAW:
        schema = named_actions.response_schema(schema)
        for robot in named_actions.ROBOTS:
            channels = schema['properties']['action']['properties'][robot]['properties']
            for name, channel in channels.items():
                limit = YAW_LIMIT if robot == 'robot_1' and name == 'base_CCW_yaw' else 0.
                channel.update(minimum=-limit, maximum=limit)
    prompt = ('R0 stays completely still and holds the same yellow fabric fold. R1 stays open. '
              'Use R0 wrist for the cloth between pads, R1 wrist for its open gripper and local clearance, '
              'and overview plus R1 head for the wearer, chair, chassis and swept arm clearance. '
              'Choose stop without motion if support or the next swept path is unclear. '
              'Give concise Korean camera evidence and accurate view names. ') + named_actions.NAMED_DESCRIPTION
    if phase == TRANSLATE:
        candidate = _translation_action(report['r1_side_view_geometry'], obs)
        commands = dict(zip(named_actions.CHANNELS[:2], candidate[1, :2].round(4).tolist(), strict=True))
        prompt += (' The public floor geometry proposes exactly one short clockwise, tangential, slightly outward '
                   'shift toward the outside of the wearer’s anatomical left side. Approve move only if this '
                   'actual direction and the swept path are clear in the current images. Do not generate '
                   'a different command. Candidate R1 normalized velocities: ' + json.dumps(commands) + '. '
                   'After that shift, choose center without motion if a shoulder or hem path is visible for yaw.')
    else:
        prompt += (' Mark a specific visible left shoulder or nearby hem path in the 256x256 R1 head view. '
                   'Use kind=none with usable=false if neither can be located. A mark clipped on the right '
                   'requires negative base_CCW_yaw, and a mark clipped on the left requires positive base_CCW_yaw. '
                   'Use only a tiny signed R1 yaw in place, and check clearance for the open gripper and all links. '
                   'Choose park with every command zero only when the same shoulder or hem path is usefully framed '
                   'away from image edges and the parked R1 leaves the future R0 work path clear. '
                   'If yaw cannot help a vertically clipped or blocked view, stop and explain.')
        before = _last_motion(report, YAW)
        if before.get('frame'):
            prompt += (' The last attachment is before the previous yaw. Continue only when the same feature '
                       'is visibly closer to a useful framing and the swept path remains clear.')
    duration_s = steps * .05
    prompt += (f' Each of the {steps} active transitions lasts 0.05 simulation seconds, followed by settling. '
               'The commands are normalized velocity fractions, not metres, degrees, or positions.')
    metadata = folder / 'rollout' / 'run_metadata.json'
    if metadata.is_file():
        scales = practice.read(metadata)['public_interface']['action_scales']
        if phase == TRANSLATE:
            travel_mm = 1000 * TRANSLATE_SPEED * scales['BASE_LINEAR_RATE'] * duration_s
            prompt += f' This translation bound is {travel_mm:.2f} mm nominal travel for the full pulse.'
        else:
            yaw_deg = np.degrees(YAW_LIMIT * scales['BASE_ANGULAR_RATE'] * duration_s)
            prompt += f' This yaw bound is {yaw_deg:.3f} degrees nominal for the full pulse.'
    if previous:
        prompt += '\nPrevious observation: ' + previous
    if note := report.get('operator_plan_feedback'):
        prompt += '\nLatest operator direction: ' + note['observation']
    with TemporaryDirectory(dir=folder) as temporary:
        _, images = gates.prepare_observation(obs, Path(temporary) / 'current')
        if phase == YAW and before.get('frame'):
            images.append(folder / before['frame'])
        result = actor.invoke(prompt, images, schema)
    decision = dict(result['decision'], worker=1, steps=steps)
    if phase == TRANSLATE:
        if decision['purpose'] != 'move':
            candidate.fill(0)
        decision['action'] = {robot: dict(zip(named_actions.CHANNELS, row.tolist(), strict=True))
                              for robot, row in zip(named_actions.ROBOTS, candidate, strict=True)}
    return dict(result, decision=decision)


def checked_plan(report, decision, obs, phase, grips, steps):
    action = validate_action(named_actions.pack(decision['action']), decision['steps'])
    kind = decision['purpose']
    if (phase not in PHASES or type(decision['worker']) is not int or decision['worker'] != 1
            or decision['steps'] != steps or not 1 <= steps <= 2
            or np.any(action[0]) or np.any(action[1, 3:])):
        raise ValueError('R1 side view requires its exact pulse, parked R0 and unchanged arms and jaws')
    if kind == 'stop' and not np.any(action):
        return action, None
    views = set(decision['views'])
    if (grips != [True, False] or decision['support'] != 'anchor_only' or decision['route'] != 'clear'
            or not REQUIRED_VIEWS <= views <= set(CAMERAS) or not decision['evidence'].strip()):
        raise ValueError('R1 side view requires the original R0 fold, open R1 and grounded camera clearance')
    translated = _last_motion(report, TRANSLATE).get('verified_direction') is True
    if phase == TRANSLATE:
        if kind == 'center' and translated and not np.any(action):
            return action, None
        geometry = report['r1_side_view_geometry']
        if (kind != 'move' or translated
                or not np.allclose(action, _translation_action(geometry, obs), rtol=1e-6, atol=1e-8)):
            raise ValueError('R1 side view permits one short translation before the camera turn')
        motion = project_base_motion(geometry, obs, 1, action[1, :2])
        if motion['clockwise_projection'] < .70 or motion['radial_projection'] < -1e-6:
            raise ValueError('R1 translation must be clockwise, tangential and non-inward')
        return action, motion

    target = decision['head_target']
    u, v = target['u'], target['v']
    if (not translated or target['kind'] not in ('left_shoulder', 'hem_path')
            or not all(type(x) is int and 0 <= x < 256 for x in (u, v)) or np.any(action[1, :2])):
        raise ValueError('R1 yaw requires a measured translation and a camera-grounded shoulder or hem target')
    if kind == 'park' and not np.any(action) and target['usable'] is True and 72 <= u <= 184 and 16 <= v <= 239:
        return action, dict(head_target=dict(target))
    yaw = float(action[1, 2])
    last_turn = _last_motion(report, YAW)
    last_target = (last_turn.get('planned_r1_side_view') or {}).get('head_target') or {}
    if last_target.get('kind') == target['kind'] and abs(u-128) > abs(last_target['u']-128)+2:
        raise ValueError('The previous yaw moved the same target away from the center of the head view')
    if kind == 'turn' and 0 < abs(yaw) <= YAW_LIMIT + 1e-7 and yaw * (128-u) > 0:
        return action, dict(yaw_sign=int(np.sign(yaw)), head_target=dict(target))
    raise ValueError('R1 must turn toward the visible target or park with a usable view')


def measure_motion(report, before, after, phase, planned=None, *, expected_grips=(True,False)):
    """Measure the physical pulse at settling without issuing any commands."""
    first, last = (np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7) for obs in (before, after))
    center = np.asarray(report['r1_side_view_geometry']['center_world_xy'], dtype=float)
    start, end = first[1, :2]-center, last[1, :2]-center
    radial_mm = 1000*(np.linalg.norm(end)-np.linalg.norm(start))
    arc = np.arctan2(start[1]*end[0]-start[0]*end[1], float(start @ end))
    clockwise_mm = 1000*arc*np.linalg.norm(start)
    drift_mm = 1000*np.linalg.norm(last[1, :2]-first[1, :2])
    r0_translation_mm = 1000*np.linalg.norm(last[0, :2]-first[0, :2])
    r0_pad_mm = 1000*np.linalg.norm(np.asarray(after['grasp_pose_base']).reshape(2, 7)[0, :3]
                                   - np.asarray(before['grasp_pose_base']).reshape(2, 7)[0, :3])
    headings = []
    for base in (first[1], last[1]):
        q = base[3:]
        w, x, y, z = q/np.linalg.norm(q)
        headings.append(np.arctan2(2*(w*z+x*y), 1-2*(y*y+z*z)))
    angle = headings[1]-headings[0]
    yaw_deg = float(np.degrees(np.arctan2(np.sin(angle), np.cos(angle))))
    finite = np.isfinite([radial_mm, clockwise_mm, drift_mm, yaw_deg, r0_translation_mm, r0_pad_mm]).all()
    anchored = atlas_skills.closed_grips(before) == atlas_skills.closed_grips(after) == list(expected_grips)
    invariant = finite and anchored and max(r0_translation_mm, r0_pad_mm) < 5.
    yaw_total = _last_motion(report, YAW).get('r1_total_yaw_deg', 0.)
    if phase == TRANSLATE:
        verified = invariant and clockwise_mm > .15 and radial_mm >= -.25 and abs(yaw_deg) < .25
    elif phase == YAW:
        yaw_total += abs(yaw_deg)
        signed_yaw = yaw_deg*(planned or {}).get('yaw_sign', 0)
        verified = invariant and signed_yaw > .05 and radial_mm >= -1. and drift_mm < 3.
    else:
        raise ValueError('Unknown R1 side-view motion')
    return dict(verified_direction=bool(verified), clockwise_travel_mm=round(float(clockwise_mm), 3),
                radial_change_mm=round(float(radial_mm), 3), r1_base_translation_mm=round(float(drift_mm), 3),
                r1_yaw_deg=round(yaw_deg, 4), r1_total_yaw_deg=round(float(yaw_total), 4),
                r0_base_drift_mm=round(float(r0_translation_mm), 3),
                r0_pad_drift_mm=round(float(r0_pad_mm), 3))
