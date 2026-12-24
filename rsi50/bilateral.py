"""Paired retention, elbow transport and central transfer in public observations."""
from . import common as c, single_support as ss, arm_transfer, arm_evidence as ae, depth_recheck, repinch_diagnostic, wrap_continuity, overhead_policy

PLAN = """Preserve verified pickup and carrying. Protect plausible paired coverage and
prioritize the best eligible stable two-grip trial before a snag or regression. Compare
the cost of re-entry with a recovered local geometry and reset. Never inherit a hold.
A023 and B024 from HITL B022 showed the right upper patch advancing with the wearerward
base motion. Sideways base travel sometimes disappeared in arm retraction. Check actual jaws.
V9.29 showed that advancing yellow trim can hide retreating blue cloth. Check both layers
on both arms and each sleeve exit separately. The ITU clip suggests easing the outer holds
after seating on both forearms, then approaching the central opening. Exact contact and force
are unknown. Test which layer moves before transporting it. No mandatory trajectory."""
PAIR = """Coverage only initiates inspection. Trace the SAME hem around each anatomical
wrist in two views through opposite-jaw motion and subsequent settling. Independent readings
are challenges, not inherited holds. If both verified now and you concur, set both held,
settled_both and bilateral_now. independent_pair can corroborate retention when depth is
occluded. A missing or stale view cannot. Otherwise identify the missing evidence. Exploit prior real
motion first. If missing, preserve the more vulnerable loop while the other tool eases tension
with both grips closed. Settle and check. Exchange roles as needed. For occlusion change the
view without dragging the fold, distinguish a sheet in front from a connected return. Do not
repeat the same inspection. Save intact gains. Use base travel toward the wearer along each
forearm, account for arm retraction. Stop feeding into a catch. Unload the tight side, let
the opposite side follow and restore the trapped fold before reloading. A new origin must
change the failed mechanism. Do not force a passage through an unobserved gap."""
ARMS = """Keep both grips while sharing load toward the elbows. Compare actual jaw, yellow hem
AND blue panel per side, slack, roll and peeling under a gentle reduction of tension. Save
before changing grip. Confirm load_test only when both forearms retain the garment through
an observed unloading and settlement. For a new opening command isolate one jaw, reobserve
actual pad separation, both sides and recoil before another action. If settling or retreating
do not release the remaining support. Support evidence is per current observation.
For central transfer distinguish the curved neck from hem and cuffs in two views. Reposition
clear of body. Before committing to the push compare a small contact probe and actual
co-motion of the intended central panel. Feed the cloth toward the chest between the forearms
with clear tool paths. Stop if it tents, catches one hand, retreats or pulls the other arm off.
Inspect two distinct cuff exits, then head through neck, shoulders, upper arms and front V.
Describe arm_response, any snag and panel motion. center_target is the visible layer or unknown.
Other physical methods remain available."""
VARIANT = {
    'A': 'Try paired forearm feed with proportional following and height compensation. '
         'Keep the sleeve mouths aligned. Test slack before a staged release.',
    'B': 'Prefer differential unloading when one side binds. Once both forearms bear '
         'the shirt, test a front approach to the central neckline-adjacent panel.'
}

def planning(lane,job):
    events=c.lines(job/'bilateral-check.jsonl')
    attempts=c.lines(job/'decisions.jsonl')
    covered=[r['at'] for r in attempts if all(r.get(s+'_state') in ('enveloped','held') for s in ss.SIDES)]
    paired=[r['at'] for r in attempts if r.get('bilateral_now') and r.get('settled_both')]
    return dict(method=PLAN,lane_hypothesis=VARIANT[lane],covered_only_or_better=covered[-4:],
                reported_pair=paired[-4:],last_inspection=events[-1:] or None,
                forearm_evidence=[dict(at=d['at'],response=d.get('arm_response'),load=d.get('load_test'),
                   center=d.get('center_target')) for d in attempts if d.get('arm_response')][-3:],
                next='Separate missing view, missed test, failed retention, jaw shortfall, snag and panel retreat. '
                'Select the best usable paired approach with an observable change. Continue after each gain.')

def _shape(packet,side):
    hand=(packet.get('wrist_transition') or {}).get(side) or {}
    wrist=hand.get('wrist_mm')
    def views(edge):
        return tuple(sorted({cam for p in hand.get(edge,[]) if p.get('central')
              and wrist and p['along_mm']>=wrist for cam in p['cameras']}))
    return views('upper'),views('lower')

