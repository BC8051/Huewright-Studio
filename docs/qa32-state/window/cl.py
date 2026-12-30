import sys,threading,time
sys.argv=['c',*sys.argv[1:]]
import os
src=open('/home/claude/work/qa-window/benchmarks/integration32/closing.py').read().replace("Path(__file__)","Path('/home/claude/work/qa-window/benchmarks/integration32/closing.py')")
src=src.replace("        began = monotonic()\n        w.close()\n","        began = monotonic()\n        def spy(w=w):\n            for _ in range(40):\n                time.sleep(3)\n                if w.closed: return\n                print('   ', round(monotonic()-began,1), w._activity(), len(w.file_jobs), len(w.save_jobs), w.closing, w._exporting(), flush=True)\n        threading.Thread(target=spy,daemon=True).start()\n        w.close()\n",1)
src=src.replace("for kind in sys.argv[1:] or KINDS:","for kind in sys.argv[1:]:").replace("out.mkdir(parents=True)","out.mkdir(parents=True,exist_ok=True)")
exec(src)
