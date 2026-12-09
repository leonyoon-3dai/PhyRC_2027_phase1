"""Stage pinned private Studio episodes and run full capture QC before training."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile

from huggingface_hub import HfApi

from participant.collection.physics_profile import CHECKPOINT_3
from participant.collection.validate_capture import validate_capture
from participant.episode_studio import upload


PLAN = Path(__file__).resolve().parents[2] / 'docs/first-submission/studio.json'
INDEX_SCHEMA = 'phyrc-studio-index-v1'


class StageError(ValueError):
    """A staging error safe to print without private episode contents or credentials."""


def require(condition, message):
    if not condition:
        raise StageError(message)


def load_plan():
    plan = json.loads(PLAN.read_bytes())
    episodes = plan['episodes']
    profile = plan['profile']
    require(plan['schema'] == 'phyrc-studio-split-v1' and plan['repo'] == upload.REPO
            and profile['profile'] == CHECKPOINT_3 and profile['shirt_manikin_friction'] == .5
            and profile['cloth_self_friction'] == .5 and upload.REVISION.fullmatch(profile['official_upstream_commit']),
            'Unexpected dataset or physics profile.')
    require({row['split'] for row in episodes} == {'train', 'val'}
            and len({row['id'] for row in episodes}) == len(episodes), 'Invalid whole-episode split.')
    for row in episodes:
        require(upload.EPISODE_ID.fullmatch(row['id']) and upload.REVISION.fullmatch(row['revision'])
                and type(row['transitions']) is int and row['transitions'] > 0, 'Invalid episode pin.')
    return plan


def extract(archive_path, folder, encoded, files):
    """Only create the five known regular files. Never apply tar paths or modes."""
    pending = {'episode.json': len(encoded), **{name: entry['bytes'] for name, entry in files.items()}}
    folder.mkdir(mode=0o700)
    (folder / 'raw').mkdir(mode=0o700)
    with tarfile.open(archive_path, 'r:') as archive:
        for item in archive:
            require(item.name in pending and item.type == tarfile.REGTYPE and item.sparse is None
                    and item.size == pending.pop(item.name), 'Unexpected tar member, type or size.')
            with archive.extractfile(item) as source, (folder / item.name).open('xb') as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
    require(not pending, 'Incomplete Studio archive.')


def verify_capture(folder, encoded, manifest):
    require(not folder.is_symlink() and not (folder / 'raw').is_symlink()
            and upload.read_member(folder / 'episode.json') == encoded, 'Different local or embedded episode manifest.')
    files = manifest['files']
    for name, entry in files.items():
        path = folder / name
        require(not path.is_symlink() and path.is_file() and path.stat().st_size == entry['bytes'],
                f'Invalid file or byte count for {name}.')
        # The capture validator streams both HDF5 checksums against capture.json below.
        if name.endswith('.json'):
            require(upload.fingerprint(path)[1] == entry['sha256'], f'SHA-256 mismatch for {name}.')
    raw = folder / 'raw'
    capture = json.loads((raw / 'capture.json').read_bytes())
    count = manifest['transitions']
    expected = {name: files[f'raw/{name}']['sha256'] for name in ('policy.hdf5', 'audit.hdf5')}
    require(capture['files'] == expected and capture['termination_reason'] == 'operator_finished'
            and capture['steps'] == count, 'Capture metadata differs from the finished episode.')
    report = validate_capture(raw)
    require(report['quality_passed'] and report['validated_transitions'] == count
            and len(report['episodes']) == 1, 'Full capture QC failed or episode count differs.')
    episode = report['episodes'][0]
    require(episode['episode'] == 'demo_0' and episode['source'].get('operator_source') == 'human'
            and episode['source'].get('source_group') == manifest['episode_id'], 'Capture source mismatch.')
    return report


def stage_episode(api, root, work, row, profile):
    episode_id = row['id']
    target = root / episode_id
    prefix = f'episodes/{episode_id}'
    request = dict(repo_type='dataset', revision=row['revision'])
    info = api.repo_info(upload.REPO, **request)
    require(info.private is True and info.sha == row['revision'], 'Expected the pinned private dataset revision.')
    archive_name = f'{prefix}/raw.tar'
    entries = api.get_paths_info(upload.REPO, archive_name, **request)
    remote = next((entry for entry in entries if entry.path == archive_name), None)
    size = getattr(remote, 'size', None)
    digest = getattr(getattr(remote, 'lfs', None), 'sha256', None)
    require(type(size) is int and size > 0 and upload.is_sha(digest, upload.SHA256),
            'Missing archive bytes or LFS SHA-256 at the pinned revision.')

    def download(name):
        return Path(api.hf_hub_download(upload.REPO, name, **request, local_dir=work, force_download=True))

    encoded = upload.read_member(download(f'{prefix}/episode.json'))
    manifest = upload.validate_manifest(target, encoded)
    require(manifest['transitions'] == row['transitions']
            and all(manifest['profile'].get(key) == value for key, value in profile.items()),
            'Episode length or checkpoint-3 physics mismatch.')
    bindings = manifest['profile'].get('verified_bindings', {})
    for label, mode in [('shirt_manikin', 'min'), ('gripper_cloth', 'max'), ('table_cloth', 'max')]:
        binding = bindings.get(label, {})
        require(binding.get('coefficient') == .5 and binding.get('combine') == mode
                and type(binding.get('bindings')) is int and binding['bindings'] > 0,
                'Missing or incorrect checkpoint-3 friction binding.')
    receipt = dict(revision=row['revision'], manifest_sha256=hashlib.sha256(encoded).hexdigest(),
                   archive_bytes=size, archive_sha256=digest)
    if target.exists() or target.is_symlink():
        # A rerun rechecks the complete saved capture against the immutable Hub manifest.
        require(not target.is_symlink() and json.loads(upload.read_member(target / 'receipt.json')) == receipt,
                'Prior archive receipt differs from the pinned revision.')
        report = verify_capture(target, encoded, manifest)
    else:
        require(shutil.disk_usage(root).free >= 2 * size, 'Need space for one archive and its unpacked capture.')
        archive = download(archive_name)
        require(upload.fingerprint(archive) == (size, digest), 'Archive bytes or SHA-256 mismatch.')
        staged = work / episode_id
        extract(archive, staged, encoded, manifest['files'])
        report = verify_capture(staged, encoded, manifest)
        (staged / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        (staged / 'qc.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
        staged.rename(target)
    return dict(row, **receipt, path=f'{episode_id}/raw/policy.hdf5', source_group=episode_id,
                policy_sha256=report['sha256']['policy.hdf5'])


def stage(root, *, api=None):
    plan = load_plan()
    api = HfApi(token=True) if api is None else api
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        index = root / 'index.json'
        if index.exists() or index.is_symlink():
            require(json.loads(upload.read_member(index)).get('schema') == INDEX_SCHEMA,
                    'Refusing to replace an unrelated index.')
            index.unlink()  # No valid index can survive a failed recheck.
        checked = {}
        # Largest first keeps the high-water mark near the size of the unpacked corpus.
        for row in sorted(plan['episodes'], key=lambda episode: -episode['transitions']):
            print(f"Checking {row['id']} ({row['transitions']} transitions)", flush=True)
            with tempfile.TemporaryDirectory(dir=root, prefix='.studio-') as work:
                checked[row['id']] = stage_episode(api, root, Path(work), row, plan['profile'])
        rows = [checked[row['id']] for row in plan['episodes']]
        require(len({row['policy_sha256'] for row in rows}) == len(rows), 'Duplicate policy capture.')
        result = dict(plan, schema=INDEX_SCHEMA, episodes=rows)
        with tempfile.TemporaryDirectory(dir=root) as work:
            staged = Path(work) / 'index.json'
            staged.write_text(json.dumps(result, indent=2) + '\n')
            staged.chmod(0o600)
            staged.rename(index)
        return result
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True, help='Dedicated private directory, e.g. output/bc-data')
    args = parser.parse_args()
    try:
        result = stage(args.root)
    except (StageError, upload.UploadError) as exc:
        parser.exit(1, f'Staging failed: {exc}\n')
    except Exception as exc:
        # Hub exceptions can include signed URLs. Never print the response or token.
        parser.exit(1, f'Staging failed ({type(exc).__name__}). Check Hub read access, disk space and input files.\n')
    print(f"Verified {len(result['episodes'])} episodes. Index: {args.root / 'index.json'}")


if __name__ == '__main__':
    main()
