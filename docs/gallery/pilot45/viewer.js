'use strict';

const byId = (id) => document.getElementById(id);
const movie = byId('movie');
const gif = byId('gif');
const mediaStatus = byId('mediaStatus');
const params = new URLSearchParams(location.search);
const jumpPoints = {
  2: [[0, '초기화']],
  13: [[496, '바깥 끝 파지']],
  20: [[1300, '25의 분기'], [3109, '양팔 관찰'], [3966, '지지 손실']],
  25: [[1300, '분기 시작'], [1351, '시험 상승'], [1988, '전완 이동'], [2346, '종료 자세']],
  26: [[2346, '분기 시작'], [2406, '다시 닫기'], [2431, '양끝 상승']],
  44: [[79, '턱 방향'], [211, '첫 파지'], [226, '이탈'], [348, '재파지']],
  45: [[60, '손목 노출'], [212, '턱 닫힘'], [226, '후퇴'], [294, '종료 자세']]
};
let catalog;
let selected = Number(params.get('demo')) || 25;
let format = params.get('format') === 'gif' ? 'gif' : 'mp4';
let version = 0;
let currentTab;
let ready = false;

function notice(message) {
  mediaStatus.textContent = message;
  mediaStatus.hidden = !message;
}
function reflectUrl() {
  const url = new URL(location.href);
  url.searchParams.set('demo', String(selected));
  url.searchParams.set('format', format);
  history.replaceState(null, '', url);
}
function chooseTab() {
  const key = location.hash.slice(1);
  const tab = ['notes', 'results'].includes(key) ? key : 'videos';
  for (const id of ['notes', 'results', 'videos']) byId(id).hidden = id !== tab;
  for (const link of document.querySelectorAll('nav a')) {
    if (link.hash === '#' + tab) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (tab !== 'videos') movie.pause();
  else if (catalog && !ready) openDemo();
  currentTab = tab;
}
function releaseMedia() {
  movie.pause();
  movie.hidden = true;
  gif.hidden = true;
  gif.removeAttribute('src');
  if (movie.hasAttribute('src')) {
    movie.removeAttribute('src');
    movie.load();
  }
}
function displaySource(kind, path, size) {
  movie.hidden = kind !== 'mp4';
  gif.hidden = kind !== 'gif';
  byId('speedBox').hidden = kind !== 'mp4';
  byId('fileLink').href = path;
  byId('fileLink').textContent = size ? '파일 열기 · ' + Math.ceil(size / 1048576) + ' MB ↗' : '미리보기 열기 ↗';
  if (kind === 'mp4') {
    movie.src = path;
    movie.playbackRate = Number(byId('speed').value);
  } else {
    gif.src = path;
  }
}
function drawJumps(demo) {
  const group = byId('markers');
  group.replaceChildren();
  for (const [step, label] of jumpPoints[demo.number] || []) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = step.toLocaleString() + ' · ' + label;
    btn.title = 'MP4에서 해당 전이로 이동';
    btn.addEventListener('click', async () => {
      if (format !== 'mp4') {
        format = 'mp4';
        reflectUrl();
        await openDemo();
      }
      if (selected !== demo.number || movie.hidden) return;
      const seek = () => {
        if (selected !== demo.number) return;
        movie.pause();
        movie.currentTime = Math.min(step / catalog.fps + 0.004, movie.duration);
      };
      if (movie.readyState >= 1) seek();
      else movie.addEventListener('loadedmetadata', seek, {once: true});
    });
    group.append(btn);
  }
}
async function openDemo() {
  const request = ++version;
  ready = true;
  const demo = catalog.demos.find((item) => item.number === selected);
  releaseMedia();
  document.querySelectorAll('#numbers button').forEach((button) => {
    button.setAttribute('aria-pressed', String(Number(button.value) === selected));
  });
  byId('episode').textContent = '시연 ' + selected.toString().padStart(2, '0');
  byId('state').textContent = selected === 25 ? '기준 시연' : {planned:'계획 기록',interrupted:'중단 기록',completed:''}[demo.status];
  byId('title').textContent = demo.title;
  byId('summary').textContent = demo.summary;
  byId('score').textContent = demo.score == null ? '로컬 점수 · 미확인' : '로컬 원점수 · ' + demo.score + '/50';
  byId('evidenceLink').href = demo.source;
  byId('controls').hidden = !demo.boundaries;
  byId('mp4Btn').setAttribute('aria-pressed', String(format === 'mp4'));
  byId('gifBtn').setAttribute('aria-pressed', String(format === 'gif'));
  drawJumps(demo);
  if (!demo.boundaries) {
    notice('계획서를 확인했습니다. 보존된 영상과 종료 기록은 미확인입니다.');
    byId('range').textContent = '';
    return;
  }
  byId('range').textContent = '0–' + (demo.boundaries - 1).toLocaleString() + '전이 · ' +
    (demo.boundaries / catalog.fps).toFixed(2) + '초 · 20 fps · 768 × 552';
  notice(format === 'gif' ? '전체 GIF를 불러옵니다.' : '전체 영상을 불러옵니다.');
  try {
    const response = await fetch('/pilot45-media/' + selected + '.json');
    if (!response.ok) throw new Error('No full-resolution media');
    const meta = await response.json();
    if (request !== version) return;
    displaySource(format, demo[format], meta.bytes[format]);
  } catch {
    if (request !== version) return;
    byId('range').textContent = '고화질 파일에 연결되지 않아 기존 공개 미리보기를 표시합니다. 재생 범위·배속은 당시 기록을 참고하세요.';
    displaySource('gif', demo.preview);
  }
}

for (const [id, kind] of [['mp4Btn','mp4'],['gifBtn','gif']]) {
  byId(id).addEventListener('click', () => {
    if (format === kind) return;
    format = kind;
    reflectUrl();
    openDemo();
  });
}
byId('speed').addEventListener('change', () => { movie.playbackRate = Number(byId('speed').value); });
byId('expand').addEventListener('click', () => {
  const viewport = byId('viewport');
  if (viewport.requestFullscreen) viewport.requestFullscreen().catch(() => window.open(byId('fileLink').href, '_blank', 'noopener'));
  else window.open(byId('fileLink').href, '_blank', 'noopener');
});
movie.addEventListener('loadeddata', () => { if (!movie.hidden) notice(''); });
gif.addEventListener('load', () => { if (!gif.hidden) notice(''); });
for (const media of [movie, gif]) {
  media.addEventListener('error', () => {
    if (!media.hidden) notice('파일을 읽지 못했습니다. 파일 열기로 연결을 확인하세요.');
  });
}
window.addEventListener('hashchange', chooseTab);
chooseTab();
fetch('catalog.json').then((r) => {
  if (!r.ok) throw new Error('catalog');
  return r.json();
}).then((data) => {
  catalog = data;
  if (!catalog.demos.some((d) => d.number === selected)) selected = 25;
  const group = byId('numbers');
  for (const d of catalog.demos) {
    const button = document.createElement('button');
    button.type = 'button';
    button.value = d.number;
    button.textContent = String(d.number).padStart(2,'0');
    button.title = '시연 ' + d.number + ' · ' + d.title;
    button.setAttribute('aria-label', button.title);
    if (d.status === 'planned') button.className = 'planned';
    if (d.number === 25) button.className = 'reference';
    button.addEventListener('click', () => {
      selected = d.number;
      reflectUrl();
      openDemo();
    });
    group.append(button);
  }
  if (currentTab === 'videos') openDemo();
}).catch(() => { notice('시연 목록에 연결할 수 없습니다.'); });
