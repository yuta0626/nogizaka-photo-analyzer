"""Exercise actual app zoom with source images in desktop Chromium and mobile WebKit."""
import json,sys,threading
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright
from hd_review import cells

def main():
    report=json.loads(Path(sys.argv[1]).read_text())
    manifest=json.loads(Path("p50/labels.json").read_text())
    prior=dict(manifest["hd"])
    manifest["hd"].update(report["approved"])
    coords=cells()
    sample=[]
    for group in [prior,report["approved"]]:
        for portrait in [True,False]:
            options=[k for k in group if (coords[k][4]>coords[k][3])==portrait]
            if options:sample.append(options[len(options)//2])
    assert sample
    server=ThreadingHTTPServer(("127.0.0.1",0),SimpleHTTPRequestHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    results=[]
    with sync_playwright() as pw:
        for engine,opts in [(pw.chromium,{"viewport":{"width":1280,"height":800}}),(pw.webkit,dict(pw.devices["iPhone 13"]))]:
            browser=engine.launch()
            context=browser.new_context(**opts,reduced_motion="reduce")
            page=context.new_page()
            page.route("https://raw.githubusercontent.com/**/p50/labels.json",lambda route:route.fulfill(json=manifest,headers={"Access-Control-Allow-Origin":"*"}))
            page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="domcontentloaded")
            page.evaluate("document.getElementById('showPhotos').click()")
            page.locator("#photoLayer canvas").first.wait_for(timeout=30000)
            for key in sample:
                result={"browser":engine.name,"id":key,"passed":False}
                try:
                    sheet,x,y,w,h=coords[key]
                    page.locator("#photoLayer canvas").first.evaluate("""async (el,p)=>{
                      const img=new Image();img.src='p50/'+p[1]+'.jpg';await img.decode();
                      el.width=p[4];el.height=p[5];el.dataset.photo=p[0];
                      el.getContext('2d').drawImage(img,p[2],p[3],p[4],p[5],0,0,p[4],p[5]);
                      el.click();
                    }""",[key,sheet,x,y,w,h])
                    r=manifest["hd"][key]["rect"];scale=min(1,1600/max(r[2:]))
                    expected=[int(r[2]*scale+.5),int(r[3]*scale+.5)]
                    page.wait_for_function("p=>{const e=document.querySelector('#photoZoom canvas');return !document.querySelector('#photoZoom').hidden && e.width===p[0] && e.height===p[1]}",arg=expected,timeout=25000)
                    box=page.locator("#photoZoom canvas").bounding_box()
                    viewport=page.viewport_size
                    assert box and box["x"]>=-1 and box["y"]>=-1 and box["x"]+box["width"]<=viewport["width"]+1 and box["y"]+box["height"]<=viewport["height"]+1,"viewport"
                    result.update(passed=True,size=expected)
                except Exception as e:result["error"]=str(e)
                finally:
                    page.evaluate("if(!document.getElementById('photoZoom').hidden)document.getElementById('photoZoom').click()")
                    results.append(result)
            browser.close()
    Path(sys.argv[2]).write_text(json.dumps(results,indent=2))
    print(results,flush=True)
    assert all(r["passed"] for r in results),"Zoom sample test failed"
if __name__=="__main__":main()
