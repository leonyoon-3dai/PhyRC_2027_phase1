import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import h5py
import numpy as np

from participant.collection import checkpoint
from participant.ops import atlas_branch_source as sources, atlas_recorded_terminal as recorded


class RecordedTerminal(unittest.TestCase):
    def test_same_lane_continuity_requires_a_true_closed_terminal_and_preserves_only_verified_minima(self):
        self.check_continuity(operator=False)

    def test_operator_exact_terminal_below_minimum_requires_request_single_real_action_and_child_recheck(self):
        self.check_continuity(operator=True)

    def check_continuity(self,operator):
        for n,lane in ((47,'left'),(48,'right')):
            with self.subTest(lane=lane),TemporaryDirectory() as tmp:
                out=Path(tmp);run=f'atlas-demo{n:04d}-a04';step=12 if operator else 72;clock=4.
                folder=out/'atlas-continuations'/run;roll=folder/'rollout'
                def put(p,value):
                    p.parent.mkdir(parents=True,exist_ok=True)
                    p.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode())
                    return checkpoint.sha256(p)
                parent=recorded.SELECTION_PATHS[n-2];parent_data=dict(source_gate='carried_to_hands',source_step=43,
                    source_run=f'atlas-demo{n-2:04d}-a01',slot_sha256='b'*64,wrist_levels=dict.fromkeys(recorded.forearm.SIDES,0))
                parent_sha=put(out/parent,parent_data)
                key=f'terminal-{step:06d}';slot=roll/'checkpoints'/key/f'slot_{key}.npz'
                slot_sha=put(slot,b'actual final topology in fixture')
                receipt_sha=put(slot.parent/'receipt.json',dict(schema='phyrc-held-checkpoint-v1',key=key,
                    run_id=run,source_group=sources.ORIGIN,observation_step=step,episode_tick=step*12,
                    simulation_time_s=clock,world_time_s=clock,slot_path='/output/'+slot.relative_to(out).as_posix(),
                    slot_sha256=slot_sha,slot_bytes=slot.stat().st_size,source_files_sha256={
                        name:checkpoint.sha256(checkpoint.ROOT/name) for name in checkpoint.SOURCE_FILES}))
                frame=folder/'frames'/f'{step:06d}.jpg';frame_sha=put(frame,b'actual final cameras')
                terminal=dict(saved=True,step=step,sha256=slot_sha)
                put(folder/'terminal-slot.json',dict(terminal,schema='phyrc-atlas-terminal-slot-v1',run_id=run,
                    simulation_time_s=clock,source_group=sources.ORIGIN,physically_verified_end=False,
                    slot_path=slot.relative_to(out).as_posix(),frame_sha256=frame_sha,receipt_sha256=receipt_sha))
                views=['robot_0_head','robot_1_head']; levels=dict.fromkeys(recorded.forearm.SIDES,0)
                edge=dict(views=views,evidence='both supports independently observed',both_pads_support=True,
                          opposite_stable=True,neck_clear=True,tension_lost=False,retained_after_settle=True)
                review=dict(views=views,verified_support=True,contact_issue='stable',source_anchor_lost=False,
                    wrist_levels=dict(left_wrist=1,right_wrist=0),garment_entry_levels=levels,
                    forearm_positions=dict(left_wrist=.1,right_wrist=0.),forearm_evidence={s:edge for s in levels},
                    start_step=step-6,action_end_step=step-2,settled_step=step,draw_side='left_wrist')
                native=np.zeros((step,18))
                actions=[]
                for start in range(0,step,6):
                    native[start:start+4,4]=.08
                    actions.append(dict(start_step=start,action_end_step=start+4,settled_step=start+6,
                        applied_action=native[start].reshape(2,9).tolist(),decision=dict(purpose='draw_elbowward')))
                actions[-1]['independent_review']=review
                actions.append(dict(decision=dict(purpose='draw_elbowward'),held_without_motion='rejected proposal at boundary'))
                actions_sha=put(folder/'actions.json',actions)
                with h5py.File(roll/'policy.hdf5','w') as h:
                    e=h.create_group('data/demo_0');e['actions']=native;obs=e.create_group('next_obs')
                    obs['simulation_time_s']=np.full((step,1),clock)
                    for k in recorded.practice.POSE_FIELDS:
                        obs[k]=np.ones((step,2,1 if k=='gripper_close_command' else 7))
                audit_sha=put(roll/'audit.hdf5',b'audit')
                counts=dict(active_draw_transitions=step*2//3,draw_settle_transitions=step//3,draw_window_transitions=step)
                qc=dict(quality_passed=True,validated_transitions=step,total_transitions=step,draw_window=counts,
                    sha256={'policy.hdf5':checkpoint.sha256(roll/'policy.hdf5'),'audit.hdf5':audit_sha})
                put(roll/'validation.json',qc)
                report=dict(schema='phyrc-atlas-paired-branch-v1',branch_lane=lane,source_group=sources.ORIGIN,
                    run_id=run,finished_utc='closed',physical_started=True,capture_qc=True,actions_sha256=actions_sha,
                    acknowledged_steps=step,acknowledged_simulation_time_s=clock,terminal_slot=terminal,
                    source_slot_sha256=parent_data['slot_sha256'],source_run=parent_data['source_run'],
                    source_step=parent_data['source_step'],source_gate=parent_data['source_gate'],
                    source_identity_sha256=parent_sha,parent_source=parent.as_posix(),parent_source_sha256=parent_sha,
                    last_review=review,status='visual_plateau',closure_reason='independent_visual_plateau',
                    closure_evidence='same edge remained stationary',draw_summary=counts,
                    plan_hold=dict(step=step,outcome='plateau',status='released',frame_sha256=frame_sha,
                                   evidence='same edge remained stationary'))
                put(folder/'report.json',report)
                original=sources.read_source
                with patch.object(recorded.practice,'OUT',out),patch.object(sources,'read_source',
                        side_effect=lambda path:parent_data if path==out/parent else original(path)):
                    if operator:
                        path=folder/recorded.OPERATOR_CLOSE
                        request=dict(schema='phyrc-atlas-operator-close-v1',request_id='0123456789abcdef'*2,
                            run_id=run,request_step=step-6,max_additional_actions=1,status='requested',
                            requested_utc='2026-12-01T00:00:00+00:00')
                        put(path,request)
                        self.assertEqual(recorded.operator_close_request(folder),request)
                        # Last physical ACK survived the stop, while the independent read of that frame did not.
                        del actions[-2]['independent_review']
                        report.update(status='stopped_by_window',closure_reason=None,plan_hold={},
                            last_review=dict(review,settled_step=step-6),actions_sha256=put(folder/'actions.json',actions))
                        put(folder/'report.json',report)
                        with self.assertRaisesRegex(ValueError,'does not match'): recorded.freeze_lane_terminal(out,run)
                        ack=dict(request,status='acknowledged',target_step=step,action_start_step=step-6,
                                 action_end_step=step-2,frame_sha256=frame_sha,acknowledged_utc='2026-12-01T00:01:00+00:00')
                        for bad in (dict(frame_sha256='0'*64),dict(run_id='another-run'),
                                    dict(request_step=0,action_start_step=0),dict(no_safe_final_action=True),
                                    dict(action_end_step=step-1),dict(acknowledged_utc='2026-11-01T00:01:00+00:00')):
                            put(path,dict(ack,**bad))
                            with self.assertRaises(ValueError): recorded.freeze_lane_terminal(out,run)
                        put(path,dict(ack,request_step=step,action_start_step=step,action_end_step=step,no_safe_final_action=True))
                        idem=recorded._continuity_evidence(out,run)
                        self.assertEqual(idem['source_step'],step)
                        put(path,ack)
                        put(folder/'report.json',dict(report,plan_hold=dict(step=step,outcome='blocked')))
                        with self.assertRaisesRegex(ValueError,'hazard'): recorded.freeze_lane_terminal(out,run)
                        put(folder/'report.json',report)
                        command=actions[-2]['applied_action'][0][4]
                        actions[-2]['applied_action'][0][4]=command*2
                        put(folder/'report.json',dict(report,actions_sha256=put(folder/'actions.json',actions)))
                        with self.assertRaisesRegex(ValueError,'HDF5'): recorded.freeze_lane_terminal(out,run)
                        actions[-2]['applied_action'][0][4]=command
                        report['actions_sha256']=put(folder/'actions.json',actions)
                        put(folder/'report.json',report)
                        selected=recorded.freeze_lane_terminal(out,run)
                        data=original(selected)
                        self.assertEqual(data['operator_request_sha256'],checkpoint.sha256(path))
                        self.assertTrue(data['operator_selected'] and data['recheck_terminal_support'] and data['post_action_review_pending'])
                        self.assertEqual((data['slot_sha256'],data['reference_review'],data['source_step']),(slot_sha,{},step))
                        self.assertEqual((data['wrist_levels'],data['covered_white_stripes'],data['physically_verified_end']),(levels,{},False))
                        continue
                    for change in (dict(status='error'),dict(acknowledged_steps=0),dict(branch_lane='opposite'),
                            dict(closure_reason='independent_no_safe_path'),dict(source_slot_sha256='other'),
                            dict(plan_hold=dict(report['plan_hold'],frame_sha256='other'))):
                        put(folder/'report.json',dict(report,**change))
                        with self.assertRaises(ValueError): recorded.freeze_lane_terminal(out,run)
                    put(folder/'report.json',report)
                    gain_path=folder/'end-source.json'
                    gained=dict(parent_data,kind='verified_end',source_run=run,source_step=step-6,
                        source_frame_sha256='a'*64,source_gate='carried_to_hands',parent_source=parent.as_posix(),
                        parent_source_sha256=parent_sha,wrist_levels=review['wrist_levels'],forearm_positions=review['forearm_positions'])
                    put(folder/'report.json',dict(report,verified_end_source=gain_path.relative_to(out).as_posix(),
                        verified_end_source_sha256=put(gain_path,gained)))
                    with patch.object(sources,'read_source',side_effect=lambda path:gained if path==gain_path else parent_data):
                        retained=recorded._continuity_evidence(out,run)
                        self.assertEqual((retained['wrist_levels'],retained['forearm_positions']),
                                         (review['wrist_levels'],review['forearm_positions']))
                        gained['forearm_positions']=dict(left_wrist=.3,right_wrist=0.)
                        with self.assertRaisesRegex(ValueError,'verified donor relationship'):
                            recorded._continuity_evidence(out,run)
                    put(folder/'report.json',report)
                    path=recorded.freeze_lane_terminal(out,run)
                    self.assertEqual(path,out/recorded.CONTINUITY_DIR/(run+'.json'))
                    restored=original(path)
                    self.assertFalse(restored['operator_selected'] or restored['physically_verified_end'])
                    self.assertTrue(restored['terminal_continuity'] and restored['recheck_terminal_support'])
                    self.assertEqual((restored['wrist_levels'],restored['forearm_positions']),(levels,recorded.forearm.EMPTY))
                    self.assertEqual(recorded.freeze_lane_terminal(out,run).read_bytes(),path.read_bytes())
                    put(frame,b'different camera')
                    with self.assertRaisesRegex(ValueError,'receipt, clock or camera'): original(path)

    def test_only_the_selected_original_slot_matches_its_final_validated_policy_and_review(self):
        for number in (37,45,46):
            with self.subTest(number=number):
                self.check_selected(number)

    def check_selected(self,number):
        extended=number in recorded.PAIRED_SELECTIONS
        run=f'atlas-demo{number:04d}-a01'
        step=recorded.PAIRED_SELECTIONS[number][0] if extended else 9
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'output'
            folder = out/'atlas-continuations'/run
            capture = folder/'rollout'
            key = f'terminal-{step:06d}'
            slot = capture/'checkpoints'/key/f'slot_{key}.npz'
            def put(path, data):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data if isinstance(data,bytes) else json.dumps(data).encode())
                return checkpoint.sha256(path)

            slot_hash = put(slot,b'physical terminal')
            clock = 13.925
            source_group = sources.ORIGIN
            receipt_sha = put(slot.parent/'receipt.json',dict(schema='phyrc-held-checkpoint-v1',key=key,
                run_id=run,source_group=source_group,observation_step=step,episode_tick=12*step,simulation_time_s=clock,
                world_time_s=clock,slot_path='/output/'+slot.relative_to(out).as_posix(),slot_sha256=slot_hash,
                slot_bytes=slot.stat().st_size,source_files_sha256={name:checkpoint.sha256(checkpoint.ROOT/name)
                                                               for name in checkpoint.SOURCE_FILES}))
            frame_sha = put(folder/'frames'/f'{step:06d}.jpg',b'final original camera')
            claim = dict(saved=True,step=step,sha256=slot_hash)
            put(folder/'terminal-slot.json',dict(**claim,schema='phyrc-atlas-terminal-slot-v1',run_id=run,
                source_group=source_group,simulation_time_s=clock,physically_verified_end=False,
                slot_path=slot.relative_to(out).as_posix(),frame_sha256=frame_sha,receipt_sha256=receipt_sha))
            parent = recorded.PAIRED_SELECTIONS[number][2] if extended else 'atlas-branches/sources/26-prefix-239.json'
            parent_hash = put(out/parent,{})
            report = dict(finished_utc='closed',capture_qc=True,status='budget_exhausted' if extended else 'uncertain',run_id=run,
                acknowledged_steps=step,acknowledged_simulation_time_s=clock,terminal_slot=claim,
                parent_source=parent,parent_source_sha256=parent_hash,start_gate='carried_to_hands',
                last_review=dict(settled_step=step,verified_support=True,wrist_levels=dict(left_wrist=0,right_wrist=0)))
            native=np.zeros((step,18))
            if extended:
                views=['robot_0_head','robot_1_head']
                edge=dict(views=views,evidence='opposite supported hem retained in both views',both_pads_support=True,
                          opposite_stable=True,neck_clear=True,tension_lost=False,retained_after_settle=True)
                report['last_review'].update(views=views,forearm_evidence={s:dict(edge) for s in recorded.forearm.SIDES},
                    start_step=step-4,action_end_step=step-2,source_anchor_lost=False,contact_issue='stable')
                native[step-4:step-2,4]=-.08
                action=dict(start_step=step-4,action_end_step=step-2,settled_step=step,
                    decision=dict(purpose='draw_elbowward'),applied_action=native[step-4].reshape(2,9).tolist(),
                    independent_review=report['last_review'])
                report.update(physical_started=True,closure_reason='draw_window_without_further_progress',
                    source_group=source_group,source_identity_sha256=parent_hash,actions_sha256=put(folder/'actions.json',[action]))
            put(folder/'report.json',report)
            policy = capture/'policy.hdf5'
            with h5py.File(policy,'w') as h:
                episode = h.create_group('data/demo_0')
                episode['actions'] = native
                obs = episode.create_group('next_obs')
                obs['simulation_time_s'] = np.full((step,1),clock)
                for name in recorded.practice.POSE_FIELDS:
                    obs[name] = np.ones((step,2,1 if name=='gripper_close_command' else 7))
            audit_sha = put(capture/'audit.hdf5',b'audit')
            put(capture/'validation.json',dict(quality_passed=True,validated_transitions=step,total_transitions=step,
                sha256={'policy.hdf5':checkpoint.sha256(policy),'audit.hdf5':audit_sha}))
            with (patch.object(recorded.practice,'OUT',out),patch.object(recorded,'SLOT_SHA256',slot_hash),
                  patch.dict(recorded.PAIRED_SELECTIONS, {number:(step,slot_hash,parent,parent_hash)} if extended else {})):
                path = recorded.create_source(number)
                self.assertEqual(path.stat().st_mode & 0o777,0o440)
                data = sources.read_source(path)
                self.assertEqual((data['kind'],data['source_step'],data['slot_observation_step']),
                                 ('recorded_terminal',step,step))
                self.assertFalse(data['physically_verified_end'])
                self.assertEqual(recorded.create_source(number).read_bytes(),path.read_bytes())
                with self.assertRaisesRegex(ValueError,'descriptor differs'):
                    recorded.validate(path,dict(data,source_gate='one_wrist'))
                if extended:
                    self.assertTrue(data['recheck_terminal_support'])
                    self.assertTrue(recorded.supported_boundary(report['last_review'],[True,True]))
                    self.assertFalse(recorded.supported_boundary(report['last_review'],[True,False]))
                    report['last_review']['forearm_evidence']['left_wrist']['neck_clear']=False
                    put(folder/'report.json',report)
                    with self.assertRaisesRegex(ValueError,'intact'):
                        sources.read_source(path)
                    report['last_review']['forearm_evidence']['left_wrist']['neck_clear']=True
                report['last_review']['wrist_levels']['left_wrist'] = 3
                put(folder/'report.json',report)
                with self.assertRaisesRegex(ValueError,'settled review'):
                    sources.read_source(path)
