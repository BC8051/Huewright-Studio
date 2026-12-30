"""A folder of many small photos in the window: `TR_TREE=<tree> python load.py FOLDER [COUNT]`, for this tree and an earlier one.
Seconds for each step until it is on screen, and the longest time the interface thread was held in it (ticks of 5 ms)."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
from time import monotonic, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.environ.get('TR_TREE', str(ROOT)))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tone_relay import desktop  # noqa: E402

folder, count = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 2500
if not folder.exists() or not any(folder.iterdir()):
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(1)
    exif = Image.Exif()
    for number in range(count):
        picture = np.kron(rng.integers(0, 255, (6, 9, 3), np.uint8), np.ones((20, 20, 1), np.uint8))
        exif[272], exif[271] = ('X-T5', 'FUJIFILM') if number % 3 else ('ILCE-7M5', 'SONY')
        exif.get_ifd(0x8769)[36867] = f'2026:12:{1 + number % 28:02} {number // 60 % 24:02}:{number % 60:02}:00'
        exif.get_ifd(0x8769)[34855] = 200 * (1 + number % 40)
        Image.fromarray(picture).save(folder / f'P_{(number * 7919) % count:05}.jpg', quality=80, exif=exif)
app = QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)
app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
top = Path(mkdtemp(prefix='load-'))
settings = QSettings(str(top / 'p.ini'), QSettings.Format.IniFormat)
settings.setValue('delete/confirm', False)
w = desktop.MainWindow(settings=settings, data_dir=str(top / 'data'))
w._alert = lambda *said: print('ALERT', said)
w.show()


def step(name, act, ready=lambda: True, seconds=240):
    if act is None:
        return
    began = last = monotonic()
    act()
    held = monotonic() - last
    while True:
        last = monotonic()
        app.processEvents()
        held = max(held, monotonic() - last)
        if ready():
            break
        if monotonic() - began > seconds:
            print(f'{name}: not in {seconds} s')
            break
        sleep(.005)
    print(f'{name:34} {monotonic() - began:7.2f} s   held {held:5.2f} s', flush=True)


idle = lambda: not (w.jobs or w.pending_saves or w.pending_marks or w.thumbnail_running or w.sidecar_busy or w.sidecar_waiting)
has = lambda name: hasattr(w, name)
step('folder listed', lambda: w.browse_folder(folder), lambda: len(w.photos) == count)
step('all work of the folder done', lambda: None, idle)
step('folder again', lambda: w.browse_folder(folder), lambda: w.photos and 'P_' in w.photos[0].path.name and w.folder == folder and not any('browse' in str(t[0].work) for t in w.jobs.values()))
step('single view', lambda: w._set_gallery(False), lambda: w.current.photo is not None and not w.preview_running and w.last_preview == w.preview_revision)
step('20 photos on', lambda: [w.key_actions['next'].trigger() for _ in range(20)], lambda: w.current.photo is not None and not w.preview_running and w.last_preview == w.preview_revision)
step('grid', lambda: w._set_gallery(True), lambda: True)
step('all selected', w.list.selectAll)
step('five stars for all', lambda: w._set_photo_mark(rating=5), idle)
step('undone', w._undo, idle)
step('one selected', lambda: w.list.setCurrentRow(3, QItemSelectionModel.SelectionFlag.ClearAndSelect))
step('100 rated', lambda: ([w.photos[i].entry.setSelected(True) for i in range(100)], w._set_photo_mark(rating=3)), idle)
step('filter three stars', lambda: (w.rating_filter.setCurrentIndex(3), w._filter_catalog()), lambda: len(w.photos) in (100, 101))
step('filter off', lambda: (w.rating_filter.setCurrentIndex(0), w._filter_catalog()), lambda: len(w.photos) == count)
if has('_sort_chosen'):
    from tone_relay import photo_filter
    step('sorted by time', lambda: w._sort_chosen('taken'), idle)
    step('sorted by ISO, down', lambda: w._sort_chosen('iso', True), idle)
    step('sorted by name', lambda: w._sort_chosen('name', False), idle)
    step('groups on', lambda: w.groups.set_on(True), lambda: w.groups.job is None and not w.groups.timer.isActive() and idle())
    step('groups folded', lambda: w.groups.fold_all(True), idle)
    step('groups off', lambda: w.groups.set_on(False), idle)
    album = w.catalog.add_album('A')
    from tone_relay.edit_state import file_signature
    step('all into an album (catalog)', lambda: w.catalog.put_in_album(album.id, [(s.path, file_signature(s.path)) for s in w.photos]))
    step('album opened', lambda: w._open_album(album), lambda: w.album is not None and len(w.photos) == count)
    step('its work', lambda: None, idle)
    step('back to the folder', lambda: w.browse_folder(folder), lambda: w.album is None and len(w.photos) == count)
    step('its work', lambda: None, idle)
    step('100 virtual copies', lambda: ([w.photos[i].entry.setSelected(True) for i in range(100)], w.settings.setValue('copies/told', True), w._make_copies()), lambda: len(w.photos) >= count + 100 and idle())
    step('undone', w._undo, lambda: len(w.photos) == count and idle())
step('all selected', w.list.selectAll)
w._copy_photo_settings()
shot = w.photos[0]
step('photo 0', lambda: (w.list.setCurrentRow(0, QItemSelectionModel.SelectionFlag.ClearAndSelect), w._set_gallery(False)), lambda: w.current is shot and shot.photo is not None and not w.preview_running)
w._change_photo('曝光度', grade=desktop.replace(shot.grade, exposure=.5))
w._copy_photo_settings()
step('settings pasted onto all', lambda: (w.list.selectAll(), w._paste_photo_settings()), lambda: not (w.pending_saves or w.save_jobs))
step('undone', w._undo, lambda: not (w.pending_saves or w.save_jobs))
step('language', lambda: w._select_language('en'))
step('closed', w.close, lambda: w.closed)
print('RSS', int(open('/proc/self/statm').read().split()[1]) * 4096 >> 20, 'MB')
shutil.rmtree(top, ignore_errors=True)
sys.stdout.flush()
os._exit(0)
