"""Check registered source crops against the original atlas; never overwrite entries."""
import json
from pathlib import Path
from urllib.parse import urlsplit
import cv2
import numpy as np
import match_photos as m
from match_hd import eligible
def main():
    ids,matrix,dims=m.atlas()
    index={str(k):i for i,k in enumerate(ids)}
    entries=json.loads(Path("p50/labels.json").read_text())["hd"]
    result={}; last_url=None; img=None
    for key,v in sorted(entries.items(),key=lambda kv:kv[1]["url"]):
        try:
            u=v["url"]; p=urlsplit(u)
            assert p.scheme=="https" and p.hostname=="cdn.nogizaka46shop.com"
            if u!=last_url:
                last_url=u; img=None
                raw=m.get(u)
                if raw:img=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
            assert img is not None,"download/decode"
            x,y,w,h=v["rect"]
            assert x>=0 and y>=0 and x+w<=img.shape[1] and y+h<=img.shape[0],"bounds"
            assert eligible(v["rect"],dims[int(key)]),"resolution"
            i=index[key]
            scores=matrix@m.descriptor(img[y:y+h,x:x+w])
            score=float(scores[i]);scores[i]=-1
            margin=score-float(scores.max())
            result[key]={"passed":score>=.992 and margin>=.012,"score":score,"margin":margin,"size":[w,h]}
        except Exception as e:result[key]={"passed":False,"error":str(e)}
    summary={"total":len(result),"passed":sum(v["passed"] for v in result.values())}
    Path("hd-verification.json").write_text(json.dumps({"summary":summary,"entries":result},indent=2))
    print(summary,flush=True)
if __name__=="__main__":main()
