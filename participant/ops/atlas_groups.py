"""Stable display numbers for the Atlas handoff; the capture and archive keys stay intact."""

PROTOCOL = 'g3-left-fresh-right-seated-wrist-v2'
PILOT2_RUN = '20261123T032900Z-astra62-autonomous'


def technical_only(row):
    """A zero-step startup incident is operational history, not a dressing trial."""
    return (row.get('status') == 'closed' and row.get('step') == 0 and not row.get('qc')
            and not row.get('start_only_observation') and
            (row.get('physical_started') is False or
             (row.get('physical_started') is True and row.get('start_only_observation') is False
              and row.get('reason') in ('technical_interruption', 'technical_failure', 'validation_failed',
                                        'policy_no_motion', 'planned_shutdown', 'stopped_by_window'))))


def legacy_identify(row):
    """Preserve the historical lane boundaries and count fresh and checkpoint starts separately."""
    side, number = row['lane'], row['demo']
    if not isinstance(number, int) or number < 1 or side not in ('left', 'right'):
        raise ValueError('Invalid Atlas lane or demonstration number')
    boundary = 23 if side == 'left' else 26
    if number <= boundary:
        return dict(group_id='G2', display_id=f'G2-{number:03}', start_mode='fresh', bridge=False)
    if side == 'left' and number % 2 == 1:
        return dict(group_id='G3', display_id=f'G3-F{(number - 25) // 2 + 1:03}',
                    start_mode='fresh', bridge=False)
    if side == 'right' and number % 2 == 0:
        return dict(group_id='G3', display_id=f'G3-C{(number - 28) // 2 + 1:03}',
                    start_mode='checkpoint', bridge=False)
    raise ValueError('Unexpected demonstration number in Group 3')


def assign_identity(row):
    fields = legacy_identify(row)
    if any(key in row and row[key] != value for key, value in fields.items()):
        raise ValueError(f"Conflicting Atlas identity for {row['run_id']}")
    row.update(fields)


def activate(campaign, *, started_run_ids=()):
    """Activate under the single supervisor lock and never relabel an actual fresh start as C."""
    if campaign.get('group_protocol') == PAIRED_PROTOCOL:
        raise ValueError('The paired collection already superseded this historical migration')
    if campaign.get('group_protocol') == PROTOCOL:
        return
    rows = campaign['completed'] + campaign['lanes']
    for row in rows:
        if legacy_identify(row)['start_mode'] == 'checkpoint' and (
                row.get('started_at') or row['run_id'] in started_run_ids or row.get('status') != 'queued'):
            raise ValueError('Cannot change the identity of a previously started run')
    for row in rows:
        if legacy_identify(row)['start_mode'] == 'checkpoint':
            # The legacy scheduler can reserve a paired fresh plan while the launch hold is set.
            # Release only the reservation for this queued row. Its fresh counterpart keeps its record.
            pair_id = (row.get('experiment') or {}).get('pair')
            pair = (campaign.get('skill_experiment') or {}).get('pairs', {}).get(str(pair_id), {})
            if pair.get('demos', {}).get('right') == row['demo']:
                del pair['demos']['right']
                for key in ('deployment_arms', 'deployment_recipes'):
                    pair.get(key, {}).pop('right', None)
            for key in ('experiment','skill_cards','skill_prompt','wrist_prompt','recipe_prompt','recipe_summary',
                        'technique_reference_run','correction','source_report','source_run','source_slot_sha256',
                        'source_gate','source_checkpoint_step','source_continuation_run','target_gate',
                        'continuation_method','next_selection_at','display_id','start_mode','bridge'):
                row.pop(key, None)
            row.update(method=9, seed=None, goal='next_gate', fresh_evaluation=False)
        elif row.get('bridge') and row['demo'] == 25 and row['lane'] == 'left':
            row['bridge'] = False
        assign_identity(row)
    campaign['group_protocol'] = PROTOCOL


PAIRED_PROTOCOL = 'g3-paired-verified-branches-v1'
PAIRED_GROUPS = ('G3', 'G4', 'G5')
FIRST_PAIR = 33
FIRST_G4_PAIR = 71
FIRST_G5_PAIR = 79


def identify(row):
    """Current display identity; historical IDs remain traceable through the immutable run ID."""
    demo, side = row['demo'], row['lane']
    if type(demo) is not int or demo < 1 or side not in ('left', 'right'):
        raise ValueError('Invalid Atlas lane or demonstration number')
    if demo < FIRST_PAIR:
        mode = row.get('start_mode') or ('checkpoint' if side == 'right' and demo in (28, 30, 32) else 'fresh')
        return dict(group_id='G2', display_id=f'G2-{demo:03}', start_mode=mode, bridge=False)
    branch_round, lane_index = divmod(demo - FIRST_PAIR, 2)
    if side != ('left', 'right')[lane_index] or row.get('branch_round', branch_round + 1) != branch_round + 1:
        raise ValueError('Conflicting paired branch identity')
    if demo >= FIRST_G5_PAIR:
        group, first_demo = 'G5', FIRST_G5_PAIR
    elif demo >= FIRST_G4_PAIR:
        group, first_demo = 'G4', FIRST_G4_PAIR
    else:
        group, first_demo = 'G3', FIRST_PAIR
    display_round = (demo - first_demo) // 2 + 1
    return dict(group_id=group, display_id=f'{group}-{display_round:03}-{side[0].upper()}',
                start_mode='checkpoint', bridge=False)


def regroup(row):
    fields = identify(row)
    old = row.get('display_id')
    if old and old != fields['display_id']:
        row.setdefault('previous_display_id', old)
    row.update(fields)
