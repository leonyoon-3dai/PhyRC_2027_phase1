"use strict";
const $ = id => document.getElementById(id);
const remote=/(^|\.)(hf\.space|githack\.com|github\.io)$/.test(location.hostname);
const feed="https://huggingface.co/buckets/leonayoon/phyrc-2027-rsi/resolve/";
const refreshMs=remote?30000:5000;
const staleSeconds=remote?150:60;
if(location.hostname.endsWith(".hf.space")&&$("direct"))$("direct").hidden=true;
const repo = "https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/";
const archive = remote?feed+"reference/":repo+"5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/media/";
const reels = [
  ["12.15  17:12", "V9.26 양쪽 손목 지지", "95.65초에 양쪽 지지 확인. 첫 소매 0점", "v9-26-18207"],
  ["12.15  20:22", "V10 팔꿈치 접근", "이번 시연의 공통 출발점은 767스텝", "wrist-advance-58a8e35f0fc6"],
  ["12.16  13:55", "V10 두 집게 해제", "놓은 뒤 오른쪽 밑단이 1초에 27 mm 후퇴", "wrist-advance-b1a4a9ce314e"]
];
const stateText = {done:"완료",active:"진행 중",next:"예정",issue:"확인 필요"};
const directions = {
 flat:["가슴 쪽 당김",5,0],down:["가슴 아래쪽 당김",4,3],
 shallow:["아래로 살짝 당김",4.8,1.4],steep:["아래로 깊게 당김",3,4]
};
const runStates = {retrying:"재시도 대기",checking:"사전 점검",running:"실행 중",analyzing:"Ultra 분석 중",finished:"완료",stopped:"중지",error:"오류"};
const runReasons = {all_awards:"착의 득점 항목 45점 확인",prefix_blocked:"공통 동작 재현 실패가 반복됨",time_limit:"시간 한도 도달",pair_limit:"실험 횟수 한도 도달",goal_repeated:"목표 득점 재현",
 no_new_plan:"새로 시험할 조건 없음",stop_requested:"중지 요청",low_disk:"디스크 여유 공간 부족",
 worker_error:"시연 프로세스 오류",model_error:"GPT 응답 또는 검증 오류",interrupted:"실행 중단",
 preflight_error:"사전 점검 실패",setup_error:"환경 준비 실패"};
const goals = {first:"첫 소매",opposite:"반대 소매",neck:"목 통과",shoulders:"어깨와 위팔",front:"V넥 앞면 정렬"};
const sides = {left:"왼쪽",right:"오른쪽",both:"양쪽"};
const awards = {first_sleeve:"첫 소매",second_sleeve:"두 번째 소매",opposite_shoulder:"반대 어깨",neck:"목",
 left_upper_arm:"왼쪽 위팔",right_upper_arm:"오른쪽 위팔",front_orientation:"V넥 앞면"};
const phases = {...goals,release:"집게 해제",grasp:"옷감 파지",pull:"당김"};
const actions = {wait:"추가 관찰",thinking:"판단 중",stop:"중단",proceed:"진행",rescan:"다시 관찰",retry:"다시 시도"};
const stages = {...goals,check:"시작 자세 확인",parent_replay:"이전 득점 동작 재생",replay_success:"이전 득점 동작 재생",awaiting_max:"Max 판단 중",retry:"당김 후 재확인",reset_settle:"두 구간 사이 안정화",startup:"시뮬레이터 준비",approach:"기록 동작 재생",settle:"옷 안정화",elbow_replay:"팔꿈치 접근",
 recheck:"두 손목 재확인",release:"집게 열기",resettle:"밀림 재확인",seek:"파지 위치 찾기",inspect:"시야 변경",
 close:"다시 잡기",test_lift:"천이 따라오는지 확인",pull:"당김 방향 시험",verify:"채점과 영상 검증"};
