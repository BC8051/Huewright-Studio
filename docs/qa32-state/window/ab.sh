. /home/claude/work/env.sh; export OMP_NUM_THREADS=1 PYTHONPATH=.. PYTHONDONTWRITEBYTECODE=1
for i in $(seq 8); do for d in /home/claude/work/qa-window /tmp/qaw/base; do cd $d/tests; for t in test_flipping_fast_opens_no_photo_and_resting_opens_one test_a_raw_that_cannot_be_opened_is_looked_at_all_the_same; do
timeout 200 python -m unittest test_eye_view31.Single.$t > /tmp/qaw/ab.tmp 2>&1; echo "$d $t rc $? $(grep AssertionError /tmp/qaw/ab.tmp) load $(cut -d' ' -f1 /proc/loadavg)"; done; done; done; echo END
