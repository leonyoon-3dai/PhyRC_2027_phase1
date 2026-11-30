import {mkdir,readFile,writeFile,copyFile} from 'node:fs/promises';
const files=['index.html','mobile.html','style.css','app.js','pilot45/index.html','pilot45/catalog.json','pilot45/viewer.js','pilot45/viewer.css'];
const content={};
for(const f of files){const ext=f.split('.').pop();content['/'+f]=[({js:'application/javascript',json:'application/json',html:'text/html',css:'text/css'})[ext]+'; charset=utf-8', await readFile('dashboard/'+f,'utf8')]}
content['/']=content['/index.html'];content['/pilot45/']=content['/pilot45/index.html'];
const src=await readFile('dashboard/worker.mjs','utf8');
const code=src.replace('const target=new URL(env.PHYRC_ORIGIN);',`if(url.pathname==='/pilot45')return Response.redirect(url.origin+'/pilot45/'+url.search,302);
  if(Object.hasOwn(STATIC,url.pathname)){const [type,data]=STATIC[url.pathname];return new Response(request.method==='HEAD'?null:data,{headers:{'content-type':type,'cache-control':'private, no-cache','referrer-policy':'no-referrer'}});}
  const target=new URL(env.PHYRC_ORIGIN);`);
await mkdir('dist/server',{recursive:true});await mkdir('dist/.openai',{recursive:true});
await writeFile('dist/server/index.js','const STATIC='+JSON.stringify(content)+';\n'+code);
await copyFile('.openai/hosting.json','dist/.openai/hosting.json');
