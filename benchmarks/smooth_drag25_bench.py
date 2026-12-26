"""Drag smoothness in the real editor window (offscreen Qt): frame rate, displayed resolution, layout jitter and
the jump on release. Works on 2.4.0 and on the smooth-drag branch.

usage: smooth_drag25_bench.py REPO PHOTO OUT.json [--knob 曝光度 ...] [--seconds 3] [--zoom fit|100] [--size 1600x1000]
Run with QT_SCALE_FACTOR=2 to emulate a Retina display.
"""
import faulthandler, os, sys, json, shutil
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
# The Windows runner ended this script with a segmentation fault twice in five runs (2026-12-25 21:23 UTC and
# 2026-12-26 07:36 UTC), each time after the last knob's numbers and before the summary, with nothing else in the
# log: every thread's Python stack is written from now on. (No native file dialog is opened here, whose handled
# exceptions are why the editor itself asks for one thread only on Windows.)
faulthandler.enable(all_threads=True)
parser = ArgumentParser()
parser.add_argument('repo'); parser.add_argument('photo'); parser.add_argument('out')
parser.add_argument('--knob', action='append')
parser.add_argument('--seconds', type=float, default=3.)
parser.add_argument('--zoom', default='fit')
parser.add_argument('--size', default='1600x1000')
parser.add_argument('--pre', action='append', default=[], help='name=value set before the drag (e.g. 清晰度=40)')
args = parser.parse_args()
sys.path.insert(0, args.repo)
import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
app = QApplication([])
from tone_relay.desktop import MainWindow
from tone_relay.widgets import Knob


def wait(pred, limit=600):
    end = monotonic() + limit
    while monotonic() < end:
        app.processEvents()
        if pred():
            return True
        sleep(.001)
    return False


def settled(w, detail=True):
    ok = (w.last_preview == w.preview_revision and w.preview_pixels is not None and not w.preview_running
          and w.current not in w.detecting)
    if ok and detail and w.canvas.needs_detail():
        ok = w.detail_revision == w.preview_revision and w.detail_target is None
    return ok


def shown(w):
    """(kind, width, height, key, object) of what the canvas draws for the edited side right now."""
    c = w.canvas
    from PySide6.QtCore import QRectF
    box = c.photo_rect()
    vis = box.intersected(QRectF(c.rect()))
    dpr = c.devicePixelRatioF()
    def ready(d):
        try:
            return d.ready_for(box, vis, dpr)
        except TypeError:
            return d.ready_for(box, vis)
    if c.needs_detail() and c.detail_after is not None and ready(c.detail_after):
        d = c.detail_after
        if hasattr(d, 'spec'):
            wd = d.spec.size[0] / d.spec.region[2] * d.shape[1]
            return 'detail', wd, 0, (id(d), d.image.cacheKey()), None
        h, wd = d.pixels.shape[:2]
        return 'detail', wd, h, id(d), None
    live = getattr(c, 'live_after', None)
    if live is not None and ready(live):
        return 'live-display', live.image.width(), live.image.height(), live.image.cacheKey(), live
    return 'preview', c.after.width(), c.after.height(), c.after.cacheKey(), None


def sharpness(w, item):
    """Source pixels per device pixel along the width of the visible photo (>= 1 means not upscaled)."""
    c = w.canvas
    box = c.photo_rect()
    dpr = c.devicePixelRatioF()
    kind, width = item[0], item[1]
    if kind == 'live-display':
        tile = item[4]                 # DetailImage.tile
        shown_w = tile.spec.region[2] / tile.shape[1] * box.width() * dpr
        return tile.spec.size[0] / max(1., shown_w)
    return width / max(1., box.width() * dpr)


def grab(w):
    return w.canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)


def to_array(img):
    buf = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return buf[:, :img.width() * 3].reshape(img.height(), img.width(), 3).astype(np.int16)


root = Path(mkdtemp())
os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = str(root)
photo = root / Path(args.photo).name
shutil.copy(args.photo, photo)
w = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(root))
w.show()
w.resize(*map(int, args.size.split('x')))
w.add_files([str(photo)])
assert wait(lambda: w.current is not None and settled(w)), 'photo did not settle'
w.modes.button(2).click()                      # 效果: whole frame shows the edit
if args.zoom == '100':
    w.canvas.actual_size()
wait(lambda: settled(w))
for _ in range(150):
    app.processEvents(); sleep(.002)
knobs = {}
for k in w.findChildren(Knob):
    if k.isEnabled():
        knobs.setdefault(k.name, k)
for item in args.pre:
    name, value = item.split('=')
    knobs[name].slider.setValue(int(value))
    wait(lambda: settled(w))
