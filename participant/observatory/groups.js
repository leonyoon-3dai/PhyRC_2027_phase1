'use strict';

const AtlasGroups = (() => {
  const stages = {
    approach: '접근', at_table: '테이블 도달', jaw_at_rim: '집게·가장자리 정렬',
    first_supported_grasp: '첫 파지', two_supported_grasps: '양측 파지', opening_lifted: '입구 들기',
    carried_to_hands: '손 앞 이동', one_wrist: '한 손목', both_wrists: '양 손목',
    one_elbow: '한 팔꿈치', both_elbows: '양 팔꿈치', collar_at_crown: '목둘레·정수리 정렬',
    neck_through: '목 통과', one_shoulder: '한 어깨', both_shoulders: '양 어깨',
    full_dressing: '최종 착의', full_dressing_visual: '최종 착의',
  };

  function identify(row) {
    const match = /^atlas-demo(\d{4,})-a(\d{2,})$/.exec(row.run_id || row.id || '');
    const number = match ? Number(match[1]) : row.demo;
    const pair = /^(G[3-5])-(\d{3,})-([LR])$/.exec(row.display_id || '');
    if (pair && row.group_id === pair[1])
      return {group:pair[1], id:row.display_id, mode:row.start_mode, lane:pair[3] === 'L' ? 'left' : 'right', round:Number(pair[2]), number};
    if (Number.isInteger(number) && number > 0)
      return {group:'G2', mode:row.start_mode || 'fresh', id:'G2-' + String(number).padStart(3, '0'), number};
    return {group: null, mode: null, id: '그룹 확인 중', number};
  }

  function isPaired(info) {
    return /^G[3-5]$/.test(info.group);
  }

  function caption(info) {
    if (info.group === 'G2') return info.id + ' · 기존 Atlas';
    if (isPaired(info)) return info.id + ' · '+(info.lane === 'left' ? '왼쪽' : '오른쪽')+' 시연';
    return info.id;
  }

  function hasSource(row) {
    return isPaired(identify(row)) || row.start_mode === 'checkpoint' || Boolean(row.source_run);
  }

  function lineage(row) {
    if (!row.source_continuation_run && !row.source_run) return '검증된 출발 자세 선택 중';
    if (row.source_kind === 'recorded_terminal') {
      const match = /^atlas-demo(\d+)-a\d+$/.exec(row.source_run || '');
      const title = (match ? Number(match[1])+'번 ' : '') + (row.periodic_source ? '주기 저장 슬롯' : '원본 종료 슬롯');
      const step = row.source_display_step ?? row.source_checkpoint_step;
      return [title,Number.isSafeInteger(step) ? step+'전이' : null,'운영자 지정'].filter(Boolean).join(' · ');
    }
    if (row.source_kind === 'reconstructed_terminal') {
      const parent = /^atlas-demo(\d+)-a\d+$/.exec(row.source_run || '');
      const title = (parent ? Number(parent[1]) + '번 ' : '') + '종료 자세 재현 슬롯';
      const original = /^atlas-demo(\d+)-a\d+$/.exec(row.historical_source_run || '');
      const prefix = original && Number.isSafeInteger(row.historical_prefix_steps)
        ? Number(original[1])+'번 원본 '+row.historical_prefix_steps+'전이 재생' : null;
      return [title,Number.isInteger(row.source_checkpoint_step) ? '원본 종료 '+row.source_checkpoint_step+'전이' : null,prefix].filter(Boolean).join(' · ');
    }
    const route = {seed_prefix:'원본 동작 재생', snapshot:'저장 슬롯 복원', verified_end:'검증된 종료 자세 복원'}[row.source_kind];
    return [route, row.source_continuation_run || row.source_run, Number.isInteger(row.source_checkpoint_step) ? row.source_checkpoint_step + '스텝' : null,
      stages[row.source_gate] || row.source_gate].filter(Boolean).join(' · ');
  }

  function target(row) {
    if (row.target_gate === 'one_wrist' && hasSource(row)) return isPaired(identify(row)) ? '한 손목 소매 통과' : '왼손목 소매 통과';
    return stages[row.target_gate] || row.target_gate || '';
  }

  function wrists(row) {
    const levels = row.end_validation?.wrist_levels || row.wrist_levels || row.diagnostic?.wrist_levels || {};
    const names = ['미확인','실제 소매 끝 접촉','손끝 진입','손목 정착'];
    return [['left_wrist','왼쪽'],['right_wrist','오른쪽']].filter(([k])=>Number.isInteger(levels[k]) && names[levels[k]])
      .map(([k,label])=>label+' '+names[levels[k]]).join(' · ');
  }

  function garmentEntry(row) {
    if (!isPaired(identify(row))) return '';
    const levels = row.garment_entry_levels || row.diagnostic?.garment_entry_levels || row.end_validation?.garment_entry_levels || {};
    const states = row.garment_entry_states || row.diagnostic?.garment_entry_states || row.end_validation?.garment_entry_states || {};
    const labels = {uncertain:'판독 불확실',outside:'옷 밖',covered_only:'겉천에 가림',fingertips_inside:'손끝이 옷 안',wrist_inside:'손목까지 옷 안'};
    const steps = ['진입 미확인','손끝이 옷 안','손목까지 옷 안'];
    return [['left_wrist','왼쪽'],['right_wrist','오른쪽']].map(([side,name])=>{
      const status = Object.hasOwn(labels,states[side]) ? labels[states[side]] : Number.isInteger(levels[side]) && steps[levels[side]];
      return status ? name+' '+status : null;
    }).filter(Boolean).join(' · ');
  }

  function stripeLabel(item) {
    if(!item || !Number.isSafeInteger(item.ordinal) || item.ordinal<0 || !Array.isArray(item.views))return '';
    const names={unconfirmed:'판독 미확인',unchanged:'밑단 간격 유지',narrowing:'밑단 간격 좁아짐',covered:'노란 밑단이 덮음'};
    if(!Object.hasOwn(names,item.state))return '';
    const cameras=new Set(item.views.filter(v=>/^(overview|robot_[01]_(head|wrist))$/.test(v)));
    if(item.state!=='unconfirmed' && (!item.ordinal || cameras.size<2))return '';
    const mark=item.ordinal?'손목부터 '+item.ordinal+'번째 흰 줄':'흰 줄';
    if(item.state==='narrowing' && item.cumulative===true && item.new_narrowing===false)return mark+' · 앞선 프레임보다 좁은 간격 유지';
    return mark+' · '+names[item.state]+(item.state==='narrowing' && item.cumulative===true?' (앞선 프레임 대비 누적)':'');
  }

  function forearm(row) {
    if (!isPaired(identify(row))) return null;
    const review = row.diagnostic || row;
    const evidence = row.forearm_motion?.sides || review.forearm_evidence || row.forearm_evidence;
    const stripes=review.white_stripe_progress || row.white_stripe_progress || {};
    if (!evidence && !Object.keys(stripes).length) return null;
    const edgeNames={sleeve:'소매 끝',hem:'밑단',other_garment_edge:'옷 가장자리',unknown:'가장자리 미확인'};
    const stage = value=>Number.isFinite(value) && value>=0 && value<=1 ? Math.round(value*100)+'%' : '미확인';
    const times=row.forearm_motion?.steps || [review.start_step,review.action_end_step,review.settled_step];
    const steps=times.length===3 && times.every((n,i)=>Number.isSafeInteger(n) && n>=0 && (!i || n>=times[i-1])) ? times : null;
    const draw=row.forearm_motion?.draw ?? (review.action_purpose === 'draw_elbowward');
    const working=row.forearm_motion?.side || review.action_side;
    const sides=[];
    for(const [side,label] of [['left_wrist','착용자 왼팔'],['right_wrist','착용자 오른팔']]){
      const stripe=stripeLabel(stripes[side]);
      const e=evidence?.[side];
      if(!e || !Object.keys(e).length){
        if(stripe)sides.push({label,value:stripe});
        continue;
      }
      const positions=e.edge_traced_on_limb===false?'경계 추적 미확인' : steps ?
        [e.before_fraction,e.immediate_fraction,e.settled_fraction].map(stage).join(' → ') : stage(e.settled_fraction);

      const flags=[e.both_pads_support===false?'양쪽 파지 지지 미확인':null,e.tension_lost===true?'장력 이탈':null,e.opposite_stable===false?'반대쪽 지지 미확인':null,
        e.retained_after_settle===true?'정착 유지':e.retained_after_settle===false?'유지 미확인':null,
        e.neck_clear===false?'목둘레 여유 미확인':null];
      sides.push({label,value:[edgeNames[e.edge_kind],positions,...flags,stripe].filter(Boolean).join(' · ')});
    }
    if(!sides.length)return null;
    const action=draw ? (working==='left_wrist'?'왼팔 ':working==='right_wrist'?'오른팔 ':'')+'당기기 전' : '동작 전';
    const legend=(steps?action+' → 직후 → 정착 후':'기준 자세')+' · 손목 0%, 팔꿈치 100%';
    return {sides,steps,draw,legend};
  }

  function motionLinks(row, motion, closed) {
    const steps=motion?.steps;
    if(!steps)return [];
    const run=row.run_id || row.id;
    if(!/^atlas-demo[0-9]{4,}-a[0-9]{2,}$/.test(run))return [];
    const names=[motion.draw?'당기기 전':'동작 전','동작 직후','정착 후'];
    const links=steps.map((step,i)=>({href:'/live/frames/'+run+'/suffix/'+step+'.jpg',label:names[i]+' '+step+'전이'}));
    if(steps[2]>steps[0]){
      const video=closed?'/live/runs/'+run+'.mp4':'/live/replay/'+run+'/'+steps[2]+'.mp4';
      links.push({href:video+'#t='+(steps[0]/20)+','+((steps[2]+1)/20),label:'해당 구간 재생'});
    }
    return links;
  }

  function drawCount(row) {
    const summary=row.draw_summary;
    if (!summary || !isPaired(identify(row))) return '';
    const {active_draw_transitions:active,draw_settle_transitions:settle,draw_window_transitions:window,minimum_draw_transitions:minimum}=summary;
    if (![active,settle,window].every(n=>Number.isSafeInteger(n) && n>=0) || window!==active+settle || window>row.step) return '';
    const threshold=Number.isSafeInteger(minimum) && minimum>0 ? ' / 최소 '+minimum : '';
    return window+threshold+'전이 · 동작 '+active+' + 중립 정착 '+settle;
  }

  function terminal(row, ended) {
    const step = row.last ?? row.step;
    const entry = row.terminal_slot;
    let slot = ended ? '저장 기록 미확인' : '시연 종료 대기';
    if (entry && Number.isSafeInteger(entry.step) && entry.step >= 0 && entry.step === step) {
      if (entry.saved === true && /^[0-9a-f]{64}$/.test(entry.sha256 || ''))
        slot = entry.step + '전이 · 저장 · SHA-256 ' + entry.sha256;
      else if (entry.saved === false) slot = entry.step + '전이 · 미저장 확인';
    }
    let next = null;
    if (isPaired(identify(row))) {
      if (row.end_source_promoted === true) next = '재검증 통과 · 후속 출발점 등록';
      else if (row.end_source_promoted === false) next = '미등록';
      else next = ended ? '등록 기록 미확인' : '종료 판정 대기';
    }
    return {slot, next};
  }

  function galleryLink(run) {
    if (run === '20261123T032900Z-astra62-autonomous') return '/pilot45/?demo=2#videos';
    const match = /^atlas-demo(\d{4,})-a(\d{2,})$/.exec(run || '');
    return match ? '/gallery/#' + run : null;
  }

  return {identify, isPaired, caption, hasSource, lineage, galleryLink, target, wrists, garmentEntry, forearm, motionLinks, drawCount, terminal, stages};
})();
