const cameras = ['overview', 'robot_1_head', 'robot_0_head', 'robot_1_wrist', 'robot_0_wrist'];
const phases = {
  idle: '시작 대기', starting: '시뮬레이터 시작 중', active: '조작 대기',
  finishing: '에피소드 마감 중', discarded: '폐기 완료', failed: '문제 확인 필요', saved: '저장 완료'
};
const commandLabels = {start:'시작', finish:'저장·종료', discard:'0전이 폐기', stop:'정지'};
const eventLabels = {
  command_queued:'입력 접수', command_started:'처리 시작', command_parsed:'직접 제어 입력',
  command_ack:'적용 결과', command_error:'실행 오류', episode_phase:'에피소드 상태'
};
const wristViews = [
  {axis: 'yaw', label: '요', view: '위에서', color: '#80e0c7',
    directions: [['wrist_yaw_left', '왼쪽 +'], ['wrist_yaw_right', '오른쪽 −']]},
  {axis: 'pitch', label: '피치', view: '옆에서', color: '#95c6ff',
    directions: [['wrist_pitch_up', '아래로 +'], ['wrist_pitch_down', '위로 −']]},
  {axis: 'roll', label: '롤', view: '집게 끝에서 팔 쪽', color: '#d6b8ff',
    directions: [['wrist_roll_left', '반시계 +'], ['wrist_roll_right', '시계 −']]}
];
const groups = [
  ['몸체 앞뒤', [['forward','전진'], ['reverse','후진']]],
  ['몸체 좌우', [['left','왼쪽'], ['right','오른쪽']]],
  ['베이스 회전', [['clockwise','시계'], ['counterclockwise','반시계']]],
  ['리프트', [['raise','상승'], ['lower','하강']]],
  ['팔 신축', [['extend','뻗기'], ['retract','당기기']]],
  ...wristViews.map(({label, directions}) => ['손목 ' + label, directions]),
  ['집게', [['open','열기'], ['close','닫기']]]
];
const motionLabels = Object.fromEntries(groups.flatMap(([part, moves]) =>
  moves.map(([motion, direction]) => [motion, part + ' ' + direction])));
const byId = id => document.getElementById(id);
const events = byId('events');
const duration = byId('duration');
const northOffset = byId('northOffset');
const speeds = {R0: {}, R1: {}};
const targetButtons = document.querySelectorAll('[data-target]');
const lifecycleButtons = document.querySelectorAll('[data-kind]');
const recentCommands = new Map();
let selectedRobot = 'R0';
let state = {};
let online = false;
let pending = null;
let after = 0;
let currentFrame = '';
let frameRequest = '';
let renderedEpisodeId = null;
let lifecycleClock = null;
let completedClock = '';

function buildMotionControls() {
  return groups.map(([part, directions], index) => {
    const row = document.createElement('div');
    row.className = 'motion-pair';
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', part);
    const label = document.createElement('span');
    label.textContent = part;
    row.append(label);

    const byDirection = directions.map(([motion, direction]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = direction;
      button.dataset.motion = motion;
      button.setAttribute('aria-label', motionLabels[motion]);
      button.disabled = true;
      button.addEventListener('click', () => submitControl('move', motion, index));
      row.append(button);
      return button;
    });

    let speed = null;
    if (index < groups.length - 1) {
      speed = document.createElement('input');
      speed.type = 'number';
      speed.min = '1';
      speed.max = '100';
      speed.step = '1';
      speed.required = true;
      speed.inputMode = 'numeric';
      speed.value = '12';
      speed.setAttribute('aria-label', selectedRobot + ' ' + part + ' 정규화 속도 (%)');
      speed.addEventListener('input', () => {
        speeds[selectedRobot][index] = speed.value;
        renderControls();
      });
      row.append(speed);
    }
    byId('motions').append(row);
    return {buttons: byDirection, speed};
  });
}

const motionControls = buildMotionControls();

