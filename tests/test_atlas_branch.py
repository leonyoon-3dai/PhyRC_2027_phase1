from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
import unittest
from unittest.mock import Mock,patch

import numpy as np

from participant.ops import atlas_branch as branch, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.collection import atlas_wrist_micro as micro
from scripts import collect_atlas_branch as capture


def reviewed(left=0,right=0):
    views=['overview','robot_0_head']
    def side(n,opening):
        return dict(level=n,correct_sleeve=True,two_lips=True,fingertip_contacts_rim=n>=1,retained_after_settle=True,
                    tip_between_lips=n>=2,encircles_wrist=n>=3,trace='followed intended shoulder seam to cuff',
                    views=views,opening=opening)
    return dict(views=views,evidence='both distinct cuffs traced on settled frames',source_support=True,
                target_attained=True,physical_gain=True,left_wrist=side(left,'A'),right_wrist=side(right,'B'),
                safe_next_sides=list(micro.SIDES),contact_issue='stable',candidate_basis='none',candidate_sides=[])


class BranchTests(unittest.TestCase):
    def test_prefix_runs_239_exact_actions_in_same_env_before_new_local_zero(self):
        class Env:
            def __init__(self):
                self.applied=[]
            def step(self,action):
                self.applied.append(action.copy())
                return dict(previous_action=action.copy(),simulation_time_s=.05*len(self.applied)),0,False,False,{}
        actions=np.zeros((239,2,9),dtype=np.float32)
        actions[:,0,0]=np.arange(239)/239
        env=Env()
        with TemporaryDirectory() as tmp, patch('participant.collection.segment_frames.write_boundary') as frame:
            folder=Path(tmp)
            result=capture.replay(env,dict(simulation_time_s=0),actions,folder)
            self.assertTrue(np.array_equal(actions,np.stack(env.applied)))
            self.assertAlmostEqual(result['simulation_time_s'],11.95)
            self.assertEqual(practice.read(folder/'prefix-progress.json')['step'],239)
            self.assertEqual(frame.call_args.args[-1],239)

    def test_wrong_sleeve_untraced_hem_and_one_view_cannot_earn_partial(self):
        actor=Mock()
        base=reviewed(3,3)
        with patch.object(practice,'make_actor',return_value=actor):
            for invalid in [dict(correct_sleeve=False),dict(two_lips=False),dict(views=['overview']),
                            dict(retained_after_settle=False),dict(tip_between_lips=False,encircles_wrist=False,
                                                                  fingertip_contacts_rim=False)]:
                actor.invoke.return_value=dict(decision={**base,'left_wrist':{**base['left_wrist'],**invalid}})
                r=branch.check_views(Path('/tmp'),[],'carried_to_hands','one_wrist','')
                self.assertEqual(r['wrist_levels'],dict(left_wrist=0,right_wrist=3))
            actor.invoke.return_value=dict(decision={**base,'left_wrist':{**base['left_wrist'],'opening':'B'}})
            r=branch.check_views(Path('/tmp'),[],'one_wrist','both_wrists','')
            self.assertEqual(r['wrist_levels'],dict(left_wrist=0,right_wrist=0))

    def test_partial_improves_monotonically_only_with_visible_physical_gain(self):
        report=dict(target='one_wrist',source_gate='carried_to_hands',start_levels=dict(left_wrist=1,right_wrist=0))
        action=np.zeros((2,9)); action[0,4]=.10
        displacement={'grasp_pose_base':[[.001,0,0],[0,0,0]]}
        def check(levels,action=action):
            r=dict(reviewed(),wrist_levels=levels,verified_support=True)
            with patch.object(branch,'check_views',return_value=r):
                return branch.interval(Path('/tmp'),{},report,dict(prediction='advance from actual cuff contact'),
                                       1,2,4,action,displacement)
        self.assertFalse(check(dict(left_wrist=0,right_wrist=2))['branch_advance'])
        self.assertFalse(check(dict(left_wrist=1,right_wrist=0))['branch_advance'])
        self.assertFalse(check(dict(left_wrist=2,right_wrist=0),action*0)['branch_advance'])
        gain=check(dict(left_wrist=2,right_wrist=0))
        self.assertTrue(gain['branch_advance'])
        self.assertEqual((gain['earned_gate'],gain['verdict']),('carried_to_hands','uncertain'))
        self.assertEqual(check(dict(left_wrist=1,right_wrist=3))['earned_gate'],'one_wrist')

    def test_source_identity_cannot_be_overwritten_by_second_lane(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'end-source.json'
            self.assertEqual(sources.put_new(p,{'step':7}),p)
            self.assertEqual(sources.put_new(p,{'step':7}),p)
            with self.assertRaisesRegex(ValueError,'different'):
                sources.put_new(p,{'step':8})

    def test_same_source_retries_use_only_closed_hash_verified_observations_and_a_changed_reveal(self):
        with TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
            def store(run,sha,*,closed=True,corrupt=False):
                d=Path(tmp)/'atlas-continuations'/run
                d.mkdir(parents=True)
                applied=np.zeros((2,9)); applied[1,3]=.02
                review=dict(settled_step=6,evidence='small left lift left far cuff lip hidden',
                            views=['overview','robot_1_head'],contact_issue='occluded_lip',
                            wrist_levels=dict.fromkeys(micro.SIDES,0),physical_gain=False)
                item=dict(applied_action=applied.tolist(),start_step=3,action_end_step=4,settled_step=6,
                          decision=dict(purpose='recover',side='left_wrist'),independent_review=review)
                a=d/'actions.json'
                practice.write(a,[{'held_without_motion':'rejected'},item])
                practice.write(d/'report.json',dict(branch_source=True,run_id=run,finished_utc='2026' if closed else None,
                    source_identity_sha256=sha,capture_qc=True,acknowledged_steps=6,method='slacken_then_insert',
                    actions_sha256='invalid' if corrupt else sources.sha256(a)))
            store('atlas-demo0034-a01','same')
            store('atlas-demo0033-a03','different')
            store('atlas-demo0035-a01','same',closed=False)
            store('atlas-demo0036-a01','same',corrupt=True)
            h=branch.prior_trials('same','next')
            self.assertEqual([r['run'] for r in h],['atlas-demo0034-a01'])
            e=h[0]['tests']
            self.assertEqual(e[0]['movement'],[dict(robot=1,axis='lift',amount=.02)])
            cue=dict(contact_issue='occluded_lip',safe_next_sides=[],wrist_levels=dict.fromkeys(micro.SIDES,0))
            action=np.zeros((2,9)); action[1,3]=.02
            d=dict(purpose='recover',side='left_wrist')
            with self.assertRaisesRegex(ValueError,'same working pad'):
                branch.forbid_repeated_reveal(action,d,cue,e)
            action[1,3]=-.02
            branch.forbid_repeated_reveal(action,d,cue,e)
            action[1,3]=.05
            branch.forbid_repeated_reveal(action,d,cue,e)
            action[1,3]=0;action[1,4]=-.04
            branch.forbid_repeated_reveal(action,d,cue,e)

    def test_handoff_requires_independent_cold_pose_and_sustained_same_contact(self):
        class Cold:
            observation_step=0
            def dispatch(self,tool,args):
                assert tool=='act' and args['steps']==2 and not np.any(args['action'])
                self.observation_step=2
                return dict(active=True,observation=pose)
        pose=dict(base_pose_world=[[0,0,0,1,0,0,0]]*2,grasp_pose_base=[[0,0,0,1,0,0,0]]*2,
                  gripper_close_command=[True,True])
        @contextmanager
        def reset(*args,**kwargs):
            yield Cold(),pose
        for allowed in (False,True):
            with self.subTest(allowed=allowed), TemporaryDirectory() as tmp:
                out=Path(tmp)
                folder=out/'atlas-continuations/atlas-demo0033-a01'
                source_file=out/'atlas-branches/sources/26-prefix-239.json'
                sources.put_new(source_file,{'origin':True})
                key='branch-end-000003'
                slot=folder/'rollout/checkpoints'/key/('slot_'+key+'.npz')
                slot.parent.mkdir(parents=True)
                slot.write_bytes(b'test slot')
                receipt=dict(key=key,source_group=sources.ORIGIN,observation_step=3,
                             slot_path='/output/'+slot.relative_to(out).as_posix(),slot_sha256=sources.sha256(slot))
                practice.write(slot.parent/'receipt.json',receipt)
                (folder/'frames').mkdir()
                (folder/'frames/000003.jpg').write_bytes(b'capture')
                for name in ('policy.hdf5','audit.hdf5'):
                    (folder/'rollout'/name).write_bytes(name.encode())
                practice.write(folder/'rollout/validation.json',dict(quality_passed=True,validated_transitions=3,
                    sha256={n:sources.sha256(folder/'rollout'/n) for n in ('policy.hdf5','audit.hdf5')}))
                levels={'left_wrist':0,'right_wrist':1}
                r=dict(acquired_checkpoint=receipt,acquired_public_pose=pose,last_review=dict(
                       earned_gate='carried_to_hands',wrist_levels=levels))
                p=dict(verified_support=True,target_attained=True,wrist_levels=levels if allowed else dict.fromkeys(micro.SIDES,0))
                with (patch.object(practice,'OUT',out),patch.object(practice,'simulation',side_effect=reset),
                      patch.object(practice,'check_window'),patch.object(practice,'panel',side_effect=
                      lambda d,n,*_: (d/n).write_bytes(n.encode())),patch.object(branch,'check_views',return_value=p),
                      patch.object(branch,'verify_checkpoint',return_value=receipt),patch.object(sources,'verify_checkpoint',return_value=receipt)):
                    branch.verify_end(folder,r,dict(source_group=sources.ORIGIN),source_file,'left')
                    self.assertEqual(bool(r.get('verified_end_source')),allowed)
                    if allowed:
                        f=out/r['verified_end_source']
                        self.assertEqual(sources.read_source(f)['wrist_levels'],levels)
                        (folder/'end-validation/settled.jpg').write_bytes(b'different')
                        with self.assertRaisesRegex(ValueError,'independent'):
                            sources.read_source(f)
                    else:
                        self.assertEqual(r['status'],'unconfirmed_end')
                        self.assertFalse((folder/'end-source.json').exists())
