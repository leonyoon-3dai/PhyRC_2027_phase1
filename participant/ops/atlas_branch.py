"""Two independent unscored dressing branches with a common, physically checked handoff format."""
import os
from pathlib import Path
import threading
import time

import numpy as np

from participant.collection import atlas_wrist_micro as micro, atlas_wrist_candidates as candidates, named_actions
from participant.collection.atlas import CAMERAS,GATES
from participant.collection.checkpoint import sha256,verify_checkpoint
from participant.collection.continuation import load_replay_prefix
from participant.collection.validate_capture import validate_capture
from participant.ops import atlas_branch_source as sources, atlas_gate_practice as gates, atlas_restore_practice as practice

METHODS={
    'trace_cuff_edge':'Trace the currently clearest actual sleeve opening to its shoulder and the matching fingertips. Select the more accessible side and use the smallest straight insertion with the other support parked.',
    'slacken_then_insert':'Start by inspecting tension on both sides. Protect the loaded side; allow a single small change on the less taut edge if its true cuff is identified and its clearance is supported, then guide the matching fingertips.',
    'protect_seated_side':'Keep the highest confirmed cuff contact stationary. Approach the opposite visible sleeve opening with a single working pad and stop to verify the held side after each increment.',
}
STAGES=('carried_to_hands','one_wrist','both_wrists','one_elbow','both_elbows','collar_at_crown','neck_through',
        'one_shoulder','both_shoulders',gates.DRESSED)


def observed_actions(items):
    """Summarize only commands actually dispatched and independently reviewed at a settled boundary."""
    seen=[]
    for item in items:
        review=item.get('independent_review') or {}
        if ('applied_action' not in item or len(set(review.get('views',())) & set(CAMERAS))<2
                or review.get('settled_step')!=item.get('settled_step') or not review.get('evidence')):
            continue
        action=np.asarray(item['applied_action'])
        movement=[dict(robot=int(i),axis=named_actions.CHANNELS[j],amount=round(float(action[i,j]),3))
                  for i,j in zip(*np.nonzero(action))]
        seen.append(dict(start=item['start_step'],settled=item['settled_step'],steps=item['action_end_step']-item['start_step'],
                         purpose=item['decision'].get('purpose'),side=item['decision'].get('side'),movement=movement,
                         views=review['views'],levels=review.get('wrist_levels'),issue=review.get('contact_issue'),
                         gain=review.get('physical_gain'),evidence=review['evidence'][:500]))
    return seen


def prior_trials(identity,current_run):
    files=[]
    for path in (practice.OUT/'atlas-continuations').glob('atlas-demo*-a*/report.json'):
        report=practice.read(path)
        if (not report.get('branch_source') or path.parent.name==current_run or not report.get('finished_utc')
                or report.get('source_identity_sha256')!=identity or not report.get('capture_qc')
                or not report.get('acknowledged_steps')):
            continue
        files.append((report['finished_utc'],path,report))
    history=[]
    for _,path,report in sorted(files,key=lambda entry:entry[0],reverse=True):
        trajectory=path.parent/'actions.json'
        if not trajectory.is_file() or sha256(trajectory)!=report.get('actions_sha256'):
            continue
        summary=observed_actions(practice.read(trajectory))
        if summary:
            history.append(dict(run=report['run_id'],method=report['method'],report=path.relative_to(practice.OUT).as_posix(),
                                report_sha256=sha256(path),actions_sha256=report['actions_sha256'],tests=summary[-3:]))
        if len(history)==3:
            break
    return history


def forbid_repeated_reveal(action,decision,cue,previous):
    if decision['purpose']!='recover' or cue.get('contact_issue')!='occluded_lip' or cue.get('safe_next_sides'):
        return
    moving,channels=np.nonzero(action)
    if len(moving)!=1:
        return
    i,j=moving[0],channels[0]
    amount=float(action[i,j])
    for earlier in previous:
        if (earlier['purpose']!='recover' or earlier['side']!=decision['side'] or earlier['gain'] is not False
                or earlier['issue']!='occluded_lip' or earlier['levels']!=cue.get('wrist_levels')
                or len(earlier['movement'])!=1):
            continue
        old=earlier['movement'][0]
        if (old['robot']==i and old['axis']==named_actions.CHANNELS[j] and amount*old['amount']>0
                and abs(amount)<2*abs(old['amount'])-1e-6):
            raise ValueError('That same working pad, axis and direction left the same cuff lip occluded. '
                             'Identify another supported, one-axis sightline from the current views: a small '
                             'retraction or lateral unloading may reveal the far lip. Keep the anchor fixed and '
                             'never push into the yellow hem. Stop if the current views justify no changed test.')


