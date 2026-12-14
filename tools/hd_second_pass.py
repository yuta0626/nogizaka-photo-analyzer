"""Second-pass source candidates, review only; preserve registered HD."""
import json, os, time
from pathlib import Path
import cv2
import numpy as np
import match_photos as m
from hd_review import checkpoint
from match_hd import eligible
def main():
    ids,matrix,dims=m.atlas()
    data=json.loads(Path("p50/labels.json").read_text())
    known=set(data["hd"])
    # Gradient descriptors emphasize structure independently of global colour.
    def grad(im):
        a=cv2.cvtColor(cv2.resize(im,(32,32),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32)
        g=np.concatenate([cv2.Sobel(a,cv2.CV_32F,1,0).ravel(),cv2.Sobel(a,cv2.CV_32F,0,1).ravel()])
        return g/max(float(np.linalg.norm(g)),1e-6)
    # Existing descriptor is normalized BGR. Gradient of its reconstructed image is scale invariant.
    gm=[]
    for v in matrix:
        a=v.reshape(32,32,3);a=(a-a.min())/max(float(a.max()-a.min()),1e-6)
        gm.append(grad((a*255).astype(np.uint8)))
    gm=np.stack(gm)
    products=m.catalog()
    out=Path("hd-second-pass.json")
    saved=Path("p50/hd-second-state.json")
    seed=json.loads(saved.read_text() if saved.exists() else Path("previous/hd-second-pass.json").read_text())
    candidates=seed["candidates"]; seen=set()
    if "done" in seed:
        done=set(seed["done"])
    else:
        old=json.loads(Path("p50/hd-progress.json").read_text())
        if sorted(old["done"])!=sorted(products) or seed["total"]!=len(products):
            raise RuntimeError("Catalog differs; cannot safely infer previous processed pages")
        done=set(list(reversed(products))[:seed["processed"]])
    processed=len(done)
    def save():
        state={"processed":len(done),"done":sorted(done),"total":len(products),"errors":m.errors,"candidates":candidates}
        out.write_text(json.dumps(state,ensure_ascii=False))
        checkpoint({},state=state)
    deadline=time.monotonic()+int(os.getenv("PASS_SECONDS","4800"))
    for p in reversed(products):
        if p in done:continue
        if time.monotonic()>deadline:break
        before=len(m.errors)
        for _,img,u in m.official_images(p,require_label=False):
            if u in seen:continue
            seen.add(u)
            crops=[(c,r) for c,r in m.crop_candidates(img) if min(c.shape[:2])>=120]
            if not crops:continue
            scores=matrix@np.stack([m.descriptor(c) for c,r in crops]).T
            for j,(c,r) in enumerate(crops):
                col=scores[:,j]; top=np.argpartition(col,-2)[-2:]; i=int(top[np.argmax(col[top])])
                score=float(col[i]); margin=score-float(min(col[top])); key=str(ids[i])
                if key in known or score<.975 or margin<.008 or not eligible(r,dims[ids[i]]):continue
                gs=gm@grad(c); structural=float(gs[i]);gs[i]=-1
                if structural<.91 or structural-float(gs.max())<.015:continue
                merit=score+structural
                if merit>candidates.get(key,{}).get("merit",0):
                    candidates[key]={"url":u,"rect":r,"colour":score,"gradient":structural,"merit":merit,"product":p}
        if len(m.errors)==before:done.add(p)
        processed=len(done)
        if processed%50==0:
            save();print("products",processed,"candidate IDs",len(candidates),flush=True)
    save();print("final",processed,len(candidates),flush=True)
if __name__=="__main__":main()
