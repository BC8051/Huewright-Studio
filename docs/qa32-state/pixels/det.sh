. /home/claude/work/env.sh; export OMP_NUM_THREADS=1; cd /tmp/pix
S="1x1 9x1 1x9 6x9 300x3 40x25 500x340"
python det.py d0.json $S; MALLOC_PERTURB_=128 python det.py d1.json $S;  MALLOC_PERTURB_=1 python det.py d2.json $S
python - <<'P'
import json
a,b,c=(json.load(open(f'/tmp/pix/d{i}.json')) for i in range(3))
for k in a:
    if not a[k]==b[k]==c[k]: print('DIFFERS',k,a[k],b[k],c[k])
print(len(a),'compared')
P
