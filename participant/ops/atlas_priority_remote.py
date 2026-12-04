"""Transfer Atlas handoffs and closed captures on their own private Hub branch."""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from huggingface_hub import CommitOperationAdd
from huggingface_hub.errors import HfHubHTTPError
from huggingface_hub.utils import disable_progress_bars

from scripts import atlas_backup as backup


BRANCH = 'atlas-priority-20261204'
BASE_PATH = 'priority/base.json'
INDEX_SCHEMA = 'phyrc-atlas-priority-index-v1'
BASE_SCHEMA = 'phyrc-atlas-priority-base-v1'
REVISION = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')
RUN = re.compile(backup.RUN)


class PriorityError(ValueError):
    """A transport failure whose message can be printed without exposing the repo."""


def _revision(branch, requested):
    head = backup.private_info(branch).sha
    revision = requested or head
    if not REVISION.fullmatch(revision):
        raise PriorityError('An immutable revision must be a 40-character hexadecimal SHA.')
    if revision != head:
        commits = backup.API.list_repo_commits(backup.REPO, repo_type='dataset', revision=branch)
        if not any(commit.commit_id == revision for commit in commits):
            raise PriorityError('The pinned revision is not in the requested branch history.')
    return revision


def _run_id(run_id):
    if not isinstance(run_id, str) or not RUN.fullmatch(run_id):
        raise PriorityError('An Atlas run ID must have the form atlas-demo0000-a00.')
    return run_id


def _encode(data):
    return (json.dumps(data, sort_keys=True, separators=(',', ':')) + '\n').encode()


def _exists(name, revision):
    return backup.API.file_exists(backup.REPO, name, repo_type='dataset', revision=revision)


def _remote_json(name, revision):
    return json.loads(backup.download(name, revision).read_bytes())


def _base(revision):
    data = _remote_json(BASE_PATH, revision)
    base = data.get('history_revision')
    if data.get('schema') != BASE_SCHEMA or not isinstance(base, str) or not REVISION.fullmatch(base):
        raise PriorityError('The private priority branch contains an invalid baseline.')
    return base


def _index_path(run_id):
    return f'priority/captures/{_run_id(run_id)}/index.json' if run_id else 'priority/index.json'


def _archive_path(run_id, digest):
    folder = f'priority/captures/{_run_id(run_id)}' if run_id else 'priority/bundles'
    return f'{folder}/{digest}.zip'


def _index(revision, run_id):
    index = _remote_json(_index_path(run_id), revision)
    archive = index.get('archive') or {}
    sha = archive.get('sha256')
    size = archive.get('bytes')
    if (index.get('schema') != INDEX_SCHEMA or index.get('history_revision') != _base(revision)
            or index.get('run_id') != run_id or not isinstance(sha, str) or not SHA256.fullmatch(sha)
            or type(size) is not int or size < 1 or archive.get('path') != _archive_path(run_id, sha)):
        raise PriorityError('The private priority index does not match its pinned branch or archive.')
    return index


def _checked_file(path, entry):
    if path.stat().st_size != entry['bytes'] or backup.digest(path) != entry['sha256']:
        raise PriorityError('A downloaded artifact differs from its pinned size or SHA-256.')
    return path


def _checked_archive(archive, revision):
    return _checked_file(backup.download(archive['path'], revision), archive)


def _publish_archive(staged, archive, base, run_id):
    index_path = _index_path(run_id)
    index = dict(schema=INDEX_SCHEMA, history_revision=base, archive=archive)
    if run_id:
        index['run_id'] = run_id
    encoded = _encode(index)
    backup.API.create_branch(backup.REPO, repo_type='dataset', branch=BRANCH, revision=base, exist_ok=True)
    for attempt in range(3):
        head = backup.private_info(BRANCH).sha
        operations = []
        if _exists(BASE_PATH, head):
            if _base(head) != base:
                raise PriorityError('The priority branch is already pinned to a different private main revision.')
        elif head == base:
            baseline = _encode(dict(schema=BASE_SCHEMA, history_revision=base))
            operations.append(CommitOperationAdd(path_in_repo=BASE_PATH, path_or_fileobj=baseline))
        else:
            raise PriorityError('The existing priority branch is missing its verified baseline.')
        if _exists(index_path, head) and _index(head, run_id) == index:
            _checked_archive(archive, head)
            return head
        if _exists(archive['path'], head):
            _checked_archive(archive, head)
        else:
            operations.append(CommitOperationAdd(path_in_repo=archive['path'], path_or_fileobj=str(staged)))
        operations.append(CommitOperationAdd(path_in_repo=index_path, path_or_fileobj=encoded))
        try:
            commit = backup.API.create_commit(
                backup.REPO, repo_type='dataset', revision=BRANCH, parent_commit=head,
                operations=operations, commit_message='Publish verified Atlas priority artifact',
            )
            break
        except HfHubHTTPError as exc:
            status = getattr(exc.response, 'status_code', None)
            if status not in (409, 412) or attempt == 2:
                raise
    if backup.download(index_path, commit.oid).read_bytes() != encoded:
        raise PriorityError('The private priority index readback differs from the committed bytes.')
    _checked_archive(archive, commit.oid)
    return commit.oid


def publish(path, main_revision, *, capture=False):
    """Publish verified bytes in an immutable slot with a compare-and-swap pointer."""
    with TemporaryDirectory(prefix='atlas-priority-publish-') as temp:
        staged = Path(temp)/'artifact.zip'
        shutil.copyfile(path, staged)
        if capture:
            from participant.ops.atlas_priority_capture import verify_archive

            evidence = verify_archive(staged)
            run_id = _run_id(evidence['run'])
        else:
            from participant.ops.atlas_priority_handoff import verify

            evidence = verify(staged)
            if evidence.get('history_revision') != main_revision:
                raise PriorityError('The handoff history pin differs from the requested private main revision.')
            run_id = None
        base = _revision('main', main_revision)
        sha = backup.digest(staged)
        archive = dict(path=_archive_path(run_id, sha), sha256=sha, bytes=staged.stat().st_size)
        revision = _publish_archive(staged, archive, base, run_id)
    return dict(revision=revision, sha256=sha)


