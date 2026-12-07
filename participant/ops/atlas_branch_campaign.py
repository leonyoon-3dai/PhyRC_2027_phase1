"""Durable two-lane rounds with independently verified endpoint inheritance."""
import hashlib
import json
import re
from participant.ops import atlas_groups as groups
from participant.collection.atlas import MILESTONES

SIDES = ('left', 'right')
INITIAL = ('atlas-branches/sources/26-prefix-239.json', 'atlas-branches/sources/26-slot-203.json')
METHODS = ('trace_cuff_edge', 'slacken_then_insert', 'protect_seated_side')
APPROACH_PROFILE_FLAGS = ('r0_verified_approach', 'r1_view_before_r0_approach')
APPROACH_PROFILES = {
    'atlas-demo0095-a01': dict(lane='left', previous='atlas-demo0093-a01', donor='atlas-demo0091-a01',
                              flag='r0_verified_approach'),
    'atlas-demo0096-a01': dict(lane='right', previous='atlas-demo0094-a01', donor='atlas-demo0092-a01',
                              flag='r1_view_before_r0_approach'),
}
AUTONOMOUS_REVIEW_TRANSITIONS = 40
SAME_DEMO_REVIEW_RESUMES = {
    'atlas-demo0095-a02': ('left','atlas-demo0095-a01'),
    'atlas-demo0096-a02': ('right','atlas-demo0096-a01'),
    'atlas-demo0097-a02': ('left','atlas-demo0097-a01'),
    'atlas-demo0098-a02': ('right','atlas-demo0098-a01'),
    'atlas-demo0101-a02': ('left','atlas-demo0101-a01'),
    'atlas-demo0102-a02': ('right','atlas-demo0102-a01'),
}
FIXED_BASE_RESUMES = frozenset(('atlas-demo0097-a02','atlas-demo0098-a02'))
R1_ORBIT_VIEW_RESUMES = frozenset(('atlas-demo0101-a02','atlas-demo0102-a02'))
FIXED_BASE_REAR_ARM_PHASE = 'r0_fixed_base_rear_arm'
BASE_YAW_REAR_PHASE = 'r0_base_yaw_rear'
REAR_ORBIT_PHASE = 'r0_clockwise_rear_orbit'
BLUE_HEM_REGRASP_PHASE = 'r1_blue_hem_regrasp'
LEFT_FRONT_REGRASP_PHASE = 'r1_left_front_regrasp'
FIXED_BASE_BLUE_HEM_PROBE_PHASE = 'r1_fixed_base_blue_hem_probe'
BLUE_HEM_VIEW_CLEARANCE_PHASE = 'r0_blue_hem_view_clearance'
R1_BLUE_EDGE_VIEW_PHASE = 'r1_blue_edge_view'
R1_VERTICAL_YELLOW_GRASP_PHASE = 'r1_vertical_yellow_grasp'
R1_CONTINUOUS_ARM_EXTENSION_PHASE = 'r1_continuous_arm_extension'
R0_LOWER_PAIR = {
    'atlas-demo0109-a01': dict(lane='left', previous='atlas-demo0107-a01', donor='atlas-demo0107-a01', step=240,
        path='atlas-branches/continuity/atlas-demo0107-a01-for-0109-a01.json',
        phase=FIXED_BASE_BLUE_HEM_PROBE_PHASE, source_display_step=240, initial_r0_lower=True,
        slot_sha256='27395efc24accedc63a0e0f58cffb6e01fd38b4e1b33f765aa27b4700269dfc6'),
    'atlas-demo0110-a01': dict(lane='right', previous='atlas-demo0108-a01', donor='atlas-demo0108-a01', step=212,
        path='atlas-branches/continuity/atlas-demo0108-a01-for-0110-a01.json',
        phase=BLUE_HEM_VIEW_CLEARANCE_PHASE, source_display_step=212, initial_r0_lower=True,
        slot_sha256='1c3863a495d03965c199f5948ac4a3f06540a125cda368cee45e7e425ae22c91'),
}
R0_LOWER_RETRY_RUN = 'atlas-demo0109-a02'
R0_LOWER_RETRY = dict(R0_LOWER_PAIR['atlas-demo0109-a01'], previous='atlas-demo0109-a01',
                      path='atlas-branches/continuity/atlas-demo0107-a01-for-0109-a02.json',
                      operator_r0_lower=True)
R0_CONTINUOUS_LOWER_PAIR = {
    'atlas-demo0111-a01': dict(lane='left',previous='atlas-demo0109-a02',donor='atlas-demo0109-a02',step=4,
        path='atlas-branches/continuity/atlas-demo0109-a02-for-0111-a01.json',
        phase=FIXED_BASE_BLUE_HEM_PROBE_PHASE,source_display_step=4,continuous_r0_lower=True,
        slot_sha256='cd831651d95d74caedb2f52b8c1937da2a9bce8270faf1c787c2b3745ae9afb7'),
    'atlas-demo0112-a01': dict(R0_LOWER_PAIR['atlas-demo0110-a01'],previous='atlas-demo0110-a01',
        path='atlas-branches/continuity/atlas-demo0108-a01-for-0112-a01.json',
        continuous_r0_lower=True,reconstruct_r0_lower=True),
}
R0_REAR_ORBIT_RUN = 'atlas-demo0113-a01'
R0_REAR_ORBIT_SOURCE = dict(lane='left',previous='atlas-demo0111-a01',donor='atlas-demo0111-a01',step=68,
    path='atlas-branches/continuity/atlas-demo0111-a01-for-0113-a01.json',phase=REAR_ORBIT_PHASE,source_display_step=68,
    orbit_dress_over_head=True,
    slot_sha256='c8dccda425b837214e210b0b2b11feff761001fe2120d0e8e6533d4e29c0e112')
R0_REAR_ORBIT_RIGHT_RUN = 'atlas-demo0114-a01'
R0_REAR_ORBIT_RIGHT_SOURCE = dict(lane='right',previous='atlas-demo0112-a01',donor='atlas-demo0112-a01',step=44,
    path='atlas-branches/review-slots/atlas-demo0112-a01-step-000044-for-0114-a01.json',
    phase=REAR_ORBIT_PHASE,periodic_source=True,source_display_step=44,orbit_dress_over_head=True,
    slot_sha256='13a7093a612a1983d3d3b4a8d5166c26406abd928a89d64617f2f3a09683b8d6')
R0_FASTER_ORBIT_PAIR = {
    'atlas-demo0115-a01': dict(lane='left',previous='atlas-demo0113-a01',donor='atlas-demo0113-a01',step=400,
        path='atlas-branches/continuity/atlas-demo0113-a01-for-0115-a01.json',
        phase=REAR_ORBIT_PHASE,source_display_step=400,orbit_dress_over_head=True,orbit_speed_scale=1.10,
        slot_sha256='2bda8e4589b51b5f02ce2a107a76d0b8a48ab1c0d9f12f27bbdc8e66b750f075'),
    'atlas-demo0116-a01': dict(lane='right',previous='atlas-demo0114-a01',donor='atlas-demo0114-a01',step=400,
        path='atlas-branches/continuity/atlas-demo0114-a01-for-0116-a01.json',
        phase=REAR_ORBIT_PHASE,source_display_step=400,orbit_dress_over_head=True,orbit_speed_scale=1.10,
        slot_sha256='21518975351a462e6561575374f454d6d652c97d928f9139c2d0a9103e534dcf'),
}
R0_CONTINUOUS_RETRACT_RUN = 'atlas-demo0117-a01'
R0_CONTINUOUS_RETRACT_SOURCE = dict(lane='left',previous='atlas-demo0115-a01',donor='atlas-demo0115-a01',step=40,
    path='atlas-branches/review-slots/atlas-demo0115-a01-step-000040-for-0117-a01.json',
    phase=REAR_ORBIT_PHASE,periodic_source=True,source_display_step=40,continuous_r0_retract=True,
    slot_sha256='cc413b26eb837b53d778d00ac5f4ae10550d82000e277936921ca329f1d864a1')
R0_CONTINUOUS_RETRACT_RIGHT_RUN = 'atlas-demo0118-a01'
R0_CONTINUOUS_RETRACT_RIGHT_SOURCE = dict(lane='right',previous='atlas-demo0116-a01',donor='atlas-demo0116-a01',step=200,
    path='atlas-branches/review-slots/atlas-demo0116-a01-step-000200-for-0118-a01.json',
    phase=REAR_ORBIT_PHASE,periodic_source=True,source_display_step=200,continuous_r0_retract=True,
    slot_sha256='ac5c4a91792a0f0730f4a01987a7d3000adee613d70de7546850f2c4027b2d48')
R0_CONTINUOUS_RETRACT_SOURCES = {R0_CONTINUOUS_RETRACT_RUN:R0_CONTINUOUS_RETRACT_SOURCE,
                                 R0_CONTINUOUS_RETRACT_RIGHT_RUN:R0_CONTINUOUS_RETRACT_RIGHT_SOURCE}
R0_RESUMED_ORBIT_RUN = 'atlas-demo0119-a01'
R0_RESUMED_ORBIT_SOURCE = dict(lane='left',previous='atlas-demo0117-a01',donor='atlas-demo0117-a01',step=80,
    path='atlas-branches/continuity/atlas-demo0117-a01-for-0119-a01.json',
    phase=REAR_ORBIT_PHASE,source_display_step=80,orbit_dress_over_head=True,orbit_speed_scale=1.10,
    slot_sha256='1dde3b1f52655ad61472778d572dda9b3249a1bd63731352caa86b0c1f34dc90')
R0_RESUMED_ORBIT_RIGHT_RUN = 'atlas-demo0120-a01'
R0_RESUMED_ORBIT_RIGHT_SOURCE = dict(lane='right',previous='atlas-demo0118-a01',donor='atlas-demo0118-a01',step=40,
    path='atlas-branches/continuity/atlas-demo0118-a01-for-0120-a01.json',
    phase=REAR_ORBIT_PHASE,source_display_step=40,orbit_dress_over_head=True,orbit_speed_scale=1.10,
    slot_sha256='7dd40bd73791f6c06c8c7727c6d6d4173f07d27aca075783c785e7a8fe73a4fe')
R0_RESUMED_ORBIT_SOURCES = {R0_RESUMED_ORBIT_RUN:R0_RESUMED_ORBIT_SOURCE,
                            R0_RESUMED_ORBIT_RIGHT_RUN:R0_RESUMED_ORBIT_RIGHT_SOURCE}
R0_STRAIGHT_REAR_SOURCES = {
    'atlas-demo0121-a01': dict(lane='left',previous='atlas-demo0119-a01',donor='atlas-demo0119-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0119-a01-step-000040-for-0121-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,orbit_dress_over_head=True,straight_rear=True,
        slot_sha256='3a0b69702594e0a6248d89da9fe09287626841a8c2434a353622a7960e67fae7'),
    'atlas-demo0122-a01': dict(lane='right',previous='atlas-demo0120-a01',donor='atlas-demo0120-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0120-a01-step-000040-for-0122-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,orbit_dress_over_head=True,straight_rear=True,
        slot_sha256='e43d6885f4da0df0eee848c7001c0ba80d6da8d1732effb87af0b915a88d97e4'),
}
R0_FORWARD_SLACKEN_RUN = 'atlas-demo0123-a01'
R0_FORWARD_SLACKEN_SOURCE = dict(lane='left',previous='atlas-demo0121-a01',donor='atlas-demo0119-a01',step=54,
    path='atlas-branches/continuity/atlas-demo0119-a01-for-0123-a01.json',
    phase=REAR_ORBIT_PHASE,source_display_step=54,orbit_dress_over_head=True,forward_slacken=True,
    slot_sha256='5da55b5c9efafa75eeb90bb609b3a5de3132fe3bbfb592eec0b19e9e3ccf17dd')
R0_FORWARD_SLACKEN_RIGHT_RUN = 'atlas-demo0124-a01'
R0_FORWARD_SLACKEN_RIGHT_SOURCE = dict(lane='right',previous='atlas-demo0122-a01',donor='atlas-demo0122-a01',step=40,
    path='atlas-branches/review-slots/atlas-demo0122-a01-step-000040-for-0124-a01.json',phase=REAR_ORBIT_PHASE,
    periodic_source=True,source_display_step=40,orbit_dress_over_head=True,forward_slacken=True,
    slot_sha256='b1e746cf6f6e99b595522f1b4a76dd39a7a88c5560b1ffe05fea96008d50f0b8')
R0_FORWARD_SLACKEN_SOURCES = {R0_FORWARD_SLACKEN_RUN:R0_FORWARD_SLACKEN_SOURCE,
                              R0_FORWARD_SLACKEN_RIGHT_RUN:R0_FORWARD_SLACKEN_RIGHT_SOURCE}
R0_ORBIT_UNTIL_FEEDBACK_SOURCES = {
    'atlas-demo0125-a01': dict(lane='left',previous='atlas-demo0123-a01',donor='atlas-demo0123-a01',step=40,
        path='atlas-branches/continuity/atlas-demo0123-a01-for-0125-a01.json',phase=REAR_ORBIT_PHASE,
        source_display_step=40,orbit_dress_over_head=True,orbit_until_feedback=True,orbit_speed_scale=1.10,
        slot_sha256='3c7d504c741ae345e2e710b3e068a7e2ea97bc4c237b44bbc5b5d0f0c95cf019'),
    'atlas-demo0126-a01': dict(lane='right',previous='atlas-demo0124-a01',donor='atlas-demo0124-a01',step=40,
        path='atlas-branches/continuity/atlas-demo0124-a01-for-0126-a01.json',phase=REAR_ORBIT_PHASE,
        source_display_step=40,orbit_dress_over_head=True,orbit_until_feedback=True,orbit_speed_scale=1.10,
        slot_sha256='d632f8eb0d8d3f98fb0136e7f466a4c4e8badb01abaad5d8af216d4ac82f4507'),
}
R0_LOWER_AFTER_ORBIT_SOURCES = {
    'atlas-demo0127-a01': dict(lane='left',previous='atlas-demo0125-a01',donor='atlas-demo0125-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0125-a01-step-000040-for-0127-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,continuous_r0_lower=True,orbit_dress_over_head=True,
        slot_sha256='85582c163d09576b27c46136716d760e34a020777e8501679b0b88fd1d0c37c2'),
    'atlas-demo0128-a01': dict(lane='right',previous='atlas-demo0126-a01',donor='atlas-demo0126-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0126-a01-step-000040-for-0128-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,continuous_r0_lower=True,orbit_dress_over_head=True,
        slot_sha256='254ccec6354acc1aec0c940fb3a93bfb5caba11743a573f21a739ca99e8e4e84'),
}
R0_STRAIGHT_REAR_AFTER_LOWER_SOURCES = {
    'atlas-demo0129-a01': dict(lane='left',previous='atlas-demo0127-a01',donor='atlas-demo0127-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0127-a01-step-000040-for-0129-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,orbit_dress_over_head=True,straight_rear=True,
        slot_sha256='ffe8c83a670ee8aa8986e7f5c3cbcfee406ee4ecc828d6a7d0c973b75b44d57f'),
    'atlas-demo0130-a01': dict(lane='right',previous='atlas-demo0128-a01',donor='atlas-demo0128-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0128-a01-step-000040-for-0130-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,orbit_dress_over_head=True,straight_rear=True,
        slot_sha256='ab907b9a065abe86ca5eb255ff614b30e0bb7aceb6a82efdce0b8aa0de1d0c8f'),
}
R0_STRAIGHT_REAR_RETRY_SOURCES = {
    target.removesuffix('-a01')+'-a02': dict(profile,previous=target,
        path=profile['path'].removesuffix('-a01.json')+'-a02.json',retry=True,straight_rear_track_line=True)
    for target,profile in R0_STRAIGHT_REAR_AFTER_LOWER_SOURCES.items()
}
R0_STRAIGHT_REAR_AXIS_REFERENCE = dict(
    path=R0_STRAIGHT_REAR_AFTER_LOWER_SOURCES['atlas-demo0130-a01']['path'],
    sha256='314d4890a5d413ffbddef051855e5ca32acf3e2e6556251ed4f76d8b3de19049')
R0_BASE_YAW_REAR_RUN = 'atlas-demo0131-a01'
R0_BASE_YAW_REAR_SOURCE = dict(lane='left',previous='atlas-demo0129-a02',donor='atlas-demo0129-a02',step=40,
    path='atlas-branches/review-slots/atlas-demo0129-a02-step-000040-for-0131-a01.json',phase=BASE_YAW_REAR_PHASE,
    periodic_source=True,source_display_step=40,source_base_yaw_first_sign=1,
    slot_sha256='99dffe0b7d6fd309021a5101899b1da73ad716ccdd3c3380e6225f1eb2cf9089')
R0_BASE_YAW_REAR_SOURCES = {
    R0_BASE_YAW_REAR_RUN:R0_BASE_YAW_REAR_SOURCE,
    'atlas-demo0132-a01': dict(lane='right',previous='atlas-demo0130-a02',donor='atlas-demo0130-a02',step=120,
        path='atlas-branches/review-slots/atlas-demo0130-a02-step-000120-for-0132-a01.json',phase=BASE_YAW_REAR_PHASE,
        periodic_source=True,source_display_step=120,source_base_yaw_first_sign=1,
        slot_sha256='3943ada03f9ecd401de61b125eb616647e64e6d25bc8fc17d940333f1e61c812'),
}
R0_BASE_YAW_REAR_RETRY_SOURCES = {
    target.removesuffix('-a01')+'-a02': dict(profile,previous=target,
        path=profile['path'].removesuffix('-a01.json')+'-a02.json',retry=True,source_base_yaw_command_magnitude=.045)
    for target,profile in R0_BASE_YAW_REAR_SOURCES.items()
}
R0_FASTER_STRAIGHT_REAR_SOURCES = {
    'atlas-demo0133-a01': dict(lane='left',previous='atlas-demo0131-a01',donor='atlas-demo0129-a02',step=40,
        path='atlas-branches/review-slots/atlas-demo0129-a02-step-000040-for-0133-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=40,orbit_dress_over_head=True,straight_rear=True,
        straight_rear_track_line=True,straight_rear_speed_scale=1.10,
        slot_sha256='99dffe0b7d6fd309021a5101899b1da73ad716ccdd3c3380e6225f1eb2cf9089'),
    'atlas-demo0134-a01': dict(lane='right',previous='atlas-demo0132-a01',donor='atlas-demo0130-a02',step=120,
        path='atlas-branches/review-slots/atlas-demo0130-a02-step-000120-for-0134-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=120,orbit_dress_over_head=True,straight_rear=True,
        straight_rear_track_line=True,straight_rear_speed_scale=1.10,
        slot_sha256='3943ada03f9ecd401de61b125eb616647e64e6d25bc8fc17d940333f1e61c812'),
}
R0_CLOCKWISE_AFTER_STRAIGHT_RUN = 'atlas-demo0136-a01'
R0_CLOCKWISE_AFTER_STRAIGHT_SOURCE = dict(lane='right',previous='atlas-demo0134-a01',donor='atlas-demo0134-a01',step=80,
    path='atlas-branches/review-slots/atlas-demo0134-a01-step-000080-for-0136-a01.json',phase=REAR_ORBIT_PHASE,
    periodic_source=True,source_display_step=80,orbit_dress_over_head=True,
    slot_sha256='24b18feb8773634299185de298c71f0488218714ad11f20dd5859f9cd41e4e58')
