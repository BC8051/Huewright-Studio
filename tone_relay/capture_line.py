"""The two lines under the histogram: how the photo was taken (3.2, owner 2026-12-30).

    ISO 125      18 mm      f/4      1/160 s
    FUJIFILM X-T5 · XF18mmF2 R             +0.33 EV

What the file says (`capture_info`), whatever the edit does. A value the file lacks is '—'; a photo without any of the
four says 沒有拍攝參數. The lens of a camera whose lens does not come off is not missed. When the second line is too
long the names are cut, never the exposure bias, and the whole of it is the tip. Where the four do not fit beside each
other (letters far wider than those of the usual fonts) they get smaller, all four alike, and below 9 pixels they are
cut and stand whole in the tip: they never lie over one another. No font is named or reckoned with here. Qt measures the
letters it draws, and a line of digits can be higher or lower than a line of Chinese in the "same" font.

The interface thread never reads a file here. `CaptureReader` has one thread, and that one has one wish: the photo on
screen now. A newer one takes the place of the last, so going through a folder with the arrow keys leaves no queue. With
each photo its neighbours are read too, so the next one is known before it is asked for; for a photo that is not, the
lines stay empty for the moment, for the numbers of the last photo would be wrong ones.
"""
from threading import Lock, Thread

from PySide6.QtCore import QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontInfo, QFontMetrics
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget
from shiboken6 import isValid

from . import capture_info
from .i18n import tr
from .photo_copies import file_of

