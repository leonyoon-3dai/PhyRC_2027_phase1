"""Freeze eligible native endpoints for an independent start review."""
import argparse
from datetime import datetime, timezone
from functools import partial
import json
from pathlib import Path
import re

import h5py
import numpy as np

from participant.collection import atlas_forearm_draw as forearm, atlas_skills, named_actions
from participant.collection.codex_actor import SOL_MODEL

from participant.collection.checkpoint import verify_checkpoint
from participant.ops.atlas_evidence_hash import sha256
from participant.ops import atlas_branch_source as sources, atlas_restore_practice as practice
from participant.ops.atlas_overview_orbit import matching_projected_plan
from participant.ops.atlas_branch_campaign import (AUTONOMOUS_GUIDANCE_STARTS, R0_CONTINUOUS_LOWER_PAIR, R0_FASTER_ORBIT_PAIR,
                                                   R0_FORWARD_SLACKEN_RUN, R0_FORWARD_SLACKEN_SOURCE,
                                                   R0_LOWER_PAIR, R0_LOWER_RETRY, R0_LOWER_RETRY_RUN,
                                                   R0_ORBIT_UNTIL_FEEDBACK_SOURCES,
                                                   R0_REAR_ORBIT_RUN, R0_REAR_ORBIT_SOURCE, R0_RESUMED_ORBIT_SOURCES,
                                                   R0_CLOCKWISE_REAR_HELD_SOURCES,
                                                   R0_CLOCKWISE_REAR_RELEASE_SOURCES,
                                                   R1_BLUE_EDGE_VIEW_PHASE, R1_CLOCKWISE_YAW_SOURCES,
                                                   R1_CLOSE_APPROACH_SOURCES,
                                                   R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES,
                                                   R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES,
                                                   R1_CLOCKWISE_YAW_START_RETRY_SOURCES,
                                                   R1_CONTINUOUS_ARM_EXTENSION_PHASE, R1_CONTINUOUS_ARM_EXTENSION_SOURCES,
                                                   R1_CONTINUED_CLOCKWISE_YAW_SOURCES, R1_CONTINUED_OUTWARD_VIEW_SOURCES,
                                                   R1_FORWARD_LINE_SOURCES,
                                                   R1_FRONTAL_FACE_SOURCES,
                                                   R1_GRIPPER_AXIS_FORWARD_HELD_SOURCES,
                                                   R1_GRASP_AT_POSE_SOURCES,
                                                   R1_OPERATOR_GRASP_CONTINUATION_SOURCES,
                                                   R1_OPERATOR_CLOSE_SOURCES,
                                                   R1_OPERATOR_EXTEND_THEN_CLOSE_SOURCES,
                                                   R1_OUTWARD_UNTIL_FEEDBACK_SOURCES, R1_OUTWARD_VIEW_SOURCES,
                                                   R1_FACE_WEARER_AFTER_EXTENSION_SOURCES,
                                                   R1_FACE_WEARER_CONTINUATION_SOURCES,
                                                   R1_FACE_WEARER_LEFT_CLEARANCE_OVERRIDE_SOURCES,
                                                   R1_FACE_WEARER_LEFT_TERMINAL_SOURCES, R1_FACE_WEARER_SOURCES,
                                                   R1_HELD_EXTENSION_SOURCES,
                                                   R1_RELEASE_RETRACT_FACE_SOURCES,
                                                   R1_VERTICAL_YELLOW_GRASP_PHASE,
                                                   R1_WEARER_RIGHT_SOURCES,
                                                   REAR_ORBIT_PHASE, SHARED_FORWARD_HELD_SOURCES)


RUN = 'atlas-demo0037-a01'
STEP = 9
RELATIVE = Path('atlas-branches/selected/37-terminal-000009.json')
SLOT_SHA256 = '22aa8445d92ba6cd00a118c7ceac6aafc15fb360409e8ff71cc90f40f5a6125e'


# Only these explicitly selected historical endpoints may enter the campaign from a terminal receipt.
# Each tuple pins its local boundary, physical NPZ, and exact recorded parent descriptor.
PAIRED_SELECTIONS = {
    45: (43,'c84b24100e90993882d6ad4115971a72126b369fca36daff1deee8f932f7c53b',
         'atlas-branches/selected/37-terminal-000009.json','b42f4e33ebc54f33e984e4a7698825651512cbad789fa51b48a42a8d8bb5009b'),
    46: (42,'e46135475b7c936371d4cd685b07a0168fa12374e0f9e7afa1695813b9b8775f',
         'atlas-branches/reconstructed/35-terminal-000009/source.json','6ecab477ac2c188250ecb4a518eacb94c3bf801f603ea5bc05ff593e6c7961ec'),
}
SELECTION_PATHS = {37:RELATIVE,**{n:RELATIVE.parent/f'{n}-terminal-{row[0]:06d}.json' for n,row in PAIRED_SELECTIONS.items()}}
CONTINUITY_DIR=Path('atlas-branches/continuity')
CONTINUITY_RUN=re.compile(r'atlas-demo00(47|48)-a([0-9]{2,})')
AUTOMATIC_DESCRIPTOR=re.compile(r'(atlas-demo([0-9]{4,})-a01)-auto-for-([0-9]{4,})-a01')
AUTOMATIC_FIRST_DONOR=69
AUTOMATIC_TRANSITIONS=200
OPERATOR_CLOSE='operator-close.json'
TIMEOUT_SOURCE_RUN = 'atlas-demo0050-a01'
TIMEOUT_SOURCE_STEP = 32
TIMEOUT_TARGET_RUN = 'atlas-demo0052-a01'
TERMINAL_SELECTION = 'operator-select-terminal.json'
TIMEOUT_RETRY_RUN = 'atlas-demo0052-a02'
TIMEOUT_SELECTIONS = {
    TIMEOUT_TARGET_RUN: (TIMEOUT_SOURCE_RUN, TERMINAL_SELECTION),
    TIMEOUT_RETRY_RUN: ('atlas-demo0050-a01-for-0052-a02', 'operator-select-terminal-0052-a02.json'),
}
PLATEAU_SOURCE_RUN = 'atlas-demo0049-a01'
PLATEAU_SOURCE_STEP = 77
PLATEAU_TARGET_RUN = 'atlas-demo0051-a01'
PLATEAU_DESCRIPTOR = 'atlas-demo0049-a01-for-0051-a01'
PLATEAU_SELECTION = 'operator-select-terminal-0051-a01.json'
PLATEAU_PARENT = Path('atlas-branches/continuity/atlas-demo0047-a03.json')
STOP_SOURCE_RUN = 'atlas-demo0052-a02'
STOP_SOURCE_STEP = 4
STOP_TARGET_RUN = 'atlas-demo0054-a01'
STOP_DESCRIPTOR = 'atlas-demo0052-a02-for-0054-a01'
STOP_SELECTION = 'operator-select-terminal-0054-a01.json'
STOP_PARENT = CONTINUITY_DIR/(TIMEOUT_SELECTIONS[TIMEOUT_RETRY_RUN][0]+'.json')
ZERO_SOURCE_RUN = 'atlas-demo0054-a01'
ZERO_TARGET_RUN = 'atlas-demo0056-a01'
ZERO_DESCRIPTOR = 'atlas-demo0054-a01-for-0056-a01'
ZERO_SELECTION = 'operator-select-terminal-0056-a01.json'
ZERO_PARENT = CONTINUITY_DIR/(STOP_DESCRIPTOR+'.json')
REVIEWED_TIMEOUT_SOURCE = 'atlas-demo0051-a01'
REVIEWED_TIMEOUT_STEP = 11
REVIEWED_TIMEOUT_TARGET = 'atlas-demo0053-a01'
REVIEWED_TIMEOUT_DESCRIPTOR = 'atlas-demo0051-a01-for-0053-a01'
REVIEWED_TIMEOUT_SELECTION = 'operator-select-terminal-0053-a01.json'
REVIEWED_TIMEOUT_PARENT = CONTINUITY_DIR/(PLATEAU_DESCRIPTOR+'.json')
ACTOR_TIMEOUT = re.compile(r'ActorError: Codex inference timed out; no action returned(?:; container cleanup pending)?')
REVIEW_IMAGE_TIMEOUT = re.compile(r"TimeoutExpired: Command '\['docker', 'image', 'inspect', "
                                  r"'python:3\.12-slim@sha256:[0-9a-f]{64}'\]' timed out after 30 seconds")
ZERO_LEFT_TARGET = 'atlas-demo0055-a01'
ZERO_HANDOFFS = {
    ZERO_TARGET_RUN: (ZERO_SOURCE_RUN, 'right', ZERO_DESCRIPTOR, ZERO_SELECTION, ZERO_PARENT),
    ZERO_LEFT_TARGET: ('atlas-demo0053-a01', 'left', 'atlas-demo0053-a01-for-0055-a01',
                       'operator-select-terminal-0055-a01.json', CONTINUITY_DIR/(REVIEWED_TIMEOUT_DESCRIPTOR+'.json')),
    **{target:(profile['donor'],profile['lane'],Path(profile['path']).stem,
               f"operator-select-terminal-{target.removeprefix('atlas-demo')}.json",
               Path(AUTONOMOUS_GUIDANCE_STARTS[profile['donor']]['path']))
       for target,profile in (R1_CONTINUOUS_ARM_EXTENSION_SOURCES | R1_OPERATOR_GRASP_CONTINUATION_SOURCES
                              | R1_FACE_WEARER_LEFT_CLEARANCE_OVERRIDE_SOURCES).items()
       if profile.get('zero_motion_terminal')},
}
FINAL_SOURCE_RUN = 'atlas-demo0055-a01'
FINAL_TARGET_RUN = 'atlas-demo0057-a01'
FINAL_DESCRIPTOR = 'atlas-demo0055-a01-for-0057-a01'
FINAL_SELECTION = 'operator-select-terminal-0057-a01.json'
FINAL_PARENT = CONTINUITY_DIR/(ZERO_HANDOFFS[ZERO_LEFT_TARGET][2]+'.json')
FINAL_RIGHT_TARGET = 'atlas-demo0058-a01'
FINAL_NEXT_LEFT_TARGET = 'atlas-demo0059-a01'
FINAL_NEXT_RIGHT_TARGET = 'atlas-demo0060-a01'
# None selects the actual final acknowledged step, rather than a step requested in advance.
FINAL_HANDOFFS = {
    FINAL_TARGET_RUN: (FINAL_SOURCE_RUN, 55, FINAL_DESCRIPTOR, FINAL_SELECTION, FINAL_PARENT, None),
    FINAL_RIGHT_TARGET: ('atlas-demo0056-a01', 56, 'atlas-demo0056-a01-for-0058-a01',
                         'operator-select-terminal-0058-a01.json', CONTINUITY_DIR/(ZERO_DESCRIPTOR+'.json'), 12),
    FINAL_NEXT_LEFT_TARGET: ('atlas-demo0057-a01', 57, 'atlas-demo0057-a01-for-0059-a01',
                             'operator-select-terminal-0059-a01.json', CONTINUITY_DIR/(FINAL_DESCRIPTOR+'.json'), None),
    FINAL_NEXT_RIGHT_TARGET: ('atlas-demo0058-a01', 58, 'atlas-demo0058-a01-for-0060-a01',
                              'operator-select-terminal-0060-a01.json',
                              CONTINUITY_DIR/'atlas-demo0056-a01-for-0058-a01.json', 18),
    'atlas-demo0059-a03': ('atlas-demo0057-a01', 57, 'atlas-demo0057-a01-for-0059-a03',
                         'operator-select-terminal-0059-a03.json', CONTINUITY_DIR/(FINAL_DESCRIPTOR+'.json'), 29),
    'atlas-demo0060-a03': ('atlas-demo0058-a01', 58, 'atlas-demo0058-a01-for-0060-a03',
                         'operator-select-terminal-0060-a03.json',
                         CONTINUITY_DIR/'atlas-demo0056-a01-for-0058-a01.json', 18),
    'atlas-demo0059-a04': ('atlas-demo0057-a01', 57, 'atlas-demo0057-a01-for-0059-a04',
                         'operator-select-terminal-0059-a04.json', CONTINUITY_DIR/(FINAL_DESCRIPTOR+'.json'), 29),
    'atlas-demo0060-a04': ('atlas-demo0058-a01', 58, 'atlas-demo0058-a01-for-0060-a04',
                         'operator-select-terminal-0060-a04.json',
                         CONTINUITY_DIR/'atlas-demo0056-a01-for-0058-a01.json', 18),
    'atlas-demo0059-a05': ('atlas-demo0057-a01', 57, 'atlas-demo0057-a01-for-0059-a05',
                         'operator-select-terminal-0059-a05.json', CONTINUITY_DIR/(FINAL_DESCRIPTOR+'.json'), 29),
    'atlas-demo0060-a05': ('atlas-demo0058-a01', 58, 'atlas-demo0058-a01-for-0060-a05',
                         'operator-select-terminal-0060-a05.json',
                         CONTINUITY_DIR/'atlas-demo0056-a01-for-0058-a01.json', 18),
    'atlas-demo0061-a01': ('atlas-demo0059-a05', 59, 'atlas-demo0059-a05-for-0061-a01',
                         'operator-select-terminal-0061-a01.json',
                         CONTINUITY_DIR/'atlas-demo0057-a01-for-0059-a05.json', None),
    'atlas-demo0062-a01': ('atlas-demo0060-a05', 60, 'atlas-demo0060-a05-for-0062-a01',
                         'operator-select-terminal-0062-a01.json',
                         CONTINUITY_DIR/'atlas-demo0058-a01-for-0060-a05.json', None),
    'atlas-demo0063-a01': ('atlas-demo0061-a01', 61, 'atlas-demo0061-a01-for-0063-a01',
                         'operator-select-terminal-0063-a01.json',
                         CONTINUITY_DIR/'atlas-demo0059-a05-for-0061-a01.json', None),
    'atlas-demo0064-a01': ('atlas-demo0062-a01', 62, 'atlas-demo0062-a01-for-0064-a01',
                         'operator-select-terminal-0064-a01.json',
                         CONTINUITY_DIR/'atlas-demo0060-a05-for-0062-a01.json', None),
    'atlas-demo0065-a01': ('atlas-demo0063-a01', 63, 'atlas-demo0063-a01-for-0065-a01',
                         'operator-select-terminal-0065-a01.json',
                         CONTINUITY_DIR/'atlas-demo0061-a01-for-0063-a01.json', None),
    'atlas-demo0066-a01': ('atlas-demo0064-a01', 64, 'atlas-demo0064-a01-for-0066-a01',
                         'operator-select-terminal-0066-a01.json',
                         CONTINUITY_DIR/'atlas-demo0062-a01-for-0064-a01.json', None),
    'atlas-demo0065-a02': ('atlas-demo0063-a01', 63, 'atlas-demo0063-a01-for-0065-a02',
                         'operator-select-terminal-0065-a02.json',
                         CONTINUITY_DIR/'atlas-demo0061-a01-for-0063-a01.json', None),
    'atlas-demo0066-a02': ('atlas-demo0064-a01', 64, 'atlas-demo0064-a01-for-0066-a02',
                         'operator-select-terminal-0066-a02.json',
                         CONTINUITY_DIR/'atlas-demo0062-a01-for-0064-a01.json', None),
    'atlas-demo0067-a01': ('atlas-demo0065-a02', 65, 'atlas-demo0065-a02-for-0067-a01',
                         'operator-select-terminal-0067-a01.json',
                         CONTINUITY_DIR/'atlas-demo0063-a01-for-0065-a02.json', None),
    'atlas-demo0068-a01': ('atlas-demo0066-a02', 66, 'atlas-demo0066-a02-for-0068-a01',
                         'operator-select-terminal-0068-a01.json',
                         CONTINUITY_DIR/'atlas-demo0064-a01-for-0066-a02.json', None),
    'atlas-demo0067-a02': ('atlas-demo0065-a02', 65, 'atlas-demo0065-a02-for-0067-a02',
                         'operator-select-terminal-0067-a02.json',
                         CONTINUITY_DIR/'atlas-demo0063-a01-for-0065-a02.json', 100),
    'atlas-demo0068-a02': ('atlas-demo0066-a02', 66, 'atlas-demo0066-a02-for-0068-a02',
                         'operator-select-terminal-0068-a02.json',
                         CONTINUITY_DIR/'atlas-demo0064-a01-for-0066-a02.json', 100),
    'atlas-demo0069-a01': ('atlas-demo0067-a02', 67, 'atlas-demo0067-a02-for-0069-a01',
                         'operator-select-terminal-0069-a01.json',
                         CONTINUITY_DIR/'atlas-demo0065-a02-for-0067-a02.json', None),
    'atlas-demo0070-a01': ('atlas-demo0068-a02', 68, 'atlas-demo0068-a02-for-0070-a01',
                         'operator-select-terminal-0070-a01.json',
                         CONTINUITY_DIR/'atlas-demo0066-a02-for-0068-a02.json', None),
    'atlas-demo0075-a01': ('atlas-demo0073-a01', 73, 'atlas-demo0073-a01-for-0075-a01',
                         'operator-select-terminal-0075-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0069-a01-step-000100-for-0073-a01.json'), 4),
    'atlas-demo0076-a01': ('atlas-demo0074-a01', 74, 'atlas-demo0074-a01-for-0076-a01',
                         'operator-select-terminal-0076-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0070-a01-step-000100-for-0074-a01.json'), 4),
    'atlas-demo0077-a01': ('atlas-demo0075-a01', 75, 'atlas-demo0075-a01-for-0077-a01',
                         'operator-select-terminal-0077-a01.json',
                         CONTINUITY_DIR/'atlas-demo0073-a01-for-0075-a01.json', 78),
    'atlas-demo0078-a01': ('atlas-demo0076-a01', 76, 'atlas-demo0076-a01-for-0078-a01',
                         'operator-select-terminal-0078-a01.json',
                         CONTINUITY_DIR/'atlas-demo0074-a01-for-0076-a01.json', 36),
    'atlas-demo0078-a02': ('atlas-demo0076-a01', 76, 'atlas-demo0076-a01-for-0078-a02',
                         'operator-select-terminal-0078-a02.json',
                         CONTINUITY_DIR/'atlas-demo0074-a01-for-0076-a01.json', 36),
    'atlas-demo0081-a01': ('atlas-demo0079-a01', 79, 'atlas-demo0079-a01-for-0081-a01',
                         'operator-select-terminal-0081-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0069-a01-step-000100-for-0079-a01.json'), 4),
    'atlas-demo0082-a01': ('atlas-demo0080-a01', 80, 'atlas-demo0080-a01-for-0082-a01',
                         'operator-select-terminal-0082-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0070-a01-step-000100-for-0080-a01.json'), 4),
    'atlas-demo0089-a01': ('atlas-demo0087-a01', 87, 'atlas-demo0087-a01-for-0089-a01',
                         'operator-select-terminal-0089-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0085-a01-step-000150-for-0087-a01.json'), 250),
    'atlas-demo0090-a01': ('atlas-demo0088-a02', 88, 'atlas-demo0088-a02-for-0090-a01',
                         'operator-select-terminal-0090-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0086-a01-step-000150-for-0088-a02.json'), 197),
    'atlas-demo0091-a01': ('atlas-demo0089-a01', 89, 'atlas-demo0089-a01-for-0091-a01',
                         'operator-select-terminal-0091-a01.json',
                         CONTINUITY_DIR/'atlas-demo0087-a01-for-0089-a01.json', 8),
    'atlas-demo0092-a01': ('atlas-demo0090-a01', 90, 'atlas-demo0090-a01-for-0092-a01',
                         'operator-select-terminal-0092-a01.json',
                         CONTINUITY_DIR/'atlas-demo0088-a02-for-0090-a01.json', 8),
    'atlas-demo0093-a01': ('atlas-demo0091-a01', 91, 'atlas-demo0091-a01-for-0093-a01',
                         'operator-select-terminal-0093-a01.json',
                         CONTINUITY_DIR/'atlas-demo0089-a01-for-0091-a01.json', 4),
    'atlas-demo0094-a01': ('atlas-demo0092-a01', 92, 'atlas-demo0092-a01-for-0094-a01',
                         'operator-select-terminal-0094-a01.json',
                         CONTINUITY_DIR/'atlas-demo0090-a01-for-0092-a01.json', 4),
    'atlas-demo0095-a01': ('atlas-demo0091-a01', 91, 'atlas-demo0091-a01-for-0095-a01',
                         'operator-select-terminal-0095-a01.json',
                         CONTINUITY_DIR/'atlas-demo0089-a01-for-0091-a01.json', 4),
    'atlas-demo0096-a01': ('atlas-demo0092-a01', 92, 'atlas-demo0092-a01-for-0096-a01',
                         'operator-select-terminal-0096-a01.json',
                         CONTINUITY_DIR/'atlas-demo0090-a01-for-0092-a01.json', 4),
    'atlas-demo0095-a02': ('atlas-demo0095-a01', 95, 'atlas-demo0095-a01-for-0095-a02',
                         'operator-select-terminal-0095-a02.json',
                         CONTINUITY_DIR/'atlas-demo0091-a01-for-0095-a01.json', 8),
    'atlas-demo0096-a02': ('atlas-demo0096-a01', 96, 'atlas-demo0096-a01-for-0096-a02',
                         'operator-select-terminal-0096-a02.json',
                         CONTINUITY_DIR/'atlas-demo0092-a01-for-0096-a01.json', 44),
    'atlas-demo0097-a01': ('atlas-demo0091-a01', 91, 'atlas-demo0091-a01-for-0097-a01',
                         'operator-select-terminal-0097-a01.json',
                         CONTINUITY_DIR/'atlas-demo0089-a01-for-0091-a01.json', 4),
    'atlas-demo0097-a02': ('atlas-demo0097-a01', 97, 'atlas-demo0097-a01-for-0097-a02',
                         'operator-select-terminal-0097-a02.json',
                         CONTINUITY_DIR/'atlas-demo0091-a01-for-0097-a01.json', 336),
    'atlas-demo0098-a02': ('atlas-demo0098-a01', 98, 'atlas-demo0098-a01-for-0098-a02',
                         'operator-select-terminal-0098-a02.json',
                         Path('atlas-branches/review-slots/atlas-demo0096-a02-step-000076-for-0098-a01.json'), 366),
    'atlas-demo0101-a01': ('atlas-demo0097-a01', 97, 'atlas-demo0097-a01-for-0101-a01',
                         'operator-select-terminal-0101-a01.json',
                         CONTINUITY_DIR/'atlas-demo0091-a01-for-0097-a01.json', 336),
    'atlas-demo0102-a01': ('atlas-demo0098-a01', 98, 'atlas-demo0098-a01-for-0102-a01',
                         'operator-select-terminal-0102-a01.json',
                         Path('atlas-branches/review-slots/atlas-demo0096-a02-step-000076-for-0098-a01.json'), 366),
    'atlas-demo0101-a02': ('atlas-demo0101-a01', 101, 'atlas-demo0101-a01-for-0101-a02',
                         'operator-select-terminal-0101-a02.json',
                         CONTINUITY_DIR/'atlas-demo0097-a01-for-0101-a01.json', 80),
    'atlas-demo0102-a02': ('atlas-demo0102-a01', 102, 'atlas-demo0102-a01-for-0102-a02',
                         'operator-select-terminal-0102-a02.json',
                         CONTINUITY_DIR/'atlas-demo0098-a01-for-0102-a01.json', 82),
    'atlas-demo0103-a01': ('atlas-demo0101-a02', 101, 'atlas-demo0101-a02-for-0103-a01',
                         'operator-select-terminal-0103-a01.json',
                         CONTINUITY_DIR/'atlas-demo0101-a01-for-0101-a02.json', 160),
    'atlas-demo0104-a01': ('atlas-demo0102-a02', 102, 'atlas-demo0102-a02-for-0104-a01',
                         'operator-select-terminal-0104-a01.json',
                         CONTINUITY_DIR/'atlas-demo0102-a01-for-0102-a02.json', 158),
    **{
        target: (profile['donor'], int(profile['donor'].removeprefix('atlas-demo').split('-')[0]), Path(profile['path']).stem,
                 f"operator-select-terminal-{target.removeprefix('atlas-demo')}.json",
                 Path(AUTONOMOUS_GUIDANCE_STARTS[profile['donor']]['path']), profile['step'])
        for target,profile in (R0_LOWER_PAIR | {R0_LOWER_RETRY_RUN: R0_LOWER_RETRY} | R0_CONTINUOUS_LOWER_PAIR
                               | {R0_REAR_ORBIT_RUN: R0_REAR_ORBIT_SOURCE} | R0_RESUMED_ORBIT_SOURCES
                               | R0_FASTER_ORBIT_PAIR | {R0_FORWARD_SLACKEN_RUN:R0_FORWARD_SLACKEN_SOURCE}
                               | R0_ORBIT_UNTIL_FEEDBACK_SOURCES | R1_OUTWARD_VIEW_SOURCES
                               | R1_CONTINUED_OUTWARD_VIEW_SOURCES | R1_OUTWARD_UNTIL_FEEDBACK_SOURCES
                               | R1_FORWARD_LINE_SOURCES | R1_CLOCKWISE_YAW_SOURCES
                               | R1_CONTINUED_CLOCKWISE_YAW_SOURCES | R1_CLOCKWISE_YAW_START_RETRY_SOURCES
                               | R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES
                               | R1_CONTINUOUS_ARM_EXTENSION_SOURCES
                               | R1_GRASP_AT_POSE_SOURCES | R1_OPERATOR_CLOSE_SOURCES
                               | R1_OPERATOR_EXTEND_THEN_CLOSE_SOURCES
                               | R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES | R1_WEARER_RIGHT_SOURCES
                               | R1_FACE_WEARER_SOURCES | R1_FACE_WEARER_CONTINUATION_SOURCES
                               | R1_HELD_EXTENSION_SOURCES | R1_FACE_WEARER_AFTER_EXTENSION_SOURCES
                               | R1_FACE_WEARER_LEFT_TERMINAL_SOURCES | R1_GRIPPER_AXIS_FORWARD_HELD_SOURCES
                               | R1_RELEASE_RETRACT_FACE_SOURCES | R1_FRONTAL_FACE_SOURCES | R1_CLOSE_APPROACH_SOURCES
                               | R0_CLOCKWISE_REAR_HELD_SOURCES | R0_CLOCKWISE_REAR_RELEASE_SOURCES
                               | SHARED_FORWARD_HELD_SOURCES).items()
        if target not in ZERO_HANDOFFS and not profile.get('periodic_source')
    },
}
PENDING_RETREAT_TARGETS = frozenset(('atlas-demo0075-a01','atlas-demo0076-a01'))
PENDING_ORBIT_TARGETS = frozenset(('atlas-demo0077-a01','atlas-demo0078-a01','atlas-demo0078-a02'))
PENDING_CROWN_TARGETS = frozenset(('atlas-demo0081-a01','atlas-demo0082-a01'))
PENDING_REAR_TARGETS = frozenset(('atlas-demo0089-a01','atlas-demo0090-a01'))
PENDING_WRIST_TARGETS = frozenset(('atlas-demo0091-a01','atlas-demo0092-a01'))
PENDING_LOWER_TARGETS = frozenset(('atlas-demo0093-a01','atlas-demo0094-a01',
                                   'atlas-demo0095-a01','atlas-demo0096-a01','atlas-demo0097-a01'))
PENDING_GUIDANCE_TARGETS = frozenset(('atlas-demo0095-a02','atlas-demo0096-a02'))
PENDING_FIXED_BASE_TARGETS = frozenset(('atlas-demo0097-a02','atlas-demo0098-a02'))
PENDING_ORBIT_RESUME_TARGETS = frozenset(('atlas-demo0101-a01','atlas-demo0102-a01'))
PENDING_ORBIT_VIEW_TARGETS = frozenset(('atlas-demo0101-a02','atlas-demo0102-a02'))
PENDING_BLUE_REGRASP_TARGETS = frozenset(('atlas-demo0103-a01','atlas-demo0104-a01'))
REAR_ORBIT_TARGET = 'atlas-demo0097-a01'
REAR_ORBIT_PRIOR = CONTINUITY_DIR/'atlas-demo0091-a01-for-0095-a01.json'
REAR_ORBIT_PRIOR_SHA256 = 'fb66cc86654cf47da331dae896a6fd318b598589f6b91d31f40a8ffdb8a56c60'
REVIEWED_NO_PATH_REASONS = frozenset(('gripper_alignment_no_safe_path','gripper_alignment_declined',
                                     'independent_no_safe_path','mechanical_limit_no_alternative'))


def operator_close_request(folder):
    """Validate the local operator's request or ACK. The physical endpoint is checked separately."""
    path=folder/OPERATOR_CLOSE
    if not CONTINUITY_RUN.fullmatch(folder.name) or path.resolve()!=path:
        raise ValueError('Unexpected operator close request location')
    row=practice.read(path)
    def timestamp(key):
        value=datetime.fromisoformat(row[key])
        if value.tzinfo is None:
            raise ValueError('Operator close timestamp lacks timezone')
        return value
    start=row.get('request_step')
    if (row.get('schema')!='phyrc-atlas-operator-close-v1' or row.get('run_id')!=folder.name
            or not re.fullmatch('[0-9a-f]{32}',row.get('request_id','')) or row.get('status') not in ('requested','acknowledged')
            or type(start) is not int or start<0 or type(row.get('max_additional_actions')) is not int
            or row['max_additional_actions']!=1):
        raise ValueError('Invalid operator close request identity or action allowance')
    requested=timestamp('requested_utc')
    if row['status']=='acknowledged':
        step=row.get('target_step')
        if (timestamp('acknowledged_utc')<requested or type(step) is not int or step<start
                or not re.fullmatch('[0-9a-f]{64}',row.get('frame_sha256',''))):
            raise ValueError('Invalid operator close acknowledgement')
        if row.get('no_safe_final_action') is True:
            if step!=start or any(row.get(k) not in (None,start) for k in ('action_start_step','action_end_step')):
                raise ValueError('Operator unchanged boundary moved')
        elif (type(row.get('action_start_step')) is not int or type(row.get('action_end_step')) is not int
                or row['action_start_step']!=start or not start<row['action_end_step']<=step):
            raise ValueError('Operator close names a different physical interval')
    return row


