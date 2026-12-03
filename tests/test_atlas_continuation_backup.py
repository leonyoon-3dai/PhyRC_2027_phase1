import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import h5py
import numpy as np

from participant.ops import atlas_clean_server as clean
from participant.ops import atlas_evidence_hash
from participant.ops.atlas_daily_review import earned_parent, table_row
from scripts import atlas_backup as backup


class ContinuationEvidence(unittest.TestCase):
    def test_backup_digest_reuses_old_unchanged_files_only_within_one_pass(self):
        with TemporaryDirectory() as tmp, patch.object(atlas_evidence_hash,'_sha256',
                                                       wraps=atlas_evidence_hash._sha256) as read_hash:
            evidence = Path(tmp)/'policy.hdf5'
            evidence.write_bytes(b'first')
            older = evidence.stat().st_ctime_ns+atlas_evidence_hash.RECENT_CTIME_NS+1
            self.enterContext(patch.object(atlas_evidence_hash,'time_ns',return_value=older))
            with backup.reuse_evidence_hashes():
                first = backup.digest(evidence)
                self.assertEqual(backup.digest(evidence),first)
                self.assertEqual(read_hash.call_count,1)
            with backup.reuse_evidence_hashes():
                self.assertEqual(backup.digest(evidence),first)
                self.assertEqual(read_hash.call_count,2)

    def test_backup_rehashes_fresh_evidence_even_when_rewrite_repeats_the_stat(self):
        with TemporaryDirectory() as tmp:
            evidence = Path(tmp)/'policy.hdf5'
            evidence.write_bytes(b'first')
            identity = atlas_evidence_hash._identity(evidence)
            self.enterContext(patch.object(atlas_evidence_hash,'_identity',return_value=identity))
            self.enterContext(patch.object(atlas_evidence_hash,'time_ns',return_value=identity[-1]))
            with backup.reuse_evidence_hashes():
                first = backup.digest(evidence)
                evidence.write_bytes(b'other')
                self.assertNotEqual(backup.digest(evidence),first)

    def test_periodic_slot_archives_its_checkpoint_receipt_and_exact_frame(self):
        from participant.ops import atlas_branch

        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            run='atlas-demo0069-a01'
            folder=root/'output/atlas-continuations'/run
            directory=folder/'rollout/checkpoints/review-000050'
            directory.mkdir(parents=True)
            (folder/'frames').mkdir()
            slot=directory/'slot_review-000050.npz'
            receipt=directory/'receipt.json'
            frame=folder/'frames/000050.jpg'
            slot.write_bytes(b'periodic slot')
            receipt.write_text('{}')
            frame.write_bytes(b'settled frame')
            members={path:backup.digest(path) for path in (slot,receipt,frame)}
            report=folder/'report.json'
            report.write_text(json.dumps(dict(run_id=run,source_group='group',acknowledged_steps=50,
                review_every_transitions=50,max_transitions=200,save_review_slots=True,review_slots=[{'step':50}])))
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]), \
                    patch.object(atlas_branch,'review_slot_members',return_value=members):
                files,_=backup.snapshot({},root/'staged')
                for path,digest in members.items():
                    self.assertEqual(files[path.relative_to(root).as_posix()]['sha256'],digest)
                backup.verify_periodic_review_slots(root,files)
                del files[receipt.relative_to(root).as_posix()]
                with self.assertRaisesRegex(ValueError,'Periodic checkpoint evidence is missing'):
                    backup.verify_periodic_review_slots(root,files)

    def test_resumed_periodic_slots_match_displayed_multiples_of_40(self):
        from participant.ops import atlas_branch

        for run, offset, boundaries in (('atlas-demo0095-a02',8,[32,72]),('atlas-demo0096-a02',44,[36,76]),
                                        ('atlas-demo0097-a02',336,[24,64]),('atlas-demo0098-a02',366,[34,74]),
                                        ('atlas-demo0101-a02',80,[40,80]),('atlas-demo0102-a02',82,[38,78])):
            with self.subTest(run=run), patch.object(atlas_branch,'review_slot_members',return_value={}) as members:
                path=f'output/atlas-continuations/{run}/report.json'
                report=dict(run_id=run,source_group='group',acknowledged_steps=80,review_every_transitions=40,
                            display_step_offset=offset,r0_autonomous_review=True,save_review_slots=True,
                            review_slots=[{'step':step} for step in boundaries])
                backup.periodic_review_members(Path.cwd(),path,report)
                self.assertEqual([call.args[-1]['step'] for call in members.call_args_list],boundaries)
                with self.assertRaisesRegex(ValueError,'Periodic checkpoint order differs'):
                    backup.periodic_review_members(Path.cwd(),path,dict(report,review_slots=[{'step':41}]))

    def test_reconstructed_descent_slot_is_separate_from_the_40_step_cadence(self):
        from participant.ops import atlas_branch

        run='atlas-demo0112-a01'
        path=f'output/atlas-continuations/{run}/report.json'
        report=dict(run_id=run,source_group='group',acknowledged_steps=84,review_every_transitions=40,
                    lower_review_origin=4,r0_autonomous_review=True,save_review_slots=True,
                    reconstructed_lower_slot={'step':4},review_slots=[{'step':44},{'step':84}])
        with patch.object(atlas_branch,'review_slot_members',return_value={}) as members:
            backup.periodic_review_members(Path.cwd(),path,report)
            self.assertEqual([call.args[-1]['step'] for call in members.call_args_list],[4,44,84])
        with self.assertRaisesRegex(ValueError,'Reconstructed descent checkpoint differs'):
            backup.periodic_review_members(Path.cwd(),path,dict(report,reconstructed_lower_slot=None))
        with self.assertRaisesRegex(ValueError,'Periodic checkpoint order differs'):
            backup.periodic_review_members(Path.cwd(),path,dict(report,review_slots=[{'step':40}]))

    def test_step_40_operator_review_pins_both_exact_frames(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            review=root/backup.OPERATOR_REVIEW_96
            review.parent.mkdir(parents=True)
            frames={name:'a'*64 for name in ('000036.jpg','000040.jpg')}
            review.write_text(json.dumps(dict(run_id='atlas-demo0096-a01',displayed_step=40,frames=frames)))
            prefix=review.parent.relative_to(root).as_posix()+'/frames/'
            files={backup.OPERATOR_REVIEW_96:{'sha256':backup.digest(review)},
                   **{prefix+name:{'sha256':digest} for name,digest in frames.items()}}
            self.assertTrue(backup.safe(backup.OPERATOR_REVIEW_96))
            self.assertFalse(backup.safe(backup.OPERATOR_REVIEW_96.replace('000040','000044')))
            backup.verify_operator_review_96(root,files)
            del files[prefix+'000036.jpg']
            with self.assertRaisesRegex(ValueError,'exact camera evidence'):
                backup.verify_operator_review_96(root,files)

    def test_final_action_request_and_updated_ack_pin_the_exact_physical_frame(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            name=backup.FINAL_REQUESTS[0]
            request_path=root/name
            folder=request_path.parent
            folder.mkdir(parents=True)
            ledger=root/'campaign.json'
            record=dict(schema='phyrc-atlas-operator-close-v1',run_id=folder.name,request_id='f'*32,
                        requested_utc='2026-12-01T06:50:33+00:00',request_step=56,max_additional_actions=1,status='requested')
            request_path.write_text(json.dumps(record))
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]):
                initial,_=backup.snapshot({},root/'initial')
                self.assertEqual(initial[name]['sha256'],backup.digest(request_path))
                frame=folder/'frames/000062.jpg'
                frame.parent.mkdir()
                frame.write_bytes(b'actual frame')
                (folder/'report.json').write_text(json.dumps(dict(acknowledged_steps=62)))
                record.update(status='acknowledged',target_step=62,action_start_step=56,action_end_step=60,
                              acknowledged_utc='2026-12-01T06:52:02+00:00',frame_sha256=backup.digest(frame))
                request_path.write_text(json.dumps(record))
                files,_=backup.snapshot(dict(files=initial),root/'final')
            self.assertNotEqual(files[name]['sha256'],initial[name]['sha256'])
            backup.verify_recorded_sources(root,files,ledger)
            del files[frame.relative_to(root).as_posix()]
            with self.assertRaisesRegex(ValueError,'acknowledged frame'):
                backup.verify_recorded_sources(root,files,ledger)
            self.assertFalse(backup.safe(name.replace('a03/','a02/')))

    def test_continuity_descriptor_cannot_outlive_its_run_camera_terminal_or_prior_gain(self):
        from participant.ops import atlas_branch_source
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = 'atlas-demo0047-a03'
            prefix = 'output/atlas-branches/continuity/'
            name = prefix + run + '.json'
            path = root/name
            path.parent.mkdir(parents=True)
            folder = 'output/atlas-continuations/'+run
            slot = folder+'/rollout/checkpoints/terminal-000023/slot_terminal-000023.npz'
            gain = folder+'/end-source.json'
            parent = 'output/atlas-branches/sources/26-prefix-239.json'
            fields = {'slot_sha256':slot, 'slot_receipt_sha256':str(Path(slot).parent/'receipt.json'),
                      'source_frame_sha256':folder+'/frames/000023.jpg',
                      'terminal_record_sha256':folder+'/terminal-slot.json',
                      'source_actions_sha256':folder+'/actions.json','source_report_sha256':folder+'/report.json',
                      'source_validation_sha256':folder+'/rollout/validation.json',
                      'source_policy_sha256':folder+'/rollout/policy.hdf5','source_audit_sha256':folder+'/rollout/audit.hdf5',
                      'parent_source_sha256':parent,'verified_gain_source_sha256':gain}
            manifest = {p:dict(sha256=hashlib.sha256(p.encode()).hexdigest()) for p in fields.values()}
            selected = dict(source_run=run,slot_path='/'+slot,source_frame=fields['source_frame_sha256'][7:],
                            terminal_record=fields['terminal_record_sha256'][7:],parent_source=parent[7:],
                            verified_gain_source=gain[7:], **{field:manifest[p]['sha256'] for field,p in fields.items()})
            path.write_text(json.dumps(selected))
            manifest[name] = dict(sha256=backup.digest(path))
            ledger = root/'campaign.json'
            ledger.write_text(json.dumps(dict(lanes=[dict(branch_source=name[7:],source_identity_sha256=manifest[name]['sha256'])])))
            self.assertTrue(backup.safe(name))
            self.assertFalse(backup.safe(prefix+'atlas-demo0049-a01.json'))
            self.assertFalse(backup.safe(prefix+run+'/reviewer.json'))
            with patch.object(atlas_branch_source,'read_source',return_value=selected) as validate:
                backup.verify_recorded_sources(root,manifest,ledger)
                validate.assert_called_once_with(path)
                for member in (slot,fields['source_frame_sha256'],gain):
                    missing=dict(manifest)
                    del missing[member]
                    with self.assertRaisesRegex(ValueError,'source evidence is missing'):
                        backup.verify_recorded_sources(root,missing,ledger)
                with self.assertRaisesRegex(ValueError,'pinned identity'):
                    backup.verify_recorded_sources(root,{k:v for k,v in manifest.items() if k!=name},ledger)
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]), \
                    patch.object(backup,'verify_recorded_sources'):
                files,_=backup.snapshot({},root/'stage')
                self.assertEqual(files[name]['sha256'],manifest[name]['sha256'])

    def test_selected_recorded_terminal_is_bound_to_the_requested_number_and_real_step(self):
        folder = 'output/atlas-branches/selected/'
        for name in ('37-terminal-000009','45-terminal-000043','46-terminal-000042'):
            self.assertTrue(backup.safe(folder+name+'.json'))
        for name in ('45-terminal-000042','46-terminal-000043','47-terminal-000000','actor.log'):
            self.assertFalse(backup.safe(folder+name+'.json'))

    def test_g5_selected_terminal_allows_each_exact_donor_and_target(self):
        for donor, target, other_target in (('0079-a01','0081','0082'), ('0080-a01','0082','0081'),
                                            ('0087-a01','0089','0090'), ('0088-a02','0090','0089'),
                                            ('0089-a01','0091','0092'), ('0090-a01','0092','0091'),
                                            ('0091-a01','0093','0094'), ('0092-a01','0094','0093'),
                                            ('0091-a01','0095','0096'), ('0092-a01','0096','0095'),
                                            ('0091-a01','0097','0098'), ('0097-a01','0101','0102'),
                                            ('0098-a01','0102','0101'), ('0101-a02','0103','0104'),
                                            ('0102-a02','0104','0103')):
            with self.subTest(donor=donor, target=target):
                run=f'atlas-demo{donor}'
                donor_number, attempt=donor.split('-')
                other_donor=f'{donor_number}-a02' if attempt=='a01' else f'{donor_number}-a01'
                descriptor=f'output/atlas-branches/continuity/{run}-for-{target}-a01.json'
                receipt=f'output/atlas-continuations/{run}/operator-select-terminal-{target}-a01.json'
                for name in (descriptor, receipt):
                    self.assertTrue(backup.safe(name))
                    self.assertFalse(backup.safe(name.removesuffix('a01.json')+'a02.json'))
                    self.assertFalse(backup.safe(name.replace(target, other_target)))
                    self.assertFalse(backup.safe(name.replace(donor, other_donor)))

    def test_same_demo_terminal_and_receipt_are_allowlisted(self):
        for demo in ('0097','0098','0101','0102'):
            run=f'atlas-demo{demo}-a01'
            files=(f'output/atlas-branches/continuity/{run}-for-{demo}-a02.json',
                   f'output/atlas-continuations/{run}/operator-select-terminal-{demo}-a02.json')
            for name in files:
                self.assertTrue(backup.safe(name))
                self.assertFalse(backup.safe(name.removesuffix('a02.json')+'a03.json'))

    def test_verified_approach_archive_requires_all_hash_bound_members(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            evidence=root/backup.VERIFIED_APPROACH_DIR
            evidence.mkdir(parents=True)
            payload={}
            for name in backup.VERIFIED_APPROACH_PAYLOAD:
                path=evidence/name
                path.write_bytes(name.encode())
                payload[name]=backup.digest(path)
            manifest=root/backup.VERIFIED_APPROACH_MANIFEST
            manifest.write_text(json.dumps(dict(schema='phyrc.atlas.verified-approach.v1',run_id='atlas-demo0095-a01',
                source_run='atlas-demo0091-a01',source_slot_sha256='a'*64,files=payload)))
            report=root/backup.VERIFIED_APPROACH_REPORT
            report.parent.mkdir(parents=True)
            report.write_text(json.dumps(dict(acknowledged_steps=0,verified_approach_evidence=dict(
                source_slot_sha256='a'*64,evidence_manifest_sha256=backup.digest(manifest)))))
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]):
                files,_=backup.snapshot({},root/'stage')
            self.assertTrue(set(backup.VERIFIED_APPROACH_FILES)<=files.keys())
            self.assertFalse(backup.safe(f'{backup.VERIFIED_APPROACH_DIR}/private.json'))
            backup.verify_approach_evidence(root,files)
            del files[backup.VERIFIED_APPROACH_FILES[-1]]
            with self.assertRaisesRegex(ValueError,'evidence is missing'):
                backup.verify_approach_evidence(root,files)

    def test_full_span_audit_and_cross_run_stripe_use_only_hash_bound_native_frames(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory, names = next(iter(backup.SPAN_AUDITS.items()))
            audit = root/directory
            audit.mkdir(parents=True)
            run = audit.parent.name
            steps = backup.SPAN_CASES[run]
            original = root/'output/atlas-continuations'/run
            (original/'frames').mkdir(parents=True)
            command = [[0.0]*9,[0.0]*9]
            command[0][0]=0.12
            decision = dict(purpose='draw_elbowward',side='right_wrist')
            action = dict(zip(('start_step','action_end_step','settled_step'),steps[1:]))
            action.update(decision=decision,applied_action=command)
            (original/'actions.json').write_text(json.dumps([action]))
            (original/'report.json').write_text(json.dumps(dict(acknowledged_steps=steps[-1])))
            frames=[]
            for step in steps:
                native = original/'frames'/f'{step:06d}.jpg'
                native.write_bytes(str(step).encode())
                name=f'frame-{step:06d}.jpg'
                (audit/name).write_bytes(native.read_bytes())
                frames.append(dict(file=name,step=step,original_file=native.relative_to(root/'output').as_posix(),
                                   sha256=backup.digest(native)))
            inputs=dict(schema='phyrc-independent-full-span-wrist-audit-v1',run_id=run,registered_step=0,
                        command_boundaries=list(steps[1:]),side='right_wrist',frames=frames,official_evaluation=False,
                        simulation_started=False,user_observations_supplied=False,
                        immutable_action_sha256=hashlib.sha256((json.dumps(command,separators=(',',':'))+'\n').encode()).hexdigest())
            (audit/'inputs.json').write_text(json.dumps(inputs))
            (audit/'review.json').write_text(json.dumps(dict(inputs,status='reviewed',verdict={})))
            check=dict(run=45,steps=steps,camera='robot_1_head',input_sha256=backup.digest(audit/'inputs.json'),
                       sides={side:[dict(step=step) for step in steps] for side in ('image_left','image_right')})
            (audit/'white-stripe-check.json').write_text(json.dumps(check))
            (audit/'reviewer.log').write_text('private runtime material')
            descriptor=root/'output/atlas-continuations/atlas-demo0047-a01/end-source.json'
            descriptor.parent.mkdir()
            descriptor.write_text(json.dumps(dict(covered_white_stripes=dict(right_wrist=dict(
                ordinal=1,run_id=run,step=steps[-1],sha256=frames[-1]['sha256'])))))
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]):
                files,_=backup.snapshot({},root/'staged')
            self.assertEqual({n for n in files if n.startswith(directory)}, {f'{directory}/{name}' for name in names})
            self.assertFalse(backup.safe(f'{directory}/reviewer.log'))
            self.assertEqual(len(backup.span_evidence(root,files)),7)
            backup.verify_stripe_members(root,files)
            missing=dict(files)
            del missing['output/'+frames[-1]['original_file']]
            with self.assertRaisesRegex(ValueError,'pinned snapshot'):
                backup.verify_stripe_members(root,missing)
            (audit/'white-stripe-check.json').write_text(json.dumps(dict(check,input_sha256='0'*64)))
            with self.assertRaisesRegex(ValueError,'Full-span audit provenance'):
                backup.span_evidence(root,files)

    def test_separate_timeout_review_only_archives_original_frames_and_public_verdict(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            review = root/backup.POSTHOC_DRAW_DIR
            frames = root/'output/atlas-continuations/atlas-demo0043-a01/frames'
            review.mkdir(parents=True)
            frames.mkdir(parents=True)
            original = frames.parent
            (original/'report.json').write_text(json.dumps(dict(acknowledged_steps=16)))
            (original/'actions.json').write_text('[]')
            metadata = dict(schema='phyrc-independent-forearm-audit-v1',run_id=original.name,step_before=10,
                            step_immediate=14,step_settled=16,simulation_started=False,official_evaluation=False,
                            source_report_sha256=backup.digest(original/'report.json'),
                            actions_sha256=backup.digest(original/'actions.json'),frames=[])
            for step in (10,14,16):
                image = bytes([step])
                name = f'frame-{step:06d}.jpg'
                (review/name).write_bytes(image)
                path = frames/f'{step:06d}.jpg'
                path.write_bytes(image)
                metadata['frames'].append(dict(file=name,step=step,sha256=backup.digest(path),
                                               original_file=path.relative_to(root/'output').as_posix()))
            (review/'inputs.json').write_text(json.dumps(metadata))
            (review/'review.json').write_text(json.dumps(dict(metadata,status='reviewed')))
            (review/'actor-runtime.json').write_text('{}')
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]):
                files,_ = backup.snapshot({},root/'copy')
                self.assertEqual({n for n in files if n.startswith(backup.POSTHOC_DRAW_DIR)},
                                 {f'{backup.POSTHOC_DRAW_DIR}/{n}' for n in (
                    'inputs.json','review.json','frame-000010.jpg','frame-000014.jpg','frame-000016.jpg')})
                (review/'frame-000016.jpg').write_bytes(b'altered')
                with self.assertRaisesRegex(ValueError,'camera differs from original Atlas 43'):
                    backup.snapshot({},root/'bad')

    def test_reconstructed_donor_requires_its_own_step_zero_slot_and_keeps_prior_trial(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root/backup.RECONSTRUCTED_DIR
            def put(path, value):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode())
                return backup.digest(path)
            for attempt,status in [('attempt-01','uncertain'),('attempt-02','qualified')]:
                trial = dest/attempt
                put(trial/'report.json',dict(status=status))
                for name in ('replayed.jpg','restored.jpg','settled.jpg','prefix-frames/000248.jpg'):
                    put(trial/name,b'physical camera')
                put(trial/'prefix-actions.npy',b'replay')
                put(trial/'recipe.json',dict(source_step=9))
                put(trial/'cold/validation.json',dict(quality_passed=True))
                put(trial/'cold/policy.hdf5',b'cold policy')
                put(trial/'reviewer/private.json',dict(private=True))
            path = trial/'replay/checkpoints/reconstructed-35-end-000009/slot_reconstructed-35-end-000009.npz'
            slot_sha = put(path,b'reconstructed new physical slot')
            slot = '/'+path.relative_to(root).as_posix()
            receipt_sha = put(path.parent/'receipt.json',dict(slot_path=slot,slot_sha256=slot_sha,observation_step=0))
            donor = dict(kind='reconstructed_terminal',source_run='atlas-demo0035-a01',source_step=9,
                         historical_prefix_steps=239,suffix_steps=9,slot_observation_step=0,
                         slot_path=slot,slot_sha256=slot_sha,slot_receipt_sha256=receipt_sha)
            put(dest/'source.json',donor)
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]):
                files,_ = backup.snapshot({},root/'copy')
                self.assertEqual(files[slot[1:]]['sha256'],slot_sha)
                self.assertIn(backup.RECONSTRUCTED_DIR+'/attempt-01/settled.jpg',files)
                self.assertIn(backup.RECONSTRUCTED_DIR+'/attempt-02/cold/policy.hdf5',files)
                self.assertFalse(any('reviewer/' in name for name in files))
                donor['slot_observation_step'] = 9
                put(dest/'source.json',donor)
                with self.assertRaisesRegex(ValueError,'donor lacks its verified physical slot'):
                    backup.snapshot({},root/'bad')

    def test_terminal_slots_restore_without_promotion_or_positive_qc(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, restored, staging, remote = (base/k for k in ('original','restored','staging','remote'))
            def put(path, value):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode())
                return backup.digest(path)

            put(root/'output/atlas/campaign.json',dict(lanes=[],completed=[]))
            for run, step in [('atlas-demo0037-a01',0),('atlas-demo0038-a01',6)]:
                folder = root/'output/atlas-continuations'/run
                key = f'terminal-{step:06d}'
                checkpoint = folder/'rollout/checkpoints'/key
                slot = checkpoint/f'slot_{key}.npz'
                tick = 3.5 + 0.05 * step
                slot_sha = put(slot,b'physical held slot')
                source = 'atlas-demo0026-a01'
                receipt = dict(schema='phyrc-held-checkpoint-v1',run_id=run,source_group=source,key=key,
                               slot_path='/'+slot.relative_to(root).as_posix(),slot_sha256=slot_sha,
                               observation_step=step,episode_tick=step*12,slot_bytes=slot.stat().st_size,
                               simulation_time_s=tick,world_time_s=tick)
                receipt_sha = put(checkpoint/'receipt.json',receipt)
                frame_sha = put(folder/'frames'/f'{step:06d}.jpg',b'camera')
                terminal = dict(schema='phyrc-atlas-terminal-slot-v1',run_id=run,source_group=source,
                                saved=True,step=step,sha256=slot_sha,slot_path=slot.relative_to(root/'output').as_posix(),
                                receipt_sha256=receipt_sha,frame_sha256=frame_sha,simulation_time_s=tick,
                                physically_verified_end=False)
                put(folder/'terminal-slot.json',terminal)
                put(folder/'report.json',dict(status='uncertain',capture_qc=False,finished_utc='end',
                    acknowledged_steps=step,terminal_slot=dict(saved=True,step=step,sha256=slot_sha)))
            with patch.object(backup,'ROOT',root), patch.object(backup,'source_names',return_value=[]):
                files,ops = backup.snapshot({},staging)
            for op in ops:
                put(remote/op.path_in_repo,Path(op.path_or_fileobj).read_bytes())
            manifest = remote/'snapshot.json'
            manifest_sha = put(manifest,dict(schema='phyrc-atlas-snapshot-v1',base_commit=backup.BASE,files=files))
            work = restored/'output/atlas-backup'
            work.mkdir(parents=True)
            state = dict(revision='test',manifest_sha256=manifest_sha)
            with patch.multiple(backup,ROOT=restored,WORK=work), patch.object(backup,'private_info',
                    return_value=SimpleNamespace(sha='test')), patch.object(backup,'download',side_effect=lambda n,r:remote/n):
                backup.restore('test',keep_checkout_source=True)
            with patch.multiple(clean,ROOT=restored,OUT=restored/'output',ATLAS=restored/'output/atlas',
                                MANIFEST=manifest,CAPTURE_HASHES=base/'hashes.json'),patch.object(clean,'git_head',return_value='test'):
                clean.record_capture_hashes(backup,state)
                self.assertEqual(clean.verify(state,full=True)['terminal_slots'],2)
                put(restored/slot.relative_to(root),b'corrupt')
                with self.assertRaisesRegex(ValueError,'Terminal slot evidence differs'):
                    clean.verify(state)
            terminal['run_id'] = 'atlas-demo0099-a01'
            put(folder/'terminal-slot.json',terminal)
            with patch.object(backup,'ROOT',root),patch.object(backup,'source_names',return_value=[]):
                with self.assertRaisesRegex(ValueError,'Invalid terminal slot record'):
                    backup.snapshot({},base/'invalid')

    def test_restored_prefix_clock_and_digest_are_independent_of_new_qc(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root/'output'
            rid = 'atlas-demo0033-a01'
            folder = out/'atlas-continuations'/rid
            policy = folder/'rollout/policy.hdf5'
            policy.parent.mkdir(parents=True)
            with h5py.File(policy,'w') as h:
                h.create_dataset('data/demo_0/actions',shape=(2,18))
            with h5py.File(folder/'rollout/audit.hdf5','w'):
                pass
            (folder/'frames').mkdir()
            for step in (0,2):
                (folder/'frames'/f'{step:06d}.jpg').write_bytes(b'frame')
            prefix = np.zeros((239,2,9),dtype='float32')
            np.save(folder/'prefix-actions.npy',prefix)
            (folder/'prefix-frames').mkdir()
            (folder/'prefix-frames/000239.jpg').write_bytes(b'replay boundary')
            (folder/'prefix-progress.json').write_text(json.dumps(dict(step=239,target=239,
                                                                       frame='prefix-frames/000239.jpg')))
            parent = out/'atlas-branches/sources/26-prefix-239.json'
            parent.parent.mkdir(parents=True)
            donor = dict(schema='phyrc-atlas-branch-source-v1',kind='seed_prefix',source_run='atlas-demo0026-a01',
                         source_gate='carried_to_hands',source_step=239,prefix_steps=239,
                         prefix_action_sha256=hashlib.sha256(prefix.tobytes()).hexdigest())
            parent.write_text(json.dumps(donor))
            report = dict(fresh_evaluation=False,capture_qc=True,acknowledged_steps=2,finished_utc='closed',
                          parent_report=parent.relative_to(out).as_posix(),parent_report_sha256=backup.digest(parent),
                          source_kind='seed_prefix',source_run=donor['source_run'],source_gate=donor['source_gate'],
                          checkpoint_step=239,prefix_steps=239)
            (folder/'report.json').write_text(json.dumps(report))
            (folder/'rollout/validation.json').write_text(json.dumps(dict(quality_passed=True,
                                                    validated_transitions=2,total_transitions=2)))
            files = {f.relative_to(root).as_posix():{'sha256':backup.digest(f)}
                     for f in out.rglob('*') if f.is_file()}
            with patch.multiple(clean,ROOT=root,OUT=out), patch(
                    'participant.ops.atlas_branch_source.read_source',return_value=donor):
                clean.verify_continuation(dict(run_id=rid,step=2),files)
                prefix[0,0,0] = 1
                np.save(folder/'prefix-actions.npy',prefix)
                with self.assertRaisesRegex(ValueError,'Branch replay prefix differs'):
                    clean.verify_continuation(dict(run_id=rid,step=2),files)

    def test_branch_snapshot_includes_exact_donor_and_separate_prefix_and_final_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def put(name, value):
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
                return backup.digest(path)

            donor = {'slot_path':'/'+backup.ORIGINAL_SLOT, 'source_step':203,
                     'slot_sha256':put(backup.ORIGINAL_SLOT,b'original'),
                     'slot_receipt_sha256':put(backup.ORIGINAL_RECEIPT,{'observation_step':203})}
            descriptors = ('output/atlas-branches/sources/26-slot-203.json',
                           'output/atlas-branches/sources/26-prefix-239.json',
                           'output/atlas-branches/campaign-before-g3.json')
            for name in descriptors:
                put(name,donor)
            branch = 'output/atlas-continuations/atlas-demo0033-a01/'
            paths = ['prefix-progress.json','prefix-actions.npy','prefix-frames/000239.jpg',
                     'end-source.json','end-validation.json','end-validation/restored.jpg',
                     'end-validation/settled.jpg','rollout/checkpoints/branch-end-000008/receipt.json',
                     'rollout/checkpoints/branch-end-000008/slot_branch-end-000008.npz']
            paths.extend(f'end-validation/hold-{step:02d}.jpg' for step in range(1,10))
            paths.extend(['milestone-reviews/000003/end-validation.json',
                          'milestone-reviews/000003/end-validation/restored.jpg',
                          'milestone-reviews/000003/end-validation/settled.jpg',
                          'milestone-reviews/000003/end-validation/hold-03.jpg',
                          'rollout/checkpoints/branch-end-000003/receipt.json',
                          'rollout/checkpoints/branch-end-000003/slot_branch-end-000003.npz'])
            for item in paths + ['end-validation/reviewer.json','end-validation/hold-00.jpg',
                                 'end-validation/hold-10.jpg','prefix-frames/actor.jpg',
                                 'milestone-reviews/000003/end-validation/probe/policy.hdf5',
                                 'milestone-reviews/000003/end-validation/hold-10.jpg',
                                 'rollout/checkpoints/branch-end-000008/slot_branch-end-000009.npz']:
                put(branch+item,{} if item.endswith('.json') else b'evidence')
            end_slot = branch+'rollout/checkpoints/branch-end-000008/slot_branch-end-000008.npz'
            put(branch+'rollout/checkpoints/branch-end-000008/receipt.json',
                dict(slot_path='/'+end_slot, slot_sha256=backup.digest(root/end_slot)))
            earlier_slot = branch+'rollout/checkpoints/branch-end-000003/slot_branch-end-000003.npz'
            put(branch+'rollout/checkpoints/branch-end-000003/receipt.json',
                dict(slot_path='/'+earlier_slot, slot_sha256=backup.digest(root/earlier_slot)))
            with patch.object(backup, 'ROOT',root), patch.object(backup,'source_names',return_value=[]):
                files, _ = backup.snapshot({},root/'copy')
                self.assertEqual(set(files), {backup.ORIGINAL_SLOT,backup.ORIGINAL_RECEIPT,*descriptors,
                                              *(branch+item for item in paths)})
                put(backup.ORIGINAL_SLOT,b'changed')
                with self.assertRaisesRegex(ValueError,'Original Atlas 26 source digest differs'):
                    backup.snapshot({},root/'new-copy')

    def test_live_candidate_snapshot_checks_its_own_slot_and_receipt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rid = 'atlas-demo0030-a01'
            for kind in ('operator-traces', 'atlas-continuations'):
                index = root/'output'/kind/rid/'wrist-candidates.json'
                index.parent.mkdir(parents=True)
                capture = root/'output/collections'/rid if kind == 'operator-traces' else index.parent/'rollout'
                folder = capture/'checkpoints/candidate-wrist-000004'
                folder.mkdir(parents=True)
                slot = folder/'slot_candidate-wrist-000004.npz'
                slot.write_bytes(b'candidate')
                receipt = folder/'receipt.json'
                receipt.write_text('{}')
                entry = dict(status='saved', step=4, slot_path='/'+slot.relative_to(root).as_posix(),
                             slot_sha256=backup.digest(slot), slot_receipt_sha256=backup.digest(receipt))
                index.write_text(json.dumps(dict(schema='phyrc-atlas-wrist-candidates-v1', run_id=rid,
                                                 candidates={'000004': entry})))
            with patch.object(backup, 'ROOT', root), patch.object(backup, 'source_names', return_value=[]):
                files, _ = backup.snapshot({}, root/'copy')
                self.assertEqual(len([p for p in files if 'candidate' in p]), 6)
                slot.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'Candidate checkpoint hash differs'):
                    backup.snapshot({}, root/'bad-copy')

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
            self.assertEqual(earned_parent(out, report),'atlas-demo0030-a01 12전이')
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
            self.assertIn('G2-030',line)
            self.assertIn(f'부모 {step}전이',line)
            if origin == backup.PILOT2_RUN:
                self.assertIn('G1 Pilot 2',line)
            self.assertIn('신규 0스텝 화면 확인 | 2 |',line)
            self.assertIn('QC 통과 · 공식 채점 제외',line)
            self.assertNotIn('/50',line)
