"""Run one unscored right-lane dressing segment from an independently validated slot."""
import argparse
import fcntl
import os
from pathlib import Path
import time

from participant.collection.atlas import CAMERAS, GATES, grounded_wrists, localized_wrist_schema
from participant.collection.checkpoint import sha256
from participant.collection.codex_actor import SOL_MODEL
from participant.collection import atlas_wrist_micro as micro
from participant.ops import atlas_branch_campaign, atlas_draw_counts
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice

CONTINUATIONS = practice.OUT / 'atlas-continuations'
# Each change is checked against the current images by the actor and a separate reviewer.
LEFT_PREP = 'left_sleeve'
LEFT_GUIDE = ('The target is the mannequin wearer’s anatomical LEFT hand through the garment’s actual LEFT sleeve. '
              'Trace the left forearm to fingertips and identify the true sleeve from the garment shoulder, seam '
              'and separate opening in two views. Use an oblique sightline if the near pad obscures a lip. '
              'Preserve the other supporting fold while admitting slack and positioning the left fingertips '
              'between the two lips. Advance only the traced left cuff, then check its settled encirclement.')
HAND_METHODS = {
    'left_sleeve_reveal_from_hands': LEFT_GUIDE + ' First rotate the working pad out of the view of the two actual sleeve lips.',
    'left_sleeve_below_fingertips': LEFT_GUIDE + ' Bring the near lip back in front of and slightly below the '
        'left fingertips before opening laterally. Reposition the rim rather than dragging the body hem.',
    'left_sleeve_slack_regrasp': LEFT_GUIDE + ' Keep the best support while feeding local slack. Select a '
        'visible fold outside the true left cuff so the working pad no longer obscures its second lip.',
}
WRIST_METHODS = {
    'anchor_left_present_right': 'Keep the already threaded anatomical left wrist inside its correct left sleeve. '
        'Trace the garment’s separate right sleeve and both lips from a second view, bring the right opening '
        'in front of the right fingertips, and advance with lateral slack while watching the seated left cuff.',
    'oblique_right_cuff': 'Protect the seated left cuff and change the working wrist sightline so the near pad '
        'exposes the second lip of the right sleeve. Feed the right fingertips between the visible lips; '
        'advance only if the same right cuff passes the wrist and the left remains seated.',
    'right_edge_regrasp': 'Support the seated left sleeve with slack. At the right sleeve pick a newly visible '
        'outer fold outside its mouth, keep the right opening visible through regrasp, then align at fingertip '
        'height. Stop when a changed physical test cannot be justified from the views.',
}
ANCHOR_RULE = (' Keep the left hand through the anatomical left sleeve at every boundary. If its seating '
               'becomes uncertain change sightline before another pull. If it visibly leaves the sleeve, stop. '
               'After both wrists are seated preserve both in distinct correct sleeves through downstream stages.')
OTHER_METHODS = {
    'supported_progress': 'Retain the last independently verified relation while testing only the adjacent goal. '
        'Use a short motion with the opposite support steady and verify the contact after relaxing.',
    'oblique_recovery': 'Keep the stronger contact steady, change the free side approach or sightline before the '
        'next physical test, and stop if the same occluded or slipped contact persists.',
}


def target_for(gate):
    if gate not in gates.GATE_ORDER or gates.GATE_ORDER.index(gate) < gates.GATE_ORDER.index('carried_to_hands'):
        return None
    return gates.DRESSED if gate == 'both_shoulders' else gates.next_gate(gate)


def method_options(target):
    if target == 'one_wrist':
        return HAND_METHODS
    return WRIST_METHODS if target == 'both_wrists' else OTHER_METHODS


