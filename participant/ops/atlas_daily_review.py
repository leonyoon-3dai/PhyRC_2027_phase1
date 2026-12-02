"""Update a dated Korean review from local Atlas supervisor and validation receipts."""
import argparse
from datetime import date, datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from participant.ops.atlas_gallery import ENTRY_LABELS, METHODS, REASONS, RUN_ID, forearm_motion, garment_entry, stripe_label, white_stripes
from participant.ops import atlas_terminal_record as terminal
from participant.ops import atlas_draw_counts as draw_counts
from participant.ops.atlas_groups import PAIRED_GROUPS, PILOT2_RUN, identify, technical_only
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
    'full_dressing_visual': '최종 착의 영상 확인',
}
VERDICTS = {'retained': '유지', 'uncertain': '불확실', 'lost': '이탈'}
SCORES = {
    'pickup': ('픽업',5), 'first_sleeve': ('첫 소매',5), 'opposite_shoulder': ('반대 어깨',5),
    'second_sleeve': ('둘째 소매',5), 'left_upper_arm': ('왼 위팔',5), 'right_upper_arm': ('오른 위팔',5),
    'neck': ('목',10), 'front_orientation': ('정면',10),
}
HEADER = ('| 그룹 · 원본 ID · 레인 | 시작 / 종료 KST | 동작 모델 · 추론 강도 | 방법 · 종료 목표 | 출발 자세 | 신규 전이 | 최고 정착 단계 | '
          '최근 시험 · 복구 | 종료 사유 | 전수 QC · 공식 평가 | 종료 물리 슬롯 · 후속 출발점 |')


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
        return '종료 전', None, None
    episodes = report.get('episodes', [])
    valid_qc = (row.get('qc') is True and report.get('quality_passed') is True and
                type(steps) is int and steps > 0 and
                steps == report.get('validated_transitions') == report.get('total_transitions') == row.get('step'))
    if not valid_qc:
        return '전수 QC 미확인', None, None
    evaluation = episodes[0].get('evaluation', {}) if len(episodes) == 1 else {}
    score = evaluation.get('raw_points')
    if not (row.get('evaluation_valid') is True and evaluation.get('valid') is True and
            type(score) in (int,float) and 0 <= score <= 50 and score == row.get('score') and
            start.startswith('0전이') and row.get('reset_verified') is True):
        return 'QC 통과 · 공식 결과 미확인', steps, None
    success = evaluation.get('dressing_success')
    label = {True:'착의 성공', False:'착의 미달'}.get(success, '성공 판정 미확인')
    scored = official.get('result', {})
    breakdown = scored.get('breakdown') or {}
    items = '항목별 미확인'
    if (official.get('valid') is True and scored.get('raw_points') == score and
            all(type(breakdown.get(k)) in (int,float) and 0 <= breakdown[k] <= maximum
                for k,(_,maximum) in SCORES.items()) and sum(breakdown[k] for k in SCORES) == score):
        items = ', '.join(f'{name} {breakdown[k]:g}' for k,(name,_) in SCORES.items())
    return f'QC 통과 · {score:g}/50 · {label} ({items})', steps, score


def identity(row):
    rid = row['run_id']
    lane = {'left':'왼쪽','right':'오른쪽'}[row['lane']]
    display = identify({**row,'demo':int(RUN_ID.fullmatch(rid)[1])})['display_id']
    return f'{display} · {rid} · {lane}'


def period_label(row):
    period = kst(row['started_at']).strftime('%H:%M:%S')
    if row['status'] == 'closed':
        ended = kst(row['updated_at'])
        period += ' / ' + ended.strftime('%H:%M:%S' if ended.date() == kst(row['started_at']).date() else '%m/%d %H:%M:%S')
    return period


def actor_label(model, effort, requests):
    actor = '실행 기록 대기'
    if isinstance(model,str) and re.fullmatch(r'gpt-[a-z0-9.\-]+',model) and effort in (
            'low','medium','high','xhigh','max','ultra'):
        actor = f'{model} · {effort}'
        if type(requests) is int and requests >= 0:
            actor += f' · 요청 {requests}회'
    return actor


