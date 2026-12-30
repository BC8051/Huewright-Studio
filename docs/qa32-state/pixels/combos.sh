. /home/claude/work/env.sh; export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1; cd /tmp/pix
R=/home/claude/work/newcams; X=/home/claude/work/fixtures; P=/tmp/pix/photos
python /tmp/pix/tree1/benchmarks/integration32/one_picture.py 60 1 o2.json $P/pair1900.jpg $P/person1800.jpg $R/X-E5-lossy.RAF $P/pair1900.jpg $R/Z50II-lossless.NEF $P/person1800.jpg $R/R6III-CRAW.CR3 $P/xt5_2400.jpg $R/S1II.RW2 $P/pair1900.jpg $R/OM-3.ORF $X/70D-full.CR2
echo ALLDONE
