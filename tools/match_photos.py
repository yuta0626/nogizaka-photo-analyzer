"""Match existing atlas cells to official product photos; never modify images."""
import json, re, time, collections
from urllib.parse import urljoin, urlsplit
from pathlib import Path
import requests
from bs4 import BeautifulSoup
import cv2
import numpy as np

BASE="https://www.nogizaka46shop.com"
session=requests.Session()
session.headers["User-Agent"]="PhotoSeriesCatalog/1.0 (public product image matching)"
errors=[]
def get(url):
    time.sleep(.35)
    try:
        r=session.get(url,timeout=25)
        r.raise_for_status()
        return r.content
    except requests.RequestException as e:
        errors.append([url,str(e)])
        return None
def soup(url):
    data=get(url)
    return BeautifulSoup(data,"html.parser") if data else None
def label(title):
    title=re.sub(r"[【〖\[][^】〗\]]*[】〗\]]","",title).strip()
    m=re.search(r"(20\d{2})年\s*(\d{1,2})月.*?生写真.*?[/／]\s*(.+)",title)
    if not m:return None
    return f"{m[1]}年{int(m[2])}月/{m[3].strip()}"
def catalog():
    seen=set(); products=set(); q=collections.deque([(BASE+"/category/2",0)])
    while q:
        url,depth=q.popleft()
        if url in seen:continue
        seen.add(url)
        page=soup(url)
        if page is None:continue
        for a in page.select("a[href]"):
            u=urljoin(url,a["href"]); p=urlsplit(u)
            if p.hostname!="www.nogizaka46shop.com":continue
            t=a.get_text(" ",strip=True)
            if re.fullmatch(r"/product/\d+",p.path):
                products.add(BASE+p.path)
            elif re.fullmatch(r"/category/\d+",p.path) and depth<3 and ("生写真" in t or "CHOOSE 5 PHOTOS" in t):
                q.append((BASE+p.path,depth+1))
            elif p.path==urlsplit(url).path and p.query and ("page" in p.query or t.isdigit() or "次" in t):
                q.append((u,depth))
    return sorted(products)
def official_images(url,require_label=True):
    page=soup(url)
    if page is None:return
    # The first h1 can be the shop logo. Search product heading and breadcrumb text.
    titles=[t.get_text(" ",strip=True) for t in page.select("h1,h2,h3,[itemprop='name'],li")]
    titles += [t.get("content","") for t in page.select("meta[property='og:title'],meta[name='twitter:title']")]
    titles += [t.get_text(" ",strip=True) for t in page.select("title")]
    name=next((v for t in titles if len(t)<250 and (v:=label(t))),None)
    if not name and require_label:
        errors.append([url,"no parsable series title"])
        return
    urls=set()
    raw=str(page).replace("\\/","/")
    for u in re.findall(r'(?:https?:)?//cdn\.nogizaka46shop\.com/res/nogizaka46/[^"\'<>\s,]+',raw):
        urls.add(urljoin(url,u).replace("&amp;","&"))
    for tag in page.select("img, a[href], meta[property='og:image'],source"):
        for key in ("src","data-src","data-original","data-lazy-src","href","content","srcset","data-srcset"):
            for v in str(tag.get(key,"")).split(","):
                if not v.strip():continue
                u=urljoin(url,v.strip().split()[0])
                if urlsplit(u).hostname=="cdn.nogizaka46shop.com" and "/res/nogizaka46/" in u:urls.add(u)
    if not urls:errors.append([url,"no image URLs",name])
    for u in sorted(urls):
        data=get(u)
        if not data:continue
        img=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
        if img is not None and min(img.shape[:2])>=120:yield name,img,u
        else:errors.append([u,"image decode failed or too small"])
def crop_candidates(img):
    h,w=img.shape[:2]
    yield img,(0,0,w,h)
    # Find card rectangles separated by light gutters. Also try common grid layouts.
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    for threshold in (235,245,250):
        mask=(gray<threshold).astype(np.uint8)*255
        mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))
        contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            x,y,cw,ch=cv2.boundingRect(c)
            if cw>=80 and ch>=100 and .58<cw/ch<.82 and cw<w*.8 and ch<h*.95:
                yield img[y:y+ch,x:x+cw],(x,y,cw,ch)
    for cols,rows in ((3,2),(5,1),(2,2),(3,1),(2,1),(4,2),(5,2),(4,1),(6,1),(6,2),(1,2),(2,3),(3,3)):
        for fx,fy,bottom in ((0,0,0),(.02,.02,.08),(.02,.02,.03)):
            left=int(w*fx);top=int(h*fy);ww=w-2*left;hh=h-top-int(h*bottom)
            for y in range(rows):
                for x in range(cols):
                    a=left+round(x*ww/cols);b=top+round(y*hh/rows)
                    c=left+round((x+1)*ww/cols);d=top+round((y+1)*hh/rows)
                    if .56<(c-a)/(d-b)<.85 or 1.25<(c-a)/(d-b)<1.65:
                        yield img[b:d,a:c],(a,b,c-a,d-b)
