"""Post-run evidence for comparing CP3 starts. No simulator calls or actor input.

The public step-zero observation is measured *after* settling. A saved parent
frame or the receipt of its slot cannot substitute for this observation.
"""
import hashlib
import json
from pathlib import Path
import re

import h5py
import numpy as np

from participant.score_first.v9_host import _observation
from participant.score_first.wrist_slot import obs_hash
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS


SCHEMA = 'cp3-public-start-v1'
CAMERAS = ('overview', 'R0_wrist', 'R1_wrist', 'R0_head', 'R1_head')
VISUAL = ('rgb', 'depth', 'depth_valid')
ROBOT = tuple(sorted(set(RGBD_FIELDS) - set(VISUAL) - {'simulation_time_s'}))
LIMIT = ('CP3 exposes no complete post-settle physics checkpoint. FEM and contact '
         'history are unavailable even when all public observations match.')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def _file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _array(value):
    a = np.asarray(value)
    header = json.dumps([a.dtype.str, a.shape], separators=(',', ':')).encode()
    return hashlib.sha256(header + b'\0' + a.tobytes(order='C')).hexdigest()


def _read(path):
    return json.loads(path.read_bytes())


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _paths(run):
    """Accept a lane's runs/NNNNNN or its actual output/rsi50/dev... directory."""
    run = Path(run)
    if (run/'launch.json').is_file():
        job = run
        manifest = _read(job/'launch.json')
        name, lane = manifest['run'], manifest['lane']
        _require(lane in ('A','B','C') and re.fullmatch('dev18207_[0-9a-f]{12}', name),
                 'Invalid CP3 run identity')
        output = job.parent.parent/lane/'output'/'rsi50'/name
    else:
        output = run
        _require(output.parent.name == 'rsi50' and output.parent.parent.name == 'output',
                 'Expected the CP3 job or simulator output directory')
        jobs = output.parents[3]/'runs'
        matches = [p for p in jobs.glob('*/launch.json') if _read(p).get('run') == output.name]
        _require(len(matches)==1, 'Missing or ambiguous CP3 launch')
        job = matches[0].parent
        manifest = _read(matches[0])
        _require(manifest['lane']==output.parents[2].name, 'Wrong lane for output')
    _require(job.name == f"{manifest['id']:06d}", 'Wrong CP3 job number')
    return job, output, manifest


def _origin(output, source):
    if source is None:
        return dict(mode='reset')
    parent, tick = source['run'], source['at']
    _require(re.fullmatch('dev18207_[0-9a-f]{12}',parent) and type(tick) is int and tick > 0,
             'Invalid parent identity')
    # Only the pre-existing receipt is read. Never load private slot arrays.
    receipt = output.parent/parent/'slots'/str(tick)/'receipt.json'
    meta = _read(receipt)
    _require(_file(receipt)==source['digest'] and meta['parent']==parent and
             meta['step']==tick and meta['observation_sha256']==source['frame'],
             'Parent receipt mismatch')
    return dict(mode='practice', parent=parent, at=tick, root=source['root'],
                frame=source['frame'], receipt=source['digest'], slot=meta['slot_sha256'])


