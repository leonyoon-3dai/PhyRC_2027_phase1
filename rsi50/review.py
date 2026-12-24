"""Only invoked after the simulator has exited and handed off its terminal receipt."""
import subprocess, sys
import h5py
from participant.score_first import sleeve_score, wrist_slot
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
from .common import *
from .layout import AB, SERIES
from . import scoop, direction, entry05, experience, strategy, post_wrap
from .supervisor import peer_state
from . import nemesis, guided_motion, axis_audit, strategy_director, wrist_learning, efficiency, origin_choice

REVIEW=fields(reviewable=BOOL,terminal_dressed=BOOL,restore_action_verified=BOOL,restore_evidence=TEXT,
    observed_progress=TEXT,blocked_by=TEXT,counterexample=TEXT,productive_wait=TEXT,waste=TEXT,
    issues=dict(type='array',minItems=1,maxItems=3,items=enum([i for i in ISSUES if i not in ['verified','complete']])),
    change=enum(CHANGE),next_experiment=TEXT,avoid_repeating=TEXT,retain=TEXT,falsifier=TEXT,
    selected_slot=TEXT,why_this_start=TEXT,matched_condition=TEXT,next_path=enum(['late','early','adapt']))
RULES="""Independent post-run review of public camera frames and commands only. Interpret photos in the supplied chronological order: overview, R0/R1 wrists above R0/R1 head cameras.
Goal is simultaneous full T-shirt dressing. Audit observed effects vs earlier predictions, slippage, dead motion, repeated action, sensor occlusion, useful settling vs wall time wasted. Identify most important issue, changed hypothesis and falsifier. Reviewable means coherent uncorrupted views of THIS completed run sufficient for a human to see the attempt, including failed attempts. Only mark terminal_dressed if BOTH hands are out of distinct cuffs, upper arms covered, neck/head exposed through the correct neck, front V and shoulders maintained together at the very end. Do not infer from a label, one occluded side or a score.
If branch, look at the saved views versus the first fresh views AND subsequent physical effect. restore_action_verified only when the intended action actually worked after restoring with coherent grip/layer/support. Failure to restore is not evidence against the original method.
Give exact selected_slot from catalog to branch from a useful earlier state, or 'reset' to start at zero for reproduction or a fresh strategy. Avoid known failed repeats. Choose the start most likely to teach us something new. No forced time or count limit. Give a concrete method in free text outside any fixed menu; change is only the nearest reporting category. Use actionable observation-based lessons only. Preserve the best path. Keep both tools grasping the same hem. Support ONE wrist first and retain it while introducing the other. No dressing one arm alone. No changing friction, seeds, hidden inputs, archived actions or other-lane checkpoints. Name the actual path, layers and intervention in matched_condition. Judge by retained support and subsequent progress rather than speed of first contact. Plan one discriminating change addressing the earliest obstacle, keep a good alternative alive. next_path late means parallel carry then spread, early means spread then moving-center turn. adapt allows any new method described in next_experiment. Use reset for reproducing successful branches. Treat peer evidence as unmatched unless the starting observations and applied intervention match. Paired trials can have different initial conditions. Only interpret interventions if applied under matched pre-intervention evidence and observable above noise. For unchanged or unmatched conditions document why. Short factual fields. No deliberation transcript."""

def check(flag,label):
    if not flag:raise ValueError(label)

