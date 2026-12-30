"""Virtual copies of real RAW files with everything of room 1 that reads the file."""
import sys, shutil, time
from pathlib import Path
from dataclasses import replace
T=Path(sys.argv[1]); sys.path[:0]=[str(T/'benchmarks/edited32')]
from older import Window, use
use(T)
import logging; logging.basicConfig(level=logging.WARNING)
root=Path('/tmp/adhoc_copies'); shutil.rmtree(root, ignore_errors=True); (root/'photos').mkdir(parents=True); (root/'data').mkdir()
R=Path('/home/claude/work/newcams'); X=Path('/home/claude/work/fixtures')
for f in (R/'R6III-CRAW.CR3', R/'OM-3.ORF', X/'X-T5.RAF'): shutil.copyfile(f, root/'photos'/f.name)
win=Window(root); w=win.w; w.settings.setValue('copies/told', True)
win.folder(root/'photos')
from tone_relay.imaging import LightMask, Optics
from tone_relay.photo_copies import number_of
for name in ('R6III-CRAW.CR3','OM-3.ORF','X-T5.RAF'):
    shot=win.show(next(s for s in w.photos if s.title==name)); n=len(w.photos)
    w._make_copies(); win.wait(lambda: len(w.photos)==n+1 and not w.jobs); win.idle()
    copy=next(s for s in w.photos if s.file==shot.path and s is not shot); win.show(copy); win.pump(.5)
    assert w.current is copy and number_of(copy.path)==1
    from tone_relay import lens_sources
    w._change_photo('m', optics=replace(copy.optics, masks=(LightMask('radial',(.1,.12),(.3,.3),exposure=1.),)))
    win.idle(); start=copy.optics.masks[0].start
    choice=lens_sources.for_choice(copy.file); print(name,'choices',type(choice).__name__, [str(c)[:90] for c in choice][:3])
    mode='always' if copy.raw.lens_correction!='always' else 'off'
    w._change_photo('lens', raw=replace(copy.raw, lens_correction='off')); w._sync(); win.idle(); win.pump(.5)
    print(' off  mask', start,'->',copy.optics.masks[0].start)
    w._change_photo('dist', raw=replace(copy.raw, distortion=30.)); w._sync(); win.idle(); win.pump(.5)
    print(' dist mask', start,'->',copy.optics.masks[0].start)
    w._lens_remembered(True); win.idle()
    print(' colours enabled', w.camera_colours_action.isEnabled(), 'file line', w.file_status.text(), '|', [l.text() for l in w.capture_line.findChildren(type(w.file_status))][:5] if False else w.capture_line.info and w.capture_line.info.camera)
    if name.endswith('RAF'):
        w._change_photo('b', raw=replace(copy.raw, distortion=0., lens_correction='embedded')); w._sync(); win.idle(); win.pump(.3)
        w._take_camera_colours(); win.idle(); win.pump(1); print(' match', copy.match is not None, 'photo untouched', shot.match is None)
    print(' orig edited', shot.edited)
print('said', win.said); win.close()
import os; os._exit(0)
