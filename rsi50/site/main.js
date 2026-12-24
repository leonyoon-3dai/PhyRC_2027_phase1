'use strict';
const root='https://huggingface.co/buckets/leonayoon/phyrc-2027-rsi-50/resolve/';
const $=s=>document.getElementById(s);
const labels={init:'초기 관측',pickup:'티셔츠 픽업',carry:'운반',align:'밑단 정렬',enter:'손목 진입',wrists:'양손목 지지 확인',arms:'팔꿈치 접근',grasp:'재파지',sleeves:'양 소매',head:'목둘레 통과',finish:'어깨와 앞면',check:'복원 재검사'};
const statusNames={ready:'실험 준비',boot:'시뮬레이터 준비',settle:'물리 안정화',delayed:'관측 지연',run:'진행 중',think:'Max 판단 중',consult:'Ultra 검토 중',retry:'응답 재요청',review:'종료 검증 중',learn:'Ultra 검토 중',export:'영상 검증 중',stopped:'중지',fault:'실행 점검',storage:'저장 공간 점검',closed:'검토 완료'};
const issues={new:'새 단계 도달',improved:'동작 개선',steady:'진전 유지',stall:'정체',repeat:'효과 없는 동작 반복',loss:'지지 이탈',recover:'자세 회복',hidden:'시야 가림',wait:'판단 대기 증가',restart:'복원 후 재정렬',unclear:'성공 여부 미확인',fault:'기록 점검 필요',verified:'복원 후 동작 확인',complete:'완주 확인',slot:'저장점 점검',blocked:'동작 보호',none:'특이점 없음'};
const part={hem:'밑단',grip:'파지',path:'운반 경로',balance:'좌우 장력',view:'관측 위치',entry:'입구 방향',neck:'목둘레',cuff:'소매 방향',support:'손목 지지',posture:'로봇 자세',other:'조작 방법',verify:'처음부터 재검증'};
const clock=t=>new Date(1000*t).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
const day=t=>new Date(t*1000+32400000).toISOString().slice(5,10).replace('-','.');
function duration(t){t=Math.max(0,Math.round(t));return t>=3600?Math.floor(t/3600)+'시간 '+Math.floor(t%3600/60)+'분':(t>=60?Math.floor(t/60)+'분 ':'')+(t%60)+'초'}
function el(parent,tag,text='',cls=''){let n=document.createElement(tag);n.className=cls;n.textContent=text;parent.append(n);return n}
const id=r=>(r.lane||'A')+' '+String(r.id).padStart(3,'0');
const mode=r=>r.parent?id({...r,id:r.parent})+' / '+r.at/20+'초에서 분기':'0초 시작';
const startTime=r=>day(r.start)+' '+clock(r.start).slice(0,5);
function stats(a,r){const g=el(a,'div','','grid');for(const [k,v] of [['시뮬레이션',r.step/20+'초'],['실제 경과',duration(r.wall)],['판단 대기',duration(r.wait)]]){let c=el(g,'div');el(c,'small',k);el(c,'strong',v)}}
const actions={
  switch:'한 집게를 풀고 다른 쪽으로 잡기',open:'집게 열기',grip:'집게 닫기',
  roll_down:'양쪽 집게를 반대로 돌리며 내리기',roll_up:'양쪽 집게를 반대로 돌리며 올리기',
  counter:'양쪽 집게를 서로 반대로 돌리기',tilt:'한쪽은 올리고 다른 쪽은 내리기',
  up:'양쪽 집게 함께 올리기',down:'양쪽 집게 함께 내리기',height:'한쪽 집게 높이 조절',
  reach:'로봇 팔을 뻗는 거리 조절',angle:'집게 각도 조절',base:'로봇 위치 조절',
  turn:'로봇 방향 전환',hold:'자세를 유지하며 천의 움직임 확인',protect:'동작을 멈추고 지지 상태 확인'
};
const goals={
  init:'셔츠 위치와 방향 확인',check:'복원한 자세에서 다음 동작 확인',pickup:'밑단 양쪽 모서리 잡기',
  carry:'셔츠를 두 손 앞으로 옮기기',align:'밑단 틈을 양손 끝에 맞추기',enter:'밑단 사이로 손끝 유도',
  wrists:'손목 위아래에서 천이 유지되는지 확인',arms:'천을 팔꿈치 쪽으로 이동',
  grasp:'목둘레에 연결된 천 다시 잡기',sleeves:'각 손을 다른 소매로 유도',head:'목둘레를 머리 뒤로 넘기기',finish:'어깨와 앞면 정리'
};
function showAttempt(parent,r,stale=false,closed=false){
  if(stale) return;
  const state=r.state;
  if(!closed && ['boot','ready','settle','stopped','fault','storage','delayed'].includes(state))return;
  const previous=closed||['think','consult','retry','review','learn','export','closed'].includes(state);
  const move=Object.hasOwn(actions,r.task)?actions[r.task]:null;
  const text=move||goals[r.stage];
  if(!text)return;
  const line=el(parent,'div','','attempt');
  el(line,'span',!move?'작업':previous?'직전 시도':'시도');
  el(line,'strong',text);
}
const eventNames={observe:'판단 중',decision:'최근 판단',saved:'최근 저장'};
function sourceFor(r){
 const p=r.preview;
 if(!p||!['A','B','C'].includes(r.lane)||!Number.isSafeInteger(r.id)||r.id<1||
    !Number.isSafeInteger(p.at)||p.at<1||p.at>r.step||!Object.hasOwn(eventNames,p.kind)||
    ![0,1].includes(p.slot)||!/^[0-9a-f]{64}$/.test(p.sha))return null;
 const clip='preview/'+r.lane+'-'+String(r.id).padStart(6,'0')+'-'+p.slot+'.mp4';
 return {key:root+clip+'?v='+p.sha,at:p.at,label:'0 – '+p.at/20+'초  '+eventNames[p.kind]};
}
function speedButtons(parent,video,name){
 const speeds=[1,3];
 const group=el(parent,'div','','speed');
 group.setAttribute('role','group');group.setAttribute('aria-label',name+' 재생 속도');
 const choices=speeds.map(rate=>{
  const b=el(group,'button',rate+'×');
  b.type='button';b.setAttribute('aria-label',name+' '+rate+'배속');
  b.onclick=()=>{
   video.defaultPlaybackRate=rate;video.playbackRate=rate;
   if(video.ended)video.currentTime=0;
   if(video.paused&&video.getAttribute('src'))video.play().catch(()=>{});
   mark();
  };
  return [rate,b];
 });
 function mark(){
  for(const [rate,b] of choices)b.setAttribute('aria-pressed',String(video.playbackRate===rate));
 }
 video.addEventListener('ratechange',mark);
 mark();
}
function buildPlayer(host,name){
 const v=el(host,'video');
 v.controls=true;v.playsInline=true;v.preload='metadata';
 v.setAttribute('aria-label',name+' 진행 영상');
 const bar=el(host,'div','','toolbar');
 const caption=el(bar,'span','','range');
 speedButtons(bar,v,name);
 const next=el(host,'button','','resume');
 next.type='button';next.hidden=true;
 let shown=null,waiting=null;
 function load(clip,position=0,play=false){
  const rate=v.playbackRate;
  shown=clip;waiting=null;next.hidden=true;
  caption.textContent=clip.label;
  v.defaultPlaybackRate=rate;
  v.onloadedmetadata=()=>{
   if(shown!==clip)return;
   v.playbackRate=v.defaultPlaybackRate;
   if(position>0)v.currentTime=Math.min(position,Math.max(0,v.duration-.05));
  };
  v.src=clip.key;
  v.playbackRate=rate;
  if(play)v.play().catch(()=>{});
 }
 function continueAtLatest(){
  if(!waiting)return;
  load(waiting,v.currentTime,true);
 }
 next.onclick=continueAtLatest;
 v.addEventListener('ended',continueAtLatest);
 v.addEventListener('error',()=>{
  if(!shown)return;
  next.textContent='영상 다시 불러오기';next.hidden=false;
  waiting=waiting||shown;
 });
 return clip=>{
  if(!clip)return;
  if(shown?.key===clip.key&&!v.error){
   shown.label=clip.label;caption.textContent=clip.label;return;
  }
  if(!shown||(v.paused&&!v.seeking&&v.currentTime===0&&!v.error)){
   load(clip);return;
  }
  // Never replace the media element or seek on a status refresh.
  waiting=clip;
  next.textContent=v.error?'영상 다시 불러오기':clip.at/20+'초까지 최신 영상 이어보기';
  next.hidden=false;
 };
}
const cards=new Map();
function makeCard(r){
 const card=el($('live'),'article');
 const top=el(card,'div'), media=el(card,'div','','playback');
 const hint=el(card,'small','첫 영상 준비 중','pending');
 const bottom=el(card,'div');
 let player;
 return {card,render(r,stale){
  top.replaceChildren();bottom.replaceChildren();
  const row=el(top,'div','','row'),s=r?.state||'ready';
  el(row,'span',stale?'상태 확인 중':statusNames[s],stale||['retry','fault','stopped','storage','delayed'].includes(s)?'warning':'active');
  if(!r){el(top,'h3','첫 실행 준비 중');hint.hidden=true;return}
  el(row,'small',mode(r));el(top,'h3',id(r)+'  '+labels[r.stage]);showAttempt(top,r,stale);
  const support={left:'왼손목 지지',right:'오른손목 지지',both:'양손목 지지',arms:'팔 지지',lost:'지지 이탈',check:'지지 확인 중'};
  const path={late:'운반 후 전개',early:'회전 전 전개'};
  el(top,'div',[startTime(r)+' 시작',path[r.path],support[r.support]].filter(Boolean).join('　'),'meta');
  const clip=sourceFor(r);
  if(clip&&!player)player=buildPlayer(media,id(r));
  if(player&&clip)player(clip);
  hint.hidden=Boolean(player);
  if(!player)hint.textContent=['stopped','fault'].includes(s)?'진행 영상 없음':'첫 영상 준비 중';
  const cues=el(bottom,'div','','progress');
  for(const [k,ok] of [['물리',r.physics],['관측',r.camera],['Max',r.model]]){
   el(cues,'span',(ok?'✓ ':'· ')+k,ok?'done':'todo')
  }
  el(cues,'span',r.post!=null?'검증 '+duration(r.post):'저장점 '+(r.saved||0),'count');
  if(r.experience)el(cues,'span','경험 반영','done');
  stats(bottom,r);
  if(r.flag&&r.flag!=='none')el(bottom,'div',issues[r.flag],r.flag==='recover'?'note':'warn');
 }};
}
function updateCards(runs,stale,waiting=false){
 const keep=new Set();
 for(const r of (runs.length||waiting?runs:[null])){
  const key=r?r.lane+'/'+r.id+'/'+r.start:'boot';
  keep.add(key);
  if(!cards.has(key))cards.set(key,makeCard(r));
  const item=cards.get(key);
  item.card.style.order=r?['A','B','C'].indexOf(r.lane):0;
  item.render(r,stale);
 }
 for(const [key,item]of cards){
  if(keep.has(key))continue;
  const v=item.card.querySelector('video');
  if(v){v.pause();v.removeAttribute('src');v.load()}
  item.card.remove();cards.delete(key);
 }
}
const win=r=>!r.parent&&r.points===50&&r.success===true&&r.issues?.includes('complete');
const group={init:'픽업',pickup:'픽업',carry:'운반',align:'손목 진입',enter:'손목 진입',
 wrists:'양손목 지지',arms:'팔꿈치 접근',grasp:'재파지',sleeves:'소매 통과',head:'목 통과',finish:'최종 착의',check:'복원 확인'};
