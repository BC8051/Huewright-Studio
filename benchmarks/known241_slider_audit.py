"""Drag every slider of the real MainWindow (offscreen Qt): live latency, settled latency, effect.

usage: slider_audit.py REPO PHOTO OUT.json [--filter text] [--repeat 2]
"""
import os, sys, json, shutil
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
parser = ArgumentParser()
parser.add_argument('repo', type=Path)
parser.add_argument('photo', type=Path)
parser.add_argument('out', type=Path)
parser.add_argument('--filter', default='')
parser.add_argument('--repeat', type=int, default=2)
parser.add_argument('--limit', type=int, default=0)
parser.add_argument('--first', type=int, default=0)
parser.add_argument('--last', type=int, default=10**6)
args = parser.parse_args()
sys.path.insert(0, str(args.repo))

import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from tone_relay.desktop import MainWindow  # noqa
from tone_relay.widgets import Knob  # noqa


def wait(pred, limit=180):
    end = monotonic() + limit
    while monotonic() < end:
        app.processEvents()
        if pred():
            return True
        sleep(.002)
    return False


def settled(win):
    return (win.last_preview == win.preview_revision and win.preview_pixels is not None
            and win.current not in win.detecting and not win.preview_running)


def owner_path(widget):
    names = []
    w = widget
    while w is not None:
        if w.objectName():
            names.append(w.objectName())
        w = w.parentWidget()
    return '/'.join(reversed(names[-3:]))


rows = []
with TemporaryDirectory() as folder:
    root = Path(folder)
    os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
    photo = root / args.photo.name
    shutil.copy(args.photo, photo)
    win = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(root))
    errors = []
    win._alert = lambda title, error: errors.append(f'{title}: {error}')
    win.show()
    win.resize(1600, 1000)
    win.add_files([str(photo)])
    assert wait(lambda: win.current is not None and settled(win), 600), 'photo did not load'
    knobs = [k for k in win.findChildren(Knob)]
    print(len(knobs), 'knobs', flush=True)
    seen = 0
    for index, knob in enumerate(knobs):
        if not args.first <= index <= args.last:
            continue
        if args.filter and args.filter not in knob.name:
            continue
        if args.limit and seen >= args.limit:
            break
        seen += 1
        slider = knob.slider
        enabled = knob.isEnabled() and slider.isEnabled()
        lo, hi = slider.minimum(), slider.maximum()
        start = slider.value()
        target = start + int((hi - start) * .6) if hi - start >= start - lo else start - int((start - lo) * .6)
        row = dict(index=index, name=knob.name, owner=owner_path(knob), enabled=enabled,
                   range=[lo, hi], start=start, target=target, runs=[])
        if not enabled or target == start:
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            continue
        wait(lambda: settled(win), 120)
        base = win.preview_pixels.copy()
        history = len(win.undo_history)
        for run in range(args.repeat):
            live0 = win.live_revision
            t0 = monotonic()
            slider.setSliderDown(True)
            slider.setValue(target)
            live_ok = wait(lambda: win.live_revision > live0, 8)
            t_live = monotonic() - t0 if live_ok else None
            t1 = monotonic()
            slider.setSliderDown(False)
            ok = wait(lambda: settled(win), 300)
            t_settled = monotonic() - t1 if ok else None
            after = win.preview_pixels.copy() if win.preview_pixels is not None else None
            diff = (float(np.abs(after.astype(np.float32) - base.astype(np.float32)).mean() / 65535 * 100)
                    if after is not None and after.shape == base.shape else None)
            changed_history = len(win.undo_history) > history
            row['runs'].append(dict(live_s=None if t_live is None else round(t_live, 3),
                                    settled_s=None if t_settled is None else round(t_settled, 3),
                                    mean_abs_pct=None if diff is None else round(diff, 4),
                                    history=changed_history, live_stage=win.preview_activity.isVisible()))
            # put it back: undo the edit (or reset the slider when nothing was recorded)
            if len(win.undo_history) > history:
                win._undo()
            else:
                slider.setValue(start)
            wait(lambda: settled(win), 300)
        row['errors'] = errors[:]
        errors.clear()
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    win.close()
args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
