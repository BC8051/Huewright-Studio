import sys,os,cProfile,pstats
src=open('/home/claude/work/qa-window/benchmarks/integration32/load.py').read().replace("Path(__file__).resolve().parents[2]","Path('/home/claude/work/qa-window')")
a,b=src.split("step('folder listed'",1)
exec(a)
step('listed',lambda:w.browse_folder(folder),lambda:len(w.photos)==count)
idle=lambda: not (w.jobs or w.pending_saves or w.thumbnail_running)
step('idle',lambda:None,idle)
shot=w.photos[0]
step('photo 0', lambda: (w.list.setCurrentRow(0, QItemSelectionModel.SelectionFlag.ClearAndSelect), w._set_gallery(False)), lambda: w.current is shot and shot.photo is not None and not w.preview_running)
w._change_photo('曝光度', grade=desktop.replace(shot.grade, exposure=.5)); w._copy_photo_settings(); w.list.selectAll()
import time
p=cProfile.Profile(); 
t=time.process_time()
if len(sys.argv)>3: p.enable()
w._paste_photo_settings()
p.disable(); print('paste cpu',round(time.process_time()-t,2))
if len(sys.argv)>3: pstats.Stats(p).sort_stats('cumtime').print_stats(28)
t=time.process_time(); T=time.monotonic(); app.processEvents(); print('events',round(time.monotonic()-T,2))
sys.stdout.flush(); os._exit(0)