const goal={hem:'밑단 개방',grip:'파지 안정화',path:'운반 개선',balance:'장력 조절',
 view:'시야 확보',entry:'손목 진입',neck:'목둘레 통과',cuff:'소매 통과',support:'양손목 지지',
 posture:'접근 자세',other:'조작 개선',verify:'완주 재검증'};
function overview(rows,runs,stale){
 const active=runs.filter(r=>r.state!=='stopped');
 const latest=rows.find(r=>r.change&&part[r.change]);
 const initial=rows.length===2&&rows.every(r=>r.route&&r.state==='stopped');
 const stages=[...new Set(active.map(r=>group[r.stage]).filter(Boolean))];
 const scored=rows.filter(r=>!r.parent&&Number.isFinite(r.points));
 const best=scored.reduce((max,r)=>Math.max(max,r.points),0);
 $('best').textContent=scored.length?best:'—';
 el($('best'),'small',' / 50');
 $('wins').textContent=rows.filter(win).length;
 el($('wins'),'small','건');
 $('focusName').textContent=stages.length?(stale?'마지막 단계':'현재 단계'):'다음 목표';
 $('focus').textContent=stages.length===1?stages[0]:stages.length?'단계별 병렬 실험':
    latest?goal[latest.change]:initial?'양손목 지지':'착의 시연 수집';
 const box=$('plan');box.replaceChildren();
 if(initial&&(!active.length||active.every(r=>r.id===2))){
  el(box,'span',active.length?'경로 비교':'다음 비교');
  const line=el(box,'div','','variants');
  for(const [lane,text] of [['A','운반 후 벌리기'],['B','회전 전 벌리기']]){
   const t=el(line,'div');el(t,'b',lane);el(t,'span',text);
  }
 }else if(active.some(r=>r.lane==='C')){
  el(box,'span','검증 목표');
  const line=el(box,'div','','variants');
  for(const [name,text] of [['A','첫 손목 진입'],['B','지지 유지와 반대 손 진입'],['C','원점 재현과 기술 검증']]){
   if(active.some(r=>r.lane===name)){
    const t=el(line,'div');el(t,'b',name);el(t,'span',text);
   }
  }
 }else if(latest){
  el(box,'span','최근 검토');
  const note=latest.issues.find(k=>k!=='none'&&issues[k]);
  el(box,'strong',id(latest)+(note?'　'+issues[note]:'')+'　다음 검토 항목 '+part[latest.change]);
 }else if(active.length){
  el(box,'span','진행 상황');
  el(box,'strong',active.map(r=>r.lane+' '+(stale?'확인 중':statusNames[r.state])).join('　'));
 }
 document.querySelector('.overview').hidden=false;
}
function live(data){
 const runs=data.active||(data.live?[data.live]:[]);
 const waiting=!runs.some(r=>r.state!=='stopped');
 const stale=!waiting&&Date.now()/1000-data.updated>180;
 const count=runs.filter(r=>r.state!=='stopped').length;
 const paused=runs.some(r=>['fault','storage','delayed'].includes(r.state));
 $('sync').textContent=waiting?'다음 실험 대기':stale?'갱신 지연':paused?'실행 점검':
    count>1?runs.filter(r=>r.state!=='stopped').map(r=>r.lane).join('/')+' 병렬 진행':runs.find(r=>r.state!=='stopped').lane+' 진행 중';
 $('live').classList.toggle('triple',runs.length===3);
 $('sync').className=waiting?'idle':stale||paused?'warning':'active';
 $('parallel').hidden=waiting&&!runs.length;
 $('stamp').textContent=clock(data.updated)+(stale?' 마지막 갱신':' 갱신');
 updateCards(runs,stale,true);
 overview(data.rows||[],runs,stale);
}
const archiveNames={parallel:'나란히 운반',spread:'회전 전 좌우 전개'};
const recordKey=r=>r.lane+'-'+r.id+'-'+r.start;
const movieFor=r=>/^media\/[0-9a-f]{64}\.mp4$/.test(r.media)?root+r.media:null;
function historyCard(r){
 const card=document.createElement('details'), src=movieFor(r);
 const summary=el(card,'summary');
 const thumb=el(summary,'span','','thumb');
 if(src&&r.cover===r.media.replace(/\.mp4$/,'.jpg')){
  const image=el(thumb,'img');image.alt='';image.loading='lazy';image.src=root+r.cover;
  image.onerror=()=>image.remove();
 }
 const icon=el(thumb,'i','',src?'play':'pendingMark');icon.setAttribute('aria-hidden','true');
 const copy=el(summary,'div','','copy');
 const line=el(copy,'div','','name');
 el(line,'strong',id(r));
 const stopped=r.state==='stopped';
 const badge=stopped?'중단':win(r)?'완주':!src?'영상 보류':r.parent?'분기':r.points==null?'검토 보류':r.points+'/50점';
 el(line,'span',badge,'tag'+(win(r)?' won':''));
 const detail=archiveNames[r.route]||[({late:'운반 후 전개',early:'회전 전 전개'})[r.path],labels[r.stage]].filter(Boolean).join(' / ')||'착의 시연';
 el(copy,'div',detail,'short');
 const time=el(summary,'div','','time');
 el(time,'strong',r.step/20+'초');
 el(time,'small',startTime(r));
 el(summary,'i','','chevron').setAttribute('aria-hidden','true');
 const content=el(card,'div','','expanded');
 let v=null;
 function expand(){
  if(src){
   v=el(content,'video');
   v.controls=true;v.playsInline=true;v.preload='metadata';
   v.setAttribute('aria-label',id(r)+' 기록 영상');
   const toolbar=el(content,'div','','toolbar');
   el(toolbar,'span',mode(r),'range');speedButtons(toolbar,v,id(r));
   const nav=el(content,'nav','','chapters');
   nav.setAttribute('aria-label',id(r)+' 단계로 이동');
   for(const [k,stage]of r.chapters){
    if(!labels[stage]||k>r.step||k<0||stage==='init')continue;
    const b=el(nav,'button',(stage==='pickup'?'픽업':labels[stage])+' '+k/20+'초');
    b.type='button';b.onclick=()=>{v.currentTime=k/20;v.play().catch(()=>{})};
   }
   const retry=el(content,'button','영상 다시 불러오기','resume');
   retry.hidden=true;retry.onclick=()=>{v.load();v.play().catch(()=>{})};
   v.addEventListener('error',()=>retry.hidden=false);
   v.addEventListener('loadedmetadata',()=>retry.hidden=true);
   v.src=src;
  }else el(content,'small','검증된 영상이 없습니다.');
  const tags=[stopped?'양손목 지지 미확인':null,
   ...r.issues.filter(k=>k!=='none'&&k!=='complete').map(k=>issues[k]),
   r.points!=null?'점수 '+r.points+'/50':null,'저장점 '+r.saved+'개'];
  el(content,'div',tags.filter(Boolean).join('　'),'observed');
  if(r.change&&part[r.change])el(content,'div','다음 검토 항목　'+part[r.change],'note');
  const real=el(content,'div','','cost');
  el(real,'small','실제 경과 '+duration(r.wall));el(real,'small','판단 대기 '+duration(r.wait));
 }
 summary.addEventListener('click',event=>{
  if(!card.open&&!content.hasChildNodes())expand();
  if(!card.open&&v&&thumb.contains(event.target))v.play().catch(()=>{});
 });
 card.addEventListener('toggle',()=>{
  if(!card.open){v?.pause();return}
  if(!content.hasChildNodes())expand();
  for(const other of $('history').querySelectorAll('details[open]')){
   if(other!==card){other.open=false;other.querySelector('video')?.pause()}
  }
 });
 return card;
}
let historyRows=[],previous='',lane='전체',limit=12;
function historyList(rows){
 const key=JSON.stringify(rows);
 if(key===previous)return;
 previous=key;historyRows=rows;
 $('filters').hidden=!rows.length;
 renderHistory();
}
function renderHistory(){
 const box=$('history'),filtered=historyRows.filter(r=>lane==='전체'||r.lane===lane);
 $('total').textContent=filtered.length;
 $('more').hidden=filtered.length<=limit;
 const wanted=filtered.slice(0,limit);
 const existing=new Map([...box.querySelectorAll('details')].map(d=>[d.dataset.key,d]));
 box.querySelector('.empty')?.remove();
 let before=box.firstElementChild;
 for(const r of wanted){
  const key=recordKey(r),stamp=JSON.stringify(r);
  let card=existing.get(key);
  existing.delete(key);
  if(card&&card.dataset.record!==stamp){
   card.querySelector('video')?.pause();
   if(before===card)before=card.nextElementSibling;
   card.remove();card=null;
  }
  if(!card){
   card=historyCard(r);card.dataset.key=key;card.dataset.record=stamp;
  }
  if(card!==before)box.insertBefore(card,before);
  before=card.nextElementSibling;
 }
 for(const card of existing.values()){card.querySelector('video')?.pause();card.remove()}
 if(!wanted.length)el(box,'div','실험 기록이 없습니다.','empty');
}
for(const button of $('filters').children)button.onclick=()=>{
 lane=button.textContent;limit=12;
 for(const b of $('filters').children)b.setAttribute('aria-pressed',String(button===b));
 renderHistory();
};
$('more').onclick=()=>{limit+=12;renderHistory()};
async function refresh(){
 try{
  const res=await fetch(root+'gallery.json?t='+Date.now(),{credentials:'omit',cache:'no-store',signal:AbortSignal.timeout(15000)});
  if(!res.ok)throw Error();
  const data=await res.json();
  live(data);historyList(data.rows);
 }catch{
  $('sync').textContent='연결 재확인 중';$('sync').className='warning';
 }finally{setTimeout(refresh,20000)}
}
refresh();
