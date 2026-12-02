"""Append closed Atlas attempts to an owner-private, static gallery.

Use the private atlas/campaign.json ledger and atlas-live/runs/ media directory.
Keep catalog.json when appending because archived runs can outlive their GPU host.
"""
import argparse
from collections import defaultdict
from datetime import datetime
import fcntl
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from . import atlas_terminal_record as terminal
    from .atlas_groups import PAIRED_GROUPS, technical_only
    from .atlas_media import FIRST_WIDE_OVERVIEW_DEMO, WIDE_OVERVIEW_SIZE
else:
    import atlas_terminal_record as terminal
    from atlas_groups import PAIRED_GROUPS, technical_only
    from atlas_media import FIRST_WIDE_OVERVIEW_DEMO, WIDE_OVERVIEW_SIZE


RUN_ID = re.compile(r'atlas-demo([0-9]{4,})-a([0-9]{2,})')
METHODS = (
    'R0 지지 · R1 바깥 밑단 재파지',
    '반대편을 지지하며 한 손목씩 소매 입구 정렬',
    '입구 재형성 · 베이스 접근 각도 수정',
    'A · 짧은 수직 상승으로 파지 확인',
    'B · 예정 당김 방향으로 파지 확인',
    '7번 양측 파지 재현 · 바로 손 앞으로 운반',
    '7번 양측 파지 재현 · 입구 확인 뒤 손 앞으로 운반',
    '같은 시드 기준군 · 첫 운반 최대 20스텝',
    '같은 시드 후보군 · 첫 운반 최대 5스텝',
    '같은 시드 기준군 · 현재 채택한 동작',
    '같은 시드 후보군 · 선택한 단계의 수정 동작',
)
REASONS = {
    'recovery_exhausted': '복구 시도 소진',
    'planned_shutdown': '계획된 수집 중단',
    'repeated_probe_failure': '같은 검증 동작 반복 실패',
    'visual_plateau': '영상에서 착의 단계 진전이 없어 종료',
    'bilateral_elbow_visual': '양 손목과 팔꿈치 덮임 확인',
    'full_score': '50점 도달',
    'hard_horizon': '전이 상한 도달',
    'environment_end': '시뮬레이터 에피소드 종료',
    'technical_interruption': '기술적 중단',
    'validation_failed': '종료 검증 실패',
    'score_verification_failed': '점수 검증 실패',
    'human_finish': '운영자 종료',
    'uncertain': '목표 단계 확인 보류',
    'lost': '목표 접촉 이탈',
    'retained': '목표 접촉 유지',
}
FPS = 20
SIZE = (768, 552)
GROUP_FIELDS = ('group_id', 'display_id', 'lane', 'start_mode', 'bridge', 'branch_round', 'source_kind', 'periodic_source',
                'continuity_source','selection_basis',
                'source_run', 'source_continuation_run', 'source_gate', 'source_checkpoint_step', 'source_slot_sha256',
                'historical_source_run', 'historical_prefix_steps',
                'target_gate', 'verified_stage', 'start_only_observation', 'wrist_levels', 'end_validation',
                'garment_entry_levels','garment_entry_states','forearm_motion','white_stripe_progress')


def verify_video(path, count, *, size=SIZE):
    """Inspect decoded presentations, including the first and final frame durations."""
    cmd = ['ffprobe', '-v', 'error', '-threads', '1', '-select_streams', 'v:0',
           '-show_entries', 'stream=width,height,time_base:frame=best_effort_timestamp,duration,pkt_duration',
           '-of', 'json', str(path)]
    info = json.loads(subprocess.check_output(cmd))
    stream, = info['streams']
    if (stream['width'], stream['height']) != size or len(info['frames']) != count:
        raise ValueError(f'{path.name}: expected {size} and {count} decoded frames')
    base = Fraction(stream['time_base'])
    for i, frame in enumerate(info['frames']):
        pts = int(frame['best_effort_timestamp'])
        duration = int(frame.get('duration', frame.get('pkt_duration', 0)))
        if pts * base * FPS != i or duration * base * FPS != 1:
            raise ValueError(f'{path.name}: unexpected timestamp or duration at frame {i}')


