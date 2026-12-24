"""Verify the explicit HITL imports independently of local job numbers."""
from pathlib import Path

from .common import read, sha
from .layout import SERIES

CHILD = 'dev18207_8af1db0b6eab'
PARENT = 'dev18207_e1696d4da8e6'
ROOT = 'dev18207_b85805dedd48'
START_LABEL = 'B022@112'
ROOT_LABEL = 'B020'

# Exact issued manifests and operator approval. The local A022 predecessor is
# not the physical parent and its directory must never be used for this lookup.
_PINS = {
    'launch.json': 'e48993c1bf61d5e7322ecf2e8b182e7bca9478c10750c2cfb6bbac4cbe3a916e',
    'operator-origin.json': '012ddcb3de3f6441872ecca7e36ceeb082be7efc52f71520f702b9697685b7c7',
    'parallel/runs/000022/launch.json': 'b7d3f9c909a5f6cda3dd7c3a485ca776bf99c849dcb7752950a11c309c824c1f',
    'parallel/runs/000022/verified.json': 'b3d08660f64af5f115311f4e3800e52173865326e2175377caa6b37aa4d05540',
    'parallel/runs/000022/closed.json': 'aaec12b9d2872df962c9b4ec1bd9d20e5d7a4275bf175ca7a5c4c3b1bf80efa8',
    'parallel/runs/000020/launch.json': '7f880d3f6fba59ee5815d1dba1851e47f08ee5bae7ddd25867e4043e9c9b2416',
}


def _require(value):
    if not value:
        raise ValueError('Unverified cross-lane history')



# This HITL assignment gives B034 a copy of A028@234. It does not add a
# general cross-lane catalog, or give the restored observation a support vote.
A028 = 'dev18207_0151cd2f8349'
A028_LABEL = 'A028@234'
_A028_PINS = {
    'launch.json': '58eacc86d7ba3ac2cafb5ac18375421670f34e67f5ff361b0629bff55038f6f9',
    'verified.json': '2e8294b199872abe4fa1c82306e73f7dbc0f9ecf3e3c483e0ea8dde7cad7de3e',
    'commands.jsonl': '4959ea9b37ab993c1cd5a699ed72aab6c35832192b454434883440149976fb10',
    'decisions.jsonl': '0d25f75842b424821c946f73238ea7d13ec9eda7eb7cb28836798cbd7807e69c',
    'checkpoints.json': '50622123323f764407cf04122ef153345ef2df55cffe7932f6c084edf90394a5',
    'interrupted.json': '25d108e4b0595932417669a4e4feaa58b1d88e0813dba434d6adf99aa0c2661c',
}


