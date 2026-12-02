const pageSize = 10;
const list = document.querySelector('#demos');
const more = document.querySelector('#more');
const notice = document.querySelector('#notice');
let demos = [];
let shown = 0;
let playing = null;
const requested = new URLSearchParams(location.search).get('group');
const prior = requested === 'G3-F' || requested === 'G3-C';
const filter = prior ? 'G2' : /^(G2|G[3-5](-[LR])?)$/.test(requested) ? requested : 'all';
const [groupFilter, sideFilter] = filter.split('-');
const pairedFilter = AtlasGroups.isPaired({group:groupFilter});
document.querySelector('[data-group="' + groupFilter + '"]')?.setAttribute('aria-current', 'page');
for (const nav of document.querySelectorAll('.modes')) nav.hidden = groupFilter !== nav.dataset.groupModes;
document.querySelector('[data-mode="' + filter + '"]')?.setAttribute('aria-current', 'page');
document.querySelector('.offline-download').hidden = pairedFilter;

function matches(record) {
  const info = AtlasGroups.identify(record);
  if (filter === 'all') return true;
  return info.group === groupFilter && (!sideFilter || info.lane === (sideFilter === 'L' ? 'left' : 'right'));
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function duration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '기록 없음';
  const whole = Math.floor(seconds);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor(whole / 60) % 60;
  return [hours ? hours + '시간' : '', hours || minutes ? minutes + '분' : '', (whole % 60) + '초'].filter(Boolean).join(' ');
}

function field(dl, label, value) {
  const pair = element('div', 'field');
  pair.append(element('dt', null, label), element('dd', null, value));
  dl.append(pair);
}

function mediaUrl(path, allowed) {
  if (typeof path !== 'string' || !path) return '';
  const url = new URL(path, document.baseURI);
  return url.origin === location.origin && allowed.test(url.pathname) ? url.href : '';
}

const archiveImage = /^\/gallery\/media\/[A-Za-z0-9._/-]+\.gif$/;
const archivePoster = /^\/gallery\/media\/[A-Za-z0-9._/-]+\.(?:jpg|jpeg|webp|png)$/;
const sourceVideo = /^\/(?:live\/runs|gallery\/media)\/[A-Za-z0-9._/-]+\.mp4$/;

function link(href, label) {
  const anchor = element('a', null, label);
  anchor.href = href;
  anchor.target = '_blank';
  anchor.rel = 'noopener';
  return anchor;
}

function attemptNumber(record) {
  return Number(record.id?.match(/-a(\d+)$/)?.[1]) || 0;
}

function attemptDetails(record, heading, gif, mp4) {
  const content = document.createDocumentFragment();
  const info = AtlasGroups.identify(record);
  const attempt = attemptNumber(record);
  content.append(element('h3', 'attempt-heading', AtlasGroups.caption(info) + ' · 시도 ' + (attempt || heading)));

  const details = element('dl');
  if (AtlasGroups.hasSource(record)) {
    field(details, '복원 출발점', AtlasGroups.lineage(record));
    if (record.target_gate) field(details, '검증 목표', AtlasGroups.target(record));
    if (record.verified_stage) field(details, '확인한 단계', AtlasGroups.stages[record.verified_stage] || record.verified_stage);
    const wrists = AtlasGroups.wrists(record);
    if (wrists) field(details, '소매 통과', wrists);
    const entry = AtlasGroups.garmentEntry(record);
    if (entry) field(details, '옷 안쪽 진입', entry);
    const motion = AtlasGroups.forearm(record);
    if(motion){
      field(details,'팔 위의 천 위치',motion.legend);
      for(const side of motion.sides)field(details,side.label,side.value);
    }
  }
  const terminal = AtlasGroups.terminal(record, true);
  field(details, '종료 물리 슬롯', terminal.slot);
  if (terminal.next) field(details, '후속 출발점', terminal.next);
  field(details, '시작 조건', record.start || '기록 없음');
  field(details, '종료 조건', record.end || '기록 없음');
  if (record.observation) field(details, '종료 관측', record.observation);
  const metrics = element('dl', 'metrics');
  const range = Number.isSafeInteger(record.first) && Number.isSafeInteger(record.last) && record.first >= 0 && record.last >= record.first;
  field(metrics, '전이 구간', range ? record.first + '–' + record.last : '기록 없음');
  field(metrics, '실행 시간', duration(record.elapsedSeconds));
  field(metrics, '시뮬레이션', range ? Number(((record.last - record.first) / 20).toFixed(2)) + '초' : '기록 없음');
  if (AtlasGroups.hasSource(record)) field(metrics, '평가 범위', '출발 자세 이후의 단계 검증');
  else if (record.scoreValid === true && Number.isFinite(record.score)) {
    field(metrics, '로컬 평가', record.score + '/50점');
    if (typeof record.success === 'boolean') field(metrics, '착의 성공', record.success ? '달성' : '미달');
  } else {
    field(metrics, '로컬 평가', '미확인');
  }
  content.append(details, metrics);
  const links = element('div', 'links');
  if (AtlasGroups.hasSource(record)) {
    const parent = AtlasGroups.galleryLink(record.source_continuation_run);
    const capture = AtlasGroups.galleryLink(record.source_run);
    if (parent) links.append(link(parent, '직전 복원 시연 · ' + record.source_continuation_run + ' ↗'));
    const sourceTitle = ({reconstructed_terminal:'재현한 종료 시연',recorded_terminal:'종료 슬롯 원본 시연'})[record.source_kind] || '최초 수집 시연';
    if (capture) links.append(link(capture, sourceTitle + ' · ' + record.source_run + ' ↗'));
    const original = AtlasGroups.galleryLink(record.historical_source_run);
    if (original) links.append(link(original, '재생한 원본 시연 · ' + record.historical_source_run + ' ↗'));
  }
  const motion = AtlasGroups.forearm(record);
  if(motion)for(const step of AtlasGroups.motionLinks(record,motion,true))links.append(link(step.href,step.label+' ↗'));
  if (gif) links.append(link(gif, 'GIF 원본 ↗'));
  if (mp4) links.append(link(mp4, 'MP4 보기 ↗'));
  if (links.childElementCount) content.append(links);
  if (range) {
    const picker=element('div','note-pick');
    const label=element('label','','관측할 전이 ');
    const step=document.createElement('input');step.type='number';step.className='note-step';step.min=record.first;step.max=record.last;step.value=record.last;step.required=true;
    label.append(step);
    const note=element('button','','프레임 열기 · 관측');note.type='button';
    note.onclick=()=>{if(step.reportValidity())AtlasVisualFeedback.open({run_id:record.id,phase:AtlasGroups.hasSource(record)?'suffix':'original',step:step.valueAsNumber})};
    picker.append(label,note);content.append(picker);
  }
  return content;
}

