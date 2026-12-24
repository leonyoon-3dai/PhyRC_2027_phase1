"""Observation-only handoff from the forearm test to work in front of the wearer.

The independent arm reviewer retains all load, panel and cuff authority. ITU's
sequential central approach is a hypothesis, never a contact or release label.
"""
import math

from . import arm_evidence as ae

LATER = ('sleeves','head','finish')
CENTER = ('grasp',*LATER)
SIDES = ('left','right')


def _number(x):
    return type(x) in (int,float) and math.isfinite(x)


def _depth(row):
    """A midpoint is only a cue to test relaxation, not a release criterion."""
    length = row.get('length_mm')
    blue = row.get('blue_front_mm')
    edge = [row.get(k) for k in ('stripe_start_mm','lower_mm','upper_mm')]
    seen = [x for x in edge if _number(x)]
    fraction = round(blue/length,3) if _number(blue) and _number(length) and length>0 else None
    candidate = fraction is not None and fraction>=.5
    hidden = not seen
    # forearm_progress computes changes only for matching head cameras.
    # A missing line is unresolved. A corroborated retreat contradicts retention.
    delta = row.get('delta_mm') or {}
    front = delta.get('blue_front_mm')
    border = [delta.get(k) for k in ('stripe_start_mm','lower_mm','upper_mm')]
    retreat = (row.get('change')=='retreat_candidate' or
               _number(front) and front<=-10 and any(_number(x) and x<=-10 for x in border))
    return dict(blue_fraction=fraction,landmark_mm=edge,test_relief=candidate,
                landmarks_hidden=hidden,retreat=retreat)


def _deep(r):
    return bool(r and all(r.get(k) is True for k in (
        'deep_left','deep_right','balanced','settled','unloaded','remaining_secure'))
        and (r.get('deep_evidence') or '').strip() and (r.get('slack') or '').strip())


def _preview(p):
    s = p['bilateral_check'].get('forearm_preview') or {}
    return (s.get('at')==p['step'] and s.get('status')=='confirmed'
            and s.get('event')=='unload' and s.get('tool') in ('R0','R1') and _deep(s))


def _pending(bc):
    rows = (bc.get('exchange') or {}).get('repinch') or {}
    return any(not row.get('tested') for row in rows.values())


def _risk(p):
    last = (p.get('history') or [{}])[-1]
    return bool((p.get('wrap_context') or {}).get('exposed')
                or (p.get('last_translation') or {}).get('transfer_stop')
                or (p.get('restore_from') and not (p.get('memory') or {}).get('restore_checked'))
                or last.get('effect')=='slipped'
                or any(last.get(side+'_state')=='lost' for side in SIDES))


def _closed(p):
    grips = p.get('closed') or []
    if len(grips)==2 and all(row and row[0] in (0,1) for row in grips):
        return [bool(row[0]) for row in grips]
    return []


