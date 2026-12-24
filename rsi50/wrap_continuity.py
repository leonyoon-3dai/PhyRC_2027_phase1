"""Track visible clothing coverage independently of grip and arm-load authority."""
from . import common as c

SIDES=('left','right')
STAGES=('check','enter','wrists','arms','grasp','sleeves','head','finish')
VIEWS=('R0_wrist','R1_wrist','R0_head','R1_head','overview')
RULES="""HITL wrap continuity overrides repetitive wrist inspection. Use the current RGB views of each anatomical wrist.
covered = blue cloth passes the fist around that arm, even when the yellow underside is hidden.
occluded = current view obstructed, uncertain = unresolved topology. Both preserve prior coverage only.
outside = the wrist itself is directly visible OUTSIDE the displaced bottom opening. Identify the camera
and the exposed wrist relative to the displaced hem in that side's evidence. Only this counts as wrist loss.
A visible striped forearm, lost depth return, exposed fingertip, or a hand emerging from its sleeve is not loss.
Use cuff for a real sleeve exit. Never call a grip slip a wrist escape. Protect any remaining wrap.
For continued coverage use enveloped, wrists, no held/settled_both/bilateral/load claim. Do not repeat a
wrist-only test. Test the useful closed contact, lift the same backed lip or feed a lifted panel with
both bases. Keep a neutral tail to observe the response. Separate actual travel from stalled cloth.
For wrap_test name the motion NOW proposed. Use unload for one closed relief before exchange or load transfer,
capture for an isolated upper grip test, lift/feed for productive paired motion. Only an independent current
settled arm-load review permits opening. For a denied test change the physical cause, contact or origin.
Preserve elbow advance through settling before moving to the central panel, two cuffs, head and shoulders."""

def enabled(lessons,mode):
    first=lessons[0] if lessons and isinstance(lessons[0],dict) else {}
    return bool(mode=='adaptive' and first.get('retain_wrap') is True and
                first.get('operator_update') and first.get('rear_entry') is True)

def prepare(a,p,schema):
    if (not enabled(p.get('lessons'),getattr(a,'wrist_mode',None)) or
            p.get('stage') not in STAGES or p.get('helper_available')):return schema
    w=getattr(a,'wrap_state',{})
    p['wrap_context']=dict(pair=all(k in w.get('protected',[]) for k in SIDES),
        protected=w.get('protected',[]),exposed=w.get('exposed',[]),
        prior_test=w.get('test'),observed=w.get('observed',{}),
        policy=RULES,authority='coverage only, never a support verdict or permission to open')
    return c.fields(**schema['properties'],wrap_test=c.enum(
        ['acquire','unload','capture','lift','feed','settle','recover','other']),
        **{s+'_wrap':c.enum(['covered','occluded','uncertain','outside','cuff']) for s in SIDES},
        **{s+'_exposure_view':c.enum(['none',*VIEWS]) for s in SIDES})

def check(d,p):
    if not p.get('wrap_context'):return
    for s in SIDES:
        state=d[s+'_state']
        outside=d[s+'_wrap']=='outside'
        if outside:
            if (d[s+'_exposure_view'] not in VIEWS or not d[s].strip() or
                    state!='lost' or d.get('bilateral_now') or d.get('arms_bearing')):
                return 'Identify the directly exposed wrist, camera and displaced hem. Mark this side lost and protect the other.'
        elif state=='lost' or d[s+'_exposure_view']!='none':
            return 'Only direct exposure outside the lower hem is wrist loss. Otherwise use view none and preserve possible coverage.'
        if d[s+'_wrap'] in ('covered','cuff') and not d[s].strip():
            return 'Describe the current blue coverage or cuff exit at that anatomical arm.'
    if d.get('close_run'):return
    if d.get('arms_bearing') and (p.get('bilateral_check') or {}).get('arm_retest'):
        screen=(p['bilateral_check'].get('forearm_preview') or {})
        if p['bilateral_check'].get('exchange') is not None and (
                screen.get('status')!='confirmed' or screen.get('at')!=p['step']):
            return 'Coverage is preserved. Require fresh independent unloading for load or opening. Continue closed work without a load claim.'

def next_state(old,d,tick):
    protected=set(old.get('protected',()))
    exposed=set(old.get('exposed',()))
    observed=dict(old.get('observed',{}))
    for s in SIDES:
        view=d.get(s+'_wrap')
        if view=='outside':
            protected.discard(s)
            exposed.add(s)
            observed[s]=tick
        elif view in ('covered','cuff') or d.get(s+'_state')=='held':
            protected.add(s)
            exposed.discard(s)
            observed[s]=tick
    return dict(protected=sorted(protected),exposed=sorted(exposed),observed=observed,test=d.get('wrap_test'))

def record(a,p,d):
    if not p.get('wrap_context'):return
    a.wrap_state=next_state(getattr(a,'wrap_state',{}),d,p['step'])
    c.add(a.folder/'wrap-continuity.jsonl',dict(at=p['step'],**a.wrap_state,
          visible={s:d[s+'_wrap'] for s in SIDES},both_held=d['bilateral_now'],
          arm_load=d['arms_bearing'],closed=p['closed']))

def observe_origin(v,p):
    """A local before-frame for an independent dual arm test. No confirmation is set."""
    ctx=p.get('wrap_context') or {}
    if (ctx.get('pair') and not ctx.get('exposed') and v.arm.upper and v.arm.origin is None
            and v.grip==[True,True] and v.frames and not v.arm.transferred
            and p.get('stage') in ('check','enter','wrists','arms') and p.get('history')
            and (not p.get('restore_from') or p['memory'].get('restore_checked'))):
        prior=p['history'][-1]
        if (prior.get('effect')!='slipped' and type(prior.get('at')) is int
                and prior['at']<p['step'] and prior['at']>=(v.grip_change or 0)):
            v.arm.origin=prior['at']

def defer_depth(a,o,prev,prior,event,cue):
    """Finish the current closed command on isolated ray flicker. Other stops stay live."""
    w=getattr(a,'wrap_state',{})
    if (not all(s in w.get('protected',()) for s in SIDES) or not a.moves or a.pending
            or a.stage!='wrists' or a.approach.unresolved or a.evidence.grip!=[True,True]
            or a.evidence.sides!=prior or set(prior)!=set(SIDES) or a.release
            or not all(bool(x[0]) for x in o['gripper_close_command']) or
            any(any(row[8] for row in move) for move in a.moves)):return False
    if event and cue!=event:return False
    if not event and cue not in ('two-view bands changed, inspect slip or occlusion',
                                  'both wrist depth bands newly sustained, check visually'):return False
    if any(bool(a.status.get(s))!=bool(prev.get(s)) and event in (
            f'new opening or depth cue at {s}; check actual layers',
            f'retention evidence changed at {s} wrist; recheck both') for s in SIDES):return True
    return not event and bool(a.status.get('sustained'))!=bool(prev.get('sustained'))