def select_method(target, prior):
    options = list(method_options(target))
    used = {row.get('method', 'supported_progress') for _, row in prior}
    for method in options:
        if method not in used:
            return method
    # Another physical exposure is useful only if there is actual contact/visibility evidence to correct.
    recent = sorted((r for _, r in prior if r.get('run_id')), key=lambda r: r.get('finished_utc') or '')
    if len(recent) >= len(options) and all(not r.get('acknowledged_steps') for r in recent[-len(options):]):
        return None
    physical = [r for _, r in prior if r.get('acknowledged_steps', 0) > 0 and (r.get('last_review') or {}).get('evidence')]
    if not physical:
        return None
    last = max(physical, key=lambda r: r.get('finished_utc') or '')
    relation = (last.get('last_review') or {}).get('wrist_relation')
    if relation in ('fingertip_outside', 'overhead_pass', 'loose_drape'):
        preferred = options[-1]
    elif relation == 'sightline_uncertain':
        preferred = options[0]
    else:
        preferred = options[1]
    prior_method = (last.get('method') or '').partition('--retry-')[0]
    if preferred == prior_method:
        preferred = options[(options.index(preferred) + 1) % len(options)]
    attempt = 1 + sum(m is not None and m.startswith(preferred+'--retry-') for m in used)
    return f'{preferred}--retry-{attempt}'



def completed_by_slot():
    by_slot = {}
    for path in sorted(CONTINUATIONS.glob('atlas-demo*-a*/report.json')):
        row = practice.read(path)
        if row.get('finished_utc') and row.get('status') in ('retained', 'lost', 'uncertain', 'budget_exhausted','policy_no_motion','visual_plateau'):
            by_slot.setdefault((row['source_slot_sha256'], row['target']), []).append((path, row))
    return by_slot


def awaiting_next_gate(path, row):
    if row.get('status') != 'retained' or not row.get('capture_qc'):
        return False
    if row.get('target') == gates.DRESSED:
        return True
    # If the earned slot failed restoration, try a different manipulation from the last usable parent.
    for name in ('stabilized-restore-result.json', 'restore-result.json'):
        receipt = path.parent / name
        if receipt.is_file():
            return practice.read(receipt)['status'] == 'validated'
    return True


def select_start(preferred=None):
    """Freeze a verified parent and an unused change. Historical failures consume no new demo IDs."""
    history = completed_by_slot()
    reports = [path for source in ('atlas-demo*-a*', gates.PILOT2_RUN)
               for kind in ('*/report.json', '*/stabilized/report.json')
               for path in practice.PRACTICE.glob(f'{source}/{kind}')]
    ranked = []
    for path in reports:
        data = practice.read(path)
        gate = data.get('gate')
        target = target_for(gate)
        if not target or not qualified_parent(data):
            continue
        prior = history.get((data['slot_sha256'], target), [])
        prior = list(prior)
        for legacy in path.parent.glob('next-*/report.json'):
            legacy_row = practice.read(legacy)
            if legacy_row.get('target') == target:
                prior.append((legacy, legacy_row))
        if any(r.get('status') == 'running' and not r.get('finished_utc') for _,r in prior):
            continue
        if any(awaiting_next_gate(p, r) for p, r in prior):
            continue
        method = select_method(target, prior)
        if method:
            matches = bool(preferred and data.get('source_run') == preferred.get('source_run')
                           and data.get('settled_step') == preferred.get('original_step')
                           and data.get('gate') == preferred.get('gate'))
            ranked.append((not matches, -gates.GATE_ORDER.index(gate), len(prior), str(path), method))
    for _, _, _, name, method in sorted(ranked):
        path = Path(name)
        try:
            gates.source_report(path, terminal_source=True)
        except (KeyError, OSError, ValueError):
            continue
        return path, method
    return None


def prior_evidence(path, source, target):
    history = completed_by_slot().get((source['slot_sha256'], target), [])
    for previous in sorted(path.parent.glob('next-*/report.json')):
        row = practice.read(previous)
        if row.get('finished_utc') and row.get('source_slot_sha256') == source['slot_sha256']:
            history.append((previous, row))
    evidence = []
    for previous, row in sorted(history, key=lambda item: item[1].get('finished_utc') or ''):
        review = row.get('last_review') or {}
        if review.get('evidence'):
            evidence.append(dict(report=previous.relative_to(practice.OUT).as_posix(), sha256=sha256(previous),
                                 verdict=review.get('verdict'), evidence=review['evidence'],
                                 settled_step=review.get('settled_step')))
    return evidence