# B037 imports one physical snapshot. A029's historical right-side reading
# carries no support vote into the new trial.
A029 = 'dev18207_36cd6c84cd2b'
A029_LABEL = 'A029@430'
_A029_PINS = {
    'launch.json': 'b4875a5347f4155a64a1005ca823bbec3a89c52204ee1d4193d71d565cd8518d',
    'verified.json': 'efeb223f37cb32229d0281412960dee3585a963f374c843f1684c64d55838a52',
    'commands.jsonl': 'be65654b007cc1c8da71cc29ba4877727f57bacb49407a78a30b33a0666533b0',
    'decisions.jsonl': 'fb6bf22095495d4a0307e429bbd18a0fd417f6f6b513303aeed36a0c079db033',
    'checkpoints.json': '85c648623393fb8017db7d354072b06aea2009be8bec97cbb0653db527c8becb',
    'probe.json': '40cf5248c007178982f639859dde103d7ca9f2601e8f8d2d34324fd62112d61a',
    'restored.json': '07e71928d58ac81c717de272451c364ea0b12f78909d590bece2e539c4a82d1b',
    'closed.json': '109718fea02d9ad03240ca460c34fb7d9479dfc4eac2977ddb67624fd1828212',
    'ultra/accepted.json': '1581250d633078858233504a416a6ecdd6a880351bfd814963c8c3236c0e9e2f',
}
# B050 imports the upper hem at the end of A036. Both A036 and its
# immediate predecessor A035 were user-stopped after saving. Retain those
# receipts explicitly. Neither the stopping decision nor the measured
# geometry is a support, release, or research approval.
A036 = 'dev18207_e50b4f19ae2f'
A036_LABEL = 'A036@83'
_A035 = 'dev18207_b45338cde377'
_A035_PINS = {
    'launch.json': 'e9cb08fa1befb156ba50cdf9d275acc5944f0e7937bf8656d7f82599a1497134',
    'verified.json': '31c31a8d16e6438e357a698b5795dd648aee3b231b78a3fabaad56dedaa9d446',
    'commands.jsonl': '09b0f1e55e8dcf5ea23ac27f4b37fadb830efb86f15d5d36a67b4ef5e2b763ac',
    'decisions.jsonl': '673a6e0a1605db8f8ab040790745459b94c74256b35fef45665597ab0be9cfd8',
    'checkpoints.json': 'b74fa38a01a8797cedb70ed5a23109861997b7a24422d8208ec6094b793a6d7b',
    'interrupted.json': '5347830e51c4c7ee6c48ce409566f23176f0ada4440b5bac6a7baa62d4b61e56',
    'probe.json': 'fe00b5e199fc59d0096d042d21a8e18473d67fc03b3d43526e81a9230b8ea6a6',
    'restored.json': '9d97523f22f8074f1806c41df8b1d0fd61339dc58b0a5e3be06dbc95a957006c',
    'closed.json': '19bbc7594c64d3dd225d9bd08161e74c9223a575442f4de3b71671f4d109a860',
    'ultra/accepted.json': '1ba504cb5397c7ad78f126445f79a7c3dc9ebcd9dbb1b3f6f1a9f94de01e4c1c',
}
_A036_PINS = {
    'launch.json': '1134085682cf09520470f0931f4885e9270f71ef0d2ba7a2bddae4dacbfaaf42',
    'verified.json': '54192676de95cf1dd855046fbcff197821c0765a858313ccb8578f4a14360463',
    'commands.jsonl': '5aabc589e83aa995b50b710edc9a850b8beab7df620890074145968044d1cbf6',
    'decisions.jsonl': 'a7b871c5e37d7d0e255d84d5282ea32b78507c51627077c24cf22847f7dbf72e',
    'checkpoints.json': '4d3c337d1f95a36c7e7f1358742cc406aab71e6ccaf69a779f90de6211f965e2',
    'interrupted.json': '3af82fc392014df631b274580e8830a3222e14231396474ebb02ae064f55fba0',
    'probe.json': 'a9e4774b7f4bbe5854d3d4d49657ac033e9697f4158cb5a69dfe7d4000a32116',
    'restored.json': '9c7e597a4f560e30930741246e83b68f38a94032f1cb76211934c29126d02810',
    'closed.json': '104890bb106436059002ca7ceb95f6c0cc7f0510e8c1be01a64a11de49ec4d68',
    'ultra/accepted.json': 'ce30c976348f0f4772157d4809f0a8d0d0b16872c7366d5a731e080304d71e7b',
}
_ROOT_PINS = {
    'launch.json': _PINS['parallel/runs/000020/launch.json'],
    'verified.json': 'eef4335a512af6d0ff8eb508cc09e0273a808f4745579b8301c2b14a00a1aef9',
    'closed.json': 'ea9d960f9e48f1e3dcf9e37fecec8100e2a125ee3962d96073bf673fb32b2f2f',
}


def _audit_files(job, pins):
    _require(not job.is_symlink() and not job.parent.is_symlink()
             and not any((job/name).exists() for name in ('quarantine.json','dispute.json','error.json')))
    for name, digest in pins.items():
        path = job/name
        _require(not path.is_symlink() and path.is_file() and sha(path) == digest)
    closed = read(job/'closed.json')
    _require(closed['release'] is True and closed['trace'] == read(job/'verified.json')['trace']
             and closed['review'] == read(job/'ultra/accepted.json')['sha'])


def _no_paths(slot):
    return {k:v for k,v in slot.items() if k not in ('trace','root_trace')}