def prepare(a,p):
    """One new observation per decision. Never reuse a prior clearance or test."""
    task = p.get('left_transfer')
    bc = p.get('bilateral_check') or {}
    if (getattr(a,'wrist_mode',None)!='adaptive' or not task or not bc or
            p.get('helper_available') or p.get('stage') not in ('check','enter','wrists','arms',*CENTER)):
        return
    profile = p.get('forearm_progress') or {}
    if profile.get('at')!=p['step']:profile={}
    sides = {s:_depth(profile.get(s) or {}) for s in SIDES}
    closed = _closed(p)
    advanced = bool(bc.get('upper_complete'))
    risk = _risk(p) or any(t['retreat'] for t in sides.values())
    pending = _pending(bc)
    ready = (not risk and not pending and closed==[True,True] and _preview(p))
    phase,active = 'advance',False
    advice = 'Continue the assigned feed. Compare actual connected blue and exposed stripes separately on each arm.'
    if advanced:
        active = True
        if risk or not closed or not any(closed):
            phase = 'protect'
            advice = ('Protect both returns and the remaining purchase. Use wrists without held or '
                      'load claims. Settle or ease one closed tool with both closed and clear. '
                      'Resolve retreat, restore or exposure before central work. No release.')
        elif p.get('stage') in LATER:
            phase = 'sleeves'
            advice = ('Use the linked central panel to expose each hand through its own cuff. '
                      'Reconfirm arm load. Head needs both distinct cuff exits. Check neck, shoulders, upper arms and front V.')
        elif not all(closed):
            phase = 'free_tool'
            free = closed.index(False)
            advice = (f'Check R{free} pad separation, release recoil and fresh two-arm retention first. '
                      f'Hold R{1-free} still. Move only open R{free} manually from the front toward free blue '
                      'beside the short neck curve, clear of person, arms and opposite jaw. Settle. '
                      'Verify the same fold in two views before an isolated saved close.')
        else:
            phase = 'front_probe'
            advice = ('One tool at a time. First test the central blue beside the short neck curve '
                      'with a small manual slack motion and neutral tail. Trace cloth, never press on the wearer. '
                      'Keep both closed if possible. Opening needs a fresh deep, balanced unload of that tool, '
                      'then an isolated saved release. For linked panel or real cuff evidence advance to sleeves.')
        if phase in ('front_probe','free_tool'):
            advice += (' Use grasp with fresh arm evidence. If denied, use wrists with no '
                       'claims and change sightline or ease the opposite closed grip instead.')
    elif ready:
        active,phase = True,'handoff'
        advice = ('If you agree with both deep, balanced returns, save with both closed, grasp, '
                  'both held, bilateral_now, arms_bearing, load_test and settled_both. Name the central '
                  'blue target or uncertainty. Test one closed grip manually with slack and a neutral tail. '
                  'No grip change yet. Keep clear of the person.')
    elif (not risk and not pending and closed==[True,True]
          and (task.get('mode')!='center_exchange' or (bc.get('center_exchange') or {}).get('stage')=='blocked')
          and all(t['test_relief'] for t in sides.values())):
        active,phase = True,'relax'
        prior = (p.get('wrap_context') or {}).get('prior_test')
        denied = (bc.get('forearm_preview') or {}).get('status') in ('unchanged','unverified')
        if prior=='unload' or denied:
            phase='reassess'
            advice = ('Do not repeat relief. Change the sightline by easing the other closed jaw '
                      'with a clear path or feed the lagging return while preserving the leading '
                      'side. Check the lower fold after settling. Stay at wrists without claims.')
        else:
            advice = ('Both sides suggest depth. Test actual relief with both closed, wrap_test unload, '
                      'then settle. Compare blue with the lower edge or stripes on both forearms. '
                      'No opening or unverified load claim.')
    if phase in ('relax','reassess','advance') and any(t['landmarks_hidden'] for t in sides.values()):
        advice += (' For hidden trim or stripes trace the same blue fold around the arm in wrist '
                   'and head views through relief. If ambiguous change the viewing angle.')
    if phase in ('front_probe','handoff','free_tool','protect'):
        advice += ' Describe front-path clearance in two views in clearance_views or arm_response.'
    e = dict(at=p['step'],phase=phase,active=active,advice=advice,**sides)
    p['front_feed']=e
    return e


def _forward_error(d,p,j):
    """A conservative veto for a straight approach. No torso-clearance inference."""
    w = (p.get('actual') or {}).get('wearer') or {}
    try:
        y = w['jaw_W'][j][1]
        yaw = w['base_yaw_W_deg'][j]
        elbows = [x[1] for x in w['elbows_right_left_W']]
    except (TypeError,KeyError,IndexError):
        return 'Reobserve the free-tool path and both arms in wearer coordinates before central approach.'
    if (len(elbows)!=2 or not all(_number(x) for x in [y,yaw,*elbows]) or w.get('source')!='reset'
            or not (d.get('clearance_views') or d.get('arm_response') or '').strip()):
        return 'Require reset geometry and visual clearance for the whole tool path.'
    # Fixed wearer +Y points away from the body. The elbow plane is an
    # exclusion boundary for this approach, never a target or a body model.
    theta = math.radians(yaw)
    for segment in d.get('segments',[]):
        a = segment['robots'][j]
        if a[2]:
            return 'Keep the base heading fixed for the central approach. Do not sweep the tool toward the wearer.'
        # Same nominal translational speeds and 20 Hz clock as actor.guard.
        dy = segment['steps']*((30.8*a[0]+60.5*a[4])*math.sin(theta)+30.8*a[1]*math.cos(theta))
        y += dy
        if dy<0 and y<=max(elbows):
            return 'Do not drive the tool through the elbow plane toward the person. Approach loose cloth from in front.'


def _verified_state(p):
    f = p.get('front_feed') or {}
    return f.get('at')==p.get('step') and f.get('active') and not _risk(p)


