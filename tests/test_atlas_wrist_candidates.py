import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from participant.collection import atlas_wrist_candidates as candidates, checkpoint


def review():
    return dict(gate='one_wrist',verdict='uncertain',start_step=31,action_end_step=32,settled_step=34,
                views=['overview','robot_0_head'],evidence='Left fingertips advanced into a traced rim, now occluded.',
                candidate_sides=['left_wrist'],candidate_basis='occluded_hand',
                wrist_side_status=dict(left_wrist='sightline_uncertain'))


class Held:
    observation_step=34
    def __init__(self,out,rollout,source_group,reject=False):
        self.out,self.rollout,self.group,self.reject=out,rollout,source_group,reject
        self.calls=[]
    def dispatch(self,tool,args):
        self.calls.append(tool)
        if tool in ('hold','resume'):
            return dict(active=True,held=tool=='hold',hold_id=args['hold_id'],observation=dict(simulation_time_s=1.7))
        if tool != 'save_checkpoint':
            raise AssertionError('Diagnostic capture must not apply a physical action')
        if self.reject:
            raise ValueError('checkpoint_rejected')
        key=args['key']
        destination=self.rollout/'checkpoints'/key
        destination.mkdir(parents=True)
        slot=destination/('slot_'+key+'.npz')
        np.savez(slot,example=np.array([1]))
        receipt=dict(schema='phyrc-held-checkpoint-v1',key=key,run_id=self.rollout.name,source_group=self.group,
                     observation_step=34,simulation_time_s=1.7,slot_bytes=slot.stat().st_size,slot_sha256=checkpoint.sha256(slot),
                     slot_path='/output/'+slot.relative_to(self.out).as_posix(),
                     source_files_sha256={p:checkpoint.sha256(checkpoint.ROOT/p) for p in checkpoint.SOURCE_FILES})
        (destination/'receipt.json').write_text(json.dumps(receipt))
        return dict(checkpoint=receipt)


class WristCandidates(unittest.TestCase):
    def test_only_new_uncertain_relative_wrist_evidence_can_save(self):
        action=np.ones((2,9))
        for fields in (dict(gate='one_elbow'),dict(verdict='retained'),dict(candidate_sides=[]),
                       dict(candidate_basis='none'),dict(views=['overview']),
                       dict(wrist_side_status={'left_wrist':'fingertip_outside'})):
            self.assertFalse(candidates.candidate_sides({**review(),**fields},action))
        self.assertFalse(candidates.candidate_sides(review(),np.zeros((2,9))))
        self.assertEqual(candidates.candidate_sides(review(),action),['left_wrist'])

    def test_both_storage_paths_hash_verify_resume_and_deduplicate_even_after_rejection(self):
        for mode,reject in [('fresh',False),('continuation',False),('continuation',True)]:
            with self.subTest(mode=mode,reject=reject), TemporaryDirectory() as td:
                out=Path(td); run='atlas-demo0030-a01'
                trace=(out/'operator-traces' if mode=='fresh' else out/'atlas-continuations')/run
                frames=trace/('segment-frames' if mode=='fresh' else 'frames')
                frames.mkdir(parents=True)
                for i in (31,32,34):
                    (frames/f'{i:06d}.jpg').write_bytes(f'public frame {i}'.encode())
                rollout=out/'collections'/run if mode=='fresh' else trace/'rollout'
                group=run if mode=='fresh' else 'atlas-demo0015-a01'
                sim=Held(out,rollout,group,reject)
                op=dict(review=review(),action=np.ones((2,9)),run_id=run,source_group=group,out=out,rollout=rollout,
                        trace=trace,frames=frames,rejected=ValueError,parent_report='parent/report.json' if mode=='continuation' else None)
                index=trace/'wrist-candidates.json'
                record=candidates.save(sim,{'simulation_time_s':1.7},**op)
                self.assertEqual(sim.calls,['hold','save_checkpoint','resume'])
                self.assertEqual(sim.observation_step,34)
                self.assertEqual(json.loads(index.read_bytes())['candidates']['000034'],record)
                self.assertFalse(record['eligible_as_validated_parent'] or record['fresh_evaluation_credit'])
                self.assertEqual(record['origin'],mode)
                self.assertIsNone(candidates.save(sim,{'simulation_time_s':1.7},**op))
                if reject:
                    self.assertEqual(record['status'],'failed')
                    self.assertNotIn('slot_path',record)
                else:
                    slot=out/Path(record['slot_path']).relative_to('/output')
                    self.assertEqual(checkpoint.sha256(slot),record['slot_sha256'])
                    self.assertEqual(checkpoint.sha256(slot.parent/'receipt.json'),record['slot_receipt_sha256'])
                    index.unlink()  # Recover a verified interrupted publication without issuing another save.
                    recovered=candidates.save(sim,{'simulation_time_s':1.7},**op)
                    self.assertEqual(recovered,record)
                    index.unlink()
                    slot.write_bytes(b'corrupt')
                    self.assertEqual(candidates.save(sim,{'simulation_time_s':1.7},**op)['status'],'failed')
                self.assertEqual(len(sim.calls),3)
                self.assertFalse((trace/'replay-checkpoints.json').exists())
