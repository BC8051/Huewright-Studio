"""900 steps through photos and edits with the memory watched: `TR_TREE=<tree> python memory.py [STEPS] [RAW...]`. Each line: the step,
the resident memory, what malloc holds in use (glibc), and the longest hold of the interface thread since the line before, with where."""
from collections import Counter
import ctypes
import os
from pathlib import Path
import random
import sys
from tempfile import mkdtemp
import threading
from time import monotonic, sleep, thread_time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rig as rigs  # noqa: E402
from PySide6.QtCore import QItemSelectionModel  # noqa: E402

replace = rigs.desktop.replace


class Info(ctypes.Structure):
    _fields_ = [(name, ctypes.c_size_t) for name in ('arena', 'ordblks', 'smblks', 'hblks', 'hblkhd', 'usmblks', 'fsmblks', 'uordblks', 'fordblks', 'keepcost')]


libc = ctypes.CDLL(None)
resident = lambda: int(open('/proc/self/statm').read().split()[1]) * 4096 >> 20
libc.mallinfo2.restype = Info


class Holds(threading.Thread):
    """How long each turn of the interface thread takes, and where it stands when that is long."""

    def __init__(self, rig):
        super().__init__(daemon=True)
        self.rig, self.began, self.turns, self.places = rig, None, [], Counter()
        self.interface, turn = threading.get_ident(), rig._events

        def events():
            self.began, used = monotonic(), thread_time()
            turn()
            self.turns.append((thread_time() - used, monotonic() - self.began))
            self.began = None
        rig._events = events
        self.start()

    def run(self):
        while True:
            sleep(.05)
            began = self.began
            if began is not None and monotonic() - began > .2:
                frame, names = sys._current_frames().get(self.interface), []
                while frame is not None:
                    if 'tone_relay' in frame.f_code.co_filename:
                        names.append(f'{frame.f_code.co_name}:{frame.f_lineno}')
                    frame = frame.f_back
                self.places[' < '.join(names[:4]) or '(Qt)'] += 1

    def said(self):
        turns, self.turns = self.turns, []
        busy, whole = (sorted(one[part] for one in turns) for part in (0, 1))
        return f'interface thread: longest {busy[-1]:.2f} s of its own work ({whole[-1]:.2f} s by the clock), turns above .1 s {sum(v > .1 for v in busy)}, above .3 s {sum(v > .3 for v in busy)} of {len(turns)}'


steps = int(sys.argv[1]) if len(sys.argv) > 1 else 900
top = Path(mkdtemp(prefix='memory-')).resolve()
rig = rigs.Rig(top, styled=False)
rigs.photos(rig.folder, sys.argv[2:])
(rig.folder / 'G_broken.jpg').unlink()
for number in range(24):
    big = rigs.cv2.resize(rigs.outdoors(100 + number) if number % 3 else rigs.person(), (2400, 1600) if number % 3 else (2000, 2000), interpolation=rigs.cv2.INTER_CUBIC)
    rigs.Image.fromarray(big).save(rig.folder / f'L_{number:02}.jpg', quality=88)
w = rig.open()
rig.quiet()
rig.random = random.Random(5)
holds = Holds(rig)
rig.turn(.1)
w._show_single()
chance = rig.random
new = hasattr(w, 'compare')
for step in range(steps + 1):
    rig.where = f'step {step}'
    if step % 75 == 0:
        rig.quiet(120)
        info = libc.mallinfo2()
        whole = resident()
        libc.malloc_trim(0)             # (what is left is in use, or cut into pieces)
        print(f'{step:4} RSS {whole:5} MB, trimmed {resident():5} MB, in use {(info.uordblks + info.hblkhd) >> 20:5} MB, {holds.said()}', flush=True)
    kind = chance.choices(('photo', 'grade', 'optics', 'zoom', 'undo', 'portrait', 'grid', 'beside', 'eyes'), (30, 25, 8, 8, 8, 5, 3, 3, 3))[0]
    shot = w.current
    if kind == 'photo':
        w.list.setCurrentRow(chance.randrange(len(w.photos)), QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if chance.random() < .7:
            rig.wait(lambda: not w.loading, 'read')
    elif shot is None or shot.photo is None:
        pass
    elif kind == 'grade':
        knob = w.grade_knobs[chance.choice(('exposure', 'contrast', 'highlights', 'shadows', 'saturation'))].slider
        knob.setSliderDown(True)
        for _ in range(3):
            knob.setSliderPosition(chance.randint(knob.minimum(), knob.maximum()))
            rig.turn(.02)
        knob.setSliderDown(False)
    elif kind == 'optics':
        w._change_photo('輝光', optics=replace(shot.optics, bloom=chance.random()))
        w._queue_preview(1)
    elif kind == 'portrait':
        w._change_photo('磨皮', portrait=replace(shot.portrait, smooth=chance.random()))
        w._request_detection()
        w._queue_preview(1)
    elif kind == 'zoom':
        w._toggle_zoom()
    elif kind == 'undo':
        w._undo()
    elif kind == 'grid':
        w._set_gallery(True), rig.turn(.1), w._set_gallery(False)
    elif kind == 'eyes':
        w.eyes.toggle(), rig.turn(.2), w.eyes.leave()
    elif kind == 'beside' and new:
        w.compare.enter(), rig.turn(.3), w.compare.leave()
    rig.turn(chance.choice((0, .02, .1, .3)))
for place, count in holds.places.most_common(12):
    print(f'  {count * .05:5.2f} s {place}')
rig.shut()
print(f'{len(rig.faults)} faults')
sys.stdout.flush()
os._exit(0)