def effective_gate(stage,levels):
    if min(levels.values())>=3:
        return STAGES[max(STAGES.index(stage),2)]
    if max(levels.values())>=3:
        return STAGES[max(STAGES.index(stage),1)]
    return stage


def preserves(before,after):
    return all(after[s]>=v for s,v in before.items())


def check_views(folder,images,stage,target,context):
    views={'type':'array','items':{'type':'string','enum':list(CAMERAS)}}
    flag={'type':'boolean'}
    proof={'level':{'type':'integer','minimum':0,'maximum':3},'correct_sleeve':flag,'two_lips':flag,
           'fingertip_contacts_rim':flag,'retained_after_settle':flag,
           'tip_between_lips':flag,'encircles_wrist':flag,'trace':{'type':'string'},'views':views,
           'opening':{'type':'string','enum':['A','B','unknown']}}
    side={'type':'object','additionalProperties':False,'properties':proof,'required':list(proof)}
    fields={'views':views,'evidence':{'type':'string'},'source_support':flag,'target_attained':flag,
            'physical_gain':flag,'left_wrist':side,'right_wrist':side,
            **micro.CUE_FIELDS,**candidates.FIELDS}
    goal=GATES.get(target,gates.DRESSED_CRITERION)
    task=(context+' Compare all public five-view panels in order. Source criterion: '+GATES.get(stage,stage)+
          '. Current target: '+goal+'. Independently trace each wearer forearm and fingertip and its own garment '
          'sleeve from that shoulder to BOTH lips of that true opening. The large yellow hem is insufficient. '
          'At the last settled panel assign 0 unproven; 1 sustained physical fingertip CONTACT with a traced true '
          'cuff rim, 2 fingertip visibly BETWEEN both lips, or 3 same cuff fully ENCIRCLES the wrist with the hand '
          'through its anatomically correct sleeve. Two actual named views must support each level. Use A/B for '
          'distinct holes. For a verification comparison report only the minimum level consistently visible across '
          'all indicated verification panels. For an action trial mark physical_gain only when a real improvement '
          'from before to settled is visible, not a change of camera or cloth projected on the body. source_support '
          'requires the retained starting support or a directly verified replacement through the corresponding '
          'body contact, target_attained requires the complete target in at least two views. Explain in Korean. '+
          micro.REVIEW_PROMPT+candidates.GUIDE)
    actor=practice.make_actor(folder)
    try:
        r=actor.invoke(task,images,{'type':'object','additionalProperties':False,'properties':fields,'required':list(fields)})['decision']
    finally:
        actor.close()
    named=set(r['views'])
    if not named <= set(CAMERAS) or not r['evidence'].strip():
        raise ValueError('Invalid independent branch review')
    levels={}
    for name in micro.SIDES:
        p=r[name]; v=set(p['views'])
        visible=(len(v)>=2 and v<=named and p['correct_sleeve'] and p['two_lips'] and p['retained_after_settle']
                 and p['trace'].strip() and p['opening'] in ('A','B'))
        max_level=3 if p['encircles_wrist'] and p['tip_between_lips'] else 2 if p['tip_between_lips'] else int(p['fingertip_contacts_rim'])
        levels[name]=min(p['level'],max_level) if visible else 0
    if all(levels.values()) and r['left_wrist']['opening']==r['right_wrist']['opening']:
        levels=dict.fromkeys(micro.SIDES,0)
    r.update(wrist_levels=levels,seated_wrists=[s for s,v in levels.items() if v==3],
             safe_next_sides=[s for s in r['safe_next_sides'] if levels.get(s,3)<3] if len(named)>=2 else [])
    r['verified_support']=bool(len(named)>=2 and r['source_support'] and r['contact_issue'] not in ('slipped_wrist','unsafe'))
    return r