def grounded_sides(review):
    """Recompute both anatomical assignments from observed two-view traces."""
    proofs = [p for p in review['wrist_proofs'] if p.get('correct_anatomical_sleeve') is True]
    checked = grounded_wrists(dict(review, wrist_proofs=proofs), 'one_wrist')
    return set(checked['seated_wrists'])


def required_sides(gate):
    return {'left_wrist'} if gate == 'one_wrist' else {'left_wrist', 'right_wrist'}


def qualified_parent(source):
    gate = source.get('gate')
    if not target_for(gate) or source.get('status') != 'validated' or not source.get('finished_utc'):
        return False
    if gate == 'carried_to_hands':
        orig = source.get('public_source_review') or {}
        checked = source.get('review') or {}
        return (orig.get('gate') == gate and orig.get('verdict') == 'retained' and
                checked.get('same_contact') == checked.get('after_motion') == 'retained' and
                all(len(set(r.get('views', [])) & set(CAMERAS)) >= 2 for r in (orig, checked)) and
                bool(source.get('public_frame_sha256', {}).get('restored.jpg')))
    return wrist_proof_matches(source)


def wrist_proof_matches(source):
    gate = source['gate']
    proof = source.get('wrist_restore_proof') or {}
    if (proof.get('verdict') != 'retained' or proof.get('left_retained_throughout') is not True or not source.get('slot_sha256')
            or proof.get('slot_sha256') != source['slot_sha256']
            or proof.get('checkpoint_step') != source.get('checkpoint_step')):
        return False
    hashes = source.get('public_frame_sha256', {})
    required = {'source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg'}
    if 'stabilized' in source.get('source_kind', '') or source.get('source_kind') == gates.PILOT2_KIND:
        required.add('replayed.jpg')
    if source.get('source_kind') == gates.PILOT2_DERIVED:
        required.add('precondition.jpg')
    if not all(proof.get('frame_sha256', {}).get(n) == hashes.get(n) and hashes.get(n) for n in required):
        return False
    try:
        return required_sides(gate) <= grounded_sides(proof)
    except (KeyError, TypeError, ValueError):
        return False


def review_cuffs(folder, images, gate, context, *, preserve_left=True, micro_cue=False):
    schema = localized_wrist_schema()
    schema['properties']['left_retained_throughout'] = {'type':'boolean'}
    schema['required'] = [*schema['required'], 'left_retained_throughout']
    side = schema['properties']['wrist_proofs']['items']
    side['properties']['correct_anatomical_sleeve'] = {'type':'boolean'}
    side['required'].append('correct_anatomical_sleeve')
    if micro_cue:
        from participant.collection import atlas_wrist_candidates as candidates
        schema['properties'].update(micro.CUE_FIELDS)
        schema['required'].extend(micro.CUE_FIELDS)
        schema['properties'].update(candidates.FIELDS)
        schema['required'].extend(candidates.FIELDS)
        context += micro.REVIEW_PROMPT + candidates.GUIDE
    required = required_sides(gate)
    aim = ('Prove the LEFT wrist in the anatomically LEFT sleeve. The right may be unthreaded.'
           if len(required)==1 else 'Prove both wrists in the distinct, anatomically corresponding sleeves.')
    prompt = (context + ' ' + aim + ' Check this stage as well: ' + GATES[gate] +
              ' Trace each anatomical forearm, fingertips and wrist, then trace the actual cuff to its garment '
              'side via the sleeve seam, body and neckline. Label the two true sleeve mouths opening_A/B '
              'consistently in this review. A lower hem, overhead drape or the wrong sleeve fails. '
              'For each side give two actual corroborating named views, and set correct_anatomical_sleeve '
              'true only for the correct garment side. Set left_retained_throughout only when the same left '
              'cuff is visible on the wrist in all panels. Retained requires the whole target in the settled '
              'boundary, including all required sides. Describe evidence and any lost or occluded side in Korean.')
    actor = practice.make_actor(folder)
    try:
        review = actor.invoke(prompt, images, schema)['decision']
    finally:
        actor.close()
    named = set(review['views'])
    if not named <= set(CAMERAS) or not review['evidence'].strip() or review['verdict'] not in practice.VERDICTS:
        raise ValueError('invalid cuff review')
    sides = grounded_sides(review)
    judged = grounded_wrists(review, 'one_wrist' if len(required)==1 else 'both_wrists')
    verdict = judged['verdict']
    if verdict == 'retained' and (len(named)<2 or not required <= sides or (preserve_left and not review['left_retained_throughout'])):
        verdict = 'uncertain'
    side_status = {side: ('unconfirmed' if status == 'seated' and side not in sides else status)
                   for side, status in judged['wrist_side_status'].items()}
    if micro_cue:
        review['safe_next_sides'] = [s for s in review['safe_next_sides'] if s not in sides] if len(named)>=2 else []
    return dict(review, gate=gate, verdict=verdict, seated_wrists=sorted(sides), wrist_side_status=side_status)


