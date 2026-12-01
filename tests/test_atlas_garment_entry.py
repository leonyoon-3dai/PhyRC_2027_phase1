import unittest
from participant.collection import atlas_garment_entry as garment


class GarmentEntryTest(unittest.TestCase):
    def setUp(self):
        self.views = {'robot_0_wrist','robot_1_head'}
        self.evidence = dict(state='wrist_inside', opening='hem', opening_traced=True,
                             stable_after_settle=True, wrist_beyond_edge=True, crossing_observed=True,
                             edge_stays_on_same_limb=True, inside_outside_depth_resolved=False,
                             withdrawal_observed=False, views=list(self.views),
                             evidence='The wrist crossed the hem and the same edge stayed on the striped forearm.')

    def test_retains_tracked_crossing_when_wrist_later_disappears(self):
        self.assertEqual(garment.assess(self.evidence,self.views),('wrist_inside',2))
        for change in ({'withdrawal_observed':True},{'edge_stays_on_same_limb':False},{'stable_after_settle':False}):
            self.assertEqual(garment.assess(dict(self.evidence,**change),self.views),('uncertain',0))

    def test_direct_multiview_geometry_when_crossing_predates_clip(self):
        evidence = dict(self.evidence, crossing_observed=False, inside_outside_depth_resolved=True, wrist_beyond_edge=False)
        self.assertEqual(garment.assess(evidence,self.views),('fingertips_inside',1))
        self.assertEqual(garment.assess(dict(evidence,views=['robot_1_head']),self.views),('uncertain',0))

    def test_coverage_and_outside_are_distinct_without_cuff_credit(self):
        for state in ('covered_only','outside','uncertain'):
            self.assertEqual(garment.assess(dict(self.evidence,state=state),self.views),(state,0))
        self.assertEqual(garment.assess(None,self.views),('uncertain',0))
