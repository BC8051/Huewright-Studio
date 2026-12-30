#!/bin/bash
# run.sh NEWTREE TAG : v310 against NEWTREE, both benchmarks, resumable
. /home/claude/work/env.sh; export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2; cd /home/claude/work/cmp
N=$1; G=$2; O=/home/claude/work/v310; F=$N/benchmarks/portrait_cosplay/former_edits.py; W=$N/benchmarks/edited32/whole.py; X=/home/claude/work/fixtures; A=$O/tone_relay/assets
[ -f rec_p.json ] || python $F make $O rec_p.json ${NP:-18} $A/demo_source.jpg $A/demo_reference.jpg $X/70D-full.CR2
[ -f rec_r.json ] || python $W make $O rec_r.json ${NR:-4} $X/X-T5.RAF $X/70D-full.CR2 $X/Z6III-HE.NEF $X/A7V-APSC-HQ.ARW
python $F write $O a_p.json rec_p.json; python $F write $N b_p_$G.json rec_p.json; python $F compare a_p.json b_p_$G.json
python $W write $O a_r.json rec_r.json; python $W write $N b_r_$G.json rec_r.json; python $W compare a_r.json b_r_$G.json
echo ALLDONE