def slot_wrist_review(folder, runtime, report):
    names = ['source.jpg']
    if report.get('source_kind') == gates.PILOT2_DERIVED:
        names.append('precondition.jpg')
    if 'replayed.jpg' in report['public_frame_sha256']:
        names.append('replayed.jpg')
    names += ['restored.jpg','moved.jpg','settled.jpg']
    frames = [folder / n for n in names]
    hashes = {n:sha256(folder/n) for n in names}
    if any(v != report['public_frame_sha256'].get(k) for k,v in hashes.items()):
        raise ValueError('wrist registration frames differ from the physical restore trial')
    review = review_cuffs(runtime/'wrist-registration-reviewer', frames, report['gate'],
                          'Panels show the original source, optional replay at the actual saved boundary, '
                          'current reset from that slot, test lift and its neutral settle. Require the same '
                          'sleeve contact in ALL panels through the actual reset and settled lift.')
    return dict(review, slot_sha256=report['slot_sha256'], checkpoint_step=report['checkpoint_step'],frame_sha256=hashes)


def review_start(parent, folder, source):
    reference, current = parent.parent / 'restored.jpg', folder / 'frames/000000.jpg'
    if sha256(reference) != source['public_frame_sha256']['restored.jpg']:
        raise ValueError('validated reference frame hash mismatch')
    if source['gate'] == 'carried_to_hands':
        schema = {'type':'object','additionalProperties':False,'required':['verdict','views','evidence'],
                  'properties':{'verdict':{'type':'string','enum':list(practice.VERDICTS)},
                                'views':{'type':'array','items':{'type':'string','enum':list(CAMERAS)}},
                                'evidence':{'type':'string'}}}
        schema['properties'].update(micro.CUE_FIELDS)
        schema['required'].extend(micro.CUE_FIELDS)
        actor = practice.make_actor(folder/'source-reviewer')
        try:
            review = actor.invoke('Compare the validated hand waypoint and the current reset. Confirm the same '
                'garment opening at the identifiable hands and BOTH supported folds in two current views. '
                'Report uncertain for occlusion, lost for a clear miss. Describe the evidence in Korean.' + micro.REVIEW_PROMPT,
                [reference,current],schema)['decision']
        finally:
            actor.close()
        views = set(review['views'])
        if review['verdict'] not in practice.VERDICTS or not views <= set(CAMERAS) or not review['evidence'].strip():
            raise ValueError('invalid restored hand waypoint review')
        if review['verdict'] == 'retained' and len(views) < 2:
            review['verdict'] = 'uncertain'
    else:
        review = review_cuffs(folder/'source-reviewer', [reference,current], source['gate'],
                              'Panels show the validated reference reset and the new active reset at local step zero. '
                              'The same required anatomical contacts and source stage must be present in BOTH panels.',
                              micro_cue=source['gate'] == 'one_wrist')
    return dict(review, reference_sha256=sha256(reference), current_sha256=sha256(current))