function buildWristViews() {
  return [...document.querySelectorAll('[data-robot]')].map(card =>
    wristViews.map(({axis, label, view, color, directions}) => {
      const figure = document.createElement('figure');
      figure.className = 'wrist-view';
      figure.style.setProperty('--wrist-color', color);
      const caption = document.createElement('figcaption');
      const name = document.createElement('strong');
      name.textContent = label;
      const angle = document.createElement('span');
      angle.className = 'wrist-angle';
      angle.textContent = '현재 —';
      caption.append(name, angle);
      const viewpoint = document.createElement('span');
      viewpoint.className = 'wrist-viewpoint';
      viewpoint.textContent = view;
      const canvas = document.createElement('canvas');
      canvas.width = 156;
      canvas.height = 100;
      canvas.setAttribute('aria-hidden', 'true');
      const preview = document.createElement('div');
      preview.className = 'wrist-preview';
      preview.setAttribute('role', 'group');
      preview.setAttribute('aria-label', label + ' 방향 미리보기');
      const display = {axis, color, angle, canvas, radians: null, direction: 0};
      const buttons = directions.map(([, text], index) => {
        const button = document.createElement('button');
        const direction = index === 0 ? 1 : -1;
        button.type = 'button';
        button.textContent = text;
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => {
          display.direction = display.direction === direction ? 0 : direction;
          buttons.forEach((item, position) =>
            item.setAttribute('aria-pressed', String(display.direction === (position === 0 ? 1 : -1))));
          viewpoint.textContent = display.direction ? view + ' · 예시' : view;
          drawWrist(display);
        });
        preview.append(button);
        return button;
      });
      figure.append(caption, viewpoint, canvas, preview);
      card.querySelector('.wrist-views').append(figure);
      drawWrist(display);
      return display;
    }));
}

const wristFigures = buildWristViews();

function displayValue(value, digits = 3) {
  return Number.isFinite(value) ? Number(value.toFixed(digits)).toFixed(digits) : '—';
}

function setSummary(id, text) {
  const field = byId(id);
  field.textContent = text;
  field.title = text;
}

function inputLabel(body) {
  if (body.kind !== 'move') return commandLabels[body.kind] || '조작';
  return body.moves.map(move => {
    const motion = motionLabels[move.motion] || move.motion;
    const speed = ['open','close'].includes(move.motion) ? '' : ' ' + Math.round(move.speed * 100) + '%';
    return move.robot + ' ' + motion + speed;
  }).join(' · ') + ' · ' + (body.steps / 20).toFixed(2) + '초';
}

function changeLabel(move, changes) {
  if (!changes) return '';
  const mm = value => displayValue(value * 1000, 1) + ' mm';
  const signed = (value, unit, digits = 1) => (value > 0 ? '+' : '') + displayValue(value, digits) + unit;
  if (['forward','reverse','left','right'].includes(move.motion) &&
      Array.isArray(changes.base_position_delta_m) && changes.base_position_delta_m.slice(0, 2).every(Number.isFinite)) {
    return '베이스 이동 ' + mm(Math.hypot(...changes.base_position_delta_m.slice(0, 2)));
  }
  if (['clockwise','counterclockwise'].includes(move.motion) && Number.isFinite(changes.base_yaw_delta_deg)) {
    return '베이스 방향 ' + signed(changes.base_yaw_delta_deg, '°');
  }
  if (['raise','lower'].includes(move.motion) && Number.isFinite(changes.lift_delta_m)) {
    return '리프트 ' + signed(changes.lift_delta_m * 1000, ' mm');
  }
  if (['extend','retract'].includes(move.motion) && Number.isFinite(changes.extension_delta_m)) {
    return '팔 길이 ' + signed(changes.extension_delta_m * 1000, ' mm');
  }
  const axis = move.motion.match(/^wrist_(yaw|pitch|roll)_/);
  const wristDelta = axis && changes.wrist_delta_rad?.['wrist_' + axis[1]];
  if (axis && Number.isFinite(wristDelta)) return '손목 ' + signed(wristDelta, ' rad', 3);
  if (['open','close'].includes(move.motion) && Array.isArray(changes.gripper_joint_delta_rad) &&
      changes.gripper_joint_delta_rad.every(Number.isFinite)) {
    return '집게 관절 ' + changes.gripper_joint_delta_rad.map(value => signed(value, '', 3)).join(' / ') + ' rad';
  }
  return '';
}

function resultLabel(body, data) {
  if (body?.kind === 'start') return '새 에피소드 · 전이 ' + data.step;
  if (body?.kind === 'finish') return '로컬 저장 완료 · 전이 ' + data.step;
  if (data.discarded) return '0전이 에피소드 폐기';
  if (Number.isInteger(data.transition_count)) {
    const moves = (body?.moves || []).map(move => changeLabel(move, data.observed_changes?.[move.robot])).filter(Boolean);
    return ['적용 ' + data.transition_count + '전이', '현재 ' + data.step, ...moves].join(' · ');
  }
  return '처리 완료';
}