def validate(job,run,launch,end,commands,decisions):
    result=run/'result'
    receipt=read(result/'completion.json')
    n=end['step']
    check(receipt['steps']==n and len(commands)==n+1 and receipt['run']==launch['run']==run.name==end['run'],'Run identity')
    check(commands[-1]['action'] is None and commands[-1]['frame']==receipt['final'],'Terminal action')
    with h5py.File(result/'rgbd.hdf5','r') as f:
        check(f.attrs['complete'] and f.attrs['n_obs']==n+1 and f.attrs['n_actions']==n
            and f.attrs['policy_hz']==20 and bool(f.attrs['branch'])==bool(launch['source']),'Trace dimensions')
        check(set(f)==set(RGBD_FIELDS)|{'actions'} and len(f['actions'])==n,'Unexpected evidence')
        for k,(dtype,shape) in RGBD_FIELDS.items():
            check(f[k].shape==(n+1,*shape) and f[k].dtype==dtype,k)
        check(np.allclose(np.diff(f['simulation_time_s'][:]),.05,rtol=0,atol=1e-7),'Clock mismatch')
        check(np.array_equal(f['actions'][:],f['previous_action'][1:]),'Inconsistent actions')
        check(np.array_equal(f['actions'][:],np.asarray([c['action'] for c in commands[:-1]],np.float32).reshape(-1,2,9)),'Host trace mismatch')
        handles={k:f[k] for k in RGBD_FIELDS}
        for i,c in enumerate(commands):
            check(i==c['step'] and wrist_slot.obs_hash({k:np.asarray(v[i]) for k,v in handles.items()})==c['frame'],'Boundary mismatch')
    ab=launch.get('series')==SERIES
    if ab:check(launch.get('operator')=='ultra' and not lines(job/'consult.jsonl'),'Incorrect decision channel')
    previous=None
    for d in decisions:
        folder=job/('operator' if ab else 'max')/d['folder']
        accepted=read(folder/'accepted.json')
        dst=folder/accepted['attempt']
        rec=read(dst/'receipt.json')
        check(rec['status']=='verified' and rec['model']==astra.MODEL and rec['effort']==('ultra' if ab else 'max') and accepted['effort']==rec['effort']
            and rec['agent_spawns']==0 and sha(dst/'response.json')==accepted['sha']
            and sha(dst/'prompt.txt')==rec['prompt_sha256'],'Unverified decision')
        check(read(dst/'response.json')=={k:v for k,v in d.items() if k not in ['at','elapsed','folder']},'Model event mismatch')
        if ab and launch.get('revision') in ('efficiency-v17','origins-v18','bilateral-v19','transfer-v20','passage-v21','forearm-v22','upper-v23',nemesis.VERSION):
            _,packet=efficiency._decode((dst/'prompt.txt').read_text())
            check(packet['step']==d['at'] and packet['lane']==launch['lane'] and
                  packet['job']==launch['id'],'Wrong observation owner')
            efficiency.validate_link(previous,rec,packet)
            previous=dict(rec,at=d['at'],sha=accepted['sha'])
    if ab and launch.get('revision') in ('origins-v18','bilateral-v19','transfer-v20','passage-v21','forearm-v22','upper-v23',nemesis.VERSION):
        from . import stall_review
        stall_review.verify(job,decisions)
    if ab and launch.get('revision') in ('adaptive-v13',*nemesis.FEEDBACK):
        guided_motion.validate(job,decisions,commands,legacy=launch['revision']=='adaptive-v13')
    if ab and 'restore_policy.py' in launch['policy'] and launch.get('source'):
        from .restore_policy import validate as validate_restore
        validate_restore(job,decisions,commands)
    if ab and 'approach_a.py' in launch['policy']:
        from .approach_a import validate_support
        validate_support(job,result/'rgbd.hdf5',decisions)
    for event in lines(job/'consult.jsonl'):
        folder=job/'consult'/event['folder']
        accepted=read(folder/'accepted.json')
        dst=folder/accepted['attempt']
        rec=read(dst/'receipt.json')
        check(rec['status']=='verified' and rec['model']==astra.MODEL and rec['effort']=='ultra'
              and rec['agent_spawns']==0 and sha(dst/'response.json')==accepted['sha']
              and sha(dst/'prompt.txt')==rec['prompt_sha256'],'Unverified consultation')
        check(read(dst/'response.json')=={k:v for k,v in event.items() if k not in ('at','folder','reason')},
              'Consultation mismatch')
    check(decisions and decisions[0]['at']==0,'No reset decision')
    logs=(job/'sim.log').read_bytes()
    check(all(s in logs for s in (b'[Cloth/human friction] static=dynamic=0.5',b'[Gripper/cloth friction] coefficient=0.5',
                   b'[Table/cloth friction] coefficient=0.5')),'Friction not confirmed')
    reports=list((result/'episodes').glob('*/result.json'))
    check(len(reports)==1,'Session count')
    report=read(reports[0])
    md=report['metadata']
    check(report['schema_version']=='phase1-live-v4' and md['run']==run.name and md['source_commit']==wrist_slot.CP3 and
        md['mode']==('practice' if launch['source'] else 'reset') and report['valid']==receipt['valid'],'Report origin')
    out=dict(run=run.name,steps=n,valid=bool(report['valid']),replay_steps=0,advance_at=0,
             trace=sha(result/'rgbd.hdf5'),report=sha(reports[0]),launch=sha(job/'launch.json'),
             commands=sha(job/'commands.jsonl'),decisions=sha(job/'decisions.jsonl'))
    if ab and launch.get('revision') in nemesis.FEEDBACK:
        out['control_logs']={f:sha(job/f) if (job/f).exists() else None
                for f in ('guided.jsonl','continuity.jsonl')}
    official=sleeve_score._official(run)
    awards=sleeve_score._replay(reports[0].parent/'samples.jsonl',report,out,official)
    points=report['result'] or {}
    out.update(raw_points=points.get('raw_points'),success=bool(points.get('success')),awards=awards,
               closed_valid=bool(n and report['valid'] and report['reason']=='rsi50_closed'))
    return out

def movie(path,frames):
    count=len(frames)
    tmp=path.with_suffix('.creating.mp4')
    command=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-f','rawvideo','-vcodec','rawvideo',
             '-pix_fmt','rgb24','-s','1024x512','-r','20','-i','-','-an','-c:v','libx264','-threads','3',
             '-preset','veryfast','-crf','18','-g','20','-pix_fmt','yuv420p','-movflags','+faststart',str(tmp)]
    with subprocess.Popen(command,stdin=subprocess.PIPE) as proc:
        for rgb in frames:
            proc.stdin.write(canvas(rgb).tobytes())
        proc.stdin.close()
        check(proc.wait()==0,'Encoder failure')
    check(tmp.stat().st_size>0,'Empty video')
    stream=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(tmp)]))['streams']
    check(len(stream)==1 and stream[0]['codec_name']=='h264' and stream[0]['pix_fmt']=='yuv420p'
          and int(stream[0]['nb_read_frames'])==count and stream[0]['avg_frame_rate']=='20/1'
          and abs(float(stream[0]['duration'])-count/20)<.001,'Video integrity')
    subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(tmp),'-f','null','-'],check=True)
    tmp.replace(path)
    return sha(path)

