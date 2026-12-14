"""Offline CPU super-resolution trial; no application publication."""
import json,re,urllib.request
from pathlib import Path
import cv2
import numpy as np
MODEL="https://raw.githubusercontent.com/Saafke/EDSR_Tensorflow/master/models/EDSR_x2.pb"
def psnr(a,b):
    return float(cv2.PSNR(a,b))
def main():
    out=Path("sr-trial");out.mkdir(exist_ok=True)
    model=out/"EDSR_x2.pb"
    urllib.request.urlretrieve(MODEL,model)
    assert model.stat().st_size>1000000, "Model download too small"
    print("OpenCV",cv2.__version__,"model bytes",model.stat().st_size,flush=True)
    sr=cv2.dnn_superres.DnnSuperResImpl_create()
    sr.readModel(str(model));sr.setModel("edsr",2)
    sizes=json.loads(re.search(r"const sizes=(\[\[.*?\]\]);",Path("index.html").read_text()).group(1))
    registered=json.loads(Path("p50/labels.json").read_text()).get("hd",{})
    results=[]
    for sheet in (0,30,60,90,112):
        atlas=cv2.imread(f"p50/{sheet}.jpg")
        n=16 if sheet<111 else 27 if sheet==111 else 28
        for cell in (0,n):
            key=(4472 if sheet==112 else sheet*40)+cell
            if str(key) in registered:continue
            j=cell-n;x=cell%4*320 if j<0 else j%5*256
            y=cell//4*224 if j<0 else ((n+3)//4)*224+j//5*368
            w,h=sizes[sheet][2*cell:2*cell+2]
            img=atlas[y:y+h,x:x+w]
            # Use original as reference for a controlled half-resolution reconstruction test.
            ref=img[:h//2*2,:w//2*2]
            low=cv2.resize(ref,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
            bic=cv2.resize(low,(ref.shape[1],ref.shape[0]),interpolation=cv2.INTER_CUBIC)
            test=sr.upsample(low)
            enhanced=sr.upsample(img)
            baseline=cv2.resize(img,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
            for name,im in (("original",img),("bicubic",baseline),("edsr",enhanced)):
                cv2.imwrite(str(out/f"{key}-{name}.png"),im)
            results.append({"id":key,"bicubic_psnr":psnr(ref,bic),"edsr_psnr":psnr(ref,test),"size":list(enhanced.shape[:2])})
    model.unlink()
    (out/"report.json").write_text(json.dumps(results,indent=2))
    print(results,flush=True)
if __name__=="__main__":main()
