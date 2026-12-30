. /home/claude/work/env.sh; export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2; cd /tmp/pix
S=/tmp/pix/tree0/benchmarks/integration32/old_edits.py
until python $S write /tmp/pix/tree0 r1.tree0.json r1.json; do sleep 3; done
echo ALLDONE
