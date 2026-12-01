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
      return {group: 'G3', mode: row.start_mode, id: row.display_id || 'G3', bridge: row.bridge === true, number};
    }
    // These two launches predate the durable G3 metadata in the ledger.
    if (row.group_id === 'G2') return {group: 'G2', mode: 'fresh', id: 'G2', bridge: false, number};
    if (number === 25 || number === 28) {
      return {group: 'G3', mode: 'fresh', id: number === 25 ? 'G3-F001' : 'G3-F002', bridge: true, number};
    }
    if (number > 0 && (number <= 24 || number === 26)) {
      return {group: 'G2', mode: 'fresh', id: 'G2', bridge: false, number};
    }
    return {group: null, mode: null, id: '그룹 확인 중', bridge: false, number};
  }

  function caption(info) {
    if (info.group === 'G2') return 'G2 · 기존 Atlas';
    if (info.bridge) return info.id + ' · 전환 회차 / 새 리셋';
    if (info.mode === 'checkpoint') return info.id + ' · 체크포인트 이어가기';
    if (info.mode === 'fresh') return info.id + ' · 새 리셋';
    return info.id;
  }

  function lineage(row) {
    if (!row.source_continuation_run && !row.source_run) return '검증된 복원 원본 대기';
    return [row.source_continuation_run || row.source_run, Number.isInteger(row.source_checkpoint_step) ? row.source_checkpoint_step + '스텝' : null,
      stages[row.source_gate] || row.source_gate].filter(Boolean).join(' · ');
  }

  function galleryLink(run) {
    const match = /^atlas-demo(\d{4,})-a(\d{2,})$/.exec(run || '');
    return match ? '/gallery/#' + run : null;
  }

  return {identify, caption, lineage, galleryLink, stages};
})();
