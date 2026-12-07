#!/usr/bin/env python3
"""Restore the private Atlas dataset into a fresh Git checkout. Starting workers is explicit."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
import venv

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'output'
ATLAS = OUT / 'atlas'
META = OUT / 'atlas-clean-server'
STATE = META / 'state.json'
MANIFEST = META / 'snapshot.json'
CAPTURE_HASHES = META / 'capture-hashes.json'
DECEMBER_5_REVISION = '4cc11d71f9b7f620b69dab765408ac619ede08c5'
HOLD = ATLAS / 'defer-launch'
PYTHON = ROOT / '.venv/bin/python'
HF = ROOT / '.venv/bin/hf'
MODEL_CLI = ROOT / '.runtime/codex-0.166.0/node_modules/.bin/codex'
SERVICE = 'phyrc-dressing-atlas.service'
REPO = 'leonayoon/phyrc-dressing-atlas'
BACKUP_BRANCH = re.compile(r'(?:main|atlas-final-[0-9]{8})')
sys.path.insert(0, str(ROOT))

from participant.ops.atlas_evidence_hash import reuse_evidence_hashes


def save(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as tmp:
        json.dump(value, tmp, indent=2, ensure_ascii=False)
        tmp.write('\n')
    os.replace(tmp.name, path)


def read(path):
    return json.loads(path.read_text())


def run(args, **kwargs):
    return subprocess.run([str(v) for v in args], cwd=ROOT, check=True, **kwargs)


def git_head():
    return run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def have_service():
    return (shutil.which('systemctl') and
            subprocess.run(['systemctl', 'is-active', '--quiet', SERVICE], capture_output=True).returncode == 0)


def bootstrap_tools():
    shell_env = dict(os.environ)
    bins = [str(ROOT / '.venv/bin'), str(META / 'tools/bin'), str(Path.home() / '.local/bin')]
    os.environ['PATH'] = os.pathsep.join([*bins, shell_env.get('PATH', '')])
    if not shutil.which('uv'):
        tools = META / 'tools'
        try:
            venv.EnvBuilder(with_pip=True).create(tools)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SystemExit('Install python3-venv or uv, then repeat this command.') from exc
        run([tools / 'bin/python', '-m', 'pip', 'install', 'uv==0.13.10'])
    uv = shutil.which('uv')
    tool_bin = run([uv, 'tool', 'dir', '--bin'], capture_output=True, text=True).stdout.strip()
    # The project's .venv/bin/hf does not make hf available in a regular terminal.
    if not shutil.which('hf', path=tool_bin):
        run([uv, 'tool', 'install', 'hf==2.5.0'])
    if tool_bin not in shell_env.get('PATH', '').split(os.pathsep):
        run([uv, 'tool', 'update-shell'], env=shell_env)


def bootstrap_python():
    bootstrap_tools()
    if not PYTHON.is_file():
        run(['uv', 'venv', '--python', '3.12', ROOT / '.venv'])
    run(['uv', 'pip', 'install', '--python', PYTHON, 'huggingface_hub==2.5.0', 'numpy==1.26.4', 'h5py==3.12.1',
         'pillow==11.0.0'])


def claim(backup_branch=None):
    if STATE.is_file():
        state = read(STATE)
        if backup_branch and backup_branch != state.get('backup_branch', 'main'):
            raise SystemExit('This checkout is pinned to a different Atlas backup branch.')
        return state
    if (ATLAS / 'campaign.json').exists() or HOLD.exists() or any((OUT/'collections').glob('atlas-demo*')):
        raise SystemExit('This host or checkout already has an Atlas campaign. Use a fresh clone on the clean server.')
    state = dict(id=uuid.uuid4().hex, git_commit=git_head(), phase='new')
    if backup_branch:
        state['backup_branch'] = backup_branch
    save(STATE, state)
    return state


def guard(state, *, create=False):
    owner = {'reason':'clean_restore_waiting_for_owner', 'restore_id':state['id']}
    if not HOLD.exists() and create:
        save(HOLD, owner)
    if not HOLD.is_file() or read(HOLD) != owner:
        raise SystemExit('The launch hold changed. Inspect the campaign before resuming.')


@contextmanager
def lock():
    META.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (META/'lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another clean-server operation is running.')
        yield


def pin_revision(backup, requested):
    from huggingface_hub.errors import HfHubHTTPError
    try:
        return backup.private_info(requested or 'main').sha
    except HfHubHTTPError as exc:
        if getattr(exc.response, 'status_code', None) not in (401,403,404):
            raise
        if not sys.stdin.isatty():
            raise SystemExit(f'Private dataset access is required. Use {HF} auth login or grant HF_TOKEN access to {REPO}.') from exc
        print('The private dataset could not be opened. Authenticate a dataset reader if needed.', flush=True)
        run([HF, 'auth', 'login'])
        return backup.private_info(requested or 'main').sha


def record_capture_hashes(backup, state):
    expected = {}
    for name, entry in read(MANIFEST)['files'].items():
        if re.fullmatch(r'output/atlas-continuations/atlas-demo\d{4,}-a\d{2,}/rollout/(?:policy|audit)\.hdf5', name):
            expected[name] = entry['sha256']
            continue
        if not name.endswith('/capture.tar.gz'):
            continue
        run_id = name.split('/')[1]
        with tarfile.open(backup.download(name,state['revision']), 'r|gz') as archive:
            for member in archive:
                if member.name == 'SHA256.json':
                    with archive.extractfile(member) as stream:
                        members = json.load(stream)
                    break
            else:
                raise ValueError(f'Missing archive checksum inventory: {run_id}')
        for item in ('policy.hdf5', 'audit.hdf5'):
            key = f'output/collections/{run_id}/{item}'
            expected[key] = members[key]['sha256']
    save(CAPTURE_HASHES,expected)
    state['capture_index_sha256'] = checksum(CAPTURE_HASHES)


def verified_repeat_hold(ledger, files):
    handoff = 'output/atlas/next-session.json'
    if handoff not in files:
        return None
    handoff_path = ROOT / handoff
    if checksum(handoff_path) != files[handoff]['sha256']:
        raise ValueError('The next-session record differs from its snapshot entry')
    plans = read(handoff_path).get('resume_plans')
    if plans is None:
        return None

    from participant.ops import atlas_branch_campaign as branches, dressing_atlas
    from participant.ops.atlas_branch_source import read_source

    kinds = {'repeat_r0_lower_only': ('lower_only_start_reuse', 'source_r0_lower_repeat'),
             'repeat_r0_orbit_back_lower': ('orbit_back_lower_start_reuse', 'source_r0_orbit_repeat')}
    check = dict(ledger, operator_branch_sources=list(ledger.get('operator_branch_sources', ())))
    approved, requests = [], {}
    if not isinstance(plans, list) or not 1 <= len(plans) <= len(ledger['lanes']):
        raise ValueError('The next-session repeat plans must identify the intended lanes')
    for plan in plans:
        target = plan['run_id']
        profile = branches.AUTONOMOUS_GUIDANCE_STARTS.get(target)
        flag, prefix = kinds[plan['kind']]
        side = plan.get('lane')
        if (side in requests or not profile or not profile.get(flag) or side != profile['lane']
                or plan.get('source') != profile['path'] or plan.get('repeat_of') != profile['previous']
                or plan.get('source_run') != profile['donor'] or plan.get('source_step') != profile['step']):
            raise ValueError('The next-session repeat differs from its approved motion profile')
        source_name = 'output/' + profile['path']
        source_path = ROOT / source_name
        if (plan.get('source_sha256') != files.get(source_name, {}).get('sha256')
                or checksum(source_path) != plan['source_sha256']):
            raise ValueError('The repeat pose descriptor differs from its snapshot entry')
        source = read_source(source_path)
        if (source.get(f'{prefix}_of') != plan['repeat_of']
                or source.get(f'{prefix}_transitions') != plan['transitions']):
            raise ValueError('The repeat boundary differs from the archived demonstration')
        lane = next(row for row in ledger['lanes'] if row['lane'] == side)
        request = dict(after_run=profile['previous'], run_id=target, source=profile['path'],
                       method=lane['continuation_method'], r0_crown_lead=True, r0_crown_continue=True,
                       r0_approach_and_lower=True, r0_autonomous_review=True, guidance=plan['guidance'])
        if dressing_atlas.stage_independent_lane(check, lane, request) is lane:
            raise ValueError('The archived successor cannot be staged on the restored lane')
        approved.append(target)
        requests[side] = request
    return dict(reason=dressing_atlas.FEEDBACK_HOLD_REASON, independent_lanes=True,
                approved_run_ids=approved, lane_requests=requests)


def verify_december_5_resume(state):
    evidence = state.get('evidence', {})
    if (state.get('revision') != DECEMBER_5_REVISION or evidence.get('hf_revision') != DECEMBER_5_REVISION
            or evidence.get('git_commit') != git_head() or evidence.get('window') != 'drained'
            or (OUT / 'atlas-backup/revision').read_text().strip() != DECEMBER_5_REVISION
            or checksum(MANIFEST) != state.get('manifest_sha256')
            or checksum(CAPTURE_HASHES) != state.get('capture_index_sha256')):
        raise ValueError('Complete the verified December 5 restoration before continuing its motion.')

    files = read(MANIFEST)['files']
    required = ['output/atlas/campaign.json', 'output/atlas/next-session.json', 'output/atlas/skills.json']
    handoff = read(ATLAS / 'next-session.json')
    for lane in handoff['handoffs']:
        run, step = lane['finished_run'], lane['final_step']
        folder = f'output/atlas-continuations/{run}'
        slot = Path('output') / lane['terminal_slot']
        required.extend((f'{folder}/report.json', f'{folder}/terminal-slot.json',
                         f'{folder}/frames/{step:06d}.jpg', slot.as_posix(),
                         (slot.parent / 'receipt.json').as_posix()))
        if lane['lane'] == 'right':
            required.extend(f'{folder}/rollout/{name}' for name in ('validation.json', 'audit.hdf5', 'policy.hdf5'))
    for name in required:
        path = ROOT / name
        if path.resolve() != path or checksum(path) != files.get(name, {}).get('sha256'):
            raise ValueError(f'December 5 continuation evidence differs from the verified snapshot: {name}')


@reuse_evidence_hashes()
def december_5_lift_hold():
    from participant.ops import atlas_branch_campaign as branches, atlas_post_close_translation, dressing_atlas
    from participant.ops.atlas_visual_feedback import record

    ledger = read(ATLAS / 'campaign.json')
    lanes = {row['lane']: row for row in ledger['lanes']}
    if (not ledger.get('independent_lanes') or ledger['collection_window']['status'] != 'drained'
            or set(lanes) != {'left', 'right'}
            or (lanes['left']['run_id'], lanes['left']['status']) != ('atlas-demo0295-a01', 'waiting_peer')):
        raise ValueError('The December 5 lanes must still be at their drained handoff.')
    left = read(OUT / 'atlas-continuations/atlas-demo0295-a01/report.json')
    if (left.get('activity'), left.get('closure_reason'), left.get('acknowledged_steps')) != (
            'closed', 'r0_lower_only_lift_limit', 52):
        raise ValueError('The recorded simulator lift limit for the left lane could not be confirmed.')

    target = branches.DEC05_RIGHT_RESUME_RUN
    profile = branches.POST_CLOSE_TRANSLATION_SOURCES[target]
    lane = lanes['right']
    if (lane['run_id'] != profile['donor'] or lane['status'] != 'waiting_peer'
            or branches.used_run_id(ledger, OUT, target)):
        raise ValueError('The right continuation must start once from its sealed terminal.')
    guidance = branches.DEC05_RIGHT_RESUME_GUIDANCE
    approval = record(OUT, profile['donor'], profile['step'], 'suffix', guidance,
                      expected_frame_sha256=profile['frame_sha256'])
    if approval['id'] != profile['operator_note_id']:
        raise ValueError('The right-lane approval does not match its terminal frame and motion.')
    source = atlas_post_close_translation.freeze(target)
    request = dict(after_run=lane['run_id'], run_id=target, source=source.relative_to(OUT).as_posix(),
                   method=lane['continuation_method'], r0_crown_lead=True, r0_crown_continue=True,
                   r0_approach_and_lower=True, r0_autonomous_review=True, guidance=guidance)
    check = dict(ledger, operator_branch_sources=list(ledger.get('operator_branch_sources', ())))
    if dressing_atlas.stage_independent_lane(check, lane, request) is lane:
        raise ValueError('The approved right-lane lift continuation could not be staged.')
    return dict(reason=dressing_atlas.FEEDBACK_HOLD_REASON, independent_lanes=True,
                approved_run_ids=[target], lane_requests={'right': request})


def verify_continuation(row,files):
    """Check the local training rollout and the exact parent pose restored for it."""
    import h5py
    folder = OUT/'atlas-continuations'/row['run_id']
    report = read(folder/'report.json')
    validation = read(folder/'rollout/validation.json')
    n = report.get('acknowledged_steps')
    if (report.get('fresh_evaluation') is not False or report.get('capture_qc') is not True
            or not report.get('finished_utc') or validation.get('quality_passed') is not True
            or type(n) is not int or n < 1 or n != row.get('step')
            or n != validation.get('validated_transitions') or n != validation.get('total_transitions')):
        raise ValueError(f"Continuation QC count differs: {row['run_id']}")

    def checked_file(path, expected=None):
        entry = files.get(path.relative_to(ROOT).as_posix())
        if (not entry or path.resolve() != path or not path.is_file() or
                (expected is not None and (entry['sha256'] != expected or checksum(path) != expected))):
            raise ValueError(f'Continuation evidence differs: {path.name}')
        return path

    checked_file(folder/'rollout/audit.hdf5')
    with h5py.File(checked_file(folder/'rollout/policy.hdf5'),'r') as policy:
        if len(policy['data/demo_0/actions']) != n:
            raise ValueError(f"Continuation HDF5 count differs: {row['run_id']}")
    for i in (0,n):
        checked_file(folder/'frames'/f'{i:06d}.jpg')
    parent_path = checked_file(OUT/report['parent_report'],report['parent_report_sha256'])
    parent = read(parent_path)
    if parent.get('schema') == 'phyrc-atlas-branch-source-v1':
        from participant.ops.atlas_branch_source import read_source
        import numpy as np

        def verify_end_cameras(path, source):
            proof = read(checked_file(path.parent/'end-validation.json',source['end_validation_sha256']))
            folder = path.parent/'end-validation'
            frames = [OUT/source['source_frame'], folder/'restored.jpg']
            if source['source_gate'] == 'full_dressing_visual':
                frames.extend(folder/f'hold-{step:02d}.jpg' for step in range(1,10))
            frames.append(folder/'settled.jpg')
            for frame, digest in zip(frames,proof['frames_sha256'],strict=True):
                checked_file(frame,digest)

        parent = read_source(parent_path)
        if (report.get('source_kind') != parent['kind'] or report.get('source_run') != parent['source_run']
                or report.get('source_gate') != parent['source_gate']
                or report.get('checkpoint_step') != parent['source_step']
                or report.get('source_slot_sha256') != parent.get('slot_sha256')
                or report.get('prefix_steps') != parent.get('prefix_steps',0)):
            raise ValueError(f"Branch source differs: {row['run_id']}")
        if parent['kind'] == 'seed_prefix':
            actions = np.load(checked_file(folder/'prefix-actions.npy'), allow_pickle=False)
            if actions.shape != (parent['prefix_steps'],2,9) or hashlib.sha256(actions.tobytes()).hexdigest() != parent['prefix_action_sha256']:
                raise ValueError(f"Branch replay prefix differs: {row['run_id']}")
            progress = read(checked_file(folder/'prefix-progress.json'))
            frame = f"prefix-frames/{parent['prefix_steps']:06d}.jpg"
            if progress.get('step') != progress.get('target') or progress.get('step') != parent['prefix_steps'] or progress.get('frame') != frame:
                raise ValueError(f"Branch replay did not reach its boundary: {row['run_id']}")
            checked_file(folder/frame, files.get((folder/frame).relative_to(ROOT).as_posix(),{}).get('sha256'))
        if parent['kind'] == 'verified_end':
            verify_end_cameras(parent_path,parent)
        if parent.get('slot_path'):
            slot = OUT/Path(parent['slot_path']).relative_to('/output')
            checked_file(slot,parent['slot_sha256'])
            checked_file(slot.parent/'receipt.json',parent['slot_receipt_sha256'])
        if report.get('verified_end_source'):
            expected = folder/'end-source.json'
            if OUT/report['verified_end_source'] != expected:
                raise ValueError(f"Branch end path differs: {row['run_id']}")
            end = read_source(checked_file(expected,report['verified_end_source_sha256']))
            verify_end_cameras(expected,end)
        return
    if (parent.get('status') != 'validated' or parent.get('gate') != report.get('source_gate')
            or parent.get('source_run') != report.get('source_run')
            or parent.get('checkpoint_step') != report.get('checkpoint_step')
            or parent.get('slot_sha256') != report.get('source_slot_sha256')):
        raise ValueError(f"Continuation parent pose differs: {row['run_id']}")
    slot = OUT/Path(parent['slot_path']).relative_to('/output')
    checked_file(slot,parent['slot_sha256'])
    checked_file(slot.parent/'receipt.json',parent['slot_receipt_sha256'])
    if parent.get('parent_training_report'):
        checked_file(OUT/parent['parent_training_report'], parent['parent_training_sha256'])


@reuse_evidence_hashes()
def verify(state, *, full=False):
    import h5py
    from scripts.atlas_backup import (RECONSTRUCTED_DIR, span_evidence, terminal_members, verify_posthoc_draw,
                                      verify_recorded_sources, verify_stripe_members, verify_visual_feedback)
    if not MANIFEST.is_file() or checksum(MANIFEST) != state.get('manifest_sha256'):
        raise ValueError('The pinned snapshot manifest differs or is missing')
    revision = state['revision']
    if (OUT/'atlas-backup/revision').read_text().strip() != revision:
        raise ValueError('The restored revision differs from the pinned revision')
    if not CAPTURE_HASHES.is_file() or checksum(CAPTURE_HASHES) != state.get('capture_index_sha256'):
        raise ValueError('The capture checksum index differs or is missing')
    captures = read(CAPTURE_HASHES)
    if full:
        for name, expected in captures.items():
            if checksum(ROOT / name) != expected:
                raise ValueError(f'Captured HDF5 checksum differs: {name}')
    files = read(MANIFEST)['files']
    verify_visual_feedback(ROOT,files)
    verify_posthoc_draw(ROOT)
    span_evidence(ROOT,files)
    verify_stripe_members(ROOT,files)
    verify_recorded_sources(ROOT,files,ATLAS/'campaign.json')
    ledger = read(ATLAS/'campaign.json')
    donor_name = RECONSTRUCTED_DIR + '/source.json'
    if donor_name in files:
        from participant.ops.atlas_branch_source import read_source
        donor = ROOT/donor_name
        if donor.resolve() != donor or checksum(donor) != files[donor_name]['sha256']:
            raise ValueError('Reconstructed Atlas 35 source record differs')
        read_source(donor)
    terminal_count = 0
    for name, entry in files.items():
        match = re.fullmatch(r'output/atlas-continuations/(atlas-demo\d{4,}-a\d{2,})/(report|terminal-slot)\.json',name)
        if not match:
            continue
        path = ROOT/name
        if match[2] == 'report':
            claim = read(path).get('terminal_slot') or {}
            if claim.get('saved') is True:
                terminal = path.with_name('terminal-slot.json')
                if terminal.relative_to(ROOT).as_posix() not in files:
                    raise ValueError(f'Terminal slot record is missing: {match[1]}')
                record = read(terminal)
                if any(record.get(key) != claim.get(key) for key in ('saved','step','sha256')):
                    raise ValueError(f'Terminal slot claim differs: {match[1]}')
            continue
        if path.resolve() != path or checksum(path) != entry['sha256']:
            raise ValueError(f'Terminal slot record differs: {match[1]}')
        items = terminal_members(ROOT,match[1],read(path))
        if any(files.get(member,{}).get('sha256') != expected for member,expected in items.items()):
            raise ValueError(f'Terminal receipt, frame, or slot missing from snapshot: {match[1]}')
        terminal_count += bool(items)
    # The restore routine hashes every transfer and checks the internal capture manifests.
    # Check mutable supervisor receipts and camera/HDF5 boundaries locally before activation.
    for name in ('output/atlas/campaign.json','output/atlas/skills.json','output/atlas/analyst.json',
                 'output/atlas-performance/samples.sqlite3','output/segment-review/journal.sqlite3'):
        if name in files and checksum(ROOT/name) != files[name]['sha256']:
            raise ValueError(f'Restored evidence differs: {name}')
    for name in ('output/atlas-performance/samples.sqlite3','output/segment-review/journal.sqlite3'):
        if name in files:
            with sqlite3.connect((ROOT/name).as_uri() + '?mode=ro', uri=True) as db:
                if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError(f'Invalid SQLite evidence: {name}')
    checked = 0
    continuations = 0
    for row in ledger['completed']:
        if row.get('qc') is not True:
            continue
        rid = row['run_id']
        if not re.fullmatch(r'atlas-demo\d{4,}-a\d{2,}', rid):
            raise ValueError('Invalid campaign run ID')
        if row.get('start_mode') == 'checkpoint':
            verify_continuation(row,files)
            continuations += 1
            continue
        package = files.get(f'runs/{rid}/capture.tar.gz', {})
        n = package.get('transitions')
        capture = OUT/'collections'/rid
        validation = read(capture/'validation.json')
        if (not isinstance(n,int) or n < 1 or n != row['step'] or validation.get('total_transitions') != n
                or validation.get('quality_passed') is not True or not (capture/'audit.hdf5').is_file()):
            raise ValueError(f'QC archive or transition count differs: {rid}')
        with h5py.File(capture/'policy.hdf5','r') as policy:
            if len(policy['data/demo_0/actions']) != n:
                raise ValueError(f'HDF5 action count differs: {rid}')
        frames = OUT/'operator-traces'/rid/'segment-frames'
        for step in (0,n):
            if not (frames/f'{step:06d}.jpg').is_file():
                raise ValueError(f'Missing review frame at {rid}:{step}')
        checked += 1
    cards = read(ATLAS/'skills.json').get('cards',{}) if (ATLAS/'skills.json').exists() else {}
    evidence = dict(hf_revision=revision,git_commit=git_head(),qc_captures=checked,qc_continuations=continuations,
                terminal_slots=terminal_count,skill_cards=len(cards),
                hdf5_sha256_rechecked=len(captures) if full else 0,
                queued_or_existing_lanes=[r['run_id'] for r in ledger['lanes']],
                window=ledger.get('collection_window',{}).get('status'))
    if repeat := verified_repeat_hold(ledger, files):
        evidence['next_runs_on_resume'] = repeat['approved_run_ids']
    return evidence


def restore(state, requested):
    from scripts import atlas_backup as backup
    if state['phase'] in ('starting','releasing','running'):
        raise SystemExit('This checkout has already been activated. Use a fresh clone to restore another snapshot.')
    guard(state,create=True)
    if requested and state.get('revision') and requested != state['revision']:
        raise SystemExit('This checkout is pinned. Use a fresh clone for a different snapshot.')
    if not state.get('revision'):
        state['revision'] = pin_revision(backup, requested or state.get('backup_branch', 'main'))
        save(STATE,state)
    if state['phase'] == 'new':
        manifest = backup.download('snapshot.json',state['revision'])
        shutil.copyfile(manifest,MANIFEST)
        state['manifest_sha256'] = checksum(MANIFEST)
        save(STATE,state)
        # This cache prefetch uses parallel downloads; the existing per-file restore verifies
        # the same immutable revision and extracts reviewed frames and validated captures.
        from huggingface_hub import snapshot_download
        names = [name for name in read(MANIFEST)['files'] if not name.startswith('source/')]
        if any(not backup.safe(name) for name in names):
            raise ValueError('Unexpected snapshot member')
        # The sealed manifest contains only output and run data outside source/.
        # Use its directory prefixes to avoid matching each Hub path against every manifest entry.
        prefixes = {name.split('/', 1)[0] for name in names}
        patterns = ['output/*', 'runs/*'] if prefixes <= {'output', 'runs'} else names
        snapshot_download(repo_id=REPO,repo_type='dataset',revision=state['revision'],
                          allow_patterns=patterns,max_workers=32)
        backup.WORK.mkdir(mode=0o700,parents=True,exist_ok=True)
        with (backup.WORK/'lock').open('a') as handle, reuse_evidence_hashes():
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            backup.restore(state['revision'],keep_checkout_source=True)
    if not state.get('capture_index_sha256'):
        record_capture_hashes(backup,state)
    result=verify(state)
    state.update(phase='restored',evidence=result)
    save(STATE,state)
    print(json.dumps(result,ensure_ascii=False),flush=True)


def prepare(state):
    if not state.get('runtime_ready'):
        run([ROOT/'participant/ops/bootstrap.sh','--install'])
        state.update(runtime_ready=True)
        save(STATE,state)


def verify_backup_account(*, login_requested=False):
    # The systemd backup runs under the Unix account, without the notebook's temporary HF_TOKEN.
    env = dict(os.environ)
    for name in ('HF_TOKEN','HUGGING_FACE_HUB_TOKEN','HF_HOME','HF_TOKEN_PATH','HF_HUB_OFFLINE','XDG_CACHE_HOME'):
        env.pop(name,None)
    check = [PYTHON,'-c',
             'from huggingface_hub import HfApi; import sys; HfApi().auth_check(sys.argv[1], repo_type="dataset", write=True)',
             REPO]
    def authorized():
        return subprocess.run(check,cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
    if not authorized():
        if not login_requested and not sys.stdin.isatty():
            raise SystemExit('The backup service needs a stored HF login with dataset write permission. '
                             'Run atlas_clean_server.py login to authenticate.')
        print('Authenticate the private dataset writer used by systemd.',flush=True)
        run([HF,'auth','login','--force'],env=env)
        if not authorized():
            raise SystemExit('The service account still lacks private dataset write access.')


def release_launch(state):
    approved = state.get('resume_launch_hold')
    if HOLD.is_file() and approved is not None and read(HOLD) == approved:
        pass
    elif HOLD.exists() or approved is not None:
        guard(state)
        if approved is None:
            HOLD.unlink()
        else:
            save(HOLD, approved)
    state['phase'] = 'running'
    save(STATE, state)


def resume(state, *, continue_december_5_motions=False):
    if state.get('phase') == 'running':
        print('The campaign was already handed to systemd. Inspect the supervisor status for this checkout.')
        return
    if state.get('phase') == 'releasing':
        release_launch(state)
        return
    if state.get('phase') not in ('restored','starting'):
        raise SystemExit('Finish restore and verification first.')
    guard(state)
    if state['phase'] != 'starting':
        if continue_december_5_motions:
            verify_december_5_resume(state)
        else:
            verify(state)
        if have_service():
            raise SystemExit('A collector supervisor already runs on this host.')
        from scripts import atlas_backup as backup
        verify_backup_account()
        if backup.private_info(state.get('backup_branch', 'main')).sha != state['revision']:
            raise SystemExit('The private dataset advanced. Restore its current revision in a fresh clone before becoming its writer.')
        prepare(state)
        if subprocess.run([MODEL_CLI,'login','status'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
            run([MODEL_CLI,'login','--device-auth'])
        if not (Path.home()/'.codex/auth.json').is_file():
            raise SystemExit('The systemd collector needs Codex device login for the current Unix account.')
        if continue_december_5_motions:
            state['resume_launch_hold'] = december_5_lift_hold()
        state['phase']='starting'
        save(STATE,state)
    elif continue_december_5_motions and not state.get('resume_launch_hold'):
        raise SystemExit('The pending startup did not stage the December 5 continuation.')
    from participant.ops.atlas_groups import PAIRED_PROTOCOL
    campaign = read(ATLAS/'campaign.json')
    paired = campaign.get('group_protocol') == PAIRED_PROTOCOL
    rows = campaign.get('lanes',[])
    window = campaign.get('collection_window',{})
    restored_drained = (window.get('status') == 'drained' and bool(rows) and all(
        row.get('status') in ('queued', 'technical_hold', 'feedback_requested', 'waiting_peer',
                              'waiting_source', 'goal_reached') for row in rows))
    armed_pair = (paired and campaign.get('collection_window',{}).get('status') == 'armed'
                  and {row.get('lane') for row in rows} == {'left','right'} and len(rows) == 2
                  and all(row.get('branch_round') and row.get('status') == 'queued' for row in rows))
    release = [PYTHON,ROOT/'participant/ops/dressing_atlas.py','--resume']
    if paired:
        timer = 'phyrc-atlas-restore-practice.timer'
        if subprocess.run(['systemctl','cat',timer],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0:
            run(['sudo','systemctl','disable','--now',timer])
    if armed_pair and (ATLAS/'drain.json').is_file():
        # A staged pair has no interrupted workers. The owned HOLD still fences both launches.
        run(release)
    run([ROOT/'participant/ops/start_dressing_atlas.sh'])
    # First allow the supervisor to reconcile past incomplete captures with launches blocked.
    deadline=time.monotonic()+300
    while True:
        live=read(OUT/'atlas-live/state.json') if (OUT/'atlas-live/state.json').is_file() else {}
        if live.get('lanes') and (restored_drained or not (ATLAS/'drain.json').exists() or live.get('drained')):
            break
        if time.monotonic()>deadline:
            raise SystemExit('Waiting for old lane reconciliation. The launch hold remains; retry resume.')
        time.sleep(1)
    if not armed_pair or (ATLAS/'drain.json').is_file():
        run(release)
    current=read(ATLAS/'campaign.json').get('collection_window',{})
    request=ATLAS/'window-request.json'
    if current.get('status') not in ('armed','running') and not request.exists():
        save(request,dict(id=uuid.uuid4().hex,requested_at=datetime.now(timezone.utc).isoformat(),
                          mode='until_feedback',duration_minutes=None))
    backup_command = [ROOT/'participant/ops/start_atlas_backup.sh']
    if state.get('backup_branch', 'main') != 'main':
        backup_command.append(state['backup_branch'])
    run(backup_command)
    if not paired:
        run([ROOT/'participant/ops/start_atlas_restore_practice.sh'])
    guard(state)
    if 'resume_launch_hold' not in state:
        state['resume_launch_hold'] = verified_repeat_hold(campaign, read(MANIFEST)['files'])
    state['phase']='releasing'
    save(STATE,state)
    release_launch(state)
    print('The campaign supervisor and private backups are active.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',nargs='?',default='restore',choices=('restore','verify','resume','connect','plan','login'))
    parser.add_argument('--revision',help='Immutable private dataset SHA (latest on first restore by default)')
    parser.add_argument('--backup-branch', help='Branch this restored host will publish to on resume')
    parser.add_argument('--data-only',action='store_true',help='Defer Docker/Isaac build and smoke test until resume')
    parser.add_argument('--continue-december-5-motions', action='store_true',
                        help='Apply the approved December 5 lift continuation after restoration')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.revision and not re.fullmatch(r'[0-9a-f]{40}',args.revision):
        parser.error('--revision requires a full immutable 40-character Hub commit SHA')
    if args.backup_branch and (args.command not in ('restore', 'plan') or not BACKUP_BRANCH.fullmatch(args.backup_branch)):
        parser.error('--backup-branch applies to restore or plan and must be main or atlas-final-YYYYMMDD')
    if args.continue_december_5_motions and args.command != 'resume':
        parser.error('--continue-december-5-motions applies to resume only')
    if args.command=='login':
        with lock():
            if HF.is_file():
                bootstrap_tools()
            else:
                bootstrap_python()
        verify_backup_account(login_requested=True)
        print(f'Stored Hugging Face login verified for dataset write access to {REPO}.')
        return
    if args.command=='plan':
        print(f'Checkout: {ROOT}\nData: {REPO} @ {args.revision or "latest private revision"}\n'
              'restore: hash-check captures and evidence, hold both lanes; prepare runtime unless --data-only.\n'
              'verify: local read-only evidence checks. resume: explicitly start fresh/practice/backup.\n'
              'connect: explicitly install the authenticated origin, tunnel and owner gallery publisher.')
        return
    if not args.worker:
        if args.command=='restore':
            with lock():
                state=claim(args.backup_branch)
                if state['phase'] in ('starting','releasing','running'):
                    raise SystemExit('This checkout is already serving a campaign.')
                guard(state,create=True)
                bootstrap_python()
        elif not STATE.is_file() or not PYTHON.is_file():
            raise SystemExit('Restore a clean-server snapshot before using this operation.')
        elif args.command=='resume':
            with lock():
                bootstrap_tools()
        env=dict(os.environ)
        env['PATH']=os.pathsep.join([str(ROOT/'.venv/bin'),str(META/'tools/bin'),str(Path.home()/'.local/bin'),env.get('PATH','')])
        os.execve(PYTHON,[str(PYTHON),str(Path(__file__).resolve()),*sys.argv[1:],'--worker'],env)
    with lock():
        state=read(STATE)
        if args.command=='restore':
            restore(state,args.revision)
            if not args.data_only:
                prepare(state)
            print('Restored and held. Use resume when the owner chooses to collect.')
        elif args.command=='verify':
            if state['phase'] not in ('new','restored'):
                raise SystemExit('The working campaign has been activated; use its QC and performance logs.')
            guard(state)
            print(json.dumps(verify(state,full=True),ensure_ascii=False))
        elif args.command=='resume':
            resume(state, continue_december_5_motions=args.continue_december_5_motions)
        else:
            run([ROOT/'participant/observatory/start.sh'])
            run([ROOT/'participant/ops/start_atlas_gallery.sh'])
            print('Connect the new tunnel URL and host origin key to the existing private Site. See docs/active/atlas-observatory.ko.md.')


if __name__=='__main__':
    main()
