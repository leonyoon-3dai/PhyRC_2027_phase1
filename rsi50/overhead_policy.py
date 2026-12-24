"""HITL objective for the adaptive A/B policy. No role in awarding support or score."""
from pathlib import Path
from . import common as c

MISSION='overhead-v28'
TARGET=('After both wrists are covered, keep two distinct blue-backed points of the same long yellow '
        'upper lip between the wrists. Both tools ABOVE the arms, on the inner sides. Preserve a valid '
        'purchase, raise the panel clear of both fists together, then keep the height and feed toward '
        'the elbows using both bases. Look for retained blue and stripe travel on each arm.')
RECOVERY=('If low or outside, avoid lower or sideways traction. Use an actual unloading test. '
          'After independent load approval save, open ONE free grip, withdraw behind the mannequin, '
          'rise outside the arm envelope, approach the inner lip from above. If inaccessible change '
          'the failed contact or branch before the fold. Keep valid gains. No inherited release authority.')
NEXT=('Protect seated arms. Transfer to the central panel, separate cuff exits, head through neck, '
      'shoulders and front V. Reproduce the complete route from zero.')
REFERENCE=('HITL interpretation of PhyRC official 21-28s and ITU Aksoy 5.5-9s: carry the upper edge '
           'high over the fists onto the forearms. Exact contact layers and force are unobserved. '
           'Use live RGB-D, never reference timings or prior approval.')
TOOLS=('R0','R1')

def for_launch(job,lane,test,lessons,source):
    """A sealed user objective survives a missing optional lesson. Never repair provenance."""
    from . import ab_launch as ab
    v34=ab.PACKAGE==c.HOME/'code-v34'
    v35=ab.PACKAGE in (c.HOME/'code-v35',c.HOME/'code-v36')
    v37=ab.PACKAGE==c.HOME/'code-v37'
    v32=v37 or v35 or v34 or ab.PACKAGE==c.HOME/'code-v32'
    v33=ab.PACKAGE==c.HOME/'code-v33'
    v31=v33 or v32 or ab.PACKAGE==c.HOME/'code-v31'
    v30=v31 or ab.PACKAGE==c.HOME/'code-v30'
    if (test.get('mode')!='adaptive' or lane not in ('A','B') or not v30 and ab.PACKAGE not in (c.HOME/'code-v28',c.HOME/'code-v29')
            or Path(job).parent!=ab.dirs(lane)/'runs'):return lessons
    v29=v30 or ab.PACKAGE==c.HOME/'code-v29'
    if v29:
        from . import elbow_launch
        if lessons and isinstance(lessons[0],dict) and lessons[0].get('paired_diagnostic'):
            from . import diagnostic_origin
            diagnostic_origin.require(job,source,lessons,test)
        else:elbow_launch.require(job,source)
    source=source or {}
    if source.get('parent_lane',lane)!=lane:
        # Only a validated one-time transfer has the foreign label.
        from . import cross_origin as cross
        if (lane!='B' or job.name!='000050' or source.get('origin_label')!=cross.A036_LABEL or
                not cross.a036_source(c.HOME,source)):raise ValueError('Unverified overhead origin')
    result=[dict(x) if isinstance(x,dict) else x for x in lessons]
    head=result[0] if result and isinstance(result[0],dict) else {}
    if v31:
        for i,row in enumerate(result):
            if isinstance(row,dict) and 'paired_lift' in row:
                from . import post_wrap
                if i or not v35 or not post_wrap.paired_assignment(job,lane,source,row,test):
                    raise ValueError('Invalid paired-lift assignment')
            if isinstance(row,dict) and (row.get('left_regrip') or row.get('center_shift') or row.get('seated_close')):
                from . import center_shift
                if (i or not (v37 and center_shift.left_assignment(job,lane,source,row,test)
                              or v33 and center_shift.assignment(job,lane,source,row,test)
                              or v34 and center_shift.seat_assignment(job,lane,source,row,test))):
                    raise ValueError('Wrong origin for the shifted overhead approach')
            if isinstance(row,dict) and row.get('working_support') is True and (
                    not v32 or lane!='B' or int(job.name)<56 or i):
                raise ValueError('Working support is local to B056 and its adaptive successors')
            if isinstance(row,dict) and 'direct_release' in row and (
                    i or not elbow_launch.direct_assignment(job,lane,test,row,source)):
                raise ValueError('One-time release requires its exact initial assignment')
        if head.get('operator_update') and not head.get('exchange_lineage') and not head.get('mission_source'):
            # Explicit instructions supersede inherited missions. Never replace
            # their wording or silently promote one into a release assignment.
            c.write(job/'overhead-assignment.json',dict(lane=lane,job=int(job.name),mission=head.get('upper_mission'),
                    reason='explicit HITL',slot=test.get('slot'),source_lane=source.get('parent_lane',lane),
                    constraints='live views only, no inherited support'))
            return lessons
    if (head.get('upper_mission')==MISSION and head.get('retain_wrap') is True
            and head.get('rear_entry') is True and head.get('exchange_goal') in TOOLS
            and head.get('operator_update')):
        reason='reviewed continuation' if head.get('exchange_lineage') else 'explicit HITL'
    else:
        # This is the shared strategy itself, separate from any previous job's
        # evidence. Never manufacture a reference to a signed prior assignment.
        reason='deployment default, no current task-specific mission'
        goal=head.get('exchange_goal') if head.get('exchange_goal') in TOOLS else 'R1'
        base=dict(upper_mission=MISSION,retain_wrap=True,rear_entry=True,exchange_goal=goal)
        if head.get('operator_update') and not head.get('exchange_lineage'):
            result[0]=dict(head,**base)
        else:
            result.insert(0,dict(**base,operator_update=TARGET,continuation=NEXT,
                                 next_experiment=RECOVERY,mission_source='deployment'))
    if v29:
        if result[0].get('mission_source')=='deployment':
            result[0].update(operator_update=ELBOW,continuation=AFTER)
        result[0]['post_wrap_only']=True
    if v30:
        result=elbow_launch.continue_mission(job,lane,test,result,source)
    c.write(job/'overhead-assignment.json',dict(lane=lane,job=int(job.name),mission=MISSION,
            reason=reason,slot=test.get('slot'),source_lane=source.get('parent_lane',lane),
            constraints='live views only, no inherited support'))
    return result

