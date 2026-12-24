"""Upper hem experiment. Observations select the next question, never permit motion."""
from . import paired_lift
TOOLS=('R0','R1')
FIELDS=('normal_mm','inward_mm')


def location(row):
    """Keep jaw and visible trim distinct. Signs describe a location, not a grasp."""
    if not row or any(row.get(k) is None for k in FIELDS):return 'unknown'
    if row['normal_mm']<=0:return 'low'
    if row['inward_mm']<=0:return 'outer'
    return 'inner_upper'


def geometry(row):
    return {k:[location(row.get(k)),location((row.get(k) or {}).get('yellow'))] for k in TOOLS}


def _right_first(p):
    """An explicit contact order applies only to the assigned lane, job and local origin."""
    src=p.get('restore_from') or {}
    if p.get('lane')!='B' or src.get('parent_lane','B')!='B':return False
    for lesson in p.get('lessons') or []:
        if not isinstance(lesson,dict) or not lesson.get('operator_update'):continue
        request=lesson.get('right_first')
        if isinstance(request,list) and all(type(v) is int for v in request) and request==[
                p.get('job'),src.get('parent_id'),src.get('parent_step')]:
            return True
    return False


def _left_first(p):
    """Only the direct assignment can change the order on this local branch."""
    src=p.get('restore_from') or {}
    lessons=p.get('lessons') or []
    if (p.get('lane')!='B' or src.get('parent_lane','B')!='B'
            or not isinstance(lessons,list) or not lessons or not isinstance(lessons[0],dict)
            or not lessons[0].get('operator_update')):return False
    request=lessons[0].get('left_first')
    actual=[p.get('job'),src.get('parent_id'),src.get('parent_step')]
    return (isinstance(request,list) and request==actual
            and all(type(v) is int and v>=0 for v in request+actual))


def _left_plan(p,bc,u,view,fresh):
    """R0 first identifies the intended exchange, not the only tool allowed to test."""
    memory=p.get('memory') or {}
    if not memory.get('restore_checked'):
        return 'restore',('R0 first. Both closed. Protect the right loop with R1 fixed. '
                'Use a clearance-safe R0 probe and neutral settling. Verify actual blue backing motion '
                'and both returns from the new views. No inherited support or opening.')
    current=bc.get('current') or {}
    disputed=any(r.get('status')=='unverified' for r in current.values())
    paired=bc.get('independent_pair') or bc.get('continued_pair')
    if disputed or not (paired or bc.get('arm_retest')):
        left=(current.get('left') or {}).get('status')
        right=(current.get('right') or {}).get('status')
        # Keep local evidence separate from the restored checkpoint's label.
        need_left=(memory.get('held_at_last_decision')=='right' or right=='verified_now'
                   or left in ('unverified','need_view') or (memory.get('tip_bands') or {}).get('left')=='hidden')
        if left=='verified_now' or memory.get('held_at_last_decision')=='left':need_left=False
        if need_left:
            measured=((p.get('retention') or {}).get('measured') or {}).get('left') or {}
            moved=((p.get('executed_motion') or {}).get('actual') or {}).get('jaws_W_mm')
            reset=(measured.get('since')==p.get('step') and measured.get('opposite_mm')==0
                   and moved is not None and len(moved)==2 and moved[1] is not None and any(moved[1]))
            cue=('Left evidence restarted despite measured R1 displacement. Do not repeat that stroke. '
                 if reset else '')
            return 'present',(cue+'Prepare R0 first. Both closed. Keep R0 fixed to reveal the left underside. '
                    'Protect the right pinch and loop. Use existing motion and settlement if visible. '
                    'If still needed, test R1 alone with clearance after a clear before view, then settle. '
                    'Track the same blue return on both arms in two views. Change sightline or branch if hidden.')
        return 'present',('Prepare R0 first. Both closed. Protect the right loop with R1 fixed. '
                'Check right retention through actual R0 movement and settling. If the left is hidden, '
                'reveal its underside, then hold R0 fixed for a separate clearance-safe R1 test. '
                'Verify both connected blue returns in two views before unloading. Avoid repeated corner motion.')
    if fresh and view.get('lower_free')=='R0' and not view.get('R0_upper_linked') and (
            view.get('tool')=='R0' and view.get('event')=='unload' and view.get('exchange_site')=='lower'):
        return 'exchange',('Check R0 first. Require your own confirmation of the unloaded lower grip '
                'and both retained returns. Save, isolate R0 opening with R1 fixed, observe pad separation '
                'and recoil. Follow rear_route for withdrawal, elevation and re-entry from above.')
    if fresh and view.get('R0_upper_linked') and geometry(u)['R0']==['inner_upper','inner_upper']:
        return None  # The independent review already finds the intended upper purchase.
    if view.get('status') in ('unverified','unchanged'):
        return 'unload',('R0 first. Preserve both grips and keep R1 fixed. Resolve the independent '
                'objection or reveal a new view before a changed low R0 relief and settlement. '
                'Verify both blue returns. No repeated static check, identical reversal or opening.')
    return 'unload',('Check R0 first. Keep R1 fixed and both grips closed. Confirm the left lower bite '
            'and both wrist loops. Ease R0 alone with clearance, then settle. Check actual slack and '
            'blue cloth retention on both arms. Require fresh independent lower_free=R0 before opening. '
            'Do not substitute an R1 release. Change the view or origin if unsafe.')