function addEvent(item) {
  const payload = item.data || {};
  const kind = item.kind;
  const requestId = item.request_id;
  const matches = pending && requestId === pending.body.request_id;
  const body = payload.control || recentCommands.get(requestId);
  let detail = '';

  if (kind === 'command_queued' && body) {
    recentCommands.set(requestId, body);
    if (recentCommands.size > 100) recentCommands.delete(recentCommands.keys().next().value);
    detail = inputLabel(body);
    setSummary('recentInput', detail);
    setSummary('recentResult', '입력 접수');
    if (matches) pending.status = 'queued';
  } else if (kind === 'command_ack') {
    detail = resultLabel(body || (matches && pending.body), payload);
    setSummary('recentResult', detail);
    if (matches) pending.result = payload;
  } else if (kind === 'command_error') {
    detail = payload.message || payload.error || '명령을 적용하지 못했습니다.';
    if (typeof detail !== 'string') detail = JSON.stringify(detail);
    setSummary('recentResult', detail);
    if (matches) pending = null;
  } else if (kind === 'command_started' && matches) {
    pending.status = 'queued';
    setSummary('recentResult', '처리 중');
  } else if (kind === 'episode_phase') {
    detail = phases[payload.phase] || payload.phase;
    recordPhaseClock(payload.phase, Date.parse(item.created_at));
  }

  const atEnd = events.scrollHeight - events.clientHeight - events.scrollTop <= 24;
  events.querySelector('.empty')?.remove();
  const entry = document.createElement('div');
  entry.className = kind === 'command_error' ? 'event error' : 'event';
  const time = document.createElement('time');
  const timestamp = Date.parse(item.created_at);
  if (Number.isFinite(timestamp)) {
    time.dateTime = item.created_at;
    time.textContent = new Date(timestamp).toLocaleTimeString('ko-KR', {hour12:false});
  }
  const title = document.createElement('b');
  title.textContent = eventLabels[kind] || kind || '기록';
  entry.append(time, title);
  if (detail) {
    const text = document.createElement('span');
    text.className = 'event-detail';
    text.textContent = detail;
    entry.append(text);
  }
  events.append(entry);
  while (events.children.length > 100) events.firstElementChild.remove();
  if (atEnd) events.scrollTop = events.scrollHeight;
}

function adjustFrame(frame, offset) {
  if (!frame) return null;
  const a = offset * Math.PI / 180;
  const c = Math.cos(a), s = Math.sin(a);
  const rotate = (east,north) => Number.isFinite(east) && Number.isFinite(north) ?
    [east * c - north * s, east * s + north * c] : [null,null];
  const [east,north] = rotate(frame.east_m,frame.north_m);
  const [wristEast,wristNorth] = rotate(frame.wrist_east_m,frame.wrist_north_m);
  const bearing = value => Number.isFinite(value) ? ((value - offset) % 360 + 360) % 360 : null;
  return {
    east, north, wristEast, wristNorth,
    heading: bearing(frame.heading_deg),
    wristHeight: frame.wrist_height_m,
    wristHeading: bearing(frame.wrist_heading_deg),
    wristElevation: frame.wrist_elevation_deg
  };
}

