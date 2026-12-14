"""Independent pixel/structure validation, and race-safe checkpoint publishing."""
import json, re, sys, subprocess, tempfile, time
from pathlib import Path
from functools import lru_cache
from urllib.parse import urlsplit
import cv2
import numpy as np
import match_photos as m
from match_hd import eligible

def checkpoint(additions,state=None):
    root=Path.cwd()
    for attempt in range(5):
        subprocess.run(["git","fetch","origin","main"],check=True)
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/"checkout"
            subprocess.run(["git","worktree","add","--detach",str(folder),"origin/main"],check=True)
            try:
                def git(*args,check=True):
                    return subprocess.run(["git","-C",str(folder),*args],check=check)
                path=folder/"p50/labels.json"
                data=json.loads(path.read_text())
                for k,v in additions.items():data.setdefault("hd",{}).setdefault(k,v)
                if additions:
                    path.write_text(json.dumps(data,ensure_ascii=False)+"\n")
                    git("add","p50/labels.json")
                if state is not None:
                    p=folder/"p50/hd-second-state.json"
                    p.write_text(json.dumps(state,ensure_ascii=False)+"\n")
                    git("add","p50/hd-second-state.json")
                if git("diff","--cached","--quiet",check=False).returncode==0:return
                git("commit","-m","Checkpoint reviewed HD candidates")
                if git("push","origin","HEAD:main",check=False).returncode==0:
                    if additions:
                        local=root/"p50/labels.json"
                        local.write_text(json.dumps(data,ensure_ascii=False)+"\n")
                    return
            finally:
                subprocess.run(["git","worktree","remove","--force",str(folder)],check=True)
        time.sleep(2)
    raise RuntimeError("Checkpoint push failed")

def cells():
    sizes=json.loads(re.search(r"const sizes=(\[\[.*?\]\]);",Path("index.html").read_text()).group(1))
    result={}
    for sheet,arr in enumerate(sizes):
        n=16 if sheet<111 else 27 if sheet==111 else 28
        for cell in range(len(arr)//2):
            j=cell-n
            x=cell%4*320 if j<0 else j%5*256
            y=cell//4*224 if j<0 else ((n+3)//4)*224+j//5*368
            w,h=arr[2*cell:2*cell+2]
            result[str((4472 if sheet==112 else sheet*40)+cell)]=(sheet,x,y,w,h)
    assert len(result)==4504
    return result

@lru_cache(maxsize=4)
def atlas_sheet(i):return cv2.imread(f"p50/{i}.jpg")

def gray(im):
    return cv2.cvtColor(cv2.resize(im,(128,128),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32)

def ssim(a,b):
    blur=lambda x:cv2.GaussianBlur(x,(11,11),1.5)
    ma,mb=blur(a),blur(b)
    va,vb=blur(a*a)-ma*ma,blur(b*b)-mb*mb
    cov=blur(a*b)-ma*mb
    return float(np.mean((2*ma*mb+6.5025)*(2*cov+58.5225)/((ma*ma+mb*mb+6.5025)*(va+vb+58.5225))))

def review(source,output):
    entries=json.loads(Path(source).read_text())["candidates"]
    ids,matrix,dims=m.atlas(); index={str(k):i for i,k in enumerate(ids)}
    coords=cells()
    known=json.loads(Path("p50/labels.json").read_text())["hd"]
    report={}; approved={}; prev=None; img=None
    for key,v in sorted(entries.items(),key=lambda kv:kv[1]["url"]):
        if key in known:continue
        try:
            u=v["url"];p=urlsplit(u)
            assert p.scheme=="https" and p.hostname=="cdn.nogizaka46shop.com" and p.path.startswith("/res/nogizaka46/"),"source"
            if u!=prev:
                prev=u;img=None
                raw=m.get(u)
                if raw:img=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
            assert img is not None,"download"
            x,y,w,h=v["rect"]
            assert x>=0 and y>=0 and x+w<=img.shape[1] and y+h<=img.shape[0],"bounds"
            assert eligible(v["rect"],dims[int(key)]),"resolution"
            crop=img[y:y+h,x:x+w]
            sheet,ox,oy,ow,oh=coords[key];orig=atlas_sheet(sheet)[oy:oy+oh,ox:ox+ow]
            i=index[key];scores=matrix@m.descriptor(crop);score=float(scores[i]);scores[i]=-1; margin=score-float(scores.max())
            a,b=gray(orig),gray(crop)
            similarity=ssim(a,b)
            patches=[ssim(a[j:j+32,k:k+32],b[j:j+32,k:k+32]) for j in range(0,128,32) for k in range(0,128,32)]
            # Conservative thresholds: independent full-resolution structure and worst local patch.
            checks={"colour":score>=.975,"unique":margin>=.008,"ssim":similarity>=.92,"patch":min(patches)>=.70}
            passed=all(checks.values())
            report[key]={"passed":passed,"colour":score,"margin":margin,"ssim":similarity,"min_patch":min(patches),"size":[w,h],"reasons":[k for k,val in checks.items() if not val]}
            if passed:approved[key]={"url":u,"rect":v["rect"]}
        except Exception as e:report[key]={"passed":False,"reasons":[str(e)]}
    result={"total":len(entries),"already_registered":len(entries)-len(report),"passed":len(approved),"rejected":len(report)-len(approved),"entries":report,"approved":approved}
    Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print({k:v for k,v in result.items() if k not in ("entries","approved")},flush=True)

if __name__=="__main__":
    if sys.argv[1]=="publish":
        data=json.loads(Path(sys.argv[2]).read_text())
        assert data["passed"]==len(data["approved"])
        checkpoint(data["approved"])
    else:review(sys.argv[1],sys.argv[2])