const reasons = {max_timeout:"Max 응답 시간 초과",max_error:"Max 응답 검증 실패",decision_stop:"Max가 중단 선택",invalid_decision:"허용 범위 밖의 응답",grip_lost:"재생 중 집게가 풀림",grasp_diverged:"원본과 집게 위치 또는 명령 불일치",
 followup_complete:"후속 동작 종료",head_unresolved:"머리 위치 미확인",cloth_unobserved:"옷감 관찰 실패",collar_unobserved:"목둘레 관찰 실패",
 followup_timeout:"후속 동작 시간 초과",reach_stalled:"목표에 접근하지 못함",decision_budget:"판단 횟수 한도 도달",
 calibration_unresolved:"손 위치를 보정하지 못함",wrist_tests_unconfirmed:"두 손목 지지 시험 미통과",wrist_support_lost:"손목에서 옷이 빠짐",
 grip_lost_before_release:"해제 전 잡은 옷을 놓침",probe_out_of_range:"지지 시험 이동 범위 초과",release_unconfirmed:"집게 열림 미확인",
 release_lost:"해제 상태 유지 실패",release_unobserved:"해제 후 손목이 가려짐",continued_retreat:"옷이 계속 손쪽으로 밀림",
 unexpected_close:"탐색 중 집게가 닫힘",neckline_unresolved:"목둘레와 밑단 구분 보류",pinch_unconfirmed:"새 파지 미확인",pinch_lost:"다시 잡은 천이 빠짐",
 lift_unconfirmed:"시험 상승에서 천의 움직임 미확인",arm_retreat:"한쪽 옷감이 15 mm 넘게 후퇴",cloth_stalled:"두 세트 연속 옷감 이동 부족",
 pull_complete:"여섯 세트 종료",recheck_timeout:"20초 안에 시작 조건 미충족",focus_timeout:"조작 시간 종료",focus_limit:"조작 시간 종료",
 arm_support_unobserved:"한쪽 팔의 지지를 볼 수 없음",observer_closed:"관찰 중인 집게가 닫힘",base_clearance:"두 로봇 간격 부족",
 path_blocked:"팔이나 다른 집게가 경로를 가림",worker_error:"실행 로그 확인",error:"실행 로그 확인",interrupted:"실행 중단",skipped:"첫 환경의 시작 오류"};
const decisions = {waiting:"양쪽 손목의 지지 상태를 확인하고 두 집게를 엽니다.",
 diverged:"이전 득점 항목이나 첫 소매를 통과한 팔이 달라 비교에서 제외했습니다.",
 incomplete:"두 시연 중 하나 이상이 끝까지 진행되지 않았습니다.",
 unmeasured:"비교할 측정값이나 동작 기록이 부족합니다.",prior:"당기기 전에 소매 점수가 발생해 비교에서 제외했습니다.",
 unverified:"점수와 실행 기록을 다시 확인하세요.",mismatch:"두 시작 자세의 차이가 30 mm를 넘었습니다. 자세를 다시 맞춰야 합니다.",
 no_gain:"두 조건 모두 분기 후 추가 득점이 없습니다.",
 tie:"두 조건의 추가 점수가 같습니다.",
 A:"A에서 더 많은 점수를 얻었습니다.",
 B:"B에서 더 많은 점수를 얻었습니다."};
