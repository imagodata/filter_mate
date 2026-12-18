# four crops a sheet, each with its ruler (0-1000)
import json, sys
from PIL import Image, ImageDraw, ImageFont
S=700; F=ImageFont.load_default(15); G=ImageFont.load_default(22)
keys=[k for k in json.load(open('truth/crops.json'))]
def cell(k, polys=()):
    im=Image.open(f'truth/crops/{k}_raw.png').resize((S,S),Image.LANCZOS); p=Image.new('RGB',(S+36,S+46),'white'); p.paste(im,(36,46)); d=ImageDraw.Draw(p); q=lambda v:v*S/1000
    d.text((300,0),k,fill='red',font=G)
    for v in range(0,1001,50):
        if v%100==0: d.text((36+q(v)-12,28),str(v),fill='black',font=F); d.text((2,46+q(v)-8),str(v),fill='black',font=F)
        for w in range(0,1001,50):
            n=2 if v%100==0 and w%100==0 else 0; c='yellow' if n else 'white'; x,y=36+q(v),46+q(w); d.line((x-n,y,x+n,y),fill=c); d.line((x,y-n,x,y+n),fill=c)
    x,y=36+S/2,46+S/2; d.line((x-6,y,x+6,y),fill='red',width=2); d.line((x,y-6,x,y+6),fill='red',width=2)
    for r in polys: d.line([(36+q(a),46+q(b)) for a,b in list(r)+[r[0]]],fill='cyan',width=2)
    return p
def sheet(ks,path,P={}):
    W=S+36;H=S+46; o=Image.new('RGB',(2*W,2*H),'white')
    for i,k in enumerate(ks): o.paste(cell(k,P.get(k,())),((i%2)*W,(i//2)*H))
    o.save(path,quality=90)
if __name__=='__main__':
    for z in dict.fromkeys(k.rsplit('_',1)[0] for k in keys):
        ks=[k for k in keys if k.startswith(z)]
        for i in range(0,len(ks),4): sheet(ks[i:i+4],f'truth/sheet_{z}_{i//4}.jpg')
