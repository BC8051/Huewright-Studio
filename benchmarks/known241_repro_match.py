"""Reproduce '追色第二次變負片' through the real MainWindow (offscreen Qt)."""
import os, sys, json, shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

REPO = Path(sys.argv[1])
FIX = Path(sys.argv[2])
sys.path.insert(0, str(REPO))
app = QApplication.instance() or QApplication([])
from tone_relay.desktop import MainWindow  # noqa

ASSETS = REPO / 'tone_relay/assets'
results = []


def wait(pred, msg, limit=240):
    end = monotonic() + limit
    while monotonic() < end:
        app.processEvents()
        if pred():
            return
        sleep(.01)
    raise AssertionError(msg)


def settled(win):
    return win.last_preview == win.preview_revision and win.preview_pixels is not None and not win.matching


def luma(px):
    f = px.astype(np.float64)
    return f @ [.2126, .7152, .0722] if f.ndim == 3 else f


def stats(original, now):
    a, b = luma(original).ravel(), luma(now).ravel()
    corr = float(np.corrcoef(a, b)[0, 1])
    chan = [float(np.corrcoef(original[..., i].ravel().astype(float), now[..., i].ravel().astype(float))[0, 1])
            for i in range(3)]
    scale = 65535. if original.dtype == np.uint16 else 255.
    return dict(luma_corr=round(corr, 4), chan_corr=[round(c, 4) for c in chan],
                mean_abs=round(float(np.abs(now.astype(float) - original.astype(float)).mean() / scale * 100), 3))


def record(name, original, win):
    s = stats(original, win.preview_pixels)
    s['step'] = name
    s['errors'] = list(map(str, errors))
    s['negative'] = s['luma_corr'] < 0 or min(s['chan_corr']) < 0
    results.append(s)
    print(json.dumps(s, ensure_ascii=False), flush=True)


def load_ref(win, path):
    win._load_reference(Path(path))
    wait(lambda: win.reference is not None and not win.reference_loading, f'reference {path}')


def match(win, mode=None):
    if mode is not None:
        index = win.mode_combo.findData(mode)
        if index >= 0:
            win.mode_combo.setCurrentIndex(index)
    before = (win.current.match_revision, len(win.undo_history))
    win._match()
    wait(lambda: settled(win), 'match settled')


errors = []
with TemporaryDirectory() as folder:
    root = Path(folder)
    os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
    photos = [root / 'a.jpg', root / 'b.jpg', root / 'raw.RAF']
    shutil.copy(ASSETS / 'demo_source.jpg', photos[0])
    shutil.copy(FIX / '000000000872.jpg', photos[1])
    shutil.copy(FIX / 'X-T5.RAF', photos[2])
    settings = QSettings(str(root / 'profile.ini'), QSettings.Format.IniFormat)
    win = MainWindow(settings=settings, data_dir=str(root))
    win._alert = lambda title, error: errors.append((title, str(error)))
    win.show()
    win.add_files([str(p) for p in photos])
    wait(lambda: win.current is not None and settled(win), 'first preview')
    print('modes', [win.mode_combo.itemData(i) for i in range(win.mode_combo.count())])
    original = win.preview_pixels.copy()
    load_ref(win, ASSETS / 'demo_reference.jpg')
    for mode in [win.mode_combo.itemData(i) for i in range(win.mode_combo.count())]:
        match(win, mode)
        record(f'A:{mode} 1st', original, win)
        match(win, mode)
        record(f'A:{mode} again', original, win)
    # second reference
    load_ref(win, photos[1])
    match(win)
    record('A:second reference', original, win)
    win._clear_match()
    wait(lambda: settled(win), 'clear')
    record('A:cleared', original, win)
    match(win)
    record('A:after clear', original, win)
    # LUT reference twice
    cube = ASSETS / 'film/Kodak_2460_Aero_Reference_64_SRGB.cube'
    if cube.exists():
        load_ref(win, cube)
        match(win)
        record('A:LUT 1st', original, win)
        load_ref(win, cube)
        match(win)
        record('A:LUT again', original, win)
        load_ref(win, ASSETS / 'demo_reference.jpg')
        match(win)
        record('A:photo after LUT', original, win)
    # next photo
    for index in (1, 2):
        win.list.setCurrentRow(index)
        wait(lambda: win.current is not None and win.current.path == photos[index] and settled(win),
             f'photo {index}', 600)
        original2 = win.preview_pixels.copy()
        record(f'P{index}:untouched', original2, win)
        match(win)
        record(f'P{index}:match 1st', original2, win)
        load_ref(win, photos[1] if index == 2 else ASSETS / 'demo_reference.jpg')
        match(win)
        record(f'P{index}:match 2nd reference', original2, win)
    win.list.setCurrentRow(0)
    wait(lambda: win.current.path == photos[0] and settled(win), 'back to first')
    load_ref(win, ASSETS / 'demo_reference.jpg')
    match(win, 'scene')
    win.guard_toggle.setChecked(True)
    wait(lambda: settled(win), 'guard')
    record('G:guard on', original, win)
    for k in range(3):
        win._clear_match(); wait(lambda: settled(win), 'clear')
        match(win, 'scene')
        record(f'G:guard rematch {k}', original, win)
    win.guard_toggle.setChecked(False)
    win.same_scene_toggle.setChecked(True)
    for k in range(2):
        load_ref(win, photos[1] if k else ASSETS / 'demo_reference.jpg')
        match(win, 'scene')
        record(f'S:same-scene toggle {k}', original, win)
    from tone_relay.color_gpu import accelerator
    print('accelerator', accelerator.label())
    win.close()
print('NEGATIVE STEPS:', [r['step'] for r in results if r['negative']])
