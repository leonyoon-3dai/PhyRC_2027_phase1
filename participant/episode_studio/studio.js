const cameras = ['overview', 'robot_1_head', 'robot_0_head', 'robot_1_wrist', 'robot_0_wrist'];
const phases = {
  idle: '시작 대기', queued: '입력 대기열', opening: '시뮬레이터 시작 중', ready: '지시 대기',
  starting:'시뮬레이터 시작 중', active:'지시 대기', finishing:'에피소드 마감 중', discarded:'저장 없이 종료', failed:'문제 확인 필요',
  parsing: '입력 해석 중', running: '시뮬레이션 진행 중', saving: '에피소드 저장 중',
  saved: '저장 완료', stopped: '정지', error: '문제 확인 필요', ending: '에피소드 마감 중'
};
const labels = {
  submitted: '입력 접수', queued: '입력 접수', parsing: 'GPT 해석', command: '제어 입력',
  action: '제어 입력', result: '시뮬레이터 응답', step: '전이', finished: '완료',
  saved: '저장 완료', uploaded: 'HF 백업 완료', error: '문제 기록', started: '에피소드 시작',
  opened: '에피소드 시작', discarded: '에피소드 종료', accepted:'입력 검증',
  command_queued:'입력 접수', command_started:'입력 처리', command_parsed:'지시 해석',
  command_ack:'명령 응답', command_error:'문제 기록', episode_phase:'에피소드 상태'
};
const telemetry = [
  ['base_position', '베이스 위치', 'm'],
  ['base_yaw', '베이스 방향', '°'],
  ['lift', '리프트 높이', 'm'],
  ['extension', '팔 길이', 'm'],
  ['wrist_yaw', '손목 좌우', 'rad'],
  ['wrist_pitch', '손목 굽힘', 'rad'],
  ['wrist_roll', '손목 롤', 'rad'],
  ['gripper_joint_positions', '그리퍼 관절', 'rad']
];
const byId = id => document.getElementById(id);
const messages = byId('messages');
const events = byId('events');
let after = 0;
let currentFrame = '';
let frameRequest = '';
let pending = false;
let retry = null;
const displayedCommands = new Set();

function valueText(value) {
  if (Array.isArray(value)) return value.map(valueText).join(', ');
  if (typeof value === 'number' && Number.isFinite(value)) return value.toFixed(3);
  return typeof value === 'string' ? value : '—';
}

function numberOrEmpty(value) {
  return Number.isFinite(value) ? String(value) : '—';
}

function appendMessage(message, kind = '', id = null) {
  if (!message || (id && displayedCommands.has(id))) return;
  if (id) displayedCommands.add(id);
  messages.querySelector('.empty')?.remove();
  const p = document.createElement('p');
  p.className = 'message ' + kind;
  p.textContent = message;
  messages.append(p);
  while (messages.children.length > 100) messages.firstElementChild.remove();
  messages.scrollTop = messages.scrollHeight;
}

function payloadOf(item) {
  const value = item.data || item.payload;
  return value && typeof value === 'object' ? value : {};
}

function addEvent(item) {
  const payload = payloadOf(item);
  const kind = item.kind || item.type || item.event || '기록';
  const detail = item.message || payload.message || payload.error || payload.reason || '';
  const text = item.text || payload.text || payload.input;
  const cid = item.request_id || payload.request_id || item.command_id;
  if (['submitted', 'queued', 'user', 'input', 'command_queued'].includes(kind)) appendMessage(text, 'mine', cid);
  if (['error', 'failed', 'command_error'].includes(kind)) appendMessage(detail || '동작 처리 중 문제가 기록됐습니다.', 'error');
  if (['started', 'saved', 'finished', 'discarded'].includes(kind) && detail) appendMessage(detail);
  events.querySelector('.empty')?.remove();
  const entry = document.createElement('div');
  entry.className = 'event' + (['error','failed','command_error'].includes(kind) ? ' error' : '');
  const time = document.createElement('time');
  const timestamp = item.timestamp || item.created_at || item.time;
  const date = new Date(timestamp || Date.now());
  time.textContent = Number.isNaN(date.getTime()) ? '' : date.toLocaleTimeString('ko-KR', {hour12:false});
  const title = document.createElement('b');
  title.textContent = labels[kind] || kind;
  entry.append(time,title);
  const data = payload.action || payload.actions || payload.command || payload.decision || payload.result || payload;
  if (detail || text || data) {
    const content = document.createElement('pre');
    content.textContent = [detail || text, data && JSON.stringify(data)].filter(Boolean).join('\n');
    entry.append(content);
  }
  events.append(entry);
  while (events.children.length > 100) events.firstElementChild.remove();
  events.scrollTop = events.scrollHeight;
}

