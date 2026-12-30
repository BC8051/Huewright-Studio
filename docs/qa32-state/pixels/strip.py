import sys; tree,f,first=sys.argv[1],sys.argv[2],int(sys.argv[3]); sys.path.insert(0,tree)
import json,base64
from dataclasses import replace
from tone_relay.edit_state import decode_state, encode_state
from tone_relay.lens_blur import LensBlur
r=json.load(open(f)); n=0
for i,x in enumerate(r):
    if i>=first and 'blur' in x['about']:
        s=decode_state(base64.b64decode(x['record']))
        x['record']=base64.b64encode(encode_state(replace(s,optics=replace(s.optics,lens=LensBlur())))).decode(); x['about'].remove('blur'); n+=1
json.dump(r,open(f,'w')); print(n,sum('blur' in x['about'] for x in r))
