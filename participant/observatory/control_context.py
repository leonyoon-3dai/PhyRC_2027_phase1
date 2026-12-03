"""Read-only operator context for the private Atlas dashboard."""
from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import re
from threading import Lock

from participant.collection.named_actions import CHANNELS

RUN = re.compile(r'atlas-demo(\d{4,})-a(\d{2,})')
SECRET = re.compile(r'(?i)\b(?:hf_[a-z0-9]{16,}|sk-[a-z0-9_-]{18,}|gh[pousr]_[a-z0-9]{16,}|github_pat_[a-z0-9_]{16,}|eyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+)\b')
AUTH_HEADER = re.compile(r'(?i)(\b(?:bearer\s+|(?:api[_-]?key|access[_-]?token|password)\s*[:=]\s*))[a-z0-9_.-]{8,}')
SIDE = {'left_wrist': '왼팔', 'right_wrist': '오른팔'}
AXES = {
    'base_forward': ('전진', '후진'), 'base_left': ('왼쪽 이동', '오른쪽 이동'),
    'base_CCW_yaw': ('왼쪽 회전', '오른쪽 회전'), 'lift': ('상승', '하강'),
    'arm_extension': ('팔 뻗기', '팔 수축'), 'wrist_yaw': ('손목 좌회전', '손목 우회전'),
    'wrist_pitch': ('손목 위로 굽힘', '손목 아래로 굽힘'),
    'wrist_roll': ('손목 반시계 회전', '손목 시계 회전'), 'gripper': ('집게 닫기', '집게 열기'),
}
GOAL = '양쪽 집게로 옷을 지지하면서 한 팔씩 팔꿈치 쪽으로 짧게 당기고, 정착 후 반대쪽을 이어갑니다.'
NECK_GOAL = '한 로봇씩 노란 밑단 중앙 옆으로 재파지하고, 실제 목둘레를 머리 위로 넘겨 양쪽 어깨에 정착시킵니다.'
CROWN_LEAD_GOAL = 'R1이 집게를 열고 짧게 물러나는 동안 R0가 잡고 있던 천을 들어 실제 목둘레를 머리 위로 넘깁니다.'
CROWN_CONTINUE_GOAL = 'R1은 열린 채 대기하고 R0가 기존 파지로 옷을 머리 위로 넘기는 동작을 이어갑니다.'
CROWN_RETREAT_GOAL = 'R0가 기존 파지로 착의를 이어가는 동안 R1을 착용자에게서 더 물려 작업 공간을 확보합니다.'
CROWN_SHOULDER_GOAL = 'R0가 기존 파지로 착의를 이어가는 동안 R1이 착용자의 왼쪽 어깨 바깥쪽으로 이동해 시야를 확보합니다.'
REAR_GUIDE_GOAL = 'R1은 열린 채 대기하고 R0가 기존 파지로 착용자 등 뒤쪽을 향해 이동하며 옷을 머리 위로 넘깁니다.'
WRIST_PROBE_GOAL = 'R1을 열린 채 두고 R0의 손목 각도를 작게 바꿔 천이 정수리 뒤쪽으로 따라오는지 확인합니다.'
ARM_LOWER_GOAL = 'R1을 열린 채 두고 R0가 같은 천을 잡으면서 팔 높이를 조금 낮춘 뒤 착의를 이어갑니다.'
APPROACH_AND_LOWER_GOAL = 'R0가 기존 파지로 착용자 쪽으로 접근하고 팔을 등 뒤쪽으로 돌린 뒤 팔과 손목을 조금씩 낮춥니다.'
VERIFIED_APPROACH_GOAL = '같은 시작 자세에서 시험한 전진 영상을 현재 영상과 비교한 뒤 R0로 착의를 이어갑니다.'
SIDE_VIEW_GOAL = 'R0가 천을 고정하는 동안 R1로 착용자 옆 시야를 확보한 뒤 R0 움직임을 시작합니다.'
REAR_ORBIT_VIEW_GOAL = 'R0가 천을 고정하는 동안 R1을 왼쪽으로 옮겨 R0를 바라보게 한 뒤 R0의 시계 방향 후방 이동을 재개합니다.'
CLOCKWISE_REAR_ORBIT_GOAL = 'R1을 열린 채 두고 R0가 기존 파지로 의자 바깥을 따라 시계 방향으로 착용자 등 뒤로 이동합니다.'
FIXED_BASE_REAR_ARM_GOAL = '두 로봇 베이스를 멈춘 채 R0가 같은 천을 잡고 팔과 손목으로 착용자 등 뒤쪽에 유도합니다.'
BLUE_HEM_REGRASP_GOAL = 'R0 파지를 유지하면서 R1을 파란 옷단에 접근시킵니다. R1 파지를 확인한 뒤 양쪽에서 착의를 이어갑니다.'
LEFT_FRONT_REGRASP_GOAL = 'R0 파지를 유지하며 R1이 시계 방향으로 이동해 착용자 왼팔 앞 시야를 확보합니다. 파란 옷단을 잡은 뒤 왼쪽 어깨로 유도합니다.'
R1_CLOCKWISE_YAW_GOAL = 'R0 파지와 R1의 열린 집게를 유지하면서 R1 베이스를 시계 방향으로 회전합니다.'
R1_GRIPPER_FORWARD_GOAL = 'R0 파지를 유지하면서 R1 베이스를 열린 그리퍼가 향하는 정면 방향으로 이동합니다.'
R1_VERTICAL_YELLOW_GOAL = 'R0가 기존 파지를 유지하는 동안 R1이 그리퍼를 위아래로 정렬하고 팔을 뻗어 노란 V자 왼쪽 가장자리를 잡습니다.'
R1_STRAIGHT_CLOTH_GOAL = 'R0의 파지를 유지하며 R1 팔을 정면으로 뻗고, 앞의 옷감이 열린 패드 사이에 들어오면 잡습니다.'
R1_GRASP_AT_POSE_GOAL = 'R0 파지를 유지하며 현재 열린 R1 집게 사이의 옷감을 확인하고 잡습니다.'
R1_CONTINUOUS_ARM_GOAL = 'R0의 파지와 R1의 열린 집게를 유지하며 피드백이 올 때까지 R1 팔을 계속 뻗습니다.'
FIXED_BASE_FIRST_AXES = {'arm_extension': '팔을 뻗거나 수축하는 축을 먼저 확인합니다.',
                         'wrist_yaw': '손목 좌우 회전 축을 먼저 확인합니다.'}
