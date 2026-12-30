cd /home/claude/work/qa-records/benchmarks/integration32; . /home/claude/work/env.sh; export OMP_NUM_THREADS=2
R=/tmp/qr/oa; rm -rf $R $R.kept
S=/home/claude/work/qa-records
echo "== write"; python older_all.py write $S $R /home/claude/work/newcams /home/claude/work/fixtures/X-T5.RAF 2>&1 | grep -v plugin
for v in v310 v301; do
 echo "== $v open"; python older_all.py open /home/claude/work/$v $R 2>&1 | grep -v plugin
 echo "== again after $v"; python older_all.py again $S $R 2>&1 | grep -v plugin
 for p in person.jpg R6III-CRAW.CR3 sky.jpg; do
 echo "== $v edits $p"; python older_all.py open /home/claude/work/$v $R --edit $p 2>&1 | grep -v plugin
 echo "== again"; python older_all.py again $S $R 2>&1 | grep -v plugin
 done
done
echo "== v310 empty"; python older_all.py open /home/claude/work/v310 $R --empty 2>&1 | grep -v plugin
echo FINISHED