function createAttempt(demo) {
  const card = element('article', 'attempt');
  const preview = element('div', 'preview');
  const metadata = element('div', 'metadata');
  const status = element('p', 'playback-status');
  status.setAttribute('role', 'status');
  const poster = element('img', 'poster');
  poster.alt = '시연 ' + demo + '의 5카메라 관측';
  poster.loading = 'lazy';
  poster.decoding = 'async';
  poster.onerror = () => { poster.hidden = true; };
  const button = element('button', 'control');
  button.type = 'button';
  const empty = element('p', 'empty', '전체 전이 GIF 준비 전');
  let gif = '', animation = null, version = '';
  const label = (text, icon, pressed) => {
    const symbol = element('span', null, icon);
    symbol.setAttribute('aria-hidden', 'true');
    button.setAttribute('aria-pressed', String(pressed));
    button.replaceChildren(symbol, document.createTextNode(text));
  };
  function stop() {
    if (animation) {
      animation.onerror = animation.onload = null;
      animation.removeAttribute('src');
      animation.remove();
      animation = null;
    }
    card.classList.remove('is-playing');
    label('전체 전이 GIF 재생', '▶', false);
    status.textContent = '';
    playing = null;
  }
  button.onclick = () => {
    if (playing === stop) return stop();
    playing?.();
    playing = stop;
    animation = element('img', 'animation');
    animation.alt = '시연 ' + demo + ' 전체 전이. 공개 카메라 다섯 시점을 함께 재생합니다.';
    animation.width = poster.width;
    animation.height = poster.height;
    status.textContent = '고화질 GIF를 불러오는 중입니다.';
    animation.onload = () => { status.textContent = ''; };
    animation.onerror = () => {
      stop();
      status.textContent = 'GIF를 열지 못했습니다. 다시 재생해 주세요.';
    };
    card.classList.add('is-playing');
    label('재생 닫기', '■', true);
    preview.insertBefore(animation, button);
    animation.src = gif;
  };
  label('전체 전이 GIF 재생', '▶', false);
  preview.append(poster, button, empty);
  card.append(preview, metadata);
  function update(record, heading) {
    const next = JSON.stringify([record, heading]);
    if (next === version) return;
    version = next;
    gif = mediaUrl(record.gif, archiveImage);
    const still = mediaUrl(record.poster, archivePoster);
    if (!still) poster.hidden = true;
    else if (poster.getAttribute('src') !== still) {
      poster.hidden = false;
      poster.src = still;
    }
    poster.width = record.width || 768;
    poster.height = record.height || 552;
    button.hidden = !gif;
    empty.hidden = Boolean(gif);
    metadata.replaceChildren(attemptDetails(record, heading, gif, mediaUrl(record.mp4, sourceVideo)), status);
  }
  return {card, update};
}