R0_CLOCKWISE_AFTER_STRAIGHT_SOURCES = {
    'atlas-demo0135-a01': dict(lane='left',previous='atlas-demo0133-a01',donor='atlas-demo0133-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0133-a01-step-000120-for-0135-a01.json',phase=REAR_ORBIT_PHASE,
        periodic_source=True,source_display_step=120,orbit_dress_over_head=True,
        slot_sha256='2d33bbd4377ee596e4cccf01d20f112c2af879c33ca35225c9852f58d8f3ae13'),
    R0_CLOCKWISE_AFTER_STRAIGHT_RUN:R0_CLOCKWISE_AFTER_STRAIGHT_SOURCE,
}
R1_BLUE_EDGE_VIEW_SOURCES = {
    'atlas-demo0137-a01': dict(lane='left',previous='atlas-demo0135-a01',donor='atlas-demo0133-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0133-a01-step-000120-for-0137-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=120,
        slot_sha256='2d33bbd4377ee596e4cccf01d20f112c2af879c33ca35225c9852f58d8f3ae13'),
    'atlas-demo0138-a01': dict(lane='right',previous='atlas-demo0136-a01',donor='atlas-demo0134-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0134-a01-step-000080-for-0138-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=80,
        slot_sha256='24b18feb8773634299185de298c71f0488218714ad11f20dd5859f9cd41e4e58'),
}
R1_BLUE_EDGE_VIEW_YAW_START_SOURCES = {
    'atlas-demo0139-a01': dict(lane='left',previous='atlas-demo0137-a01',donor='atlas-demo0129-a02',step=40,
        path='atlas-branches/review-slots/atlas-demo0129-a02-step-000040-for-0139-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=40,r1_blue_sleeve_side_view=True,
        slot_sha256='99dffe0b7d6fd309021a5101899b1da73ad716ccdd3c3380e6225f1eb2cf9089'),
    'atlas-demo0140-a01': dict(lane='right',previous='atlas-demo0138-a01',donor='atlas-demo0130-a02',step=120,
        path='atlas-branches/review-slots/atlas-demo0130-a02-step-000120-for-0140-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=120,r1_blue_sleeve_side_view=True,
        slot_sha256='3943ada03f9ecd401de61b125eb616647e64e6d25bc8fc17d940333f1e61c812'),
}
R1_OUTWARD_VIEW_SOURCES = {
    'atlas-demo0141-a01': dict(lane='left',previous='atlas-demo0139-a01',donor='atlas-demo0139-a01',step=132,
        path='atlas-branches/continuity/atlas-demo0139-a01-for-0141-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=132,r1_outward_view_only=True,
        slot_sha256='88c872bd1d9827d42cd48de7eababaaa15a8cfbfcc7d31fc7caab9c282ad4f03'),
    'atlas-demo0142-a01': dict(lane='right',previous='atlas-demo0140-a01',donor='atlas-demo0140-a01',step=80,
        path='atlas-branches/continuity/atlas-demo0140-a01-for-0142-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=80,r1_outward_view_only=True,
        slot_sha256='5a5b5e94b2da878905db327374444bc23e42f63e0a2be176747d4f61cad3f5e5'),
}
R1_CONTINUED_OUTWARD_VIEW_SOURCES = {
    'atlas-demo0143-a01': dict(lane='left',previous='atlas-demo0141-a01',donor='atlas-demo0141-a01',step=16,
        path='atlas-branches/continuity/atlas-demo0141-a01-for-0143-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=16,r1_outward_view_only=True,
        slot_sha256='fa0b080aca626871b686f5a8261af506fe3a6321fe2866e279081d647c966834'),
    'atlas-demo0144-a01': dict(lane='right',previous='atlas-demo0142-a01',donor='atlas-demo0142-a01',step=16,
        path='atlas-branches/continuity/atlas-demo0142-a01-for-0144-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=16,r1_outward_view_only=True,
        slot_sha256='60952d16b36d54b955c07a75f65937cbd13c7cf3571ba46f1e9a8498dd9ebf7e'),
}
R1_OUTWARD_UNTIL_FEEDBACK_SOURCES = {
    'atlas-demo0145-a01': dict(lane='left',previous='atlas-demo0143-a01',donor='atlas-demo0143-a01',step=16,
        path='atlas-branches/continuity/atlas-demo0143-a01-for-0145-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=16,r1_outward_view_only=True,r1_outward_until_feedback=True,
        slot_sha256='ee3f0236c0048f7e86b68fb1c1f6228f3c6caf48f3d871d004b18b4148a4ef54'),
    'atlas-demo0146-a01': dict(lane='right',previous='atlas-demo0144-a01',donor='atlas-demo0144-a01',step=16,
        path='atlas-branches/continuity/atlas-demo0144-a01-for-0146-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=16,r1_outward_view_only=True,r1_outward_until_feedback=True,
        slot_sha256='34221d6d773d152162a119b70247e5df47379fc57d74a151d113e1bf7c2bb67c'),
}
R1_FORWARD_LINE_SOURCES = {
    'atlas-demo0147-a01': dict(lane='left',previous='atlas-demo0145-a01',donor='atlas-demo0145-a01',step=200,
        path='atlas-branches/continuity/atlas-demo0145-a01-for-0147-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=200,r1_outward_view_only=True,r1_outward_until_feedback=True,r1_forward_line=True,
        slot_sha256='589f2f0889c2d97d3be8d95492e1d36c5bf55a51a1239c5cdd5b645bf1753db2'),
}
R1_CLOCKWISE_YAW_SOURCES = {
    'atlas-demo0148-a01': dict(lane='right',previous='atlas-demo0146-a01',donor='atlas-demo0146-a01',step=384,
        path='atlas-branches/continuity/atlas-demo0146-a01-for-0148-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=384,r1_outward_view_only=True,r1_outward_until_feedback=True,r1_clockwise_yaw=True,
        slot_sha256='63df6625914ec521ba3b316538da493e99593d6b531bef54665b944569a52e25'),
    'atlas-demo0149-a01': dict(lane='left',previous='atlas-demo0147-a01',donor='atlas-demo0147-a01',step=240,
        path='atlas-branches/continuity/atlas-demo0147-a01-for-0149-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=240,r1_outward_view_only=True,r1_outward_until_feedback=True,r1_clockwise_yaw=True,
        slot_sha256='9aad1718d98209b400bc553ae14cc322fee356b5e85273ae9247f85b3a2f6432'),
}
R1_CONTINUED_CLOCKWISE_YAW_SOURCES = {
    'atlas-demo0150-a01': dict(lane='right',previous='atlas-demo0148-a01',donor='atlas-demo0148-a01',step=80,
        path='atlas-branches/continuity/atlas-demo0148-a01-for-0150-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=80,r1_outward_view_only=True,r1_outward_until_feedback=True,r1_clockwise_yaw=True,
        r1_clockwise_yaw_continue=True,
        slot_sha256='ccf40c05414333475efed015076bbb682eb17a4403913f3d5ae5df1d2528a0f8'),
    'atlas-demo0151-a01': dict(lane='left',previous='atlas-demo0149-a01',donor='atlas-demo0149-a01',step=40,
        path='atlas-branches/continuity/atlas-demo0149-a01-for-0151-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=40,r1_outward_view_only=True,r1_outward_until_feedback=True,r1_clockwise_yaw=True,
        r1_clockwise_yaw_continue=True,
        slot_sha256='6b37eb10c235d67fb39852b146964e4d846102151723d342dceb65551b219a47'),
}
R1_CLOCKWISE_YAW_START_RETRY_SOURCES = {
    target.removesuffix('-a01')+'-a02': dict(profile,previous=target,retry=True,zero_motion_retry=True,
        path=profile['path'].removesuffix('-a01.json')+'-a02.json')
    for target,profile in R1_CONTINUED_CLOCKWISE_YAW_SOURCES.items()
}
R1_GRIPPER_FORWARD_SOURCES = {
    'atlas-demo0152-a01': dict(lane='right',previous='atlas-demo0150-a02',donor='atlas-demo0150-a02',step=200,
        path='atlas-branches/review-slots/atlas-demo0150-a02-step-000200-for-0152-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=200,r1_outward_view_only=True,r1_outward_until_feedback=True,
        r1_gripper_forward=True,
        slot_sha256='0282584bf5c6ab6171dd62a083c3d91cfb09b5f4b151586b0f773dc16f05fa8b'),
    'atlas-demo0153-a01': dict(lane='left',previous='atlas-demo0151-a02',donor='atlas-demo0151-a02',step=240,
        path='atlas-branches/review-slots/atlas-demo0151-a02-step-000240-for-0153-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=240,r1_outward_view_only=True,r1_outward_until_feedback=True,
        r1_gripper_forward=True,
        slot_sha256='33128edda45dc238272c55b25d09b8a44a29b51f180ae975ceecd690b3b294d5'),
}
R1_CLOCKWISE_AFTER_GRIPPER_FORWARD_SOURCES = {
    'atlas-demo0154-a01': dict(lane='right',previous='atlas-demo0152-a01',donor='atlas-demo0152-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0152-a01-step-000040-for-0154-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=40,r1_outward_view_only=True,r1_outward_until_feedback=True,
        r1_clockwise_yaw=True,r1_clockwise_yaw_continue=True,
        slot_sha256='9f4483cf6daf079674a70106ba5675eacee1946272f9fa244c8de858e30cf3a5'),
    'atlas-demo0155-a01': dict(lane='left',previous='atlas-demo0153-a01',donor='atlas-demo0153-a01',step=200,
        path='atlas-branches/review-slots/atlas-demo0153-a01-step-000200-for-0155-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=200,r1_outward_view_only=True,r1_outward_until_feedback=True,
        r1_clockwise_yaw=True,r1_clockwise_yaw_continue=True,
        slot_sha256='485c45e044e6a0fbc22aa5a29729c6f91eb2d964c06e6c954436e0c76938acc5'),
}
R1_VERTICAL_YELLOW_GRASP_SOURCES = {
    'atlas-demo0156-a01': dict(lane='right',previous='atlas-demo0154-a01',donor='atlas-demo0154-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0154-a01-step-000120-for-0156-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=120,
        r1_vertical_yellow_grasp=True,
        slot_sha256='8d6c9793b4edaf5fb0215e34338f3a4fa5d1cda7ba8afe2af76f324f6c28bf9d'),
    'atlas-demo0157-a01': dict(lane='left',previous='atlas-demo0155-a01',donor='atlas-demo0155-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0155-a01-step-000160-for-0157-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,
        slot_sha256='9841f1e0aa28471478e74dafbe0aa01cb85f890bd5d49a9d63c1ab127de4d958'),
}
R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES = {
    'atlas-demo0158-a01': dict(lane='right',previous='atlas-demo0156-a01',donor='atlas-demo0156-a01',step=136,
        path='atlas-branches/continuity/atlas-demo0156-a01-for-0158-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        source_display_step=136,r1_outward_view_only=True,r1_outward_until_feedback=True,
        r1_clockwise_yaw=True,r1_clockwise_yaw_continue=True,
        slot_sha256='3a72f9f7fa8fd6762873ce7618f0ce7b584740147b3c633310acd8cb92fb1a87'),
}
R1_STRAIGHT_CLOTH_GRASP_SOURCES = {
    'atlas-demo0160-a01': dict(lane='right',previous='atlas-demo0158-a01',donor='atlas-demo0158-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0158-a01-step-000040-for-0160-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_straight_cloth_grasp=True,
        slot_sha256='b0077b87d040f96bbb587725dd0857e3ef7c8bb78829b4eb6cd06c70c31a9994'),
}
R1_CONTINUOUS_ARM_EXTENSION_SOURCES = {
    'atlas-demo0159-a01': dict(lane='left',previous='atlas-demo0157-a01',donor='atlas-demo0157-a01',step=164,
        path='atlas-branches/continuity/atlas-demo0157-a01-for-0159-a01.json',
        phase=R1_CONTINUOUS_ARM_EXTENSION_PHASE,source_display_step=164,r1_continuous_arm_extension=True,
        slot_sha256='5029ae17fbd8856bae9c0c7809a2180882687e0c86fd388e0c5e13db07476f30'),
    'atlas-demo0162-a01': dict(lane='right',previous='atlas-demo0160-a01',donor='atlas-demo0160-a01',step=0,
        path='atlas-branches/continuity/atlas-demo0160-a01-for-0162-a01.json',phase=R1_CONTINUOUS_ARM_EXTENSION_PHASE,
        source_display_step=0,r1_continuous_arm_extension=True,zero_motion_terminal=True,
        slot_sha256='d1771a3f25c5eee03c1a8b0758af22cb993fc6acf63c4b7d3e3d90135d3ab279'),
}
R1_SLOW_CLOCKWISE_YAW_SOURCES = {
    'atlas-demo0161-a01': dict(lane='left',previous='atlas-demo0159-a01',donor='atlas-demo0159-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0159-a01-step-000040-for-0161-a01.json',phase=R1_BLUE_EDGE_VIEW_PHASE,
        periodic_source=True,source_display_step=40,r1_outward_view_only=True,r1_outward_until_feedback=True,
        r1_clockwise_yaw=True,r1_clockwise_yaw_continue=True,r1_slow_clockwise_yaw=True,
        slot_sha256='8708150bcbd3b20766e8b94c97d63a964f4b7216b50db604dc6428e0b31e55f0'),
}
R1_STRAIGHT_CLOTH_GRASP_AFTER_SLOW_YAW_SOURCES = {
    'atlas-demo0163-a01': dict(lane='left',previous='atlas-demo0161-a01',donor='atlas-demo0161-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0161-a01-step-000080-for-0163-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_straight_cloth_grasp=True,
        operator_note_id='fe07390a8d6fd96a04c66dd90f8dcb57d6e80aaf5a5c60437b8fdfd1544728dc',
        slot_sha256='4219cde89ca0973b01483614b2589519bfb45544e3fa18cea3d6c9611897ad70'),
}
R1_STRAIGHT_CLOTH_GRASP_FROM_EARLIER_EXTENSION_SOURCES = {
    'atlas-demo0166-a01': dict(lane='right',previous='atlas-demo0164-a01',donor='atlas-demo0162-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0162-a01-step-000080-for-0166-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_straight_cloth_grasp=True,zero_motion_predecessor=True,
        operator_note_id='a20e9e3662560fc37b14c7f0879d019a1078c641af49883b9f580fa1156184e4',
        previous_terminal_sha256='1ace761d56df92a160708bdad7d19bfe67f1b19272bbb407871fe9b92978ff61',
        slot_sha256='f032cc124d09d2adb303953fed66a382325578592e879c71fb54e4b576d7bfb1'),
}
R1_GRASP_AT_POSE_SOURCES = {
    'atlas-demo0164-a01': dict(lane='right',previous='atlas-demo0162-a01',donor='atlas-demo0162-a01',step=132,
        path='atlas-branches/continuity/atlas-demo0162-a01-for-0164-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=132,r1_vertical_yellow_grasp=True,r1_grasp_at_pose=True,operator_note_step=128,
        operator_note_id='c8c3adb5eff9b26be9a94b404599dbcae280ab721062e55f67c43b023a41778f',
        slot_sha256='139049cbfc7ed6b352a6e57bdc68e99c1eb55d24c9bb8ab1361b21dcd46a88d8'),
}
R1_OPERATOR_GRASP_CONTINUATION_SOURCES = {
    'atlas-demo0165-a01': dict(lane='left',previous='atlas-demo0163-a01',donor='atlas-demo0163-a01',step=0,
        path='atlas-branches/continuity/atlas-demo0163-a01-for-0165-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=0,r1_vertical_yellow_grasp=True,r1_straight_cloth_grasp=True,
        r1_operator_extend_and_grasp=True,zero_motion_terminal=True,
        slot_sha256='3975fc1558d7aeb26c646d28f9706730028f7f5de2ab360aaad5dd4f02dfb256'),
    'atlas-demo0168-a01': dict(lane='right',previous='atlas-demo0166-a01',donor='atlas-demo0166-a01',step=0,
        path='atlas-branches/continuity/atlas-demo0166-a01-for-0168-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=0,r1_vertical_yellow_grasp=True,r1_straight_cloth_grasp=True,
        r1_operator_yaw_and_grasp=True,zero_motion_terminal=True,
        slot_sha256='35858ea36696fe458ba68a61c631a43c428b082a5bde544563461bb148578d3b'),
}
R1_OPERATOR_CLOSE_SOURCES = {
    'atlas-demo0170-a01': dict(lane='right',previous='atlas-demo0168-a01',donor='atlas-demo0168-a01',step=4,
        path='atlas-branches/continuity/atlas-demo0168-a01-for-0170-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=4,r1_vertical_yellow_grasp=True,r1_operator_close=True,
        operator_note_id='9d25e39964148643f5c66c9a9dfd4d6d42c458c3789e1470cb6cc92d9462d54b',
        slot_sha256='29b9d003dd890816ad41114fe3c979083d9d1710e162319632aa1118469265ef'),
}
R1_OPERATOR_EXTEND_THEN_CLOSE_SOURCES = {
    'atlas-demo0167-a01': dict(lane='left',previous='atlas-demo0165-a01',donor='atlas-demo0165-a01',step=12,
        path='atlas-branches/continuity/atlas-demo0165-a01-for-0167-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=12,r1_vertical_yellow_grasp=True,r1_operator_extend_before_close=True,
        operator_note_id='e315a29ac4fecbe014a2b306f749fd2c3638efcb4f06e56cd7f0c42ec757a20e',
        slot_sha256='7c7eaae4f1fcc99106d8b35e6e5b1aa3990550e20b648183467a330cd629a4d5'),
}
R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES = {
    'atlas-demo0169-a01': dict(lane='left',previous='atlas-demo0167-a01',donor='atlas-demo0167-a01',step=48,
        path='atlas-branches/continuity/atlas-demo0167-a01-for-0169-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=48,r1_vertical_yellow_grasp=True,r1_clockwise_yaw_while_holding=True,prior_close_start=20,
        operator_note_id='3e89da168ac57f270621ecbd2463e4b2fbf6db388a4552d77d19e808e66ceee3',
        slot_sha256='b4445e035ea86dbe5819c59ac1e723881cf6392bb25f273bfe78e9a5be9faabd'),
    'atlas-demo0172-a01': dict(lane='right',previous='atlas-demo0170-a01',donor='atlas-demo0170-a01',step=28,
        path='atlas-branches/continuity/atlas-demo0170-a01-for-0172-a01.json',phase=R1_VERTICAL_YELLOW_GRASP_PHASE,
        source_display_step=28,r1_vertical_yellow_grasp=True,r1_clockwise_yaw_while_holding=True,
        operator_note_id='80c4811581ddb90bf4e8c33774e042b2dbd178991a740b31f6ddbe9aca7f47fe',
        slot_sha256='2eea5d15ffa2a43a87446b26b6657729e7c94c4968b570732bd9f8bc8f66dbbe'),
}
R1_CLOCKWISE_FRONT_ORBIT_SOURCES = {
    'atlas-demo0171-a01': dict(lane='left',previous='atlas-demo0169-a01',donor='atlas-demo0169-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0169-a01-step-000160-for-0171-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,r1_clockwise_front_orbit=True,
        operator_note_id='b0a785bd8b80b0350ee27d00cd60eea9d27152893f666bc3212c0e1d67d64f3e',
        slot_sha256='b98327f6b1e83d70210c356bb5a3861d97d18dc70273c6f82162ba9c96350456'),
    'atlas-demo0174-a01': dict(lane='right',previous='atlas-demo0172-a01',donor='atlas-demo0172-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0172-a01-step-000040-for-0174-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_clockwise_front_orbit=True,
        operator_note_id='adf035bb87100dbddd33339b82af09bbe943c8e115f358d163f76ac5fe23a030',
        slot_sha256='eaafa6e66bce8affcda52f3a84cd12d7a0dc75025aea9d11d209bd5ba793c3b7'),
}
R1_GRIPPER_AXIS_BACKAWAY_SOURCES = {
    'atlas-demo0173-a01': dict(lane='left',previous='atlas-demo0171-a01',donor='atlas-demo0171-a01',step=4,
        path='atlas-branches/reconstructed/171-step-000004/source.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,reconstructed_source=True,source_display_step=4,
        r1_vertical_yellow_grasp=True,r1_gripper_axis_backaway=True,
        operator_note_id='ebe05752c069a953567b86c4581a68c6e322973dff9cefaa740ad7a76a5cc688',
        previous_terminal_step=104,previous_terminal_sha256='781ad92fe7058e8a0f14688370e472ba7c3d5dcb5ddaf79cc6bdb57a355f5ff6'),
    'atlas-demo0176-a01': dict(lane='right',previous='atlas-demo0174-a01',donor='atlas-demo0172-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0172-a01-step-000040-for-0176-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_gripper_axis_backaway=True,
        operator_note_id='f166306b155e8b0484c14a20961eb5022259a4ccc778613cb8b294db63f4ab6c',
        previous_terminal_step=84,previous_terminal_sha256='443055ce06b1b5beb6f5eb2df0fbda69528bc666ed433631c7f0b69e3f030221',
        slot_sha256='eaafa6e66bce8affcda52f3a84cd12d7a0dc75025aea9d11d209bd5ba793c3b7'),
}
R1_GRIPPER_AXIS_BACKAWAY_RETRY_SOURCES = {
    'atlas-demo0173-a02': dict(R1_GRIPPER_AXIS_BACKAWAY_SOURCES['atlas-demo0173-a01'],
        previous='atlas-demo0173-a01',path='atlas-branches/reconstructed/171-step-000004/source-for-0173-a02.json',
        retry=True,pre_physics_retry=True,
        slot_sha256='32c736ed80185c067c56d1b05fead448ea99139780ff3386b88d16b09d8eb428'),
}
R1_FORWARD_THEN_CLOCKWISE_YAW_SOURCES = {
    'atlas-demo0178-a01': dict(lane='right',previous='atlas-demo0176-a01',donor='atlas-demo0176-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0176-a01-step-000040-for-0178-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_forward_then_clockwise_yaw=True,
        operator_note_id='70ff3273757464db2612bb88b98ec99ebcc8d8ee6022bd3f619697c19f2d84ae',
        previous_terminal_step=92,previous_terminal_sha256='33d6eb519a383d9c11bd110d2cec16323b069ea1d35305d64aafb2fbb0920531',
        slot_sha256='efba4b2edd8c84d0cfa377e7042e0876f346209819981567e76bb1326a99f218'),
}
R1_GRIPPER_VIEW_LEFT_THEN_CLOCKWISE_YAW_SOURCES = {
    'atlas-demo0175-a01': dict(lane='left',previous='atlas-demo0173-a02',donor='atlas-demo0173-a02',step=40,
        path='atlas-branches/review-slots/atlas-demo0173-a02-step-000040-for-0175-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_gripper_view_left_then_clockwise_yaw=True,
        operator_note_id='58a75d38d8a689f83eb8a97e23791ddb6646134720fa0d51b74f4fb104b2a308',
        previous_terminal_step=40,previous_terminal_sha256='2be592096205c930776d8ceaa71e9b0763b5c2372710a2f0a210ce629f4300e9',
        slot_sha256='2be592096205c930776d8ceaa71e9b0763b5c2372710a2f0a210ce629f4300e9'),
}
R1_GRIPPER_VIEW_LEFT_SOURCES = {
    'atlas-demo0177-a01': dict(lane='left',previous='atlas-demo0175-a01',donor='atlas-demo0173-a02',step=40,
        path='atlas-branches/review-slots/atlas-demo0173-a02-step-000040-for-0177-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_gripper_view_left=True,
        operator_note_id='c4ce3ed75eee300732d4d5884b1b1bf02f2a12bc5150cae84f5b0e1c19ed3894',
        previous_feedback_note_id='ff93cdc95f468c30a27a57512b823f1f01068b2741e26a326f2d7244a374270d',
        previous_terminal_step=152,previous_terminal_sha256='a12e4bbdc34f97e122580226b56de024418f9ae2e8b0ef8867a9254cef64b4c2',
        slot_sha256='2be592096205c930776d8ceaa71e9b0763b5c2372710a2f0a210ce629f4300e9'),
    'atlas-demo0180-a01': dict(lane='right',previous='atlas-demo0178-a01',donor='atlas-demo0178-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0178-a01-step-000080-for-0180-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_gripper_view_left=True,
        operator_note_id='eb04f917a33145ee2bf0db3d7316486a97443c48ebc275dc9a18f308a17e2eec',
        previous_feedback_note_id='22974ed5e7dc06d711beed5e443425708de2c1237c119e794887dcedc7b352e6',
        previous_terminal_step=180,previous_terminal_sha256='4105550de584a86d62318e2bc7ae0126a8a0bf488bbc264cbffee5d3f9791cd8',
        slot_sha256='590dca2f88e299ed9f665fe6dc8a4d7626eb95bcddc9ad19ea88fec8853e1581'),
}
R1_GRIPPER_VIEW_RIGHT_SOURCES = {
    'atlas-demo0179-a01': dict(lane='left',previous='atlas-demo0177-a01',donor='atlas-demo0173-a02',step=40,
        path='atlas-branches/review-slots/atlas-demo0173-a02-step-000040-for-0179-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_gripper_view_right=True,
        operator_note_id='0bc47af766ba431dd044c0dd5d0fed68fe30e359a166e133539abf9e5e783ffd',
        previous_terminal_step=20,previous_terminal_sha256='46ac172d35d2bcb8915705c2d081e891979e98e25de5096c84822091b7999f2d',
        slot_sha256='2be592096205c930776d8ceaa71e9b0763b5c2372710a2f0a210ce629f4300e9'),
    'atlas-demo0182-a01': dict(lane='right',previous='atlas-demo0180-a01',donor='atlas-demo0178-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0178-a01-step-000080-for-0182-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_gripper_view_right=True,
        operator_note_id='a531fc244fc89a580b3e669175819629c75e343f6d85f1aae9ca6bc56de34757',
        previous_terminal_step=36,previous_terminal_sha256='18e79ee19762e02624ca0225f7de7fdcc14fe1391133559344209f4471b3abb0',
        slot_sha256='590dca2f88e299ed9f665fe6dc8a4d7626eb95bcddc9ad19ea88fec8853e1581'),
}
R1_GRIPPER_VIEW_RIGHT_CONTINUATION_SOURCES = {
    'atlas-demo0181-a01': dict(lane='left',previous='atlas-demo0179-a01',donor='atlas-demo0179-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0179-a01-step-000040-for-0181-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_gripper_view_right=True,r1_gripper_view_right_continuation=True,
        operator_note_id='2978e041e10601011154259fc9e989756f7b6938b212564b1f09cbb1577b2e73',
        previous_terminal_step=64,previous_terminal_sha256='30d46f30185afa694da64578795bc3a1215d81ec15c47f93b21a04c58a3d7e71',
        slot_sha256='38a1a15eef019d314855fa9348922b856312ff38b41b22d33c1d7ba836393c46'),
    'atlas-demo0184-a01': dict(lane='right',previous='atlas-demo0182-a01',donor='atlas-demo0182-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0182-a01-step-000040-for-0184-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r1_gripper_view_right=True,r1_gripper_view_right_continuation=True,
        operator_note_id='62e2b20a44cf36a8fc1972e3dd861bee9154f5ca1282e07bfb5bcfbe9d02da7a',
        previous_terminal_step=40,previous_terminal_sha256='46231589dc087fb5789bb2d024de161dc97f6c2ec76921fd3001604b50451eb5',
        slot_sha256='46231589dc087fb5789bb2d024de161dc97f6c2ec76921fd3001604b50451eb5'),
}
R1_WEARER_RIGHT_SOURCES = {
    'atlas-demo0183-a01': dict(lane='left',previous='atlas-demo0181-a01',donor='atlas-demo0181-a01',step=116,
        path='atlas-branches/continuity/atlas-demo0181-a01-for-0183-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=116,
        r1_vertical_yellow_grasp=True,r1_wearer_right=True,
        slot_sha256='f44036182d7c64f32cdb1ee1af81851bb578d6581444a98e1f57e3704c1a8299'),
    'atlas-demo0186-a01': dict(lane='right',previous='atlas-demo0184-a01',donor='atlas-demo0184-a01',step=92,
        path='atlas-branches/continuity/atlas-demo0184-a01-for-0186-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=92,
        r1_vertical_yellow_grasp=True,r1_wearer_right=True,
        slot_sha256='27e28b00e195b7bd195be7679ae6ee4794888c6ef1dd598b2fc03c13531f7b3c'),
}
R1_FACE_WEARER_SOURCES = {
    'atlas-demo0185-a01': dict(lane='left',previous='atlas-demo0183-a01',donor='atlas-demo0183-a01',step=92,
        path='atlas-branches/continuity/atlas-demo0183-a01-for-0185-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=92,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,
        slot_sha256='54bf9f6f39f568e403610a6c8af1bf4379cfe659d23a57c87843429e507bc367'),
    'atlas-demo0188-a01': dict(lane='right',previous='atlas-demo0186-a01',donor='atlas-demo0186-a01',step=58,
        path='atlas-branches/continuity/atlas-demo0186-a01-for-0188-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=58,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,
        slot_sha256='af74a8c91e772a293e65821c07bd8229248fc33fd54b1dddca40ec1cd9c5ee79'),
}
R1_FACE_WEARER_CONTINUATION_SOURCES = {
    'atlas-demo0187-a01': dict(lane='left',previous='atlas-demo0185-a01',donor='atlas-demo0185-a01',step=24,
        path='atlas-branches/continuity/atlas-demo0185-a01-for-0187-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=24,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        slot_sha256='ecf517c12ed555f4c35caf956a41feccbd8141371789271acb9ff5f22e3513d1'),
    'atlas-demo0190-a01': dict(lane='right',previous='atlas-demo0188-a01',donor='atlas-demo0188-a01',step=120,
        path='atlas-branches/continuity/atlas-demo0188-a01-for-0190-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=120,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        slot_sha256='3354ffb070d0abd12dd154bdadb47c8bb110e639abe0b2e10b8c449d44803187'),
}
R1_HELD_EXTENSION_SOURCES = {
    'atlas-demo0189-a01': dict(lane='left',previous='atlas-demo0187-a01',donor='atlas-demo0187-a01',step=204,
        path='atlas-branches/continuity/atlas-demo0187-a01-for-0189-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=204,
        r1_vertical_yellow_grasp=True,r1_held_extension=True,
        operator_note_id='cb59612a551d75e32074add8e3501720569a3b8d80ea743124455aa81cff0033',operator_note_step=200,
        slot_sha256='54d21bd2757a7234bc6c5d419a74408f524e608b9cce42711a736b736115ee24'),
    'atlas-demo0192-a01': dict(lane='right',previous='atlas-demo0190-a01',donor='atlas-demo0190-a01',step=220,
        path='atlas-branches/continuity/atlas-demo0190-a01-for-0192-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=220,
        r1_vertical_yellow_grasp=True,r1_held_extension=True,
        operator_note_id='0ba1175ff06d019ca3d9bb1d3e89fdc0a4a2fd51c7a5a6557e127c02554364cc',operator_note_step=216,
        slot_sha256='778ad25ecaf94c0cddfe8d24f2c0773fa03965a1d8eb4e55ec09752c71f96d25'),
}
R1_FACE_WEARER_RIGHT_REVIEW_SOURCES = {
    'atlas-demo0196-a01': dict(lane='right',previous='atlas-demo0194-a01',donor='atlas-demo0192-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0192-a01-step-000120-for-0196-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=120,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        zero_motion_predecessor=True,face_wearer_clearance_predecessor=True,
        previous_terminal_step=0,previous_terminal_sha256='677831a21f2073da068bcb0652e289ff837ad116b3a9dc5f4004a7ffe86b7eb1',
        donor_terminal_step=132,donor_terminal_sha256='3edbb8f99b0c07e8eda5b11330b14903bf9f6fd2be0ad9c165bb1f603e637cc1',
        slot_sha256='d7da8b6e46019e282ab6b114145480744b05ebb3d0b952547360a8cfa17172d1'),
}
R1_FACE_WEARER_AFTER_EXTENSION_SOURCES = {
    'atlas-demo0191-a01': dict(lane='left',previous='atlas-demo0189-a01',donor='atlas-demo0189-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0189-a01-step-000160-for-0191-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        operator_note_id='fb8b6a92cd2d7161f3a190514829baf2d471577bb1a4af2ebdfc3d89a2db8f85',operator_note_step=192,
        previous_terminal_step=196,previous_terminal_sha256='79c7617a1f6f48f731d58ed4fe51158eea9db883dba38f3d98fa6badf814b813',
        slot_sha256='b3742398f6cf841d1e0366b31c365e7ac2880a7fea04e27affb76315b47cee98'),
    'atlas-demo0194-a01': dict(lane='right',previous='atlas-demo0192-a01',donor='atlas-demo0192-a01',step=132,
        path='atlas-branches/continuity/atlas-demo0192-a01-for-0194-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=132,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        slot_sha256='3edbb8f99b0c07e8eda5b11330b14903bf9f6fd2be0ad9c165bb1f603e637cc1'),
}
R1_FACE_WEARER_LEFT_TERMINAL_SOURCES = {
    'atlas-demo0197-a01': dict(lane='left',previous='atlas-demo0195-a01',donor='atlas-demo0195-a01',step=20,
        path='atlas-branches/continuity/atlas-demo0195-a01-for-0197-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=20,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        slot_sha256='07680393fc6ebbc65c9ba43dde845217831772c5546ca81ee18728bcf7938e03'),
}
R1_FACE_WEARER_LEFT_CLEARANCE_OVERRIDE_SOURCES = {
    'atlas-demo0199-a01': dict(lane='left',previous='atlas-demo0197-a01',donor='atlas-demo0197-a01',step=0,
        path='atlas-branches/continuity/atlas-demo0197-a01-for-0199-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=0,zero_motion_terminal=True,
        r1_vertical_yellow_grasp=True,r1_face_wearer=True,r1_face_wearer_continuation=True,
        r1_face_wearer_operator_clearance_override=True,
        previous_terminal_step=0,previous_terminal_sha256='a8e479750daabd61a44eee7cd682bf2b2b16082f8abad95514b2531f5231efc5',
        previous_closure_reason='r1_face_wearer_native_clearance_stop',
        previous_closure_evidence='The R1 yaw sweep lacks wearer, chair or robot clearance',
        slot_sha256='a8e479750daabd61a44eee7cd682bf2b2b16082f8abad95514b2531f5231efc5'),
}
R1_HELD_EXTENSION_AFTER_YAW_SOURCES = {
    'atlas-demo0193-a01': dict(lane='left',previous='atlas-demo0191-a01',donor='atlas-demo0191-a01',step=200,
        path='atlas-branches/review-slots/atlas-demo0191-a01-step-000200-for-0193-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=200,
        r1_vertical_yellow_grasp=True,r1_held_extension=True,
        operator_note_id='b786ccc5fdbc8c8d601022e13cd50629057f44ea82e67737f598a2da898a7169',operator_note_step=280,
        previous_terminal_step=284,previous_terminal_sha256='7a443e8f518df5d8df1c19295944fea1759289eadd931eb389a1d60d7e697cc0',
        slot_sha256='e080a1f2ff4707edd2e5321b12cc7c77bd672ce5381162efeca124e2e6cc5470'),
}
R1_HELD_EXTENSION_LEFT_REVIEW_RETRY_SOURCES = {
    'atlas-demo0195-a01': dict(R1_HELD_EXTENSION_AFTER_YAW_SOURCES['atlas-demo0193-a01'],
        previous='atlas-demo0193-a01',
        path='atlas-branches/review-slots/atlas-demo0191-a01-step-000200-for-0195-a01.json',
        zero_motion_predecessor=True,held_extension_visual_predecessor=True,
        previous_terminal_step=0,previous_terminal_sha256='989279fe35c58611f8293f3bf81ef34f04b4d42242ba2e4a198b2a9a3fc249ae',
        donor_terminal_step=284,donor_terminal_sha256='7a443e8f518df5d8df1c19295944fea1759289eadd931eb389a1d60d7e697cc0'),
}
R1_HELD_EXTENSION_RIGHT_YAW_REVIEW_SOURCES = {
    'atlas-demo0198-a01': dict(lane='right',previous='atlas-demo0196-a01',donor='atlas-demo0196-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0196-a01-step-000080-for-0198-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_held_extension=True,r1_held_extension_fit_clearance=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='28a7042737a952df8d0f8a39c8aeb164641a833a1e16a90601e10144f590a61e',operator_note_step=248,
        previous_terminal_step=252,previous_terminal_sha256='d31e5f8becc8729ce4eacccd4889e03b8be92c50f894269ee61eb77e8b13e7ae',
        slot_sha256='6e0316ffdd00913a05a5fed05fa3e4589fa30b3fee3c2d1b0f6e9d9145558bea'),
}
R1_HELD_LIFT_SOURCES = {
    'atlas-demo0200-a01': dict(lane='right',previous='atlas-demo0198-a01',donor='atlas-demo0196-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0196-a01-step-000080-for-0200-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_held_lift=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='28a7042737a952df8d0f8a39c8aeb164641a833a1e16a90601e10144f590a61e',operator_note_step=248,
        previous_terminal_step=20,previous_terminal_sha256='5330f840d065a741169d2e65aa1a576fe0a6b439acf0afeb441d1d20553f4bbe',
        previous_closure_reason='r1_held_extension_native_clearance_stop',
        previous_closure_evidence='The R1 telescope sweep lacks wearer, chair or robot clearance',
        donor_terminal_step=252,donor_terminal_sha256='d31e5f8becc8729ce4eacccd4889e03b8be92c50f894269ee61eb77e8b13e7ae',
        slot_sha256='6e0316ffdd00913a05a5fed05fa3e4589fa30b3fee3c2d1b0f6e9d9145558bea'),
}
R1_GRIPPER_AXIS_FORWARD_HELD_SOURCES = {
    'atlas-demo0201-a01': dict(lane='left',previous='atlas-demo0199-a01',donor='atlas-demo0199-a01',step=152,
        path='atlas-branches/continuity/atlas-demo0199-a01-for-0201-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=152,
        r1_vertical_yellow_grasp=True,r1_gripper_axis_forward_while_holding=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='5909dd48a942aa1e09626d472044aab1db3aa6c968e153e085c36543eb424be2',operator_note_step=148,
        previous_terminal_step=152,previous_terminal_sha256='d0a7b61b8d838f5237e6fb6a493a74da65c22e2a1e3485d0da0cf77ed3e965c1',
        slot_sha256='d0a7b61b8d838f5237e6fb6a493a74da65c22e2a1e3485d0da0cf77ed3e965c1'),
    'atlas-demo0202-a01': dict(lane='right',previous='atlas-demo0200-a01',donor='atlas-demo0200-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0200-a01-step-000080-for-0202-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r1_gripper_axis_forward_while_holding=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='17a89aba1e4f509978f315dc2b2e5b0aa160edc74e977f30cd0c8c77957fcdd4',operator_note_step=92,
        previous_terminal_step=96,previous_terminal_sha256='698d799c256aa21e50c906e8968bd321e3c4886a83065f1d3b0c460907f1a040',
        slot_sha256='a08b6adbb3b2983318f167d9aa81614cea396e17483531fcf921ba5852f05ca4'),
}
R1_RELEASE_RETRACT_FACE_SOURCES = {
    'atlas-demo0203-a01': dict(lane='left',previous='atlas-demo0201-a01',donor='atlas-demo0201-a01',step=20,
        path='atlas-branches/continuity/atlas-demo0201-a01-for-0203-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=20,
        r1_vertical_yellow_grasp=True,r1_release_retract_face=True,
        slot_sha256='0f9f187df9f444258bb916d5046ed5de96cd69723473bd3efe03036db44aa237'),
    'atlas-demo0204-a01': dict(lane='right',previous='atlas-demo0202-a01',donor='atlas-demo0202-a01',step=48,
        path='atlas-branches/continuity/atlas-demo0202-a01-for-0204-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=48,
        r1_vertical_yellow_grasp=True,r1_release_retract_face=True,
        slot_sha256='cd0d26ad1af3009f91f1329117d22a4c3364694b8fd67961498a3bca51f479f0'),
    'atlas-demo0206-a01': dict(lane='right',previous='atlas-demo0204-a01',donor='atlas-demo0204-a01',step=12,
        path='atlas-branches/continuity/atlas-demo0204-a01-for-0206-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=12,
        r1_vertical_yellow_grasp=True,r1_release_retract_face=True,r1_release_retract_face_resume_open=True,
        slot_sha256='c8566bac2e4b7e0dff9d6165aae3bebdb88248ec22af346a4588246c195f751f'),
}
R1_FRONTAL_FACE_SOURCES = {
    'atlas-demo0205-a01': dict(lane='left',previous='atlas-demo0203-a01',donor='atlas-demo0203-a01',step=88,
        path='atlas-branches/continuity/atlas-demo0203-a01-for-0205-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=88,
        r1_vertical_yellow_grasp=True,r1_frontal_face=True,
        slot_sha256='a7a56b4addc68cb0ebb2f781d57a7df6521d83b8c3080d88d4e8834b90c9bfc0'),
    'atlas-demo0207-a01': dict(lane='left',previous='atlas-demo0205-a01',donor='atlas-demo0203-a01',step=88,
        path='atlas-branches/continuity/atlas-demo0203-a01-for-0207-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=88,
        r1_vertical_yellow_grasp=True,r1_frontal_face=True,
        zero_motion_predecessor=True,frontal_face_import_predecessor=True,
        previous_terminal_step=0,previous_terminal_sha256='1f488f4c88ebd061ada1ba3ef700faa59170a24a6c7a05b2a6d22a5138885c3d',
        slot_sha256='a7a56b4addc68cb0ebb2f781d57a7df6521d83b8c3080d88d4e8834b90c9bfc0'),
    'atlas-demo0208-a01': dict(lane='right',previous='atlas-demo0206-a01',donor='atlas-demo0206-a01',step=52,
        path='atlas-branches/continuity/atlas-demo0206-a01-for-0208-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=52,
        r1_vertical_yellow_grasp=True,r1_frontal_face=True,frontal_face_recovered_donor=True,
        slot_sha256='1faed0f8eefbce640a0309b1a5037373821e6ebedd90ad9e2a8a0dcf550d2194'),
}
R1_CLOSE_APPROACH_SOURCES = {
    'atlas-demo0209-a01': dict(lane='left',previous='atlas-demo0207-a01',donor='atlas-demo0207-a01',step=140,
        path='atlas-branches/continuity/atlas-demo0207-a01-for-0209-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=140,
        r1_vertical_yellow_grasp=True,r1_close_approach=True,
        slot_sha256='e253e8cedeffe726f657b35ccc403a8b9c33eb98fd42d453d59983e7267b603c'),
    'atlas-demo0210-a01': dict(lane='right',previous='atlas-demo0208-a01',donor='atlas-demo0208-a01',step=196,
        path='atlas-branches/continuity/atlas-demo0208-a01-for-0210-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=196,
        r1_vertical_yellow_grasp=True,r1_close_approach=True,
        slot_sha256='36c5a538bb79b80e50610a7c025f7fe0ccd37acc3de324a19b3ee544aa765b9a'),
    'atlas-demo0211-a01': dict(lane='left',previous='atlas-demo0209-a01',donor='atlas-demo0207-a01',step=140,
        path='atlas-branches/continuity/atlas-demo0207-a01-for-0211-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=140,
        r1_vertical_yellow_grasp=True,r1_close_approach=True,pre_physics_retry=True,close_approach_startup_predecessor=True,
        startup_source_sha256='2d738a5e4e50596aee1940d17002765f7276f92aaef4d3173fb7fadb41278958',
        startup_state_sha256='b7ec92e13d0d789eeba94c9fe749f56a372b5db36657c474ea5e1d852313c153',
        startup_client_log_sha256='468e95f8e803e0fb68b82c2722655d2321d3d7ba20a80b8e762f2002ba400f91',
        slot_sha256='e253e8cedeffe726f657b35ccc403a8b9c33eb98fd42d453d59983e7267b603c'),
    'atlas-demo0212-a01': dict(lane='right',previous='atlas-demo0210-a01',donor='atlas-demo0208-a01',step=196,
        path='atlas-branches/continuity/atlas-demo0208-a01-for-0212-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=196,
        r1_vertical_yellow_grasp=True,r1_close_approach=True,pre_physics_retry=True,close_approach_startup_predecessor=True,
        startup_source_sha256='a2bfce7aab2c574b6cc364a484b736061e72774fb8a89895ea9a681f40b8e2ab',
        startup_state_sha256='fa1146554795b2ddd2544801f5411c51a61cc427d87d5a192815766862cd43d2',
        startup_client_log_sha256='468e95f8e803e0fb68b82c2722655d2321d3d7ba20a80b8e762f2002ba400f91',
        slot_sha256='36c5a538bb79b80e50610a7c025f7fe0ccd37acc3de324a19b3ee544aa765b9a'),
}
R0_CLOCKWISE_REAR_HELD_SOURCES = {
    'atlas-demo0213-a01': dict(lane='left',previous='atlas-demo0211-a01',donor='atlas-demo0211-a01',step=200,
        path='atlas-branches/continuity/atlas-demo0211-a01-for-0213-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=200,
        r1_vertical_yellow_grasp=True,r0_clockwise_rear_held=True,
        operator_note_id='c9659d83759449fcb5429ccb7c397f718ba878498fae30f4f46d5b5b86bf8e65',operator_note_step=196,
        slot_sha256='75760d4e30844334a22ff5c2b7ee9ebd13e8d776921abe80a3a0128bbf1d8d9d'),
    'atlas-demo0214-a01': dict(lane='right',previous='atlas-demo0212-a01',donor='atlas-demo0212-a01',step=124,
        path='atlas-branches/continuity/atlas-demo0212-a01-for-0214-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=124,
        r1_vertical_yellow_grasp=True,r0_clockwise_rear_held=True,
        operator_note_id='23ce53e00b5056fa731c3ecf4101562772e3855bae42c9fae53d5fd875d8e36b',operator_note_step=120,
        slot_sha256='0ee9627f4cf01431c812a073fd10a50304033915447b7996c969b9f4fe149a30'),
}
R0_CLOCKWISE_REAR_RELEASE_SOURCES = {
    'atlas-demo0215-a01': dict(R0_CLOCKWISE_REAR_HELD_SOURCES['atlas-demo0213-a01'],
        previous='atlas-demo0213-a01',path='atlas-branches/continuity/atlas-demo0211-a01-for-0215-a01.json',
        r1_release_before_r0_clockwise_rear=True,
        previous_feedback_note_id='5c0736fc96cd1c79eb3f8740f40f70746528a68aedf39e5e6132e95da3a7b552',previous_feedback_note_step=84,
        previous_terminal_step=88,previous_terminal_sha256='b3387fcbe07a8fc3c3ebe5cc651b052b94594ddb28cf5daebfad91d587c180c8'),
    'atlas-demo0216-a01': dict(R0_CLOCKWISE_REAR_HELD_SOURCES['atlas-demo0214-a01'],
        previous='atlas-demo0214-a01',path='atlas-branches/continuity/atlas-demo0212-a01-for-0216-a01.json',
        r1_release_before_r0_clockwise_rear=True,
        previous_feedback_note_id='3a5636f53854761c7cd13171d75ebd4eaa25aa634a5f34c5ac2940c0be32d758',previous_feedback_note_step=64,
        previous_terminal_step=68,previous_terminal_sha256='06d61530e5557df7dca877a69a6f94bcf5a3650ed57399fd11ddb4493042bbdc'),
}
SHARED_FORWARD_HELD_SOURCES = {
    'atlas-demo0217-a01': dict(lane='left',previous='atlas-demo0215-a01',donor='atlas-demo0211-a01',step=200,
        path='atlas-branches/continuity/atlas-demo0211-a01-for-0217-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=200,r1_vertical_yellow_grasp=True,shared_forward_held=True,
        operator_note_id='c9659d83759449fcb5429ccb7c397f718ba878498fae30f4f46d5b5b86bf8e65',operator_note_step=196,
        previous_feedback_note_id='1f3a5d07dff319bc41a72f8c839a93f610012f8913691e6791e5bfc8da98dee9',previous_feedback_note_step=392,
        previous_terminal_step=396,previous_terminal_sha256='d02958aee1b65751bdcc9e4752e4510eb32e53859f0f122fa1c8bacf6a801ef6',
        slot_sha256='75760d4e30844334a22ff5c2b7ee9ebd13e8d776921abe80a3a0128bbf1d8d9d'),
    'atlas-demo0218-a01': dict(lane='right',previous='atlas-demo0216-a01',donor='atlas-demo0212-a01',step=124,
        path='atlas-branches/continuity/atlas-demo0212-a01-for-0218-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=124,r1_vertical_yellow_grasp=True,shared_forward_held=True,
        operator_note_id='23ce53e00b5056fa731c3ecf4101562772e3855bae42c9fae53d5fd875d8e36b',operator_note_step=120,
        previous_feedback_note_id='5831171123574de53ed63df01fd2e5027b475a3146b22c1f0922bf0b0c92af40',previous_feedback_note_step=348,
        previous_terminal_step=352,previous_terminal_sha256='f696ce258476ed6f09ca40e268ddac69f42237b2949e99ba52b0724f8192f3d1',
        slot_sha256='0ee9627f4cf01431c812a073fd10a50304033915447b7996c969b9f4fe149a30'),
}
R0_REAR_R1_MOTION_HELD_SOURCES = {
    'atlas-demo0219-a01': dict(lane='left',previous='atlas-demo0217-a01',donor='atlas-demo0217-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0217-a01-step-000080-for-0219-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r0_rear_r1_yaw_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='dbdc89be43fd23b4f90860594729ca5afa776b9f0474595fd15ab7d536749a4f',operator_note_step=132,
        previous_feedback_note_id='dbdc89be43fd23b4f90860594729ca5afa776b9f0474595fd15ab7d536749a4f',
        previous_terminal_step=136,previous_terminal_sha256='c874f293c01e78b110bd2e20793b105b549c2887ce3fd8d19fdad0ba0ba73944',
        slot_sha256='1e6aea1c6fd8845490d13bbbf14a7de5204acc8a465b7ce3b7e8b6127f9cbfc2'),
    'atlas-demo0220-a01': dict(lane='right',previous='atlas-demo0218-a01',donor='atlas-demo0218-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0218-a01-step-000120-for-0220-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=120,
        r1_vertical_yellow_grasp=True,r0_rear_r1_lower_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='5df9e1c7447fb16add443ace1e11e511571d680fa1d12d86c11aa8651e1f728e',operator_note_step=188,
        previous_feedback_note_id='5df9e1c7447fb16add443ace1e11e511571d680fa1d12d86c11aa8651e1f728e',
        previous_terminal_step=192,previous_terminal_sha256='88d93890d8f04dd43a5024b7c8d23cd400d732bf20b0d98e81cc68101500416d',
        slot_sha256='4939770770adce957f27f20ac3dab91e617d89ea0eb4533de6350a084b2297ef'),
    'atlas-demo0221-a01': dict(lane='left',previous='atlas-demo0219-a01',donor='atlas-demo0219-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0219-a01-step-000120-for-0221-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=120,
        r1_vertical_yellow_grasp=True,r0_rear_r1_forward_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='3bc2162ecfe8068f14c38378c13f649e3039800b9392311168ffa59f099e88ee',operator_note_step=200,
        previous_feedback_note_id='3bc2162ecfe8068f14c38378c13f649e3039800b9392311168ffa59f099e88ee',
        previous_terminal_step=204,previous_terminal_sha256='9a727f1901da6ae8bd3e3f5019c6cad534eb41acc1e25b97c8dd1a344e1c3541',
        slot_sha256='7095b40980c0a664d5485c9efed47be78c3a02648a7a31fb8def9d66ee88a4e8'),
}
R0_CLOCKWISE_REAR_RESUME_SOURCES = {
    'atlas-demo0222-a01': dict(lane='right',previous='atlas-demo0220-a01',donor='atlas-demo0220-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0220-a01-step-000040-for-0222-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r0_clockwise_rear_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='c97f6d4445343db4b8d4b400fd3c275d424cff3dfa7791aba0f05f21d7da7b05',operator_note_step=76,
        previous_feedback_note_id='c97f6d4445343db4b8d4b400fd3c275d424cff3dfa7791aba0f05f21d7da7b05',
        previous_terminal_step=80,previous_terminal_sha256='ce9087c5d831926855d6360a53ae998407c2f8d1cc540e910caa8b5550484038',
        slot_sha256='86ba80cc26c457b7d48905d4406700de699d744144065e5da12a4b06a3b7e44b'),
}
R0_CLOCKWISE_REAR_FAST_RELEASE_SOURCES = {
    'atlas-demo0223-a01': dict(lane='left',previous='atlas-demo0221-a01',donor='atlas-demo0221-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0221-a01-step-000160-for-0223-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,r0_clockwise_rear_held=True,r1_release_before_r0_clockwise_rear=True,
        r0_clockwise_rear_speed_multiplier=1.5,operator_selection_supersedes_stop_note=True,
        operator_note_id='43e0840568caa88cc74745a6114664cf92999a2ef2448b17ffeee13fb5306dd0',operator_note_step=264,
        previous_feedback_note_id='43e0840568caa88cc74745a6114664cf92999a2ef2448b17ffeee13fb5306dd0',
        previous_terminal_step=268,previous_terminal_sha256='3ee8a3212eec1d79950f1c477e9f4a68dd6d5a91308ef0d194dad706a28f0245',
        slot_sha256='642c0773763619e69e747a698e0bfaea11efa28da07566f9d9e081f62d36fdc1'),
    'atlas-demo0224-a01': dict(lane='right',previous='atlas-demo0222-a01',donor='atlas-demo0222-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0222-a01-step-000120-for-0224-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=120,
        r1_vertical_yellow_grasp=True,r0_clockwise_rear_held=True,r1_release_before_r0_clockwise_rear=True,
        r0_clockwise_rear_speed_multiplier=1.5,operator_selection_supersedes_stop_note=True,
        operator_note_id='cb188554072b6064974b2338e611c35f82686cd409de743cbcf0509a816b00a5',operator_note_step=240,
        previous_feedback_note_id='cb188554072b6064974b2338e611c35f82686cd409de743cbcf0509a816b00a5',
        previous_terminal_step=244,previous_terminal_sha256='68ebdd0f1f45572bb45f10cb67ee81b8a20dc7ca5e4e1c39b65b68f311e66e82',
        slot_sha256='3611ba0b1798754c7f74e55a847c3f7aa8072d0f45176fb3bd3b75ffab7f7a45'),
}
R0_RETRACT_HELD_SOURCES = {
    'atlas-demo0225-a01': dict(lane='left',previous='atlas-demo0223-a01',donor='atlas-demo0223-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0223-a01-step-000160-for-0225-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,r0_retract_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='6936fbf671e1f87ad23ca7d78d5ef1c34213bde96308bbe1c939c853ffe30771',operator_note_step=216,
        previous_feedback_note_id='6936fbf671e1f87ad23ca7d78d5ef1c34213bde96308bbe1c939c853ffe30771',
        previous_terminal_step=216,previous_terminal_sha256='4d22e4a085cbd477a437963825f64ce1874be5068ca6b6a8888bbf9a687270c0',
        slot_sha256='1df0dba0ff1cb325a6f53b2324b8ed1b1c2ee52c7c769e6eeb2a710c4fbe928e'),
    'atlas-demo0226-a01': dict(lane='right',previous='atlas-demo0224-a01',donor='atlas-demo0224-a01',step=200,
        path='atlas-branches/review-slots/atlas-demo0224-a01-step-000200-for-0226-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=200,
        r1_vertical_yellow_grasp=True,r0_retract_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='5ba664809f9eb30a44e8f89b14fd4f08ebd6af47eb3ad4ac0afbf00ba345df5e',operator_note_step=260,
        previous_feedback_note_id='5ba664809f9eb30a44e8f89b14fd4f08ebd6af47eb3ad4ac0afbf00ba345df5e',
        previous_terminal_step=264,previous_terminal_sha256='b5fa064f8a20a2dca4012e707cf15052c477d46ed06f5e086b04302833c221a5',
        slot_sha256='8fda1e477886071ad38648044e4d0eee2d12154b0d0a9f015773e82d00b129bf'),
}
R0_RETRACT_HELD_SOURCES['atlas-demo0225-a02'] = dict(
    R0_RETRACT_HELD_SOURCES['atlas-demo0225-a01'],
    previous='atlas-demo0225-a01',path='atlas-branches/review-slots/atlas-demo0223-a01-step-000160-for-0225-a02.json',
    retry=True,zero_motion_predecessor=True,r0_retract_startup_retry=True,previous_feedback_note_id=None,
    previous_terminal_step=0,previous_terminal_sha256='0d8b0bbb313cdc771bb81cb466b64ceb7e13d9529aa5e3d96d2a4caec35429ca',
    donor_terminal_step=216,donor_terminal_sha256='4d22e4a085cbd477a437963825f64ce1874be5068ca6b6a8888bbf9a687270c0',
)
R0_BACK_LIFT_HELD_SOURCES = {
    'atlas-demo0228-a01': dict(lane='right',previous='atlas-demo0226-a01',donor='atlas-demo0224-a01',step=200,
        path='atlas-branches/review-slots/atlas-demo0224-a01-step-000200-for-0228-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=200,
        r1_vertical_yellow_grasp=True,r0_back_lift_held=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='5ba664809f9eb30a44e8f89b14fd4f08ebd6af47eb3ad4ac0afbf00ba345df5e',operator_note_step=260,
        previous_feedback_note_id='74da015a613aeb81f9082317246862f373c846975b8e7054c49d86ae3d5b10ff',
        previous_terminal_step=200,previous_terminal_sha256='b7b4a03dacde2baafa9a253bd2b8808f84fd1a693a09ca9e0d408755075f6735',
        donor_terminal_step=264,donor_terminal_sha256='b5fa064f8a20a2dca4012e707cf15052c477d46ed06f5e086b04302833c221a5',
        slot_sha256='8fda1e477886071ad38648044e4d0eee2d12154b0d0a9f015773e82d00b129bf'),
}
R0_REAR_HEAD_LIFT_BACK_SOURCES = {
    'atlas-demo0227-a01': dict(lane='left',previous='atlas-demo0225-a02',donor='atlas-demo0223-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0223-a01-step-000160-for-0227-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,r0_rear_head_lift_back=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='6936fbf671e1f87ad23ca7d78d5ef1c34213bde96308bbe1c939c853ffe30771',operator_note_step=216,
        previous_feedback_note_id='0a095be1882293b27f4ae90638b3d387af39ed0aaa4e211eb233f285f0e8d866',
        previous_terminal_step=160,previous_terminal_sha256='a835182a0ab91bce8db9323d017c809fc0ce86935a2317829931fa4f1d8d6483',
        donor_terminal_step=216,donor_terminal_sha256='4d22e4a085cbd477a437963825f64ce1874be5068ca6b6a8888bbf9a687270c0',
        slot_sha256='1df0dba0ff1cb325a6f53b2324b8ed1b1c2ee52c7c769e6eeb2a710c4fbe928e'),
}
R0_WITHDRAW_HELD_SOURCES = {
    'atlas-demo0229-a01': dict(lane='left',previous='atlas-demo0227-a01',donor='atlas-demo0227-a01',step=40,
        path='atlas-branches/review-slots/atlas-demo0227-a01-step-000040-for-0229-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=40,
        r1_vertical_yellow_grasp=True,r0_back_lift_held=True,r0_withdraw_only=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='479b6495e681cdf583701ed17f17bb7d9f708c32b31c831e54831cb009be6507',operator_note_step=100,
        previous_feedback_note_id='479b6495e681cdf583701ed17f17bb7d9f708c32b31c831e54831cb009be6507',
        previous_terminal_step=104,previous_terminal_sha256='633ebc42f626860d58d8c056b7d06eb849e4a787769cd8da3e47ed909f8371e9',
        slot_sha256='c4055a7fb83f9da72455b37a6f0e21f9c9e0996b3b8e4ea13286fe66e5fd43f4'),
    'atlas-demo0232-a01': dict(lane='right',previous='atlas-demo0230-a01',donor='atlas-demo0230-a01',step=80,
        path='atlas-branches/review-slots/atlas-demo0230-a01-step-000080-for-0232-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=80,
        r1_vertical_yellow_grasp=True,r0_back_lift_held=True,r0_withdraw_only=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='fb8396a4c4e1d689941b910d4873781db5a3f4657f9d73ee76a758004deb9fb1',operator_note_step=100,
        previous_feedback_note_id='fb8396a4c4e1d689941b910d4873781db5a3f4657f9d73ee76a758004deb9fb1',
        previous_terminal_step=100,previous_terminal_sha256='d79119f19c437dc7b17accfd7cfd010f73389b60b1ecf143d5d386f31cdefa7e',
        slot_sha256='4d49e80ae5fbe21f63c382c686f7b0c3c9bc1ec00be5b15ba1698dabb21762ff'),
}
R1_OPEN_WITHDRAW_SOURCES = {
    'atlas-demo0231-a01': dict(lane='left',previous='atlas-demo0229-a01',donor='atlas-demo0229-a01',step=400,
        path='atlas-branches/review-slots/atlas-demo0229-a01-step-000400-for-0231-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=400,
        r1_vertical_yellow_grasp=True,r1_open_withdraw=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='2e52a28a8f9000019eafb30bc393fb4719536681ebae5f16b32e51a478da20aa',operator_note_step=556,
        previous_feedback_note_id='2e52a28a8f9000019eafb30bc393fb4719536681ebae5f16b32e51a478da20aa',
        previous_terminal_step=560,previous_terminal_sha256='766a070f16110abe6d17efe87f4c604703ddb9322c075ca8ab16f82dde71d965',
        slot_sha256='7aa2e82897ceca71ecafd18faee3c5fc3f8caa6611a3417ee1cbd6d213ae52f5'),
    'atlas-demo0234-a01': dict(lane='right',previous='atlas-demo0232-a01',donor='atlas-demo0232-a01',step=120,
        path='atlas-branches/review-slots/atlas-demo0232-a01-step-000120-for-0234-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=120,
        r1_vertical_yellow_grasp=True,r1_open_withdraw=True,operator_selection_supersedes_stop_note=True,
        operator_note_id='c81644f485d4c9269c33cbfd2c75b991688699eee7a5629daafc321171c0a12d',operator_note_step=296,
        previous_feedback_note_id='c81644f485d4c9269c33cbfd2c75b991688699eee7a5629daafc321171c0a12d',
        previous_terminal_step=300,previous_terminal_sha256='668f7b4984d21e04e48ba0a27c3cf900bc2faaf0ae143db411a7d3cb081d32ce',
        slot_sha256='c2adf5e19e7133db1d793df1203976eeb93fbe867b6ac596349a69ceb31fde84'),
}
R1_FRONT_GRASP_CCW_SOURCES = {
    'atlas-demo0233-a01': dict(lane='left',previous='atlas-demo0231-a01',donor='atlas-demo0231-a01',step=400,
        path='atlas-branches/review-slots/atlas-demo0231-a01-step-000400-for-0233-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=400,
        r1_vertical_yellow_grasp=True,r1_front_grasp_ccw=True,r1_front_grasp_color='blue',
        operator_selection_supersedes_stop_note=True,
        operator_note_id='610a1e1392608a7267c6e9820a4f0389cd666d626a1bd31968dbc7010700adeb',operator_note_step=520,
        previous_feedback_note_id='610a1e1392608a7267c6e9820a4f0389cd666d626a1bd31968dbc7010700adeb',
        previous_terminal_step=524,previous_terminal_sha256='2d4ceaa024493ab4c5789241ef83eb91dbfdea48ab99688aefe426f0ade96614',
        slot_sha256='a8b96d174ec9e320e1979d0d0921c914703b611a1e1f45dabce8ba47897470ac'),
    'atlas-demo0236-a01': dict(lane='right',previous='atlas-demo0234-a01',donor='atlas-demo0234-a01',step=300,
        path='atlas-branches/reconstructed/234-step-000300/source.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,reconstructed_source=True,slot_observation_step=20,source_display_step=300,
        r1_vertical_yellow_grasp=True,r1_front_grasp_ccw=True,r1_front_grasp_color='yellow',
        operator_selection_supersedes_stop_note=True,
        operator_note_id='d7f229117fce3131e6bdda7c209dbd12a7417fc07b91078078234ad627d905be',operator_note_step=576,
        previous_feedback_note_id='d7f229117fce3131e6bdda7c209dbd12a7417fc07b91078078234ad627d905be',
        previous_terminal_step=580,previous_terminal_sha256='d4f83a85a04133b17d522834ecea301a7d4d8962a5cf78b0529d2a7006c4c8d9'),
}
R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0233-a02'] = dict(
    R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0233-a01'],
    previous='atlas-demo0233-a01',path='atlas-branches/review-slots/atlas-demo0231-a01-step-000400-for-0233-a02.json',
    retry=True,zero_motion_predecessor=True,r1_front_grasp_start_retry=True,previous_feedback_note_id=None,
    previous_terminal_step=0,previous_terminal_sha256='7f5f6664eae50506faa96b6956efee1c608f70e1fd60851fe0d0d50e82d6fcc5',
    donor_terminal_step=524,donor_terminal_sha256='2d4ceaa024493ab4c5789241ef83eb91dbfdea48ab99688aefe426f0ade96614',
)
R1_FRONT_GRASP_CCW_SOURCES.update({
    'atlas-demo0235-a01': dict(
        R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0233-a01'],
        previous='atlas-demo0233-a02',path='atlas-branches/review-slots/atlas-demo0231-a01-step-000400-for-0235-a01.json',
        r1_front_grasp_base_entry=True,reused_run='atlas-demo0233-a02',
        reused_path='atlas-branches/review-slots/atlas-demo0231-a01-step-000400-for-0233-a02.json',
        previous_feedback_note_id='dab40021b83b93a3906a47298c025580ad9fabbcaab12c96c80d72dbaf63f84a',
        previous_terminal_step=56,previous_terminal_sha256='acc677ec53c41411726f3fba8514fb88abbe0a16deca19734dc2807165ceacf5',
        donor_terminal_step=524,donor_terminal_sha256='2d4ceaa024493ab4c5789241ef83eb91dbfdea48ab99688aefe426f0ade96614',
    ),
    'atlas-demo0238-a01': dict(
        R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0236-a01'],
        previous='atlas-demo0236-a01',path='atlas-branches/reconstructed/234-step-000300/source-for-0238-a01.json',
        r1_front_grasp_base_entry=True,reused_run='atlas-demo0236-a01',
        reused_path='atlas-branches/reconstructed/234-step-000300/source.json',
        previous_feedback_note_id='0c8c5a91058f4ff5200f104a5125cb4a582be33a704aa05e1ac8858071a664f4',
        previous_terminal_step=40,previous_terminal_sha256='d4b07b90116d5973771f19c2f41a56969113cae9904509e5c76de8e017496b3c',
        slot_sha256='20daeaf9747fe0737b52bc26c787c70538ce280b44d2c7d324baa0da92132628',
    ),
})
R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0238-a02'] = dict(
    R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0238-a01'],
    previous='atlas-demo0238-a01',path='atlas-branches/reconstructed/234-step-000300/source-for-0238-a02.json',
    retry=True,zero_motion_predecessor=True,r1_front_grasp_entry_retry=True,
    previous_feedback_note_id='e844b6198926cbc398ecb1e8227e24743acc26f19d06ebfda3a20bbfee0f6c73',
    previous_terminal_step=0,previous_terminal_sha256='0c2e01bb940abb05409d3a1801cb2d8b03a0823bb7d80dbdef217379b6ca0657',
)
R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0235-a02'] = dict(
    R1_FRONT_GRASP_CCW_SOURCES['atlas-demo0235-a01'],
    previous='atlas-demo0235-a01',path='atlas-branches/review-slots/atlas-demo0231-a01-step-000400-for-0235-a02.json',
    retry=True,zero_motion_predecessor=True,r1_front_grasp_entry_retry=True,
    previous_feedback_note_id='92b97e1e051b2e0cf6d639696251bb3811d137b3c18006aa4fabf35693aa10e6',
    previous_terminal_step=0,previous_terminal_sha256='69de362457d57b30b4abcde7122eff9fdfc84976a151e728e69b203a478708ee',
)
R1_LOWER_THEN_YAW_SOURCES = {
    'atlas-demo0237-a01': dict(lane='left',previous='atlas-demo0235-a02',donor='atlas-demo0235-a02',step=0,
        path='atlas-branches/continuity/atlas-demo0235-a02-for-0237-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=0,zero_motion_terminal=True,
        r1_vertical_yellow_grasp=True,r1_lower_then_yaw=True,
        operator_note_id='f42dc5a3c37012808a6394956228705ce06ea122e39092c52acf928f4ad8dbd2',operator_note_step=0,
        previous_feedback_note_id='f42dc5a3c37012808a6394956228705ce06ea122e39092c52acf928f4ad8dbd2',
        previous_terminal_step=0,previous_terminal_sha256='8c33c562288e66012870b7139b58b20cb9b875bd67c3097a931b8851006cccbc',
        slot_sha256='8c33c562288e66012870b7139b58b20cb9b875bd67c3097a931b8851006cccbc'),
    'atlas-demo0240-a01': dict(lane='right',previous='atlas-demo0238-a02',donor='atlas-demo0238-a02',step=0,
        path='atlas-branches/continuity/atlas-demo0238-a02-for-0240-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,source_display_step=0,zero_motion_terminal=True,
        r1_vertical_yellow_grasp=True,r1_lower_then_yaw=True,
        operator_note_id='06f73316eb4b8497edd731f51df77286b6f854c3605e4573ad39b9fea7ad77b0',operator_note_step=0,
        previous_feedback_note_id='06f73316eb4b8497edd731f51df77286b6f854c3605e4573ad39b9fea7ad77b0',
        previous_terminal_step=0,previous_terminal_sha256='c9f755c98eb59586fd638ccbfba86e03f5dcd62ba092d9be0f90df2327efec64',
        slot_sha256='c9f755c98eb59586fd638ccbfba86e03f5dcd62ba092d9be0f90df2327efec64'),
}
R1_FORWARD_OPERATOR_SOURCES = {
    'atlas-demo0239-a01': dict(
        lane='left', previous='atlas-demo0237-a01', donor='atlas-demo0237-a01', step=92,
        path='atlas-branches/continuity/atlas-demo0237-a01-for-0239-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=92,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True,
        operator_note_id='5fa82ed18d46b1b40fad934c4ac24dd4f1ab94f7e003425cc0ae0c4765dce6ea', operator_note_step=88,
        previous_feedback_note_id='5fa82ed18d46b1b40fad934c4ac24dd4f1ab94f7e003425cc0ae0c4765dce6ea',
        previous_terminal_step=92,
        previous_terminal_sha256='2796a4b604ad97474f6fcbf2848176da692379858ce41e96e285b7913c19e656',
        slot_sha256='2796a4b604ad97474f6fcbf2848176da692379858ce41e96e285b7913c19e656',
    ),
    'atlas-demo0242-a01': dict(
        lane='right', previous='atlas-demo0240-a01', donor='atlas-demo0240-a01', step=136,
        path='atlas-branches/continuity/atlas-demo0240-a01-for-0242-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=136,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_operator_lower=True,
        operator_note_id='69424813fc882b001dd08d20f2d74f386ce50896e94fe7b82c2eb2bada7e6577', operator_note_step=132,
        previous_feedback_note_id='69424813fc882b001dd08d20f2d74f386ce50896e94fe7b82c2eb2bada7e6577',
        previous_terminal_step=136,
        previous_terminal_sha256='e96f2e69c6fb89dc9a053f424e1184d63e81593bc01be25bee3ecf412c4c778a',
        slot_sha256='e96f2e69c6fb89dc9a053f424e1184d63e81593bc01be25bee3ecf412c4c778a',
    ),
}
R1_COUNTERCLOCKWISE_OPERATOR_SOURCES = {
    'atlas-demo0241-a01': dict(
        lane='left', previous='atlas-demo0239-a01', donor='atlas-demo0239-a01', step=80,
        path='atlas-branches/review-slots/atlas-demo0239-a01-step-000080-for-0241-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_counterclockwise_operator=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='11bf939f037fccfadf92e5c84558a6948f9fd88c4af2f2eff23ed5a612112a21', operator_note_step=108,
        previous_feedback_note_id='11bf939f037fccfadf92e5c84558a6948f9fd88c4af2f2eff23ed5a612112a21',
        previous_terminal_step=112,
        previous_terminal_sha256='25ff73a197cf7230cab382ccdf93b5d9bc772dd7c77195bf3e8b968a97fe644b',
        slot_sha256='a1ff70fee68875c6dd33c57f1dc45f334b714b988af2badd4734d64f2ef913a6',
    ),
    'atlas-demo0244-a01': dict(
        lane='right', previous='atlas-demo0242-a01', donor='atlas-demo0242-a01', step=80,
        path='atlas-branches/review-slots/atlas-demo0242-a01-step-000080-for-0244-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_counterclockwise_operator=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='8a83b39b6c7b41b6b8e8dc66a8e96ab26a096f6ac42c7d314f251332d51bb5e1', operator_note_step=112,
        previous_feedback_note_id='8a83b39b6c7b41b6b8e8dc66a8e96ab26a096f6ac42c7d314f251332d51bb5e1',
        previous_terminal_step=116,
        previous_terminal_sha256='e557c105ff676dd1994ca71c8042cefa9fd25ca4a55fabe808849b221895b9f4',
        slot_sha256='0d4afb525b18929bc32d803a0a773ed1c39ec958520b753862168fd046d85886',
    ),
}
R0_BACK_R1_FORWARD_SOURCES = {
    'atlas-demo0243-a01': dict(
        lane='left', previous='atlas-demo0241-a01', donor='atlas-demo0241-a01', step=240,
        path='atlas-branches/review-slots/atlas-demo0241-a01-step-000240-for-0243-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=240, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_back_r1_forward=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='95425d6c5d34f329ae98cbb35842b0cc763a65959ead120a167c416de2acc5c5', operator_note_step=280,
        previous_feedback_note_id='95425d6c5d34f329ae98cbb35842b0cc763a65959ead120a167c416de2acc5c5',
        previous_terminal_step=280,
        previous_terminal_sha256='a4a90b266e19d0cc0c173f57666e2e2a5131db0420438942c3e2e0c783812ff3',
        slot_sha256='3824f680a77c26f3d7a5b0f391ee360b1527b8588be85e8c315073a5f3585cc6',
    ),
    'atlas-demo0246-a01': dict(
        lane='right', previous='atlas-demo0244-a01', donor='atlas-demo0244-a01', step=160,
        path='atlas-branches/review-slots/atlas-demo0244-a01-step-000160-for-0246-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=160, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_back_r1_forward=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='c59171b9bb2d48cbe5d18bf74d129a33496f19f459378215f0732495632b4c2f', operator_note_step=176,
        previous_feedback_note_id='c59171b9bb2d48cbe5d18bf74d129a33496f19f459378215f0732495632b4c2f',
        previous_terminal_step=180,
        previous_terminal_sha256='1604ba34a36c6e7c2c0217dee4d83dbb5ce7d9fc76078a0d2834c887e1c60d42',
        slot_sha256='9d2ed4b0ba70a092383052db6923e7f1b39649a66c3b3f083d49f338ef82c8d2',
    ),
}
R1_RELEASE_R0_BACK_SOURCES = {
    'atlas-demo0245-a01': dict(
        lane='left', previous='atlas-demo0243-a01', donor='atlas-demo0243-a01', step=60,
        path='atlas-branches/reconstructed/243-step-000060/source.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=60, reconstructed_source=True,
        slot_observation_step=20, r1_vertical_yellow_grasp=True, r1_release_r0_back=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='dc62d826eec31647568fd48f69163f0e295e5da99b45f687abe77907366ab031', operator_note_step=96,
        previous_feedback_note_id='dc62d826eec31647568fd48f69163f0e295e5da99b45f687abe77907366ab031',
        previous_terminal_step=100,
        previous_terminal_sha256='28d35a41d4622814be4bf2b4eb9dc85880d404e02da429515fb7c1fb6d6e7cf8',
        slot_sha256='3c3cc0e87c3b42f8b719aa85ac4aa85a3f5b579daeb32e6d57788cce0dc587f7',
    ),
    'atlas-demo0248-a01': dict(
        lane='right', previous='atlas-demo0246-a01', donor='atlas-demo0246-a01', step=120,
        path='atlas-branches/review-slots/atlas-demo0246-a01-step-000120-for-0248-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_release_r0_back=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='8489152ac66afda94329e1d4ddef5728be20695a0520ff59e8e574ca9049852b', operator_note_step=176,
        previous_feedback_note_id='8489152ac66afda94329e1d4ddef5728be20695a0520ff59e8e574ca9049852b',
        previous_terminal_step=180,
        previous_terminal_sha256='665d589bd52baa5e8806db7685adee7fb0c4ccd600382fe86b34a92a543ebb35',
        slot_sha256='0e053e11612951c844ee37a03f8b81b9881d96e95409a9cc36f2bfce9dfd97e6',
    ),
}
R0_BACKWARD_LOWER_SOURCES = {
    'atlas-demo0247-a01': dict(
        lane='left', previous='atlas-demo0245-a01', donor='atlas-demo0245-a01', step=120,
        path='atlas-branches/review-slots/atlas-demo0245-a01-step-000120-for-0247-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_backward_lower=True,
        operator_note_id='c7c1b7b53b62a5a8f7d99dbf1ca3d6875084ecb28040d48837a9524f9b1347b7', operator_note_step=120,
        previous_feedback_note_id='68a12965a172d4bac921201eb3413654e3f97208c5733cd5751cd47d2cd06937',
        previous_terminal_step=160,
        previous_terminal_sha256='d27d657a283a3721dc1c29dce19080fa8a37d0e0dee8bc6407ff62353c4468f8',
        slot_sha256='18ca5266b9e8a1e1d3b652dd13d9a0d8c03f9bfde8353bc824c2da3ed464604a',
    ),
    'atlas-demo0250-a01': dict(
        lane='right', previous='atlas-demo0248-a01', donor='atlas-demo0248-a01', step=80,
        path='atlas-branches/review-slots/atlas-demo0248-a01-step-000080-for-0250-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_backward_lower=True,
        operator_note_id='b8299891bbf13ad08ca22153c50bc8d1ea63ef5935ceb25020354751d2cdd101', operator_note_step=80,
        previous_terminal_step=340,
        previous_terminal_sha256='47fbc6b5c612a6372095aed0fdbb5224e43a2747d530b6b2500879620ff89b8f',
        previous_closure_reason='r1_release_r0_back_native_fixed_target_changed',
        previous_closure_evidence='유지해야 하는 팔과 손목 제어 목표가 바뀌었습니다.',
        slot_sha256='84efee802e66f596b60a0fee29c74f6e48c796110c5864840c08d7fc96928028',
    ),
}
R0_LOWER_ONLY_SOURCES = {
    'atlas-demo0268-a01': dict(
        lane='right', previous='atlas-demo0266-a01', donor='atlas-demo0264-a01', step=160,
        path='atlas-branches/review-slots/atlas-demo0264-a01-step-000160-for-0268-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=160, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, lower_only_start_reuse=True,
        r0_lower_repeat_of='atlas-demo0266-a01', r0_lower_repeat_transitions=256,
        reused_run='atlas-demo0266-a01',
        reused_path='atlas-branches/review-slots/atlas-demo0264-a01-step-000160-for-0266-a01.json',
        reused_sha256='16e9db77e5e2b3da26acb18c8626c489810917f2d987ed5ce3467b2c72f391f6',
        operator_note_id='8a5eb27e7fc0928af2ae65c9b2ee599c2b71959d85e4e2ce476384fa1c267a5a', operator_note_step=160,
        previous_feedback_note_id='a0dba9e7baef331449af26cd392a87b9914c0dca66635915274b02fd2dace0e8',
        previous_feedback_note_step=252, previous_terminal_step=256,
        previous_terminal_sha256='f1c709162121e5962441591dc470f50e12ecb64a40bc1e7f307eb5d1f06fd7bc',
        slot_sha256='88616520cfe00c0d64618176782956fcf6a05b5cf706a5d7d15f06cab67486c2',
    ),
    'atlas-demo0266-a01': dict(
        lane='right', previous='atlas-demo0264-a01', donor='atlas-demo0264-a01', step=160,
        path='atlas-branches/review-slots/atlas-demo0264-a01-step-000160-for-0266-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=160, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, lower_after_local_backward=True,
        operator_note_id='b9ddef298da92b66423293a84d7cb90c91c071506085080229a33cc1c2cf4f7a', operator_note_step=160,
        previous_feedback_note_id='3b4e08dddc3db5f77cadd32478ebbfd98b8fe361b41b0acca3e27ea0de64c947',
        previous_feedback_note_step=176, previous_terminal_step=180,
        previous_terminal_sha256='a8d5b40276d4406eae3e4f2659d7960e125f60cc0d725bdb29b18ed7592f6a95',
        slot_sha256='88616520cfe00c0d64618176782956fcf6a05b5cf706a5d7d15f06cab67486c2',
    ),
    'atlas-demo0259-a01': dict(
        lane='left', previous='atlas-demo0257-a01', donor='atlas-demo0257-a01', step=160,
        path='atlas-branches/review-slots/atlas-demo0257-a01-step-000160-for-0259-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=160, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, lower_after_orbit=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='8ce58098e46b1123bb13068d00a33f7b55fd54c28bd00a56eb8f944bd8d73a63', operator_note_step=184,
        previous_feedback_note_id='8ce58098e46b1123bb13068d00a33f7b55fd54c28bd00a56eb8f944bd8d73a63',
        previous_terminal_step=188,
        previous_terminal_sha256='37a36cc1bcf73a9584073131c52104b781493cf017081f3be2f0ae7c3c6bf9ec',
        slot_sha256='b17f8169be7b586f8ff6272e565b972a0057d578d2743dfe657daee08604c7be',
    ),
    'atlas-demo0262-a01': dict(
        lane='right', previous='atlas-demo0260-a01', donor='atlas-demo0260-a01', step=200,
        path='atlas-branches/review-slots/atlas-demo0260-a01-step-000200-for-0262-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=200, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, lower_after_orbit=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='ca5c98b6bdadf3fcda305c8a2ae10ce872b64660272019112e8d22e77234a0f6', operator_note_step=224,
        previous_feedback_note_id='ca5c98b6bdadf3fcda305c8a2ae10ce872b64660272019112e8d22e77234a0f6',
        previous_terminal_step=228,
        previous_terminal_sha256='caba5d86022b0ad68961dd87a22e95a09c4a17f3c124cd63f9924277bba659c2',
        slot_sha256='29b4adb3e7619ca6b8884e5c09c0f059d541375f4cfbd663a0d548049d20a2e7',
    ),
    'atlas-demo0255-a01': dict(
        lane='left', previous='atlas-demo0253-a01', donor='atlas-demo0253-a01', step=40,
        path='atlas-branches/review-slots/atlas-demo0253-a01-step-000040-for-0255-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=40, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, lower_after_forward=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='ba91dbf019eb4f2d6b19318790a8a0d7b57e5dc3e98dc4cef9d5d73f4cc05bf8', operator_note_step=76,
        previous_feedback_note_id='ba91dbf019eb4f2d6b19318790a8a0d7b57e5dc3e98dc4cef9d5d73f4cc05bf8',
        previous_terminal_step=80,
        previous_terminal_sha256='1431fbed7b209fef9a06ed6e8147182630b4f5761c81f409bcb8ff39e23015c6',
        slot_sha256='c2d56a14b70bd373c2ab4c6a56fa9e4e861ca1b2a010a636946839eea9fc1775',
    ),
    'atlas-demo0258-a01': dict(
        lane='right', previous='atlas-demo0256-a01', donor='atlas-demo0256-a01', step=20,
        path='atlas-branches/reconstructed/256-step-000020/source.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=20, reconstructed_source=True,
        slot_observation_step=20, r1_vertical_yellow_grasp=True, r0_lower_only=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='7a1641b45c9e03cf4f308226a13caa0f9e80f931ab5d8cfc05f65f5b9167b02a', operator_note_step=64,
        previous_feedback_note_id='7a1641b45c9e03cf4f308226a13caa0f9e80f931ab5d8cfc05f65f5b9167b02a',
        previous_terminal_step=68,
        previous_terminal_sha256='04887ea42572eae04970ab8413a903a7a243e8843744202f4fc2ffbb69430d6c',
    ),
    'atlas-demo0249-a01': dict(
        lane='left', previous='atlas-demo0247-a01', donor='atlas-demo0247-a01', step=80,
        path='atlas-branches/review-slots/atlas-demo0247-a01-step-000080-for-0249-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='f9b4d818197627c54097fbc03dedf3ff8db836e1dec695e342178f09a08822cd', operator_note_step=144,
        previous_feedback_note_id='f9b4d818197627c54097fbc03dedf3ff8db836e1dec695e342178f09a08822cd',
        previous_terminal_step=148,
        previous_terminal_sha256='6a99519a6544bf631cbc1c065c6349cc1dbb5845a4d4a89f90d3f29dc727ced3',
        slot_sha256='cc16d746c97f650391b714c2d5e33b36cd0193935584488f0d1b26fbe683396b',
    ),
    'atlas-demo0252-a01': dict(
        lane='right', previous='atlas-demo0250-a01', donor='atlas-demo0250-a01', step=120,
        path='atlas-branches/review-slots/atlas-demo0250-a01-step-000120-for-0252-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='08ff9d551715568451198cd82454a6f48985bc2e1100d04ce3fd447716db4b3a', operator_note_step=140,
        previous_feedback_note_id='08ff9d551715568451198cd82454a6f48985bc2e1100d04ce3fd447716db4b3a',
        previous_terminal_step=144,
        previous_terminal_sha256='b8a1366865fa0f243820d2fbe4e0a583b3c5cc81cad85d2a9b1e2f65b5ffe4de',
        slot_sha256='0fb7bac0519af4f0bf065fba6ef9133f3b54a838491fb78462e0b018d107bf41',
    ),
}
R0_ORBIT_LOWER_SOURCES = {
    'atlas-demo0257-a01': dict(
        lane='left', previous='atlas-demo0255-a01', donor='atlas-demo0255-a01', step=240,
        path='atlas-branches/review-slots/atlas-demo0255-a01-step-000240-for-0257-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=240, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_rear_head_lift_back=True, r0_orbit_lower=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='cecf1d8cff56ad49ae51c12b3fefea7a981173a87bfc73e5a5cd519b5be95471', operator_note_step=304,
        previous_feedback_note_id='cecf1d8cff56ad49ae51c12b3fefea7a981173a87bfc73e5a5cd519b5be95471',
        previous_terminal_step=308,
        previous_terminal_sha256='eb30c227cfcb50ab3cac2a64ce29729545cd1c91d97922122bca4b34ab1227d5',
        slot_sha256='74f245e6a6685f79e890569cc9432281e9bdf0a3d817edf3c83a9df05ffd6ab6',
    ),
    'atlas-demo0260-a01': dict(
        lane='right', previous='atlas-demo0258-a01', donor='atlas-demo0258-a01', step=160,
        path='atlas-branches/review-slots/atlas-demo0258-a01-step-000160-for-0260-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=160, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_rear_head_lift_back=True, r0_orbit_lower=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='0454876da11aa823fec71a8f21d8cc33f69cdefb4ee97d12b9375bfe586ac138', operator_note_step=204,
        previous_feedback_note_id='0454876da11aa823fec71a8f21d8cc33f69cdefb4ee97d12b9375bfe586ac138',
        previous_terminal_step=208,
        previous_terminal_sha256='5a6a059f405a462e1e0bf15f0c95626e21939fb23b81ae2aa0d258869a29fb30',
        slot_sha256='53141166f5b3ca82fbbb3bd0475946512f52afe0f80d8175dd32321f0ed64612',
    ),
}
R0_REAR_ORBIT_RESTART_SOURCES = {
    'atlas-demo0251-a01': dict(
        lane='left', previous='atlas-demo0249-a01', donor='atlas-demo0247-a01', step=80,
        path='atlas-branches/review-slots/atlas-demo0247-a01-step-000080-for-0251-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_rear_head_lift_back=True, r0_rear_orbit_only=True,
        r0_rear_orbit_start_reuse=True, operator_selection_supersedes_stop_note=True,
        reused_run='atlas-demo0249-a01',
        reused_path='atlas-branches/review-slots/atlas-demo0247-a01-step-000080-for-0249-a01.json',
        operator_note_id='ea3241ae9df354de62d680f0f47fe1b200fcaf3f4489f1138423d0f3437fc889', operator_note_step=280,
        previous_feedback_note_id='ea3241ae9df354de62d680f0f47fe1b200fcaf3f4489f1138423d0f3437fc889',
        previous_terminal_step=280,
        previous_terminal_sha256='e95add3a88a33955122e7895fdfab378490736e761d457b2542d6ec221a246e4',
        slot_sha256='cc16d746c97f650391b714c2d5e33b36cd0193935584488f0d1b26fbe683396b',
    ),
    'atlas-demo0254-a01': dict(
        lane='right', previous='atlas-demo0252-a01', donor='atlas-demo0250-a01', step=120,
        path='atlas-branches/review-slots/atlas-demo0250-a01-step-000120-for-0254-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_rear_head_lift_back=True, r0_rear_orbit_only=True,
        r0_rear_orbit_start_reuse=True, operator_selection_supersedes_stop_note=True,
        reused_run='atlas-demo0252-a01',
        reused_path='atlas-branches/review-slots/atlas-demo0250-a01-step-000120-for-0252-a01.json',
        operator_note_id='0018264219d2b92db6fcea064e2b767e9b83f74346687199ee7ba93b6ef8444a', operator_note_step=320,
        previous_feedback_note_id='0018264219d2b92db6fcea064e2b767e9b83f74346687199ee7ba93b6ef8444a',
        previous_terminal_step=324,
        previous_terminal_sha256='3c71284cbfe719aa5029dc6f67143fc80b9d9df7d9ace7efc90c56727fdad605',
        slot_sha256='0fb7bac0519af4f0bf065fba6ef9133f3b54a838491fb78462e0b018d107bf41',
    ),
}
R0_SLOW_FORWARD_RESTART_SOURCES = {
    'atlas-demo0253-a01': dict(
        lane='left', previous='atlas-demo0251-a01', donor='atlas-demo0247-a01', step=80,
        path='atlas-branches/review-slots/atlas-demo0247-a01-step-000080-for-0253-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_slow_forward=True, r0_slow_forward_start_reuse=True,
        operator_selection_supersedes_stop_note=True, reused_run='atlas-demo0251-a01',
        reused_path='atlas-branches/review-slots/atlas-demo0247-a01-step-000080-for-0251-a01.json',
        operator_note_id='fd7bba65d6524bc0b071e25bcbae06fbb7b540ff5927ebb3905df9209a4ca23a', operator_note_step=20,
        previous_feedback_note_id='fd7bba65d6524bc0b071e25bcbae06fbb7b540ff5927ebb3905df9209a4ca23a',
        previous_terminal_step=20,
        previous_terminal_sha256='3c4c0599e56d879db19310a64f9a871a3cf8df1548537596642c4ec3748b2383',
        slot_sha256='cc16d746c97f650391b714c2d5e33b36cd0193935584488f0d1b26fbe683396b',
    ),
    'atlas-demo0256-a01': dict(
        lane='right', previous='atlas-demo0254-a01', donor='atlas-demo0250-a01', step=120,
        path='atlas-branches/review-slots/atlas-demo0250-a01-step-000120-for-0256-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_slow_forward=True, r0_slow_forward_start_reuse=True,
        operator_selection_supersedes_stop_note=True, reused_run='atlas-demo0254-a01',
        reused_path='atlas-branches/review-slots/atlas-demo0250-a01-step-000120-for-0254-a01.json',
        operator_note_id='b8efe432812b6afb5224f22e4aeb48bbd65795da856cba83467bfe17e9881ced', operator_note_step=24,
        previous_feedback_note_id='b8efe432812b6afb5224f22e4aeb48bbd65795da856cba83467bfe17e9881ced',
        previous_terminal_step=24,
        previous_terminal_sha256='cf178b9399524865c6d644eecdac67c5097d4fba56bd5ada0aeff82c8ad144f0',
        slot_sha256='0fb7bac0519af4f0bf065fba6ef9133f3b54a838491fb78462e0b018d107bf41',
    ),
}
R0_LOCAL_BACKWARD_SOURCES = {
    'atlas-demo0261-a01': dict(
        lane='left', previous='atlas-demo0259-a01', donor='atlas-demo0259-a01', step=480,
        path='atlas-branches/review-slots/atlas-demo0259-a01-step-000480-for-0261-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=480, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_local_backward=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='771a72a6b81916d720892251472dcec46e63d16ab54154b6a7549a5d8785b1b3', operator_note_step=512,
        previous_feedback_note_id='771a72a6b81916d720892251472dcec46e63d16ab54154b6a7549a5d8785b1b3',
        previous_terminal_step=516,
        previous_terminal_sha256='6ef98b68f983c9da9f7c7da4c6470b7e9f8cf72da487ed4cd60a893ac9de2a5d',
        slot_sha256='90fcfee0a99eed13d4ca3d0af122b0b69f6ea43de5287dbf47bc85e109f8c2b7',
    ),
    'atlas-demo0264-a01': dict(
        lane='right', previous='atlas-demo0262-a01', donor='atlas-demo0262-a01', step=320,
        path='atlas-branches/review-slots/atlas-demo0262-a01-step-000320-for-0264-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=320, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_local_backward=True, operator_selection_supersedes_stop_note=True,
        operator_note_id='6af88a4af4b9904fbdf3d0de1f55b8e420e8f73ae1c308e0f53a07d37d8f0ef4', operator_note_step=532,
        previous_feedback_note_id='6af88a4af4b9904fbdf3d0de1f55b8e420e8f73ae1c308e0f53a07d37d8f0ef4',
        previous_terminal_step=536,
        previous_terminal_sha256='1a9e5dd8691e63f06402aa83e2315212c246f080576ff9d6a7002623d359c5d4',
        slot_sha256='6cec0f47d70428c693e3b2428dc27110b989aa6c0d58543b2e68ca836313b819',
    ),
}
R0_ORBIT_BACK_LOWER_SOURCES = {
    'atlas-demo0265-a01': dict(
        lane='left', previous='atlas-demo0263-a01', donor='atlas-demo0261-a01', step=392,
        path='atlas-branches/continuity/atlas-demo0261-a01-for-0265-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=392,
        r1_vertical_yellow_grasp=True, r0_rear_head_lift_back=True, r0_orbit_back_lower=True,
        orbit_back_lower_start_reuse=True, r0_orbit_repeat_of='atlas-demo0263-a01', r0_orbit_repeat_transitions=48,
        reused_run='atlas-demo0263-a01', reused_path='atlas-branches/continuity/atlas-demo0261-a01-for-0263-a01.json',
        reused_sha256='787d499be7087d00babea50777bbde3c7fd21dafe3b710404c74eb4f5063667d',
        operator_note_id='ea6ff52507b16cf1791f55007175e103df58b5ff0277f463d9a4b74b75013edb', operator_note_step=392,
        previous_feedback_note_id='06d65acb19b471fd5074f7ef6d16a4b3b17e6d111e20aa11a8a292d1952a9d5d',
        previous_feedback_note_step=44, previous_terminal_step=48,
        previous_terminal_sha256='84fee1c2c3a104209fe13815556e45d3755f4bff06270cc3af63e9cc5fca7a86',
        slot_sha256='8ab377b0a4c2f621acb16130d437fa05ea1b9a9065f1e832ebb1563ebb7801d0',
    ),
    'atlas-demo0263-a01': dict(
        lane='left', previous='atlas-demo0261-a01', donor='atlas-demo0261-a01', step=392,
        path='atlas-branches/continuity/atlas-demo0261-a01-for-0263-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=392,
        r1_vertical_yellow_grasp=True, r0_rear_head_lift_back=True, r0_orbit_back_lower=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='edc106f8853cb991223ad8d647dcd2e5f3e94d8e1ee5c25468fb6d1b7bd25520', operator_note_step=384,
        previous_feedback_note_id='edc106f8853cb991223ad8d647dcd2e5f3e94d8e1ee5c25468fb6d1b7bd25520',
        previous_terminal_step=392,
        previous_terminal_sha256='8ab377b0a4c2f621acb16130d437fa05ea1b9a9065f1e832ebb1563ebb7801d0',
        slot_sha256='8ab377b0a4c2f621acb16130d437fa05ea1b9a9065f1e832ebb1563ebb7801d0',
    ),
}
R0_REAR_ORBIT_ONLY_SOURCES = {
    'atlas-demo0230-a01': dict(lane='right',previous='atlas-demo0228-a01',donor='atlas-demo0228-a01',step=160,
        path='atlas-branches/review-slots/atlas-demo0228-a01-step-000160-for-0230-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE,periodic_source=True,source_display_step=160,
        r1_vertical_yellow_grasp=True,r0_rear_head_lift_back=True,r0_rear_orbit_only=True,
        operator_selection_supersedes_stop_note=True,
        operator_note_id='f49a3c0405b308008c2d2048ebd85c338e24553885c1edf79c8006fa70c774c1',operator_note_step=228,
        previous_feedback_note_id='f49a3c0405b308008c2d2048ebd85c338e24553885c1edf79c8006fa70c774c1',
        previous_terminal_step=232,previous_terminal_sha256='2975f63fb87272df50549c2c0ecf6665628d596dd4fba9e10a452b99d7f1d5f6',
        slot_sha256='56f70a4a19cb58bd1a2b39ce693ef789ac03f2b31b06bbfa99d50db14bf7ef5f'),
}
POST_CLOSE_TRANSLATION_SOURCES = {
    'atlas-demo0267-a01': dict(
        lane='left', previous='atlas-demo0265-a01', donor='atlas-demo0265-a01', step=48,
        path='atlas-branches/continuity/atlas-demo0265-a01-for-0267-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=48,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, post_close_translation_steps=40,
        operator_note_id='640027fe6d1f45777ea6900a0f4db27095b3ffdba4023c072f389e9fd04ea554',
        slot_sha256='2a73d04406b055d092ce4977042091241722555c36e455ec94bff096a4cce15d',
    ),
    'atlas-demo0270-a01': dict(
        lane='right', previous='atlas-demo0268-a01', donor='atlas-demo0268-a01', step=256,
        path='atlas-branches/continuity/atlas-demo0268-a01-for-0270-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=256,
        r1_vertical_yellow_grasp=True, r0_local_backward=True, post_close_translation_steps=40,
        operator_note_id='2739f678c62b31422651c9ff0700c487a10aaf3fcaaa462bb3de2713d7161a2e',
        slot_sha256='00f6fbb50f05595ab5fe8e7df6e1b50930f5fd5c88eb65787fc7790b44612107',
    ),
    'atlas-demo0269-a01': dict(
        lane='left', previous='atlas-demo0267-a01', donor='atlas-demo0267-a01', step=40,
        path='atlas-branches/continuity/atlas-demo0267-a01-for-0269-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=40,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, post_close_translation_steps=0,
        operator_note_id='7785b8c13151a6cb2926be9a81ecece4143b20b9ddd517d9036cf47fce95d1cc',
        slot_sha256='226151eefb4092c414aa3e6a8dc6e7166062df37118311bcc9bce6aa283a3d85',
    ),
    'atlas-demo0272-a01': dict(
        lane='right', previous='atlas-demo0270-a01', donor='atlas-demo0270-a01', step=40,
        path='atlas-branches/continuity/atlas-demo0270-a01-for-0272-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=40,
        r1_vertical_yellow_grasp=True, r0_local_backward=True, post_close_translation_steps=0,
        operator_note_id='4d0787a2dd649e04b20e46342c5f9112db5ca2d3238d1825db13349db28903de',
        slot_sha256='1c541ff8ee0b133c6eaf6286c443b470dc74ca352de26735e49bb25fcd3b6251',
    ),
    'atlas-demo0271-a01': dict(
        lane='left', previous='atlas-demo0269-a01', donor='atlas-demo0269-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0269-a01-for-0271-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_local_backward=True, post_close_translation_steps=0,
        operator_note_id='f97bba89b3d06d334d8b6ed763db6820df15c694d35e31d5a291259c696a72eb',
        slot_sha256='6269c0fa990cdee463b9b8264c0ccc7aa9d4f5ab8e9ab926ed41c63df9ce568f',
    ),
    'atlas-demo0274-a01': dict(
        lane='right', previous='atlas-demo0272-a01', donor='atlas-demo0272-a01', step=200,
        path='atlas-branches/continuity/atlas-demo0272-a01-for-0274-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=200, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, post_close_translation_steps=0,
        operator_note_id='82933a6b0d462e09a51fe8181a3c154256df45b0ad06ae7002b0ed3110c2a19c',
        slot_sha256='3dfb9af65f202904ecf27d677e321b2103a3e1ebdfce0e0649c3d0d28dd1790d',
    ),
    'atlas-demo0276-a01': dict(
        lane='right', previous='atlas-demo0274-a01', donor='atlas-demo0274-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0274-a01-for-0276-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_local_backward=True, post_close_translation_steps=0,
        operator_note_id='ceca14595db1401d5b30c20378e0eab05aa416594bd43921b8f09410a7d3599b',
        slot_sha256='ff4a5b1c1301937b130d4e60d1a77e212c7d1850422fd14645604913aa32079a',
    ),
    'atlas-demo0273-a01': dict(
        lane='left', previous='atlas-demo0271-a01', donor='atlas-demo0271-a01', step=240,
        path='atlas-branches/continuity/atlas-demo0271-a01-for-0273-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=240, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, post_close_translation_steps=0,
        operator_note_id='40598199bb0d086d74fde212c22eb546d1c95b110866315559adf8b0919c6949',
        slot_sha256='2ca2f309e26d335615dd8aa0650d0e7009635ee622df401f0de557d73dd23ac1',
    ),
    'atlas-demo0278-a01': dict(
        lane='right', previous='atlas-demo0276-a01', donor='atlas-demo0276-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0276-a01-for-0278-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r0_lower_only=True, post_close_translation_steps=0,
        operator_note_id='6adeb1a3fc1b1601bf42c5d37a417cc0931510cedaf61942e13c48b5360d92b5', slot_sha256='f59cae4e2bacf349c4ee0aac97de4a0ef2cd6763c248afd1d6f15539eb578abe',
    ),
    'atlas-demo0275-a01': dict(
        lane='left', previous='atlas-demo0273-a01', donor='atlas-demo0273-a01', step=40,
        path='atlas-branches/continuity/atlas-demo0273-a01-for-0275-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=40, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, post_close_translation_steps=0,
        operator_note_id='68d49a1d204b5070d648248fb03e9060bfaa1fb79905d4f864e083206dd02f45', slot_sha256='1a27e538869f3d8aa7baecd04b307cc3e976ab9079bc44fb0843ea1ea61fb8ec',
    ),
    'atlas-demo0280-a01': dict(
        lane='right', previous='atlas-demo0278-a01', donor='atlas-demo0276-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0276-a01-for-0280-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_operator_lower=True,
        r1_forward_operator_lower_only=True, post_close_translation_steps=0,
        operator_note_id='0afd250d78a70e9aca91cbf61e7efd9ae771fd735a233089ff75c1f17696ccb1', slot_sha256='f59cae4e2bacf349c4ee0aac97de4a0ef2cd6763c248afd1d6f15539eb578abe',
    ),
    'atlas-demo0277-a01': dict(
        lane='left', previous='atlas-demo0275-a02', donor='atlas-demo0275-a02', step=80,
        path='atlas-branches/continuity/atlas-demo0275-a02-for-0277-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_counterclockwise_operator=True, r1_grasp_then_lower=True, post_close_translation_steps=0,
        operator_note_id='cf4ff708d499c1d656457685ea6d3498e5bb7fbe33e4b494d00a3c36319745a1', slot_sha256='8d1a6fc5164a7e08f6b7c66efef93357e7d3af1b7bb7302d54bdb468ec94725c',
    ),
    'atlas-demo0279-a01': dict(
        lane='left', previous='atlas-demo0277-a01', donor='atlas-demo0275-a02', step=80,
        path='atlas-branches/continuity/atlas-demo0275-a02-for-0279-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_operator_lower=True,
        r1_forward_operator_lower_only=True, post_close_translation_steps=0,
        operator_note_id='fecfdb053e68337171da63dd6fe2f61df2a98d032d8094a3a86ecdd5ada39b4b',
        slot_sha256='8d1a6fc5164a7e08f6b7c66efef93357e7d3af1b7bb7302d54bdb468ec94725c',
    ),
    'atlas-demo0284-a01': dict(
        lane='right', previous='atlas-demo0282-a01', donor='atlas-demo0282-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0282-a01-for-0284-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_counterclockwise_operator=True, r1_grasp_then_lower=True,
        r1_grasp_lower_forward=True, post_close_translation_steps=0,
        operator_note_id='d5599c7c1a6e553dc3c4a83ea66267b72f9fe8daaa873977832ef83f14035eb1',
        slot_sha256='794940cb60c3da69e4d53d6efe1a70209901fb04adc0b1a3f33de14ba8a6f0f0',
    ),
    'atlas-demo0281-a01': dict(
        lane='left', previous='atlas-demo0279-a01', donor='atlas-demo0279-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0279-a01-for-0281-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, post_close_translation_steps=0,
        operator_note_id='a2a694a143f47800ef618fcd14b83d45b4e62a0319186a04df825cefec4894be',
        slot_sha256='b47885b393177dbc0c962199f98db1d8f3f698a0c635bacbaab9ad203e636429',
    ),
    'atlas-demo0283-a01': dict(
        lane='left', previous='atlas-demo0281-a01', donor='atlas-demo0281-a01', step=80,
        path='atlas-branches/continuity/atlas-demo0281-a01-for-0283-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_operator_lower=True,
        r1_forward_operator_lower_only=True, post_close_translation_steps=0,
        operator_note_id='2aedd6bc80276c53bae409e22b38ab9624076268eedfa0605eb581e9b1fd0d3f',
        slot_sha256='8494101556013dcd25ae449ebed3b81e9c1bf52163885cd6b0253dea779b43a7',
    ),
    'atlas-demo0282-a01': dict(
        lane='right', previous='atlas-demo0280-a02', donor='atlas-demo0280-a02', step=120,
        path='atlas-branches/continuity/atlas-demo0280-a02-for-0282-a01.json',
        phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
        r1_vertical_yellow_grasp=True, r1_forward_operator=True, post_close_translation_steps=0,
        operator_note_id='a0532c6f087fdeb127bff944d10c02cc95e1df7c4d4a430510b83871dbcdd5b7', slot_sha256='d80f3ff1ca894ec309f3c5ce2052ee43c116f2022195490d99f63327e33182c5',
    ),
}
POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0275-a02'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0275-a01'],
    previous='atlas-demo0275-a01', retry=True, pre_physics_retry=True,
    retry_original_path=POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0275-a01']['path'],
    path='atlas-branches/continuity/atlas-demo0273-a01-for-0275-a02.json',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0280-a02'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0280-a01'],
    previous='atlas-demo0280-a01', retry=True, pre_physics_retry=True,
    retry_original_path=POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0280-a01']['path'],
    path='atlas-branches/continuity/atlas-demo0276-a01-for-0280-a02.json',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0284-a02'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0284-a01'],
    previous='atlas-demo0284-a01', retry=True, restore_recheck=True,
    path='atlas-branches/continuity/atlas-demo0282-a01-for-0284-a02.json',
    previous_terminal_step=0,
    previous_terminal_sha256='97972b647eee1b441ffb7e10fd530a840b52eab22177762170ab69a6b412c62f',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0284-a03'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0284-a02'],
    previous='atlas-demo0284-a02', allow_restore_translation_drift=True,
    path='atlas-branches/continuity/atlas-demo0282-a01-for-0284-a03.json',
    previous_terminal_sha256='3d355aa1dd0f4e90b8517ff1729351a3b94a0883c79f418cd7e3c407d7d7e912',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0286-a01'] = dict(
    lane='right', previous='atlas-demo0284-a03', donor='atlas-demo0284-a03', step=200,
    path='atlas-branches/continuity/atlas-demo0284-a03-for-0286-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=200, periodic_source=True,
    r1_vertical_yellow_grasp=True, r0_backward_lower=True, r0_keep_both_grips=True,
    post_close_translation_steps=0,
    operator_note_id='4614f559f191bf126879a1147f0789bf8bb228bebccfbb096677fecfb6c240cc',
    slot_sha256='134686e7d63f042e0c4e7f276a82ae3d7e6a25b964b1bd4728ca32e0617827f3',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0285-a01'] = dict(
    lane='left', previous='atlas-demo0283-a01', donor='atlas-demo0283-a01', step=120,
    path='atlas-branches/continuity/atlas-demo0283-a01-for-0285-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_and_lower=True,
    post_close_translation_steps=0,
    operator_note_id='8fba198925667ca95ebe9e16ac2878ae980c83408cd7e298f212442780fbf856',
    slot_sha256='cb123d44a8149bfc964a5156f1497479a35460fbd39da3f0458e01d0ae0c7734',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0286-a02'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0286-a01'],
    previous='atlas-demo0286-a01', retry=True, restore_recheck=True,
    retry_start_error='ValueError: G5 continuation requires the approved restored jaw configuration and source support',
    path='atlas-branches/continuity/atlas-demo0284-a03-for-0286-a02.json',
    previous_terminal_step=0,
    previous_terminal_sha256='1db1303413a33a4f3675b6974b15db1b1e77f299e4268bf176b551bf153368c2',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0287-a01'] = dict(
    lane='left', previous='atlas-demo0285-a01', donor='atlas-demo0285-a01', step=40,
    path='atlas-branches/continuity/atlas-demo0285-a01-for-0287-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=40, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_forward_operator=True, post_close_translation_steps=0,
    operator_note_id='775d1505b541e27759ab7be49f86ce13f82f7041880dfa9c4e59b0215ccb74ae',
    slot_sha256='6daf3d334d31ed5ce6abe840c45a4995ff1f42c0c8b703135a934abd543cddfa',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0288-a01'] = dict(
    lane='right', previous='atlas-demo0286-a02', donor='atlas-demo0286-a02', step=120,
    path='atlas-branches/continuity/atlas-demo0286-a02-for-0288-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_without_review_holds=True,
    allow_restore_translation_drift=True, post_close_translation_steps=0,
    donor_closure_reason='r0_backward_lower_native_fixed_target_changed',
    operator_note_id='9dc88d9f1f4582cda5950be35c23be6944e4a49c51610109ff4930d55a184c2c',
    slot_sha256='14c7ff48851ee44ae898e152e88431e5cc9067ea9ae1984be1d53e6db2c8f2d5',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0289-a01'] = dict(
    lane='left', previous='atlas-demo0287-a01', donor='atlas-demo0287-a01', step=120,
    path='atlas-branches/continuity/atlas-demo0287-a01-for-0289-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_counterclockwise_operator=True, r1_grasp_then_raise=True,
    post_close_translation_steps=0,
    operator_note_id='587a5d0af4ae464b86fb9a1803931cc1f849728110133afe0a26dbb148a434c7',
    slot_sha256='2c796f0ad9a73bfa361a0978a0c09616d69f5055ae9306cb4b642199c8609363',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0290-a01'] = dict(
    lane='right', previous='atlas-demo0288-a01', donor='atlas-demo0288-a01', step=120,
    path='atlas-branches/continuity/atlas-demo0288-a01-for-0290-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_raise_with_grips=True,
    post_close_translation_steps=0,
    operator_note_id='666cacf511400b1e221a0603926ca9444ab7a2ec8f068e93f8de6eec004bee8f',
    slot_sha256='30ff9b09205c97155e3076a5a4c4d7655ceda21c8e2e1d45776b98310490f8a4',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0289-a02'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0289-a01'],
    previous='atlas-demo0289-a01', retry=True, restore_recheck=True, allow_restore_translation_drift=True,
    path='atlas-branches/continuity/atlas-demo0287-a01-for-0289-a02.json',
    previous_terminal_step=0,
    previous_terminal_sha256='3709f60641c9d3bee1c999ae50f78b8f18a7f45e119c37576ebf3dfc1813dd3e',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0292-a01'] = dict(
    lane='right', previous='atlas-demo0290-a01', donor='atlas-demo0290-a01', step=120,
    path='atlas-branches/continuity/atlas-demo0290-a01-for-0292-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_with_grips=True,
    post_close_translation_steps=0,
    operator_note_id='280404cd122f2cc053966f52fa00d8fa8613591fb4fae55a06eac5085f959540',
    slot_sha256='0ad21dea4eb1d1625ef5de1f6f42f4d565d5d148df3bb83cd02eba042b34c237',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0294-a01'] = dict(
    lane='right', previous='atlas-demo0292-a01', donor='atlas-demo0292-a01', step=72,
    path='atlas-branches/continuity/atlas-demo0292-a01-for-0294-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=72,
    r1_vertical_yellow_grasp=True, r0_backward_lower=True, r0_keep_both_grips=True,
    post_close_translation_steps=0,
    donor_closure_reason='r1_forward_operator_native_fixed_target_changed',
    operator_note_id='eef607da14d3876af8810fbe426569e5dc26b1dc6685ba5d7c05484b8401b8ed',
    slot_sha256='3dd9331666d1700f655a3e5ffeedc69a54fbe9b197e7e69fb45669418b47bc2e',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0291-a01'] = dict(
    lane='left', previous='atlas-demo0289-a02', donor='atlas-demo0289-a02', step=200,
    path='atlas-branches/continuity/atlas-demo0289-a02-for-0291-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=200, periodic_source=True,
    r1_vertical_yellow_grasp=True, r1_forward_operator=True, r1_forward_with_grips=True,
    post_close_translation_steps=0,
    donor_closure_reason='r1_counterclockwise_operator_native_fixed_target_changed',
    operator_note_id='5070e9ba3d46f6f2208ea46094d616a2320ab6a7253259c8be0f759f30e85990',
    slot_sha256='ffc5e059ad0ad6f0637a70764c465dabb1de146e1311baeb76afb3ed6a423fa0',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0296-a01'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0294-a01'],
    previous='atlas-demo0294-a01', allow_restore_translation_drift=True,
    r0_backward_lower_without_review_holds=True,
    path='atlas-branches/continuity/atlas-demo0292-a01-for-0296-a01.json',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0293-a01'] = dict(
    lane='left', previous='atlas-demo0291-a01', donor='atlas-demo0291-a01', step=80,
    path='atlas-branches/continuity/atlas-demo0291-a01-for-0293-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80, periodic_source=True,
    r1_vertical_yellow_grasp=True, r0_backward_lower=True, r0_keep_both_grips=True,
    post_close_translation_steps=0,
    operator_note_id='9083222678c7265596a45cb67a750fc4f209421c4aeab35e4b6a226aa69ea9ef',
    slot_sha256='501e38060d1f6247ea0965b3c4b06192a3a27b252585f6518f85ec1063f2cd97',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0298-a01'] = dict(
    lane='right', previous='atlas-demo0296-a01', donor='atlas-demo0296-a01', step=100,
    path='atlas-branches/continuity/atlas-demo0296-a01-for-0298-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=100,
    r1_vertical_yellow_grasp=True, r0_backward_lower=True, r0_keep_both_grips=True,
    r0_lower_r1_forward=True, post_close_translation_steps=0,
    operator_note_id='8d4992637b73d1a426f0eb4a86b74eb4b676e62c85e6d424f78f2bc94a4d878b',
    slot_sha256='6a9e9f6ff8dc8181ded17531f40178fdcb5170dba90f43ef15c2d51bd7646834',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0300-a01'] = dict(
    lane='right', previous='atlas-demo0298-a01', donor='atlas-demo0296-a01', step=100,
    path='atlas-branches/continuity/atlas-demo0296-a01-for-0300-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=100,
    r1_vertical_yellow_grasp=True, r0_back_r1_forward=True, post_close_translation_steps=0,
    operator_note_id='36d51597f2b12404a1e6e259bcbc20db447c00950e6a2db778ac5b6e75615f52',
    slot_sha256='6a9e9f6ff8dc8181ded17531f40178fdcb5170dba90f43ef15c2d51bd7646834',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0295-a01'] = dict(
    lane='left', previous='atlas-demo0293-a01', donor='atlas-demo0293-a01', step=80,
    path='atlas-branches/continuity/atlas-demo0293-a01-for-0295-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=80,
    r1_vertical_yellow_grasp=True, r0_lower_only=True, r0_keep_both_grips=True,
    post_close_translation_steps=0,
    donor_closure_reason='r0_backward_lower_native_fixed_target_changed',
    operator_note_id='513e132bb889078be8e3a1f5292d6e8dcbb5d9d38651a09ed51c1c8ea68243c1',
    slot_sha256='3d2bea25a0566ea0c9e3d5a4ab9a7c6bbbf4c34fc245e6e4b544de79e44298b6',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0302-a01'] = dict(
    POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0300-a01'],
    previous='atlas-demo0300-a01', allow_restore_translation_drift=True,
    opposed_without_review_holds=True,
    path='atlas-branches/continuity/atlas-demo0296-a01-for-0302-a01.json',
)

