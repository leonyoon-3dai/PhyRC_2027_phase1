"""Build a private, compact cache from the staged, QC-checked policy files."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import h5py
import numpy as np

from .policy import CAMERAS, IMAGE_SIZE, RGB_KEYS, STATE_DIM, STATE_KEYS, preprocess_batch


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(4 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class Episode:
    path: Path
    transitions: int
    digest: str


def read_index(root):
    """Reject split aliases even when an episode is copied to a second path."""
    root = root.resolve()
    raw = (root / 'index.json').read_bytes()
    splits = {'train': [], 'val': []}
    seen_ids, seen_paths, seen_digests, groups = set(), set(), set(), {}
    for row in json.loads(raw)['episodes']:
        episode_id, split, count = row['id'], row['split'], row['transitions']
        if not episode_id or split not in splits or type(count) is not int or count < 1:
            raise ValueError('invalid episode, split or transition count')
        group = row.get('source_group', episode_id)
        if groups.setdefault(group, split) != split:
            raise ValueError('source group crosses splits')
        relative = Path(row['path'])
        path = (root / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to(root) or path.name != 'policy.hdf5':
            raise ValueError('expected a relative policy.hdf5 path under --root')
        digest = row.get('policy_sha256') or sha256(path)
        if episode_id in seen_ids or path in seen_paths or digest in seen_digests:
            raise ValueError('duplicate episode ID, path or policy checksum')
        seen_ids.add(episode_id)
        seen_paths.add(path)
        seen_digests.add(digest)
        splits[split].append(Episode(path, count, digest))
    if not all(splits.values()):
        raise ValueError('independent train and val episodes required')
    return splits, hashlib.sha256(raw).hexdigest()


def _extract(episode):
    """Read bounded batches of five RGB views and explicitly allowed state."""
    n = episode.transitions
    with h5py.File(episode.path, 'r') as f:
        if (f.attrs.get('schema') != 'phyrc-policy-dataset-v1'
                or not f.attrs.get('complete') or list(f['data']) != ['demo_0']):
            raise ValueError('expected a complete single-episode policy file')
        demo = f['data/demo_0']
        if (not demo.attrs.get('complete') or demo.attrs.get('num_samples') != n
                or not np.array_equal(demo['dones'][:], np.arange(n) == n - 1)):
            raise ValueError('episode length or boundary mismatch')
        actions = demo['actions'][:]
        if (actions.shape != (n, 18) or actions.dtype != np.float32
                or not np.isfinite(actions).all() or (np.abs(actions) > 1).any()):
            raise ValueError('invalid action array')
        rgb = np.empty((n, len(CAMERAS), 3, IMAGE_SIZE, IMAGE_SIZE), np.uint8)
        state = np.empty((n, STATE_DIM), np.float32)
        fields = {key: demo['obs'][key] for key in (*RGB_KEYS, *STATE_KEYS)}
        if any(len(field) != n for field in fields.values()):
            raise ValueError('observation length mismatch')
        for start in range(0, n, 32):
            span = slice(start, start + 32)
            rgb[span], state[span] = preprocess_batch({k: v[span] for k, v in fields.items()})
        if not np.isfinite(state).all():
            raise ValueError('non-finite state')
        return rgb, state, actions


def cached_episode(episode, directory, policy_sha256):
    # Tie reuse to the staged source and exact preprocessing code. Reading a
    # cached split should not have to scan tens of GB of untouched source data.
    stat = episode.path.stat()
    signature = (1, str(episode.path), episode.digest, episode.transitions,
                 stat.st_size, stat.st_ctime_ns, policy_sha256)
    key = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (key + '.npz')
    if path.exists():
        with np.load(path, allow_pickle=False) as cached:
            return cached['rgb'], cached['state'], cached['actions']
    if sha256(episode.path) != episode.digest:
        raise ValueError('policy.hdf5 checksum disagrees with staged index')
    rgb, state, actions = _extract(episode)
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            np.savez(stream, rgb=rgb, state=state, actions=actions)
            stream.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return rgb, state, actions
