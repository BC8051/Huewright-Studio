"""3.3: R G B under the pointer (owner 2027-01-02, as Lightroom desktop).

While the pointer is over the photo, the line under the histogram shows the red, green and blue (0 to 255) of the
point under it instead of how the photo was taken; when the pointer leaves, that comes back.

The values are of the picture as it is shown: the developed frame with the edits (`window.preview_pixels`, the
pixels of the settled preview that are in memory anyway), or the photo as opened where the canvas shows that
(原圖, and the left part of 比較). Where the pointer is in the frame is asked of the canvas (`Canvas.image_point`),
which knows zoom, moving, crop and geometry. Nothing is rendered and no file is read.

`Watch` listens to the canvas by an event filter (no change to the canvas); `show_on(host)` puts a `Readout` over
the first row of a widget such as `CaptureLine`. Another place that shows the line (the mask page) calls
`window.pointer_rgb.show_on(its_line)` once.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt, Signal
from PySide6.QtWidgets import QLabel


def text(rgb):
    return 'R {}    G {}    B {}'.format(*rgb)


class Readout(QLabel):
    """Covers the first row of `host` while there is a value to show."""

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setObjectName('PointerRGB')
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAutoFillBackground(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName('R G B')
        self.hide()
        host.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.host and event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest) and not self.isHidden():
            self._place()
        return False

    def _place(self):
        host = self.host
        try:
            height = min(host.height(), host._heights()[0]) or host.height()       # (CaptureLine: its row of four)
        except (AttributeError, IndexError, TypeError):
            height = host.height()
        self.setGeometry(QRect(0, 0, host.width(), height))

    def set_value(self, rgb):
        if rgb is None:
            self.hide()
            return
        self.setText(text(rgb))
        if self.isHidden():
            self._place()
            self.show()
            self.raise_()


class Watch(QObject):
    changed = Signal(object)                # (r, g, b) of the point under the pointer, or None

    def __init__(self, window, canvas):
        super().__init__(window)
        self.window, self.canvas = window, canvas
        self.position = None                # of the pointer in the canvas, while it is over it
        self.value = None
        self.readouts = []
        canvas.installEventFilter(self)

    def show_on(self, host):
        readout = Readout(host)
        self.readouts.append(readout)
        self.changed.connect(readout.set_value)
        readout.set_value(self.value)
        return readout

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.MouseMove:
            self.position = event.position()
            self._tell()
        elif kind in (QEvent.Type.Leave, QEvent.Type.Hide):
            self.position = None
            self._tell()
        elif kind == QEvent.Type.Paint and self.position is not None:
            self._tell()                    # the picture under a pointer that rests has changed (an edit, a zoom by key)
        return False

    def _tell(self):
        value = self.at(self.position)
        if value != self.value:
            self.value = value
            self.changed.emit(value)

    def at(self, position):
        """(r, g, b), 0 to 255, of what the canvas shows at a position in it; None where it shows no photo."""
        window, canvas = self.window, self.canvas
        shot = getattr(window, 'current', None)
        if position is None or shot is None or shot.photo is None or canvas.before.isNull():
            return None
        point = canvas.image_point(position)
        if point is None:
            return None
        original = canvas.mode == 'before' or canvas.pick_color
        if canvas.mode == 'split' and not canvas.pick_color:
            box = canvas.photo_rect()
            original = canvas.virtual_pos(position).x() < box.x() + box.width() * canvas.split
        edited = window.preview_pixels
        pixels = shot.photo.image if original or edited is None else edited
        height, width = pixels.shape[:2]
        pixel = pixels[min(height - 1, int(point[1] * height)), min(width - 1, int(point[0] * width))]
        scale = 257 if pixels.dtype.itemsize == 2 else 1
        return tuple(int(round(float(value) / scale)) for value in pixel[:3])
