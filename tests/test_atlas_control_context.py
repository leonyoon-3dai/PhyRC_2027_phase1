import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from participant.observatory.control_context import lane_context


class ControlContextTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(TemporaryDirectory()))
        self.run = 'atlas-demo0101-a01'
        self.next_run = 'atlas-demo0101-a02'
        self.folder = self.out/'atlas-continuations'/self.run
        self.folder.mkdir(parents=True)
        self.lane = dict(lane='left',run_id=self.run,status='feedback_requested',activity='closed',step=80)
        self.approval = dict(reason='operator_feedback_required_before_next_demo',independent_lanes=True,
                             approved_run_ids=[self.next_run],
                             requested_at='2026-12-02T06:03:40+00:00',
                             lane_requests={'left':dict(after_run=self.run,run_id=self.next_run)})

    def report(self, **fields):
        (self.folder/'report.json').write_text(json.dumps(dict(run_id=self.run,**fields)))

    def test_closed_pose_reports_resume_only_for_matching_approval(self):
        self.report(activity='closed',status='stopped_by_window',terminal_slot=dict(saved=True,step=80))
        for approval in (None,dict(self.approval,approved_run_ids=[]),
                         dict(self.approval,lane_requests={'left':dict(after_run='atlas-demo0099-a01',run_id=self.next_run)})):
            with self.subTest(approval=approval):
                closed=lane_context(self.out,self.lane,approval)
                self.assertEqual(closed['status_label'],'종료 · 자세 저장됨')
                self.assertIsNone(closed['wait_reason'])
                self.assertIsNone(closed['resume_requested_at'])
                self.assertFalse(closed['waiting_operator'])
        pending=lane_context(self.out,self.lane,self.approval)
        self.assertEqual(pending['status_label'],'이어가기 준비 중')
        self.assertEqual(pending['resume_target_run_id'],self.next_run)
        self.assertEqual(pending['resume_requested_at'],self.approval['requested_at'])
        self.assertIsNone(pending['wait_reason'])

    def test_matching_queued_successor_is_still_preparing_to_resume(self):
        queued=dict(self.lane,run_id=self.next_run,activity=None,status='queued',parent_run_id=self.run,
                    operator_source_request=self.next_run)
        context=lane_context(self.out,queued,self.approval)
        self.assertEqual(context['status_label'],'이어가기 준비 중')
        self.assertIsNone(lane_context(self.out,dict(queued,operator_source_request=None),self.approval)['status_label'])

    def test_only_untimed_operator_hold_really_needs_next_instruction(self):
        live=dict(self.lane,status='running',activity='waiting_plan_review')
        for seconds,label in ((None,'다음 지시 필요'),(120,'자동 재검토 예정')):
            with self.subTest(seconds=seconds):
                self.report(activity='waiting_plan_review',plan_hold=dict(status='waiting',retry_after_s=seconds,
                                                                          evidence='정착 자세를 확인했습니다.'))
                hold=lane_context(self.out,live,self.approval)
                self.assertEqual(hold['status_label'],label)
                self.assertEqual(hold['waiting_operator'],seconds is None)
        self.report(activity='plan_reassessment',plan_hold=dict(status='reviewing',retry_after_s=None))
        review=lane_context(self.out,live,self.approval)
        self.assertEqual(review['status_label'],'다음 동작 재검토 중')
        self.assertFalse(review['waiting_operator'])

    def test_r1_phases_and_r0_motion_show_native_review_countdown(self):
        live=dict(self.lane,status='running',activity='executing_action',step=9)
        cases=(('r1_orbit_view_translate','R1 왼쪽 이동 중'),('r1_orbit_view_yaw','R1 시야 방향 조정 중'),
               ('r0_clockwise_rear_orbit','R0 시계 방향 이동 중'),('r1_hem_approach','R1 파지점 접근 중'),
               ('r1_hem_close','R1 집게 닫는 중'),('r1_hem_verify','R1 파지 확인 중'),
               ('r1_hem_pull_left_shoulder','양쪽 착의 중'),
               ('r1_left_arm_view_translate','R1 왼팔 시야로 이동 중'),
               ('r1_left_arm_view_yaw','R1 왼팔 정면 조준 중'))
        for phase,label in cases:
            with self.subTest(phase=phase):
                self.report(activity='executing_action',working_phase=phase,source_r1_orbit_view=True,
                            neck_dressing=True,r0_autonomous_review=True,display_step_offset=82,
                            review_every_transitions=40,next_review_step=38,acknowledged_steps=12)
                context=lane_context(self.out,live,self.approval)
                self.assertEqual(context['status_label'],label)
                self.assertEqual(context['next_review_display_step'],120)
                self.assertEqual(context['transitions_until_review'],26)
                self.assertIn('누적 120전이',context['current_state'])
                self.assertFalse(context['waiting_operator'])

    def test_saved_terminal_distinguishes_operator_stop_completion_and_next_run(self):
        self.report(activity='closed',status='operator_feedback',closure_reason='r0_clockwise_rear_held_operator_feedback',
                    terminal_slot=dict(saved=True,step=80),capture_qc=True)
        stopped=lane_context(self.out,self.lane)['operator_state']
        self.assertEqual((stopped['tone'],stopped['label'],stopped['next']),
                         ('stopped','사용자 지시로 종료','다음 계획 없음 · 사용자 지시 대기'))
        self.assertEqual(stopped['checkpoint'],'80전이 종료 자세 저장 · 기록 검증 통과')
        next_state=lane_context(self.out,self.lane,self.approval)['operator_state']
        self.assertEqual(next_state['next'],'101번 시작 준비 중 · 실행 요청 등록됨')
        self.report(activity='closed',status='completed',terminal_slot=dict(saved=True,step=80))
        self.assertEqual(lane_context(self.out,self.lane)['operator_state']['label'],'목표 도달')

    def test_preparing_plan_does_not_count_as_approved_resume(self):
        self.report(activity='closed',status='operator_feedback')
        plan=dict(after_run=self.run,run_id='atlas-demo0103-a01',source_run=self.run,
                  source_step=60,description='R0·R1 동시 전진')
        state=lane_context(self.out,self.lane,dict(preparing_lanes={'left':plan}))
        self.assertIn('다음 계획 준비 중 · 103번 · 101번 60전이',state['operator_state']['next'])
        self.assertIsNone(state['resume_target_run_id'])
        stale=lane_context(self.out,self.lane,dict(preparing_lanes={'left':dict(plan,after_run='atlas-demo0099-a01')}))
        self.assertEqual(stale['operator_state']['next'],'다음 계획 없음 · 사용자 지시 대기')

    def test_r0_orbit_reports_progress_and_checkpoint_without_camera_review(self):
        live=dict(self.lane,status='running',activity='executing_action',step=56)
        self.report(activity='executing_action',working_phase='r0_clockwise_rear_held',neck_dressing=True,
                    r0_autonomous_review=True,review_every_transitions=40,next_review_step=80,acknowledged_steps=56,
                    r0_clockwise_rear_held_tracking=dict(clockwise_deg=6.5,remaining_rear_deg=60.2,clockwise_travel_mm=112.4))
        context=lane_context(self.out,live)
        self.assertEqual(context['operator_state']['tone'],'running')
        self.assertEqual(context['operator_state']['motion'],'시계 방향 6.5° · 뒤쪽까지 60.2° · 원호 이동 112mm')
        self.assertIn('다음 자세 저장',context['operator_state']['detail'])
        self.assertNotIn('영상 판독',context['operator_state']['detail'])

    def test_clockwise_backing_and_lowering_reports_preparation_motion_and_stop(self):
        lane = dict(self.lane, status='queued', activity=None, source_r0_orbit_back_lower=True,
                    source_r0_rear_head_lift_back=True, source_run='atlas-demo0099-a01', source_checkpoint_step=392)
        queued = lane_context(self.out,lane)
        self.assertIn('392전이 저장 자세',queued['current_state'])
        self.assertIn('시계 방향 원호로 후진',queued['current_state'])
        self.assertIn('R1은 열린 그리퍼와 현재 자세를 유지',queued['goal'])
        report = dict(working_phase='r0_orbit_back_lower',neck_dressing=True,r0_autonomous_review=True,
                      review_every_transitions=40,next_review_step=80,acknowledged_steps=56,
                      r0_orbit_back_lower_clockwise_deg=6.5,r0_orbit_back_lower_clockwise_travel_mm=112.4,
                      r0_orbit_back_lower_r0_lower_mm=3.1,r0_orbit_back_lower_r0_backward_mm=17.2)
        live = dict(lane,status='running')
        self.report(activity='executing_action',**report)
        context = lane_context(self.out,live)
        self.assertEqual(context['status_label'],'R0 시계 방향 후진 · 팔 하강 중')
        self.assertIn('차체 기준 후진 17.2mm',context['operator_state']['motion'])
        self.assertIn('다음 자세 저장',context['operator_state']['detail'])
        self.report(activity='executing_action',r0_orbit_back_lower_lift_at_limit=True,**report)
        self.assertEqual(lane_context(self.out,live)['status_label'],'R0 시계 방향 원호 후진 중')
        self.report(activity='closed',status='operator_feedback',closure_reason='r0_orbit_back_lower_operator_feedback',
                    terminal_slot=dict(saved=True,step=56),capture_qc=True,
                    **dict(report, r0_orbit_back_lower_r0_backward_mm=-8.1))
        stopped = lane_context(self.out,live)['operator_state']
        self.assertIn('시계 방향 이동과 팔 하강을 종료',stopped['detail'])
        self.assertIn('차체 기준 전진 8.1mm',stopped['motion'])
        self.assertEqual(stopped['checkpoint'],'56전이 종료 자세 저장 · 기록 검증 통과')
