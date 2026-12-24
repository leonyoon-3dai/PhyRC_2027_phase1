"""Read-only episode evidence. No model calls, scorer observations, or resume decisions."""
from collections import Counter
from pathlib import Path
import ast
import hashlib
import json
import re

import h5py
import numpy as np


def _read(path):
    if path.is_file():
        return json.loads(path.read_text())
    return {}


def _rows(path):
    if not path.is_file():
        return []
    with path.open() as f:
        return [json.loads(t) for t in f if t.strip()]


def _digest(b):
    return hashlib.sha256(b).hexdigest()


def _clip(s,n):
    return ' '.join((s or '').split())[:n]


def _learning(job,home,m):
    """Asynchronous Max is stored under a case digest, never by latest timestamp."""
    if not (job/'closed.json').is_file() or not (home/'learning').is_dir():
        return
    from . import experience
    try:
        case=experience.case(job,m['lane'])
        if m.get('experience_sha') and 'version' not in case:
            # Offline reader without the worker's environment.
            v=_read(job/'verified.json')
            pinned=_read(job/'experience.json')
            source=m.get('source')
            case.update(version=pinned['sha'],trace=v['trace'],slot=source and source['digest'],
                        route=m.get('route',m.get('path')),launch=v['launch'],
                        issues=_read(job/'closed.json').get('issues',[]))
            if source and _read(job/'probe.json').get('baseline')=='new_local':
                case.update(from_slot=source['digest'],slot=None)
        return home/'learning'/experience.digest(case)
    except (KeyError,ValueError,TypeError,OSError,AttributeError):
        return


def _calls(job,learning):
    roots=[(job,None)]
    if learning and learning.is_dir():
        roots.append((learning,'learning'))
    totals={}
    attempts=[]
    for root,label in roots:
        # Interrupted attempts can have prompt/events but no final receipt yet.
        dirs={p.parent for name in ('receipt.json','prompt.txt','events.jsonl')
              for p in root.rglob(name) if not p.is_symlink()}
        for folder in sorted(dirs):
            path=folder.relative_to(root)
            if not path.parts:
                continue
            role=label or path.parts[0]
            rec=_read(folder/'receipt.json')
            if rec and not any(k in rec for k in ('requested_model','model','usage','requested_effort','effort','error','wall_s')):
                continue
            accepted=_read(folder.parent/'accepted.json').get('attempt')==folder.name
            usage=rec.get('usage') or {}
            status=rec.get('status','incomplete')
            known=all(type(usage.get(k)) is int for k in ('input_tokens','output_tokens'))
            bucket=totals.setdefault(role,dict(attempts=0,verified=0,accepted=0,failed=0,
                incomplete=0,missing_usage=0,missing_wall=0,wall_s=0.,input_tokens=0,
                cached_input_tokens=0,cache_write_input_tokens=0,output_tokens=0,
                reasoning_output_tokens=0,effort={},errors={}))
            bucket['attempts']+=1
            bucket['verified']+=int(status=='verified')
            bucket['accepted']+=int(accepted)
            bucket['failed']+=int(status not in ('verified','incomplete'))
            bucket['incomplete']+=int(status=='incomplete')
            bucket['missing_usage']+=int(not known)
            bucket['missing_wall']+=int(rec.get('wall_s') is None)
            bucket['wall_s']=round(bucket['wall_s']+(rec.get('wall_s') or 0),3)
            effort=rec.get('effort') or rec.get('requested_effort','unknown')
            for kind,key in (('effort',effort),('errors',rec.get('error'))):
                if key:
                    bucket[kind][key]=bucket[kind].get(key,0)+1
            for key,value in usage.items():
                if key.endswith('_tokens') and type(value) is int:
                    bucket[key]=bucket.get(key,0)+value
            attempts.append(dict(role=role,attempt=path.as_posix(),accepted=accepted,
                **{k:rec.get(k) for k in ('model','requested_model','cli_version','wall_s','error')},
                status=status,effort=effort,usage=usage or None))
    return totals,attempts


def _code(home,m):
    """Extract actual guard expressions only from the launch-pinned source."""
    search=[Path(__file__).parent]+[p/'rsi50' for p in sorted(home.glob('code*'))]
    search.extend(sorted((home/'releases').glob('*/rsi50')))
    modules={}
    for mod in ('actor','intervention','hem_watch','restore_policy','restore_check','single_support','branch_review','ab_operator','wrist_observer','wrist_learning'):
        name=mod+'.py'
        digest=m.get('policy',{}).get(name)
        if not digest:
            continue
        modules[name]=dict(sha256=digest,matched=False,rules=[])
        for root in search:
            path=root/name
            if not path.is_file():
                continue
            raw=path.read_bytes()
            if _digest(raw)!=digest:
                continue
            modules[name]['matched']=True
            for fn in ast.walk(ast.parse(raw)):
                if not isinstance(fn,ast.FunctionDef):
                    continue
                for node in ast.walk(fn):
                    if not isinstance(node,ast.If):
                        continue
                    for action in node.body:
                        if isinstance(action,ast.Return):
                            msg=action.value
                        elif isinstance(action,ast.Raise) and isinstance(action.exc,ast.Call) and action.exc.args:
                            msg=action.exc.args[0]
                        else:
                            continue
                        if isinstance(msg,ast.Constant) and isinstance(msg.value,str):
                            modules[name]['rules'].append(dict(line=node.lineno,function=fn.name,
                                condition=ast.unparse(node.test),reason=msg.value))
            break
    return modules