function drawRobot(canvas, index, frames) {
  const ctx = canvas.getContext('2d');
  const {width, height} = canvas;
  const cx = width / 2, cy = height / 2;
  ctx.fillStyle = '#12181e';
  ctx.fillRect(0, 0, width, height);
  const extent = Math.max(1.4, ...frames.flatMap(frame => frame ?
    [frame.east,frame.north,frame.wristEast,frame.wristNorth].filter(Number.isFinite).map(Math.abs) : []));
  const scale = (Math.min(cx, cy) - 24) / extent;
  const line = (x0,y0,x1,y1) => {
    ctx.beginPath();
    ctx.moveTo(x0,y0);
    ctx.lineTo(x1,y1);
    ctx.stroke();
  };
  const arrow = (x,y,heading,length) => {
    const radians = heading * Math.PI / 180;
    const tipX = x + Math.sin(radians) * length;
    const tipY = y - Math.cos(radians) * length;
    line(x,y,tipX,tipY);
    line(tipX,tipY,tipX - Math.sin(radians - .55) * 6,tipY + Math.cos(radians - .55) * 6);
    line(tipX,tipY,tipX - Math.sin(radians + .55) * 6,tipY + Math.cos(radians + .55) * 6);
  };

  ctx.lineWidth = 1;
  ctx.strokeStyle = '#33414e';
  for (const offset of [-scale, 0, scale]) {
    line(cx + offset, 11, cx + offset, height - 12);
    line(11, cy + offset, width - 12, cy + offset);
  }
  ctx.fillStyle = '#b6c6d4';
  ctx.font = 'bold 14px system-ui, sans-serif';
  ctx.fillText('N', 13, 22);
  ctx.fillText('E', width - 24, cy - 5);
  ctx.strokeStyle = '#859cad';
  arrow(20, 43, 0, 17);

  frames.forEach((frame, robot) => {
    if (!frame || !Number.isFinite(frame.east) || !Number.isFinite(frame.north)) return;
    const x = cx + frame.east * scale;
    const y = cy - frame.north * scale;
    const highlighted = robot === index;
    const tone = robot === 0 ? '#80e0c7' : '#8bbafd';
    ctx.globalAlpha = highlighted ? 1 : .38;
    ctx.lineWidth = highlighted ? 2.5 : 1.5;
    ctx.strokeStyle = tone;
    ctx.fillStyle = '#243443';
    ctx.beginPath();
    ctx.arc(x, y, highlighted ? 8 : 6, 0, 2 * Math.PI);
    ctx.fill();
    ctx.stroke();
    if (frame.heading != null) arrow(x, y, frame.heading, 24);
    ctx.fillStyle = tone;
    ctx.fillText('R' + robot, x + 11, y + 17);

    if (highlighted && Number.isFinite(frame.wristEast) && Number.isFinite(frame.wristNorth)) {
      const wx = cx + frame.wristEast * scale;
      const wy = cy - frame.wristNorth * scale;
      ctx.strokeStyle = '#efc088';
      ctx.setLineDash([3, 3]);
      line(x,y,wx,wy);
      ctx.setLineDash([]);
      ctx.fillStyle = '#efc088';
      ctx.fillRect(wx - 2, wy - 2, 4, 4);
      if (frame.wristHeading != null) arrow(wx, wy, frame.wristHeading, 15);
    }
    ctx.globalAlpha = 1;
  });
}

function drawWrist({canvas, axis, radians, color, direction}) {
  const ctx = canvas.getContext('2d');
  const {width, height} = canvas;
  const zero = axis === 'yaw' ? -Math.PI / 2 : 0;
  // The pitch joint rotates toward the floor at positive angles in this side view.
  const screenTurn = axis === 'pitch' ? 1 : -1;
  const example = direction * Math.PI / 5;
  const stroke = points => {
    ctx.beginPath();
    points.forEach(([x, y], index) => index === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y));
    ctx.stroke();
  };
  const circle = (x, y, radius) => {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 2 * Math.PI);
    ctx.fill();
  };
  const gripper = (angle, reference) => {
    ctx.save();
    ctx.rotate(zero + screenTurn * angle);
    ctx.lineWidth = reference ? 1.4 : 2.6;
    ctx.strokeStyle = ctx.fillStyle = reference ? '#8c9ba9' : color;
    if (reference) ctx.setLineDash([3, 3]);
    if (axis === 'roll') {
      stroke([[-25, -13], [-25, 0], [25, 0], [25, -13]]);
      stroke([[-25, 13], [-25, 0], [25, 0], [25, 13]]);
      if (!reference) circle(25, -9, 4);
    } else {
      stroke([[0, 0], [24, 0]]);
      stroke([[37, -7], [23, -7], [23, 7], [37, 7]]);
      if (!reference) circle(37, -7, 2.7);
    }
    ctx.restore();
  };
  ctx.clearRect(0, 0, width, height);
  ctx.save();
  ctx.translate(axis === 'yaw' ? width / 2 : 65, axis === 'yaw' ? 58 : 50);
  ctx.lineJoin = ctx.lineCap = 'round';
  ctx.lineWidth = 3;
  ctx.strokeStyle = '#697888';
  if (axis === 'yaw') stroke([[0, 29], [0, 5]]);
  if (axis === 'pitch') stroke([[-35, 0], [-5, 0]]);
  gripper(0, true);

  if (direction) {
    const end = zero + screenTurn * example;
    const radius = 43;
    ctx.lineWidth = 2.6;
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.arc(0, 0, radius, zero, end, screenTurn * direction < 0);
    ctx.stroke();
    const tip = [radius * Math.cos(end), radius * Math.sin(end)];
    const tangent = end + screenTurn * direction * Math.PI / 2;
    stroke([[tip[0] - 8 * Math.cos(tangent - .48), tip[1] - 8 * Math.sin(tangent - .48)], tip,
            [tip[0] - 8 * Math.cos(tangent + .48), tip[1] - 8 * Math.sin(tangent + .48)]]);
    gripper(example, false);
  } else if (Number.isFinite(radians)) {
    gripper(radians, false);
  }
  ctx.fillStyle = '#bccbd8';
  circle(0, 0, 3);
  ctx.restore();
}