def check(d,p):
    """Pre-decision veto only. The current independent report remains mandatory."""
    front = p.get('front_feed')
    if not front or d.get('close_run'):return
    bc = p['bilateral_check']
    stage = d.get('stage')
    advanced = bc.get('upper_complete')
    closed = _closed(p)
    if not closed:return 'Reobserve both jaw states before moving.'
    changes = set(ae.switches(d,closed))
    if not advanced and stage not in CENTER:
        return  # earlier exchange and recapture still use the independent wrist gates
    segments = d.get('segments') or []
    moved = {j for seg in segments for j,r in enumerate(seg['robots']) if any(r[:8])}
    diagnostic = (advanced and stage=='wrists' and not changes and not d.get('arms_bearing')
                  and not d.get('bilateral_now') and not d.get('settled_both') and not d.get('load_test')
                  and all(d.get(s+'_state')!='held' for s in SIDES))
    if diagnostic:
        if moved and not all(closed):
            return 'Keep the anchor and released tool stationary until fresh retention and disengagement are confirmed.'
    elif not _verified_state(p) or front['phase']=='protect' or _pending(bc):
        return 'Protect both returns. Resolve slip or incomplete testing before a front transition.'
    if not advanced and changes:
        return 'Keep both grips closed during the front handoff. Unload before a separate opening.'
    if stage in LATER and not changes and all(closed):
        return  # arm_evidence.phase requires proven panel linkage or cuff exits
    if not advanced and (front['phase']!='handoff' or not _preview(p)):
        return 'First confirm deep, balanced settled forearm support in this observation.'
    if not diagnostic and (not ae.claim(d) or (not advanced and (stage!='grasp' or not d.get('save')))):
        return 'Use a saved, closed grasp transition with fresh evidence of retention under relief.'
    if (d.get('jaw_goal_W_mm') or d.get('use_pickup_transport') or d.get('lift_probe')
            or any(d.get('r0_feed_W_mm_roll_deg') or [])):
        return 'Use manual segments for one front tool only. Keep the anchor still.'
    if changes:
        if (len(changes)!=1 or moved or not d.get('save') or
                not closed[1-next(iter(changes))[0]] or
                any(r[8] and (j!=next(iter(changes))[0] or
                    (r[8]>0)==closed[j]) for seg in segments for j,r in enumerate(seg['robots']))):
            return 'Save and switch exactly one jaw without motion. Never release the remaining anchor.'
    if len(moved)>1 or (not all(closed) and any(closed[j] for j in moved)):
        return 'Move only one front tool. Hold the supporting grip fixed.'
    if (moved or changes) and any(any(r) for r in segments[-1]['robots']):
        return 'Finish with a separate neutral observation for recoil and retention.'
    if not all(closed) and (moved or changes):
        last = bc.get('last_release') or {}
        if not last.get('separation_observed') or last.get('jaw')!=f'R{closed.index(False)}':
            return 'No measured separation of the released pads. Observe recoil first.'
    if moved:
        return _forward_error(d,p,next(iter(moved)))


def _cuffs(r):
    return r.get('distinct_cuffs') is True and bool((r.get('cuff_evidence') or '').strip())


def independent_error(d,p,r,closed):
    """Inspect the current reviewed frames before recording any arm claim."""
    front = p.get('front_feed')
    if not front or d.get('close_run'):return
    changes = set(ae.switches(d,closed))
    if not (p['bilateral_check'].get('upper_complete') or d.get('stage') in CENTER):return
    if not changes and all(closed) and d.get('stage') in LATER and _cuffs(r) and _verified_state(p):return
    if (not _verified_state(p) or front['phase']=='protect' or _pending(p['bilateral_check'])
            or not _deep(r) or not ae.claim(d)):
        return 'Require a new independent deep, balanced two-forearm load test through settlement.'
    if not all(closed):
        tool = f'R{closed.index(False)}'
        if not (r.get('open_clear') and r.get('tool')==tool and r.get('event') in ('release','withdraw')):
            return 'Verify actual free-pad disengagement and paired retention after opening or withdrawal.'
    if changes:
        j,kind = next(iter(changes))
        latest = (p.get('history') or [{}])[-1].get('at')
        if (len(changes)!=1 or not closed[1-j] or r.get('tool')!=f'R{j}'
            or (type(latest) is int and r.get('moved',-1)<=latest)
            or r.get('event')!=('unload' if kind=='open' else 'withdraw')
            or r.get('panel') not in ('located','linked') or not (r.get('panel_evidence') or '').strip()):
            return 'Require the corresponding independent relief and a clear central blue panel, then change one grip.'


def transition(d,p,r,closed):
    """Allow a closed entry to central investigation without requiring a prior regrasp."""
    return bool(p.get('front_feed',{}).get('phase')=='handoff' and d.get('stage')=='grasp'
                and list(closed)==[True,True] and not ae.switches(d,closed)
                and not d.get('close_run') and d.get('save') and ae.claim(d)
                and (d.get('center_target') or '').strip() and _preview(p)
                and r.get('event')=='unload' and _deep(r)
                and not independent_error(d,p,r,closed) and not check(d,p))
