import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import h5py

from participant.ops import atlas_clean_server as clean
from participant.ops.atlas_daily_review import earned_parent, table_row
from scripts import atlas_backup as backup


class ContinuationEvidence(unittest.TestCase):
    def test_earned_pose_lists_hash_verified_immediate_continuation(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            trial = out/'atlas-continuations/atlas-demo0030-a01/report.json'
            trial.parent.mkdir(parents=True)
            trial.write_text(json.dumps({'status':'retained','capture_qc':True,'acknowledged_steps':12}))
            parent = out/'atlas-practice/atlas-demo0015-a01/earned-one_wrist-1234567812345678/report.json'
            parent.parent.mkdir(parents=True)
            parent.write_text(json.dumps({'status':'validated','parent_training_report':trial.relative_to(out).as_posix(),
                                          'parent_training_sha256':backup.digest(trial)}))
            report = {'parent_report':parent.relative_to(out).as_posix(),'parent_report_sha256':backup.digest(parent)}
            self.assertEqual(earned_parent(out, report),'G3-C002 (atlas-demo0030-a01) 12전이')
            trial.write_text('{}')
            self.assertIsNone(earned_parent(out,report))

    def test_unscored_rollout_roundtrip_and_parent_pose_provenance(self):
        for origin, gate, step in [('atlas-demo0015-a01', 'carried_to_hands', 197),
                                   (backup.PILOT2_RUN, 'one_wrist', 698)]:
            with self.subTest(origin=origin):
                self.check_roundtrip(origin, gate, step)

    def check_roundtrip(self, origin, gate, step):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, restored, staging, remote = (base/name for name in ('src','dst','staging','remote'))
            out = root/'output'
            rid = 'atlas-demo0030-a01'
            c = out/'atlas-continuations'/rid
            parent = out/'atlas-practice'/origin/(f'{gate}-{step:06d}' if origin == backup.PILOT2_RUN else 'carried_to_hands-000177/stabilized')
            slot_dir = parent/'replay/checkpoints'/f'milestone-{gate}-{step:06d}'
            slot = slot_dir/f'slot_milestone-{gate}-{step:06d}.npz'
            settled = '2026-12-01T04:01:00+00:00'

            def put(p, value):
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode())
                return hashlib.sha256(p.read_bytes()).hexdigest()

            slot_hash = put(slot,b'stabilized pose')
            receipt_hash = put(slot_dir/'receipt.json',{'observation_step':step})
            parent_hash = put(parent/'report.json',dict(status='validated',finished_utc=settled, source_run=origin,
                gate=gate,checkpoint_step=step,slot_path='/'+slot.relative_to(root).as_posix(),
                slot_sha256=slot_hash,slot_receipt_sha256=receipt_hash))
            report = dict(status='uncertain', finished_utc=settled, source_run=origin, source_gate=gate,
                          source_slot_sha256=slot_hash, parent_report=(parent/'report.json').relative_to(out).as_posix(),
                          parent_report_sha256=parent_hash, checkpoint_step=step, target='both_wrists' if gate=='one_wrist' else 'one_wrist',
                          acknowledged_steps=2, capture_qc=True, fresh_evaluation=False,
                          model='gpt-6.2-astra',effort='ultra',last_review={'verdict':'uncertain'})
            put(c/'report.json',report)
            put(c/'actor/session.json',{'private':'ignore'})
            put(c/'actions.json',[])
            put(c/'rollout/validation.json',dict(quality_passed=True,validated_transitions=2,total_transitions=2))
            with h5py.File(c/'rollout/policy.hdf5','w') as h:
                h.create_dataset('data/demo_0/actions',shape=(2,2,9))
            with h5py.File(c/'rollout/audit.hdf5','w'):
                pass
            for i in range(3):
                put(c/'frames'/f'{i:06d}.jpg',b'frame' + bytes([i]))
            row = dict(run_id=rid,demo=30,lane='right',group_id='G3',display_id='G3-C002',start_mode='checkpoint',
                       status='closed',started_at='2026-12-01T04:00:00+00:00',updated_at=settled,
                       qc=True,step=2,source_checkpoint_step=step,evaluation_valid=False)
            put(out/'atlas/campaign.json',dict(lanes=[],completed=[row]))
            staging.mkdir()
            with patch.object(backup,'ROOT',root), patch.object(backup,'source_names',return_value=[]):
                files,operations = backup.snapshot({},staging)
            names = set(files)
            self.assertTrue(all('/actor/' not in name and '/operator-traces/' not in name for name in names))
            for op in operations:
                put(remote/op.path_in_repo,Path(op.path_or_fileobj).read_bytes())
            manifest = dict(schema='phyrc-atlas-snapshot-v1',base_commit=backup.BASE,files=files)
            manifest_hash = put(remote/'snapshot.json',manifest)
            work = restored/'output/atlas-backup'
            work.mkdir(parents=True)
            with patch.multiple(backup,ROOT=restored,WORK=work), patch.object(backup,'private_info',return_value=SimpleNamespace(sha='abc')), patch.object(
                    backup,'download',side_effect=lambda name,revision: remote/name):
                backup.restore('abc',keep_checkout_source=True)
            alias = restored/'output/operator-traces'/rid/'segment-frames'
            self.assertFalse(alias.exists() or alias.is_symlink())
            self.assertEqual((restored/'output/atlas-continuations'/rid/'frames/000002.jpg').read_bytes(),b'frame\x02')
            hashes_file = base/'hashes.json'
            state = dict(revision='abc',manifest_sha256=manifest_hash)
            with patch.multiple(clean, ROOT=restored,OUT=restored/'output',ATLAS=restored/'output/atlas',
                                MANIFEST=remote/'snapshot.json',CAPTURE_HASHES=hashes_file), patch.object(
                    clean,'git_head',return_value='123'):
                clean.record_capture_hashes(backup,state)
                result = clean.verify(state,full=True)
                self.assertEqual((result['qc_captures'],result['qc_continuations'],result['hdf5_sha256_rechecked']),(0,1,2))
                put(restored/slot.relative_to(root),b'corrupt')
                with self.assertRaisesRegex(ValueError,'Continuation evidence differs'):
                    clean.verify(state,full=True)
            line = table_row(restored/'output',row)
            self.assertIn('G3-C002',line)
            self.assertIn(f'부모 {step}전이',line)
            if origin == backup.PILOT2_RUN:
                self.assertIn('G1 Pilot 2',line)
            self.assertIn('신규 0스텝 화면 확인 | 2 |',line)
            self.assertIn('QC 통과 · 공식 채점 제외',line)
            self.assertNotIn('/50',line)