def interval(folder,source,report,decision,start,immediate,settled,action,displacement):
    frames=folder/'frames'
    target=report['target']
    steps=[start,immediate,settled] if target!=gates.DRESSED else [start,*range(immediate,settled+1)]
    r=check_views(folder/f'branch-review-{settled:06d}',[frames/f'{n:06d}.jpg' for n in steps],report['source_gate'],target,
                  'Action trial: before the physical command, immediately after, and after neutral settling. '
                  'Prospective prediction (verify independently): '+decision['prediction'])
    levels=r['wrist_levels']; baseline=report['start_levels']
    intact=preserves(baseline,levels) and r['verified_support']
    moved=bool(np.any(action[:,:8]) and any(np.max(np.abs(value))>=.0002 for value in displacement.values()))
    progress=intact and moved and r['physical_gain'] and (any(levels[s]>baseline[s] for s in micro.SIDES)
        or (target not in micro.TARGETS and r['target_attained']))
    stage=effective_gate(report['source_gate'],levels)
    if target not in micro.TARGETS and r['target_attained'] and intact:
        stage=target
    r.update(gate=target,verdict='retained' if progress and STAGES.index(stage)>=STAGES.index(target) else 'uncertain',
             earned_gate=stage,branch_advance=bool(progress),source_anchor_lost=not preserves(baseline,levels)
             and r['contact_issue']=='slipped_wrist',start_step=start,action_end_step=immediate,settled_step=settled,
             wrist_side_status={s:'seated' if v==3 else 'unconfirmed' for s,v in levels.items()})
    return r


def verify_end(folder,report,source,descriptor,lane):
    end=report['acquired_checkpoint']
    slot=practice.OUT/Path(end['slot_path']).relative_to('/output')
    if verify_checkpoint(slot,source_group=source['source_group'])!=end:
        raise ValueError('New physical end slot differs from its capture')
    dest=folder/'end-validation'
    dest.mkdir(exist_ok=True)
    stage=report['last_review']['earned_gate']
    levels=report['last_review']['wrist_levels']
    frames=[folder/'frames'/f'{end["observation_step"]:06d}.jpg']
    practice.check_window()
    with practice.simulation(dest,'probe',source['source_group'],5,('--initial-slot',end['slot_path'])) as (sim,obs):
        practice.panel(dest,'restored.jpg',obs,0)
        drift=practice.pose_change(report['acquired_public_pose'],obs)
        result=sim.dispatch('act',dict(action=np.zeros((2,9)).tolist(),steps=2))
        if sim.observation_step!=2 or not result.get('active'):
            raise RuntimeError('New end validation settle was not acknowledged')
        practice.panel(dest,'settled.jpg',result['observation'],2)
    frames += [dest/'restored.jpg',dest/'settled.jpg']
    proof=check_views(dest/'reviewer',frames,stage,stage,
        'Verification comparison: captured physical endpoint, new independent cold reset, and its two-step neutral settle. '
        'The SAME contacts must persist in ALL three panels.')
    qualified=(practice.within_pose_limit(drift) and proof['verified_support'] and proof['target_attained']
               and preserves(levels,proof['wrist_levels']))
    check=dict(qualified=bool(qualified),source_gate=stage,wrist_levels=levels,local_step=end['observation_step'],
               slot_sha256=end['slot_sha256'],reset_drift=drift,review=proof,
               frames_sha256=[sha256(f) for f in frames],suffix_qc_sha256=sha256(folder/'rollout/validation.json'))
    practice.write(folder/'end-validation.json',check)
    report['end_validation']=check
    if not qualified:
        report.update(status='unconfirmed_end',reason='cold reset did not independently preserve the acquired end')
        return
    data=dict(schema=sources.SCHEMA,kind='verified_end',source_run=folder.name,source_group=source['source_group'],
        source_step=end['observation_step'],source_gate=stage,wrist_levels=levels,reference_pose=report['acquired_public_pose'],
        source_frame=frames[0].relative_to(practice.OUT).as_posix(),source_frame_sha256=sha256(frames[0]),
        slot_path=end['slot_path'],slot_sha256=end['slot_sha256'],slot_receipt_sha256=sha256(slot.parent/'receipt.json'),
        parent_source=descriptor.relative_to(practice.OUT).as_posix(),parent_source_sha256=sha256(descriptor),
        end_validation_sha256=sha256(folder/'end-validation.json'),original_fresh_evaluation=False)
    path=sources.put_new(folder/'end-source.json',data)
    report.update(verified_end_source=path.relative_to(practice.OUT).as_posix(),verified_end_source_sha256=sha256(path))


