from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.ops import atlas_r1_hem_regrasp as hem


GEOMETRY = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,.5]}
VIEWS = ['overview','robot_1_head','robot_0_wrist','robot_1_wrist']


def obs(*, closed=False, clock=1., pad_x=.45, extension=.1):
    joints = np.zeros((2,13))
    joints[1,4:8] = extension/4
    return dict(base_pose_world=np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,0.,0.,0.,1.]]),
                grasp_pose_base=np.array([[.8,0.,1.2,1.,0.,0.,0.],[pad_x,0.,.95,1.,0.,0.,0.]]),
                gripper_close_command=np.array([True,closed]),joint_position=joints,simulation_time_s=clock)


def raw(purpose, contact, **overrides):
    fields = dict(purpose=purpose,contact=contact,support='both' if contact=='held_blue_fold' else 'anchor_only',
                  route='clear',r0_route='clear',target=hem.BLUE_HEM,same_fold=True,axis='arm_extension',sign=-1,
                  slack='slack',observed='crown',fabric_motion='rearward',views=list(VIEWS),
                  evidence='같은 파지와 노란 단 옆의 파란 주름을 현재 카메라에서 확인했습니다.')
    fields.update(overrides)
    return fields


class R1HemTests(unittest.TestCase):
    def _read(self, observation, phase, decision, previous=None):
        actor = Mock()
        actor.invoke.return_value = {'decision':decision,'model':'gpt-6.2-sol','effort':'ultra',
                                     'phase_wall_s':{'codex':1.25}}
        with (TemporaryDirectory() as tmp,patch.object(hem.gates,'prepare_observation',return_value=({},[Path('overview.png')]))):
            result = hem.observe_target(Path(tmp),actor,observation,phase=phase,previous_panel=previous)
        return result,actor.invoke.call_args.args

    def test_close_requires_exact_open_jaw_frame_with_positive_blue_between_pads(self):
        current = obs()
        proof,_ = self._read(current,hem.CLOSE,raw('close','between_open_pads',axis='none',sign=0))
        self.assertTrue(proof['between_open_pads'])
        row,plan = hem.candidate(GEOMETRY,current,hem.CLOSE,proof)
        self.assertFalse(np.any(row[0]))
        self.assertEqual(row[1,8],1.)
        self.assertEqual(np.count_nonzero(row),1)
        self.assertEqual(plan['minimum_capture_transitions'],28)
        self.assertEqual(plan['expected_grips'],[True,True])
        with self.assertRaises(ValueError):
            hem.candidate(GEOMETRY,obs(clock=1.05),hem.CLOSE,proof)
        with self.assertRaises(ValueError):
            hem.candidate(GEOMETRY,current,hem.CLOSE,dict(proof,between_open_pads=False))
        with self.assertRaises(ValueError):
            hem.candidate(GEOMETRY,current,hem.CLOSE,dict(proof,target='unconfirmed'))

    def test_verify_uses_before_close_and_reports_missed_capture_only_when_visible(self):
        current = obs(closed=True)
        with self.assertRaises(ValueError):
            hem.observe_target(Path('unused'),Mock(),current,phase=hem.VERIFY)
        reference = Path('before-closed.jpg')
        proof,args = self._read(current,hem.VERIFY,raw('pull','held_blue_fold'),reference)
        self.assertTrue(proof['verified_grip'])
        self.assertEqual(proof['reviewer_phase_wall_s'],{'codex':1.25})
        self.assertEqual(proof['fabric_motion'],'rearward')
        self.assertEqual(proof['observed'],'crown')
        self.assertEqual(args[1][-1],reference)
        self.assertIn('Do not infer force',args[0])
        missed,_ = self._read(current,hem.VERIFY,raw('hold','outside_closed_pads'),reference)
        self.assertTrue(missed['capture_missed'])
        self.assertFalse(missed['verified_grip'])
        obscured,_ = self._read(current,hem.VERIFY,raw('hold','unconfirmed'),reference)
        self.assertFalse(obscured['capture_missed'])
        unsupported,_ = self._read(current,hem.VERIFY,raw('pull','held_blue_fold',views=['robot_1_wrist','overview']),reference)
        self.assertFalse(unsupported['verified_grip'])
        self.assertEqual(unsupported['observed'],'unconfirmed')

    def test_leftward_pull_and_r0_orbit_are_bounded_and_routes_separate(self):
        current = obs(closed=True)
        proof,_ = self._read(current,hem.VERIFY,raw('pull','held_blue_fold'),Path('before.jpg'))
        orbit = np.zeros((2,9),dtype=np.float32)
        orbit[0,:2] = [-.01,.05]
        action,plan = hem.candidate(GEOMETRY,current,hem.PULL,proof,r0_action=orbit)
        self.assertEqual(np.count_nonzero(action[1]),1)
        self.assertAlmostEqual(float(action[1,4]),-.018)
        self.assertFalse(np.any(action[1,:3]))
        self.assertFalse(np.any(action[:,8]))
        self.assertGreater(plan['left_projection'],.9)
        for changed in (dict(sign=1),dict(verified_grip=False),dict(slack='taut'),dict(r0_route='blocked')):
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                hem.candidate(GEOMETRY,current,hem.PULL,dict(proof,**changed),r0_action=orbit)
        measured = hem.measure(GEOMETRY,current,obs(closed=True,pad_x=.448,extension=.098),hem.PULL,plan)
        self.assertTrue(measured['verified_direction'])
        self.assertAlmostEqual(measured['r1_pad_left_mm'],2.)
        self.assertEqual(measured['r1_base_drift_mm'],0.)

        open_obs = obs()
        obstructed,_ = self._read(open_obs,hem.APPROACH,raw('hold','visible',route='blocked'))
        r0_only,_ = hem.candidate(GEOMETRY,open_obs,hem.APPROACH,obstructed,r0_action=orbit)
        self.assertFalse(np.any(r0_only[1]))
        with self.assertRaises(ValueError):
            hem.candidate(GEOMETRY,open_obs,hem.APPROACH,dict(obstructed,contact='between_open_pads'),r0_action=orbit)


if __name__=='__main__':
    unittest.main()
