"""Codex CLI collection orchestrator; the actor receives only public observations.

Run from the repository root with ``python -m participant.collection.codex_client``.
This trusted process owns simulator/evaluation files. The separate actor container
never mounts this repository, trace directory, or the simulator output directory.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import threading
import time

import numpy as np
from PIL import Image

from participant.collection.boundary import CONTRACT, PUBLIC, validate_action
from participant.collection.codex_actor import DEFAULT_MODEL, LEGACY_MODEL, SUPPORTED_MODEL_EFFORTS


STAGES = ['preparation', 'approach', 'grasp', 'lift', 'transport', 'first_sleeve',
          'shoulder', 'second_sleeve', 'neck', 'orientation', 'recovery', 'final_check']
ASSESSMENTS = ['uncertain', 'progressing', 'blocked', 'recovering', 'visually_complete']
REPLAY_IMAGE_SCHEMA = 'phyrc-same-episode-replay-images-v1'
REPLAY_IMAGE_TASK = '''The first model input includes CURRENT camera images at indices 0..4, followed by explicitly labeled HISTORICAL camera groups recorded earlier in this same new episode. Trace held garment edges across these views. Compare hem, neck-opening and sleeve-opening hypotheses from visible shape and continuity; do not assume any of these labels. Historical images do not establish the current grasp, clearance or contact. Use the latest CURRENT views and current robot state/depth for action and contact decisions.'''
SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['tool', 'action', 'steps', 'stage', 'visual_assessment', 'reason'],
    'properties': {
        'tool': {'type': 'string', 'enum': ['act', 'stop', 'finish_episode']},
        'action': {'type': 'array', 'minItems': 2, 'maxItems': 2,
                   'items': {'type': 'array', 'minItems': 9, 'maxItems': 9,
                             'items': {'type': 'number', 'minimum': -1, 'maximum': 1}}},
        'steps': {'type': 'integer', 'minimum': 1, 'maximum': 20},
        'stage': {'type': 'string', 'enum': STAGES},
        'visual_assessment': {'type': 'string', 'enum': ASSESSMENTS},
        'reason': {'type': 'string'},
    },
}
STABLE_WRIST_TRAVEL_DEFAULT = (
    'When the wrist being advanced is visibly seated in the garment, the grasps supporting '
    'the cloth are stable, and the intended route is clear, advance promptly using 12–20 '
    'policy transitions per action toward the elbow or shoulder. Use shorter actions to '
    'test a new grasp, resolve uncertain placement, tension or clearance, or align around '
    'the head and neck. Reobserve after each action and return to 12–20 as soon as support '
    'and the route are clear.'
)

OBSERVATION_AND_ACTION_TASK = '''Use only the supplied designated RGB/depth observations and public robot state. You have no access to hidden garment/object state or evaluation results. Infer object positions visually; distinguish visual hypotheses from facts. Stage and visual_assessment describe your intended phase and visual judgement, never official score or success.

Return exactly one decision matching the schema. Each action has two rows in robot order 0,1; each row is [base_forward, base_left, base_CCW_yaw, lift, arm_extension, wrist_yaw, wrist_pitch, wrist_roll, gripper]. The first 8 are normalized VELOCITIES in [-1,1], not positions or deltas. Use the supplied static action scales to interpret them. Base axes are robot-local: +X forward,+Y left,+Z up. Gripper >0.5 closes, <-0.5 opens; zero holds previous intent. A stop applies neutral motion for one control step and preserves grip intent. One step is 0.05 simulation seconds; at most 20 steps per decision. Use shorter steps near contact, observe the result, and correct. Both robots act simultaneously. The world is paused while you reason, so repeated action is not applied during model latency.

Use all designated camera views and public robot localization to identify which gripper is where. Do not treat fingertip_origin_distance as the inner contact gap. Do not assume a close command attached cloth; confirm motion in subsequent images. Coordinate support while approaching and threading sleeves; recover visibly failed grasps before transporting. Keep useful grips until the task is visually complete. Never request scene edits, hidden state, arbitrary simulator code, or evaluator feedback. You may plan using permitted observations and remember earlier observations and your decisions within this episode. Finish when visually complete or when continuing the current episode is unproductive; state the visual reason. Zero action and steps=1 are required for stop and finish_episode. Give a brief operational reason, not a claim of measured success.'''
TASK = ('Operate two Stretch 4 robots to pick up a T-shirt cooperatively and dress the seated mannequin. '
        'Work toward a continuous complete dressing demonstration: thread both arms into the sleeves, seat the shirt over shoulders and upper arms, pass the head through the neck opening, and orient the front correctly. '
        + OBSERVATION_AND_ACTION_TASK)
WIRING_TASK = '''This is a short collection wiring test, not a dressing demonstration. On decision 0 request a small lift velocity of +0.03 for both robots and gripper -1, for 2 steps. On decision 1 request stop. On decision 2 finish_episode. All other velocity values must be zero. Use the same action contract and schema. Do not attempt grasp or dressing; label stage preparation and visual_assessment uncertain.'''
PICKUP_TASK = '''For THIS episode, limit the objective to a stable garment pickup. Do not proceed to dressing the mannequin. Approach and grasp using public observations, test whether the cloth follows the gripper, and when visually supported raise and hold it. The published pickup criterion requires the grasped region to rise at least 5 cm from its grasp location with the same gripper and remain raised for 3 simulation seconds. This is task guidance, not feedback that a grasp or score exists. Model waiting does not advance simulation time. Use the public simulation clock and observed cloth motion. Finish after a visually stable hold or when the episode is unproductive. Official evaluation remains outside your inputs.'''
COORDINATED_TASK = '''This episode prioritizes a TWO-ROBOT cooperative dressing demonstration. The operator specifically requires both robots to approach the garment before lifting it; a one-robot pickup while the other robot stays behind is not the intended demonstration.

Coordinate these prerequisites using only CURRENT designated views and public robot state:
1. Bring BOTH robots to useful, noninterfering positions near the garment. Identify safe routes and reachable edges from the images. Move both robots in the same action when their routes are visibly clear; do not leave one idle while the other completes the pickup. One may wait briefly when collision avoidance or alignment requires it. Adjusting an empty gripper's height is allowed.
2. Keep the garment supported on the table while aligning both open grippers at separated accessible edge regions. Both robots must be near the garment and ready before starting to lift the cloth. Do not move an unsupported one-hand-held garment away while the partner is still approaching.
3. Close and settle both grasps, then use a SHORT coordinated lift test. In subsequent current views, check separately whether cloth follows EACH gripper. A close command or raised gripper alone is not grasp evidence. If either side is uncertain or slips, lower/support the cloth and recover the missing grasp before transport. Do not substitute a long one-robot hold for this cooperative test.
4. Once both sides are visibly supported, lift together, preserve a useful opening without excessive stretch, and coordinate transport and dressing. Infer all targets and geometry from current observations, never from a memorized scene layout. Continue toward full dressing, not just pickup.

For collection efficiency, use simultaneous two-robot commands and reasonably long bounded segments for clearly unobstructed positioning. Group predictable segments only when no new contact observation is needed; near cloth/contact, use one short segment and inspect the result. Your brief reason should state the current role/readiness of robot 0 and robot 1, then the action purpose. These are visual hypotheses and intentions, not official success labels.'''


SLEEVE_TASK = '''Prioritize establishing one visible sleeve passage. Identify the same target hand across views and distinguish a hypothesized sleeve cuff from a hem, neck opening, fold, or color boundary; explicitly retain uncertainty when the topology is unclear. Near the hand, use one short action segment and compare the resulting hand-rim relationship with the previous observation. If two consecutive corrections do not reveal a clearer opening or new visible progress, stop advancing toward the arm. Preserve garment support and choose a small motion that improves the view or unfolds/reorients the opening, then reassess. Do not keep pushing into an occluded rim. Closed grippers alone do not prove support. Do not release both grips together. These are visual operational checks, not measured scoring conditions.'''

HEM_ROUTE_TASK = '''Prioritize one sleeve passage by distinguishing entry through the shirt's body hem from exit through a sleeve. A hand may first enter the body opening before its sleeve cuff becomes visible. Do not require a visible cuff before every approach, and do not assume the currently held edge is the hem: infer garment topology from the supplied public views.

Identify the same target hand and a plausible body-hem opening in CURRENT designated views. When their relationship and clearance are sufficiently visible, make one short controlled entry motion. Compare the resulting hand-rim relationship across views with the previous observation. Seek evidence that the hand crossed the opening's rim; a hand disappearing behind an exterior cloth panel does not establish entry.

Once entry is supported visually, coordinate garment movement and reorientation toward that hand's corresponding sleeve, using observed garment topology. Seek eventual wrist and fingertips outside a distinct lateral cuff. Hem entry alone is intermediate visual progress, not sleeve passage or measured success.

In each phase (hem entry and sleeve emergence), after two corrections without new visible progress, stop advancing. Preserve support and back off or reshape the opening before reassessing; do not continue through unexplained occlusion or assume passage from cloth overlap. Check support from cloth motion rather than closed grippers alone. Do not release both grips together. Finish when the current episode is unproductive. These are visual operational checks, not evaluator feedback.'''


OPENING_FIRST_TASK = '''Before transport or hand entry, perform a bounded opening-readiness check using CURRENT views. Preserve existing useful grips for the initial support check; do not reopen both grippers to restart setup. If CURRENT views confirm useful existing grips, do NOT repeat the generic initial open-align-close setup; preserve those grips unless the bounded one-sided reset below is needed. Treat body hem, neck, sleeve and folded-edge interpretations as hypotheses. A cuff grasp is not required, and no currently held edge has a supplied identity.

Use one short support check and inspect separately whether cloth follows EACH gripper. If both supports are useful but the opening remains difficult to read, try at most TWO short reshaping segments, observing after each. Keep the garment near table support when feasible. Progress requires a more traceable continuous edge and opening across views; closed grippers, a color boundary or a larger dark fold alone do not establish this.

If a grip visibly fails or the opening remains unreadable after those bounded checks, first establish CURRENT table support and a useful partner anchor. You may then make ONE deliberate one-sided regrasp at an accessible edge chosen from the images, with at most TWO short corrections. Keep the partner supporting throughout; never release both grips together or repeat regrasp cycles. Recheck each support and opening with a short cooperative lift.

Transport only when both held regions visibly follow their grippers and a plausible body opening remains trackable. Then follow the hem-entry and sleeve-emergence phases above toward full dressing. If support or opening remains unclear after the bounded attempt, stop advancing and finish with the visual reason; restore table support when feasible before releasing an uncertain grip. These are visual checks, not measured success or hidden garment labels.'''

SUPPORT_DIAGNOSTIC_TASK = '''For this attempt, replace the initial simultaneous lift test above with a sequential support diagnostic near visible table support. Both robots still approach and prepare before lifting; a temporarily stationary partner is intentional during this diagnostic. Do not assume any existing grip survived earlier actions.

First inspect CURRENT finger positions, velocities, grip intent and controller targets. If closing or other joint motion is still progressing, preserve useful grips and request a short neutral action, then inspect the new public state and images. Neutral motion preserves existing targets and grip intent; neither model waiting nor a fixed settling interval proves completion. A close command, small fingertip-origin distance or low instantaneous velocity does not prove cloth support.

With the garment near table support, make one short lift of ONLY one robot while the partner holds its motion targets and grip intent. Choose the robot and a small lift from CURRENT clearance, public action scales and measured state. Inspect the new views: distinguish actual gripper displacement, motion of the local held cloth region, and motion transmitted through cloth from the partner. Check the nominally stationary partner's actual measured motion too. Return the tested side toward its observed starting height with a short action when clearance permits, then inspect again. Repeat this lift-and-return diagnostic for the OTHER robot, observing after every action. Do not use a simultaneous lift as evidence that each side independently supports cloth. Keep the operational reason concise: identify the tested side, what local cloth motion was observed, and what remains uncertain.

If a region does not follow its gripper or the two supports cannot be distinguished, keep the garment on or close to the visible table and establish a useful partner anchor before ONE deliberate one-sided regrasp. Choose its accessible edge from CURRENT images, with at most two short corrections; never release both grips together. Recheck the changed support. If the bounded diagnostic remains inconclusive, finish with that visual reason rather than transporting uncertain grips.

Only after the separate checks support BOTH grasps, reshape a plausible body opening while retaining table support where feasible. Distinguish a continuous interior rim and free space from a dark fold or color boundary. Track the opening through small lift increments; if lifting hides it behind the robot arm or folds, restore a useful view before transporting. During the later hem-entry approach, keep the target hand aligned with visible free space inside the opening, with clearance from both grippers, rather than aligning it with a held corner or wrist housing. Then follow the hem-entry and sleeve-emergence phases above. All support and passage judgements remain visual hypotheses, not contact sensor readings or evaluator feedback.'''

REGRASP_HEM_TASK = '''While the shirt remains supported near the table, investigate whether the current grips control distinct boundaries of a usable body opening or merely pull along the same folded edge. Do not infer layers from color alone. Useful existing support and a trackable opening do not require a regrasp: preserve them if CURRENT observations support continuing.

If the opening remains a narrow slit despite observed robot motion and short local corrections, establish visibly stable table support for the garment body OR a useful partner anchor before releasing one gripper. When relying on table support because the partner grip remains uncertain, state that uncertainty and keep the garment table-supported throughout the one-sided repair. Preserve the available support and change only one grasp to a separately visible, accessible rim region. Reconfirm BOTH supports before transport. Aim to separate opposing visible lips of the opening rather than only increasing the distance between the same corners. Choose the edge and every release, approach and close motion from CURRENT designated views and public robot state. A prior close command is not a verified anchor. Do not release both grips together or assume a regrasp succeeded.

Make at most ONE deliberate one-sided regrasp in this attempt, with at most TWO short placement corrections, observing after every action. Reconfirm each support from local cloth motion and check the aperture in current views before transport. If support or the opposing boundaries remain unreadable, restore table support when feasible and finish with the unresolved visual reason instead of cycling through blind regrasp attempts. If the new arrangement is useful, continue the hem-entry and sleeve-emergence route above, keeping grippers outside the hand's visible passage. Changing a grasp is an experiment, not proof that the selected edge is a particular garment layer.'''

SUPPORT_GUIDE_TASK = '''Use a support-and-guide grasp arrangement when CURRENT views show the existing arrangement cannot expose or guide a plausible sleeve path. Useful existing grips with a visible, controllable opening may be preserved; do not regrasp merely to follow this strategy's name.

With the garment supported by the visible table and a useful partner anchor, inspect the body opening and a candidate sleeve path. Consider moving one grasp from its current hem corner to an accessible visible edge nearer the intended sleeve while the partner supports the garment body. Choose which robot changes role from CURRENT views and public robot state. This is a change of grasp arrangement, not a blind push toward a presumed cuff. Preserve the intended topology: the hand should enter the body opening and emerge through the corresponding sleeve; do not treat pushing a hand into a cuff from outside as equivalent.

Make at most ONE deliberate one-sided regrasp in this attempt, with at most TWO short placement corrections, observing after every action. Establish table support and the partner anchor before release, never release both grips together, and reassess the visible connection and local cloth support after closing. If the intended connection or the new support remains unreadable, restore table support when feasible and finish with that unresolved visual reason rather than repeat uncertain regrasp cycles.

When the arrangement is useful, assign one robot to maintain body support and the other to guide the opening toward the same observed hand. Equal movements are not required. Keep both grippers outside the hand's free passage; do not align the hand with a held corner merely because it is easy to see. If a wrist housing repeatedly hides the hand, retreat to restore a useful hand-and-rim view, then change the approach direction or opening orientation before another entry attempt. Use only permitted robot actions for every viewpoint change and inspect the resulting CURRENT observations.'''

METHOD_SATURATION_TASK = '''Distinguish a command that has not yet produced its intended measured robot motion from a manipulation method that is not working. Compare current positions with public controller targets and recent measured motion; allow short neutral settling observations when needed. Neutral actions preserve existing targets, and model waiting does not advance simulation time. Neither a low instantaneous velocity nor a fixed wait alone proves completion.

For each local correction, briefly state the visible error being tested, then compare the next observation with that prediction. After two or three executed correction-and-observation cycles leave the same ambiguity or obstruction, do not continue changing only speed, duration, or a small offset. Preserve support and change the grasp arrangement within the one-sided regrasp bound, opening orientation, approach direction, or observable view. Two or three cycles are a saturation diagnostic, not a required number of pushes or an automatic success or termination rule: continue useful refinement when new relevant relationships are revealed, and back off earlier if occlusion or unexpected deformation worsens. Count renewed motion as progress only when it reveals a new relevant relationship; repeated disappearance of the hand is not entry evidence. Use only designated views and public robot state, never evaluation results or presumed hidden contact.'''

# Keep the shared action contract while replacing the legacy objective ordering
# only for this opt-in strategy. Existing strategy text remains unchanged.
NECKLINE_BASE_TASK = TASK.replace(
    'Work toward a continuous complete dressing demonstration: thread both arms into the sleeves, seat the shirt over shoulders and upper arms, pass the head through the neck opening, and orient the front correctly.',
    'For this episode, attempt head passage through the neck opening before sleeve threading, then continue toward complete dressing with both arms in their respective sleeves, shoulders and upper arms covered, and the front oriented correctly.'
).replace(
    'Coordinate support while approaching and threading sleeves;',
    'Coordinate support while preparing the opening and passing the head, then while threading sleeves;'
)

NECKLINE_TASK = '''For this attempt, use a neckline-first grasp arrangement and head-first dressing route. A completed sleeve passage is not a prerequisite. Identify a candidate neck opening and its connection to the garment body in CURRENT designated views. A V-shaped color marking, dark fold, historical edge location, or current held corner does not establish a hole or its identity. Infer the neckline, body opening, head, raised arms and chest visually; no target positions or garment labels are supplied.

Prepare near visible table support. Preserve existing useful grips if they already control a plausible neckline; do not regrasp just to satisfy the strategy name. Small support-preserving shape or view changes may reveal an unclear rim before it is fully readable. If the present arrangement remains unsuitable, move only ONE gripper at a time to a separately visible, accessible region near the candidate neckline, choosing the robot and edge from CURRENT views and public state. Keep the garment body visibly table-supported throughout each new grasp placement, retain any useful partner anchor, and explicitly retain uncertainty if that partner grip is unconfirmed. Never release both grips together. After closing, distinguish actual robot motion from local cloth following before treating the new grip as support. If the other robot needs a new neckline grasp, change it only after the first new support is confirmed. Allow at most ONE deliberate grasp change per robot, with at most TWO short placement corrections per change, observing after every action. If support or a controllable rim remains unreadable after this bounded preparation, restore table support when feasible and finish with the unresolved visual reason.

Before carrying the garment toward the mannequin, confirm BOTH supports from observed local cloth motion and a trackable candidate neck opening connected to the body. Do not carry uncertain grips merely because the grippers are closed. Use current views to choose a reachable approach with visible clearance around the raised arms and head; keep the grippers outside the head's intended passage. A larger lift is useful only if it reveals or maintains the relevant shape and clearance. If the head, opening or path becomes hidden, back off or change the supported view or approach instead of continuing through the occlusion.

Guide the garment so the head enters the shirt body through the body opening and emerges outward through the neck opening, with the chest inside the garment body. Observe the head-rim and chest-panel relationships after each short approach or lowering action. Touching the collar to the neck, placing a colored edge near the face, hiding the head behind an exterior panel, or pushing the head from outside into the neck opening does not establish that passage. Do not declare completion from front orientation alone. Small, evidence-producing corrections are allowed; repeated head disappearance or the same folded rim is not progress.

After actual visible head-first progress, continue toward full dressing: retain support, guide each arm through its corresponding sleeve, seat the shoulders and upper arms, and check front orientation. Do not require all these later conditions before acknowledging an intermediate head-passage hypothesis. All progress and completion statements remain visual judgements with uncertainty, never official score, contact labels or evaluator feedback.'''


OVERHEAD_BASE_TASK = TASK.replace(
    'Work toward a continuous complete dressing demonstration: thread both arms into the sleeves, seat the shirt over shoulders and upper arms, pass the head through the neck opening, and orient the front correctly.',
    'Work toward complete dressing by controlling the body opening around the raised arms and head, then lowering and seating the garment over the torso. Seek both arms in their respective sleeves, the head out through the neck opening, shoulders and upper arms covered, and the front oriented correctly. Neither head passage nor a sleeve passage must be completed first.'
).replace(
    'Coordinate support while approaching and threading sleeves;',
    'Coordinate support while positioning the body opening around the head and arms and lowering the garment;'
)

OVERHEAD_TASK = '''For this attempt, investigate a body-opening overhead-and-lowering route. Preserve useful CURRENT body-opening supports, position the controlled garment opening around and above the raised arms and head when visibly reachable, then guide the body panels downward around the chest. Do not require a completed first sleeve or head passage before attempting the other. A larger lift alone repeats preparation; the intended new manipulation is a changed opening-to-head-and-arms relationship followed by controlled lowering and seating.

Inspect the CURRENT designated views and public robot state before changing a grasp. The held edge is not supplied as a hem: infer a plausible body opening and its connection to the panels, neck opening and sleeves from visible shape and continuity. Color boundaries, dark folds and historical locations do not establish opening identity. If current grips already provide useful support, preserve them instead of repeating the initial open-align-close setup. Confirm separately that local cloth follows EACH gripper, distinguishing measured robot motion from cloth following. Small support-preserving shape or view changes may expose an unclear rim. If the arrangement remains unsuitable, establish visible table support for the garment body before ONE deliberate one-sided grasp change, with at most TWO short placement corrections. Keep the body table-supported throughout the repair, preserve any useful partner anchor, and retain uncertainty if that grip is unconfirmed. Never release both grips together. Recheck both supports and the trackable body opening before carrying toward the mannequin. If the bounded preparation remains inconclusive, restore table support when feasible and finish with the unresolved visual reason.

Choose the approach and reachable overhead arrangement from CURRENT head, raised-arm, garment and gripper relationships across the designated views. Keep both grippers outside the intended body-entry passage and retain support without excessive stretch. Check public measured joint positions, controller targets and recent motion before further lift or arm extension. Do not accumulate same-direction commands when targets or measured motion have saturated; a high target does not prove head clearance. Use an observable alternative posture, supported opening orientation or approach when available. Do not assume unlimited lift or arm travel, a fixed world height, or clearance behind a hidden panel. If a reachable path cannot be established, preserve support and recover or finish rather than force the overhead route.

When the opening, body relation and clearance remain trackable, use one short coordinated segment to change their relative placement and inspect the result. Seek the head and arms entering through the body opening toward their respective neck and sleeve exits. Then use observed rim, panel, chest and limb relationships to guide controlled lowering and seating; completed head or sleeve passage is not a prerequisite for an otherwise visible, clear lowering motion. Occlusion in one camera is neither passage evidence nor an automatic reason to end the attempt. Check the other CURRENT designated views and recent public observations together with measured robot motion to re-establish the same boundary and intended path; history alone does not establish current clearance. A short supported rise or lowering is allowed only while the current relationship, clearance and direction remain trackable. If the designated views collectively leave the path unclear or cannot distinguish body-opening entry from pushing an exterior panel, stop advancing and restore a supported view or change the approach. Repeated disappearance behind exterior cloth is not passage evidence, and a colored edge near the face is not a neck opening. Do not push blindly to reproduce an assumed route.

Continue useful corrections toward both hands outside different sleeves, head outside the neck opening with chest inside the garment, shoulders and upper arms seated, and correct front orientation. State which visible relationship actually changed, not just that the robots lifted or moved. Keep uncertain passage hypotheses explicit; no official success, score, hidden contact or garment labels are provided.'''

ENTRY_PROBE_TASK = '''For this attempt, compare a bounded information-seeking body-entry probe under partial observation. Preserve useful CURRENT bilateral garment supports rather than repeating the initial open-align-close setup. Track the same candidate body-opening rim and the same target hand across current and recent designated views. The dressing direction remains hand into the body opening and outward through its corresponding sleeve; pushing a hand into a cuff from outside is not equivalent. This is not a neckline-regrasp task, and no overhead or horizontal route is mandatory.

For this comparison, preserve the current grasp set: the one-sided regrasp bound is zero. If useful support is lost, restore a supported posture/view when feasible and finish with that limitation rather than initiate a new grasp arrangement.

An opening need not show background or every boundary pixel. Partial occlusion alone is neither entry evidence nor an automatic stop/finish condition. Keep at least two explanations explicit: the hand may be crossing the rim, or an exterior panel may be folding over or covering it. Neither explanation establishes clearance, contact or passage.

When current/recent views still identify the same hand-rim relation, local cloth following supports useful bilateral holds, and public measured state/recent motion support a bounded reachable direction, one small exploratory act is permitted even while part of the boundary is occluded. Briefly state the uncertainty and the visible relationship this action should distinguish. Select ONE probe direction from those observations; use 2-4 control steps and small velocity chosen from public action scales and measured response. Short duration alone does not justify a large displacement. Preserve the supports. Before adding lift/extension, compare targets with measured response; do not use repeated target accumulation to compensate for saturation or unaccounted residual motion. History alone cannot establish current support or clearance.

Inspect the next observation after this single segment, including any separately configured neutral settling; request no second probe first. Separate executed robot motion and residual target-following from local cloth motion, rim relationships and possible hand passage. A disappearing hand or blue-filled region alone proves neither entry nor a closed opening. If the probe exposes a new relevant relationship, use it to choose the next small correction or, when supported visually, guide the hand toward its corresponding sleeve. A probe is an information test, not a passage or success declaration.

Do not repeat blind probes or chain concealed advances/lowering. If support weakens, deformation/occlusion worsens, motion saturates, or the observation adds no distinguishing information, recover a supported view/posture or change the observable opening orientation/approach before considering another probe. A new probe needs a changed observable relationship and a new test, not merely another speed/duration offset. If current/recent evidence cannot support even this bounded test or useful recovery, preserve support and finish with the unresolved visual reason. All actions use the existing public observation/action contract; no evaluator feedback, hidden geometry or assumed occluded free space is supplied.'''

TASK_PROGRESS_TASK = '''For this attempt, prioritize meaningful progress toward dressing under partial observation, rather than making every opening boundary fully readable before acting. Preserve useful CURRENT bilateral garment supports. The one-sided regrasp bound is zero for this comparison, but this does not prohibit support-preserving positioning, opening reorientation, approach, lowering or recovery.

Choose ONE current task-directed objective from the observed garment, hand, forearm and torso relationships. Depending on the current arrangement, this may be bringing the candidate body opening meaningfully toward the same tracked hand, or moving and lowering the supported garment along the observed arm direction toward the torso. Do not require both routes or a fixed passage order. Maintain the dressing direction: hand into the body opening and outward through its corresponding sleeve, not into a cuff from outside.

Briefly state the intended task relationship and the bounded movement chosen to advance it. Select direction, velocity and duration from current public joint positions, controller targets, remaining permitted travel, action scales and recent measured response. Use one act of up to 20 steps (0.05 simulation seconds each) when appropriate to the objective; do not reduce every task movement to a 2-4-step information probe. There is no prescribed centimetre distance. Account for residual target-following motion, and do not accumulate commands against saturated or unresponsive motion.

Complete lip identification, visible background through the opening, and an immediate gain in visual clarity are not prerequisites for this bounded task movement. One chosen segment may traverse a partially occluded relationship under an explicit hypothesis, such as body-opening entry versus exterior-panel folding. Contact or an unsuccessful trial within the unchanged simulator and action limits is a possible outcome. Do not describe uncertain space as clear, an occluded hand as inside, or the intended motion as successful passage. Use current and recent public evidence to choose the objective; history alone cannot establish current support or geometry.

After this single segment, inspect the next observation, including any configured neutral settling. Separate actual robot displacement and residual motion from cloth following and progress toward the chosen task objective. Progress may include a reduced approach gap, a changed rim-to-arm relationship, or garment movement along the forearm even when opening identity remains uncertain. Robot movement alone does not prove cloth movement or entry, and improved image clarity is not the only possible form of progress.

If the new observation supports meaningful progress and useful support remains, choose the next task-directed step toward sleeve passage and full dressing. Do not finish merely because the first finite movement did not resolve all ambiguity or because regrasp is prohibited. Conversely, one obscured trial does not authorize a chain of concealed repetitions. Reassess the current objective and remaining movement before each subsequent act.

If support is visibly lost, deformation worsens, actual motion saturates, or executed movements repeatedly leave the same task relationship without meaningful progress, recover a supported posture/view or change the opening orientation or approach. The shared saturation rule concerns repeated ineffective corrections; it does not require every productive positioning action to produce a newly identified opening or immediate passage evidence. Do not substitute repeated tiny speed/duration offsets for a purposeful movement, or repeat a larger stroke without reassessing its result.

Finish when visually complete or when no useful task-directed movement or recovery remains supported by current observations. Keep uncertainty explicit. Use only the existing public observation/action contract, with no evaluator feedback, hidden geometry, external trajectories or changes to physics and joint limits.'''

SIDE_HEM_WRISTS_TASK = '''For this attempt, use a side-approach, open-body-hem, first-wrist-then-second sequence. Wrist means the mannequin's wrist, not a robot wrist. Choose sides, edges, guide/support roles and the first target hand from CURRENT designated RGB/depth views and public robot state; no robot, anatomical side, world coordinate or garment-edge identity is predetermined. The following are visual working hypotheses and operational goals, not a contact detector or measured success.

SIDE APPROACH: Bring the robots to separated lateral access regions beside the garment, rather than lining both grippers up in front of the same folded panel. Infer what is lateral from visible garment extent and reachable edges. Account for the table, partner and remaining joint travel while approaching. Keep the garment body supported near the table until both robots are ready. If continuing from existing grasps, assess those CURRENT supports first and preserve useful ones; do not automatically reopen both grippers or assume replay restored a grasp. To change an unsuitable grip, first establish visible table support and preserve the useful partner anchor. Change only one grasp at a time, using a separately visible accessible bottom-rim candidate. During this initial table-supported setup, allow at most one deliberate release-reposition-reclose cycle per robot, with at most two short placement corrections per cycle. Initial acquisition with an empty open gripper is not a regrasp cycle. Do not restart this failed setup budget by renaming the phase. Confirm local cloth following after actual gripper motion before treating a close command as support. Never release both useful grips together.

OPEN THE BODY HEM: Track two candidate boundaries of the bottom body opening across current views. A long taut edge, large gripper separation, color boundary or dark crease does not establish an open passage. With both supports useful, try a small differential change in height or wrist orientation to separate candidate lips and expose the opening's depth, then widen laterally only as the observed aperture permits. Choose direction and scale from measured state and recent motion; no fixed spread distance or wrist angle is prescribed. Seek a controllable opening with clearance for the target hand and for both grippers, not maximum cloth tension. A rear panel may remain visible through a real opening, so visible background is not required. Invalid depth is not evidence of empty space. If widening merely flattens the same panel or collapses the aperture, reduce that tension and change opening orientation or one supported grasp rather than pulling farther apart. After two executed shape adjustments without a useful change, choose a different observable mechanism or finish if supported recovery is exhausted.

FIRST WRIST: Select one hand with a useful current mouth-to-hand relationship and track its connected forearm across views. Assign one robot to maintain aperture/support while the other guides the mouth; roles may move cooperatively and need not use equal commands. Align the hand with the interior of the candidate body opening, keeping the grippers and wrist housings outside its intended passage. Make one bounded entry motion toward that same hand, then inspect the result. Use short segments near contact or uncertain clearance; productive clear positioning may use the normal full action duration. Distinguish cloth moving with the gripper, a hand crossing the rim, and a hand merely disappearing behind the outer panel. Preserve explicit uncertainty. Body-hem entry or resting cloth on a wrist is intermediate progress: continue toward that hand emerging outward through its corresponding sleeve, not entering a cuff from outside.

SECOND WRIST WHILE RETAINING THE FIRST: Once current and recent views support a useful first wrist/arm relationship, retain it while the opposite side changes height, orientation or approach to the second hand. Do not require a measured sleeve score or assume a sleeve has already been passed. Use the first side as an observed support constraint, not as a fixed world anchor: compare its cloth-to-wrist/forearm relationship after each action. Move the opposite guide first when that preserves the first relation; add coordinated support motion when needed to avoid peeling the first side off. If that relation slips, aperture collapses, or occlusion prevents assessing a repeated advance, stop advancing the second side and recover support/view before retrying. Never treat seeing a different hand as proof that the first side is complete. When useful bilateral entry is supported, continue both corresponding sleeve passages, shoulders, head-through-neck and front orientation toward the full objective.

LATER GRASP CHANGES: The initial setup bound does not prohibit grasp changes needed after new visible dressing progress. A later change needs a distinct observable task purpose and current evidence of support that retains any useful first wrist/arm relationship while the selected grip is open. Change only one grip at a time toward a visible accessible candidate, with at most two short placement corrections, then reassess local cloth following and retained wrist support before any further change. A failed placement or unchanged task relationship is not new progress authorizing another cycle. Restore support, change approach without releasing, or finish if recovery cannot preserve useful support. Never release both useful grips together.

After every action, compare the intended change with actual robot displacement, local cloth movement and the chosen hand/rim relationship. Account for persistent controller targets; neutral commands and model latency do not certify settling. Avoid repeated commands against saturated joints. In the existing brief reason identify the current phase, each robot's support/guide role, the first-hand relationship being retained, and the next observable test, without adding fields or claiming points. A phase name does not establish passage. Use only the supplied public observations and permitted actions; preserve uncertainty and finish when no useful supported movement or recovery remains.'''

DIAGONAL_ENTRY_TASK = '''For this comparison, specialize FIRST WRIST into separately observed lower, diagonal-reorient and conditional-raise trials toward the SAME selected mannequin hand. This is a manipulation hypothesis, not three unconditional moves or a guaranteed entry route. Preserve useful current grasps and choose a guide and an anchor from CURRENT designated views and public robot state. The anchor retains useful garment support while the guide changes the candidate lip; it is not a fixed world pose. Track the selected hand by its connected forearm across views. A yellow boundary may be a candidate body-hem lip, but color, a fold or a dark patch alone does not identify an opening.

LOWER AND INSPECT: If the current candidate lip is not already usefully below the selected wrist and a supported reachable lowering is plausible, lower the guide edge slightly relative to that SAME wrist in one short act. Do not simultaneously advance, retract, rotate or switch target hands. Choose the robot, direction, normalized velocity and duration from current public state, visible relations and measured response, with no prescribed coordinate or distance. Inspect the next observation, including any configured settling: distinguish actual robot movement from cloth following, assess the retained anchor and same-hand relationship, and compare the lip and gripper/housing clearance. Skip further lowering when the observed relation already supports the next test; lowering farther is not the objective.

DIAGONAL REORIENTATION AND INSPECT: From that current supported relation, test a small diagonal opening orientation using ONE bounded wrist rotation axis OR one controlled difference in held-edge height. Choose the axis or moving side from the visible lip, connected hand/forearm and measured state; no fixed angle, anatomical side or robot is prescribed. Keep the selected hand and useful anchor relationship. Do not combine this test with forward advance, arm retraction or a target-hand change. Inspect its actual effect before the next action: did the candidate lips separate or change their relation to the hand, or did an exterior panel merely fold? Compare clearance for BOTH grippers as well as the candidate hand path; do not aim the hand at a held corner just because it is visible. If a separate clearance recovery is needed, perform and inspect that recovery before resuming the entry comparison.

CONDITIONAL RAISE AND INSPECT: Only when current/recent public observations still support a plausible reachable entry direction for that SAME hand, useful anchor support and a trackable lip relationship, make one separate short raising trial. Keep grippers and housings outside the intended passage; do not combine the rise with retraction, forward advance or a change to the other hand. Inspect the resulting relative cloth/hand movement before another trial. A hand disappearing behind cloth or a housing is not established entry. Partial occlusion alone is also not an automatic reason to stop: if a changed, supported mechanism remains plausible from current evidence, test it once with a bounded action and inspect instead of demanding a perfectly visible hole. Do not describe unobserved space as clear.

During this comparison, retain the first-hand objective instead of switching to a second_sleeve stage merely because another hand appears or one correction is inconclusive. Before proceeding to the other hand, current and recent views must support useful entry or garment progression along the SAME selected wrist/forearm that can be retained during the opposite-side change; adjacency, a stage name and occlusion alone are insufficient. A measured score or a perfectly visible complete passage is not required. Continue the full dressing objective when that relationship supports it.

Use the existing brief reason to identify the current trial, guide/anchor roles, the same-hand relation and the observable change to test, without adding response fields. Preserve the existing bounded one-sided regrasp and recovery rules. If two or three executed corrections leave the same obstruction, choose a different observable supported mechanism rather than repeating tiny offsets; do not finish solely because ambiguity remains when a useful bounded alternative is supported. Recover earlier when support or deformation worsens, account for residual target-following and saturation, and finish when useful supported movement or recovery is exhausted. No source trajectory, evaluation signal, hidden contact or geometry is provided.'''

CENTRAL_SPAN_ENTRY_TASK = '''For this comparison, prioritize a broad, compliant FREE SPAN of the candidate BODY HEM between useful supports, then align one selected hand with that free interior before an entry lift. Central means an accessible region away from held corners and gripper housings, not an exact geometric midpoint. Preserve useful CURRENT grips; a U-shaped exterior panel, a dark fold, large gripper separation or visible color alone does not establish an open passage. These are public-observation hypotheses, not measured contact or topology.

SHAPE AND RETAIN: Choose a guide and an anchor from current designated views and public state. Make one finite shape test at a time: a controlled relative-height change, ONE wrist rotation axis, or support spacing, chosen from the observed boundaries, remaining travel and recent measured response. Compare whether candidate width AND depth remain useful, whether two boundary candidates change relative to each other, and whether a whole exterior panel merely sags or becomes taut. If a visible free hem segment looks overly straight or taut and support permits, relieve that tension with a controlled change to allow a broad bowed or U-like free span while retaining useful width and depth. A U silhouette alone is not an aperture test. Do not always narrow or always spread; more sag and maximum tension are not objectives. No fixed gap, angle, coordinate or robot is prescribed. Keep useful support and preserve the resulting span through transport, rechecking it after movement. The anchor retains a useful cloth relationship, not a fixed world pose; coordinated translations are allowed when they preserve shape and clearance.

ALIGN THE SAME HAND WITH THE FREE SPAN: Select one currently visible or trackable hand through its connected forearm, and reassess its relation after transport. Before raising for entry, compare that SAME hand with the free span, rather than steering it toward a held corner because the corner is easy to see. If the hand remains beside the span, choose a supported positioning or orientation change and inspect its relative effect before repeating an entry lift. Keep both jaws and housings outside the intended passage. When enabled, existing optional current pixel depth queries can resolve a visible-surface depth ambiguity; camera XYZ is already available, not a new sensor or a robot/world target transform. Use only same-camera/time samples, retain uncertain point identities, and never treat an invalid or background sample as free space or an opening plane. After each action distinguish actual robot displacement and residual target following from cloth motion and the same-hand/free-span change. Do not demand a perfectly visible hole, empty background, confirmed opposing layers or exact centering before a useful bounded test supported by current/recent observations.

ENTER AND ADVANCE ALONG THE FIRST FOREARM: When the supported relation permits it, make a bounded body-hem entry trial toward that same hand and inspect the result. After the trial, advance the garment along its connected wrist/forearm toward that hand emerging through its corresponding sleeve only when current/recent observations support a plausible retained entry or same-forearm progression direction. If the hand still remains beside the free span, realign rather than repeat an entry lift. Certified passage is not required for a useful bounded test. Upward world motion alone is not the goal, and do not enter a cuff from outside. Choose direction and duration from current observations, public state and measured response; useful positioning may use the normal full action duration. A hand disappearing behind cloth is not entry, and partial occlusion alone is not an automatic finish. Retain the first hand objective while useful progress or a changed supported test remains available.

RETAIN THE FIRST SIDE FOR THE OTHER HAND: Once current/recent views support useful first-hand entry or garment progression along the same forearm that can be retained, adjust the opposite guide while preserving that cloth-to-arm relation. Do not switch merely because another hand appears or require an evaluator score. The first side may move cooperatively; check its relation after each opposite-side action and recover if it slips or the aperture collapses. Continue the existing full-dressing objective when the observed relations support it.

Keep the existing bounded one-sided regrasp and recovery rules. If current grips cannot control a useful span, select a different supported shape/approach mechanism or a permitted table-supported grasp change; do not spend the batch on tiny offsets with the same effect. Reserve actual post-close time and observations for local following and shape checks. Preserve useful intermediate support through preparation, transport and advancement so a bounded run can close without deliberately dropping it; do not assume one batch completes every stage. In the existing brief reason identify the phase, guide/anchor roles, selected hand when relevant, and intended observable change. Preserve uncertainty, recover when support or deformation worsens, and finish when no useful supported movement or recovery remains. No hidden geometry, evaluation input, extra action fields or physics changes are introduced.'''

MIDDLE_GRIP_DRAPE_TASK = '''For this comparison, change the GRASP LOCATIONS toward accessible more central body-hem regions, seek a vertically extended candidate opening, then approach from above ONE selected mannequin hand and lower slightly to drape onto that same wrist. This specializes the side-approach setup and FIRST WRIST sequence. It is not the earlier below-hand/rotate/raise trial or an overhead-head route. Central refers to a visible reachable region farther from a held corner, not a fixed midpoint, world coordinate or assumed garment landmark. These are public-observation manipulation hypotheses, not measured opening identity, contact or passage.

GRASP LOCATION BEFORE APPROACH: From CURRENT designated views and public state, inspect the garment, table support and each gripper. Choose accessible candidate body-hem grasp locations more inward along the observed boundary while retaining room to form an opening. Do not grasp an arbitrary central body-panel pixel or pull both grips together merely to satisfy the word central. Initial acquisition with an empty gripper and deliberate relocation of an existing useful grip are different. For relocation, first establish visible table support and preserve the useful partner anchor; open and move only one grip at a time. Keep the existing initial setup limit of one release-reposition-reclose cycle per robot and at most two short placement corrections per cycle. Never reopen both useful grips together or reset a failed setup budget by renaming the phase. After closing, allow actual simulation steps for finger motion and compare local cloth following before lifting or transporting; a close command and model waiting do not prove a grasp. A replayed pose does not certify current support. If the current location already supports the intended shape, do not release merely to reproduce a nominal sequence.

FORM AND RETAIN VERTICAL SPACE: With useful supports, select one finite relative-height, wrist-axis or support-spacing adjustment from the observed candidate boundaries and measured response. Seek a candidate yellow boundary extending above and below a visible, usable approach space rather than a narrow taut strip near a jaw. Color, vertical extent, a dark patch or an exterior panel hanging in a U shape does not identify an open body hem. Compare width and depth across current views, retaining uncertainty about occluded layers. Do not require visible background or every lip pixel before a useful bounded test, and never treat invalid depth as free space. Keep both jaws and housings away from the intended hand path. After two executed shape tests without a useful change, choose a different supported mechanism or finish if recovery is exhausted; more tension or sag is not the objective. Preserve useful shape and support during transport.

ABOVE THE SAME HAND, THEN LOWER AND INSPECT: Select a mannequin hand through its connected forearm and keep its identity across current views. Position the candidate space above that SAME hand with a plausible reachable approach, then make ONE short lowering trial relative to it and inspect the next observation before another advance. Above and below are observed garment-to-hand relationships, not image-up mapped directly to world-Z or a prescribed lift sign. Choose axes, normalized velocities and duration from public poses, action scales and measured response; no fixed distance or robot is prescribed. Do not combine this first lowering trial with a grasp release, a switch of target hand or the old unconditional lower-rotate-raise sequence. The anchor retains a useful cloth relationship and may move cooperatively when needed, rather than being a fixed world pose. Distinguish actual robot motion and residual target-following from cloth following, changed hand/rim relationships and a panel merely covering the hand. Short duration alone does not justify a large displacement. Partial occlusion is not automatic failure, but repeated hidden lowering without a changed observable relationship is not justified.

RETAIN AND PROGRESS: If current/recent observations support a useful draped first-wrist or same-forearm relationship, preserve it while selecting the next bounded movement toward body-entry and the corresponding sleeve, then the other hand and the full dressing objective. A drape, overlap, hidden hand or stage name is not sleeve passage or official success. Do not enter a cuff from outside or switch to the other hand merely because it is visible. If space collapses, support weakens or the hand cannot be tracked, recover a supported view/shape before repeating the descent. Keep the existing later-grasp-change rules and saturation checks. In the existing brief reason state the phase, guide/anchor roles, the same-hand relation when relevant, intended change and unresolved evidence; add no fields. Close with useful support retained when the bounded run ends, without assuming all stages fit one batch. Use only the public observation/action contract; no hidden geometry, evaluator feedback or physics changes are introduced.'''

MIDDLE_GRIP_RETAIN_TASK = '''For this bounded continuation, preserve the CURRENT grasp set while continuing the middle-grip, vertical-space and same-hand top-down method. The regrasp bound is ZERO for the entire continuation, including initial setup, recovery and any later dressing progress. This overrides the earlier permissions for initial or later grasp relocation: do not open either gripper, release/reposition/reclose, or rename a phase to obtain another setup cycle. Keep the existing closed or closing intent with neutral or close commands; a repeated close command does not establish attachment. A replayed grasp is not certified support. Inspect current finger motion, local cloth following and public measured response before relying on either support. Permit actual settling, a short lift test, shape adjustment, transport and hand-relative descent only as current evidence supports them. If useful support or shape cannot be recovered without release, preserve what remains and finish with that limitation rather than restart acquisition. Continue to distinguish cloth motion, draping and sleeve passage. Use only the existing brief reason and public observation/action contract. This is an actor instruction, not an external contact detector or an automatic action gate.'''

WIDE_HEM_SIDE_ENTRY_TASK = '''For this bounded continuation, preserve the CURRENT grasp set and investigate a broadly opened lower-body-hem approach from slightly above and to the side of ONE selected mannequin wrist. This specializes the opening shape and FIRST WRIST route above. It does not require new central grasps, a vertically elongated opening, an initial downward drape, or a lower-rotate-raise sequence.

The regrasp bound is ZERO for this entire continuation, including preparation, recovery and later progress. This overrides the earlier initial and later grasp-change permissions. Do not open either gripper or repeat acquisition. Preserve the existing closed or closing intent with neutral or close commands; inspect actual local cloth following and measured robot response rather than assuming replay certified either grasp. A repeated close command does not establish attachment.

BROADEN AND RETAIN: Use the current candidate lower opening between the supports. Seek useful width AND depth through a bounded change in support spacing, relative height or wrist orientation. A broad exterior panel, taut edge, dark fold or large gripper separation does not establish a passage. Relieve tension or change orientation if widening merely flattens the same panel. Preserve useful shape through positioning, keeping both jaws and housings outside the intended hand path. Do not spend the continuation repeating pickup preparation or require a perfectly visible hole before a useful bounded trial. Visible background is not required, and invalid depth does not establish free space.

SLIGHTLY ABOVE, THEN SIDEWAYS: Select and track the same hand through its connected forearm. Bring the usable free span slightly above and beside that wrist, then make one bounded lateral entry trial that carries the candidate mouth toward and around the same hand. Sideways and above describe observed garment-to-hand relationships, not image directions, a fixed world axis or a prescribed robot command. If the current height is suitable, do not add a mandatory lowering step. Choose any needed height correction and lateral motion from current views, public state, action scales and measured response. The supporting robot may move cooperatively to preserve the opening rather than holding a fixed world pose.

After each act and configured settling, inspect actual robot displacement, local cloth movement and the same hand/rim relationship before another advance. A bounded trial may test an uncertain entry hypothesis; do not describe occluded space as clear or disappearance behind cloth as entry. Preserve any useful same-wrist/forearm relationship and continue toward that hand emerging through its corresponding sleeve when observations support that direction, without entering a cuff from outside or switching hands merely because another appears. A drape or overlap is not sleeve passage or measured success.

Apply the existing saturation checks within the zero-regrasp bound. If support or opening shape cannot be usefully recovered without release, retain available support and finish with that limitation. In the existing brief reason identify the guide/support roles, same-hand relationship, intended change and unresolved evidence. Use the existing public observations, permitted actions and response schema only. These are actor instructions, not contact measurements or an automatic action gate.'''

WRIST_BODY_ENTRY_TASK = '''For this continuation, prioritize aligning the existing supported opening with ONE selected mannequin wrist and advancing it toward the body along that same connected forearm. Preserve the current useful grasp set and opening shape. This specializes the preceding broadening and slightly-above/sideways guidance: do not restart acquisition, transport, extensive widening, or a mandatory raise/lower sequence when the current arrangement already supports this entry test. The zero-regrasp bound remains in force for the ENTIRE continuation, including recovery and later progress.

USE THE EXISTING SHAPE: Treat the present width as a useful starting hypothesis, not proof of an open passage. Check current local cloth following, hand clearance and the free span between the supports. Replayed poses and historical images do not certify present support. Preserve useful width and depth; reshape only to address an observed collapse, loss of support or a specific approach obstruction. Do not consume the attempt seeking maximum width or a perfectly visible hole before a useful bounded trial.

ALIGN TO THE SAME WRIST AND FOREARM: Track the selected hand through its connected wrist and forearm in current and recent designated views. Orient and position the robots and controlled opening so that the usable free span approaches that hand rather than a held corner or wrist housing. Choose any base heading, arm or wrist adjustment from the observed relationship, public poses, remaining travel and measured response; no robot, anatomical side, yaw, world axis or coordinate is prescribed. If the current relation is already suitable, proceed without repeating alignment. A slightly-above approach may be retained, but a separate descent is not required.

BOUNDED BODYWARD ENTRY, THEN INSPECT: When current evidence supports a plausible supported direction, make one finite movement guiding the candidate opening around the same hand/wrist and toward the base of its connected forearm and torso. Bodyward means this observed arm-relative direction, not image-forward or a fixed base command. The partner may move cooperatively to preserve the free span and avoid pulling the opening away. The dressing direction remains entry through the body opening and eventual emergence through the corresponding sleeve, not entry into a cuff from outside. Partial uncertainty may be tested by one bounded movement; do not assert unseen space is clear or require certified passage before trying it.

Inspect the next observation, including configured settling, before another push. Distinguish actual robot displacement, residual target following, local cloth movement and changed same-hand/forearm relationships. Cloth covering the hand, housing occlusion or a stage name does not establish entry. Continue useful bodyward progression when supported; do not switch hands merely because another appears. If executed movements leave the same obstruction, change a supported approach/orientation instead of repeating speed or duration offsets. Retain the zero-regrasp bound and finish when useful supported movement or recovery is exhausted. In the existing brief reason state the retained shape, same-hand relationship, intended bodyward change and unresolved evidence. Use only the existing public observations, actions and response schema.'''

SINGLE_ARM_PROGRESS_TASK = '''For this attempt, preserve continuity of ONE selected arm within the task-progress approach. Choose the arm with the most useful CURRENT body-opening, hand and forearm relationship from the designated views; use available same-episode history to track that relationship, not as proof of current geometry or support. Identify the selected arm by its visible connected hand/forearm and relation to the garment, without assuming a predetermined anatomical side or robot-camera identity. Keep the existing grasps: the one-sided regrasp bound remains zero.

Continue that hand's body-opening entry and guide the garment along the SAME forearm toward its corresponding sleeve and shoulder. Keep the body-entry-to-sleeve direction; do not insert the hand into a cuff from outside. A visible cuff is not required before starting a useful entry movement. Use the existing brief reason to state the selected arm relationship, the current purpose and any identity uncertainty; do not add output fields.

A hand reappearing, visible skin, cloth overlap, or a stage label such as second_sleeve does not establish completion of the selected arm. Compare current and recent boundary continuity and relative movement across views for evidence that this same hand/wrist emerges through the corresponding sleeve, rather than around an exterior panel. The entire path need not be visible simultaneously, and any passage judgement remains a public-observation hypothesis, not measured success. Do not switch to the other arm or the head merely because another hand becomes visible.

Partial occlusion or incomplete opening identity does not by itself stop useful progress. Retain the task-progress allowance for one bounded, task-directed movement using current and recent evidence, then inspect actual robot motion, cloth movement and the selected arm relationship. Support-preserving recovery, opening reorientation and a changed approach are allowed. Do not replace this with repeated tiny verification moves, require a perfect lip view, or chain concealed repetitions without reassessment.

The other arm may inform clearance, viewpoint or garment support while the selected arm remains the dressing focus; robot guide/support roles may adapt without claiming an arm swap. Continue the selected objective while meaningful progress remains. Move to another dressing objective when public evidence supports the intended sleeve-exit relation, or when the current arm objective has become unproductive or unsuitable after useful recovery; briefly state why, and preserve unresolved passage/identity rather than calling it complete. Uncertainty about completion alone is not evidence of a stall. Do not impose a fixed correction-count gate or finish merely because the selected hand is temporarily hidden. After a justified transition under these criteria, continue full dressing using the existing limits and observation contract.'''

OPPOSING_RIM_TASK = '''For this attempt, investigate whether changing ONE body-rim grasp gives better control of two distinct candidate opening boundaries. Preserve useful CURRENT bilateral supports instead of repeating the initial two-gripper open-align-close setup. Make the table-supported grasp change and its verification the initial work sequence before another long transport. Do not switch to a neckline grasp.

Using CURRENT designated views and public robot state, return the garment body to visible table support while retaining both useful grips. Choose one robot to remain the anchor and the other to change grasp. Keep the anchor closed and useful throughout, with the garment body table-supported during release, placement and closing. Never release both grips together.

Choose a separately visible, accessible rim region that could control the boundary opposing the anchored region. Use visible boundary continuity, folds and relative movement to form this hypothesis. Color alone does not identify a lip, and the candidate need not already be proven to be a different garment layer. Do not choose an unseen point or infer an opening merely from a dark region.

Perform at most ONE deliberate release-reposition-reclose cycle, with at most TWO short placement corrections within that cycle. Inspect the result of each action. A second release/reclose is another grasp-change cycle, not a placement correction. If table support, a useful anchor or an accessible candidate cannot be established, preserve available support and report that the intended grasp-change test was not performed.

Reserve time after closing to assess the new support; do not treat the close command as the end of this experiment. Compare finger positions, velocities and controller targets with the images. If closing or other target-following motion is still progressing, account for it and use a short neutral observation when needed. A fixed wait, close intent or small fingertip-origin distance does not establish attachment.

Keep the garment near table support and make a small motion mainly with the changed gripper while the anchor retains its grip and motion targets. Check the anchor's actual measured motion too. Distinguish measured robot displacement, local following of the newly selected cloth region, and motion transmitted through the garment. Useful local following at the changed side together with maintained support at the anchor can support a provisional bilateral-support judgement; do not demand a complete independent load-bearing proof or repeated lift-and-return certification.

Then use a small differential shape adjustment to inspect whether the two candidate boundaries now move differently, separate, or expose a more controllable body-opening relationship. A visible background gap is not required: a rear body panel may remain visible through an opening. Neither cloth color nor a larger fold proves that the new arrangement is correct.

If the new support and boundary relationship are useful, coordinate transport and body-entry toward a currently observed hand. Preserve the direction of dressing: the hand enters through the body opening and emerges through its corresponding sleeve, rather than being pushed into a cuff from outside. Keep both grippers outside the intended hand passage, and continue toward full dressing using current observations.

If the new grasp fails or short support/shape checks leave the same unresolved relationship, retain table support and recover a useful view or posture. Do not start another grasp-change cycle or repeat small corrections without new relevant information. Finish with the unresolved visual reason when useful verification cannot be obtained. All support, opening and passage statements remain visual hypotheses; use only the existing public observation/action contract, without evaluator feedback or hidden geometry.'''


LEADING_HAND_SWAP_TASK = '''For this attempt, compare a different leading hand, a changed guide/anchor assignment, and a different relative body-entry approach with the current arrangement. Preserve useful CURRENT bilateral garment supports instead of repeating the initial pickup setup. The one-sided regrasp bound is zero: keep the existing grasps, without a neckline grasp or a new garment grasp.

Use CURRENT designated views and recent observations from this episode to distinguish the hand currently being approached from another hand candidate. Track candidates through their connected forearms and relative positions; temporary labels such as H_A and H_B are allowed. Different camera names or image positions do not establish different hands. Do not assume anatomical left/right or a past target identity. When the distinction is supported, select the other hand as the leading target for this comparison. If the current target or the alternative cannot be distinguished, state 'hand swap unestablished' in the brief reason. This is not by itself a requirement to finish: a useful task-directed positioning or approach may still be performed, but it does not establish a hand exchange.

From the current hand-and-rim arrangement, identify the present guide/anchor assignment when observable, then try one useful reassignment: the former support side guides the selected hand's body-entry relationship while the other side maintains garment support. Do not hard-code a robot identity or force the robots to cross merely to exchange names. If a previous role or a useful reassignment cannot be established, report that limitation rather than claiming a role swap. The anchor may move cooperatively; zero motion commands preserve targets and do not prove that it remained stationary. Check both robots' actual motion and local cloth following.

With the selected target and roles, make a support-preserving relative placement that brings a candidate body opening toward that hand from a different observable side or orientation, then approach along that relationship. Change the mouth-to-hand placement and approach, rather than merely shifting a camera or repeating the same exterior-panel overlap with unequal lift or roll. There is no prescribed side, angle or world direction. Keep grippers outside the intended hand passage. Preserve the dressing route: the hand enters through the body opening and emerges through that same hand's corresponding sleeve; pushing into a cuff from outside is not the intended route.

Choose a meaningful finite positioning or entry objective from current public joint positions, controller targets, action scales, remaining permitted travel and recent measured response. Use one act of up to 20 steps (0.05 simulation seconds each) when appropriate, with shorter segments when current observations call for them. No fixed distance is prescribed. Account for residual target-following motion and avoid accumulating commands against saturated or unresponsive travel. Do not reduce every useful movement to a tiny information probe.

Complete lip identification, both hands visible in one image, visible background through the opening, and an immediate improvement in image clarity are not prerequisites for that bounded task movement. A chosen segment may test a partially occluded relationship under an explicit hypothesis, such as body-entry versus exterior-panel folding. Do not turn uncertainty into a claim of clear space, inside position or successful passage. Current observations must still support the selected direction and useful garment support; history alone does not establish the current geometry.

After each segment and any configured neutral settling, inspect the new observations. Separate measured robot displacement and residual motion from cloth following, changed hand-to-rim placement, and actual approach toward the selected hand. In the existing brief reason, distinguish the selected hand, guide/anchor roles and the relationship that actually changed. An intended exchange, asymmetric motion or a new camera view alone does not demonstrate the comparison. If hand identity or role exchange remains unestablished, keep that uncertainty explicit while assessing any actual approach progress separately. Keep a useful selected target through the approach instead of alternating hand labels to manufacture swaps.

Continue toward sleeve passage and full dressing when the current observation supports meaningful task progress and useful support remains. Improved visual clarity is not the only kind of progress. One obscured segment does not authorize a chain of concealed repetitions: reassess the actual cloth-and-hand relationship before every subsequent act. The shared saturation rule concerns repeated ineffective corrections, not every productive positioning action that leaves an opening partly hidden. If support is lost, deformation worsens, motion saturates or repeated movements leave the same task relationship, recover a supported posture/view or change the approach without releasing a grasp. Finish when visually complete or when no useful task movement or recovery remains supported. Use only the unchanged public observation/action contract, without evaluator feedback, external trajectories, hidden geometry or changes to physics and joint limits.'''


def official_review_points(collection):
    """Trusted termination only. Never include this value in actor observations."""
    paths = list((Path(collection) / 'evaluation').glob('*/score_samples.jsonl'))
    if len(paths) != 1:
        raise ValueError('expected one official score stream for review gate')
    lines = paths[0].read_text().splitlines()
    if not lines:
        raise ValueError('official score stream is empty')
    value = json.loads(lines[-1])['raw_points']
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 50:
        raise ValueError('invalid official review points')
    return value


USAGE_FIELDS = ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens',
                'output_tokens', 'reasoning_output_tokens')


class TokenUsageAccounting:
    """CLI 0.166.0 usage is cumulative within a thread, including exec resume.

    This client creates a fresh per-attempt CODEX_HOME: each newly encountered
    thread has a zero baseline. Importing a pre-existing thread would require
    supplying its pre-attempt baseline instead. Only usage counters are read;
    private session identifiers are used as in-memory keys, never in reports.
    """
    def __init__(self):
        self.totals = {}
        self._threads = {}
        self._calls = {}

    def record(self, decision_index, result, *, call_failed=False):
        if decision_index in self._calls:
            raise ValueError('usage already recorded for this decision')
        record = {'decision_index': decision_index, 'call_failed': call_failed,
                  'scope': 'thread_cumulative', 'thread_index': None,
                  'cumulative_usage': None, 'incremental_usage': None,
                  'usage_known': False, 'status': 'unavailable'}
        self._calls[decision_index] = record
        if not isinstance(result, dict):
            return record
        thread_id, raw = result.get('session_id'), result.get('usage')
        if not isinstance(thread_id, str) or not thread_id:
            record['status'] = 'missing_thread'
            return record
        thread = self._threads.setdefault(thread_id, {
            'thread_index': len(self._threads), 'baseline': 'fresh_attempt_thread_zero',
            'last_observed_cumulative_usage': None, 'last_accepted_cumulative_usage': None,
        })
        record['thread_index'] = thread['thread_index']
        if (not isinstance(raw, dict) or any(
                type(raw.get(key)) is not int or raw[key] < 0 for key in USAGE_FIELDS)):
            record['status'] = 'invalid_usage'
            return record
        cumulative = {key: raw[key] for key in USAGE_FIELDS}
        record['cumulative_usage'] = cumulative
        thread['last_observed_cumulative_usage'] = cumulative
        if (cumulative['cached_input_tokens'] > cumulative['input_tokens']
                or cumulative['reasoning_output_tokens'] > cumulative['output_tokens']):
            record['status'] = 'invalid_usage'
            return record
        previous = thread['last_accepted_cumulative_usage']
        if previous is not None and any(cumulative[k] < previous[k] for k in USAGE_FIELDS):
            # A lower counter is not a new thread or a negative token charge.
            # Preserve the snapshot, retain the last accepted baseline, and
            # leave this call unresolved even if a later snapshot recovers.
            record['status'] = 'counter_regressed'
            return record
        delta = {key: cumulative[key] - (previous[key] if previous else 0)
                 for key in USAGE_FIELDS}
        for key in USAGE_FIELDS:
            self.totals[key] = self.totals.get(key, 0) + delta[key]
        thread['last_accepted_cumulative_usage'] = cumulative
        record.update(incremental_usage=delta, usage_known=True,
                      status='duplicate_snapshot' if previous == cumulative else 'observed')
        return record

    def summary(self):
        unknown = [index for index, call in self._calls.items() if not call['usage_known']]
        # Return detached metadata: subsequent calls must not mutate an earlier
        # event or manifest snapshot. No raw thread identifier is serialized.
        return json.loads(json.dumps({
            'schema': 'phyrc-token-accounting-v2',
            'cli_usage_scope': 'thread_cumulative',
            'aggregate_scope': 'sum_of_observed_thread_usage',
            'fully_known': not unknown, 'observed_usage': self.totals,
            'calls_recorded': len(self._calls), 'unknown_call_indices': unknown,
            'unknown_usage_is_zero': False,
            'cached_input_is_subset_of_input': True,
            'reasoning_output_is_subset_of_output': True,
            'threads': list(self._threads.values()),
        }))

    def update_manifest(self, manifest):
        # Retain the existing numeric actor_usage interface for readers, while
        # explicitly recording whether these observed totals are exhaustive.
        manifest['actor_usage'] = dict(self.totals)
        manifest['actor_usage_accounting'] = self.summary()


def dump(path, value):
    path = Path(path)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def compare_public_state(reference, actual):
    """Numeric robot-state differences are diagnostics, not cloth equivalence."""
    result = {}
    for key, expected in reference.items():
        expected, observed = np.asarray(expected), np.asarray(actual[key])
        if observed.shape != expected.shape or not np.isfinite(observed).all():
            raise ValueError('replayed public state shape or finiteness mismatch')
        result[key] = {'max_absolute_difference': float(np.max(np.abs(
            observed.astype(np.float64) - expected.astype(np.float64))))}
    return {'fields': result, 'cloth_state_equivalence_checked': False,
            'scope': 'public robot numeric state only; no physics checkpoint claim'}


def source_snapshot(root, trace):
    paths = [root / 'run.sh', root / 'scripts/collect_operator.py',
             root / 'tools/segment_review.py', root / 'tools/segment_review.html',
             root / 'participant/streaming/collector_stream.py',
             root / 'config/policy_interface.json', root / 'config/assets.lock.json',
             root / 'config/execution_lock.json',
             root / 'src/PhyRC_Sim/Env_Config/Garment/ZeroSceneFriction.py',
             root / 'src/PhyRC_Sim/Env_Config/Garment/RandomSpawn.py',
             root / 'src/PhyRC_Sim/Policy/state.py',
             root / 'participant/research/depth_backprojection.py',
             root / 'src/PhyRC_Sim/Policy/training_dataset.py',
             root / 'src/PhyRC_Sim/Policy/environment.py',
             root / 'src/PhyRC_Sim/Policy/stages.py',
             root / 'src/PhyRC_Sim/Env_StandAlone/Teleop_TShirt_Stretch4_Env.py']
    paths += sorted((root / 'participant/collection').glob('*.py'))
    if (root / 'participant/collection/prompts').is_dir():
        paths += sorted((root / 'participant/collection/prompts').glob('*.txt'))
    hashes = {}
    for path in paths:
        relative = path.relative_to(root)
        target = trace / 'source_snapshot' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        hashes[str(relative)] = hashlib.sha256(target.read_bytes()).hexdigest()
    return {'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
            'working_tree_modified': bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=root, text=True).strip()),
            'files_sha256': hashes}


def validate_decision(value, *, wiring=False):
    if not isinstance(value, dict) or set(value) != set(SCHEMA['required']):
        raise ValueError('decision fields do not match schema')
    if value['tool'] not in SCHEMA['properties']['tool']['enum']:
        raise ValueError('unsupported tool')
    if value['stage'] not in STAGES or value['visual_assessment'] not in ASSESSMENTS:
        raise ValueError('unknown stage or visual assessment')
    if not isinstance(value['reason'], str) or not 1 <= len(value['reason']) <= 8000:
        raise ValueError('reason must be a nonempty bounded string')
    # Reject JSON bools even when mixed into an otherwise numeric action.
    a = value['action']
    if not isinstance(a, list) or any(not isinstance(row, list) for row in a):
        raise ValueError('action must be a JSON array of arrays')
    if any(type(x) not in (int, float) for row in a for x in row):
        raise ValueError('action entries must be numbers')
    action = validate_action(a, value['steps'])
    if value['tool'] != 'act' and (action.any() or value['steps'] != 1):
        raise ValueError('stop/finish require zeros and one step')
    if wiring and (np.any(abs(action[:, :8]) > .05) or value['steps'] > 2):
        raise ValueError('wiring test exceeds motion/step limit')
    return action


def public_interface(value):
    """Only explicitly allowed, static interpretation metadata enters actor input."""
    allowed = ('action_scales', 'joint_names', 'joint_units', 'camera_intrinsics')
    result = {k: value[k] for k in allowed if k in value}
    if 'camera_calibration' in value:
        static_fields = ('id', 'resolution_wh', 'intrinsics', 'clip_m', 'mount_role',
                         'eye_mount_m', 'target_mount_m', 'up_mount')
        result['camera_calibration'] = [{k: c[k] for k in static_fields if k in c}
                                        for c in value['camera_calibration']]
    return result


def prepare_observation(obs, directory):
    """Five exact RGB images, public state, and spatially indexed depth medians.

    Full public depth and mask are retained in the public workspace as NPZ for
    reproducibility. No arbitrary incoming metadata is serialized.
    """
    directory.mkdir(parents=True, exist_ok=False)
    if set(PUBLIC) - set(obs):
        raise ValueError('missing public observation fields')
    state = {}
    for key in PUBLIC:
        if key in ('rgb', 'depth', 'depth_valid'):
            continue
        a = np.asarray(obs[key])
        if not np.isfinite(a).all():
            raise ValueError('non-finite public state')
        state[key] = a.tolist()
    rgb = np.asarray(obs['rgb'])
    if rgb.shape != (5, 256, 256, 3) or rgb.dtype.kind not in 'iu' or rgb.min() < 0 or rgb.max() > 255:
        raise ValueError('unexpected public RGB images')
    depth = np.asarray(obs['depth'], dtype=np.float32)
    valid = np.asarray(obs['depth_valid'], dtype=bool)
    if depth.shape != (5, 256, 256, 1) or valid.shape != depth.shape:
        raise ValueError('unexpected public depth images')
    if not np.isfinite(depth).all() or np.any(depth < 0):
        raise ValueError('invalid depth values')
    images, depth_grids = [], {}
    for i, name in enumerate(CONTRACT['competition_access']['allowed_cameras']):
        image = directory / (name + '.png')
        Image.fromarray(rgb[i].astype(np.uint8)).save(image)
        images.append(image)
        grid = []
        for y in range(0, 256, 16):
            row = []
            for x in range(0, 256, 16):
                cells = depth[i, y:y+16, x:x+16, 0]
                mask = valid[i, y:y+16, x:x+16, 0] & (cells > 0)
                row.append(round(float(np.median(cells[mask])), 3) if mask.any() else None)
            grid.append(row)
        depth_grids[name] = grid
    payload = {
        'public_robot_observation': state,
        'rgb_image_order': CONTRACT['competition_access']['allowed_cameras'],
        'depth_16x16_grid_m': depth_grids,
        'depth_interpretation': 'Each entry is median valid optical-axis Z in a 16x16 pixel tile of the matching 256x256 RGB view; row top-to-bottom, column left-to-right. null means no valid positive depth. This grid is a lossy summary, not an object pose.',
    }
    dump(directory / 'observation.json', payload)
    np.savez_compressed(directory / 'public_depth.npz', depth=depth, depth_valid=valid)
    return payload, images


def replay_image_context(current_images, current_time, history):
    """Order current cameras first and allowlist temporal labels, never old state.

    History contains only observations captured during this new replay. Private
    provenance fields are deliberately not copied into the actor's context.
    """
    cameras = list(CONTRACT['competition_access']['allowed_cameras'])
    if len(current_images) != 5 or not 1 <= len(history) <= 2:
        raise ValueError('replay visual context requires five current and one or two historical camera groups')
    images = list(current_images)
    groups = [{'kind': 'current', 'image_indices': list(range(5)),
               'camera_order': cameras, 'simulation_time_s': float(current_time)}]
    for record in history:
        if len(record['images']) != 5:
            raise ValueError('historical replay observation must contain five cameras')
        offset = len(images)
        images.extend(record['images'])
        groups.append({'kind': 'historical_same_episode',
                       'image_indices': list(range(offset, offset + 5)),
                       'camera_order': cameras,
                       'replay_boundary': record['replay_boundary'],
                       'simulation_time_s': record['simulation_time_s']})
    return images, {'schema': REPLAY_IMAGE_SCHEMA, 'groups': groups}


class SimulatorRequestRejected(ValueError):
    def __init__(self, value):
        super().__init__('simulator rejected request: ' + str(value.get('error')))
        self.request_id = value.get('request_id')


class Simulator:
    """Timeout-bounded transport; stdout contains public JSON, logs stay private."""
    def __init__(self, command, root, log, *, timeout_s=600):
        env = {k: v for k, v in os.environ.items()
               if k not in ('OPENAI_API_KEY', 'HF_TOKEN', 'GH_TOKEN', 'GITHUB_TOKEN')}
        env['STRETCH4_OPERATOR_STDIN'] = '1'
        self.process = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)
        self.timeout_s = timeout_s
        self.log = log
        self.observation_step = 0
        self.request_sequence = 0
        self.pending_request = None
        self.lines = queue.Queue(maxsize=2)
        self.closing = threading.Event()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        def enqueue(value):
            while not self.closing.is_set():
                try:
                    self.lines.put(value, timeout=.1)
                    return
                except queue.Full:
                    pass
        try:
            for line in self.process.stdout:
                if len(line) > 64_000_000:
                    enqueue(ValueError('oversized simulator response'))
                    self.closing.set()
                    continue
                # Drain native output even after a failed receive. Otherwise a
                # full stdout pipe can prevent the recorder from saving/exiting.
                enqueue(line)
        finally:
            enqueue(None)

    def receive(self):
        try:
            line = self.lines.get(timeout=self.timeout_s)
        except queue.Empty:
            raise TimeoutError('simulator response timeout; inspect private log') from None
        if isinstance(line, Exception):
            raise line
        if line is None:
            raise RuntimeError('simulator closed; inspect private log')
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            self.log.write('\n[collector protocol: non-JSON stdout]\n' + line)
            self.log.flush()
            raise ValueError('non-JSON simulator output; inspect private simulator.log') from None
        if value.get('ok') is False:
            raise SimulatorRequestRejected(value)
        if 'observation_step' in value:
            self.observation_step = value['observation_step']
        return value

    def dispatch(self, tool, arguments=None):
        # A timeout or protocol failure leaves delivery/acknowledgement uncertain.
        # Never send another action with a stale observation step or consume the
        # earlier response as the acknowledgement of a shutdown command.
        if self.pending_request is not None:
            raise RuntimeError('simulator request still pending; cannot dispatch another command')
        request_id = str(self.request_sequence)
        self.request_sequence += 1
        self.pending_request = request_id
        self.process.stdin.write(json.dumps({'tool': tool, 'arguments': arguments or {},
                                            'request_id': request_id,
                                            'observation_step': self.observation_step}, allow_nan=False) + '\n')
        self.process.stdin.flush()
        try:
            response = self.receive()
        except SimulatorRequestRejected as exc:
            if exc.request_id == request_id:
                self.pending_request = None
            raise
        if response.get('request_id') != request_id:
            raise ValueError('simulator response does not match request')
        self.pending_request = None
        return response.get('result', {})

    def close(self):
        self.closing.set()
        self.process.stdin.close()
        try:
            code = self.process.wait(timeout=180)
            self.reader.join(timeout=5)
            if not self.reader.is_alive():
                self.process.stdout.close()
            return code
        except subprocess.TimeoutExpired:
            # Do not destroy an unflushed GPU recorder. Record the failure and
            # leave its PID for the trusted operator to inspect and stop.
            raise TimeoutError(f'simulator shutdown timeout; PID {self.process.pid}') from None


def main():
    requested_interrupt = None
    def interrupted(signum, _frame):
        # Complete and record an in-flight request before shutdown. Raising in
        # receive() used to strand an act ACK and misread it as the stop ACK.
        nonlocal requested_interrupt
        if requested_interrupt is None:
            requested_interrupt = signal.Signals(signum).name
    def check_interrupt():
        if requested_interrupt is not None:
            raise KeyboardInterrupt(requested_interrupt)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--parent-attempt')
    parser.add_argument('--retry-reason')
    parser.add_argument('--source-group')
    parser.add_argument('--mode', choices=['wiring', 'dressing', 'pickup'], default='wiring')
    parser.add_argument('--strategy', choices=['general', 'coordinated', 'coordinated-sleeve',
                        'coordinated-hem-route', 'coordinated-opening-first',
                        'coordinated-support-diagnostic', 'coordinated-regrasp-hem',
                        'coordinated-support-guide', 'coordinated-neckline-first',
                        'coordinated-overhead-drape', 'coordinated-entry-probe',
                        'coordinated-task-progress', 'coordinated-opposing-rim',
                        'coordinated-leading-hand-swap',
                        'coordinated-single-arm-progress',
                        'coordinated-side-hem-wrists', 'coordinated-diagonal-entry',
                        'coordinated-central-span-entry', 'coordinated-middle-grip-drape',
                        'coordinated-middle-grip-drape-retain',
                        'coordinated-wide-hem-side-entry',
                        'coordinated-wrist-body-entry'], default='general',
                        help='Optional dressing guidance; middle-grip-drape compares inward hem grasps and a short descent from above the same hand')
    parser.add_argument('--actor-backend', choices=['exec', 'app-server'], default='exec')
    parser.add_argument('--plan-size', type=int, default=1,
                        help='Maximum segments per model call; >1 is an open-loop list')
    parser.add_argument('--plan-step-budget', type=int, default=20)
    parser.add_argument('--pickup-hold-seconds', type=float, default=5.0,
                        help='Conservative visible pickup hold target; official scoring is unchanged')
    parser.add_argument('--review-points', type=int, default=5,
                        help='Trusted score termination threshold (5..50); never sent to the actor')
    parser.add_argument('--replay-prefix-run',
                        help='Replay verified recorded actions before a fresh actor; not physics restoration')
    parser.add_argument('--replay-prefix-steps', type=int,
                        help='Exclusive source transition boundary; defaults to the completed source length')
    parser.add_argument('--replay-observe-steps', type=int, nargs='+',
                        help='One or two ascending replay boundaries to capture as first-call visual history')
    parser.add_argument('--replay-checkpoint-step', type=int, action='append', default=[],
                        help='Approximate checkpoint boundary in a GPT-only replay; repeat to save several')
    parser.add_argument('--checkpoint-step', action='append', default=[],
                        help='Approximate checkpoint at a GPT-only transition or finish; repeat as needed')
    parser.add_argument('--checkpoint-every-review', action='store_true',
                        help='Save at each live GPT-only review boundary with movement and at finish')
    parser.add_argument('--seed', type=int, help='Trusted practice seed for a fresh official reset')
    parser.add_argument('--nearest-table', action='store_true',
                        help='Use the fresh checkpoint-2 collection start (automatic with local segment review)')
    parser.add_argument('--model',
                        help='Defaults to GPT-6.2 Astra for segment review; preserves the original model for legacy runs')
    parser.add_argument('--effort', default='ultra')
    parser.add_argument('--named-actions', action='store_true',
                        help='Use exact named actor channels, then pack into official arrays; exec/plan-size1 only')
    parser.add_argument('--pixel-depth-query', action='store_true',
                        help='Allow one frozen-public pixel-depth query then one action-only follow-up; exec/plan-size1 only')
    parser.add_argument('--decisions', type=int, default=3)
    parser.add_argument('--max-steps', type=int, default=2400)
    parser.add_argument('--model-timeout', type=float, default=600)
    parser.add_argument('--webrtc', action='store_true')
    parser.add_argument('--wrist-depth-panel', action='store_true',
                        help='Append one fixed-range CURRENT wrist depth image after all RGB; default off')
    parser.add_argument('--profile-step-phases', action='store_true',
                        help='Enable trusted numeric collector phase timings; default off')
    parser.add_argument('--post-action-settle-steps', type=int, default=0,
                        help='After a motion act, apply 0..20 neutral control steps before observing again')
    parser.add_argument('--user-guided', action='store_true',
                        help='Persistent live HOLD and bound file feedback; first boundary always reviewed')
    parser.add_argument('--atlas-goal', choices=['elbows', 'full_dressing'],
                        help='Use the Atlas visual progress and stagnation endpoints on fresh collection')
    parser.add_argument('--gpt-only', action='store_true',
                        help='Autonomous exec actor with segment publication and on-request human review')
    parser.add_argument('--camera-briefing', action='store_true',
                        help='Describe public camera motion and view order at the start of each GPT-only actor session')
    parser.add_argument('--gentle-wrist-dressing', action='store_true',
                        help='Use opposing side approaches, shallow wrist entry and bounded motion commands')
    parser.add_argument('--wrist-transfer', action='store_true',
                        help='Prioritize the opposite wrist from a verified autonomous replay boundary')
    parser.add_argument('--gpt-task-prompt', type=Path,
                        help='Use this operator task prompt for a GPT-only collection')
    parser.add_argument('--slot-study-original-prompt', type=Path,
                        help='Use a verified historical rendered prompt and the Demo 33/34 addendum on a slot reset')
    parser.add_argument('--slot-study-task-prompt', type=Path, action='append',
                        help='Replace the historical slot-study task with these prompt files in order')
    parser.add_argument('--slot-study-stop-step', type=int,
                        help='Close the study at this local transition while the simulator can still save a slot')
    parser.add_argument('--cover-right-wrist', action='store_true',
                        help='Draw the opening past the right hand while supporting the other hand')
    parser.add_argument('--until-full-score-or-feedback', action='store_true',
                        help='In GPT-only collection, close on 50 official points or submitted operator feedback')
    parser.add_argument('--segment-review-dir', type=Path,
                        help='Local segment journal for clip review and human feedback at each HOLD')
    parser.add_argument('--segment-decisions', type=int, default=20)
    parser.add_argument('--segment-steps', type=int, default=400)
    parser.add_argument('--initial-slot', help='Trusted approximate slot; with replay must match the source reset slot')
    parser.add_argument('--checkpoint-dir', help='Trusted container output directory for new checkpoints')
    parser.add_argument('--save-checkpoint-on-start', action='store_true')
    parser.add_argument('--prepare-checkpoint-only', action='store_true',
                        help='Replay, save and export setup state, then explicitly close without actor actions')
    parser.add_argument('--start-state-validation',
                        help='Trusted validation receipt for this initial-slot; skips only initial setup review')
    args = parser.parse_args()
    if args.atlas_goal and not (args.gpt_only and args.until_full_score_or_feedback and args.gpt_task_prompt):
        parser.error('--atlas-goal requires GPT-only, a task prompt, and supervisor score termination')
    if args.camera_briefing and not args.gpt_only:
        parser.error('--camera-briefing requires --gpt-only')
    if args.gentle_wrist_dressing and not args.gpt_only:
        parser.error('--gentle-wrist-dressing requires --gpt-only')
    if args.until_full_score_or_feedback and not args.gpt_only:
        parser.error('--until-full-score-or-feedback requires --gpt-only')
    if args.until_full_score_or_feedback:
        args.review_points = 50
    if args.gpt_only:
        if not args.segment_review_dir or args.mode != 'dressing':
            parser.error('--gpt-only requires --mode dressing and --segment-review-dir')
        args.user_guided = True
    if args.slot_study_original_prompt:
        if (not args.initial_slot or not args.parent_attempt or not args.source_group or not args.gpt_only
                or not args.named_actions or args.gpt_task_prompt or args.replay_prefix_run or args.nearest_table
                or args.start_state_validation or args.gentle_wrist_dressing or args.prepare_checkpoint_only
                or (args.model, args.effort) != ('gpt-6.2-sol', 'ultra')):
            parser.error('slot study requires a new Sol Ultra named-action run from a parent slot')
    if args.slot_study_stop_step is not None and (not args.slot_study_original_prompt
            or not 0 < args.slot_study_stop_step < args.max_steps):
        parser.error('slot study stop must be positive and before the environment horizon')
    if args.slot_study_task_prompt and not args.slot_study_original_prompt:
        parser.error('--slot-study-task-prompt requires --slot-study-original-prompt')
    args.nearest_table = args.nearest_table or bool(args.segment_review_dir and not args.slot_study_original_prompt)
    if args.model is None:
        args.model = DEFAULT_MODEL if args.nearest_table else LEGACY_MODEL
    if args.nearest_table:
        if (args.initial_slot or ((args.replay_prefix_run or args.parent_attempt or args.retry_reason)
                                  and not (args.wrist_transfer and args.replay_prefix_run))
                or args.start_state_validation or args.prepare_checkpoint_only):
            parser.error('nearest-table collection starts at step zero in a new run')
        if ((args.model, args.effort) not in SUPPORTED_MODEL_EFFORTS
                or args.model == LEGACY_MODEL or args.actor_backend != 'exec'):
            parser.error('nearest-table collection requires the GPT-6.2 Astra Ultra, Sol Max, or Sol Ultra exec actor')
    if args.seed is not None and (not 0 <= args.seed < 2**63 or args.initial_slot or args.replay_prefix_run):
        parser.error('--seed requires a fresh reset and an integer in 0..2**63-1')
    if args.user_guided and (args.actor_backend != 'exec' or args.plan_size != 1 or args.pixel_depth_query):
        parser.error('user-guided currently requires exec, plan-size=1 and no pixel-depth-query')
    if args.segment_review_dir:
        if not args.user_guided or args.mode != 'dressing' or args.prepare_checkpoint_only:
            parser.error('local segment review requires a user-guided dressing run')
        if shutil.which('ffmpeg') is None:
            parser.error('local segment review needs ffmpeg on the supervisor host')
    if not 1 <= args.segment_decisions <= 2000 or not 1 <= args.segment_steps <= 18000:
        parser.error('invalid user review segment budget')
    if (args.initial_slot or args.checkpoint_dir or args.save_checkpoint_on_start) and not args.user_guided:
        parser.error('checkpoint options require user-guided mode')
    if args.prepare_checkpoint_only and not (args.user_guided and args.replay_prefix_run and args.save_checkpoint_on_start):
        parser.error('prepare-checkpoint-only requires user-guided, replay-prefix-run and save-checkpoint-on-start')
    if args.start_state_validation and not (args.user_guided and args.initial_slot):
        parser.error('start-state-validation requires user-guided and initial-slot')
    if args.start_state_validation and args.replay_prefix_run:
        parser.error('start-state-validation cannot skip the required post-replay HOLD')

    if args.named_actions and (args.actor_backend != 'exec' or args.plan_size != 1):
        parser.error('named-actions requires exec and plan-size=1')
    if args.pixel_depth_query and (args.actor_backend != 'exec' or args.plan_size != 1):
        parser.error('pixel-depth-query requires exec and plan-size=1')
    if args.pixel_depth_query and args.model_timeout > 180:
        parser.error('pixel-depth-query requires model-timeout <=180 seconds')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}', args.run_id):
        parser.error('run-id must be a safe unique name')
    if not 1 <= args.decisions <= 2000 or not 1 <= args.max_steps <= 18000:
        parser.error('decision/step budget out of range')
    if not 1 <= args.plan_size <= 3 or not 1 <= args.plan_step_budget <= 60:
        parser.error('plan size must be 1..3 and step budget 1..60')
    if not 0 <= args.post_action_settle_steps <= 20:
        parser.error('post-action-settle-steps must be 0..20')
    if args.post_action_settle_steps and (args.mode == 'wiring' or args.plan_size != 1):
        parser.error('post-action settling requires a non-wiring mode and plan-size=1')
    if not math.isfinite(args.pickup_hold_seconds) or not 3 <= args.pickup_hold_seconds <= 10:
        parser.error('pickup hold target must be finite, 3..10 simulation seconds')
    if not 5 <= args.review_points <= 50:
        parser.error('review-points must be 5..50')
    if args.replay_prefix_steps is not None and (not args.replay_prefix_run or args.replay_prefix_steps < 1):
        parser.error('positive replay-prefix-steps requires replay-prefix-run')
    if args.replay_checkpoint_step and (not args.replay_prefix_run or not args.gpt_only):
        parser.error('replay checkpoint steps require a GPT-only replay')
    if args.checkpoint_step and (not args.gpt_only or any(
            step != 'finish' and (not re.fullmatch(r'[0-9]{1,9}', step)
                                  or not 0 < int(step) < args.max_steps)
            for step in args.checkpoint_step)):
        parser.error('checkpoint-step requires GPT-only and a step before max-steps, or finish')
    if args.checkpoint_every_review and not args.gpt_only:
        parser.error('checkpoint-every-review requires GPT-only')
    planned_checkpoints = [*args.replay_checkpoint_step,
                           *(step if step == 'finish' else int(step) for step in args.checkpoint_step)]
    if args.wrist_transfer and not (args.gpt_only and args.replay_prefix_steps):
        parser.error('--wrist-transfer requires --gpt-only and an exact replay prefix boundary')
    if args.gpt_task_prompt and not args.gpt_only:
        parser.error('--gpt-task-prompt requires --gpt-only')
    if args.cover_right_wrist and not args.wrist_transfer:
        parser.error('--cover-right-wrist requires --wrist-transfer')
    if args.replay_observe_steps is not None:
        cuts = args.replay_observe_steps
        if (not args.replay_prefix_run or not 1 <= len(cuts) <= 2
                or any(v <= 0 for v in cuts) or any(a >= b for a, b in zip(cuts, cuts[1:]))):
            parser.error('replay-observe-steps requires replay and one or two distinct ascending positive boundaries')
        if args.replay_prefix_steps is not None and cuts[-1] >= args.replay_prefix_steps:
            parser.error('replay-observe-steps must be strictly before the replay prefix end')
    if args.replay_prefix_run and args.mode == 'wiring':
        parser.error('replay prefixes are not wiring tests')
    if args.strategy in ('coordinated', 'coordinated-sleeve', 'coordinated-hem-route',
                         'coordinated-opening-first', 'coordinated-support-diagnostic',
                         'coordinated-regrasp-hem', 'coordinated-support-guide',
                         'coordinated-neckline-first', 'coordinated-overhead-drape',
                         'coordinated-entry-probe', 'coordinated-task-progress',
                         'coordinated-opposing-rim', 'coordinated-leading-hand-swap',
                         'coordinated-single-arm-progress',
                         'coordinated-side-hem-wrists', 'coordinated-diagonal-entry',
                         'coordinated-central-span-entry', 'coordinated-middle-grip-drape',
                         'coordinated-middle-grip-drape-retain',
                         'coordinated-wide-hem-side-entry',
                         'coordinated-wrist-body-entry') and args.mode != 'dressing':
        parser.error('coordinated strategy requires the full dressing objective')
    if args.strategy == 'coordinated-support-diagnostic' and args.plan_size != 1:
        parser.error('support diagnostic requires plan-size=1 to observe after each action')
    if args.strategy in ('coordinated-regrasp-hem', 'coordinated-support-guide') and args.plan_size != 1:
        parser.error('regrasp strategies require plan-size=1 to observe after each action')
    if args.strategy == 'coordinated-neckline-first' and args.plan_size != 1:
        parser.error('neckline-first requires plan-size=1 to observe after each action')
    if args.strategy == 'coordinated-overhead-drape' and args.plan_size != 1:
        parser.error('overhead-drape requires plan-size=1 to observe after each action')
    if args.strategy == 'coordinated-entry-probe' and args.plan_size != 1:
        parser.error('entry-probe requires plan-size=1 to inspect each exploratory action')
    if args.strategy == 'coordinated-task-progress' and args.plan_size != 1:
        parser.error('task-progress requires plan-size=1 to reassess each task-directed action')
    if args.strategy == 'coordinated-opposing-rim' and args.plan_size != 1:
        parser.error('opposing-rim requires plan-size=1 to inspect each placement and support check')
    if args.strategy == 'coordinated-leading-hand-swap' and args.plan_size != 1:
        parser.error('leading-hand-swap requires plan-size=1 to inspect each role and approach change')
    if args.strategy == 'coordinated-single-arm-progress' and args.plan_size != 1:
        parser.error('single-arm-progress requires plan-size=1 to reassess the selected arm relationship')
    if args.strategy == 'coordinated-side-hem-wrists' and (args.plan_size != 1 or args.actor_backend != 'exec'):
        parser.error('side-hem-wrists requires exec and plan-size=1 to inspect each support and wrist transition')
    if args.strategy == 'coordinated-diagonal-entry' and (args.plan_size != 1 or args.actor_backend != 'exec'):
        parser.error('diagonal-entry requires exec and plan-size=1 to inspect each same-hand entry trial')
    if args.strategy == 'coordinated-central-span-entry' and (args.plan_size != 1 or args.actor_backend != 'exec'):
        parser.error('central-span-entry requires exec and plan-size=1 to inspect span shape and same-hand progress')
    if args.strategy in ('coordinated-middle-grip-drape', 'coordinated-middle-grip-drape-retain') and (args.plan_size != 1 or args.actor_backend != 'exec'):
        parser.error('middle-grip-drape requires exec and plan-size=1 to inspect each grasp, shape and same-hand descent')
    if args.strategy == 'coordinated-wide-hem-side-entry' and (args.plan_size != 1 or args.actor_backend != 'exec'):
        parser.error('wide-hem-side-entry requires exec and plan-size=1 to inspect opening shape and same-wrist lateral entry')
    if args.strategy == 'coordinated-wrist-body-entry' and (args.plan_size != 1 or args.actor_backend != 'exec'):
        parser.error('wrist-body-entry requires exec and plan-size=1 to inspect same-wrist alignment and bodyward progress')
    if args.mode == 'wiring' and args.plan_size > 1 and (args.plan_size != 3 or args.decisions != 3):
        parser.error('grouped wiring requires plan-size=3 and decisions=3')
    if not math.isfinite(args.model_timeout) or not 10 <= args.model_timeout <= 1800:
        parser.error('model timeout must be finite, 10..1800 seconds')
    if bool(args.parent_attempt) != bool(args.retry_reason):
        parser.error('parent-attempt and retry-reason must be supplied together')
    root = Path(__file__).resolve().parents[2]
    replay = None
    replay_checkpoints = None
    if args.replay_prefix_run:
        from participant.collection.continuation import load_replay_prefix
        replay = load_replay_prefix(root, args.replay_prefix_run, args.replay_prefix_steps,
                                    initial_slot=args.initial_slot)
        if args.replay_observe_steps and args.replay_observe_steps[-1] >= len(replay.actions):
            parser.error('replay-observe-steps must be strictly before the replay prefix end')
        if args.parent_attempt not in (None, args.replay_prefix_run):
            parser.error('replay prefix must be the immediate parent attempt')
        if args.source_group not in (None, replay.public_lineage['source_group']):
            parser.error('replay descendants must retain their source group')
        if len(replay.actions) >= args.max_steps:
            parser.error('max-steps must leave room after the replay prefix')
        if any(not 1 <= step <= len(replay.actions) for step in args.replay_checkpoint_step):
            parser.error('replay checkpoint steps must be within the replay prefix')
        args.parent_attempt = args.replay_prefix_run
        args.retry_reason = args.retry_reason or 'recorded_action_prefix_then_fresh_actor'
        args.source_group = replay.public_lineage['source_group']
    trace = root / 'output/operator-traces' / args.run_id
    actor_root = root / 'output/actors' / args.run_id
    trace.mkdir(parents=True, exist_ok=False)
    actor_root.mkdir(parents=True, exist_ok=False, mode=0o700)
    from participant.collection.plans import plan_schema, validate_plan, PLAN_TASK, BATCH_WIRING_TASK
    task = NECKLINE_BASE_TASK if args.strategy == 'coordinated-neckline-first' else TASK
    if args.strategy == 'coordinated-overhead-drape':
        task = OVERHEAD_BASE_TASK
    if args.strategy in ('coordinated', 'coordinated-sleeve', 'coordinated-hem-route',
                         'coordinated-opening-first', 'coordinated-support-diagnostic',
                         'coordinated-regrasp-hem', 'coordinated-support-guide',
                         'coordinated-neckline-first', 'coordinated-overhead-drape',
                         'coordinated-entry-probe', 'coordinated-task-progress',
                         'coordinated-opposing-rim', 'coordinated-leading-hand-swap',
                         'coordinated-single-arm-progress',
                         'coordinated-side-hem-wrists', 'coordinated-diagonal-entry',
                         'coordinated-central-span-entry', 'coordinated-middle-grip-drape',
                         'coordinated-middle-grip-drape-retain',
                         'coordinated-wide-hem-side-entry',
                         'coordinated-wrist-body-entry'):
        task += '\n\n' + COORDINATED_TASK
    if args.strategy == 'coordinated-sleeve':
        task += '\n\n' + SLEEVE_TASK
    elif args.strategy in ('coordinated-hem-route', 'coordinated-opening-first',
                           'coordinated-support-diagnostic', 'coordinated-regrasp-hem',
                           'coordinated-support-guide'):
        task += '\n\n' + HEM_ROUTE_TASK
    if args.strategy == 'coordinated-opening-first':
        task += '\n\n' + OPENING_FIRST_TASK
    elif args.strategy == 'coordinated-support-diagnostic':
        task += '\n\n' + SUPPORT_DIAGNOSTIC_TASK
    elif args.strategy == 'coordinated-regrasp-hem':
        task += '\n\n' + REGRASP_HEM_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-support-guide':
        task += '\n\n' + SUPPORT_GUIDE_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-neckline-first':
        task += '\n\n' + NECKLINE_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-overhead-drape':
        task += '\n\n' + OVERHEAD_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-entry-probe':
        task += '\n\n' + ENTRY_PROBE_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-task-progress':
        task += '\n\n' + TASK_PROGRESS_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-opposing-rim':
        task += '\n\n' + OPPOSING_RIM_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-leading-hand-swap':
        task += '\n\n' + LEADING_HAND_SWAP_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-single-arm-progress':
        task += ('\n\n' + TASK_PROGRESS_TASK + '\n\n' + SINGLE_ARM_PROGRESS_TASK
                 + '\n\n' + METHOD_SATURATION_TASK)
    elif args.strategy == 'coordinated-side-hem-wrists':
        task += '\n\n' + SIDE_HEM_WRISTS_TASK + '\n\n' + METHOD_SATURATION_TASK
    elif args.strategy == 'coordinated-diagonal-entry':
        task += ('\n\n' + SIDE_HEM_WRISTS_TASK + '\n\n' + DIAGONAL_ENTRY_TASK
                 + '\n\n' + METHOD_SATURATION_TASK)
    elif args.strategy == 'coordinated-central-span-entry':
        task += ('\n\n' + SIDE_HEM_WRISTS_TASK + '\n\n' + CENTRAL_SPAN_ENTRY_TASK
                 + '\n\n' + METHOD_SATURATION_TASK)
    elif args.strategy in ('coordinated-middle-grip-drape', 'coordinated-middle-grip-drape-retain'):
        task += ('\n\n' + SIDE_HEM_WRISTS_TASK + '\n\n' + MIDDLE_GRIP_DRAPE_TASK
                 + '\n\n' + METHOD_SATURATION_TASK)
        if args.strategy == 'coordinated-middle-grip-drape-retain':
            task += '\n\n' + MIDDLE_GRIP_RETAIN_TASK
    elif args.strategy in ('coordinated-wide-hem-side-entry', 'coordinated-wrist-body-entry'):
        task += ('\n\n' + SIDE_HEM_WRISTS_TASK + '\n\n' + METHOD_SATURATION_TASK
                 + '\n\n' + WIDE_HEM_SIDE_ENTRY_TASK)
        if args.strategy == 'coordinated-wrist-body-entry':
            task += '\n\n' + WRIST_BODY_ENTRY_TASK
    if args.plan_size > 1:
        task += '\n\n' + PLAN_TASK.format(max_segments=args.plan_size, max_total_steps=args.plan_step_budget)
    if args.post_action_settle_steps:
        task += (f'\n\nAfter each act with any nonzero value in the first eight motion channels, '
                 f'the supervisor applies up to {args.post_action_settle_steps} additional all-zero '
                 f'control steps ({args.post_action_settle_steps / 20:g} simulation seconds), bounded '
                 'by the remaining episode budget, before your next observation. These are separate '
                 'supervisor actions, not extra model decisions. All nine channels are zero: motion '
                 'target increments stop, base velocity commands become zero, and gripper zero '
                 'preserves the previous grip intent. Existing joint position targets persist and '
                 'the robot may continue moving toward them; this finite wait does not guarantee '
                 'that joints or cloth have stopped or reached their targets. Assess the latest '
                 'public measured state and views. No extra wait follows gripper-only or neutral '
                 'acts, stop, finish_episode, or the replay prefix. Episode termination or a '
                 'collector stop can omit or shorten the wait. Physics remains paused during '
                 'model reasoning.')
    if replay is not None:
        task += ('\n\nA prefix of previously recorded permitted actions has already been executed '
                 'in this fresh episode. You are a fresh actor. Inspect the CURRENT public observations '
                 'and continue toward the full objective; do not assume any prior grasp or progress '
                 'survived replay. Only the supplied public views and robot state establish your next action.')
    if args.replay_observe_steps:
        task += '\n\n' + REPLAY_IMAGE_TASK
    if args.wrist_depth_panel:
        from participant.collection.wrist_depth import TASK as WRIST_DEPTH_TASK
        task += '\n\n' + WRIST_DEPTH_TASK
    if args.pixel_depth_query:
        from participant.collection.depth_query import TASK as PIXEL_DEPTH_TASK
        task += '\n\n' + PIXEL_DEPTH_TASK
    if args.mode == 'wiring':
        task += '\n\n' + (BATCH_WIRING_TASK if args.plan_size > 1 else WIRING_TASK)
    elif args.mode == 'pickup':
        task += '\n\n' + PICKUP_TASK
        task += (f'\nFor this attempt, use a conservative target of at least '
                 f'{args.pickup_hold_seconds:g} simulation seconds of stable visible holding. '
                 'Start counting from a fresh observation that confirms the garment is visibly raised '
                 'and stationary, not from the start of the lift command. This margin does not change '
                 'the published 3-second criterion. A raised gripper pose alone does not prove cloth '
                 'height or grasp. Continue preserving the grip and neutral motion until the hold '
                 'target is met, unless observations require recovery or the controller ends the episode.')
    if args.user_guided:
        # The selected method replaces old strategy-specific acquisition/regrasp constraints.
        task = TASK + '\n\nHuman review controls this episode. stop/finish_episode are review proposals; the supervisor pauses without advancing physics. Inspect each new observation before a short action. Do not request hidden state or evaluation feedback.'
    if args.gpt_only:
        prompt_file = 'gentle_wrist_dressing.txt' if args.gentle_wrist_dressing else 'autonomous_full_dressing.txt'
        if args.wrist_transfer:
            prompt_file = 'wrist_transfer.txt'
        if args.cover_right_wrist:
            prompt_file = 'cover_right_wrist.txt'
        prompt_path = args.gpt_task_prompt or (root / 'participant/collection/prompts' / prompt_file)
        task = '\n\n'.join(path.read_text().rstrip()
                           for path in (args.slot_study_task_prompt or [prompt_path]))
        contract = OBSERVATION_AND_ACTION_TASK.replace(
            'A stop applies neutral motion for one control step and preserves grip intent.',
            'The supervisor controls episode closure.' if args.until_full_score_or_feedback else
            'In this mode stop and finish_episode both end the episode without another transition.')
        if args.until_full_score_or_feedback:
            contract = contract.replace(
                'Finish when visually complete or when continuing the current episode is unproductive; '
                'state the visual reason. Zero action and steps=1 are required for stop and finish_episode.',
                'Return an act decision at every observation. '
                'If dressing appears complete, maintain support and observe the settled garment. '
                'If progress stalls, recover support or change the approach using the current views.')
        if not args.gentle_wrist_dressing:
            contract = contract.replace(
                'Use shorter steps near contact, observe the result, and correct.',
                'At uncertain contact, use shorter steps, observe the result, and correct.')
            task += '\n\n' + STABLE_WRIST_TRAVEL_DEFAULT
        task += '\n\n' + contract
        if args.slot_study_task_prompt and args.wrist_depth_panel:
            task += '\n\n' + WRIST_DEPTH_TASK
    action_schema = SCHEMA
    if args.named_actions:
        from participant.collection import named_actions
        task = named_actions.prompt(task)
        action_schema = named_actions.response_schema(SCHEMA)
    if args.slot_study_original_prompt:
        original = args.slot_study_original_prompt.read_bytes()
        source_attempt = json.loads(args.slot_study_original_prompt.with_name('attempt.json').read_text())
        original_digest = hashlib.sha256(original).hexdigest()
        if (source_attempt.get('run_id') != args.parent_attempt
                or source_attempt.get('prompt_sha256') != original_digest):
            raise ValueError('slot study historical prompt does not match the parent attempt')
        if args.slot_study_task_prompt:
            addendum = task.encode('utf-8')
        else:
            addendum = (root / 'participant/collection/prompts/demo33_34_dressing_addendum.txt').read_bytes()
            task = original.decode('utf-8') + '\n\n' + addendum.decode('utf-8')
    if args.actor_backend == 'app-server':
        from participant.collection.codex_app_actor import AppActor as Actor
    else:
        from participant.collection.codex_actor import Actor
    if args.atlas_goal or args.nearest_table or replay is not None:
        from participant.collection.physics_profile import CHECKPOINT_2, friction_environment

        for name, value in friction_environment(CHECKPOINT_2).items():
            os.environ.setdefault(name, value)
    source = 'integration_test' if args.mode == 'wiring' else 'gpt'
    command = ['./run.sh', 'python', '-X', 'faulthandler', '/scripts/collect_operator.py', '--output',
               '/output/collections/' + args.run_id, '--source', source,
               '--source-group', args.source_group or args.run_id, '--model-id', args.model,
               '--prompt-file', '/output/operator-traces/' + args.run_id + '/prompt.txt',
               '--max-steps', str(args.max_steps), '--evaluate',
               '--input-timeout', str((2 if args.pixel_depth_query else 1) * args.model_timeout + 120)]
    if args.user_guided:
        command += ['--user-guided']
    if args.gpt_only:
        command += ['--gpt-only']
    if args.atlas_goal:
        command += ['--close-on-disconnect']
    if args.nearest_table:
        command += ['--nearest-table']
    if args.segment_review_dir:
        # Docker uses a different UID with the supervisor's group.
        frame_dir = trace / 'segment-frames'
        frame_dir.mkdir()
        frame_dir.chmod(0o770)
        command += ['--segment-frame-dir', '/output/operator-traces/' + args.run_id + '/segment-frames']
    if args.initial_slot:
        command += ['--initial-slot', args.initial_slot]
    if args.checkpoint_dir:
        command += ['--checkpoint-dir', args.checkpoint_dir]
    if args.webrtc:
        command += ['--webrtc']
    if args.profile_step_phases:
        command += ['--profile-step-phases']
    if replay is not None:
        command += ['--reset-seed', str(replay.trusted_metadata['reset_seed'])]
    elif args.seed is not None:
        command += ['--reset-seed', str(args.seed)]
    started = time.monotonic()
    manifest = {
        'schema': 'phyrc-codex-attempt-v1', 'run_id': args.run_id,
        'parent_attempt': args.parent_attempt, 'retry_reason': args.retry_reason,
        'source_group': args.source_group or args.run_id, 'source': source,
        'model': args.model, 'reasoning_effort': args.effort,
        'prompt_sha256': hashlib.sha256(task.encode()).hexdigest(),
        'mode': args.mode, 'decisions_requested': args.segment_decisions if args.user_guided else args.decisions, 'decisions_completed': 0,
        'strategy': args.strategy,
        'actor_backend': args.actor_backend, 'plan_size': args.plan_size,
        'plan_step_budget': args.plan_step_budget,
        'plan_execution': 'open_loop_list' if args.plan_size > 1 else 'single_decision',
        'review_threshold_raw_points': (None if args.mode == 'wiring' or (args.user_guided and not args.until_full_score_or_feedback)
                                        else args.review_points),
        'pickup_hold_target_simulation_s': args.pickup_hold_seconds if args.mode == 'pickup' else None,
        'actor_calls_attempted': 0, 'actor_usage': {},
        'finished': False, 'status': 'starting', 'error': None,
        'started_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'actor_call_wall_s': 0.0, 'model_internal_inference_wall_s': None,
        'actor_call_timing_scope': 'public staging + Docker/CLI startup + request/response; internal model time unavailable',
        'environment_dispatch_wall_s': 0.0,
        'official_evaluation': 'separate collector output; never actor input',
        'input_profile': 'five_public_RGB_images_all_public_state_and_16x16_depth_medians',
        'simulation_steps': 0, 'human_intervention': False,
        'quality_status': 'unreviewed',
        'replay_steps_completed': 0, 'activity': 'initializing',
    }
    if args.slot_study_original_prompt:
        manifest['slot_study'] = {'source_run': args.parent_attempt, 'historical_prompt_sha256': original_digest,
                                  'addendum_sha256': hashlib.sha256(addendum).hexdigest(),
                                  'stop_step': args.slot_study_stop_step, 'environment_horizon': args.max_steps}
        if args.slot_study_task_prompt:
            manifest['slot_study']['prompt_mode'] = 'replacement_task'
    if replay is not None:
        manifest['continuation'] = dict(replay.public_lineage)
    if args.named_actions:
        manifest['named_actions'] = named_actions.public_mapping(named_actions.MAPPING)
    if args.camera_briefing:
        manifest['camera_briefing'] = {'delivery': 'first_request_each_actor_session'}
    if args.gentle_wrist_dressing:
        manifest['strategy'] = 'gentle_wrist_dressing'
    if args.pixel_depth_query:
        manifest['pixel_depth_query'] = {
            'enabled': True, 'max_queries_per_observation': 1, 'max_points': 8,
            'queries_completed': 0, 'followup_calls': 0,
            'collector_idle_timeout_s': 2 * args.model_timeout + 120,
            'model_call_timeout_s': args.model_timeout,
        }
    replay_history = []
    if args.replay_observe_steps:
        (trace / 'replay_observations').mkdir(mode=0o700)
        manifest['input_profile'] += '_with_first_call_same_episode_replay_RGB_history'
        manifest['replay_visual_history'] = {
            'schema': REPLAY_IMAGE_SCHEMA, 'requested_boundaries': args.replay_observe_steps,
            'capture_source': 'new_episode_replay_acknowledgements',
            'delivery': ('first_observation_query_cycle' if args.pixel_depth_query else 'first_model_call_only'),
            'captured': [], 'first_model_input': None,
        }
    if args.wrist_depth_panel:
        manifest['input_profile'] += '_with_current_wrist_depth_panel'
        manifest['wrist_depth_panel'] = {'enabled': True, 'delivery': 'last_image_each_model_call',
                                         'model_inputs': []}
    if args.post_action_settle_steps:
        manifest['post_action_settle'] = {
            'enabled': True, 'requested_steps': args.post_action_settle_steps,
            'trigger': 'nonzero_motion_act', 'segments_completed': 0, 'simulation_steps': 0,
            'environment_dispatch_wall_s': 0.0,
            'budget_capped_segments': 0, 'budget_skipped_segments': 0,
        }
    token_usage = TokenUsageAccounting()
    token_usage.update_manifest(manifest)
    if args.profile_step_phases:
        manifest['step_phase_profile_version'] = 1
    manifest['source_snapshot'] = source_snapshot(root, trace)
    dump(trace / 'attempt.json', manifest)
    (trace / 'prompt.txt').write_text(task)
    sim, actor, finished, active = None, None, False, False
    pending_plan, stop_reason, simulation_origin = [], 'decision_budget', None
    gate = {'schema': 'phyrc-review-gate-v2', 'run_id': args.run_id,
            'threshold_raw_points': args.review_points, 'policy_input_changed': False,
            'status': 'disabled_wiring' if args.mode == 'wiring' else 'watching',
            'condition': f'official raw_points >= {args.review_points}; stop after acknowledged action'}
    dump(trace / 'review_gate.json', gate)
    with (trace / 'simulator.log').open('x') as log, (trace / 'decisions.jsonl').open('x') as events:
        def event(value):
            events.write(json.dumps(value, allow_nan=False) + '\n')
            events.flush()
        def record_milestones():
            if args.mode == 'wiring' or simulation_origin is None:
                return
            from participant.collection.milestones import write_index
            write_index(trace / 'score_segments.json',
                        collection=root / 'output/collections' / args.run_id,
                        run_id=args.run_id, source_group=manifest['source_group'],
                        acknowledged_steps=manifest['simulation_steps'],
                        simulation_origin=simulation_origin,
                        replay_prefix_steps=manifest['replay_steps_completed'],
                        capture_complete=manifest.get('capture_complete', False))
        def check_review_gate():
            nonlocal stop_reason
            if args.mode == 'wiring' or args.user_guided:
                return
            points = official_review_points(root / 'output/collections' / args.run_id)
            gate['last_observed_raw_points'] = points
            gate['acknowledged_steps'] = manifest['simulation_steps']
            if points >= args.review_points:
                gate['status'] = 'triggered'
                gate['triggered_at_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                stop_reason = 'review_points'
            dump(trace / 'review_gate.json', gate)
            record_milestones()
        try:
            if args.gpt_only:
                from participant.collection.replay_checkpoints import ReplayCheckpoints
                control = ReplayCheckpoints(trace)
                control.initialize(len(replay.actions) if replay is not None else 0,
                                   planned_checkpoints, max_step=args.max_steps - 1)
                replay_checkpoints = control
            sim = Simulator(command, root, log)
            manifest['simulator_pid'] = sim.process.pid
            ready = sim.receive()
            if ready.get('ready') is not True:
                raise ValueError('simulator did not become ready')
            obs, active = ready['observation'], True
            simulation_origin = float(obs['simulation_time_s'])
            interface = public_interface(ready.get('public_interface', {}))
            check_interrupt()
            if replay is not None:
                from participant.collection.continuation import iter_action_chunks
                manifest['status'] = 'replaying_prefix'
                manifest['activity'] = 'replay_prefix'
                manifest['continuation']['initial_public_state_comparison'] = compare_public_state(
                    replay.initial_public_state, obs)
                dump(trace / 'attempt.json', manifest)
                chunks = iter_action_chunks(replay.actions, cut_boundaries=args.replay_observe_steps or ())
                if replay_checkpoints is not None:
                    chunks = replay_checkpoints.chunks(chunks)
                for chunk in chunks:
                    check_interrupt()
                    before = float(obs['simulation_time_s'])
                    t = time.monotonic()
                    value = sim.dispatch('act', {'action': chunk.action.tolist(), 'steps': chunk.steps})
                    elapsed = time.monotonic() - t
                    manifest['environment_dispatch_wall_s'] += elapsed
                    obs, active = value['observation'], value.get('active', True)
                    finished = not active
                    after = float(obs['simulation_time_s'])
                    steps = round((after - before) * 20)
                    manifest['simulation_steps'] += steps
                    manifest['replay_steps_completed'] += steps
                    event({'type': 'replayed_segment', 'action_source': 'replayed_parent',
                           'source_run_id': args.replay_prefix_run,
                           'source_start_step': chunk.start_step,
                           'source_end_step_exclusive': chunk.start_step + steps,
                           'start_step': manifest['simulation_steps'] - steps,
                           'end_step': manifest['simulation_steps'],
                           'requested_steps': chunk.steps, 'actual_steps': steps,
                           'applied_action': chunk.action.tolist(),
                           'simulation_start_s': before, 'simulation_end_s': after,
                           'environment_dispatch_wall_s': elapsed, 'model_invoked': False})
                    boundary = manifest['replay_steps_completed']
                    if steps != chunk.steps or not active:
                        raise RuntimeError('replay prefix ended before the requested branch boundary')
                    if replay_checkpoints is not None:
                        check_interrupt()
                        saved = replay_checkpoints.save_due(sim, boundary, obs, rejected=SimulatorRequestRejected)
                        if saved is not None:
                            event({'type': 'replay_checkpoint', 'step': boundary, **saved})
                    if args.replay_observe_steps and boundary in args.replay_observe_steps:
                        if steps != chunk.steps or boundary != chunk.end_step:
                            raise RuntimeError('historical observation did not reach its exact replay boundary')
                        folder = trace / 'replay_observations' / f'{boundary:05d}'
                        _, history_images = prepare_observation(obs, folder)
                        replay_history.append({'replay_boundary': boundary,
                                               'simulation_time_s': after, 'images': history_images})
                        provenance = {
                            'replay_boundary': boundary, 'simulation_time_s': after,
                            'camera_order': list(CONTRACT['competition_access']['allowed_cameras']),
                            'files': [{'relative_file': str(p.relative_to(trace)),
                                       'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                                      for p in [*history_images, folder / 'observation.json',
                                                folder / 'public_depth.npz']],
                        }
                        manifest['replay_visual_history']['captured'].append(provenance)
                        event({'type': 'replay_observation_captured', **provenance})
                    dump(trace / 'attempt.json', manifest)
                    check_interrupt()
                    check_review_gate()
                    if stop_reason == 'review_points':
                        break
                replay_complete = manifest['replay_steps_completed'] == len(replay.actions)
                manifest['continuation']['replay_validation'] = (
                    'actions_reexecuted_new_state_recorded' if replay_complete else 'stopped_at_review_boundary')
                if replay_complete:
                    if args.replay_observe_steps and len(replay_history) != len(args.replay_observe_steps):
                        raise RuntimeError('replay visual history is incomplete')
                    manifest['continuation']['final_public_state_comparison'] = compare_public_state(
                        replay.final_public_state, obs)
                manifest['policy_suffix_start_step'] = manifest['simulation_steps']
                record_milestones()
            if stop_reason != 'review_points' and not args.prepare_checkpoint_only:
                check_interrupt()
                actor = Actor(actor_root / 'runtime', model=args.model, effort=args.effort, timeout_s=args.model_timeout)
            manifest['status'] = 'collecting'
            if args.user_guided:
                from participant.collection.user_review import run_guided
                def reset_guided_actor():
                    nonlocal actor
                    actor.close()
                    actor = Actor(actor_root / f'runtime-resume-{manifest["actor_calls_attempted"]:05d}',
                                  model=args.model, effort=args.effort, timeout_s=args.model_timeout)
                    return actor
                web = None
                if args.segment_review_dir:
                    from participant.collection.segment_bridge import SegmentBridge
                    def make_reviewer(hold_id):
                        return Actor(actor_root / ('reviewer-' + hold_id), model=args.model,
                                     effort=args.effort, timeout_s=args.model_timeout)
                    web = SegmentBridge(root=root, trace=trace, journal=args.segment_review_dir,
                                        args=args, actor_factory=make_reviewer)
                    manifest['segment_review'] = {'journal': str(web.journal), 'source_hz': 20,
                                                  'motion_playback_fps': 5}
                try:
                    controller = run_guided
                    checkpoint_options = {}
                    if args.gpt_only:
                        from participant.collection.autonomous import run_autonomous
                        controller = run_autonomous
                        replay_checkpoints.start_dressing()
                        checkpoint_options.update(checkpoint_control=replay_checkpoints,
                                                  checkpoint_rejected=SimulatorRequestRejected)
                    obs = controller(sim=sim, actor=actor, obs=obs, args=args, root=root,
                        trace=trace, actor_root=actor_root, task=task, interface=interface,
                        manifest=manifest, event=event, prepare_observation=prepare_observation,
                        validate_decision=validate_decision, action_schema=action_schema,
                        token_usage=token_usage, check_interrupt=check_interrupt, reset_actor=reset_guided_actor,
                        web=web, **checkpoint_options)
                finally:
                    if web:
                        web.close()
                finished, active = True, False
                stop_reason = (manifest['autonomous_control']['close_reason'] if args.gpt_only
                               else 'user_finish_or_checkpoint')
            for index in range(args.decisions if stop_reason != 'review_points' and not args.user_guided else 0):
                check_interrupt()
                observation_dir = actor_root / 'observations' / f'{index:05d}'
                payload, images = prepare_observation(obs, observation_dir)
                prompt = (task if index == 0 else 'Continue the same episode using the latest public observation.\n')
                prompt += '\nDecision index: ' + str(index) + '\n'
                if index == 0:
                    prompt += 'Public static interpretation metadata: ' + json.dumps(interface, allow_nan=False) + '\n'
                prompt += json.dumps(payload, allow_nan=False)
                image_context = None
                if replay_history and not pending_plan and manifest['actor_calls_attempted'] == 0:
                    images, image_context = replay_image_context(images, float(obs['simulation_time_s']),
                                                                 replay_history)
                    prompt += '\nImage temporal context (zero-based image indices): ' + json.dumps(
                        image_context, allow_nan=False)
                depth_panel = None
                if args.wrist_depth_panel:
                    from participant.collection.wrist_depth import append_wrist_depth_panel
                    images, depth_panel = append_wrist_depth_panel(
                        obs, images, actor_root / 'observations' / f'{index:05d}', image_context)
                    prompt += '\ncurrent_wrist_depth_panel (appended last; zero-based indices): ' + json.dumps(
                        depth_panel, allow_nan=False)
                frozen_frame = None
                if args.pixel_depth_query:
                    from participant.collection.depth_query import (
                        CAMERAS as QUERY_CAMERAS, freeze_public_frame, lookup,
                        response_schema, route_initial, sha as query_sha)
                    source_paths = {'observation_json': observation_dir / 'observation.json',
                                    'public_depth_npz': observation_dir / 'public_depth.npz',
                                    **{camera + '_rgb': observation_dir / (camera + '.png')
                                       for camera in QUERY_CAMERAS}}
                    frozen_frame = freeze_public_frame(
                        obs, interface, {key: hashlib.sha256(path.read_bytes()).hexdigest()
                                         for key, path in source_paths.items()}, args.run_id, index)
                    prompt += '\nfrozen_public_depth_query_context: ' + json.dumps(
                        frozen_frame.context(), allow_nan=False)
                image_hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in images]
                input_hash = hashlib.sha256((prompt + json.dumps(image_hashes)).encode()).hexdigest()
                latest_input_hash = input_hash
                if args.pixel_depth_query and not pending_plan:
                    first_query_call_index = manifest['actor_calls_attempted']
                    cycle_input_hash = input_hash
                    frozen_time = float(obs['simulation_time_s'])
                    def invoke_query_call(call_prompt, call_schema, phase):
                        nonlocal latest_input_hash
                        check_interrupt()
                        if float(obs['simulation_time_s']) != frozen_time or image_hashes != [
                                hashlib.sha256(path.read_bytes()).hexdigest() for path in images]:
                            raise ValueError('frozen query observation or image bytes changed')
                        call_index = manifest['actor_calls_attempted']
                        if call_index >= 2 * args.decisions:
                            raise ValueError('optional depth model-call budget exhausted')
                        call_input_hash = hashlib.sha256((call_prompt + json.dumps(image_hashes)).encode()).hexdigest()
                        latest_input_hash = call_input_hash
                        manifest['actor_calls_attempted'] += 1
                        if phase == 'action_after_query':
                            manifest['pixel_depth_query']['followup_calls'] += 1
                        ordered = [{'image_index': i, 'relative_file': str(path.relative_to(root)),
                                    'sha256': digest} for i, (path, digest) in enumerate(zip(images, image_hashes))]
                        if image_context is not None and call_index == 0:
                            manifest['replay_visual_history']['first_model_input'] = {
                                'input_sha256': call_input_hash, 'image_context': image_context,
                                'ordered_images': ordered}
                        if depth_panel is not None:
                            manifest['wrist_depth_panel']['model_inputs'].append({
                                'model_call_index': call_index, 'decision_index': index,
                                'input_sha256': call_input_hash, 'panel': depth_panel,
                                'ordered_images': ordered})
                        meta = {'model_call_index': call_index, 'decision_index': index,
                                'call_phase': phase, 'input_sha256': call_input_hash,
                                'schema_sha256': hashlib.sha256(json.dumps(call_schema, allow_nan=False).encode()).hexdigest(),
                                'frozen_observation_id': frozen_frame.observation_id,
                                'observation_simulation_time_s': frozen_time,
                                'ordered_image_sha256': image_hashes,
                                'initial_cycle_input_sha256': cycle_input_hash,
                                'reused_initial_model_call_index': (first_query_call_index
                                                                   if phase == 'action_after_query' else None),
                                'physics_advanced_during_query': False}
                        manifest['activity'] = 'model_request'
                        dump(trace / 'attempt.json', manifest)
                        call_started = time.monotonic()
                        returned = None
                        try:
                            returned = actor.invoke(call_prompt, images, call_schema)
                            if args.named_actions:
                                returned = named_actions.normalize_result(returned)
                        except BaseException as exc:
                            elapsed = time.monotonic() - call_started
                            manifest['actor_call_wall_s'] += elapsed
                            usage = token_usage.record(call_index, returned, call_failed=True)
                            token_usage.update_manifest(manifest)
                            event({'type': 'model_error', **meta, 'error_type': type(exc).__name__,
                                   'error': str(exc), 'actor_call_wall_s': elapsed,
                                   'usage_accounting': usage,
                                   'actor_call_timing': getattr(actor, 'last_call_timing', None)})
                            dump(trace / 'attempt.json', manifest)
                            raise
                        usage = token_usage.record(call_index, returned)
                        token_usage.update_manifest(manifest)
                        manifest['actor_call_wall_s'] += float(returned['wall_s'])
                        event({'type': 'model_call', **returned, **meta,
                               'usage_scope': 'thread_cumulative', 'usage_accounting': usage})
                        dump(trace / 'attempt.json', manifest)
                        check_interrupt()
                        return returned, meta, usage
                    try:
                        result, query_meta, usage_record = invoke_query_call(
                            prompt, response_schema(action_schema), 'initial')
                        ordinary, request = route_initial(result['decision'], SCHEMA, validate_decision,
                                                          wiring=args.mode == 'wiring')
                        if request is not None:
                            query_response = lookup(frozen_frame, request)
                            manifest['pixel_depth_query']['queries_completed'] += 1
                            event({'type': 'depth_query_result', **query_meta,
                                   'request': request, 'response': query_response,
                                   'query_reason': result['decision']['reason'],
                                   'response_sha256': query_sha(query_response), 'executed': False})
                            dump(trace / 'attempt.json', manifest)
                            check_interrupt()
                            followup = prompt + '\nFrozen-observation action-only follow-up. Same images and public time; query budget exhausted. Return the ORIGINAL action schema without depth_query.\n'
                            followup += 'depth_query_result: ' + json.dumps(query_response, allow_nan=False)
                            result, query_meta, usage_record = invoke_query_call(followup, action_schema, 'action_after_query')
                            ordinary = result['decision']
                        action = validate_decision(ordinary, wiring=args.mode == 'wiring')
                    except BaseException as exc:
                        event({'type': 'depth_query_cycle_stopped', 'decision_index': index,
                               'frozen_observation_id': frozen_frame.observation_id,
                               'error_type': type(exc).__name__, 'error': str(exc), 'executed': False})
                        raise
                    result = dict(result, decision=ordinary)
                    query_meta.update(plan_id=f"{args.run_id}:call-{query_meta['model_call_index']:05d}",
                                      plan_segment_index=0, plan_segment_count=1, model_invoked=True,
                                      usage_scope='thread_cumulative', usage_accounting=usage_record)
                    pending_plan.append((result, action, query_meta))
                if not pending_plan:
                    call_started = time.monotonic()
                    model_call_index = manifest['actor_calls_attempted']
                    manifest['actor_calls_attempted'] += 1
                    if image_context is not None:
                        manifest['replay_visual_history']['first_model_input'] = {
                            'input_sha256': input_hash, 'image_context': image_context,
                            'ordered_images': [{'image_index': i, 'relative_file': str(p.relative_to(root)),
                                                'sha256': digest}
                                               for i, (p, digest) in enumerate(zip(images, image_hashes))],
                        }
                    if depth_panel is not None:
                        manifest['wrist_depth_panel']['model_inputs'].append({
                            'model_call_index': model_call_index, 'decision_index': index,
                            'input_sha256': input_hash, 'panel': depth_panel,
                            'ordered_images': [{'image_index': i, 'relative_file': str(p.relative_to(root)),
                                                'sha256': digest}
                                               for i, (p, digest) in enumerate(zip(images, image_hashes))],
                        })
                    manifest['activity'] = 'model_request'
                    dump(trace / 'attempt.json', manifest)
                    result = None
                    try:
                        limit = min(args.plan_size, args.decisions - index)
                        schema = plan_schema(limit) if args.plan_size > 1 else action_schema
                        result = actor.invoke(prompt, images, schema)
                        if args.named_actions:
                            result = named_actions.normalize_result(result)
                        if args.plan_size > 1:
                            actions = validate_plan(result['decision'], max_segments=limit,
                                                    max_total_steps=args.plan_step_budget,
                                                    wiring=args.mode == 'wiring')
                            decisions = result['decision']['decisions']
                        else:
                            decisions = [result['decision']]
                            actions = [validate_decision(decisions[0], wiring=args.mode == 'wiring')]
                    except BaseException as exc:
                        call_wall_s = time.monotonic() - call_started
                        manifest['actor_call_wall_s'] += call_wall_s
                        usage_record = token_usage.record(model_call_index, result, call_failed=True)
                        token_usage.update_manifest(manifest)
                        event({'type': 'model_error', 'decision_index': index, 'input_sha256': input_hash,
                               'model_call_index': model_call_index,
                               'error_type': type(exc).__name__, 'error': str(exc),
                               'actor_call_wall_s': call_wall_s, 'returned_result': result,
                               'usage_accounting': usage_record,
                               'actor_call_timing': getattr(actor, 'last_call_timing', None)})
                        raise
                    usage_record = token_usage.record(model_call_index, result)
                    token_usage.update_manifest(manifest)
                    manifest['actor_call_wall_s'] += float(result['wall_s'])
                    for offset, (decision, action) in enumerate(zip(decisions, actions)):
                        projected = dict(result, decision=decision)
                        if offset:
                            projected.update(wall_s=0.0, usage={}, phase_wall_s=None)
                            for key in ('staging_wall_s', 'process_wall_s', 'result_parse_wall_s',
                                        'turn_usage_delta', 'last_reported_usage'):
                                projected.pop(key, None)
                        elif args.plan_size > 1:
                            projected['plan_response'] = result['decision']
                        metadata = {
                            'model_call_index': model_call_index,
                            'plan_id': f'{args.run_id}:call-{model_call_index:05d}',
                            'plan_segment_index': offset, 'plan_segment_count': len(decisions),
                            'model_invoked': offset == 0,
                            'input_sha256': input_hash,
                            'observation_simulation_time_s': float(obs['simulation_time_s']),
                            'usage_scope': 'thread_cumulative' if offset == 0 else 'not_invoked',
                            'usage_accounting': usage_record if offset == 0 else None,
                        }
                        pending_plan.append((projected, action, metadata))
                # Preserve returned usage and discard this unexecuted plan if a
                # stop arrived during model latency. No further action is sent.
                check_interrupt()
                result, action, plan_meta = pending_plan.pop(0)
                decision = result['decision']
                plan_meta['latest_observation_simulation_time_s'] = float(obs['simulation_time_s'])
                plan_meta['latest_input_sha256'] = latest_input_hash
                event({'type': 'decision', 'decision_index': index, **result, **plan_meta})
                t = time.monotonic()
                tool = decision['tool']
                before = float(obs['simulation_time_s'])
                manifest['activity'] = 'executing_action'
                dump(trace / 'attempt.json', manifest)
                value = sim.dispatch(tool, {'action': action.tolist(), 'steps': decision['steps']} if tool == 'act' else None)
                elapsed = time.monotonic() - t
                manifest['environment_dispatch_wall_s'] += elapsed
                if tool == 'finish_episode':
                    finished, active = True, False
                else:
                    obs = value['observation']
                    active = value.get('active', True)
                    finished = not active
                after = float(obs['simulation_time_s'])
                steps = round((after - before) * 20)
                manifest['simulation_steps'] += steps
                manifest['decisions_completed'] += 1
                event({'type': 'applied_segment', 'segment_id': f'{args.run_id}:{index:05d}',
                       **{key: plan_meta[key] for key in ('model_call_index', 'plan_id',
                          'plan_segment_index', 'plan_segment_count', 'model_invoked',
                          'observation_simulation_time_s', 'latest_observation_simulation_time_s')},
                       'decision_index': index, 'start_step': manifest['simulation_steps'] - steps,
                       'end_step': manifest['simulation_steps'], 'simulation_start_s': before,
                       'simulation_end_s': after, 'environment_dispatch_wall_s': elapsed,
                       'stage_intent': decision['stage'], 'visual_assessment': decision['visual_assessment'],
                       'assessment_source': 'actor_public_observations', 'official_score': None,
                       'action_source': 'model',
                       'requested_steps': decision['steps'] if tool == 'act' else (1 if tool == 'stop' else 0),
                       'applied_action': action.tolist() if tool == 'act' else np.zeros((2, 9)).tolist(),
                       'actual_steps': steps, 'quality_status': 'unreviewed'})
                dump(trace / 'attempt.json', manifest)
                print(json.dumps({'run_id': args.run_id, 'decision': index, 'stage': decision['stage'],
                                  'tool': tool, 'sim_s': after, 'actor_call_wall_s': result['wall_s']}), flush=True)
                check_interrupt()
                check_review_gate()
                if finished or stop_reason == 'review_points':
                    break
                if args.post_action_settle_steps and tool == 'act' and np.any(action[:, :8] != 0):
                    settle = manifest['post_action_settle']
                    remaining = max(0, args.max_steps - manifest['simulation_steps'])
                    requested_steps = min(args.post_action_settle_steps, remaining)
                    if requested_steps == 0:
                        settle['budget_skipped_segments'] += 1
                        stop_reason = 'step_budget'
                        dump(trace / 'attempt.json', manifest)
                        break
                    if requested_steps < args.post_action_settle_steps:
                        settle['budget_capped_segments'] += 1
                    check_interrupt()
                    neutral = np.zeros((2, 9), dtype=np.float32)
                    before = float(obs['simulation_time_s'])
                    manifest['activity'] = 'controller_settle'
                    dump(trace / 'attempt.json', manifest)
                    t = time.monotonic()
                    value = sim.dispatch('act', {'action': neutral.tolist(), 'steps': requested_steps})
                    elapsed = time.monotonic() - t
                    manifest['environment_dispatch_wall_s'] += elapsed
                    settle['environment_dispatch_wall_s'] += elapsed
                    obs, active = value['observation'], value.get('active', True)
                    finished = not active
                    after = float(obs['simulation_time_s'])
                    steps = round((after - before) * 20)
                    manifest['simulation_steps'] += steps
                    settle['simulation_steps'] += steps
                    settle['segments_completed'] += 1
                    event({'type': 'applied_segment', 'segment_id': f'{args.run_id}:settle-{index:05d}',
                           'decision_index': index, 'model_call_index': plan_meta['model_call_index'],
                           'model_invoked': False, 'action_source': 'controller_settle',
                           'start_step': manifest['simulation_steps'] - steps,
                           'end_step': manifest['simulation_steps'],
                           'simulation_start_s': before, 'simulation_end_s': after,
                           'observation_simulation_time_s': before,
                           'environment_dispatch_wall_s': elapsed,
                           'stage_intent': decision['stage'], 'visual_assessment': 'uncertain',
                           'assessment_source': 'supervisor_public_action_rule', 'official_score': None,
                           'requested_steps': requested_steps, 'applied_action': neutral.tolist(),
                           'actual_steps': steps, 'quality_status': 'unreviewed'})
                    dump(trace / 'attempt.json', manifest)
                    check_interrupt()
                    check_review_gate()
                    if finished or stop_reason == 'review_points':
                        break
                    if manifest['simulation_steps'] >= args.max_steps:
                        stop_reason = 'step_budget'
                        break
            if pending_plan:
                event({'type': 'plan_suffix_discarded', 'reason': stop_reason if active else 'episode_ended',
                       'segments': [{'plan_id': item[2]['plan_id'],
                                     'plan_segment_index': item[2]['plan_segment_index']}
                                    for item in pending_plan]})
                pending_plan.clear()
            if active:
                neutral_steps = 0
                if args.post_action_settle_steps and manifest['simulation_steps'] >= args.max_steps:
                    sim.dispatch('finish_episode')
                else:
                    stopped = sim.dispatch('stop')
                    neutral_steps = 1
                    manifest['simulation_steps'] += 1
                    if stopped.get('active', True):
                        sim.dispatch('finish_episode')
                event({'type': 'supervisor_stop', 'reason': stop_reason, 'neutral_steps': neutral_steps})
                finished, active = True, False
            check_interrupt()
            manifest['status'] = 'review_ready' if stop_reason == 'review_points' else 'completed'
            if args.until_full_score_or_feedback and stop_reason in ('environment_end', 'hard_horizon'):
                manifest['status'] = 'incomplete'
            if args.gpt_only and stop_reason == 'actor_error':
                manifest['status'] = 'failed'
        except BaseException as exc:
            manifest['status'] = 'interrupted' if isinstance(exc, (KeyboardInterrupt, SystemExit)) else 'failed'
            manifest['error'] = {'type': type(exc).__name__, 'message': str(exc)}
            raise
        finally:
            if replay_checkpoints is not None:
                try:
                    replay_checkpoints.close()
                except (ValueError, OSError) as exc:
                    manifest['replay_checkpoint_control_error'] = str(exc)
            if pending_plan:
                event({'type': 'plan_suffix_discarded', 'reason': manifest['status'],
                       'segments': [{'plan_id': item[2]['plan_id'],
                                     'plan_segment_index': item[2]['plan_segment_index']}
                                    for item in pending_plan]})
            if sim is not None:
                if active and sim.process.poll() is None and not args.user_guided:
                    try:
                        neutral_steps = 0
                        if args.post_action_settle_steps and manifest['simulation_steps'] >= args.max_steps:
                            sim.dispatch('finish_episode')
                        else:
                            stopped = sim.dispatch('stop')
                            neutral_steps = 1
                            manifest['simulation_steps'] += 1
                            if stopped.get('active', True):
                                sim.dispatch('finish_episode')
                        event({'type': 'supervisor_stop', 'reason': manifest['status'], 'neutral_steps': neutral_steps})
                        finished, active = True, False
                    except Exception as exc:
                        manifest['shutdown_error'] = str(exc)
                if args.user_guided and active and sim.process.poll() is None:
                    # A supervisor failure must not turn into a neutral action/finish.
                    # Collector EOF enters orphan HOLD. Do not wait for it to exit.
                    sim.process.stdin.close()
                    manifest['orphan_collector_pid'] = sim.process.pid
                    manifest['live_hold_confirmed'] = False
                else:
                    try:
                        manifest['simulator_returncode'] = sim.close()
                    except Exception as exc:
                        manifest['shutdown_error'] = str(exc)
            if actor is not None:
                try:
                    actor.close()
                except Exception as exc:
                    manifest['actor_cleanup_error'] = str(exc)
            manifest['finished'] = finished
            manifest['acknowledged_simulation_steps'] = manifest['simulation_steps']
            capture_path = root / 'output/collections' / args.run_id / 'capture.json'
            manifest['recorded_simulation_steps'] = None
            if capture_path.is_file():
                try:
                    capture = json.loads(capture_path.read_text())
                    manifest['capture_complete'] = capture['complete']
                    manifest['capture_termination_reason'] = capture.get('termination_reason')
                    manifest['recorded_simulation_steps'] = capture['steps']
                    manifest['simulation_steps'] = capture['steps']
                except (ValueError, KeyError, OSError) as exc:
                    manifest['capture_metadata_error'] = str(exc)
            if manifest.get('simulator_returncode') not in (None, 0) or 'shutdown_error' in manifest:
                manifest['status'] = 'failed'
            manifest['wall_s'] = time.monotonic() - started
            manifest['simulation_time_s'] = manifest['simulation_steps'] / 20
            manifest['ended_at_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            manifest['activity'] = 'closed'
            manifest['new_recorded_suffix_steps'] = max(
                0, manifest['simulation_steps'] - manifest['replay_steps_completed'])
            try:
                record_milestones()
            except Exception as exc:
                manifest['score_segment_index_error'] = type(exc).__name__
            if args.until_full_score_or_feedback and stop_reason == 'full_score':
                gate.update(status='triggered', last_observed_raw_points=50,
                            acknowledged_steps=manifest['acknowledged_simulation_steps'])
            if gate['status'] == 'watching':
                gate['status'] = 'collector_ended_before_gate'
            gate['collector_status'] = manifest['status']
            dump(trace / 'review_gate.json', gate)
            dump(trace / 'attempt.json', manifest)
    if manifest.get('simulator_returncode') != 0:
        raise RuntimeError('collector did not exit successfully; inspect attempt record')


if __name__ == '__main__':
    main()
