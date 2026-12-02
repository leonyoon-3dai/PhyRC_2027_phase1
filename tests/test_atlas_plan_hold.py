from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock,patch

from participant.ops import atlas_plan_hold as hold


def review(outcome):
    return dict(outcome=outcome,evidence='Two settled views identify the retained opposite support.',cue={})


class Parked:
    observation_step=7
    pending_request=None
    def __init__(self):
        self.key=None
        self.calls=[]
        self.human_feedback=[]

    def dispatch(self,op,args):
        self.calls.append(op)
        if op=='hold' and self.key is None:
            self.key=args['hold_id']
        elif op=='resume' and self.key==args['hold_id']:
            self.key=None
            self.human_feedback.append(args['human_feedback'])
        else:
            raise AssertionError('Unexpected native command')
        return dict(active=True,held=self.key is not None,hold_id=args['hold_id'])


class PlanHold(unittest.TestCase):
    def setUp(self):
        self.out=Path(self.enterContext(TemporaryDirectory()))
        self.folder=self.out/'atlas-continuations/atlas-demo0047-a02'
        frames=self.folder/'frames'
        frames.mkdir(parents=True)
        (frames/'000007.jpg').write_bytes(b'actual test panel at 7')
        self.enterContext(patch.object(hold.practice,'OUT',self.out))
        self.enterContext(patch.object(hold.practice,'check_window'))
        self.sim=Parked()
        self.report=dict(run_id=self.folder.name,status='running',acknowledged_steps=7,saved_gains=[])
        self.events=[]

    def run_hold(self,evaluate,**kwargs):
        def publish():
            self.events.append(dict(self.report['plan_hold']))
        return hold.reassessment_hold(self.folder,self.report,self.sim,'conflicting directions',evaluate,publish,**kwargs)

    def test_resolved_reviews_never_move_and_repeated_holds_have_distinct_ids(self):
        for kind in ('continue','plateau','blocked'):
            def read():
                self.assertIsNotNone(self.sim.key)
                return review(kind)
            self.assertEqual(self.run_hold(read),review(kind))
        self.assertEqual(self.sim.calls,['hold','resume']*3)
        self.assertEqual(len({e['hold_id'] for e in self.events}),3)
        self.assertEqual(self.report['plan_hold']['status'],'released')
        self.assertEqual(self.report['saved_gains'],[])

    def test_unchanged_view_uses_timed_backoff_no_human_required_and_history_is_bounded(self):
        clock=0.
        def advance(n):
            nonlocal clock
            clock+=n
        reader=Mock(side_effect=[review('unresolved')]*10+[review('continue')])
        with patch.object(hold.time,'monotonic',lambda:clock),patch.object(hold.time,'sleep',advance),patch.object(hold,'POLL_SECONDS',60):
            self.run_hold(reader)
        waits=[e['retry_after_s'] for e in self.events if e['status']=='waiting']
        self.assertEqual(waits,[120,240,480]+[600]*7)
        self.assertEqual(reader.call_count,11)
        self.assertEqual(len(self.report['plan_hold_history']),hold.HISTORY_LIMIT)
        self.assertEqual(self.sim.calls,['hold','resume'])

    def test_private_history_pins_only_supplied_review_evidence(self):
        frame=dict(panel=1,roles=['current held boundary'],sha256='a'*64)
        line=['left_wrist',0,'arm_extension',-1]
        result=dict(review('continue'),basis='changed_path',views=['robot_0_head','robot_0_wrist'],
                    frames=[dict(frame,path='/private/camera.jpg')],tried_lines=[line])
        self.run_hold(lambda:result)
        entry=self.report['plan_hold_history'][-1]
        self.assertEqual(entry['basis'],'changed_path')
        self.assertEqual(entry['frames'],[frame])
        self.assertEqual(entry['views'],result['views'])
        self.assertEqual(entry['tried_lines'],[line])
        result['frames'][0]['roles'].clear()
        result['tried_lines'][0][0]='right_wrist'
        self.assertEqual(entry['frames'][0]['roles'],['current held boundary'])
        self.assertEqual(entry['tried_lines'][0][0],'left_wrist')
        self.run_hold(lambda:review('blocked'))
        for field in ('basis','views','tried_lines','frames'):
            self.assertNotIn(field,self.report['plan_hold_history'][-1])
            self.assertTrue(all(field not in event for event in self.events))

    def test_deferred_reentry_wakes_only_for_new_valid_observation_of_the_held_suffix_frame(self):
        self.run_hold(lambda:review('continue'))
        other=self.out/'atlas-continuations/atlas-demo0048-a02/frames'
        other.mkdir(parents=True)
        (other/'000007.jpg').write_bytes(b'other panel')
        (self.folder/'frames/000006.jpg').write_bytes(b'stale panel')
        sleeps=[]
        def publish_note(n):
            sleeps.append(n)
            if len(sleeps)==1:
                hold.feedback.record(self.out,other.parent.name,7,'suffix','other run')
                hold.feedback.record(self.out,self.folder.name,6,'suffix','older boundary')
                invalid=hold.feedback.record(self.out,self.folder.name,7,'suffix','tampered camera copy')
                camera=self.out/hold.feedback.BASE/invalid['id']/'reference.jpg'
                camera.chmod(0o600)
                camera.write_bytes(b'different pixels')
            elif len(sleeps)==2:
                hold.feedback.record(self.out,self.folder.name,7,'suffix','new independent cue')
            else:
                self.fail('New exact-frame observation did not wake the held review')
        with patch.object(hold.time,'sleep',publish_note),patch('participant.ops.atlas_visual_skills.refresh'):
            self.run_hold(lambda:review('continue'),defer_first=True)
        state=self.report['plan_hold']
        self.assertEqual((state['wake_reason'],len(sleeps)),('new_feedback',2))
        self.assertEqual([n['observation'] for n in state['operator_feedback']],['new independent cue'])

    def test_operator_only_waits_for_exact_feedback_and_resumes_same_capture(self):
        sleeps=[]

        def record_feedback(delay):
            sleeps.append(delay)
            self.assertEqual(self.report['activity'], 'waiting_plan_review')
            self.assertIsNone(self.report['plan_hold']['retry_after_s'])
            self.assertEqual(self.sim.calls[-1], 'hold')
            hold.feedback.record(self.out,self.folder.name,7,'suffix',f'direction {len(sleeps)}')

        def read():
            self.assertEqual(self.sim.observation_step, 7)
            self.assertEqual(self.report['plan_hold']['operator_feedback'][-1]['observation'],
                             f'direction {len(sleeps)}')
            return review('continue')

        with patch.object(hold.time,'sleep',record_feedback),patch('participant.ops.atlas_visual_skills.refresh'):
            for _ in range(2):
                self.run_hold(read,operator_only=True)

        self.assertEqual(len(sleeps), 2)
        self.assertEqual(self.sim.calls, ['hold','resume']*2)
        self.assertEqual(self.sim.human_feedback, [True,True])
        self.assertEqual(self.sim.observation_step, 7)

    def test_live_notes_follow_acknowledged_suffix_boundaries_and_replacements(self):
        frames=self.folder/'frames'
        for step in (1,2,3,4,5,6,8):
            (frames/f'{step:06d}.jpg').write_bytes(f'suffix {step}'.encode())
        prefix=self.folder/'prefix-frames'
        prefix.mkdir()
        (prefix/'000007.jpg').write_bytes(b'prefix frame')
        other=self.out/'atlas-continuations/atlas-demo0048-a02/frames'
        other.mkdir(parents=True)
        (other/'000007.jpg').write_bytes(b'other run')

        def record(step,observation,**kwargs):
            return hold.feedback.record(self.out,self.folder.name,step,'suffix',observation,**kwargs)

        with patch('participant.ops.atlas_visual_skills.refresh'):
            first=record(1,'first')
            replaced=record(2,'replace this note')
            third=record(3,'third')
            corrected=record(4,'correction',side='both',supersedes=replaced['id'])
            record(5,'mismatched original image')
            sixth=record(6,'sixth')
            seventh=record(7,'seventh')
            future=record(8,'future')
            hold.feedback.record(self.out,self.folder.name,7,'prefix','wrong phase')
            hold.feedback.record(self.out,other.parent.name,7,'suffix','wrong run')
        (frames/'000005.jpg').write_bytes(b'replacement pixels')

        checked, valid=set(),{}

        def notes(step):
            return hold.live_frame_notes(self.folder,step,checked=checked,valid=valid)

        values=notes(4)
        self.assertEqual([n['id'] for n in values],[first['id'],third['id'],corrected['id']])
        self.assertEqual(values[-1],dict(id=corrected['id'],side='both',observation='correction',step=4,
                                        frame_sha256=corrected['frame_sha256']))
        self.assertNotIn(future['id'],checked)
        self.assertEqual([n['id'] for n in notes(7)],[third['id'],corrected['id'],sixth['id'],seventh['id']])
        self.assertEqual([n['id'] for n in notes(8)],[corrected['id'],sixth['id'],seventh['id'],future['id']])

    def test_drain_during_read_releases_without_another_action_or_another_review(self):
        allow_finish,exited=Event(),Event()
        def read():
            (self.folder/'stop-prefix').touch()
            try:
                allow_finish.wait(2)
                return review('continue')
            finally:
                exited.set()
        try:
            with patch.object(hold,'POLL_SECONDS',.01),self.assertRaises(hold.practice.WindowClosed):
                self.run_hold(read)
            self.assertFalse(exited.is_set())
            self.assertEqual((self.report['plan_hold']['outcome'],self.sim.calls),('drained',['hold','resume']))
        finally:
            allow_finish.set()
            self.assertTrue(exited.wait(1))

    def test_changed_camera_and_invalid_review_release_the_original_boundary(self):
        def replace():
            (self.folder/'frames/000007.jpg').write_bytes(b'changed')
            return review('continue')
        with self.assertRaisesRegex(RuntimeError,'camera changed'):
            self.run_hold(replace)
        with self.assertRaisesRegex(ValueError,'Invalid independent'):
            self.run_hold(lambda:{'outcome':'invented'})
        self.assertEqual(self.sim.calls,['hold','resume']*2)

    def test_drain_during_cooling_survives_a_failed_release_without_a_second_command(self):
        def stop(_):
            (self.folder/'stop-prefix').touch()
        original=self.sim.dispatch
        def broken(op,args):
            if op=='resume':
                self.sim.calls.append(op)
                raise TimeoutError('pending acknowledgement')
            return original(op,args)
        self.sim.dispatch=broken
        reader=Mock(return_value=review('unresolved'))
        with patch.object(hold.time,'sleep',stop),self.assertRaises(hold.practice.WindowClosed):
            self.run_hold(reader)
        self.assertEqual(reader.call_count,1)
        self.assertEqual(self.sim.calls,['hold','resume'])
        self.assertEqual(self.report['plan_hold']['status'],'release_unconfirmed')
        self.assertEqual(self.report['plan_hold']['outcome'],'drained')