def _goal(p):
    """A current direct or inherited operator lesson names a priority, never a permission."""
    for lesson in p.get('lessons') or ():
        if (isinstance(lesson,dict) and isinstance(lesson.get('operator_update'),str)
                and lesson['operator_update'].strip() and lesson.get('rear_entry') is True
                and lesson.get('exchange_goal') in TOOLS):
            return lesson['exchange_goal']


def _other(tool):
    return 'R1' if tool=='R0' else 'R0'


def _paired(bc):
    return bool((bc.get('arm_retest') or bc.get('continued_pair') or bc.get('independent_pair'))
                and not any(r.get('status')=='unverified' for r in (bc.get('current') or {}).values()))


def _secure(p,bc,tool):
    """Only relax the ordering constraint. The independent release gate still applies."""
    view=bc.get('forearm_preview') or {}
    if (view.get('status')!='confirmed' or view.get('at')!=p.get('step')
            or not view.get(tool+'_upper_linked') or view.get('lower_free')==tool):
        return False
    repinch=(bc.get('exchange') or {}).get('repinch') or {}
    if tool in repinch:
        # Every fresh or restored regrasp must pass its own live test. A
        # preliminary diagnostic cannot exempt it, even at the correct location.
        tested=repinch[tool].get('tested')
        return type(tested) is int and 0<tested<=p['step']
    # A grip already on the inside upper lip needs no release / re-close cycle.
    # Require the independent blue co-motion assessment above AND both positions.
    u=p.get('upper_hem') or {}
    return (_paired(bc) and u.get('at')==p.get('step')
            and geometry(u)[tool]==['inner_upper','inner_upper'])


def _relief(tool):
    if tool=='R0':
        return ('R0 first. Both closed, R1 fixed. If the middle has slack, move R0 alone toward '
                'its own left forearm at unchanged height and elbowward depth. Settle. Check for '
                'sag outside the pads versus tightening across the center. Stop if clearance shrinks, '
                'cloth hooks the housing or a loop peels. Change view, relieve axial tension safely '
                'or branch to an earlier approach instead of moving closer.')
    return ('R1 first. Both closed, R0 fixed. Preserve its upper pinch and blue panel. '
            'Ease R1 alone with clearance, then settle. Check if R1 already carries the same inner '
            'upper lip and blue or unloads a low or outside fold. Stop on recoil or peeling. '
            'If R0 tension hides the left return, change sightline or recover a less taut origin.')


def _pending_grip(repinch):
    for tool,row in repinch.items():
        if row.get('tested'):continue
        if row.get('diagnostic') is True:
            other=_other(tool)
            return 'unload',('Closed diagnostic only. Keep '+tool+' fixed. Both closed. Ease '+other+
                    ' alone with clearance in one short manual move or one single translation, then '
                    'neutral settling. Use wrists, no held, bilateral, load or opening claim. '
                    'Verify both returns and '+tool+' upper blue coupling independently. Stop and '
                    'report any real slip. This diagnostic never authorizes a grip change.')
        return 'test_capture',('Inspect the '+('restored ' if row.get('restored') else '')+
                tool+' purchase. Both closed. Manually test '+tool+' alone for upper blue co-motion '
                'with '+_other(tool)+' fixed, then settle. Require an independent check. '
                'No release. Protect or branch on recoil.')


