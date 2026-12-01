'use strict';

const AtlasGroups = (() => {
  const stages = {
    approach: '접근', at_table: '테이블 도달', jaw_at_rim: '집게·가장자리 정렬',
    first_supported_grasp: '첫 파지', two_supported_grasps: '양측 파지', opening_lifted: '입구 들기',
    carried_to_hands: '손 앞 이동', one_wrist: '한 손목', both_wrists: '양 손목',
    one_elbow: '한 팔꿈치', both_elbows: '양 팔꿈치', collar_at_crown: '목둘레·정수리 정렬',
    neck_through: '목 통과', one_shoulder: '한 어깨', both_shoulders: '양 어깨', full_dressing: '최종 착의',
  };

  function identify(row) {
    const match = /^atlas-demo(\d{4,})-a(\d{2,})$/.exec(row.run_id || row.id || '');
    const number = match ? Number(match[1]) : row.demo;
    const pair = /^G3-(\d{3,})-([LR])$/.exec(row.display_id || '');
    if (row.group_id === 'G3' && pair)
      return {group:'G3', id:row.display_id, mode:row.start_mode, lane:pair[2] === 'L' ? 'left' : 'right', round:Number(pair[1]), number};
    if (Number.isInteger(number) && number > 0)
      return {group:'G2', mode:row.start_mode || 'fresh', id:'G2-' + String(number).padStart(3, '0'), number};
    return {group: null, mode: null, id: '그룹 확인 중', number};
  }

  function caption(info) {
    if (info.group === 'G2') return info.id + ' · 기존 Atlas';
    if (info.group === 'G3') return info.id + ' · '+(info.lane === 'left' ? '왼쪽' : '오른쪽')+' 시연';
    return info.id;
  }

  function hasSource(row) {
    return identify(row).group === 'G3' || row.start_mode === 'checkpoint' || Boolean(row.source_run);
  }

  function lineage(row) {
    if (!row.source_continuation_run && !row.source_run) return '검증된 출발 자세 선택 중';
    const route = {seed_prefix:'원본 동작 재생', snapshot:'저장 슬롯 복원', verified_end:'검증된 종료 자세 복원'}[row.source_kind];
    return [route, row.source_continuation_run || row.source_run, Number.isInteger(row.source_checkpoint_step) ? row.source_checkpoint_step + '스텝' : null,
      stages[row.source_gate] || row.source_gate].filter(Boolean).join(' · ');
  }

  function target(row) {
    if (row.target_gate === 'one_wrist' && hasSource(row)) return identify(row).group === 'G3' ? '한 손목 소매 통과' : '왼손목 소매 통과';
    return stages[row.target_gate] || row.target_gate || '';
  }

  function wrists(row) {
    const levels = row.end_validation?.wrist_levels || row.wrist_levels || row.diagnostic?.wrist_levels || {};
    const names = ['미확인','실제 소매 끝 접촉','손끝 진입','손목 정착'];
    return [['left_wrist','왼쪽'],['right_wrist','오른쪽']].filter(([k])=>Number.isInteger(levels[k]) && names[levels[k]])
      .map(([k,label])=>label+' '+names[levels[k]]).join(' · ');
  }

  function galleryLink(run) {
    if (run === '20261123T032900Z-astra62-autonomous') return '/pilot45/?demo=2#videos';
    const match = /^atlas-demo(\d{4,})-a(\d{2,})$/.exec(run || '');
    return match ? '/gallery/#' + run : null;
  }

  return {identify, caption, hasSource, lineage, galleryLink, target, wrists, stages};
})();