def catalog(job):
    from . import a_revision
    items={}
    current=read(job/'launch.json',{})
    for manifest in sorted(RUNS.glob('*/verified.json')):
        src=manifest.parent
        try:parent=read(src/'launch.json',{})
        except a_revision.BAD:continue
        if a_revision.restricted(src,parent):
            if current.get('lane')==LANE:
                items.update(a_revision.approved(src,LANE,current.get('series'),
                                                 a_revision.scope(current),OUT))
            continue
        v=read(manifest)
        if not v['closed_valid']:continue
        earliest=0
        if current.get('strategy')=='09' and src!=job:
            try:
                prior=experience.case(src,current['lane'])
                if (prior['kind']!='candidate' or
                    prior['scope']!=[current[k] for k in ('cp3','image','friction','seed')]):continue
                earliest=prior['eligible_after']
            except (KeyError,ValueError,TypeError,OSError,AttributeError):continue
        for item in read(src/'checkpoints.json'):
            if item['at']<earliest:continue
            key=f"{item['id']}@{item['at']}"
            if item['run']!=v['run'] or int(src.name)!=item['id']:continue
            folder=OUT/item['run']/'slots'/str(item['at'])
            try:
                good=wrist_slot.verify_slot(folder/'slot_wrist.npz',parent=item['run'])
                if good['observation_sha256']==item['frame'] and sha(folder/'receipt.json')==item['digest']:
                    items[key]=item
            except Exception:traceback.print_exc()
    return post_wrap.filter_slots(job,items) if post_wrap.enabled(current) else items

def excerpts(items,limit):
    if len(items)<=limit:return items
    return [items[i] for i in np.linspace(0,len(items)-1,limit,dtype=int)]

def _practice_path(launch):
    if post_wrap.enabled(launch):return
    if (launch.get('revision')==nemesis.VERSION and launch.get('series')==SERIES
            and launch.get('source') and launch.get('operator')=='ultra'):
        return {'reference':'early','compact':'late'}.get(launch.get('route'))


def _reproduction_error(launch,answer):
    """The visual decision and proposed reset are made without the scorer."""
    path=_practice_path(launch)
    if not (path and answer.get('reviewable') and answer.get('terminal_dressed')):return
    r=answer.get('research') or {}
    if (answer.get('selected_slot')!='reset' or answer.get('next_path')!=path
            or r.get('next_mode')!='adaptive' or r.get('next_target')!='full_dress'):
        return (f'If the terminal views independently show complete dressing in practice, propose '
                f'reset with next_path={path}, adaptive next_mode and next_target=full_dress. '
                'Preserve the useful setup and transfer sequence for an uninterrupted attempt. '
                'Keep the visual verdict independent of source choice.')


def _reproduce(job,launch,review,verified):
    path=_practice_path(launch)
    if (path and verified.get('valid') is True and verified.get('closed_valid') is True
            and launch.get('cp3')==wrist_slot.CP3 and verified.get('run')==launch.get('run')
            and verified.get('raw_points')==50 and verified.get('success') is True
            and review.get('terminal_dressed') is True and review.get('reviewable') is True
            and experience.dispute_step(job,launch) is None
            and not any((job/f).exists() for f in ('quarantine.json','error.json','interrupted.json'))):
        return path


def _elbow_summary(job,launch):
    """Describe the measured motion only for this adaptive post-wrap trial."""
    path=job/'elbow-transfer.jsonl'
    if (launch.get('test') or {}).get('mode')!='adaptive' or not path.is_file():return
    if not post_wrap.enabled(launch):return
    events=lines(path)
    if not events:return
    bounds={}
    short=[]
    for i,event in enumerate(events):
        bounds.setdefault(event['phase'],[i,i])[1]=i
        if event.get('motion_shortfall'):short.append(i)
    # Keep episode endpoints, delivery problems, and both ends of each
    # observed phase when possible. The full phase index costs two ticks each.
    chosen=[0,len(events)-1,*short[-1:]]
    for k in (0,1):
        chosen.extend(v[k] for v in bounds.values())
    chosen.extend(reversed(short))
    chosen.extend(excerpts(range(len(events)),8))
    rows=[]
    for i in sorted(list(dict.fromkeys(chosen))[:8]):
        event=events[i]
        row={k:event[k] for k in ('at','phase','active','previous_at','since','motion_shortfall',
            'possible_peeling','recheck_at','request_kind','span_change') if k in event}
        row['center']={k:{field:v.get(field) for field in ('camera','delta','since','conflict')}
                       for k,v in event.get('center',{}).items() if k in ('upper','lower')}
        for side in ('left','right'):
            arm=event.get(side) or {}
            row[side]={k:arm[k] for k in ('requested','jaw','gap_change','arm_change','arm_since')
                       if k in arm}
        rows.append(row)
    return dict(phase_bounds={k:[events[a]['at'],events[b]['at']] for k,(a,b) in bounds.items()},
                guide=('mm. Center [toward body,up]. Deltas from previous_at, since from the local anchor. '
                       'Jaw and request [right,toward body,up,elbow axis,arm normal]. '
                       'Gap [normal,radial,tool]. Arm [upper,lower,blue front,stripe start]. '
                       'Null or conflicting readings are unresolved. A phase is a suggestion.'),
                rows=rows)


