"""Official-source geometry search, with persistent per-product checkpoints.
No generated images; only exact source rectangles passing independent review.
"""
import json, os, time
from pathlib import Path
from urllib.parse import urlsplit
import cv2
import numpy as np
import match_photos as m
from match_hd import eligible
from hd_review import cells,atlas_sheet,gray,ssim,checkpoint
from hd_refine import refine,metrics

STATE=Path("p50/hd-geometry-state.json")
def rectangles(im):
    h,w=im.shape[:2]
    seen=set()
    def valid(r):
        x,y,a,b=r
        return a>=224 and b>=224 and x>=0 and y>=0 and x+a<=w and y+b<=h and (.63<=a/b<=.77 or 1.33<=a/b<=1.52)
    def add(r):
        r=tuple(map(int,r))
        if r in seen or not valid(r):return None
        seen.add(r);return r
    # Reuse existing crops, plus both orientations of non-white card contours.
    for _,r in m.crop_candidates(im):
        if (rr:=add(r)):yield rr
    g=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
    for threshold in (230,240,248):
        mask=(g<threshold).astype(np.uint8)*255
        mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
        contours,_=cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            if (r:=add(cv2.boundingRect(c))):yield r
    # Card arrangements may have gutters between cards, not just outer margins.
    for cols,rows in ((1,1),(2,1),(3,1),(4,1),(5,1),(6,1),(2,2),(3,2),(4,2),(5,2),(1,2),(2,3),(3,3)):
        for outer in (0,.02,.04):
            for gutter in (.015,.035):
                left=round(w*outer); top=round(h*outer)
                cw=(w-2*left)/cols;ch=(h-2*top)/rows
                for iy in range(rows):
                    for ix in range(cols):
                        r=(round(left+(ix+gutter)*cw),round(top+(iy+gutter)*ch),round(cw*(1-2*gutter)),round(ch*(1-2*gutter)))
                        if (rr:=add(r)):yield rr

def main():
    cv2.setNumThreads(1)
    ids,mat,dims=m.atlas();coords=cells()
    current=json.loads(Path("p50/labels.json").read_text())["hd"]
    old=json.loads(Path("p50/hd-second-state.json").read_text())
    state=json.loads(STATE.read_text()) if STATE.exists() else {"done":[],"seen":[],"candidates":{},"errors":[]}
    done=set(state["done"]);seen=set(state["seen"]);found=state["candidates"]
    # Preserve the old scan; use its exact official product inventory.
    products=old["done"]
    deadline=time.monotonic()+int(os.getenv("SCAN_SECONDS","2400"))
    since=0
    def save():
        state.update(done=sorted(done),seen=sorted(seen),candidates=found,total=len(products))
        STATE.write_text(json.dumps(state,ensure_ascii=False))
        Path("hd-geometry-results.json").write_text(json.dumps({"passed":len(found),"approved":found,"processed":len(done),"total":len(products)},ensure_ascii=False))
        print("processed",len(done),"of",len(products),"approved",len(found),"errors",len(state["errors"]),flush=True)
    for p in reversed(products):
        if p in done:continue
        if time.monotonic()>deadline:break
        before=len(m.errors)
        for _,im,u in m.official_images(p,require_label=False):
            if u in seen:continue
            url=urlsplit(u)
            if url.scheme!="https" or url.hostname!="cdn.nogizaka46shop.com" or not url.path.startswith("/res/nogizaka46/"):continue
            rs=list(rectangles(im))
            if rs:
                vectors=np.stack([m.descriptor(im[y:y+h,x:x+w]) for x,y,w,h in rs])
                scores=mat@vectors.T
                # At most one promising rectangle per photo per source.
                best={}
                for j,r in enumerate(rs):
                    col=scores[:,j];top=np.argpartition(col,-2)[-2:]
                    i=int(top[np.argmax(col[top])]);k=str(ids[i]);score=float(col[i])
                    if k in current or k in found or score<.96 or score-float(min(col[top]))<.005 or not eligible(r,dims[ids[i]]):continue
                    if score>best.get(k,(-1,None,None))[0]:best[k]=(score,r,i)
                for k,(_,r,i) in best.items():
                    sheet,ox,oy,ow,oh=coords[k]
                    a=gray(atlas_sheet(sheet)[oy:oy+oh,ox:ox+ow])
                    x,y,w,h=refine(im,r,a,dims[ids[i]])
                    crop=im[y:y+h,x:x+w]
                    similarity,patch=metrics(a,gray(crop))
                    v=mat@m.descriptor(crop);color=float(v[i]);v[i]=-1
                    if similarity>=.92 and patch>=.70 and color>=.975 and color-float(v.max())>=.008:
                        found[k]={"url":u,"rect":[x,y,w,h]}
            seen.add(u)
        if len(m.errors)==before:done.add(p)
        else:state["errors"].extend(m.errors[before:])
        since+=1
        if since%50==0:save()
    save()
if __name__=="__main__":main()