def _trace(root,m,commands):
    lane=m.get('lane','')
    run=m.get('run','')
    if lane not in ('A','B','C') or not re.fullmatch(r'[a-zA-Z0-9_-]+',run):
        return dict(available=False),None
    path=root/lane/'output/rsi50'/run/'result/rgbd.hdf5'
    if not path.is_file():
        return dict(available=False),None
    try:
        with h5py.File(path,'r') as f:
            a=f['actions'][:]
            n=len(a)
            matches=(len(commands)==n+1 and commands[-1].get('action') is None and
                     all(c['step']==i for i,c in enumerate(commands)) and
                     np.array_equal(a,np.asarray([c['action'] for c in commands[:-1]],np.float32)))
            prior=np.array_equal(a,f['previous_action'][1:])
            # Same wxyz convention as policy.world + transfer.grasp_positions.
            pose=f['base_pose_world'][:].astype(float)
            r=f['grasp_pose_base'][:,:,:3].astype(float)
            xyz=pose[:,:,4:]
            jaws=(pose[:,:,:3]+r+2*np.cross(xyz,pose[:,:,3:4]*r+np.cross(xyz,r)))*1000
            t=f['simulation_time_s'][:].reshape(-1)
            ok=bool(f.attrs.get('complete',False) and matches and prior and
                    len(jaws)==len(t)==n+1 and np.isfinite(jaws).all() and np.isfinite(t).all())
            return dict(available=True,complete=bool(f.attrs.get('complete',False)),steps=n,
                        actions_match=matches,previous_actions_match=prior,usable=ok,
                        seconds=round(float(t[-1]-t[0]),6) if ok else None),jaws if ok else None
    except (OSError,ValueError,KeyError,TypeError,IndexError) as error:
        return dict(available=True,usable=False,error=type(error).__name__),None


def _surfaces(job,decisions):
    # Reuse the observation that actually reached the operator, never the proposed
    # command or a privately recovered simulator state. Missing telemetry stays absent.
    from .restore_check import _snapshot
    out={}
    for d in decisions:
        name=d.get('folder','')
        if not re.fullmatch(r'[0-9]+-[0-9a-f]+',name):
            continue
        root=job/'operator'/name
        attempt=_read(root/'accepted.json').get('attempt','')
        if not re.fullmatch(r'[0-9a-f]+',attempt):
            continue
        receipt=_read(root/attempt/'receipt.json')
        if receipt.get('status')!='verified':
            continue
        raw=(root/attempt/'prompt.txt').read_bytes()
        if receipt.get('prompt_sha256')!=_digest(raw):
            continue
        _,marker,fields=raw.partition(b'\nULTRA_OPERATOR_INPUT\n')
        if not marker:
            continue
        data=json.loads(fields)
        if data.get('step')==d['at'] and data.get('actual'):
            out[d['at']]=_snapshot(d['at'],data['actual'])
    return out