def _destination(path):
    destination = path.expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise PriorityError('Choose a new destination directory.')
    return destination


def _install(staging, destination):
    destination.mkdir(mode=0o700)
    try:
        os.replace(staging, destination)
    except OSError:
        try:
            destination.rmdir()
        except OSError:
            pass
        raise


def fetch(path, revision=None, *, run_id=None):
    destination = _destination(path)
    revision = _revision(BRANCH, revision)
    index = _index(revision, run_id)
    archive = index['archive']
    verified = _checked_archive(archive, revision)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.atlas-priority-fetch-', dir=destination.parent) as temporary:
        staging = Path(temporary) / 'restore'
        if run_id:
            from participant.ops.atlas_priority_capture import extract_archive

            # Hub snapshot paths can link to their content-addressed cache blobs.
            verified = verified.resolve(strict=True)
            if extract_archive(verified, staging, archive['sha256'])['run'] != run_id:
                raise PriorityError('The indexed capture belongs to a different run.')
        else:
            from participant.ops.atlas_priority_handoff import extract

            if extract(verified, staging).get('history_revision') != index['history_revision']:
                raise PriorityError('The indexed handoff has a different history revision.')
        _install(staging, destination)
    result = dict(revision=revision, sha256=archive['sha256'], history_revision=index['history_revision'],
                  destination=str(destination))
    if run_id:
        result['run_id'] = run_id
    return result


def _for_run(name, run):
    parts = PurePosixPath(name).parts
    if run in parts:
        return True
    target = f"-for-{run.removeprefix('atlas-demo')}.json"
    return (name.startswith(('output/atlas-branches/review-slots/', 'output/atlas-branches/continuity/'))
            and (parts[-1].startswith(run+'-') or parts[-1].endswith(target)))


def history(path, revision=None, *, runs=(), full=False):
    """Fetch historic bytes from a pinned main snapshot into a separate directory."""
    destination = _destination(path)
    if bool(runs) == full:
        raise PriorityError('Choose specific runs or explicitly request the full history.')
    runs = tuple(dict.fromkeys(_run_id(run) for run in runs))
    revision = _revision('main', revision)
    manifest_bytes = backup.download('snapshot.json', revision).read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get('schema') != 'phyrc-atlas-snapshot-v1' or manifest.get('base_commit') != backup.BASE:
        raise PriorityError('The pinned main history is not a supported Atlas snapshot.')
    entries = manifest['files']
    selected = entries if full else {
        name: entry for name, entry in entries.items() if any(_for_run(name, run) for run in runs)
    }
    if not selected or any(not any(_for_run(name, run) for name in selected) for run in runs):
        raise PriorityError('One or more requested runs are absent from the pinned main history.')
    for name, entry in selected.items():
        sha, size, mode = entry['sha256'], entry['bytes'], entry['mode']
        if (not backup.safe(name) or not isinstance(sha, str) or not SHA256.fullmatch(sha)
                or type(size) is not int or size < 0 or type(mode) is not int or not 0 <= mode <= 0o777):
            raise PriorityError('The pinned main snapshot contains an invalid artifact record.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.atlas-history-', dir=destination.parent) as temp:
        staging = Path(temp) / 'restore'
        staging.mkdir(mode=0o700)
        for name, entry in selected.items():
            cached = _checked_file(backup.download(name, revision), entry)
            target = staging/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cached, target)
            _checked_file(target, entry)
            target.chmod(entry['mode'])
        if full:
            (staging/'snapshot.json').write_bytes(manifest_bytes)
        receipt = dict(schema='phyrc-atlas-priority-history-v1', revision=revision, full=full,
                       runs=list(runs), files=selected)
        (staging/'history-manifest.json').write_bytes(_encode(receipt))
        _install(staging, destination)
    return dict(revision=revision, files=len(selected), destination=str(destination))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('publish', 'publish-run'):
        tool = commands.add_parser(command)
        tool.add_argument('--archive', '--bundle', required=True, type=Path)
        tool.add_argument('--main-revision', required=True)
    for command in ('fetch-priority', 'fetch-run', 'history'):
        tool = commands.add_parser(command)
        tool.add_argument('--dest', '--destination', required=True, type=Path)
        tool.add_argument('--revision')
        if command == 'fetch-run':
            tool.add_argument('--run', required=True)
        if command == 'history':
            select = tool.add_mutually_exclusive_group(required=True)
            select.add_argument('--run', action='append', default=[])
            select.add_argument('--full', action='store_true')
    args = parser.parse_args()
    disable_progress_bars()
    try:
        if args.command in ('publish', 'publish-run'):
            result = publish(args.archive, args.main_revision, capture=args.command == 'publish-run')
        elif args.command == 'history':
            result = history(args.dest, args.revision, runs=args.run, full=args.full)
        else:
            run_id = _run_id(args.run) if args.command == 'fetch-run' else None
            result = fetch(args.dest, args.revision, run_id=run_id)
    except PriorityError as exc:
        print(f'Priority transport: {exc}', file=sys.stderr)
        return 1
    except HfHubHTTPError as exc:
        status = getattr(exc.response, 'status_code', None)
        print(f'Priority transport: private Hub request failed ({type(exc).__name__}, HTTP {status}).', file=sys.stderr)
        return 1
    except Exception as exc:
        print(f'Priority transport: operation failed ({type(exc).__name__}).', file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
