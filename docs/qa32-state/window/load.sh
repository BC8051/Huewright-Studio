. /home/claude/work/env.sh; export OMP_NUM_THREADS=1; cd /tmp/qaw
L=/home/claude/work/qa-window/benchmarks/integration32/load.py
python $L /tmp/qaw/many 2500 > load-new1.log 2>&1
TR_TREE=/home/claude/work/v310 python $L /tmp/qaw/many 2500 > load-old1.log 2>&1
python $L /tmp/qaw/many 2500 > load-new2.log 2>&1
TR_TREE=/home/claude/work/v310 python $L /tmp/qaw/many 2500 > load-old2.log 2>&1
echo done > load.done