def review_motion(folder, gate, prediction, start, immediate, settled, *, micro_cue=False):
    frames = [folder/'frames'/f'{i:06d}.jpg' for i in (start, immediate, settled)]
    context = ('Panels show before action, immediately after, and after neutral settling. '
               'Judge actual changes independently of this prospective prediction: ' + prediction)
    if gate != 'one_wrist':
        context += ' Check that the left cuff remained on its original wrist throughout the interval.'
    review = review_cuffs(folder/f'cuff-reviewer-{settled:06d}', frames, gate, context,
                          preserve_left=gate != 'one_wrist', micro_cue=micro_cue)
    left = review['wrist_side_status']['left_wrist']
    lost_left = gate != 'one_wrist' and left in ('overhead_pass','loose_drape','fingertip_outside','first_wrist_lost')
    return dict(review, start_step=start, action_end_step=immediate, settled_step=settled, source_anchor_lost=lost_left)


def publish(folder, report):
    outcome = report['status']
    closed = bool(report.get('finished_utc'))
    step = report.get('acknowledged_steps', 0)
    diagnostic = report.get('last_review') or report.get('source_check')
    if report.get('activity') in ('plan_reassessment','waiting_plan_review','plan_review_finished'):
        diagnostic = report.get('last_plan_review') or diagnostic
    stage = report['target'] if outcome == 'retained' and not report.get('neck_dressing') else None
    if not stage and (report.get('source_check') or {}).get('verdict') == 'retained':
        stage = report['source_gate']
    status = ('error' if outcome == 'error' else 'closed') if closed else outcome
    state = dict(run_id=folder.name, status=status, activity=report.get('activity', 'initializing'),
                 started_at=report.get('opened_utc'), updated_at=practice.now(), step=step,
                 activity_since=report.get('activity_since'),
                 source_run=report['source_run'], source_gate=report['source_gate'],
                 source_checkpoint_step=report['checkpoint_step'], source_slot_sha256=report['source_slot_sha256'],
                 source_report=report['parent_report'], target_gate=report['target'], verified_stage=stage,
                 method=report['method'], diagnostic=diagnostic, latest_verdict=(diagnostic or {}).get('verdict'),
                 actor_calls=report.get('actor_calls', report.get('decision_count', 0)), physical_started=report.get('physical_started', False),
                 source_transitions=[0, step], qc=bool(step and report.get('capture_qc') is True),
                 fresh_evaluation=False, evaluation_enabled=False,
                 reason=('technical_error' if outcome=='error' else outcome) if closed else None)
    if report.get('branch_source'):
        state.update(branch_lane=report['branch_lane'],source_kind=report['source_kind'],prefix_target=report['prefix_steps'],
                     source_identity_sha256=report['source_identity_sha256'],verified_end_source=report.get('verified_end_source'),
                     end_validation=report.get('end_validation'))
        if report.get('neck_dressing'):
            state.update(neck_dressing=True,operator_start_gate=report.get('operator_start_gate'),
                         neck_dressing_phase=report.get('working_phase'),working_robot=report.get('working_robot'))
            if report.get('r0_autonomous_review'):
                state.update(r0_autonomous_review=True,display_step_offset=report['display_step_offset'],
                             display_step=report['display_step_offset']+step,
                             review_every_transitions=report['review_every_transitions'],
                             next_review_display_step=report['display_step_offset']+report['next_review_step'])
            for field in ('source_display_step','source_fixed_base_first_axis','source_r1_orbit_view'):
                if field in report:
                    state[field]=report[field]
            if report.get('r0_crown_lead'):
                state['r0_crown_lead']=True
            if report.get('r0_crown_continue'):
                state['r0_crown_continue']=True
            if report.get('r0_continue_with_retreat'):
                state['r0_continue_with_retreat']=True
            if report.get('r0_left_shoulder_view'):
                state['r0_left_shoulder_view']=True
            if report.get('r0_rear_guide'):
                state['r0_rear_guide']=True
            if report.get('r0_wrist_probe'):
                state['r0_wrist_probe']=True
            if report.get('r0_arm_lower'):
                state['r0_arm_lower']=True
            if report.get('r0_approach_and_lower'):
                state['r0_approach_and_lower']=True
            for flag in atlas_branch_campaign.APPROACH_PROFILE_FLAGS:
                if report.get(flag) is True:
                    state[flag]=True
        state.update(review_model=report.get('review_model'), review_effort=report.get('review_effort'),
                     last_actor_wall_s=report.get('last_actor_wall_s'), last_dispatch_wall_s=report.get('last_dispatch_wall_s'),
                     last_reviewer_wall_s=(diagnostic or {}).get('reviewer_wall_s'), ended_at=report.get('finished_utc'))
        draw_policy=(report.get('draw_summary') or {}).get('window_action')
        if draw_policy in ('physical_evidence','independent_reassessment'):
            state['draw_plan_review']=draw_policy
            state['draw_summary']=atlas_draw_counts.compact(report['draw_summary'],step)
        if report.get('plan_hold'):
            hold=report['plan_hold']
            state['plan_hold']={k:hold[k] for k in ('step','cause','status','attempts','retry_after_s','evidence') if k in hold}
        if report.get('closure_reason'):
            state.update(closure_reason=report['closure_reason'],closure_evidence=report.get('closure_evidence'))
        if 'terminal_slot' in report:
            state['terminal_slot']=report['terminal_slot']
        progress=folder/'prefix-progress.json'
        state['prefix_step']=practice.read(progress)['step'] if progress.is_file() else 0
        if state['verified_end_source']:
            state['verified_stage']=report['end_validation']['source_gate']
    practice.write(folder / 'state.json', state)


