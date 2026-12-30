. /home/claude/work/env.sh; export OMP_NUM_THREADS=1; cd /tmp/qaw
M=/home/claude/work/qa-window/benchmarks/integration32/memory.py
timeout 2400 python $M 900 /home/claude/work/fixtures/X-T5.RAF > mem-new2.log 2>&1; echo "rc $?" >> /dev/null
TR_TREE=/home/claude/work/v310 timeout 2400 python $M 900 /home/claude/work/fixtures/X-T5.RAF > mem-old2.log 2>&1; echo "rc $?" >> /dev/null