def assess(job,run,launch,end,commands,decisions,slots):
    restricted=post_wrap.enabled(launch)
    n=end['step']
    parent=launch['source']
    # Usually three parent views. Always leave room for up to nine distinct
    # current boundaries (start/end, probe, first decisions and restore).
    images=excerpts(sorted(job.glob('parent-*.png'),key=lambda p:int(p.stem.split('-')[1])),7)
    epochs=[x[0] for x in read(job/'chapters.json')]+[d['at'] for d in decisions if d['effect'] in ['blocked','slipped','ineffective','recovered']]
    epochs+=list(np.linspace(0,n,9,dtype=int))
    nonneg=lambda i:max(0,min(n,int(i)))
    keys=set([0,n,nonneg(n-10),nonneg(n-3)])
    if parent and (job/'probe.json').exists():
        probe=read(job/'probe.json')
        keys.update([nonneg(probe['at']),nonneg(probe['observed_at'])])
    if parent:keys.update([nonneg(1),nonneg(decisions[min(1,len(decisions)-1)]['at'])])
    restoration=lines(job/'restore-tests.jsonl')
    if restoration:keys.add(nonneg(restoration[-1]['at']))
    incidents=lines(job/'opening-alerts.jsonl')
    claims=lines(job/'single-support.jsonl')
    research=launch.get("revision") in nemesis.SUPPORTED
    priority=nemesis.points(decisions,incidents,n) if research else []
    for event in reversed(incidents):
        if event['event']:
            priority.extend([event['watch'].get('last_useful'),event['at']])
    priority.extend(event['at'] for event in reversed(claims))
    for k in priority:
        if len(keys)+len(images)>=15:break
        if k is not None:keys.add(nonneg(k))
    keys.update(excerpts(sorted(set(map(nonneg,epochs))-keys),16-len(keys)-len(images)))
    order=sorted(keys)
    with h5py.File(run/'result/rgbd.hdf5','r') as f:
        for k in order:
            images.append(photo(job/f'check-{k}.png',f['rgb'][k]))
    breakdown=[]
    for a,b in zip(decisions,decisions[1:]):
        breakdown.append(dict(at=a['at'],to=b['at'],expected=a['check'],effect=b['effect'],observed=b['observed'],action=a['intent'],change=a['change']))
    # The review only sees public-derived evidence. The scorer is joined locally afterwards.
    summary=[dict(at=d['at'],stage=d['stage'],left=d['left'],right=d['right'],restore=d['restore_check'],
                  command=d['intent'],view=d['observed']) for d in excerpts(decisions,14)]
    slot_list=[dict(key=k,stage=v['stage'],support=v.get('support'),intent=v['intent'][:100]) for k,v in slots.items()]
    if len(slot_list)>180:
        # Keep recent and diverse prior branches in context. The underlying library remains intact.
        slot_list=excerpts(slot_list[:-100],80)+slot_list[-100:]
    if launch.get('revision')==nemesis.VERSION:
        wrist_learning.opportunities(slots,slot_list,LANE)
    readings=dict(lane=LANE,assigned=launch.get('path'),peer=peer_state(),
       probe=read(job/'probe.json',None) if (job/'probe.json').exists() else None,
       advice=excerpts(lines(job/'consult.jsonl'),6),run=launch['id'],branch=bool(parent),saved_images=len(images)-len(order),current_image_steps=order,
       recorded_stages=excerpts(read(job/'chapters.json'),40),
       sim_seconds=n/20,wall_seconds=end['end']-end['start'],waiting_seconds=end['wait'],
       motion=excerpts(breakdown,30),history=summary,
       visual_depth_both_seconds=sum(bool(c['status'].get('sustained')) for c in commands)/20,
       protection_seconds=sum(c['flag']=='blocked' for c in commands)/20,earlier_lessons=launch['lessons'],
       catalog=slot_list)
    if launch.get('strategy')=='09':
        readings.update(autonomy=strategy.public_summary(job))
    if entry05.enabled():
        readings.update(plan05=entry05.REVIEW,controller=launch.get('controller'),
                        origin=parent and [parent['id'],parent['at']],
                        motion_phases=excerpts(lines(job/'controller.jsonl'),18))
        if launch.get('plan')=='08':
            readings.update(operator_update=entry05.guidance(LANE),
                applied_motion=excerpts(lines(job/'interventions.jsonl'),12),
                redirects=excerpts(lines(job/'redirect.jsonl'),6))
        if launch.get('plan') in ('07','08'):
            readings.update(mission=entry05.mission(LANE),routing=excerpts(lines(job/'routing.jsonl'),16))
        if launch.get('plan')=='06' or (launch.get('plan') in ('07','08') and LANE=='A'):
            readings.update(plan06=entry05.paired_instructions(),
                attempted_rises=[dict(at=d['at'],allowed=d['use_pickup_transport'] and not d.get('lift_probe') and not d['close_run'],
                                      probe=d.get('lift_probe',False),observed=d['wrap_evidence'],
                                      wrap_started=d['wrap_started']) for d in decisions if 'wrap_started' in d],
                entry_views=excerpts(lines(job/'entrance.jsonl'),10))
    elif direction.enabled():
        readings.update(plan04=direction.REVIEW,origin=parent and [parent['id'],parent['at']],
                        direction_events=excerpts(lines(job/'direction.jsonl'),16),
                        rejected_moves=excerpts(lines(job/'redirect.jsonl'),6))
    elif scoop.enabled():
        readings.update(plan03=scoop.REVIEW,origin=parent and [parent['id'],parent['at']],
                        entry_views=excerpts(lines(job/'entrance.jsonl'),10))
    if launch.get('experience_sha'):
        check(sha(job/'experience.json')==launch['experience_sha'],'experience snapshot changed')
        pinned=read(job/'experience.json')
        check(experience.digest(pinned['book'])==pinned['sha'],'experience digest changed')
        readings['candidate_review']=experience.review_context(pinned,{x[1] for x in read(job/'chapters.json')},
            lane=launch.get('lane',LANE),source=launch.get('source'))
    rules=RULES
    if restoration:
        comparisons=lines(job/'restore-comparison.jsonl')
        readings.update(restore_attempts=excerpts(restoration,6),initial_shift=comparisons[0]['vs_parent'])
        rules+='\nJudge the original mismatch separately from a later local recovery. restore_action_verified may only certify an explicit physical probe with actual motion, useful layer geometry in probe.json and either both grips coupled or an independently confirmed arms_retained test of a loaded forearm with an open jaw. No load from appearance or an open command alone. A new_local basis gives no credit for matching the parent. No wrist or milestone credit follows from this test. State what failed, what was observed before the first command, and which distinct geometry to prefer.\n'
    if incidents or claims:
        readings.update(opening_events=excerpts(incidents,8),**efficiency.support_evidence(
            claims,read(job/'branch-intent.json',{}).get('selected_slot'),launch.get('id')))
        rules+='\nThe independent_support_ledger contains every [tick,side,verdict]. independent_support contains detailed evidence only. Check the exact proposed tick AND any later loss or revocation. A later challenge is not evidence that no earlier confirmation occurred.'
        rules+='\nAssess opening loss and recovery against the last useful paired lips. Differentiate occlusion and actual closure. Treat disputed or revoked support as unverified. Reconcile the independent checks with current views and record any disagreement as a counterexample. Identify which physical intervention caused any gain and its falsifier.\n'
    if launch.get('series')==SERIES:
        readings.pop('plan06',None)
        readings.pop('plan05',None)
        readings.update(assigned=launch['route'],operator='Ultra',watch=excerpts(lines(job/'retention.jsonl'),10))
        rules+='\nAB: early selects S02 reference after common pickup. late selects compact simultaneous transport and spread. adapt keeps the lane default and uses the proposed new test. Preserve localized gains. Compare actual hand support, passage and server time. Independently verify retention from actual opposite motion, visual wrapping and settling. Peer runs are observational. Do not copy old restore ids.\n'
    failed={}
    if launch.get('revision') in ('restore-v11',*nemesis.SUPPORTED) and launch.get('experience_sha'):
        failed=strategy.branch_review.failures(pinned['book']['cases'],launch['lane'],slots)
        if parent and not (job/'probe.json').is_file():
            key=nemesis.origin(parent)
            if key in slots:
                existing=failed.setdefault(key,dict(test=decisions[0]['intent']))
                existing['this_run_mismatch']=decisions[-1]['restore_check'][:220]
        if failed:
            readings['failed_origins']=failed
            rules+='\nFor a previously failed origin prefer distinct geometry or explain the failed premise in why_this_start. Give a demonstrably different contact mechanism or test in next_experiment and an observable falsifier. Never inherit a restored wrist.\n'
    schema=REVIEW
    if research:
        schema=fields(**REVIEW['properties'],research=nemesis.RESEARCH)
        readings['research']=nemesis.inputs(job,launch)
        rules+=nemesis.REVIEW_RULES
        axis_audit.annotate_review(job,launch['lane'],readings,slots)
        rules+='\nRecheck the proposed origin against named coordinates. An unconfirmed surface, altered opening or alternative camera sample is inconclusive. Give the exact best eligible test in selected_slot. Review a live branch against the evidence, preserve it if still best. Explain any disagreement in why_this_start.'
    managing=launch.get('revision')==nemesis.VERSION
    if managing:
        from . import forearm_progress,upper_strategy
        if _practice_path(launch):
            rules+=(f'\nJudge terminal dressing only from the views. If complete in this practice branch, '
                    f'select reset, next_path={_practice_path(launch)}, adaptive next_mode and full_dress '
                    'next_target for uninterrupted reproduction. Preserve the physical route and transfer '
                    'lessons in retain and next_experiment. No inherited contact or replay of commands.')
        if any(isinstance(x,dict) and x.get('retain_wrap') is True for x in launch.get('lessons',[])):
            coverage=[dict(at=d['at'],test=d['wrap_test'],left=d['left_wrap'],right=d['right_wrap'],
                         exposure=[d['left_exposure_view'],d['right_exposure_view']])
                      for d in decisions if d.get('wrap_test')]
            if coverage:readings['visual_coverage_only']=excerpts(coverage,18)
            rules+=('\nKeep the operator exchange goal in the next adaptive strategy. Report each '
                    'confirmed wrap, subsequent challenges and actual effect separately. Visual coverage '
                    'is distinct from independent load verification. Only a visibly exposed wrist outside '
                    'the displaced opening establishes escape. Historical evidence cannot authorize a '
                    'hold or opening. Protect possible loops under occlusion.')
        progression=lines(job/'forearm-progress.jsonl')
        if progression:
            readings['forearm_progress']=forearm_progress.review(excerpts(progression,16))
        upper=lines(job/'upper-hem.jsonl')
        if upper:
            readings['upper_hem']=upper_strategy.review(excerpts(upper,16),lines(job/'upper-test.jsonl'))
        if any(isinstance(x,dict) and x.get('left_priority') for x in launch.get('lessons',[])):
            tests=lines(job/'left-decisions.jsonl')
            readings['left_transfer']=[{key:r.get(key) for key in
                ('at','mode','stage','front','test','effect')} for r in excerpts(tests,16)] if tests else []
            rules+=('\nEvaluate the left forearm separately. Compare actual local panel and co-moving '
                    'border or stripes before and after easing, and right retention. Right or center '
                    'progress alone does not solve the left catch. Distinguish denied unload, blocked '
                    'path, slack, verified central repinch and its effect. Prefer a retained origin '
                    'with a different mechanism if stalled. Protect later front work and real exits. '
                    'For the front transition verify independent balanced support before any release.')
        elbow=_elbow_summary(job,launch)
        if elbow:
            readings['elbow_transfer']=elbow
            rules+=('\nCheck actual downward motion while carrying toward the body along each sloping forearm. '
                    'Separate command shortfall from cloth resistance. Descent can increase axial travel by itself. '
                    'Prioritize retained lower-border travel over jaw height. Verify the same blue panel and '
                    'stripe landmarks after relaxing tension and settling. No load or release credit from geometry.')
        route=lines(job/'rear-route.jsonl')
        if route:
            transitions=[r for r in route if r.get('phase')!=r.get('next_phase') or r.get('target')]
            readings['rear_route']=dict(
                instructions='Check each tool separately. Require actual withdrawal behind the mannequin, a later exterior lift, then a return over the arm. Distinguish reaching trim from below from a top-down pinch. No inherited clearance, grip or support. Preserve the last verified exit, avoid repeating a blocked passage.',
                boundaries=[[r['at'],r['tool'],r['phase'],r['next_phase'],r['invalidated_at'],r['target']] for r in excerpts(route,18)],
                transitions=[dict(at=r['at'],tool=r['tool'],phase=r['next_phase'],views=r['views'][:200]) for r in excerpts(transitions,8)])
        from . import center_shift
        center_shift.review_context(job,launch,decisions,readings)
        if (launch.get('lessons') or [{}])[0].get('paired_lift'):
            readings['paired_lift']=dict(
                instructions='Compare both actual lift axes, jaw and nearby blue and yellow motion after settling. '
                'Separate the closed paired probe from bearing or release. A jaw rise alone is insufficient. '
                'If clear above fists, preserve retained lift and advance the lagging left panel toward the elbow. '
                'If caught, identify and change the failed mechanism. Never inherit support or permission.',
                observations=excerpts(lines(job/'paired-lift.jsonl'),12))
        if post_wrap.working_support(launch):
            local=readings.get('independent_restore_probe') or {}
            if local.get('working_support'):
                rules+=('\nFor a working_support routing-only arm probe the local test is R1 '
                        'disengaged travel and settling with secure R0, persistent working coverage '
                        'and no slip or exposure. Use the audited open-tool report and current views. '
                        'That test can certify local routing only. Distinguish it from formal '
                        'independent load, parent matching, a pinch and dressing progress.\n')
            if launch['lessons'][0].get('seated_close'):
                rules+=('\nEvaluate engagement only after contraction settles. Distinguish an '
                        'empty close and incidental movement near a tool from actual capture. '
                        'Compare the same attached blue panel against the rim through a physical '
                        'probe, preserve both wrist gains and change the contact on failure.\n')
        strategy_director.describe(job,readings,launch)
        origin_choice.attach(readings,launch,slots)
        if readings.get('upper_origins'):rules+=origin_choice.upper_origins.RULES
        readings['stall_reviews']=excerpts(lines(job/'stall-audit.jsonl'),4)
        live_key=readings.get('live_suggestion')
        if live_key in slots and not any(k['key']==live_key for k in slot_list):
            slot_list.append(dict(key=live_key,stage=slots[live_key]['stage'],intent=slots[live_key]['intent'][:100]))
        readings['decision_efficiency']=efficiency.accounting(job,decisions,end)
        rules+='\nCompare physical change per decision with prior protected progress. Separate useful settling, occlusion and real regression. For safe continuous work identify the next meaningful boundary. Never end on timing, count or cost.'
        schema=fields(**schema['properties'],strategy=strategy_director.CHOICE,origin_review=origin_choice.SCHEMA)
        rules+=strategy_director.RULES+origin_choice.RULES
        transfer=wrist_learning.report(job,decisions)
        if transfer:
            readings['wrist_transfer']=transfer
            schema=fields(**schema['properties'],wrist_finding=wrist_learning.FINDING)
            rules+=wrist_learning.REVIEW
    if restricted:
        rules=post_wrap.review_rules(rules)
        if not post_wrap.recovery(job,slots):rules+=post_wrap.PENDING
    from . import prompt_fit
    review_message=prompt_fit.render(rules,readings)
    prompt=review_message()
    while True:
        plan=ask(job/'ultra','ultra',prompt,schema,images,'learn')
        target=plan['selected_slot']
        if restricted and post_wrap.pending(job,slots,plan):
            if (target=='none' and (plan.get('research') or {}).get('next_mode','adaptive')=='adaptive'
                    and not strategy_director.error(plan)):
                return plan
            prompt=review_message(post_wrap.PENDING)
            continue
        if restricted and target not in slots:
            prompt=review_message(' Choose an exact listed post-wrap key. No reset.')
            continue
        if managing:
            suggested=readings['live_suggestion']
            live=(dict(selected_slot=suggested,next_path=readings['live_next_path'])
                  if suggested and (suggested=='reset' or suggested in slots) else None)
            problem=(_reproduction_error(launch,plan) or strategy_director.error(plan,live)
                     or origin_choice.error(plan,{v['key'] for v in slot_list},readings))
            if problem:
                prompt=review_message(' Correction: '+problem+' ')
                continue
        if target in failed:
            words=strategy.branch_review._words
            prior=failed[target]
            if (not all(words(plan[k]) for k in ('why_this_start','next_experiment','falsifier')) or
                    any(words(plan['next_experiment'])==words(x.get('test','')) for x in [prior,*prior.get('earlier',[])])):
                prompt=review_message(' Reassess this unsuccessful source. Identify a concrete different mechanism or choose another source.')
                continue
        if target=='reset' or target in slots:return plan
        prompt=review_message(' Use a listed key exactly or reset.')

