"""HD-only matching; preserve labels and existing HD entries. Checkpoint each batch."""
import json, os, subprocess, time
from pathlib import Path
import cv2
import numpy as np
import match_photos as m

STATE=Path("p50/hd-progress.json")
LABELS=Path("p50/labels.json")
def publish(additions,state):
    for attempt in range(5):
        subprocess.run(["git","fetch","origin","main"],check=True)
        subprocess.run(["git","reset","--hard","origin/main"],check=True)
        data=json.loads(LABELS.read_text())
        hd=data.setdefault("hd",{})
        for k,v in additions.items(): hd.setdefault(k,v)
        LABELS.write_text(json.dumps(data,ensure_ascii=False)+"\n")
        state["registered"]=len(hd)
        STATE.write_text(json.dumps(state,ensure_ascii=False)+"\n")
        subprocess.run(["git","add",str(LABELS),str(STATE)],check=True)
        if subprocess.run(["git","diff","--cached","--quiet"]).returncode==0:return
        subprocess.run(["git","commit","-m","Checkpoint HD-only photo matching"],check=True)
        if subprocess.run(["git","push","origin","HEAD:main"]).returncode==0:return
        time.sleep(3)
    raise RuntimeError("Checkpoint push failed")

def eligible(rect,original):
    x,y,w,h=rect; ow,oh=original
    return w>=ow and h>=oh and w*h>=ow*oh*1.25 and abs((w/h)/(ow/oh)-1)<=.035

def main():
    assert m.self_test()
    assert eligible((0,0,512,730),(256,365))
    assert not eligible((0,0,256,365),(256,365))
    ids,matrix,dimensions=m.atlas()
    current=json.loads(LABELS.read_text())
    state=json.loads(STATE.read_text()) if STATE.exists() else {"done":[],"images":0,"errors":0}
    done=set(state["done"])
    registered=set(current.get("hd",{}))
    products=m.catalog()
    print("Products",len(products),"already registered",len(registered),flush=True)
    if not products:raise RuntimeError("Empty catalog")
    pending=[p for p in products if p not in done]
    # A bounded run leaves completed products intact for subsequent dispatches.
    deadline=time.monotonic()+int(os.getenv("HD_SECONDS","6000"))
    additions={}
    seen=set()
    for p in pending:
        if time.monotonic()>deadline:break
        before=len(m.errors)
        count=0
        for name,img,u in m.official_images(p,require_label=False):
            if u in seen:continue
            seen.add(u);count+=1
            crops=[(c,r) for c,r in m.crop_candidates(img) if min(c.shape[:2])>=120]
            if not crops:continue
            vectors=np.stack([m.descriptor(c) for c,r in crops])
            scores=matrix@vectors.T
            # Match against ALL atlas cells, even those already registered, to reject lookalikes.
            for j,(crop,rect) in enumerate(crops):
                col=scores[:,j]
                top=np.argpartition(col,-2)[-2:]
                i=int(top[np.argmax(col[top])]); other=float(min(col[top])); score=float(col[i])
                key=str(ids[i])
                if key in registered or key in additions:continue
                if score>=.992 and score-other>=.012 and eligible(rect,dimensions[ids[i]]):
                    additions[key]={"url":u,"rect":rect}
        state["images"]+=count
        state["errors"]+=len(m.errors)-before
        # Retry pages with transport errors on a later run.
        if len(m.errors)==before:done.add(p)
        state["done"]=sorted(done)
        state["total_products"]=len(products)
        if len(done)%25==0 or len(additions)>=20:
            publish(additions,state);registered.update(additions);additions.clear()
            print("HD registered",len(registered),"products",len(done),"/",len(products),"images",state["images"],"errors",state["errors"],flush=True)
    publish(additions,state)
    print("HD registered",state["registered"],"products",len(done),"/",len(products),"errors",state["errors"],flush=True)
if __name__=="__main__":main()
