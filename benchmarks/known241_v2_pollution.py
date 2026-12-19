"""Cross-photo pollution in the Portrait V2 drag preview (owner report: previous photo's settings leak into the next).

Photo A = COCO 872, photo B = A mirrored (same size, people on the other side). Edit A with V2 waist so A is
analysed. Open B (no edits) and start dragging V2 waist on B. The live frame must not move pixels where A's
people stand (B's people are elsewhere). usage: v2_pollution.py REPO
"""
import os, sys, shutil, json
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic, sleep
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
repo = sys.argv[1]
sys.path.insert(0, repo)
import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
app = QApplication([])
from tone_relay.desktop import MainWindow
from tone_relay.portrait_v2_panel import PortraitV2Panel


def wait(p, limit=600):
    end = monotonic() + limit
    while monotonic() < end:
        app.processEvents()
        if p():
            return True
        sleep(.005)
    return False


root = Path(mkdtemp())
os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = str(root)
a = root / 'a.png'
b = root / 'b.png'
src = Image.open(Path(os.environ.get('TR_RAW_QA', '../fixtures')) / '000000000872.jpg').convert('RGB')
src.save(a)
src.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(b)
w = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(root))
w.show()
w.resize(1600, 1000)
w.add_files([str(a), str(b)])
st = lambda: (w.last_preview == w.preview_revision and w.preview_pixels is not None and not w.preview_running
              and w.current not in w.detecting)
wait(lambda: w.current is not None and st())
panel = w.findChildren(PortraitV2Panel)[0]
knob = panel.knobs['waist']
knob.slider.setValue(-80)                     # settled edit on A -> A analysed
wait(st)
print('A edited, v2 active:', w.current.portrait.v2.active, flush=True)
w.list.setCurrentRow(1)
wait(lambda: w.current.path == b and st())
untouched = w.preview_pixels.copy()
live0 = w.live_revision
knob.slider.setSliderDown(True)
knob.slider.setValue(-80)
wait(lambda: w.live_revision > live0, 60)
img = w.canvas.after.convertToFormat(w.canvas.after.Format.Format_RGB888)
live = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 3]
live = live.reshape(img.height(), img.width(), 3).astype(np.float32)
small = np.asarray(Image.fromarray((untouched >> 8).astype(np.uint8)).resize((img.width(), img.height()), Image.BILINEAR),
                   np.float32)
moved = np.abs(live - small).max(axis=2) > 12
half = moved.shape[1] // 2
# In A (unflipped) the two players stand left of centre (x ~ 25-70 %); mirrored B has them right of centre.
result = dict(live_changed_pct=round(float(moved.mean() * 100), 3),
              changed_left_half_pct=round(float(moved[:, :half].mean() * 100), 3),
              changed_right_half_pct=round(float(moved[:, half:].mean() * 100), 3))
print(json.dumps(result), flush=True)
knob.slider.setSliderDown(False)
wait(st)
os._exit(0)
