. /home/claude/work/env.sh; export OMP_NUM_THREADS=1; cd /tmp/qaw; : > closing3.log
for k in repair "card import" collage template "paste, even faces" "side by side" sky nothing groups; do timeout 600 python -X faulthandler /home/claude/work/qa-window/benchmarks/integration32/closing.py "$k" >> closing3.log 2>&1; echo "rc $?" >> closing3.log; done
