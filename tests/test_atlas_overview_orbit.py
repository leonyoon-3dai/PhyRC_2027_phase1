import unittest

import numpy as np

from participant.ops import atlas_overview_orbit as orbit


class OverviewOrbitTests(unittest.TestCase):
    def test_rear_alignment_plan_accepts_only_roundoff_in_unit_vectors(self):
        fresh = {'tangent_world_xy': [0.9468730389237333, -0.32160759966041597]}
        sealed = {'tangent_world_xy': [0.9468730389237332, -0.3216075996604159]}
        self.assertTrue(orbit.matching_projected_plan(fresh, sealed))
        self.assertFalse(orbit.matching_projected_plan(fresh, {'tangent_world_xy': [0.94, -0.32]}))
        self.assertFalse(orbit.matching_projected_plan(fresh, {'tangent_world_xy': [0.9468730389237332]}))

    def test_projected_plan_allows_only_roundoff_in_derived_scalars(self):
        plan = dict(worker=1, radial_projection=0.1579820099099177, motion_world_xy=[0.06, 0.0])
        self.assertTrue(orbit.matching_projected_plan(plan, dict(plan, radial_projection=0.15798200990991768)))
        self.assertFalse(orbit.matching_projected_plan(plan, dict(plan, radial_projection=0.1579)))
        self.assertFalse(orbit.matching_projected_plan(plan, dict(plan, worker=0)))
        self.assertFalse(orbit.matching_projected_plan(plan, dict(plan, motion_world_xy=[0.06, 1e-15])))

    def test_public_floor_and_base_marks_locate_the_wearer_center(self):
        focal=orbit.SIZE/2/np.tan(np.deg2rad(orbit.OVERVIEW['horizontal_fov_deg'])/2)
        normal=np.array([0.,-.88,-np.sqrt(1-.88**2)])
        u,v=np.meshgrid(np.arange(orbit.SIZE),np.arange(orbit.SIZE))
        rays=np.stack(((u-orbit.SIZE/2)/focal,(v-orbit.SIZE/2)/focal,np.ones_like(u)),axis=-1)
        angles=rays@normal
        optical_z=np.divide(-2.25,angles,out=np.zeros_like(angles),where=angles<-.01)
        shape=(len(orbit.CONTRACT['competition_access']['allowed_cameras']),orbit.SIZE,orbit.SIZE,1)
        depth=np.zeros(shape)
        depth[orbit.OVERVIEW_INDEX,:,:,0]=optical_z
        bases=[(190,190),(105,210)]
        wearer=(126,193)
        points=np.asarray([rays[y,x]*optical_z[y,x] for x,y in (*bases,wearer)])
        right=np.array([1.,0.,0.])
        world=points@np.column_stack((right,np.cross(normal,right)))+[.1,.2]
        poses=np.array([[*xy,0.,1.,0.,0.,0.] for xy in world[:2]])
        obs=dict(base_pose_world=poses,depth=depth,depth_valid=depth>0)
        geometry=orbit.orbit_geometry(obs,bases,wearer)
        np.testing.assert_allclose(geometry['center_world_xy'],world[2],atol=1e-7)
        self.assertAlmostEqual(geometry['base_alignment_scale'],1.)
        rear = (126,225)
        geometry = orbit.orbit_geometry(obs,bases,wearer,rear_pixel=rear)
        rx, ry = rear
        expected_rear = (rays[ry,rx]*optical_z[ry,rx]) @ np.column_stack((right,np.cross(normal,right)))+[.1,.2]
        np.testing.assert_allclose(geometry['rear_world_xy'],expected_rear,atol=1e-7)
        with self.assertRaisesRegex(ValueError,'distinct floor anchors'):
            orbit.orbit_geometry(obs,[bases[0],bases[0]],wearer)

    def test_rejects_inward_and_counterclockwise_commands(self):
        obs=dict(base_pose_world=[[1.,0.,0.,1.,0.,0.,0.],[0.,-1.,0.,1.,0.,0.,0.]])
        geometry={'center_world_xy':[0.,0.]}
        action=np.zeros((2,9))
        action[1,0]=-.06
        result=orbit.evaluate_orbit_motion(geometry,obs,1,action)
        self.assertAlmostEqual(result['clockwise_projection'],1.)
        self.assertAlmostEqual(result['radial_projection'],0.)
        for axis,amount in ((0,.06),(1,.06),(2,.06)):
            with self.subTest(axis=axis), self.assertRaises(ValueError):
                action[:]=0
                action[1,axis]=amount
                orbit.evaluate_orbit_motion(geometry,obs,1,action)