def a029_source(home, slot):
    _require(slot.get('run') == A029 and imported_source(slot, 'B'))
    home = Path(home)
    job, prior, root = home/'runs/000029', home/'runs/000028', home/'parallel/runs/000020'
    _audit_files(job, _A029_PINS)
    _audit_files(prior, _A028_PINS)
    _audit_files(root, _ROOT_PINS)
    src = read(job/'launch.json')['source']
    _require(src['run'] == A028 and src['at'] == 408 and src['root'] == ROOT
             and _no_paths(src) in read(prior/'checkpoints.json')
             and read(root/'launch.json')['run'] == ROOT)
    parent_slot = next(x for x in read(job/'checkpoints.json') if x['at'] == 430)
    _require(_no_paths(slot) == dict(parent_slot,lane='A',parent_lane='A',origin_label=A029_LABEL))
    # Only use the recipient's own verified copies for playback and control.
    for key, run in (('trace', A029), ('root_trace', ROOT)):
        if key in slot:
            _require(slot[key] == str(home/'parallel/B/output/rsi50'/run/'result/rgbd.hdf5'))
    return job, parent_slot


def a036_source(home, slot):
    """Return the exact A source and the original, unannotated terminal slot."""
    _require(slot.get('run') == A036 and imported_source(slot, 'B'))
    home = Path(home)
    job, prior, root = home/'runs/000036', home/'runs/000035', home/'parallel/runs/000020'
    _require(not (home/'parallel').is_symlink())
    _audit_files(job, _A036_PINS)
    _audit_files(prior, _A035_PINS)
    _audit_files(root, _ROOT_PINS)
    src = read(job/'launch.json')['source']
    _require(src['run'] == _A035 and src['at'] == 375 and src['root'] == ROOT
             and _no_paths(src) in read(prior/'checkpoints.json')
             and read(root/'launch.json')['run'] == ROOT)
    parent_slot = read(job/'checkpoints.json')[-1]
    _require(_no_paths(slot) == dict(parent_slot,lane='A',parent_lane='A',origin_label=A036_LABEL))
    for key, run in (('trace', A036), ('root_trace', ROOT)):
        if key in slot:
            _require(slot[key] == str(home/'parallel/B/output/rsi50'/run/'result/rgbd.hdf5'))
    return job, parent_slot


def imported_source(slot, lane):
    if lane == 'B' and (slot.get('run') == A036 or slot.get('origin_label') == A036_LABEL):
        _require(slot.get('lane') == slot.get('parent_lane') == 'A'
                 and type(slot.get('id')) is int and type(slot.get('at')) is int
                 and slot['id'] == 36 and slot['at'] == 83 and slot.get('run') == A036
                 and slot.get('root') == ROOT and slot.get('origin_label') == A036_LABEL)
        return True
    if lane == 'B' and slot.get('run') == A029:
        _require(slot.get('lane') == slot.get('parent_lane') == 'A'
                 and type(slot.get('id')) is int and type(slot.get('at')) is int
                 and slot['id'] == 29 and slot['at'] == 430
                 and slot.get('root') == ROOT and slot.get('origin_label') == A029_LABEL)
        return True
    if lane == 'B' and slot.get('run') == A028:
        _require(slot.get('lane') == slot.get('parent_lane') == 'A'
                 and slot.get('id') == 28 and slot.get('at') == 234
                 and slot.get('root') == ROOT and slot.get('origin_label') == A028_LABEL)
        return True
    _require(all(slot.get(k, lane) == lane for k in ('lane', 'parent_lane')))
    return False


def a028_source(home, slot):
    _require(slot.get('run') == A028 and imported_source(slot, 'B'))
    job = Path(home)/'runs'/'000028'
    _require(not job.is_symlink() and not (job/'quarantine.json').exists()
             and not (job/'dispute.json').exists() and not (job/'error.json').exists())
    for name, digest in _A028_PINS.items():
        path = job/name
        _require(not path.is_symlink() and path.is_file() and sha(path) == digest)
    parent_slot = next(x for x in read(job/'checkpoints.json') if x['at'] == 234)
    _require({k:v for k,v in slot.items() if k not in ('trace','root_trace')} ==
             dict(parent_slot,lane='A',parent_lane='A',origin_label=A028_LABEL))
    closed = read(job/'closed.json')
    _require(closed['release'] is True and closed['trace'] == read(job/'verified.json')['trace']
             and closed['review'] == read(job/'ultra/accepted.json')['sha'])
    return job, parent_slot


