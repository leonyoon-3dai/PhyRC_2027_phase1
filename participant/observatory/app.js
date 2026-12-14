'use strict';
const $ = s => document.querySelector(s);
const labels = {waiting_source:'출발 자세 검증 대기',waiting_peer:'상대 레인 종료 대기', goal_reached:'목표 달성', technical_hold:'장비 점검', feedback_requested:'다음 지시 필요', closed:'종료', pending:'시작 대기', initializing:'초기화 중', starting:'시작 중', running:'수집 중', warming:'준비 중', preparing:'준비 중', queued:'대기 중', finished:'종료', completed:'종료', stalled:'진전 정체', waiting:'대기 중', paused:'일시 중지', error:'실행 오류', blocked:'실행 대기', feedback:'다음 지시 필요', failed:'실행 오류', interrupted:'중단', reviewing:'관측 검토 중'};
const activeLaneStatuses = new Set(['starting','running','validating','initializing','preparing','warming','collecting','held','reviewing']);
const operatorTones = new Set(['running','starting','waiting','complete','stopped','error']);
const endedLaneStatuses = new Set(['closed','waiting_peer','goal_reached','finished','completed','operator_feedback','error','failed','interrupted']);
const errorLaneStatuses = new Set(['error','failed','interrupted']);
const activityLabels = {
 source_review: '복원 화면 판독 중',
 independent_review: '동작 결과 판독 중',
 plan_reassessment: '다음 방향 재판독 중',
 model_request: '조작 계획 중',
 replanning_on_same_frame: '같은 장면에서 조작 재계획 중',
 executing_action: '로봇 동작 중',
 controller_settle: '동작 후 안정화 중',
 waiting_plan_review: '다음 동작 확인 중',
 awaiting_web_feedback: '다음 지시 필요',
 autonomous_review: '구간 검토 중',
 plan_review_finished: '다음 동작 검토 완료',
 loading_source: '출발 자세 복원 중',
 waiting_resources: 'GPU 자원 대기',
 waiting_source: '출발 자세 검증 대기',
 replaying_prefix: '원본 행동 재생 중',
 replay_prefix: '원본 행동 재생 중',
 observing: '카메라 관측 중',
 validating_capture: '수집 데이터 검증 중',
 validating_end: '종료 자세 검증 중',
 validating: '수집 데이터 검증 중',
 starting: '시뮬레이터 시작 중',
};
const stateStaleMs = 90000;
const stages = AtlasGroups.stages;
const failures = {grasp:'파지 실패',opening:'입구 정렬 정체',wrist_unconfirmed:'손목 통과 미확인',left_wrist:'왼손목 정체',right_wrist:'오른손목 정체'};
const verdicts = {retained:'유지', lost:'이탈', uncertain:'미확인'};
const wristRelations = {overhead_pass:'밑단이 손목 위로 지나감',loose_drape:'천이 손목에 걸쳐짐',fingertip_outside:'손끝이 입구 밖에 남음',first_wrist_lost:'먼저 착의한 손목이 빠짐',sightline_uncertain:'손목선 가림',cuff_seated:'소매 끝이 손목을 둘러쌈'};
const recoveryStates = {
 preparing:'복구 동작 준비', checking:'재검증', retry:'후속 복구', restored:'복구 확인',
 exhausted:'복구 예산 소진', hard_budget:'회차 예산 도달',
};
const recoveryTriggers = {lost:'검증에서 이탈', uncertain:'검증에서 미확인', regression:'관측 단계 후퇴', plateau:'진전 정체'};
const partialGains = {
 none:'추가 변화 미확인', new_contact:'새 접촉', support_recovered:'지지 회복',
 sightline_cleared:'시야 확보', opening_separated:'입구 분리', limb_advanced:'팔을 따라 전진',
};
const reasons = {recovery_exhausted:'복구 예산 소진',repeated_probe_failure:'같은 검증 반복 실패',visual_plateau:'관측 단계 정체',bilateral_elbow_visual:'양 손목·팔꿈치 덮임 확인',full_score:'공식 50점',technical_interruption:'기술 중단',planned_shutdown:'수집 마감 요청',human_finish:'운영자 종료',environment_end:'환경 종료',hard_horizon:'환경 전이 상한',validation_failed:'마감 검증 오류'};
const clean = x => Array.isArray(x) ? x.map(clean).join(' · ') : (typeof x === 'object' && x !== null ? Object.values(x).map(clean).join(' · ') : String(x ?? '—'));
const duration = sec => {if(!Number.isFinite(sec) || sec < 0) return '—'; sec=Math.floor(sec); return [Math.floor(sec/3600), Math.floor(sec/60)%60,sec%60].map(x=>String(x).padStart(2,'0')).join(':')};
const age = (value,end=Date.now()) => value ? duration((end-Date.parse(value))/1000) : '—';
const text = (el,value) => {const s=clean(value); if(el.textContent!==s)el.textContent=s};
const seconds = value => Number.isFinite(value) && value>=0 ? value.toFixed(1)+'초' : '—';
const firstText = (...values) => values.find(value=>typeof value==='string' && value.trim())?.trim() ?? '';
const localTime = new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hour12:false});
const conversationKinds = {
 user:'사용자', assistant:'진행 알림', update:'진행 알림', operator:'운영자', feedback:'운영 피드백',
 operator_guidance:'운영 지시', visual_feedback:'화면 관측', visual_observation:'화면 관측', status:'진행 알림',
};
const modelNames = new Map([
 ['gpt-6.3-astra', 'GPT-6.3-Astra'],
 ['gpt-6.2-sol', 'GPT-6.2-Sol'],
 ['gpt-6.2-astra', 'GPT-6.2-Astra'],
 ['gpt-6-astra', 'GPT-6-Astra'],
]);
function modelLabel(model, effort){
 const id=typeof model==='string' ? model.trim() : '';
 const strength=typeof effort==='string' ? effort.trim() : '';
 if(!id && !strength)return null;
 return [modelNames.get(id) ?? (id || '모델 미기록'),strength].filter(Boolean).join(' · ');
}
function laneModels(lane){
 return [modelLabel(lane.model,lane.effort),modelLabel(lane.review_model,lane.review_effort)];
}
function describeModels(action, review){
 if(action && action===review)return `동작·검토 ${action}`;
 return `동작 ${action ?? '모델 미기록'} / 검토 ${review ?? '모델 미기록'}`;
}
const rows = [['plan','현재 계획'],['observation','최근 관측'],['diagnosis','독립 검증'],['next_plan','다음 동작'],['stop_conditions','종료 조건']];
const contextRows = [
 ['goal','목표'], ['source','정확한 출발점'], ['current_state','현재 상태'],
 ['wait_reason','현재 상황'], ['last_motion','최근 실제 동작'], ['current_direction','현재 방향'],
];
let state={}, perf={}, networkOk=false;
let activitySampleReceivedAt;
let detailLane=null, detailVersion='';
let archivedSlots=new Map();
let conversationVersion;
function laneVersion(l){
 return JSON.stringify([l.run_id,l.status,l.step,l.display_step,l.actor_calls,l.reviewer_calls,l.recovery,l.diagnostic,l.wrist_diagnostic,l.reason,l.display_id,l.group_id,l.source_run,l.source_continuation_run,l.source_checkpoint_step,l.source_kind,l.periodic_source,l.historical_source_run,l.historical_prefix_steps,l.target_gate,l.garment_entry_states,l.garment_entry_levels,l.draw_summary,l.terminal_slot,l.end_source_promoted,l.model,l.effort,l.review_model,l.review_effort,l.last_reviewer_wall_s,l.last_dispatch_wall_s,laneContext(l)]);
}
function displayedLanes(){
 return (state.lanes||[]).map(l=>{
  if(!(state.draining||state.drained) || l.status!=='queued' || AtlasGroups.isPaired(AtlasGroups.identify(l)))return l;
  const last=(state.completed||[]).filter(r=>r.lane===l.lane).at(-1);
  return last?{...last,ended_at:last.updated_at,next_demo:l.demo}:l;
 });
}
const panels=new Map();
for(const side of ['left','right']){
 const el=document.createElement('article');el.className='panel';
 el.innerHTML='<div class="lane-top"><div class="panelHead"><div><span class="lane"></span><h2></h2></div><b class="status" role="status">연결 중</b></div><div class="lane-brief" hidden><p class="lane-detail" hidden></p><p class="lane-motion" hidden></p><p class="lane-next" hidden></p></div><div class="lane-activity" hidden><span class="activity-label"></span><span class="activity-elapsed" hidden></span></div></div><div class="viewport"><div class="placeholder">첫 5분할 관측을 기다리는 중</div><span class="feedlabel">5-CAM</span><button class="expand" aria-label="영상 전체 화면">⛶</button></div><div class="stats"></div><div class="rows lane-context"></div><div class="statusline"><span>최근 진전 —</span><button>회차 상세 ↗</button></div>';
 el.querySelector('.lane').textContent=side==='left'?'왼쪽':'오른쪽';el.querySelector('h2').textContent='시연 확인 중';
 for(const [key,title] of [['elapsed','경과 시간'],['step','전이'],['rate','전이/분'],['latency','모델 응답 (초)']]){
  const box=document.createElement('div');box.className='stat';box.innerHTML='<small></small><b>—</b>';box.querySelector('small').textContent=title;box.querySelector('b').dataset.key=key;el.querySelector('.stats').append(box);
 }
 for(const [key,title] of contextRows){
  const box=document.createElement('div');box.className='item';box.innerHTML='<label></label><span>—</span>';box.querySelector('label').textContent=title;box.querySelector('span').dataset.key=key;el.querySelector('.rows').append(box);
 }
 const draw=document.createElement('div');draw.className='item';draw.hidden=true;
 draw.innerHTML='<label>당김 구간</label><span></span>';el.querySelector('.rows').prepend(draw);
 const view=el.querySelector('.viewport');
 el.querySelector('.expand').onclick=()=>document.fullscreenElement ? document.exitFullscreen() : view.requestFullscreen?.();
 el.querySelector('.statusline button').onclick=()=>show(side);$('#lanes').append(el);
 const toggle=document.createElement('button');toggle.className='media-switch';toggle.hidden=true;
 const note=document.createElement('button');note.textContent='이 장면 관측';note.type='button';note.hidden=true;
 el.querySelector('.statusline').insertBefore(note,el.querySelector('.statusline button'));
 const panel={el,view,toggle,note,draw,label:view.querySelector('.feedlabel'),frameOnly:false,
              brief:el.querySelector('.lane-brief'),status:el.querySelector('.status'),
              detail:el.querySelector('.lane-detail'),motion:el.querySelector('.lane-motion'),
              nextRun:el.querySelector('.lane-next'),
              activity:el.querySelector('.lane-activity'),activityLabel:el.querySelector('.activity-label'),
              activityElapsed:el.querySelector('.activity-elapsed')};
 note.onclick=()=>{
  const item=panel.visible;
  if(!item)return;
  const step=item.replay ? Math.min(item.lastStep,item.presentedStep ?? Math.floor(item.node.currentTime*20)) : item.fixedStep;
  AtlasVisualFeedback.open({run_id:item.run,phase:item.phase,step});
 };
 toggle.onclick=()=>{panel.frameOnly=!panel.frameOnly;refresh()};view.append(toggle);
 panels.set(side,panel);
}
function releaseMedia(node){
 if(!node)return;
 node.onload=node.onerror=node.onloadeddata=node.onended=node.ontimeupdate=null;
 node.remove();
 node.removeAttribute('src');
 if(node instanceof HTMLVideoElement){node.pause();node.load()}
}
function discardPending(p){
 if(!p.next)return;
 clearTimeout(p.next.timer);
 releaseMedia(p.next.node);
 p.next=null;
 if(p.media instanceof HTMLVideoElement)p.media.loop=true;
}
function clearMedia(p){
 discardPending(p);releaseMedia(p.media);
 p.media=null;p.visible=null;p.note.hidden=true;p.stamp=null;p.failedStamp=null;p.frameOnly=false;
 text(p.label,'5-CAM');
}
function presentMedia(p,item){
 if(p.next!==item)return;
 const {node,stamp,lastStep}=item;
 const previous=p.media;
 p.next=null;p.media=node;p.visible=item;p.stamp=stamp;p.note.hidden=false;
 node.classList.remove('media-preload');
 releaseMedia(previous);
 if(!(node instanceof HTMLVideoElement)){
  text(p.label,item.prefixLabel || '5-CAM / 최신 관측');
  return;
 }
 const updateLabel=()=>{
  const at=Math.min(lastStep,Math.floor(node.currentTime*20));
  text(p.label,'스텝 '+at+' · 0–'+lastStep+' 반복');
 };
 if(node.requestVideoFrameCallback){
  const presented=(_,frame)=>{
   if(p.visible!==item)return;
   item.presentedStep=Math.min(lastStep,Math.max(0,Math.round(frame.mediaTime*20)));
   node.requestVideoFrameCallback(presented);
  };
  node.requestVideoFrameCallback(presented);
 }
 node.ontimeupdate=updateLabel;
 node.onended=()=>{
  if(p.next?.ready)presentMedia(p,p.next);
  else {node.loop=true;node.currentTime=0;node.play().catch(()=>{node.controls=true})}
 };
 node.onerror=()=>{
  p.stamp=null;
  if(p.next?.ready)presentMedia(p,p.next);
 };
 if(lastStep===0){text(p.label,'스텝 0');return}
 updateLabel();node.loop=true;
 node.play().catch(()=>{node.controls=true});
}
function media(p,l){
 const hasFrame=l.frame===l.lane+'.jpg';
 const prefix=hasFrame && l.source_kind==='seed_prefix' && l.frame_version?.startsWith(l.run_id+'-prefix-');
 const replay=!prefix && !p.frameOnly && Number.isSafeInteger(l.step) && (l.step>0 || (l.step===0 && hasFrame))
  && /^atlas-demo[0-9]{4,}-a[0-9]{2,}$/.test(l.run_id);
 if(!replay && !(hasFrame && (p.frameOnly || prefix)))return;
 const stamp=replay?l.run_id+'/replay/'+l.step:l.run_id+'/frame/'+(l.frame_version??l.step);
 if(p.next && p.next.replay!==replay)discardPending(p);
 if(p.stamp===stamp || p.next || (stamp===p.failedStamp && Date.now()<p.retryAt))return;
 const phase=prefix?'prefix':l.start_mode==='checkpoint'?'suffix':'original';
 const fixedStep=l.frame_version?.startsWith(l.run_id+'-') ? Number(l.frame_version.split('-').at(-1)) : NaN;
 if(!replay && (!Number.isSafeInteger(fixedStep) || fixedStep<0))return;
 const url=replay?'/live/replay/'+l.run_id+'/'+l.step+'.mp4?layout=balanced':AtlasVisualFeedback.path({run_id:l.run_id,phase,step:fixedStep});
 const node=document.createElement(replay?'video':'img');
 const item={node,stamp,replay,run:l.run_id,phase,fixedStep,lastStep:l.step,ready:false};
 if(prefix)item.prefixLabel='원본 재생 '+Number(l.frame_version.split('-').at(-1))+' / '+l.source_checkpoint_step;
 p.next=item;
 function failed(){
  if(p.next!==item)return;
  discardPending(p);p.failedStamp=stamp;p.retryAt=Date.now()+5000;
  if(!p.media)text(p.label,replay?'0스텝 영상 준비 중':'관측 준비 중');
 }
 function ready(){
  if(p.next!==item)return;
  clearTimeout(item.timer);
  item.ready=true;
  // Finish the current pass, then show the longer recording from its first frame.
  const playing=p.media;
  if(replay && playing instanceof HTMLVideoElement && !playing.paused && !playing.error){
   playing.loop=false;
  }else presentMedia(p,item);
 }
 node.className='media-preload';node.onerror=failed;
 if(replay){node.muted=true;node.playsInline=true;node.preload='auto';node.onloadeddata=ready}
 else{
  node.alt='공개 카메라 5분할 관측';
  node.onload=()=>{
   // The source JPEG names a fixed transition. Match the video layout without fetching a mutable lane image.
   if(node.naturalWidth!==512 || node.naturalHeight!==828){ready();return}
   const canvas=document.createElement('canvas');canvas.width=768;canvas.height=552;
   const ctx=canvas.getContext('2d');ctx.fillStyle='#121821';ctx.fillRect(0,0,256,552);
   ctx.drawImage(node,128,0,256,276,0,138,256,276);
   ctx.drawImage(node,0,0,120,20,4,416,120,20);ctx.drawImage(node,0,276,512,552,256,0,512,552);
   node.onload=ready;node.src=canvas.toDataURL('image/jpeg',.95);
  };
 }
 item.timer=setTimeout(failed,45000);
 p.view.prepend(node);node.src=url;
}
function recoverySummary(recovery){
 if(!recovery?.last_status)return null;
 const status=recoveryStates[recovery.last_status]||recovery.last_status;
 const parts=[status];
 if(recovery.round!=null && recovery.max_rounds!=null)parts.push('복구 '+recovery.round+'/'+recovery.max_rounds+'회');
 if(recovery.active && recovery.setup_used!=null && recovery.setup_limit!=null)parts.push('준비 '+recovery.setup_used+'/'+recovery.setup_limit+'동작');
 return parts.join(' · ');
}
function recoveryDetails(line,r){
 const summary=recoverySummary(r);
 if(!summary)return;
 line('자동 복구',summary);
 line('복구 대상 · 계기',[stages[r.gate]||r.gate,recoveryTriggers[r.trigger]||r.trigger].filter(Boolean));
 if(r.last_verdict)line('최근 독립 판정',verdicts[r.last_verdict]||r.last_verdict);
 if(r.partial_gain && r.partial_gain!=='none')line('검토기가 관측한 변화',partialGains[r.partial_gain]||r.partial_gain);
 if(r.active && r.instruction)line('이번 복구 지시',r.instruction);
}
function row(l,k){
 if(k==='observation')return l.observation||l.reason||l.history?.at(-1)?.text;
 if(k==='diagnosis'){
  const probe=l.diagnostic;
  const movement=AtlasGroups.forearm(l);
  if(movement)return movement.sides.map(s=>s.label+' '+s.value).join(' / ');
  const sides=AtlasGroups.wrists(l), entry=AtlasGroups.garmentEntry(l);
  if(entry)return [sides?'소매 · '+sides:null,'옷 진입 · '+entry].filter(Boolean).join(' / ');
  if(AtlasGroups.isPaired(AtlasGroups.identify(l)) && sides)return [sides,probe?.settled_step==null?null:probe.settled_step+'전이'].filter(Boolean).join(' · ');
  if(!probe?.verdict)return '검증 기록 대기';
  return [stages[probe.gate]||probe.gate,verdicts[probe.verdict]||probe.verdict,probe.settled_step==null?null:probe.settled_step+'전이'].filter(Boolean).join(' · ');
 }
 return l[k];
}
function activeLane(lane){
 return !state.drained && activeLaneStatuses.has(lane.status) && !lane.ended_at && !lane.finished_at && lane.activity!=='closed';
}
function laneContext(lane){
 const current=state.lanes?.some(item=>item.lane===lane.lane && item.run_id===lane.run_id);
 const context=current ? state.control_context?.lanes?.[lane.lane] ?? {} : {};
 const sourceRun=firstText(lane.source_continuation_run,lane.source_run);
 let source=firstText(context.source,AtlasGroups.hasSource(lane) ? AtlasGroups.lineage(lane) : '새 장면 초기화');
 if(sourceRun && !source.includes(sourceRun))source+=' · '+sourceRun;
 const closed=lane.activity==='closed' || lane.status==='closed';
 const pending=Boolean(context.resume_target_run_id);
 const holding=!closed && (['waiting_plan_review','awaiting_web_feedback','waiting_resources','waiting_source'].includes(lane.activity)
  || ['feedback_requested','waiting_peer','waiting_source','technical_hold'].includes(lane.status));
 const phaseReason=firstText(context.wait_reason,lane.wait_reason);
 const waiting=pending || holding || Boolean(context.wait_reason) || ['source_review','independent_review','plan_reassessment','model_request','replanning_on_same_frame'].includes(lane.activity);
 const waitReason=waiting ? firstText(phaseReason,holding ? lane.plan_hold?.evidence : null,
  holding ? reasons[lane.reason] ?? lane.reason : null,activityLabels[lane.activity] ?? labels[lane.status]) : '';
 const stage=stages[lane.verified_stage] ?? stages[lane.stage];
 const observation=firstText(lane.observation,lane.diagnostic?.evidence);
 const diagnostic=lane.diagnostic;
 const actionBounds=Number.isSafeInteger(diagnostic?.start_step) && Number.isSafeInteger(diagnostic.action_end_step)
  && diagnostic.action_end_step>diagnostic.start_step;
 const recordedMotion=actionBounds ? `${diagnostic.start_step}→${diagnostic.action_end_step}전이 동작 확인` : '';
 const direction=holding ? '다음 동작 방향 확인 대기' : firstText(lane.next_plan);
 const goal=firstText(context.goal,AtlasGroups.target(lane),stages[lane.goal],lane.goal==='elbows' ? '양쪽 팔꿈치 덮기' : null,
  state.control_context?.goal,'목표 확인 중');
 return {
  goal,
  source,
  operator_state:lane.operator_state ?? context.operator_state,
  status_label:firstText(context.status_label,closed ? (lane.terminal_slot?.saved ? '종료 · 자세 저장 완료' : '종료') : null),
  resume_target_run_id:context.resume_target_run_id,
  resume_requested_at:context.resume_requested_at,
  current_state:firstText(context.current_state,!waiting ? phaseReason : null,observation!==waitReason ? observation : null,
   stage,activityLabels[lane.activity],labels[lane.status],'현재 상태 확인 중'),
  wait_reason:waitReason,
  last_motion:firstText(context.last_motion,lane.last_motion,recordedMotion,'실제 동작 기록 대기'),
  current_direction:firstText(context.current_direction,lane.current_direction,direction,'방향 기록 대기'),
  latest_operator_guidance:firstText(context.latest_operator_guidance,lane.operator_guidance),
 };
}
function operatorPresentation(lane,context){
 const closed=lane.activity==='closed' || endedLaneStatuses.has(lane.status);
 const closure=firstText(lane.closure_reason,lane.reason);
 const operatorStopped=lane.status==='operator_feedback' || closure.endsWith('_operator_feedback') || closure==='human_finish';
 const errored=errorLaneStatuses.has(lane.status) || ['technical_interruption','technical_error','validation_failed'].includes(closure);
 const completed=['goal_reached','completed'].includes(lane.status);
 const starting=['starting','initializing','preparing','warming','queued'].includes(lane.status) || lane.activity==='loading_source';
 const waiting=['waiting_plan_review','awaiting_web_feedback','waiting_resources'].includes(lane.activity) || context.resume_target_run_id;
 let tone='waiting', label=firstText(context.status_label,labels[lane.status],'상태 확인 중');
 let detail='', next='';
 if(closed){
  if(errored){tone='error';label='기술 중단'}
  else if(completed){tone='complete';label='목표 달성'}
  else if(operatorStopped){tone='stopped';label='운영자 지시로 종료'}
  else{tone='stopped';label='시연 종료'}
  const terminal=lane.terminal_slot;
  const saved=terminal?.saved && Number.isSafeInteger(terminal.step) ? `${terminal.step.toLocaleString('ko-KR')}전이 종료 자세 저장` : '';
  const cause=firstText(lane.closure_evidence,context.wait_reason,reasons[closure]);
  detail=[cause,saved].filter(Boolean).join(' · ');
  if(context.resume_target_run_id){
   const match=/^atlas-demo(\d+)-a\d+$/.exec(context.resume_target_run_id);
   next=match ? `다음 시연 ${Number(match[1])}번 시작 준비 중` : '다음 시연 시작 준비 중';
  }else if(saved){next='저장 자세에서 이어갈 다음 지시 대기'}
 }else if(waiting){tone='waiting'}
 else if(starting){tone='starting'}
 else if(activeLane(lane)){tone='running'}
 const published=context.operator_state;
 const publishedDetail=[firstText(published?.detail),firstText(published?.checkpoint)].filter(Boolean).join(' · ');
 return {
  tone:operatorTones.has(published?.tone) ? published.tone : tone,
  label:firstText(published?.label,label),
  detail:firstText(publishedDetail,detail),
  motion:firstText(published?.motion),
  next:firstText(published?.next,next),
 };
}
function renderOperatorPresentation(panel,operator,score){
 panel.el.dataset.tone=operator.tone;
 text(panel.status,Number.isFinite(score) ? `${operator.label} · ${score}/50` : operator.label);
 for(const [node,value] of [[panel.detail,operator.detail],[panel.motion,operator.motion],[panel.nextRun,operator.next]]){
  node.hidden=!value;
  text(node,value);
 }
 panel.brief.hidden=!(operator.detail || operator.next || operator.motion);
}
function renderConversation(lanes){
 const published=state.control_context?.conversation;
 const entries=Array.isArray(published) ? published.filter(item=>firstText(item?.text)).map(item=>({
  text:firstText(item.text), at:Date.parse(item.at), kind:firstText(conversationKinds[item.kind],'운영 기록'),
 })).sort((a,b)=>(b.at || 0)-(a.at || 0)).slice(0,100) : [];
 const instructions=new Map();
 for(const lane of lanes){
  const guidance=laneContext(lane).latest_operator_guidance;
  if(!guidance || entries.some(entry=>entry.text===guidance))continue;
  const side=lane.lane==='left' ? '왼쪽' : '오른쪽';
  if(!instructions.has(guidance))instructions.set(guidance,[]);
  instructions.get(guidance).push(side);
 }
 for(const [guidance,sides] of instructions)entries.push({text:guidance,kind:sides.join('·')+' 운영 피드백'});
 const version=JSON.stringify(entries);
 if(version===conversationVersion)return;
 conversationVersion=version;
 const latest=entries[0];
 text($('#conversation-latest'),latest ? latest.kind+' · '+latest.text : '최근 운영 기록 없음');
 const list=$('#conversation-list');
 const remaining=list.scrollTop>0 ? list.scrollHeight-list.scrollTop : null;
 list.replaceChildren(...entries.map(entry=>{
  const item=document.createElement('li');
  const meta=document.createElement('strong');
  const message=document.createElement('p');
  const time=Number.isFinite(entry.at) ? localTime.format(entry.at) : '';
  text(meta,time ? time+' · '+entry.kind : entry.kind);
  text(message,entry.text);
  item.append(meta,message);
  return item;
 }));
 if(remaining!==null)list.scrollTop=list.scrollHeight-remaining;
}
function renderActivity(panel, lane){
 const context=lane ? laneContext(lane) : {};
 const pending=Boolean(context.resume_target_run_id);
 const active=lane && (activeLane(lane) || pending);
 panel.activity.hidden=!active;
 if(!active){
  panel.activityKey=null;
  return;
 }
 const prefixProgress=typeof lane.activity==='string' && lane.activity.startsWith('원본 행동 재생 ');
 const phase=pending ? 'resume_preparing' : prefixProgress ? 'replaying_prefix' : lane.activity || lane.status;
 const label=pending ? '저장 자세에서 이어갈 준비 중' : prefixProgress ? lane.activity
  : firstText(context.status_label,activityLabels[phase],labels[phase],'현재 단계 확인 중');
 text(panel.activityLabel,label);

 const since=Date.parse(pending ? context.resume_requested_at : lane.activity_since);
 const sampledAt=Date.parse(state.activity_sampled_at);
 const now=performance.now();
 const sampleAge=now-activitySampleReceivedAt;
 const timed=Number.isFinite(since) && Number.isFinite(sampledAt) && sampledAt>=since && Number.isFinite(sampleAge);
 panel.activityElapsed.hidden=!timed;
 if(!timed)return;
 const key=JSON.stringify([lane.run_id,phase,since]);
 // Anchor the server-reported phase age to the browser's monotonic clock.
 const startedAt=activitySampleReceivedAt-(sampledAt-since);
 if(panel.activityKey!==key){
  panel.activityKey=key;
  panel.activityStartedAt=startedAt;
  panel.activitySeconds=0;
 }else{
  // A later response may have spent longer in transit.
  panel.activityStartedAt=Math.min(panel.activityStartedAt,startedAt);
 }
 const clock=networkOk && sampleAge<stateStaleMs ? now : activitySampleReceivedAt;
 const elapsed=Math.floor((clock-panel.activityStartedAt)/1000);
 panel.activitySeconds=Math.max(panel.activitySeconds,elapsed);
 text(panel.activityElapsed,panel.activitySeconds.toLocaleString('ko-KR')+'초 경과');
}
function refresh(){
 const phase=state.phase==='full_dressing';
 text($('#phase'),firstText(state.control_context?.goal,phase?'목·양 어깨 착의 · 50점':'양쪽 손목·팔꿈치 덮기'));
 const window=state.collection_window;
 const closing=window?.deadline_at && ['running','draining'].includes(window.status);
 const kst=t=>new Date(t).toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hour12:false});
 const continuous=window?.mode==='until_feedback' && window.status==='running';
 const resumePending=Object.values(state.control_context?.lanes ?? {}).some(lane=>lane.resume_target_run_id);
 text($('#phaseSub'),state.drained?(resumePending?' 저장 자세에서 이어갈 준비 중':' 수집 마감 · 종료 시연 갤러리에서 다시 보기'):closing?' 관측 마감 '+kst(window.deadline_at)+' KST':continuous?' 자동 수집 중 · 마감은 사용자 피드백 시 결정':phase?' 별도 소매 통과 · 목 통과 · 앞면 방향 확인':' 손목 정착 후 양 팔꿈치로 진행');
 const stale=!networkOk||!state.updated_at||Date.now()-Date.parse(state.updated_at)>stateStaleMs;
 const transport=!networkOk?'수집기 연결 확인 중':state.drained?(resumePending?'이어가기 준비 중':'수집 마감'):stale?'수집 상태 갱신 대기':state.draining?'현재 회차 마감 중':'수집기 연결됨';
 text($('#connection'),transport);$('#connection').classList.toggle('warn',stale);
 const lanes=displayedLanes();
 renderConversation(lanes);
 const models=lanes.map(laneModels);
 const [actionModel,reviewModel]=models[0] ?? [];
 const mixedModels=models.some(([action,review])=>action!==actionModel || review!==reviewModel);
 let headerModel='모델 정보 대기';
 if(mixedModels)headerModel='좌우 모델 정보는 회차 상세에서 확인';
 else if(lanes.length)headerModel=describeModels(actionModel,reviewModel);
 text($('#model'),headerModel);
 for(const [side,p] of panels){
  const l=lanes.find(lane=>lane.lane===side);
  renderActivity(p,l);
  if(!l)continue;
  if(p.rid!==l.run_id){clearMedia(p);p.rid=l.run_id}
  const get=k=>p.el.querySelector('[data-key="'+k+'"]');
  const group=AtlasGroups.identify(l);
  text(p.el.querySelector('.lane'),(l.lane==='left'?'왼쪽':'오른쪽')+' · Atlas '+l.demo+' · 시도 '+attemptNumber(l));
  text(p.el.querySelector('h2'),AtlasGroups.caption(group));
  const context=laneContext(l);
  const operator=operatorPresentation(l,context);
  if(!context.operator_state && l.recovery?.active && l.status==='running')operator.label='자동 복구 중';
  renderOperatorPresentation(p,operator,!AtlasGroups.hasSource(l) ? l.score : null);
  const m=perf.lanes?.[l.lane];text(get('rate'),m?.run_id===l.run_id&&m.rate!=null?m.rate.toFixed(1):'—');
  text(get('step'),(l.display_step??l.step)?.toLocaleString('ko-KR'));text(get('latency'),l.last_actor_wall_s==null?'—':Number(l.last_actor_wall_s).toFixed(1));
  const ended=l.ended_at||l.finished_at||(['waiting_peer','goal_reached','stalled','completed','finished','error','failed','blocked','interrupted'].includes(l.status)?l.updated_at:null);
  text(get('elapsed'),age(l.started_at,ended?Date.parse(ended):stale?Date.parse(state.updated_at):Date.now()));
  const drawn=AtlasGroups.drawCount(l);p.draw.hidden=!drawn;
  if(drawn){text(p.draw.lastChild,drawn);p.draw.lastChild.title=drawn}
  for(const [key] of contextRows){
   const field=get(key);
   field.parentElement.hidden=key==='wait_reason' && !context[key];
   text(field,context[key]);
   field.title=context[key];
  }
  const status=p.el.querySelector('.statusline');
  const stage=l.verified_stage?('최고 확인 '+(stages[l.verified_stage]||l.verified_stage)):(stages[l.stage]||'초기 상태');
  const repeat=l.repeated_failures>0?((failures[l.failure_mode]||'동일 검증 실패')+' '+l.repeated_failures+'회'):null;
  const progress=[repeat,stage,l.decisions_without_advance>0?'진전 없는 결정 '+l.decisions_without_advance+'회':null].filter(Boolean).join(' · ');
  const summary=(l.reason && (reasons[l.reason]||l.reason))||(l.recovery?.active && recoverySummary(l.recovery))||progress;
  status.classList.toggle('attention',l.recovery?.active===true || l.repeated_failures>=2);
  text(status.querySelector('span'),summary);status.querySelector('span').title=summary;
  p.toggle.hidden=!(l.step>0 && l.frame); text(p.toggle,p.frameOnly?'0스텝부터 재생':'최신 관측 보기');
  media(p,l);
 }
 const freshPerf=perf.sampled_at&&Date.now()/1000-perf.sampled_at<45;
 const g=freshPerf?perf.gpu:null;text($('#gpu'),g?g.name+' · '+g.utilization+'%':'GPU 측정 대기');
 text($('#vram'),g?'VRAM '+(g.used_mib/1024).toFixed(1)+' / '+(g.total_mib/1024).toFixed(1)+' GiB':'VRAM —');
 const rates=Object.values(perf.lanes||{}).filter(x=>x.rate!=null);
 text($('#aggregate'),freshPerf&&rates.length?'합산 '+rates.reduce((s,x)=>s+x.rate,0).toFixed(1)+' 전이/분':'합산 — 전이/분');
}
async function read(url){const r=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(12000)});if(!r.ok)throw Error(r.status);return r.json()}
async function poll(){
 const liveState=read('/live/state.json').then(value=>({value,receivedAt:performance.now()}));
 const [a,b]=await Promise.allSettled([liveState,read('/live/performance.json')]);
 networkOk=a.status==='fulfilled';
 if(networkOk){
  const {value,receivedAt}=a.value;
  if(value.activity_sampled_at!==state.activity_sampled_at)activitySampleReceivedAt=receivedAt;
  state=value;
 }
 if(b.status==='fulfilled')perf=b.value;
 refresh();
 if($('#dialog').open && detailLane){
  const lane=displayedLanes().find(l=>l.lane===detailLane);
  const version=detailLane==='performance'?perf.sampled_at:detailLane==='history'?JSON.stringify(state.completed):lane && laneVersion(lane);
  if(version!==detailVersion){
   const dialog=$('#dialog'), top=dialog.scrollTop;
   show(detailLane);
   dialog.scrollTop=top;
  }
 }
 const nextPoll=document.hidden ? 12000 : displayedLanes().some(activeLane) ? 2000 : 3500;
 setTimeout(poll,nextPoll);
}
function attemptNumber(row){
 return row.attempt ?? Number(/-a(\d+)$/.exec(row.run_id)?.[1] || 0);
}
function show(side){
 const l=displayedLanes().find(l=>l.lane===side), body=$('#detailbody');body.replaceChildren();
 detailLane=l?.lane||side;
 detailVersion=l?laneVersion(l):side==='history'?JSON.stringify(state.completed):perf.sampled_at;
 const line=(name,value)=>{const h=document.createElement('h3'),p=document.createElement('p');text(h,name);text(p,value);body.append(h,p)};
 text($('#dialog h2'),l?AtlasGroups.caption(AtlasGroups.identify(l))+' · Atlas '+l.demo:'수집 이력');
 if(l){
  const group=AtlasGroups.identify(l);
  const context=laneContext(l);
  const operator=operatorPresentation(l,context);
  line('운영 상태',operator.label);
  if(operator.detail && operator.detail!==context.current_state)line('상태 설명',operator.detail);
  if(operator.motion)line('실제 이동',operator.motion);
  if(operator.next)line('다음 시연',operator.next);
  for(const [key,label] of contextRows){
   if(context[key])line(label,context[key]);
  }
  if(context.latest_operator_guidance)line('최근 운영 피드백',context.latest_operator_guidance);
  if(AtlasGroups.hasSource(l)){
   const sourceTitle=({reconstructed_terminal:'재현한 종료 시연',recorded_terminal:'종료 슬롯 원본 시연'})[l.source_kind]||'최초 수집 시연';
   for(const [run,title] of [[l.source_continuation_run,'직전 복원 시연'],[l.source_run,sourceTitle],[l.historical_source_run,'재생한 원본 시연']]){
    const href=AtlasGroups.galleryLink(run);
    if(href){const a=document.createElement('a');a.href=href;a.textContent=title+' · '+run+' ↗';body.append(a)}
   }
   if(l.target_gate)line('검증 목표',AtlasGroups.target(l));
   const wrist=AtlasGroups.wrists(l);
   if(wrist)line('소매 통과',wrist);
   const entry=AtlasGroups.garmentEntry(l);if(entry)line('옷 안쪽 진입',entry);
   const movement=AtlasGroups.forearm(l);
   if(movement){
    line('팔 위의 천 위치',movement.legend);
    for(const side of movement.sides)line(side.label,side.value);
    for(const item of AtlasGroups.motionLinks(l,movement,l.status==='closed')){
     const a=document.createElement('a');a.href=item.href;a.target='_blank';a.rel='noopener';a.textContent=item.label+' ↗ ';body.append(a);
    }
   }
   line('평가 범위','복원 이후 신규 전이와 단계 검증');
  }
  const drawn=AtlasGroups.drawCount(l);if(drawn)line('당김 구간',drawn);
  const terminal=AtlasGroups.terminal(l, ['closed','waiting_peer','goal_reached'].includes(l.status));
  line('종료 물리 슬롯',terminal.slot);
  if(terminal.next)line('후속 출발점',terminal.next);
  if(l.experiment && !AtlasGroups.hasSource(l)){
   const e=l.experiment, roles={development:'개발 시드',heldout:'선정에 쓰지 않은 시드',collection:'현재 채택 방법 수집'};
   line('비교 조건',(roles[e.role]||e.role)+' · '+(e.arm==='candidate'?'후보':'기준')+' · 첫 운반 최대 '+e.first_transport_max_steps+'스텝');
   if(l.recipe_summary)line('비교할 동작',l.recipe_summary);
   if(e.target_gate)line('비교할 단계',stages[e.target_gate]||e.target_gate);
   line('이번 회차에 제공한 동작 카드',l.skill_cards?.length?l.skill_cards:'없음');
   if(l.first_transport?.verdict)line('첫 운반 뒤 양측 지지',verdicts[l.first_transport.verdict]||l.first_transport.verdict);
   if(l.transport_endpoint?.verdict)line('같은 손 위치 도달 검증',verdicts[l.transport_endpoint.verdict]||l.transport_endpoint.verdict);
  }
  const wrist=l.wrist_diagnostic||l.diagnostic;
  if(wrist?.wrist_relation)line('손목 통과 판정',wristRelations[wrist.wrist_relation]||wrist.wrist_relation);
  if(l.next_demo)line('재개 시 다음 시연',l.next_demo);
  for(const [k,label] of rows)line(label,row(l,k));
  recoveryDetails(line,l.recovery);
  line('실행 ID',l.run_id);
  if(l.parent_run_id)line('선행 회차',l.parent_run_id);
  if(l.technique_reference_run)line('참고 동작 출처',l.technique_reference_run);
  if(l.verified_stage)line('근거가 확인된 최고 단계',stages[l.verified_stage]||l.verified_stage);
  if(l.last_progress_at)line('최근 진전',new Date(l.last_progress_at).toLocaleString('ko-KR'));
  if(l.diagnostic?.verdict){
   const d=l.diagnostic;
   line('행동 전 예측',d.prediction);
   if(d.partial_gain)line('최근 검증의 부분 진전',partialGains[d.partial_gain]||d.partial_gain);
   line('검토 전이 · 행동 전 → 직후 → 정착 후',[d.start_step,d.action_end_step,d.settled_step]);
   line('카메라와 판정 근거',[...(d.views||[]),d.evidence].filter(Boolean));
  }
  if(l.decisions_without_advance!=null)line('진전 없는 결정',l.decisions_without_advance+'회');
  if(l.repeated_failures)line('반복 실패 검증',[failures[l.failure_mode]||l.failure_mode||'동일 검증',l.repeated_failures+'회']);
  if(l.reviewer_calls!=null)line('독립 검토 누계',l.reviewer_calls+'회'+(l.reviewer_wall_s==null?'':' · '+Number(l.reviewer_wall_s).toFixed(1)+'초'));
  const [actionModel,reviewModel]=laneModels(l);
  line('동작 모델 · 추론 강도',actionModel ?? '모델 미기록');
  line('검토 모델 · 추론 강도',reviewModel ?? '모델 미기록');
  line('동작 모델 호출 횟수',l.actor_calls);
  line('최근 독립 검토 응답',seconds(l.last_reviewer_wall_s));
  line('최근 시뮬레이터 명령 처리 (초)',l.last_dispatch_wall_s);if(!AtlasGroups.hasSource(l))line('로컬 평가',l.score);
  for(const h of (l.history||[]).slice(-12).reverse())line(h.step+' 전이',h.text);
 }else if(side==='performance'){
  text($('#dialog h2'),'실행 성능');
  const gpu=perf.gpu;
  line('GPU 최근 측정',gpu?[gpu.name,gpu.utilization+'%',Math.round(gpu.used_mib)+' / '+gpu.total_mib+' MiB']:null);
  const host=perf.host;
  if(host){
   const gib=n=>(n/1073741824).toFixed(1)+' GiB';
   if(Number.isFinite(host.cpu_busy_pct))line('CPU 최근 측정',host.allocated_vcpus+' vCPU · 사용 '+host.cpu_busy_pct.toFixed(1)+'% · I/O 대기 '+host.cpu_iowait_pct.toFixed(1)+'%');
   if(Number.isFinite(host.ram_available_bytes))line('RAM',gib(host.ram_total_bytes-host.ram_available_bytes)+' 사용 · '+gib(host.ram_available_bytes)+' 사용 가능 · 전체 '+gib(host.ram_total_bytes));
   if(Number.isFinite(host.workspace_free_bytes))line('저장 공간',gib(host.workspace_free_bytes)+' 여유 · 전체 '+gib(host.workspace_total_bytes));
  }
  const counts=state.skill_experiment?.skill_counts;
  if(Number.isInteger(counts?.cards)){
   line('종료·검증된 회차의 동작 카드','초기 '+counts.bootstrap+'개 · 새로 저장 '+counts.minted+'개');
   line('동작 재사용',[Number.isInteger(counts.matched_trials)?'재사용 표기 '+counts.named_trials+'회':null,
    '실제 동작 일치 '+(counts.matched_trials??counts.named_trials)+'회','정착 뒤 유지 '+counts.retained_reuses+'회',
    Number.isInteger(counts.unmatched_claims)?'다른 동작 '+counts.unmatched_claims+'회':null,
    Number.isInteger(counts.unqualified_claims)?'증거 부족 '+counts.unqualified_claims+'회':null].filter(Boolean));
   if(Array.isArray(counts.distinct_cross_seed_reuse_seeds))line('원본과 다른 시드에서 재현',counts.distinct_cross_seed_reuse_seeds.length?counts.distinct_cross_seed_reuse_seeds.join(', '):'확인된 시드 없음');
  }
  const design=state.skill_experiment?.latest_design;
  if(design?.target_gate)line('다음 비교를 선택한 근거',[stages[design.target_gate]||design.target_gate,design.hypothesis_id,design.analyst_evidence?.diagnosis].filter(Boolean));
  for(const lane of displayedLanes()){
   const met=perf.lanes?.[lane.lane];const elapsed=((lane.ended_at?Date.parse(lane.ended_at):Date.now())-Date.parse(lane.started_at))/1000;
   const avg=elapsed>0?(60*lane.step/elapsed).toFixed(1):'—';
   line('시연 '+lane.demo+' · '+lane.lane.toUpperCase(),
        '시뮬레이션 '+(lane.step/20).toFixed(2)+'초 · 전체 평균 '+avg+' 전이/분 · 측정 구간 '+(met?.window_s??0)+'초'
        +' · 동작 모델 '+lane.actor_calls+'회 · 최근 동작 모델 응답 '+seconds(lane.last_actor_wall_s)
        +' · 최근 독립 검토 응답 '+seconds(lane.last_reviewer_wall_s)+' · 최근 명령 처리 '+seconds(lane.last_dispatch_wall_s));
  }
  line('측정 방식','GPU와 누적 전이는 5초 간격으로 읽으며 최근 최대 5분을 사용합니다. 30초마다 서버에 성능 표본을 보관합니다. 시뮬레이션 시간은 20 Hz 기준입니다.');
 }else{
  const attempts=[...(state.completed||[])].sort((a,b)=>b.demo-a.demo || attemptNumber(b)-attemptNumber(a));
  if(attempts.length)line('종료 기록',new Set(attempts.map(h=>h.demo)).size+'개 시연 · '+attempts.length+'개 시도 · 시연 번호 내림차순');
  for(const h of attempts){
   const attempt=attemptNumber(h);
   line(AtlasGroups.caption(AtlasGroups.identify(h))+' · Atlas '+h.demo+(attempt?' · 시도 '+attempt:'')+' · '+(h.display_step??h.step)+' 전이',reasons[h.reason]||h.reason||h.status);
   const [actionModel,reviewModel]=laneModels(h);
   if(actionModel || reviewModel)line('모델',describeModels(actionModel,reviewModel));
   const entry=AtlasGroups.garmentEntry(h);if(entry)line('옷 안쪽 진입',entry);
   const drawn=AtlasGroups.drawCount(h);if(drawn)line('당김 구간',drawn);
   const terminal=AtlasGroups.terminal(h.terminal_slot ? h : {...h,terminal_slot:archivedSlots.get(h.run_id)},true);
   line('종료 물리 슬롯',terminal.slot);
   if(terminal.next)line('후속 출발점',terminal.next);
   recoveryDetails(line,h.recovery);
   if(h.observation)line('종료 관측',h.observation);
   if(h.evaluation_valid===true)line('최종 평가',h.score+'/50 · 착의 성공 '+(h.dressing_success?'확인':'미달'));
   for(const [ext,field] of [['mp4','video'],['gif','gif']]){
    if(h[field] && /^atlas-demo[0-9]{4,}-a[0-9]{2,}$/.test(h.run_id)){
      const a=document.createElement('a');a.href='/live/runs/'+h.run_id+'.'+ext;a.textContent='전체 '+ext.toUpperCase()+' ↗ ';a.target='_blank';a.rel='noopener';body.append(a);
    }
   }
  }
  if(!attempts.length)line('종료 기록',Array.isArray(state.completed)?'아직 종료된 새 시연이 없습니다.':'수집기에서 종료 이력을 확인하고 있습니다.');
 }
 if(!$('#dialog').open)$('#dialog').showModal();
}
$('#performance').onclick=()=>show('performance');
$('#details').onclick=async()=>{
 show('history');
 try {
  const catalog=await read('/gallery/catalog.json');
  archivedSlots=new Map(catalog.demos.flatMap(d=>d.attempts.filter(r=>r.terminal_slot).map(r=>[r.id,r.terminal_slot])));
  if(detailLane==='history' && $('#dialog').open){
   const top=$('#dialog').scrollTop;show('history');$('#dialog').scrollTop=top;
  }
 }catch{/* The live ledger still supplies timestamps and current closeout evidence. */}
};
$('#close').onclick=()=>$('#dialog').close();
poll();setInterval(refresh,1000);