function renderWrist(index, robot) {
  for (const display of wristFigures[index]) {
    display.radians = robot['wrist_' + display.axis];
    const degrees = Number.isFinite(display.radians) ? Number((display.radians * 180 / Math.PI).toFixed(1)) : null;
    const value = degrees == null ? '—' :
      (degrees > 0 ? '+' : degrees < 0 ? '−' : '') + Math.abs(degrees).toFixed(1) + '°';
    display.angle.textContent = '현재 ' + value;
    drawWrist(display);
  }
}

function renderRobots() {
  const robots = state.robots || state.episode?.robots || [];
  const offset = northOffset.validity.valid && northOffset.value !== '' ? northOffset.valueAsNumber : 0;
  const frames = [0,1].map(index => adjustFrame(robots[index]?.operator_frame, offset));
  for (const [index, card] of [...document.querySelectorAll('[data-robot]')].entries()) {
    const robot = robots[index] || {};
    const frame = frames[index] || {};
    const grip = robot.gripper_closed;
    card.querySelector('[data-grip]').textContent = typeof grip === 'boolean' ?
      '집게 ' + (grip ? '닫힘' : '열림') : '집게 대기';
    const measured = (value, unit, digits = 3) => Number.isFinite(value) ? displayValue(value,digits) + unit : '—';
    const base = Number.isFinite(frame.east) && Number.isFinite(frame.north) ?
      displayValue(frame.east) + ' / ' + displayValue(frame.north) + ' m' : '—';
    const values = [
      ['동·북 위치',base], ['베이스 방향',measured(frame.heading,'°',1)],
      ['리프트 높이',measured(robot.lift,' m')], ['팔 길이',measured(robot.extension,' m')],
      ['그리퍼 높이',measured(frame.wristHeight,' m')],
      ['그리퍼 방위',measured(frame.wristHeading,'°',1)], ['그리퍼 고도각',measured(frame.wristElevation,'°',1)]
    ];
    const entries = values.flatMap(([label,value]) => {
      const dt = document.createElement('dt');
      const dd = document.createElement('dd');
      dt.textContent = label;
      dd.textContent = value;
      return [dt,dd];
    });
    card.querySelector('[data-telemetry]').replaceChildren(...entries);
    drawRobot(card.querySelector('.robot-body canvas'), index, frames);
    renderWrist(index, robot);
  }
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
    byId('frameStamp').textContent = '전이 ' + step;
  } catch {
    // Preserve the preceding full set while a newer frame is unavailable.
  } finally {
    if (frameRequest === key) frameRequest = '';
  }
}

function renderState() {
  const episode = state.episode || {};
  const phase = state.phase || 'idle';
  if (episode.id && episode.id !== renderedEpisodeId) {
    northOffset.value = '0';
    renderedEpisodeId = episode.id;
  }
  byId('episode').textContent = episode.id || '대기 중';
  byId('episode').title = episode.id || '';
  byId('phase').textContent = phase === 'active' && state.queued ? '동작 처리 중' : phases[phase] || phase;
  byId('step').textContent = Number.isInteger(episode.step) ? episode.step : '—';
  const simTime = state.simulation_time_s ?? episode.simulation_time_s;
  byId('simulationTime').textContent = Number.isFinite(simTime) ? displayValue(simTime,2) + '초' : '—';
  const savedId = state.last_saved?.episode_id || state.last_saved?.id;
  byId('saved').textContent = !savedId ? '—' : state.last_saved_backup === 'verified' ? 'HF 백업 완료' : '로컬 저장 완료';
  byId('saved').title = savedId || '';
  const frameLabel = typeof state.operator_frame === 'string' ? state.operator_frame : state.operator_frame?.label;
  byId('operatorFrame').textContent = frameLabel || '마네킹 기본 정면 · 북쪽';

  const key = episode.id && episode.frame_revision != null ? episode.id + ':' + episode.frame_revision : '';
  if ((!key || !currentFrame.startsWith(episode.id + ':')) && currentFrame) {
    currentFrame = '';
    for (const name of cameras) byId(name).hidden = true;
    byId('frameStamp').textContent = '프레임 대기';
  }
  if (key && key !== currentFrame && key !== frameRequest) {
    void loadCameraSet(key, episode.step);
  } else if (!key) {
    frameRequest = '';
  }
  renderRobots();
}

