import sys
from PIL import Image, ImageDraw
out,w,*names=sys.argv[1:]; w=int(w)
ims=[Image.open(n).convert('RGB') for n in names]
x=0; H=max(i.height for i in ims); W=sum(i.width for i in ims)+8*len(ims)
c=Image.new('RGB',(W,H+16),(90,0,90)); d=ImageDraw.Draw(c)
for n,i in zip(names,ims): c.paste(i,(x,16)); d.text((x+4,2),n,fill='white'); x+=i.width+8
c.save(out); print(c.size)
