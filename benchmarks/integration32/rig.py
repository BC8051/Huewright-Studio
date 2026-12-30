"""The whole window of 3.2 with everything it asks answered, for the walks and looks beside this file.

`Rig(folder)` makes photos, opens the window and notes what a user would call a fault: an error in a slot, a thread or a
worker, a warning of Qt, an alert. Windows that wait for an answer (dialogs, menus, message boxes) are worked by `hands`, a
function that is called while one is open. No file window, no trash, no browser and no other program is really opened."""
import faulthandler
import json
import os
import signal
from pathlib import Path
import random
import shutil
import re
import subprocess
import sys
import threading
from time import monotonic, sleep
import traceback
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(os.environ.get('TR_TREE', ROOT))), str(ROOT / 'tests')]

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QFile, QObject, QSettings, Qt, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QDesktopServices  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QFileDialog, QMenu, QTabBar  # noqa: E402

from tone_relay import desktop, file_dialogs, i18n  # noqa: E402
from tone_relay.edit_state import EditSettings, encode_state  # noqa: E402

HARMLESS = ('keyToAscii', 'propagateSizeHints', 'This plugin does not support', 'QFont::setPointSize', 'libpng')


def app(styled=True):
    made = QApplication.instance() or desktop.Application(sys.argv[:1])
    made.setQuitOnLastWindowClosed(False)
    if styled:
        made.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
    return made


def person():
    return np.asarray(Image.open(ROOT / 'tone_relay/assets/demo_source.jpg').convert('RGB'))


def outdoors(seed, size=(420, 640)):
    """A sky above a ground with a figure, different for each seed."""
    rng = np.random.default_rng(seed)
    h, w = size
    ys, xs = np.mgrid[:h, :w].astype(np.float32)
    out = np.where((ys < h * .55)[..., None], rng.uniform((150, 180, 200), (220, 235, 255)), rng.uniform((30, 40, 10), (110, 100, 60)))
    out = out + 14 * np.sin(xs / rng.uniform(5, 30))[..., None] + rng.normal(0, 4, (h, w, 1))
    cv2.circle(out, (int(rng.uniform(.3, .7) * w), int(h * .55)), int(h * .2), [float(v) for v in rng.uniform(20, 200, 3)], -1)
    return np.clip(out, 0, 255).astype(np.uint8)


def photos(folder, raws=()):
    """A folder as a user has one: a person, two persons, series, landscapes, TIFFs, RAW files with their JPEG."""
    folder.mkdir(parents=True, exist_ok=True)
    one = person()
    save = lambda name, pixels, **more: Image.fromarray(pixels).save(folder / name, quality=93, **more)
    for number, level in enumerate((1., .97, 1.02)):            # (a series: similar photos)
        save(f'A_{number}.jpg', np.clip(one[:, 0 + 2 * number:500 + 2 * number].astype(np.float32) * level, 0, 255).astype(np.uint8))
    save('B_two.jpg', np.hstack((one[:, 40:440], (one[:, 440:40:-1] * .8).astype(np.uint8))))
    for number in range(3):
        save(f'C_{number}.jpg', outdoors(number))
    turned = Image.Exif()
    turned[0x0112] = 6
    save('D_turned.jpg', outdoors(11), exif=turned)
    import tifffile
    tifffile.imwrite(folder / 'E_16.tif', outdoors(20).astype(np.uint16) * 257, photometric='rgb')
    Image.fromarray(outdoors(21)).save(folder / 'E_8.tif')
    Image.fromarray(cv2.resize(outdoors(22), (3, 2))).save(folder / 'F_tiny.png')
    (folder / 'G_broken.jpg').write_bytes(b'\xff\xd8\xff\xe0 no picture')
    for raw in raws:
        shutil.copyfile(raw, folder / f'R_{Path(raw).name}')        # (no link: the window finds the file itself and writes beside it)


