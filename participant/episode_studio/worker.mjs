const CAMERA = /^\/api\/frame\/(?:episode-[0-9a-f]{32}\/[1-9][0-9]{0,9}\/)?(overview|robot_[01]_(head|wrist))$/;
const EVENT_PAGE = /^\/api\/events\/[0-9]{1,17}$/;
const READ_ROUTES = new Set(['/api/state', '/api/events']);
const CONTROL_ROUTES = new Set(['/api/chat', '/api/control']);

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (Object.hasOwn(ASSETS, url.pathname)) {
      if (!['GET','HEAD'].includes(request.method)) return new Response(null, {status:405});
      const [contentType, asset, binary] = ASSETS[url.pathname];
      const body = binary ? Uint8Array.from(atob(asset), character => character.charCodeAt(0)) : asset;
      return new Response(request.method === 'HEAD' ? null : body, {headers:{
        'Content-Type':contentType, 'Cache-Control':'private, no-cache',
        'Referrer-Policy':'no-referrer', 'X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
      }});
    }
    const write = CONTROL_ROUTES.has(url.pathname);
    if (!write && !READ_ROUTES.has(url.pathname) && !EVENT_PAGE.test(url.pathname) && !CAMERA.test(url.pathname)) {
      return new Response(null, {status:404});
    }
    if (write ? request.method !== 'POST' : request.method !== 'GET') {
      return new Response(null, {status:405});
    }
    if (!env.PHYRC_EPISODE_ORIGIN || !env.PHYRC_EPISODE_KEY) {
      return Response.json({error:'시뮬레이터 연결을 준비 중입니다.'}, {status:503});
    }
    let body;
    if (write) {
      if (request.headers.get('Origin') !== url.origin) return new Response(null,{status:403});
      if (!/^application\/json(?:;|$)/i.test(request.headers.get('Content-Type') || '')) {
        return new Response(null,{status:415});
      }
      const reader = request.body?.getReader();
      if (!reader) return new Response(null,{status:400});
      const chunks = [];
      let length = 0;
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        length += value.byteLength;
        if (length > 8192) {
          await reader.cancel();
          return new Response(null,{status:413});
        }
        chunks.push(value);
      }
      body = new Uint8Array(length);
      let offset = 0;
      for (const block of chunks) {
        body.set(block, offset);
        offset += block.byteLength;
      }
    }
    const target = new URL(url.pathname, env.PHYRC_EPISODE_ORIGIN);
    try {
      const reply = await fetch(target, {method:request.method, body, redirect:'manual',
        headers:{'X-PhyRC-Episode-Key':env.PHYRC_EPISODE_KEY, ...(write ? {'Content-Type':'application/json'} : {})}});
      if (reply.status >= 300 && reply.status < 400) throw Error('Unexpected origin redirect');
      const contentType = reply.headers.get('Content-Type') || '';
      if (!contentType.startsWith('application/json') && !contentType.startsWith('image/jpeg')) {
        throw Error('Unexpected response from simulator');
      }
      return new Response(reply.body,{status:reply.status, headers:{
        'Content-Type':contentType, 'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff'
      }});
    } catch {
      return Response.json({error:'GPU 서버에 연결할 수 없습니다.'}, {status:503});
    }
  }
};