POST_CLOSE_TRANSLATION_SOURCES['atlas-demo0304-a01'] = dict(
    lane='right', previous='atlas-demo0302-a01', donor='atlas-demo0302-a01', step=120,
    path='atlas-branches/continuity/atlas-demo0302-a01-for-0304-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=120, periodic_source=True,
    r1_vertical_yellow_grasp=True, r0_lower_only=True, r0_keep_both_grips=True, r0_lower_r1_raise=True,
    post_close_translation_steps=0,
    operator_note_id='785a6e0a90e09dfe50492669c9cfbc3fa9921162ff6a2b167253bcfc20233768',
    slot_sha256='a2155337b4d1386969e23147c8cb02fefd296f54b53c63751c43110eca591ad4',
)

DEC05_LEFT_RESUME_RUN = 'atlas-demo0297-a01'
DEC05_LEFT_RESUME_GUIDANCE = (
    "Resume from the saved left-lane pose. Move only the R0 base along a counterclockwise arc while keeping R0 "
    "aimed toward the back of the wearer's head. Keep R1 fixed and both existing grasps closed."
)
POST_CLOSE_TRANSLATION_SOURCES[DEC05_LEFT_RESUME_RUN] = dict(
    lane='left', previous='atlas-demo0295-a01', donor='atlas-demo0295-a01', step=52,
    path='atlas-branches/continuity/atlas-demo0295-a01-for-0297-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=52,
    r1_vertical_yellow_grasp=True, r0_clockwise_rear_held=True, r0_counterclockwise_rear_held=True,
    r0_keep_both_grips=True, post_close_translation_steps=0,
    donor_status='completed', donor_closure_reason='r0_lower_only_lift_limit',
    operator_note_id='41003117b3a053a27de16e7f1a0a78a9bf96bd9213984a58d90e6a0d4c347b99',
    slot_sha256='f78fd86674da5f3f1774bd6d1ffe5811a348160f892982d47da4f5137dd9aa8d',
    frame_sha256='0992cf63a9fa3da23ee066f907d8d5ca45b3d50c62ec0cda82ecce81227fdb83',
)