def learn(job,launch,end,checkpoints,review,verified):
    source=checkpoints.get(review['selected_slot'])
    reproduce=_reproduce(job,launch,review,verified)
    if reproduce:source=None
    valid_restore=bool(launch['source'] and end['step']>0 and review['restore_action_verified'] and
                       verified['closed_valid'] and review['reviewable'] and (job/'probe.json').is_file() and
                       any(d['at']==read(job/'probe.json')['observed_at'] and d.get('restore_action')=='worked'
                           for d in lines(job/'decisions.jsonl')))
    if valid_restore:
        write(job/'restored.json',dict(parent=launch['source']['digest'],run=launch['run'],evidence=review['restore_evidence']))
    lesson={k:review[k] for k in ('retain','blocked_by','avoid_repeating','next_experiment','falsifier','counterexample','matched_condition')}
    lesson['stage']=end['stage']
    lesson['method']=review['change']
    if not review['reviewable']:source=None
    learned=[lesson]
    if not launch.get('experience_sha'):
        # Legacy two-lane plans only. Plan 07 receives peer examples via verified snapshots.
        other=(BASE.parent if BASE.name=='parallel' else BASE/'parallel')
        peer=sorted((other/'runs').glob('*/lesson.json'))
        if peer:learned.append(dict(read(peer[-1]),context='Independent other environment, unpaired evidence only'))
        # Include the latest mechanism for each stage. The full history remains available for analysis.
        seen={end['stage']}
        for earlier in sorted(RUNS.glob('*/lesson.json'),reverse=True):
            item=read(earlier)
            if item['stage'] not in seen:
                learned.append(item)
                seen.add(item['stage'])
    path=reproduce or review['next_path']
    if launch.get('strategy')=='09':
        invalid=None
        requested=None
        try:
            requested=read(job/'branch-intent.json',{}).get('selected_slot')
            selected=strategy.verified_choice(job,launch,end,checkpoints,review,valid_restore,verified)
        except (KeyError,ValueError,TypeError,OSError,AttributeError) as exc:
            selected=None
            invalid='Branch record unreadable: '+type(exc).__name__
        if (job/'branch-intent.json').exists() and not selected:
            invalid=invalid or 'Live decision, final save or selected checkpoint failed validation.'
            if not requested or requested==review['selected_slot']:source=None
        if (source and source['id']==launch['id'] and launch['source']
                and (not valid_restore or source['at']<read(job/'probe.json')['observed_at'])):
            source=None
        replacement=bool(reproduce or launch.get('revision')==nemesis.VERSION and review['strategy']['replace'])
        if selected and not replacement:
            source=checkpoints.get(selected['selected_slot'])
            path=selected['next_path']
            learned.insert(0,dict(approved_branch=selected,priority='This verified in-run Ultra experiment supersedes fallback plans. Recheck fresh evidence and restore first.'))
        if post_wrap.enabled(launch) and not source:
            # An untrusted closure cannot authorize its own descendant.
            # Recover only from the independently vetted prior catalog.
            source=post_wrap.recovery(job,checkpoints)
            learned=[]
            path=None
            invalid=invalid or 'Invalid source. Recover from an earlier reviewed post-wrap pair.'
        write(job/'autonomy.json',dict(strategy.applied_summary(job),assignment=read(job/'attribution.json',{}),
              approved_branch=None if replacement else selected,rejection=invalid,
              reviewed_strategy=review.get('strategy'),superseded=selected if replacement else None,
              post_review_fallback=review['selected_slot'],
              next_source=f"{source['id']}@{source['at']}" if source else 'pending' if post_wrap.enabled(launch) else 'reset',
              status='replaced' if replacement else 'validated' if selected else 'invalid_branch' if (job/'branch-intent.json').exists() else 'post_review'))
    write(job/'lesson.json',lesson)
    plan=dict(source=source,lessons=learned,path=path if path in ('late','early') else None)
    issues=list(dict.fromkeys(review['issues']))
    if valid_restore:issues.append('verified')
    if (not launch['source'] and verified['closed_valid'] and verified['raw_points']==50 and
        verified['success'] and review['terminal_dressed'] and review['reviewable']):
        issues.insert(0,'complete')
        write(job/'demonstration.json',dict(run=verified['run'],trace=verified['trace'],score=verified['report']))
    if (job/'save-errors.jsonl').exists():issues.append('slot')
    if len(issues)>1 and 'none' in issues:issues.remove('none')
    if launch.get('revision') in nemesis.SUPPORTED:
        plan=nemesis.adjudicate(job,launch,review,verified,checkpoints,plan)
    if launch.get('revision')==nemesis.VERSION:
        # A mismatched historical response must never sign the route of a
        # different slot. Keep the audited adaptive test and skip that mandate.
        pending=post_wrap.enabled(launch) and not source
        if pending:
            plan.update(post_wrap_pending=True,lessons=[],path=None)
            plan['test']=dict(mode='adaptive',target='forearms',slot='pending')
        elif not reproduce or not _reproduction_error(launch,review):
            strategy_director.assign(plan,review,launch['run'],read(job/'ultra/accepted.json')['sha'])
        if reproduce:
            plan['lessons'].insert(0,dict(reproduce_from_zero=dict(
                prior_run=launch['run'],route=launch['route'],retain=review['retain'],
                observed=review['observed_progress'],
                goal='Reproduce the complete route from pickup in one uninterrupted episode. '
                     'Verify every transition in current observations. No inherited grips or commands.')))
        origin_choice.record(job,review,read(job/'ultra/accepted.json')['sha'],'pending' if pending else nemesis.origin(plan['source']))
        write(job/'strategy-outcome.json',dict(assigned=launch.get('mandate'),prior_run=launch['run'],
              observation=review['observed_progress'],blocked_by=review['blocked_by'],
              applied=review['research']['actual_action'],response=review['research']['cloth_response'],
              test_outcome=review['research']['prediction_result'],regression=review['research']['regression'],
              verdict=read(job/'nemesis.json')['verdict'],selected=plan.get('mandate'),
              next_test=plan['test'],portfolio_sha=sha(job/'portfolio.json')))
    write(BASE/'next.json',plan)
    return issues