NECK_PHASE = {
    'r0_release_lift': 'R1 집게 열기·짧은 후퇴와 R0 기존 파지 상승을 동시에 실행하기',
    'r0_guide_r1_retreat': 'R0 기존 파지 이동과 열린 R1의 추가 후퇴를 동시에 진행하기',
    'r0_guide_r1_left_view': 'R0 착의 이동과 R1의 착용자 왼쪽 어깨 바깥쪽 이동을 동시에 진행하기',
    'r0_guide_over_rear': '기존 파지로 의자 바깥쪽을 따라 등 뒤로 이동하며 옷을 유도하기',
    'r0_wrist_probe': '본체와 파지를 유지한 채 손목 각도를 작게 바꾸기',
    'r0_wrist_probe_check': '손목 조정 전후의 천 위치를 비교하기',
    'r0_arm_lower': '기존 파지와 손목 각도를 유지한 채 팔 높이를 조금 낮추기',
    'r0_arm_lower_check': '팔을 낮춘 뒤 파지와 착의 경로를 확인하기',
    'r0_approach_wearer': '기존 파지를 유지하며 R0 베이스를 착용자 쪽으로 조금 옮기기',
    'r0_turn_arm_toward_rear': 'R0 본체를 살짝 돌려 팔을 착용자 등 뒤 방향으로 보내기',
    'r0_clockwise_rear_orbit': '같은 천을 잡고 의자 바깥을 따라 시계 방향으로 착용자 등 뒤로 이동하기',
    'r0_fixed_base_rear_arm': '두 베이스를 멈춘 채 R0 팔과 손목으로 같은 천을 착용자 등 뒤로 유도하기',
    'r0_retract_toward_rear': '같은 천을 잡은 채 팔을 조금 수축해 착용자 등 뒤쪽으로 유도하기',
    'r0_autonomous_neutral': '같은 파지와 위치를 유지하며 옷감 정착 확인하기',
    'r0_lower_arm_and_wrist': '같은 천을 잡고 팔과 손목을 조금씩 낮추기',
    'r1_side_view_translate': 'R0 파지를 유지하며 R1을 착용자 왼쪽 어깨 바깥으로 옮기기',
    'r1_side_view_yaw': 'R1 방향을 조금 돌려 옷단과 머리·어깨 사이를 카메라 안에 담기',
    'r1_orbit_view_translate': 'R0 파지와 위치를 유지하며 열린 R1을 왼쪽으로 이동하기',
    'r1_orbit_view_yaw': 'R1을 돌려 R0와 잡은 천이 카메라에 들어오게 하기',
    'r1_blue_hem_regrasp': 'R0 파지를 유지하며 R1으로 파란 옷단의 파지점 찾기',
    'r1_left_front_regrasp': 'R1이 시계 방향으로 이동해 착용자 왼팔 앞 시야 확보하기',
    'r1_left_arm_view_translate': 'R0 파지를 유지하며 R1을 시계 방향으로 옮겨 착용자 왼팔 앞 시야 확보하기',
    'r1_left_arm_view_yaw': 'R1 방향을 조정해 착용자 왼팔을 정면으로 바라보기',
    'r1_clockwise_yaw': '베이스만 시계 방향으로 회전하기',
    'r1_gripper_forward': '그리퍼 정면 방향으로 베이스 이동하기',
    'r1_vertical_yellow_roll': '열린 그리퍼의 패드가 위아래로 오도록 손목 돌리기',
    'r1_vertical_yellow_extend': '노란 V자 왼쪽 가장자리 쪽으로 열린 그리퍼 내밀기',
    'r1_vertical_yellow_close': '노란 가장자리를 위아래 패드 사이에서 닫기',
    'r1_vertical_yellow_verify': '같은 노란 가장자리가 두 패드 사이에 잡혔는지 확인하기',
    'r1_continuous_arm_extension': '열린 집게 자세로 팔을 계속 뻗기',
    'r1_hem_approach': 'R0 파지를 유지하고 R1 집게를 파란 옷단의 파지점으로 이동하기',
    'r1_hem_close': '파란 옷단이 R1 패드 사이에 있는지 보고 집게 닫기',
    'r1_hem_verify': 'R1에 잡힌 파란 옷단이 정착 뒤에도 유지되는지 확인하기',
    'r1_hem_pull_left_shoulder': 'R1으로 파란 옷단을 왼쪽 어깨에 유도하고 R0 파지를 유지하기',
    'r0_crown_continue': '현재 파지로 옷을 머리 위쪽으로 이동하기',
    'orbit_release': 'R0이 천을 지지하는 동안 R1 그리퍼를 먼저 열기',
    'left_shoulder_orbit': 'R1이 착용자 왼쪽으로 시계 방향 이동하며 왼쪽 어깨가 보이는지 확인하기',
    'left_shoulder_extra': '왼쪽 어깨가 보이는 상태에서 같은 방향으로 한 번 더 짧게 이동하기',
    'base_retreat': '양쪽 파지를 유지한 채 작업 로봇을 바깥쪽으로 물려 공간을 확보하기',
    'release': '반대쪽 천을 지지한 채 작업 그리퍼를 열기',
    'position': '노란 밑단 중앙 옆으로 이동해 다시 잡기',
    'test_grasp': '새 파지점에서 천이 그리퍼를 따라오는지 짧게 시험하기',
    'confirm_grasp': '새 파지점과 천 지지를 확인하기',
    'crown': '실제 목둘레를 정수리 위로 올리기',
    'neck_through': '머리를 같은 목둘레로 통과시키기',
    'shoulders': '옷을 양쪽 어깨로 내려 정착시키기',
}
PHASE = {
    'loading_source': '저장 자세를 여는 중입니다.',
    'source_review': '복원된 화면에서 같은 천을 두 집게가 받치고 있는지 확인 중입니다.',
    'independent_review': '정착 후 같은 천이 남아 있는지, 밑단이 이동했는지 확인 중입니다.',
    'plan_reassessment': '현재 화면에서 다음 이동 방향을 확인 중입니다.',
    'waiting_plan_review': '현재 전이에 연결된 운영자 관찰을 기다립니다.',
    'model_request': '판독에서 확인한 방향으로 다음 동작을 계획 중입니다.',
    'replanning_on_same_frame': '현재 자세를 유지하며 다음 동작을 다시 계획 중입니다.',
    'executing_action': '정해진 동작과 정착을 진행하고 있습니다.',
    'saving_review_slot': '현재 정착 자세를 물리 슬롯으로 저장 중입니다.',
    'validating_capture': '실행 기록을 검증 중입니다.',
}
MOTION_STATUS = {
    'r0_autonomous_neutral': ('현재 자세 유지 중', '현재 확인된 파지를 유지한 채 다음 영상 판독 지점까지 정착합니다.'),
    'r1_orbit_view_translate': ('R1 왼쪽 이동 중', 'R0가 천을 잡은 채 R1이 왼쪽으로 이동합니다.'),
    'r1_orbit_view_yaw': ('R1 시야 방향 조정 중', 'R1이 회전해 R0와 천이 카메라에 들어오게 합니다.'),
    'r0_clockwise_rear_orbit': ('R0 시계 방향 이동 중', 'R0가 같은 천을 잡고 착용자 등 뒤쪽으로 이동합니다.'),
    'r1_hem_approach': ('R1 파지점 접근 중', 'R0가 천을 잡은 채 R1이 파란 옷단으로 접근합니다.'),
    'r1_hem_close': ('R1 집게 닫는 중', '파란 옷단에 닿은 R1 집게를 닫습니다.'),
    'r1_hem_verify': ('R1 파지 확인 중', '파란 옷단이 R1 패드 사이에 유지되는지 확인합니다.'),
    'r1_hem_pull_left_shoulder': ('양쪽 착의 중', 'R1이 파란 옷단을 왼쪽 어깨 쪽으로 유도하고 R0는 파지를 유지합니다.'),
    'r1_left_arm_view_translate': ('R1 왼팔 시야로 이동 중', 'R0가 천을 잡은 채 R1이 시계 방향으로 이동해 착용자 왼팔 쪽 시야를 확보합니다.'),
    'r1_left_arm_view_yaw': ('R1 왼팔 정면 조준 중', 'R1 방향을 조정해 착용자 왼팔이 화면 가운데에 들어오게 합니다.'),
    'r1_clockwise_yaw': ('R1 시계 방향 회전 중', 'R0가 같은 천을 잡고 있는 동안 R1 베이스가 시계 방향으로 회전합니다.'),
    'r1_gripper_forward': ('R1 그리퍼 정면 방향으로 이동 중', 'R0가 같은 천을 잡고 있는 동안 R1 베이스가 열린 그리퍼의 정면 방향을 따라 이동합니다.'),
    'r1_vertical_yellow_roll': ('R1 손목 회전 중', '열린 그리퍼가 위아래에서 파지할 수 있게 손목을 돌립니다.'),
    'r1_vertical_yellow_extend': ('R1 팔 접근 중', '열린 그리퍼를 유지한 채 노란 가장자리로 접근합니다.'),
    'r1_vertical_yellow_close': ('R1 그리퍼 닫는 중', '위아래 패드 사이에 들어온 노란 가장자리를 잡습니다.'),
    'r1_vertical_yellow_verify': ('R1 파지 확인 중', 'R0 파지와 R1에 잡힌 노란 가장자리를 확인합니다.'),
    'r1_continuous_arm_extension': ('R1 팔 연장 중', 'R0가 천을 잡고 있는 동안 R1 팔을 앞으로 조금씩 뻗습니다.'),
}
STAGE_STATUS = {
    'loading_source': '출발 자세 복원 중',
    'source_review': '복원 파지 확인 중',
    'independent_review': '정착 영상 판독 중',
    'saving_review_slot': '물리 슬롯 저장 중',
    'executing_action': '로봇 동작 중',
    'validating_capture': '실행 기록 검증 중',
}


