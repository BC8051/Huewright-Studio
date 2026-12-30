#!/bin/bash
# t.sh module...: tests in the worktree
. /home/claude/work/env.sh; export OMP_NUM_THREADS=1 PYTHONPATH=..; cd /home/claude/work/qa-window/tests; timeout ${TMO:-110} python -m unittest "$@" 2>&1 | grep -v "^This plugin\|^interface thread" | tail -${N:-12}
