import {copyFile, mkdir, readFile, writeFile} from 'node:fs/promises';

const files = [
  'index.html', 'mobile.html', 'style.css', 'groups.js', 'visual-feedback.js', 'visual-feedback.css', 'app.js',
  'pilot45/index.html', 'pilot45/catalog.json', 'pilot45/viewer.js', 'pilot45/viewer.css',
  'gallery/index.html', 'gallery/gallery.css', 'gallery/gallery.js',
];
const mime = {js:'application/javascript', json:'application/json', html:'text/html', css:'text/css'};
const content = {};
for (const file of files) {
  content['/' + file] = [mime[file.split('.').pop()] + '; charset=utf-8', await readFile('dashboard/' + file, 'utf8')];
}
for (const path of ['/', '/pilot45/', '/gallery/']) content[path] = content[path + 'index.html'];

const worker = await readFile('dashboard/worker.mjs', 'utf8');
const storageImport = "import { galleryStore } from './gallery-store.mjs';";
if (!worker.includes(storageImport)) throw new Error('Missing gallery storage import in worker');
const store = await readFile('dashboard/gallery-store.mjs', 'utf8');
const bundle = 'const STATIC = ' + JSON.stringify(content) + ';\n' + store + '\n' + worker.replace(storageImport, '');
await mkdir('dist/server', {recursive:true});
await mkdir('dist/.openai', {recursive:true});
await writeFile('dist/server/index.js', bundle);
await copyFile('.openai/hosting.json', 'dist/.openai/hosting.json');