def read(path, fallback):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return fallback


def axis_direction(axis, value):
    pair = AXES.get(axis)
    return pair[value < 0] if pair and value else ''


def last_motion(actions, offset=0):
    for item in reversed(actions):
        command = item.get('applied_action')
        start, end, settled = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
        if not command or type(start) is not int or type(end) is not int or end <= start:
            continue
        parts = []
        for robot, channels in enumerate(command):
            for axis, amount in zip(CHANNELS, channels):
                if direction := axis_direction(axis, amount):
                    parts.append(f'R{robot} {direction}')
        side = SIDE.get((item.get('decision') or {}).get('side'))
        heading = ' · '.join(([side] if side else []) + (parts or ['중립 유지']))
        tail = f' · {offset+end}→{offset+settled} 정착' if type(settled) is int and settled > end else ''
        return f'{heading} · {offset+start}→{offset+end}전이{tail}'
    return '저장 자세를 이어받은 뒤 아직 움직임 없음' if offset else '이 시연에서 아직 움직임 없음'


def latest_observation(out, run):
    dates = []
    for path in (out/'atlas/visual-feedback').glob('*/record.json'):
        row = read(path, {})
        if (row.get('run_id') == run and row.get('phase') == 'suffix'
                and type(row.get('step')) is int and row.get('created_at') and row.get('observation')):
            dates.append(row)
    if not dates:
        return None
    newest = max(dates, key=lambda row: row['created_at'])
    return f'{newest["step"]}전이 · {newest["observation"][:450]}'


