"""Interface-thread stall while the folder thumbnails are read (mirrors desktop._start_thumbnails).
Usage: stall_bench.py REPO FOLDER [what]   what = thumbnail | quick | open
The main thread ticks every 5 ms in Python (as Qt's interface thread must run Python slots);
the worker reads every RAF in FOLDER. Reports the longest gap between ticks and the worker time."""
import sys, time, threading, glob, json
repo, folder = sys.argv[1], sys.argv[2]
what = sys.argv[3] if len(sys.argv) > 3 else 'thumbnail'
sys.path.insert(0, repo)
from tone_relay import imaging
files = sorted(glob.glob(folder + '/*.RAF'))
done = threading.Event(); out = {}
def work():
    t = time.perf_counter()
    for f in files:
        if what == 'thumbnail':
            imaging.thumbnail_photo(f, 168)
        elif what == 'quick':
            imaging.quick_preview(f)
        else:
            with imaging.open_raw(f):
                pass
    out['worker_s'] = round(time.perf_counter() - t, 2)
    done.set()
gaps = []
th = threading.Thread(target=work); last = time.perf_counter(); th.start()
while not done.is_set():
    time.sleep(0.005)
    now = time.perf_counter(); gaps.append(now - last); last = now
th.join()
gaps.sort()
out.update(files=len(files), what=what, max_gap_ms=round(gaps[-1]*1e3), p99_gap_ms=round(gaps[int(len(gaps)*.99)]*1e3),
           over_750ms=sum(g > .75 for g in gaps), over_250ms=sum(g > .25 for g in gaps))
print(json.dumps(out))
