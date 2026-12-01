import assert from 'node:assert/strict';
import test from 'node:test';
import worker from '../participant/observatory/worker.mjs';

const site = 'https://owner.example';
const env = {PHYRC_ORIGIN:'https://private-origin.example',PHYRC_ORIGIN_KEY:'isolated-fixture'};
const request = (headers={}, body='{}') => new Request(site+'/api/visual-feedback',{method:'POST',body,
  headers:{Origin:site,'Content-Type':'application/json',...headers}});

test('only an authenticated same-origin Site request can reach the observation intake', async t=>{
  let seen;
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    seen={url,options};return new Response('{}',{status:201,headers:{'Content-Type':'application/json'}});
  });
  for (const [headers,code] of [[{Origin:'null'},403],[{Origin:'https://elsewhere.example'},403],
      [{'Sec-Fetch-Site':'cross-site'},403],[{'Content-Type':'text/plain'},415],[{'Content-Length':'99999'},413]]) {
    assert.equal((await worker.fetch(request(headers),env)).status,code);
    assert.equal(seen,undefined);
  }
  assert.equal((await worker.fetch(request({},'a'.repeat(17000)),env)).status,413);
  const response=await worker.fetch(request({Authorization:'Bearer fixture','X-PhyRC-Origin-Key':'untrusted'}),env);
  assert.equal(response.status,201);
  assert.equal(seen.url,env.PHYRC_ORIGIN+'/api/visual-feedback');
  assert.equal(seen.options.headers.get('X-PhyRC-Origin-Key'),env.PHYRC_ORIGIN_KEY);
  assert.equal(seen.options.headers.get('X-PhyRC-Request-Kind'),'visual-feedback');
  assert.equal(seen.options.headers.has('Authorization'),false);
  assert.equal((await worker.fetch(new Request(site+'/api/intervene',{method:'POST'}),env)).status,405);
});

test('immutable exact frame GET is restricted to physical run, phase and transition',async t=>{
  t.mock.method(globalThis,'fetch',async ()=>new Response('jpg',{headers:{'Content-Type':'image/jpeg'}}));
  const get=async path=>worker.fetch(new Request(site+path),env);
  for(const phase of ['prefix','suffix','original'])
    assert.equal((await get('/live/frames/atlas-demo0039-a01/'+phase+'/0.jpg')).status,200);
  assert.equal((await get('/live/frames/atlas-demo0039-a01/other/0.jpg')).status,404);
  assert.equal((await get('/live/frames/atlas-demo0039-a01/suffix/record.json')).status,404);
});
