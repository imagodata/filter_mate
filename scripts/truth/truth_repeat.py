# 15 roofs of B, mirrored, moved, renamed: to be drawn a second time
import json, random, glob, sys; sys.path.insert(0,'bench')
from PIL import Image, ImageDraw
import truth_sheets as T
R=random.Random(7); ks=[]
for f in ('luynes','mougins','stmedard'):
    ks+=[l.split()[0] for l in open(f'truth/drawn_{f}.txt') if len(l.split())>2]
pick=R.sample(sorted(ks),15); key={}
for i,k in enumerate(pick):
    im=Image.open(f'truth/crops/{k}_raw.png').transpose(Image.FLIP_LEFT_RIGHT); dx,dy=R.randint(-90,90),R.randint(-90,90)
    o=Image.new('RGB',(1000,1000)); o.paste(im,(dx,dy)); n=f'r_{i:02d}'; d=ImageDraw.Draw(o); d.line((482+dx,500+dy,518+dx,500+dy),fill='magenta',width=6); d.line((500+dx,482+dy,500+dx,518+dy),fill='magenta',width=6); o.save(f'truth/crops/{n}_raw.png'); key[n]=[k,dx,dy]
json.dump(key,open('truth/repeat_key.json','w'))
def cell(n):
    return T.cell(n)
for i in range(0,15,4): T.sheet([f'r_{j:02d}' for j in range(i,min(15,i+4))],f'truth/rep_{i//4}.jpg')
