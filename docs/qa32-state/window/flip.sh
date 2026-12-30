. /home/claude/work/env.sh; export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
for i in 1 2 3 4 5 6; do for d in /home/claude/work/qa-window /tmp/qaw/base; do cd $d/tests; echo "== $d"; timeout 300 python /tmp/qaw/flip.py $d 2>/dev/null | grep "^N\|^ok\|^BAD"; done; done; echo END
