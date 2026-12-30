. /home/claude/work/env.sh; export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2; cd /tmp/pix
S=/tmp/pix/tree0/benchmarks/integration32/old_edits.py
for r in r1 r2; do for t in /home/claude/work/v310 /tmp/pix/tree0; do python $S write $t /tmp/pix/$r.$(basename $t).json $r.json; done; done
echo ALLDONE