def _motion(packet):
    last=packet.get('last_translation') or {}
    # Use realized travel. Unexecuted commands do not rearm the same test.
    rows=last.get('actual_W_mm')
    if rows is None or len(rows)==0:
        rows=((packet.get('executed_motion') or {}).get('actual') or {}).get('jaws_W_mm')
    if rows is None:return ()
    targets=last.get('target_W_mm')
    if targets is not None and len(targets)==len(rows):
        rows=[r if any(t) else [] for t,r in zip(targets,rows)]
    # A different axis on the same moving pair is not a new support test.
    # Only a change in which tool is probing can rearm this signal.
    return tuple(index for index,r in enumerate(rows) if any(r))

def _eligible(v,packet):
    prior=(packet.get('history') or [{}])[-1]
    if not packet.get('step') or not prior or prior.get('effect')=='slipped':return False
    if packet.get('restore_from') and not packet['memory'].get('restore_checked'):return False
    if not v.grip or not all(v.grip):return False
    if packet['stage'] not in ('align','enter','wrists','arms','check'):return False
    # A candidate is a reason to inspect. Never turn two disconnected samples into proof.
    return all(prior.get(s+'_state') in ('enveloped','held') or
               packet.get('multi_view_evidence',{}).get(s) or all(_shape(packet,s))
               for s in ss.SIDES)

def _same_unresolved(v,side,signature,i):
    # A different actuator moved, but no new test of this already disputed
    # loop took place. Defer only speculative previews. Never infer a hold.
    old=v.unresolved_tests.get(side)
    if not old or old['signature']!=signature:return False
    frames=[x for t,x in v.arm.ring if old['step']<t<=i]
    if (len(frames)!=i-old['step'] or not frames or
            not all(x and all(x['closed']) for x in frames)):return False
    j=old['opposite']
    if not any(x['travel'][j] for x in frames):return True
    # An unexecuted request may register as a travel command. Only suppress
    # speculative duplicate inspections, never reuse a positive wrist verdict.
    path=[p[j] for t,p,_ in getattr(v,'frames',()) if old['step']<=t<=i]
    return len(path)==len(frames)+1 and all((p==path[0]).all() for p in path[1:])


def inspect(v,packet,*,adaptive=False):
    """Run before the operator, only on changed physical evidence. No credit here."""
    i=packet['step']
    if adaptive:depth_recheck.remember(v,packet)
    if not _eligible(v,packet):return {}
    protected=bool((packet.get('last_translation') or {}).get('transfer_stop'))
    if (not protected and packet['memory'].get('held_at_last_decision') in ('both','arms')
        and len(v.confirmed)==2 and not ss._alerts(packet)):
        return {}
    rows=[r for r in v.frames if r[0]>=(v.grip_change or 0)]
    if len(rows)<3 or rows[-1][0]!=i:return {}
    # A before image, actual travel and at least one later observation are necessary.
    if not any((p!=rows[0][1]).any() for _,p,_ in rows[1:-1]):return {}
    geometry={s:ss._corroboration(s,packet,v.brackets,max(rows[0][0],v.since.get(s,0))) for s in ss.SIDES}
    # A restored depth ray may restart the short retention tracker. A new
    # physical test in this episode still merits two *current* readings.
    # Keep frozen tests, loss, grip and restoration gates unchanged.
    if adaptive and all(geometry.values()) and not protected:
        probe=depth_recheck.candidate(v,packet)
        if probe:
            key,proof=probe
            if not hasattr(v.arm,'pair_tests'):v.arm.pair_tests=set()
            if key in v.arm.pair_tests:
                return {s:dict(status='unchanged',reason='Already inspected this physical test. '
                               'No new retention credit.') for s in ss.SIDES}
            with depth_recheck.pictures(v,proof):
                readings=_read(v,packet,geometry,True,adaptive)
            if all(v.previews.get(s,(None,None))[1] for s in ss.SIDES):
                v.arm.pair_tests.add(key)
            v.arm.pair_test=proof
            return readings
    return _read(v,packet,geometry,protected,adaptive)


