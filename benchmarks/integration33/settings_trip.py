"""The settings of one version opened by another: `python settings_trip.py TREE INI` (TREE: a source tree of 3.2.0 or 3.3).

Opens the window of that tree with the settings file INI (made if it is not there), uses what writes settings (every page of
the rail, every fold open and shut, the panels at the left, a language, the groups of 複製設定, and in 3.3 the mask page with
its list pulled out, a colour and its categories), looks at every page, and closes. Prints FAULT for an error in a slot or a
thread and for a warning of Qt, then the keys the file holds. Run it with 3.2.0, then 3.3, then 3.2.0 again on one file."""
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from time import monotonic, sleep
import traceback

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
tree, ini = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(tree))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings, qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import desktop  # noqa: E402

faults = []
HARMLESS = ('keyToAscii', 'propagateSizeHints', 'This plugin does not support', 'QFont::setPointSize', 'libpng')


def fault(kind, text):
    faults.append((kind, text))
    print(f'FAULT {kind}: {text}', flush=True)


sys.excepthook = lambda kind, error, trace: fault('exception', ''.join(traceback.format_exception(kind, error, trace))[-1500:])
qInstallMessageHandler(lambda _kind, _context, text: None if any(part in text for part in HARMLESS) else fault('qt', text))
app = QApplication.instance() or QApplication(sys.argv[:1])
app.setQuitOnLastWindowClosed(False)
top = Path(mkdtemp(prefix='settings-trip-'))
for number in range(2):
    Image.fromarray(np.random.default_rng(number).integers(40, 200, (300, 400, 3), dtype=np.uint8)).save(top / f'p{number}.jpg')


def turn(seconds=.05):
    end = monotonic() + seconds
    while monotonic() < end:
        app.processEvents()
        sleep(.003)


def wait(ready, what, seconds=120):
    end = monotonic() + seconds
    while monotonic() < end:
        app.processEvents()
        if ready():
            return
        sleep(.004)
    fault('waited', what)


w = desktop.MainWindow(settings=QSettings(str(ini), QSettings.Format.IniFormat), data_dir=str(top / 'data'))
w._alert = lambda title, error: fault('alert', f'{title}: {error}')
w.resize(1380, 865)
w.show()
w.add_files([str(top / 'p0.jpg'), str(top / 'p1.jpg')])
wait(lambda: w.current is not None and w.current.photo is not None and w.preview_pixels is not None and not w.preview_running, 'the photo')
version = '3.3' if hasattr(w, 'mask_page') else '3.2'
print(f'{version}: opened with {len(QSettings(str(ini), QSettings.Format.IniFormat).allKeys())} keys, language {w.language}', flush=True)
from tone_relay.workspace import TOOLS  # noqa: E402

for name, _, _ in TOOLS:                    # every page of the rail, its folds shut and open
    w._rail_tool(name)
    turn()
    page = w.pages.currentWidget()
    print(f'  page {name}: {w.pages.currentIndex()} visible {w.editor_panel.isVisible()}', flush=True)
    for fold in page.findChildren(desktop.Fold):
        fold.set_expanded(not fold.header.isChecked())
    turn()
for name, fold in w.fine_folds.items():
    fold.set_expanded(name in ('light', 'detail'))
for action in (w.folder_action, w.filmstrip_action):
    action.trigger()
    turn()
w.settings.setValue('copy/groups', 'tone,colour,masks,crop,nonsense')
w.copy_action.trigger() if hasattr(w, 'copy_action') else None
if version == '3.3':
    from dataclasses import replace
    from tone_relay.imaging import LightMask
    w._open_fine('mask')
    w._change_photo('masks', optics=replace(w.current.optics, masks=(LightMask('linear', (.2, .2), (.7, .6), exposure=.5),)))
    w._sync_light_masks(0)
    turn()
    panel = w.mask_page.list_panel
    print(f'  the list floats: {panel.floating} at {panel.pos().toTuple()}, colour {w.mask_tint}, '
          f'categories open {[key for key, fold in w.mask_page.folds.items() if fold.header.isChecked()]}', flush=True)
    panel.set_floating(True)
    panel.move_to(panel.pos() + desktop.QPoint(-120, 90))
    panel.remember()
    w.mask_page.set_tint((64, 132, 255))
    for fold in w.mask_page.folds.values():
        fold.set_expanded(True)
    turn()
else:
    w._open_fine('mask')
    turn()
    print(f'  the fold 遮罩 of 3.2 open: {w.fine_folds["mask"].header.isChecked()}', flush=True)
w._select_language('en' if w.language != 'en' else 'zh-Hant')
turn(.2)
w.close()
wait(lambda: w.closed, 'the window closes')
w.settings.sync()
keys = QSettings(str(ini), QSettings.Format.IniFormat)
print(f'{version}: closed, {len(keys.allKeys())} keys; panel/*: {sorted(k for k in keys.allKeys() if k.startswith("panel/"))}')
print(f'  mask_page/*: { {k: keys.value(k) for k in keys.allKeys() if k.startswith("mask_page/")} }; workspace/*: '
      f'{ {k: str(keys.value(k))[:20] for k in keys.allKeys() if k.startswith("workspace/")} }')
print(f'{version}: {len(faults)} faults')
sys.stdout.flush()
os._exit(0)