def digest(path):
    checksum = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    return {'sha256': checksum.hexdigest(), 'size': path.stat().st_size}


def asset(source, media_dir, run_id, assets):
    meta = digest(source)
    filename = f"{run_id}-{meta['sha256'][:16]}{source.suffix}"
    target = media_dir / filename
    if target.exists():
        if digest(target) != meta:
            raise ValueError(f'Different content for immutable asset {filename}')
    else:
        source.replace(target)
    assets[filename] = meta
    return 'media/' + filename


def encode_gif(source, gif, frames, *, size=SIZE):
    verify_video(source, frames, size=size)
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-i', str(source), '-an']
    with tempfile.TemporaryDirectory(dir=gif.parent) as tmp:
        # Two passes avoid queuing decoded frames while estimating the episode palette.
        palette = Path(tmp) / 'palette.png'
        subprocess.run([*cmd, '-filter_threads', '1', '-vf', 'palettegen=stats_mode=full',
                        '-frames:v', '1', '-threads', '1', str(palette)], check=True)
        subprocess.run([*cmd, '-i', str(palette), '-filter_complex_threads', '1',
                        '-filter_complex', '[0:v][1:v]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle',
                        '-vsync', '0', '-loop', '0', '-final_delay', '5', str(gif)], check=True)
        verify_video(gif, frames, size=size)


def export(source, media_dir, rid, frames, assets, *, size=SIZE):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-i', str(source), '-an']
    with tempfile.TemporaryDirectory(dir=media_dir) as tmp:
        gif, poster = Path(tmp) / 'full.gif', Path(tmp) / 'poster.jpg'
        encode_gif(source, gif, frames, size=size)
        # Display the terminal scene before loading the full animation.
        subprocess.run([*cmd, '-vf', f"select=eq(n\\,{frames - 1}),scale={size[0] // 2}:{size[1] // 2}",
                        '-frames:v', '1', '-threads', '1', '-q:v', '3', str(poster)], check=True)
        return asset(gif, media_dir, rid, assets), asset(poster, media_dir, rid, assets)


ENTRY_LABELS = {'uncertain':'판독 불확실', 'outside':'옷 밖', 'covered_only':'겉천에 가림',
                'fingertips_inside':'손끝이 옷 안', 'wrist_inside':'손목까지 옷 안'}


def garment_entry(row):
    levels, states = {}, {}
    for data in (row, row.get('diagnostic'), row.get('end_validation')):
        if not isinstance(data, dict):
            continue
        observed = data.get('garment_entry_levels') or {}
        labels = data.get('garment_entry_states') or {}
        for side in ('left_wrist', 'right_wrist'):
            level = observed.get(side) if isinstance(observed, dict) else None
            state = labels.get(side) if isinstance(labels, dict) else None
            if type(level) is int and level in (0,1,2):
                levels.setdefault(side, level)
            if isinstance(state, str) and state in ENTRY_LABELS:
                states.setdefault(side, state)
    return levels, states


STRIPE_LABELS = {'unconfirmed':'판독 미확인','unchanged':'밑단 간격 유지','narrowing':'밑단 간격 좁아짐','covered':'노란 밑단이 덮음'}


def white_stripes(review):
    data = review.get('white_stripe_progress') if isinstance(review,dict) else None
    if not isinstance(data,dict):
        return {}
    result = {}
    for side in ('left_wrist', 'right_wrist'):
        item = data.get(side)
        if not isinstance(item,dict):
            continue
        state, ordinal, views = item.get('state'), item.get('ordinal'), item.get('views')
        if (not isinstance(state,str) or state not in STRIPE_LABELS or type(ordinal) is not int or
                ordinal < 0 or not isinstance(views,list)):
            continue
        cameras = list(dict.fromkeys(v for v in views if isinstance(v,str) and
                                     re.fullmatch(r'overview|robot_[01]_(head|wrist)',v)))
        if state != 'unconfirmed' and (ordinal == 0 or len(cameras) < 2):
            continue
        result[side] = dict(state=state, ordinal=ordinal, views=cameras, cumulative=item.get('cumulative') is True)
        if state == 'narrowing' and type(item.get('new_narrowing')) is bool:
            result[side]['new_narrowing'] = item['new_narrowing']
    return result


