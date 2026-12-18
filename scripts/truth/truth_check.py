# drawn outlines laid over the crops, nine a page, the crop tightened on the roof
import glob, sys
from PIL import Image, ImageDraw, ImageFont
T=520; F=ImageFont.load_default(20); D={}
for f in sorted(glob.glob('truth/drawn_*.txt')):
    for l in open(f):
        k,s,*c=l.split()
        if c: D[k]=[tuple(map(float,p.split(','))) for p in c]
z=sys.argv[1]; ks=[k for k in D if k.startswith(z) and (len(sys.argv)<3 or k.rsplit('_')[1] in sys.argv[2:])]
for i in range(0,len(ks),9):
    o=Image.new('RGB',(3*T,3*T))
    for j,k in enumerate(ks[i:i+9]):
        r=D[k]; xs,ys=zip(*r); s=max(max(xs)-min(xs),max(ys)-min(ys))*1.25; x0,y0=(min(xs)+max(xs)-s)/2,(min(ys)+max(ys)-s)/2
        im=Image.open(f'truth/crops/{k}_raw.png').crop((int(x0),int(y0),int(x0+s),int(y0+s))).resize((T,T),Image.BICUBIC); d=ImageDraw.Draw(im)
        p=[((a-x0)*T/s,(b-y0)*T/s) for a,b in r]; d.line(p+[p[0]],fill='cyan',width=2)
        for n,(a,b) in enumerate(p): d.text((a+3,b+2),str(n),fill='yellow',font=ImageFont.load_default(15))
        d.text((5,3),k,fill='red',font=F); o.paste(im,(j%3*T,j//3*T))
    o.save(f'truth/check_{z}_{i//9}.jpg',quality=88); print(f'truth/check_{z}_{i//9}.jpg',ks[i:i+9])
