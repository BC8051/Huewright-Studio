#!/bin/bash
# run.sh STEPS JOBS seed...
. /home/claude/work/env.sh; export OMP_NUM_THREADS=1; N=$1; J=$2; shift 2; cd /tmp/qaw
printf '%s\n' "$@" | xargs -P $J -I{} sh -c "timeout ${TMO:-1500} python -X faulthandler /home/claude/work/qa-window/benchmarks/integration32/walk.py {} $N \$RAWS > w{}.log 2>&1; echo rc \$? >> w{}.log"
