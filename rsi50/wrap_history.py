"""Read validated, point-in-time visual history only. No authority to grasp or release."""
import re
from pathlib import Path

from . import common as c, cross_origin, experience, nemesis
from .layout import SERIES


def _review(job, tick, side, arms):
    folder=job/'single-support'/f"{tick:07d}-{'forearms' if arms else side}"
    audit=c.read(folder/'audit.json')
    accepted=c.read(folder/'accepted.json')
    if (not re.fullmatch('[0-9a-f]+',accepted['attempt']) or audit['accepted']!=accepted
            or audit['now']!=tick or audit['confirmed'] is not True):
        return False
    path=folder/accepted['attempt']
    receipt=c.read(path/'receipt.json')
    report=c.read(path/'response.json')
    if (receipt['status']!='verified' or receipt['model']!=c.astra.MODEL or receipt['agent_spawns']
            or receipt['effort']!='ultra' or accepted['effort']!='ultra'
            or c.sha(path/'prompt.txt')!=receipt['prompt_sha256']
            or c.sha(path/'response.json')!=accepted['sha'] or report!=audit['report']):
        return False
    if arms:
        return (not audit.get('restore') and report['settled'] and report['unloaded']
                and report[side]['continuous_wrap'] and report[side]['arm_retains'])
    return (report['side']==side and report['verdict']=='confirmed' and report['same_loop']
            and report['continuity'] and report['actual_motion'] and report['settled_now'])


def _verified(folder, lane, slot, scope):
    from participant.score_first import wrist_slot
    launch=c.read(folder/'launch.json')
    identity=[launch[k] for k in ('cp3','image','friction','seed')]
    if (launch['series']!=SERIES or launch['operator']!='ultra' or launch['lane']!=lane
            or launch['id']!=slot['id'] or launch['run']!=slot['run']
            or identity!=[wrist_slot.CP3,launch['image'],.5,18207] or scope and scope!=identity
            or folder.is_symlink() or experience.dispute_step(folder,launch) is not None):
        raise ValueError('Foreign or disputed visual history')
    clean={k:v for k,v in slot.items() if k not in ('trace','root_trace','calibration_trace')}
    case=experience.case(folder,lane)
    at=slot['at']
    if (case['kind']!='candidate' or at<case['eligible_after'] or not clean.get('digest')
            or clean not in c.read(folder/'checkpoints.json')
            or c.lines(folder/'commands.jsonl')[at]['frame']!=slot['frame']):
        raise ValueError('Unverified source slot')
    return identity,launch.get('source')


def parent_wrap_observed(job, lane, source):
    """Nearest audited observation per side before this exact physical branch.

    A later revocation is retained as a challenge. Never join separate decisions,
    restored geometry, or different episodes into simultaneous evidence.
    """
    if lane not in ('A','B') or not source:return {}
    try:
        job=Path(job)
        current=int(job.name)
        slot=source
        scope=None
        result={}
        challenges={}
        assigned=lane
        while slot and len(result)<2:
            if (lane=='B' and current==50 and slot.get('run')==cross_origin.A036
                    and job.parent.name=='runs' and job.parent.parent.name=='parallel'):
                # Resolve once against the pinned A archive, never a B036 alias.
                original,slot=cross_origin.a036_source(job.parents[2],slot)
                lane='A'
                job=original
            if (type(slot['id']) is not int or not 0<slot['id']<current or
                    type(slot['at']) is not int or slot['at']<0 or
                    any(slot.get(k,lane)!=lane for k in ('parent_lane','lane'))):
                break
            current=slot['id']
            folder=job.parent/f'{current:06d}'
            scope,parent=_verified(folder,lane,slot,scope)
            decisions={d['at']:d for d in c.lines(folder/'decisions.jsonl') if d['at']<=slot['at']}
            for side in ('left','right'):
                if side in result:continue
                for t,d in reversed(list(decisions.items())):
                    state=d.get(side+'_state')
                    visual=d.get(side+'_wrap')
                    pictured=(visual in ('covered','cuff') and d.get(side+'_exposure_view')=='none'
                              and (d.get(side) or '').strip() and state!='lost')
                    if not pictured and (state!='held' or d.get('effect')=='slipped'):
                        if state=='lost' or visual=='outside':
                            challenges[side]=dict(slot=f'{current}@{t}',at=t,verdict='lost')
                        elif not visual and challenges.get(side,{}).get('verdict')!='lost':
                            challenges[side]=dict(slot=f'{current}@{t}',at=t,verdict='unverified')
                        continue
                    arms=bool(d.get('arms_bearing'))
                    key=f"{t:07d}-{'forearms' if arms else side}"
                    audited=state=='held' and (folder/'single-support'/key/'audit.json').exists()
                    if not audited and not pictured:continue
                    if audited and not _review(folder,t,side,arms):
                        raise ValueError('Disputed independent evidence')
                    exact=current==source['id'] and t==source['at']
                    row=dict(at=t,slot=f'{current}@{t}',basis='forearms' if arms else 'wrist',
                             scope='at_checkpoint' if exact else 'earlier_only')
                    row['lane']=lane
                    if not audited:
                        row.update(basis='visual_only',observed=visual)
                    if side in challenges:
                        challenge=challenges[side]
                        if (challenge['verdict']=='unverified' and challenge['slot'].startswith(f'{current}@')
                                and any(e['side']==side and e['at']==challenge['at'] and e['verdict']=='revoked'
                                        for e in c.lines(folder/'single-support.jsonl'))):
                            challenge['verdict']='revoked'
                        row['challenge']=challenge
                    result[side]=row
                    break
            slot=parent
        if result:
            return dict(lane=source.get('parent_lane',assigned),slot=nemesis.origin(source),**result,
                        meaning='Past observations only. Re-establish each wrap independently. No current support or permissions.')
    except nemesis.BAD:
        return {}
    return {}