def main(job):
    end=read(job/'end.json')
    launch=read(job/'launch.json')
    check(launch.get('lane',LANE)==LANE,'Lane identity')
    if AB:check(launch.get('series')==SERIES and launch.get('operator')=='ultra','Series identity')
    run=OUT/launch['run']
    commands=lines(job/'commands.jsonl')
    decisions=lines(job/'decisions.jsonl')
    if launch.get('plan') in ('05','06','07','08'):
        check(launch['reference']==entry05.identity(),'Reference identity')
    note(state='review')
    v=validate(job,run,launch,end,commands,decisions)
    write(job/'verified.json',v)
    slots=catalog(job)
    review=assess(job,run,launch,end,commands,decisions,slots)
    accepted=read(job/'ultra'/'accepted.json')
    release=bool(v['closed_valid'] and review['reviewable'])
    digest=None
    if release:
        note(state='export')
        with h5py.File(run/'result/rgbd.hdf5','r') as f:digest=movie(job/'episode.mp4',f['rgb'])
    issues=learn(job,launch,end,slots,review,v)
    write(job/'closed.json',dict(finished=time.time(),release=release,issues=issues,change=review['change'],
          trace=v['trace'],review=accepted['sha'],video=digest,
          nemesis=sha(job/'nemesis.json') if (job/'nemesis.json').is_file() else None))
    if launch.get('revision') in nemesis.SUPPORTED:nemesis.finish_costs(job)
    note(state='closed')

if __name__=='__main__':
    job=job_id(int(sys.argv[1]))
    try:main(job)
    except (ValueError,KeyError,AssertionError,OSError) as exc:
        traceback.print_exc()
        # An invalid attempt cannot be used as a parent or have any video released.
        write(job/'quarantine.json',dict(error=type(exc).__name__,detail=str(exc)))
        if AB:
            from . import runtime_recovery
            # A review fault cannot invalidate the verified source from before the run.
            launch=read(job/'launch.json')
            saved=read(job/'start-plan.json',{})
            if not saved:
                origin=launch.get('source')
                if origin:
                    origin={k:v for k,v in origin.items() if k not in ('trace','root_trace','calibration_trace')}
                saved=dict(source=origin,path=launch.get('path'),test=launch.get('test'),lessons=launch.get('lessons',[]))
            runtime_recovery.record(job,saved,exc)
        else:
            write(BASE/'next.json',dict(source=None,lessons=read(job/'launch.json')['lessons']))
        write(job/'closed.json',dict(finished=time.time(),release=False,issues=['fault'],change=None))
        if AB:nemesis.finish_costs(job)
