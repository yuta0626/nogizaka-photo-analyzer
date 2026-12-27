// App shell revision: 77 (bump for every app release).
// Cache keys include the Git blob ID so only changed photo packs need downloading.
importScripts('./photo-manifest.js');
const SHELL='nogi-photo-shell-v1', PHOTOS='nogi-photo-assets-v1';
const root=new URL(self.registration.scope), url=p=>new URL(p,root).href;
const shell=url('index.html'), disabled=url('__photo_cache_disabled__');
const files=new Map(PHOTO_FILES.map(([path,sha,size])=>[path,{path,sha,size,key:url(path)+'?nogi_sha='+sha}]));
let generation=0, pending=new Map(), clearing=false;
const delay=ms=>new Promise(r=>setTimeout(r,ms));
function limiter(max){
  let running=0;const waiting=[];
  return async fn=>{
    if(running>=max)await new Promise(r=>waiting.push(r));else running++;
    try{return await fn();}finally{const next=waiting.shift();if(next)next();else running--;}
  };
}
const limited=limiter(3),limitRange=limiter(2);
async function network(request, retry=2, consume){
  return limited(async()=>{
    for(let i=0;;i++){
      const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),20000);
      try{
        const response=await fetch(request,{signal:controller.signal});
        if(response.ok&&consume)return await consume(response);
        if(response.ok||response.status===416||i===retry){
          const body=await response.arrayBuffer();
          const headers=new Headers(response.headers);
          headers.delete('Content-Encoding');headers.set('Content-Length',String(body.byteLength));
          return new Response(body,{status:response.status,headers});
        }
        if(response.status<500&&response.status!==429)return response;
      }catch(e){if(i===retry)throw e;}
      finally{clearTimeout(timer);}
      await delay(350*(i+1));
    }
  });
}
async function valid(body,f){
  if(body.byteLength!==f.size)return false;
  const header=new TextEncoder().encode('blob '+f.size+'\0'), bytes=new Uint8Array(header.length+f.size);
  bytes.set(header);bytes.set(new Uint8Array(body),header.length);
  const digest=await crypto.subtle.digest('SHA-1',bytes);
  return [...new Uint8Array(digest)].map(n=>n.toString(16).padStart(2,'0')).join('')===f.sha;
}
async function enabled(){return !clearing&&!(await (await caches.open(SHELL)).match(disabled));}
async function full(f,repair=false,wantResponse=true){
  const cache=await caches.open(PHOTOS), old=await cache.match(f.key);
  if(old&&(!repair||await valid(await (wantResponse?old.clone():old).arrayBuffer(),f)))return wantResponse?old:undefined;
  if(pending.has(f.key)){const result=await pending.get(f.key);return wantResponse?result.clone():undefined;}
  const token=generation;
  // Keep download, SHA validation and Cache.put within the same bounded job.
  const work=network(new Request(f.key,{cache:'no-store'}),2,async response=>{
    const body=await response.arrayBuffer();
    if(!await valid(body,f))throw Error('画像の整合性エラー: '+f.path);
    const result=new Response(body,{headers:{'Content-Type':response.headers.get('Content-Type')||'application/octet-stream','Content-Length':String(f.size),'Accept-Ranges':'bytes'}});
    if(token===generation&&await enabled())await cache.put(f.key,result.clone());
    return result;
  }).then(result=>{if(!result.ok)throw Error('HTTP '+result.status);return result;});
  pending.set(f.key,work);
  try{const result=await work;return wantResponse?result.clone():undefined;}finally{pending.delete(f.key);}
}
async function ranged(response,range){
  const bytes=await response.blob(), size=bytes.size;
  const match=/^bytes=(\d*)-(\d*)$/.exec(range);
  let start,end;
  if(match&&(match[1]||match[2])){
    start=match[1]?Number(match[1]):Math.max(0,size-Number(match[2]));
    end=match[1]&&match[2]?Math.min(size-1,Number(match[2])):size-1;
  }
  if(!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||start>=size||end<start)
    return new Response(null,{status:416,headers:{'Content-Range':'bytes */'+size}});
  return new Response(bytes.slice(start,end+1),{status:206,headers:{
    'Content-Type':response.headers.get('Content-Type')||'application/octet-stream',
    'Content-Range':'bytes '+start+'-'+end+'/'+size,'Content-Length':String(end-start+1),'Accept-Ranges':'bytes'}});
}
self.addEventListener('install',event=>event.waitUntil((async()=>{
  const response=await fetch(shell,{cache:'no-store'});
  if(!response.ok)throw Error('App shell unavailable');
  await (await caches.open(SHELL)).put(shell,response);
  await self.skipWaiting();
})()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('fetch',event=>{
  const req=event.request,u=new URL(req.url);
  if(req.method!=='GET'||u.origin!==root.origin||!u.pathname.startsWith(root.pathname))return;
  const path=u.pathname.slice(root.pathname.length);
  if(req.mode==='navigate'&&(!path||path==='index.html')){
    // A successfully installed worker has a matching app shell. Avoid waiting for weak networks.
    event.respondWith((async()=> (await (await caches.open(SHELL)).match(shell))||fetch(req))());return;
  }
  const f=files.get(path);if(!f)return;
  event.respondWith((async()=>{
    const range=req.headers.get('Range');
    const cache=await caches.open(PHOTOS), hit=await cache.match(f.key);
    if(hit)return range?limitRange(()=>ranged(hit,range)):hit;
    // An uncached zoom should not wait for an entire high-resolution pack.
    if(range||!await enabled())return network(req);
    try{return await full(f);}catch(e){return network(req,0);}
  })());
});
async function status(){
  const cache=await caches.open(PHOTOS), keys=new Set((await cache.keys()).map(r=>r.url));
  const entries=[...files.values()], saved=entries.filter(f=>keys.has(f.key));
  return {total:entries.length,bytes:entries.reduce((s,f)=>s+f.size,0),count:saved.length,
    savedBytes:saved.reduce((s,f)=>s+f.size,0),paths:entries.map(f=>f.path),
    missing:entries.filter(f=>!keys.has(f.key)).map(f=>f.path),enabled:await enabled(),
    shell:!!(await (await caches.open(SHELL)).match(shell))};
}
self.addEventListener('message',event=>{
  const port=event.ports[0];if(!port)return;
  event.waitUntil((async()=>{
    try{
      const {action,path,repair}=event.data||{};let result;
      if(action==='status')result=await status();
      else if(action==='enable'){if(clearing)throw Error('削除中');await (await caches.open(SHELL)).delete(disabled);}
      else if(action==='save'){if(!files.has(path)||!await enabled())throw Error('保存停止中');await full(files.get(path),repair,false);}
      else if(action==='prune'){
        const cache=await caches.open(PHOTOS), keys=new Set([...files.values()].map(f=>f.key));
        for(const req of await cache.keys())if(!keys.has(req.url))await cache.delete(req);
      }else if(action==='clear'){
        clearing=true;generation++;
        try{
          await (await caches.open(SHELL)).put(disabled,new Response('disabled'));
          await Promise.allSettled([...pending.values()]);
          await caches.delete(PHOTOS);
        }finally{clearing=false;}
      }else throw Error('Unknown action');
      port.postMessage({ok:true,result});
    }catch(e){port.postMessage({ok:false,error:String(e.message||e)});}
  })());
});