def earned_parent(out, report):
    """Find the immediate continuation in the hash-pinned source validation."""
    path = Path(report.get('parent_report') or '.')
    if (path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'atlas-practice'
            or path.name != 'report.json' or not (out/path).is_file()):
        return None
    source_bytes = (out/path).read_bytes()
    if hashlib.sha256(source_bytes).hexdigest() != report.get('parent_report_sha256'):
        return None
    source = json.loads(source_bytes)
    training = Path(source.get('parent_training_report') or '.')
    if (source.get('status') != 'validated' or len(training.parts) != 3 or training.parts[0] != 'atlas-continuations'
            or not RUN_ID.fullmatch(training.parts[1]) or training.name != 'report.json' or not (out/training).is_file()):
        return None
    data = (out/training).read_bytes()
    if hashlib.sha256(data).hexdigest() != source.get('parent_training_sha256'):
        return None
    parent = json.loads(data)
    if parent.get('status') != 'retained' or parent.get('capture_qc') is not True:
        return None
    step = parent.get('acknowledged_steps')
    trial = training.parts[1]
    if type(step) is not int or step <= 0:
        return None
    return f"{trial} {step}전이"


def terminal_label(out, row):
    if row.get('status') != 'closed':
        return '시연 종료 대기'
    try:
        slot = terminal.archive_record(out, row)
    except (OSError, ValueError, TypeError, KeyError):
        slot = None
    summary = '저장 기록 미확인'
    if slot:
        summary = (f"{slot['step']}전이 저장 · SHA-256 `{slot['sha256']}`" if slot['saved']
                   else f"{slot['step']}전이 미저장 확인")
    registered = terminal.promoted(row)
    if registered is not None:
        summary += ' · 후속 출발점 ' + ('등록' if registered else '미등록')
    return summary