def parent(job, manifest):
    """Return None for local lineage or the verified foreign job for an explicit assignment."""
    src = manifest.get('source') or {}
    _require(isinstance(src, dict))
    lane = manifest.get('lane')
    if lane == 'B' and (src.get('run') in (A028, A029, A036) or src.get('origin_label') == A036_LABEL):
        job = Path(job)
        if src.get('run') == A036 or src.get('origin_label') == A036_LABEL:
            _require(job.parent.parent.name == 'parallel' and not job.parent.parent.is_symlink()
                     and not job.parent.is_symlink() and not (job/'launch.json').is_symlink())
            ready = job.parents[2]/'code-v28/READY'
            _require(ready.is_file() and not ready.is_symlink() and not ready.parent.is_symlink()
                     and manifest.get('package') == sha(ready))
            number, revision, resolve = 50, 'rear-v24', a036_source
        elif src['run'] == A029:
            _require(job.parent.parent.name == 'parallel' and not job.parent.parent.is_symlink()
                     and not job.parent.is_symlink() and not (job/'launch.json').is_symlink())
            number, revision, resolve = 37, 'forearm-v22', a029_source
        else:
            number, revision, resolve = 34, 'passage-v21', a028_source
        _require(job.name == f'{number:06d}' and job.parent.name == 'runs' and not job.is_symlink()
                 and manifest.get('revision') == revision and manifest.get('id') == number
                 and manifest.get('series') == SERIES and read(job/'launch.json') == manifest)
        old, _ = resolve(job.parents[2], src)
        prior = read(old/'launch.json')
        _require(all(manifest.get(k) == prior[k] for k in ('cp3','image','friction','seed','route')))
        return old
    if (manifest.get('run') != CHILD and not (lane == 'A' and src.get('run') == PARENT)
            and all(src.get(k, lane) == lane for k in ('lane', 'parent_lane'))):
        return None
    job = Path(job)
    _require(lane == 'A' and manifest.get('id') == 23 and manifest.get('run') == CHILD
             and manifest.get('series') == SERIES and job.name == '000023'
             and job.parent.name == 'runs' and not job.is_symlink()
             and src.get('lane') == src.get('parent_lane') == src.get('calibration_lane') == 'B'
             and src.get('run') == PARENT and src.get('root') == ROOT and src.get('id') == 22
             and src.get('at') == 112 and src.get('calibration') == 20)
    home = job.parents[1]
    old = home/'parallel'/'runs'/'000022'
    root = old.parent/'000020'
    try:
        for name, digest in _PINS.items():
            path = (home if '/' in name else job)/name
            _require(not path.is_symlink() and path.is_file() and sha(path) == digest)
        _require(read(job/'launch.json') == manifest)
        proof = read(job/'operator-origin.json')
        ev = proof['evidence']
        _require(ev['type'] == 'HITL' and ev['lane'] == 'A' and ev['parent_lane'] == 'B'
                 and ev['parent_run'] == PARENT and ev['selected'] == '22@112'
                 and ev['policy'] == manifest['package'] and proof['observed_frame'] == src['frame'])
        from . import nemesis
        from participant.score_first import wrist_slot
        m, audit = nemesis.protect(old)
        b, _ = nemesis.protect(root)
        for folder, data, expected in ((old, m, PARENT), (root, b, ROOT)):
            _require(not folder.is_symlink() and data['lane'] == 'B' and data['run'] == expected
                     and data['series'] == SERIES and all(data[k] == manifest[k]
                     for k in ('cp3', 'image', 'seed', 'friction')))
        _require(audit['verdict'] == 'restore_unmatched' and not b['source']
                 and m['source']['run'] == ROOT and m['source']['root'] == ROOT)
        slot = read(old/'checkpoints.json')[-1]
        _require(all(slot[k] == src[k] for k in ('run','id','at','root','stage','frame',
                                                'digest','support','refs','calibration')))
        folder = home/'parallel'/'B'/'output'/'rsi50'/PARENT/'slots'/'112'
        receipt = wrist_slot.verify_slot(folder/'slot_wrist.npz', parent=PARENT)
        _require(sha(folder/'receipt.json') == src['digest'] and receipt['step'] == 112
                 and receipt['observation_sha256'] == src['frame'])
    except (OSError, ImportError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError('Missing cross-lane evidence') from exc
    return old