class Rig:
    def __init__(self, top, *, language='zh-Hant', size=(1380, 865), styled=True, seed=0, folder='photos'):
        self.app = app(styled)
        self.top, self.folder, self.faults, self.said = Path(top), Path(top) / folder, [], []
        self.where = ''
        self.random = random.Random(seed)
        self.hands, self.answering = None, []
        self.files = {'open': [], 'folder': [str(self.top)], 'save': []}
        self._stand_ins()
        self.settings = lambda: QSettings(str(self.top / 'p.ini'), QSettings.Format.IniFormat)
        QTimer.singleShot(0, self._answer)
        first = self.settings()
        if first.value('ui_language') is None:
            first.setValue('ui_language', language)
            first.sync()
        self.w = None
        self.size = size

    # ---- what is outside of the program ----
    def note(self, kind, text):
        self.faults.append((self.where, kind, text))
        print(f'FAULT [{self.where}] {kind}: {text}', flush=True)

    def _stand_ins(self):
        def hook(kind, error, trace):
            self.note('exception', ''.join(traceback.format_exception(kind, error, trace))[-3000:])
        sys.excepthook = hook
        faulthandler.register(signal.SIGUSR1, all_threads=True)
        threading.excepthook = lambda a: self.note('thread', ''.join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback))[-3000:])
        sys.unraisablehook = lambda a: self.note('unraisable', f'{a.err_msg} {a.object!r} {"".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback))[-2000:]}')

        def told(_kind, _context, text):
            if not any(part in text for part in HARMLESS):
                self.note('qt', text)
        qInstallMessageHandler(told)
        pick = lambda kind, many=False: (lambda *_, **__: self._pick(kind, many))
        for module in (QFileDialog, file_dialogs):
            for name, kind, many in (('getOpenFileNames', 'open', True), ('getOpenFileName', 'open', False), ('getSaveFileName', 'save', False)):
                setattr(module, name, pick(kind, many))
            module.getExistingDirectory = lambda *_, **__: self._pick('folder', None)
        for module in list(sys.modules.values()):       # (`from .file_dialogs import getOpenFileName`)
            if getattr(module, '__name__', '').startswith('tone_relay.') and module is not file_dialogs and hasattr(module, 'getOpenFileName'):
                module.getOpenFileName = pick('open')
        QDesktopServices.openUrl = staticmethod(lambda url: self.said.append(('url', url.toString())) or True)
        trash = self.top / 'trash'
        trash.mkdir(parents=True, exist_ok=True)

        def to_trash(path):
            path = Path(path)
            if not os.path.lexists(path):
                return False
            os.replace(path, trash / f'{len(os.listdir(trash))}-{path.name}')
            return True
        QFile.moveToTrash = staticmethod(to_trash)

    def _pick(self, kind, many):
        found = self.files[kind]
        name = self.random.choice(found) if found and self.random.random() < .8 else ''
        return ([name] if name else [], '') if many else name if many is None else (name, '')

    def stand_in_photoshop(self, mode='swap'):
        import test_photoshop32 as trips
        from tone_relay import photoshop, photoshop_window
        editor = self.top / 'editor.py'
        editor.write_text(trips.EDITOR, encoding='utf-8')
        photoshop.find = lambda *_, **__: Path('/x/Adobe Photoshop 2026.app')
        self.trips, self.mode = [], mode
        photoshop.launch = lambda program, files: self.trips.append(subprocess.Popen([sys.executable, str(editor), self.mode, *map(str, files)], stdout=subprocess.DEVNULL))
        first = self.settings()
        first.setValue(photoshop_window.TOLD, True)
        first.sync()

    def known_sky(self):
        """The scene model is not here: what is pale and lies above is the sky."""
        from tone_relay import scene, sky
        from tone_relay.imaging import resize_photo

        def look(image, known=None, progress=None):
            small = resize_photo(image, sky.WORK)
            light = small.astype(np.float32).mean(2) / 65535
            share = ((light > .5) & (np.arange(small.shape[0])[:, None] < small.shape[0] * .58)).astype(np.float32)
            return sky.Area(small, cv2.GaussianBlur(share, (0, 0), 2.))
        sky.look = look
        scene.model_file = lambda: Path(__file__)

    # ---- the window ----
    def open(self, browse=True):
        self.w = desktop.MainWindow(settings=self.settings(), data_dir=str(self.top / 'data'))
        self.w.resize(*self.size)
        if hasattr(self.w, 'photoshop_watch'):
            self.w.photoshop_watch.pause = .05
        alert = self.w._alert
        self.w._alert = lambda title, error: (self.said.append(('alert', title, error)), alert(title, error))[1]
        self.w.show()
        if browse:
            self.browse()
        return self.w

    def browse(self):
        self.w.browse_folder(self.folder, root=True)
        self.wait(lambda: self.w.folder == self.folder.resolve(), 'folder')

    def _answer(self):
        QTimer.singleShot(25, self._answer)         # (a timer of its own for each time: one does not come again inside of itself)
        front = QApplication.activePopupWidget() or QApplication.activeModalWidget()
        if front is None or any(front is one for one in self.answering):      # (an answer may open the next question)
            return
        self.answering.append(front)
        try:
            (self.hands or self.put_away)(front)
        finally:
            self.answering.pop()

    @staticmethod
    def put_away(front):
        front.close() if isinstance(front, QMenu) else front.reject() if hasattr(front, 'reject') else front.close()

    def turn(self, seconds=0.):
        end = monotonic() + seconds
        while True:
            self._events()
            if monotonic() >= end:
                return
            sleep(.002)

    def _events(self):
        self.app.processEvents()
        if not self.answering and QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None:
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)     # (`processEvents` leaves out what `deleteLater` put off; the program's loop does it)

    def wait(self, ready, what, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self._events()
            if ready():
                return True
            sleep(.003)
        self.note('waited', f'{what}: {self.busy()}')
        return False

    def busy(self):
        w = self.w
        found = {name: getattr(w, name) for name in ('pending_saves', 'pending_marks', 'save_jobs', 'sidecar_waiting', 'sidecar_busy', 'loading',
                                                     'detecting', 'matching', 'preview_running', 'live_running', 'drag_edit', 'export_job', 'batch_job', 'reference_loading', 'repairs')
                 if hasattr(w, name)}
        found = {name: value if isinstance(value, (bool, int)) else len(value) if hasattr(value, '__len__') else True for name, value in found.items() if value}
        found.update({name: 'timer' for name in ('preview_timer', 'live_timer', 'save_timer', 'edit_filter_timer', 'detail_timer') if getattr(w, name).isActive()})
        if not w.gallery_open and w.current is not None and w.current.photo is not None and w.last_preview != w.preview_revision and w.current not in w.load_failed:
            found['preview'] = w.last_preview, w.preview_revision
        if w.jobs:
            found['jobs'] = w._activity()
        return found

    def quiet(self, seconds=180, jobs=True):
        def ready():
            found = self.busy()
            if not jobs:
                found.pop('jobs', None)
            return not found and QApplication.activeModalWidget() is None
        return self.wait(ready, 'quiet', seconds) and (self.turn(.03) or (ready() or self.wait(ready, 'quiet', seconds)))

    def records(self):
        """What is to be kept of every photo the window knows."""
        return {str(path.relative_to(self.top) if path.is_relative_to(self.top) else path): (json.loads(zlib.decompress(encode_state(EditSettings.from_edit(shot)))), shot.catalog_mark)
                for path, shot in self.w.photo_index.items() if not shot.gone}

    def shut(self, seconds=90):
        w = self.w
        w.close()
        end = monotonic() + seconds
        while not w.closed and monotonic() < end:
            self.turn(.01)
        if not w.closed:
            self.note('close', f'the window does not close: {self.busy()}')
        w.deleteLater()
        self.turn(.05)
        self.w = None


def spoken(root):
    """(where, text) of everything that can be read in a window: also what is hidden now, tips, entries of lists and menus."""
    for one in (root, *root.findChildren(QObject)):
        name = f'{type(one).__name__} {one.objectName()}'.strip()
        for what in ('text', 'toolTip', 'accessibleName', 'placeholderText', 'title', 'windowTitle', 'suffix', 'prefix', 'specialValueText', 'format', 'informativeText', 'detailedText', 'statusTip'):
            get = getattr(one, what, None)
            if callable(get) and not (what == 'windowTitle' and not one.isWindow()):
                try:
                    said = get()
                except TypeError:
                    continue
                if isinstance(said, str) and said:
                    yield f'{name}.{what}', said
        if isinstance(one, (QComboBox, QTabBar)):
            for index in range(one.count()):
                yield f'{name}[{index}]', one.itemText(index) if isinstance(one, QComboBox) else one.tabText(index)
        elif isinstance(one, QAbstractItemView) and one.model() is not None:
            model = one.model()
            try:
                columns = min(model.columnCount(), 8)
            except TypeError:                       # (private in a model of one column)
                columns = 1
            for row in range(min(model.rowCount(), 80)):
                for column in range(columns):
                    for role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
                        said = model.index(row, column).data(role)
                        if isinstance(said, str):
                            yield f'{name}({column})', said
            for column in range(columns):
                said = model.headerData(column, Qt.Orientation.Horizontal)
                if isinstance(said, str):
                    yield f'{name} header', said


USERS = re.compile('（F\\d）|修圖前／修圖後|修图前／修图后|旅行|初音|編輯|编辑|拷貝|繁體中文|简体中文|夕陽|副本|快照甲|修图|修圖|[\\w ]*\\.(?:tif|jpg|png|RAF|CR2|ORF|xmp)')
_catalog = {}


def foreign(text, language):
    """What in a text is not in the language of the interface: Chinese in English, a traditional letter in Simplified Chinese."""
    rest = USERS.sub('', text)
    if language == 'en':
        return ''.join(letter for letter in rest if '\u3400' <= letter <= '\u9fff' or letter in '，。、「」：；（）？！')
    if language == 'zh-Hans':
        if not _catalog:
            table = i18n._catalog()['zh-Hans']
            _catalog['only'] = {letter for letter in set(''.join(table)) - set(''.join(table.values())) if '\u3400' <= letter <= '\u9fff'}
        return ''.join(letter for letter in rest if letter in _catalog['only'])
    return ''


def language(code):
    i18n.set_language(code)
