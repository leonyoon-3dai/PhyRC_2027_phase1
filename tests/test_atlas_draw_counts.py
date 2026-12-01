import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from participant.ops import atlas_draw_counts as draws


class AtlasDrawCounts(unittest.TestCase):
    def action(self, purpose, start, end, settled=None, value=0.1):
        row = dict(start_step=start,action_end_step=end,decision={'purpose':purpose},
                   applied_action=[[value]+[0]*8,[0]*9])
        if settled is not None:
            row['settled_step'] = settled
        return row

    def test_applied_nonzero_draw_and_its_first_two_settling_acks_only(self):
        actions=[dict(held_without_motion='unsafe',start_step=0,decision={'purpose':'draw_elbowward'}),
                 self.action('observe',0,1,3,0),self.action('recover',3,5,7),
                 self.action('draw_elbowward',7,10,14),self.action('draw_elbowward',14,15,17,0)]
        self.assertEqual(draws.acknowledged(actions,17), {draws.ACTIVE:3,draws.NEUTRAL:2,draws.WINDOW:5})
        self.assertEqual(draws.acknowledged(actions,9), {draws.ACTIVE:2,draws.NEUTRAL:0,draws.WINDOW:2})
        self.assertEqual(draws.acknowledged(actions,11),{draws.ACTIVE:3,draws.NEUTRAL:1,draws.WINDOW:4})
        self.assertEqual(draws.acknowledged([self.action('draw_elbowward',0,1)],1)[draws.WINDOW],1)
        partial = dict(self.action('draw_elbowward',0,2), settle_ack_step=3)
        self.assertEqual(draws.acknowledged([partial],3)[draws.NEUTRAL],1)
        self.assertIsNone(draws.acknowledged([self.action('draw_elbowward',0,3,5),self.action('draw_elbowward',2,3,4)],9))

    def test_worker_receipt_controls_minimum_and_live_history(self):
        with TemporaryDirectory() as temp:
            out=Path(temp); rid='atlas-demo0047-a01'; folder=out/'atlas-continuations'/rid
            folder.mkdir(parents=True); (out/'atlas-live').mkdir()
            row=dict(run_id=rid,branch_round=8,step=4,status='running')
            report=dict(run_id=rid,acknowledged_steps=4,forearm_draw_enabled=True,draw_summary={'applied':1})
            (folder/'report.json').write_text(json.dumps(report));(folder/'actions.json').write_text(json.dumps([self.action('draw_elbowward',0,2,4)]))
            (out/'atlas-live/state.json').write_text(json.dumps({'lanes':[row],'completed':[]}))
            old = draws.live_state(out)['lanes'][0]['draw_summary']
            self.assertEqual(old,{draws.ACTIVE:2,draws.NEUTRAL:2,draws.WINDOW:4})
            report['draw_summary']={**old,draws.MINIMUM:70,'private':'not displayable'}
            (folder/'report.json').write_text(json.dumps(report))
            self.assertEqual(draws.live_state(out)['lanes'][0]['draw_summary'],{**old,draws.MINIMUM:70})
            self.assertEqual(draws.for_run(out,{**row,'step':1}),{draws.ACTIVE:1,draws.NEUTRAL:0,draws.WINDOW:1,draws.MINIMUM:70})
            self.assertIsNone(draws.compact({**old,draws.WINDOW:70},4))
            self.assertIsNone(draws.for_run(out,{'run_id':rid,'step':4}))
