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
AUTONOMOUS_GUIDANCE_STARTS = {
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
    if (lane!=profile['lane'] or path!=profile['path'] or source.get('target_run')!=run_id
            or source.get('branch_lane')!=lane or source.get('source_run')!=profile['donor']
            or not profile['step']==source.get('source_step')==source.get('slot_observation_step')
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
            or (profile.get('r1_operator_close') or profile.get('r1_operator_extend_before_close')
                or profile.get('r1_clockwise_yaw_while_holding') or profile.get('r1_clockwise_front_orbit')
                or profile.get('r1_gripper_axis_backaway') or profile.get('r1_forward_then_clockwise_yaw')
                or profile.get('r1_gripper_view_left_then_clockwise_yaw') or profile.get('r1_gripper_view_left')
                or profile.get('r1_gripper_view_right'))
            and source.get('source_operator_visual_selection')!=profile['operator_note_id']
            or (source.get('source_r1_continuous_arm_extension') is True)!=(profile.get('r1_continuous_arm_extension') is True)
            or (source.get('zero_motion') is True)!=(profile.get('zero_motion_terminal') is True)
            or profile.get('zero_motion_terminal') and source.get('source_capture_qc') is not False
            or profile.get('zero_motion_predecessor') and source.get('source_operator_visual_selection')!=profile['operator_note_id']
            or profile.get('straight_rear_track_line') and source.get('source_straight_rear_axis_reference')!=R0_STRAIGHT_REAR_AXIS_REFERENCE
            or source.get('source_straight_rear_speed_scale')!=profile.get('straight_rear_speed_scale')
            or (source.get('source_forward_slacken') is True)!=(profile.get('forward_slacken') is True)
            or (source.get('source_orbit_until_feedback') is True)!=(profile.get('orbit_until_feedback') is True)
            or source.get('source_orbit_speed_scale')!=profile.get('orbit_speed_scale')
            or profile.get('slot_sha256',source.get('slot_sha256'))!=source.get('slot_sha256')
            or source.get('source_display_step')!=profile.get('source_display_step')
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
