"""Count physical elbowward commands and up to two immediately following neutral transitions."""
from functools import lru_cache
import json
import math
import re


ACTIVE = 'active_draw_transitions'
NEUTRAL = 'draw_settle_transitions'
WINDOW = 'draw_window_transitions'
MINIMUM = 'minimum_draw_transitions'
RUN = re.compile(r'atlas-demo[0-9]{4,}-a[0-9]{2,}')


def count(value):
    return type(value) is int and value >= 0


def compact(summary, total):
    if not isinstance(summary, dict) or not count(total):
        return None
    active, neutral = summary.get(ACTIVE), summary.get(NEUTRAL)
    window = summary.get(WINDOW)
    if not all(count(n) for n in (active, neutral, window)) or window != active + neutral or window > total:
        return None
    result = {ACTIVE: active, NEUTRAL: neutral, WINDOW: window}
    minimum = summary.get(MINIMUM)
    if count(minimum) and minimum > 0:
        result[MINIMUM] = minimum
    return result


def acknowledged(actions, total):
    """An applied row covers its own local action and post-action neutral ACK ranges."""
    if not isinstance(actions, list) or not count(total):
        return None
    active = neutral = previous_end = 0
    for item in actions:
        if not isinstance(item, dict):
            return None
        if 'applied_action' not in item or item.get('held_without_motion'):
            continue
        start, end = item.get('start_step'), item.get('action_end_step')
        settled = item.get('settled_step', item.get('settle_ack_step', end))
        if not all(count(n) for n in (start, end, settled)) or not previous_end <= start <= end <= settled:
            return None
        previous_end = settled
        if start >= total:
            break
        if (item.get('decision') or {}).get('purpose') == 'draw_elbowward':
            action = item['applied_action']
            if (not isinstance(action, list) or len(action) != 2 or
                    not all(isinstance(robot,list) and len(robot)==9 and
                            all(type(v) in (float,int) and math.isfinite(v) for v in robot) for robot in action)):
                return None
            if any(v != 0 for robot in action for v in robot[:8]):
                delta = min(end,total) - start
                if delta:
                    active += delta
                    neutral += min(2, min(settled,total) - min(end,total))
    return {ACTIVE: active, NEUTRAL: neutral, WINDOW: active+neutral}


def stamp(path):
    try:
        stat = path.stat()
        return stat.st_ino, stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        return ()


@lru_cache(maxsize=128)
def from_files(folder, total, report_stamp, actions_stamp):
    if not report_stamp:
        return None
    report = json.loads((folder/'report.json').read_bytes())
    if report.get('run_id') != folder.name:
        return None
    summary = report.get('draw_summary')
    if not isinstance(summary, dict):
        return None
    if report.get('acknowledged_steps') == total:
        result = compact(summary, total)
        if result is not None:
            return result
    if not report.get('forearm_draw_enabled') and MINIMUM not in summary:
        return None
    if not actions_stamp and total:
        return None
    # The live projection and action ledger are published independently. Clip each
    # actual ACK interval to the transition currently displayed for this run.
    actions = json.loads((folder/'actions.json').read_bytes()) if actions_stamp else []
    result = acknowledged(actions, total)
    if result is not None:
        result = compact({**result, MINIMUM:summary.get(MINIMUM)}, total)
    return result


def for_run(out, row):
    total, run = row.get('step'), row.get('run_id')
    if not row.get('branch_round') or not count(total) or not isinstance(run,str) or not RUN.fullmatch(run):
        return None
    current = compact(row.get('draw_summary'), total)
    if current is not None:
        return current
    folder = out/'atlas-continuations'/run
    try:
        return from_files(folder,total,stamp(folder/'report.json'),stamp(folder/'actions.json'))
    except (OSError, ValueError, TypeError, KeyError):
        return None


def live_state(out):
    state = json.loads((out/'atlas-live/state.json').read_bytes())
    for row in (*state.get('lanes', []), *state.get('completed', [])):
        result = for_run(out, row)
        if result is not None:
            row['draw_summary'] = result
    return state
