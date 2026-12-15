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
            page.evaluate("document.querySelector('[data-tab=settings]').click();glowSettings.open=true")
            page.locator("#glowPreview").wait_for(state="visible")
            assert page.locator("#glowPreview").get_attribute("data-photo")=="1"
            page.locator("#glowToggle").click()
            page.locator("#photoName").fill("テスト用")
            page.locator("#savePhotoName").click()
            page.wait_for_function("glowPreview.dataset.photo==='テスト用_1'")
            assert page.locator("#glowList option").last.inner_text()=="テスト用_1"
            page.locator("#clearPhotoName").click()
            page.wait_for_function("glowPreview.dataset.photo==='1'")
            page.locator("#glowNumber").fill("伊藤理々杏_1")
            page.locator("#findPhoto").click()
            page.wait_for_function("glowPreview.dataset.photo==='伊藤理々杏_1'")
            assert page.locator("#nameEditor").is_hidden()
            page.locator("#glowNumber").fill("久保史緒里_1")
            page.locator("#findPhoto").click()
            page.wait_for_function("glowPreview.dataset.photo==='久保史緒里_1'")
            assert page.locator("#glowToggle").is_disabled()
            assert "自動" in page.locator("#glowToggle").inner_text()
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
            page.evaluate("for(let n=0;n<5;n++)document.getElementById('photoMotion').click()")
            page.wait_for_function("document.querySelector('#photoLayer canvas')?.width>320")
            assert page.locator("#photoLayer canvas").count()==1
            page.locator("#photoLayer .slide-photo").click()
            assert page.locator("#photoZoom").is_hidden()
            assert page.locator("#photoViewer").is_visible()
            assert page.locator("#glowMark").is_visible()
            print(engine.name,boxes,flush=True)
            browser.close()
if __name__=="__main__":main()