def run(folder,descriptor,method,lane,publish):
    source=sources.read_source(descriptor)
    base,sep,retry=method.partition('--retry-')
    if base not in METHODS or (sep and not retry.isdecimal()) or lane not in ('left','right'):
        raise ValueError('Unsupported paired branch method or lane')
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE']='1'
    relative=descriptor.relative_to(practice.OUT).as_posix()
    stage=source['source_gate']
    goal=STAGES[min(STAGES.index(stage)+1,len(STAGES)-1)]
    prefix=source.get('prefix_steps',0)
    report=dict(schema='phyrc-atlas-paired-branch-v1',run_id=folder.name,branch_lane=lane,branch_source=True,
        source_kind=source['kind'],source_run=source['source_run'],source_group=source['source_group'],source_gate=stage,
        source_step=source['source_step'],checkpoint_step=source['source_step'],source_slot_sha256=source.get('slot_sha256'),
        source_identity_sha256=sha256(descriptor),parent_source=relative,parent_report=relative,
        parent_report_sha256=sha256(descriptor),parent_source_sha256=sha256(descriptor),source_report=relative,
        target=goal,method=method,correction=METHODS[base],prefix_steps=prefix,acknowledged_steps=0,decision_count=0,
        status='running',activity='waiting_resources',opened_utc=practice.now(),fresh_evaluation=False,evaluation_enabled=False,
        model=practice.DEFAULT_MODEL,effort='ultra',capture_qc=False)
    report['prior_same_source_trials']=history=prior_trials(report['source_identity_sha256'],folder.name)
    if history:
        import json
        visible=[dict(method=h['method'],tests=h['tests']) for h in history]
        report['correction']+=('\nThese settled observations and actual numerical actions came from earlier attempts '
            'on this same source. Compare both sides against the CURRENT images and choose a changed, supported '
            'physical test; the earlier view does not prove present clearance. If a tiny lift under a hidden lip '
            'failed, trace how one pad could unload an edge laterally or retract a small distance to expose both '
            'lips without moving the anchor or opening a secure gripper. ' + json.dumps(visible,ensure_ascii=False))
    if sep:
        report['correction'] += f' Retry {retry}: use a different traced edge, active side or sightline based on the current evidence.'
    actions=[]
    stop_watch=threading.Event()
    def relay_window():
        while not stop_watch.wait(2):
            try:
                practice.check_window()
            except practice.WindowClosed:
                (folder/'stop-prefix').touch()
                return
    frames=folder/'frames'
    frames.mkdir()
    frames.chmod(0o770)
    gates.write_report(folder,report,publish)
    practice.write(folder/'actions.json',actions)
    try:
        while True:
            practice.check_window()
            room=practice.resources()
            if practice.has_headroom(room):
                break
            time.sleep(15)
        practice.prepare(room['uuid'],lane_name='atlas-'+lane)
        opts=['--segment-frame-dir',practice.out_path(frames)]
        if prefix:
            replay=load_replay_prefix(practice.ROOT,source['source_run'],prefix)
            file=folder/'prefix-actions.npy'
            with file.open('xb') as stream:
                os.fchmod(stream.fileno(),0o640)
                np.save(stream,replay.actions)
            opts.extend(['--nearest-table','--reset-seed',str(source['reset_seed']),
                         '--branch-prefix-source',practice.out_path(descriptor),'--branch-prefix-folder',practice.out_path(folder)])
            threading.Thread(target=relay_window,daemon=True).start()
        else:
            opts.extend(['--initial-slot',source['slot_path']])
        report['activity']='replaying_prefix' if prefix else 'loading_source'
        gates.write_report(folder,report,publish)
        with practice.simulation(folder,'rollout',source['source_group'],prefix+90,opts,model=practice.DEFAULT_MODEL,
                prompt=METHODS[base]+' '+micro.GUIDE,prefix=bool(prefix)) as (sim,obs):
            report.update(physical_started=True,activity='source_review')
            gates.write_report(folder,report,publish)
            reference=practice.OUT/source['source_frame']
            proof=check_views(folder/'source-reviewer',[reference,frames/'000000.jpg'],stage,goal,
                'Verification comparison of the reference and the current active boundary. Require the minimum '
                'consistent level across BOTH. The current state may differ from the historical pose. '
                'A hand near a body hem alone proves no anatomical cuff contact.')
            drift=practice.pose_change(source['reference_pose'],obs)
            accepted=proof['verified_support'] and preserves(source['wrist_levels'],proof['wrist_levels'])
            if source['kind']=='verified_end':
                accepted=accepted and practice.within_pose_limit(drift)
            report.update(source_check=dict(proof,verdict='retained' if accepted else 'uncertain'),reset_drift=drift,
                          within_original_pose_limit=bool(practice.within_pose_limit(drift)),
                          source_reference_frame=source['source_frame'],start_levels=proof['wrist_levels'])
            if not accepted:
                report.update(status='uncertain',reason='current start failed independent support or verified-end check')
            else:
                confirmed=effective_gate(stage,proof['wrist_levels'])
                report['target']=goal=STAGES[min(STAGES.index(confirmed)+1,len(STAGES)-1)]
                report['start_gate']=confirmed
                report['correction']+=('\nCurrent reference-to-branch comparison: '+proof['evidence']+
                    '. New physical target: '+GATES.get(goal,gates.DRESSED_CRITERION)+'. Preserve current confirmed '
                    'contacts and evaluate the actual target from the live cameras before acting.')
                report.update(max_decisions=micro.MAX_DECISIONS if goal in micro.TARGETS else gates.MAX_DECISIONS)
                if goal in micro.TARGETS:
                    report.update(wrist_policy=micro.VERSION,correction=report['correction']+' '+micro.GUIDE)
                report['activity']='model_request'
                gates.write_report(folder,report,publish)
                actor=practice.make_actor(folder/'actor')
                try:
                    runtime_source=dict(source,gate=confirmed,slot_sha256=source.get('slot_sha256'))
                    report['status']=gates.run_decisions(folder,runtime_source,actor,sim,obs,report,actions,on_update=publish)
                finally:
                    actor.close()
        if report['acknowledged_steps']:
            report['activity']='validating_capture'
            gates.write_report(folder,report,publish)
            qc=validate_capture(folder/'rollout')
            practice.write(folder/'rollout/validation.json',qc)
            if not qc['quality_passed'] or qc['validated_transitions']!=report['acknowledged_steps']:
                raise ValueError('Branch suffix HDF5 QC or length mismatch')
            report['capture_qc']=True
            if report.get('acquired_checkpoint'):
                report['activity']='validating_end'
                gates.write_report(folder,report,publish)
                verify_end(folder,report,source,descriptor,lane)
            try:
                gif=gates.practice_gif(folder)
                report['preview']=dict(file=gif.name,sha256=sha256(gif),fps=20)
            except Exception as exc:
                report['preview_error']=str(exc)
    except practice.WindowClosed as exc:
        report.update(status='stopped_by_window',reason=str(exc))
    except Exception as exc:
        if (folder/'stop-prefix').exists():
            report.update(status='stopped_by_window',reason='campaign_drain_requested')
        else:
            report.update(status='error',error=f'{type(exc).__name__}: {exc}')
    finally:
        stop_watch.set()
        if report['acknowledged_steps'] and not report['capture_qc'] and (folder/'rollout/capture.json').is_file():
            qc=validate_capture(folder/'rollout')
            practice.write(folder/'rollout/validation.json',qc)
            report['capture_qc']=bool(qc['quality_passed'] and qc['validated_transitions']==report['acknowledged_steps'])
        report.update(finished_utc=practice.now(),activity='closed',actions_sha256=sha256(folder/'actions.json'),
                      camera_frames=len(list(frames.glob('*.jpg'))))
        gates.write_report(folder,report,publish)
    return report['status']