def operator_boundary(request,report,terminal,actions,episode):
    """Match a single authorized action (or explicitly unchanged hold) to native suffix rows."""
    step=terminal['step']
    if (request['status']!='acknowledged' or request['target_step']!=step
            or request['frame_sha256']!=terminal['frame_sha256']
            or not np.all(episode['next_obs/gripper_close_command'][-1])):
        raise ValueError('Operator close does not match the captured terminal or closed grippers')
    if report.get('status')=='lost' or report.get('closure_reason') in ('draw_support_or_tension_lost','support_lost','unsafe_tension'):
        raise ValueError('Terminal has a recorded physical hazard')
    last=next((a for a in reversed(actions) if 'applied_action' in a and not a.get('held_without_motion')),{})
    final_review=last.get('independent_review') or {}
    if final_review.get('settled_step')!=step:
        final_review={}
    recent=final_review or report.get('last_review') or {}
    hold=report.get('plan_hold') or {}
    if (recent.get('contact_issue') in ('unsafe','slipped_wrist') or recent.get('source_anchor_lost') is True
            or any(s.get('tension_lost') is True for s in (recent.get('forearm_evidence') or {}).values())
            or (hold.get('outcome')=='blocked' and hold.get('step')==step)):
        raise ValueError('Terminal has a recorded physical hazard')
    start=request['request_step']
    after=[a for a in actions if 'applied_action' in a and a['action_end_step']>start]
    if request.get('no_safe_final_action') is True:
        if after:
            raise ValueError('Unexpected motion following explicit unchanged operator boundary')
    else:
        end=request['action_end_step']
        if (len(after)!=1 or after[0]!=last or last.get('start_step')!=start or last.get('action_end_step')!=end
                or last.get('settled_step',last.get('settle_ack_step',end))!=step
                or step-end>(10 if report.get('target')=='full_dressing_visual' else 2)):
            raise ValueError('No unique authorized final action and matching settle at the operator boundary')
        if not matches_native_settle(episode,last,start,end,step):
            raise ValueError('Operator action or neutral settle differs from native HDF5')
    return final_review


def matches_native_settle(episode, action, start, end, step, *, expected_grips=(True,True), allow_neutral=False):
    native=episode['actions']
    command=np.asarray(action['applied_action'],dtype=native.dtype)
    grips=np.asarray(episode['next_obs/gripper_close_command'][start:step]).reshape(-1,2)
    return (command.shape==(2,9) and np.isfinite(command).all() and (allow_neutral or np.any(command))
            and np.all(native[start:end]==command.reshape(18)) and not np.any(native[end:step])
            and len(grips)==step-start and np.all(grips==expected_grips))


def pending_retreat_boundary(report, actions, episode):
    """Check the two-transition G4 retreat before the pending cold support review."""
    source_check=report.get('source_check') or {}
    if (len(actions)!=2 or report.get('last_review') or source_check.get('verdict')!='retained'
            or not supported_boundary(source_check,episode['obs/gripper_close_command'][0])):
        raise ValueError('Pending retreat lacks its independently retained start and exact action history')
    moved,declined=actions
    command=np.zeros((2,9),dtype=np.float32)
    command[1,1]=.06  # robot_1 base_left
    motion,stop=moved.get('decision',{}),declined.get('decision',{})
    checks=report.get('clearance_checks')
    clearance=moved.get('clearance_check') or {}
    retreat=clearance.get('signed_outward_travel_mm')
    if ([moved.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]!=[0,2,4,2]
            or moved.get('phase')!='base_retreat' or moved.get('held_without_motion') or moved.get('independent_review')
            or motion.get('worker')!=1 or motion.get('purpose')!='move'
            or motion.get('support')!='both' or motion.get('route')!='clear'
            or not np.array_equal(np.asarray(moved.get('applied_action'),dtype=np.float32),command)
            or not matches_native_settle(episode,moved,0,2,4)
            or checks!=[clearance,declined.get('clearance_check')] or clearance.get('outcome')!='settled'
            or clearance.get('settled_step')!=4 or clearance.get('grippers_after')!=[True,True]
            or type(retreat) not in (float,int) or not np.isfinite(retreat) or retreat<.2):
        raise ValueError('Pending retreat differs from its bounded outward native action and closed-grip settle')
    if (declined.get('start_step')!=4 or declined.get('phase')!='release'
            or not declined.get('held_without_motion') or declined['held_without_motion']!=report.get('closure_evidence')
            or any(key in declined for key in ('applied_action','action_end_step','settled_step','independent_review'))
            or stop.get('purpose')!='stop' or stop.get('worker')!=1
            or stop.get('support')!='both' or stop.get('route')!='unclear'):
        raise ValueError('Pending retreat must end with the original no-motion release decline')


def pending_orbit_boundary(report, actions, episode):
    """Check the whole closed G4 orbit before the pending cold support review."""
    from participant.ops.atlas_neck_dressing import _observed_orbit
    from participant.ops.atlas_overview_orbit import evaluate_orbit_motion

    source_check=report.get('source_check') or {}
    geometry=report.get('left_shoulder_orbit_geometry') or {}
    total=report['acknowledged_steps']
    moves={36:9,78:20}.get(total)
    if (moves is None or len(actions)!=moves+1 or report.get('left_shoulder_moves')!=moves
            or source_check.get('verdict')!='retained'
            or not supported_boundary(source_check,episode['obs/gripper_close_command'][0])
            or report.get('clearance_checks')!=[action.get('clearance_check') for action in actions]):
        raise ValueError('Pending orbit lacks its reviewed start and exact clockwise action history')

    required_views={'overview','robot_1_head','robot_0_wrist'}
    start=0
    latest_review=None
    for action in actions[:-1]:
        end,step=action.get('action_end_step'),action.get('settled_step')
        decision=action.get('decision',{})
        clearance=action.get('clearance_check') or {}
        command=np.asarray(action.get('applied_action'),dtype=np.float32)
        if (type(end) is not int or type(step) is not int or not 1<=end-start<=2 or step!=end+2 or step>total
                or action.get('start_step')!=start or action.get('neutral_steps')!=2 or decision.get('steps')!=end-start
                or action.get('phase')!='left_shoulder_orbit' or action.get('held_without_motion')
                or decision.get('purpose')!='move' or decision.get('worker')!=1
                or decision.get('support')!='both' or decision.get('route')!='clear' or decision.get('landmark') is not True
                or not required_views<=set(decision.get('views',[]))
                or not np.array_equal(np.asarray(named_actions.pack(decision.get('action')),dtype=np.float32),command)
                or command.shape!=(2,9) or np.count_nonzero(command)!=1 or not 0<command[1,1]<=.1200001
                or not matches_native_settle(episode,action,start,end,step)
                or clearance.get('outcome')!='settled' or clearance.get('settled_step')!=step
                or clearance.get('grippers_after')!=[True,True]):
            raise ValueError('Pending orbit differs from its bounded native clockwise action or closed-grip settle')
        before=dict(base_pose_world=episode['obs/base_pose_world'][start].reshape(2,7))
        after=dict(base_pose_world=episode['next_obs/base_pose_world'][step-1].reshape(2,7))
        evaluate_orbit_motion(geometry,before,1,command)
        observed=_observed_orbit(geometry,before,after)
        if (observed['clockwise_travel_mm']<.2 or observed['radial_change_mm']<-.2
                or any(clearance.get(k)!=v for k,v in observed.items())):
            raise ValueError('Pending orbit measurement differs from the recorded public base poses')
        review=action.get('independent_review')
        if step==50:
            if (not review or review.get('settled_step')!=step or review.get('start_step')!=start
                    or review.get('action_end_step')!=end or review.get('route')!='clear'
                    or review.get('source_anchor_lost') is not False
                    or not supported_boundary(review,episode['next_obs/gripper_close_command'][step-1])):
                raise ValueError('Pending orbit lost support at its independently reviewed boundary')
            latest_review=review
        elif review:
            raise ValueError('Pending orbit contains an unexpected independent review')
        start=step
    if start!=total or report.get('last_review')!=latest_review:
        raise ValueError('Pending orbit report differs from its native terminal or earlier independent review')

    declined=actions[-1]
    stop=declined.get('decision',{})
    if (declined.get('start_step')!=total or declined.get('phase')!='left_shoulder_orbit'
            or not declined.get('held_without_motion') or declined['held_without_motion']!=report.get('closure_evidence')
            or any(key in declined for key in ('applied_action','action_end_step','settled_step','independent_review'))
            or stop.get('purpose')!='stop' or stop.get('worker')!=1 or stop.get('support')!='both'
            or stop.get('route')!='unclear' or not required_views<=set(stop.get('views',[]))
            or np.any(named_actions.pack(stop.get('action')))):
        raise ValueError('Pending orbit must end with the original no-motion clearance decline')
    return dict(source_orbit_geometry=geometry,
                source_orbit_command=dict(axis='base_left',sign=1))


def pending_crown_handoff_boundary(report, actions, episode):
    """Verify the native R0 lift while R1 opened and retreated before the cold anchor review."""
    from participant.ops.atlas_neck_dressing import _outward_unit

    source_check=report.get('source_check') or {}
    if (len(actions)!=2 or report.get('last_review') or source_check.get('verdict')!='retained'
            or not supported_boundary(source_check,episode['obs/gripper_close_command'][0])
            or report.get('clearance_checks')!=[action.get('clearance_check') for action in actions]):
        raise ValueError('Pending R0 lead requires the stable original start and exact handoff history')
    moved,declined=actions
    motion,stop=moved.get('decision',{}),declined.get('decision',{})
    clearance=moved.get('clearance_check') or {}
    command=np.zeros((2,9),dtype=np.float32)
    command[0,3]=.12  # robot_0 lift
    command[1,1],command[1,8]=.12,-1  # robot_1 base_left and gripper open
    required_views={'overview','robot_0_head','robot_1_head','robot_0_wrist','robot_1_wrist'}
    if ([moved.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]!=[0,2,4,2]
            or moved.get('phase')!='r0_release_lift' or moved.get('held_without_motion') or moved.get('independent_review')
            or motion.get('worker')!=0 or motion.get('purpose')!='handoff' or motion.get('steps')!=2
            or motion.get('support')!='both' or motion.get('route')!='clear'
            or not required_views<=set(motion.get('views',[]))
            or not np.array_equal(np.asarray(named_actions.pack(motion.get('action')),dtype=np.float32),command)
            or not np.array_equal(np.asarray(moved.get('applied_action'),dtype=np.float32),command)
            or not matches_native_settle(episode,moved,0,2,4,expected_grips=(True,False))
            or clearance!=report.get('crown_handoff_motion') or clearance.get('outcome')!='settled'
            or clearance.get('settled_step')!=4 or clearance.get('grippers_after')!=[True,False]):
        raise ValueError('Pending R0 lead differs from the native synchronized handoff and one-anchor settle')
    before=np.asarray(episode['obs/base_pose_world'][0],dtype=float).reshape(2,7)
    after=np.asarray(episode['next_obs/base_pose_world'][3],dtype=float).reshape(2,7)
    grasp_before=np.asarray(episode['obs/grasp_pose_base'][0],dtype=float).reshape(2,7)
    grasp_after=np.asarray(episode['next_obs/grasp_pose_base'][3],dtype=float).reshape(2,7)
    retreat=1000*float((after[1,:2]-before[1,:2]) @ _outward_unit(before,1))
    lift=1000*atlas_skills.measured_motion(dict(base_pose_world=before,grasp_pose_base=grasp_before),
                                         dict(base_pose_world=after,grasp_pose_base=grasp_after))['grasp_pose_base'][0][2]
    if (not np.isfinite([retreat,lift]).all() or min(retreat,lift)<.2
            or clearance.get('signed_outward_travel_mm')!=round(retreat,3)
            or clearance.get('r0_pad_lift_mm')!=round(lift,3)):
        raise ValueError('Pending R0 lead travel differs from the recorded public robot poses')
    if (declined.get('start_step')!=4 or declined.get('phase')!='crown'
            or not declined.get('held_without_motion') or declined['held_without_motion']!=report.get('closure_evidence')
            or any(key in declined for key in ('applied_action','action_end_step','settled_step','independent_review'))
            or stop.get('purpose')!='stop' or stop.get('worker')!=0 or stop.get('support')!='anchor_only'
            or stop.get('route')!='unclear' or 'robot_0_wrist' not in stop.get('views',[])
            or np.any(named_actions.pack(stop.get('action')))):
        raise ValueError('Pending R0 lead must end with the original no-motion crown decline')
    return dict(r0_crown_continue=True,anchor_robot=0)


def pending_rear_terminal_boundary(report, actions, episode):
    """Verify one-anchor native motion without promoting the unfinished terminal review."""
    from participant.ops.atlas_neck_dressing import _measured_rear_motion

    total=report['acknowledged_steps']
    moves={250:65,197:51}.get(total)
    source_check=report.get('source_check') or {}
    geometry=report.get('r0_rear_geometry') or {}
    center=np.asarray(geometry.get('center_world_xy'),dtype=float)
    rear=np.asarray(geometry.get('rear_world_xy'),dtype=float)
    if (moves is None or len(actions)!=moves or report.get('decision_count')!=moves
            or source_check.get('verdict')!='anchor_retained' or source_check.get('anchor_robot')!=0
            or source_check.get('anchor_retained') is not True or source_check.get('verified_support') is not False
            or 'robot_0_wrist' not in source_check.get('views',[]) or not source_check.get('evidence')
            or report.get('clearance_checks')!=[action.get('clearance_check') for action in actions]
            or center.shape!=(2,) or rear.shape!=(2,) or not np.isfinite([center,rear]).all()
            or not .10<=np.linalg.norm(rear-center)<=1.2):
        raise ValueError('Pending rear terminal lacks its original anchor, motion history or public geometry')
    grips=(True,False)
    phase='r0_guide_over_rear'
    pose_keys=('base_pose_world','grasp_pose_base')
    geometry_views={'overview','robot_0_head','robot_1_head'}
    start=0
    latest_review=None
    for action in actions:
        end,step=action.get('action_end_step'),action.get('settled_step')
        command=np.asarray(action.get('applied_action'),dtype=np.float32)
        move=action.get('decision') or {}
        check=action.get('clearance_check') or {}
        if (type(end) is not int or type(step) is not int or not 1<=end-start<=2 or step!=end+2 or step>total
                or action.get('start_step')!=start or action.get('neutral_steps')!=2 or move.get('steps')!=end-start
                or action.get('phase')!=phase or action.get('held_without_motion')
                or move.get('purpose')!='move' or move.get('worker')!=0 or move.get('route')!='clear'
                or move.get('support')!='anchor_only' or not move.get('evidence')
                or 'robot_0_wrist' not in move.get('views',[]) or not geometry_views & set(move.get('views',[]))
                or command.shape!=(2,9) or np.any(command[0,2:]) or np.any(command[1])
                or not 0<np.linalg.norm(command[0,:2])<=.1200001
                or not np.array_equal(np.asarray(named_actions.pack(move.get('action')),dtype=np.float32),command)
                or not matches_native_settle(episode,action,start,end,step,expected_grips=grips)
                or not np.array_equal(np.asarray(episode['obs/gripper_close_command'][start]).ravel(),grips)
                or check.get('outcome')!='settled' or check.get('settled_step')!=step
                or check.get('grippers_after')!=list(grips)):
            raise ValueError('Pending rear terminal differs from the native R0-only motion and one-anchor settle')
        before={key:episode['obs/'+key][start].reshape(2,7) for key in pose_keys}
        after={key:episode['next_obs/'+key][step-1].reshape(2,7) for key in pose_keys}
        measured=_measured_rear_motion(report,before,after)
        if (measured['rear_gain_mm']<.15 or measured['radial_change_mm']<-.25
                or any(check.get(key)!=value for key,value in measured.items())):
            raise ValueError('Pending rear terminal travel differs from the recorded public robot poses')
        review=action.get('independent_review')
        if step%50==0 and step<total:
            if (not review or (review.get('start_step'),review.get('action_end_step'),review.get('settled_step'))!=(start,end,step)
                    or review.get('review_kind')!='neck_dressing' or review.get('anchor_retained') is not True
                    or review.get('verified_support') is not False or review.get('source_anchor_lost') is not False
                    or review.get('contact_issue')!='stable' or review.get('route')!='clear'
                    or 'robot_0_wrist' not in review.get('views',[]) or not geometry_views & set(review.get('views',[]))
                    or not review.get('evidence')):
                raise ValueError('Pending rear terminal lost its prior independent R0 anchor evidence')
            latest_review=review
        elif review:
            raise ValueError('Pending rear terminal contains an unexpected independent review')
        start=step
    last=actions[-1]
    if (start!=total or last.get('start_step')!=total-3 or last.get('clearance_check')!=report.get('last_r0_rear_motion')
            or latest_review!=report.get('last_review')):
        raise ValueError('Pending rear terminal differs from its final settle or most recent independent review')
    if total==250:
        slot=last.get('review_slot') or {}
        if (slot.get('step')!=total or slot not in report.get('review_slots',[])
                or slot.get('slot_sha256')!=report['terminal_slot']['sha256']):
            raise ValueError('Pending final review lacks its registered 250-transition checkpoint')
    return dict(r0_crown_continue=True,r0_wrist_probe=True,anchor_robot=0,
                source_r0_rear_geometry=dict(center_world_xy=center.tolist(),rear_world_xy=rear.tolist()))


def pending_wrist_terminal_boundary(report, actions, episode):
    """Check the two wrist probes and the operator-held one-anchor endpoint."""
    source_check=report.get('source_check') or {}
    hold=report.get('plan_hold') or {}
    history=report.get('plan_hold_history') or []
    geometry_views={'overview','robot_0_head','robot_1_head'}
    if (len(actions)!=4 or report.get('decision_count')!=4 or report.get('last_review')
            or source_check.get('verdict')!='anchor_retained' or source_check.get('anchor_robot')!=0
            or source_check.get('anchor_retained') is not True or source_check.get('verified_support') is not False
            or 'robot_0_wrist' not in source_check.get('views',[]) or not source_check.get('evidence')
            or report.get('clearance_checks')!=[action.get('clearance_check') for action in actions]
            or len(history)!=1 or (history[0].get('step'),history[0].get('outcome'),history[0].get('wake_reason'))
            !=(4,'continue','new_feedback') or history[0].get('hold_id')!='plan-000004-0001'
            or not history[0].get('feedback_ids')
            or (hold.get('step'),hold.get('status'),hold.get('outcome'))!=(8,'released','drained')
            or hold.get('hold_id')!='plan-000008-0002'):
        raise ValueError('Pending wrist terminal lacks its original anchor and exact controlled holds')
    grips=(True,False)
    for start,axis,amount in ((0,'wrist_yaw',-.04),(4,'wrist_pitch',.04)):
        index=start//2
        moved,paused=actions[index:index+2]
        end,step=start+2,start+4
        move,stop=moved.get('decision') or {},paused.get('decision') or {}
        check,stopped=moved.get('clearance_check') or {},paused.get('clearance_check') or {}
        command=np.zeros((2,9),dtype=np.float32)
        command[0,named_actions.CHANNELS.index(axis)]=amount
        if (moved.get('phase')!='r0_wrist_probe' or moved.get('held_without_motion') or moved.get('independent_review')
                or [moved.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]!=[start,end,step,2]
                or move.get('purpose')!='adjust' or move.get('worker')!=0 or move.get('steps')!=2
                or move.get('route')!='clear' or move.get('support')!='anchor_only'
                or 'robot_0_wrist' not in move.get('views',[]) or not geometry_views & set(move.get('views',[]))
                or not np.array_equal(np.asarray(named_actions.pack(move.get('action')),dtype=np.float32),command)
                or not np.array_equal(np.asarray(moved.get('applied_action'),dtype=np.float32),command)
                or not np.array_equal(np.asarray(episode['obs/gripper_close_command'][start]).ravel(),grips)
                or not matches_native_settle(episode,moved,start,end,step,expected_grips=grips)
                or check.get('outcome')!='settled' or check.get('settled_step')!=step
                or check.get('grippers_after')!=list(grips)):
            raise ValueError('Pending wrist terminal differs from the native yaw or pitch and one-anchor settle')
        if (paused.get('phase')!='r0_wrist_probe_check' or paused.get('start_step')!=step
                or not paused.get('held_without_motion') or paused.get('held_without_motion')!=stop.get('evidence')
                or any(key in paused for key in ('applied_action','action_end_step','settled_step','independent_review'))
                or stop.get('purpose')!='stop' or stop.get('worker')!=0 or stop.get('support')!='anchor_only'
                or stop.get('route')!='clear' or 'robot_0_wrist' not in stop.get('views',[])
                or stopped.get('outcome')!='held' or stopped.get('grippers_closed')!=list(grips)
                or np.any(named_actions.pack(stop.get('action')))):
            raise ValueError('Pending wrist terminal requires a no-motion hold after both wrist pulses')
    if (report.get('wrist_probe_motion')!=actions[-2]['clearance_check']
            or hold.get('evidence')!=actions[-1]['held_without_motion']):
        raise ValueError('Pending wrist terminal differs from its exact final held observation')
    return dict(r0_crown_continue=True,r0_arm_lower=True,anchor_robot=0)


def pending_lower_terminal_boundary(report, actions, episode):
    """Verify the lowered native pose and the actor's settled R0 camera check."""
    from participant.ops.atlas_neck_dressing import _r0_world_pad

    source_check=report.get('source_check') or {}
    if (len(actions)!=2 or report.get('decision_count')!=2 or report.get('last_review')
            or report.get('review_slots')!=[]
            or source_check.get('verdict')!='anchor_retained' or source_check.get('anchor_robot')!=0
            or source_check.get('anchor_retained') is not True or source_check.get('verified_support') is not False
            or 'robot_0_wrist' not in source_check.get('views',[]) or not source_check.get('evidence')
            or report.get('clearance_checks')!=[action.get('clearance_check') for action in actions]):
        raise ValueError('Pending arm-lower terminal lacks the restored R0 anchor and exact action history')
    moved,confirmed=actions
    move,confirm=moved.get('decision') or {},confirmed.get('decision') or {}
    motion,check=moved.get('clearance_check') or {},confirmed.get('clearance_check') or {}
    grips=(True,False)
    command=np.zeros((2,9),dtype=np.float32)
    lift=named_actions.CHANNELS.index('lift')
    command[0,lift]=-.02
    if (moved.get('phase')!='r0_arm_lower' or moved.get('held_without_motion') or moved.get('independent_review')
            or [moved.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]!=[0,2,4,2]
            or not np.array_equal(np.asarray(named_actions.pack(move.get('action')),dtype=np.float32),command)
            or not np.array_equal(np.asarray(moved.get('applied_action'),dtype=np.float32),command)
            or not np.array_equal(np.asarray(episode['obs/gripper_close_command'][0]).ravel(),grips)
            or not matches_native_settle(episode,moved,0,2,4,expected_grips=grips)
            or report.get('arm_lower_motion')!=motion or motion.get('outcome')!='settled'
            or motion.get('settled_step')!=4 or motion.get('settled_frame')!='frames/000004.jpg'
            or motion.get('grippers_after')!=list(grips) or motion.get('lift_command')!=float(command[0,lift])):
        raise ValueError('Pending arm-lower terminal differs from its native single lift and one-anchor settle')
    pose_keys=('base_pose_world','grasp_pose_base','joint_position')
    before={key:episode['obs/'+key][0] for key in pose_keys}
    after={key:episode['next_obs/'+key][3] for key in pose_keys}
    pad_drop=(_r0_world_pad(after)-_r0_world_pad(before))*1000
    lift_drop=float(after['joint_position'].reshape(2,13)[0,3]-before['joint_position'].reshape(2,13)[0,3])*1000
    if (not np.isfinite([*pad_drop,lift_drop]).all() or max(pad_drop[2],lift_drop)>=0
            or motion.get('r0_pad_change_world_mm')!=pad_drop.round(3).tolist()
            or motion.get('r0_lift_change_mm')!=round(lift_drop,3)):
        raise ValueError('Pending arm-lower terminal pad and lift drop differ from the public native poses')
    for decision,clearance,phase,purpose,step in ((move,motion,'r0_arm_lower','adjust',0),
                                                   (confirm,check,'r0_arm_lower_check','advance',4)):
        views=decision.get('views') or []
        evidence=decision.get('evidence')
        if (decision.get('worker')!=0 or decision.get('steps')!=2 or decision.get('purpose')!=purpose
                or decision.get('route')!='clear' or decision.get('support')!='anchor_only'
                or not {'overview','robot_0_wrist'}<=set(views) or not evidence
                or clearance.get('robot')!=0 or clearance.get('phase')!=phase or clearance.get('step')!=step
                or clearance.get('frame')!=f'frames/{step:06d}.jpg' or clearance.get('route')!='clear'
                or clearance.get('grippers_closed')!=list(grips) or clearance.get('views')!=views
                or clearance.get('evidence')!=evidence):
            raise ValueError('Pending arm-lower terminal lacks clearance and R0 anchor camera evidence')
    if (confirmed.get('phase')!='r0_arm_lower_check' or confirmed.get('start_step')!=4
            or confirmed.get('confirmed_without_motion')!=confirm['evidence']
            or any(key in confirmed for key in ('applied_action','action_end_step','settled_step','independent_review'))
            or np.any(named_actions.pack(confirm.get('action')))
            or report.get('arm_lower_review')!=dict(step=4,views=confirm['views'],evidence=confirm['evidence'],
                                                    resumed_phase='r0_guide_over_rear')):
        raise ValueError('Pending arm-lower terminal lacks its exact no-motion endpoint camera check')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0)


def pending_guidance_terminal_boundary(report, actions, episode):
    """Bind an in-place continuation to its native action sequence and R0-only grip."""
    from participant.ops import atlas_neck_dressing as neck, atlas_r1_side_view as side

    grips=(True,False)
    total=report['acknowledged_steps']
    source_check=report.get('source_check') or {}
    view_first=report['run_id']=='atlas-demo0096-a01'
    final_phase=neck.GUIDE_TURN if view_first else neck.ARM_LOWER
    phases=(neck.GUIDE_APPROACH,neck.GUIDE_TURN,neck.ARM_LOWER,*side.PHASES)
    if (not 8<=total<=50 or report.get('decision_count')!=len(actions)
            or report.get('r1_view_before_r0_approach') is not (True if view_first else None)
            or report.get('r0_verified_approach') is not (None if view_first else True)
            or report.get('working_phase')!=final_phase
            or source_check.get('verdict')!='anchor_retained' or source_check.get('anchor_robot')!=0
            or source_check.get('anchor_retained') is not True or source_check.get('verified_support') is not False
            or 'robot_0_wrist' not in source_check.get('views',[]) or not source_check.get('evidence')
            or report.get('clearance_checks')!=[action.get('clearance_check') for action in actions]
            or not np.all(np.asarray(episode['obs/gripper_close_command']).reshape(-1,2)==grips)):
        raise ValueError('Pending guidance requires the original R0-only support and exact native record')
    start=0
    park=None
    last_review=None
    last_motion=None
    side_motions={}
    geometry=report['r0_rear_geometry']
    side_report=dict(r1_side_view_geometry=geometry,r1_side_view_motion=side_motions)
    pose_keys=(('base_pose_world',7),('grasp_pose_base',7),('joint_position',13),('gripper_close_command',1))
    for index,item in enumerate(actions):
        phase=item.get('phase')
        decision=item.get('decision') or {}
        check=item.get('clearance_check') or {}
        worker=int(phase in side.PHASES)
        if (item.get('index')!=index or item.get('start_step')!=start or phase not in phases
                or worker and (not view_first or park)
                or decision.get('worker')!=worker or check.get('robot')!=worker
                or check.get('phase')!=phase or check.get('step')!=start
                or check.get('frame')!=f'frames/{start:06d}.jpg' or check.get('grippers_closed')!=list(grips)):
            raise ValueError('Pending guidance actions do not join on their exact native boundaries')
        if 'applied_action' not in item:
            if phase==neck.ARM_LOWER:
                if (view_first or index!=len(actions)-1 or start!=total
                        or check.get('outcome') is not None or decision.get('purpose')!='adjust'):
                    raise ValueError('Pending guidance must preserve the final planned, undispatched lowering')
                neck._checked_wrist_probe(decision,phase,list(grips),2)
            if item.get('confirmed_without_motion') and phase==side.YAW and decision.get('purpose')=='park':
                target=decision.get('head_target') or {}
                if (np.any(named_actions.pack(decision.get('action'))) or check.get('outcome')!='confirmed'
                        or target.get('usable') is not True or not 72<=target.get('u',-1)<=184
                        or not 16<=target.get('v',-1)<=239 or decision.get('route')!='clear'
                        or decision.get('support')!='anchor_only' or not side.REQUIRED_VIEWS<=set(decision.get('views',[]))
                        or item['confirmed_without_motion']!=decision.get('evidence')):
                    raise ValueError('Pending guidance lacks the confirmed R1 park evidence')
                park=dict(step=start,views=decision['views'],evidence=decision['evidence'])
            if any(key in item for key in ('action_end_step','settled_step','independent_review')):
                raise ValueError('Pending guidance has an unrecorded native action')
            continue
        end,step=item.get('action_end_step'),item.get('settled_step')
        command=np.asarray(item['applied_action'],dtype=np.float32)
        views=decision.get('views') or []
        if (type(end) is not int or not 1<=end-start<=2 or step!=end+2 or step>total
                or item.get('neutral_steps')!=2 or end-start!=decision.get('steps')
                or not np.array_equal(np.asarray(named_actions.pack(decision.get('action')),dtype=np.float32),command)
                or not matches_native_settle(episode,item,start,end,step,expected_grips=grips)
                or decision.get('route')!='clear' or decision.get('support')!='anchor_only'
                or not {'overview','robot_0_wrist'}<=set(views) or len(set(views)&neck.GEOMETRY_VIEWS)<2
                or not decision.get('evidence') or check.get('views')!=views
                or check.get('evidence')!=decision['evidence'] or check.get('route')!='clear'
                or check.get('outcome')!='settled' or check.get('settled_step')!=step
                or check.get('settled_frame')!=f'frames/{step:06d}.jpg' or check.get('grippers_after')!=list(grips)):
            raise ValueError('Pending guidance differs from the applied commands, cameras or exact settle')
        before={key:episode['obs/'+key][start].reshape(2,width) for key,width in pose_keys}
        after={key:episode['next_obs/'+key][step-1].reshape(2,width) for key,width in pose_keys}
        if worker:
            expected,planned=side.checked_plan(side_report,decision,before,phase,list(grips),end-start)
            if not matching_projected_plan(planned,check.get('planned_r1_side_view')) or not np.array_equal(command,expected):
                raise ValueError('Pending guidance R1 viewpoint motion differs from its checked plan')
            measured=side.measure_motion(side_report,before,after,phase,planned)
            side_motions[phase]=check
        elif phase in (neck.GUIDE_APPROACH,neck.GUIDE_TURN):
            if view_first and park is None:
                raise ValueError('Pending guidance moved R0 before the verified R1 camera park')
            expected=neck._checked_r0_guidance(report,decision,before,phase,list(grips),end-start)
            if not np.array_equal(command,expected):
                raise ValueError('Pending guidance R0 motion differs from its checked plan')
            measured=neck._measure_r0_guidance(report,phase,before,after)
        else:
            raise ValueError('Pending guidance includes an unexpected physical phase')
        if any(check.get(key)!=value for key,value in measured.items()):
            raise ValueError('Pending guidance travel differs from the recorded public robot poses')
        if not worker:
            last_motion=dict(phase=phase,step=step,**measured)
        if review:=item.get('independent_review'):
            if (review.get('settled_step')!=step or review.get('anchor_retained') is not True
                    or review.get('source_anchor_lost') is not False or review.get('contact_issue')=='unsafe'):
                raise ValueError('Pending guidance contains an unsafe or mismatched independent review')
            last_review=review
        start=step
    if (start!=total or last_motion is None or actions[-1]['phase']!=final_phase or park!=report.get('r1_parked')
            or last_review!=report.get('last_review')):
        raise ValueError('Pending guidance endpoint differs from its final native motion or review')
    if (last_motion['phase']!=neck.GUIDE_TURN or last_motion.get('verified_direction') is not False
            or last_motion.get('r0_pad_rear_gain_mm',0)>=-.15 or command[0,2]<=0):
        raise ValueError('Pending guidance does not record the original rear turn that moved forward')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=total,source_guidance_phase=neck.GUIDE_TURN if view_first else neck.GUIDE_LOWER,
                source_guidance_motion=last_motion,source_r1_parked=park,
                **({'source_r0_resume_turn_sign':-1} if view_first else {}))


