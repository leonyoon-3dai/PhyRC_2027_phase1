"""Matched observations for Ultra. Never a trajectory, detector or stage permit."""

# CP3 18207, friction .5. Public RGB-D remeasurement in wearer coordinates.
# V9.29 1883:2298, 2298:2620, V10 58a8e35f0fc6 24:825, 1600:1753.
# Historical time indices identify source observations only.
_BASE = ('V9.29 94.15-114.90s: both closed, paired base-led feed. L/R jaw travel '
         'along arms +97/+195 mm, yellow +72/+147, blue +61/+156. '
         'V10 restored 58a8: +160/+206 jaws with both panels following. '
         'In both, arm motion tempered left and added right. No proven cuff exit.')
_CONTRAST = ('V9.29 right yellow +35 mm while blue retreated 9. R82 yellow +81 vs blue +14. '
             'Check cumulative retreat on each side against last useful view, even during local stability.')
_RELEASE = ('V10 b1a4 both opened and cloth bunched near fist, no cuff exit. '
            'Watch for recoil and load loss after freeing just one tool.')
_ITU = ('ITU footage hypothesis: after seating, a front approach near central yellow trim '
        'preceded hand emergence. Layer, force and causal effect unknown. '
        'Test whether linked central blue guides a cuff toward a fist without peeling either side.')
_CUFF = ('V10 alignment: 9/11 mm jaw shifts moved blue near fist only 3/4. '
         'Trace actual cuff lip and fist together. Reject a change moving only a wrinkle.')
_WRISTS = ('V9.28 at paired transition: R central upper/lower +27/+137 mm past wrist, '
           'lower far but visible in cameras 2,3,4. V9.29 +68/+131. '
           'A far patch alone neither proves nor excludes a loop.')
_SCOPE = 'Archive examples only, no targets or inherited support. '
_PHASES = ('wrists','arms','grasp','sleeves','head','finish')
_OPEN = ('Only after independent confirmation of settled bilateral forearm load and release clearance, '
         'free one jaw. Verify separation, recoil and continued support before moving the free tool. ')
_FRONT = ('If secure, approach from the front in clear space between the arms. Verify base pose and '
          'heading. Ease the fold at the fist or test the linked central panel. Regrasp only a traced '
          'free layer clear of skin, confirm capture by co-motion. Protect the other support. ')


def route(packet, lane):
    """The two HITL starts give different hypotheses, never a support grant."""
    source = packet.get('restore_from') or {}
    if source.get('parent_id') == 29 and source.get('parent_lane','A') == 'A':
        if lane == 'A' and source.get('parent_step') == 240:
            return ('A029@240. Preserve both corner grips. Recheck the deeper right wrap. With renewed '
                    'bilateral proof, carry the lagging side (check left first) along its forearm by '
                    'base travel, letting the leading corner follow without peeling. Compensate span '
                    'drift. Compare retained blue boundary and stripe coverage per side before more feed. '
                    'Test relaxed retention while closed, then settle. ' + _OPEN)
        if lane == 'B' and source.get('parent_step') == 430:
            return ('A029@430. Recheck and preserve the deeper right return. With BOTH grips closed '
                    'test left unloading, watch the right edge and both blue panels through settlement. '
                    'Recover on recoil. With current paired support, progress the lagging side under slack. '
                    'Separate right rim position from independent load. ' + _OPEN + _FRONT)
    if source.get('parent_id') != 28:
        return ''
    if lane == 'A' and source.get('parent_step') == 408:
        return ('A028@408. Keep the two existing hem corner pinches between wrists and head. '
                'After fresh bilateral proof drive BOTH bases along the respective forearms toward elbows. '
                'Favor the lagging blue panel (check left first), let the leading side follow. '
                'Use lift and extension to preserve the underside and offset drift. '
                'Continue while both panels follow. Do not reach through the arms or pull into a snag.')
    if lane == 'B' and source.get('parent_step') == 234:
        return ('A028@234. After fresh bilateral proof, approach from in front with the better positioned robot '
                '(check R1 first), facing the head through the space between arms. Keep the base outside. '
                'Keep both pinches, relieve tension in front of wrists while the other feeds ONE forearm '
                'toward its elbow. Check blue retention, exchange roles as needed. Never cross a limb or target the head.')
    return ''


def brief():
    """For postmortem comparison only."""
    return ' '.join((_SCOPE, _BASE, _CONTRAST, _RELEASE, _CUFF, _ITU))


def _sided(packet):
    transition = packet.get('wrist_transition') or {}
    weak = []
    for side in ('left','right'):
        row = transition.get(side) or {}
        low = [p for p in row.get('lower',[]) if p.get('central')]
        if not any(len(set(p.get('cameras',[]))) >= 2 for p in low):
            weak.append(side)
    return ' and '.join(weak)


def _prior(history):
    # An assessment describes the interval ending at that observation. A
    # subsequent proposal in that same row may still be pending or canceled.
    for row in reversed(history):
        if row.get('stage') not in _PHASES:
            continue
        if row.get('effect') == 'slipped' or row.get('goal_delta') == 'regressed':
            return 'Recheck the last intact grip and layer before recovery. '
        if row.get('goal_delta') == 'advanced' and row.get('goal_evidence') and type(row.get('at')) is int:
            return f"Recheck the reported gain at {row['at']}. Keep the part still working. "
    return 'Save and protect the last intact fold. '