OPEN_HEAD_VIEWS_LEFT_RUN = 'atlas-demo0299-a01'
OPEN_HEAD_VIEWS_RIGHT_RUN = 'atlas-demo0310-a01'
OPEN_HEAD_VIEWS_GUIDANCE = (
    "Release both R0 and R1 grasps from the saved terminal. Then position R0 for a direct view of the back of the "
    "wearer's head and R1 for a direct view of the wearer's face. Keep both grippers open during the positioning."
)
POST_CLOSE_TRANSLATION_SOURCES[OPEN_HEAD_VIEWS_LEFT_RUN] = dict(
    lane='left', previous=DEC05_LEFT_RESUME_RUN, donor=DEC05_LEFT_RESUME_RUN, step=4,
    path='atlas-branches/continuity/atlas-demo0297-a01-for-0299-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=4,
    r1_vertical_yellow_grasp=True, open_gripper_head_views=True, r0_keep_both_grips=True,
    r0_rear_geometry=dict(center_world_xy=[0.020722862603650416, 0.4180290465375128],
                          rear_world_xy=[0.13986709987116158, 0.6673649649356106]),
    post_close_translation_steps=0,
    donor_status='uncertain', donor_closure_reason='r0_counterclockwise_rear_held_native_clearance_changed',
    operator_note_id='75a4d74e39d877ffb77f403f224da8257d2a85f73d3c10991a649eda1ee59593',
    slot_sha256='d65e6ccd7bbfc5c296beb8aa887d61e5a7976a00d367331577af3d17b55ae5a3',
    frame_sha256='feaf4f2800a4c8ceafc17fb4412c30797f411f2eae521ece97833f6a7889d186',
)

