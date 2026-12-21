"use strict";
const $ = id => document.getElementById(id);
const repo = "https://raw.githack.com/leonyoon-3dai/PhyRC_2027_phase1/";
const archive = repo+"5c15e416a686de33bcaca120326fe73fd32e7a36/docs/initial-experiment/cp3-dec14/media/";
const reels = [
  ["12.15  17:12", "V9.26 양쪽 손목 지지", "95.65초에 양쪽 지지 확인. 첫 소매 0점", "v9-26-18207"],
  ["12.15  20:22", "V10 팔꿈치 접근", "이번 시연의 공통 출발점은 767스텝", "wrist-advance-58a8e35f0fc6"],
  ["12.16  13:55", "V10 두 집게 해제", "놓은 뒤 오른쪽 밑단이 1초에 27 mm 후퇴", "wrist-advance-b1a4a9ce314e"]
];
const stateText = {done:"완료",active:"진행 중",next:"예정",issue:"확인 필요"};
const moves = {A:["가슴 쪽 당김","가슴 쪽 5 mm"],B:["가슴 아래쪽 당김","가슴 쪽 4 mm + 아래 3 mm"]};
const stages = {reset_settle:"두 구간 사이 안정화",startup:"시뮬레이터 준비",approach:"기록 동작 재생",settle:"옷 안정화",elbow_replay:"팔꿈치 접근",
 recheck:"두 손목 재확인",release:"두 집게 열기",resettle:"밀림 재확인",seek:"목둘레 찾기",inspect:"시야 변경",
 close:"다시 잡기",test_lift:"천이 따라오는지 확인",pull:"당김 방향 시험",verify:"채점과 영상 검증"};
const reasons = {grip_lost:"재생 중 집게가 풀림",grasp_diverged:"원본과 집게 위치 또는 명령 불일치",
 calibration_unresolved:"손 위치를 보정하지 못함",wrist_tests_unconfirmed:"두 손목 지지 시험 미통과",wrist_support_lost:"손목에서 옷이 빠짐",
 grip_lost_before_release:"해제 전 잡은 옷을 놓침",probe_out_of_range:"지지 시험 이동 범위 초과",release_unconfirmed:"집게 열림 미확인",
 release_lost:"해제 상태 유지 실패",release_unobserved:"해제 후 손목이 가려짐",continued_retreat:"옷이 계속 손쪽으로 밀림",
 unexpected_close:"탐색 중 집게가 닫힘",neckline_unresolved:"목둘레와 밑단 구분 보류",pinch_unconfirmed:"새 파지 미확인",pinch_lost:"다시 잡은 천이 빠짐",
 lift_unconfirmed:"시험 상승에서 천의 움직임 미확인",arm_retreat:"한쪽 옷감이 15 mm 넘게 후퇴",cloth_stalled:"두 세트 연속 옷감 이동 부족",
 pull_complete:"여섯 세트 종료",recheck_timeout:"20초 안에 시작 조건 미충족",focus_timeout:"조작 시간 종료",focus_limit:"조작 시간 종료",
 arm_support_unobserved:"한쪽 팔의 지지를 볼 수 없음",observer_closed:"관찰 중인 집게가 닫힘",base_clearance:"두 로봇 간격 부족",
 path_blocked:"팔이나 다른 집게가 경로를 가림",worker_error:"실행 로그 확인",error:"실행 로그 확인",interrupted:"실행 중단",skipped:"첫 환경의 시작 오류"};
const decisions = {waiting:"양쪽 손목의 지지 상태를 확인하고 두 집게를 엽니다.",
 incomplete:"두 방식의 당김을 모두 확인하지 못했습니다. 중단 지점을 먼저 확인하세요.",
 unmeasured:"비교할 위치 측정이나 당김 기록이 부족합니다.",prior:"당기기 전에 소매 점수가 발생해 방향 비교에서 제외했습니다.",
 unverified:"점수와 실행 기록을 다시 확인하세요.",mismatch:"두 시작 자세의 차이가 30 mm를 넘었습니다. 자세를 다시 맞춰야 합니다.",
 no_gain:"두 방향 모두 새 소매 점수는 0점입니다. 소매와 주먹의 위치를 다시 확인하세요.",
 tie:"두 방향의 소매 점수가 같습니다. 추가 실행에서 같은 점수가 나오는지 확인하세요.",
 A:"A에서 더 많은 소매 점수를 얻었습니다. 다른 시작 자세에서 재확인이 필요합니다.",
 B:"B에서 더 많은 소매 점수를 얻었습니다. 다른 시작 자세에서 재확인이 필요합니다."};
