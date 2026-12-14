"""Review registered controls and saved official-source candidates using bounded crop alignment.
Never modify pixels, never publish candidates until separate review."""
import json
from pathlib import Path
from urllib.parse import urlsplit
import cv2
import numpy as np
import match_photos as m
from hd_review import cells,atlas_sheet,gray,ssim
from match_hd import eligible
def metrics(a,b):
    return ssim(a,b),min(ssim(a[y:y+32,x:x+32],b[y:y+32,x:x+32]) for y in range(0,128,32) for x in range(0,128,32))
def refine(im,r,a,dim):
    x,y,w,h=r
    ih,iw=im.shape[:2]
    def valid(r):
        x,y,w,h=r
        return x>=0 and y>=0 and x+w<=iw and y+h<=ih and eligible(r,dim)
    def evaluate(r):
        x,y,w,h=r
        b=gray(im[y:y+h,x:x+w])
        return ssim(a,b)
    best=list(r); score=evaluate(best)
    # Optimize only the rectangle, within 4% of the original on each edge.
    limit=max(2,round(min(w,h)*.04))
    for step in sorted(set([max(1,limit//2),max(1,limit//4),1]),reverse=True):
        for _ in range(3):
            old=score
            for edge in range(4):
                for delta in (-step,step):
                    left,top,bw,bh=best
                    edges=[left,top,left+bw,top+bh];edges[edge]+=delta
                    original=[x,y,x+w,y+h]
                    if any(abs(a-b)>limit for a,b in zip(edges,original)):continue
                    rr=[edges[0],edges[1],edges[2]-edges[0],edges[3]-edges[1]]
                    if not valid(rr):continue
                    s=evaluate(rr)
                    if s>score+1e-6:best,score=rr,s
            if score<=old+1e-6:break
    return best
def main():
    state=json.loads(Path("p50/hd-second-state.json").read_text())
    known=json.loads(Path("p50/labels.json").read_text())["hd"]
    entries={**state["candidates"],**known}
    ids,matrix,dims=m.atlas();index={str(k):i for i,k in enumerate(ids)}
    coords=cells();results={};approved={};controls=[];last=None;im=None
    # Use all registered images as positive controls; report separately.
    for k,v in sorted(entries.items(),key=lambda p:p[1]["url"]):
        try:
            u=v["url"];p=urlsplit(u)
            assert p.scheme=="https" and p.hostname=="cdn.nogizaka46shop.com" and p.path.startswith("/res/nogizaka46/"),"source"
            if u!=last:
                last=u;raw=m.get(u);im=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR) if raw else None
            assert im is not None,"download"
            x,y,w,h=v["rect"]
            assert 0<=x and 0<=y and x+w<=im.shape[1] and y+h<=im.shape[0] and eligible(v["rect"],dims[int(k)]),"bounds/resolution"
            sheet,ox,oy,ow,oh=coords[k]
            a=gray(atlas_sheet(sheet)[oy:oy+oh,ox:ox+ow])
            before,patch_before=metrics(a,gray(im[y:y+h,x:x+w]))
            rr=refine(im,v["rect"],a,dims[int(k)])
            x,y,w,h=rr;crop=im[y:y+h,x:x+w]
            after,patch=metrics(a,gray(crop))
            i=index[k];scores=matrix@m.descriptor(crop);color=float(scores[i]);scores[i]=-1;margin=color-float(scores.max())
            # Preserve independent strict structural thresholds.
            passed=after>=.92 and patch>=.70 and color>=.975 and margin>=.008
            results[k]={"control":k in known,"before":before,"after":after,"patch_before":patch_before,"patch_after":patch,"color":color,"margin":margin,"rect":rr,"passed":passed}
            if k in known:controls.append(results[k])
            elif passed:approved[k]={"url":u,"rect":rr}
        except Exception as e:results[k]={"control":k in known,"passed":False,"error":str(e)}
        if len(results)%50==0:
            Path("hd-refine.json").write_text(json.dumps({"entries":results,"approved":approved},ensure_ascii=False))
            print("reviewed",len(results),"new candidates passed",len(approved),flush=True)
    summary={"total":len(results),"controls":len(known),"controls_pass_before":sum(x["before"]>=.92 and x["patch_before"]>=.70 for x in controls),"controls_pass_after":sum(x["passed"] for x in controls),"new_passed":len(approved),"errors":sum("error" in x for x in results.values())}
    Path("hd-refine.json").write_text(json.dumps({"summary":summary,"entries":results,"approved":approved},ensure_ascii=False))
    Path("hd-refine-review.json").write_text(json.dumps({"passed":len(approved),"approved":approved}))
    print(summary,flush=True)
if __name__=="__main__":main()