DEC05_RIGHT_RESUME_RUN = 'atlas-demo0306-a01'
DEC05_RIGHT_RESUME_GUIDANCE = (
    'Resume from the saved right-lane pose. Keep both existing grasps, bases, arm extensions, and wrist joints fixed. '
    'Continue lowering R0 and raising R1 together.'
)
POST_CLOSE_TRANSLATION_SOURCES[DEC05_RIGHT_RESUME_RUN] = dict(
    lane='right', previous='atlas-demo0304-a01', donor='atlas-demo0304-a01', step=102,
    path='atlas-branches/continuity/atlas-demo0304-a01-for-0306-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=102,
    r1_vertical_yellow_grasp=True, r0_lower_only=True, r0_keep_both_grips=True, r0_lower_r1_raise=True,
    post_close_translation_steps=0,
    donor_status='stopped_by_window', donor_reason='campaign_drain_requested',
    operator_note_id='949cad4416e7d8a6b2bd80b0a2d120b030fef7fe63c502d06b3b009c9978a4ea',
    slot_sha256='5eb12fa03ba8f8f5a58242536c0128d9c19db117a3fc1074f16159ddb9c57b56',
    frame_sha256='b88b625d3b13ac8c1ded9dfcde1d3be0963bd402efbf46feda3279736d1c10ea',
)

