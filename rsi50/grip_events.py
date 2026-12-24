"""Isolated jaw transitions in closed transfer-v20 runs.

Measure from hashed public observations only. Spacing is between fingertip
origins, not cloth capture or load. The first subsequent decision can report
retention or damage. It cannot turn commanded motion into evidence by itself.
"""
from functools import lru_cache
import re


def request(actions):
    """One independent transition. Ignore neutral commands and mixed strokes."""
    requests = {(j, 'close' if row[8] > .5 else 'open')
                for act in actions for j, row in enumerate(act) if abs(row[8]) > .5}
    if not requests:
        return None
    if len(requests) != 1:
        return dict(request='mixed', responded=False)
    index, command = requests.pop()
    return dict(jaw=f'R{index}', request=command, responded=False)


def _stamp(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=512)
def _spacing(path, stamp, frames):
    # Retain only two scalar readings per hand. Revalidate if the trace or the
    # hashed command frame changes. Never hash entire recordings in a live loop.
    import h5py
    import numpy as np
    from participant.score_first.wrist_slot import obs_hash
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS

    result = []
    with h5py.File(path, 'r') as f:
        for at, frame in frames:
            obs = {k: np.asarray(f[k][at]) for k in RGBD_FIELDS}
            if obs_hash(obs) != frame:
                raise ValueError('unverified grip observation')
            gap = obs['fingertip_origin_distance']
            closed = obs['gripper_close_command']
            if gap.shape != (2,1) or closed.shape != (2,1) or not np.isfinite(gap).all():
                raise ValueError('invalid public grip readings')
            result.append(tuple((bool(c), round(float(g)*1000,1)) for c,g in zip(closed[:,0],gap[:,0])))
    if _stamp(path) != stamp:
        raise ValueError('changing grip trace')
    return tuple(result)


def observe(job, manifest, frames, actions, before, after, follow):
    req = request(actions)
    if not req or req['request'] == 'mixed':
        return req
    lane, run = manifest['lane'], manifest['run']
    if lane not in ('A','B') or not re.fullmatch(r'dev18207_[0-9a-f]{12}', run):
        raise ValueError('invalid grip trace identity')
    path = job.parents[1]/lane/'output'/'rsi50'/run/'result'/'rgbd.hdf5'
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing grip trace')
    at = [before['at'], after['at']]
    if follow:
        at.append(follow['at'])
    samples = _spacing(path, _stamp(path), tuple((i,frames[i]) for i in at))
    jaw = int(req['jaw'][1])
    closing = req['request'] == 'close'
    state, gap = map(list, zip(*(sample[jaw] for sample in samples)))
    def response(i):
        return state[0] != closing and state[i] == closing and (
            gap[i] < gap[0] if closing else gap[i] > gap[0])
    req.update(finger_origin_mm=gap, closed=state, responded=response(1))
    if follow:
        req.update(follow_at=follow['at'], change_persists=response(1) and response(2),
                   follow_goal=follow.get('goal_delta'),
                   follow_evidence=(follow.get('goal_evidence') or '')[:220])
    return req


def assess(grip, event, follow_support=None):
    """Negative effects stay visible, a response alone is never a cloth gain."""
    if not grip['responded']:
        return 'unresolved'
    if (event['outcome']=='counterexample' or event['support_after']=='lost'
            or follow_support=='lost' or grip.get('follow_goal')=='regressed'):
        return 'counterexample'
    if (event['outcome']=='observed_gain' and event.get('goal')=='advanced'
            and event.get('evidence') and grip.get('change_persists')
            and grip.get('follow_goal') in ('retained','advanced') and grip.get('follow_evidence')
            and event['support_before'] in ('both','arms') and event['support_after'] in ('both','arms')
            and follow_support in ('both','arms')):
        return 'observed_gain'
    return 'unresolved'