def stripe_label(item):
    ordinal = item['ordinal']
    name = f'손목부터 {ordinal}번째 흰 줄' if ordinal else '흰 줄'
    suffix = ' (앞선 프레임 대비 누적)' if item['state']=='narrowing' and item['cumulative'] else ''
    label = STRIPE_LABELS[item['state']]
    if item['state']=='narrowing' and item['cumulative'] and item.get('new_narrowing') is False:
        label = '앞선 프레임보다 좁은 간격 유지'
        suffix = ''
    return f"{name} · {label}{suffix}"


def forearm_motion(review):
    if not isinstance(review,dict):
        return None
    evidence = review.get('forearm_evidence')
    if not isinstance(evidence,dict):
        return None
    sides = {}
    for side in ('left_wrist','right_wrist'):
        proof = evidence.get(side)
        if not isinstance(proof,dict):
            continue
        compact = {k:v for k,v in proof.items() if k in ('before_fraction','immediate_fraction','settled_fraction')
                   and type(v) in (int,float) and (-1 == v or 0 <= v <= 1)}
        compact.update({k:v for k,v in proof.items() if k in ('tension_lost','retained_after_settle','opposite_stable','neck_clear','edge_traced_on_limb','both_pads_support','draped_at_wrist')
                        and type(v) is bool})
        if proof.get('edge_kind') in ('sleeve','hem','other_garment_edge','unknown'):
            compact['edge_kind'] = proof['edge_kind']
        if compact:
            sides[side] = compact
    if not sides:
        return None
    times = [review.get(k) for k in ('start_step','action_end_step','settled_step')]
    result = dict(sides=sides)
    if all(type(n) is int and n >= 0 for n in times) and times == sorted(times):
        result['steps'] = times
    if isinstance(review.get('action_purpose'),str):
        result['draw'] = review['action_purpose'] == 'draw_elbowward'
    if review.get('action_side') in ('left_wrist','right_wrist'):
        result['side'] = review['action_side']
    return result


