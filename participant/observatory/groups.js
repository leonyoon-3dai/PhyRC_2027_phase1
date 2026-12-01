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
    if (row.group_id === 'G3') {
      return {group: 'G3', mode: row.start_mode, id: row.display_id || 'G3', number};
    }
    if (row.group_id === 'G2' || (number > 0 && (number <= 24 || number === 26))) {
      return {group: 'G2', mode: 'fresh', id: 'G2', number};
    }
    if (Number.isInteger(number) && number >= 25) {
      const fresh = number % 2 === 1;
      const ordinal = fresh ? (number - 25) / 2 + 1 : (number - 28) / 2 + 1;
      return {group: 'G3', mode: fresh ? 'fresh' : 'checkpoint',
        id: 'G3-' + (fresh ? 'F' : 'C') + String(ordinal).padStart(3, '0'), number};
    }
    return {group: null, mode: null, id: '그룹 확인 중', number};
  }

  function caption(info) {
    if (info.group === 'G2') return 'G2 · 기존 Atlas';
    if (info.mode === 'checkpoint') return info.id + ' · 체크포인트 이어가기';
    if (info.mode === 'fresh') return info.id + ' · 새 리셋';
    return info.id;
  }

  function lineage(row) {
    if (!row.source_continuation_run && !row.source_run) return '검증된 출발 자세 선택 중';
    return [row.source_continuation_run || row.source_run, Number.isInteger(row.source_checkpoint_step) ? row.source_checkpoint_step + '스텝' : null,
      stages[row.source_gate] || row.source_gate].filter(Boolean).join(' · ');
  }

  function target(row) {
    if (row.target_gate === 'one_wrist' && row.start_mode === 'checkpoint') return '왼손목 소매 통과';
    return stages[row.target_gate] || row.target_gate || '';
  }

  function galleryLink(run) {
    if (run === '20261123T032900Z-astra62-autonomous') return '/pilot45/?demo=2#videos';
    const match = /^atlas-demo(\d{4,})-a(\d{2,})$/.exec(run || '');
    return match ? '/gallery/#' + run : null;
  }

  return {identify, caption, lineage, galleryLink, target, stages};
})();