function renderControls() {
  const phase = state.phase || 'idle';
  const active = phase === 'active' && Boolean(state.episode?.id);
  const busy = Boolean(pending || state.queued || ['starting','finishing'].includes(phase));
  const knownStep = Number.isInteger(state.episode?.step);
  for (const button of lifecycleButtons) {
    const kind = button.dataset.kind;
    const canDiscard = active && state.episode.step === 0;
    if (kind === 'discard') button.hidden = !canDiscard;
    const allowed = kind === 'start' ? !active : active && (kind === 'stop' ||
      (kind === 'discard' ? canDiscard : knownStep && state.episode.step > 0));
    button.disabled = !online || busy || !allowed;
  }
  for (const {buttons,speed} of motionControls) {
    const canMove = online && active && !busy && duration.validity.valid && (!speed || speed.validity.valid);
    for (const button of buttons) button.disabled = !canMove;
  }
  byId('retryControl').hidden = pending?.status !== 'uncertain';
  byId('retryControl').disabled = !online;
  byId('controlStatus').textContent =
    pending?.status === 'sending' ? '전송 중' :
    pending?.status === 'uncertain' ? '접수 확인 필요' :
    busy ? (['starting','finishing'].includes(phase) ? phases[phase] : '명령 처리 중') :
    online ? (active ? '조작 가능' : '시작 대기') : '연결 대기';
}

function elapsedText(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return seconds >= 60 ? Math.floor(seconds / 60) + '분 ' + (seconds % 60) + '초' : seconds + '초';
}

function recordPhaseClock(phase, timestamp) {
  if (!Number.isFinite(timestamp)) return;
  if (phase === 'starting' || phase === 'finishing') {
    lifecycleClock = {phase, start: timestamp};
    completedClock = '';
  } else if (lifecycleClock && ['active','saved','failed'].includes(phase)) {
    const label = lifecycleClock.phase === 'starting' ? '시작 ' : '마감 ';
    completedClock = label + elapsedText(timestamp - lifecycleClock.start);
    lifecycleClock = null;
  }
}

function renderClock() {
  const phase = state.phase;
  const time = Date.parse(phase === 'starting' ? state.episode?.created_at : state.episode?.updated_at);
  const currentPhase = phase === 'starting' || phase === 'finishing';
  if (currentPhase && lifecycleClock?.phase !== phase) recordPhaseClock(phase, time);
  const activeClock = currentPhase && lifecycleClock;
  const waitKind = pending && ['start','finish'].includes(pending.body.kind) && !pending.result;
  let value = completedClock;
  if (activeClock) {
    value = (phase === 'starting' ? '시작 ' : '마감 ') + elapsedText(Date.now() - lifecycleClock.start);
  } else if (waitKind) {
    value = (pending.body.kind === 'start' ? '시작 ' : '마감 ') + elapsedText(Date.now() - pending.sentAt);
  }
  byId('wallTime').textContent = value || '—';
}

async function api(url, options) {
  const result = await fetch(url, {cache:'no-store', ...options});
  let data;
  try { data = await result.json(); }
  catch { throw Error('서버 응답을 읽을 수 없습니다.'); }
  if (!result.ok) {
    const error = new Error(data.error || data.message || '서버에 연결하지 못했습니다.');
    error.status = result.status;
    throw error;
  }
  return data;
}