function drawRobot(canvas, index, state) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.lineJoin = 'round';
  const tone = index === 0 ? '#80e0c7' : '#8bbafd';
  ctx.font = '14px "Studio Noto Sans KR", system-ui, sans-serif';
  ctx.fillStyle = '#12181e';
  ctx.fillRect(0,0,220,182);
  ctx.strokeStyle = '#89a1b5';
  ctx.fillStyle = '#2e3d49';
  ctx.fillRect(21,151,91,17);
  ctx.strokeRect(21,151,91,17);
  ctx.fillRect(55,27,15,123);
  ctx.strokeRect(55,27,15,123);
  const lift = Number(state.lift);
  const height = Number.isFinite(lift) && state.lift !== null ? Math.max(48,Math.min(110,125-62*lift)) : 82;
  ctx.strokeStyle = tone;
  ctx.lineWidth = 5;
  ctx.beginPath();
  ctx.moveTo(61,height);
  ctx.lineTo(132,height);
  ctx.lineTo(143,height+8);
  ctx.stroke();
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(145,height+8);ctx.lineTo(154,height+3);
  ctx.moveTo(145,height+8);ctx.lineTo(155,height+14);ctx.stroke();
  ctx.fillStyle = '#cbd5df';
  ctx.fillText('머리',81,27);ctx.fillText('리프트',4,69);
  ctx.fillText('팔',91,height-9);ctx.fillText('손목',143,height-9);
  ctx.fillText('그리퍼',160,height+12);ctx.fillText('베이스',118,164);
}

function renderRobots(data) {
  const robots = data.robots || data.robot_states || {};
  document.querySelectorAll('[data-robot]').forEach((card, index) => {
    const r = robots[index] || robots['R'+index] || robots['robot_'+index] || {};
    const grip = r.gripper_closed ?? r.gripper_close_command ?? (r.gripper === 'closed' ? true : r.gripper === 'open' ? false : null);
    card.querySelector('[data-grip]').textContent = Array.isArray(grip)
      ? (grip[0] ? '집게 닫힘' : '집게 열림')
      : (grip === true ? '집게 닫힘' : grip === false ? '집게 열림' : '집게 대기');
    const dl = card.querySelector('[data-telemetry]');
    const entries = telemetry.flatMap(([key,label,unit]) => {
      const dt = document.createElement('dt');
      const dd = document.createElement('dd');
      dt.textContent = label;
      const value = valueText(r[key]);
      dd.textContent = value + (value !== '—' && unit ? ' ' + unit : '');
      return [dt,dd];
    });
    dl.replaceChildren(...entries);
    drawRobot(card.querySelector('canvas'), index, r);
  });
}

async function loadCameraSet(key, step) {
  frameRequest = key;
  try {
    const images = await Promise.all(cameras.map(async name => {
      const image = byId(name).cloneNode(false);
      const [episode, revision] = key.split(':');
      image.src = '/api/frame/' + episode + '/' + revision + '/' + name;
      await image.decode();
      image.hidden = false;
      return image;
    }));
    if (frameRequest !== key) return;
    for (const image of images) byId(image.id).replaceWith(image);
    currentFrame = key;
    byId('frameStamp').textContent = '전이 ' + numberOrEmpty(step);
  } catch {
    // Preserve the preceding full set if the next set is temporarily unavailable.
  } finally {
    if (frameRequest === key) frameRequest = '';
  }
}