def capture(run: Path) -> dict:
    """Read an already closed run. The caller may persist the returned JSON privately."""
    job, output, m = _paths(run)
    result = output/'result'
    receipt = _read(result/'completion.json')
    source = _origin(output, m['source'])
    _require(receipt['run']==m['run'] and receipt['valid'] is True, 'Invalid completion')
    with h5py.File(result/'rgbd.hdf5','r') as f:
        _require(f.attrs['complete'] and bool(f.attrs['branch']) == bool(m['source'])
                 and f.attrs['n_obs']==receipt['steps']+1 and f.attrs['n_actions']==receipt['steps']
                 and f.attrs['policy_hz']==20, 'Unclosed or inconsistent trace')
        obs = _observation({k:np.asarray(f[k][0]) for k in RGBD_FIELDS})
    frame = obs_hash(obs)
    with (job/'commands.jsonl').open('rb') as stream:
        first = json.loads(stream.readline())
    _require(first['step']==0 and first['frame']==frame, 'First public boundary mismatch')
    launch_sha = _file(job/'launch.json')
    commands_sha = _file(job/'commands.jsonl')
    if (job/'verified.json').is_file():
        v = _read(job/'verified.json')
        _require(v['run']==m['run'] and v['closed_valid'] and v['launch']==launch_sha
                 and v['commands']==commands_sha, 'Verified metadata mismatch')

    # Compare every public field, including masks, feedback, actuator targets,
    # velocities, and the reset clock. Keep each camera and robot attributable.
    fields = {k:_array(a) for k,a in obs.items()}
    cameras = {name:_digest({k:_array(obs[k][i]) for k in VISUAL})
               for i,name in enumerate(CAMERAS)}
    robots = {f'R{i}':_digest({k:_array(obs[k][i]) for k in ROBOT}) for i in range(2)}
    bridge = {k:v for k,v in m['files'].items() if k.endswith('.py')}
    _require(bridge and m['policy'], 'Missing code inventory')
    policy = dict(code=_digest(m['policy']), reference=_digest(m.get('reference')),
                  **{k:m.get(k) for k in ('operator','model','package','series','plan',
                                          'strategy','revision','route','controller')})
    environment = dict(cp3=m['cp3'], image=m['image'], seed=m['seed'], friction=m['friction'],
                       profile='actor_rgbd', policy_hz=20, bridge=_digest(bridge))
    # Memory and test instructions are allowed to differ for an independent
    # solver. Preserve their identities separately from the policy code.
    assignment = dict(experience=m.get('experience_sha'), test=_digest(m.get('test')),
                      lessons=_digest(m.get('lessons',[])))
    record = dict(schema=SCHEMA, run=m['run'], lane=m['lane'], job=m['id'], step=0,
                  source=source, policy=policy, environment=environment,
                  assignment=assignment,
                  launch=launch_sha, commands=commands_sha, frame=frame, fields=fields,
                  rgbd=_digest(cameras), cameras=cameras, robots=robots,
                  physics=dict(complete=False, reason=LIMIT))
    return dict(record, digest=_digest(record))


def _valid(record):
    if not isinstance(record,dict) or record.get('schema')!=SCHEMA:
        return False
    try:
        return (record['step']==0 and set(record['fields'])==set(RGBD_FIELDS)
                and set(record['robots'])=={'R0','R1'} and set(record['cameras'])==set(CAMERAS)
                and record['rgbd']==_digest(record['cameras'])
                and all(record.get(k) for k in ('frame','run','source','environment','policy','assignment'))
                and record['digest']==_digest({k:v for k,v in record.items() if k!='digest'}))
    except (TypeError, ValueError, KeyError):
        return False


def compare(a: dict, b: dict) -> dict:
    """Exact post-settle observational agreement is separate from causal equivalence."""
    if not (_valid(a) and _valid(b)):
        return dict(strict=False, observed_match=False, context_match=False,
                    reason='Invalid or incomplete public start evidence.', match={})
    keys = ('source','policy','environment','rgbd','robots','frame','assignment')
    match = {k:a[k]==b[k] for k in keys}
    differing = {k:sorted(name for name in a[k] if a[k][name]!=b[k][name])
                 for k in ('fields','cameras','robots')}
    observed = all(match[k] for k in ('rgbd','robots','frame')) and not any(differing.values())
    context = all(match[k] for k in ('source','policy','environment'))
    reasons = []
    if a['run']==b['run']:
        reasons.append('Same recorded run.')
    if not context:
        reasons.append('Different ' + ', '.join(k for k in keys[:3] if not match[k]) + '.')
    reasons.append('Public start matches.' if observed else 'Public start differs.')
    return dict(strict=False, observed_match=observed, context_match=context, match=match,
                distinct_runs=a['run']!=b['run'], differences=differing,
                reason=' '.join(reasons+[LIMIT]))
