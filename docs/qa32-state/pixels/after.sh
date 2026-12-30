. /home/claude/work/env.sh; export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2; cd /tmp/pix
S=/tmp/pix/tree0/benchmarks/integration32/old_edits.py; R=/home/claude/work/newcams; X=/home/claude/work/fixtures
until grep -q ALLDONE volume.log; do sleep 5; done
for t in /home/claude/work/v310 /tmp/pix/tree0; do python $S develop $t /tmp/pix/dev.$(basename $t).json $R/*.* $X/*.CR2 $X/*.RAF $X/*.NEF $X/*.ARW $X/*.heif $X/cat.hif; done
echo ALLDONE