function verdict(p){
 if(p.pending)return p.lanes.A.status==="error"||p.lanes.B.status==="error"?"실행 오류로 영상 공개를 보류했습니다.":"검증된 영상과 결과만 공개합니다. 아직 공개된 영상이 없습니다.";
 if(p.plan?.parent)return decisions[p.decision];
 const sleeve={A:"A의 추가 소매 점수가 높습니다.",B:"B의 추가 소매 점수가 높습니다.",
  no_gain:"두 조건 모두 추가 소매 점수가 없습니다.",tie:"두 조건의 추가 소매 점수가 같습니다."};
 return sleeve[p.decision]||decisions[p.decision];
}
let data = {pairs:[]}, chosen="", filter="all", last="";
const plan = {id:"n01",decision:"waiting",lanes:{A:{status:"queued"},B:{status:"queued"}}};
const lanes=["A","B"];
const make=(tag,cls,txt)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e};
const current=()=>data.pairs.find(p=>p.id===chosen)||data.pairs.at(-1)||plan;
const terminal=r=>["finished","stopped","error"].includes(r.status);
function objective(target){
 const name=goals[target?.stage]||goals.first;
 if(["neck","front"].includes(target?.stage))return name;
 return target?.side&&sides[target.side]?name+" / 착용자 "+sides[target.side]:name;
}
function renderOrigin(p){
 const parent=p.plan?.parent,el=$("origin");
 el.hidden=!parent&&!p.plan?.objective;
 el.replaceChildren(make("strong","",objective(p.plan?.objective)));
 if(!parent)return;
 const label=parent.pair+" "+parent.lane+" "+(parent.step/20).toFixed(2)+"초에서 분기";
 if(data.pairs.some(row=>row.id===parent.pair)){
  const jump=make("button","jump",label+" ↗");
  jump.onclick=()=>showPair(parent.pair);
  el.append(jump);
 }else el.append(make("span","",label));
}
function score(lane){
 if(!Number.isInteger(lane.dressing_points))return "";
 const base="착의 "+lane.dressing_points+" / 45점";
 const compared=lane.retained!==false&&Number.isInteger(lane.branch_at);
 return compared&&Number.isInteger(lane.added_points)?base+"　분기 후 +"+lane.added_points+"점":base;
}
function renderScore(key,lane,p){
 const label=score(lane),box=$("score"+key);
 box.hidden=!label;
 if(!label)return;
 box.replaceChildren(make("strong","",label));
 if(typeof lane.cp3_success==="boolean"){
  box.append(make("span","tag "+(lane.cp3_success?"done":"next"),lane.cp3_success?"CP3 착의 성공":"CP3 성공 조건 미충족"));
 }
 if(p.plan?.parent&&typeof lane.retained==="boolean"){
  box.append(make("span","tag "+(lane.retained?"done":"issue"),lane.retained?"이전 득점 재현":"재현 실패"));
 }
 const items=(lane.items||[]).filter(item=>Object.hasOwn(awards,item)).map(item=>{
  const added=lane.added_items?.includes(item)?"+ ":"";
  const hand=item==="first_sleeve"&&sides[lane.first_arm]?"("+sides[lane.first_arm]+")":"";
  return added+awards[item]+hand;
 }).filter(Boolean);
 if(items.length)box.append(make("p","",items.join(" / ")));
}
function boundary(p,key){
 const lane=p.lanes[key];
 const at=p.plan?.parent?lane.branch_at:lane.branch_at??lane.pull_at;
 return Number.isInteger(lane.step)&&at>=lane.step?null:at;
}
function condition(pair,key){
 const cfg=pair.plan?.lanes?.[key];
 if(pair.plan?.parent){
  const settings=cfg?["angle "+cfg.angle,"offset "+cfg.offset+" mm","lift "+cfg.lift+" mm"].join(" / "):"";
  return {title:goals[pair.plan.objective?.stage]||"후속 조작",vectorLabel:settings,extra:"",follow:true};
 }
 const [direction,chest,down]=directions[cfg?.angle]||directions[key==="A"?"flat":"down"];
 const vectorLabel="가슴 쪽 "+chest+" mm"+(down?" + 아래 "+down+" mm":"");
 if(!cfg)return {title:direction,chest,down,vectorLabel,extra:""};
 const offset=cfg.offset;
 const aim=offset===0?"중앙":(offset>0?"착용자 왼쪽 ":"착용자 오른쪽 ")+Math.abs(offset)+" mm";
 const extra="파지 목표 "+aim+" / 시험 상승 "+cfg.lift+" mm";
 const {A,B}=pair.plan.lanes;
 const title=A.offset!==B.offset?aim+" 파지":A.lift!==B.lift?"시험 상승 "+cfg.lift+" mm":direction;
 return {title,chest,down,vectorLabel,extra};
}
function compareTitle(p){
 if(p.plan?.parent)return "후속 조작 비교";
 if(!p.plan)return "당김 방향 비교";
 const {A,B}=p.plan.lanes;
 const changes=[["angle","당김 방향"],["offset","파지 위치"],["lift","시험 상승폭"]]
  .filter(([k])=>A[k]!==B[k]).map(([,name])=>name);
 return changes.length?changes.join(" / ")+" 비교":"같은 조건 재현";
}
function showPair(id){
 chosen=id;
 render();
 $("compare").scrollIntoView();
}
function renderRun(){
 const r=data.rsi;
 $("monitor").hidden=!r;
 $("intro").classList.toggle("compact",!!r);
 if(!r)return;
 const closed=terminal(r);
 const stale=!closed&&Date.now()/1000-Math.max(r.updated||0,data.updated||0)>staleSeconds;
 $("runStatus").className="tag "+(stale||r.status==="error"?"issue":closed?"done":"active");
 $("runStatus").textContent=stale?"갱신 지연":runStates[r.status]||r.status;
 $("runClock").textContent=[r.started&&"시작 "+kst(r.started),
   r.retry_at&&!closed?"재시도 "+kst(r.retry_at):closed&&r.updated?"종료 "+kst(r.updated):r.deadline&&"한도 "+kst(r.deadline)].filter(Boolean).join("  /  ")+" KST";
 $("runPair").textContent=r.pair?r.pair+"　"+(goals[r.objective?.stage]||goals.first):"준비 중";
 $("runCount").textContent=r.limit?r.completed+" / "+r.limit+"쌍":r.completed+"쌍 · 계속";
 const now=data.pairs.find(row=>row.id===r.pair), ticks=$("ticks");
 if(ticks){
  ticks.hidden=!now||!!now.finished;
  ticks.replaceChildren();
  if(!ticks.hidden){
   const n=now.plan?.parent?.step||3692;
   for(const k of lanes){
    const l=now.lanes[k],step=l.step||0;
    const block=make("div","tick"), heading=make("div","tickHeading");
    heading.append(make("b","",k),make("span","",note(l)),make("strong","",step.toLocaleString("ko-KR")+"틱"));
    block.append(heading);
    if(step<n&&l.status==="running"){
     const bar=make("progress");bar.max=n;bar.value=step;
     bar.setAttribute("aria-label",k+" 공통 동작 재생");
     block.append(bar,make("small","","공통 동작 "+Math.floor(step/n*100)+"% · "+(step/20).toFixed(1)+" / "+(n/20).toFixed(1)+"초"));
    }
    ticks.append(block);
   }
  }
 }
 const best=$("best");
 best.replaceChildren();
 if(r.best){
  const label=r.best.pair+" "+r.best.lane+"　"+r.best.points+"점";
  if(data.pairs.some(p=>p.id===r.best.pair)){
   const jump=make("button","jump",label+" ↘");
   jump.onclick=()=>showPair(r.best.pair);
   best.append(jump);
  }else best.textContent=label;
 }else best.textContent="기록 없음";
 const info=[runReasons[r.reason]||r.reason,r.lesson&&"최근 분석　"+r.lesson].filter(Boolean).join(" / ");
 $("runNote").hidden=!info;
 $("runNote").textContent=info;
}
function localPath(v) {
 if(remote)return /^media\/n[0-9]{2,10}\/[AB]\.mp4$/.test(v)?feed+v:"";
 return /^media\/[A-Za-z0-9_-]+\/[AB]\.(mp4|jpg)$/.test(v)?v:"";
}
function kst(epoch){
 return new Date((epoch+9*3600)*1000).toISOString().slice(5,16).replace("-",".").replace("T"," ");
}
function state(lane){
 if(lane.stale||lane.retained===false)return "issue";
 return ({running:"active",done:"done",queued:"next"})[lane.status]||"issue";
}
function note(lane){
 if(lane.stale)return "관측 갱신 지연. 서버 상태 확인";
 if(remote&&lane.status==="done"&&!lane.video)return "검증 대기";
 if(lane.status==="queued")return "실행 대기";
 if(lane.status==="running")return lane.max?.action==="thinking"?"Max 판단 중":stages[lane.stage]||"시작 준비";
 const outcome=score(lane)?(lane.retained===false?"이전 득점 재현 실패":""):
  (lane.status==="done" && Number.isInteger(lane.new_sleeve)) ? "새 소매 점수 "+lane.new_sleeve+"점" : "";
 const reason=reasons[lane.reason]||reasons[lane.status]||lane.reason||"";
 return [outcome,reason].filter(Boolean).join(" / ")||(score(lane)?"검증 완료":"검증 기록 확인");
}
function vector(key,move){
 const {chest,down,vectorLabel}=move;
 const x=128+chest*37,y=50+down*37,color=key==="A"?"#86aaff":"#ffdb44";
 function svg(tag,attrs,txt){
  const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [attr,v] of Object.entries(attrs))node.setAttribute(attr,v);
  if(txt)node.textContent=txt;
  return node;
 }
 const chart=svg("svg",{viewBox:"0 0 480 230",role:"img","aria-label":vectorLabel+" 방향 개념도"});
 chart.append(svg("path",{d:"M128 50H410 M128 50V202",stroke:"#8b9bb2","stroke-dasharray":"5 6",fill:"none"}),
  svg("text",{x:412,y:56},"가슴"),svg("text",{x:112,y:221},"아래"),svg("text",{x:16,y:55},"목둘레 옆"),
  svg("text",{x:191,y:33,"font-size":19},chest+" mm"));
 if(down)chart.append(svg("path",{d:"M"+x+" 50V"+y,stroke:"#9aabca","stroke-dasharray":"4 6"}),
  svg("text",{x:x+14,y:56+down*18,"font-size":18},down+" mm"));
 chart.append(svg("path",{d:"M128 50L"+x+" "+y,stroke:color,"stroke-width":5}),
  svg("path",{transform:"translate("+x+" "+y+") rotate("+Math.atan2(down,chest)*180/Math.PI+")",d:"M8 0L-13 -10V10Z",fill:color}),
  svg("circle",{cx:128,cy:50,r:7,fill:"white"}));
 return chart;
}
function targetGraphic(p){
 const target=p.plan.objective,box=make("div","targetGraphic");
 const detail={opposite:"반대편 소매를 가슴 쪽으로 당김",neck:"옷깃을 들어 머리 뒤로 넘김",
  shoulders:"옷이 덜 올라간 쪽의 어깨와 위팔을 덮음",front:"앞면을 펼치고 V넥 방향을 확인"};
 box.append(make("small","","조작 목표"),make("strong","",objective(target)),make("p","",detail[target?.stage]||"이전 득점 동작부터 재현"));
 return box;
}
function renderLane(key,lane,p){
 const move=condition(p,key),m=remote?null:lane.max;
 renderScore(key,lane,p);
 $("title"+key).textContent=move.title;
 $("move"+key).textContent=move.vectorLabel;
 $("target"+key).hidden=!move.extra;
 $("target"+key).textContent=move.extra;
 $("max"+key).hidden=!m;
 if(m){
  const label=["Max",phases[m.phase]||m.phase,lane.status==="error"&&m.action==="thinking"?"확인 실패":actions[m.action]||m.action].join("  /  ");
  $("max"+key).replaceChildren(make("strong","",label),make("span","",m.count+"회"),make("p","",m.note||""));
 }
 const panel=$("panel"+key), path=localPath(lane.video), preview=remote?"":localPath(lane.preview);
 const kind=p.id+":"+ (path||preview||move.vectorLabel);
 if(panel.dataset.kind!==kind){
  panel.dataset.kind=kind;
  panel.replaceChildren();
  if(path){
   const v=make("video");v.src=path;v.controls=true;v.playsInline=true;v.preload="metadata";v.id="video"+key;
   v.setAttribute("aria-label",key+" 시연");
   v.onerror=()=>{$("detail"+key).textContent="영상 로드 실패. 목록에서 원본을 확인하세요."};
   panel.append(v);
  } else if(preview) {
   let img=make("img");img.alt=key+" 최근 관측";panel.append(img);
  } else panel.append(move.follow?targetGraphic(p):vector(key,move));
 }
 if(!path&&preview){
  const img=panel.querySelector("img"), stamp=preview+"?s="+lane.step;
  if(img.getAttribute("src")!==stamp)img.src=stamp;
 }
 const s=state(lane);
 $("tag"+key).className="tag "+s;
 $("tag"+key).textContent=stateText[s];
 const parts=[note(lane)];
 if(lane.step>0)parts.push(lane.step.toLocaleString("ko-KR")+"틱 · "+(lane.step/20).toFixed(1)+"초");
 if(lane.pull_sets)parts.push(move.follow?"경유점 "+lane.pull_sets+"개":"당김 "+lane.pull_sets+"세트");
 $("detail"+key).textContent=parts.join("  /  ");
 const bar=$("bar"+key);bar.hidden=remote||s!=="active";
 bar.max=p.plan?.parent?p.plan.parent.step+1200:5292;
 bar.value=lane.step||0;
}
function openVideo(title,path){
 $("warn").hidden=true;$("filmTitle").textContent=title;
 $("source").href=path;$("film").src=path;
 $("viewer").showModal();$("film").play().catch(()=>{$("warn").hidden=false});
}
function reel(i){openVideo(reels[i][1],archive+reels[i][3]+".mp4")}
function renderList(){
 const list=$("list"), frag=document.createDocumentFragment();
 function row(stamp,title,noteText,mode,btn,fn){
  if(filter!=="all"&&filter!==mode)return;
  const el=make("div","item"),act=make("div"),status=make("div");
  status.append(make("span","tag "+mode,stateText[mode]));
  if(fn){const b=make("button","",btn);b.onclick=fn;act.append(b)}
  el.append(make("div","id",stamp),make("strong","",title),make("div","note",noteText),status,act);frag.append(el);
 }
 reels.forEach(([stamp,title,n],i)=>row(stamp,title,n,"done","▶ 참고",()=>reel(i)));
 for(const p of data.pairs.length?data.pairs:[plan]){
  for(const k of lanes){
   const l=p.lanes[k], path=localPath(l.video), move=condition(p,k), title=p.id+" "+k+"　"+move.title;
   const details=[score(l),l.status==="queued"?move.vectorLabel:note(l),move.extra];
   row(l.started?kst(l.started):p.started?"대기":"다음 실행",title,details.filter(Boolean).join(" / "),state(l),path?"▶ 재생":"비교 보기",()=>{
    if(path)openVideo(title,path);else showPair(p.id);
   });
  }
  const status=p.decision==="waiting"?"next":["A","B","tie","no_gain"].includes(p.decision)?"done":"issue";
  row(p.finished?kst(p.finished):"실행 후",p.id+"　시작 자세와 득점 비교",status==="next"?"두 자세의 차이와 추가 점수 확인":verdict(p),status,"비교 보기",()=>showPair(p.id));
  if(p.review){
   row("분석 완료",p.id+"　Ultra 분석",p.review.lesson,"done","가설 확인",()=>showPair(p.id));
  }else if(data.rsi?.pair===p.id&&data.rsi.status==="analyzing"){
   row("분석 중",p.id+"　Ultra 분석","두 시연의 차이와 다음 실험 조건 검토","active","비교 보기",()=>showPair(p.id));
  }
 }
 if(data.rsi&&!terminal(data.rsi)&&(!data.rsi.limit||data.rsi.completed+Number(data.rsi.status==="running")<data.rsi.limit)){
  const last=data.pairs.at(-1);
  row("다음 단계","다음 A/B 실험",last?.review?.hypothesis||"분석 결과를 바탕으로 다음 조건 선택","next");
 }
 row("후속 검증","처음부터 재현","기록 동작을 재생하지 않고 픽업부터 검증하는 별도 실험","next");
 if(!frag.childNodes.length)frag.append(make("p","none","해당 상태의 기록이 없습니다."));
 list.replaceChildren(frag);
}
function render(){
 renderRun();
 const p=current(),live=data.live,stale=live&&p.started&&data.updated&&Date.now()/1000-data.updated>staleSeconds&&p.decision==="waiting";
 renderOrigin(p);
 $("compareTitle").textContent=p.id+"　"+compareTitle(p);
 const fallback=remote?"A와 B는 같은 출발점에서 한 가지 조건만 바꿉니다. 영상은 두 시연의 검증이 끝나면 표시됩니다.":p.plan?.parent?"이전 득점 동작을 재현한 뒤 두 조건을 비교합니다.":p.plan?"R0가 목둘레 옆을 잡고 0.5초에 5 mm씩 당깁니다.":"R0가 목둘레 옆을 잡고 0.5초에 5 mm씩 당겨 첫 소매 5점을 목표로 합니다.";
 $("explain").textContent=p.plan?.hypothesis||fallback;
 $("review").hidden=!p.review;
 $("lesson").textContent=p.review?.lesson||"";
 $("next").textContent=p.review?.hypothesis||"";
 $("next").hidden=$("nextLabel").hidden=!p.review?.hypothesis;
 const options=$("select");
 $("pairLabel").hidden=data.pairs.length<2;
 if(options.dataset.ids!==JSON.stringify(data.pairs.map(v=>v.id))){
  options.dataset.ids=JSON.stringify(data.pairs.map(v=>v.id));options.replaceChildren();
  options.add(new Option("최신 자동 선택",""));
  for(const v of [...data.pairs].reverse())options.add(new Option(v.id,v.id));
 }
 options.value=chosen;
 const updated=Math.max(data.updated||0,data.rsi?.updated||0);
 $("connection").textContent=(remote?"최근 갱신":live?"서버 화면":"저장소 공개 기록")+(updated?" / "+kst(updated)+" KST":"");
 const both=p.lanes, sts=lanes.map(k=>state(both[k]));
 const finished=p.decision!=="waiting", ok=["A","B","tie","no_gain"].includes(p.decision);
 const s=stale?"issue":finished?ok?"done":"issue":sts.includes("active")?"active":sts.includes("issue")?"issue":"next";
 $("status").className="status "+s;
 $("status").textContent=stale?"갱신 지연":s==="next"?"실행 전":stateText[s];
 for(const k of lanes)renderLane(k,both[k],p);
 $("outcome").querySelector("strong").textContent=finished?"비교 결과":p.started?"진행 상황":"다음 단계";
 const msg=finished?verdict(p):p.started?"두 시연이 종료되면 시작 자세와 분기 이후 추가 점수를 비교합니다.":decisions.waiting;
 $("verdict").textContent=(stale?"마지막 연결 상태입니다. 서버를 확인하세요.":msg)+(p.max_delta_mm!==undefined?" 최대 위치 차이 "+p.max_delta_mm+" mm":"");
 $("both").hidden=!lanes.every(k=>localPath(both[k].video)&&Number.isInteger(boundary(p,k)));
 $("mode").textContent="착의 점수는 픽업 5점을 제외한 로컬 평가입니다. "+(p.mode==="memory_wait"?"GPU 여유 부족으로 B는 A 종료 후 실행합니다. ":p.mode==="serial"?"순차 실행. ":"")+
  (remote?"진행 수치는 약 30초마다 갱신됩니다. 영상은 3배속입니다.":live?"서버 로컬 화면은 5초마다 갱신됩니다. 영상은 3배속입니다.":"서버에서 진행 상황을 확인하고, 검토를 마친 영상만 이곳에 공개합니다.");
 renderList();
}
for(const k of lanes){
 const e=make("article","lane");
 function field(tag,id,cls){
  const el=make(tag,cls);el.id=id+k;return el;
 }
 const header=make("header"),h=make("h3"),desc=make("div","desc"),bar=field("progress","bar");
 bar.setAttribute("aria-label","최대 시뮬레이션 스텝 대비 진행");bar.max=5292;bar.hidden=true;
 h.append(make("b","",k),field("span","title"));
 header.append(h,field("span","tag"));
 desc.append(field("div","score","score"),field("div","move"),field("div","target","details"),field("div","detail","details"),bar,field("div","max","max"));
 e.append(header,field("div","panel","panel"),desc);
 $("lanes").append(e);
}
$("both").onclick=()=>{
 const p=current();
 for(const k of lanes){
  const v=$("video"+k);
  v.currentTime=boundary(p,k)/60;
  v.play().catch(()=>{$("mode").textContent="자동 재생이 제한된 경우 각 영상에서 재생을 눌러주세요."});
 }
};
$("select").onchange=e=>{chosen=e.target.value;render()};
$("close").onclick=()=>$("viewer").close();
$("viewer").onclose=()=>{$("film").pause();$("film").removeAttribute("src");$("film").load()};
$("film").onerror=()=>{$("warn").hidden=false};
document.querySelector(".reference").onclick=()=>reel(2);
document.querySelectorAll(".filters button").forEach(b=>b.onclick=()=>{
 filter=b.dataset.key;document.querySelectorAll(".filters button").forEach(e=>e.setAttribute("aria-pressed",String(e===b)));renderList();
});
let timer,loading=false;
async function refresh(){
 if(loading)return;
 clearTimeout(timer);
 loading=true;
 try{
  const url=remote?feed+"gallery.json?t="+Date.now():"gallery.json";
  const response=await fetch(url,{cache:"no-store",credentials:"omit",signal:AbortSignal.timeout?.(15000)});
  if(!response.ok)throw Error();
  const body=await response.text();
  const next=JSON.parse(body);
  if(!Array.isArray(next.pairs))throw Error();
  if(last!==body||$("connection").textContent.startsWith("기록 불러오기 실패")||
      (data.live&&data.updated&&Date.now()/1000-data.updated>staleSeconds)){
   data=next;render();last=body;
  }
 }catch{
  $("connection").textContent="기록 불러오기 실패 / "+(last?"이전 화면 유지":"재시도 중");
 }finally{
  loading=false;
  if(!document.hidden&&(remote||data.live||!last))timer=setTimeout(refresh,refreshMs);
 }
}
document.addEventListener("visibilitychange",()=>{if(document.hidden)clearTimeout(timer);else refresh()});
window.addEventListener("online",refresh);
render();refresh();
