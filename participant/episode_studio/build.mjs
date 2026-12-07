import { mkdir, readFile, writeFile } from 'node:fs/promises';
const assets = {};
for (const [name, mime, routes] of [
  ['index.html', 'text/html', ['/', '/index.html']],
  ['studio.css', 'text/css', ['/studio.css']],
  ['studio.js', 'text/javascript', ['/studio.js']],
  ['FONT-LICENSE.txt', 'text/plain', ['/FONT-LICENSE.txt']]
]) {
  const body = await readFile(new URL(name, import.meta.url), 'utf8');
  for (const route of routes) assets[route] = [mime + '; charset=utf-8', body];
}
const font = await readFile(new URL('noto-sans-kr.woff2', import.meta.url));
assets['/noto-sans-kr.woff2'] = ['font/woff2', font.toString('base64'), true];
const build = new URL('dist/server/', import.meta.url);
await mkdir(build, {recursive:true});
await writeFile(new URL('index.js', build),
  'const ASSETS = ' + JSON.stringify(assets) + ';\n' + await readFile(new URL('worker.mjs', import.meta.url),'utf8'));