def run(folder, parent, method):
    source = gates.source_report(parent, terminal_source=True)
    target = target_for(source['gate'])
    if not target or not qualified_parent(source):
        raise ValueError('continuation requires a validated hand waypoint or a side-proven wrist at this checkpoint')
    options = method_options(target)
    base_method, suffix, retry = method.partition('--retry-')
    if base_method not in options or (suffix and not (retry.isdecimal() and int(retry) > 0)):
        raise ValueError('invalid frozen method for the source gate')
    basis = prior_evidence(parent, source, target)
    correction = options[base_method]
    if target != 'one_wrist':
        correction += ANCHOR_RULE
    if suffix:
        correction += ' This is a retry from the same verified source. Use the last independent failure below '
        correction += 'to change contact, approach or camera angle before repeating the bounded physical proof.'
    if basis:
        correction += '\nPrevious independent public-camera observations; recheck in the present scene:\n' + '\n'.join(
            v['evidence'][:550] for v in basis[-3:])
    relative = parent.relative_to(practice.OUT).as_posix()
    meta = dict(run_id=folder.name, method=method, correction=correction, prior_trials=basis,
                source_report=relative, source_checkpoint_step=source['checkpoint_step'])
    if source.get('source_kind') in (gates.PILOT2_KIND,gates.PILOT2_DERIVED):
        meta.update(source_kind=source['source_kind'], pilot_source=source['pilot_source'])
    waiting = dict(meta, parent_report=relative, parent_report_sha256=sha256(parent), source_run=source['source_run'],
                   source_gate=source['gate'], source_slot_sha256=source['slot_sha256'],
                   checkpoint_step=source['checkpoint_step'], target=target, status='waiting_resources',
                   activity='waiting_resources', acknowledged_steps=0, fresh_evaluation=False, evaluation_enabled=False)
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE'] = '1'
    try:
        while True:
            practice.check_window()
            room = practice.resources()
            if practice.has_headroom(room):
                with gates.source_lock(source, target) as available:
                    if available:
                        return gates.execute_trial(parent, source, target, folder, room, metadata=meta,
                                                   on_update=lambda r: publish(folder, r), on_reset=review_start,
                                                   lane='atlas-right')
                    waiting['activity'] = 'waiting_source'
            else:
                waiting['activity'] = 'waiting_resources'
            publish(folder, waiting)
            time.sleep(15)
    except practice.WindowClosed as exc:
        waiting.update(status='stopped_by_window', finished_utc=practice.now(), reason=str(exc), activity='closed')
        gates.write_report(folder, waiting, lambda r: publish(folder, r))
        return 'stopped_by_window'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--parent', type=Path)
    parser.add_argument('--method')
    parser.add_argument('--branch-source',type=Path)
    parser.add_argument('--lane',choices=['left','right'])
    parser.add_argument('--action-model', choices=[practice.DEFAULT_MODEL, SOL_MODEL])
    parser.add_argument('--operator-guidance')
    parser.add_argument('--align-grippers', action='store_true')
    parser.add_argument('--shoulder-sequence', action='store_true')
    parser.add_argument('--left-stripe', type=int)
    parser.add_argument('--neck-dressing', action='store_true')
    parser.add_argument('--r0-crown-lead', action='store_true')
    parser.add_argument('--r0-crown-continue', action='store_true')
    parser.add_argument('--r0-continue-with-retreat', action='store_true')
    parser.add_argument('--r0-left-shoulder-view', action='store_true')
    parser.add_argument('--r0-rear-guide', action='store_true')
    parser.add_argument('--r0-wrist-probe', action='store_true')
    parser.add_argument('--r0-arm-lower', action='store_true')
    parser.add_argument('--r0-approach-and-lower', action='store_true')
    parser.add_argument('--r0-autonomous-review', action='store_true')
    for flag in atlas_branch_campaign.APPROACH_PROFILE_FLAGS:
        parser.add_argument('--'+flag.replace('_','-'), action='store_true')
    parser.add_argument('--outward-side-regrasp', action='store_true')
    parser.add_argument('--clockwise-left-shoulder', action='store_true')
    parser.add_argument('--open-gripper-orbit', action='store_true')
    args = parser.parse_args()
    if args.outward_side_regrasp and not args.neck_dressing:
        parser.error('--outward-side-regrasp requires --neck-dressing')
    if args.clockwise_left_shoulder and not args.outward_side_regrasp:
        parser.error('--clockwise-left-shoulder requires --outward-side-regrasp')
    if args.open_gripper_orbit and not args.clockwise_left_shoulder:
        parser.error('--open-gripper-orbit requires --clockwise-left-shoulder')
    if args.r0_crown_lead and (not args.neck_dressing or args.align_grippers or args.shoulder_sequence
                              or args.outward_side_regrasp or args.clockwise_left_shoulder or args.open_gripper_orbit):
        parser.error('--r0-crown-lead requires --neck-dressing and its own movement profile')
    if args.r0_crown_continue and (not args.r0_crown_lead or args.action_model not in (None,SOL_MODEL)
                                   or practice.REVIEW_MODEL!=SOL_MODEL):
        parser.error('--r0-crown-continue requires --r0-crown-lead and both actors on Sol Ultra')
    if args.r0_continue_with_retreat and not args.r0_crown_continue:
        parser.error('--r0-continue-with-retreat requires --r0-crown-continue')
    if args.r0_left_shoulder_view and (not args.r0_crown_continue or args.r0_continue_with_retreat):
        parser.error('--r0-left-shoulder-view requires its own --r0-crown-continue profile')
    if args.r0_rear_guide and (not args.r0_crown_continue or args.r0_continue_with_retreat or args.r0_left_shoulder_view):
        parser.error('--r0-rear-guide requires its own --r0-crown-continue profile')
    if args.r0_wrist_probe and (not args.r0_crown_continue or args.r0_continue_with_retreat
                               or args.r0_left_shoulder_view or args.r0_rear_guide):
        parser.error('--r0-wrist-probe requires its own --r0-crown-continue profile')
    if args.r0_arm_lower and (not args.r0_crown_continue or any((args.r0_continue_with_retreat,
            args.r0_left_shoulder_view,args.r0_rear_guide,args.r0_wrist_probe))):
        parser.error('--r0-arm-lower requires its own --r0-crown-continue profile')
    if args.r0_approach_and_lower and (not args.r0_crown_continue or any((args.r0_continue_with_retreat,
            args.r0_left_shoulder_view,args.r0_rear_guide,args.r0_wrist_probe,args.r0_arm_lower))):
        parser.error('--r0-approach-and-lower requires its own --r0-crown-continue profile')
    try:
        atlas_branch_campaign.approach_profile(args.run_id,args.lane,args.r0_approach_and_lower,vars(args))
        autonomous=atlas_branch_campaign.autonomous_review(args.run_id,args.r0_crown_lead,
                                                           args.r0_approach_and_lower,args.r0_autonomous_review)
    except ValueError as exc:
        parser.error(str(exc))
    if autonomous and (args.action_model not in (None,SOL_MODEL) or practice.REVIEW_MODEL!=SOL_MODEL):
        parser.error('40-transition review requires its approved G5 profile and both actors on Sol Ultra')
    if args.left_stripe is not None and (not args.shoulder_sequence or args.left_stripe < 1):
        parser.error('--left-stripe requires a positive ordinal and --shoulder-sequence')
    folder = args.output.resolve()
    if not practice.RUN.fullmatch(args.run_id) or folder != CONTINUATIONS / args.run_id:
        parser.error('output must be the canonical continuation run directory')
    if args.branch_source:
        if args.parent or not args.lane or not args.method:
            parser.error('paired branch needs --lane, --branch-source and --method')
        selection=(args.branch_source.absolute(),args.method)
    elif args.action_model or args.operator_guidance or args.align_grippers or args.shoulder_sequence or args.neck_dressing:
        parser.error('Action model and operator guidance require --branch-source')
    elif args.lane or bool(args.parent) != bool(args.method):
        parser.error('--parent and --method specify one frozen trial together')
    else:
        selection = (args.parent.absolute(), args.method) if args.parent else select_start()
    if not selection:
        print('waiting_review', flush=True)
        return
    folder.mkdir(mode=0o770, parents=True, exist_ok=True)
    with (folder / 'worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (folder / 'report.json').exists():
            parser.error('this continuation run already has physical or terminal evidence')
        try:
            if args.branch_source:
                from participant.ops import atlas_branch
                outcome=atlas_branch.run(folder,*selection,args.lane,lambda report:publish(folder,report),
                                         action_model=args.action_model or (SOL_MODEL if args.r0_crown_continue or autonomous else practice.DEFAULT_MODEL),
                                         operator_guidance=args.operator_guidance, align_grippers=args.align_grippers,
                                         shoulder_sequence=args.shoulder_sequence,left_stripe=args.left_stripe,
                                         neck_dressing=args.neck_dressing,outward_side_regrasp=args.outward_side_regrasp,
                                         clockwise_left_shoulder=args.clockwise_left_shoulder,
                                         open_gripper_orbit=args.open_gripper_orbit,r0_crown_lead=args.r0_crown_lead,
                                         r0_crown_continue=args.r0_crown_continue,
                                         r0_continue_with_retreat=args.r0_continue_with_retreat,
                                         r0_left_shoulder_view=args.r0_left_shoulder_view,r0_rear_guide=args.r0_rear_guide,
                                         r0_wrist_probe=args.r0_wrist_probe,r0_arm_lower=args.r0_arm_lower,
                                         r0_approach_and_lower=args.r0_approach_and_lower,
                                         r0_autonomous_review=args.r0_autonomous_review,
                                         r0_verified_approach=args.r0_verified_approach,
                                         r1_view_before_r0_approach=args.r1_view_before_r0_approach)
            else:
                outcome = run(folder, *selection)
        except Exception:
            state_file = folder / 'state.json'
            state = practice.read(state_file) if state_file.is_file() else dict(run_id=args.run_id, step=0)
            state.update(status='error', activity='closed', reason='technical_error',
                         updated_at=practice.now(), fresh_evaluation=False, evaluation_enabled=False)
            practice.write(state_file, state)
            raise
        print(outcome, flush=True)
        if outcome == 'error':
            raise SystemExit(1)


if __name__ == '__main__':
    main()