def pending_fixed_base_boundary(report, actions, episode):
    """Validate the measured orbit and any recorded R1 viewpoint changes."""
    from participant.ops import atlas_gate_practice as gates, atlas_neck_dressing as neck

    total=report['acknowledged_steps']
    run=report['run_id']
    view_offsets={'atlas-demo0101-a02':80,'atlas-demo0102-a02':82}
    viewed_orbit=run in view_offsets
    offset=view_offsets.get(run,0)
    continued_orbit=run in ('atlas-demo0101-a01','atlas-demo0102-a01') or viewed_orbit
    inherited_settle=run in ('atlas-demo0102-a01','atlas-demo0102-a02')
    unsettled=run in ('atlas-demo0098-a01','atlas-demo0102-a01')
    geometry=report['r0_rear_geometry']
    source=report.get('source_check') or {}
    grips=(True,False)
    native=np.asarray(episode['actions'])
    if (report.get('r0_autonomous_review') is not True or report.get('display_step_offset')!=offset
            or report.get('source_guidance_phase')!=neck.GUIDE_ORBIT or report.get('review_every_transitions')!=40
            or viewed_orbit and (report.get('source_r1_orbit_view') is not True or total+offset!=240)
            or source.get('verdict')!='anchor_retained' or source.get('anchor_robot')!=0
            or source.get('anchor_retained') is not True or source.get('verified_support') is not False
            or 'robot_0_wrist' not in source.get('views',[]) or not source.get('evidence')
            or not actions or len(actions)!=report.get('decision_count') or native.shape!=(total,18)
            or any(not np.all(np.asarray(episode[f'{group}/gripper_close_command']).reshape(-1,2)==grips)
                   for group in ('obs','next_obs'))):
        raise ValueError('Fixed-base continuation requires the original orbit and continuous R0-only grip')
    start=0
    last_review=None
    last_motion=None
    reviewed_slots=[]
    view=report.get('r1_orbit_view') or {}
    parked=report.get('r1_parked') or {}
    last_view=None
    view_turns=view_shifts=0
    view_yaw=view_distance=0.
    if viewed_orbit and (view.get('status')!='parked' or type(parked.get('step')) is not int
                         or not 0<parked['step']<=total or parked['step']!=view.get('parked_step')
                         or not parked.get('evidence') or parked['evidence']!=view.get('park_reason')):
        raise ValueError('Regrasp continuation requires the original parked R1 camera pose')
    keys=('base_pose_world','grasp_pose_base')
    for index,item in enumerate(actions):
        decision=item.get('decision') or {}
        active=decision.get('steps')
        phase=item.get('phase')
        viewing=viewed_orbit and phase in neck.R1_ORBIT_PHASES
        if (item.get('index')!=index or item.get('start_step')!=start or decision.get('worker')!=int(viewing)
                or decision.get('command_basis')!='bounded_public_geometry' or not decision.get('evidence')
                or type(active) is not int or not 1<=active<=20):
            raise ValueError('Fixed-base continuation has inconsistent orbit action boundaries')
        if inherited_settle and index==0 and (phase!=neck.GUIDE_SETTLE or active!=2):
            raise ValueError('The previous unsettled orbit requires its original two initial neutral transitions')
        end=start+active
        step=item.get('settled_step')
        if 'applied_action' not in item:
            if (index!=len(actions)-1 or phase!=neck.GUIDE_ORBIT or decision.get('purpose')!='move' or active!=2
                    or any(key in item for key in ('action_end_step','neutral_steps','settled_step','measured_motion','independent_review'))
                    or total!=(end if unsettled else start)):
                raise ValueError('Fixed-base continuation has an unexpected final orbit action')
            if unsettled:
                before={key:episode['obs/'+key][start].reshape(2,7) for key in keys}
                after={key:episode['next_obs/'+key][end-1].reshape(2,7) for key in keys}
                if inherited_settle:
                    expected=neck._clockwise_rear_action(geometry,before,alternate=False,outward_correction=False)
                else:
                    expected=neck._clockwise_rear_action(geometry,before,alternate=True)
                if not np.all(native[start:end]==expected.reshape(18)):
                    raise ValueError('Fixed-base continuation has a different native final orbit pulse')
                motion=neck._measured_clockwise_rear(report,before,after)
                last_motion=dict(phase=phase,step=end,settled=False,**motion)
                start=end
            break
        if viewing:
            expected_active=gates.batched_draw_steps(40-(start+offset)%40,2)
            if (decision.get('purpose')!='move' or active!=expected_active or item.get('action_end_step')!=end
                    or step!=end+2 or step>parked['step'] or item.get('neutral_steps')!=2
                    or not matches_native_settle(episode,item,start,end,step,expected_grips=grips)):
                raise ValueError('R1 viewpoint change lacks its native parked-base and one-anchor boundary')
            widths=(*((key,7) for key in keys),('joint_position',13),('gripper_close_command',1))
            before={key:episode['obs/'+key][start].reshape(2,width) for key,width in widths}
            after={key:episode['next_obs/'+key][step-1].reshape(2,width) for key,width in widths}
            command,plan=neck._r1_view_action(geometry,before,phase,active,2.86)
            measured=neck._measure_r1_orbit_view(geometry,before,after,phase,plan)
            if (not np.array_equal(np.asarray(item['applied_action'],dtype=np.float32),command)
                    or not matching_projected_plan(plan,item.get('r1_orbit_view_plan'))
                    or measured!=item.get('measured_motion')):
                raise ValueError('R1 viewpoint command or camera pose differs from native observations')
            last_view=dict(measured,phase=phase,settled_step=step)
            if phase==neck.R1_ORBIT_TRANSLATE:
                view_shifts+=1
                view_distance=round(view_distance+measured['clockwise_travel_mm'],3)
            else:
                view_turns+=1
                view_yaw=round(view_yaw+abs(measured['r1_yaw_deg']),3)
        elif phase==neck.GUIDE_ORBIT:
            motion=item.get('measured_motion') or {}
            alternate=motion.get('alternate_tangent')
            outward=motion.get('outward_correction') if continued_orbit else False
            expected_active=gates.batched_draw_steps(40-(start+offset)%40,2) if continued_orbit else 2
            if (decision.get('purpose')!='move' or active!=expected_active or item.get('action_end_step')!=end
                    or step!=end+2 or step>total or item.get('neutral_steps')!=2
                    or type(alternate) is not bool or type(outward) is not bool
                    or not matches_native_settle(episode,item,start,end,step,expected_grips=grips)):
                raise ValueError('Fixed-base continuation lacks its exact orbit pulse and neutral settle')
            before={key:episode['obs/'+key][start].reshape(2,7) for key in keys}
            after={key:episode['next_obs/'+key][step-1].reshape(2,7) for key in keys}
            expected=neck._clockwise_rear_action(geometry,before,alternate=alternate,outward_correction=outward)
            measured=dict(neck._measured_clockwise_rear(report,before,after),alternate_tangent=alternate)
            if continued_orbit:
                measured['outward_correction']=outward
            if (not np.array_equal(np.asarray(item['applied_action'],dtype=np.float32),expected)
                    or motion!=measured):
                raise ValueError('Fixed-base continuation orbit command or displacement differs from native observations')
            last_motion=dict(phase=phase,step=step,settled=True,**motion)
        elif (phase!=neck.GUIDE_SETTLE or decision.get('purpose')!='settle' or step!=end or step>total
              or item.get('action_end_step')!=end or item.get('neutral_steps')!=active
              or np.any(np.asarray(item['applied_action'])) or np.any(native[start:step])):
            raise ValueError('Fixed-base continuation has an unexpected non-orbit motion')
        if inherited_settle and index==0:
            before={key:episode['obs/'+key][start].reshape(2,7) for key in keys}
            after={key:episode['next_obs/'+key][step-1].reshape(2,7) for key in keys}
            drift=neck._fixed_base_drift(before,after)
            if item.get('measured_motion')!=drift or report.get('orbit_initial_settle')!=dict(step=step,**drift):
                raise ValueError('The original neutral settling record does not match native poses')
        review=item.get('independent_review')
        if (step+offset)%40==0:
            views=set((review or {}).get('views',[]))
            slot=item.get('review_slot') or {}
            span_start=last_review['settled_step'] if last_review else 0
            if (not review or review.get('review_kind')!='neck_dressing' or review.get('review_span')!=[span_start,step]
                    or (review.get('start_step'),review.get('action_end_step'),review.get('settled_step'))!=(start,end,step)
                    or review.get('anchor_retained') is not True or review.get('verified_support') is not False
                    or review.get('source_anchor_lost') is not False or review.get('contact_issue') not in ('stable','uncertain')
                    or not {'overview','robot_0_wrist','robot_1_wrist'}<=views or not review.get('evidence')
                    or slot.get('step')!=step):
                raise ValueError('Fixed-base continuation lost the original independent R0 support review')
            reviewed_slots.append(slot)
            last_review=review
        elif review:
            raise ValueError('Fixed-base continuation has an unexpected review boundary')
        start=step
    if (start!=total or not last_motion or last_motion['step']!=total or not last_review
            or last_review!=report.get('last_review') or reviewed_slots!=report.get('review_slots')):
        raise ValueError('Fixed-base continuation does not match its exact final native endpoint')
    result=dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=total,source_guidance_phase='r0_fixed_base_rear_arm',
                source_guidance_motion=last_motion,source_terminal_action_unsettled=unsettled,
                source_last_reviewed_step=last_review['settled_step'])
    if viewed_orbit:
        if (not last_view or view_shifts!=view.get('translation_attempts') or view_turns!=view.get('yaw_attempts')
                or view_distance!=view.get('clockwise_travel_mm') or view_yaw!=view.get('total_yaw_deg')
                or last_view!=view.get('last_motion') or last_view['heading_error_deg']!=view.get('heading_error_deg')
                or last_review['settled_step']!=total or last_review.get('fabric_slack')!='slack'
                or last_review.get('r1_head_view')!=view.get('last_reviewed_view')):
            raise ValueError('Regrasp continuation differs from its original independently reviewed parked view')
        result.update(source_r1_parked=parked,source_r1_view=view)
    return result


def supported_boundary(review,grips):
    grips=np.asarray(grips)
    return (grips.size==2 and np.all(grips==True) and review.get('verified_support') is True
            and review.get('contact_issue') in ('stable','occluded_lip')
            and all(forearm.supported(edge,set(review.get('views',()))) and edge.get('retained_after_settle') is True
                    for edge in ((review.get('forearm_evidence') or {}).get(side,{}) for side in forearm.SIDES)))


def pending_hem_lower_boundary(report, actions, episode):
    """Validate the last independent R0 anchor and the neutral tail to the terminal."""
    step = report['acknowledged_steps']
    cadence = report['review_every_transitions']
    review_step = step - step % cadence
    review = report['last_review']
    interval = next((item for item in reversed(actions) if item.get('settled_step') == review_step), {})
    start = interval.get('start_step', -1)
    grips = np.asarray(episode['next_obs/gripper_close_command'][start:step]).reshape(-1, 2)
    if (not 0 <= start < review_step <= step or actions[-1].get('settled_step') != step
            or interval.get('independent_review') != review or review.get('settled_step') != review_step
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('review_kind') != 'neck_dressing' or review.get('model') != SOL_MODEL
            or review.get('effort') != 'ultra' or not {'overview','robot_0_wrist'} <= set(review.get('views', ()))
            or np.any(episode['actions'][start:step]) or not np.all(grips == [True, False])):
        raise ValueError('The terminal must retain the independently reviewed R0 anchor through its neutral tail')
    return dict(r0_crown_continue=True, r0_approach_and_lower=True, r0_autonomous_review=True, anchor_robot=0,
                display_step_offset=0, source_initial_r0_lower=True, source_display_step=step,
                source_guidance_phase=report['source_guidance_phase'], source_last_reviewed_step=review_step,
                source_r0_rear_geometry=report['r0_rear_geometry'])


def checked_initial_lower(report, actions, episode, *, require_clear):
    first = actions[0] if isinstance(actions,list) and actions else {}
    review = report.get('initial_r0_lower_review') or {}
    motion = report.get('arm_lower_motion') or {}
    expected=np.zeros((2,9),dtype=np.float32)
    expected[0,3]=-.04
    native=episode['actions'][:4].reshape(-1,2,9)
    grips=episode['next_obs/gripper_close_command'][:4].reshape(-1,2)
    if (len(native)!=4 or first.get('phase')!='r0_arm_lower'
            or (first.get('start_step'),first.get('action_end_step'),first.get('neutral_steps'),first.get('settled_step'))!=(0,2,2,4)
            or not np.array_equal(np.asarray(first.get('applied_action'),dtype=np.float32),expected)
            or not np.all(native[:2]==expected) or np.any(native[2:]) or not np.all(grips==[True,False])
            or motion.get('settled_step')!=4 or not (motion.get('r0_lift_change_mm',0)<0)
            or first.get('independent_review')!=review or review.get('settled_step')!=4
            or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('contact_issue') in ('unsafe','slipped_wrist')
            or review.get('route') not in (('clear',) if require_clear else ('clear','unclear'))):
        raise ValueError('The first four transitions do not prove the recorded R0 descent and retained grip')


def pending_continuous_lower_boundary(report, actions, episode):
    checked_initial_lower(report,actions,episode,require_clear=False)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=0,source_display_step=4,source_guidance_phase=report['source_guidance_phase'],
                source_r0_rear_geometry=report['r0_rear_geometry'])


def pending_rear_orbit_after_lower_boundary(report, actions, episode):
    """Pin the acknowledged descent terminal while requiring a fresh orbit-source review."""
    source=R0_REAR_ORBIT_SOURCE
    step=source['step']
    review=report.get('last_review') or {}
    feedback=report.get('operator_plan_feedback') or {}
    native=episode['actions'][:].reshape(-1,2,9)
    grips=episode['next_obs/gripper_close_command'][:].reshape(-1,2)
    if (len(native)!=step or not np.all(grips==[True,False]) or not np.all(native[:,1]==0)
            or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra' or review.get('settled_step')!=40
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('route') not in ('clear','unclear') or review.get('contact_issue') in ('unsafe','slipped_wrist')
            or not {'overview','robot_0_wrist'} <= set(review.get('views',()))
            or type(feedback.get('step')) is not int or not 40<=feedback['step']<=step
            or feedback.get('observation')!=report.get('closure_evidence')
            or not re.fullmatch('[0-9a-f]{64}',feedback.get('id',''))
            or not re.fullmatch('[0-9a-f]{64}',feedback.get('frame_sha256',''))
            or any(item.get('phase')!='r0_arm_lower' for item in actions)
            or not any(item.get('independent_review')==review and item.get('settled_step')==40 for item in actions)):
        raise ValueError('The R0 orbit requires the verified descent capture and retained R0 support')
    prior=0
    for item in actions:
        start,end,settled=(item[field] for field in ('start_step','action_end_step','settled_step'))
        command=np.asarray(item['applied_action'],dtype=np.float32)
        if (start!=prior or not start<end<settled<=step or command.shape!=(2,9)
                or np.count_nonzero(command)!=1 or not -.04<=command[0,3]<0
                or not np.all(native[start:end]==command) or np.any(native[end:settled])):
            raise ValueError('The historical descent action or settled boundary differs')
        prior=settled
    if prior!=step:
        raise ValueError('The historical descent stopped at a different boundary')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=0,source_display_step=step,source_guidance_phase=REAR_ORBIT_PHASE,
                source_last_reviewed_step=40,source_orbit_dress_over_head=True)


def checked_orbit_speed_boundary(report, actions, episode=None):
    """Check the native 400-transition settled R0 anchor before changing pace."""
    from participant.ops import atlas_branch

    profile=next(item for item in R0_FASTER_ORBIT_PAIR.values() if item['donor']==report['run_id'])
    step=profile['step']
    slots=[item for item in report['review_slots'] if item.get('step')==step]
    at_boundary=[item for item in actions if item.get('settled_step')==step and 'applied_action' in item]
    if len(slots)!=1 or slots[0].get('slot_sha256')!=profile['slot_sha256'] or len(at_boundary)!=1:
        raise ValueError('Missing the approved physical 400-transition orbit checkpoint')
    slot,item=slots[0],at_boundary[0]
    review=item.get('independent_review') or {}
    motion=item.get('measured_motion') or {}
    command=np.asarray(item.get('applied_action'))
    start,end=item.get('start_step'),item.get('action_end_step')
    if (item.get('review_slot')!=slot or type(start) is not int or type(end) is not int
            or not 0<=start<end<step or item.get('phase')!=REAR_ORBIT_PHASE
            or command.shape!=(2,9) or not np.isclose(np.linalg.norm(command[0,:2]),.05,rtol=0,atol=1e-6)
            or np.any(command[0,2:]) or np.any(command[1])
            or motion.get('alternate_tangent') is not True or motion.get('verified_direction') is not True
            or review.get('review_kind')!='neck_dressing' or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
            or review.get('settled_step')!=step or review.get('review_span')!=[step-40,step]
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('route') not in ('clear','unclear') or review.get('contact_issue') in ('unsafe','slipped_wrist')
            or not {'overview','robot_0_wrist'} <= set(review.get('views',()))):
        raise ValueError('The first 400-transition orbit checkpoint lacks its retained R0 anchor review')
    atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slot)
    if episode is not None and (not np.all(episode['next_obs/gripper_close_command'][start:step].reshape(-1,2)==[True,False])
                                or not matches_native_settle(episode,item,start,end,step,expected_grips=(True,False))):
        raise ValueError('The 400-transition orbit checkpoint differs from its native action and settling')
    return slot,item


def pending_faster_orbit_boundary(report, actions, episode):
    slot,item=checked_orbit_speed_boundary(report,actions,episode)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=0,source_display_step=slot['step'],source_guidance_phase=REAR_ORBIT_PHASE,
                source_last_reviewed_step=slot['step'],source_orbit_dress_over_head=True,source_orbit_speed_scale=1.10,
                source_guidance_motion=dict(item['measured_motion'],phase=item['phase'],step=slot['step'],settled=True))


def pending_resumed_orbit_boundary(report, actions, episode):
    from participant.ops import atlas_branch

    profile=next(source for source in R0_RESUMED_ORBIT_SOURCES.values() if source['donor']==report['run_id'])
    step=profile['step']
    slots=[slot for slot in report['review_slots'] if slot.get('step')==step]
    item=actions[-1]
    review=item.get('independent_review') or {}
    feedback=report.get('operator_plan_feedback') or {}
    expected=np.zeros((2,9),dtype=np.float32)
    expected[0,4]=-.02
    if (len(slots)!=1 or slots[0].get('slot_sha256')!=profile['slot_sha256']
            or report.get('last_review')!=review or item.get('review_slot')!=slots[0]
            or item.get('phase')!='r0_retract_toward_rear'
            or (item.get('start_step'),item.get('action_end_step'),item.get('settled_step'))!=(step-4,step-2,step)
            or not np.array_equal(np.asarray(item.get('applied_action'),dtype=np.float32),expected)
            or not matches_native_settle(episode,item,step-4,step-2,step,expected_grips=(True,False))
            or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
            or review.get('review_span')!=[step-40,step] or review.get('settled_step')!=step
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('route') not in ('clear','unclear') or review.get('contact_issue') in ('unsafe','slipped_wrist')
            or not {'overview','robot_0_wrist'} <= set(review.get('views',()))
            or feedback.get('step')!=step or feedback.get('frame_sha256')!=slots[0]['frame_sha256']
            or feedback.get('observation')!=report.get('closure_evidence')
            or not re.fullmatch('[0-9a-f]{64}',feedback.get('id',''))):
        raise ValueError('The resumed orbit requires the exact reviewed and operator-closed retraction terminal')
    atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slots[0])
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=0,source_display_step=step,source_guidance_phase=REAR_ORBIT_PHASE,
                source_last_reviewed_step=step,source_orbit_dress_over_head=True,source_orbit_speed_scale=1.10)


def pending_forward_slacken_boundary(report, actions, episode):
    """Keep the closed orbit endpoint and require a cold review of the inherited grip."""
    from participant.ops import atlas_branch

    step=R0_FORWARD_SLACKEN_SOURCE['step']
    review_step=step-step%40
    reviewed=next((item for item in actions if item.get('settled_step')==review_step),{})
    review=reviewed.get('independent_review') or {}
    slots=[slot for slot in report.get('review_slots',[]) if slot.get('step')==review_step]
    if (len(slots)!=1 or reviewed.get('review_slot')!=slots[0] or review!=report.get('last_review')
            or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
            or review.get('review_span')!=[review_step-40,review_step] or review.get('settled_step')!=review_step
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('route') not in ('clear','unclear') or review.get('contact_issue') not in ('stable','uncertain')):
        raise ValueError('The forward relief source needs the last retained-anchor orbit review')
    atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slots[0])
    grips=(True,False)
    pulses=[item for item in actions if item.get('start_step',-1)>=review_step-4]
    if [item['start_step'] for item in pulses]!=list(range(review_step-4,step,4)):
        raise ValueError('The selected terminal has an unexpected orbit pulse history')
    for item in pulses[:-1]:
        start=item['start_step']
        command=np.asarray(item.get('applied_action'),dtype=np.float32)
        if (item.get('phase')!=REAR_ORBIT_PHASE or item.get('action_end_step')!=start+2
                or item.get('settled_step')!=start+4 or command.shape!=(2,9)
                or not np.isclose(np.linalg.norm(command[0,:2]),.055,rtol=0,atol=1e-6)
                or np.any(command[0,2:]) or np.any(command[1])
                or not matches_native_settle(episode,item,start,start+2,start+4,expected_grips=grips)):
            raise ValueError('The selected terminal lacks its original bounded R0 orbit pulses')
    last=pulses[-1]
    tail=episode['actions'][last['start_step']:step]
    if (last.get('phase')!=REAR_ORBIT_PHASE or any(k in last for k in ('applied_action','settled_step'))
            or tail.shape!=(2,18) or not np.array_equal(tail[0],tail[1])
            or not np.isclose(np.linalg.norm(tail[0,:2]),.055,rtol=0,atol=1e-6) or np.any(tail[:,2:])
            or not np.array_equal(tail,episode['next_obs/previous_action'][step-2:step])
            or not np.all(episode['next_obs/gripper_close_command'][step-2:step]==grips)):
        raise ValueError('The selected endpoint differs from the two final native R0 actions')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=0,source_display_step=step,source_guidance_phase=REAR_ORBIT_PHASE,
                source_last_reviewed_step=review_step,source_orbit_dress_over_head=True,source_forward_slacken=True,
                source_terminal_action_unsettled=True)


def pending_orbit_after_forward_boundary(report, actions, episode):
    """Require the final native forward pulse and its retained-anchor review."""
    from participant.ops import atlas_branch

    profile=next(source for source in R0_ORBIT_UNTIL_FEEDBACK_SOURCES.values() if source['donor']==report['run_id'])
    step=profile['step']
    slot,=report['review_slots']
    item=actions[-1]
    review=item.get('independent_review') or {}
    expected=np.zeros((2,9),dtype=np.float32)
    expected[0,0]=.035
    if (slot.get('step')!=step or slot.get('slot_sha256')!=profile['slot_sha256']
            or item.get('review_slot')!=slot or report.get('last_review')!=review
            or item.get('phase')!='r0_forward_slacken'
            or (item.get('start_step'),item.get('action_end_step'),item.get('settled_step'))!=(step-4,step-2,step)
            or not np.array_equal(np.asarray(item.get('applied_action'),dtype=np.float32),expected)
            or not matches_native_settle(episode,item,step-4,step-2,step,expected_grips=(True,False))
            or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
            or review.get('review_span')!=[0,step] or review.get('settled_step')!=step
            or review.get('anchor_retained') is not True or review.get('source_anchor_lost') is not False
            or review.get('route') not in ('clear','unclear') or review.get('contact_issue') not in ('stable','uncertain')
            or not {'overview','robot_0_wrist'}<=set(review.get('views',()))):
        raise ValueError('Clockwise overhead continuation requires the exact settled forward terminal with the original R0 grip')
    atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slot)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                display_step_offset=0,source_display_step=step,source_guidance_phase=REAR_ORBIT_PHASE,
                source_last_reviewed_step=step,source_orbit_dress_over_head=True,source_orbit_speed_scale=1.10,
                source_orbit_until_feedback=True)


