"""Actual photo packs, browser Cache Storage, offline navigation and Range regression."""
import json
import threading
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass

# Counts explicit ownership of decoded sources, not Safari's internal RAM or GPU allocation.
TRACK_IMAGES = """()=>{
  const Native=window.Image, desc=Object.getOwnPropertyDescriptor(HTMLImageElement.prototype,'src');
  const held=new Map(),peak={sheet:0,hd:0,replacement:0};
  let serial=0;
  window.Image=function(...args){
    const image=new Native(...args),id=++serial,remove=image.removeAttribute;
    Object.defineProperty(image,'src',{get(){return desc.get.call(this)},set(v){
      const type=String(v).startsWith('blob:')?'hd':String(v).includes('p60/')?'sheet':String(v).includes('replacements66/')?'replacement':null;
      if(type){held.set(id,type);peak[type]=Math.max(peak[type],[...held.values()].filter(x=>x===type).length);}
      else held.delete(id);
      desc.set.call(this,v);
    }});
    image.removeAttribute=function(name){if(name==='src')held.delete(id);return remove.call(this,name)};
    return image;
  };
  window.Image.prototype=Native.prototype;
  window.photoTestStats=()=>({peak:{...peak},active:[...held.values()]});
}"""

def stress(page,engine):
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("window.lifeMark=123")
    page.wait_for_function("document.querySelector('#photoLayer canvas')?.width>0",timeout=30000)
    page.evaluate("""()=>{window.backgroundEffects=0;window.backgroundObserver=new MutationObserver(records=>{
      for(const r of records)for(const n of r.addedNodes)if(n.nodeType===1&&n.matches('.slide-glints'))backgroundEffects++;
    });backgroundObserver.observe(photoLayer,{childList:true});}""")
    # Run real animation while staying on the same document; then retain only old canvases to test explicit release.
    page.wait_for_timeout(20000)
    assert page.evaluate("()=>{backgroundObserver.disconnect();return backgroundEffects===0 && [...photoLayer.querySelectorAll('canvas')].every(c=>Math.max(c.width,c.height)<=320)}")
    page.evaluate("window.oldCanvases=[...document.querySelectorAll('#photoLayer canvas')];showPhotos.click()")
    assert page.evaluate("oldCanvases.length>0 && oldCanvases.every(c=>c.width===0&&c.height===0)")
    page.evaluate("window.oldCanvases=[]")
    for _ in range(6):
        page.wait_for_function("document.querySelector('#photoLayer canvas')?.width>120",timeout=30000)
        mode=page.locator('#photoMotion').get_attribute('title')
        if mode!='スライドショー':
            # Include rapid cancellation and completed full-resolution zoom.
            page.locator('#photoLayer canvas').first.evaluate('(c)=>c.click()')
            page.wait_for_function("!photoZoom.hasAttribute('data-hd-loading')",timeout=20000)
            assert page.locator('#photoZoom canvas').evaluate('(c)=>c.width>120')
            page.evaluate("photoZoom.click()")
            assert page.locator('#photoZoom canvas').evaluate('(c)=>c.width===0&&c.height===0')
            page.locator('#photoLayer canvas').first.evaluate('(c)=>{c.click();photoZoom.click()}')
        else:
            page.wait_for_timeout(24000)
        page.wait_for_timeout(2500)
        page.evaluate("window.oldCanvases=[...document.querySelectorAll('#photoLayer canvas')];photoMotion.click()")
        assert page.evaluate("oldCanvases.every(c=>c.width===0&&c.height===0)")
        page.evaluate("window.oldCanvases=[]")
    page.evaluate("photoViewer.close()")
    page.wait_for_function("!photoViewer.open")
    page.evaluate("if(photoSwitch.getAttribute('aria-pressed')==='true')photoSwitch.click()")
    page.wait_for_function("document.querySelectorAll('#photoLayer canvas').length===0 && photoTestStats().active.length===0",timeout=15000)
    stats=page.evaluate("photoTestStats()")
    assert stats['peak']['sheet'] <= (2 if engine=='webkit' else 3),stats
    assert stats['peak']['hd'] <= 1,stats
    assert page.evaluate("lifeMark===123")
    print(engine,'continuous real animation >=59s; explicit image ownership and canvas release',stats,flush=True)


def main():
    rows=json.loads(Path('photo-manifest.js').read_text().split('const PHOTO_FILES=')[1].rstrip().rstrip(';'))
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as p:
        for engine,opts in [(p.chromium,{'viewport':{'width':1366,'height':900}}),(p.webkit,dict(p.devices['iPhone 13']))]:
            browser=engine.launch()
            context=browser.new_context(**opts,reduced_motion='reduce')
            context.add_init_script('('+TRACK_IMAGES+')()')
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
            assert page.locator('.app-version').inner_text()=='ver.78'
            assert page.evaluate("currentSeries().name")== 'offline-test'
            assert page.locator('nav button.active').get_attribute('data-tab')=='settings'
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
              const size=[image.naturalWidth,image.naturalHeight];image.removeAttribute('src');return size;
            }''',slot)
            # For a replacement photograph, compare the actual replacement instead.
            if any(r[0]==f'replacements66/{slot}.webp' for r in rows):
                expected=page.evaluate('''async id=>{const i=new Image();i.src='replacements66/'+id+'.webp';await i.decode();const size=[i.naturalWidth,i.naturalHeight];i.removeAttribute('src');return size}''',slot)
            assert page.locator('#photoZoom canvas').evaluate('(c)=>[c.width,c.height]')==expected
            assert page.locator('#photoZoom canvas').evaluate('(c)=>c.width>0&&c.getContext("2d").getImageData(c.width/2,c.height/2,1,1).data[3]===255')
            page.evaluate("photoZoom.click();photoViewer.close();document.querySelector('[data-tab=settings]').click()")
            stress(page,engine.name)
            page.evaluate("document.querySelector('[data-tab=settings]').click()")
            page.on('dialog',lambda d:d.accept())
            page.locator('#offlineClear').click()
            page.wait_for_function("!offlineSave.disabled && offlineProgress.value===0")
            assert page.evaluate("currentSeries().name")== 'offline-test'
            page.reload(wait_until='domcontentloaded')
            assert page.locator('.app-version').inner_text()=='ver.78'
            assert page.evaluate("currentSeries().name")== 'offline-test'
            print(engine.name,'offline shell, all',len(rows),'files,',stored['savedBytes'],'bytes, Range, photo rendering and isolated deletion OK',flush=True)
            browser.close()
    server.shutdown()
if __name__=='__main__':main()