RIGHT_REVERSE_RAISE_RUN = 'atlas-demo0308-a01'
RIGHT_REVERSE_RAISE_GUIDANCE = (
    'Resume from the saved right-lane terminal. Move the R0 base straight backward along its own heading while '
    'raising the R1 arm at the same time. Keep both existing grasps and all other joints and base motions fixed.'
)
POST_CLOSE_TRANSLATION_SOURCES[RIGHT_REVERSE_RAISE_RUN] = dict(
    lane='right', previous=DEC05_RIGHT_RESUME_RUN, donor=DEC05_RIGHT_RESUME_RUN, step=256,
    path='atlas-branches/continuity/atlas-demo0306-a01-for-0308-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=256,
    r1_vertical_yellow_grasp=True, r0_local_backward=True, r0_back_r1_raise=True, r0_keep_both_grips=True,
    post_close_translation_steps=0,
    donor_status='operator_feedback', donor_closure_reason='r0_lower_only_operator_feedback',
    operator_note_id='4e6e21ac4323f185f696c4840f118f424f368fdaa300dc6f1abfae1be763efdd',
    slot_sha256='43def30645760c1a4045064c156c5e299ba48c050034dd2f02c4d97fbc4b7b29',
    frame_sha256='2d2d2abc0501c59476843ec8411373b3bc716ad1813688109c71804c902c8c48',
)

POST_CLOSE_TRANSLATION_SOURCES[OPEN_HEAD_VIEWS_RIGHT_RUN] = dict(
    lane='right', previous=RIGHT_REVERSE_RAISE_RUN, donor=RIGHT_REVERSE_RAISE_RUN, step=4,
    path='atlas-branches/continuity/atlas-demo0308-a01-for-0310-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=4,
    r1_vertical_yellow_grasp=True, open_gripper_head_views=True, r0_keep_both_grips=True,
    r0_rear_geometry=dict(center_world_xy=[-0.006642877121372459, 0.3674121960176146],
                          rear_world_xy=[0.2653890855449591, 0.9366998158019944]),
    post_close_translation_steps=0,
    donor_status='uncertain', donor_closure_reason='r0_back_r1_raise_native_fixed_target_changed',
    operator_note_id='f376d7dc1f4ec2b6b768a8d571bb42d8afaa0e8f806d45a6e938860a973c1051',
    slot_sha256='1e1a16a6c9613f73c91cc7b3300cd86b4f4daa28d2801f6fa0d9728f39a720e5',
    frame_sha256='1f9a1b95f024afc030a8e79e96e1939a6f97ff1113ae525432f0fc5328e46beb',
)

OPEN_DUAL_REVERSE_LEFT_RUN = 'atlas-demo0301-a01'
OPEN_DUAL_REVERSE_RIGHT_RUN = 'atlas-demo0312-a01'
OPEN_DUAL_REVERSE_GUIDANCE = (
    'From the saved terminal, keep both R0 and R1 grippers released. Move both bases straight backward at the same time, '
    'each along its own heading. Keep both base headings and all arm and wrist joints fixed.'
)
POST_CLOSE_TRANSLATION_SOURCES[OPEN_DUAL_REVERSE_LEFT_RUN] = dict(
    lane='left', previous=OPEN_HEAD_VIEWS_LEFT_RUN, donor=OPEN_HEAD_VIEWS_LEFT_RUN, step=12,
    path='atlas-branches/continuity/atlas-demo0299-a01-for-0301-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=12,
    r1_vertical_yellow_grasp=True, open_dual_reverse=True,
    r0_rear_geometry=POST_CLOSE_TRANSLATION_SOURCES[OPEN_HEAD_VIEWS_LEFT_RUN]['r0_rear_geometry'],
    post_close_translation_steps=0,
    donor_status='uncertain', donor_closure_reason='open_gripper_head_views_release_unconfirmed',
    operator_note_id='d329e233a277e3b8b71235817b5f74fa544644544aede3d162e5b3e73f71ca6e',
    slot_sha256='095fb201a403358b9224cbd4596410946eb1cb29db89e5a251b67b8023545a92',
    receipt_sha256='e194f1e21552fd353adcca0aa4a8886512d082f44366b57c5297436274c46765',
    frame_sha256='28b9c38ed620c82d3f6a0b9d3c8d736abfb7eb656ff61a587a0935e09f479c5e',
)
POST_CLOSE_TRANSLATION_SOURCES[OPEN_DUAL_REVERSE_RIGHT_RUN] = dict(
    lane='right', previous=OPEN_HEAD_VIEWS_RIGHT_RUN, donor=OPEN_HEAD_VIEWS_RIGHT_RUN, step=12,
    path='atlas-branches/continuity/atlas-demo0310-a01-for-0312-a01.json',
    phase=R1_VERTICAL_YELLOW_GRASP_PHASE, source_display_step=12,
    r1_vertical_yellow_grasp=True, open_dual_reverse=True,
    r0_rear_geometry=POST_CLOSE_TRANSLATION_SOURCES[OPEN_HEAD_VIEWS_RIGHT_RUN]['r0_rear_geometry'],
    post_close_translation_steps=0,
    donor_status='uncertain', donor_closure_reason='open_gripper_head_views_visual_route_unconfirmed',
    operator_note_id='1cde1a1e9d50373f2756d071c817d00c3675c9dadaab33898d6309f4d1b81626',
    slot_sha256='dd4cb0de7735f8fbd4464c61bb1ea64f2e63b04337b55da0425feb105642d578',
    receipt_sha256='bddc7597790f440ad1767777878dde04ff4ddcb5bda86cb142bea4bcf04a3466',
    frame_sha256='e4acb64e398c74762f1bf3b14089b083082dd6a4a681975c042a0ee73aae0423',
)