def summary(row, rid):
    last = row.get('step')
    source = row.get('source_transitions', [0, last])
    if (not isinstance(source, list) or len(source) != 2 or
            any(type(n) is not int for n in source) or not 0 <= source[0] <= source[1] or source[1] != last):
        if row.get('qc') is True:
            raise ValueError(f'{rid}: missing or inconsistent transition range')
        first = last = None
    else:
        first, last = source
    start = []
    checkpoint = row.get('start_mode') == 'checkpoint'
    source_methods = {'seed_prefix':'원본 동작 재생', 'snapshot':'저장 슬롯 복원', 'verified_end':'검증된 종료 자세 복원'}
    if checkpoint and row.get('source_kind') == 'recorded_terminal':
        parent = RUN_ID.fullmatch(row.get('source_run') or '')
        basis = '종료 지점 승계' if row.get('continuity_source') else '운영자 지정'
        title = '주기 저장 슬롯' if row.get('periodic_source') else '원본 종료 슬롯'
        start.append((f'{int(parent[1])}번 ' if parent else '') + title + ' · ' + basis)
        if parent and type(row.get('source_checkpoint_step')) is int:
            start.append(f"{parent[0]} · {row['source_checkpoint_step']}전이")
    elif checkpoint and row.get('source_kind') == 'reconstructed_terminal':
        parent = RUN_ID.fullmatch(row.get('source_run') or '')
        title = (f'{int(parent[1])}번 ' if parent else '') + '종료 자세 재현 슬롯'
        start.append(title)
        if parent and type(row.get('source_checkpoint_step')) is int:
            start.append(f"{parent[0]} · 원본 종료 {row['source_checkpoint_step']}전이")
        original = RUN_ID.fullmatch(row.get('historical_source_run') or '')
        if original and type(row.get('historical_prefix_steps')) is int:
            start.append(f"{int(original[1])}번 원본 {row['historical_prefix_steps']}전이 재생")
    elif checkpoint and row.get('source_kind') in source_methods:
        start.append(source_methods[row['source_kind']])
        if row.get('source_run') and type(row.get('source_checkpoint_step')) is int:
            start.append(f"{row['source_run']} · {row['source_checkpoint_step']}전이")
    elif checkpoint:
        start.append('승인된 체크포인트 복원' if row.get('source_run') else '복원 원본 대기')
    elif row.get('reset_verified') is True:
        # Atlas fresh_start.verify_reset accepts a reset only after checking the
        # nearest-table placement and both authored 0.35 coefficients.
        start.append('최근접 테이블 리셋 검증 · 옷–마네킹 마찰 0.35')
    else:
        start.append('리셋 검증 기록 없음')
    if row.get('actual_seed') is not None:
        start.append(f"실제 시드 {row['actual_seed']}")
    method = row.get('method')
    if not checkpoint and type(method) is int:
        start.append(row.get('recipe_summary') or
                     (METHODS[method] if 0 <= method < len(METHODS) else f'실험 방법 {method}'))
    reason = row.get('reason')
    elapsed = None
    if row.get('started_at') and row.get('updated_at'):
        delta = (datetime.fromisoformat(row['updated_at']) -
                 datetime.fromisoformat(row['started_at'])).total_seconds()
        if delta < 0:
            raise ValueError(f'{rid}: closeout predates start')
        elapsed = round(delta)
    score = row.get('score')
    score_valid = not checkpoint and row.get('evaluation_valid') is True and type(score) in (int, float) and math.isfinite(score)
    record = dict(id=rid, start=' · '.join(start), end=REASONS.get(reason, reason or '종료 사유 미기록'),
                  elapsedSeconds=elapsed, first=first, last=last, score=score if score_valid else None,
                  scoreValid=score_valid, success=row.get('dressing_success') if score_valid else None)
    if row.get('group_id') in ('G2', *PAIRED_GROUPS):
        for key in GROUP_FIELDS:
            if key not in ('garment_entry_levels','garment_entry_states','forearm_motion','white_stripe_progress') and row.get(key) is not None:
                record[key] = row[key]
        if isinstance(record.get('end_validation'), dict):
            result = record['end_validation']
            record['end_validation'] = {k: result[k] for k in ('qualified', 'source_gate', 'wrist_levels') if k in result}
        if not record.get('wrist_levels') and isinstance(row.get('diagnostic'), dict) and row['diagnostic'].get('wrist_levels'):
            record['wrist_levels'] = row['diagnostic']['wrist_levels']
        if row.get('group_id') == 'G3' and re.fullmatch(r'G3-[FC]\d+', row.get('display_id', '')):
            record.update(group_id='G2', display_id=f'G2-{int(RUN_ID.fullmatch(rid)[1]):03d}')
    if record.get('group_id') in PAIRED_GROUPS and row.get('branch_round'):
        stripes = white_stripes(row.get('diagnostic')) or white_stripes(row)
        if stripes:
            record['white_stripe_progress'] = stripes
        motion = forearm_motion(row.get('diagnostic')) or forearm_motion(row)
        if motion:
            record['forearm_motion'] = motion
        levels, states = garment_entry(row)
        if levels:
            record['garment_entry_levels'] = levels
        if states:
            record['garment_entry_states'] = states
    slot = terminal.compact(row.get('terminal_slot'), last)
    if slot is not None:
        record['terminal_slot'] = slot
    next_source = terminal.promoted(row)
    if next_source is not None:
        record['end_source_promoted'] = next_source
    observation = row.get('observation')
    if checkpoint and not observation and isinstance(row.get('diagnostic'), dict):
        observation = row['diagnostic'].get('evidence')
    if isinstance(observation, str) and observation.strip():
        record['observation'] = ' '.join(observation.split())
    return record


def validated_summary(row):
    num, rid, attempt = row.get('demo'), row.get('run_id'), row.get('attempt')
    match = RUN_ID.fullmatch(rid) if isinstance(rid, str) else None
    if (type(num) is not int or num < 1 or type(attempt) is not int or attempt < 1 or
            not match or rid != f'atlas-demo{num:04d}-a{attempt:02d}'):
        raise ValueError('Invalid Atlas run ID')
    return summary(row, rid)


