"""Update a dated Korean review from local Atlas supervisor and validation receipts."""
import argparse
from datetime import date, datetime
import fcntl
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from participant.ops.atlas_gallery import METHODS, REASONS, RUN_ID
from participant.ops.atlas_recipes import HYPOTHESES, assignment_label

ROOT = Path(__file__).resolve().parents[2]
KST = ZoneInfo('Asia/Seoul')
START, END = '<!-- runs-start -->', '<!-- runs-end -->'
GATES = {
    'first_supported_grasp': '첫 파지', 'two_supported_grasps': '양측 파지',
    'opening_lifted': '입구 유지', 'carried_to_hands': '손 앞 운반',
    'one_wrist': '한 손목', 'both_wrists': '양 손목', 'one_elbow': '한 팔꿈치',
    'both_elbows': '양 팔꿈치', 'collar_at_crown': '정수리에 목둘레 정렬',
    'neck_through': '목 통과', 'one_shoulder': '한 어깨', 'both_shoulders': '양 어깨',
}
VERDICTS = {'retained': '유지', 'uncertain': '불확실', 'lost': '이탈'}
SCORES = {
    'pickup': ('픽업',5), 'first_sleeve': ('첫 소매',5), 'opposite_shoulder': ('반대 어깨',5),
    'second_sleeve': ('둘째 소매',5), 'left_upper_arm': ('왼 위팔',5), 'right_upper_arm': ('오른 위팔',5),
    'neck': ('목',10), 'front_orientation': ('정면',10),
}
HEADER = ('| 시연 · 레인 | 시작 / 종료 KST | 동작 모델 · 추론 강도 | 방법 · 종료 목표 | 리셋 증거 | 전이 | 최고 정착 단계 | '
          '최근 시험 · 복구 | 종료 사유 | 전수 QC · 공식 평가 |')