def pending_r1_outward_view_boundary(report, actions, episode):
    """Verify the held endpoint, its open-R1 native travel and the nearest anchor review."""
    from participant.ops import atlas_branch, atlas_r1_left_arm_view as view, atlas_r1_hem_regrasp as hem

    run=report['run_id']
    folder=practice.OUT/'atlas-continuations'/run
    step=report['acknowledged_steps']
    cadence=report['review_every_transitions']
    hold=report.get('plan_hold') or {}
    feedback=report.get('operator_plan_feedback') or {}
    held_feedback=hold.get('operator_feedback') or []
    continued=report.get('source_r1_outward_view_only') is True
    until_feedback=any(profile['donor']==run for profile in R1_OUTWARD_UNTIL_FEEDBACK_SOURCES.values())
    forward_line=any(profile['donor']==run for profile in R1_FORWARD_LINE_SOURCES.values())
    clockwise_yaw=any(profile['donor']==run for profile in R1_CLOCKWISE_YAW_SOURCES.values())
    yaw_continuation=any(profile['donor']==run for profile in R1_CONTINUED_CLOCKWISE_YAW_SOURCES.values())
    continuous_source=forward_line or clockwise_yaw or yaw_continuation
    forward_donor=report.get('source_r1_forward_line') is True
    direct_note=continuous_source and ('step' in feedback or 'frame_sha256' in feedback)
    if continued and not continuous_source:
        review_step,pulse_start=step,0
        review=report.get('r1_blue_edge_review') or {}
        position=report.get('r1_blue_edge_position') or {}
        if (step>=cadence or report['review_slots']
                or not until_feedback and (review.get('route')!='clear' or position.get('ready_for_operator') is not True)
                or position.get('step')!=step
                or position.get('evidence')!=review.get('evidence') or hold.get('cause')!=review.get('evidence')):
            raise ValueError('The outward shifts require their final independent gap review')
    else:
        last_review=report.get('last_review') or {}
        review_step=last_review.get('settled_step') if continuous_source else step-step%cadence
        if type(review_step) is not int or not 0<review_step<=step or review_step%cadence:
            raise ValueError('The outward continuation must preserve a completed periodic review')
        pulse_start=0 if continuous_source else review_step-4
        slots=[slot for slot in report['review_slots'] if slot.get('step')==review_step]
        reviewed=next((item for item in actions if item.get('settled_step')==review_step),{})
        review=reviewed.get('independent_review') or {}
        if (len(slots)!=1 or reviewed.get('review_slot')!=slots[0] or report.get('last_review')!=review
                or review.get('review_kind')!=R1_BLUE_EDGE_VIEW_PHASE or review.get('settled_step')!=review_step
                or review.get('review_span')!=[review_step-cadence,review_step]
                or step==review_step and (report['terminal_slot']['sha256']!=slots[0]['slot_sha256']
                                          or (feedback if direct_note else hold).get('frame_sha256')!=slots[0]['frame_sha256'])):
            raise ValueError('The outward continuation requires the last retained-anchor periodic review')
        atlas_branch.review_slot_members(practice.OUT,run,report['source_group'],slots[0])
    frame_sha256=sha256(folder/'frames'/f'{step:06d}.jpg')
    if direct_note:
        frame_bound=feedback.get('step')==step and feedback.get('frame_sha256')==frame_sha256
    else:
        frame_bound=(hold.get('status')=='released' and hold.get('outcome')=='continue' and hold.get('step')==step
                     and hold.get('frame_sha256')==frame_sha256 and bool(held_feedback)
                     and held_feedback[-1]==feedback and hold.get('evidence')==report.get('closure_evidence'))
    if (review.get('model')!=SOL_MODEL or review.get('effort')!='ultra' or not review.get('evidence')
            or review.get('support')!='anchor_only' or review.get('anchor_retained') is not True
            or review.get('route') not in ('clear','unclear') or set(review.get('views',[]))!=view.REQUIRED_VIEWS
            or not frame_bound or not re.fullmatch('[0-9a-f]{64}',feedback.get('id',''))
            or feedback.get('observation')!=report.get('closure_evidence')):
        raise ValueError('The outward continuation requires the exact held terminal and retained-anchor review')
    pulses=[item for item in actions if item.get('start_step',-1)>=pulse_start]
    if [item.get('start_step') for item in pulses]!=list(range(pulse_start,step,4)):
        raise ValueError('The outward terminal must follow whole settled R1 base shifts')
    geometry=report['r0_rear_geometry']
    scales=practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    shapes=dict(base_pose_world=(2,7),grasp_pose_base=(2,7),joint_position=(2,13),
                fingertip_position_base=(2,2,3),gripper_close_command=(2,1))
    tracking=None
    if forward_donor:
        origin={field:episode['obs/'+field][0].reshape(shape) for field,shape in shapes.items()}
        tracking=view.forward_line_start(geometry,origin)
    yaw_tracking=view.clockwise_yaw_start(dict(base_pose_world=episode['obs/base_pose_world'][0])) if yaw_continuation else None
    motion_phase=view.CLOCKWISE_YAW if yaw_continuation else view.FORWARD_LINE if forward_donor else view.TRANSLATE
    outward_travel=0.
    initial_plan=report.get('r1_blue_edge_plan') or {}
    for item in pulses:
        start=item['start_step']
        end,settled=start+2,start+4
        before={field:episode['obs/'+field][start].reshape(shape) for field,shape in shapes.items()}
        after={field:episode['next_obs/'+field][settled-1].reshape(shape) for field,shape in shapes.items()}
        if yaw_continuation:
            command,plan=view._clockwise_yaw_candidate(geometry,before,2,scales['BASE_ANGULAR_RATE'])
            plan['motion_phase']=motion_phase
        elif continued:
            command,plan=view.blue_tip_action(geometry,before,initial_plan,scales,2,outward_view_only=True,
                                              outward_until_feedback=continuous_source,forward_line=tracking)
        else:
            command,plan=view.motion_candidate(geometry,before,view.TRANSLATE,2,linear_rate=scales['BASE_LINEAR_RATE'],
                                               angular_rate=scales['BASE_ANGULAR_RATE'],translation_speed=.11)
            plan['motion_phase']=view.TRANSLATE
        if yaw_continuation or forward_donor:
            moved={field:episode['next_obs/'+field][end-1].reshape(shape) for field,shape in shapes.items()}
        if yaw_continuation:
            motion=view.measure_clockwise_yaw(geometry,before,moved,after,plan,yaw_tracking)
        elif forward_donor:
            motion=view.measure_forward_line(geometry,before,moved,after,plan,tracking)
        else:
            motion=view.measure(geometry,before,after,motion_phase,plan)
        drift=1000*float(np.linalg.norm(hem._world_pad(after,0)-hem._world_pad(before,0)))
        motion['r0_pad_world_drift_mm']=round(drift,3)
        if continued and not yaw_continuation:
            start_clearance=view._clearance(geometry,before)
            separation_increased=all(motion['measured_clearance'][key]>start_clearance[key] for key in
                                     ('grasp_wearer_m','fingertip_wearer_m','fingertip_r0_m'))
            motion['outward_separation_increased']=separation_increased
            if not separation_increased or motion['radial_change_mm']<=0.:
                raise ValueError('The native shifted pose did not increase clearance')
            outward_travel+=motion['r1_base_translation_mm']
        final_yaw_cap=(yaw_continuation and settled==step
                       and motion['peak_center_slip_mm']>view.CLOCKWISE_YAW_CENTER_LIMIT_MM
                       and motion['r1_yaw_deg']<-.05 and motion['r1_base_translation_mm']<3.
                       and motion['radial_change_mm']>=-1. and max(motion['r0_base_drift_mm'],motion['r0_pad_drift_mm'])<5.
                       and view._clear(view._clearance(geometry,moved)) and view._clear(view._clearance(geometry,after)))
        if (item.get('phase')!=motion_phase or (item.get('action_end_step'),item.get('settled_step'))!=(end,settled)
                or item.get('model')!=SOL_MODEL or item.get('effort')!='ultra'
                or not matching_projected_plan(dict(worker=1,steps=2,**plan),item.get('decision'))
                or not np.array_equal(np.asarray(item.get('applied_action'),dtype=np.float32),command)
                or not matches_native_settle(episode,item,start,end,settled,expected_grips=(True,False))
                or item.get('measured_motion')!=motion or not (motion['verified_direction'] or final_yaw_cap) or drift>=5.):
            raise ValueError('The held endpoint differs from its native outward R1-only movement')
    if continued and not yaw_continuation and (report.get('r1_outward_view_pulses')!=len(pulses)
                                                or report.get('r1_outward_view_travel_mm')!=round(outward_travel,3)):
        raise ValueError('The held endpoint differs from its recorded outward travel')
    if yaw_continuation and yaw_tracking!=report.get('r1_clockwise_yaw_tracking'):
        raise ValueError('The held endpoint differs from its recorded clockwise yaw and center displacement')
    if forward_donor and (not matching_projected_plan(tracking,report.get('r1_forward_line_tracking'))
                          or tracking.get('within_line') is not True):
        raise ValueError('The held endpoint differs from its recorded R1 forward line tracking')
    if pulses[-1]['measured_motion']!=report.get('last_r1_blue_edge_motion'):
        raise ValueError('The held endpoint differs from its final reported R1 adjustment')
    metadata=dict(r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,anchor_robot=0,
                  display_step_offset=0,source_display_step=step,source_guidance_phase=R1_BLUE_EDGE_VIEW_PHASE,
                  source_last_reviewed_step=review_step,source_r1_outward_view_only=True)
    if until_feedback or continuous_source:
        metadata['source_r1_outward_until_feedback']=True
    if forward_line:
        metadata['source_r1_forward_line']=True
    if clockwise_yaw or yaw_continuation:
        metadata['source_r1_clockwise_yaw']=True
    if yaw_continuation:
        metadata['source_r1_clockwise_yaw_continue']=True
    return metadata


def prior_alternate_orbit_motion(out, source, *, step=None):
    """Read the qualified clockwise mode from a pinned action history."""
    actions_path=out/'atlas-continuations'/source['source_run']/'actions.json'
    if sha256(actions_path)!=source['source_actions_sha256']:
        raise ValueError('The previous clockwise action history changed')
    step=source['source_step'] if step is None else step
    actions=[item for item in practice.read(actions_path) if item.get('settled_step')==step and 'applied_action' in item]
    if len(actions)!=1:
        raise ValueError('Missing the previous qualified clockwise boundary')
    item=actions[0]
    motion=item.get('measured_motion') or {}
    action=np.asarray(item.get('applied_action'))
    if (item.get('phase')!=REAR_ORBIT_PHASE or motion.get('alternate_tangent') is not True
            or motion.get('verified_direction') is not True or action.shape!=(2,9)
            or not np.isclose(np.linalg.norm(action[0,:2]),.055,rtol=0,atol=1e-6)
            or np.any(action[0,2:]) or np.any(action[1])):
        raise ValueError('The previous clockwise orbit did not use its approved alternate tangent')
    return dict(motion,phase=item['phase'],step=step,settled=True)


def lower_reconstruction_evidence(out, profile):
    run=profile['previous']
    folder=out/'atlas-continuations'/run
    report_path,actions_path=folder/'report.json',folder/'actions.json'
    policy=folder/'rollout/policy.hdf5'
    frame=folder/'frames/000004.jpg'
    report=practice.read(report_path)
    qc=practice.read(folder/'rollout/validation.json')
    if (report.get('run_id')!=run or report.get('activity')!='closed' or not report.get('finished_utc')
            or report.get('source_run')!=profile['donor'] or report.get('source_step')!=profile['step']
            or report.get('source_slot_sha256')!=profile['slot_sha256']
            or report.get('source_guidance_phase')!=profile['phase'] or report.get('source_initial_r0_lower') is not True
            or report.get('capture_qc') is not True or qc.get('quality_passed') is not True
            or report.get('actions_sha256')!=sha256(actions_path) or qc['sha256'].get(policy.name)!=sha256(policy)):
        raise ValueError('The recorded right-lane lowering prefix is missing or changed')
    with h5py.File(policy,'r') as h:
        episode=h['data/demo_0']
        checked_initial_lower(report,practice.read(actions_path),episode,require_clear=True)
        pose=practice.recorded_pose({key:episode['next_obs'][key][3] for key in practice.POSE_FIELDS})
    return dict(run_id=run,step=4,source_frame=frame.relative_to(out).as_posix(),reference_pose=pose,
                frame_sha256=sha256(frame),actions_sha256=report['actions_sha256'],report_sha256=sha256(report_path),
                policy_sha256=qc['sha256'][policy.name])


def timeout_boundary(report, actions, episode, step):
    last=next((a for a in reversed(actions) if 'applied_action' in a and not a.get('held_without_motion')), {})
    recent=report.get('last_review') or {}
    start,end=last.get('start_step'),last.get('action_end_step')
    if (type(start) is not int or type(end) is not int or not 0<start<end==step-2
            or last.get('settled_step')!=step or last.get('independent_review')
            or recent.get('settled_step')!=start or recent.get('source_anchor_lost') is not False
            or not supported_boundary(recent,episode['next_obs/gripper_close_command'][start-1])
            or not matches_native_settle(episode,last,start,end,step)):
        raise ValueError('Selected timeout endpoint lacks a grounded starting support and a native closed-grip settle')


def timeout_evidence(out, selection=None, *, target_run=TIMEOUT_TARGET_RUN):
    if out!=practice.OUT:
        raise ValueError('Timeout selection requires the canonical campaign directory')
    folder=out/'atlas-continuations'/TIMEOUT_SOURCE_RUN
    selection_path=folder/TIMEOUT_SELECTIONS[target_run][1]
    if selection_path.resolve()!=selection_path:
        raise ValueError('Terminal selection receipt must be canonical')
    selection_sha256=None
    if selection is None:
        selection=practice.read(selection_path)
        selection_sha256=sha256(selection_path)
    report_path=folder/'report.json'
    report=practice.read(report_path)
    approved=datetime.fromisoformat(selection['selected_utc'])
    finished=datetime.fromisoformat(report['finished_utc'])
    parent=report['parent_source']
    previous=out/parent
    if (selection.get('schema')!='phyrc-atlas-operator-terminal-selection-v1'
            or selection.get('source_run')!=TIMEOUT_SOURCE_RUN or selection.get('target_run')!=target_run
            or type(selection.get('source_step')) is not int or selection['source_step']!=TIMEOUT_SOURCE_STEP
            or selection.get('source_report_sha256')!=sha256(report_path)
            or approved.tzinfo is None or finished.tzinfo is None or approved<finished
            or report.get('schema')!='phyrc-atlas-paired-branch-v1' or report.get('branch_lane')!='right'
            or report.get('status')!='error' or not ACTOR_TIMEOUT.fullmatch(report.get('error',''))
            or report.get('closure_reason') is not None
            or previous.parent!=out/CONTINUITY_DIR or not re.fullmatch(r'atlas-demo0048-a\d{2,}\.json',previous.name)):
        raise ValueError('Selection does not match the closed 50 endpoint and its explicit 52 handoff')
    base=sources.read_source(previous)
    if (base.get('branch_lane')!='right' or report.get('source_run')!=base['source_run']
            or report.get('source_step')!=base['source_step'] or report.get('source_slot_sha256')!=base['slot_sha256']
            or report.get('source_gate')!=base['source_gate']):
        raise ValueError('Timeout endpoint belongs to a different lane or parent')
    data=_terminal_evidence(out,50,TIMEOUT_SOURCE_RUN,TIMEOUT_SOURCE_STEP,selection['slot_sha256'],
                            parent,sha256(previous),continuity=True,selected_timeout=True)
    data.update(terminal_continuity=True,branch_lane='right',closure_reason='independent_review_timeout',
                operator_selection=selection_path.relative_to(out).as_posix(),
                operator_selection_sha256=selection_sha256,target_run=target_run,
                post_action_review_pending=True)
    return data


def r1_continuous_arm_extension_profile(step):
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_CONTINUOUS_ARM_EXTENSION_PHASE,source_display_step=step,
                source_r1_continuous_arm_extension=True)


def pending_r1_vertical_grasp_boundary(report, actions, episode, *, continuous_extension=False):
    """Verify the native vertical open R1 before a new scoped motion."""
    from participant.ops import atlas_branch, atlas_r1_vertical_yellow as skill

    step = report['acknowledged_steps']
    review_step = step - step % 40
    review = report.get('last_review') or {}
    final = report.get('last_r1_vertical_yellow_review') or {}
    slots = [slot for slot in report['review_slots'] if slot.get('step') == review_step]
    if continuous_extension:
        exact_final_review = (step==review_step+4 and final.get('purpose')=='correct' and final.get('route')=='clear'
                              and all(review.get(key)==value for key,value in final.items()))
    else:
        exact_final_review = (final.get('route')=='unclear' and final.get('purpose')=='hold'
                              and final.get('simulation_time_s')==report['acknowledged_simulation_time_s']
                              and report.get('closure_evidence','').startswith(final.get('evidence') or '\0'))
    if (step % 4 or review_step <= 0 or len(actions) != step // 4 or len(slots) != 1
            or (report.get('source_check') or {}).get('anchor_retained') is not True
            or review.get('review_kind') != R1_VERTICAL_YELLOW_GRASP_PHASE
            or review.get('settled_step') != review_step or review.get('review_span') != [review_step-40, review_step]
            or review.get('route') != 'clear' or not exact_final_review or final.get('contact') != 'separate'
            or any(proof.get('anchor_retained') is not True or proof.get('support') != 'anchor_only'
                   or proof.get('model') != SOL_MODEL or proof.get('effort') != 'ultra'
                   or set(proof.get('views', ())) != skill.VIEWS for proof in (review, final))):
        raise ValueError('The R1 handoff requires the settled open-gripper episode and both retained-anchor reviews')
    reviewed_action = actions[review_step//4-1]
    if reviewed_action.get('independent_review') != review or reviewed_action.get('review_slot') != slots[0]:
        raise ValueError('The R1 handoff requires the exact prior independent periodic checkpoint')
    atlas_branch.review_slot_members(practice.OUT, report['run_id'], report['source_group'], slots[0])

    public = ('base_pose_world', 'grasp_pose_base', 'joint_position',
              'fingertip_position_base', 'gripper_close_command')
    allowed = {'wrist_roll': skill.ROLL, 'lift': skill.EXTEND,
               'wrist_yaw': skill.EXTEND, 'wrist_pitch': skill.EXTEND}
    origin_base = episode['obs/base_pose_world'][0].reshape(2, 7)[1, :3].astype(float)
    geometry = report['r0_rear_geometry']
    final_pose = None
    for start, action in zip(range(0, step, 4), actions):
        end, settled = start+2, start+4
        plan = action.get('decision') or {}
        axis, phase = plan.get('axis'), action.get('phase')
        command = np.asarray(action.get('applied_action'), dtype=np.float32)
        if (axis not in allowed or phase != allowed[axis] or plan.get('sign') not in (-1, 1)
                or plan.get('worker') != 1 or plan.get('steps') != 2 or plan.get('expected_grips') != [True, False]
                or action.get('model') != SOL_MODEL or action.get('effort') != 'ultra'
                or [action.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]
                != [start,end,settled,2]
                or command.shape != (2,9) or np.any(command[0])
                or np.flatnonzero(command[1]).tolist() != [named_actions.CHANNELS.index(axis)]
                or np.sign(command[1,named_actions.CHANNELS.index(axis)]) != plan['sign']
                or not matches_native_settle(episode,action,start,end,settled,expected_grips=(True,False))):
            raise ValueError('The vertical handoff donor must contain only settled R1 roll and alignment commands')
        before = {field:episode['obs'][field][start] for field in public}
        final_pose = {field:episode['next_obs'][field][settled-1] for field in public}
        actual = skill.measure(geometry,before,final_pose,phase,plan)
        base = final_pose['base_pose_world'].reshape(2,7)[1,:3].astype(float)
        displacement = float(1000*np.linalg.norm(base-origin_base))
        actual.update(r1_base_offset_mm=round(displacement,3),
                      grippers_after=atlas_skills.closed_grips(final_pose))
        if not actual['verified_direction'] or (displacement>=10.) != (continuous_extension and settled==step):
            raise ValueError('The R1 handoff requires correctly settled motion with any terminal stop solely from total chassis drift')
        actual['verified_direction'] = displacement<10.
        if action.get('measured_motion') != actual:
            raise ValueError('The vertical handoff donor motion must match its native settled public observation')
    if not skill.vertical(final_pose) or report.get('last_r1_vertical_yellow_motion') != actions[-1]['measured_motion']:
        raise ValueError('The R1 handoff requires the actual final above/below open-jaw pose')
    if continuous_extension:
        return dict(r1_continuous_arm_extension_profile(step),source_last_reviewed_step=review_step)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_BLUE_EDGE_VIEW_PHASE,source_display_step=step,
                source_last_reviewed_step=review_step,source_r1_outward_view_only=True,
                source_r1_outward_until_feedback=True,source_r1_clockwise_yaw=True,source_r1_clockwise_yaw_continue=True)


def pending_r1_grasp_at_pose_boundary(report, actions, episode, *, profile):
    """Verify the complete native R1 extension and frame-scoped operator termination."""
    from participant.ops import atlas_branch, atlas_r1_left_arm_view as view, atlas_r1_vertical_yellow as skill
    from participant.ops.atlas_review_slot_source import verify_r1_extension_motion

    run = report['run_id']
    step = report['acknowledged_steps']
    note = report.get('operator_plan_feedback') or {}
    note_step = profile['operator_note_step']
    frame = practice.OUT/'atlas-continuations'/run/'frames'/f'{note_step:06d}.jpg'
    if (note.get('id')!=profile['operator_note_id'] or note.get('step')!=note_step or not 0<note_step<=step
            or note.get('observation')!=report.get('closure_evidence') or not note.get('observation')
            or frame.resolve()!=frame or sha256(frame)!=note.get('frame_sha256')
            or step%4 or len(actions)!=step//4
            or (report.get('source_check') or {}).get('anchor_retained') is not True):
        raise ValueError('Close-only R1 grasp requires the actual stopped terminal and its frame-scoped authorization')
    reviewed = [item for item in actions if item.get('review_status')=='completed']
    saved = reviewed[-1] if reviewed else {}
    review = saved.get('independent_review') or {}
    review_step = review.get('settled_step')
    slots = [slot for slot in report['review_slots'] if slot.get('step')==review_step]
    if (type(review_step) is not int or not 0<review_step<=step or not review==report.get('last_review')
            or len(slots)!=1 or saved.get('review_slot')!=slots[0] or saved.get('settled_step')!=review_step
            or review.get('review_kind')!=R1_CONTINUOUS_ARM_EXTENSION_PHASE or review.get('support')!='retained'
            or review.get('contact')!='none' or review.get('verified_obstruction') is not False
            or review.get('source_anchor_lost') is not False or review.get('review_span')!=[review_step-40,review_step]
            or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
            or not review.get('evidence') or set(review.get('views',()))!=view.REQUIRED_VIEWS):
        raise ValueError('Close-only R1 grasp requires the latest completed retained-anchor extension review')
    atlas_branch.review_slot_members(practice.OUT,run,report['source_group'],slots[0])
    verify_r1_extension_motion(episode,actions,step)
    pose = {key:episode['next_obs'][key][step-1] for key in
            ('base_pose_world','grasp_pose_base','fingertip_position_base','gripper_close_command')}
    if not skill.vertical(pose) or atlas_skills.closed_grips(pose)!=[True,False]:
        raise ValueError('Close-only R1 grasp requires the settled above/below open-jaw terminal')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_last_reviewed_step=review_step,source_r1_vertical_yellow_grasp=True,source_r1_grasp_at_pose=True)


def operator_r1_terminal_selection(report, profile):
    from participant.ops import atlas_visual_feedback as feedback

    step = profile['step']
    folder = practice.OUT/'atlas-continuations'/report['run_id']
    selected = practice.OUT/feedback.BASE/profile['operator_note_id']
    selection = feedback.validate_record(selected)
    note = report.get('operator_plan_feedback') or {}
    hold = report.get('plan_hold') or {}
    if (selection.get('run_id')!=report['run_id'] or selection.get('step')!=step
            or selection.get('phase')!='suffix' or selection.get('id')!=note.get('id')
            or selection.get('observation')!=note.get('observation') or note.get('observation')!=report.get('closure_evidence')
            or selection.get('frame_sha256')!=sha256(folder/'frames'/f'{step:06d}.jpg')
            or selection.get('frame_sha256')!=hold.get('frame_sha256') or hold.get('step')!=step
            or hold.get('status')!='released' or hold.get('outcome')!='continue'
            or (report.get('source_check') or {}).get('anchor_retained') is not True):
        raise ValueError('The R1 handoff requires the exact released hold and frame-scoped operator authorization')
    return dict(source_operator_visual_selection=selection['id'],source_operator_visual_selection_sha256=sha256(selected/'record.json'))


def pending_r1_operator_close_boundary(report, actions, episode, *, profile):
    """Require the exact operator-selected settled yaw and the original open-jaw pose."""
    from participant.ops import atlas_r1_left_arm_view as view, atlas_r1_vertical_yellow as skill
    from participant.ops import atlas_r1_hem_regrasp as hem

    authorization = operator_r1_terminal_selection(report,profile)
    step = profile['step']
    if len(actions)!=1 or step!=4:
        raise ValueError('The R1 close requires the single native yaw pulse before its exact terminal')
    folder = practice.OUT/'atlas-continuations'/report['run_id']
    action = actions[0]
    public = dict(base_pose_world=(2,7),grasp_pose_base=(2,7),joint_position=(2,13),
                  fingertip_position_base=(2,2,3),gripper_close_command=(2,1))
    before = {field:episode['obs'][field][0].reshape(shape) for field,shape in public.items()}
    moved = {field:episode['next_obs'][field][1].reshape(shape) for field,shape in public.items()}
    settled = {field:episode['next_obs'][field][3].reshape(shape) for field,shape in public.items()}
    tracking = view.clockwise_yaw_start(before,hold_current_arm=True)
    geometry = report['r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    command, plan = view._clockwise_yaw_candidate(geometry,before,2,scales['BASE_ANGULAR_RATE'],
                                                  held_arm=tracking['held_r1_joints'])
    measured = view.measure_clockwise_yaw(geometry,before,moved,settled,plan,tracking)
    anchor_drift = 1000*max(float(np.linalg.norm(hem._world_pad(obs,0)-hem._world_pad(before,0)))
                            for obs in (moved,settled))
    measured['r0_pad_world_drift_mm'] = round(anchor_drift,3)
    if (action.get('phase')!=view.CLOCKWISE_YAW or action.get('operator_authorized_local_pulse') is not True
            or [action.get(key) for key in ('start_step','action_end_step','settled_step','neutral_steps')]!=[0,2,4,2]
            or action.get('decision')!=dict(plan,worker=1,steps=2) or not skill.vertical(settled)
            or not np.array_equal(np.asarray(action.get('applied_action'),dtype=np.float32),command)
            or not matches_native_settle(episode,action,0,2,step,expected_grips=(True,False))
            or not measured['verified_direction'] or anchor_drift>=5.
            or action.get('measured_motion')!=measured or report.get('last_r1_operator_yaw_motion')!=measured):
        raise ValueError('The requested close requires the exact native slow yaw and settled vertical open R1')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_operator_close=True,
                **authorization)


def pending_r1_operator_extend_then_close_boundary(report, actions, episode, *, profile):
    """Reproduce the three native extension pulses before the authorized next sequence."""
    from participant.ops import atlas_r1_vertical_yellow as skill

    authorization = operator_r1_terminal_selection(report,profile)
    step = profile['step']
    if len(actions)!=3 or step!=12:
        raise ValueError('The R1 sequence requires its exact three prior native telescope pulses')
    public = ('base_pose_world','grasp_pose_base','joint_position',
              'fingertip_position_base','gripper_close_command')
    geometry = report['r0_rear_geometry']
    fixed_joints = [3,8,9,10]
    origin_base = episode['obs/base_pose_world'][0].astype(float).reshape(2,7)[1,:3]
    origin_joints = episode['obs/joint_position'][0].astype(float).reshape(2,13)[1,fixed_joints]
    for start,speed,action in zip((0,4,8),(.055,.070,.070),actions):
        end,settled = start+2,start+4
        command=np.zeros((2,9),dtype=np.float32)
        command[1,4]=speed
        plan=action.get('decision') or {}
        if (action.get('phase')!=skill.EXTEND or plan.get('axis')!='arm_extension' or plan.get('sign')!=1
                or plan.get('worker')!=1 or plan.get('steps')!=2 or plan.get('expected_grips')!=[True,False]
                or [action.get(key) for key in ('start_step','action_end_step','settled_step','neutral_steps')]!=[start,end,settled,2]
                or not np.array_equal(np.asarray(action.get('applied_action'),dtype=np.float32),command)
                or not matches_native_settle(episode,action,start,end,settled,expected_grips=(True,False))):
            raise ValueError('The prior R1 motion must match all three native positive telescope-only pulses')
        before={key:episode['obs'][key][start] for key in public}
        after={key:episode['next_obs'][key][settled-1] for key in public}
        motion=skill.measure(geometry,before,after,skill.EXTEND,plan)
        current=np.asarray(after['base_pose_world'],dtype=float).reshape(2,7)[1,:3]
        base_drift=1000*float(np.linalg.norm(current-origin_base))
        joints=np.asarray(after['joint_position'],dtype=float).reshape(2,13)[1,fixed_joints]
        deviation=np.abs(joints-origin_joints)
        motion.update(r1_base_offset_mm=round(base_drift,3),grippers_after=atlas_skills.closed_grips(after),
                      r1_fixed_joint_drift=deviation.round(6).tolist())
        if (not motion['verified_direction'] or base_drift>=10. or not skill.vertical(after)
                or np.any(deviation>=[.004,.035,.035,.035]) or motion!=action.get('measured_motion')):
            raise ValueError('The prior positive R1 extension and settled held joints differ from native evidence')
    if motion!=report.get('last_r1_vertical_yellow_motion'):
        raise ValueError('The R1 sequence requires the exact final positive telescope measurement')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_operator_extend_before_close=True,**authorization)


