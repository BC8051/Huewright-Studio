. /home/claude/work/env.sh; export OMP_NUM_THREADS=1; cd /home/claude/work/qa-window/benchmarks/integration32
export PYTHONDONTWRITEBYTECODE=1
echo CLOSING; timeout 500 python closing.py "paste, even faces" photoshop eyes 2>&1
echo WALK; timeout 500 python walk.py 21 300 /home/claude/work/fixtures/X-T5.RAF 2>&1 | tail -4
echo KEYS; timeout 500 python keys.py single 2>&1 | tail -4
echo STRINGS; timeout 200 python strings.py 2>&1 | tail -4
echo LOAD; mkdir -p /tmp/qaw/load100; timeout 400 python load.py /tmp/qaw/load100 200 2>&1 | tail -5
for l in zh-Hans zh-Hant; do echo LOOKS $l; QT_SCALE_FACTOR=2 timeout 600 python looks.py $l /tmp/qaw/shots/x2-$l 2>&1 | tail -4; done
echo END
