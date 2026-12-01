"""GPT owns every dressing action. A human may request a hold between bounded actions."""
import json
import os
import time

import numpy as np

from participant.collection.segment_bridge import SCHEMA as REVIEW_SCHEMA, validate_summary
from participant.collection.user_review import apply_action, write_json
from tools.segment_review import control_state, decide_boundary, get_segment, register_autonomy, set_control_state


CAMERA_BRIEFING = (
    'Camera orientation for this session. The five current RGB images arrive in this order: '
    'overview, robot_0_wrist, robot_1_wrist, robot_0_head, robot_1_head. '
    'The overview stays fixed during the episode and shows both robots relative to the mannequin. '
    'Each wrist view moves with its gripper and shows the nearby jaws and cloth. '
    'Each head view looks forward and down from its own robot and gives a wider view of the arms and shirt. '
    'In the review gallery the overview is above the head and wrist rows; robot_1 is the left column '
    'and robot_0 the right. An appended wrist-depth panel uses the same left/right columns. '
    'Robot IDs identify the cameras. Identify each mannequin hand by tracing its own forearm. '
    'If anatomical left or right is unclear, name the view and describe the nearer or farther hand. '
    'When a housing or cloth hides the hand or rim, compare the opposite head view and overview. '
    'Describe the relation as unconfirmed if it remains hidden.'
)

GENTLE_NEAR_BODY_STAGES = frozenset({
    'transport', 'first_sleeve', 'shoulder', 'second_sleeve', 'neck', 'orientation', 'final_check', 'recovery',
})
NEAR_BODY_MAX_STEPS, OTHER_MAX_STEPS = 4, 8
NEAR_BODY_VELOCITY_LIMIT, OTHER_VELOCITY_LIMIT, OTHER_BASE_LIMIT = 0.12, 0.50, 0.30


def bound_gentle_action(action, steps, stage):
    near_body = stage in GENTLE_NEAR_BODY_STAGES
    # Scale both robots together to preserve the requested direction and relative velocities.
    # The ninth channel is gripper intent, not a velocity.
    limit = NEAR_BODY_VELOCITY_LIMIT if near_body else OTHER_VELOCITY_LIMIT
    ratio = float(np.abs(action[:, :8]).max()) / limit
    if not near_body:
        ratio = max(ratio, float(np.abs(action[:, :3]).max()) / OTHER_BASE_LIMIT)
    scale = 1 / max(1.0, ratio)
    bounded = action.copy()
    bounded[:, :8] *= scale
    max_steps = NEAR_BODY_MAX_STEPS if near_body else OTHER_MAX_STEPS
    return bounded, min(steps, max_steps), scale