def pending_r1_clockwise_yaw_while_holding_boundary(report, actions, episode, *, profile):
    """Require the exact authorized end of the closed-grip donor without claiming a visual capture."""
    from participant.ops import atlas_r1_vertical_yellow as skill, atlas_visual_feedback as feedback

    run = report['run_id']
    folder = practice.OUT/'atlas-continuations'/run
    step = profile['step']
    close_start = profile.get('prior_close_start',0)
    terminal = practice.read(folder/'terminal-slot.json')
    selected = practice.OUT/feedback.BASE/profile['operator_note_id']
    selection = feedback.validate_record(selected)
    note = report.get('operator_plan_feedback') or {}
    active_selection = (report.get('status')=='operator_feedback' and note.get('id')==selection['id']
                        and note.get('step')==step and note.get('frame_sha256')==terminal['frame_sha256']
                        and note.get('observation')==selection.get('observation')==report.get('closure_evidence'))
    after_close_selection = datetime.fromisoformat(selection['created_at'])>datetime.fromisoformat(report['finished_utc'])
    if (selection.get('run_id')!=run or selection.get('step')!=step or selection.get('phase')!='suffix'
            or selection.get('frame_sha256')!=terminal['frame_sha256']
            or not (active_selection or after_close_selection)):
        raise ValueError('The R1 holding turn requires its exact archived-frame operator selection')
    preceding = actions[:close_start//4]
    if close_start:
        command=np.zeros((2,9),dtype=np.float32)
        command[1,4]=.070
        if (len(preceding)!=5 or [item.get('start_step') for item in preceding]!=list(range(0,close_start,4))
                or any(item.get('phase')!=skill.EXTEND or item.get('operator_authorized') is not True
                       or item.get('model') is not None or item.get('decision',{}).get('purpose')!='operator_extend_before_close'
                       or item.get('settled_step')!=item['start_step']+4
                       or item.get('action_end_step')!=item['start_step']+2
                       or not np.array_equal(np.asarray(item.get('applied_action'),dtype=np.float32),command)
                       or not matches_native_settle(episode,item,item['start_step'],item['start_step']+2,
                                                   item['settled_step'],expected_grips=(True,False)) for item in preceding)):
            raise ValueError('The holding turn requires the five original approved R1 telescope pulses before closing')
    rest = actions[close_start//4:]
    close = rest[0] if rest else {}
    command = np.zeros((2,9),dtype=np.float32)
    command[1,8] = 1.
    settle = rest[1:]
    review = report.get('r1_vertical_yellow_capture_review') or {}
    retained_after_capture = (review.get('anchor_retained') is True and review.get('model')==SOL_MODEL
                              and review.get('effort')=='ultra')
    if (not settle or close.get('phase')!=skill.CLOSE or close.get('operator_authorized') is not True
            or (close.get('decision') or {}).get('purpose')!='operator_direct_close' or close.get('model') is not None
            or [close.get(key) for key in ('start_step','action_end_step','settled_step','neutral_steps')]
            !=[close_start,close_start+1,close_start+3,2]
            or not np.array_equal(np.asarray(close.get('applied_action'),dtype=np.float32),command)
            or not np.array_equal(episode['obs/gripper_close_command'][close_start],[True,False])
            or not matches_native_settle(episode,close,close_start,close_start+1,step,expected_grips=(True,True))
            or any(item.get('phase')!=skill.VERIFY or np.any(item.get('applied_action')) for item in settle)
            or [item.get('start_step') for item in settle]!=[close_start+3,*[item.get('settled_step') for item in settle[:-1]]]
            or settle[-1].get('settled_step')!=step or any((item.get('measured_motion') or {}).get('verified_direction') is not True
                                                         for item in actions)
            or not (retained_after_capture or (close_start and active_selection))
            or not close_start and (review.get('capture_verified') is not False or review.get('capture_missed') is not False)):
        raise ValueError('The holding turn requires the actual native sole close command, both closed intents and settled evidence')
    # The native archive is trusted restore evidence only. Never copy its attachment arrays into a source descriptor.
    with np.load(practice.OUT/terminal['slot_path'],allow_pickle=False) as slot:
        for robot in ('r0','r1'):
            indices = slot[f'{robot}_grab_idx']
            offsets = slot[f'{robot}_grab_off']
            if (slot[f'{robot}_ctl'][-1]!=1. or slot[f'{robot}_grab_ci'].item()!=0
                    or indices.ndim!=1 or indices.size==0 or indices.dtype.kind not in 'iu'
                    or np.unique(indices).size!=indices.size or offsets.shape!=(indices.size,3)
                    or not np.isfinite(offsets).all()):
                raise ValueError('The exact holding terminal lacks both native garment attachments')
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_clockwise_yaw_while_holding=True,
                source_operator_visual_selection=selection['id'],source_operator_visual_selection_sha256=sha256(selected/'record.json'))


def pending_r1_wearer_right_boundary(report, actions, episode, *, step):
    """Keep the stopped donor's original closed grasps for the new lateral move."""
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

    phase = 'r1_gripper_view_right'
    proof = report.get('source_check') or {}
    if (proof.get('verdict')!='retained' or (proof.get('independent_visual_review') or {}).get('verified_support') is not True
            or not np.array_equal(episode['obs/gripper_close_command'][0],[True,True])
            or report.get('r1_gripper_view_right_native_latch_counts')!=[256,256]
            or report.get('r1_gripper_view_right_original_attachments_retained')!=[True,True]
            or [item.get('start_step') for item in actions]!=list(range(0,step,4))):
        raise ValueError('Lateral handoff requires the original bilateral cloth support and complete donor motion')
    for item in actions:
        start = item['start_step']
        end, settled = start+2, start+4
        command = np.asarray(item.get('applied_action'),dtype=np.float32)
        motion = item.get('measured_motion') or {}
        if (item.get('phase')!=phase or item.get('operator_authorized') is not True
                or item.get('model') is not None or item.get('effort') is not None
                or item.get('action_end_step')!=end or item.get('settled_step')!=settled
                or command.shape!=(2,9) or np.any(command[0]) or np.any(command[1,2:])
                or not matches_native_settle(episode,item,start,end,settled)
                or motion.get('verified_direction') is not (settled<step)):
            raise ValueError('Lateral handoff differs from the original R1-only pulses and terminal stop')
    if actions[-1]['measured_motion']!=report.get('last_r1_gripper_view_right_motion'):
        raise ValueError('Lateral handoff does not match the final measured donor motion')

    folder = practice.OUT/'atlas-continuations'/report['run_id']
    terminal = practice.read(folder/'terminal-slot.json')
    parent = practice.read(practice.OUT/report['parent_source'])
    origin = practice.OUT/Path(parent['slot_path']).relative_to('/output')
    verify_r1_holding_attachments(practice.OUT/terminal['slot_path'],origin,[256,256])
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_wearer_right=True)


def pending_r1_face_wearer_boundary(report, actions, episode, *, step):
    """Validate the drained lateral donor, including an acknowledged pulse at the drain."""
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

    proof = report.get('source_check') or {}
    if (proof.get('verdict')!='retained' or (proof.get('independent_visual_review') or {}).get('verified_support') is not True
            or not np.array_equal(episode['obs/gripper_close_command'][0],[True,True])
            or report.get('r1_wearer_right_native_latch_counts')!=[256,256]
            or report.get('r1_wearer_right_original_attachments_retained')!=[True,True]
            or [item.get('start_step') for item in actions]!=list(range(0,step,4))):
        raise ValueError('Facing handoff requires the original bilateral cloth support and complete donor motion')
    last_motion=None
    for item in actions:
        start=item['start_step']
        end,settled=start+2,min(start+4,step)
        command=np.asarray(item.get('applied_action'),dtype=np.float32)
        motion=item.get('measured_motion')
        if (item.get('phase')!='r1_wearer_right' or item.get('operator_authorized') is not True
                or item.get('model') is not None or item.get('effort') is not None
                or item.get('action_end_step')!=end or end>settled or command.shape!=(2,9)
                or np.any(command[0]) or np.any(command[1,2:])
                or not matches_native_settle(episode,item,start,end,settled)):
            raise ValueError('Facing handoff differs from the original R1-only pulses')
        if settled==start+4:
            if (item.get('settled_step')!=settled or item.get('neutral_steps')!=2
                    or (motion or {}).get('verified_direction') is not True):
                raise ValueError('Facing handoff lacks the verified lateral settle')
            last_motion=motion
        elif settled!=end or item.get('settled_step') is not None or motion is not None:
            raise ValueError('Facing handoff must preserve the acknowledged final active pulse without claiming a settle')
    if last_motion!=report.get('last_r1_wearer_right_motion'):
        raise ValueError('Facing handoff does not match the last measured donor motion')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    terminal=practice.read(folder/'terminal-slot.json')
    parent=practice.read(practice.OUT/report['parent_source'])
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    verify_r1_holding_attachments(practice.OUT/terminal['slot_path'],origin,[256,256])
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_face_wearer=True)


def pending_r1_face_wearer_continuation_boundary(report, actions, episode, *, step, continuation=None):
    """Check the native clockwise pulses and retained original grips at the terminal."""
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments
    from participant.ops.atlas_r1_left_arm_view import CLOCKWISE_YAW_CENTER_LIMIT_MM, CLOCKWISE_YAW_SLOW_SPEED

    phase='r1_face_wearer'
    proof=report.get('source_check') or {}
    if (proof.get('verdict')!='retained' or (proof.get('independent_visual_review') or {}).get('verified_support') is not True
            or not np.array_equal(episode['obs/gripper_close_command'][0],[True,True])
            or [item.get('start_step') for item in actions]!=list(range(0,step,4))):
        raise ValueError('Continued rotation requires the original bilateral support and complete yaw capture')
    command=np.zeros((2,9),dtype=np.float32)
    command[1,2]=-CLOCKWISE_YAW_SLOW_SPEED
    for item in actions:
        start=item['start_step']
        end,settled=start+2,start+4
        decision=item.get('decision') or {}
        motion=item.get('measured_motion') or {}
        if (item.get('phase')!=phase or item.get('operator_authorized') is not True
                or item.get('model') is not None or item.get('effort') is not None
                or decision.get('yaw_sign')!=-1 or decision.get('worker')!=1
                or item.get('action_end_step')!=end or item.get('settled_step')!=settled
                or item.get('neutral_steps')!=2 or not np.array_equal(item.get('applied_action'),command)
                or not matches_native_settle(episode,item,start,end,settled)
                or motion.get('verified_direction') is not (continuation is not None or settled<step)):
            raise ValueError('Continued rotation differs from the recorded R1-only clockwise pulses')
    final=actions[-1]['measured_motion']
    if (final!=report.get('last_r1_face_wearer_motion')
            or continuation is None and not final['peak_center_slip_mm']>CLOCKWISE_YAW_CENTER_LIMIT_MM
            or not -180.<=final['aim_error_deg']<0.):
        raise ValueError('Continued rotation requires the exact terminal of the clockwise turn')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    if continuation is not None:
        feedback=report.get('operator_plan_feedback') or {}
        note_step=continuation['operator_note_step']
        frame=folder/'frames'/f'{note_step:06d}.jpg'
        if (feedback.get('id')!=continuation['operator_note_id'] or feedback.get('step')!=note_step
                or not 0<note_step<=step or not feedback.get('observation')
                or feedback['observation']!=report.get('closure_evidence')
                or frame.resolve()!=frame or sha256(frame)!=feedback.get('frame_sha256')):
            raise ValueError('Continuation requires the exact operator-stopped turn and its reviewed frame')
    terminal=practice.read(folder/'terminal-slot.json')
    parent=practice.read(practice.OUT/report['parent_source'])
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    verify_r1_holding_attachments(practice.OUT/terminal['slot_path'],origin,[256,256])
    metadata=dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                  display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                  source_r1_vertical_yellow_grasp=True)
    if continuation and continuation.get('r1_gripper_axis_forward_while_holding'):
        from participant.ops import atlas_visual_feedback

        selected=practice.OUT/atlas_visual_feedback.BASE/continuation['operator_note_id']
        record=atlas_visual_feedback.validate_record(selected)
        review=report.get('last_review') or {}
        if (record.get('run_id')!=report['run_id'] or record.get('phase')!='suffix'
                or any(record.get(key)!=feedback.get(key) for key in ('id','step','frame_sha256','observation'))
                or not datetime.fromisoformat(report['opened_utc'])<=datetime.fromisoformat(record['created_at'])
                    <=datetime.fromisoformat(report['finished_utc'])
                or report.get('r1_face_wearer_native_latch_counts')!=[256,256]
                or report.get('r1_face_wearer_original_attachments_retained')!=[True,True]
                or review.get('support')!='both' or review.get('hazard')!='none'):
            raise ValueError('Forward handoff requires the archived stop and bilateral support through the turn')
        metadata.update(source_r1_gripper_axis_forward_while_holding=True,
                        source_operator_stop_note=record['id'],source_operator_stop_note_sha256=sha256(selected/'record.json'))
    elif continuation is not None:
        metadata.update(source_r1_held_extension=True)
    else:
        metadata.update(source_r1_face_wearer=True,source_r1_face_wearer_continuation=True)
    return metadata


def pending_r1_face_wearer_after_extension_boundary(report, actions, episode, *, step):
    """Verify all settled extension pulses and both fabric attachments at the final slot."""
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments, verify_r1_periodic_motion

    proof=report.get('source_check') or {}
    cadence=report.get('review_every_transitions')
    if (proof.get('verdict')!='retained' or (proof.get('independent_visual_review') or {}).get('verified_support') is not True
            or not np.array_equal(episode['obs/gripper_close_command'][0],[True,True])
            or type(cadence) is not int or cadence<=0
            or step>=cadence and (report.get('r1_held_extension_native_latch_counts')!=[256,256]
                                  or report.get('r1_held_extension_original_attachments_retained')!=[True,True])
            or [item.get('start_step') for item in actions]!=list(range(0,step,4))
            or not actions or actions[-1].get('settled_step')!=step
            or actions[-1].get('measured_motion')!=report.get('last_r1_held_extension_motion')):
        raise ValueError('The rotation handoff requires complete settled extension motion and bilateral cloth support')
    folder=practice.OUT/'atlas-continuations'/report['run_id']
    verify_r1_periodic_motion(folder/'rollout',episode,report,actions,step,holding_extension=True)
    terminal=practice.read(folder/'terminal-slot.json')
    parent=practice.read(practice.OUT/report['parent_source'])
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    verify_r1_holding_attachments(practice.OUT/terminal['slot_path'],origin,[256,256])
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_face_wearer=True,source_r1_face_wearer_continuation=True)


def pending_r1_release_retract_face_boundary(report, actions, episode, *, step):
    """Verify the closed bilateral position at the end of the straight forward move."""
    from participant.ops.atlas_r1_gripper_axis_backaway import GRIPPER_AXIS_FORWARD_PHASE
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments, verify_r1_periodic_motion

    proof=report.get('source_check') or {}
    visual=proof.get('independent_visual_review') or {}
    last_motion=report.get(f'last_{GRIPPER_AXIS_FORWARD_PHASE}_motion') or {}
    cadence=report.get('review_every_transitions')
    if (proof.get('review_kind')!='gripper_axis_forward_held_native_restore'
            or proof.get('verdict')!='retained' or proof.get('native_restore_checked') is not True
            or proof.get('verified_support') is not True or visual.get('source_support') is not True
            or not supported_boundary(visual,episode['obs/gripper_close_command'][0])
            or cadence!=40 or not actions or [item.get('start_step') for item in actions]!=list(range(0,step,4))
            or actions[-1].get('settled_step')!=step or actions[-1].get('measured_motion')!=last_motion
            or last_motion.get('verified_direction') is not False):
        raise ValueError('Release and repositioning require the recorded forward stop with both original cloth holds')
    if step>=cadence and (report.get(f'{GRIPPER_AXIS_FORWARD_PHASE}_native_latch_counts')!=[256,256]
            or report.get(f'{GRIPPER_AXIS_FORWARD_PHASE}_original_attachments_retained')!=[True,True]):
        raise ValueError('Forward motion must retain the original attachments at its available review boundaries')
    review=report.get('last_review')
    if review is not None and (review.get('review_kind')!=GRIPPER_AXIS_FORWARD_PHASE or review.get('support')!='both'
            or review.get('hazard')!='none' or review.get('verified_grip_loss') is not False
            or review.get('verified_obstruction') is not False
            or not any(item.get('independent_review')==review for item in actions)):
        raise ValueError('The completed forward review must independently retain both cloth holds')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    verify_r1_periodic_motion(folder/'rollout',episode,report,actions,step,holding_forward=True,final_telescope_stop=True)
    terminal=practice.read(folder/'terminal-slot.json')
    parent=practice.read(practice.OUT/report['parent_source'])
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    verify_r1_holding_attachments(practice.OUT/terminal['slot_path'],origin,[256,256])
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_release_retract_face=True)


def _verify_released_r1_slot(slot, origin):
    with np.load(slot,allow_pickle=False) as state, np.load(origin,allow_pickle=False) as original:
        indices=state['r0_grab_idx']
        offsets=state['r0_grab_off']
        if (state['r0_ctl'][-1]!=1. or state['r1_ctl'][-1]!=0. or state['r1_ctl'][5]<.49
                or state['r0_grab_ci'].item()!=0 or original['r0_grab_ci'].item()!=0
                or state['r1_grab_ci'].item()!=-1 or 'r1_grab_idx' in state and state['r1_grab_idx'].size
                or indices.shape!=(256,) or indices.dtype.kind not in 'iu' or np.unique(indices).size!=256
                or not np.array_equal(indices,original['r0_grab_idx'])
                or offsets.shape!=(256,3) or not np.isfinite(offsets).all()):
            raise ValueError('The selected open R1 terminal must retain the original R0 cloth attachment and no R1 attachment')


def pending_r1_release_retract_face_resume_boundary(report, actions, episode, *, step):
    """Validate the completed jaw opening and the exact cause of the release stop."""
    from participant.ops import atlas_branch, atlas_r1_left_arm_view as view, atlas_r1_release_retract_face as motion

    proof=report.get('source_check') or {}
    review=proof.get('independent_visual_review') or {}
    phase=motion.PHASE
    action=actions[0] if len(actions)==1 else {}
    if (step!=motion.STEPS+motion.RELEASE_SETTLE or proof.get('review_kind')!='release_retract_face_native_restore'
            or proof.get('native_restore_checked') is not True or proof.get('verified_support') is not True
            or proof.get('verdict')!='retained' or review.get('anchor_retained') is not True
            or review.get('verified_support') is not True or 'robot_0_wrist' not in review.get('views',())
            or report.get(f'{phase}_stage')!=motion.RELEASE or report.get(f'{phase}_native_latch_counts')!=[256,0]
            or report.get(f'{phase}_r0_retained_r1_released') is not True or action.get('native_latch_counts')!=[256,0]
            or action.get('phase')!=phase or action.get('motion_stage')!=motion.RELEASE
            or action.get('operator_authorized') is not True or action.get('model') is not None or action.get('effort') is not None
            or [action.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]
                !=[0,motion.STEPS,step,motion.RELEASE_SETTLE]
            or not matches_native_settle(episode,action,0,motion.STEPS,step,expected_grips=(True,False))):
        raise ValueError('Recovery requires the exact recorded release pulse and successful original R0 anchor review')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    scales=practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    fields=('base_pose_world','joint_position','grasp_pose_base','controller_target',
            'gripper_close_command','fingertip_position_base')
    before={field:episode['obs'][field][0] for field in fields}
    moved={field:episode['next_obs'][field][motion.STEPS-1] for field in fields}
    after={field:episode['next_obs'][field][step-1] for field in fields}
    geometry=report['r0_rear_geometry']
    tracking=motion.start(geometry,before)
    command,plan=motion.candidate(geometry,before,tracking,scales)
    measured=motion.measure(geometry,before,moved,after,plan,tracking)
    failures={key for scene in (moved,after) for key,value in view._clearance(geometry,scene).items()
              if value<view.CLEARANCE_FLOORS[key]}
    if (not np.array_equal(command,np.asarray(action.get('applied_action'),dtype=np.float32))
            or not matching_projected_plan(dict(plan,worker=1,steps=motion.STEPS),action.get('decision') or {})
            or measured!=action.get('measured_motion') or measured!=report.get(f'last_{phase}_motion')
            or measured['verified_direction'] is not False or failures!={'fingertip_r0_m'}
            or not all(motion._fixed(scene,tracking) for scene in (moved,after))
            or min(measured['gripper_finger_position_rad'])<=.35 or measured['r1_base_drift_mm']>=8.
            or motion._angle(motion._bases(after)[1,3:],motion._bases(before)[1,3:])>=2.
            or not np.isclose(motion._targets(after)[1,1],motion._targets(before)[1,1],rtol=0.,atol=1.e-5)):
        raise ValueError('The released terminal must differ from a verified opening only by R0 proximity')

    terminal=practice.read(folder/'terminal-slot.json')
    slot=action.get('review_slot') or {}
    if (report.get('review_slots')!=[slot] or slot.get('step')!=step
            or slot.get('slot_sha256')!=terminal['sha256'] or slot.get('frame_sha256')!=terminal['frame_sha256']):
        raise ValueError('The open R1 release checkpoint and saved terminal must match')
    atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slot)
    parent=practice.read(practice.OUT/report['parent_source'])
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    _verify_released_r1_slot(practice.OUT/terminal['slot_path'],origin)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_release_retract_face=True,
                source_r1_release_retract_face_resume_open=True)


def pending_r1_frontal_face_boundary(report, actions, episode, *, step, recovered=False):
    """Verify the completed open-gripper path before moving onto the wearer's frontal ray."""
    from participant.ops import (atlas_branch, atlas_r1_face_wearer as face,
                                 atlas_r1_left_arm_view as view, atlas_r1_release_retract_face as motion)

    proof=report.get('source_check') or {}
    visual=proof.get('independent_visual_review') or {}
    phase=motion.PHASE
    expected_stage=motion.FACE if recovered else motion.DONE
    if (proof.get('review_kind')!='release_retract_face_native_restore' or proof.get('native_restore_checked') is not True
            or proof.get('anchor_robot')!=0 or proof.get('anchor_retained') is not True
            or visual.get('anchor_retained') is not True or 'robot_0_wrist' not in visual.get('views',())
            or report.get(f'{phase}_stage')!=expected_stage or report.get(f'{phase}_native_latch_counts')!=[256,0]
            or report.get(f'{phase}_r0_retained_r1_released') is not True
            or not actions or actions[-1].get('settled_step')!=step):
        raise ValueError('Frontal repositioning requires the completed R1 motion, open R1 and independently retained R0')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    scales=practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    fields=('base_pose_world','joint_position','grasp_pose_base','controller_target',
            'gripper_close_command','fingertip_position_base')
    geometry=report['r0_rear_geometry']
    origin_obs={field:episode['obs'][field][0] for field in fields}
    if atlas_skills.closed_grips(origin_obs)!=[True,not recovered]:
        raise ValueError('The native opening state differs from the approved repositioning source')
    tracking=motion.start(geometry,origin_obs)
    if recovered:
        motion._start_retract(tracking,origin_obs)
        tracking.update(resumed_after_open=True,clearance_recovery_pending=not view._clear(view._clearance(geometry,origin_obs)))
    next_start=0
    for action in actions:
        stage=tracking['stage']
        start=next_start
        end=start+motion.STEPS
        settled=end+(motion.RELEASE_SETTLE if stage==motion.RELEASE else 2)
        if settled>step:
            raise ValueError('Repositioning contains a pulse beyond the selected terminal')
        before={field:episode['obs'][field][start] for field in fields}
        moved={field:episode['next_obs'][field][end-1] for field in fields}
        after={field:episode['next_obs'][field][settled-1] for field in fields}
        command,plan=motion.candidate(geometry,before,tracking,scales)
        measured=motion.measure(geometry,before,moved,after,plan,tracking)
        if (action.get('phase')!=phase or action.get('motion_stage')!=stage or action.get('operator_authorized') is not True
                or action.get('model') is not None or action.get('effort') is not None
                or [action.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]
                    !=[start,end,settled,settled-end]
                or not np.array_equal(command,np.asarray(action.get('applied_action'),dtype=np.float32))
                or not matching_projected_plan(dict(plan,worker=1,steps=motion.STEPS),action.get('decision') or {})
                or not matches_native_settle(episode,action,start,end,settled,expected_grips=(True,False),
                                             allow_neutral=stage==motion.RETRACT)
                or measured!=action.get('measured_motion') or measured['verified_direction'] is not True):
            raise ValueError('Completed repositioning differs from the archived native action sequence')
        next_start=settled
    if (next_start!=step or tracking['stage']!=motion.FACE
            or not recovered and abs(tracking['aim_error_deg'])>face.ALIGNMENT_TOLERANCE_DEG
            or actions[-1]['measured_motion']!=report.get(f'last_{phase}_motion')):
        raise ValueError('The archived final R1 alignment does not match native motion')

    slots=[action['review_slot'] for action in actions if 'review_slot' in action]
    terminal=practice.read(folder/'terminal-slot.json')
    if not slots or slots!=report.get('review_slots'):
        raise ValueError('The repositioning review checkpoints differ from the archived action sequence')
    if recovered:
        tracking_report=report.get(f'{phase}_tracking') or {}
        recovery=report.get(f'{phase}_clearance_recovery_step')
        recovery_pulse=next((item for item in actions if item.get('settled_step')==recovery),{})
        if (recovery!=4 or [slot['step'] for slot in slots]!=[recovery,40]
                or (recovery_pulse.get('measured_motion') or {}).get('clearance_floor_restored') is not True
                or any(item.get('native_latch_counts')!=[256,0] for item in actions if 'review_slot' in item)
                or tracking.get('clearance_recovery_pending') is not False
                or tracking.get('retraction_mm')!=tracking_report.get('retraction_mm')
                or tracking.get('forward_mm')!=tracking_report.get('forward_mm')
                or tracking['retraction_mm']<1000*motion.RETRACT_M-2.5
                or tracking['forward_mm']<1000*motion.ADVANCE_M-2.):
            raise ValueError('The technical handoff must follow verified clearance recovery, retraction and forward travel')
    elif (slots[-1].get('step')!=step or slots[-1].get('slot_sha256')!=terminal['sha256']
          or slots[-1].get('frame_sha256')!=terminal['frame_sha256']):
        raise ValueError('The aligned review checkpoint and selected terminal must match')
    parent=practice.read(practice.OUT/report['parent_source'])
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    for slot in slots:
        atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slot)
        key=f"review-{slot['step']:06d}"
        _verify_released_r1_slot(folder/'rollout/checkpoints'/key/f'slot_{key}.npz',origin)
    _verify_released_r1_slot(practice.OUT/terminal['slot_path'],origin)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_frontal_face=True)


def pending_r1_close_approach_boundary(report, actions, episode, *, step):
    """Verify the exact completed frontal slot with original R0 support and R1 open."""
    from participant.ops import atlas_branch, atlas_r1_face_wearer as face, atlas_r1_left_arm_view as view

    phase='r1_frontal_face'
    if (not actions or [item.get('start_step') for item in actions]!=list(range(0,step,4))
            or report.get(f'{phase}_stage')!='complete' or report.get(f'{phase}_r0_retained_r1_open') is not True
            or atlas_skills.closed_grips(dict(gripper_close_command=episode['obs/gripper_close_command'][0]))!=[True,False]):
        raise ValueError('The R1 closing sequence requires the native frontal source with R0 holding and R1 open')

    for action in actions:
        start=action['start_step']
        end,settled=start+2,start+4
        decision=action.get('decision') or {}
        channels={'translate':(0,1),'face':(2,)}.get(decision.get('motion_stage'),())
        command=np.asarray(action.get('applied_action'),dtype=np.float32)
        allowed=np.zeros((2,9),dtype=bool)
        allowed[1,list(channels)]=True
        if (command.shape!=(2,9) or np.any(command[~allowed]) or action.get('phase')!=phase
                or action.get('operator_authorized') is not True or action.get('model') is not None or action.get('effort') is not None
                or decision.get('purpose')!=phase or decision.get('expected_grips')!=[True,False]
                or decision.get('worker')!=1 or decision.get('steps')!=2
                or (action.get('action_end_step'),action.get('settled_step'),action.get('neutral_steps'))!=(end,settled,2)
                or not matches_native_settle(episode,action,start,end,settled,expected_grips=(True,False))
                or (action.get('measured_motion') or {}).get('verified_direction') is not True):
            raise ValueError('The frontal source must contain the exact native R1-only planar motion and open-gripper settle')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    parent=practice.read(practice.OUT/report['parent_source'])
    geometry=parent['source_r0_rear_geometry']
    wearer=np.asarray(geometry['center_world_xy'],dtype=float)
    forward=wearer-np.asarray(geometry['rear_world_xy'],dtype=float)
    forward/=np.linalg.norm(forward)
    perpendicular=np.array([-forward[1],forward[0]])
    observed=episode['next_obs']
    after={key:observed[key][-1] for key in ('base_pose_world','grasp_pose_base','fingertip_position_base')}
    relative=view._world_pad(after,1)[:2]-wearer
    offset, distance = relative@perpendicular, relative@forward
    aim_error=face._aim_error(geometry,after)
    last=actions[-1].get('measured_motion') or {}
    initial_targets=episode['obs/controller_target'][0].reshape(2,9)[:,:6]
    fixed_targets=observed['controller_target'][:].reshape(-1,2,9)[:,:,:6]
    if (last!=report.get(f'last_{phase}_motion') or not np.all(fixed_targets==initial_targets)
            or not np.allclose([offset,distance,aim_error],
                               [last['pad_offset_m'],last['frontal_range_m'],last['wearer_error_deg']],rtol=0.,atol=1.e-8)
            or abs(offset)>.015 or distance<=0. or abs(aim_error)>face.ALIGNMENT_TOLERANCE_DEG):
        raise ValueError('The terminal gripper must be in front of and facing the wearer with unchanged arm targets')

    terminal=practice.read(folder/'terminal-slot.json')
    slots=report.get('review_slots') or []
    if ([slot['step'] for slot in slots]!=[*range(40,step,40),step]
            or slots[-1].get('slot_sha256')!=terminal['sha256'] or slots[-1].get('frame_sha256')!=terminal['frame_sha256']):
        raise ValueError('The final frontal checkpoint must match its exact terminal')
    origin=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    for slot in slots:
        atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slot)
        key=f"review-{slot['step']:06d}"
        _verify_released_r1_slot(folder/'rollout/checkpoints'/key/f'slot_{key}.npz',origin)
    _verify_released_r1_slot(practice.OUT/terminal['slot_path'],origin)
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_r1_close_approach=True)


