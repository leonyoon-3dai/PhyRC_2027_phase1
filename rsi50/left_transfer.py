"""Left-led forearm transport. No scoring or authority to open, restore or claim support."""
from . import common as c

SIDES=('left','right')
GOAL=('Keep the already covered right forearm seated. Close the left coverage deficit before '
      'moving to the front. Compare the broad blue panel and hem on each arm against the SAME '
      'stripe landmarks through relaxation. Do not chase equal distances on unequal arms.')
FEED=('R0 leads along the anatomical LEFT arm from the inside upper lip, toward its elbow '
      '(body -Y and down its local slope if clear). R1 follows the panel with some slack '
      'toward center, holding the right gain. Avoid extra right pull and stretching. Use a '
      'useful closed feed and neutral tail. Account for base versus extension cancellation.')
REGRIP=('Protect R0 at the inner left upper lip. Test unloading R1 while CLOSED and R0 fixed. '
        'Check after settling whether both remain covered with slack. Only fresh independent '
        'unload approval permits saving and opening R1 alone. Re-enter above the arms after '
        'rear withdrawal. Use the distinct right-of-center blue-backed upper lip between the '
        'wrists, not the same bunched fold. Save, close alone and verify coupling before feeding.')
NEXT=('Once both forearms are deeply and stably dressed, test independent load transfer. '
      'Then approach from the front one robot at a time. Verify the central panel near the neck '
      'opening, feed cloth toward the chest without pressing the wearer. Verify two distinct '
      'cuff exits, head, shoulders, V and final CP3 success. No reset or pre-entry branch.')
SAFE=('Retain grip, clearance, restore, load and saved isolated switch checks. Do not push '
      'through a snag or route under the arm. If the method stalls, change the actual mechanism '
      'or branch from a protected post-entry state. Never infer escape from occlusion.')
FIRST=('First verify restored coupling with ONE closed useful probe then settle. Use wrists, '
       'no inherited hold or release. Compare delivered motion to cloth response.')

def begin(a,p):
    rows=p.get('lessons') or []
    h=rows[0] if rows and isinstance(rows[0],dict) else {}
    if (getattr(a,'wrist_mode',None)!='adaptive' or p.get('helper_available') or
            p.get('lane') not in ('A','B') or h.get('upper_mission')!='overhead-v28' or
            not h.get('operator_update') or not all(h.get(k) is True for k in
            ('left_priority','post_wrap_only','retain_wrap','rear_entry'))):return
    p['left_transfer']=dict(at=p['step'],mode='center_exchange' if (p['lane']=='B' and not h.get('paired_lift') or h.get('direct_center') is True) else 'left_feed')

def response(side):
    """Matched camera in forearm_progress. Never infer a hold from axial travel."""
    d=side.get('delta_mm') or {}
    blue=d.get('blue_front_mm')
    rest=[d[k] for k in ('lower_mm','upper_mm','stripe_start_mm') if d.get(k) is not None]
    if blue is None or not rest:return 'unresolved'
    if min(blue,*rest)<0<max(blue,*rest):return 'mixed'
    if blue>0 and max(rest)>0:return 'advance_candidate'
    if blue<0 and min(rest)<0:return 'retreat_candidate'
    if blue==0 and any(rest):return 'landmark_only'
    if blue==0:return 'unchanged'
    return 'blue_only'

def relative(f):
    """Normalize only for comparison. The two forearm lengths differ."""
    out={}
    for s in SIDES:
        row=f.get(s) or {}
        length=row.get('length_mm')
        out[s]={k:round(row[k]/length,3) for k in ('blue_front_mm','upper_mm','lower_mm')
                if length and row.get(k) is not None}
    return out

def _feed_advice(q,e,prior):
    left,right=q['response']['left'],q['response']['right']
    if right=='retreat_candidate':
        return ('Protect the right drape first. Stop the tension that peeled it. Ease the span '
                'while both remain closed. Identify the fold or restore the seated origin.')
    if e.get('motion_shortfall'):
        return 'Correct the missed jaw travel with a different base or joint contribution. '+FEED
    if left in ('mixed','retreat_candidate') or e.get('possible_peeling'):
        return ('The left fold or another landmark may be slipping. Stop tension, let the right '
                'side supply slack without peeling it. Reorient the left grip while closed and '
                'check the same layer. If it recoils again change the approach or origin.')
    if (left in ('landmark_only','unchanged','blue_only') or right=='advance_candidate' and
        left!='advance_candidate') and prior.get('wrap_test') in ('feed','settle','lift'):
        return ('Possible unequal transmission. Do not repeat the same pull. Check actual R0 '
                'travel, unfold a catch with local slack or change its angle. Right or central '
                'movement alone cannot count as left advancement. '+FEED)
    return FEED