def activated(a,p):
    rows=p.get('lessons') or []
    r=rows[0] if rows and isinstance(rows[0],dict) else {}
    return (getattr(a,'wrist_mode',None)=='adaptive' and r.get('upper_mission')==MISSION and
            r.get('retain_wrap') is True and r.get('rear_entry') is True and r.get('operator_update'))

def _local(upper,tool):
    pos=(upper.get('jaw_then_trim') or {}).get(tool) or ()
    if len(pos)!=2:return 'unobserved'
    if 'low' in pos or 'outer' in pos:return 'low_or_outer'
    return 'inside_above' if list(pos)==['inner_upper','inner_upper'] else 'unobserved'

def prepare(a,p):
    if not activated(a,p):return
    u=p.get('upper_test') or {}
    g={k:_local(u,k) for k in TOOLS}
    route=p.get('rear_route') or {}
    w=p.get('wrap_context') or {}
    phase=(u.get('paired_lift') or {}).get('phase')
    prior=(p.get('history') or [{}])[-1]
    sent=p.get('executed_motion') or {}
    if p.get('stage') in ('sleeves','head','finish') or (p.get('bilateral_check') or {}).get('upper_complete'):
        focus='continue_dressing'
    elif route.get('free_tool'):focus='rear_overhead_exchange'
    elif w.get('exposed'):focus='recover_exposed'
    elif p.get('helper_available') or not u:focus='preserve_approach'
    elif phase in ('catch','resolve'):focus='preserve_and_resolve'
    elif phase in ('feed','settle_feed','retained_feed'):focus='feed'
    elif all(s=='inside_above' for s in g.values()):focus='paired_upper'
    elif 'low_or_outer' in g.values() and w.get('pair'):focus='change_purchase'
    else:focus='establish_geometry'
    q=dict(mission=MISSION,step=p['step'],reference=REFERENCE,objective=TARGET,recovery=RECOVERY,
           continuation=NEXT,focus=focus,geometry=g,phase=phase,prior_test=prior.get('wrap_test'),
           executed=sent.get('last_sent',[]),blocked=sent.get('blocked'),last_observed=prior.get('goal_delta'),
           instruction=('Use upper_test and actual blue motion now. Report the effect of the prior command. '
             'If departing from this phase, give the actual reason in changed_premise. No repeat of a '
             'failed low pull or a wrist-only check. Keep independent eligibility, release and clearance rules.'))
    if focus=='paired_upper':
        q['priority']='Keep both closed. Test meaningful paired elevation with a neutral tail. Preserve span and both grips. Avoid unnecessary exchange.'
    if focus=='change_purchase':
        q['priority']='A low or outer grasp is a recovery state, never the intended two-point feed. If easing moves the panel with the tool, change the contact or branch.'
    if focus=='feed':
        q['priority']='Preserve lifted height. Compare actual base, jaw, both panel fronts and stripe shifts after easing. Keep a gain on one side while solving the catch.'
    p['overhead_strategy']=q