def pending_r0_clockwise_rear_held_boundary(report, actions, episode, *, profile):
    """Verify the operator-stopped approach and both terminal cloth attachments."""
    from participant.ops import atlas_branch, atlas_r1_close_approach as motion, atlas_r1_left_arm_view as view
    from participant.ops import atlas_visual_feedback as feedback
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

    step=profile['step']
    phase=motion.PHASE
    source_check=report.get('source_check') or {}
    if (source_check.get('review_kind')!='close_approach_native_restore'
            or source_check.get('native_restore_checked') is not True or source_check.get('anchor_robot')!=0
            or source_check.get('verdict')!='native_pose_and_jaws_match'
            or report.get(f'{phase}_stage')!=motion.ADVANCE or report.get(f'{phase}_native_latch_counts')!=[256,256]
            or report.get(f'{phase}_r0_original_attachment_retained') is not True
            or not actions or actions[-1].get('settled_step')!=step):
        raise ValueError('The R0 orbit requires the completed approach with both original grips retained')

    folder=practice.OUT/'atlas-continuations'/report['run_id']
    linear_rate=practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']['BASE_LINEAR_RATE']
    geometry=report['r0_rear_geometry']
    fields=('base_pose_world','joint_position','grasp_pose_base','controller_target','gripper_close_command',
            'fingertip_position_base','fingertip_origin_distance')
    origin_obs={field:episode['obs'][field][0] for field in fields}
    if atlas_skills.closed_grips(origin_obs)!=[True,False]:
        raise ValueError('The recorded approach must begin with its native open R1 state')
    tracking=dict(initial_bases=motion._bases(origin_obs).tolist(),initial_arm_targets=motion._targets(origin_obs)[:,:5].tolist(),
                  initial_r0_pad=view._world_pad(origin_obs,0).tolist(),total_forward_mm=0.,cross_track_mm=0.)
    next_start=0
    world_axis=None
    for index,action in enumerate(actions):
        stage=motion.CLOSE if index==0 else motion.ADVANCE
        start=next_start
        end=start+motion.STEPS
        settled=end+(motion.CLOSE_SETTLE if stage==motion.CLOSE else 2)
        if settled>step:
            raise ValueError('The archived approach pulse exceeds its selected terminal')
        before={field:episode['obs'][field][start] for field in fields}
        moved={field:episode['next_obs'][field][end-1] for field in fields}
        after={field:episode['next_obs'][field][settled-1] for field in fields}
        # Policy capture flattens this field, while the controller records one row per gripper.
        after['fingertip_origin_distance']=after['fingertip_origin_distance'].astype(float).reshape(2,1)
        command,plan=motion.candidate(geometry,before,stage,linear_rate,world_axis=world_axis)
        measured=motion.measure(geometry,before,moved,after,stage,tracking)
        if (action.get('phase')!=phase or action.get('motion_stage')!=stage or action.get('operator_authorized') is not True
                or action.get('model') is not None or action.get('effort') is not None
                or [action.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]
                    !=[start,end,settled,settled-end]
                or not np.array_equal(command,np.asarray(action.get('applied_action'),dtype=np.float32))
                or not matching_projected_plan(dict(plan,worker=1,steps=motion.STEPS),action.get('decision') or {})
                or not matches_native_settle(episode,action,start,end,settled) or measured!=action.get('measured_motion')):
            raise ValueError('The R1 jaw closing and approach must match all archived native pulses')
        if stage==motion.CLOSE:
            world_axis=motion._direction(geometry,after)
            tracking.update(axis_world_xy=world_axis.tolist(),advance_base_world_xy=motion._bases(after)[1,:2].tolist())
        next_start=settled
    if next_start!=step or actions[-1]['measured_motion']!=report.get(f'last_{phase}_motion'):
        raise ValueError('The final native approach pulse must match the operator-stopped terminal')

    stop=report.get('operator_plan_feedback') or {}
    note=practice.OUT/feedback.BASE/profile['operator_note_id']
    selection=feedback.validate_record(note)
    note_step=profile['operator_note_step']
    frame=folder/'frames'/f'{note_step:06d}.jpg'
    if (selection.get('run_id')!=report['run_id'] or selection.get('phase')!='suffix' or selection.get('step')!=note_step
            or not 0<note_step<step or frame.resolve()!=frame or sha256(frame)!=selection.get('frame_sha256')
            or any(stop.get(k)!=selection.get(k) for k in ('id','step','frame_sha256','observation'))
            or selection.get('observation')!=report.get('closure_evidence')
            or not datetime.fromisoformat(report['opened_utc'])<=datetime.fromisoformat(selection['created_at'])
                <=datetime.fromisoformat(report['finished_utc'])):
        raise ValueError('The orbit source must follow its exact archived operator stop')

    terminal=practice.read(folder/'terminal-slot.json')
    terminal_slot=practice.OUT/terminal['slot_path']
    parent=practice.read(practice.OUT/report['parent_source'])
    original_slot=practice.OUT/Path(parent['slot_path']).relative_to('/output')
    with np.load(terminal_slot,allow_pickle=False) as final, np.load(original_slot,allow_pickle=False) as original:
        if not np.array_equal(final['r0_grab_idx'],original['r0_grab_idx']):
            raise ValueError('The native approach terminal differs from the original R0 attachment')
    slots=[action['review_slot'] for action in actions if 'review_slot' in action]
    if not slots or slots!=report.get('review_slots') or [slot['step'] for slot in slots]!=list(range(40,step+1,40)):
        raise ValueError('The native approach checkpoints differ from the archived action sequence')
    for slot in slots:
        atlas_branch.review_slot_members(practice.OUT,report['run_id'],report['source_group'],slot)
        key=f"review-{slot['step']:06d}"
        verify_r1_holding_attachments(terminal_slot,folder/'rollout/checkpoints'/key/f'slot_{key}.npz',[256,256])
    motion_flag='source_shared_forward_held' if profile.get('shared_forward_held') else 'source_r0_clockwise_rear_held'
    return dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=step,
                source_r1_vertical_yellow_grasp=True,source_operator_stop_note=selection['id'],
                source_operator_stop_note_sha256=sha256(note/'record.json'),**{motion_flag:True})


def clockwise_rear_restart_evidence(out, profile):
    """Pin the archived restart request and the exact source of the stopped orbit."""
    from participant.ops import atlas_visual_feedback as feedback

    run=profile['previous']
    released_previous=profile.get('shared_forward_held') is True
    step=profile['previous_terminal_step']
    slot_hash=profile['previous_terminal_sha256']
    folder=out/'atlas-continuations'/run
    capture=folder/'rollout'
    key=f'terminal-{step:06d}'
    report_path, actions_path, terminal_path=(folder/name for name in ('report.json','actions.json','terminal-slot.json'))
    slot=capture/'checkpoints'/key/f'slot_{key}.npz'
    receipt_path=slot.parent/'receipt.json'
    terminal_frame=folder/'frames'/f'{step:06d}.jpg'
    validation=capture/'validation.json'
    data_paths=(capture/'policy.hdf5',capture/'audit.hdf5')
    prior_profiles=R0_CLOCKWISE_REAR_RELEASE_SOURCES if released_previous else R0_CLOCKWISE_REAR_HELD_SOURCES
    original_path=out/prior_profiles[run]['path']
    note=out/feedback.BASE/profile['previous_feedback_note_id']
    note_step=profile['previous_feedback_note_step']
    note_frame=folder/'frames'/f'{note_step:06d}.jpg'
    paths=(report_path,actions_path,terminal_path,slot,receipt_path,terminal_frame,validation,original_path,note_frame,*data_paths)
    if any(path.resolve()!=path or not path.is_file() for path in paths):
        raise ValueError('The prior stopped R0 orbit has incomplete native provenance')

    report=practice.read(report_path)
    terminal=practice.read(terminal_path)
    original=practice.read(original_path)
    qc=practice.read(validation)
    selection=feedback.validate_record(note)
    source_identity=(profile['donor'],profile['step'],profile['slot_sha256'])
    parent_hash=sha256(original_path)
    if (report.get('run_id')!=run or report.get('branch_lane')!=profile['lane'] or report.get('activity')!='closed'
            or report.get('status')!='operator_feedback' or report.get('closure_reason')!='r0_clockwise_rear_held_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True or report.get('capture_qc') is not True
            or report.get('source_r0_clockwise_rear_held') is not True
            or (report.get('source_r1_release_before_r0_clockwise_rear') is True)!=released_previous
            or report.get('acknowledged_steps')!=step or report.get('source_identity_sha256')!=parent_hash
            or report.get('parent_source_sha256')!=parent_hash or report.get('parent_source')!=original_path.relative_to(out).as_posix()
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))!=source_identity
            or original.get('target_run')!=run or original.get('branch_lane')!=profile['lane']
            or (original.get('source_run'),original.get('source_step'),original.get('slot_sha256'))!=source_identity
            or report.get('actions_sha256')!=sha256(actions_path)
            or qc.get('quality_passed') is not True or qc.get('validated_transitions')!=step or qc.get('total_transitions')!=step
            or any(qc.get('sha256',{}).get(path.name)!=sha256(path) for path in data_paths)):
        raise ValueError('The stopped orbit must have a closed native capture from the same originally selected source')

    slot_receipt=verify_checkpoint(slot,source_group=sources.ORIGIN)
    if (report.get('terminal_slot')!=dict(saved=True,step=step,sha256=slot_hash)
            or terminal.get('run_id')!=run or terminal.get('step')!=step or terminal.get('saved') is not True
            or terminal.get('sha256')!=slot_hash or terminal.get('slot_path')!=slot.relative_to(out).as_posix()
            or terminal.get('receipt_sha256')!=sha256(receipt_path) or terminal.get('frame_sha256')!=sha256(terminal_frame)
            or slot_receipt.get('run_id')!=run or slot_receipt.get('observation_step')!=step
            or slot_receipt.get('slot_sha256')!=slot_hash or slot_receipt.get('simulation_time_s')!=terminal.get('simulation_time_s')):
        raise ValueError('The stopped orbit no longer matches its exact terminal checkpoint')
    if released_previous:
        verify_released_orbit_predecessor(out,original,report,slot,data_paths[0],actions_path,step)

    stop=report.get('operator_plan_feedback') or {}
    if (selection.get('run_id')!=run or selection.get('step')!=note_step or selection.get('phase')!='suffix'
            or not 0<note_step<step or sha256(note_frame)!=selection.get('frame_sha256')
            or any(stop.get(k)!=selection.get(k) for k in ('id','step','frame_sha256','observation'))
            or selection.get('observation')!=report.get('closure_evidence')
            or not datetime.fromisoformat(report['opened_utc'])<=datetime.fromisoformat(selection['created_at'])
                <=datetime.fromisoformat(report['finished_utc'])):
        raise ValueError('The copied orbit source requires its exact archived stop and restart instruction')
    note_files=(note/'record.json',*(note/photo['file'] for photo in selection['images'].values()))
    return dict(run_id=run,step=step,operator_note_id=selection['id'],
                evidence={path.relative_to(out).as_posix():sha256(path) for path in (*paths,*note_files)})


def verify_released_orbit_predecessor(out, original, report, slot, policy, actions_path, step):
    """Check R1's release and the subsequent R0-only native movement in the prior run."""
    phase='r0_clockwise_rear_held'
    actions=practice.read(actions_path)
    release=actions[0] if actions else {}
    orbit=actions[1:]
    release_action=np.zeros((2,9),dtype=np.float32)
    release_action[1,8]=-1.
    if (original.get('source_r1_release_before_r0_clockwise_rear') is not True
            or report.get(f'{phase}_stage')!='orbit' or report.get(f'{phase}_native_latch_counts')!=[256,0]
            or report.get(f'{phase}_r1_native_detached') is not True
            or report.get('terminal_r0_gripper_closed') is not True or report.get('terminal_r1_gripper_closed') is not False
            or release.get('phase')!=phase or release.get('operator_authorized') is not True
            or (release.get('decision') or {}).get('motion_stage')!='release'
            or [release.get(k) for k in ('start_step','action_end_step','settled_step','neutral_steps')]!=[0,2,12,10]
            or not np.array_equal(np.asarray(release.get('applied_action'),dtype=np.float32),release_action)
            or (release.get('measured_motion') or {}).get('gripper_commands_closed')!=[True,False]
            or [item.get('start_step') for item in orbit]!=list(range(12,step,4))):
        raise ValueError('The preceding R0 orbit did not complete its R1-only release before R0 motion')
    with h5py.File(policy,'r') as capture:
        episode=capture['data/demo_0']
        if (len(episode['actions'])!=step or not matches_native_settle(episode,release,0,2,12,expected_grips=(True,False))
                or atlas_skills.closed_grips(dict(gripper_close_command=episode['obs/gripper_close_command'][0]))!=[True,True]):
            raise ValueError('The preceding R1 release did not match its native pre-release and post-release state')
        for item in orbit:
            start=item['start_step']
            end,settled=start+2,start+4
            command=np.asarray(item.get('applied_action'),dtype=np.float32)
            if (item.get('phase')!=phase or (item.get('decision') or {}).get('motion_stage')!='orbit'
                    or item.get('operator_authorized') is not True
                    or [item.get(k) for k in ('action_end_step','settled_step','neutral_steps')]!=[end,settled,2]
                    or command.shape!=(2,9) or np.any(command[1]) or np.any(command[0,3:])
                    or not matches_native_settle(episode,item,start,end,settled,expected_grips=(True,False))):
                raise ValueError('The preceding orbit must contain only the archived R0 chassis pulses after release')
    origin=out/Path(original['slot_path']).relative_to('/output')
    _verify_released_r1_slot(slot,origin)


def close_approach_startup_retry_evidence(out, profile):
    """Pin the archived guard failure that closed before starting the simulator."""
    previous=profile['previous']
    folder=out/'atlas-continuations'/previous
    original=out/R1_CLOSE_APPROACH_SOURCES[previous]['path']
    state_path=folder/'state.json'
    log_path=out/'atlas/runs'/previous/'client.log'
    if (any(path.resolve()!=path or not path.is_file() for path in (original,state_path,log_path))
            or any((folder/name).exists() for name in ('report.json','rollout','actions.json','terminal-slot.json'))
            or sha256(original)!=profile['startup_source_sha256']
            or sha256(state_path)!=profile['startup_state_sha256']
            or sha256(log_path)!=profile['startup_client_log_sha256']):
        raise ValueError('The R1 approach retry must come from the exact failure before starting the simulator')
    state=practice.read(state_path)
    source=practice.read(original)
    failure='ValueError: G5 continuation requires the approved terminal with fresh anchor review pending'
    if (state.get('run_id')!=previous or state.get('status')!='error' or state.get('activity')!='closed'
            or state.get('reason')!='technical_error' or state.get('step')!=0
            or not log_path.read_text().rstrip().endswith(failure)
            or (source.get('target_run'),source.get('source_run'),source.get('source_step'),source.get('slot_sha256'))
                !=(previous,profile['donor'],profile['step'],profile['slot_sha256'])
            or source.get('source_r1_close_approach') is not True):
        raise ValueError('The R1 approach retry no longer matches its original native source and guard failure')
    return dict(run_id=previous,
                original_descriptor=original.relative_to(out).as_posix(),original_descriptor_sha256=sha256(original),
                state=state_path.relative_to(out).as_posix(),state_sha256=sha256(state_path),
                client_log=log_path.relative_to(out).as_posix(),client_log_sha256=sha256(log_path))


def _automatic_stem(donor_run,target_run):
    return f'{donor_run}-auto-for-{target_run.removeprefix("atlas-demo")}'