def _read(v,packet,geometry,force,adaptive):
    i=packet['step']
    results={}
    joint=all(geometry.values())
    for side,evidence in geometry.items():
        if not evidence:
            results[side]=dict(status='need_view',reason='Reveal a same-side return below and above the arm. Check for occlusion or an intervening bridge.')
            continue
        if not joint:
            # An explicit single claim is still independently reviewed by the normal path.
            results[side]=dict(status='candidate',reason='Protect this side. Resolve the missing opposite view first.')
            continue
        # Respond to a new kind of evidence or a changed testing hand. A new
        # tick, a different vector on the same hand or camera jitter is insufficient.
        signature=(side,evidence.split(' at ')[0],tuple(bool(x) for x in _shape(packet,side)),
                   _motion(packet),v.grip_change,v.since.get(side))
        view=(signature[1],_shape(packet,side),v.grip_change,v.since.get(side),
              bool((packet.get('multi_view_evidence') or {}).get(side)))
        if not force and _same_unresolved(v,side,view,i):
            results[side]=dict(status='unchanged',reason='No new opposite test for the disputed loop. Reassess changed contact or view. No retention credit.')
            continue
        if not force and signature in v.screened:
            reason=('No new completed probe for this evidence. No current verdict or retention credit.'
                    if adaptive else v.screened[signature])
            results[side]=dict(status='unchanged',reason=reason)
            continue
        error,report=v.preview(i,side,packet)
        reason=(error or report['reason'])[:240]
        if report:
            v.screened[signature]=reason
            v.unresolved_tests.pop(side,None)
            if (report.get('verdict')=='unverified' and report.get('settled_now')
                and report.get('opposite') in ('R0','R1')):
                v.unresolved_tests[side]=dict(step=i,signature=view,opposite=int(report['opposite'][1]))
            if report.get('verdict')=='lost':
                v.since[side]=i
        results[side]=dict(status='unverified' if error else 'verified_now',reason=reason)
    # A new verified side needs a current partner, never combine two old approvals.
    if joint and any(x['status']=='verified_now' for x in results.values()):
        for side,entry in results.items():
            if entry['status']=='unchanged':
                v.unresolved_tests.pop(side,None)
                error,report=v.preview(i,side,packet)
                entry.update(status='unverified' if error else 'verified_now',
                             reason=(error or report['reason'])[:240])
    return results

def _pair(v):
    reports=[v.previews.get(s,(None,None)) for s in ss.SIDES]
    return (all(not err and r and r['verdict']=='confirmed' for err,r in reports)
          and {r['supporting'] for _,r in reports}=={'R0','R1'})