def _moving(d):
    return [k for j,k in enumerate(TOOLS) if any(any(row['robots'][j][:8]) for row in d.get('segments',[]))]

def deviation(d,p):
    q=p.get('overhead_strategy')
    if not q or d.get('close_run') or d.get('use_pickup_transport'):return
    if d.get('effect')=='slipped' or 'lost' in [d.get(s+'_state') for s in ('left','right')]:return
    focus=q['focus']
    if focus=='elbow_transfer':return diagonal_error(d,p)
    test=d.get('wrap_test')
    moving=_moving(d)
    if focus=='change_purchase' and test in ('lift','feed') and moving:
        return 'Low or outside purchase still visible. Do not drag it toward elbows.'
    if focus=='paired_upper' and test=='lift' and len(moving)==1:
        return 'Only one tool will move in the proposed paired lift.'
    if focus=='paired_upper' and test=='unload' and not d.get('arms_bearing'):
        return 'Both purchases look high and inside. Identify the physical problem requiring relief.'
    if focus=='feed' and test=='lift' and moving:
        return 'A retained lift is already recorded. Explain why extra height is needed.'
    if (q['prior_test']==test=='unload' and focus=='change_purchase' and moving and
            d.get('goal_delta') in ('unclear','stalled','regressed','retained')):
        return 'The low contact remains unresolved. Change the physical test, contact or origin.'

def check(d,p):
    reason=deviation(d,p)
    if (reason and not (d.get('changed_premise') or '').strip() and
            not (d.get('new_mechanism') or '').strip()):
        return reason+' Specify a changed physical premise or adjust the command.'

def record(a,p,d):
    q=p.get('overhead_strategy')
    if not q:return
    c.add(a.folder/'overhead-strategy.jsonl',dict(at=p['step'],mission=MISSION,focus=q['focus'],
          geometry=q['geometry'],prior=q['prior_test'],applied_before=q['executed'],
          observed=d.get('goal_evidence'),proposed=d.get('wrap_test'),tools=_moving(d),branch=d.get('selected_slot'),
          deviation=deviation(d,p),basis=d.get('changed_premise') or d.get('new_mechanism')))

def closed_tail(a,p):
    """A neutral look after a fully closed lift/feed does not ask to unload either jaw."""
    if not activated(a,p) or (p.get('wrap_context') or {}).get('prior_test')!='settle':return False
    history=p.get('history') or []
    if not history or history[-1].get('wrap_test')!='settle':return False
    for d in reversed(history):
        rows=[r for s in d.get('segments',[]) for r in s['robots']]
        if d.get('arms_bearing') or any(r[8] for r in rows):return False
        if d.get('wrap_test')!='settle':return d.get('wrap_test') in ('lift','feed')
        if (d.get('jaw_goal_W_mm') or any(d.get('r0_feed_W_mm_roll_deg',[])) or d.get('lift_probe')
            or d.get('use_pickup_transport') or not rows or any(any(r) for r in rows)):return False
    return False

