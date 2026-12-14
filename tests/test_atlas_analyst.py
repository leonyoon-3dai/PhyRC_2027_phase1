import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from participant.collection import atlas_analyst as analyst


class OfflineAnalystTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name)
        (self.output/'atlas').mkdir()
        self.source = 'atlas-demo0015-a01'
        self.failed = 'atlas-demo0016-a01'
        self.heldout = 'atlas-demo0017-a01'
        self.rows = []
        for i,(run,role,verdict,gate) in enumerate(((self.source,'development','retained','carried_to_hands'),
                (self.failed,'development','lost','one_wrist'),(self.heldout,'heldout','lost','both_elbows'))):
            self.rows.append(dict(run_id=run,demo=15+i,status='closed',qc=True,evaluation_valid=True,
                                  reset_verified=True,experiment=dict(role=role,block=0),reason='hard_horizon'))
            path = self.output/'operator-traces'/run
            path.mkdir(parents=True)
            record = dict(type='atlas_probe',gate=gate,verdict=verdict,start_step=10,
                          action_end_step=15,settled_step=17,views=['overview','robot_0_head'],
                          evidence='same sleeve trace' if verdict=='retained' else 'fabric went above wrist',
                          wrist_relation=None if verdict=='retained' else 'overhead_pass')
            action = [[0.]*9,[0.]*9]
            action[0][3]=-.2
            (path/'decisions.jsonl').write_text(json.dumps(dict(type='applied_segment',start_step=10,
                action_source='model',applied_action=action))+'\n'+json.dumps(record)+'\n')
            (path/'segment-frames').mkdir()
            for step in (10,15,17):
                (path/'segment-frames'/f'{step:06d}.jpg').touch()
            capture = self.output/'collections'/run
            capture.mkdir(parents=True)
            (capture/'evaluation_summary.json').write_text(json.dumps(dict(report=dict(valid=True,
                result=dict(raw_points=5,success=False,breakdown=dict(pickup=5,first_sleeve=0))))))
        (self.output/'atlas/skills.json').write_text(json.dumps(dict(cards={'card':dict(
            id='card',source=self.source,gate='carried_to_hands',start_step=10,settled_step=17)})))
        self.campaign = dict(completed=self.rows)

    def test_timeout_falls_back_with_actual_evidence_and_no_heldout(self):
        # Any accidental access would throw even before the model was called.
        (self.output/'operator-traces'/self.heldout/'decisions.jsonl').write_text('not json\n')
        def timeout(digest,images,schema,seconds,directory):
            self.assertNotIn(self.heldout,json.dumps(digest))
            self.assertEqual(len(images),6)
            raise TimeoutError('test timeout')
        result = analyst.analyze(self.output,self.campaign,0,model_call=timeout)
        self.assertEqual(result['origin'],'deterministic_fallback')
        self.assertEqual(result['details']['error_type'],'TimeoutError')
        self.assertEqual((result['positive_to_preserve']['start_step'],result['negative_example']['settled_step']),(10,17))
        self.assertEqual(set(result['evidence_run_ids']),{self.source,self.failed})
        self.assertEqual(result['training']['runs'][self.failed]['breakdown']['first_sleeve'],0)

    def test_model_result_and_invalid_negative_reference(self):
        def proposal(*args):
            return dict(hypothesis_id='wrist_entry_low',positive_ref=self.source+'/carried_to_hands/10-17',
                        negative_ref=self.failed+'/one_wrist/10-17',diagnosis='above both fingers',
                        prediction='ascent after inside entry'), {'inference_wall_s':1.}
        ok = analyst.analyze(self.output,self.campaign,0,model_call=proposal)
        self.assertEqual((ok['origin'],ok['model'],ok['effort'],ok['hypothesis_id']),
                         ('astra_ultra','gpt-6.3-astra','ultra','wrist_entry_low'))
        self.assertTrue(analyst.validated_report(self.output,ok,self.campaign))
        historical = dict(ok,origin='astra_ultra',model='gpt-6.2-astra')
        self.assertTrue(analyst.validated_report(self.output,historical,self.campaign))
        for wrong in (dict(ok,origin='sol_ultra'), dict(ok,effort='max'), dict(historical,origin='sol_ultra')):
            self.assertFalse(analyst.validated_report(self.output,wrong,self.campaign))
        forged = dict(ok,negative_example=dict(ok['negative_example'],settled_step=19))
        self.assertFalse(analyst.validated_report(self.output,forged,self.campaign))
        def bad(*args):
            r,info=proposal()
            return dict(r,hypothesis_id='grasp_sightline'),info
        rejected = analyst.analyze(self.output,self.campaign,0,model_call=bad)
        self.assertEqual((rejected['origin'],rejected['details']['error_type']),('deterministic_fallback','ValueError'))
        self.rows[1]['experiment']['block']=1
        result=analyst.analyze(self.output,self.campaign,0,model_call=proposal)
        self.assertEqual(result['status'],'insufficient_evidence')
        self.assertFalse(result['model_attempted'])
