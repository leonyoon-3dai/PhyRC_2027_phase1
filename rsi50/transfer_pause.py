"""A revoked transfer can spend its authorized settling tail on stationary images.
No independent control, support grant, opening permission or automatic resumption.
"""
import numpy as np
from .common import add

SIDES=('left','right')
NOTE=('This transfer is an observation record, never support or permission to resume. '
      'The goal survives a return to wrists. Distinguish shortened travel, an untested '
      'load and a seated fold that resisted actual travel. Check both panels and current '
      'retention before changing load. Never make up the missing trajectory by default.')


def transfer(d):
    return bool(d.get('stage')=='arms' and d.get('bilateral_now') and d.get('settled_both')
          and all(d.get(s+'_state')=='held' for s in SIDES) and not d.get('close_run')
          and not d.get('use_pickup_transport') and d.get('effect')!='slipped')


def start(actor,i,o,event,cue,reason,jaws):
    s=actor.guided
    depth=getattr(actor.evidence,'depth_only',None)
    if (not depth or depth['at']!=i or event!=cue or cue!=depth['event'] or reason
        or not actor.history or not transfer(actor.history[-1])
        or actor.history[-1]['at']!=s.step or actor.stage!='arms' or actor.release
        or actor.helper is not None or actor.pending or not actor.moves
        or actor.source and not actor.evidence.rechecked
        or actor.approach.unresolved or actor.evidence.held!='both'
        or set(actor.approach.verifier.confirmed)!=set(SIDES)
        or actor.evidence.grip!=[True,True] or not np.all(o['gripper_close_command'])
        or s.part or s.following or s.trial or s.window.pausing or s.hold<=0
        or s.freeze is not None or not s.step<i<s.step+s.n+s.hold):
        return False
    actual=s.observed(jaws)
    along=np.sum(actual*s.target,axis=1)
    if (not np.isfinite(actual).all() or np.any(along<0) or not np.any(along>0)):
        return False
    # Use only the already requested, unspent neutral tail. Permanently discard
    # all outstanding travel, including lag correction and future waypoints.
    end=min(i+s.hold,s.step+s.n+s.hold)
    if end-i>len(actor.moves):return False
    s.freeze=dict(at=i,owner=s.step,until=end,side=depth['side'],cause=cue,
                  at_stop_W_mm=(actual@s.axes).round(3).tolist())
    s.settled=True
    actor.moves.clear()
    actor.moves.extend(np.zeros((2,9),np.float32) for _ in range(end-i))
    actor.approach.verifier.boundaries.append(i)
    return True


def stop(s,i,o,grip,jaws,cue,reason):
    """Evaluate all ordinary safety events first, including while stationary."""
    pause=s.freeze
    if not pause:return cue
    why=cue or reason
    if not why and (grip!=[True,True] or not np.all(o['gripper_close_command'])):
        why='grip uncertain during neutral observations'
    if not why and i>pause['at']:
        if np.any(o['previous_action']):why='unexpected command during neutral observations'
        else:
            moved=(s.observed(jaws)@s.axes).round(3)
            drift=moved-np.asarray(pause['at_stop_W_mm'])
            if np.any(np.sum(drift*(s.target@s.axes),axis=1)<0):
                why='jaw retreated during neutral observations'
    if not why and i>=pause['until']:why='authorized neutral observations complete'
    if why:return pause['cause']+' / '+why+' / transfer stopped, judge fresh evidence'
    s.window.record['transfer_stop']=pause
    return ''


def _attempt(last,track,i,cue,actual):
    pause=track.get('transfer_stop') or {}
    return dict(issued=last['at'],phase='arms',goal=last.get('intent',''),test=last.get('physical_test',''),
                expected=last.get('check',''),protect=last.get('protect',''),
                stopped=pause.get('at',i),observed=i,reason=track.get('reason') or cue,
                target_W_mm=track.get('target_W_mm'),actual_W_mm=track.get('actual_W_mm',actual),
                remaining_W_mm=track.get('remaining_W_mm'),stationary_from=pause.get('at'),
                result='pending',response='',rule=NOTE)


def prepare(actor,packet):
    if not actor.history:return
    last=actor.history[-1]
    if transfer(last):
        track=packet.get('last_translation') or {}
        if track.get('from_step')!=last['at']:track={}
        actual=((packet.get('executed_motion') or {}).get('actual') or {}).get('jaws_W_mm')
        actor.transfer_attempt=_attempt(last,track,packet['step'],packet.get('event'),actual)
    current=getattr(actor,'transfer_attempt',None)
    if current:packet['transfer_attempt']=dict(current)


def record(actor,d,packet):
    attempt=packet.get('transfer_attempt')
    if not attempt:return
    # This describes a local test only. Physical support remains with the verifier.
    result=attempt['result']
    if d.get('effect')=='slipped' or any(d.get(s+'_state')=='lost' for s in SIDES):result='lost'
    elif d.get('arms_bearing') and d.get('bilateral_now'):result='verified_load'
    elif result=='pending':result='unresolved'
    if result!=attempt['result']:
        actor.transfer_attempt=dict(attempt,result=result,
             response=d.get('arm_response') or d.get('goal_evidence') or d.get('change',''))
        add(actor.folder/'transfer-attempts.jsonl',actor.transfer_attempt)


def validate_stop(rec,k,commands,start,decision,prior):
    """A stopped stroke cannot issue another nonzero command or outlive its hold."""
    mark=rec['evidence'].get('transfer_stop')
    if not mark and not prior:return
    if not mark or prior and mark!=prior:raise ValueError('Lost transfer stop')
    a=start['at']
    first=mark['at']
    s=mark['side']
    if (not decision or not transfer(decision) or start.get('part',0) or start.get('check')
        or len(decision.get('jaw_goal_W_mm',[]))!=8 or s not in SIDES
        or mark['owner']!=a or (prior is None and first!=k)
        or not a<first<=k<mark['until']==min(first+start['settle'],a+start['travel']+start['settle'])
        or not commands[first].get('save') or rec['active'] or rec['hold']
        or commands[first-1].get('status',{}).get(s)!=True
        or commands[first].get('status',{}).get(s)!=False or np.any(commands[k]['action'])):
        raise ValueError('Invalid stationary transfer interval')
    return mark

