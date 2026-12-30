"""The two lines under the histogram: how the photo was taken (3.2, owner 2026-12-30).

    ISO 125      18 mm      f/4      1/160 s
    FUJIFILM X-T5 · XF18mmF2 R             +0.33 EV

What the file says (`capture_info`), whatever the edit does. A value the file lacks is '—'; a photo without any of the
four says 沒有拍攝參數. The lens of a camera whose lens does not come off is not missed. When the second line is too
long the names are cut, never the exposure bias, and the whole of it is the tip.

The interface thread never reads a file here. `CaptureReader` has one thread, and that one has one wish: the photo on
screen now. A newer one takes the place of the last, so going through a folder with the arrow keys leaves no queue. With
each photo its neighbours are read too, so the next one is known before it is asked for; for a photo that is not, the
lines stay empty for the moment, for the numbers of the last photo would be wrong ones.
"""
from threading import Lock, Thread

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget
from shiboken6 import isValid

from . import capture_info
from .i18n import set_text
from .photo_copies import file_of

MISSING, SEPARATOR = '—', ' · '
NOTHING = '沒有拍攝參數'
NEIGHBOURS = 1, -1, 2           # read ahead, seen from the photo on screen
CLOSEST = 6                     # pixels between two values, at least


class CaptureReader(QObject):
    """Reads one photo at a time on a thread of its own, the newest wish only, and says what it found on the interface
    thread. The thread ends when there is nothing to read; it is a daemon, so a drive that does not answer holds up
    neither the window nor the end of the program."""
    arrived = Signal(object, object)        # the path, its `CaptureInfo`

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lock = Lock()
        self.wish = None                    # (path, the paths beside it)
        self.running = False

    def ask(self, path, beside=()):
        with self.lock:
            self.wish = path, tuple(beside)
            if self.running:
                return
            self.running = True
        Thread(target=self._run, name='capture-info', daemon=True).start()

    def forget(self):
        with self.lock:
            self.wish = None

    def _run(self):
        while True:
            with self.lock:
                if self.wish is None:
                    self.running = False
                    return
                (path, beside), self.wish = self.wish, None
            self._say(path, capture_info.cached(path))
            for other in beside:
                if self.wish is not None:   # (another photo is wanted: its own neighbours will do)
                    break
                capture_info.cached(other)

    def _say(self, path, info):
        try:
            if isValid(self):
                self.arrived.emit(path, info)
        except RuntimeError:                # the window went away in between
            if isValid(self):
                raise


def values(info):
    """The four texts of the first line."""
    return tuple(text or MISSING for text in (
        capture_info.iso_text(info.iso), capture_info.focal_text(info.focal), capture_info.aperture_text(info.aperture),
        capture_info.shutter_text(info.shutter)))


def names(info):
    """Camera and lens in one text. A lens that comes off and is not named is missing; another is not."""
    lens = info.lens or (MISSING if info.camera and info.fixed_lens is False else None)
    return SEPARATOR.join(filter(None, (info.camera, lens)))


class CaptureLine(QWidget):
    """The widget under the histogram. `show_row(photos, row)` is all the window calls."""
    changed = Signal()                      # another photo, or its numbers have come

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = None
        self.info = None                    # of `path`; None while it is not known
        self.setObjectName('CaptureLine')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cells = tuple(self._label('', Qt.AlignmentFlag.AlignCenter) for _ in range(4))
        self.nothing = self._label('Muted', Qt.AlignmentFlag.AlignCenter)
        self.names = self._label('Meta', Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.bias = self._label('Meta', Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        set_text(self.nothing, NOTHING)
        self.reader = CaptureReader(self)
        self.reader.arrived.connect(self._arrived)
        self._fill()

    def _label(self, name, alignment):
        made = QLabel(self)
        made.setObjectName(name)
        made.setAlignment(alignment)
        made.setTextFormat(Qt.TextFormat.PlainText)         # (a lens may be called anything)
        return made

    # ---- which photo ----
    def show_row(self, photos, row):
        """Show the photo in this row of the list; a row outside of it shows nothing."""
        inside = lambda index: 0 <= index < len(photos)
        if not inside(row):
            self.show_photo(None)
            return
        # (a virtual copy was taken as its photo was: photo_copies.py)
        self.show_photo(file_of(photos[row].path), [file_of(photos[row + step].path) for step in NEIGHBOURS if inside(row + step)])

    def show_photo(self, path, beside=()):
        self.path = path
        self.info = None if path is None else capture_info.remembered(path)
        if path is None:
            self.reader.forget()
        else:
            self.reader.ask(path, beside)   # (also when it is known: the file may have been replaced)
        self._fill()
        self.changed.emit()

    def _arrived(self, path, info):
        if path != self.path or info == self.info:
            return
        self.info = info
        self._fill()
        self.changed.emit()

    # ---- what is shown ----
    def _fill(self):
        info = self.info
        shown = ('',) * 4 if info is None else values(info)
        empty = info is not None and set(shown) == {MISSING}
        for cell, text in zip(self.cells, shown):
            cell.setText('' if empty else text)
        self.nothing.setVisible(empty)
        self.bias.setText('' if info is None else capture_info.bias_text(info.bias))
        self._place()

    def retranslate(self):
        """After `i18n.localize` has put its one message into another language."""
        self._place()

    def _place(self):
        """Every value in the middle of its quarter, so that the numbers stand still from photo to photo; when one is
        wider than that (ISO 102400 in a narrow panel), the same gap between all of them."""
        width, high, low = self.width(), *self._heights()
        wide = [cell.sizeHint().width() for cell in self.cells]
        if max(wide) + CLOSEST <= width / 4:
            places = [(round(index * width / 4), round(width / 4)) for index in range(4)]
        else:
            gap, places, at = (width - sum(wide)) / 3, [], 0.
            for size in wide:
                places.append((round(at), size))
                at += size + gap
        for cell, (left, size) in zip(self.cells, places):
            cell.setGeometry(left, 0, size, high)
        self.nothing.setGeometry(0, 0, width, high)
        beside = self.bias.sizeHint().width() if self.bias.text() else 0
        room = max(0, width - (beside + 2 * CLOSEST if beside else 0))
        whole = '' if self.info is None else names(self.info)
        cut = self.names.fontMetrics().elidedText(whole, Qt.TextElideMode.ElideRight, room)
        self.names.setText(cut)
        self.names.setToolTip(whole.replace('<', '‹') if cut != whole else '')      # (a tip takes tags for its own)
        self.names.setGeometry(0, high, room, low)
        self.bias.setGeometry(width - beside, high, beside, low)
        said = [self.nothing.text()] if self.nothing.isVisibleTo(self) else [cell.text() for cell in self.cells]
        self.setAccessibleName(', '.join(filter(None, (*said, whole, self.bias.text()))))

    def _heights(self):
        return self.nothing.sizeHint().height() + 2, self.names.fontMetrics().height() + 3

    def sizeHint(self):
        return QSize(200, sum(self._heights()))

    minimumSizeHint = sizeHint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange) and hasattr(self, 'reader'):
            self._place()
