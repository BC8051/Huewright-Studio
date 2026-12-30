import sys; sys.path.insert(0,'/home/claude/work/v310')
import cv2, numpy as np, tifffile
from tone_relay.imaging import load_photo
from tone_relay.exports import write_linear_dng
P='/tmp/pix/photos/'; A='/home/claude/work/v310/tone_relay/assets/'
s=cv2.imread(A+'demo_source.jpg'); r=cv2.imread(A+'demo_reference.jpg')
up=lambda i,n: cv2.resize(i,(n,n),interpolation=cv2.INTER_CUBIC)
cv2.imwrite(P+'person1800.jpg',up(s,1800),[1,96])
pair=np.concatenate([up(s,1300),up(r,1300)[:,::-1]],1); cv2.imwrite(P+'pair2600.jpg',pair,[1,95])
rng=np.random.default_rng(1)
t=np.clip(up(s,2000)[...,::-1].astype(np.float32)*257+rng.normal(0,900,(2000,2000,3)),0,65535).astype(np.uint16)
tifffile.imwrite(P+'person2000_16.tif',t,photometric='rgb')
write_linear_dng(P+'pair_linear.dng',np.ascontiguousarray(pair[...,::-1]).astype(np.uint16)*257)
R='/home/claude/work/newcams/'; X='/home/claude/work/fixtures/'
a=load_photo(X+'X-T5.RAF',2400).image; cv2.imwrite(P+'xt5_2400.jpg',(a[...,::-1]>>8).astype(np.uint8),[1,95])
b=load_photo(R+'Z50II-lossless.NEF',2200).image; tifffile.imwrite(P+'z50_2200_16.tif',b,photometric='rgb')
n=(255-(a[...,::-1]>>8)).astype(np.float32)*[.55,.75,1.][::1]; cv2.imwrite(P+'negative.jpg',np.clip(n,0,255).astype(np.uint8),[1,95])
