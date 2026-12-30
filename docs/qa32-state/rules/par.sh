#!/bin/bash
# par.sh TREE LOGDIR JOBS module...: each module its own process
T=$1; L=$2; J=$3; shift 3; mkdir -p $L; . /home/claude/work/env.sh; export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=$T TR_RAW_QA=/home/claude/work/fixtures
cd $T/tests
printf '%s\n' "$@" | xargs -P $J -I{} sh -c 's=$(date +%s); timeout ${TMO:-170} python -X faulthandler -m unittest {} > '$L'/{}.log 2>&1; c=$?; echo "{} rc=$c $(( $(date +%s)-s ))s $(tail -1 '$L'/{}.log | cut -c1-80)"'