AUTONOMOUS_GUIDANCE_STARTS = {
    **POST_CLOSE_TRANSLATION_SOURCES,
    'atlas-demo0097-a01': dict(lane='left', previous='atlas-demo0095-a02', donor='atlas-demo0091-a01', step=4,
        path='atlas-branches/continuity/atlas-demo0091-a01-for-0097-a01.json', phase=REAR_ORBIT_PHASE,
        reused_run='atlas-demo0095-a01', reused_path='atlas-branches/continuity/atlas-demo0091-a01-for-0095-a01.json'),
    'atlas-demo0098-a01': dict(lane='right', previous='atlas-demo0096-a02', donor='atlas-demo0096-a02', step=76,
        path='atlas-branches/review-slots/atlas-demo0096-a02-step-000076-for-0098-a01.json',
        phase=REAR_ORBIT_PHASE, periodic_source=True, source_display_step=120),
    'atlas-demo0099-a01': dict(lane='left', previous='atlas-demo0097-a01', donor='atlas-demo0097-a01', step=320,
        path='atlas-branches/review-slots/atlas-demo0097-a01-step-000320-for-0099-a01.json',
        phase=FIXED_BASE_REAR_ARM_PHASE, periodic_source=True, source_display_step=320,
        source_fixed_base_first_axis='arm_extension'),
    'atlas-demo0100-a01': dict(lane='right', previous='atlas-demo0098-a01', donor='atlas-demo0098-a01', step=360,
        path='atlas-branches/review-slots/atlas-demo0098-a01-step-000360-for-0100-a01.json',
        phase=FIXED_BASE_REAR_ARM_PHASE, periodic_source=True, source_display_step=360,
        source_fixed_base_first_axis='wrist_yaw'),
    'atlas-demo0101-a01': dict(lane='left', previous='atlas-demo0099-a01', donor='atlas-demo0097-a01', step=336,
        path='atlas-branches/continuity/atlas-demo0097-a01-for-0101-a01.json',
        phase=REAR_ORBIT_PHASE, source_display_step=336),
    'atlas-demo0102-a01': dict(lane='right', previous='atlas-demo0100-a01', donor='atlas-demo0098-a01', step=366,
        path='atlas-branches/continuity/atlas-demo0098-a01-for-0102-a01.json',
        phase=REAR_ORBIT_PHASE, source_display_step=366),
    'atlas-demo0103-a01': dict(lane='left', previous='atlas-demo0101-a02', donor='atlas-demo0101-a02', step=160,
        path='atlas-branches/continuity/atlas-demo0101-a02-for-0103-a01.json',
        phase=BLUE_HEM_REGRASP_PHASE, source_display_step=240),
    'atlas-demo0104-a01': dict(lane='right', previous='atlas-demo0102-a02', donor='atlas-demo0102-a02', step=158,
        path='atlas-branches/continuity/atlas-demo0102-a02-for-0104-a01.json',
        phase=BLUE_HEM_REGRASP_PHASE, source_display_step=240),
    'atlas-demo0105-a01': dict(lane='left', previous='atlas-demo0103-a01', donor='atlas-demo0103-a01', step=200,
        path='atlas-branches/review-slots/atlas-demo0103-a01-step-000200-for-0105-a01.json',
        phase=LEFT_FRONT_REGRASP_PHASE, periodic_source=True, source_display_step=200),
    'atlas-demo0106-a01': dict(lane='right', previous='atlas-demo0104-a01', donor='atlas-demo0104-a01', step=200,
        path='atlas-branches/review-slots/atlas-demo0104-a01-step-000200-for-0106-a01.json',
        phase=LEFT_FRONT_REGRASP_PHASE, periodic_source=True, source_display_step=200),
    'atlas-demo0107-a01': dict(lane='left', previous='atlas-demo0105-a01', donor='atlas-demo0103-a01', step=200,
        path='atlas-branches/review-slots/atlas-demo0103-a01-step-000200-for-0107-a01.json',
        phase=FIXED_BASE_BLUE_HEM_PROBE_PHASE, periodic_source=True, source_display_step=200),
    'atlas-demo0108-a01': dict(lane='right', previous='atlas-demo0106-a01', donor='atlas-demo0104-a01', step=200,
        path='atlas-branches/review-slots/atlas-demo0104-a01-step-000200-for-0108-a01.json',
        phase=BLUE_HEM_VIEW_CLEARANCE_PHASE, periodic_source=True, source_display_step=200),
    **R0_LOWER_PAIR,
    R0_LOWER_RETRY_RUN: R0_LOWER_RETRY,
    **R0_CONTINUOUS_LOWER_PAIR,
    R0_REAR_ORBIT_RUN: R0_REAR_ORBIT_SOURCE,
    R0_REAR_ORBIT_RIGHT_RUN: R0_REAR_ORBIT_RIGHT_SOURCE,
    **R0_FASTER_ORBIT_PAIR,
    **R0_CONTINUOUS_RETRACT_SOURCES,
    **R0_RESUMED_ORBIT_SOURCES,
    **R0_STRAIGHT_REAR_SOURCES,
    **R0_FORWARD_SLACKEN_SOURCES,
    **R0_ORBIT_UNTIL_FEEDBACK_SOURCES,
    **R0_LOWER_AFTER_ORBIT_SOURCES,
    **R0_STRAIGHT_REAR_AFTER_LOWER_SOURCES,
    **R0_STRAIGHT_REAR_RETRY_SOURCES,
    **R0_BASE_YAW_REAR_SOURCES,
    **R0_BASE_YAW_REAR_RETRY_SOURCES,
    **R0_FASTER_STRAIGHT_REAR_SOURCES,
    **R0_CLOCKWISE_AFTER_STRAIGHT_SOURCES,
    **R1_BLUE_EDGE_VIEW_SOURCES,
    **R1_BLUE_EDGE_VIEW_YAW_START_SOURCES,
    **R1_OUTWARD_VIEW_SOURCES,
    **R1_CONTINUED_OUTWARD_VIEW_SOURCES,
    **R1_OUTWARD_UNTIL_FEEDBACK_SOURCES,
    **R1_FORWARD_LINE_SOURCES,
    **R1_CLOCKWISE_YAW_SOURCES,
    **R1_CONTINUED_CLOCKWISE_YAW_SOURCES,
    **R1_CLOCKWISE_YAW_START_RETRY_SOURCES,
    **R1_GRIPPER_FORWARD_SOURCES,
    **R1_CLOCKWISE_AFTER_GRIPPER_FORWARD_SOURCES,
    **R1_VERTICAL_YELLOW_GRASP_SOURCES,
    **R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES,
    **R1_STRAIGHT_CLOTH_GRASP_SOURCES,
    **R1_CONTINUOUS_ARM_EXTENSION_SOURCES,
    **R1_SLOW_CLOCKWISE_YAW_SOURCES,
    **R1_STRAIGHT_CLOTH_GRASP_AFTER_SLOW_YAW_SOURCES,
    **R1_STRAIGHT_CLOTH_GRASP_FROM_EARLIER_EXTENSION_SOURCES,
    **R1_GRASP_AT_POSE_SOURCES,
    **R1_OPERATOR_GRASP_CONTINUATION_SOURCES,
    **R1_OPERATOR_CLOSE_SOURCES,
    **R1_OPERATOR_EXTEND_THEN_CLOSE_SOURCES,
    **R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES,
    **R1_CLOCKWISE_FRONT_ORBIT_SOURCES,
    **R1_GRIPPER_AXIS_BACKAWAY_SOURCES,
    **R1_GRIPPER_AXIS_BACKAWAY_RETRY_SOURCES,
    **R1_FORWARD_THEN_CLOCKWISE_YAW_SOURCES,
    **R1_GRIPPER_VIEW_LEFT_THEN_CLOCKWISE_YAW_SOURCES,
    **R1_GRIPPER_VIEW_LEFT_SOURCES,
    **R1_GRIPPER_VIEW_RIGHT_SOURCES,
    **R1_GRIPPER_VIEW_RIGHT_CONTINUATION_SOURCES,
    **R1_WEARER_RIGHT_SOURCES,
    **R1_FACE_WEARER_SOURCES,
    **R1_FACE_WEARER_CONTINUATION_SOURCES,
    **R1_HELD_EXTENSION_SOURCES,
    **R1_FACE_WEARER_AFTER_EXTENSION_SOURCES,
    **R1_FACE_WEARER_LEFT_TERMINAL_SOURCES,
    **R1_FACE_WEARER_LEFT_CLEARANCE_OVERRIDE_SOURCES,
    **R1_FACE_WEARER_RIGHT_REVIEW_SOURCES,
    **R1_HELD_EXTENSION_AFTER_YAW_SOURCES,
    **R1_HELD_EXTENSION_LEFT_REVIEW_RETRY_SOURCES,
    **R1_HELD_EXTENSION_RIGHT_YAW_REVIEW_SOURCES,
    **R1_HELD_LIFT_SOURCES,
    **R1_GRIPPER_AXIS_FORWARD_HELD_SOURCES,
    **R1_RELEASE_RETRACT_FACE_SOURCES,
    **R1_FRONTAL_FACE_SOURCES,
    **R1_CLOSE_APPROACH_SOURCES,
    **R0_CLOCKWISE_REAR_HELD_SOURCES,
    **R0_CLOCKWISE_REAR_RELEASE_SOURCES,
    **SHARED_FORWARD_HELD_SOURCES,
    **R0_REAR_R1_MOTION_HELD_SOURCES,
    **R0_CLOCKWISE_REAR_RESUME_SOURCES,
    **R0_CLOCKWISE_REAR_FAST_RELEASE_SOURCES,
    **R0_RETRACT_HELD_SOURCES,
    **R0_BACK_LIFT_HELD_SOURCES,
    **R0_REAR_HEAD_LIFT_BACK_SOURCES,
    **R0_WITHDRAW_HELD_SOURCES,
    **R1_OPEN_WITHDRAW_SOURCES,
    **R1_FRONT_GRASP_CCW_SOURCES,
    **R1_LOWER_THEN_YAW_SOURCES,
    **R1_FORWARD_OPERATOR_SOURCES,
    **R1_COUNTERCLOCKWISE_OPERATOR_SOURCES,
    **R0_BACK_R1_FORWARD_SOURCES,
    **R1_RELEASE_R0_BACK_SOURCES,
    **R0_BACKWARD_LOWER_SOURCES,
    **R0_LOWER_ONLY_SOURCES,
    **R0_REAR_ORBIT_ONLY_SOURCES,
    **R0_REAR_ORBIT_RESTART_SOURCES,
    **R0_ORBIT_LOWER_SOURCES,
    **R0_SLOW_FORWARD_RESTART_SOURCES,
    **R0_LOCAL_BACKWARD_SOURCES,
    **R0_ORBIT_BACK_LOWER_SOURCES,
}


RECONSTRUCTED_35 = 'atlas-branches/reconstructed/35-terminal-000009/source.json'


def approach_profile(run_id, lane, approach_and_lower, options):
    profile = APPROACH_PROFILES.get(run_id)
    flags = tuple(flag for flag in APPROACH_PROFILE_FLAGS if options.get(flag) is True)
    if profile is None:
        if flags:
            raise ValueError('This approach profile is reserved for its approved run')
    elif not approach_and_lower or lane != profile['lane'] or flags != (profile['flag'],):
        raise ValueError('The approved approach run requires its exact lane and motion profile')
    return profile


def autonomous_review(run_id, crown_lead, approach_and_lower, requested):
    resume = run_id in SAME_DEMO_REVIEW_RESUMES
    if not requested and not resume and run_id not in AUTONOMOUS_GUIDANCE_STARTS:
        return False
    match = re.fullmatch(r'atlas-demo([0-9]{4,})-a[0-9]{2,}', run_id)
    if not (requested and crown_lead and approach_and_lower and (resume or match and int(match[1])>=97)):
        raise ValueError('40-transition review requires a supported G5 approach profile')
    return True


def review_display_offset(run_id, source, autonomous):
    resume = SAME_DEMO_REVIEW_RESUMES.get(run_id)
    offset = source.get('display_step_offset',0)
    if type(offset) is not int or offset<0:
        raise ValueError('Invalid transition count for the displayed continuation')
    if (source.get('r0_autonomous_review') is True)!=autonomous:
        raise ValueError('40-transition review must match its approved source profile')
    if autonomous and not source.get('source_guidance_phase'):
        raise ValueError('40-transition review requires a validated source guidance phase')
    if run_id in FIXED_BASE_RESUMES and source.get('source_guidance_phase')!=FIXED_BASE_REAR_ARM_PHASE:
        raise ValueError('This same-demonstration continuation requires its approved fixed-base arm phase')
    orbit_view = run_id in R1_ORBIT_VIEW_RESUMES
    if ((source.get('source_r1_orbit_view') is True)!=orbit_view
            or orbit_view and source.get('source_guidance_phase')!=REAR_ORBIT_PHASE):
        raise ValueError('This continuation must match its approved R1 view and rear-orbit profile')
    if resume:
        lane, donor = resume
        if (offset<=0 or source.get('source_run')!=donor
                or source.get('source_step')!=offset or source.get('slot_observation_step')!=offset
                or source.get('branch_lane')!=lane or source.get('target_run')!=run_id):
            raise ValueError('Same-demonstration review requires its exact validated physical terminal')
    elif offset:
        raise ValueError('A displayed transition count can only be inherited by an approved same-demonstration continuation')
    return offset


def guided_start_source(run_id, lane, path, source):
    profile = AUTONOMOUS_GUIDANCE_STARTS.get(run_id)
    if not profile:
        return None
    note_key = ('source_operator_stop_note' if profile.get('operator_selection_supersedes_stop_note')
                else 'source_operator_visual_selection')
    held_motion = (profile.get('r1_held_extension') or profile.get('r1_held_lift')
                   or profile.get('r1_gripper_axis_forward_while_holding'))
    if (lane!=profile['lane'] or path!=profile['path'] or source.get('target_run')!=run_id
            or source.get('branch_lane')!=lane or source.get('source_run')!=profile['donor']
            or source.get('source_step')!=profile['step']
            or source.get('slot_observation_step')!=profile.get('slot_observation_step',profile['step'])
            or source.get('source_guidance_phase')!=profile['phase']
            or (source.get('periodic_source') is True)!=(profile.get('periodic_source') is True)
            or (source.get('reconstructed_source') is True)!=(profile.get('reconstructed_source') is True)
            or (source.get('source_initial_r0_lower') is True)!=(profile.get('initial_r0_lower') is True)
            or (source.get('source_operator_r0_lower') is True)!=(profile.get('operator_r0_lower') is True)
            or (source.get('source_continuous_r0_lower') is True)!=(profile.get('continuous_r0_lower') is True)
            or (source.get('source_continuous_r0_retract') is True)!=(profile.get('continuous_r0_retract') is True)
            or (source.get('source_reconstruct_r0_lower') is True)!=(profile.get('reconstruct_r0_lower') is True)
            or (source.get('source_orbit_dress_over_head') is True)!=(profile.get('orbit_dress_over_head') is True)
            or (source.get('source_straight_rear') is True)!=(profile.get('straight_rear') is True)
            or (source.get('source_straight_rear_track_line') is True)!=(profile.get('straight_rear_track_line') is True)
            or (source.get('source_r1_blue_sleeve_side_view') is True)!=(profile.get('r1_blue_sleeve_side_view') is True)
            or (source.get('source_r1_outward_view_only') is True)!=(profile.get('r1_outward_view_only') is True)
            or (source.get('source_r1_outward_until_feedback') is True)!=(profile.get('r1_outward_until_feedback') is True)
            or (source.get('source_r1_forward_line') is True)!=(profile.get('r1_forward_line') is True)
            or (source.get('source_r1_clockwise_yaw') is True)!=(profile.get('r1_clockwise_yaw') is True)
            or (source.get('source_r1_clockwise_yaw_continue') is True)!=(profile.get('r1_clockwise_yaw_continue') is True)
            or (source.get('source_r1_slow_clockwise_yaw') is True)!=(profile.get('r1_slow_clockwise_yaw') is True)
            or (source.get('source_r1_gripper_forward') is True)!=(profile.get('r1_gripper_forward') is True)
            or (source.get('source_r1_vertical_yellow_grasp') is True)!=(profile.get('r1_vertical_yellow_grasp') is True)
            or (source.get('source_r1_straight_cloth_grasp') is True)!=(profile.get('r1_straight_cloth_grasp') is True)
            or (source.get('source_r1_grasp_at_pose') is True)!=(profile.get('r1_grasp_at_pose') is True)
            or (source.get('source_r1_operator_extend_and_grasp') is True)!=(profile.get('r1_operator_extend_and_grasp') is True)
            or (source.get('source_r1_operator_yaw_and_grasp') is True)!=(profile.get('r1_operator_yaw_and_grasp') is True)
            or (source.get('source_r1_operator_close') is True)!=(profile.get('r1_operator_close') is True)
            or (source.get('source_r1_operator_extend_before_close') is True)!=(profile.get('r1_operator_extend_before_close') is True)
            or (source.get('source_r1_clockwise_yaw_while_holding') is True)!=(profile.get('r1_clockwise_yaw_while_holding') is True)
            or (source.get('source_r1_clockwise_front_orbit') is True)!=(profile.get('r1_clockwise_front_orbit') is True)
            or (source.get('source_r1_gripper_axis_backaway') is True)!=(profile.get('r1_gripper_axis_backaway') is True)
            or (source.get('source_r1_forward_then_clockwise_yaw') is True)!=(profile.get('r1_forward_then_clockwise_yaw') is True)
            or (source.get('source_r1_gripper_view_left_then_clockwise_yaw') is True)!=(profile.get('r1_gripper_view_left_then_clockwise_yaw') is True)
            or (source.get('source_r1_gripper_view_left') is True)!=(profile.get('r1_gripper_view_left') is True)
            or (source.get('source_r1_gripper_view_right') is True)!=(profile.get('r1_gripper_view_right') is True)
            or (source.get('source_r1_gripper_view_right_continuation') is True)
                !=(profile.get('r1_gripper_view_right_continuation') is True)
            or profile.get('r1_gripper_view_right_continuation') and source.get('post_action_review_pending') is not True
            or (source.get('source_r1_wearer_right') is True)!=(profile.get('r1_wearer_right') is True)
            or profile.get('r1_wearer_right') and source.get('post_action_review_pending') is not True
            or (source.get('source_r1_face_wearer') is True)!=(profile.get('r1_face_wearer') is True)
            or (source.get('source_r1_face_wearer_continuation') is True)
                !=(profile.get('r1_face_wearer_continuation') is True)
            or (source.get('source_r1_face_wearer_operator_clearance_override') is True)
                !=(profile.get('r1_face_wearer_operator_clearance_override') is True)
            or profile.get('r1_face_wearer') and source.get('post_action_review_pending') is not True
            or (source.get('source_r1_held_extension') is True)!=(profile.get('r1_held_extension') is True)
            or (source.get('source_r1_held_extension_fit_clearance') is True)
                !=(profile.get('r1_held_extension_fit_clearance') is True)
            or (source.get('source_r1_held_lift') is True)!=(profile.get('r1_held_lift') is True)
            or (source.get('source_r1_gripper_axis_forward_while_holding') is True)
                !=(profile.get('r1_gripper_axis_forward_while_holding') is True)
            or (source.get('source_r1_release_retract_face') is True)!=(profile.get('r1_release_retract_face') is True)
            or (source.get('source_r1_release_retract_face_resume_open') is True)
                !=(profile.get('r1_release_retract_face_resume_open') is True)
            or profile.get('r1_release_retract_face') and source.get('post_action_review_pending') is not True
            or (source.get('source_r1_frontal_face') is True)!=(profile.get('r1_frontal_face') is True)
            or profile.get('r1_frontal_face') and source.get('post_action_review_pending') is not True
            or (source.get('source_r1_close_approach') is True)!=(profile.get('r1_close_approach') is True)
            or profile.get('r1_close_approach') and source.get('post_action_review_pending') is not False
            or (source.get('source_r0_clockwise_rear_held') is True)!=(profile.get('r0_clockwise_rear_held') is True)
            or (source.get('source_r0_counterclockwise_rear_held') is True)
                != (profile.get('r0_counterclockwise_rear_held') is True)
            or (source.get('source_open_gripper_head_views') is True)!=(profile.get('open_gripper_head_views') is True)
            or (source.get('source_open_dual_reverse') is True)!=(profile.get('open_dual_reverse') is True)
            or (profile.get('open_gripper_head_views') or profile.get('open_dual_reverse')) and (
                source.get('source_r0_rear_geometry') != profile['r0_rear_geometry']
                or source.get('source_operator_visual_selection') != profile['operator_note_id']
                or source.get('post_action_review_pending') is not False)
            or (source.get('source_r1_release_before_r0_clockwise_rear') is True)
                !=(profile.get('r1_release_before_r0_clockwise_rear') is True)
            or source.get('source_r0_clockwise_rear_speed_multiplier')!=profile.get('r0_clockwise_rear_speed_multiplier')
            or (source.get('source_r0_retract_held') is True)!=(profile.get('r0_retract_held') is True)
            or (source.get('source_r0_back_lift_held') is True)!=(profile.get('r0_back_lift_held') is True)
            or (source.get('source_r0_withdraw_only') is True)!=(profile.get('r0_withdraw_only') is True)
            or (source.get('source_r1_open_withdraw') is True)!=(profile.get('r1_open_withdraw') is True)
            or (source.get('source_r1_front_grasp_ccw') is True)!=(profile.get('r1_front_grasp_ccw') is True)
            or source.get('source_r1_front_grasp_color')!=profile.get('r1_front_grasp_color')
            or (source.get('source_r1_front_grasp_base_entry') is True)!=(profile.get('r1_front_grasp_base_entry') is True)
            or (source.get('source_r1_lower_then_yaw') is True)!=(profile.get('r1_lower_then_yaw') is True)
            or (source.get('source_r1_forward_operator') is True)!=(profile.get('r1_forward_operator') is True)
            or (source.get('source_r1_forward_operator_lower') is True)!=(profile.get('r1_forward_operator_lower') is True)
            or (source.get('source_r1_forward_operator_lower_only') is True)
                != (profile.get('r1_forward_operator_lower_only') is True)
            or (source.get('source_r1_counterclockwise_operator') is True)!=(profile.get('r1_counterclockwise_operator') is True)
            or (source.get('source_r1_grasp_then_lower') is True)!=(profile.get('r1_grasp_then_lower') is True)
            or (source.get('source_r1_grasp_then_raise') is True)!=(profile.get('r1_grasp_then_raise') is True)
            or (source.get('source_r1_grasp_lower_forward') is True)!=(profile.get('r1_grasp_lower_forward') is True)
            or (source.get('source_r1_forward_and_lower') is True)!=(profile.get('r1_forward_and_lower') is True)
            or (source.get('source_r1_forward_without_review_holds') is True)
                != (profile.get('r1_forward_without_review_holds') is True)
            or (source.get('source_r1_raise_with_grips') is True)!=(profile.get('r1_raise_with_grips') is True)
            or (source.get('source_r1_forward_with_grips') is True)!=(profile.get('r1_forward_with_grips') is True)
            or (source.get('allow_restore_translation_drift') is True)
                != (profile.get('allow_restore_translation_drift') is True)
            or (source.get('source_r0_back_r1_forward') is True)!=(profile.get('r0_back_r1_forward') is True)
            or (source.get('source_opposed_without_review_holds') is True)
                != (profile.get('opposed_without_review_holds') is True)
            or (source.get('source_r1_release_r0_back') is True)!=(profile.get('r1_release_r0_back') is True)
            or (source.get('source_r0_backward_lower') is True)!=(profile.get('r0_backward_lower') is True)
            or (source.get('source_r0_keep_both_grips') is True)!=(profile.get('r0_keep_both_grips') is True)
            or (source.get('source_r0_lower_r1_forward') is True)!=(profile.get('r0_lower_r1_forward') is True)
            or (source.get('source_r0_lower_r1_raise') is True)!=(profile.get('r0_lower_r1_raise') is True)
            or (source.get('source_r0_back_r1_raise') is True)!=(profile.get('r0_back_r1_raise') is True)
            or (source.get('source_r0_backward_lower_without_review_holds') is True)
                != (profile.get('r0_backward_lower_without_review_holds') is True)
            or (source.get('source_r0_lower_only') is True)!=(profile.get('r0_lower_only') is True)
            or (source.get('source_r0_lower_only_start_reuse') is True)!=(profile.get('lower_only_start_reuse') is True)
            or profile.get('lower_only_start_reuse') and (source.get('source_reused_start') != profile['reused_path']
                or source.get('source_reused_start_sha256') != profile['reused_sha256']
                or source.get('source_r0_lower_repeat_of') != profile['r0_lower_repeat_of']
                or source.get('source_r0_lower_repeat_transitions') != profile['r0_lower_repeat_transitions']
                or source.get('source_operator_stop_note') != profile['previous_feedback_note_id'])
            or (source.get('source_r0_slow_forward') is True)!=(profile.get('r0_slow_forward') is True)
            or (source.get('source_r0_local_backward') is True)!=(profile.get('r0_local_backward') is True)
            or (source.get('source_r0_slow_forward_start_reuse') is True)!=(profile.get('r0_slow_forward_start_reuse') is True)
            or profile.get('r0_backward_lower') and (source.get('post_action_review_pending') is not False
                or source.get('source_operator_visual_selection')!=profile['operator_note_id'])
            or (source.get('source_r0_rear_head_lift_back') is True)!=(profile.get('r0_rear_head_lift_back') is True)
            or (source.get('source_r0_orbit_lower') is True)!=(profile.get('r0_orbit_lower') is True)
            or (source.get('source_r0_orbit_back_lower') is True)!=(profile.get('r0_orbit_back_lower') is True)
            or (source.get('source_r0_orbit_back_lower_start_reuse') is True)!=(profile.get('orbit_back_lower_start_reuse') is True)
            or profile.get('orbit_back_lower_start_reuse') and (source.get('source_reused_start') != profile['reused_path']
                or source.get('source_reused_start_sha256') != profile['reused_sha256']
                or source.get('source_r0_orbit_repeat_of') != profile['r0_orbit_repeat_of']
                or source.get('source_r0_orbit_repeat_transitions') != profile['r0_orbit_repeat_transitions']
                or source.get('source_operator_stop_note') != profile['previous_feedback_note_id'])
            or (source.get('source_r0_rear_orbit_only') is True)!=(profile.get('r0_rear_orbit_only') is True)
            or (source.get('source_r0_rear_orbit_start_reuse') is True)!=(profile.get('r0_rear_orbit_start_reuse') is True)
            or (source.get('source_shared_forward_held') is True)!=(profile.get('shared_forward_held') is True)
            or (source.get('source_r0_rear_r1_yaw_held') is True)!=(profile.get('r0_rear_r1_yaw_held') is True)
            or (source.get('source_r0_rear_r1_lower_held') is True)!=(profile.get('r0_rear_r1_lower_held') is True)
            or (source.get('source_r0_rear_r1_forward_held') is True)!=(profile.get('r0_rear_r1_forward_held') is True)
            or (profile.get('r0_clockwise_rear_held') or profile.get('r0_retract_held') or profile.get('r0_back_lift_held')
                or profile.get('r0_rear_head_lift_back') or profile.get('r1_open_withdraw') or profile.get('r1_front_grasp_ccw')
                or profile.get('r1_lower_then_yaw') or profile.get('r1_forward_operator')
                or profile.get('r1_counterclockwise_operator')
                or profile.get('r0_back_r1_forward')
                or profile.get('r1_release_r0_back')
                or profile.get('r0_lower_only')
                or profile.get('r0_slow_forward')
                or profile.get('r0_local_backward')
                or profile.get('shared_forward_held')
                or profile.get('r0_rear_r1_yaw_held') or profile.get('r0_rear_r1_lower_held') or profile.get('r0_rear_r1_forward_held'))
                and (source.get('post_action_review_pending') is not False
                or source.get('source_operator_visual_selection' if ('post_close_translation_steps' in profile
                                                                      or profile.get('lower_after_local_backward')
                                                                      or profile.get('lower_only_start_reuse')
                                                                      or profile.get('orbit_back_lower_start_reuse'))
                              else 'source_operator_stop_note')!=profile['operator_note_id'])
            or held_motion and source.get('post_action_review_pending') is not True
            or held_motion and (profile.get('periodic_source') or profile.get('r1_gripper_axis_forward_while_holding'))
                and source.get(note_key)!=profile['operator_note_id']
            or (profile.get('r1_operator_close') or profile.get('r1_operator_extend_before_close')
                or profile.get('r1_clockwise_yaw_while_holding') or profile.get('r1_clockwise_front_orbit')
                or profile.get('r1_gripper_axis_backaway') or profile.get('r1_forward_then_clockwise_yaw')
                or profile.get('r1_gripper_view_left_then_clockwise_yaw') or profile.get('r1_gripper_view_left')
                or profile.get('r1_gripper_view_right'))
            and source.get('source_operator_visual_selection')!=profile['operator_note_id']
            or (source.get('source_r1_continuous_arm_extension') is True)!=(profile.get('r1_continuous_arm_extension') is True)
            or (source.get('zero_motion') is True)!=(profile.get('zero_motion_terminal') is True)
            or profile.get('zero_motion_terminal') and source.get('source_capture_qc') is not False
            or profile.get('zero_motion_predecessor') and not profile.get('face_wearer_clearance_predecessor')
                and not profile.get('frontal_face_import_predecessor')
                and not profile.get('r0_retract_startup_retry')
                and not profile.get('r1_front_grasp_start_retry')
                and not profile.get('r1_front_grasp_entry_retry')
                and source.get('source_operator_visual_selection')!=profile['operator_note_id']
            or profile.get('straight_rear_track_line') and source.get('source_straight_rear_axis_reference')!=R0_STRAIGHT_REAR_AXIS_REFERENCE
            or source.get('source_straight_rear_speed_scale')!=profile.get('straight_rear_speed_scale')
            or (source.get('source_forward_slacken') is True)!=(profile.get('forward_slacken') is True)
            or (source.get('source_orbit_until_feedback') is True)!=(profile.get('orbit_until_feedback') is True)
            or source.get('source_orbit_speed_scale')!=profile.get('orbit_speed_scale')
            or profile.get('slot_sha256',source.get('slot_sha256'))!=source.get('slot_sha256')
            or source.get('source_display_step')!=profile.get('source_display_step')
            or source.get('source_post_close_translation_steps')!=profile.get('post_close_translation_steps')
            or source.get('source_fixed_base_first_axis')!=profile.get('source_fixed_base_first_axis')
            or source.get('source_base_yaw_first_sign')!=profile.get('source_base_yaw_first_sign')
            or source.get('source_base_yaw_command_magnitude')!=profile.get('source_base_yaw_command_magnitude')
            or 'source_base_yaw_first_sign' in profile and type(source.get('source_base_yaw_first_sign')) is not int):
        raise ValueError('Guided motion requires its exact approved source and motion profile on the same lane')
    return profile


