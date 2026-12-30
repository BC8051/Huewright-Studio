. /home/claude/work/env.sh; export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MALLOC_ARENA_MAX=2; cd /tmp/pix
R=/home/claude/work/newcams; X=/home/claude/work/fixtures; P=/tmp/pix/photos; B=/tmp/pix/tree2/benchmarks/integration32
for try in 1 2 3 4 5 6; do python $B/one_picture.py 48 1 o4.json $P/pair1900.jpg $P/person1800.jpg $R/Z50II-lossless.NEF $P/pair1900.jpg $R/X-T30III.RAF $P/person1800.jpg $R/R8-HDR-PQ.CR3 $P/xt5_2400.jpg $R/S1II.RW2 $P/p1700.jpg $R/OM-3.ORF $X/70D-full.CR2 && break; done
echo COMBOSDONE
timeout 6000 python $B/in_window.py 9 6 $P/p1700.jpg $R/Z50II-lossless.NEF $P/pair1900.jpg > window3.log 2>&1
echo ALLDONE