def _continuity_evidence(out,run,*,selection=None):
    for target_run,(_,_,descriptor,_,_) in ZERO_HANDOFFS.items():
        if run==descriptor:
            return zero_terminal_evidence(out,selection,target_run=target_run)
    for target_run,(descriptor,_) in TIMEOUT_SELECTIONS.items():
        if run==descriptor:
            return timeout_evidence(out,target_run=target_run)
    selected_plateau=run==PLATEAU_DESCRIPTOR
    selected_stop=run==STOP_DESCRIPTOR
    selected_timeout=run==REVIEWED_TIMEOUT_DESCRIPTOR
    final_target=next((target for target,(_,_,descriptor,_,_,_) in FINAL_HANDOFFS.items() if run==descriptor),None)
    selected_final=final_target is not None
    pending_retreat=final_target in PENDING_RETREAT_TARGETS
    pending_orbit=final_target in PENDING_ORBIT_TARGETS
    pending_crown=final_target in PENDING_CROWN_TARGETS
    pending_rear=final_target in PENDING_REAR_TARGETS
    pending_wrist=final_target in PENDING_WRIST_TARGETS
    pending_lower=final_target in PENDING_LOWER_TARGETS
    pending_guidance=final_target in PENDING_GUIDANCE_TARGETS
    orbit_resume=final_target in PENDING_ORBIT_RESUME_TARGETS
    orbit_view=final_target in PENDING_ORBIT_VIEW_TARGETS
    blue_regrasp=final_target in PENDING_BLUE_REGRASP_TARGETS
    continuous_lower=R0_CONTINUOUS_LOWER_PAIR.get(final_target)
    faster_orbit=R0_FASTER_ORBIT_PAIR.get(final_target)
    resumed_orbit=R0_RESUMED_ORBIT_SOURCES.get(final_target)
    forward_slacken=final_target==R0_FORWARD_SLACKEN_RUN
    orbit_after_forward=R0_ORBIT_UNTIL_FEEDBACK_SOURCES.get(final_target)
    yaw_after_vertical=R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES.get(final_target)
    continuous_arm_extension=R1_CONTINUOUS_ARM_EXTENSION_SOURCES.get(final_target)
    grasp_at_pose=R1_GRASP_AT_POSE_SOURCES.get(final_target)
    operator_close=R1_OPERATOR_CLOSE_SOURCES.get(final_target)
    operator_extend_then_close=R1_OPERATOR_EXTEND_THEN_CLOSE_SOURCES.get(final_target)
    holding_yaw=R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES.get(final_target)
    wearer_right=R1_WEARER_RIGHT_SOURCES.get(final_target)
    face_wearer=R1_FACE_WEARER_SOURCES.get(final_target)
    continued_face_wearer=R1_FACE_WEARER_CONTINUATION_SOURCES.get(final_target)
    held_extension=R1_HELD_EXTENSION_SOURCES.get(final_target)
    forward_held=R1_GRIPPER_AXIS_FORWARD_HELD_SOURCES.get(final_target)
    release_retract_face=R1_RELEASE_RETRACT_FACE_SOURCES.get(final_target)
    resume_release=bool(release_retract_face and release_retract_face.get('r1_release_retract_face_resume_open'))
    frontal_face=R1_FRONTAL_FACE_SOURCES.get(final_target)
    recovered_frontal_face=bool(frontal_face and frontal_face.get('frontal_face_recovered_donor'))
    close_approach=R1_CLOSE_APPROACH_SOURCES.get(final_target)
    clockwise_rear_release=R0_CLOCKWISE_REAR_RELEASE_SOURCES.get(final_target)
    shared_forward_held=SHARED_FORWARD_HELD_SOURCES.get(final_target)
    clockwise_rear_held=R0_CLOCKWISE_REAR_HELD_SOURCES.get(final_target) or clockwise_rear_release or shared_forward_held
    turn_after_extension=(R1_FACE_WEARER_AFTER_EXTENSION_SOURCES.get(final_target)
                          or R1_FACE_WEARER_LEFT_TERMINAL_SOURCES.get(final_target))
    holding_parent_flag = ('source_r1_operator_extend_before_close' if holding_yaw and holding_yaw.get('prior_close_start')
                           else 'source_r1_operator_close')
    direct_operator_grasp=operator_close or operator_extend_then_close
    direct_operator_parent_flag=('source_r1_operator_yaw_and_grasp' if operator_close else 'source_r1_operator_extend_and_grasp')
    continued_outward_view=(R1_CONTINUED_OUTWARD_VIEW_SOURCES.get(final_target)
                            or R1_OUTWARD_UNTIL_FEEDBACK_SOURCES.get(final_target)
                            or R1_FORWARD_LINE_SOURCES.get(final_target)
                            or R1_CLOCKWISE_YAW_SOURCES.get(final_target)
                            or R1_CONTINUED_CLOCKWISE_YAW_SOURCES.get(final_target)
                            or R1_CLOCKWISE_YAW_START_RETRY_SOURCES.get(final_target))
    yaw_continuation=final_target in R1_CONTINUED_CLOCKWISE_YAW_SOURCES or final_target in R1_CLOCKWISE_YAW_START_RETRY_SOURCES
    continuous_outward_parent=final_target in R1_FORWARD_LINE_SOURCES or final_target in R1_CLOCKWISE_YAW_SOURCES
    outward_view=R1_OUTWARD_VIEW_SOURCES.get(final_target) or continued_outward_view
    outward_parent_flag='source_r1_outward_view_only' if continued_outward_view else 'source_r1_blue_sleeve_side_view'
    rear_orbit_after_lower=final_target==R0_REAR_ORBIT_RUN
    native_lower=continuous_lower and not continuous_lower.get('reconstruct_r0_lower')
    hem_lower=(R0_LOWER_RETRY if final_target==R0_LOWER_RETRY_RUN else R0_LOWER_PAIR.get(final_target)
               or (continuous_lower if not native_lower else None))
    pending_guided_orbit=final_target in PENDING_FIXED_BASE_TARGETS or orbit_resume or orbit_view or blue_regrasp
    pending_check=None
    if pending_retreat:
        pending_check,phase,worker,profile=pending_retreat_boundary,'release',1,'outward_side_regrasp'
    elif pending_orbit:
        pending_check,phase,worker,profile=pending_orbit_boundary,'left_shoulder_orbit',1,'outward_side_regrasp'
    elif pending_crown:
        pending_check,phase,worker,profile=pending_crown_handoff_boundary,'crown',0,'r0_crown_lead'
    elif pending_rear:
        pending_check,phase,worker,profile=pending_rear_terminal_boundary,'r0_guide_over_rear',0,'r0_rear_guide'
    elif pending_wrist:
        pending_check,phase,worker,profile=pending_wrist_terminal_boundary,'r0_wrist_probe_check',0,'r0_wrist_probe'
    elif pending_lower:
        pending_check,phase,worker,profile=pending_lower_terminal_boundary,'r0_guide_over_rear',0,'r0_arm_lower'
    elif pending_guidance:
        pending_check,phase,worker,profile=(pending_guidance_terminal_boundary,None,0,'r0_approach_and_lower')
    elif pending_guided_orbit:
        pending_check,phase,worker,profile=pending_fixed_base_boundary,'r0_clockwise_rear_orbit',0,'r0_approach_and_lower'
    elif native_lower:
        pending_check,phase,worker,profile=pending_continuous_lower_boundary,None,0,'r0_approach_and_lower'
    elif rear_orbit_after_lower:
        pending_check,phase,worker,profile=pending_rear_orbit_after_lower_boundary,'r0_arm_lower',0,'r0_approach_and_lower'
    elif faster_orbit:
        pending_check,phase,worker,profile=pending_faster_orbit_boundary,None,0,'r0_approach_and_lower'
    elif resumed_orbit:
        pending_check,phase,worker,profile=pending_resumed_orbit_boundary,'r0_retract_toward_rear',0,'r0_approach_and_lower'
    elif forward_slacken:
        pending_check,phase,worker,profile=pending_forward_slacken_boundary,REAR_ORBIT_PHASE,0,'r0_approach_and_lower'
    elif orbit_after_forward:
        pending_check,phase,worker,profile=pending_orbit_after_forward_boundary,'r0_forward_slacken',0,'r0_approach_and_lower'
    elif outward_view:
        pending_check,phase,worker,profile=(pending_r1_outward_view_boundary,
                                           'r1_clockwise_yaw' if yaw_continuation else R1_BLUE_EDGE_VIEW_PHASE,
                                           1,'r0_approach_and_lower')
    elif yaw_after_vertical or continuous_arm_extension:
        from participant.ops import atlas_r1_vertical_yellow as skill

        pending_check=partial(pending_r1_vertical_grasp_boundary,continuous_extension=bool(continuous_arm_extension))
        phase,worker,profile=(skill.EXTEND,1,'r0_approach_and_lower')
    elif grasp_at_pose:
        pending_check=partial(pending_r1_grasp_at_pose_boundary,profile=grasp_at_pose)
        phase,worker,profile=(R1_CONTINUOUS_ARM_EXTENSION_PHASE,1,'r0_approach_and_lower')
    elif operator_close:
        from participant.ops import atlas_r1_vertical_yellow as skill

        pending_check=partial(pending_r1_operator_close_boundary,profile=operator_close)
        phase,worker,profile=(skill.CLOSE,1,'r0_approach_and_lower')
    elif operator_extend_then_close:
        from participant.ops import atlas_r1_vertical_yellow as skill

        pending_check=partial(pending_r1_operator_extend_then_close_boundary,profile=operator_extend_then_close)
        phase,worker,profile=(skill.EXTEND,1,'r0_approach_and_lower')
    elif holding_yaw:
        from participant.ops import atlas_r1_vertical_yellow as skill

        pending_check=partial(pending_r1_clockwise_yaw_while_holding_boundary,profile=holding_yaw)
        phase,worker,profile=(skill.VERIFY,1,'r0_approach_and_lower')
    elif wearer_right:
        pending_check=partial(pending_r1_wearer_right_boundary,step=wearer_right['step'])
        phase,worker,profile=('r1_gripper_view_right',1,'r0_approach_and_lower')
    elif face_wearer:
        pending_check=partial(pending_r1_face_wearer_boundary,step=face_wearer['step'])
        phase,worker,profile=('r1_wearer_right',1,'r0_approach_and_lower')
    elif continued_face_wearer or held_extension or forward_held:
        pending_check=partial(pending_r1_face_wearer_continuation_boundary,
                              step=(continued_face_wearer or held_extension or forward_held)['step'],
                              continuation=held_extension or forward_held)
        phase,worker,profile=('r1_face_wearer',1,'r0_approach_and_lower')
    elif turn_after_extension:
        pending_check=partial(pending_r1_face_wearer_after_extension_boundary,step=turn_after_extension['step'])
        phase,worker,profile=('r1_held_extension',1,'r0_approach_and_lower')
    elif resume_release:
        pending_check=partial(pending_r1_release_retract_face_resume_boundary,step=release_retract_face['step'])
        phase,worker,profile=('r1_release_retract_face',1,'r0_approach_and_lower')
    elif frontal_face:
        pending_check=partial(pending_r1_frontal_face_boundary,step=frontal_face['step'],recovered=recovered_frontal_face)
        phase,worker,profile=('r1_release_retract_face',1,'r0_approach_and_lower')
    elif close_approach:
        pending_check=partial(pending_r1_close_approach_boundary,step=close_approach['step'])
        phase,worker,profile=('r1_frontal_face',1,'r0_approach_and_lower')
    elif clockwise_rear_held:
        pending_check=partial(pending_r0_clockwise_rear_held_boundary,profile=clockwise_rear_held)
        phase,worker,profile=('r1_close_approach',1,'r0_approach_and_lower')
    elif release_retract_face:
        pending_check=partial(pending_r1_release_retract_face_boundary,step=release_retract_face['step'])
        phase,worker,profile=('r1_gripper_axis_forward_while_holding',1,'r0_approach_and_lower')
    elif hem_lower:
        pending_check,phase,worker,profile=pending_hem_lower_boundary,None,1,'r0_approach_and_lower'
    selected_terminal=selected_plateau or selected_stop or selected_timeout or selected_final
    automatic=AUTOMATIC_DESCRIPTOR.fullmatch(run) if isinstance(run,str) else None
    if automatic:
        run=automatic[1]
        number=int(automatic[2])
        target_number=number+2
        target_run=f'atlas-demo{target_number:04d}-a01'
        if (number<AUTOMATIC_FIRST_DONOR or run!=f'atlas-demo{number:04d}-a01'
                or automatic[3]!=f'{target_number:04d}' or selection is not None):
            raise ValueError('Unsupported automatic lane terminal handoff')
    elif selected_plateau:
        run=PLATEAU_SOURCE_RUN
    elif selected_stop:
        run=STOP_SOURCE_RUN
    elif selected_timeout:
        run=REVIEWED_TIMEOUT_SOURCE
    elif selected_final:
        run=FINAL_HANDOFFS[final_target][0]
    match=CONTINUITY_RUN.fullmatch(run) if isinstance(run,str) else None
    if (not automatic and not selected_terminal and (not match or int(match[2])<1)) or out!=practice.OUT:
        raise ValueError('Unsupported lane terminal continuity selection')
    if automatic:
        previous=f'atlas-demo{number-2:04d}-a01'
        parent_stem=(FINAL_HANDOFFS[run][2] if number<AUTOMATIC_FIRST_DONOR+2
                     else _automatic_stem(previous,run))
        parent=CONTINUITY_DIR/(parent_stem+'.json')
    elif selected_plateau:
        number, parent, expected_step, target_run, selection_name = (
            49, PLATEAU_PARENT, PLATEAU_SOURCE_STEP, PLATEAU_TARGET_RUN, PLATEAU_SELECTION)
    elif selected_stop:
        number, parent, expected_step, target_run, selection_name = (
            52, STOP_PARENT, STOP_SOURCE_STEP, STOP_TARGET_RUN, STOP_SELECTION)
    elif selected_timeout:
        number, parent, expected_step, target_run, selection_name = (
            51, REVIEWED_TIMEOUT_PARENT, REVIEWED_TIMEOUT_STEP, REVIEWED_TIMEOUT_TARGET, REVIEWED_TIMEOUT_SELECTION)
    elif selected_final:
        _,number,_,selection_name,parent,expected_step=FINAL_HANDOFFS[final_target]
        target_run=final_target
    else:
        number=int(match[1])
        parent=SELECTION_PATHS[number-2]
    lane='left' if (number%2 if automatic or pending_check else number in (47,49,51,55,57,59,61,63,65,67)) else 'right'
    folder=out/'atlas-continuations'/run
    if folder.resolve()!=folder:
        raise ValueError('Lane terminal source must be canonical')
    report=practice.read(folder/'report.json')
    step=report.get('acknowledged_steps')
    closure=(report.get('status'),report.get('closure_reason'))
    request=operator_close_request(folder) if not (automatic or selected_terminal) and (folder/OPERATOR_CLOSE).exists() else None
    plateau=closure==('visual_plateau','independent_visual_plateau')
    complete=closure in (('retained','completed_target_saved_for_handoff'),('progressed','completed_target_saved_for_handoff'))
    controlled_stop=(closure==('stopped_by_window',None) and report.get('reason')=='campaign_drain_requested'
                     and report.get('error') is None)
    reviewed_timeout=closure==('error',None) and ACTOR_TIMEOUT.fullmatch(report.get('error') or '') is not None
    reviewed_no_path=(closure[0]=='uncertain' and closure[1] in REVIEWED_NO_PATH_REASONS
                      and report.get('error') is None)
    capped=(closure==('budget_exhausted','operator_transition_limit')
            and report.get('max_transitions')==step and report.get('error') is None)
    if automatic and (not capped or step!=AUTOMATIC_TRANSITIONS or report.get('activity')!='closed'
                      or report.get('parent_source')!=parent.as_posix()):
        raise ValueError('Automatic handoff requires the closed 200-transition cap and its exact same-lane parent')
    if pending_check and (report.get('activity')!='closed' or report.get('neck_dressing') is not True
                          or report.get(profile) is not True or report.get('working_robot')!=worker
                          or not (pending_guidance or hem_lower or native_lower or faster_orbit) and report.get('working_phase')!=phase
                          or pending_orbit and report.get('clockwise_left_shoulder') is not True
                          or report.get('verified_end_source')):
        raise ValueError('Pending cold review requires the exact closed neck dressing phase')
    if pending_rear:
        timeout=REVIEW_IMAGE_TIMEOUT if number==87 else ACTOR_TIMEOUT
        if closure!=('error',None) or not timeout.fullmatch(report.get('error') or '') or report.get('r0_crown_continue') is not True:
            raise ValueError('Pending rear terminal requires the exact technical close')
    elif pending_wrist:
        if not controlled_stop or report.get('r0_crown_continue') is not True:
            raise ValueError('Pending wrist terminal requires the approved controlled stop')
    elif pending_lower:
        if not reviewed_timeout or report.get('r0_crown_continue') is not True:
            raise ValueError('Pending arm-lower terminal requires the technical close after visual clearance')
    elif native_lower:
        if (closure!=('uncertain','initial_r0_lower_unconfirmed') or report.get('error') is not None
                or report.get('operator_r0_lower') is not True or report.get('r0_crown_continue') is not True):
            raise ValueError('Continued descent requires the exact prior operator descent terminal')
    elif rear_orbit_after_lower:
        if (closure!=('operator_feedback','continuous_r0_lower_operator_feedback') or report.get('error') is not None
                or report.get('source_continuous_r0_lower') is not True or report.get('r0_crown_continue') is not True):
            raise ValueError('The R0 rear orbit requires the closed operator-feedback descent terminal')
    elif faster_orbit:
        if not controlled_stop or report.get('r0_crown_continue') is not True:
            raise ValueError('The faster orbit requires the closed, drained 400-transition parent')
    elif resumed_orbit:
        if (closure!=('operator_feedback','continuous_r0_retract_operator_feedback') or report.get('error') is not None
                or report.get('source_continuous_r0_retract') is not True or report.get('r0_crown_continue') is not True):
            raise ValueError('The resumed orbit requires the closed operator-feedback retraction terminal')
    elif forward_slacken:
        if not controlled_stop or report.get('r0_crown_continue') is not True:
            raise ValueError('Forward tension relief requires the closed left orbit terminal')
    elif orbit_after_forward:
        if (not controlled_stop or report.get('source_forward_slacken') is not True
                or report.get('r0_crown_continue') is not True):
            raise ValueError('Clockwise overhead continuation requires the closed forward tension relief terminal')
    elif outward_view:
        if (closure!=('operator_feedback','r1_blue_edge_operator_feedback') or report.get('error') is not None
                or report.get('r0_crown_continue') is not True or report.get(outward_parent_flag) is not True):
            raise ValueError('Outward R1 movement requires its exact operator-closed terminal')
    elif yaw_after_vertical or continuous_arm_extension:
        reason='r1_vertical_yellow_grasp_safety_stop' if continuous_arm_extension else 'r1_vertical_yellow_grasp_target_unconfirmed'
        if (closure!=('uncertain',reason) or report.get('error') is not None
                or report.get('source_r1_vertical_yellow_grasp') is not True
                or report.get('r0_crown_continue') is not True or report.get('terminal_r1_gripper_closed') is not False):
            raise ValueError('The R1 handoff requires the exact open-jaw vertical grasp endpoint')
    elif grasp_at_pose:
        if (closure!=('operator_feedback','r1_continuous_arm_extension_operator_feedback') or report.get('error') is not None
                or report.get('source_r1_continuous_arm_extension') is not True or report.get('r0_crown_continue') is not True):
            raise ValueError('Close-only R1 grasp requires its exact operator-closed arm-extension terminal')
    elif direct_operator_grasp:
        if (closure!=('operator_feedback','r1_vertical_yellow_grasp_operator_feedback') or report.get('error') is not None
                or report.get(direct_operator_parent_flag) is not True or report.get('r0_crown_continue') is not True
                or report.get('terminal_r1_gripper_closed') is not False):
            raise ValueError('The operator-authorized R1 close requires its exact open-jaw terminal')
    elif holding_yaw:
        allowed_closures = {('uncertain','r1_vertical_yellow_grasp_capture_unverified')}
        if holding_yaw.get('prior_close_start'):
            allowed_closures.update({('operator_feedback','r1_vertical_yellow_grasp_operator_feedback'),
                                     ('goal_reached','r1_vertical_yellow_grasp_verified')})
        if (closure not in allowed_closures or report.get('error') is not None
                or report.get(holding_parent_flag) is not True or report.get('operator_close_before_review') is not True
                or report.get('r0_crown_continue') is not True or report.get('terminal_r1_gripper_closed') is not True):
            raise ValueError('The R1 holding turn requires the clean terminal from the prior direct close')
    elif wearer_right:
        if (closure!=('uncertain','r1_gripper_view_right_native_motion_stop') or report.get('error') is not None
                or report.get('source_r1_gripper_view_right_continuation') is not True
                or report.get('r0_crown_continue') is not True
                or report.get('terminal_r0_gripper_closed') is not True
                or report.get('terminal_r1_gripper_closed') is not True):
            raise ValueError('Lateral translation requires the closed-grip terminal of the prior native motion stop')
    elif face_wearer:
        if (not controlled_stop or report.get('source_r1_wearer_right') is not True
                or report.get('r0_crown_continue') is not True):
            raise ValueError('Facing rotation requires the operator-drained lateral terminal')
    elif continued_face_wearer:
        if (closure!=('uncertain','r1_face_wearer_native_motion_stop') or report.get('error') is not None
                or report.get('source_r1_face_wearer') is not True or report.get('r0_crown_continue') is not True):
            raise ValueError('Continued rotation requires the terminal of the preceding clockwise turn')
    elif held_extension or forward_held:
        if (closure!=('operator_feedback','r1_face_wearer_operator_feedback') or report.get('error') is not None
                or report.get('source_r1_face_wearer') is not True
                or report.get('source_r1_face_wearer_continuation') is not True
                or report.get('terminal_r0_gripper_closed') is not True
                or report.get('terminal_r1_gripper_closed') is not True or report.get('r0_crown_continue') is not True):
            raise ValueError('Continuation requires the operator-stopped clockwise turn with both grips closed')
    elif turn_after_extension:
        if (closure!=('uncertain','r1_held_extension_native_clearance_stop') or report.get('error') is not None
                or report.get('source_r1_held_extension') is not True or report.get('r0_crown_continue') is not True
                or report.get('terminal_r0_gripper_closed') is not True
                or report.get('terminal_r1_gripper_closed') is not True):
            raise ValueError('The rotation handoff requires the settled extension clearance stop with both grips closed')
    elif resume_release:
        if (closure!=('uncertain','r1_release_retract_face_native_motion_stop')
                or report.get('error') is not None or report.get('operator_plan_feedback') is not None
                or report.get('source_r1_release_retract_face') is not True or report.get('r0_crown_continue') is not True
                or report.get('terminal_r0_gripper_closed') is not True or report.get('terminal_r1_gripper_closed') is not False):
            raise ValueError('Recovery requires the exact closed release stop with R0 holding and R1 open')
    elif recovered_frontal_face:
        if (closure!=('error',None) or report.get('operator_plan_feedback') is not None
                or report.get('error')!="ImportError: cannot import name 'atlas_r1_frontal_face' from 'participant.ops' (unknown location)"
                or report.get('source_r1_release_retract_face') is not True or report.get('r0_crown_continue') is not True
                or report.get('source_r1_release_retract_face_resume_open') is not True):
            raise ValueError('Frontal repositioning requires the original module import failure after native recovery and advance')
    elif frontal_face:
        if (closure!=('completed','r1_release_retract_face_alignment_reached')
                or report.get('error') is not None or report.get('operator_plan_feedback') is not None
                or report.get('source_r1_release_retract_face') is not True or report.get('r0_crown_continue') is not True
                or report.get('terminal_r0_gripper_closed') is not True or report.get('terminal_r1_gripper_closed') is not False):
            raise ValueError('Frontal repositioning requires the completed alignment with R0 holding and R1 open')
    elif close_approach:
        if (closure!=('completed','r1_frontal_face_alignment_reached') or report.get('error') is not None
                or report.get('operator_plan_feedback') is not None or report.get('source_r1_frontal_face') is not True
                or report.get('r0_crown_continue') is not True
                or report.get('terminal_r0_gripper_closed') is not True or report.get('terminal_r1_gripper_closed') is not False):
            raise ValueError('The approach must start from completed frontal alignment with R0 holding and R1 open')
    elif clockwise_rear_held:
        if (closure!=('operator_feedback','r1_close_approach_operator_feedback') or report.get('error') is not None
                or report.get('source_r1_close_approach') is not True or report.get('r0_crown_continue') is not True
                or not all(report.get(f'terminal_r{i}_gripper_closed') is True for i in (0,1))):
            raise ValueError('The R0 orbit requires the settled operator stop with both grips held')
    elif release_retract_face:
        if (closure!=('uncertain','r1_gripper_axis_forward_while_holding_native_motion_stop')
                or report.get('error') is not None or report.get('operator_plan_feedback') is not None
                or report.get('source_r1_gripper_axis_forward_while_holding') is not True
                or report.get('r0_crown_continue') is not True
                or not all(report.get(f'terminal_r{i}_gripper_closed') is True for i in (0,1))):
            raise ValueError('Release and repositioning require the exact settled bilateral forward terminal')
    elif pending_guidance or pending_guided_orbit or hem_lower:
        if not controlled_stop or report.get('r0_crown_continue') is not True:
            raise ValueError('Pending guidance terminal requires the approved controlled stop')
    elif pending_check and (closure!=('uncertain','neck_dressing_plan_declined') or report.get('error') is not None):
        raise ValueError('Pending cold review requires the exact closed clearance decline')
    selected_boundary=(selected_plateau and plateau or selected_stop and controlled_stop
                       or selected_timeout and reviewed_timeout or selected_final and
                       (plateau or complete or controlled_stop or reviewed_timeout or reviewed_no_path or capped or pending_check)
                       or automatic and capped)
    if (not report.get('finished_utc') or report.get('schema')!='phyrc-atlas-paired-branch-v1'
            or report.get('branch_lane')!=lane or report.get('run_id')!=run or type(step) is not int or step<=0
            or not (plateau or complete or request or selected_boundary)):
        raise ValueError('No eligible closed physical lane terminal')
    if selected_terminal and (expected_step is not None and step!=expected_step or not selected_boundary):
        raise ValueError('Selected starting pose differs from its independently reviewed terminal boundary')
    parent_path=out/parent
    if automatic and (parent_path.resolve()!=parent_path or not parent_path.is_file()):
        raise ValueError('Automatic handoff requires a canonical parent continuity descriptor')
    parent_hash=sha256(parent_path)
    base=sources.read_source(parent_path)
    if automatic and (base.get('target_run')!=run or base.get('branch_lane')!=lane
                      or base.get('terminal_continuity') is not True):
        raise ValueError('Automatic handoff parent belongs to a different run or lane')
    if (pending_retreat or pending_crown) and (base.get('target_run')!=run or base.get('branch_lane')!=lane
                                              or base.get('periodic_source') is not True):
        raise ValueError('Pending handoff requires the original same-lane periodic parent')
    if pending_orbit and (base.get('target_run')!=run or base.get('branch_lane')!=lane
                           or base.get('post_action_review_pending') is not True or base.get('source_step')!=4):
        raise ValueError('Pending orbit requires the original same-lane retreat parent')
    if pending_rear and (base.get('target_run')!=run or base.get('branch_lane')!=lane
                         or base.get('periodic_source') is not True or base.get('source_step')!=150
                         or base.get('r0_rear_guide') is not True or base.get('anchor_robot')!=0):
        raise ValueError('Pending rear terminal requires the original same-lane R0 rear parent')
    if pending_wrist or pending_lower or pending_guidance or pending_guided_orbit:
        parent_profile=profile if pending_guidance or pending_guided_orbit else 'r0_wrist_probe' if pending_wrist else 'r0_arm_lower'
        if (base.get('target_run')!=run or base.get('branch_lane')!=lane
                or base.get(parent_profile) is not True or base.get('anchor_robot')!=0
                or not base.get('source_r0_rear_geometry')
                or base.get('source_r0_rear_geometry')!=report.get('r0_rear_geometry')):
            raise ValueError('Pending terminal requires the original same-lane rear geometry')
    if pending_guided_orbit and (base.get('r0_autonomous_review') is not True
                                  or base.get('display_step_offset')!=(report.get('display_step_offset') if blue_regrasp else 0)
                                  or base.get('source_guidance_phase')!=phase
                                  or blue_regrasp and base.get('source_r1_orbit_view') is not True):
        raise ValueError('Guided continuation requires the original approved rear orbit source')
    if hem_lower and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('r0_autonomous_review') is not True or report.get('r0_autonomous_review') is not True
            or base.get('r0_approach_and_lower') is not True or report.get('display_step_offset')!=0
            or base.get('source_guidance_phase')!=hem_lower['phase']
            or report.get('source_guidance_phase')!=hem_lower['phase']
            or report.get('r1_hem_phase')!='r1_hem_approach' or report.get('review_every_transitions')!=40
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or not base.get('source_r0_rear_geometry')
            or base['source_r0_rear_geometry']!=report.get('r0_rear_geometry')
            or (report.get('terminal_slot') or {}).get('sha256')!=hem_lower['slot_sha256']):
        raise ValueError('The selected hem terminal differs from its approved lane, model, geometry or physical slot')
    if native_lower and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_operator_r0_lower') is not True or base.get('r0_autonomous_review') is not True
            or report.get('source_guidance_phase')!=continuous_lower['phase'] or report.get('review_every_transitions')!=40
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or base.get('source_r0_rear_geometry')!=report.get('r0_rear_geometry')
            or (report.get('terminal_slot') or {}).get('sha256')!=continuous_lower['slot_sha256']):
        raise ValueError('The continued descent must retain the prior left terminal and lane settings')
    if rear_orbit_after_lower:
        feedback=report.get('operator_plan_feedback') or {}
        feedback_step=feedback.get('step')
        if (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
                or base.get('source_continuous_r0_lower') is not True or not base.get('source_r0_rear_geometry')
                or base.get('source_guidance_phase')!=report.get('source_guidance_phase')
                or report.get('review_every_transitions')!=40 or report.get('lower_review_origin')!=0
                or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
                or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
                or (report.get('terminal_slot') or {}).get('sha256')!=R0_REAR_ORBIT_SOURCE['slot_sha256']
                or type(feedback_step) is not int or sha256(folder/'frames'/f'{feedback_step:06d}.jpg')!=feedback.get('frame_sha256')):
            raise ValueError('The orbit source differs from the approved left terminal, feedback or inherited geometry')
    if faster_orbit and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_orbit_dress_over_head') is not True or not base.get('source_r0_rear_geometry')
            or base.get('source_guidance_phase')!=REAR_ORBIT_PHASE or report.get('source_guidance_phase')!=REAR_ORBIT_PHASE
            or base['source_r0_rear_geometry']!=report.get('r0_rear_geometry') or report.get('review_every_transitions')!=40
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=faster_orbit['slot_sha256']):
        raise ValueError('The faster orbit source differs from the selected 400 terminal or its inherited geometry')
    if resumed_orbit and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_continuous_r0_retract') is not True or not base.get('source_r0_rear_geometry')
            or base.get('source_guidance_phase')!=REAR_ORBIT_PHASE or report.get('source_guidance_phase')!=REAR_ORBIT_PHASE
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=resumed_orbit['slot_sha256']):
        raise ValueError('The resumed orbit source differs from the selected terminal or its inherited geometry')
    if forward_slacken and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_orbit_dress_over_head') is not True or base.get('source_orbit_speed_scale')!=1.10
            or not base.get('source_r0_rear_geometry') or base['source_r0_rear_geometry']!=report.get('r0_rear_geometry')
            or base.get('source_guidance_phase')!=phase or report.get('source_guidance_phase')!=phase
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=R0_FORWARD_SLACKEN_SOURCE['slot_sha256']):
        raise ValueError('The forward relief source differs from the selected left terminal or its inherited geometry')
    if orbit_after_forward and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_orbit_dress_over_head') is not True or base.get('source_forward_slacken') is not True
            or not base.get('source_r0_rear_geometry')
            or base.get('source_guidance_phase')!=REAR_ORBIT_PHASE or report.get('source_guidance_phase')!=REAR_ORBIT_PHASE
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=orbit_after_forward['slot_sha256']):
        raise ValueError('Clockwise overhead continuation requires the approved same-lane forward terminal and geometry')
    if outward_view and (
            base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get(outward_parent_flag) is not True
            or continuous_outward_parent and (base.get('source_r1_outward_until_feedback') is not True
                                                or report.get('source_r1_outward_until_feedback') is not True)
            or base.get('source_guidance_phase')!=R1_BLUE_EDGE_VIEW_PHASE
            or report.get('source_guidance_phase')!=R1_BLUE_EDGE_VIEW_PHASE
            or yaw_continuation and (base.get('source_r1_clockwise_yaw') is not True
                                      or report.get('source_r1_clockwise_yaw') is not True
                                      or base.get('source_r1_outward_until_feedback') is not True
                                      or report.get('source_r1_outward_until_feedback') is not True)
            or not base.get('source_r0_rear_geometry') or base['source_r0_rear_geometry']!=report.get('r0_rear_geometry')
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=outward_view['slot_sha256']):
        raise ValueError('The outward R1 source differs from the approved terminal or its inherited geometry')
    if continuous_outward_parent:
        expected_forward=AUTONOMOUS_GUIDANCE_STARTS[run].get('r1_forward_line') is True
        if any((evidence.get('source_r1_forward_line') is True)!=expected_forward for evidence in (base,report)):
            raise ValueError('The held endpoint does not match the original R1 movement profile')
    vertical_parent=yaw_after_vertical or continuous_arm_extension
    if vertical_parent and (base.get('target_run')!=run or base.get('branch_lane')!=lane
            or base.get('anchor_robot')!=0 or base.get('source_r1_vertical_yellow_grasp') is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or base['source_r0_rear_geometry']!=report.get('r0_rear_geometry')
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=vertical_parent['slot_sha256']):
        raise ValueError('The vertical R1 endpoint differs from the approved terminal and inherited geometry')
    if grasp_at_pose and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_continuous_arm_extension') is not True
            or any(item.get('source_guidance_phase')!=R1_CONTINUOUS_ARM_EXTENSION_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('review_every_transitions')!=40
            or report.get('display_step_offset')!=0 or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=grasp_at_pose['slot_sha256']):
        raise ValueError('The extension endpoint differs from the exact approved R1 close-only handoff')
    if direct_operator_grasp and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get(direct_operator_parent_flag) is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=direct_operator_grasp['slot_sha256']):
        raise ValueError('The operator-authorized R1 close differs from its exact endpoint or original geometry')
    if holding_yaw and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get(holding_parent_flag) is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or report.get('review_every_transitions')!=40 or report.get('display_step_offset')!=0
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=holding_yaw['slot_sha256']):
        raise ValueError('The operator-authorized R1 holding turn differs from its exact endpoint or inherited geometry')
    if wearer_right and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_gripper_view_right_continuation') is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=wearer_right['slot_sha256']):
        raise ValueError('The lateral handoff must inherit its exact prior terminal and wearer axis')
    if face_wearer and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_wearer_right') is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=face_wearer['slot_sha256']):
        raise ValueError('The facing handoff must inherit its exact lateral terminal and wearer center')
    yaw_terminal=continued_face_wearer or held_extension or forward_held
    if yaw_terminal and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_face_wearer') is not True
            or (base.get('source_r1_face_wearer_continuation') is True)!=bool(held_extension or forward_held)
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=yaw_terminal['slot_sha256']):
        raise ValueError('The yaw handoff must preserve its exact prior terminal and wearer center')
    if turn_after_extension and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_held_extension') is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'
            or (report.get('terminal_slot') or {}).get('sha256')!=turn_after_extension['slot_sha256']):
        raise ValueError('The rotation handoff must preserve its exact extension terminal and wearer center')
    if (release_retract_face or frontal_face) and (base.get('target_run')!=run or base.get('branch_lane')!=lane
            or base.get('anchor_robot')!=0
            or base.get('source_r1_release_retract_face' if resume_release or frontal_face else
                        'source_r1_gripper_axis_forward_while_holding') is not True
            or recovered_frontal_face and base.get('source_r1_release_retract_face_resume_open') is not True
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or not base.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or (report.get('terminal_slot') or {}).get('sha256')!=(release_retract_face or frontal_face)['slot_sha256']):
        raise ValueError('Repositioning must inherit the exact settled source and wearer center')
    if close_approach and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_frontal_face') is not True or not base.get('source_r0_rear_geometry')
            or report.get('r0_rear_geometry',base['source_r0_rear_geometry'])!=base['source_r0_rear_geometry']
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or (report.get('terminal_slot') or {}).get('sha256')!=close_approach['slot_sha256']):
        raise ValueError('The approach must inherit the exact native frontal terminal and wearer geometry')
    if clockwise_rear_held and (base.get('target_run')!=run or base.get('branch_lane')!=lane or base.get('anchor_robot')!=0
            or base.get('source_r1_close_approach') is not True or not base.get('source_r0_rear_geometry')
            or report.get('r0_rear_geometry')!=base['source_r0_rear_geometry']
            or any(item.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE for item in (base,report))
            or (report.get('terminal_slot') or {}).get('sha256')!=clockwise_rear_held['slot_sha256']):
        raise ValueError('The R0 orbit must inherit the exact native approach terminal and wearer geometry')
    if (report.get('source_run')!=base['source_run'] or report.get('source_step')!=base['source_step']
            or report.get('source_slot_sha256')!=base['slot_sha256'] or report.get('source_gate')!=base['source_gate']):
        raise ValueError('Lane terminal originates from a different source')
    slot_hash=(report.get('terminal_slot') or {}).get('sha256')
    data=_terminal_evidence(out,number,run,step,slot_hash,parent.as_posix(),parent_hash,continuity=True,request=request,
                            pending_check=pending_check)
    if rear_orbit_after_lower:
        data['source_r0_rear_geometry']=base['source_r0_rear_geometry']
    if faster_orbit:
        data['source_r0_rear_geometry']=base['source_r0_rear_geometry']
    if resumed_orbit:
        data.update(source_r0_rear_geometry=base['source_r0_rear_geometry'],
                    source_guidance_motion=prior_alternate_orbit_motion(out,base))
    if forward_slacken:
        data['source_r0_rear_geometry']=base['source_r0_rear_geometry']
    if orbit_after_forward:
        # Left 119 stopped mid-pulse. Its preceding settled action is the latest qualified orbit motion.
        prior=base if lane=='left' else sources.read_source(out/base['parent_source'])
        motion_step=prior['source_step']-2 if lane=='left' else prior['source_step']
        data.update(source_r0_rear_geometry=base['source_r0_rear_geometry'],
                    source_guidance_motion=prior_alternate_orbit_motion(out,prior,step=motion_step))
    if (outward_view or vertical_parent or grasp_at_pose or direct_operator_grasp or holding_yaw
            or wearer_right or face_wearer or yaw_terminal or turn_after_extension or release_retract_face or frontal_face
            or close_approach or clockwise_rear_held):
        data['source_r0_rear_geometry']=base['source_r0_rear_geometry']
    if pending_wrist:
        if report['plan_hold'].get('frame_sha256')!=data['source_frame_sha256']:
            raise ValueError('Pending wrist terminal differs from the exact held frame')
    if pending_wrist or pending_lower or pending_guidance or pending_guided_orbit:
        data['source_r0_rear_geometry']=base['source_r0_rear_geometry']
    if pending_guided_orbit and not blue_regrasp and base.get('source_r1_parked'):
        data['source_r1_parked']=base['source_r1_parked']
    if orbit_resume:
        data.update(source_guidance_phase=phase,source_display_step=step+report['display_step_offset'],
                    display_step_offset=0)
    if orbit_view:
        data.update(source_guidance_phase=phase,source_display_step=step,source_r1_orbit_view=True)
    if blue_regrasp:
        exact_review=report['review_slots'][-1]
        if (exact_review['step']!=step or exact_review['slot_sha256']!=data['slot_sha256']
                or exact_review['frame_sha256']!=data['source_frame_sha256']):
            raise ValueError('Regrasp continuation requires the identical settled and independently reviewed final slot')
        data.update(source_guidance_phase='r1_blue_hem_regrasp',source_display_step=step+report['display_step_offset'],
                    display_step_offset=0)
    review=data['reference_review']
    if request:
        # Operator selection attests the saved physical geometry only. Re-establish support and garment
        # position at the child's actual cold reset, even if the parent completed a positive earlier gain.
        data.update(terminal_continuity=True,branch_lane=lane,closure_reason=report.get('closure_reason') or report['status'],
                    operator_request=(folder/OPERATOR_CLOSE).relative_to(out).as_posix(),
                    operator_request_sha256=sha256(folder/OPERATOR_CLOSE),post_action_review_pending=not bool(review),
                    garment_entry_levels=dict.fromkeys(forearm.SIDES,0),forearm_positions=dict(forearm.EMPTY),
                    covered_white_stripes={})
        return data
    if plateau:
        from participant.ops.atlas_branch import recorded_draw_window
        held=report.get('plan_hold') or {}
        qc=practice.read(folder/'rollout/validation.json').get('draw_window') or {}
        summary=report.get('draw_summary') or {}
        native_counts=recorded_draw_window(folder/'rollout/policy.hdf5',practice.read(folder/'actions.json'))
        if (held.get('outcome')!='plateau' or held.get('status')!='released' or held.get('step')!=step
                or held.get('frame_sha256')!=data['source_frame_sha256'] or not held.get('evidence')
                or held['evidence']!=str(report.get('closure_evidence',''))[:1200]
                or native_counts!=qc or qc.get('draw_window_transitions',0)<forearm.MIN_DRAW_WINDOW_TRANSITIONS
                or not all(qc.get(k)==summary.get(k) for k in ('draw_window_transitions','active_draw_transitions','draw_settle_transitions'))):
            raise ValueError('No independently assessed plateau at the final physical boundary')
    gain=report.get('verified_end_source')
    if gain:
        expected=folder/'end-source.json'
        if out/gain!=expected or sha256(expected)!=report.get('verified_end_source_sha256'):
            raise ValueError('Changed independently verified gain on this lane')
        base=sources.read_source(expected)
        if (base['kind']!='verified_end' or base['source_run']!=run or not 0<base['source_step']<=step
                or base['parent_source_sha256']!=parent_hash or base['parent_source']!=parent.as_posix()):
            raise ValueError('Independent gain belongs to a different lane or parent')
        data.update(verified_gain_source=gain,verified_gain_source_sha256=sha256(expected))
    elif complete:
        raise ValueError('The claimed completed target lacks a cold-verified gain')
    # Carry only the minimum relationship established by the previous donor (or by its cold-verified gain).
    for key,default in (('wrist_levels',dict.fromkeys(forearm.SIDES,0)),
                        ('garment_entry_levels',dict.fromkeys(forearm.SIDES,0)),('forearm_positions',forearm.EMPTY)):
        levels=base.get(key,default)
        if not pending_check and any(review.get(key,{}).get(s,-1)<v for s,v in levels.items()):
            raise ValueError('The final camera review lost a verified donor relationship')
        data[key]=dict(levels)
    landmarks=base.get('covered_white_stripes',{})
    same_gain=bool(gain and base['source_step']==step and base['source_frame_sha256']==data['source_frame_sha256'])
    if not (pending_check or same_gain) and not forearm.stripe.retained(landmarks,review):
        raise ValueError('The final boundary lost a cold-verified covered stripe')
    if complete and (not same_gain or base['source_gate']!=review.get('earned_gate')):
        raise ValueError('The claimed final anatomical stage was not independently retained')
    closure_reason=report.get('closure_reason')
    if pending_rear:
        closure_reason='terminal_review_timeout' if number==87 else 'actor_timeout_with_pending_final_review'
    elif pending_lower:
        closure_reason='actor_timeout_with_pending_final_review'
    elif selected_stop or selected_final and controlled_stop:
        closure_reason=report['reason']
    elif selected_timeout or selected_final and reviewed_timeout:
        closure_reason='actor_timeout_after_reviewed_terminal'
    last_draw_side=review.get('draw_side') or (review.get('action_side') if report.get('fast_elbow_review') else None)
    data.update(terminal_continuity=True,operator_selected=False,branch_lane=lane,source_gate=base['source_gate'],
                covered_white_stripes=landmarks,last_draw_side=last_draw_side or base.get('last_draw_side'),
                closure_reason=closure_reason)
    if automatic:
        data.update(automatic_continuity=True,target_run=target_run,post_action_review_pending=False)
    elif selected_terminal:
        receipt_path=folder/selection_name
        if receipt_path.resolve()!=receipt_path:
            raise ValueError('Terminal selection receipt must be canonical')
        frozen=selection is None
        selected=practice.read(receipt_path) if frozen else selection
        approved=datetime.fromisoformat(selected['selected_utc'])
        finished=datetime.fromisoformat(report['finished_utc'])
        if (selected.get('schema')!='phyrc-atlas-operator-terminal-selection-v1' or selected.get('source_run')!=run
                or selected.get('target_run')!=target_run or type(selected.get('source_step')) is not int
                or selected['source_step']!=step or selected.get('slot_sha256')!=slot_hash
                or selected.get('source_report_sha256')!=data['source_report_sha256']
                or approved.tzinfo is None or finished.tzinfo is None or approved<finished):
            raise ValueError('Selection does not match the closed terminal and its explicit handoff')
        data.update(operator_selected=True,target_run=target_run,post_action_review_pending=pending_check is not None,
                    operator_selection=receipt_path.relative_to(out).as_posix(),
                    operator_selection_sha256=sha256(receipt_path) if frozen else None)
        if close_approach or clockwise_rear_held:
            data.update(post_action_review_pending=False,recheck_terminal_support=False)
            if close_approach and close_approach.get('close_approach_startup_predecessor'):
                data['source_startup_retry']=close_approach_startup_retry_evidence(out,close_approach)
            if clockwise_rear_release:
                data.update(source_r1_release_before_r0_clockwise_rear=True,
                            source_prior_orbit_stop=clockwise_rear_restart_evidence(out,clockwise_rear_release))
            elif shared_forward_held:
                data['source_prior_orbit_stop']=clockwise_rear_restart_evidence(out,shared_forward_held)
        if final_target==R0_LOWER_RETRY_RUN:
            data['source_operator_r0_lower']=True
        if continuous_lower:
            data['source_continuous_r0_lower']=True
            if continuous_lower.get('reconstruct_r0_lower'):
                data.update(source_reconstruct_r0_lower=True,source_reconstruction=lower_reconstruction_evidence(out,continuous_lower))
    if final_target==REAR_ORBIT_TARGET:
        prior_path=out/REAR_ORBIT_PRIOR
        prior=sources.read_source(prior_path)
        prior_hash=sha256(prior_path)
        prior_report=practice.read(out/'atlas-continuations/atlas-demo0095-a01/report.json')
        receipt_fields={'target_run','operator_selection','operator_selection_sha256'}
        if (prior_hash!=REAR_ORBIT_PRIOR_SHA256 or prior.get('target_run')!='atlas-demo0095-a01'
                or {k:v for k,v in data.items() if k not in receipt_fields}
                !={k:v for k,v in prior.items() if k not in receipt_fields}
                or prior_report.get('run_id')!=prior['target_run'] or prior_report.get('branch_lane')!=lane
                or prior_report.get('source_run')!=data['source_run'] or prior_report.get('source_step')!=data['source_step']
                or prior_report.get('source_slot_sha256')!=data['slot_sha256']
                or prior_report.get('source_reference_frame')!=data['source_frame']
                or prior_report.get('parent_source')!=REAR_ORBIT_PRIOR.as_posix()
                or prior_report.get('source_identity_sha256')!=prior_hash or prior_report.get('parent_source_sha256')!=prior_hash):
            raise ValueError('Rear orbit must use the exact original Atlas 95 starting pose')
        data.update(r0_autonomous_review=True,display_step_offset=0,source_guidance_phase='r0_clockwise_rear_orbit',
                    source_reused_start=REAR_ORBIT_PRIOR.as_posix(),source_reused_start_sha256=prior_hash)
    return data


