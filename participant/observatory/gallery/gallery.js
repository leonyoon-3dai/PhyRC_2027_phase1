const pageSize = 10;
const list = document.querySelector('#demos');
const more = document.querySelector('#more');
const notice = document.querySelector('#notice');
let demos = [];
let shown = 0;
let playing = null;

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

function buildAttempt(demo, record, index, count) {
  const card = element('article', 'attempt');
  const preview = element('div', 'preview');
  const metadata = element('div', 'metadata');
  const status = element('p', 'playback-status');
  status.setAttribute('role', 'status');
  const gif = mediaUrl(record.gif, archiveImage);
  const still = mediaUrl(record.poster, archivePoster);
  const mp4 = mediaUrl(record.mp4, sourceVideo);

  if (still) {
    const poster = element('img', 'poster');
    poster.alt = '시연 ' + demo + '의 5카메라 관측';
    poster.loading = 'lazy';
    poster.decoding = 'async';
    poster.width = record.width || 768;
    poster.height = record.height || 552;
    poster.src = still;
    poster.onerror = () => poster.remove();
    preview.append(poster);
  }

  if (gif) {
    const button = element('button', 'control');
    button.type = 'button';
    button.setAttribute('aria-pressed', 'false');
    const label = (text, icon) => {
      const symbol = element('span', null, icon);
      symbol.setAttribute('aria-hidden', 'true');
      button.replaceChildren(symbol, document.createTextNode(text));
    };
    label('전체 전이 GIF 재생', '▶');
    let animation = null;
    function stop() {
      if (animation) {
        animation.onerror = animation.onload = null;
        animation.removeAttribute('src');
        animation.remove();
        animation = null;
      }
      card.classList.remove('is-playing');
      button.setAttribute('aria-pressed', 'false');
      label('전체 전이 GIF 재생', '▶');
      status.textContent = '';
      playing = null;
    }
    button.onclick = () => {
      if (playing === stop) return stop();
      playing?.();
      playing = stop;
      animation = element('img', 'animation');
      animation.alt = '시연 ' + demo + ' 전체 전이. 공개 카메라 다섯 시점을 함께 재생합니다.';
      animation.width = record.width || 768;
      animation.height = record.height || 552;
      status.textContent = '고화질 GIF를 불러오는 중입니다.';
      animation.onload = () => { status.textContent = ''; };
      animation.onerror = () => {
        stop();
        status.textContent = 'GIF를 열지 못했습니다. 다시 재생해 주세요.';
      };
      card.classList.add('is-playing');
      button.setAttribute('aria-pressed', 'true');
      label('재생 닫기', '■');
      preview.insertBefore(animation, button);
      animation.src = gif;
    };
    preview.append(button);
  } else {
    preview.append(element('p', 'empty', '전체 전이 GIF 준비 전'));
  }

  if (count > 1) {
    const number = attemptNumber(record) || index + 1;
    metadata.append(element('h3', 'attempt-heading', '시도 ' + number));
  }
  const details = element('dl');
  field(details, '시작 조건', record.start || '기록 없음');
  field(details, '종료 조건', record.end || '기록 없음');
  if (record.observation) field(details, '종료 관측', record.observation);
  const metrics = element('dl', 'metrics');
  const range = Number.isSafeInteger(record.first) && Number.isSafeInteger(record.last) && record.first >= 0 && record.last >= record.first;
  field(metrics, '전이 구간', range ? record.first + '–' + record.last : '기록 없음');
  field(metrics, '실행 시간', duration(record.elapsedSeconds));
  field(metrics, '시뮬레이션', range ? Number(((record.last - record.first) / 20).toFixed(2)) + '초' : '기록 없음');
  if (record.scoreValid === true && Number.isFinite(record.score)) {
    field(metrics, '로컬 평가', record.score + '/50점');
    if (typeof record.success === 'boolean') field(metrics, '착의 성공', record.success ? '달성' : '미달');
  } else {
    field(metrics, '로컬 평가', '미확인');
  }
  metadata.append(details, metrics);
  const links = element('div', 'links');
  if (gif) links.append(link(gif, 'GIF 원본 ↗'));
  if (mp4) links.append(link(mp4, 'MP4 보기 ↗'));
  if (links.childElementCount) metadata.append(links);
  metadata.append(status);
  card.append(preview, metadata);
  return card;
}

function appendUntil(limit) {
  const fragment = document.createDocumentFragment();
  while (shown < Math.min(limit, demos.length)) {
    const demo = demos[shown++];
    const section = element('section', 'demo');
    section.id = 'demo-' + demo.number;
    const heading = element('h2', 'demo-heading');
    const permalink = element('a', 'permalink', '시연 ' + demo.number);
    permalink.href = '#' + section.id;
    permalink.setAttribute('aria-label', '시연 ' + demo.number + ' 바로가기');
    heading.append(permalink);
    section.append(heading);
    const attempts = Array.isArray(demo.attempts) ? [...demo.attempts] : [];
    attempts.sort((a, b) => attemptNumber(b) - attemptNumber(a));
    attempts.forEach((row, index) => {
      section.append(buildAttempt(demo.number, row, index, attempts.length));
    });
    if (!attempts.length) section.append(element('p', 'unavailable', '종료 기록을 확인하는 중입니다.'));
    fragment.append(section);
  }
  list.append(fragment);
  more.hidden = shown >= demos.length;
}

function revealHash() {
  const match = /^#demo-(\d+)$/.exec(location.hash);
  if (!match) return;
  const index = demos.findIndex(demo => demo.number === Number(match[1]));
  if (index === -1) return;
  if (shown <= index) appendUntil(Math.ceil((index + 1) / pageSize) * pageSize);
  document.getElementById('demo-' + demos[index].number)?.scrollIntoView();
}

async function loadCatalog() {
  const response = await fetch('./catalog.json', {cache:'no-cache'});
  if (!response.ok) throw new Error('Catalog unavailable');
  const catalog = await response.json();
  if (catalog.schema !== 1 || !Array.isArray(catalog.demos)) throw new Error('Unsupported catalog');
  demos = catalog.demos.filter(demo => Number.isSafeInteger(demo.number) && demo.number > 0)
    .sort((a, b) => b.number - a.number);
  document.querySelector('#count').textContent = demos.length + '개 시연 · 시연 번호 내림차순';
  notice.hidden = demos.length > 0;
  if (!demos.length) notice.textContent = '등록된 종료 시연이 없습니다.';
  appendUntil(pageSize);
  revealHash();
}

more.onclick = () => appendUntil(shown + pageSize);
window.addEventListener('hashchange', revealHash);
window.addEventListener('pagehide', () => playing?.());
loadCatalog().catch(() => {
  notice.hidden = false;
  notice.textContent = '종료 기록을 불러오지 못했습니다. 페이지를 새로고침해 주세요.';
});