def prepare(a,packet,schema):
    if packet['stage'] not in ('check','align','enter','wrists','arms','grasp','sleeves','head','finish'):
        return schema
    v=a.approach.verifier
    prior=packet['memory'].get('held_at_last_decision')
    restoring=packet.get('restore_test') or {}
    open_probe=restoring.get('arm_probe')
    if 'upper_hem' in packet or ae.direct_mode(packet):
        v.arm.upper=not v.arm.advanced and getattr(a,'wrist_mode','adaptive')=='adaptive'
    route=packet.get('rear_route') or {}
    v.arm.rear=bool(v.arm.upper and route)
    v.arm.deep=getattr(a,'wrist_mode','adaptive')=='adaptive' and ae.mission(packet)
    central=v.arm.deep and v.arm.rear and ae.center_mode(packet)
    v.arm.direct=central and ae.direct_mode(packet)
    v.arm.left_lane=packet['lane'] if v.arm.direct and ae.left_regrip(packet) else None
    v.arm.working=bool(v.arm.direct and ae.working_mode(packet))
    first_open=(v.arm.direct and v.arm.direct_at is not None and not v.arm.detached
                and v.grip==[True,False] and v.arm.origin==v.arm.direct_at)
    v.arm.center=(route.get('center_target') or dict(at=packet['step'],clear_candidate=False)) if central else None
    if v.arm.left_lane and not ae.left_scope(v.arm.center,v.arm.left_lane):
        # A missing or old right-side estimate is not an alternative left-side contact.
        v.arm.center=dict(at=packet['step'],left_regrip=True,left_limit_mm=ae.LEFT_LIMIT[v.arm.left_lane],clear_candidate=False)
        route['center_target']=v.arm.center
    left_probe=bool(v.arm.left_lane and route.get('phase')=='approach' and
                    route.get('free_tool')=='R1' and route.get('review_ready'))
    if not v.arm.rear:v.arm.clear_route()
    if open_probe:
        restoring['arm_instructions']=ae.REAR_PROBE if v.arm.rear else ae.RESTORE
        if left_probe:restoring['arm_instructions']=ae.HIGH_LEFT_PROBE
        if not first_open and restoring['pending'] and restoring['command_sent'] and restoring['jaw_motion']:
            why,report=v.arm.review(v,packet['step'],restoring['pending']['at'],restore=True)
            work=bool(v.arm.working and getattr(v.arm,'working_clear',False))
            restoring['fresh_forearms']=not why or work
            if work:restoring['working_support']=True
            restoring['arm_review']=why or report['reason']
    both=prior in ('both','arms') and set(v.confirmed)==set(ss.SIDES)
    wrap_continuity.observe_origin(v,packet)
    wrapped=packet.get('wrap_context') or {}
    continued=bool(wrapped.get('pair') and not wrapped.get('exposed') and v.grip==[True,True])
    upper=v.arm.upper and v.arm.origin is not None
    preview=None
    # Pure paired lift/feed is a closed manipulation, not a request to open.
    # Only a genuinely delivered relief or capture can ask for load approval.
    skip_load=(continued and not v.arm.repinch and (wrapped.get('prior_test') in ('lift','feed') or overhead_policy.closed_tail(a,packet)))
    if first_open:
        # A direct release is a local observation baseline only. Independently
        # inspect opening even before the first open-arm restore probe.
        preview=v.arm.preview(v,packet)
    elif (upper and not skip_load and not open_probe and v.grip and any(v.grip)
            and not (ss._alerts(packet)-{'retention evidence changed','retention evidence occluded','no longer brackets'})
            and not (packet.get('last_translation') or {}).get('transfer_stop')
            and (not packet.get('restore_from') or packet['memory'].get('restore_checked'))):
        # The old pair permits asking, never a current hold. A projected
        # occlusion is precisely when a new independent view may help.
        preview=v.arm.preview(v,packet)
    reviewed=preview and (preview['status'] in ('confirmed','unverified') or
                         (v.arm.working and preview['status']=='working' and preview.get('working_support')))
    adaptive=getattr(a,'wrist_mode','adaptive')=='adaptive'
    readings={} if v.arm.transferred or reviewed or continued else inspect(v,packet,adaptive=adaptive)
    if (not upper and (both or _pair(v)) and v.arm.origin is not None and not v.arm.transferred
            and not open_probe and v.grip and all(v.grip) and not ss._alerts(packet)
            and not any(r['status']=='unverified' for r in readings.values())
            and not (packet.get('last_translation') or {}).get('transfer_stop')
            and (not packet.get('restore_from') or packet['memory'].get('restore_checked'))):
        preview=v.arm.preview(v,packet)
    proof=getattr(v.arm,'pair_test',None)
    extra={'recheck':proof} if adaptive and proof and proof['at']==packet['step'] else {}
    if readings:
        c.add(a.folder/'bilateral-check.jsonl',dict(at=packet['step'],sides=readings,pair_review=_pair(v),**extra))
    item=dict(current=readings,independent_pair=_pair(v),continued_pair=bool(both and not ss._alerts(packet)),
              policy=PAIR,**extra)
    restore_tool=repinch_diagnostic.restored_tool(packet) if v.arm.upper else None
    if (central and packet.get('restore_from') and packet['lessons'][0].get('center_recheck')
            and v.grip and all(v.grip) and not getattr(a,'opening_record',None)):
        restore_tool='R1'
    if restore_tool:item['recheck_repinch']=restore_tool
    if preview:item['forearm_preview']=preview
    if readings or prior or packet['stage'] in ('wrists','arms','grasp','sleeves','head','finish'):
        data=arm_transfer.context(packet,a.history,packet['lane'])
        if data:
            if getattr(a,'wrist_mode',None)=='independent':data.pop('plan',None)
            item['motion']=data
    if getattr(a,'wrist_mode',None)!='independent':
        item['hypothesis']=VARIANT[packet['lane']]
    if continued:
        item['policy']=('Preserve apparent wrap. Avoid a wrist-only claim. Use the closed upper test with '
            'wrists and enveloped for coverage. Use a new settled unloading review to prove BOTH '
            'arms independently before releasing or claiming load. Do not inherit support.')
    packet['bilateral_check']=item
    if central:
        # The inherited transport plan describes a front route, not this
        # earlier upper-lip exchange. Keep the measured motion visible.
        packet.pop('upper_task',None)
        if item.get('motion'):item['motion'].pop('plan',None)
        item['center_exchange']=dict(v.arm.center,stage='blocked',
            advice='Protect R0. Establish a new settled pair before any grip change.')
        if v.arm.left_lane and route.get('free_tool')=='R1':
            item['policy']='Keep R0 closed and still. Move open R1 alone. Protect both arm returns and the full tool corridor.'
            item['hypothesis']=ae.LEFT_SITE[v.arm.left_lane]
            if left_probe and open_probe:item['center_exchange']['advice']=ae.HIGH_LEFT_PROBE
    if both or v.arm.origin is not None or open_probe or packet['stage'] in ae.STAGES:
        item['arm_transfer']=ae.GUIDE
        item['arm_retest']=v.arm.origin is not None
        item['arm_only']=v.arm.transferred
        item['load_policy']=ARMS
        if v.arm.rear:
            item['rear_exchange']=True
            if open_probe:item['load_policy']=restoring['arm_instructions']
        if v.arm.advanced:item['upper_complete']=True
        if upper:
            old=(v.arm.repinch.get(1) or {}).get('tested')
            repinch_diagnostic.update(v.arm,packet,preview or {},restore_tool)
            if central and old is None and 1 in v.arm.repinch:
                # Neither an ancestral grasp nor an unrelated newly held fold
                # constitutes a verified center capture.
                goal=v.arm.center
                if not (goal.get('near_target') and goal.get('at')==packet['step']
                        and (not v.arm.left_lane or ae.left_patch(goal,v.arm.left_lane))
                        and preview and preview.get('center_linked') and preview.get('R0_anchor')
                        and preview.get('center_a')!=preview.get('center_b')
                        and 'unknown' not in (preview.get('center_a'),preview.get('center_b'))
                        and (preview.get('center_evidence') or '').strip()):
                    v.arm.repinch[1].pop('tested',None)
            item['load_policy']=ae.EXCHANGE
            item['exchange']=dict(repinch={f'R{j}':dict(row) for j,row in v.arm.repinch.items()})
            if central:
                row=v.arm.repinch.get(1)
                goal=v.arm.center
                if row:
                    if row.get('tested') is not None:
                        stage,advice='linked','Keep both grips. No further upper exchange. Lead left with slack.'
                    else:
                        stage='test_capture'
                        advice=('Verify R1 contraction then test R1 alone and settle. Show actual blue coupling '
                                'at the current two-view center and undisturbed R0. No new opening.')
                elif v.arm.left_lane and route.get('free_tool')=='R1':
                    stage=route.get('phase')
                    advice=(ae.HIGH_LEFT_PROBE if left_probe and open_probe else
                            'Keep R0 fixed. Approach with open R1 from the clear overhead corridor. '
                            'Locate the backed upper lip toward the left hand. '+ae.LEFT_SITE[v.arm.left_lane]+' '
                            'Verify actual separation, both returns and straddling at pad depth in two views. '
                            'Require seated_ready and fresh independent upper_ready. Save and close R1 alone, then settle.')
                elif route.get('free_tool'):
                    stage=route.get('phase')
                    advice=('R1 alone via rear exit then overhead. Require actual separation and disengagement '
                            'before travel. Approach the live right-of-center lip, verify clear straddling from '
                            'above and fresh upper_ready. Save and close alone with a neutral segment.')
                elif (not v.arm.center_once and goal.get('clear_candidate') and goal.get('old_inner')):
                    stage='unload'
                    advice=('Test only R1 closed with R0 fixed, then neutral. Only fresh confirmed inner_upper '
                            'R1 lower_free with both retained, secure R0 and clear two-view backed center '
                            'can permit saving and opening R1 alone with a separate neutral segment.')
                else:
                    stage='blocked'
                    advice='Never release into an uncertain target. Reveal the center or use a closed left feed.'
                item['center_exchange'].update(stage=stage,advice=advice)
                item['load_policy']=advice
            if v.arm.rear and v.grip and sum(v.grip)==1:
                phase=route.get('phase')
                if phase in ('withdraw','raise','approach','return'):
                    v.arm.remember(v,phase)
                item['exchange']['rear_test']=(
                    'Only the open jaw moves. Use wrists without support claims in transit. '
                    'A deliberate free-tool movement followed by neutral settlement can show '
                    'continued non-carriage and retention. Obtain two views of both returns and '
                    'an isolated upper target. If a new view or test is planned but the visible '
                    'sections may not change, set request_review for the next observation.')
        item['prior_pair']=both
        last=getattr(a,'opening_record',None)
        if last:
            j,at,dist=last
            current=packet['actual'].get('finger_origin_spacing',[])
            closed=packet.get('closed',[])
            separated=bool(len(current)==len(closed)==2 and not closed[j][0] and current[j]>dist)
            item['last_release']=dict(at=at,jaw=f'R{j}',before_mm=dist,now_mm=current[j] if len(current)==2 else None,
                                      separation_observed=separated)
            if upper:
                eligible=reviewed and (preview.get('post_open_clear') if first_open
                                         else preview['status']=='confirmed')
                if (separated and eligible
                        and preview['event']=='release' and preview['tool']==f'R{j}'
                        and preview['before']>=at and preview['open_clear']):
                    v.arm.detached=(j,at)
                    v.arm.remember(v,'released')
                item['last_release']['detached']=v.arm.detached==(j,at)
                if v.arm.direct and v.arm.direct_at==at and not all(v.grip or ()):
                    last=item['last_release']
                    last['route_only']=True
                    advice=('R1 visibly clear, wraps observed. Keep R0 fixed. Make one clear manual R1 '
                            'withdrawal with enough rear and outward displacement, then neutral. Check both '
                            'wraps again. No inherited load or restore claim.' if last['detached'] and open_probe
                            else item['load_policy'] if last['detached'] else
                            'No travel. Inspect actual pad opening and both loops. If still settling, use '
                            'a neutral segment and request_review. If unresolved, protect R0 and branch.')
                    item['center_exchange']['advice']=item['load_policy']=advice
        return c.fields(**schema['properties'],load_test=c.BOOL,arm_response=c.TEXT,center_target=c.TEXT)
    return schema

