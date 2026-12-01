import { galleryStore } from './gallery-store.mjs';

// The owner-private Site authenticates viewers. Each host route is explicitly scoped.
export default {
 async fetch(request, env) {
  const url=new URL(request.url);
  if (url.pathname === '/gallery/catalog.json' || url.pathname.startsWith('/gallery/media/')) {
    return galleryStore(request, env);
  }
  const feedback=url.pathname==='/api/visual-feedback';
  let body;
  if(feedback){
   if(request.method!=='POST')return new Response(null,{status:405,headers:{Allow:'POST'}});
   if(request.headers.get('Origin')!==url.origin || (request.headers.has('Sec-Fetch-Site') && request.headers.get('Sec-Fetch-Site')!=='same-origin'))
    return new Response(null,{status:403});
   if(!/^application\/json(?:\s*;|$)/i.test(request.headers.get('Content-Type')||''))return new Response(null,{status:415});
   if(Number(request.headers.get('Content-Length') || 0)>16384)return new Response(null,{status:413});
   const reader=request.body?.getReader();if(!reader)return new Response(null,{status:400});
   let size=0;const chunks=[];
   while(true){
    const {value,done}=await reader.read();if(done)break;
    size+=value.byteLength;if(size>16384){await reader.cancel();return new Response(null,{status:413})}
    chunks.push(value);
   }
   body=new Uint8Array(size);let offset=0;
   for(const chunk of chunks){body.set(chunk,offset);offset+=chunk.length}
  }else if (!['GET','HEAD'].includes(request.method)) return new Response(null,{status:405});
  if (url.pathname === '/gallery' || url.pathname === '/pilot45') {
    return Response.redirect(url.origin + url.pathname + '/' + url.search, 302);
  }
  if (typeof STATIC !== 'undefined' && Object.hasOwn(STATIC, url.pathname)) {
    const [type, body] = STATIC[url.pathname];
    return new Response(request.method === 'HEAD' ? null : body, {headers: {
      'Content-Type':type, 'Cache-Control':'private, no-cache', 'Referrer-Policy':'no-referrer'
    }});
  }
  const replay = /^\/live\/replay\/atlas-demo[0-9]{4,}-a[0-9]{2,}\/(?:0|[1-9][0-9]{0,5})\.mp4$/.test(url.pathname);
  const exactFrame=/^\/live\/frames\/atlas-demo[0-9]{4,}-a[0-9]{2,}\/(original|prefix|suffix)\/(0|[1-9][0-9]{0,5})\.jpg$/.test(url.pathname);
  if (!feedback && !replay && !exactFrame && !/^\/(?:|index\.html|mobile\.html|app\.js|style\.css|live\/(?:runs\/atlas-demo[0-9]{4,}-a[0-9]{2,}\.(?:mp4|gif)|state\.json|performance\.json|(?:left|right)\.(?:mp4|jpg))|pilot45(?:\/[\w.-]*)?|pilot45-media\/[1-9][0-9]?\.(?:mp4|gif|json))$/.test(url.pathname)) return new Response(null,{status:404});
  const target=new URL(env.PHYRC_ORIGIN);
  target.pathname=url.pathname;target.search=url.search;
  const headers=new Headers({'X-PhyRC-Origin-Key':env.PHYRC_ORIGIN_KEY});
  if(feedback){headers.set('Content-Type','application/json');headers.set('X-PhyRC-Request-Kind','visual-feedback')}
  for(const k of ['range','if-none-match','if-modified-since','if-range'])if(request.headers.has(k))headers.set(k,request.headers.get(k));
  try {
   const upstream=await fetch(target.toString(),{method:request.method,headers,body,redirect:'manual',cache:'no-store'});
   if(upstream.status>=500 || (upstream.status>=300 && upstream.status<400 && upstream.status!==304))throw Error('origin');
   const out=new Headers();
   for(const k of ['content-type','content-range','content-length','accept-ranges','last-modified','etag'])if(upstream.headers.has(k))out.set(k,upstream.headers.get(k));
   out.set('Cache-Control',(replay || exactFrame) && [200,206,304].includes(upstream.status) ? 'private, max-age=3600, immutable' : 'private, no-store');out.set('X-Content-Type-Options','nosniff');out.set('Referrer-Policy','no-referrer');
   return new Response(upstream.body,{status:upstream.status,headers:out});
  } catch {
   return new Response('GPU 서버와 연결을 확인하고 있습니다. 잠시 후 다시 열어 주세요.',{status:503,headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store'}});
  }
 }
};