def descriptor(img):
    # Interior image and footer both contribute; compare normalized low-res colour.
    img=cv2.resize(img,(32,32),interpolation=cv2.INTER_AREA).astype(np.float32)
    v=img.flatten();v-=v.mean()
    return v/max(np.linalg.norm(v),1e-6)
def atlas():
    html=Path("index.html").read_text()
    sizes=json.loads(re.search(r"const sizes=(\[\[.*?\]\]);",html).group(1))
    ids=[];features=[];dimensions={}
    for sheet,arr in enumerate(sizes):
        im=cv2.imread(f"p50/{sheet}.jpg")
        if im is None:raise RuntimeError(f"missing sheet {sheet}")
        n=16 if sheet<111 else 27 if sheet==111 else 28
        for cell in range(len(arr)//2):
            j=cell-n
            x=cell%4*320 if j<0 else j%5*256
            y=cell//4*224 if j<0 else ((n+3)//4)*224+j//5*368
            w,h=arr[2*cell:2*cell+2]
            crop=im[y:y+h,x:x+w]
            assert crop.shape[:2]==(h,w)
            ids.append((4472 if sheet==112 else sheet*40)+cell)
            features.append(descriptor(crop))
            dimensions[ids[-1]]=(w,h)
    assert len(ids)==len(set(ids))==4504
    return ids,np.stack(features),dimensions
def self_test():
    assert label("〖予約商品〗2026年12月月間ランダム生写真5枚セット/フォルテシモ")=="2026年12月/フォルテシモ"
    rng=np.random.default_rng(51)
    im=rng.integers(0,256,(360,250,3),dtype=np.uint8)
    a=descriptor(im);b=descriptor(cv2.resize(im,(256,368)))
    assert float(a@b)>.95
    return True
def main():
    tested=self_test()
    ids,matrix,dimensions=atlas()
    # Fail early with actionable diagnostics before scanning the entire catalog.
    probe=list(official_images(BASE+"/product/16399"))
    print("probe",[(n,im.shape,u) for n,im,u in probe],flush=True)
    if not probe:
        print("probe errors",errors[-10:],flush=True)
        raise RuntimeError("Known product image extraction failed")
    products=catalog()
    print("products",len(products),flush=True)
    matches=collections.defaultdict(dict)
    sources={}; hd_candidates={}
    image_count=0
    for p in products:
        for name,img,u in official_images(p):
            image_count+=1
            crops=list(crop_candidates(img))
            vectors=np.stack([descriptor(c) for c,rect in crops])
            scores=matrix@vectors.T
            # Only highly similar candidates; retain competing series for ambiguity check.
            for i in np.where(scores.max(axis=1)>=.90)[0]:
                best=int(scores[i].argmax())
                score=float(scores[i,best])
                rect=crops[best][1]
                col=scores[:,best].copy();col[i]=-1
                other=float(col.max())
                if score>matches[ids[i]].get(name,0):
                    matches[ids[i]][name]=score
                    sources[(ids[i],name)]=[p,u]
                    hd_candidates[(ids[i],name)]=(u,rect,other)
        if image_count and image_count%100==0:print("images",image_count,flush=True)
    labels={}; evidence={}; hd={}
    for i,options in matches.items():
        ranked=sorted(options.items(),key=lambda x:-x[1])
        name,score=ranked[0]
        second=ranked[1][1] if len(ranked)>1 else .90
        if score>=.985 and score-second>=.035:
            labels[str(i)]=name
            evidence[str(i)]={"score":score,"runner_up":second,"source":sources[(i,name)]}
            u,rect,other=hd_candidates[(i,name)]
            x,y,w,h=rect; ow,oh=dimensions[i]
            if score>=.992 and score-other>=.012 and w>=ow and h>=oh and w*h>=ow*oh*1.25 and abs((w/h)/(ow/oh)-1)<=.035:
                hd[str(i)]={"url":u,"rect":rect}
                evidence[str(i)]["hd"]={"rect":rect,"other_atlas_score":other}
    report={"self_test":tested,"total":len(ids),"products":len(products),"images":image_count,"matched":len(labels),"hd":len(hd),"unmatched":len(ids)-len(labels),"threshold":.985,"margin":.035,"errors":errors,"evidence":evidence,"accuracy":"Not measured against independently labelled real photographs"}
    Path("photo-match-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    Path("p50/labels.candidate.json").write_text(json.dumps({"labels":labels,"hd":hd},ensure_ascii=False)+"\n")
    print({k:v for k,v in report.items() if k not in ("evidence","errors")},flush=True)
    if not products or not image_count:raise RuntimeError("No official images acquired")
if __name__=="__main__":main()