const sections = new Map();
function renderDemo(demo, index) {
  let group = sections.get(demo.number);
  if (!group) {
    const section = element('section', 'demo');
    section.id = 'demo-' + demo.number;
    const heading = element('h2', 'demo-heading');
    const permalink = element('a', 'permalink', '시연 ' + demo.number);
    permalink.href = '#' + section.id;
    permalink.setAttribute('aria-label', '시연 ' + demo.number + ' 바로가기');
    heading.append(permalink);
    section.append(heading);
    group = {section, cards:new Map()};
    sections.set(demo.number, group);
    list.insertBefore(section, list.children[index] || null);
  }
  const attempts = [...demo.attempts].sort((a, b) => attemptNumber(b) - attemptNumber(a));
  attempts.forEach((row, i) => {
    let entry = group.cards.get(row.id);
    if (!entry) {
      entry = createAttempt(demo.number);
      entry.card.id = row.id;
      group.cards.set(row.id, entry);
      group.section.insertBefore(entry.card, group.section.children[i + 1] || null);
    }
    entry.update(row, attempts.length > 1 ? attemptNumber(row) || i + 1 : 0);
  });
}

function renderThrough(limit) {
  shown = Math.min(limit, demos.length);
  demos.slice(0, shown).forEach(renderDemo);
  more.hidden = shown >= demos.length;
}

function revealHash() {
  const attempt = /^#(atlas-demo(\d{4,})-a\d{2,})$/.exec(location.hash);
  const legacy = /^#demo-(\d+)$/.exec(location.hash);
  if (!attempt && !legacy) return;
  const number = Number(attempt ? attempt[2] : legacy[1]);
  const index = demos.findIndex(demo => demo.number === number);
  if (index === -1) return;
  if (shown <= index) renderThrough(Math.ceil((index + 1) / pageSize) * pageSize);
  document.getElementById(attempt ? attempt[1] : 'demo-' + number)?.scrollIntoView();
}

let loaded = false;
let etag = '';
async function loadCatalog() {
  const headers = etag ? {'If-None-Match': etag} : {};
  const response = await fetch('./catalog.json', {headers, cache:'no-store', signal:AbortSignal.timeout(12000)});
  if (response.status === 304) return;
  if (!response.ok) throw new Error('Catalog unavailable');
  const catalog = await response.json();
  if (catalog.schema !== 1 || !Array.isArray(catalog.demos)) throw new Error('Unsupported catalog');

  const anchor = window.scrollY > 0 && document.elementFromPoint(window.innerWidth / 2, 1)?.closest('.attempt,.demo,#more');
  const top = anchor && anchor.getBoundingClientRect().top;
  const oldestShown = demos[shown - 1]?.number;
  demos = catalog.demos.filter(demo => Number.isSafeInteger(demo.number) && demo.number > 0 && Array.isArray(demo.attempts))
    .map(demo => ({...demo, attempts: demo.attempts.filter(matches)}))
    .filter(demo => demo.attempts.length)
    .sort((a, b) => b.number - a.number);
  const published = new Map(demos.map(d => [d.number, new Set(d.attempts.map(a => a.id))]));
  for (const [number, group] of sections) {
    const remaining = published.get(number);
    if (!remaining) {
      group.section.remove();
      sections.delete(number);
      continue;
    }
    for (const [id, entry] of group.cards) {
      if (!remaining.has(id)) {
        entry.card.remove();
        group.cards.delete(id);
      }
    }
  }
  document.querySelector('#count').textContent = demos.length + '개 시연 · 시연 번호 내림차순';
  notice.hidden = demos.length > 0;
  if (!demos.length) notice.textContent = pairedFilter ? `아직 종료된 ${groupFilter} 좌우 비교 시연이 없습니다.` : '이 그룹에 등록된 종료 시연이 없습니다.';
  renderThrough(Math.max(pageSize, demos.findIndex(demo => demo.number === oldestShown) + 1));
  if (!loaded) revealHash();
  else if (anchor?.isConnected) window.scrollBy(0, anchor.getBoundingClientRect().top - top);
  loaded = true;
  etag = response.headers.get('ETag') || '';
}

let timer, loading = false;
async function refreshCatalog() {
  clearTimeout(timer);
  if (loading || document.hidden) return;
  loading = true;
  try {
    await loadCatalog();
  } catch {
    if (!loaded) notice.textContent = '종료 기록 연결을 다시 시도하고 있습니다.';
  } finally {
    loading = false;
    if (!document.hidden) timer = setTimeout(refreshCatalog, 10000);
  }
}

more.onclick = () => renderThrough(shown + pageSize);
window.addEventListener('hashchange', revealHash);
window.addEventListener('online', refreshCatalog);
document.addEventListener('visibilitychange', refreshCatalog);
window.addEventListener('pagehide', () => { clearTimeout(timer); playing?.(); });
window.addEventListener('pageshow', refreshCatalog);
refreshCatalog();