def read(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def kst(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError('Missing UTC offset in the campaign ledger')
    return instant.astimezone(KST)


def reset_label(reset):
    if reset.get('verified_after_reset') is not True:
        return '확인 대기'
    if (reset.get('profile') != 'fresh-nearest-table-cp2' or reset.get('start_step') != 0 or
            reset.get('table_index') != 2 or reset.get('shirt_manikin_friction') != 0.35 or
            type(reset.get('episode_seed')) is not int):
        return '공통 조건 불일치'
    return f"0전이 · 테이블 2 · 마찰 0.35 · 시드 {reset['episode_seed']}"


def result_label(row, report, official, steps, start):
    if row['status'] != 'closed':
        return '종료 전'
    episodes = report.get('episodes', [])
    valid_qc = (row.get('qc') is True and report.get('quality_passed') is True and
                type(steps) is int and steps > 0 and
                steps == report.get('validated_transitions') == report.get('total_transitions') == row.get('step'))
    if not valid_qc:
        return '전수 QC 미확인'
    evaluation = episodes[0].get('evaluation', {}) if len(episodes) == 1 else {}
    score = evaluation.get('raw_points')
    if not (row.get('evaluation_valid') is True and evaluation.get('valid') is True and
            type(score) in (int,float) and 0 <= score <= 50 and score == row.get('score') and
            start.startswith('0전이') and row.get('reset_verified') is True):
        return 'QC 통과 · 공식 결과 미확인'
    success = evaluation.get('dressing_success')
    label = {True:'착의 성공', False:'착의 미달'}.get(success, '성공 판정 미확인')
    scored = official.get('result', {})
    breakdown = scored.get('breakdown') or {}
    items = '항목별 미확인'
    if (official.get('valid') is True and scored.get('raw_points') == score and
            all(type(breakdown.get(k)) in (int,float) and 0 <= breakdown[k] <= maximum
                for k,(_,maximum) in SCORES.items()) and sum(breakdown[k] for k in SCORES) == score):
        items = ', '.join(f'{name} {breakdown[k]:g}' for k,(name,_) in SCORES.items())
    return f'QC 통과 · {score:g}/50 · {label} ({items})'


def table_row(out, row):
    rid = row['run_id']
    if not RUN_ID.fullmatch(rid) or row['lane'] not in ('left','right'):
        raise ValueError('Invalid campaign run or lane')
    trace = out/'operator-traces'/rid
    attempt = read(trace/'attempt.json')
    if attempt and attempt.get('run_id') != rid:
        raise ValueError(f'Attempt identity mismatch for {rid}')
    capture = out/'collections'/rid
    reset = read(capture/'run_metadata.json').get('collection_start', {})
    start = reset_label(reset)
    first_frame = (trace/'segment-frames/000000.jpg').is_file()
    if start.startswith('0전이'):
        start += ' · 첫 화면 ' + ('확인' if first_frame else '대기')
    model, effort = attempt.get('model'), attempt.get('reasoning_effort')
    actor = '실행 기록 대기'
    if isinstance(model,str) and re.fullmatch(r'gpt-[a-z0-9.\-]+',model) and effort in (
            'low','medium','high','xhigh','max','ultra'):
        actor = f'{model} · {effort}'
        requests = attempt.get('actor_calls_attempted')
        if type(requests) is int and requests >= 0:
            actor += f' · 요청 {requests}회'
    steps = attempt.get('simulation_steps')
    if steps is not None and (type(steps) is not int or steps < 0):
        raise ValueError(f'Invalid transition count for {rid}')
    marks = attempt.get('atlas_verified_landmarks', {})
    retained = [f'{name} ({marks[gate]})' for gate,name in GATES.items()
                if type(marks.get(gate)) is int and steps is not None and 0 <= marks[gate] <= steps]
    probe = attempt.get('atlas_diagnostic') or {}
    evidence = []
    if probe.get('gate') in GATES and probe.get('verdict') in VERDICTS:
        evidence.append(f"{GATES[probe['gate']]} {VERDICTS[probe['verdict']]}")
    recovery = (attempt.get('atlas_progress') or {}).get('recovery') or {}
    if recovery.get('active') and type(recovery.get('round')) is int:
        evidence.append(f"복구 {recovery['round']}차")
    closed = row['status'] == 'closed'
    report = read(capture/'validation.json') if closed else {}
    official = read(capture/'evaluation_summary.json').get('report', {}) if closed else {}
    result = result_label(row, report, official, steps, start)
    if closed:
        reason = REASONS.get(row.get('reason'), '기타 종료')
    elif row['status'] == 'validating':
        reason = '종료 검증 중'
    elif not reset or not first_frame:
        reason = '시작 증거 대기'
    else:
        reason = '수집 중' if steps else '첫 동작 대기'
    if row.get('reason') in ('full_score','bilateral_elbow_visual') and '/50' not in result:
        reason = '목표 종료 신호 · 검증 대기'
    method = row.get('method')
    plan = METHODS[method] if type(method) is int and 0 <= method < len(METHODS) else '미기록'
    plan = plan.removeprefix('같은 시드 ')
    experiment = row.get('experiment') or {}
    factor = experiment.get('hypothesis_id')
    if method in (9,10) and (factor in HYPOTHESES or experiment.get('role') == 'collection'):
        arm = experiment.get('arm') or ('baseline' if method == 9 else 'candidate')
        plan = assignment_label(experiment.get('role'), arm, factor, experiment.get('first_transport_max_steps'))
    goal = {'elbows':'양 팔꿈치 정착', 'full_dressing':'최종 착의'}.get(row.get('goal'))
    if goal:
        plan += f' · 목표 {goal}'
    lane = {'left':'왼쪽','right':'오른쪽'}[row['lane']]
    period = kst(row['started_at']).strftime('%H:%M:%S')
    if closed:
        ended = kst(row['updated_at'])
        period += ' / ' + ended.strftime('%H:%M:%S' if ended.date() == kst(row['started_at']).date() else '%m/%d %H:%M:%S')
    cells = [f'{rid} · {lane}', period, actor, plan, start, str(steps) if steps is not None else '대기',
             retained[-1] if retained else '확인 전', ' · '.join(evidence) or '시험 대기',
             reason, result]
    return '| ' + ' | '.join(cells) + ' |'


def refresh(root, day):
    out = root/'output'
    page = root/'docs/active'/f'{day:%Y%m%d}-atlas-review.ko.md'
    with (out/'atlas-clean-server'/'daily-review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ledger = read(out/'atlas/campaign.json')
        if 'completed' not in ledger or 'lanes' not in ledger:
            return
        rows = {r['run_id']:r for r in [*ledger['lanes'], *ledger['completed']]
                if r.get('started_at') and kst(r['started_at']).date() == day}
        original = page.read_text()
        if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
            raise ValueError('The review must contain one ordered pair of run markers')
        if rows:
            generated = [HEADER, '|' + '---|' * (HEADER.count('|') - 1)]
            generated.extend(table_row(out,r) for r in sorted(rows.values(), key=lambda r: r['started_at']))
        else:
            generated = ['이 날짜에 시작 시각이 기록된 새 시연은 아직 없습니다.']
        body = original.split(START)[0] + START + '\n\n' + '\n'.join(generated) + '\n\n' + END + original.split(END)[1]
        if body == original:
            return
        with NamedTemporaryFile('w', dir=page.parent, delete=False) as tmp:
            tmp.write(body)
            os.fchmod(tmp.fileno(), page.stat().st_mode & 0o777)
        try:
            if page.read_text() != original:
                raise RuntimeError('Review was edited during refresh. Retry with the current text.')
            os.replace(tmp.name, page)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('date', type=date.fromisoformat, help='Campaign launch date in Korea, YYYY-MM-DD')
    refresh(ROOT, parser.parse_args().date)