def opening(d,packet):
    closed=[bool(r[0]) for r in packet.get('closed',[])]
    if len(closed)!=2:return set()
    return {j for seg in d.get('segments',[]) for j,row in enumerate(seg['robots'])
            if row[8]<-.5 and closed[j]}

def record(a,d,packet):
    if d.get('close_run') or 'bilateral_check' not in packet:return
    moving=opening(d,packet)
    if len(moving)==1:
        j=next(iter(moving))
        a.opening_record=(j,packet['step'],packet['actual']['finger_origin_spacing'][j])
        if (j==1 and ae.direct_mode(packet) and ae.center_mode(packet)
                and getattr(a,'wrist_mode',None)=='adaptive'
                and (packet.get('direct_open') or {}).get('allowed') is True):
            arm=a.approach.verifier.arm
            if not arm.advanced and not arm.center_once:
                arm.direct_at=arm.origin=packet['step']
                arm.center_once=True
                arm.detached=None
                arm.release_review=None
                arm.clear_route()
    if 'exchange' in packet['bilateral_check']:
        arm=a.approach.verifier.arm
        for j,kind in set(ae.switches(d,[bool(x[0]) for x in packet['closed']])):
            if kind=='close':
                arm.repinch[j]=dict(at=packet['step'],before_mm=packet['actual']['finger_origin_spacing'][j])
            else:
                arm.repinch.pop(j,None)
                if j==1 and 'center_exchange' in packet['bilateral_check']:arm.center_once=True

