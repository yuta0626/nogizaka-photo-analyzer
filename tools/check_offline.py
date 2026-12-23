"""Actual photo packs, browser Cache Storage, offline navigation and Range regression."""
import json
import threading
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass

def main():
    rows=json.loads(Path('photo-manifest.js').read_text().split('const PHOTO_FILES=')[1].rstrip().rstrip(';'))
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as p:
        for engine,opts in [(p.chromium,{'viewport':{'width':1366,'height':900}}),(p.webkit,dict(p.devices['iPhone 13']))]:
            browser=engine.launch()
            context=browser.new_context(**opts,reduced_motion='reduce')
            page=context.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/',wait_until='domcontentloaded')
            page.wait_for_function('navigator.serviceWorker.controller && !offlineSave.disabled',timeout=30000)
            page.evaluate("""()=>{window.askWorker=(action,extra={})=>new Promise((resolve,reject)=>{
                const c=new MessageChannel();c.port1.onmessage=e=>e.data.ok?resolve(e.data.result):reject(Error(e.data.error));
                navigator.serviceWorker.controller.postMessage({action,...extra},[c.port2]);});}""")
            page.evaluate("document.querySelector('[data-tab=settings]').click();currentSeries().name='offline-test';persist();")
            page.locator('#offlineSave').click()
            page.wait_for_function("!offlineSave.disabled && offlineProgress.value===offlineProgress.max",timeout=240000)
            stored=page.evaluate("askWorker('status')")
            assert stored['count']==len(rows) and stored['savedBytes']==sum(r[2] for r in rows),stored
            assert not stored['missing']
            # Corrupt one cached pack, then verify the targeted repair restores it.
            first=rows[0]
            page.evaluate('''async row=>{
              const cache=await caches.open('nogi-photo-assets-v1');
              const key=new URL(row[0],location.href).href+'?nogi_sha='+row[1];
              await cache.put(key,new Response('corrupted'));
            }''',first)
            page.evaluate("path=>askWorker('save',{path,repair:true})",first[0])
            assert page.evaluate('''async row=>(await (await (await caches.open('nogi-photo-assets-v1')).match(new URL(row[0],location.href).href+'?nogi_sha='+row[1])).arrayBuffer()).byteLength''',first)==first[2]
            context.set_offline(True)
            page.reload(wait_until='domcontentloaded',timeout=30000)
            assert page.locator('.app-version').inner_text()=='ver.74'
            assert page.evaluate("currentSeries().name")== 'offline-test'
            page.wait_for_function('navigator.serviceWorker.controller && !offlineSave.disabled',timeout=30000)
            # All three kinds, full and partial data, offline.
            result=page.evaluate("""async paths=>{
              const [normal,replacement,pack]=await Promise.all(paths.map(p=>fetch(p)));
              const range=await fetch(paths[2],{headers:{Range:'bytes=7-42'}});
              const full=new Uint8Array(await pack.arrayBuffer()), part=new Uint8Array(await range.arrayBuffer());
              const bad=await fetch(paths[2],{headers:{Range:'bytes=999999999-'}});
              return [normal.ok,replacement.ok,range.status,range.headers.get('Content-Range'),part.length,part.every((x,i)=>x===full[i+7]),bad.status];
            }""",[next(r[0] for r in rows if r[0].startswith('p60/')),next(r[0] for r in rows if r[0].startswith('replacements66/')),next(r[0] for r in rows if r[0].endswith('.bin'))])
            assert result[:3]==[True,True,206] and result[3].startswith('bytes 7-42/') and result[4:]==[36,True,416],result
            page.evaluate("""document.getElementById('showPhotos').click()""")
            page.locator('#photoLayer canvas').first.wait_for(timeout=30000)
            page.wait_for_function("document.querySelector('#photoLayer canvas')?.width>120",timeout=30000)
            slot=page.locator('#photoLayer canvas').first.evaluate('(el)=>{const id=Number(el.dataset.slot);el.click();return id}')

            page.locator('#photoZoom canvas').wait_for(state='visible')
            page.wait_for_function("!photoZoom.hasAttribute('data-hd-loading')",timeout=20000)
            expected=page.evaluate('''async id=>{
              const paths=await (await fetch('hd60/index.json')).json();
              const [pack,start,length]=paths[id];
              const r=await fetch('hd60/'+pack+'.bin',{headers:{Range:'bytes='+start+'-'+(start+length-1)}});
              const image=new Image();const url=URL.createObjectURL(await r.blob());
              image.src=url;await image.decode();URL.revokeObjectURL(url);
              return [image.naturalWidth,image.naturalHeight];
            }''',slot)
            # For a replacement photograph, compare the actual replacement instead.
            if any(r[0]==f'replacements66/{slot}.webp' for r in rows):
                expected=page.evaluate('''async id=>{const i=new Image();i.src='replacements66/'+id+'.webp';await i.decode();return [i.naturalWidth,i.naturalHeight]}''',slot)
            assert page.locator('#photoZoom canvas').evaluate('(c)=>[c.width,c.height]')==expected
            assert page.locator('#photoZoom canvas').evaluate('(c)=>c.width>0&&c.getContext("2d").getImageData(c.width/2,c.height/2,1,1).data[3]===255')
            page.evaluate("photoZoom.click();photoViewer.close();document.querySelector('[data-tab=settings]').click()")
            page.on('dialog',lambda d:d.accept())
            page.locator('#offlineClear').click()
            page.wait_for_function("!offlineSave.disabled && offlineProgress.value===0")
            assert page.evaluate("currentSeries().name")== 'offline-test'
            page.reload(wait_until='domcontentloaded')
            assert page.locator('.app-version').inner_text()=='ver.74'
            assert page.evaluate("currentSeries().name")== 'offline-test'
            print(engine.name,'offline shell, all',len(rows),'files,',stored['savedBytes'],'bytes, Range, photo rendering and isolated deletion OK',flush=True)
            browser.close()
    server.shutdown()
if __name__=='__main__':main()