def continuation_row(out, row):
    folder = out/'atlas-continuations'/row['run_id']
    report = read(folder/'report.json')
    live = read(folder/'state.json')
    activity = live.get('activity')
    parent = report.get('source_run') or row.get('source_run')
    gate = report.get('source_gate') or row.get('source_gate')
    checkpoint = report.get('checkpoint_step',row.get('source_checkpoint_step'))
    start = '부모 자세 확인 대기'
    kind = row.get('source_kind')
    if (isinstance(parent,str) and (RUN_ID.fullmatch(parent) or parent == PILOT2_RUN)
            and type(checkpoint) is int):
        name = 'G1 Pilot 2' if parent == PILOT2_RUN else parent
        route = {'seed_prefix':'원본 동작 재생', 'snapshot':'원본 슬롯 복원',
                 'verified_end':'검증된 종료 자세 복원'}.get(kind, GATES.get(gate,'원본 자세'))
        if kind == 'recorded_terminal' and RUN_ID.fullmatch(parent):
            basis = '종료 지점 승계' if row.get('continuity_source') else '운영자 지정'
            route = f'{int(RUN_ID.fullmatch(parent)[1])}번 원본 종료 슬롯 · {basis}'
        if kind == 'reconstructed_terminal' and RUN_ID.fullmatch(parent):
            route = f'{int(RUN_ID.fullmatch(parent)[1])}번 종료 자세 재현 슬롯'
        start = f'{name} · {route} · 부모 {checkpoint}전이'
        if kind == 'reconstructed_terminal':
            origin = RUN_ID.fullmatch(row.get('historical_source_run') or '')
            if origin and type(row.get('historical_prefix_steps')) is int:
                start += f" · {int(origin[1])}번 원본 {row['historical_prefix_steps']}전이 재생"
        if kind == 'seed_prefix':
            prefix = read(folder/'prefix-progress.json').get('step',live.get('prefix_step'))
            if type(prefix) is int and 0 <= prefix <= checkpoint:
                start += f' · 재생 {prefix}/{checkpoint}'
        original = row.get('original_checkpoint_step')
        neutral = row.get('neutral_conditioning_steps')
        if type(original) is int and type(neutral) is int:
            start = f'{name} · {GATES[gate]} · 원본 {original}전이 → 중립 {neutral}전이 후 저장'
        start += ' · 신규 0스텝 화면 ' + ('확인' if (folder/'frames/000000.jpg').is_file() else '대기')
        contact = (report.get('source_check') or {}).get('verdict')
        if contact in VERDICTS:
            start += ' · 복원 접촉 ' + VERDICTS[contact]
        immediate = earned_parent(out,report)
        if immediate:
            start += ' · 직전 정착 ' + immediate
    target = GATES.get(report.get('target') or row.get('target_gate'), '확인 대기')
    steps = report.get('acknowledged_steps')
    actor = actor_label(report.get('model'),report.get('effort'),report.get('decision_count'))
    review = report.get('last_review') or {}
    verdict = VERDICTS.get(review.get('verdict'))
    checked = continuation_steps(row,report,read(folder/'rollout/validation.json'))
    retained = target if report.get('status') == 'retained' and verdict == '유지' and checked else '확인 전'
    statuses = {'lost':'접촉 이탈', 'uncertain':'정착 불확실', 'retained':'다음 단계 정착',
                'progressed':'부분 진전 검증',
                'unconfirmed_end':'종료 자세 재현 미확인',
                'budget_exhausted':'연습 한도 도달','visual_plateau':'여러 당김에서 정체·안전한 대안 없음',
                'stopped_by_window':'수집 종료 요청','error':'기술 중단'}
    state = statuses.get(report.get('status'),'기타 종료' if row['status'] == 'closed' else '복원·수집 중')
    if report.get('closure_reason')=='independent_no_safe_path' and report.get('status')=='uncertain':
        state='독립 판독에서 지지 이탈 또는 위험 확인'
    if row['status']!='closed' and activity in ('waiting_plan_review','plan_reassessment'):
        state='현재 자세 유지 · 다음 당김 독립 판독'
    if row['status'] != 'closed' and activity == 'waiting_resources':
        state = '실행 자원 대기'
    method_id = report.get('method') or row.get('continuation_method') or ''
    method = {'left_sleeve_reveal_from_hands':'왼손 소매의 두 가장자리 드러내기',
              'left_sleeve_below_fingertips':'왼손 끝 아래에서 소매 맞추기',
              'left_sleeve_slack_regrasp':'왼손 소매에 여유를 주고 다시 파지',
              'anchor_left_present_right':'왼손목 유지 후 오른손 진입',
              'oblique_right_cuff':'오른손 소매 사선 접근', 'right_edge_regrasp':'오른쪽 소매 다시 파지',
              'unmask_second_lip':'가려진 소매 반대쪽 가장자리 확인', 'opposite_visible_cuff':'반대 손의 보이는 소매 진입',
              'supported_progress':'지지를 유지하며 다음 단계 진행', 'oblique_recovery':'사선 시야에서 다시 접촉'}.get(
                  method_id.partition('--retry-')[0],'체크포인트 복원')
    if row.get('branch_round'):
        method = f"좌우 비교 {row['branch_round']}라운드"
        levels = (report.get('end_validation') or {}).get('wrist_levels') or review.get('wrist_levels') or report.get('start_levels') or {}
        names = {0:'미확인',1:'소매 끝 접촉',2:'손끝 진입',3:'손목 정착'}
        sides = [label + ' ' + names[levels[key]] for key,label in (('left_wrist','왼쪽'),('right_wrist','오른쪽'))
                 if isinstance(levels,dict) and levels.get(key) in names]
        if sides:
            verdict = ' · '.join(sides)
        entry, states = garment_entry({**row, 'diagnostic': review or row.get('diagnostic'),
                                       'end_validation': report.get('end_validation') or row.get('end_validation')})
        labels = {0:'진입 미확인',1:'손끝이 옷 안',2:'손목까지 옷 안'}
        observed = [name + ' ' + ENTRY_LABELS.get(states.get(side), labels.get(entry.get(side),'판독 불확실'))
                    for side,name in (('left_wrist','왼쪽'),('right_wrist','오른쪽')) if side in entry or side in states]
        if observed:
            verdict = ' / '.join(v for v in ('소매 · '+verdict if verdict else '', '옷 진입 · '+' · '.join(observed)) if v)
        motion = forearm_motion(review) or forearm_motion(row.get('diagnostic'))
        stripes=white_stripes(review) or white_stripes(row.get('diagnostic'))
        if motion or stripes:
            motion=motion or {}
            arms=[]
            for side,label in (('left_wrist','착용자 왼팔'),('right_wrist','착용자 오른팔')):
                detail=motion.get('sides',{}).get(side)
                stripe = stripe_label(stripes[side]) if side in stripes else ''
                if detail:
                    values=[detail.get(k,-1) for k in ('before_fraction','immediate_fraction','settled_fraction')]
                    if 'steps' not in motion:
                        values=values[-1:]
                    positions=('경계 추적 미확인' if detail.get('edge_traced_on_limb') is False else
                               '→'.join(f'{v:.0%}' if v>=0 else '미확인' for v in values))
                    parts=[positions,'장력 이탈' if detail.get('tension_lost') else '',stripe]
                    arms.append(label+' '+' · '.join(v for v in parts if v))
                elif stripe:
                    arms.append(label+' '+stripe)
            phase='당김 전→직후→정착' if motion.get('draw') else '동작 전→직후→정착' if 'steps' in motion else '기준 자세'
            verdict=' / '.join(v for v in (verdict,phase+' · '+' · '.join(arms)) if v)
    qc = ('QC 통과' if checked is not None else ('전수 QC 미확인' if row['status']=='closed' else '종료 전'))
    step_label = str(steps) if type(steps) is int and steps >= 0 else '대기'
    draw = draw_counts.for_run(out, {**row,'step':steps})
    if draw is not None:
        window = str(draw[draw_counts.WINDOW])
        if draw_counts.MINIMUM in draw:
            window += f" / 최소 {draw[draw_counts.MINIMUM]}"
        step_label = (f"전체 {steps} · 당김 구간 {window} "
                      f"(동작 {draw[draw_counts.ACTIVE]} + 중립 정착 {draw[draw_counts.NEUTRAL]})")
    cells = [identity(row),period_label(row),actor,method + ' · 목표 ' + target,start,
             step_label,retained,verdict or '시험 대기',
             state,qc + ' · 공식 채점 제외',terminal_label(out, row)]
    return '| ' + ' | '.join(cells) + ' |', checked, None