def _events(job,commands,decisions,jaws,surfaces):
    from .restore_check import _change
    intervals={(x['at'],x['until']):x for x in _rows(job/'interventions.jsonl')}
    goals={(x['from_step'],x['at']):x for x in _rows(job/'goal.jsonl')}
    lips={x['at']:x.get('current',{}) for x in _rows(job/'entrance.jsonl')}
    signals={c['step']:c for c in commands}
    rows=[]
    windows=list(decisions)
    if decisions and commands and commands[-1]['step']>decisions[-1]['at']:
        windows.append(dict(at=commands[-1]['step']))
    for d,end in zip(windows,windows[1:]):
        lo,hi=d['at'],end['at']
        motion=intervals.get((lo,hi),{})
        goal=goals.get((lo,hi),{})
        applied=[signals.get(i,{}).get('action') for i in range(lo,hi)]
        valid=hi>lo and all(x is not None for x in applied)
        actions=np.asarray(applied,np.float32) if valid else None
        proposed=[s['robots'] for s in d.get('segments',[]) for _ in range(s['steps'])]
        manual=not d.get('jaw_goal_W_mm') and not d.get('use_pickup_transport') and not any(d.get('r0_feed_W_mm_roll_deg',[]))
        matched=bool(np.array_equal(np.asarray(proposed,np.float32),actions)) if manual and valid else None
        data=dict(at=lo,until=hi,stage=d['stage'],test=d.get('physical_test') or d.get('intent'),
            expected=d.get('check'),planned_steps=len(proposed) if manual else None,
            delegated=bool(d.get('use_pickup_transport')),applied_steps=len(applied) if valid else None,
            nonzero_steps=int(np.any(actions!=0,axis=(1,2)).sum()) if valid else None,
            raw_plan_equal=matched,sent=motion.get('sent'),blocked=motion.get('blocked',[]),
            measured=motion.get('actual'),goal=goal.get('goal',end.get('goal_delta')),
            effect=end.get('effect'),cloth_report=goal.get('evidence') or end.get('goal_evidence') or end.get('observed'),
            lips_before=lips.get(lo),lips_after=lips.get(hi),restore=end.get('restore_action'),
            response_wait_s=round(end.get('elapsed',0),3))
        if d.get('jaw_goal_W_mm'):
            g=d['jaw_goal_W_mm']
            data.update(guided_goal_W_mm=g[:6],planned_steps=sum(g[6:8]))
            if len(g) in (16,24):
                data.update(guided_path_W_mm=[g[i:i+6] for i in range(0,len(g),8)],
                            planned_steps=sum(sum(g[i+6:i+8]) for i in range(0,len(g),8)))
            if len(g)==9:data['cloth_check_tick']=g[8]
        if valid:
            data['motion_ticks']=int(np.any(actions[:,:,:8]!=0,axis=(1,2)).sum())
            data['operator_wait_before_s']=round(d.get('elapsed',0),3)
            data['applied_sha256']=_digest(actions.tobytes())
            data['first_sent']=applied[0]
            data['first_proposed']=proposed[0] if proposed else None
        if lo in surfaces and hi in surfaces:
            data['surface_change_mm']=_change(surfaces[hi],surfaces[lo])
        if jaws is not None and 0<=lo<hi<len(jaws):
            p=jaws[lo:hi+1]
            data.update(net_world_mm=(p[-1]-p[0]).round(2).tolist(),
                        path_mm=np.linalg.norm(np.diff(p,axis=0),axis=2).sum(axis=0).round(2).tolist(),
                        span_before_after_mm=np.linalg.norm(p[[0,-1],0]-p[[0,-1],1],axis=1).round(2).tolist())
        rows.append(data)
    return rows


def _guards(job,code,events):
    references={rule['reason']:dict(source=f"{name}:{rule['line']}",when=rule['condition'])
                for name,item in code.items() for rule in item['rules']}
    result=[]
    for item in _rows(job/'redirect.jsonl'):
        reason=item['reason']
        result.append(dict(at=item['at'],kind='proposal_redirect',reason=reason,
                           proposal=item.get('folder'),**references.get(reason,{})))
    for e in events:
        for reason in e['blocked']:
            result.append(dict(at=e['at'],until=e['until'],kind='motion_blocked',
                               reason=reason,**references.get(reason,{})))
    return sorted(result,key=lambda x:x['at'])