def zero_terminal_evidence(out, selection=None, *, target_run=ZERO_TARGET_RUN):
    if out!=practice.OUT:
        raise ValueError('Zero-motion terminal requires the canonical campaign directory')
    source_run,lane,_,selection_name,parent_path=ZERO_HANDOFFS[target_run]
    operator_grasp=R1_OPERATOR_GRASP_CONTINUATION_SOURCES.get(target_run)
    r1_source=R1_CONTINUOUS_ARM_EXTENSION_SOURCES.get(target_run) or operator_grasp
    face_wearer_override=R1_FACE_WEARER_LEFT_CLEARANCE_OVERRIDE_SOURCES.get(target_run)
    closure_reason=(face_wearer_override['previous_closure_reason'] if face_wearer_override
                    else 'r1_vertical_yellow_grasp_target_unconfirmed' if r1_source
                    else 'gripper_alignment_no_safe_path')
    folder=out/'atlas-continuations'/source_run
    rollout=folder/'rollout'
    report_path=folder/'report.json'
    terminal_path=folder/'terminal-slot.json'
    receipt_path=folder/selection_name
    frame=folder/'frames/000000.jpg'
    slot=rollout/'checkpoints/terminal-000000/slot_terminal-000000.npz'
    evidence={
        'source_observation':rollout/'slot_reset/after_settle.npz',
        'source_capture':rollout/'capture.json',
        'source_metadata':rollout/'run_metadata.json',
        'source_protocol':rollout/'operator.jsonl',
    }
    actions_path=folder/'actions.json'
    paths=(report_path,terminal_path,receipt_path,frame,slot,actions_path,*evidence.values())
    if any(p.resolve()!=p for p in paths):
        raise ValueError('Zero-motion terminal evidence must be canonical')
    report=practice.read(report_path)
    terminal=practice.read(terminal_path)
    parent=sources.read_source(out/parent_path)
    parent_hash=sha256(out/parent_path)
    frozen=selection is None
    if frozen:
        selection=practice.read(receipt_path)
    selected_utc=datetime.fromisoformat(selection['selected_utc'])
    close_utc=datetime.fromisoformat(report['finished_utc'])
    report_hash=sha256(report_path)
    clock=terminal['simulation_time_s']
    slot_hash=terminal['sha256']
    receipt=verify_checkpoint(slot,source_group=sources.ORIGIN)
    frame_hash=sha256(frame)
    native_receipt_hash=sha256(slot.parent/'receipt.json')
    if (selection.get('schema')!='phyrc-atlas-operator-terminal-selection-v1'
            or selection.get('source_run')!=source_run or selection.get('target_run')!=target_run
            or type(selection.get('source_step')) is not int or selection['source_step']!=0
            or selection.get('slot_sha256')!=slot_hash or selection.get('source_report_sha256')!=report_hash
            or selected_utc.tzinfo is None or close_utc.tzinfo is None or selected_utc<close_utc
            or report.get('run_id')!=source_run or report.get('branch_lane')!=lane
            or report.get('schema')!='phyrc-atlas-paired-branch-v1' or report.get('activity')!='closed'
            or report.get('status')!='uncertain' or report.get('closure_reason')!=closure_reason
            or report.get('physical_started') is not True or report.get('capture_qc') is not False
            or report.get('acknowledged_steps')!=0 or report.get('acknowledged_simulation_time_s')!=clock
            or report.get('terminal_slot')!=dict(saved=True,step=0,sha256=slot_hash)
            or terminal.get('schema')!='phyrc-atlas-terminal-slot-v1' or terminal.get('run_id')!=source_run
            or terminal.get('source_group')!=sources.ORIGIN or terminal.get('slot_path')!=slot.relative_to(out).as_posix()
            or terminal.get('step')!=0 or terminal.get('saved') is not True or terminal.get('physically_verified_end') is not False
            or terminal.get('receipt_sha256')!=native_receipt_hash or terminal.get('frame_sha256')!=frame_hash
            or receipt.get('run_id')!=source_run or receipt.get('key')!='terminal-000000'
            or receipt.get('episode_tick')!=0 or receipt.get('observation_step')!=0 or receipt.get('slot_sha256')!=slot_hash
            or receipt.get('simulation_time_s')!=clock or receipt.get('world_time_s')!=clock
            or receipt.get('slot_path')!='/output/'+slot.relative_to(out).as_posix()):
        raise ValueError('Selected endpoint does not match its genuine zero-tick terminal and approved handoff')
    if (report.get('parent_source')!=parent_path.as_posix() or report.get('parent_source_sha256')!=parent_hash
            or report.get('source_identity_sha256')!=parent_hash or report.get('source_group')!=sources.ORIGIN
            or report.get('source_run')!=parent['source_run'] or report.get('source_step')!=parent['source_step']
            or report.get('source_slot_sha256')!=parent['slot_sha256'] or report.get('source_gate')!=parent['source_gate']
            or report.get('source_reference_frame')!=parent['source_frame']):
        raise ValueError('Zero-motion endpoint belongs to a different parent')
    if r1_source and (slot_hash!=r1_source['slot_sha256'] or report.get('error') is not None
            or report.get('source_r1_straight_cloth_grasp') is not True or parent.get('source_r1_straight_cloth_grasp') is not True
            or parent.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE or parent.get('anchor_robot')!=0
            or parent.get('target_run')!=source_run or parent.get('branch_lane')!=lane
            or report.get('terminal_r1_gripper_closed') is not False
            or not parent.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=parent['source_r0_rear_geometry']
            or report.get('model')!=SOL_MODEL or report.get('review_model')!=SOL_MODEL
            or report.get('effort')!='ultra' or report.get('review_effort')!='ultra'):
        raise ValueError('The approved zero-motion R1 extension requires the actual open terminal and its original geometry')
    if face_wearer_override and (slot_hash!=face_wearer_override['slot_sha256'] or report.get('error') is not None
            or report.get('closure_evidence')!=face_wearer_override['previous_closure_evidence']
            or report.get('operator_plan_feedback') is not None or report.get('decision_count')!=0
            or not all(report.get(f'terminal_r{i}_gripper_closed') is True for i in (0,1))
            or report.get('source_r1_face_wearer') is not True or report.get('source_r1_face_wearer_continuation') is not True
            or parent.get('source_r1_face_wearer') is not True or parent.get('source_r1_face_wearer_continuation') is not True
            or parent.get('source_guidance_phase')!=R1_VERTICAL_YELLOW_GRASP_PHASE or parent.get('anchor_robot')!=0
            or parent.get('target_run')!=source_run or parent.get('branch_lane')!=lane
            or not parent.get('source_r0_rear_geometry') or report.get('r0_rear_geometry')!=parent['source_r0_rear_geometry']):
        raise ValueError('Continued clockwise yaw requires the approved zero-motion terminal and its original closed grasps')
    capture=practice.read(evidence['source_capture'])
    meta=practice.read(evidence['source_metadata'])
    transcript=[json.loads(line) for line in evidence['source_protocol'].read_text().splitlines()]
    requests=2 if r1_source else 1
    if r1_source:
        if (len(transcript)!=5 or transcript[0].get('request',{}).get('tool')!='observe'
                or transcript[0].get('event')!='request_accepted' or transcript[0].get('observation_step')!=0
                or transcript[1].get('event')!='request_finished' or transcript[1].get('tool')!='observe'
                or transcript[1].get('executed_steps')!=0 or transcript[1].get('end_step')!=0):
            raise ValueError('The selected zero-motion R1 endpoint includes an unexpected collection command')
        transcript=transcript[2:]
    if (capture.get('schema')!='participant-live-capture-v2' or capture.get('complete') is not False
            or capture.get('termination_reason')!='operator_finished' or capture.get('steps')!=0 or capture.get('requests')!=requests
            or practice.read(actions_path)!=[] or sha256(actions_path)!=report.get('actions_sha256')
            or len(transcript)!=3 or transcript[0].get('request',{}).get('tool')!='finish_episode'
            or transcript[0].get('event')!='request_accepted' or transcript[0].get('observation_step')!=0
            or transcript[1].get('event')!='request_finished' or transcript[1].get('tool')!='finish_episode'
            or transcript[1].get('executed_steps')!=0 or transcript[1].get('end_step')!=0
            or transcript[2].get('event')!='collection_finished' or transcript[2].get('steps')!=0
            or meta.get('schema')!='participant-collection-run-v1' or meta.get('simulation_time_at_ready_s')!=clock
            or meta.get('source_group')!=sources.ORIGIN
            or meta.get('initial_slot',{}).get('path')!=parent['slot_path']
            or meta.get('initial_slot',{}).get('sha256')!=parent['slot_sha256']):
        raise ValueError('Zero-motion endpoint lacks its motion-free collection and slot-restore receipts')
    review=report.get('source_check') or {}
    with np.load(evidence['source_observation'],allow_pickle=False) as obs:
        if float(obs['simulation_time_s'])!=clock:
            raise ValueError('Public boundary observation clock differs from the saved slot')
        pose=practice.recorded_pose(obs)
        if r1_source:
            from participant.ops import atlas_r1_vertical_yellow as skill

            if not skill.vertical(obs) or atlas_skills.closed_grips(obs)!=[True,False]:
                raise ValueError('The actual zero-motion R1 endpoint must keep the original R0 anchor and vertical open jaws')
    drift=practice.pose_change(parent['reference_pose'],pose)
    if face_wearer_override:
        from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

        origin=out/Path(parent['slot_path']).relative_to('/output')
        verify_r1_holding_attachments(slot,origin,[256,256])
        visual=review.get('independent_visual_review') or {}
        support=(review.get('review_kind')=='face_wearer_native_restore' and review.get('native_restore_checked') is True
                 and review.get('anchor_robot')==0 and review.get('verified_support') is True and review.get('verdict')=='retained'
                 and visual.get('source_support') is True and supported_boundary(visual,pose['gripper_close_command']))
    else:
        support=(review.get('anchor_retained') is True and review.get('anchor_robot')==0 and review.get('verdict')=='anchor_retained'
                 if r1_source else review.get('verdict')=='retained' and supported_boundary(review,pose['gripper_close_command']))
    if (not practice.matching_pose_change(drift,report.get('reset_drift')) or report.get('within_original_pose_limit') is not True
            or not practice.within_pose_limit(drift) or not support):
        raise ValueError('Zero-motion endpoint lost the independently reviewed support or public pose')
    data=dict(schema=sources.SCHEMA,kind='recorded_terminal',operator_selected=True,terminal_continuity=True,
        branch_lane=lane,target_run=target_run,source_run=source_run,source_group=sources.ORIGIN,
        source_step=0,slot_observation_step=0,simulation_time_s=clock,source_gate=parent['source_gate'],
        source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=frame_hash,
        slot_path=receipt['slot_path'],slot_sha256=slot_hash,slot_receipt_sha256=native_receipt_hash,
        terminal_record=terminal_path.relative_to(out).as_posix(),terminal_record_sha256=sha256(terminal_path),
        source_report_sha256=report_hash,source_actions_sha256=report['actions_sha256'],
        parent_source=parent_path.as_posix(),parent_source_sha256=parent_hash,
        reference_pose=pose,reference_review=review,original_fresh_evaluation=False,physically_verified_end=False,
        recheck_terminal_support=True,post_action_review_pending=False,zero_motion=True,source_capture_qc=False,
        closure_reason=report['closure_reason'],operator_selection=receipt_path.relative_to(out).as_posix(),
        operator_selection_sha256=sha256(receipt_path) if frozen else None)
    if operator_grasp:
        data.update(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                    display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=0,
                    source_r1_vertical_yellow_grasp=True,source_r1_straight_cloth_grasp=True,
                    post_action_review_pending=True,source_r0_rear_geometry=parent['source_r0_rear_geometry'])
        for flag in ('r1_operator_extend_and_grasp','r1_operator_yaw_and_grasp'):
            if operator_grasp.get(flag):
                data['source_'+flag]=True
    elif r1_source:
        data.update(r1_continuous_arm_extension_profile(0),post_action_review_pending=True,
                    source_r0_rear_geometry=parent['source_r0_rear_geometry'])
    elif face_wearer_override:
        data.update(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,r0_autonomous_review=True,
                    display_step_offset=0,source_guidance_phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=0,
                    source_r1_vertical_yellow_grasp=True,source_r1_face_wearer=True,source_r1_face_wearer_continuation=True,
                    source_r1_face_wearer_operator_clearance_override=True,post_action_review_pending=True,
                    source_r0_rear_geometry=parent['source_r0_rear_geometry'])
    for key,default in (('wrist_levels',dict.fromkeys(forearm.SIDES,0)),
                        ('garment_entry_levels',dict.fromkeys(forearm.SIDES,0)),('forearm_positions',forearm.EMPTY)):
        minima=parent.get(key,default)
        if any(review.get(key,{}).get(side,-1)<value for side,value in minima.items()):
            raise ValueError('Zero-motion endpoint lost a verified donor relationship')
        data[key]=dict(minima)
    data['covered_white_stripes']=parent.get('covered_white_stripes',{})
    if not forearm.stripe.retained(data['covered_white_stripes'],review):
        raise ValueError('Zero-motion endpoint lost a verified donor stripe')
    for key,path in evidence.items():
        data[key]=path.relative_to(out).as_posix()
        data[f'{key}_sha256']=sha256(path)
    return data


def freeze_lane_terminal(out,run_id):
    """Freeze an eligible same-lane terminal after closure, without running physics."""
    out=Path(out).absolute()
    data=_continuity_evidence(out,run_id)
    path=out/CONTINUITY_DIR/(run_id+'.json')
    if path.resolve()!=path:
        raise ValueError('Continuity descriptor requires its canonical location')
    frozen=sources.put_new(path,data)
    if frozen.stat().st_mode & 0o222:
        frozen.chmod(0o440)
    return frozen


def freeze_automatic_terminal(out,donor_run,target_run):
    """Freeze a closed cap for the immediately following run on the same lane."""
    if (not isinstance(donor_run,str) or not isinstance(target_run,str)
            or not practice.RUN.fullmatch(donor_run) or not practice.RUN.fullmatch(target_run)):
        raise ValueError('Unsupported automatic lane terminal handoff')
    return freeze_lane_terminal(out,_automatic_stem(donor_run,target_run))


def evidence(number=37):
    if number not in SELECTION_PATHS:
        raise ValueError('Unrecognized recorded terminal selection')
    if number==37:
        run,step,slot_hash=RUN,STEP,SLOT_SHA256
        parent='atlas-branches/sources/26-prefix-239.json'
        parent_hash=None
    else:
        run=f'atlas-demo{number:04d}-a01'
        step,slot_hash,parent,parent_hash=PAIRED_SELECTIONS[number]
    return _terminal_evidence(practice.OUT,number,run,step,slot_hash,parent,parent_hash)


def _terminal_evidence(out,number,run,step,slot_hash,parent,parent_hash,*,continuity=False,request=None,selected_timeout=False,
                       pending_check=None):
    folder = out/'atlas-continuations'/run
    capture = folder/'rollout'
    terminal_path = folder/'terminal-slot.json'
    report_path = folder/'report.json'
    validation = capture/'validation.json'
    policy, audit = capture/'policy.hdf5',capture/'audit.hdf5'
    frame = folder/'frames'/f'{step:06d}.jpg'
    key = f'terminal-{step:06d}'
    slot = capture/'checkpoints'/key/f'slot_{key}.npz'
    paths = (terminal_path,report_path,validation,policy,audit,frame,slot)
    if any(path.resolve() != path or not path.is_file() for path in paths):
        raise ValueError('Selected physical terminal source or canonical evidence is missing')
    terminal = practice.read(terminal_path)
    report = practice.read(report_path)
    qc = practice.read(validation)
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    review = report.get('last_review') or {}
    if (continuity and report.get('fast_elbow_review') and review.get('settled_step') != step
            and review.get('verified_support') is True and review.get('contact_issue') == 'stable'):
        action_path=folder/'actions.json'
        if sha256(action_path)==report.get('actions_sha256'):
            review=next((a['independent_review'] for a in reversed(practice.read(action_path))
                         if a.get('settled_step')==step and a.get('independent_review',{}).get('settled_step')==step),review)
    require_final_review=not (request or selected_timeout or pending_check)
    pending_metadata={}
    levels = dict(left_wrist=0,right_wrist=0)
    clock = terminal['simulation_time_s']
    if (terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1' or terminal.get('saved') is not True
            or terminal.get('physically_verified_end') is not False or terminal['source_group'] != sources.ORIGIN
            or terminal['run_id'] != run or terminal['step'] != step or terminal['sha256'] != slot_hash
            or terminal['slot_path'] != slot.relative_to(out).as_posix() or terminal['frame_sha256'] != sha256(frame)
            or terminal['receipt_sha256'] != sha256(slot.parent/'receipt.json') or receipt['run_id'] != run
            or receipt['slot_path'] != '/output/'+slot.relative_to(out).as_posix() or receipt['key'] != key
            or receipt['observation_step'] != step or receipt['episode_tick'] != 12*step
            or receipt['simulation_time_s'] != clock or receipt['world_time_s'] != clock or receipt['slot_sha256'] != slot_hash):
        raise ValueError('Selected physical terminal slot differs from its final receipt, clock or camera')
    if (not report.get('finished_utc') or report.get('capture_qc') is not True
            or not continuity and report.get('status') != ('uncertain' if number==37 else 'budget_exhausted')
            or report['run_id'] != run or report['acknowledged_steps'] != step or report['acknowledged_simulation_time_s'] != clock
            or report.get('parent_source') != parent
            or (parent_hash is not None and report['parent_source_sha256']!=parent_hash)
            or (out/parent).resolve()!=out/parent or sha256(out/report['parent_source']) != report['parent_source_sha256']
            or report.get('terminal_slot') != dict(saved=True,step=step,sha256=slot_hash)
            or not continuity and (report.get('start_gate') != 'carried_to_hands' or report.get('verified_end_source'))
            or require_final_review and (review.get('settled_step') != step or review.get('verified_support') is not True)
            or not continuity and review.get('wrist_levels') != levels
            or qc.get('quality_passed') is not True or qc.get('validated_transitions') != step or qc.get('total_transitions') != step
            or any(qc['sha256'].get(p.name) != sha256(p) for p in (policy,audit))):
        raise ValueError('Selected physical terminal source differs from its closed capture or settled review')
    with h5py.File(policy,'r') as h:
        episode = h['data/demo_0']
        obs = episode['next_obs']
        if len(episode['actions']) != step or float(obs['simulation_time_s'][-1,0]) != clock:
            raise ValueError('Selected physical terminal HDF5 clock or action count differs')
        pose = practice.recorded_pose({key:obs[key][-1] for key in practice.POSE_FIELDS})
        if number in PAIRED_SELECTIONS or continuity:
            actions_path=folder/'actions.json'
            if (not report.get('physical_started') or not continuity and report.get('closure_reason')!='draw_window_without_further_progress'
                    or report.get('source_identity_sha256')!=parent_hash or report.get('source_group')!=sources.ORIGIN
                    or actions_path.resolve()!=actions_path or sha256(actions_path)!=report.get('actions_sha256')
                    or require_final_review and (review.get('source_anchor_lost') is not False or not supported_boundary(review,pose['gripper_close_command']))):
                raise ValueError('Closed native endpoint lacks intact, independently reviewed supports')
            actions=practice.read(actions_path)
            if request:
                review=operator_boundary(request,report,terminal,actions,episode)
            if selected_timeout:
                timeout_boundary(report,actions,episode,step)
                review={}
            if pending_check:
                pending_metadata=pending_check(report,actions,episode) or {}
                review={}
        if (number in PAIRED_SELECTIONS or continuity) and require_final_review:
            last=next((a for a in reversed(actions) if 'applied_action' in a and not a.get('held_without_motion')), {})
            if not last:
                raise ValueError('Missing final physical action at the selected endpoint')
            start,end=last['start_step'],last['action_end_step']
            native=episode['actions']
            applied=np.asarray(last.get('applied_action'),dtype=native.dtype)
            settle=10 if continuity and review.get('gate')=='full_dressing_visual' else 2
            if (last.get('independent_review')!=review or last.get('settled_step')!=step or not 0<=start<end==step-settle
                    or review.get('start_step')!=start or review.get('action_end_step')!=end
                    or not continuity and ((last.get('decision') or {}).get('purpose')!=forearm.PURPOSE or not np.any(applied))
                    or applied.shape!=(2,9) or not np.isfinite(applied).all() or not np.all(native[start:end]==applied.reshape(18))
                    or np.any(native[end:step]) or not np.all(obs['gripper_close_command'][start:step])):
                raise ValueError('Native terminal action or closed-grip settle differs from the review')
    data=dict(schema=sources.SCHEMA,kind='recorded_terminal',operator_selected=True,
                source_run=run,source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,
                source_gate='carried_to_hands',wrist_levels=levels,reference_review=review,reference_pose=pose,
                source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=terminal['frame_sha256'],
                slot_path=receipt['slot_path'],slot_sha256=slot_hash,slot_receipt_sha256=terminal['receipt_sha256'],
                simulation_time_s=clock,terminal_record=terminal_path.relative_to(out).as_posix(),
                terminal_record_sha256=sha256(terminal_path),source_report_sha256=sha256(report_path),
                source_validation_sha256=sha256(validation),source_policy_sha256=qc['sha256'][policy.name],
                source_audit_sha256=qc['sha256'][audit.name],parent_source=report['parent_source'],
                parent_source_sha256=report['parent_source_sha256'],original_fresh_evaluation=False,
                physically_verified_end=False)
    if number in PAIRED_SELECTIONS or continuity:
        data.update(recheck_terminal_support=True,source_actions_sha256=report['actions_sha256'])
    data.update(pending_metadata)
    return data


def validate(path,data):
    if path.parent==practice.OUT/CONTINUITY_DIR and path.suffix=='.json':
        if path.resolve()!=path or data!=_continuity_evidence(practice.OUT,path.stem):
            raise ValueError('Lane terminal descriptor differs from its physical source')
        return data
    number=next((n for n,relative in SELECTION_PATHS.items() if path==practice.OUT/relative),None)
    if number is None or path.resolve()!=path or data!=evidence(number):
        raise ValueError('Selected descriptor differs from the original recorded terminal evidence')
    return data


def create_source(number=37):
    data=evidence(number)
    path = sources.put_new(practice.OUT/SELECTION_PATHS[number],data)
    path.chmod(0o440)
    return path


def freeze_operator_selection(source_run,source_step,target_run,descriptor,filename,validate_selection):
    folder=practice.OUT/'atlas-continuations'/source_run
    report=folder/'report.json'
    selection=folder/filename
    if not selection.exists():
        approved=dict(schema='phyrc-atlas-operator-terminal-selection-v1',
            source_run=source_run,source_step=source_step,target_run=target_run,
            slot_sha256=practice.read(report)['terminal_slot']['sha256'],source_report_sha256=sha256(report),
            selected_utc=datetime.now(timezone.utc).isoformat())
        validate_selection(approved)
        sources.put_new(selection,approved)
        selection.chmod(0o440)
    return freeze_lane_terminal(practice.OUT,descriptor)


def select_timeout_terminal(target_run=TIMEOUT_TARGET_RUN):
    """Record the operator's post-close selection of #50's exact terminal for #52."""
    descriptor,filename=TIMEOUT_SELECTIONS[target_run]
    return freeze_operator_selection(TIMEOUT_SOURCE_RUN,TIMEOUT_SOURCE_STEP,target_run,descriptor,filename,
        lambda approval: timeout_evidence(practice.OUT,approval,target_run=target_run))


def select_plateau_terminal():
    """Record the operator's selection of #49's final plateau for #51."""
    return freeze_operator_selection(PLATEAU_SOURCE_RUN,PLATEAU_SOURCE_STEP,PLATEAU_TARGET_RUN,
        PLATEAU_DESCRIPTOR,PLATEAU_SELECTION,
        lambda approval: _continuity_evidence(practice.OUT,PLATEAU_DESCRIPTOR,selection=approval))


def select_stopped_terminal():
    """Record the operator's selection of #52's controlled-stop boundary for #54."""
    return freeze_operator_selection(STOP_SOURCE_RUN,STOP_SOURCE_STEP,STOP_TARGET_RUN,
        STOP_DESCRIPTOR,STOP_SELECTION,
        lambda approval: _continuity_evidence(practice.OUT,STOP_DESCRIPTOR,selection=approval))


def select_zero_terminal(target_run=ZERO_TARGET_RUN):
    """Record an operator selection of a native zero-motion endpoint."""
    source_run,_,descriptor,receipt,_=ZERO_HANDOFFS[target_run]
    return freeze_operator_selection(source_run,0,target_run,descriptor,receipt,
        lambda approval: zero_terminal_evidence(practice.OUT,approval,target_run=target_run))


def select_reviewed_timeout_terminal():
    """Record the operator's selection of #51's last independently reviewed step for #53."""
    return freeze_operator_selection(REVIEWED_TIMEOUT_SOURCE,REVIEWED_TIMEOUT_STEP,REVIEWED_TIMEOUT_TARGET,
        REVIEWED_TIMEOUT_DESCRIPTOR,REVIEWED_TIMEOUT_SELECTION,
        lambda approval: _continuity_evidence(practice.OUT,REVIEWED_TIMEOUT_DESCRIPTOR,selection=approval))


def select_final_terminal(target_run=FINAL_TARGET_RUN):
    """Record the operator's selection of a final settled endpoint."""
    run,_,descriptor,selection,_,_=FINAL_HANDOFFS[target_run]
    closed=practice.read(practice.OUT/'atlas-continuations'/run/'report.json')
    if closed.get('activity')!='closed' or not closed.get('finished_utc'):
        raise ValueError(f'{run} is still collecting; no final terminal can be selected yet')
    return freeze_operator_selection(run,closed['acknowledged_steps'],target_run,descriptor,selection,
        lambda approval: _continuity_evidence(practice.OUT,descriptor,selection=approval))


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--demo',type=int,choices=sorted(SELECTION_PATHS),default=37)
    mode.add_argument('--select-50-for-52',action='store_true',help='Record explicit operator approval of this closed terminal')
    mode.add_argument('--select-50-for-52-retry',action='store_true',help='Record explicit operator approval for retry 52-a02')
    mode.add_argument('--select-49-for-51',action='store_true',help='Record explicit operator approval of the 49 plateau')
    mode.add_argument('--select-52-for-54',action='store_true',help='Record explicit operator approval of the 52 terminal')
    mode.add_argument('--select-54-for-56',action='store_true',help='Record explicit operator approval of the native 54 endpoint')
    mode.add_argument('--select-53-for-55',action='store_true',help='Record explicit operator approval of the native 53 endpoint')
    mode.add_argument('--select-51-for-53',action='store_true',help='Record explicit operator approval of the reviewed 51 endpoint')
    mode.add_argument('--select-55-for-57',action='store_true',help='Record explicit operator approval of the closed 55 endpoint')
    mode.add_argument('--select-56-for-58',action='store_true',help='Record explicit operator approval of the closed 56 endpoint')
    mode.add_argument('--select-57-for-59',action='store_true',help='Record explicit operator approval of the closed 57 endpoint')
    mode.add_argument('--select-58-for-60',action='store_true',help='Record explicit operator approval of the closed 58 endpoint')
    args=cli.parse_args()
    if args.select_50_for_52_retry:
        source=select_timeout_terminal(TIMEOUT_RETRY_RUN)
    elif args.select_50_for_52:
        source=select_timeout_terminal()
    elif args.select_49_for_51:
        source=select_plateau_terminal()
    elif args.select_52_for_54:
        source=select_stopped_terminal()
    elif args.select_54_for_56:
        source=select_zero_terminal()
    elif args.select_53_for_55:
        source=select_zero_terminal(ZERO_LEFT_TARGET)
    elif args.select_51_for_53:
        source=select_reviewed_timeout_terminal()
    elif args.select_55_for_57:
        source=select_final_terminal()
    elif args.select_56_for_58:
        source=select_final_terminal(FINAL_RIGHT_TARGET)
    elif args.select_57_for_59:
        source=select_final_terminal(FINAL_NEXT_LEFT_TARGET)
    elif args.select_58_for_60:
        source=select_final_terminal(FINAL_NEXT_RIGHT_TARGET)
    else:
        source=create_source(args.demo)
    print(source, sha256(source))