def _assigned(p,bc,goal):
    if not _paired(bc):
        # The intended exchange order does not constrain the opposite-jaw
        # test required to confirm each wrist.
        current=bc.get('current') or {}
        if ((current.get('left') or {}).get('status')=='verified_now'
                and (current.get('right') or {}).get('status')!='verified_now'):
            tool='R0'
        elif ((current.get('right') or {}).get('status')=='verified_now'
                and (current.get('left') or {}).get('status')!='verified_now'):
            tool='R1'
        else:tool=goal
        return 'present',('Protect the right loop and left purchase. Both closed. Verify both '
                'returns under actual opposite travel and settling. Use the existing before views. '
                'If needed, move '+tool+' alone with '+_other(tool)+' fixed, then recheck. '
                'Save the retained pair. No exchange until independently supported.')
    if bc.get('recheck_repinch') in TOOLS and not (bc.get('exchange') or {}).get('repinch'):
        return 'present',('Keep both closed. Verify and save both returns together first. '
                'After establishing that pair, separately retest the restored '+bc['recheck_repinch']+
                ' for blue co-motion. No inherited upper grip or release.')
    done=_secure(p,bc,goal)
    tool=_other(goal) if done else goal
    if _secure(p,bc,tool):return None  # use the normal paired lift and feed assessment
    view=bc.get('forearm_preview') or {}
    fresh=view.get('status')=='confirmed' and view.get('at')==p.get('step')
    linked=view.get(tool+'_upper_linked')
    site=view.get('exchange_site')
    if (fresh and view.get('lower_free')==view.get('tool')==tool and view.get('event')=='unload'
            and site in ('lower','outer_upper') and linked==(site=='outer_upper')):
        return 'exchange',('Check '+tool+' only under current independent load and clearance evidence. '
                'If both returns hold and pads are slack, save before the isolated opening. Keep '+
                _other(tool)+' fixed. Inspect separation and recoil. Follow rear_route before re-entry from above.')
    if fresh and linked:
        return 'trace',('Keep both closed. Reconcile '+tool+' jaw and yellow position with '
                'the independent upper coupling. Verify inner versus outer before any change. '
                'Preserve a secure inside purchase. Only an independently unloaded outside grip can open.')
    return 'unload',_relief(tool)