def _summary(report):
    ev=report['events']
    guards=report['guards']
    calls=report['calls']
    counts=Counter(e['goal'] or 'unreported' for e in ev)
    roles={k:[v['attempts'],v['failed'],v['missing_usage'],round(v['wall_s'],1),
              v['input_tokens'],v['output_tokens']] for k,v in calls.items()}
    # A threshold in an enabled revision is context, not evidence it fired.
    refs={}
    for name,item in report['code'].items():
        if item['matched']:
            hits=[f"{rule['function']}:{rule['line']}" for rule in item['rules']]
            if hits:
                refs[name]=hits[0]
    out=dict(source_rule_examples_not_triggers=refs,timing=report['timing'],trace_actions_match=report['trace'].get('actions_match'),
        goals=dict(counts),guard_events=len(guards),verified_source_rules=0,
        role_columns='attempts,failed,missing usage,call s,known input tokens,known output tokens',roles=roles,
        caveat='Cloth sample delta mm toward wrist, up (3-D adds right first). Same cameras can switch patches. '
               'Lips absent = unresolved. Garment effects are operator reports. '
               'Decision wall includes retries. Calls can overlap. Unknown usage is excluded.',
        redirects_or_blocks=[],intervals=[])
    for guard in sorted(guards,key=lambda g:('when' not in g,-g['at'])):
        if any(g['reason']==guard['reason'] for g in out['redirects_or_blocks']):
            continue
        entry=dict(guard,reason=_clip(guard['reason'],165))
        if 'when' in entry:
            entry['when']=_clip(entry['when'],220)
        out['redirects_or_blocks'].append(entry)
        out['verified_source_rules']+=int('when' in guard)
        if len(out['redirects_or_blocks'])==2:
            break
    # Prompt budget only. Preserve every interval and guard separately in the report.
    chosen=[]
    if ev:
        chosen=[ev[-1],ev[0]]
        for condition in (lambda e:e['blocked'] or e['raw_plan_equal'] is False,
                          lambda e:e['goal']=='advanced',lambda e:e['goal'] in ('stalled','regressed')):
            chosen.extend([e for e in ev[::-1] if condition(e)][:1])
        chosen.extend(sorted(ev,key=lambda e:e['response_wait_s'],reverse=True))
    for e in chosen:
        if any(z['at']==e['at'] for z in out['intervals']):
            continue
        row={k:e[k] for k in ('at','until','goal','planned_steps','applied_steps','nonzero_steps','raw_plan_equal')}
        row.update(test=_clip(e['test'],95),jaw_W_mm=(e['measured'] or {}).get('jaws_W_mm'),
                   path_mm=e.get('path_mm'),cloth=_clip(e['cloth_report'],135))
        if e.get('sent'):
            row['axes']=e['sent'][:8]
        delta=e.get('surface_change_mm',{})
        if delta:
            row['stable_camera_sample_delta_mm']={}
            for side in ('left','right'):
                hand=delta.get(side,{})
                for cue in ('upper','lower','blue_tip','yellow_mid','yellow_below','yellow_above'):
                    if cue in hand and cue not in hand.get('view_change',[]):
                        row['stable_camera_sample_delta_mm'][side]={cue:hand[cue]}
                        break
        if e['lips_after']:
            row['tip_low_high_mm']={side:[v.get('low_mm'),v.get('high_mm')] for side,v in e['lips_after'].items() if v}
        out['intervals'].append(row)
        if len(json.dumps(out,ensure_ascii=False,separators=(',',':')))>3500:
            out['intervals'].pop()
            break
    out['intervals'].sort(key=lambda e:e['at'])
    return out


def durations(events):
    """Pair real elapsed wait with the action it preceded, not the next response."""
    groups={}
    for e in events:
        if not e.get('applied_steps'):continue
        key='delegated' if e['delegated'] else e['stage']
        x=groups.setdefault(key,[0,0,0,0,0])
        x[0]+=1
        x[1]+=e['applied_steps']
        x[2]+=e['motion_ticks']
        x[3]+=e['operator_wait_before_s']
        x[4]+=int(bool(e.get('planned_steps')) and e['planned_steps']>e['applied_steps'])
    return {stage:[n,steps,move,round(wait,1),early] for stage,(n,steps,move,wait,early) in groups.items()}


def collect(run:Path)->dict:
    """Inspect an existing run directory. Recompute to include newly finished calls."""
    job=Path(run)
    m=_read(job/'launch.json')
    root=job.parent.parent
    home=root.parent if root.name in ('parallel','validation') else root
    commands=_rows(job/'commands.jsonl')
    decisions=_rows(job/'decisions.jsonl')
    trace,jaws=_trace(root,m,commands)
    surfaces=_surfaces(job,decisions)
    events=_events(job,commands,decisions,jaws,surfaces)
    code=_code(home,m)
    calls,attempts=_calls(job,_learning(job,home,m))
    end=_read(job/'end.json')
    closed=_read(job/'closed.json')
    timing=dict(sim_s=trace.get('seconds'),decision_wall_s=round(sum(d.get('elapsed',0) for d in decisions),3),
                command_rows=len(commands),decisions=len(decisions))
    if 'continuity.py' in m.get('policy',{}):
        timing.update(stage_columns='actions,total ticks,pose command ticks,preceding wait s,shortened',
                      by_stage=durations(events))
        checks=_rows(job/'continuity.jsonl')
        timing['stationary_recheck_ticks']=sum(bool(row['hold']) for row in checks)
        timing['confirmed_continuations']=len({z['owner'] for z in checks if z['continued'] and z['active']})
    if end:
        timing.update(run_s=round(end['end']-end['start'],3),wait_s=round(end['wait'],3))
        if 'finished' in closed:
            timing['after_end_to_close_s']=round(closed['finished']-end['end'],3)
    result=dict(run=m.get('run'),lane=m.get('lane'),surfaces=list(surfaces.values()),trace=trace,timing=timing,code=code,
                guards=_guards(job,code,events),events=events,calls=calls,attempts=attempts,
                tokens_note='Cached input and reasoning output are subsets. Missing usage is unknown. '
                            'Adapter acceptance and operator execution are distinct.',
                evidence_note='world = simulator world coordinates. W = wearer coordinates. '
                              'raw_plan_equal applies only to direct manual commands. '
                              'Trace confirms execution. Reported cloth change requires inspection.')
    result['summary']=_summary(result)
    return result
