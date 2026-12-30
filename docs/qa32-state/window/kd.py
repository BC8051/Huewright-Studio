# lines of a state that differ from the 'single' state
import re,sys
lines=[l.rstrip() for f in ('k0.log','keys.log') for l in open(f) if re.match(r'^[a-z].{14}\S',l)]
d={}
for l in lines:
    m=re.match(r'^(.{14}) (.{14}) (.{16,}?) (\{.*)$',l)
    if m: d.setdefault(m[1].strip(),{})[m[2].strip()]=re.sub(r"'(said|redo)': ('[^']*'|\"[^\"]*\")(, )?",'',m[4]) if len(sys.argv)<3 else m[4]
base=d['single']
for st in sys.argv[1].split(','):
    for k,v in d.get(st,{}).items():
        b=base.get(k)
        n=lambda s: re.sub(r'[A-Z]_\w+\.\w+( · 副本 \d+)?','F',re.sub(r"[, ]+\}",'}',s or ''))
        if n(v)!=n(b): print(st,'|',k,'|',v[:230],'|| single:',(b or '')[:110])
