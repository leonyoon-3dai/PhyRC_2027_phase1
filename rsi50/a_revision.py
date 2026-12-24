"""Two reviewed pre-contact reset points from A001. No support or learning credit."""
import hashlib
import json
import re

from participant.score_first import wrist_slot
from .common import lines, read, sha
from .layout import SERIES

RUN = 'dev18207_9fed56e043a5'
STEPS = (679, 709)
# Digest of the immutable A001 approval, dispute, closure and review receipts.
# The original episode remains excluded from automated learning.
SEAL = 'fa02b4becc8717ce1efc6a397c1b20098715eec946805349efed71127d0e03b0'
BAD = (OSError, ValueError, TypeError, AttributeError, IndexError, KeyError)


def restricted(job, manifest):
    # Never fall back to ordinary eligibility if a required notice disappears.
    return manifest.get('run') == RUN or any(
        (job/name).exists() or (job/name).is_symlink() for name in (
            'quarantine.json', 'error.json', 'dispute.json', 'approved-revision.json'))


def seal(job):
    files = ['launch.json', 'end.json', 'checkpoints.json', 'verified.json',
             'closed.json', 'dispute.json', 'error.json', 'approved-revision.json',
             'ultra/accepted.json']
    attempt = read(job/'ultra/accepted.json')['attempt']
    if not re.fullmatch('[0-9a-f]{32}', attempt):
        raise ValueError('Invalid review path')
    files.extend(f'ultra/{attempt}/{name}' for name in ('receipt.json', 'prompt.txt', 'response.json'))
    checks = {}
    for name in files:
        path = job/name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing A001 audit record')
        checks[name] = sha(path)
    return hashlib.sha256(json.dumps(checks, sort_keys=True).encode()).hexdigest()


def scope(manifest):
    return [manifest.get(k) for k in ('cp3','image','friction','seed')]


def approved(job, lane, series, expected_scope, out=None, *, check_trace=False):
    """Verify the exact reviewed run and each saved physical receipt independently."""
    if lane!='A' or series!=SERIES or job.name!='000001' or job.is_symlink():
        return {}
    if (job/'quarantine.json').exists() or (job/'quarantine.json').is_symlink():
        return {}
    try:
        m = read(job/'launch.json')
        if (m['run']!=RUN or m.get('series')!=SERIES or m['lane']!='A' or m['id']!=1
                or m['source'] is not None or m['cp3']!=wrist_slot.CP3 or scope(m)!=expected_scope
                or seal(job)!=SEAL):
            return {}
        dispute = read(job/'dispute.json')
        revision = read(job/'approved-revision.json')
        v = read(job/'verified.json')
        c = read(job/'closed.json')
        if (read(job/'error.json')!=dispute or dispute['type']!='support_misclassification'
                or dispute['run']!=RUN or dispute['from_step']!=1364 or dispute['allowed']!=list(STEPS)
                or revision['type']!='HITL' or revision['selected']!='1@709'
                or revision['alternate']!='1@679' or revision['review_choice']!='1@709'
                or not (v['valid'] and v['closed_valid'] and c['release']) or v['run']!=RUN
                or c['trace']!=v['trace'] or v['launch']!=sha(job/'launch.json')
                or v['commands']!=sha(job/'commands.jsonl') or v['decisions']!=sha(job/'decisions.jsonl')):
            return {}
        output = (out if out is not None else job.parents[1]/'A/output/rsi50')/RUN
        if check_trace and sha(output/'result/rgbd.hdf5')!=v['trace']:
            return {}
        cmds = lines(job/'commands.jsonl')
        slots = {s['at']:s for s in read(job/'checkpoints.json') if s['at'] in STEPS}
        if (slots[709]['frame']!=revision['observation_sha'] or slots[709]['digest']!=revision['digest']):
            return {}
    except BAD:
        return {}
    allowed = {}
    for at in STEPS:
        try:
            item = slots[at]
            command = cmds[at]
            folder = output/'slots'/str(at)
            if (item['stage']!='align' or item['support']!='check' or item['id']!=1
                    or item['run']!=RUN or item['root']!=RUN or at>=dispute['from_step']
                    or not command['save'] or command['step']!=at or command['frame']!=item['frame']
                    or sha(folder/'receipt.json')!=item['digest']):
                continue
            receipt = wrist_slot.verify_slot(folder/'slot_wrist.npz',parent=RUN)
            if receipt['step']==at and receipt['observation_sha256']==item['frame']:
                allowed[f'1@{at}']=item
        except BAD:
            continue
    return allowed