def approved_resume(lane, approval):
    side = lane.get('lane')
    if (side not in ('left','right') or not isinstance(approval,dict)
            or approval.get('reason') != 'operator_feedback_required_before_next_demo'
            or approval.get('independent_lanes') is not True):
        return None
    requests, approved = approval.get('lane_requests'), approval.get('approved_run_ids')
    if not isinstance(requests,dict) or not isinstance(approved,list):
        return None
    run, request = lane.get('run_id'), requests.get(side)
    staged = lane.get('status')=='queued' and lane.get('operator_source_request')==run
    if lane.get('status')=='queued' and not staged:
        return None
    prior = lane.get('parent_run_id') if staged else run
    previous = RUN.fullmatch(prior) if isinstance(prior,str) else None
    if not previous or not isinstance(request,dict) or request.get('after_run') != prior:
        return None
    target = request.get('run_id')
    match = RUN.fullmatch(target) if isinstance(target,str) else None
    if not match or target not in approved or staged and target!=run:
        return None
    current = tuple(map(int,previous.groups()))
    next_run = tuple(map(int,match.groups()))
    if next_run<=current or next_run[0]%2 != (side=='left') or next_run[1]<1:
        return None
    return target


def lane_context(out, lane, approval=None):
    rid = lane.get('run_id', '')
    if not RUN.fullmatch(rid):
        return {}
    folder = out/'atlas-continuations'/rid
    report = read(folder/'report.json', {})
    actions = read(folder/'actions.json', [])
    source = RUN.fullmatch(report.get('source_run') or lane.get('source_run') or '')
    source_step = report.get('source_display_step', lane.get('source_display_step',
                             report.get('source_step', lane.get('source_checkpoint_step'))))
    origin = f'Atlas {int(source[1])}, 시도 {int(source[2])} · {source_step}전이 저장 자세' if source and type(source_step) is int else None
    activity = report.get('activity') or lane.get('activity') or lane.get('status')
    offset = report.get('display_step_offset',lane.get('display_step_offset',0))
    hold = report.get('plan_hold') or {}
    guidance_phase = report.get('source_guidance_phase') or lane.get('source_guidance_phase')
    orbit_view = (report.get('source_r1_orbit_view') or lane.get('source_r1_orbit_view')) is True
    phase = report.get('working_phase') or ('r1_orbit_view_translate' if orbit_view else guidance_phase)
    gripper_forward = phase == 'r1_gripper_forward' or lane.get('source_r1_gripper_forward') is True
    vertical_yellow = (phase or '').startswith('r1_vertical_yellow_') or lane.get('source_r1_vertical_yellow_grasp') is True
    straight_cloth = (report.get('source_r1_straight_cloth_grasp') is True
                      or lane.get('source_r1_straight_cloth_grasp') is True)
    grasp_at_pose = (report.get('source_r1_grasp_at_pose') is True or lane.get('source_r1_grasp_at_pose') is True)
    continuous_extension = (phase == 'r1_continuous_arm_extension'
                            or lane.get('source_r1_continuous_arm_extension') is True)
    slow_clockwise = (report.get('source_r1_slow_clockwise_yaw') is True
                      or lane.get('source_r1_slow_clockwise_yaw') is True)
    review = report.get('last_review') or report.get('source_check') or {}
    target = '다음 당김 방향 확인 전'
    if activity == 'waiting_plan_review':
        target = '확인된 이동 방향 없음 · 현재 자세 유지'
    elif activity == 'plan_reassessment':
        target = '현재 화면에서 이동 방향 재판독 중'
    elif activity == 'independent_review':
        target = '정착 결과 판독 후 다음 방향 선택'
    elif review.get('draw_sides'):
        moves = []
        for side in review['draw_sides']:
            edge = (review.get('forearm_evidence') or {}).get(side, {})
            direction = axis_direction(edge.get('draw_axis'), edge.get('draw_sign'))
            if direction and side in SIDE and edge.get('working_robot') in (0,1):
                moves.append(f'{SIDE[side]} 쪽 · R{edge["working_robot"]} {direction}')
        if moves:
            target = ' / '.join(moves)
    reason = PHASE.get(activity)
    if activity == 'source_review':
        if (continuous_extension or vertical_yellow or gripper_forward or phase == 'r1_clockwise_yaw'
                or lane.get('source_r1_clockwise_yaw')):
            reason = '저장 자세를 복원해 R0의 파지와 R1의 열린 집게를 확인 중입니다.'
        elif report.get('r0_crown_continue'):
            reason = '저장 자세를 복원해 R0가 같은 천을 계속 받치는지 확인 중입니다.'
    if (activity not in ('waiting_plan_review','plan_reassessment') and (report.get('neck_dressing') or lane.get('neck_dressing'))
            and phase in NECK_PHASE):
        target=NECK_PHASE[phase]
        if phase=='r1_clockwise_yaw' and slow_clockwise:
            target='팔 길이를 유지하며 베이스를 천천히 시계 방향으로 회전하기'
        if straight_cloth or grasp_at_pose:
            target={'r1_vertical_yellow_extend':'팔을 정면으로 뻗어 열린 패드 사이에 옷감 넣기',
                    'r1_vertical_yellow_close':'열린 패드 사이에 들어온 옷감 잡기',
                    'r1_vertical_yellow_verify':'같은 옷감이 두 패드 사이에 잡혔는지 확인하기'}.get(phase,target)
        if phase == 'r0_approach_wearer' and report.get('r0_verified_approach'):
            target = '현재 영상과 같은 동작의 검증 영상을 비교한 뒤 R0를 짧게 전진시키기'
        if (phase not in ('r0_release_lift','r0_guide_r1_retreat','r0_guide_r1_left_view',
                          'r1_side_view_translate','r1_side_view_yaw','r1_orbit_view_translate','r1_orbit_view_yaw',
                          'r1_left_front_regrasp','r1_left_arm_view_translate','r1_left_arm_view_yaw',
                          'r1_blue_hem_regrasp','r1_hem_approach','r1_hem_close','r1_hem_verify','r1_hem_pull_left_shoulder')
                and report.get('working_robot') in (0,1)):
            target=f'R{report["working_robot"]} · {target}'
    current_state = reason
    status_label = STAGE_STATUS.get(activity)
    next_review, transitions_until_review = None, None
    if (activity=='executing_action' or activity=='independent_review' and phase=='r1_hem_verify') and (motion := MOTION_STATUS.get(phase)):
        status_label, current_state = motion
        if continuous_extension and type(report.get('r1_extension_mm')) in (int,float):
            current_state = f'출발 자세에서 팔이 {report["r1_extension_mm"]/10:.1f}cm 늘어났습니다.'
        if phase=='r1_clockwise_yaw' and slow_clockwise:
            current_state = '현재 팔 길이와 열린 집게를 유지하며 차체를 천천히 시계 방향으로 돌립니다.'
        if straight_cloth or grasp_at_pose:
            current_state={'r1_vertical_yellow_extend':'그리퍼 방향을 유지하며 팔만 정면으로 뻗습니다.',
                           'r1_vertical_yellow_close':'열린 패드 사이에 들어온 옷감을 잡습니다.',
                           'r1_vertical_yellow_verify':'R0 파지와 R1의 새 옷감 파지를 확인합니다.'}.get(phase,current_state)
    if report.get('review_every_transitions') in (20,40,50) and type(report.get('next_review_step')) is int:
        checkpoint=offset+report['next_review_step']
        local_step=report.get('acknowledged_steps',lane.get('step'))
        current=offset+local_step if type(local_step) is int else checkpoint
        count_label='누적' if report.get('r0_autonomous_review') else '신규'
        if activity in ('model_request','executing_action'):
            current_state=f'{current_state} 다음 영상 판독은 {count_label} {checkpoint}전이입니다.'
            next_review, transitions_until_review = checkpoint, max(0,checkpoint-current)
        elif activity=='independent_review':
            current_state=f'{count_label} {current}전이에서 정착 영상 판독 중입니다.'
        elif activity=='saving_review_slot':
            current_state=f'{count_label} {current}전이의 물리 슬롯을 저장 중입니다.'
    closed = activity=='closed' or lane.get('status') in ('closed','waiting_peer')
    pending = approved_resume(lane,approval) if closed or lane.get('status') in ('feedback_requested','queued') else None
    resume_requested_at = approval.get('requested_at') if pending else None
    if resume_requested_at is not None:
        try:
            if datetime.fromisoformat(resume_requested_at).tzinfo is None:
                resume_requested_at = None
        except (TypeError,ValueError):
            resume_requested_at = None
    holding = not closed and not pending and activity=='waiting_plan_review' and hold.get('status')=='waiting'
    waiting_operator = holding and 'retry_after_s' in hold and hold['retry_after_s'] is None
    if pending:
        status_label = '이어가기 준비 중'
        current_state = '승인된 다음 시도를 저장 자세에서 시작할 준비를 하고 있습니다.'
        target, reason = '저장 자세 복원 후 다음 동작 시작', None
    elif closed:
        slot = report.get('terminal_slot') or lane.get('terminal_slot') or {}
        status_label = '종료 · 자세 저장됨' if slot.get('saved') is True else '종료'
        current_state = '종료 자세가 저장됐습니다.' if slot.get('saved') is True else '시연이 종료됐습니다.'
        target, reason = '종료 자세', None
        if (report.get('closure_reason') or '').startswith(('r1_clockwise_yaw_', 'r1_gripper_forward_',
                                                            'r1_vertical_yellow_grasp_', 'r1_straight_cloth_grasp_',
                                                            'r1_continuous_arm_extension_')):
            reason = report.get('closure_evidence') or lane.get('closure_evidence')
    elif waiting_operator:
        status_label = '다음 지시 필요'
        current_state = '같은 자세를 유지하며 운영자의 다음 지시를 기다립니다.'
        reason = hold.get('evidence') or hold.get('cause') or current_state
    elif holding and type(hold.get('retry_after_s')) in (int,float):
        status_label = '자동 재검토 예정'
        current_state = '현재 자세에서 다음 동작을 자동으로 다시 검토합니다.'
        reason = hold.get('evidence') or hold.get('cause')
    elif activity in ('plan_reassessment','replanning_on_same_frame'):
        status_label = '다음 동작 재검토 중'
    elif activity == 'waiting_plan_review':
        status_label = '검토 상태 확인 중'
        current_state, reason = '현재 자세에서 다음 검토를 준비하고 있습니다.', None
    lowering = report.get('r0_arm_lower') or report.get('working_phase') in ('r0_arm_lower','r0_arm_lower_check')
    goal = (REAR_ORBIT_VIEW_GOAL if orbit_view
            else R1_CONTINUOUS_ARM_GOAL if continuous_extension
            else R1_GRASP_AT_POSE_GOAL if grasp_at_pose
            else R1_STRAIGHT_CLOTH_GOAL if straight_cloth
            else R1_VERTICAL_YELLOW_GOAL if vertical_yellow
            else R1_GRIPPER_FORWARD_GOAL if gripper_forward
            else R1_CLOCKWISE_YAW_GOAL if phase=='r1_clockwise_yaw' or lane.get('source_r1_clockwise_yaw')
            else BLUE_HEM_REGRASP_GOAL if guidance_phase=='r1_blue_hem_regrasp'
            else LEFT_FRONT_REGRASP_GOAL if guidance_phase=='r1_left_front_regrasp'
            else FIXED_BASE_REAR_ARM_GOAL if guidance_phase=='r0_fixed_base_rear_arm'
            else CLOCKWISE_REAR_ORBIT_GOAL if guidance_phase=='r0_clockwise_rear_orbit'
            else ARM_LOWER_GOAL if lowering else SIDE_VIEW_GOAL if report.get('r1_view_before_r0_approach')
            else VERIFIED_APPROACH_GOAL if report.get('r0_verified_approach')
            else APPROACH_AND_LOWER_GOAL if report.get('r0_approach_and_lower')
            else WRIST_PROBE_GOAL if report.get('r0_wrist_probe')
            else REAR_GUIDE_GOAL if report.get('r0_rear_guide')
            else CROWN_SHOULDER_GOAL if report.get('r0_left_shoulder_view')
            else CROWN_RETREAT_GOAL if report.get('r0_continue_with_retreat')
            else CROWN_CONTINUE_GOAL if report.get('r0_crown_continue')
            else CROWN_LEAD_GOAL if report.get('r0_crown_lead')
            else NECK_GOAL if report.get('neck_dressing') else GOAL if report.get('fast_elbow_review') else None)
    if guide := FIXED_BASE_FIRST_AXES.get(report.get('source_fixed_base_first_axis',lane.get('source_fixed_base_first_axis'))):
        if guidance_phase=='r0_fixed_base_rear_arm':
            goal=f'{goal} {guide}'
    return dict(goal=goal, source=origin,
                last_motion=last_motion(actions,offset) if report else None, current_direction=target, current_state=current_state,
                wait_reason=reason, latest_operator_guidance=latest_observation(out,rid), status_label=status_label,
                resume_target_run_id=pending,resume_requested_at=resume_requested_at,waiting_operator=waiting_operator,
                next_review_display_step=next_review,transitions_until_review=transitions_until_review)


