cd /home/claude/work/qa-records; . ../env.sh; export OMP_NUM_THREADS=1 QT_QPA_PLATFORM=offscreen
R=/tmp/qr/mx; rm -rf $R; mkdir $R
python benchmarks/integration32/mixed_xmp.py $PWD /home/claude/work/v310 $R > /tmp/qr/g_mixed.log 2>&1
python benchmarks/catalog32/earlier_versions.py /home/claude/work/v310 /home/claude/work/v301 > /tmp/qr/g_ev.log 2>&1
PYTHONPATH=$PWD python benchmarks/integration32/originals.py 400 > /tmp/qr/g_orig.log 2>&1
PYTHONPATH=$PWD python benchmarks/integration32/originals.py full > /tmp/qr/g_origfull.log 2>&1
PYTHONPATH=$PWD TMPDIR=/dev/shm python benchmarks/integration32/killed.py 24 > /tmp/qr/g_killed.log 2>&1
echo done > /tmp/qr/g_done