def _choice(p,bc,u):
    grasp=p.get('closed') or []
    if len(grasp)!=2 or not all(x for x in grasp):
        return 'unresolved','Check the jaw commands and actual spacing.'
    free=[k for k,g in zip(TOOLS,grasp) if not g[0]]
    view=bc.get('forearm_preview') or {}
    fresh=view.get('at')==p.get('step') and view.get('status')=='confirmed'
    goal=_goal(p)
    restoring=p.get('restore_from') and not (p.get('memory') or {}).get('restore_checked')
    if goal and restoring:
        if free:
            return 'restore',('Preserve the open restoration. Follow rear_route with the free tool '
                    'only. Settle and recheck actual separation and both returns. No inherited support.')
        return 'restore',(_relief(goal)+' First verify actual motion, coupled blue and both returns '
                'at the new scene. Use wrists with no inherited support. No opening on a restore test.')
    if free:
        if len(free)>1:return 'recover','Recover safe contact or choose a source with both purchases.'
        return 'reacquire',('Keep the loaded jaw fixed. Verify actual separation and both returns. Move only the free '
                +free[0]+' manually to the same upper lip just inside its wrist. Settle, verify clearance and fresh '
                'independent upper_ready there before a saved isolated close. No blind sweep.')
    repinch=(bc.get('exchange') or {}).get('repinch',{})
    hint=_pending_grip(repinch)
    if hint:return hint
    if goal:
        hint=_assigned(p,bc,goal)
        if hint:return hint
        if u.get('rise_both') and u.get('blue_rise_both'):
            return 'check_feed',('Preserve both inner upper purchases. Verify retained blue lift '
                    'clear of both fists. Maintain span and feed with the bases. Recheck both panel '
                    'edges against stripes after settling. Preserve the leading side if the other catches.')
        return 'check_lift',('Both upper purchases already verified. Skip exchange. If current load '
                'and clearance hold, test upward lift over the fists together. Check actual blue '
                'rise and retention before feeding elbowward. No extra sideways tension.')
    left=_left_first(p)
    if left and 'R0' not in repinch:
        hint=_left_plan(p,bc,u,view,fresh)
        if hint:return hint
    first=not left and _right_first(p) and not (repinch.get('R1') or {}).get('tested')
    if p.get('restore_from') and not (p.get('memory') or {}).get('restore_checked'):
        if first:
            return 'restore',('R1 first. Both closed. Keep R0 still while testing actual R1 travel with clearance. '
                              'Verify coupled cloth and both returns anew. No opening on a restore test.')
        return 'restore','Keep both grips and retest retention under actual relief of the low or outside grip. Protect the other side.'
    if not (bc.get('arm_retest') or bc.get('independent_pair') or bc.get('continued_pair')):
        return 'present',('Preserve span. Check the upper long lip faces the fists. Resolve twist before locking it. '
                          'Verify simultaneous underside returns and upper coverage through real motion and settling.')
    if first and not (fresh and view.get('lower_free')=='R1'):
        inside=(fresh and view.get('R1_upper_linked') and
                geometry(u)['R1']==['inner_upper','inner_upper'])
        if not inside:
            return 'unload',('Check R1 first. Trace its right outer yellow fold in two views. Protect R0. '
                    'With both closed relieve R1 alone and settle for independent proof of retention, '
                    'contact and unloading. Do not release R0 first. If unsafe change the approach or origin.')
    if fresh and view.get('lower_free') in TOOLS:
        return 'exchange',('Check '+view['lower_free']+' for a single saved opening under the load policy. '
               'Require current clear support, clearance and your own agreement. Verify separation afterward.')
    spots=geometry(u)
    off=[k for k in TOOLS if any(x in ('low','outer') for x in spots[k]) and
         not (fresh and view.get(k+'_upper_linked'))]
    if off:
        off.sort(key=lambda k:'low' not in spots[k])
        return 'unload',('Check '+off[0]+' first. Resolve jaw vs yellow position in images. Ease that pinch while both stay '
                'closed and the other holds. Stop and settle for independent unloading evidence. If pinned change '
                'the purchase or branch before the mismatch instead of dragging the side or bottom.')
    if fresh and all(view.get(k+'_upper_linked') for k in TOOLS):
        if u.get('rise_both') and u.get('blue_rise_both'):
            return 'check_feed',('Separate drift from retained panel lift over both fists. If supported and real, feed '
                    'toward elbows with bases. Verify BOTH blue edges against stripes after easing. Continue to sleeves.')
        return 'check_lift',('Confirm paired retention and clearance. Test lifting both linked points up over the fists '
                'together. Check actual blue rise. Avoid adding sideways tension or repeating a failed test.')
    return 'trace',('Trace the two pinches in two views along one upper long hem with blue backing. Check actual '
            'co-motion and unloading independently. Occlusion alone calls for a revealing change of view or slack. '
            'If lift was already effective protect it and continue.')


def _closed_test(p,bc,u,stage,action,tracked):
    """Advisory only. Ordering and independent support checks remain separate."""
    if tracked:
        phase=tracked['phase']
        name={'probe':'check_lift','lift':'check_lift','feed':'check_feed',
              'retained_feed':'check_feed'}.get(phase,phase)
        return name,('Closed tools only. '+paired_lift.GUIDE[phase]+
                     ' Use wrists without a held or load claim when unresolved. '
                     'No support, stage or opening credit from these measurements.')
    if stage in ('restore','exchange','reacquire','recover','test_capture','unresolved'):return stage,action
    if _pending_grip((bc.get('exchange') or {}).get('repinch',{})):return stage,action
    wrap=p.get('wrap_context') or {}
    if wrap.get('exposed'):
        return 'recover','Stop transfer. Protect remaining contact and recover the exposed side or branch.'
    if stage in ('check_lift','check_feed'):
        return 'resolve',paired_lift.GUIDE['resolve']
    if not wrap.get('pair') or bc.get('recheck_repinch') and not (bc.get('exchange') or {}).get('repinch'):
        return stage,action
    positions=geometry(u)
    order=TOOLS if _goal(p)!='R1' else TOOLS[::-1]
    for tool in order:
        if _secure(p,bc,tool):continue
        if any(x in ('low','outer') for x in positions[tool]):
            return 'unload',(_relief(tool)+' Inspect actual backed returns through settling. '
                    'Test closed at wrists without a support claim if uncertain. '
                    'Keep an already effective inside purchase. Only independent evidence permits exchange.')
    return 'trace',('Both closed. Preserve the observed returns. Trace the same inner upper lip and blue '
            'in two views. If safe, test missing co-motion with a changed closed probe, then settle. '
            'Do not repeat an unchanged wrist check or assume support.')