def continuation_steps(row, report, qc):
    if row['status'] != 'closed':
        return None
    n = report.get('acknowledged_steps')
    if (row.get('qc') is True and report.get('capture_qc') is True and report.get('finished_utc')
            and qc.get('quality_passed') is True and type(n) is int and n>0
            and n==row.get('step')==qc.get('validated_transitions')==qc.get('total_transitions')):
        return n
    return None


def evidence_row(out, row):
    rid = row['run_id']
    if not RUN_ID.fullmatch(rid) or row['lane'] not in ('left','right'):
        raise ValueError('Invalid campaign run or lane')
    if row.get('start_mode') == 'checkpoint':
        return continuation_row(out,row)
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
    actor = actor_label(attempt.get('model'), attempt.get('reasoning_effort'), attempt.get('actor_calls_attempted'))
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
    result, checked, score = result_label(row, report, official, steps, start)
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
        if experiment.get('fresh_variation') in HYPOTHESES:
            plan = '새 테이블 · ' + HYPOTHESES[experiment['fresh_variation']][1]
    goal = {'elbows':'양 팔꿈치 정착', 'full_dressing':'최종 착의'}.get(row.get('goal'))
    if row.get('bridge') is True:
        plan += ' · 전환 회차 새 테이블'
    if goal:
        plan += f' · 목표 {goal}'
    cells = [identity(row), period_label(row), actor, plan, start, str(steps) if steps is not None else '대기',
             retained[-1] if retained else '확인 전', ' · '.join(evidence) or '시험 대기',
             reason, result, terminal_label(out, row)]
    return '| ' + ' | '.join(cells) + ' |', checked, score


def table_row(out,row):
    return evidence_row(out,row)[0]


def refresh(root, day):
    out = root/'output'
    page = root/'docs/active'/f'{day:%Y%m%d}-atlas-review.ko.md'
    with (out/'atlas-clean-server'/'daily-review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ledger = read(out/'atlas/campaign.json')
        if 'completed' not in ledger or 'lanes' not in ledger:
            return
        rows = {r['run_id']:r for r in [*ledger['lanes'], *ledger['completed']]
                if r.get('started_at') and kst(r['started_at']).date() == day and not technical_only(r)}
        original = page.read_text()
        if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
            raise ValueError('The review must contain one ordered pair of run markers')
        if rows:
            generated = [HEADER, '|' + '---|' * (HEADER.count('|') - 1)]
            groups = {}
            for r in sorted(rows.values(), key=lambda r: r['started_at']):
                rendered, steps, score = evidence_row(out,r)
                generated.append(rendered)
                demo = int(RUN_ID.fullmatch(r['run_id'])[1])
                group = identify({**r,'demo':demo})['group_id']
                name = group + (' 왼쪽' if r['lane']=='left' else ' 오른쪽') if group in PAIRED_GROUPS else 'G2'
                continuation = r.get('start_mode') == 'checkpoint'
                name = name + (' 복원' if continuation else ' 새 테이블') if group == 'G2' else name
                groups.setdefault((name,continuation), []).append((r['run_id'],steps,score))
            generated.append('')
            for (name,continuation), records in sorted(groups.items()):
                closed_steps = [n for _,n,_ in records if n is not None]
                scores = [v for _,_,v in records if v is not None]
                starts = f'시작 {len(records)}회'
                if continuation:
                    folders = [out/'atlas-continuations'/rid/'frames' for rid,_,_ in records]
                    observed = sum((f/'000000.jpg').is_file() for f in folders)
                    moved = sum((f/'000001.jpg').is_file() for f in folders)
                    starts = f'신규 첫 화면 {observed}회 · 신규 전이 실행 {moved}회'
                line = f'{name} {starts} · 전수 QC 확인 {len(closed_steps)}회 · 검증된 신규 전이 {sum(closed_steps)}'
                if scores:
                    line += f' · 유효 평가 {len(scores)}회 평균 {sum(scores)/len(scores):.2f}/50'
                generated.append(line + (' · 공식 채점 제외' if continuation else '') + '.')
                generated.append('')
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
