cd /home/claude/work/qa-records; . ../env.sh; export OMP_NUM_THREADS=2 QT_QPA_PLATFORM=offscreen; S=$PWD; R=/tmp/qr/o2; rm -rf $R $R.kept
python benchmarks/edited32/older.py write $S $R /tmp/qr/raws /tmp/qr/raws 2>&1 | grep -v plugin
for v in v310 v301; do echo "== $v"; python benchmarks/edited32/older.py open /home/claude/work/$v $R 2>&1 | grep -v plugin;  echo "== $v empty"; python benchmarks/edited32/older.py open /home/claude/work/$v $R --empty 2>&1 | grep -v plugin; done
echo FINISHED