class ConversationFeed:
    """Tail one explicitly bound local thread and project only its user-visible messages."""

    def __init__(self, config=None, sessions=None):
        self.config = config or Path.home()/'.config/phyrc/observatory-chat-source.json'
        self.sessions = (sessions or Path.home()/'.codex/sessions').resolve()
        self.events = deque(maxlen=100)
        self.bound = None
        self.offset = 0
        self.lock = Lock()

    def _source(self):
        config = read(self.config, {})
        try:
            raw = Path(config['path'])
            target = raw.resolve(strict=True)
            thread = config['thread']
            if raw!=target or not target.is_relative_to(self.sessions) or not re.fullmatch(r'[0-9a-f-]{36}', thread):
                return None
            with target.open('rb') as stream:
                meta=json.loads(stream.readline())
            if meta.get('type')!='session_meta' or meta.get('payload',{}).get('id')!=thread:
                return None
            return target, target.stat().st_ino
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def current(self):
        with self.lock:
            return self._current()

    def _current(self):
        source = self._source()
        if source != self.bound:
            self.bound, self.offset = source, 0
            self.events.clear()
        if source is None:
            return []
        try:
            with source[0].open('rb') as stream:
                if os.fstat(stream.fileno()).st_size < self.offset:
                    self.offset=0
                    self.events.clear()
                stream.seek(self.offset)
                while line := stream.readline():
                    if not line.endswith(b'\n'):
                        break
                    self.offset=stream.tell()
                    self._record(line)
        except OSError:
            return []
        return list(self.events)

    def _record(self, line):
        try:
            event=json.loads(line)
        except (ValueError, UnicodeError):
            return
        payload=event.get('payload',{})
        if event.get('type')!='response_item' or payload.get('type')!='message':
            return
        if payload.get('role')=='user':
            kind='user'
            metadata=payload.get('internal_chat_message_metadata_passthrough') or {}
            parts=[part for part,info in zip(payload.get('content',[]),metadata.get('content_item_metadata',[]))
                   if info.get('provenance',{}).get('type')=='user' and part.get('type')=='input_text']
        elif payload.get('role')=='assistant' and payload.get('phase') in ('commentary','final_answer'):
            kind='update'
            parts=[part for part in payload.get('content',[]) if part.get('type')=='output_text']
        else:
            return
        pieces=[item.get('text','').strip() for item in parts]
        text='\n'.join(piece for piece in pieces if piece and not piece.startswith('<environment_context>')).strip()
        if not text:
            return
        text=AUTH_HEADER.sub(r'\1[숨김]',SECRET.sub('[숨김]',text))
        self.events.append(dict(at=event.get('timestamp'), kind=kind, text=text[:700]))