let data = {pairs:[]}, chosen="", filter="all", last="";
const plan = {id:"n01",decision:"waiting",lanes:{A:{status:"queued"},B:{status:"queued"}}};
const lanes=["A","B"];
const make=(tag,cls,txt)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e};
const current=()=>data.pairs.find(p=>p.id===chosen)||data.pairs.at(-1)||plan;
function localPath(v) {
 return /^media\/[A-Za-z0-9_-]+\/[AB]\.(mp4|jpg)$/.test(v)?v:"";
}
function kst(epoch){
 return new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Seoul",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}).format(epoch*1000).replace("-",".");
}
function state(lane){
 if(lane.stale)return "issue";
 return ({running:"active",done:"done",queued:"next"})[lane.status]||"issue";
}
function note(lane){
 if(lane.stale)return "관측 갱신 지연. 서버 상태 확인";
 if(lane.status==="queued")return "실행 대기";
 if(lane.status==="running")return stages[lane.stage]||"시작 준비";
 const outcome = (lane.status==="done" && Number.isInteger(lane.new_sleeve)) ? "새 소매 점수 "+lane.new_sleeve+"점" : "";
 const reason=reasons[lane.reason]||reasons[lane.status]||lane.reason||"";
 return [outcome,reason].filter(Boolean).join(" / ")||"검증 기록 확인";
}
function vector(key){
 const a=key==="A",x=a?348:304,y=a?50:182,c=a?"#86aaff":"#ffdb44";
 return '<svg viewBox="0 0 480 230" role="img" aria-label="'+moves[key][1]+' 방향 개념도">'+
 '<path d="M128 50H410 M128 50V202" stroke="#8b9bb2" stroke-dasharray="5 6" fill="none"/>'+
 '<g font-size="16"><text x="412" y="56">가슴</text><text x="112" y="221">아래</text><text x="16" y="55">목둘레 옆</text></g>'+
 (a?'':'<path d="M304 50V182" stroke="#9aabca" stroke-dasharray="4 6"/><text x="318" y="125" font-size="18">3 mm</text>')+
 '<text x="206" y="33" font-size="19">'+(a?5:4)+' mm</text>'+
 '<path d="M128 50L'+x+' '+y+'" stroke="'+c+'" stroke-width="5"/>'+
 '<path transform="translate('+x+' '+y+') rotate('+(a?0:36.87)+')" d="M8 0L-13 -10V10Z" fill="'+c+'"/>'+
 '<circle cx="128" cy="50" r="7" fill="white"/></svg>';
}
function renderLane(key,lane,id){
 const panel=$("panel"+key), path=localPath(lane.video), preview=localPath(lane.preview);
 const kind=id+":"+ (path||preview||"scheme");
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
  } else panel.innerHTML=vector(key);
 }
 if(!path&&preview){
  const img=panel.querySelector("img"), stamp=preview+"?s="+lane.step;
  if(img.getAttribute("src")!==stamp)img.src=stamp;
 }
 const s=state(lane);
 $("tag"+key).className="tag "+s;
 $("tag"+key).textContent=stateText[s];
 const parts=[note(lane)];
 if(lane.step>0)parts.push((lane.step/20).toFixed(1)+"초");
 if(lane.pull_sets)parts.push("당김 "+lane.pull_sets+"세트");
 $("detail"+key).textContent=parts.join("  /  ");
 const bar=$("bar"+key);bar.hidden=s!=="active";bar.value=lane.step||0;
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
   const l=p.lanes[k], path=localPath(l.video),title=p.id+" "+k+"　"+moves[k][0];
   row(l.started?kst(l.started):p.started?"대기":"다음 실행",title,l.status==="queued"?moves[k][1]:note(l),state(l),path?"▶ 재생":"비교 보기",()=>{
    if(path)openVideo(title,path);else{chosen=p.id;render();$("compare").scrollIntoView()}
   });
  }
  const status=p.decision==="waiting"?"next":["A","B","tie","no_gain"].includes(p.decision)?"done":"issue";
  row(p.finished?kst(p.finished):"실행 후",p.id+"　시작 자세와 득점 비교",status==="next"?"두 자세의 차이와 새 소매 점수 확인":decisions[p.decision],status,"비교 보기",()=>{chosen=p.id;render();$("compare").scrollIntoView()});
 }
 row("후속 검증","처음부터 재현","재생 없이 픽업과 첫 소매 달성. 이번 실행 범위 밖","next");
 if(!frag.childNodes.length)frag.append(make("p","none","해당 상태의 기록이 없습니다."));
 list.replaceChildren(frag);
}
function render(){
 const p=current(),live=data.live,stale=live&&data.updated&&Date.now()/1000-data.updated>60&&p.decision==="waiting";
 const options=$("select");
 $("pairLabel").hidden=data.pairs.length<2;
 if(options.dataset.ids!==JSON.stringify(data.pairs.map(v=>v.id))){
  options.dataset.ids=JSON.stringify(data.pairs.map(v=>v.id));options.replaceChildren();
  for(const v of data.pairs)options.add(new Option(v.id,v.id));
 }
 options.value=p.id;
 $("connection").textContent=(live?"서버 화면":"저장소 공개 기록")+(data.updated?" / "+kst(data.updated)+" KST":"");
 const both=p.lanes, sts=lanes.map(k=>state(both[k]));
 const finished=p.decision!=="waiting", ok=["A","B","tie","no_gain"].includes(p.decision);
 const s=stale?"issue":finished?ok?"done":"issue":sts.includes("active")?"active":sts.includes("issue")?"issue":"next";
 $("status").className="status "+s;
 $("status").textContent=stale?"갱신 지연":s==="next"?"실행 전":stateText[s];
 for(const k of lanes)renderLane(k,both[k],p.id);
 $("outcome").querySelector("strong").textContent=finished?"비교 결과":p.started?"진행 상황":"다음 단계";
 const msg=finished?decisions[p.decision]:p.started?"두 시연이 종료되면 시작 자세와 새 소매 점수를 비교합니다.":decisions.waiting;
 $("verdict").textContent=(stale?"마지막 연결 상태입니다. 서버를 확인하세요.":msg)+(p.max_delta_mm!==undefined?" 최대 위치 차이 "+p.max_delta_mm+" mm":"");
 $("both").hidden=!lanes.every(k=>localPath(both[k].video)&&Number.isInteger(both[k].pull_at));
 $("mode").textContent= (p.mode==="memory_wait"?"GPU 여유 부족으로 B는 A 종료 후 실행합니다. ":p.mode==="serial"?"순차 실행. ":"")+
  (live?"서버 로컬 화면은 5초마다 갱신됩니다. 영상은 3배속입니다.":"서버에서 진행 상황을 확인하고, 검토를 마친 영상만 이곳에 공개합니다.");
 renderList();
}
for(const k of lanes){
 const e=make("article","lane");
 e.innerHTML='<header><h3><b>'+k+'</b>'+moves[k][0]+'</h3><span id="tag'+k+'"></span></header><div class="panel" id="panel'+k+'"></div><div class="desc">'+moves[k][1]+'<div class="details" id="detail'+k+'"></div><progress id="bar'+k+'" aria-label="최대 시뮬레이션 스텝 대비 진행" max="5292" hidden></progress></div>';
 $("lanes").append(e);
}
$("both").onclick=()=>{
 const p=current();
 for(const k of lanes){
  const v=$("video"+k);
  v.currentTime=p.lanes[k].pull_at/60;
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
async function refresh(){
 try{
  const response=await fetch("gallery.json",{cache:"no-store"});
  if(!response.ok)throw Error();
  const body=await response.text();
  if(last!==body||$("connection").textContent.startsWith("기록 불러오기 실패")){data=JSON.parse(body);render();last=body}
  else if(data.live && data.updated && Date.now()/1000-data.updated>60)render();
 }catch{
  $("connection").textContent="기록 불러오기 실패 / 이전 화면 유지";
 }
 if(data.live||!last)setTimeout(refresh,5000);
}
render();refresh();