def assignment(number, side, relative, out, fresh, load_source, *, allow_pending=False, attempt=1):
    index = SIDES.index(side)
    demo = groups.FIRST_PAIR + 2 * (number - 1) + index
    row = fresh(side, demo, 9, 'next_gate', attempt)
    groups.regroup(row)
    row.update(branch_round=number, branch_source=relative,
               continuation_method=METHODS[(number - 1 + index) % len(METHODS)], seed=None, fresh_evaluation=False)
    path = out / relative
    if allow_pending and relative == RECONSTRUCTED_35 and not path.exists():
        row.update(status='waiting_source', source_run='atlas-demo0035-a01', source_kind='reconstructed_terminal',
                   source_checkpoint_step=9, source_gate='carried_to_hands', target_gate='one_wrist',
                   historical_source_run='atlas-demo0026-a01', historical_prefix_steps=239, suffix_steps=9,
                   reason='35번 종료 장면을 재현한 물리 슬롯의 복원 판독 대기')
        return row
    source = load_source(path)
    if source['source_gate'] == 'full_dressing_visual':
        raise ValueError('Finished dressing has no successor action')
    stages = (*MILESTONES, 'full_dressing_visual')
    row.update(source_run=source['source_run'], source_kind=source['kind'], source_checkpoint_step=source['source_step'],
               source_gate=source['source_gate'], target_gate=stages[stages.index(source['source_gate']) + 1],
               source_slot_sha256=source.get('slot_sha256'), source_identity_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if source['kind'] in ('recorded_terminal', 'reconstructed_terminal'):
        for field in ('historical_source_run','historical_prefix_steps','suffix_steps','slot_observation_step','periodic_source','source_display_step'):
            if field in source:
                row[field] = source[field]
    if source.get('r0_autonomous_review') is True:
        row['source_guidance_phase'] = source['source_guidance_phase']
        for field in ('source_fixed_base_first_axis','source_r1_orbit_view'):
            if field in source:
                row[field] = source[field]
    return row


def pair(number, parents, out, fresh, load_source):
    return [assignment(number, side, relative, out, fresh, load_source)
            for side, relative in zip(SIDES, parents, strict=True)]


def activate(data, started, out, fresh, load_source, stamp):
    if data.get('group_protocol') == groups.PAIRED_PROTOCOL:
        return
    if (data.get('collection_window', {}).get('status') != 'drained'
            or any(r['status'] != 'queued' or r.get('started_at') or r['run_id'] in started for r in data['lanes'])):
        raise ValueError('Both old assignments must be fully drained')
    if any(r['demo'] >= groups.FIRST_PAIR for r in data['completed']):
        raise ValueError('An original identifier conflicts with the new pair')
    lanes = pair(1, INITIAL, out, fresh, load_source)
    for row in data['completed']:
        groups.regroup(row)
    data['retired_assignments'] = [dict(run_id=r['run_id'], display_id=r.get('display_id'),
                                        status='unstarted') for r in data['lanes']]
    data.update(group_protocol=groups.PAIRED_PROTOCOL, lanes=lanes, branch_decisions=[])
    data.setdefault('past_collection_windows', []).append(data['collection_window'])
    data['collection_window'] = dict(id='paired-branches-' + stamp(), requested_at=stamp(), mode='until_feedback',
                                     duration_minutes=None, deadline_at=None, status='armed')


def set_pair_sources(data, parents, started, out, fresh, load_source, stamp):
    """Stage the selected donors, keeping reset-only stopped attempts in the historical ledger."""
    if data.get('group_protocol') != groups.PAIRED_PROTOCOL:
        raise ValueError('Paired collection required')
    current = sorted(data['lanes'], key=lambda r: SIDES.index(r['lane']))
    if (len(current) != 2 or [r['lane'] for r in current] != list(SIDES)
            or current[0]['branch_round'] != current[1]['branch_round']):
        raise ValueError('Both lanes must belong to the same paired round')
    history = {r['run_id']:r for r in data['completed']}
    def stopped_before_motion(row):
        archived = history.get(row['run_id'],{})
        return (row['status']=='waiting_peer' and archived.get('status')=='closed'
                and archived.get('step')==0 and archived.get('reason')=='planned_shutdown'
                and groups.technical_only(archived))
    reset_only = (data.get('collection_window',{}).get('status')=='drained'
                  and all(stopped_before_motion(row) for row in current))
    if not reset_only and any(r['status']!='queued' or r.get('started_at') or r['run_id'] in started for r in current):
        raise ValueError('Both next-round assignments must be unstarted or drained before motion')
    if not reset_only and list(parents) == [r['branch_source'] for r in current]:
        return
    number = current[0]['branch_round']
    new = [assignment(number, r['lane'], path, out, fresh, load_source, allow_pending=True,
                      attempt=r['attempt']+int(reset_only)) for r,path in zip(current,parents,strict=True)]
    for old,row in zip(current,new,strict=True):
        if row['demo']!=old['demo'] or row['display_id']!=old['display_id']:
            raise ValueError('Source selection cannot change reserved demonstration IDs')
        if reset_only:
            rid=row['run_id']
            if rid in history or rid in started or any((out/root/rid).exists() for root in ('atlas/runs','collections','atlas-continuations')):
                raise ValueError('Selected retry already has historical artifacts')
            row['parent_run_id']=old['run_id']
    data.setdefault('operator_branch_sources', []).append(dict(
        branch_round=number, at=stamp(), runs=[r['run_id'] for r in new], prior_sources=[r['branch_source'] for r in current],
        sources=list(parents), source_identities=[r.get('source_identity_sha256') for r in new],
        prior_runs=[r['run_id'] for r in current]))
    data['lanes'] = new


CONTINUITY_ROUND=8
CONTINUITY_RULE='same_lane_terminal_47_48_v1'
SOURCE_ERRORS=(OSError,ValueError,KeyError,TypeError)


def final_request_path(out,rid):
    return out/'atlas-continuations'/rid/'operator-close.json'


def final_request_present(out,runs):
    return any(path.exists() or path.is_symlink() for path in (final_request_path(out,rid) for rid in runs))


def continuity_candidates(rows,out,load_source,accepted):
    """Freeze the exact physical parents and rank recoveries separately for each child."""
    from participant.ops import atlas_recorded_terminal as recorded
    options={side:{} for side in SIDES}
    errors={side:{} for side in SIDES}
    requested=final_request_present(out,[r['run_id'] for r in rows])
    receipts={}
    def candidate(relative,basis):
        path=out/relative
        source=load_source(path)
        if source['source_gate'] not in MILESTONES:
            raise ValueError('No successor for this source stage')
        return dict(basis=basis,source=relative,source_run=source['source_run'],source_step=source['source_step'],
                    source_sha256=hashlib.sha256(path.read_bytes()).hexdigest()),source
    for i,row in enumerate(rows):
        side=SIDES[i]
        rid=row['run_id']
        if (row.get('demo')!=47+i or row.get('branch_round')!=CONTINUITY_ROUND or row['lane']!=side
                or rid!=f"atlas-demo{47+i:04d}-a{row['attempt']:02d}"):
            raise ValueError('Continuity requires these exact final lane attempts')
        choices=options[side]
        try:
            if requested:
                request_path=final_request_path(out,rid)
                if request_path.resolve()!=request_path:
                    raise ValueError('Final action request path is not canonical')
                raw=request_path.read_bytes()
                request=json.loads(raw)
                receipts[side]={key:request.get(key) for key in ('request_id','request_step','status','target_step',
                                                                 'frame_sha256','no_safe_final_action')}
                receipts[side]['sha256']=hashlib.sha256(raw).hexdigest()
                if (request.get('schema')!='phyrc-atlas-operator-close-v1' or request.get('run_id')!=rid
                        or request.get('max_additional_actions')!=1 or not request.get('request_id')
                        or request.get('status')!='acknowledged' or request.get('target_step')!=row.get('step')):
                    raise ValueError('Exact operator close boundary was not acknowledged')
            if not row.get('qc') or row.get('step',0)<=0:
                raise ValueError('No QC-verified physical suffix')
            path=recorded.freeze_lane_terminal(out,rid)
            expected=out/'atlas-branches/continuity'/f'{rid}.json'
            if path!=expected:
                raise ValueError('Wrong immutable terminal descriptor')
            terminal,source=candidate(path.relative_to(out).as_posix(),'terminal')
            receipt=row.get('terminal_slot')
            if (source.get('kind')!='recorded_terminal' or source.get('terminal_continuity') is not True
                    or source.get('physically_verified_end') is not False or source.get('recheck_terminal_support') is not True
                    or source.get('branch_lane')!=side or source['source_run']!=rid or source['source_step']!=row['step']
                    or not source.get('slot_sha256') or
                    (receipt is not None and (receipt.get('saved') is not True or receipt.get('step')!=row['step']
                                             or receipt.get('sha256')!=source['slot_sha256']))):
                raise ValueError('Terminal descriptor disagrees with the physical lane or final receipt')
            if requested:
                received=receipts[side]
                if (source.get('operator_selected') is not True or
                        source.get('operator_request')!=f'atlas-continuations/{rid}/operator-close.json'
                        or source.get('operator_request_sha256')!=received['sha256']
                        or source.get('source_frame_sha256')!=received['frame_sha256']
                        or receipt is None or type(source.get('post_action_review_pending')) is not bool):
                    raise ValueError('Exact terminal does not match the operator request, frame or final slot')
                terminal.update(basis='operator_final_terminal',post_action_review_pending=source['post_action_review_pending'])
            choices['terminal']=terminal
        except SOURCE_ERRORS as exc:
            errors[side]['terminal']=str(exc)
        if requested:
            continue
        if side in accepted:
            try:
                end,source=candidate(accepted[side],'verified_partial')
                if source['kind']!='verified_end' or end['source_run']!=rid or not 0<end['source_step']<=row['step']:
                    raise ValueError('Invalid verified intermediate or terminal boundary')
                if end['source_step']==row['step']:
                    end['basis']='verified_terminal'
                choices['verified']=end
            except SOURCE_ERRORS as exc:
                errors[side]['verified']=str(exc)
        try:
            option,_=candidate(row['branch_source'],'original')
            if (option['source_run']!=f'atlas-demo{45+i:04d}-a01' or option['source_step']!=(43,42)[i]
                    or option['source_sha256']!=row.get('source_identity_sha256')):
                raise ValueError('Previous lane source no longer matches its selected #45/#46 boundary')
            choices['original']=option
        except SOURCE_ERRORS as exc:
            errors[side]['original']=str(exc)
    plans={}
    for i,side in enumerate(SIDES):
        peer=SIDES[1-i]
        if requested:
            own=options[side].get('terminal')
            plans[side]=dict(candidates=[own] if own else [],selected=own,restore_rejections=[],
                             operator_final_only=True,operator_request=receipts.get(side))
            continue
        ranked=[]
        def offer(route,scope):
            if route and all(r['source']!=route['source'] and
                             (r['source_run'],r['source_step'])!=(route['source_run'],route['source_step']) for r in ranked):
                ranked.append(dict(route,basis=scope+'_'+route['basis']))
        for owner,scope in ((side,'own'),(peer,'peer')):
            choices=options[owner]
            end=choices.get('verified')
            if end and end['basis']=='verified_terminal':
                offer(end,scope)
            offer(choices.get('terminal'),scope)
            offer(end,scope)
        offer(options[side].get('original'),'own')
        plans[side]=dict(candidates=ranked,selected=ranked[0] if ranked else None,restore_rejections=[])
    return plans,errors


def continuity_row(side,chosen,out,fresh,load_source,attempt=1):
    if chosen:
        row=assignment(9,side,chosen['source'],out,fresh,load_source,attempt=attempt)
        if row['source_identity_sha256']!=chosen['source_sha256']:
            raise ValueError('Continuity candidate changed after it was selected')
        row.update(selection_basis=chosen['basis'],continuity_source=chosen['basis'].endswith('_terminal'))
        if chosen['basis']=='operator_final_terminal':
            row['post_action_review_pending']=chosen['post_action_review_pending']
        return row
    row=fresh(side,49+SIDES.index(side),9,'next_gate',attempt)
    groups.regroup(row)
    row.update(branch_round=9,status='feedback_requested',selection_basis='no_safe_source',continuity_source=False,
               reason='검증된 출발 자세가 남지 않아 운영자 확인 대기',seed=None,fresh_evaluation=False)
    return row


def used_run_id(data,out,rid):
    return (any(r['run_id']==rid for r in data['completed']) or any(
        (out/root/rid).exists() for root in ('atlas/runs','collections','atlas-continuations','operator-traces')))


def reconcile_queued_continuity(data,out,fresh,load_source,stamp):
    """Apply the new rule under the owner's ledger lock if an older scheduler reserved 49/50."""
    if data.get('group_protocol')!=groups.PAIRED_PROTOCOL:
        return False
    current=sorted(data.get('lanes',[]),key=lambda row:SIDES.index(row['lane']))
    demos=[r.get('demo') for r in current]
    if demos==[47,48]:
        parent_ids=[r['run_id'] for r in current]
        if (data.get('collection_window',{}).get('status')!='drained' or
                not all(r.get('branch_round')==8 and r.get('status')=='waiting_peer' for r in current)
                or not final_request_present(out,parent_ids)):
            return False
        if any(used_run_id(data,out,f'atlas-demo{number:04d}-a01') for number in (49,50)):
            raise ValueError('Future reservations already have launch artifacts')
        archived={r['run_id']:r for r in data['completed'] if r.get('status')=='closed'}
        if any(r['run_id'] not in archived or archived[r['run_id']].get('step')!=r.get('step') for r in current):
            raise ValueError('Missing exact finished parents for offline operator selection')
        if any(d.get('branch_round')==8 for d in data.get('branch_decisions',[])):
            raise ValueError('A prior decision already allocated these parent runs')
        return advance(data,out,fresh,load_source,stamp)
    if demos!=[49,50] or any(r.get('branch_round')!=9 for r in current):
        return False
    decisions=data.get('branch_decisions') or []
    if not decisions or decisions[-1].get('branch_round')!=CONTINUITY_ROUND:
        raise ValueError('Missing authorized parent round decision')
    previous=decisions[-1]
    if previous.get('selection_rule')==CONTINUITY_RULE:
        if previous.get('operator_final_only') or not final_request_present(out,previous['runs']):
            return False
    if ([r['lane'] for r in current]!=list(SIDES) or
            any(r.get('status')!='queued' or r.get('attempt')!=1 or r.get('started_at')
            or r['run_id']!=f"atlas-demo{r['demo']:04d}-a01" for r in current)
            or any(r.get('branch_round')==9 for r in data.get('operator_branch_sources',[]))):
        raise ValueError('Continuity reconciliation requires both untouched queued assignments')
    if any(used_run_id(data,out,r['run_id']) for r in current):
        raise ValueError('A successor already has physical or launch artifacts')
    history={r['run_id']:r for r in data['completed'] if r.get('status')=='closed'}
    rows=[dict(history[rid],status='waiting_peer') for rid in previous['runs']]
    if [r['demo'] for r in rows]!=[47,48]:
        raise ValueError('Prior decision does not identify these exact parent runs')
    # Evaluate a private copy. Publish all replacements together after both donors have been checked.
    staged=dict(data,lanes=rows,completed=[dict(r) for r in data['completed']],branch_decisions=[])
    if not advance(staged,out,fresh,load_source,stamp):
        raise ValueError('Could not reconcile the closed parent pair')
    decision=staged['branch_decisions'][0]
    decision['superseded_selection']={k:previous.get(k) for k in ('at','next_sources','outcome')}
    data['lanes']=staged['lanes']
    data['completed']=staged['completed']
    decisions[-1]=decision
    return True


def retry_failed_start(data,row,out,fresh,load_source,stamp):
    """Move a physically rejected cold start down its finite, already-authorized source list."""
    if (row.get('source_restore_rejected') is not True or row.get('status')!='closed' or row.get('step')!=0
            or row.get('branch_round')!=9 or row.get('lane') not in SIDES
            or row.get('demo')!=49+SIDES.index(row['lane'])):
        return None
    decision=next((d for d in reversed(data.get('branch_decisions',[])) if d.get('selection_rule')==CONTINUITY_RULE),None)
    if not decision:
        return None
    side=row['lane']
    plan=decision['lane_sources'][side]
    candidates=plan['candidates']
    index=next((i for i,c in enumerate(candidates) if c['source']==row.get('branch_source') and
                c['source_sha256']==row.get('source_identity_sha256')),None)
    if index is None:
        raise ValueError('Rejected cold start is outside the authorized fallback list')
    rejections=plan['restore_rejections']
    if not any(old['run_id']==row['run_id'] for old in rejections):
        rejections.append(dict(run_id=row['run_id'],source=candidates[index]['source'],at=stamp(),
                               reason='cold_source_restore_rejected'))
    next_id=f"atlas-demo{row['demo']:04d}-a{row['attempt']+1:02d}"
    if used_run_id(data,out,next_id):
        plan['reservation_conflict']=next_id
        return dict(row,status='feedback_requested',reason='다음 시도 ID에 기존 기록이 있어 운영자 확인 대기',
                    selection_basis='existing_attempt_conflict',continuity_source=False)
    failed_sources={r['source'] for r in rejections}
    for candidate in candidates[index+1:]:
        if candidate['source'] in failed_sources or candidate['source'] in plan.get('invalid_sources',{}):
            continue
        try:
            child=continuity_row(side,candidate,out,fresh,load_source,row['attempt']+1)
        except SOURCE_ERRORS as exc:
            plan.setdefault('invalid_sources',{})[candidate['source']]=str(exc)
            continue
        child['parent_run_id']=row['run_id']
        plan['selected']=candidate
        break
    else:
        plan['selected']=None
        # A held lane keeps the already closed attempt's ID.
        child=dict(row,status='feedback_requested',reason='검증된 출발 자세가 남지 않아 운영자 확인 대기',
                   selection_basis='no_safe_source',continuity_source=False)
    decision.setdefault('initial_next_sources',list(decision['next_sources']))
    decision['next_sources'][SIDES.index(side)]=plan['selected']['source'] if plan['selected'] else None
    for parent in data['completed']:
        if parent['run_id'] in decision['runs']:
            verified=decision['accepted'].get(parent['lane'])
            parent['end_source_promoted']=bool(verified and verified in decision['next_sources'])
    return child


def advance(data, out, fresh, load_source, stamp):
    rows = sorted(data['lanes'], key=lambda row: SIDES.index(row['lane']))
    if any(r['status'] != 'waiting_peer' for r in rows):
        return False
    number = rows[0]['branch_round']
    if len(rows) != 2 or [r['lane'] for r in rows] != list(SIDES) or rows[1]['branch_round'] != number:
        raise ValueError('Round is missing its peer')
    accepted = {}
    rejected = {}
    finished = False
    for r in rows:
        expected = f"atlas-continuations/{r['run_id']}/end-source.json"
        if r.get('qc') and r.get('step', 0) > 0 and r.get('verified_end_source') == expected:
            try:
                source = load_source(out / expected)
                if source['source_run'] != r['run_id'] or source['kind'] != 'verified_end':
                    raise ValueError('Wrong endpoint identity')
                if source['source_gate'] not in (*MILESTONES, 'full_dressing_visual'):
                    raise ValueError('Unrecognized endpoint stage')
            except (OSError, ValueError, KeyError, TypeError) as exc:
                rejected[r['lane']] = str(exc)
                continue
            accepted[r['lane']] = expected
            finished = finished or source['source_gate'] == 'full_dressing_visual'
    if len(accepted) == 1:
        parents = [next(iter(accepted.values()))] * 2
    else:
        parents = [accepted.get(r['lane'], r['branch_source']) for r in rows]
    outcome = ('dressing_complete' if finished else
               ('both_advance', 'share_success', 'retry_last_sources')[2-len(accepted)])
    decision = dict(branch_round=number, at=stamp(), outcome=outcome, accepted=accepted, rejected=rejected,
                    runs=[r['run_id'] for r in rows], next_sources=[] if finished else parents)
    promoted = {r['run_id']: r['lane'] in accepted for r in rows}
    next_lanes=None
    if number==CONTINUITY_ROUND and not finished:
        plans,errors=continuity_candidates(rows,out,load_source,accepted)
        chosen=[plans[side]['selected'] for side in SIDES]
        next_lanes=[continuity_row(side,selected,out,fresh,load_source) for side,selected in zip(SIDES,chosen)]
        selected_paths=[c['source'] if c else None for c in chosen]
        final_only=all(plans[s].get('operator_final_only') for s in SIDES)
        decision.update(selection_rule=CONTINUITY_RULE,outcome='operator_final_terminals' if final_only else 'lane_terminal_continuity',
                        lane_sources=plans,source_exclusions=errors,next_sources=selected_paths)
        if final_only:
            decision['operator_final_only']=True
        promoted={r['run_id']:accepted.get(r['lane']) in selected_paths and r['lane'] in accepted for r in rows}
    for r in data['completed']:
        if r.get('run_id') in promoted:
            r['end_source_promoted'] = promoted[r['run_id']]
    if finished:
        for r in rows:
            r.update(end_source_promoted=promoted[r['run_id']], status='goal_reached')
    else:
        data['lanes'] = next_lanes or pair(number + 1, parents, out, fresh, load_source)
    data['branch_decisions'].append(decision)
    return True


def retry(row, run_id, stamp, now):
    # Infrastructure retries retain their round and never create a scored or promoted endpoint.
    keep = ('lane', 'demo', 'method', 'goal', 'seed', 'model', 'effort', 'method_version',
            'group_id', 'display_id', 'start_mode', 'bridge', 'branch_round', 'branch_source',
            'source_run', 'source_kind', 'source_checkpoint_step', 'source_gate', 'source_slot_sha256',
            'source_identity_sha256', 'target_gate', 'historical_source_run', 'historical_prefix_steps',
            'suffix_steps', 'slot_observation_step', 'fresh_evaluation', 'continuation_method','selection_basis','continuity_source','post_action_review_pending')
    assignment = {k: row[k] for k in keep if k in row}
    attempt = row['attempt'] + 1
    method = row['continuation_method']
    if row.get('reason') == 'policy_no_motion':
        method = METHODS[(METHODS.index(method) + 1) % len(METHODS)]
    assignment.update(attempt=attempt, run_id=run_id(row['demo'], attempt), updated_at=stamp(),
                      started_at=None, status='queued', reason=None, parent_run_id=row['run_id'],
                      continuation_method=method, retry_after=now + min(120, 5 * attempt))
    return assignment