def _opposed(measured):
    for side in ('right','left'):
        row = measured[side]
        for axis in ('X','elbow'):
            if axis not in row:
                continue
            target, actual, _ = row[axis]
            if target and actual is not None and target*actual <= 0:
                return (f"{row['jaw']} {axis} missed or reversed. Check mapping, base and extension "
                        "cancellation before treating this as a cloth snag. ")
    return ''


def plan(packet, history, lane, closed, prior_open, measured):
    """Offer distinct physical tests, changing with live observations and prior failures."""
    stage = packet['stage']
    last = (history or [{}])[-1]
    motion = packet.get('executed_motion') or {}
    memory = packet.get('memory') or {}
    restore = packet.get('restore_from') or {}
    failed = last.get('goal_delta') in ('regressed','stalled') or last.get('effect') in (
        'blocked','ineffective','slipped')
    preserve = _opposed(measured) + _prior(history or [])
    if motion.get('blocked'):
        preserve = 'A guard intervened. Check applied motion before blaming contact. ' + preserve
    if None in closed:
        return 'Check both jaw commands, grip layers and support before choosing a transfer.'
    approach = route(packet,lane)
    if restore and not memory.get('restore_checked'):
        return ('Resolve restoration first. Check actual spacing, both forearm returns and blue '
                'movement under changed load. Do not inherit contact, sleeve identity or support. ' + approach)
    if not all(closed):
        if stage in ('head','finish'):
            return (preserve + 'Check actual separation, both sleeve exits and load. '
                    'Track both neck edges over the crown. If they stall, ease tension or change '
                    'the free approach face under clear views. Protect the exposed head and front V.')
        return (preserve + 'Open command: verify actual separation and settled arm coverage. '
                'Keep other support. If either side peels, recover it before further transfer. '
                + _FRONT + _SCOPE + _RELEASE + ' ' + _ITU +
                ' Before regrasp distinguish curved neck from long hem and trace the same blue layer in two views.')
    if prior_open:
        preserve += ('Closed after open request: recheck actual pad closure and same-layer capture '
                     'under light unloading. Do not assume the original grip. ')
    if stage in ('head','finish'):
        return (preserve + 'Verify separate cuff exits and upper arms. Trace both neck edges and front V. '
                'If caught, unload the advancing side while protecting the trailing panel, then change approach '
                'or grip only with clear head path and secure support. A moving tool cannot prove neck passage.')
    if stage in ('sleeves','grasp') or prior_open:
        return (preserve + _OPEN + _FRONT + _SCOPE + _CUFF + ' ' + _ITU +
                (' Contrast local slack with tangent recentering or a new contact face. '
                 'Keep any emerged hand out. Change the cause if the same lip stays fixed.'
                 if failed else ' Verify independent arm load before any release. Check each hand exits its own cuff.'))
    if approach and restore.get('parent_id') == 29:
        return (preserve + approach +
                ' Use the retained geometry while safe. If the same contact only changes tool direction, '
                'change acquisition or branch before the fold forms.')
    if approach:
        return (preserve + approach + ' A recovered wrist view is not elbow progress. '
                'If uncertain, protect both grips, resolve the missing return under useful unloading, '
                'then resume or redesign the feed. After independent arm loading save before a staged release. '
                'If blocked, choose a new contact geometry instead of repeating the inspection.')
    if stage == 'wrists' and memory.get('held_at_last_decision') not in ('both','arms'):
        weak = _sided(packet)
        reveal = ('Seek another view of the ' + weak + ' lower return without dragging it. '
                  if weak else 'Trace each lower return into the same hem through opposite motion and settling. ')
        method = ('If caught, change contact face or slack and refold under the fist. '
                  if failed else 'Check for a sheet across the fist. ')
        method += ('Check actual paired travel against extension drift. ' if lane == 'A'
                   else 'Check whether unloading reveals a trapped edge. ')
        return (preserve + _SCOPE + _WRISTS + ' ' + reveal + method +
                'Resolve independent retention before feeding or opening.')
    approach = ('Balance both feeds, let the leading side follow the lagging panel. '
                if lane == 'A' else 'Ease the tight side first and let the other feed slack. ')
    if failed:
        axes = {axis.split('.')[-1].rstrip('+-') for axis in motion.get('last_sent', [])}
        alternative = ('A roll already ran. Test tangent offset or relieve the opposed pull. '
                       if 'roll' in axes else
                       'If the same fold binds, unload locally or change roll and approach face. ')
        return (preserve + _SCOPE + _CONTRAST + ' ' + _CUFF +
                ' With current verified support: ' + alternative + 'Reject if exit alignment '
                'and panel follow stay unchanged. Invent a different test if these failed.')
    return (preserve + 'Only with fresh bilateral retention and both original grips. ' +
            approach + _SCOPE + _BASE + ' ' + _CONTRAST)
