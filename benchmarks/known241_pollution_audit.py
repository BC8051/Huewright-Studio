"""Cross-photo isolation in the real editor: edit A heavily, switch to B, compare B with a fresh window.

usage: pollution_audit.py REPO PHOTO_A PHOTO_B
"""
import os, sys, shutil, json
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic, sleep
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
repo = sys.argv[1]
sys.path.insert(0, repo)
import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
app = QApplication([])
from tone_relay.desktop import MainWindow
from tone_relay.edit_state import EditSettings
from tone_relay.widgets import Knob


def wait(p, limit=900):
    end = monotonic() + limit
    while monotonic() < end:
        app.processEvents()
        if p():
            return True
        sleep(.005)
    return False


def window(root):
    w = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(root))
    w.show(); w.resize(1600, 1000)
    return w


def settled(w):
    return (w.last_preview == w.preview_revision and w.preview_pixels is not None and not w.preview_running
            and w.current not in w.detecting and not w.matching)


report = {}
root = Path(mkdtemp())
os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = str(root)
a, b = root / ('a' + Path(sys.argv[2]).suffix), root / ('b' + Path(sys.argv[3]).suffix)
shutil.copy(sys.argv[2], a); shutil.copy(sys.argv[3], b)

# Reference render of B in its own fresh window/profile.
fresh_root = Path(mkdtemp())
os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = str(fresh_root)
shutil.copy(b, fresh_root / b.name)
w = window(fresh_root)
w.add_files([str(fresh_root / b.name)])
wait(lambda: w.current is not None and settled(w))
fresh_b = w.preview_pixels.copy()
w.close(); app.processEvents()

os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = str(root)
w = window(root)
w.add_files([str(a), str(b)])
wait(lambda: w.current is not None and w.current.path == a and settled(w))
knobs = [k for k in w.findChildren(Knob) if k.isEnabled()]
# Edit A: every enabled slider that records history, set to 35 % of its range (portrait, colour, effects, V2).
edited = []
for k in knobs:
    s = k.slider
    lo, hi = s.minimum(), s.maximum()
    target = s.value() + max(1, int((hi - lo) * .35)) if s.value() + (hi - lo) * .35 <= hi else s.value() - int((hi - lo) * .35)
    before = len(w.undo_history)
    s.setValue(target)
    if len(w.undo_history) > before:
        edited.append(k.name)
wait(lambda: settled(w), 1800)
a_preview = w.preview_pixels.copy()
a_settings = EditSettings.from_edit(w.current)
report['edited_sliders_on_A'] = len(edited)
report['A_changed_pct'] = round(float(np.abs(a_preview.astype(float) - fresh_b.mean()).mean()), 1)
# Switch to B.
w.list.setCurrentRow(1)
wait(lambda: w.current.path == b and settled(w), 1800)
b_settings = EditSettings.from_edit(w.current)
report['B_settings_default'] = b_settings == EditSettings()
from dataclasses import fields as _f
report['B_nondefault_fields'] = [f.name for f in _f(EditSettings) if getattr(b_settings, f.name) != getattr(EditSettings(), f.name)]
diff = np.abs(w.preview_pixels.astype(np.int32) - fresh_b.astype(np.int32))
report['B_vs_fresh_max'] = int(diff.max())
report['B_vs_fresh_mean'] = round(float(diff.mean()), 3)
# Back to A: same render as before.
w.list.setCurrentRow(0)
wait(lambda: w.current.path == a and settled(w), 1800)
d = np.abs(w.preview_pixels.astype(np.int32) - a_preview.astype(np.int32))
report['A_again_max'] = int(d.max())
a2 = EditSettings.from_edit(w.current)
report['A_settings_kept'] = a2 == a_settings
report['A_changed_fields'] = [f.name for f in _f(EditSettings) if getattr(a2, f.name) != getattr(a_settings, f.name)]
for f in report['A_changed_fields']:
    print('A field', f, '\n  before', str(getattr(a_settings, f))[:600], '\n  after ', str(getattr(a2, f))[:600], flush=True)
# Slider panels show B's values after switching (no stale knob values).
w.list.setCurrentRow(1)
wait(lambda: w.current.path == b and settled(w), 1800)
stale = [k.name for k in w.findChildren(Knob) if k.isEnabled() and k.slider.value() != k.default
         and k.name in edited]
report['stale_knobs_on_B'] = stale[:20]
print(json.dumps(report, ensure_ascii=False), flush=True)
os._exit(0)