c = w.canvas
dpr = c.devicePixelRatioF()
box = c.photo_rect()
report = dict(repo=Path(args.repo).name, photo=Path(args.photo).name, dpr=dpr, zoom=args.zoom, pre=args.pre,
              canvas=[c.width(), c.height()], photo_box_device_px=[round(box.width() * dpr), round(box.height() * dpr)],
              native=[w.current.photo.size[0], w.current.photo.size[1]] if hasattr(w.current.photo, 'size') else None,
              needs_detail=c.needs_detail(), runs=[])
for name in (args.knob or ['曝光度', '對比', '紋理', '清晰度']):   # the default needs no non-ASCII arguments (CI)
    knob = knobs[name]
    s = knob.slider
    lo, hi, start = s.minimum(), s.maximum(), s.value()
    span = hi - lo
    wait(lambda: settled(w))
    idle = shown(w)
    geometry = {(c.width(), c.height())}
    activity = {(w.preview_activity.isVisible(), w.preview_activity.height())}
    frames, kinds, ratios = [], {}, []
    last_key = idle[3]
    s.setSliderDown(True)
    t0 = monotonic()
    step = 0
    next_move = t0
    while monotonic() - t0 < args.seconds:
        now = monotonic()
        if now >= next_move:                    # the hand moves at 120 Hz
            step += 1
            phase = (step % 240) / 240
            tri = 1 - abs(2 * phase - 1)
            s.setValue(int(lo + span * (.25 + .5 * tri)))
            next_move = now + 1 / 120
        app.processEvents()
        item = shown(w)
        if item[3] != last_key:
            last_key = item[3]
            frames.append(monotonic() - t0)
            kinds[item[0]] = kinds.get(item[0], 0) + 1
            ratios.append(sharpness(w, item))
        geometry.add((c.width(), c.height()))
        activity.add((w.preview_activity.isVisible(), w.preview_activity.height()))
        sleep(.0005)
    # The hand stops before it lets go: give the frame for the last position time to arrive.
    if not wait(lambda: w.live_revision >= w.preview_revision, 2):
        wait(lambda: not w.live_running, 5)
    for _ in range(50):
        app.processEvents(); sleep(.002)
    before_release = to_array(grab(w))
    t1 = monotonic()
    s.setSliderDown(False)
    release_frames = []
    last = before_release
    done_preview = None
    while True:
        app.processEvents()
        geometry.add((c.width(), c.height()))
        activity.add((w.preview_activity.isVisible(), w.preview_activity.height()))
        if done_preview is None and settled(w, detail=False):
            done_preview = monotonic() - t1
        if settled(w):
            break
        if monotonic() - t1 > 600:
            break
        sleep(.002)
    done_all = monotonic() - t1
    for _ in range(120):
        app.processEvents(); sleep(.002)
    after_release = to_array(grab(w))
    same = before_release.shape == after_release.shape
    jump = np.abs(before_release - after_release) if same else None
    gaps = np.diff(frames) if len(frames) > 1 else np.array([args.seconds])
    run = dict(knob=name, frames=len(frames), fps=round(len(frames) / args.seconds, 1),
               gap_ms_p50=round(float(np.median(gaps)) * 1000, 1), gap_ms_p95=round(float(np.quantile(gaps, .95)) * 1000, 1),
               gap_ms_max=round(float(gaps.max()) * 1000, 1), shown=kinds,
               source_px_per_device_px=round(float(np.median(ratios)), 3) if ratios else None,
               idle_shown=idle[0], idle_px_per_device_px=round(sharpness(w, idle), 3),
               release_to_preview_s=None if done_preview is None else round(done_preview, 3),
               release_to_final_s=round(done_all, 3),
               release_jump_mean=None if jump is None else round(float(jump.mean()), 3),
               release_jump_p99=None if jump is None else float(np.quantile(jump, .99)),
               canvas_sizes=sorted(geometry), activity_states=sorted(activity))
    report['runs'].append(run)
    print(json.dumps(run, ensure_ascii=False), flush=True)
    print(f'undo after {name}', file=sys.stderr, flush=True)
    if len(w.undo_history):
        w._undo()
    wait(lambda: settled(w))
    print(f'settled after {name}', file=sys.stderr, flush=True)
print(json.dumps({k: v for k, v in report.items() if k != 'runs'}, ensure_ascii=False))
Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
# The window is still open and its threads are alive: the process is ended the way the editor ends itself with work
# left (desktop._end_process, TerminateProcess on Windows). With a bare os._exit, which is ExitProcess there, the
# libraries' detach code ran after the other threads were ended where they stood, and the Windows runner reported an
# access violation at this line in three of six runs (2026-12-25/26; every thread's stack: this line and idle
# workers). The numbers were written each time.
sys.stdout.flush()
sys.stderr.flush()
import tone_relay.desktop as _desktop
getattr(_desktop, '_end_process', os._exit)(0)