function renderState(data) {
  const episode = data.episode || data.active_episode || {};
  const phase = data.phase || data.status || episode.status || 'idle';
  const id = data.episode_id || episode.episode_id || episode.id;
  const step = data.step ?? data.transition ?? episode.step;
  byId('episode').textContent = id || '대기 중';
  byId('episode').title = id || '';
  byId('phase').textContent = phase === 'active' && data.queued ? '지시 처리 중' : phases[phase] || phase;
  byId('step').textContent = numberOrEmpty(step);
  const simTime = data.simulation_time_s ?? episode.simulation_time_s;
  byId('simulationTime').textContent = Number.isFinite(simTime) ? simTime.toFixed(2) + '초' : '—';
  const saved = data.last_saved || data.saved;
  const savedId = typeof saved === 'string' ? saved : saved?.episode_id || saved?.id;
  byId('saved').textContent = !savedId ? '—' : data.last_saved_backup === 'verified' ? 'HF 백업 완료' : '로컬 저장 완료';
  byId('saved').title = savedId || '';
  const revision = data.frame_revision ?? episode.frame_revision ?? data.frame_version;
  const key = id && revision != null ? String(id) + ':' + String(revision) : '';
  if (key && key !== currentFrame && key !== frameRequest) {
    void loadCameraSet(key, step);
  } else if (!key && (currentFrame || frameRequest)) {
    currentFrame = '';
    frameRequest = '';
    for (const name of cameras) byId(name).hidden = true;
    byId('frameStamp').textContent = '프레임 대기';
  }
  renderRobots(data);
}

async function api(url, options) {
  const result = await fetch(url, {cache:'no-store', ...options});
  let data;
  try { data = await result.json(); } catch { throw Error('서버 응답을 읽을 수 없습니다.'); }
  if (!result.ok) throw Error(data.error || data.message || '서버에 연결하지 못했습니다.');
  return data;
}

async function poll() {
  let delay = 1000;
  try {
    const [state, journal] = await Promise.all([api('/api/state'), api('/api/events/' + after)]);
    const heartbeat = Date.parse(state.worker_heartbeat);
    const workerOnline = Number.isFinite(heartbeat) && Date.now() - heartbeat < 60_000;
    byId('connection').textContent = workerOnline ? '수집기 연결' : '수집기 준비 중';
    byId('connection').dataset.online = String(workerOnline);
    renderState(state);
    for (const item of Array.isArray(journal) ? journal : journal.events || []) {
      addEvent(item);
      after = Math.max(after, item.id ?? item.seq ?? 0);
    }
    delay = Math.max(250, Math.min(1500, Number(state.polling_ms) || delay));
  } catch {
    byId('connection').textContent = '서버 연결 대기';
    byId('connection').dataset.online = 'false';
  } finally {
    setTimeout(poll, delay);
  }
}

byId('composer').addEventListener('submit', async event => {
  event.preventDefault();
  const input = byId('chatInput');
  const text = input.value.trim();
  if (!text || pending) return;
  pending = true;
  byId('send').disabled = true;
  byId('composeStatus').textContent = '입력 전송 중';
  retry = retry?.text === text ? retry : {text, request_id: crypto.randomUUID()};
  try {
    await api('/api/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(retry)});
    appendMessage(text, 'mine', retry.request_id);
    input.value = '';
    retry = null;
    byId('composeStatus').textContent = '입력이 접수됐습니다. 진행 상황을 확인하세요.';
  } catch (error) {
    byId('composeStatus').textContent = error.message;
  } finally {
    pending = false;
    byId('send').disabled = false;
    input.focus();
  }
});
byId('chatInput').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    byId('composer').requestSubmit();
  }
});
renderRobots({});
poll();