def _overhead(p,bc,u,stage,action,track):
    """Current physical test for the paired upper route, never a grip approval."""
    if len(p.get('closed') or [])!=2 or not all(x and x[0] for x in p['closed']):
        return stage,action
    if (p.get('wrap_context') or {}).get('exposed'):
        return 'recover','Protect the other purchase. Resolve the exposed wrist or branch before any further lift.'
    repinch=(bc.get('exchange') or {}).get('repinch') or {}
    if _pending_grip(repinch) or (bc.get('recheck_repinch') and not repinch):
        return stage,action
    restoring=p.get('restore_from') and not (p.get('memory') or {}).get('restore_checked')
    positions=geometry(u)
    possible=all(positions[k][0]=='inner_upper' and positions[k][1] in ('inner_upper','unknown')
                 for k in TOOLS)
    if not track:
        if possible:
            return 'trace',('Keep both upper candidates closed. Inspect current blue backing, returns and '
                    'clearance. Resolve obscured contact or contradictory evidence from a changed view. '
                    'No automatic R1 relief, regrasp or repeated wrist check. Branch before a lost grip.')
        if stage=='exchange':return stage,action
        return stage,('Verify the actual layer before any transfer. Avoid dragging the bottom or sides. '
                      'If an exchange is necessary change the load path with both closed. '
                      'Protect the other grip. Recheck clearance and require fresh independent unloading '
                      'before any opening. Change the contact or origin if pinned.')
    phase=track['phase']
    protect=('Both closed. No release or support credit. If uncertain use wrists without held or load claims. ')
    if restoring:
        protect+=('Verify restoration from this live response only. One diagnostic motion then neutral. ')
    if phase in ('probe','lift'):
        deficit=track.get('below_tip') or []
        bias=(' Compensate the lower '+deficit[0]+' side gently while the other follows.'
              if len(deficit)==1 else '')
        return 'check_lift',protect+('If both loaded edges and paths look safe, lift R0 and R1 together in W +Z. '
            'Keep span. Match useful blue rise, not equal commands. No R1-only or sideways pull.'+bias+
            ' Tip heights are references only. Verify the same backed lip, both returns and actual '
            'clearance over fists in two views after settlement. Stop on peeling or a catch.')
    if phase=='catch':
        sides=' and '.join(track.get('inspect') or ['suspect'])
        return 'catch',protect+('Stop tensioning the '+sides+' side. Distinguish actual travel against fixed '
            'cloth from short travel. Keep the leading blue gain. Ease the binding side with relative slack '
            'as the opposite follows without widening. Check rollback before resuming. Change contact or '
            'origin if the same fold stays pinned.')
    if phase=='resolve':
        if track.get('shortfall'):
            return 'resolve',protect+('Measured '+track['shortfall']+'. Do not repeat the command or '
                'count drift. Check actuator limits, clearance and actual coupled travel. Change the '
                'effective base or lift contribution, or choose a better origin.')
        if track.get('local_follow_only'):
            return 'resolve',protect+('Local trim follows on '+', '.join(track['local_follow_only'])+
                    '. Preserve this movement. Check whether the blue front moved past the same stripes '
                    'in an alternate view. If visually retained, continue measured elbow feed. If only '
                    'the rim moved, ease that side. Do not reset to a lift for an obscured profile.')
        return 'resolve',protect+('Preserve actual gains. Check the same blue panel against arm stripes '
                'in alternate views. Local trim travel is not forearm progress. Resolve contact or '
                'occlusion with a useful changed view, not another side pull. Stop on recoil.')
    if track.get('restore_pending'):
        return 'settle_lift',protect+('Preserve the paired rise. Resolve both grip responses and the '
                'visible opening before elbow feed. Do not repeat the lift.')
    if phase in ('feed','retained_feed'):
        return 'check_feed',protect+('Verify the panel clears both fists now. Preserve useful height and '
            'span, lead with both bases toward the respective elbows, compensating arm retraction. '
            'Let the less constrained edge follow. Watch both blue fronts against stripes after settling. '
            'Ease a snag before further feed. Save retained advance and check cuffs and independent '
            'forearm loading before central transfer.')
    return stage,action