def check(d,packet):
    if d.get('close_run') or 'bilateral_check' not in packet:return
    ctx=packet['bilateral_check']
    screen=ctx.get('forearm_preview') or {}
    working=(ae.working_mode(packet) and screen.get('working_support') is True
             and screen.get('at')==packet.get('step') and screen.get('status') in ('confirmed','working')
             and not (packet.get('wrap_context') or {}).get('exposed') and ae.unclaimed(d))
    if ae.direct_mode(packet) and ae.center_mode(packet):
        last=ctx.get('last_release')
        if (packet.get('rear_route') or {}).get('free_tool')=='R1':
            if ae.working_mode(packet) and (d.get('effect')=='slipped' or
                    any(d.get(s+'_wrap')=='outside' or d.get(s+'_state')=='lost' for s in ss.SIDES)) and any(
                    any(x['robots'][1]) for x in d.get('segments',())):
                return 'Direct exit or slip. Interrupt R1 routing and protect R0.'
            if (packet.get('wrap_context') or {}).get('exposed') and any(
                    any(x['robots'][1]) for x in d.get('segments',())):
                return 'An exposed arm interrupts routing. Protect R0 and branch.'
            if last and last.get('route_only') and (not last.get('detached') or
                    not last.get('separation_observed')) and any(any(x['robots'][1]) for x in d.get('segments',())):
                return 'R1 disengagement or both current loops remain unverified. Stay neutral or branch.'
            if not d.get('arms_bearing') and (d.get('bilateral_now') or any(
                    d.get(s+'_state')=='held' for s in ss.SIDES)):
                return 'Routing clearance grants no wrist hold. Use wrists without held claims.'
    if ctx.get('rear_exchange') and (packet.get('restore_test') or {}).get('arm_probe'):
        closed=[bool(x[0]) for x in packet.get('closed',[])]
        if (len(closed)!=2 or sum(closed)!=1 or d.get('use_pickup_transport') or d.get('lift_probe')
                or d.get('jaw_goal_W_mm') or any(d.get('r0_feed_W_mm_roll_deg',[]))
                or any(any(row[:8]) and closed[j] or row[8] for seg in d.get('segments',[])
                       for j,row in enumerate(seg['robots']))):
            return 'For open restoration use only the free jaw manually. Keep the other still and both grip commands unchanged.'
    goal=ctx.get('center_exchange')
    if goal or ae.center_mode(packet) or screen.get('exchange_site')=='inner_upper':
        closed=[bool(x[0]) for x in packet.get('closed',[])]
        if len(closed)!=2:return 'No grip state. Preserve grip.'
        actions=set(ae.switches(d,closed))
        if actions:
            if not (goal and ae.center_mode(packet) and ctx.get('rear_exchange') and 'exchange' in ctx):
                return 'Only the explicit center exchange with rear clearance allows this switch.'
            if ae.left_regrip(packet) and (actions!={(1,'close')} or not ae.left_patch(goal,packet['lane'],closing=True)):
                return 'Require fresh two-view seating of open R1. '+ae.LEFT_SITE[packet['lane']]
            if (1,'open') in actions and (goal['stage']!='unload' or screen.get('moved_tools')!=['R1']):
                return 'Protect the pair. Require one new isolated closed R1 unloading before release.'
            if (1,'close') in actions and goal['stage']!='approach':
                return 'Require overhead arrival at the center from the verified rear route.'
            why=ae.center_action(d,closed,screen,goal,packet['step'],lane=packet.get('lane'))
            if why:return why
        if (goal and goal.get('stage')=='test_capture' and d.get('stage') in ('grasp','sleeves','head','finish')):
            return 'Verify the central R1 purchase before transferring.'
    if 'exchange' in ctx:
        closed=[bool(x[0]) for x in packet['closed']]
        if len(closed)!=2:return 'Missing grip state. Protect and branch.'
        actions=set(ae.switches(d,closed))
        gap=packet.get('actual',{}).get('finger_origin_spacing') or []
        motion={j for seg in d.get('segments',[]) for j,r in enumerate(seg['robots']) if any(r[:8])}
        helper=bool(d.get('jaw_goal_W_mm') or d.get('lift_probe') or d.get('use_pickup_transport')
                    or any(d.get('r0_feed_W_mm_roll_deg',[])))
        if not all(closed) and (helper or any(closed[j] for j in motion)):
            return 'Keep the secure tool fixed. Approach with manual motion of the free jaw only.'
        if actions and ctx.get('rear_exchange') and not all(closed):
            route=packet.get('rear_route') or {}
            if (not route.get('review_ready') or route.get('phase') not in ('approach','return')
                    or route.get('free_tool')!=f'R{closed.index(False)}'):
                return 'Complete the clear rear exit, lift and return before a new isolated pinch.'
        if actions or d.get('arms_bearing'):
            if screen.get('at')!=packet['step'] or (screen.get('status')!='confirmed' and not working):
                return 'Require a fresh independent retained pair through unloading or release. Keep grips unchanged.'
            if actions and len(gap)!=2:return 'No measured pad spacing. Preserve grips.'
            why=ae.exchange_error(d,screen,closed,working=True) if working else ae.exchange_error(d,screen,closed)
            if why:return why
        last=ctx.get('last_release')
        if (last and not all(closed) and (not last['separation_observed'] or not last.get('detached'))
                and (actions or motion)):
            return 'Need visible separation and independent disengagement. Stay still for recoil or branch.'
        for tool,row in ctx['exchange']['repinch'].items():
            j=int(tool[1])
            if not closed[j] or not repinch_diagnostic.contracted(row,gap,j):
                if actions or d.get('arms_bearing') or motion or helper:
                    return 'No pad contraction after regrasp. Hold and inspect, or branch.'
            if actions and (not screen.get(tool+'_upper_linked') or not row.get('tested')):
                return 'Verify the new upper pinch under actual motion before exchanging the opposite grip.'
            if (not row.get('tested') and (motion-{j} or helper)
                    and not repinch_diagnostic.closed_probe(d,packet,row,j)):
                from . import paired_lift
                if paired_lift.permits(d,packet):continue
                if row.get('diagnostic'):
                    return ('Both closed. Hold the tested grip fixed. Use wrists without support claims, '
                            'one movement of the opposite jaw only and a neutral tail, or branch.')
                return 'Use a gentle manual test of the reclosed jaw alone, settle and inspect the upper layer.'
    if (screen and (screen.get('at')!=packet.get('step') or screen.get('status')!='confirmed')
            and opening(d,packet)):
        return 'Preserve both grips until a settled forearm test is independently confirmed at this observation.'
    if screen.get('status')=='working' and any(d.get(k) for k in ('arms_bearing','bilateral_now','load_test','settled_both')):
        return 'Working coverage is for routing only. No load or bilateral credit.'
    if d.get('arms_bearing') and screen.get('status') in ('unverified','unchanged'):
        return 'Forearm support is unverified. Keep both grips and resolve the independent observation first.'
    if d.get('bilateral_now') and any(x['status']=='unverified' for x in ctx.get('current',{}).values()):
        return 'A current independent review is unresolved. Preserve coverage and obtain new evidence.'
    if 'load_policy' in ctx and not (d.get('arm_response') or '').strip():
        return 'Report the effect on both arms and any trapped layer or unresolved occlusion.'
    if ctx.get('arm_only') and d.get('bilateral_now') and not d.get('arms_bearing'):
        return 'After transfer, both arms need a current independent load review.'
    if d.get('arms_bearing') and not ((ctx.get('prior_pair') or ctx.get('arm_retest')) and d.get('load_test') and d.get('arm_response','').strip()):
        return 'First establish both wrists. Verify retention under reduced tension before claiming arm load.'
    if d.get('bilateral_now') and packet.get('restore_from') and not packet['memory'].get('restore_checked'):
        return 'First establish a live restored response. Reobserve the settled pair before using it.'
    if d.get('stage') in ('grasp','sleeves','head','finish') and not d.get('arms_bearing'):
        return 'Require an independent current forearm load test before central or sleeve transfer.'
    if ctx.get('arm_only') or (packet.get('restore_test') or {}).get('arm_probe'):
        # A close-then-open sequence must not bypass the single-jaw release guard.
        closing={j for seg in d.get('segments',[]) for j,row in enumerate(seg['robots'])
                 if row[8]>.5 and not packet['closed'][j][0]}
        if closing and not working and (len(closing)!=1 or not d.get('save') or not d.get('arms_bearing') or
                        not d.get('bilateral_now') or
                        any(any(row[:8]) or row[8]<-.5 for seg in d['segments'] for row in seg['robots'])):
            return 'Regrasp one jaw in isolation after a fresh arm test. Save and inspect before moving.'
    openings=opening(d,packet)
    if not openings:return
    if 'upper_hem' in packet and not all(x[0] for x in packet['closed']):
        return 'Never release the last closed grip. Reacquire secure contact before any further opening.'
    if len(packet['actual'].get('finger_origin_spacing',[]))!=2:
        return 'Missing pad spacing. Preserve both grips.'
    previous=ctx.get('last_release')
    if previous and previous['jaw']!=f'R{min(openings)}' and not previous['separation_observed'] and not all(r[0] for r in packet['closed']):
        return 'No actual separation observed after the first open command. Verify pad motion and retained support.'
    if not d.get('arms_bearing') or not d.get('bilateral_now') or not d.get('load_test'):
        return 'Preserve both holds until paired retention and the forearm unloading test are established.'
    if (not d.get('save') or d.get('use_pickup_transport') or any(d.get('r0_feed_W_mm_roll_deg',[]))):
        return 'Save the loaded state and use a direct isolated opening with no feed or helper.'
    if len(openings)>1 or any(any(row[:8]) or row[8]>.5 for seg in d['segments'] for row in seg['robots']):
        return 'Open one jaw in isolation. Observe unloading, retreat and seating before moving or opening the other.'
