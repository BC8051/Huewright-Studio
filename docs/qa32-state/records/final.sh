cd /home/claude/work/qa-records; . ../env.sh; export PYTHONPATH=$PWD OMP_NUM_THREADS=1 TMPDIR=/dev/shm
python benchmarks/integration32/damaged.py catalogs 1600 > /tmp/qr/f_catalogs.log 2>&1
python benchmarks/integration32/damaged.py files 3300 > /tmp/qr/f_files.log 2>&1
python benchmarks/integration32/round_trips.py 420 /home/claude/work/v310 > /tmp/qr/f_round.log 2>&1
python benchmarks/integration32/kept.py 3000 > /tmp/qr/f_kept.log 2>&1
python benchmarks/integration32/damaged.py records 3200 > /tmp/qr/f_records.log 2>&1
echo done > /tmp/qr/f_done