def prepare(p,mode,observer=None):
    """Keep frozen/independent tests and later cuff work separate from HITL."""
    u=p.get('upper_hem')
    bc=p.get('bilateral_check')
    active=(mode=='adaptive' and p.get('stage') in ('check','align','enter','wrists','arms','grasp')
            and u and u.get('at')==p.get('step') and bc and not bc.get('upper_complete') and not p.get('helper_available'))
    lesson=(p.get('lessons') or [None])[0]
    gated=active and isinstance(lesson,dict) and lesson.get('retain_wrap') is True
    if observer is not None and not gated:observer.paired_lift=None
    if not active:return
    stage,action=_choice(p,bc,u)
    tracked=None
    if gated:
        if stage=='restore' and p.get('wrap_context') and p.get('closed')==[[1],[1]]:
            action=('Test the R1 inboard upper candidate under a controlled rise with R0 fixed. '
                    if _goal(p)=='R1' and geometry(u)['R1']==['inner_upper','inner_upper'] else
                    'Keep R1 fixed and ease the low R0 fold along a clearance-safe path away from the arm. '
                    if _goal(p)=='R0' else _relief(_goal(p)))
            action+=('Both closed. Include neutral settling and use this motion to check blue coupling '
                     'and current coverage. Avoid wrist-only checks. No inherited approval or opening.')
        if observer is not None:tracked=paired_lift.update(p,observer,geometry(u))
        stage,action=_closed_test(p,bc,u,stage,action,tracked)
        if paired_lift.overhead(p):
            stage,action=_overhead(p,bc,u,stage,action,tracked)
    bc['hypothesis']=('Test two distinct grips between wrists on the SAME upper lip of the long yellow bottom hem. '
        'Lift the attached blue panel up first, then feed elbowward. Never use trim geometry as load or release proof. '
        'Preserve actual gains. If inaccessible, change the contact or origin.')
    p['upper_test']=dict(focus=stage,jaw_then_trim=geometry(u),next_check=action)
    goal=_goal(p)
    if goal:p['upper_test']['exchange_goal']=goal
    if bc.get('motion'):bc['motion'].pop('plan',None)
    event=dict(at=p['step'],focus=stage,assessment=(bc.get('forearm_preview') or {}).get('status'))
    if gated and paired_lift.overhead(p):
        p['upper_test']['upper_mission']=event['upper_mission']=paired_lift.MISSION
    if tracked:
        p['upper_test']['paired_lift']=tracked
        event['paired_lift']=tracked
    return event


def review(rows,events):
    keyed={r['at']:r for r in events}
    def pack(r):
        e=keyed.get(r['at'],{})
        def tool(k):
            v=r.get(k) or {}
            return [*geometry(r)[k],v.get('rise_mm'),v.get('blue_rise_mm'),v.get('blue_change_mm')]
        return [r['at'],r.get('previous_at'),e.get('focus'),e.get('assessment'),bool(r.get('linked_pair')),tool('R0'),tool('R1')]
    ret=dict(columns='step,previous,focus,arm review,visible paired path,R0,R1. Each tool = jaw region, near yellow region, jaw rise, blue rise, blue elbow travel (mm).',
        check=('Separate a suggested contact from a physically tested one. Was the same upper hem held at two distinct inner '
        'points? Check actual unloading and recapture, panel clearance over fists and retained blue advance past stripes. '
        'A missing path or null is inconclusive. Signs include drift. Preserve real gains. If the grip prevented a test, '
        'choose a changed acquisition or earlier source, not repeated low or side traction.'),rows=[pack(r) for r in rows])
    paired=[dict(at=e['at'],**e['paired_lift']) for e in events if e.get('paired_lift')]
    if paired:ret['last_paired_lift_observation']=paired[-1]
    return ret


def exchange_order(d,p):
    """Veto changing the anchor early. This never grants opening permission."""
    ctx=p.get('bilateral_check') or {}
    if d.get('close_run') or ctx.get('upper_complete') or p.get('stage') in ('sleeves','head','finish'):return
    goal=_goal(p)
    if goal:
        # Only adaptive preparation emits this field. Frozen tests keep their original controls.
        if (p.get('upper_test') or {}).get('exchange_goal')!=goal:return
    elif _left_first(p):goal='R0'
    else:return
    other=_other(goal)
    if not any(s['robots'][int(other[1])][8]<-.5 for s in d.get('segments',())):return
    if (p.get('lane')=='B' or (p.get('lessons') or [{}])[0].get('direct_center')) and (p.get('left_transfer') or {}).get('mode')=='center_exchange':
        return 'Protect R0 throughout the central R1 exchange. Only R1 may be considered under independent review.'
    if not _secure(p,ctx,goal):
        return ('Keep '+other+' closed. Confirm '+goal+' on the inside upper lip with actual '
                'blue coupling and fresh independent load evidence before changing the other grip.')