def retractable_start(entry):
    """Only a media-free zero-transition placeholder can be corrected from the private ledger."""
    stage = entry.get('verified_stage')
    source_only = entry.get('start_mode') == 'checkpoint' and stage == entry.get('source_gate') and stage != entry.get('target_gate')
    return (entry.get('first') == entry.get('last') == 0 and not entry.get('scoreValid') and
            (not stage or source_only) and
            not any(entry.get(k) for k in ('gif', 'poster', 'mp4', 'frames', 'start_only_observation')))


def video_fields(entry, source, dest, assets):
    rid = entry['id']
    count = entry['last'] - entry['first'] + 1
    size = WIDE_OVERVIEW_SIZE if int(RUN_ID.fullmatch(rid)[1]) >= FIRST_WIDE_OVERVIEW_DEMO else SIZE
    print(f'{rid}: checking and encoding {count} frames', flush=True)
    gif, poster = export(source, dest, rid, count, assets, size=size)
    return dict(gif=gif, mp4=f'/live/runs/{rid}.mp4', width=size[0], height=size[1],
                frames=count, poster=poster)


def ordered_catalog(records, assets):
    groups = defaultdict(list)
    for record in records:
        number = int(RUN_ID.fullmatch(record['id'])[1])
        groups[number].append(record)
    demos = [dict(number=number, attempts=sorted(group,
             key=lambda r: int(r['id'].rsplit('-a', 1)[1]), reverse=True))
             for number, group in sorted(groups.items(), reverse=True)]
    return dict(schema=1, demos=demos, assets=assets)


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False, encoding='utf-8') as tmp:
        json.dump(data, tmp, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    Path(tmp.name).replace(path)


def append_gallery(state_file, media_dir, output, through):
    data = json.loads(state_file.read_bytes())
    if data.get('dataset') != 'PhyRC Dressing Atlas' or not isinstance(data.get('completed'), list):
        raise ValueError('Expected a Dressing Atlas state snapshot')
    if through < 1:
        raise ValueError('--through must be a positive demo number')
    dest = output / 'media'
    dest.mkdir(parents=True, exist_ok=True)
    catalog = output / 'catalog.json'
    # Serialize updates in case two request-driven exports use the same output.
    with (output / '.gallery.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = json.loads(catalog.read_bytes()) if catalog.exists() else {'schema': 1, 'demos': [], 'assets': {}}
        if old.get('schema') != 1:
            raise ValueError('Unsupported previous gallery schema')
        assets = old['assets']
        records = {r['id']: r for d in old['demos'] for r in d['attempts']}
        for row in data['completed']:
            num, rid = row.get('demo'), row.get('run_id')
            if type(num) is not int or num < 1:
                raise ValueError('Invalid demo number')
            if num > through or row.get('status') != 'closed':
                continue
            if not technical_only(row):
                row = {**row, 'terminal_slot': terminal.archive_record(state_file.parent.parent, row)}
            entry = validated_summary(row)
            archived = records.get(rid)
            if technical_only(row):
                if archived and not retractable_start(archived):
                    raise ValueError(f'{rid}: private startup incident conflicts with published physical evidence')
                records.pop(rid, None)
                continue
            if archived and archived.get('gif'):
                if (archived['first'], archived['last']) != (entry['first'], entry['last']):
                    raise ValueError(f'{rid}: archived transition range differs from closeout')
                if entry.get('observation'):
                    archived['observation'] = entry['observation']
                archived.update({k: entry[k] for k in GROUP_FIELDS if k in entry})
                archived.pop('branch_source', None)
                terminal.merge_fields(archived, entry)
                continue
            if row.get('qc') is True:
                source = media_dir / f'{rid}.mp4'
                if not source.is_file():
                    raise FileNotFoundError(f'Missing closed capture {source.name}')
                entry.update(video_fields(entry, source, dest, assets))
            records[rid] = entry
        atomic_json(catalog, ordered_catalog(records.values(), assets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--media-dir', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--through', required=True, type=int)
    args = parser.parse_args()
    append_gallery(args.state, args.media_dir, args.output, args.through)


if __name__ == '__main__':
    main()
