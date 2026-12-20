"""Desktop and mobile zoom layout regression; no personal data."""
import threading
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from playwright.sync_api import sync_playwright
def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),SimpleHTTPRequestHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as p:
        for engine,opts in [(p.chromium,{"viewport":{"width":1366,"height":900}}),(p.webkit,dict(p.devices["iPhone 13"]))]:
            browser=engine.launch()
            ctx=browser.new_context(**opts,reduced_motion="reduce")
            page=ctx.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="domcontentloaded")
            page.evaluate("document.querySelector('[data-tab=settings]').click()")
            assert page.locator("#glowSettings").count()==0
            page.evaluate("document.querySelector('[data-favorite-member]').click();themeSwitch.click();photoDensity.value=19;photoSwitch.click();photoMotion.click()")
            with page.expect_download() as event:
                page.locator("#exportPhotos").click()
            data=event.value.path().read_bytes()
            other=browser.new_context(**opts,reduced_motion="reduce")
            target=other.new_page()
            target.goto(page.url,wait_until="domcontentloaded")
            target.evaluate("document.querySelector('[data-tab=settings]').click();currentSeries().name='受信側';persist()")
            records=target.evaluate("JSON.stringify(state.series)")
            target.on("dialog",lambda dialog: dialog.accept())
            target.locator("#importPhotos").set_input_files(dict(name="settings.json",mimeType="application/json",buffer=data))
            target.wait_for_function("photoTransfer.textContent.includes('読み込みました')")
            assert target.evaluate("JSON.stringify(state.series)")==records
            target.reload(wait_until="domcontentloaded")
            assert target.evaluate("state.favoriteMembers.length===1 && document.documentElement.classList.contains('dark') && photoDensity.disabled && photoDensity.value==='19' && localStorage.getItem('nogiPhotoMotion.v1')==='1'")
            other.close()
            page.evaluate("photoSwitch.click();themeSwitch.click();for(let i=0;i<5;i++)photoMotion.click()")
            page.evaluate("document.getElementById('showPhotos').click()")
            page.locator("#photoLayer canvas").first.wait_for(timeout=30000)
            boxes=[]
            for w,h,style in [(256,366,45),(256,366,180),(320,224,90),(518,740,130)]:
                page.locator("#photoLayer canvas").first.evaluate("""(el,p)=>{el.width=p[0];el.height=p[1];el.style.width=p[2]+'px';el.click()}""",[w,h,style])
                z=page.locator("#photoZoom canvas")
                z.wait_for(state="visible",timeout=20000)
                assert page.locator("#photoZoom").get_attribute("aria-busy")=="false"
                box=z.bounding_box();boxes.append((box["width"],box["height"]))
                vp=page.viewport_size
                assert box["x"]>=-1 and box["y"]>=-1 and box["x"]+box["width"]<=vp["width"]+1 and box["y"]+box["height"]<=vp["height"]+1,box
                assert page.locator("#photoCaption").count()==0
                assert page.evaluate("getComputedStyle(document.querySelector('#photoZoom canvas')).objectFit")=="contain"
                page.evaluate("document.getElementById('photoZoom').click()")
            assert all(abs(a-boxes[0][0])<1 and abs(b-boxes[0][1])<1 for a,b in boxes),boxes
            if engine.name=="webkit":
                page.evaluate("for(let n=0;n<3;n++)photoMotion.click()")
                page.wait_for_function("document.querySelectorAll('#photoLayer canvas').length===4")
                centers=page.locator("#photoLayer canvas").evaluate_all("(nodes)=>nodes.map(n=>{const r=n.getBoundingClientRect();return [Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)]})")
                vp=page.viewport_size
                assert len({(x<vp["width"]/2,y<vp["height"]/2) for x,y in centers})==4,centers
                page.evaluate("for(let n=0;n<2;n++)photoMotion.click()")
            else:
                page.evaluate("for(let n=0;n<5;n++)photoMotion.click()")
            page.wait_for_function("document.querySelector('#photoLayer canvas')?.width>320")
            assert page.locator("#photoLayer canvas").count()==1
            page.locator("#photoLayer .slide-photo").click()
            assert page.locator("#photoZoom").is_hidden()
            assert page.locator("#photoViewer").is_visible()
            print(engine.name,boxes,flush=True)
            browser.close()
if __name__=="__main__":main()
