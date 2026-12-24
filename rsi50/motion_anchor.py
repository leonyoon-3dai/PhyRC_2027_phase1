"""Recheck a known wrist between authorized translations. No support authority."""
from . import wrist_observer

SIDES=('left','right')


def _signature(w):
    """Comparable central layers only. Do not choose between ambiguous folds."""
    if w.get('source')!='forearm':return
    result={}
    for name in SIDES:
        hand=w.get(name) or {}
        if not hand.get('wrist_mm'):return
        pair=[]
        for edge in ('upper','lower','middle'):
            points=[p for p in hand.get(edge,[]) if p['near'] and p['central']]
            if not points:continue
            if edge=='middle' or len(points)!=1 or not points[0]['overlap']:return
            p=points[0]
            pair.append([edge,p['along_mm'],p['normal_mm'],p['cameras'],p['overlap']])
        if pair:result[name]=pair
    anchors=[s for s,v in result.items() if len(v)==2]
    if len(anchors)!=1:return
    side=anchors[0]
    # A separately visible opposing lip is not a second anchor. It must
    # remain compatible as well, including its camera identity.
    return {side:result[side],**result}


def matches(a,b):
    """One sensor-scale neighborhood. Never infer the motion of a material point."""
    if not a or not b or a.keys()!=b.keys():return False
    primary=next(iter(a))
    for side in a:
        if (side not in SIDES or len(a[side])!=(2 if side==primary else 1)
                or len(a[side])!=len(b[side])):return False
        if side==primary and [p[0] for p in a[side]]!=['upper','lower']:return False
        for old,new in zip(a[side],b[side]):
            if old[0]!=new[0] or old[3:]!=new[3:] or not new[4]:return False
            if not max(abs(old[j]-new[j]) for j in (1,2))<=4:return False
            if (old[1]<0)!=(new[1]<0):return False
    return True


def stable(packet):
    memory=packet.get('memory') or {}
    depths=packet.get('multi_view_evidence') or {}
    restored=packet.get('restore_test')
    if (packet.get('stage') not in ('align','enter','wrists')
        or packet.get('unresolved_opening') or packet.get('recheck_near_clearance')
        or (packet.get('progress_watch') or {}).get('branch_review')
        or ((packet.get('restore_from') or restored is not None) and not (restored or {}).get('verified'))
        or memory.get('near_cloth')!=[True,True] or depths.get('sustained')):return
    sig=_signature(packet.get('wrist_transition') or {})
    if not sig:return
    side=next(iter(sig))
    bands=memory.get('tip_bands') or {}
    if (memory.get('held_at_last_decision') not in ('check',side)
        or not all(bands.get(s) in ('above','below','hidden','straddle') for s in SIDES)
        or any(depths.get(s)!=(s==side) for s in SIDES)):return
    return sig


class Anchor:
    """A new measurement must match the same decision, never a rolling reference."""
    def __init__(self,packet,raw):
        self.origin=stable(packet)
        self.at=packet.get('step')
        self.bands=(packet.get('memory') or {}).get('tip_bands')
        self.side=next(iter(self.origin)) if self.origin else None
        self.held=(packet.get('memory') or {}).get('held_at_last_decision')
        self.enabled=bool(self.side and raw.get(self.side+'_state')==
                          ('held' if self.held==self.side else 'enveloped')
                          and raw.get('stage') in ('align','enter','wrists')
                          and not any(raw.get(s+'_state') in ('lost','held') for s in SIDES if s!=self.side)
                          and not raw.get('advance_to_hand') and not raw.get('crossing_fold')
                          and not raw.get('bilateral_now') and not raw.get('arms_bearing')
                          and raw.get('effect') not in ('blocked','ineffective','slipped'))

    def check(self,a,i,o,repeat=False):
        if not self.enabled:return
        e=a.evidence
        confirmed=set(a.approach.verifier.confirmed)
        if (e.held!=self.held or e.grip!=[True,True] or a.approach.unresolved or
            confirmed!=({self.side} if self.held==self.side else set()) or
            (a.source and not e.rechecked) or a.confirmed or a.release or
            a.status.get('sustained') or e.sides!=self.bands or
            any(a.status.get(s)!=(s==self.side) for s in SIDES)):return
        if repeat:
            # An existing support changing depth always goes to Ultra. A
            # straddle or any band transition is a separate physical event.
            latest=[x for x in reversed(e.events) if x['at']==i]
            if (self.held!='check' or self.bands[self.side]=='straddle' or len(latest)!=1
                or latest[0]!=dict(side=self.side,at=i,depth=True,
                    was=self.bands[self.side],now=self.bands[self.side])):return
        # Do not change the operator observer's previous-decision reference.
        found=_signature(wrist_observer.Observer().observe(i,o,a.depth))
        if matches(self.origin,found):
            return dict(at=i,decision=self.at,before=self.origin,now=found)