def prepare(a,p,event):
    q=p.get('left_transfer')
    if not q:return
    from . import front_feed
    f=p.get('forearm_progress') or {}
    bc=p.get('bilateral_check') or {}
    e=p.get('elbow_transfer') or {}
    exchange=bc.get('center_exchange') or {}
    route=p.get('rear_route') or {}
    prior=(p.get('history') or [{}])[-1]
    q.update(response={s:response(f.get(s) or {}) for s in SIDES},fractions=relative(f),
             reference='Fractions along each forearm, local evidence only. Missing is unknown.',
             prior_test=prior.get('wrap_test'))
    if exchange.get('stage')=='linked':q['mode']='left_feed'
    front=front_feed.prepare(a,p) or {}
    stage=exchange.get('stage')
    if front.get('active'):
        q['mode']='front'
        advice=front['advice']
    elif (p.get('wrap_context') or {}).get('exposed') or prior.get('effect')=='slipped':
        advice='Protect remaining contacts. Resolve the observed loss before any new transfer.'
    elif q['mode']=='center_exchange':
        advice=REGRIP
        if stage=='blocked' and exchange.get('clear_candidate') and exchange.get('old_inner'):
            advice=('R1 target visible, no opening permission. Make the first useful closed probe '
                    'by easing R1 alone toward the center without dragging the right edge, R0 zero. '
                    'Use wrap_test unload and a neutral tail. Check real slack and coupling before '
                    'a fresh independent test. Do not merely inspect the wrists.')
        elif stage=='blocked':
            advice=('No opening. Change visibility, release tension or reposition the closed pair '
                    'to obtain a distinct central target. If unavailable preserve gains with closed '
                    'left-led feed or a different origin. Never drag R1 across the shirt.')
        if route.get('free_tool') or stage in ('withdraw','raise','approach','test_capture'):
            advice=('Continue the current center_exchange stage. Do not restart the exchange or '
                    'move R0. Check R1 clearance, target and the tested pinch before feeding.')
        if exchange.get('advice'):advice+=' '+exchange['advice']
        if stage in ('unload','test_capture','approach'):
            advice+=' For an authorized R1 switch save and use an isolated action, R0 zero, then a separate neutral segment.'
    elif route.get('free_tool'):
        advice='Complete the protected overhead approach and confirm the new pinch first.'
    else:
        advice=_feed_advice(q,e,prior)
    direct=(p.get('lessons') or [{}])[0].get('direct_center') is True
    if direct and route.get('free_tool')=='R1':
        advice=('R0 stays closed and stationary. Check the released R1 actually separated and the two wraps '
                'persist. Once separated use a meaningful free R1 withdrawal with a neutral tail. '
                'Follow rear_route in order. After rear exit, lift outside then approach the blue-backed '
                'right-of-center upper lip from ABOVE. Never regrip at the old right wrist. '
                'Seek current independent proof for the saved close, verify the new pinch and feed left. '
                'Follow the arm_probe restore rules, no inherited credit. '+str(exchange.get('advice','')))
    if direct and route.get('free_tool')=='R1' and p['lessons'][0].get('left_regrip'):advice=route['now']
    if direct and route.get('free_tool')=='R1' and route.get('phase')=='approach' and p['lessons'][0].get('center_shift'):
        advice=route['now']
        if p['lessons'][0].get('left_regrip') and 'load_policy' in bc:bc['load_policy']=advice
        if exchange:exchange['advice']=advice
        if (p.get('restore_test') or {}).get('arm_probe'):
            p['restore_test']['arm_instructions']=advice
            if bc:bc['load_policy']=advice
    if p.get('restore_from') and not p.get('memory',{}).get('restore_checked') and not route.get('free_tool'):
        advice=FIRST+' '+advice
    q.update(advice=advice,exchange_stage=stage,front_phase=front.get('phase'))
    focus=q['mode']
    if event is not None:
        event.pop('paired_lift',None)
        event.update(focus=focus,transfer_phase=focus)
    u=p.get('upper_test')
    if u:
        u.pop('paired_lift',None)
        u.update(focus=focus,next_check=advice)
    if e:
        # Retain matched measurements and a trace of the older diagnosis, never its generic pull cue.
        p['elbow_transfer']=dict(e,baseline_phase=e.get('phase'),phase=focus,advice=advice)
    if bc:bc['hypothesis']=GOAL if focus!='front' else NEXT
    if bc and (p.get('lessons') or [{}])[0].get('left_regrip') and focus!='front':
        from .center_shift import mission
        bc['hypothesis']=mission(p['lane'])
    if route.get('phase')=='loaded' and focus=='center_exchange':
        route['order']='Preserve R0. Test R1 slack. Apply center_exchange eligibility before any isolated change.'
    strategy=p.get('overhead_strategy')
    if strategy:
        strategy.update(focus=focus,phase=stage if focus=='center_exchange' else front.get('phase') if focus=='front' else 'left_feed',
          objective=GOAL if focus!='front' else NEXT,priority=advice,recovery=SAFE,continuation=NEXT,
          instruction=('The current left_transfer supersedes generic paired carry and second lift. '
                       'Use unload for deliberate single-jaw relief, feed for closed differential '
                       'transport. Give actual left and right effects. Preserve a seated arm, '
                       'change a failed physical premise. All independent checks still apply.'))
    c.add(a.folder/'left-transfer.jsonl',q)

def check(d,p):
    q=p.get('left_transfer')
    if not q:return
    from . import front_feed
    issue=front_feed.check(d,p)
    if issue:return issue
    if d.get('close_run') or d.get('effect')=='slipped':return
    if q['mode']=='left_feed' and d.get('wrap_test')=='feed':
        goal=d.get('jaw_goal_W_mm') or []
        if (len(goal)==8 and goal[4]<0<=goal[1] and not (d.get('changed_premise') or '').strip()
                and not (d.get('new_mechanism') or '').strip()):
            return 'Right-only advance. Explain the changed physical premise or lead with the left.'

def record(a,p,d):
    q=p.get('left_transfer')
    if not q:return
    c.add(a.folder/'left-decisions.jsonl',dict(at=p['step'],mode=q['mode'],stage=q.get('exchange_stage'),
          front=q.get('front_phase'),test=d.get('wrap_test'),effect=d.get('goal_delta'),
          result=d.get('goal_evidence'),observed=d.get('observed'),intent=d.get('intent'),
          branch=d.get('selected_slot'),reason=d.get('changed_premise') or d.get('new_mechanism')))