function syncPending() {
  if (!pending?.result || state.queued) return;
  const {body,result} = pending;
  const phase = state.phase;
  const expectedId = body.kind === 'start' ? result.episode_id : body.episode_id;
  const synchronized = body.kind === 'start' ? state.episode?.id === result.episode_id && phase === 'active' :
    body.kind === 'finish' ? phase === 'saved' && state.episode?.id === body.episode_id :
    body.kind === 'discard' ? phase === 'discarded' && state.episode?.id === body.episode_id :
    state.episode?.id === body.episode_id && state.episode.step >= result.step;
  if (synchronized || (state.episode?.id === expectedId && ['failed','saved','discarded'].includes(phase))) {
    pending = null;
  }
}

async function poll() {
  let delay = 1000;
  try {
    const [snapshot, journal] = await Promise.all([api('/api/state'), api('/api/events/' + after)]);
    state = snapshot;
    const heartbeat = Date.parse(snapshot.worker_heartbeat);
    online = Number.isFinite(heartbeat) && Date.now() - heartbeat < 60_000;
    const lifecycle = ['starting','finishing'].includes(state.phase);
    byId('connection').textContent = online ? '수집기 연결' : lifecycle ? phases[state.phase] : '수집기 준비 중';
    byId('connection').dataset.online = String(online);
    renderState();
    for (const item of journal.events || []) {
      addEvent(item);
      after = Math.max(after, item.seq ?? 0);
    }
    if (snapshot.revision != null && after < snapshot.revision) delay = 250;
    else delay = Math.max(250, Math.min(1500, Number(snapshot.polling_ms) || delay));
    syncPending();
  } catch {
    online = false;
    byId('connection').textContent = '서버 연결 대기';
    byId('connection').dataset.online = 'false';
  } finally {
    renderClock();
    renderControls();
    setTimeout(poll, delay);
  }
}

async function sendPending(request) {
  request.status = 'sending';
  renderControls();
  try {
    await api('/api/control', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(request.body), signal:AbortSignal.timeout(15000)});
    if (pending === request && request.status === 'sending') {
      request.status = 'queued';
      setSummary('recentResult', '입력 접수');
    }
  } catch (error) {
    if (pending !== request || request.status !== 'sending') return;
    if (error.status >= 400 && error.status < 500) {
      pending = null;
      setSummary('recentResult', error.message);
    } else {
      request.status = 'uncertain';
      setSummary('recentResult', '서버의 접수 여부를 확인하지 못했습니다.');
    }
  } finally {
    renderControls();
    renderClock();
  }
}

function submitControl(kind, motion = null, group = null) {
  if (pending || !online || state.queued) return;
  const active = state.phase === 'active' && Boolean(state.episode?.id);
  if (kind === 'start' ? active || ['starting','finishing'].includes(state.phase) : !active) return;
  if (kind === 'discard' && state.episode.step !== 0) return;
  if (kind === 'finish' && !(state.episode.step > 0)) return;
  let steps = 1;
  const moves = [];
  if (kind === 'move') {
    const {speed} = motionControls[group];
    if (!duration.validity.valid || speed && !speed.validity.valid) return;
    steps = Math.round(duration.valueAsNumber * 20);
    if (steps < 1 || steps > 20) return;
    moves.push({robot:selectedRobot, motion, speed:speed ? speed.valueAsNumber / 100 : 1});
  }
  const body = {request_id:crypto.randomUUID(), kind, episode_id:kind === 'start' ? null : state.episode.id, moves, steps};
  pending = {body, sentAt:Date.now()};
  recentCommands.set(body.request_id, body);
  setSummary('recentInput', inputLabel(body));
  setSummary('recentResult', '전송 중');
  void sendPending(pending);
}

for (const button of targetButtons) {
  button.addEventListener('click', () => {
    selectedRobot = button.dataset.target;
    for (const target of targetButtons) target.setAttribute('aria-pressed', String(target === button));
    motionControls.forEach(({speed}, index) => {
      if (speed) {
        speed.value = speeds[selectedRobot][index] ?? '12';
        const part = groups[index][0];
        speed.setAttribute('aria-label', selectedRobot + ' ' + part + ' 정규화 속도 (%)');
      }
    });
    renderControls();
  });
}
for (const button of lifecycleButtons) button.addEventListener('click', () => submitControl(button.dataset.kind));
byId('retryControl').addEventListener('click', () => {
  if (pending?.status === 'uncertain' && online) void sendPending(pending);
});
duration.addEventListener('input', renderControls);
northOffset.addEventListener('input', renderRobots);
renderRobots();
renderControls();
setInterval(renderClock, 250);
void poll();
