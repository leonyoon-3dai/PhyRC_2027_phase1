"""Stable display numbers for the Atlas handoff; the capture and archive keys stay intact."""

PROTOCOL = 'g3-fresh-and-checkpoint-v1'


def identify(row):
    """Map the two independent historical lane sequences, including their transition pair."""
    side, number = row['lane'], row['demo']
    if not isinstance(number, int) or number < 1 or side not in ('left', 'right'):
        raise ValueError('Invalid Atlas lane or demonstration number')
    boundary = 23 if side == 'left' else 26
    if number <= boundary:
        return dict(group_id='G2', display_id=f'G2-{number:03}', start_mode='fresh', bridge=False)
    if side == 'left' and number % 2 == 1:
        ordinal = 1 if number == 25 else (number - 27) // 2 + 3
        return dict(group_id='G3', display_id=f'G3-F{ordinal:03}', start_mode='fresh', bridge=number == 25)
    if side == 'right' and number % 2 == 0:
        if number == 28:
            return dict(group_id='G3', display_id='G3-F002', start_mode='fresh', bridge=True)
        return dict(group_id='G3', display_id=f'G3-C{(number - 30) // 2 + 1:03}',
                    start_mode='checkpoint', bridge=False)
    raise ValueError('Unexpected demonstration number in Group 3')


def assign_identity(row):
    fields = identify(row)
    if any(key in row and row[key] != value for key, value in fields.items()):
        raise ValueError(f"Conflicting Atlas identity for {row['run_id']}")
    row.update(fields)


def activate(campaign):
    """Activate under the single supervisor lock and never relabel an actual fresh start as C."""
    if campaign.get('group_protocol') == PROTOCOL:
        return
    for row in campaign['completed'] + campaign['lanes']:
        if identify(row)['start_mode'] == 'checkpoint' and (
                row.get('started_at') or row.get('experiment') or row.get('status') != 'queued'):
            raise ValueError('The proposed first continuation was already assigned or started as a fresh run')
    for row in campaign['completed'] + campaign['lanes']:
        assign_identity(row)
    campaign['group_protocol'] = PROTOCOL
