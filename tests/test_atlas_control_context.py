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