def run_autonomous(*, sim, actor, obs, args, root, trace, actor_root, task, interface,
                   manifest, event, prepare_observation, validate_decision, action_schema,
                   token_usage, check_interrupt, reset_actor, web, checkpoint_control=None,
                   checkpoint_rejected=None):
    schema = dict(action_schema, required=[*action_schema['required'], 'observation_review'],
                  properties=dict(action_schema['properties'], observation_review=REVIEW_SCHEMA))
    atlas = None
    v4 = False
    run_started = time.monotonic()
    assigned_transport = None
    tested_factor = None
    presentation_recovery = False
    separate_presentation = False
    micro_enabled = False
    wrist_control = {}
    first_grasp_robot = None
    bilateral_retained = False
    if getattr(args, 'atlas_goal', None):
        from participant.collection.atlas import Progress, GATES, GUIDE, SCHEMA, SETTLE_STEPS, blinded_probe
        atlas = Progress(args.atlas_goal)
        schema['required'].append('atlas_observation')
        schema['properties']['atlas_observation'] = SCHEMA
        task += '\n\n' + GUIDE
        from participant.collection.atlas import VERSION, WRIST_GUIDE, WRIST_GATES, WRIST_CORRECTIONS
        v4 = os.environ.get('PHYRC_ATLAS_METHOD_VERSION') == VERSION
        if v4:
            from participant.collection import atlas_skills as skills, atlas_presentation
            from participant.collection import atlas_wrist_micro as micro
            micro_enabled = (os.environ.get('PHYRC_ATLAS_WRIST_MICRO') == '1'
                             and not getattr(args,'initial_slot',None) and not manifest.get('replay_steps_completed'))
            if micro_enabled:
                manifest['atlas_wrist_policy'] = micro.VERSION
            ids = [i for i in os.environ.get('PHYRC_ATLAS_SKILL_IDS', '').split(',') if i]
            assigned_transport = int(os.environ['PHYRC_ATLAS_TRANSPORT_STEPS'])
            if assigned_transport not in (5, 20):
                raise ValueError('invalid Atlas first transport assignment')
            manifest.update(atlas_skill_ids=ids, atlas_method_version=VERSION,
                            atlas_first_transport_limit=assigned_transport)
            tested_factor = os.environ.get('PHYRC_ATLAS_TEST_FACTOR')
            presentation_recovery = os.environ.get('PHYRC_ATLAS_PRESENTATION_RECOVERY') == '1'
            # A promoted wrist procedure can be reused while another variation is being compared.
            separate_presentation = presentation_recovery and tested_factor != atlas_presentation.FACTOR
            schema['properties']['atlas_observation'] = skills.annotated_schema(
                SCHEMA, ids, tested_factor, separate_presentation=separate_presentation)
            if separate_presentation:
                task += (' Set presenting_hem=true only for a commanded bilateral hem presentation. '
                         'Report use of the current comparison variation independently.')
            if tested_factor:
                task += ('\nReport tested_factor_applied=true only when the forthcoming nonneutral command '
                         'actually executes the specific added variation in your assigned procedure. '
                         'For ordinary baseline actions or setup set false and factor_robot=none. Identify '
                         'which robot executes the variation; a prompt alone is insufficient.')
            task += WRIST_GUIDE
            task += ('\nSelect proof_robot (robot_0 or robot_1) for each grasp test; use none for other gates. '
                     'First close on a visible fold as setup with probe_gate=none. Then lift that same pad '
                     'at least +0.05 normalized with its grip held closed for a short load test. For the '
                     'second support, lift the OTHER fold while preserving the tested first grip. '
                     'Mark transport_toward_hands true on travel carrying both ends toward the hand waypoint. '
                     f'For the FIRST clear transport segment request up to {assigned_transport} transitions, '
                     'stopping sooner if the route demands it. Predict the visibility of BOTH folds at settling. '
                     'Verify carried_to_hands at the common waypoint directly in front of both identifiable hands.')

    study_stop = getattr(args, 'slot_study_stop_step', None)
    action_limit = study_stop or args.max_steps
    supervised_close = args.until_full_score_or_feedback
    if supervised_close:
        schema['properties']['tool'] = {'type': 'string', 'enum': ['act']}
    end_guidance = ('The supervisor controls episode closure. Continue with a bounded action.'
                    if supervised_close else 'Use stop only when meaningful recovery is exhausted; '
                    'use finish_episode when dressing appears complete. Each ends the episode.')
    run, journal = args.run_id, web.journal
    hold_count = actions = consecutive_failures = 0
    start = acknowledged_step = manifest['simulation_steps']
    receipt = manifest['autonomous_control'] = dict(mode='gpt_only', intervention_count=0)
    manifest['human_intervention'] = False
    direction = None
    recent_actions = []
    recent_visual_reviews = []
    active = True
    camera_briefing_pending = args.camera_briefing
    gentle = getattr(args, 'gentle_wrist_dressing', False)
    recheck = 'after at most 20 policy steps. '
    if gentle:
        near_stages = ', '.join(sorted(GENTLE_NEAR_BODY_STAGES))
        recheck = (f'after at most {NEAR_BODY_MAX_STEPS} policy steps in these stages: {near_stages}. '
                   f'For those stages the normalized velocity component limit is {NEAR_BODY_VELOCITY_LIMIT}. '
                   f'All other stages allow at most {OTHER_MAX_STEPS} steps, with a velocity component limit '
                   f'of {OTHER_VELOCITY_LIMIT} and a base velocity component limit of {OTHER_BASE_LIMIT}. '
                   'A single factor scales all eight motion channels of both robots when needed. '
                   'Gripper intents are preserved. ')

    def persist():
        write_json(trace / 'attempt.json', manifest)

    def execute(action, steps, kind, index, intent):
        nonlocal obs, active, acknowledged_step, recent_actions
        step = manifest['simulation_steps']
        end = step + steps
        boundaries = checkpoint_control.boundaries(step, end) if checkpoint_control else (end,)
        first_action = len(web.actions)
        for boundary_step in boundaries:
            dispatched = time.monotonic()
            obs, active = apply_action(sim, obs, manifest, event, web, action, boundary_step - step,
                                       kind, index, intent, allow_end=True)
            if atlas:
                manifest['last_dispatch_wall_s'] = time.monotonic() - dispatched
            acknowledged_step = manifest['simulation_steps']
            persist()
            check_interrupt()
            if not active:
                break
            if checkpoint_control:
                record = checkpoint_control.save_due(sim, acknowledged_step, obs,
                                                     rejected=checkpoint_rejected, prefix='step')
                if record is not None:
                    event({'type': 'dressing_checkpoint', 'step': acknowledged_step, **record})
            step = acknowledged_step
        recent_actions = (recent_actions + web.actions[first_action:])[-4:]

    def infer():
        nonlocal consecutive_failures, actor, camera_briefing_pending
        call = manifest['actor_calls_attempted']
        folder = actor_root / 'observations' / f'autonomous-{call:05d}'
        payload, images = prepare_observation(obs, folder)
        instructions = task
        if camera_briefing_pending:
            instructions += '\n\n' + CAMERA_BRIEFING
        prompt = (instructions + '\nReturn observation_review in Korean. Its analysis and outcome describe the observed '
                  'effect of recent executed actions up to this CURRENT camera observation; label failures '
                  'and uncertainties. Its next_prompt is the NEW intended action and is not observed evidence. '
                  'Review the whole current segment when possible. Your next action is rechecked by observation '
                  + recheck + end_guidance + '\n'
                  + 'Compare your recent public visual reviews with the current hand, rim and support. '
                  + 'These are earlier camera interpretations and may have been occluded.\n'
                  + json.dumps(dict(current_step=manifest['simulation_steps'], recent_actions=recent_actions,
                                    recent_visual_reviews=recent_visual_reviews),
                               ensure_ascii=False, allow_nan=False))
        if atlas and atlas.last_probe:
            prompt += '\nIndependent camera test of the preceding contact: ' + json.dumps(
                atlas.last_probe, ensure_ascii=False)
        if atlas:
            prompt += atlas.recovery_prompt()
            if atlas.recovery.get('active'):
                prompt += ' Send an actual bounded adjustment or proof motion; the supervisor supplies passive settle steps.'
        if v4:
            wrist = manifest.get('atlas_wrist_diagnostic', {})
            if wrist:
                prompt += '\nLast tested wrist passage: ' + json.dumps(wrist, ensure_ascii=False)
                prompt += ' ' + WRIST_CORRECTIONS.get(wrist.get('wrist_relation'), '')
            presentation_result = manifest.get('atlas_bilateral_presentation')
            if presentation_result:
                prompt += ('\nSettled supported-hem presentation at the two wrist lines: '
                           + presentation_result['verdict'] + ' ' + presentation_result['evidence']
                           + ' ' + atlas_presentation.next_action(presentation_result, presentation_recovery,
                                                                  manifest.get('atlas_verified_landmarks', {})))
            if manifest.get('atlas_setup_feedback'):
                prompt += '\n' + manifest['atlas_setup_feedback']
            transport = manifest.get('atlas_first_transport')
            if transport and transport.get('verdict'):
                prompt += '\nSettled public-camera review of the first transport: ' + transport['verdict'] + ' ' + transport['evidence']
        if direction:
            prompt += '\nHuman direction from the reviewed public clip: ' + direction
        request_schema = schema
        if wrist_control.get('active'):
            annotation = schema['properties']['atlas_observation']
            annotation = dict(annotation,required=[*annotation['required'],*micro.ACTION_FIELDS],
                              properties=dict(annotation['properties'],**micro.ACTION_FIELDS))
            request_schema = dict(schema,properties=dict(schema['properties'],atlas_observation=annotation,
                steps=dict(schema['properties']['steps'],minimum=1,maximum=micro.MAX_STEPS)))
            prompt += '\n' + micro.GUIDE + '\nCurrent settled wrist review and action budget: ' + json.dumps(
                wrist_control,ensure_ascii=False)
        prompt += '\nPublic interface: ' + json.dumps(interface, allow_nan=False)
        prompt += '\nCurrent public observation: ' + json.dumps(payload, allow_nan=False)
        if args.wrist_depth_panel:
            from participant.collection.wrist_depth import append_wrist_depth_panel
            images, panel = append_wrist_depth_panel(obs, images, folder, None)
            prompt += '\nCurrent public wrist depth: ' + json.dumps(panel, allow_nan=False)
        manifest['activity'] = 'model_request'
        manifest['actor_calls_attempted'] += 1
        persist()
        begun, result = time.monotonic(), None
        try:
            try:
                result = actor.invoke(prompt, images, request_schema)
            finally:
                actor_ended = time.monotonic()
            if camera_briefing_pending:
                event(dict(type='camera_briefing_delivered', model_call_index=call))
                camera_briefing_pending = False
            if args.named_actions:
                from participant.collection.named_actions import normalize_result
                result = normalize_result(result)
            decision = dict(result['decision'])
            summary = validate_summary(decision.pop('observation_review'))
            endpoint, observation = None, None
            atlas_data = decision.pop('atlas_observation') if atlas else None
            if supervised_close and decision['tool'] != 'act':
                raise ValueError('expected an act decision in supervisor-terminated collection')
            action = validate_decision(decision)
            if atlas:
                if v4 and (atlas_data.get('skill_id') not in ('none', *ids)
                           or atlas_data.get('proof_robot') not in ('none', 'robot_0', 'robot_1')
                           or type(atlas_data.get('transport_toward_hands')) is not bool):
                    raise ValueError('missing or invalid Atlas skill or movement annotation')
                observation, endpoint = atlas.observe(atlas_data, manifest['simulation_steps'], summary['labels'])
                if atlas.recovery.get('active') and not np.any(action) and not wrist_control.get('active'):
                    raise ValueError('recovery action needs a physical adjustment or proof command')
        except Exception as exc:
            consecutive_failures += 1
            usage = token_usage.record(call, result, call_failed=True)
            event(dict(type='model_error', model_call_index=call, error_type=type(exc).__name__,
                       error=str(exc), usage_accounting=usage, actor_started_monotonic_s=begun,
                       actor_ended_monotonic_s=actor_ended))
            if consecutive_failures == 1:
                try:
                    actor = reset_actor()
                    camera_briefing_pending = args.camera_briefing
                except Exception as reset_error:
                    consecutive_failures += 1
                    event(dict(type='actor_reset_error', error_type=type(reset_error).__name__, error=str(reset_error)))
            return None
        finally:
            manifest['actor_call_wall_s'] += time.monotonic() - begun
            token_usage.update_manifest(manifest)
        consecutive_failures = 0
        index = manifest['decisions_completed']
        manifest['decisions_completed'] += 1
        usage = token_usage.record(call, result)
        token_usage.update_manifest(manifest)
        event(dict(type='decision', decision_index=index, model_call_index=call, **result,
                   actor_started_monotonic_s=begun, actor_ended_monotonic_s=actor_ended,
                   usage_accounting=usage, human_guided=bool(direction), method='gpt_only'))
        if observation:
            manifest['last_actor_wall_s'] = actor_ended - begun
            if observation['decisions_without_advance'] == 0:
                manifest['last_progress_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            manifest['atlas_progress'] = dict(observation, analysis=summary['analysis'],
                                              next_plan=summary['next_prompt'], labels=summary['labels'])
            event(dict(type='atlas_observation', **manifest['atlas_progress']))
            persist()
        return decision, action, summary, index, endpoint

    def boundary(reason, summary, terminal=None):
        nonlocal hold_count, start, actions, direction, obs
        hold_count += 1
        hold = f'hold-{hold_count:04d}'
        step, sim_time = manifest['simulation_steps'], float(obs['simulation_time_s'])
        if active:
            result = sim.dispatch('hold', dict(hold_id=hold, reason=reason))
            if (not result.get('held') or not result.get('active') or sim.observation_step != step
                    or float(result['observation']['simulation_time_s']) != sim_time):
                raise RuntimeError('collector failed to hold at the observed boundary')
            obs = result['observation']
            if reason == 'start_state_review' and args.save_checkpoint_on_start:
                write_json(trace / 'start-checkpoint.json', sim.dispatch('save_checkpoint', {'key': run + '-start'}))
        record = web.review(obs=obs, start=start, end=step, hold=hold, reason=reason,
                            manifest=manifest, event=event, actor_review=summary)
        if summary:
            # Only repeat what the action actor observed. Journal rows also contain evaluator data.
            recent_visual_reviews.append(dict(start_step=start, end_step=step, outcome=summary['outcome'],
                                              analysis=summary['analysis']))
            del recent_visual_reviews[:-3]
        # This transaction linearizes an intervention arriving during clip publication.
        if active and terminal != 'full_score':
            status = decide_boundary(journal, run, hold, bool(terminal),
                                     require_feedback=supervised_close and not atlas and terminal == 'actor_error')
        else:
            status = 'closing'
            set_control_state(journal, run, status)
        overridden = status == 'held'
        manifest.update(status='held', activity='awaiting_web_feedback' if overridden else 'autonomous_review')
        receipt.update(current_hold=hold, hold_count=hold_count, observation_step=step)
        persist()
        automatic_checkpoints = checkpoint_control is not None and getattr(args, 'checkpoint_every_review', False)
        if active and automatic_checkpoints and step > start and not terminal:
            record = checkpoint_control.reuse_saved(step, str(step))
            if record is None:
                record = checkpoint_control.save_held(
                    sim, step, obs, f'review-{step:06d}', str(step), rejected=checkpoint_rejected)
            event({'type': 'review_checkpoint', 'step': step, **record})
        if overridden:
            reply = web.wait(record, sim, check_interrupt, event)
            receipt['intervention_count'] += 1
            manifest['human_intervention'] = True
            persist()
            if reply['action'] == 'finish':
                terminal = 'human_finish'
            elif atlas:
                # A revision at an ordinary hold resumes this episode at the observed boundary.
                # A concurrently reached verified end, budget or technical failure still closes.
                if not terminal:
                    direction = reply['text']
            elif supervised_close:
                terminal = 'human_feedback'
            elif reason != 'hard_horizon':
                terminal = None
                direction = reply['text']
            set_control_state(journal, run, 'closing' if terminal else 'running')
        if terminal:
            save_final = checkpoint_control is not None and checkpoint_control.begin_finish()
            if active:
                if save_final or automatic_checkpoints:
                    record = checkpoint_control.reuse_saved(step, 'finish')
                    if record is None:
                        record = checkpoint_control.save_held(
                            sim, step, obs, f'finish-{step:06d}', 'finish', rejected=checkpoint_rejected)
                    event({'type': 'final_checkpoint', 'step': step, **record})
                sim.dispatch('finish_episode')
            set_control_state(journal, run, 'closed')
            receipt['close_reason'] = terminal
            receipt['task_outcome'] = {
                'model_finish_episode': 'visually_complete_unverified',
                'bilateral_elbow_visual': 'visual_target_met', 'visual_plateau': 'stagnated',
                'recovery_exhausted': 'stagnated', 'repeated_probe_failure': 'stagnated', 'reviewer_error': 'technical_failure',
                'actor_error': 'technical_failure', 'human_finish': 'human_finished',
                'human_feedback': 'human_finished', 'full_score': 'full_score',
            }.get(terminal, 'incomplete')
            event(dict(type='autonomous_finish', reason=terminal, observation_step=step,
                       neutral_steps=0, human_intervention=manifest['human_intervention']))
            persist()
            return 'closed'
        result = sim.dispatch('resume', {'hold_id': hold, 'human_feedback': overridden})
        if (result.get('held') or not result.get('active') or sim.observation_step != step
                or float(result['observation']['simulation_time_s']) != sim_time):
            raise RuntimeError('collector failed to resume the same observed boundary')
        obs = result['observation']
        start, actions = step, 0
        if summary and not overridden:
            web.direction = summary['next_prompt']
        manifest.update(status='collecting', activity='observing')
        persist()
        return 'reobserve' if overridden else 'continue'

    def full_score(step):
        if not supervised_close:
            return False
        sample, _ = web.score_at(step)
        if sample is None:
            raise RuntimeError(f'official score sample missing at acknowledged step {step}')
        return sample['raw_points'] == 50 and (not v4 or sample.get('success') is True)

    register_autonomy(journal, run)
    try:
        starting_reason = 'replay_boundary' if manifest.get('replay_steps_completed') else 'start_state_review'
        if boundary(starting_reason, None) == 'closed':
            return obs
        reason = None
        while True:
            check_interrupt()
            if control_state(journal, run) == 'pause_requested':
                if boundary('human_intervention', None) == 'closed':
                    return obs
            if wrist_control.get('active'):
                latest = wrist_control['cue']
                stop = (latest.get('contact_issue') if latest.get('contact_issue') in ('unsafe','slipped_wrist')
                        else 'microstep_budget' if wrist_control['requests'] >= micro.MAX_DECISIONS
                        else 'insufficient_settle_budget' if action_limit - acknowledged_step <= SETTLE_STEPS else None)
                if stop:
                    wrist_control['stop_reason'] = stop
                    event(dict(type='atlas_wrist_micro_close',step=acknowledged_step,reason=stop))
                    boundary('recovery_exhausted',None,'recovery_exhausted')
                    return obs
            proposal = infer()
            check_interrupt()
            if not proposal:
                terminal = 'actor_error' if consecutive_failures >= 2 else None
                if boundary('actor_error', None, terminal) == 'closed':
                    return obs
                continue
            decision, action, summary, index, endpoint = proposal
            if endpoint and boundary(endpoint, summary, endpoint) == 'closed':
                return obs
            step = manifest['simulation_steps']
            requested_action, model_steps = action, decision['steps']
            micro_active = wrist_control.get('active',False)
            if micro_active:
                observation = manifest['atlas_progress']
                wrist_control['requests'] += 1
                cue = wrist_control['cue'] if wrist_control['cue_step'] == step else {}
                try:
                    micro.validate(action,model_steps,purpose=observation.get('purpose'),side=observation.get('side'),
                                   cue=cue,previous_side=wrist_control['previous_side'],closed_grips=skills.closed_grips(obs))
                    if (len(set(observation['views']) & set(micro.CAMERAS)) < 2 or not observation['prediction'].strip()):
                        raise ValueError('Name two current camera views and a prospective settled result')
                except ValueError as exc:
                    wrist_control['last_rejection'] = str(exc)
                    event(dict(type='atlas_wrist_micro_held',step=step,decision_index=index,reason=str(exc)))
                    persist()
                    continue
                wrist_control.pop('last_rejection',None)
            if gentle and decision['tool'] == 'act':
                action, model_steps, scale = bound_gentle_action(action, model_steps, decision['stage'])
            settle = args.post_action_settle_steps if np.any(action[:, :8]) else 0
            terminal = None
            if decision['tool'] != 'act':
                reason = terminal = 'model_' + decision['tool']
            elif control_state(journal, run) == 'pause_requested':
                reason = 'human_intervention'
            elif not reason and actions and (actions >= args.segment_decisions or
                    step - start + model_steps + settle > args.segment_steps):
                reason = 'segment_budget'
            elif not reason and actions and web.stage != decision['stage']:
                reason = 'stage_change'
            if reason:
                disposition = boundary(reason, summary, terminal)
                reason = None
                if disposition == 'closed':
                    return obs
                if disposition == 'reobserve':
                    continue  # the proposed action predates the human correction
            if control_state(journal, run) == 'pause_requested':
                continue  # a newly requested intervention owns the next action boundary
            if not actions:
                web.direction = summary['next_prompt']
            web.stage, web.assessment = decision['stage'], decision['visual_assessment']
            probe = manifest['atlas_progress']['next_probe'] if atlas else 'none'
            first_transport = False
            robot = None
            eligible = True
            factor_applied = (bool(tested_factor) and manifest['atlas_progress'].get('tested_factor_applied') is True
                              and manifest['atlas_progress'].get('factor_robot') in ('robot_0','robot_1','both')
                              and np.any(action))
            previous_presentation = manifest.get('atlas_bilateral_presentation')
            verified_gates = manifest.get('atlas_verified_landmarks', {})
            retry_presentation = (presentation_recovery and
                                  atlas_presentation.retry_available(previous_presentation, verified_gates))
            presentation_motion = (manifest['atlas_progress'].get('presenting_hem') is True if separate_presentation
                                   else factor_applied and tested_factor == atlas_presentation.FACTOR)
            presentation = (presentation_motion and bilateral_retained
                            and 'carried_to_hands' in verified_gates
                            and (not presentation_recovery or 'one_wrist' not in verified_gates)
                            and (previous_presentation is None or retry_presentation)
                            and skills.command_eligible(atlas_presentation.FACTOR, action)
                            and action_limit-step > SETTLE_STEPS)
            if v4 and not micro_active:
                observation = manifest['atlas_progress']
                role = observation.get('proof_robot', 'none')
                robot = {'robot_0': 0, 'robot_1': 1}.get(role)
                if probe not in ('none', 'first_supported_grasp') and first_grasp_robot is None:
                    probe = 'first_supported_grasp'
                    observation['next_prediction'] = GATES[probe]
                elif probe not in ('none', *skills.GRASPS) and not bilateral_retained:
                    probe = 'two_supported_grasps'
                    observation['next_prediction'] = GATES[probe]
                elif probe in WRIST_GATES and probe != 'one_wrist':
                    seated = manifest.get('atlas_seated_wrists', [])
                    if not seated:
                        probe = 'one_wrist'
                    elif probe in ('one_elbow', 'both_elbows') and not manifest.get('atlas_current_bilateral_wrists'):
                        probe = 'both_wrists'
                    if probe != observation['next_probe']:
                        observation['next_prediction'] = GATES[probe] + WRIST_GUIDE
                first_transport = (bilateral_retained and not atlas.recovery.get('active')
                                   and 'atlas_first_transport' not in manifest
                                   and (observation.get('transport_toward_hands') or probe == 'carried_to_hands'
                                        or (decision['stage'] == 'transport' and probe in ('none', 'carried_to_hands')))
                                   and skills.command_eligible('transport_support', action)
                                   and action_limit - step > SETTLE_STEPS)
            if atlas:
                original_steps = model_steps
                probe, prediction, model_steps = atlas.reserve(
                    probe, manifest['atlas_progress']['next_prediction'], model_steps, action_limit - step)
                if micro_active:
                    probe, prediction = wrist_control['target'], manifest['atlas_progress']['prediction']
                    model_steps = min(original_steps,action_limit-step-SETTLE_STEPS)
                    presentation = False
                    event(dict(type='atlas_wrist_micro_action',decision_index=index,step=step,gate=probe,
                               steps=model_steps,purpose=observation['purpose'],side=observation['side'],
                               previous_side=wrist_control['previous_side'],cue_step=wrist_control['cue_step']))
                    if observation['purpose'] == 'insert':
                        wrist_control['previous_side'] = observation['side']
                elif v4 and probe != 'none':
                    eligible = (skills.command_eligible(probe, action, robot) and
                                (probe != 'two_supported_grasps' or
                                 (first_grasp_robot is not None and (robot != first_grasp_robot or
                                  'two_supported_grasps' in manifest.get('atlas_verified_landmarks', {})))))
                    if not eligible:
                        manifest['atlas_setup_feedback'] = (f'The preceding {probe} command was preparatory. '
                            'Name and physically displace the tested pad, keeping its support closed. '
                            'For the second grasp lift the opposite pad; keep the established side as anchor.')
                        event(dict(type='atlas_proof_ineligible', step=step, gate=probe,
                                   proof_robot=robot, decision_index=index, reason='no_gate_specific_command'))
                        # Allow alignment without burning a recovery proof. At the end of a bounded
                        # recovery preparation window an untestable action counts as uncertain.
                        if not (atlas.recovery.get('active') and
                                atlas.recovery['setup_used'] >= atlas.recovery['setup_limit']):
                            probe = 'none'
                    else:
                        manifest.pop('atlas_setup_feedback', None)
                if first_transport:
                    model_steps = min(original_steps, assigned_transport, action_limit - step - SETTLE_STEPS)
                    manifest['atlas_first_transport'] = dict(start_step=step,
                        assigned_steps=assigned_transport, requested_steps=original_steps,
                        intended_steps=model_steps, decision_index=index, verdict='pending', evidence='')
                if presentation:
                    model_steps = min(model_steps,5,action_limit-step-SETTLE_STEPS)
                if probe != 'none' or first_transport or presentation:
                    settle = SETTLE_STEPS
                manifest['atlas_progress'].update(next_probe=probe, next_prediction=prediction,
                                                 recovery=dict(atlas.recovery))
            duration = min(model_steps, action_limit - step)
            if duration < model_steps:
                event(dict(type='episode_budget_cap', decision_index=index,
                           requested_steps=model_steps, executable_steps=duration))
            if gentle:
                event(dict(type='gentle_wrist_action', decision_index=index, stage=decision['stage'],
                           velocity_scale=scale, requested_action=requested_action.tolist(),
                           sent_action=action.tolist(), requested_steps=decision['steps'], sent_steps=duration))
            if probe != 'none':
                event(dict(type='atlas_test_planned', decision_index=index, step=step, gate=probe,
                           prediction=manifest['atlas_progress']['next_prediction'],
                           intended_steps=duration, settled_steps_requested=SETTLE_STEPS))
            if v4 and (probe != 'none' or first_transport or factor_applied or presentation):
                prior_pose = {k: np.asarray(obs[k]).copy() for k in skills.POSE_KEYS if k in obs}
                prior_grips = skills.closed_grips(obs)
            execute(action, duration, 'model', index, decision['reason'])
            if v4 and (probe != 'none' or first_transport or factor_applied or presentation):
                delta = skills.measured_motion(prior_pose, obs)
                moved_grips = skills.closed_grips(obs)
            if factor_applied:
                event(dict(type='atlas_factor_action', factor_id=tested_factor, applied=True,
                           step=step, start_step=step, action_end_step=acknowledged_step,
                           action=action.tolist(), decision_index=index,
                           factor_robot=manifest['atlas_progress']['factor_robot'], measured_displacement_m=delta,
                           measured_rotation_rad=skills.measured_rotation(prior_pose,obs),
                           closed_grips_before_after=[prior_grips,moved_grips]))
            if atlas and atlas.recovery.get('active') and probe == 'none':
                atlas.note_setup()
                manifest['atlas_progress']['recovery'] = dict(atlas.recovery)
                event(dict(type='atlas_recovery_setup', decision_index=index,
                           start_step=step, end_step=acknowledged_step, recovery=dict(atlas.recovery)))
                persist()
            actions += 1
            immediate = acknowledged_step
            settle = min(settle, action_limit - acknowledged_step)
            goal_reached = full_score(acknowledged_step)
            if not goal_reached and active and settle and control_state(journal, run) != 'pause_requested':
                execute(np.zeros((2, 9), dtype=np.float32), settle, 'controller_settle',
                        index, decision['reason'])
                goal_reached = full_score(acknowledged_step)
            if goal_reached:
                boundary('full_score', None, 'full_score')
                return obs
            reviews = ([('transport_support', 'Both folds move with their respective pads toward the visible hands '
                         'and remain held after settling.')] if first_transport else [])
            if probe != 'none':
                reviews.append((probe, manifest['atlas_progress']['next_prediction']))
            if presentation and not reviews:
                reviews.append((atlas_presentation.FACTOR, atlas_presentation.CRITERION))
            for review_index,(gate, predicted) in enumerate(reviews):
                if not active or acknowledged_step != immediate + SETTLE_STEPS:
                    break
                physical = not v4 or (skills.motion_qualified(gate, action, delta, robot) and
                    skills.held_during_proof(gate, robot, prior_grips, moved_grips, skills.closed_grips(obs))
                    and (gate == 'transport_support' or eligible))
                if physical or micro_active:
                    manifest['activity'] = 'independent_review'
                    manifest['reviewer_calls'] = manifest.get('reviewer_calls', 0) + 1
                    persist()
                    begun_review = time.monotonic()
                    try:
                        check = {'wrist_proof': True} if v4 and gate in WRIST_GATES else {}
                        if check and tested_factor:
                            check['localized_sides'] = True
                        if micro_enabled and (gate == 'carried_to_hands' or gate in micro.TARGETS):
                            check['wrist_micro'] = True
                            if gate in micro.TARGETS:
                                check['localized_sides'] = True
                        if presentation and review_index == 0:
                            check['presentation'] = True
                        diagnostic = blinded_probe(web.actor_factory, web.frames, gate, predicted, step,
                                                   immediate, acknowledged_step, **check)
                    except Exception as exc:
                        event(dict(type='atlas_review_error', step=acknowledged_step, error=str(exc)))
                        boundary('reviewer_error', summary, 'reviewer_error')
                        return obs
                    finally:
                        duration_review = time.monotonic() - begun_review
                        manifest['reviewer_wall_s'] = manifest.get('reviewer_wall_s', 0) + duration_review
                else:
                    diagnostic = dict(gate=gate, prediction=predicted, start_step=step,
                        action_end_step=immediate, settled_step=acknowledged_step, verdict='uncertain',
                        partial_gain='none', views=[], evidence='지정된 파지 유지·시험 변위 조건을 충족하지 않아 지지를 확인할 수 없음.',
                        wall_s=0)
                if v4:
                    if micro_active:
                        measured = micro.measured_insertion(action,observation['purpose'],delta)
                        if measured:
                            wrist_control['insertion_step'] = immediate
                        physical = measured
                        diagnostic['measured_wrist_insertion'] = measured
                        diagnostic['latest_measured_insertion_step'] = wrist_control.get('insertion_step')
                        if diagnostic.get('contact_issue') in ('slipped_wrist','unsafe'):
                            diagnostic['verdict'] = 'lost' if diagnostic['contact_issue'] == 'slipped_wrist' else 'uncertain'
                        if diagnostic['verdict'] == 'retained' and wrist_control.get('insertion_step') is None:
                            diagnostic.update(visual_verdict='retained',verdict='uncertain',seated_wrists=[])
                    if micro_enabled and ((gate == 'carried_to_hands' and diagnostic['verdict'] == 'retained') or micro_active):
                        if not wrist_control:
                            wrist_control.update(active=True,target='one_wrist',requests=0,previous_side=None)
                            manifest['atlas_wrist_micro'] = wrist_control
                        wrist_control['cue_step'] = acknowledged_step
                        wrist_control['cue'] = {k:diagnostic.get(k) for k in
                            ('safe_next_sides','contact_issue','views','evidence')}
                        if gate == 'one_wrist' and diagnostic['verdict'] == 'retained':
                            wrist_control.update(target='both_wrists',requests=0,insertion_step=None)
                        elif gate == 'both_wrists' and diagnostic['verdict'] == 'retained':
                            wrist_control['active'] = False
                        diagnostic['wrist_policy'] = micro.VERSION
                    diagnostic.update(proof_robot=robot if gate in skills.GRASPS else None,
                                      motion_qualified=bool(physical), measured_displacement_m=delta,
                                      closed_grips_before_immediate_settled=[prior_grips, moved_grips, skills.closed_grips(obs)],
                                      skill_id=(manifest['atlas_progress']['skill_id']
                                                if gate == manifest['atlas_progress']['probe_gate'] else 'none'))
                    if micro_enabled and gate in micro.TARGETS and diagnostic.get('candidate_sides'):
                        from participant.collection import atlas_wrist_candidates as candidates
                        from participant.collection.codex_client import SimulatorRequestRejected
                        candidate = candidates.save(sim,obs,review=diagnostic,action=action,run_id=run,
                            source_group=manifest['source_group'],out=root/'output',rollout=root/'output/collections'/run,
                            trace=trace,frames=web.frames,rejected=checkpoint_rejected or SimulatorRequestRejected)
                        if candidate:
                            manifest['atlas_wrist_candidate'] = dict(step=acknowledged_step,status=candidate['status'],
                                sides=candidate['sides'],basis=candidate['basis'])
                            event(dict(type='atlas_wrist_candidate',**candidate))
                    metrics = dict(diagnostic, actor_calls=manifest['actor_calls_attempted'],
                                   reviewer_calls=manifest.get('reviewer_calls', 0),
                                   review_wall_s=diagnostic['wall_s'], wall_s=round(time.monotonic()-run_started, 3))
                    if presentation and review_index == 0:
                        measured = (skills.motion_qualified(atlas_presentation.FACTOR, action, delta) and
                                    skills.held_during_proof(atlas_presentation.FACTOR, None, prior_grips,
                                                             moved_grips, skills.closed_grips(obs)))
                        review = diagnostic.get('bilateral_presentation') or dict(verdict='uncertain',views=[],
                            evidence='지정된 파지·시험 변위가 확인되지 않아 양쪽 손목선 제시를 검증할 수 없음.',
                            presentation_proofs=[],both_folds_supported=False,same_continuous_lower_hem=False)
                        if not measured or (gate=='transport_support' and diagnostic['verdict']!='retained'):
                            review = dict(review,verdict='uncertain')
                        record = {k:v for k,v in metrics.items() if k not in ('bilateral_presentation','skill_id')}
                        record.update(review,gate=atlas_presentation.FACTOR,factor_id=atlas_presentation.FACTOR,decision_index=index,
                                      motion_qualified=bool(measured),prediction=atlas_presentation.CRITERION)
                        if presentation_recovery:
                            record['attempt'] = 2 if previous_presentation else 1
                            manifest.setdefault('atlas_presentation_attempts', []).append(record)
                        manifest['atlas_bilateral_presentation'] = record
                        event(dict(type='atlas_bilateral_presentation',**record))
                        persist()
                        if gate == atlas_presentation.FACTOR:
                            continue
                    if gate == 'transport_support':
                        manifest['atlas_first_transport'].update(metrics, actual_steps=immediate-step)
                        event(dict(type='atlas_transport_probe', **manifest['atlas_first_transport']))
                        if diagnostic['verdict'] != 'retained':
                            bilateral_retained = False
                            atlas.begin_recovery('two_supported_grasps', diagnostic['verdict'], acknowledged_step)
                            manifest['atlas_progress']['recovery'] = dict(atlas.recovery)
                            persist()
                            break  # a lost or occluded support invalidates a simultaneous downstream claim
                        persist()
                        continue
                    if gate in WRIST_GATES and 'wrist_relation' in diagnostic:
                        manifest['atlas_wrist_diagnostic'] = {k: diagnostic[k] for k in
                            ('gate', 'verdict', 'settled_step', 'wrist_relation', 'seated_wrists', 'evidence')}
                        manifest['atlas_wrist_diagnostic']['wrist_side_status'] = diagnostic.get('wrist_side_status', {})
                        manifest['atlas_seated_wrists'] = diagnostic['seated_wrists']
                        if gate != 'one_wrist' or diagnostic['verdict'] != 'retained':
                            manifest['atlas_current_bilateral_wrists'] = (diagnostic['verdict'] == 'retained'
                                                                         and len(diagnostic['seated_wrists']) == 2)
                    if diagnostic['verdict'] == 'retained':
                        manifest.setdefault('atlas_gate_metrics', {}).setdefault(gate, metrics)
                    if gate == 'carried_to_hands' and diagnostic['verdict'] == 'retained':
                        manifest.setdefault('atlas_transport_endpoint', metrics)
                    if gate == 'first_supported_grasp' and diagnostic['verdict'] == 'retained':
                        first_grasp_robot = robot
                    if gate == 'two_supported_grasps':
                        bilateral_retained = diagnostic['verdict'] == 'retained'
                outcome = atlas.record_probe(diagnostic)
                if micro_active and wrist_control['active']:
                    # Each settled inspection supplies the next permitted side. Close on its explicit
                    # slip/unsafe verdict or bounded phase budget rather than a generic recovery round.
                    outcome = None
                if v4 and gate in WRIST_GATES and atlas.recovery.get('active') and 'wrist_relation' in diagnostic:
                    recovery = atlas.recovery
                    seated = manifest['atlas_seated_wrists']
                    if not seated:
                        recovery['gate'] = 'one_wrist'
                    elif not manifest.get('atlas_current_bilateral_wrists'):
                        recovery['gate'] = 'both_wrists'
                    correction = WRIST_CORRECTIONS.get(diagnostic['wrist_relation'])
                    if correction:
                        recovery['instruction'] = correction
                manifest['atlas_diagnostic'] = diagnostic
                counts = manifest.setdefault('atlas_verdicts', {'retained': 0, 'lost': 0, 'uncertain': 0})
                counts[diagnostic['verdict']] += 1
                if diagnostic['verdict'] == 'retained':
                    verified = manifest.setdefault('atlas_verified_landmarks', {})
                    new_gate = gate not in verified
                    verified.setdefault(gate, acknowledged_step)
                    if v4 and checkpoint_control and (new_gate or
                            manifest.get('atlas_milestone_checkpoints', {}).get(gate, {}).get('status') != 'saved'):
                        record = checkpoint_control.save_milestone(sim, acknowledged_step, obs, gate,
                                                                  rejected=checkpoint_rejected)
                        if record is not None:
                            manifest.setdefault('atlas_milestone_checkpoints', {})[gate] = record
                            event(dict(type='atlas_milestone_checkpoint', **record))
                if atlas.last_gate_advance_step == acknowledged_step:
                    manifest['last_progress_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                manifest['atlas_progress'].update(best_milestone=atlas.best_milestone,
                    repeated_failures=atlas.repeated_failures, failure_mode=atlas.failure_mode,
                    decisions_without_advance=atlas.calls_without_advance, recovery=dict(atlas.recovery))
                event(dict(type='atlas_probe', **diagnostic))
                persist()
                if outcome and boundary(outcome, summary, outcome) == 'closed':
                    return obs
            if active and acknowledged_step == study_stop:
                boundary('comparison_endpoint', None, 'comparison_endpoint')
                return obs
            if not active or acknowledged_step == args.max_steps:
                terminal = 'hard_horizon' if acknowledged_step == args.max_steps else 'environment_end'
                if atlas and terminal == 'hard_horizon' and atlas.recovery.get('active'):
                    atlas.recovery.update(active=False, last_status='hard_budget')
                    manifest['atlas_progress']['recovery'] = dict(atlas.recovery)
                boundary(terminal, None, terminal)
                return obs
            if web.assessment == 'blocked':
                reason = 'visual_blockage'
    except BaseException as failure:
        # A disconnected simulator may already be parked. Publish only the clip
        # through the last acknowledged observation, without issuing another RPC.
        try:
            set_control_state(journal, run, 'unavailable')
            previous = get_segment(journal, run)
            last_published = previous['end_step'] if previous else 0
            if last_published < acknowledged_step == manifest['simulation_steps']:
                web.review(obs=obs, start=last_published, end=acknowledged_step,
                           hold=f'hold-{hold_count + 1:04d}', reason='controller_interrupted',
                           manifest=manifest, event=event, actor_review=None)
        except Exception as publication_error:
            event(dict(type='interrupted_review_error', error_type=type(publication_error).__name__,
                       error=str(publication_error), controller_error=type(failure).__name__))
        raise