MISSING, SEPARATOR = '—', ' · '
NOTHING = '沒有拍攝參數'
NEIGHBOURS = 1, -1, 2           # read ahead, seen from the photo on screen
CLOSEST = 6                     # pixels between two values, at least
SMALLEST = 9                    # pixels: the letters of the four values, where they have to get smaller to fit
DIGITS = 'ISO 0123456789 mm f/1 s —'        # what a value is made of: the height of the first line, whatever it shows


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
        self.empty = False                  # it is known, and has none of the four
        self.setObjectName('CaptureLine')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cells = tuple(self._label('', Qt.AlignmentFlag.AlignCenter) for _ in range(4))
        self.sample = self._label('', Qt.AlignmentFlag.AlignCenter)         # never shown: the values' font as the style has it
        self.sample.hide()
        self.values, self.whole, self.high = ('',) * 4, '', None            # the four, the second line; the heights of both
        self.letters = None                                                 # pixels: the size of the four, where it is not the usual one
        self.nothing = self._label('Muted', Qt.AlignmentFlag.AlignCenter)
        self.names = self._label('Meta', Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.bias = self._label('Meta', Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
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
    def said(self):
        """((the four values, or the message), (camera and lens, exposure bias)): the whole texts, also where they are cut."""
        return (tr(NOTHING),) if self.empty else self.values, (self.whole, self.bias.text())

    def _fill(self):
        info = self.info
        shown = ('',) * 4 if info is None else values(info)
        self.empty = info is not None and set(shown) == {MISSING}
        self.values = ('',) * 4 if self.empty else shown
        self.whole = '' if info is None else names(info)
        self.nothing.setVisible(self.empty)
        self.bias.setText('' if info is None else capture_info.bias_text(info.bias))
        self._place()

    def retranslate(self):
        """After the language was changed."""
        self._place()

    def _fit(self, room):
        """(the size of the letters, None for the usual one; the texts; their widths) with which the four values and the gaps
        between them take no more than `room` pixels."""
        self.sample.ensurePolished()
        font, room = QFont(self.sample.font()), max(0, room - 3 * CLOSEST)
        usual = pixels(font)
        for size in range(usual, min(usual, SMALLEST) - 1, -1):
            if size != usual:
                font.setPixelSize(size)
            metrics = QFontMetrics(font)
            wide = [_width(metrics, text) for text in self.values]
            if sum(wide) <= room:
                return None if size == usual else size, self.values, wide
        # Too wide even so: the short ones stay whole, the longest are cut to what is left.
        for left, index in zip(range(4, 0, -1), sorted(range(4), key=wide.__getitem__)):
            wide[index] = min(wide[index], room // left)
            room -= wide[index]
        cut = tuple(_cut(metrics, text, share) for text, share in zip(self.values, wide))
        return None if size == usual else size, cut, wide

    def _place(self):
        """Every value in the middle of its quarter, so that the numbers stand still from photo to photo; when one is
        wider than that (ISO 102400 in a narrow panel), the same gap between all of them."""
        width, (high, low) = self.width(), self._heights()
        size, texts, wide = self._fit(width)
        if size != self.letters:
            self.letters = size
            for cell in self.cells:                     # (the style of the program sets their size: only a style is stronger)
                cell.setStyleSheet('' if size is None else f'font-size: {size}px;')
        if max(wide) + CLOSEST <= width / 4:
            edges = [round(index * width / 4) for index in range(5)]
            places = [(left, right - left) for left, right in zip(edges, edges[1:])]
        else:
            gap, places, at = max(0., (width - sum(wide)) / 3), [], 0.
            for share in wide:
                places.append((int(at), share))
                at += share + gap
        for cell, text, whole, (left, share) in zip(self.cells, texts, self.values, places):
            cell.setText(text)
            cell.setToolTip(whole if text != whole else '')
            cell.setGeometry(left, 0, share, high)
        message = tr(NOTHING)
        cut = _cut(self.nothing.fontMetrics(), message, width)
        self.nothing.setText(cut)
        self.nothing.setToolTip(message if cut != message else '')
        self.nothing.setGeometry(0, 0, width, high)
        beside = min(width, self.bias.sizeHint().width()) if self.bias.text() else 0
        room = max(0, width - (beside + 2 * CLOSEST if beside else 0))
        cut = _cut(self.names.fontMetrics(), self.whole, room)
        self.names.setText(cut)
        self.names.setToolTip(self.whole.replace('<', '‹') if cut != self.whole else '')    # (a tip takes tags for its own)
        self.names.setGeometry(0, high, room, low)
        self.bias.setGeometry(width - beside, high, beside, low)
        first, second = self.said()
        self.setAccessibleName(', '.join(filter(None, (*first, *second))))
        if (high, low) != self.high:                    # (another font, another language: the layout has the former height)
            self.high = high, low
            self.updateGeometry()

    def _heights(self):
        """Of the two lines, with the letters that are drawn: those of the values and those of the message, whichever is there,
        so that the line keeps its height from photo to photo."""
        for control in (self.sample, self.nothing, self.names, self.bias):
            control.ensurePolished()
        first = max(_height(self.sample.fontMetrics(), DIGITS), _height(self.nothing.fontMetrics(), tr(NOTHING)),
                    *(_height(self.sample.fontMetrics(), text) for text in self.values))
        second = max(_height(control.fontMetrics(), text) for control, text in ((self.names, self.whole), (self.bias, self.bias.text())))
        return first + 2, second + 3

    def sizeHint(self):
        return QSize(200, sum(self._heights()))

    minimumSizeHint = sizeHint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def showEvent(self, event):
        super().showEvent(event)
        self._place()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange) and hasattr(self, 'reader'):
            self._place()

    def event(self, event):
        done = super().event(event)
        if event.type() == event.Type.LayoutRequest:    # (a label has another size: its font came after the widget's own)
            self._place()
        return done


def pixels(font):
    """How large the letters are. Where there is no font at all (the test hosts with Windows) Qt draws boxes and says -1 for them."""
    size = QFontInfo(font).pixelSize()
    return size if size > 0 else font.pixelSize()


AS_A_LABEL = QRect(0, 0, 2000, 2000)        # what QLabel measures its text in (qlabel.cpp, sizeForWidth): the same rounding


def _width(metrics, text):
    return metrics.boundingRect(AS_A_LABEL, Qt.AlignmentFlag.AlignCenter, text).width() if text else 0


def _cut(metrics, text, room):
    """The text, or as much of it as is drawn in `room` pixels (a label may take a pixel more than Qt cuts for)."""
    cut, limit = text, room
    while _width(metrics, cut) > room:
        if limit <= 0:
            return ''
        cut, limit = metrics.elidedText(text, Qt.TextElideMode.ElideRight, limit), limit - 1
    return cut


def _height(metrics, text):
    """Of a line with this text, as a label measures it: the fonts it takes the letters from differ in height."""
    return max(metrics.height(), metrics.boundingRect(AS_A_LABEL, Qt.AlignmentFlag.AlignCenter, text).height())