ELBOW=('Post-entry only. Both hands have previously been covered. Verify current contact in the '
        'useful closed motion itself. Protect real later progress. Retain two inside upper yellow '
        'purchases with blue backing. Once elevated, deliver toward the elbows along the downward '
        'forearm slopes with both bases. Maintain safe relative clearance rather than fixed world Z. '
        'Judge retained lower-band, broad blue and stripe motion independently on each arm.')
AFTER=('Protect seated arms. Transfer to the central panel, separate cuff exits, head through neck, '
       'shoulders and front V. Save for later reproduction. No reset or pre-entry branch.')
SOURCES=('HITL from official rear view 24.9-25.9s and ITU Aksoy 6.6-8.2s: carry the lifted opening '
         'onto the forearms. The hanging panel spreads out. The amount of lowering is a hypothesis. '
         'Neither footage nor prior coverage grants support, force or release evidence.')

def apply_transfer(a,p,o,event):
    if not activated(a,p) or not p['lessons'][0].get('post_wrap_only'):return
    from . import elbow_transfer
    q=p.get('overhead_strategy')
    if not q:return
    q.update(objective=ELBOW,continuation=AFTER,reference=SOURCES)
    row=elbow_transfer.prepare(a,p,o)
    if not row:return
    c.add(a.folder/'elbow-transfer.jsonl',row)
    # Retain the independent evidence, replace the obsolete second lift cue.
    # No change to contact, opening or review authorities.
    if not row.get('active') or not p.get('upper_test'):return
    phase=row['phase']
    u=p['upper_test']
    if event is not None:
        event.pop('paired_lift',None)
        event.update(focus=phase,transfer_phase=phase)
    u.pop('paired_lift',None)
    u.update(focus=phase,next_check=row['advice'])
    p['bilateral_check']['hypothesis']=ELBOW
    route=p.get('rear_route') or {}
    if route.get('phase')=='loaded' and not route.get('free_tool'):
        route['order']='Protect both closed grips. Re-entry only for a failed purchase, after current independent unloading and a saved single opening.'
    q.update(focus='elbow_transfer',phase=phase,priority=row['advice'],
        instruction=('The current elbow_transfer phase supersedes generic lift or horizontal carry advice. '
          'Use wrap_test feed for the closed approach to the arms, including A height easing. '
          'Use unload only for a deliberate isolated relief test for a possible exchange. '
          'Do not claim load. Use wrists and enveloped on current coverage. One live, '
          'meaningful closed test with a neutral tail on restore. Check actual jaws and central '
          'lower travel after any motion. Explain a changed premise for a different physical test. '
          'Stop if clearance or retention is at risk. Branch only after both wrists entered.'))

def diagonal_error(d,p):
    if p.get('left_transfer'):return
    row=p.get('elbow_transfer') or {}
    if not row.get('active') or row.get('phase') not in ('ease_height','diagonal','follow_slope'):return
    if (d.get('wrap_test') not in ('feed','lift') or d.get('arms_bearing') or
            d.get('effect') in ('slipped','blocked') or d.get('close_run')):return
    goal=d.get('jaw_goal_W_mm') or []
    if len(goal)<8:
        if d.get('wrap_test')=='lift' and _moving(d):
            return 'These grips already cleared the fists. Explain why a new lift is necessary.'
        return
    if row['phase']=='ease_height':
        if any(goal[i]>=0 for i in (2,5)) or any(goal[i]>0 for i in (1,4)):
            return 'For the paired height test ease both grips without giving back forward position.'
    elif any(goal[j]>=0 or goal[j+1]>=0 for j in (1,4)):
        return 'The planned stroke should carry both grips toward the wearer in -Y and lower both in -Z along the forearms.'
