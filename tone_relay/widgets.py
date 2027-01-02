"""Qt desktop controls and an interactive original/edited photo view."""
from dataclasses import dataclass
import logging
import math

import cv2
import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal, QSignalBlocker
from PySide6.QtGui import (QAction, QColor, QColorSpace, QCursor, QIcon, QImage, QKeySequence, QMouseEvent, QPainter, QPen,
                           QPixmap, QPolygonF, QTransform, QWheelEvent)
from PySide6.QtWidgets import (QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox,
                               QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QScrollBar, QSizePolicy, QSlider,
                               QVBoxLayout, QWidget)

from . import color_native, touchpad
from .buffers import owned_rgb16
from .geometry import Geometry, drag_crop, unit_matrix
from .i18n import tr

ACCENT = '#e7b678'

STYLE = '''
QWidget { background: #191b1d; color: #f3efe9; font-size: 13px; }
QWidget#Shell, QFrame#Top, QFrame#Side, QFrame#Footer { background: #1e2022; }
QFrame#Top { border-bottom: 1px solid #303336; }
QFrame#Side { border: 1px solid #303336; }
QFrame#Footer { border-top: 1px solid #303336; }
QWidget#Pane, QFrame#Stage { background: #101113; }
QLabel { background: transparent; }
QLabel#Brand { font-size: 23px; font-weight: 680; }
QLabel#Heading { font-size: 19px; font-weight: 650; }
QLabel#Section { font-size: 13px; font-weight: 700; color: #edcdab; }
QLabel#Muted, QLabel#Meta { color: #aeb1b2; }
QLabel#Meta { font-size: 11px; }
QLabel#EmptyTitle { font-size: 24px; font-weight: 650; }
QLabel#Chip { background: #302b25; color: #f4cf9e; border: 1px solid #564635;
              border-radius: 5px; padding: 3px 8px; font-size: 11px; }
QPushButton { background: #282b2e; color: #f3efe9; border: 1px solid #3c4044;
              border-radius: 6px; padding: 7px 12px; min-height: 16px; }
QPushButton:hover { background: #34383b; border-color: #6a6258; }
QPushButton:pressed, QPushButton:checked { background: #41372b; border-color: #806748; color: #f5cf9e; }
QPushButton:disabled { color: #7c7e80; background: #252729; border-color: #303336; }
QPushButton#Primary { background: #e7b678; border-color: #e7b678; color: #221b14; font-weight: 700; }
QPushButton#Primary:hover { background: #f2c995; }
QPushButton#Primary:disabled { color: #9a8e7d; background: #332f2b; border-color: #4c443b; }
QPushButton#Tab { border: 1px solid transparent; background: transparent; color: #b8b9b9;
                  padding: 9px 13px; font-weight: 600; }
QPushButton#Tab:hover { color: #fff7ed; background: #2d2d2c; }
QPushButton#Tab:checked { background: #372e25; color: #f0c895; border-color: #554435; }
QPushButton#Quiet { background: transparent; color: #b9bbb9; border-color: transparent; }
QPushButton#Quiet:hover { background: #303133; color: #f3efe9; }
QTabBar#FineTabs::tab { background: #232527; color: #b9bdbd; padding: 7px 8px;
                     border-bottom: 1px solid #393d41; }
QTabBar#FineTabs::tab:selected { color: #f0c895; background: #372e25;
                              border-bottom: 2px solid #e7b678; }
QTabBar#ColorTools::tab { background: #252b2e; color: #b9bdbd; padding: 6px 7px;
                        border: 1px solid #343b3f; }
QTabBar#ColorTools::tab:selected { color: #f4cd9f; background: #3b3228;
                                 border-color: #846448; }
QComboBox, QDoubleSpinBox, QLineEdit { background: #24272a; border: 1px solid #393d42;
              border-radius: 5px; padding: 5px 8px; selection-background-color: #80603d; }
QComboBox::drop-down { width: 23px; border: 0; }
QComboBox QAbstractItemView { background: #25282a; color: #f3efe9; selection-background-color: #5d4733; }
QDoubleSpinBox { padding: 3px 5px; font-size: 11px; }
QSlider::groove:horizontal { background: #3a3d40; height: 4px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #896b4b; border-radius: 2px; }
QSlider::handle:horizontal { background: #ebc392; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }
QSlider::handle:horizontal:hover { background: #ffe3b9; }
QScrollArea { border: 0; }
QScrollBar:vertical { width: 7px; background: transparent; }
QScrollBar::handle:vertical { background: #52545a; min-height: 24px; border-radius: 3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QListWidget { background: #191b1d; border: 1px solid #323539; border-radius: 6px; padding: 3px; }
QListWidget::item { padding: 7px 6px; border-radius: 4px; }
QListWidget::item:selected { background: #42372b; color: #f5cc9c; }
QMenuBar, QMenu { background: #242628; color: #ede9e4; }
QMenu::item:selected, QMenuBar::item:selected { background: #514131; }
QMenu::item:disabled { color: #7c7e80; }
QProgressBar { background: #24272a; border: 0; border-radius: 2px; height: 4px; text-align: center; }
QProgressBar::chunk { background: #dfaa70; border-radius: 2px; }
QToolTip { background: #2e3033; color: #f1ebe3; border: 1px solid #55565a; }
'''

def menu_action(menu, title, run):
    """A new entry of `menu` that can stand in other menus as well, such as the one of a right click.

    `menu.addAction(title, run)` gives PySide an action that goes, for Python, with any menu it was chosen in: after the first
    choice in a menu for one right click every use of it here was an error ("Internal C++ object already deleted"), and with it
    every change of the photo or of the selection."""
    action = QAction(title, (menu.parentWidget() or menu).window())
    action.triggered.connect(lambda _=False: run())
    menu.addAction(action)
    return action


def label(text='', role='', wrap=False):
    widget = QLabel(text)
    widget.setWordWrap(wrap)
    if role:
        widget.setObjectName(role)
    return widget


class RowLabel(QLabel):
    """A line whose row keeps its height whatever is written there. Chinese text comes from another font than Latin and is 3 px
    higher: a row with a file name or a processor's name only got lower, and the photo above it was fitted anew."""
    def __init__(self, text='', role=''):
        super().__init__(text)
        if role:
            self.setObjectName(role)

    def _as_high(self, hint):
        margins = self.contentsMargins()
        line = self.fontMetrics().size(0, '照片').height() + margins.top() + margins.bottom() + 2 * self.margin()
        return hint.expandedTo(QSize(0, line))

    def sizeHint(self):
        return self._as_high(super().sizeHint())

    def minimumSizeHint(self):
        return self._as_high(super().minimumSizeHint())


def photo_pixmap(values, max_side=None):
    rgb = np.ascontiguousarray((values >> 8).astype(np.uint8))
    h, w = rgb.shape[:2]
    image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    pix = QPixmap.fromImage(image)
    if max_side and max(w, h) > max_side:
        scale = max_side / max(w, h)                    # (at least a pixel: Qt gives none for 5000 x 3)
        pix = pix.scaled(QSize(max(1, round(w * scale)), max(1, round(h * scale))),
                         Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return pix


THIN = 40       # a thumbnail's short side is at least this part of its long side


def thumbnail_icon(values, max_side=None):
    """A photo's icon for the strip and the grid. 3.0: a very flat or very narrow photo (5000 x 3) keeps a strip that
    can be seen. Its thumbnail was one pixel high, the strip scaled that to nothing (Qt: `QPainter::begin: Paint
    device returned engine == 0`) and the photo had no picture at all; now the short side is widened to a
    fortieth of the long one, which leaves at least a pixel in the smallest strip."""
    pix = photo_pixmap(values, max_side)
    w, h = pix.width(), pix.height()
    least = -(-max(w, h) // THIN)
    if 0 < min(w, h) < least:
        pix = pix.scaled(QSize(max(w, least), max(h, least)), Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    icon = QIcon(pix)
    icon.addPixmap(pix, QIcon.Mode.Selected)    # 3.2: the same picture (Qt dyes it blue for a selected photo otherwise)
    return icon


def photo_image(values):
    # Input may be a strided crop. Copy directly into a contiguous RGBX64
    # staging array and detach QImage before that staging array leaves scope.
    if (values.ndim != 3 or values.shape[2] != 3 or
            values.dtype != np.dtype(np.uint16) or min(values.shape[:2]) < 1):
        raise ValueError('Invalid RGB16 preview buffer.')
    h, w = values.shape[:2]
    image = QImage(w, h, QImage.Format.Format_RGBX64)
    if image.isNull():
        raise MemoryError("Could not allocate the preview image.")
    stride = image.bytesPerLine()
    rows = np.lib.stride_tricks.as_strided(np.frombuffer(image.bits(), np.uint16), (h, w, 4), (stride, 8, 2))
    if color_native.pack_rgbx(values, rows) is None:       # native core missing: the same pixels with NumPy
        rows[..., :3] = values
        rows[..., 3] = 65535
    del rows
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    return image

class WheelGuard(QObject):
    """The wheel over a slider, a number field or a drop-down list does not change its value: the event is
    handed to the panel, which scrolls as it does everywhere else. (Qt changes the value of
    whatever control the pointer happens to cross while a panel is scrolled; owner, 2026-12-23.) Scroll bars and
    an opened list keep the wheel. An application-wide filter, so every control of every panel and dialog is
    covered, also those added later."""

    passing = False                 # an event is being handed to the widget it belongs to

    def elsewhere(self, watched, event):
        """The widget the pointer is over when a wheel event comes to another one, else None. Qt holds on to the widget a scroll
        began on (a touchpad, a Magic Mouse, the smooth wheel of a mouse's own program): where the end of that scroll was never
        told, every later turn of the wheel went there, wherever the pointer was. The photo was enlarged while a panel was
        scrolled, or a panel scrolled over the photo (owner, 2027-01-02)."""
        if (self.passing or not isinstance(watched, QWidget) or isinstance(watched, QScrollBar) or not watched.isVisible()
                or QApplication.activePopupWidget() is not None):
            return None                     # (a scroll bar gets its panel's)
        if event.phase() not in (Qt.ScrollPhase.NoScrollPhase, Qt.ScrollPhase.ScrollBegin) and not getattr(watched, 'wheel_here', False):
            return None                     # (a panel that is being scrolled goes on while the pointer leaves it, as everywhere)
        window = watched.window()
        place = window.mapFromGlobal(event.globalPosition().toPoint())
        under = window.childAt(place) if window.rect().contains(place) else None
        if under is None or under is watched or watched.isAncestorOf(under) or under.isAncestorOf(watched):
            return None
        return under

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and (under := self.elsewhere(watched, event)) is not None:
            taken, self.passing = False, True
            while under is not None and not taken:          # (as Qt does: up the parents until one takes it)
                onward = QWheelEvent(QPointF(under.mapFromGlobal(event.globalPosition().toPoint())), event.globalPosition(),
                                     event.pixelDelta(), event.angleDelta(), event.buttons(), event.modifiers(), event.phase(),
                                     event.inverted(), event.source(), event.pointingDevice())
                QApplication.sendEvent(under, onward)
                taken, under = onward.isAccepted(), None if under.isWindow() else under.parentWidget()
            self.passing = False
            event.accept()
            return True
        if (event.type() == QEvent.Type.Wheel and isinstance(watched, (QAbstractSlider, QAbstractSpinBox, QComboBox))
                and not isinstance(watched, QScrollBar)):
            # The event goes to the scroll area the control sits in, as if the pointer were over the panel's
            # background. (Sent there directly: Qt hands an unaccepted wheel event up the parents only when it
            # comes from the window system, and a control may sit several widgets deep.)
            area = watched.parentWidget()
            while area is not None and not isinstance(area, QAbstractScrollArea):
                area = area.parentWidget()
            taken = False
            if area is not None:
                view = area.viewport()
                onward = QWheelEvent(QPointF(view.mapFromGlobal(event.globalPosition().toPoint())),
                                     event.globalPosition(), event.pixelDelta(), event.angleDelta(), event.buttons(),
                                     event.modifiers(), event.phase(), event.inverted(), event.source(),
                                     event.pointingDevice())
                QApplication.sendEvent(view, onward)
                taken = onward.isAccepted()
            event.setAccepted(taken)
            return True
        return False


def guard_wheel():
    """Install the wheel guard on the running application, once. Returns it (None without an application)."""
    app = QApplication.instance()
    if app is None:
        return None
    guard = app.property('tonerelay_wheel_guard')
    if guard is None:
        guard = WheelGuard(app)
        app.installEventFilter(guard)
        app.setProperty('tonerelay_wheel_guard', guard)
    return guard


def release_button(widget, button=Qt.MouseButton.LeftButton):
    """Tell a widget that the mouse button it is held with was let go (outside it: a drag ends where it was)."""
    outside = QPointF(-1, -1)
    QApplication.sendEvent(widget, QMouseEvent(
        QEvent.Type.MouseButtonRelease, outside, QPointF(widget.mapToGlobal(outside.toPoint())), button,
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def show_number(box, value):
    """The value in a number field, except over a number that is being typed there while the value is what it was:
    the window brings its controls up to date also when a job ends in the background (the next photo has loaded),
    and the digits typed so far were gone."""
    editor = box.lineEdit()
    if not (editor.hasFocus() and editor.isModified()) or abs(box.value() - value) > 1e-9:
        box.setValue(value)


class ResetSlider(QSlider):
    reset_requested = Signal()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setRepeatAction(QSlider.SliderAction.SliderNoAction)
            self.setSliderDown(False)
            self.reset_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


_columns = {}           # (font, style sheet) of the application -> the width of the value column with them


class Knob(QWidget):
    changed = Signal()
    # Every slider's value column has one width: tracks in one panel start and end at the same place. 3.2: it is what the
    # longest values need in the font of this system (58 px cut 「-4.00 EV」 where the letters are wider than Segoe UI's).
    VALUE_WIDTH = 58        # and never less than this
    LONGEST = '-4.00 EV', '15000 K', '-100.00'          # (tests/test_value_column32.py asks every slider there is)
    AROUND = 14             # border, padding and margins of the field (12), and a pixel of air on each side

    def __init__(self, name, minimum, maximum, default=0, divisor=1, suffix=''):
        super().__init__()
        self.divisor = divisor
        self.default = default
        self.name = name
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(7)
        title = label(name)
        title.setMinimumWidth(70)
        title.setMaximumWidth(116)
        title.setWordWrap(True)
        title.installEventFilter(self)      # (a double click on the name resets it too, as in Lightroom)
        self.slider = ResetSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setToolTip('雙擊滑桿恢復預設值')
        self.box = QDoubleSpinBox()
        self.box.setRange(minimum / divisor, maximum / divisor)
        self.box.setDecimals(max(0, round(math.log10(divisor))))
        self.box.setSingleStep(1 / divisor)
        self.box.setSuffix(suffix)
        self.box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.box.setKeyboardTracking(False)
        self.box.setFixedWidth(self.value_width())
        self.box.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.box.installEventFilter(self)
        self.box.lineEdit().installEventFilter(self)
        self.box.lineEdit().returnPressed.connect(self.slider.setFocus)     # (entered: the keys are the window's again)
        for widget in (self.slider, self.box):
            widget.setAccessibleName(name)
        layout.addWidget(title)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.box)
        self.set_value(default)
        self.slider.reset_requested.connect(lambda: self.slider.setValue(self.default))
        self.slider.valueChanged.connect(self._from_slider)
        self.box.valueChanged.connect(self._from_box)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.MouseButtonDblClick and isinstance(watched, QLabel) and self.isEnabled():
            self.slider.reset_requested.emit()
            return True
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        editor = self.box.lineEdit()
        if (editor.isModified() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)):
            # A number is being typed. Enter enters it and Esc gives it up, as in Lightroom: with the crop tool open
            # they finished or cancelled the crop, and a number given up with Esc was entered all the same later.
            if event.type() == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if event.key() == Qt.Key.Key_Escape:
                with QSignalBlocker(self.box):
                    self.box.setValue(self.box.value())
                self.slider.setFocus()
                return True
        if event.type() == QEvent.Type.ShortcutOverride:
            if ((event.matches(QKeySequence.StandardKey.Undo) and not editor.isUndoAvailable())
                    or (event.matches(QKeySequence.StandardKey.Redo) and not editor.isRedoAvailable())):
                # Forward the shortcut to the window when there's no text edit to revert.
                event.ignore()
                return True
        return super().eventFilter(watched, event)

    @classmethod
    def value_width(cls):
        app = QApplication.instance()
        key = app.font().key(), app.styleSheet()
        if key not in _columns:
            field = QDoubleSpinBox()
            field.ensurePolished()          # (the style sheet has the size of its letters)
            advance = field.fontMetrics().horizontalAdvance
            _columns[key] = max(cls.VALUE_WIDTH, cls.AROUND + max(map(advance, cls.LONGEST)))
        return _columns[key]

    def _from_slider(self, value):
        with QSignalBlocker(self.box):
            self.box.setValue(value / self.divisor)
        self.changed.emit()

    def _from_box(self, value):
        with QSignalBlocker(self.slider):
            self.slider.setValue(round(value * self.divisor))
        self.changed.emit()

    def set_value(self, value):
        with QSignalBlocker(self.slider), QSignalBlocker(self.box):
            self.slider.setValue(round(value))
            self._show(self.slider.value() / self.divisor)

    def _show(self, value):
        show_number(self.box, value)

    @property
    def value(self):
        return self.slider.value()

class Palette(QWidget):
    def __init__(self):
        super().__init__()
        self.colors = []
        self.setFixedHeight(30)

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        artist = self.colors or [[43, 46, 49]] * 6
        width = (self.width() - 5 * (len(artist) - 1)) / len(artist)
        painter.setPen(Qt.PenStyle.NoPen)
        for i, color in enumerate(artist):
            painter.setBrush(QColor(*color))
            painter.drawRoundedRect(QRectF(i * (width + 5), 1, width, self.height() - 2), 4, 4)

class Histogram(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(76)
        self.counts = None

    STRIDE = 4

    def set_values(self, rgb):
        self.set_samples(None if rgb is None else rgb[::self.STRIDE, ::self.STRIDE])

    def set_samples(self, samples):
        """`samples`: the RGB16 pixels to count (set_values takes every 4th pixel of a frame)."""
        if samples is None:
            self.counts = None
        else:
            samples = samples.reshape(-1, 3)
            bins = [np.bincount(samples[:, i] >> 10, minlength=64) for i in range(3)]
            self.counts = np.sqrt(np.asarray(bins, dtype=np.float32))
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#141617'))
        w, h = self.width() - 2, self.height() - 1
        painter.setPen(QPen(QColor('#2e3032'), 1))
        for fraction in (.25, .50, .75):
            x = 1 + w * fraction
            painter.drawLine(QPointF(x, 0), QPointF(x, h))
        if self.counts is None:
            return
        maximum = max(1., float(np.max(self.counts))) * 1.06
        from .grade_widgets import fill_curves
        paths = [[QPointF(1 + x * w / 63, h - 1 - y * (h - 5) / maximum) for x, y in enumerate(counts)]
                 for counts in self.counts]
        fill_curves(painter, paths, h - 1)          # 3.3: filled, as the histogram of the edit page
        for path, color in zip(paths, ('#ed867d', '#91c69d', '#8fb0e3')):
            painter.setPen(QPen(QColor(color), 1.35))
            painter.drawPolyline(path)

def _requested(shape, box, visible):
    height, width = shape[:2]
    if box.isEmpty() or visible.isEmpty():
        return QRectF(), QRect()
    sx, sy = width / box.width(), height / box.height()
    area = QRectF((visible.x() - box.x()) * sx, (visible.y() - box.y()) * sy,
                  visible.width() * sx, visible.height() * sy)
    return area, area.toAlignedRect().adjusted(-2, -2, 2, 2).intersected(QRect(0, 0, width, height))


def view_shrink(shape, box, dpr=1.):
    """Frame pixels per device pixel when a `shape` (h, w) frame is drawn into `box`; <= 1.02 counts as 1."""
    if box.isEmpty():
        return 1.
    shrink = max(shape[1] / box.width(), shape[0] / box.height()) / max(dpr, 1e-6)
    return shrink if shrink > 1.02 else 1.


def _device_box(box, dpr):
    """`box` on the device pixel grid: (x, y, w, h) integers."""
    return (round(box.x() * dpr), round(box.y() * dpr),
            max(1, round(box.width() * dpr)), max(1, round(box.height() * dpr)))


def _device_visible(box, visible, dpr, margin=0):
    """The part of the device box that `visible` shows, relative to the box origin, grown by `margin`."""
    bx, by, bw, bh = _device_box(box, dpr)
    x0 = max(0, math.floor(visible.x() * dpr) - bx - margin)
    y0 = max(0, math.floor(visible.y() * dpr) - by - margin)
    x1 = min(bw, math.ceil(visible.right() * dpr) - bx + margin)
    y1 = min(bh, math.ceil(visible.bottom() * dpr) - by + margin)
    return (x0, y0, x1 - x0, y1 - y0), (bw, bh)


@dataclass(frozen=True)
class TileSpec:
    """A piece of a frame for one view. `region` (x, y, w, h) in frame pixels fills a `size` (w, h) tile.

    Zoomed in (`grid` None) the tile is the frame's own pixels and Qt scales it up. When the frame has more
    pixels than the screen shows (fit view of a 40 MP photo, HiDPI included) the tile is area-averaged to
    device pixels: `grid` is the photo's size on screen in device pixels and `rel` the tile's place in it, so
    it is copied to the screen 1:1. 2.4.0 gave Qt the whole frame (a 320 MB image for 40 MP) to shrink on
    every paint."""
    region: tuple
    size: tuple
    grid: tuple | None = None
    rel: tuple | None = None


def view_tile(shape, box, visible, dpr=1., margin=48):
    """TileSpec covering `visible` when a `shape` (h, w) frame is drawn into `box`, or None."""
    height, width = shape[:2]
    if box.isEmpty() or visible.isEmpty():
        return None
    if view_shrink(shape, box, dpr) > 1:
        rel, grid = _device_visible(box, visible, dpr, margin)
        rx, ry, rw, rh = rel
        if rw < 1 or rh < 1:
            return None
        kx, ky = width / grid[0], height / grid[1]
        x0, y0 = math.floor(rx * kx), math.floor(ry * ky)
        x1, y1 = min(width, math.ceil((rx + rw) * kx)), min(height, math.ceil((ry + rh) * ky))
        return TileSpec((x0, y0, x1 - x0, y1 - y0), (rw, rh), grid, rel)
    _, region = _requested(shape, box, visible)
    if region.isEmpty():
        return None
    region = region.adjusted(-margin, -margin, margin, margin).intersected(QRect(0, 0, width, height))
    return TileSpec(region.getRect(), (region.width(), region.height()))


def reduced_image(image, width, height):
    """RGBX64 `image` area-averaged to width x height as a detached QImage, or None.

    One function for the settled preview (Canvas._device_image) and for the drag frames of the fit view, so the
    two are the same pixels."""
    stride = image.bytesPerLine()
    rows = np.lib.stride_tricks.as_strided(np.frombuffer(image.constBits(), np.uint16),
                                           (image.height(), image.width(), 4), (stride, 8, 2))
    try:
        small = cv2.resize(rows, (width, height), interpolation=cv2.INTER_AREA)
        reduced = QImage(small.data, width, height, small.strides[0], QImage.Format.Format_RGBX64).copy()
    except (cv2.error, MemoryError, ValueError):
        return None
    if reduced.isNull():
        return None
    reduced.setColorSpace(image.colorSpace())
    return reduced


def tile_pixels(pixels, spec):
    x, y, w, h = spec.region
    crop = pixels[y:y + h, x:x + w]
    if spec.size != (w, h):
        crop = cv2.resize(crop, spec.size, interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(crop)


class DetailImage:
    """Long-lived RGB16 pixels, with a detached Qt tile prepared outside paintEvent.

    `DetailImage.tile()` wraps a ready-made tile instead (the drag preview renders only what is visible); such
    an image cannot prepare other regions and simply stops being `ready_for` a different view."""

    def __init__(self, pixels):
        self.pixels = owned_rgb16(pixels)
        self.shape = self.pixels.shape[:2]
        self.spec = None
        self.image = QImage()
        self.failed = False

    @classmethod
    def tile(cls, image, shape, spec):
        self = cls.__new__(cls)
        self.pixels = None
        self.shape = tuple(shape[:2])
        self.spec = spec
        self.image = image
        self.failed = False
        return self

    @property
    def region(self):
        return QRect(*self.spec.region) if self.spec is not None else QRect()

    def ready_for(self, box, visible, dpr=1.):
        spec = self.spec
        if spec is None or self.image.isNull() or box.isEmpty() or visible.isEmpty():
            return False
        shrunk = view_shrink(self.shape, box, dpr) > 1
        if shrunk != (spec.grid is not None):
            return False                    # the view needs the other kind of tile (zoom crossed 100 %)
        if shrunk:
            rel, grid = _device_visible(box, visible, dpr)
            return (grid == spec.grid and rel[0] >= spec.rel[0] and rel[1] >= spec.rel[1]
                    and rel[0] + rel[2] <= spec.rel[0] + spec.rel[2]
                    and rel[1] + rel[3] <= spec.rel[1] + spec.rel[3])
        _, requested = _requested(self.shape, box, visible)
        return not requested.isEmpty() and self.region.contains(requested)

    def prepare(self, box, visible, dpr=1.):
        """Return True only when a new, fully detached tile is published. Safe on a worker thread for an
        image that is not yet shown."""
        if self.failed or self.pixels is None:
            return False
        if self.ready_for(box, visible, dpr):
            return False
        spec = view_tile(self.shape, box, visible, dpr)
        if spec is None:
            return False
        try:
            image = photo_image(tile_pixels(self.pixels, spec))
        except (ValueError, RuntimeError, MemoryError, OverflowError, cv2.error):
            self.failed = True
            logging.exception('Full-resolution preview tile preparation failed')
            return False
        # Commit the geometry only after the image has been allocated successfully.
        self.image, self.spec = image, spec
        return True

    def draw(self, painter, box, visible, dpr=1.):
        # No NumPy reads, writes or foreign-buffer wrapping from Qt paintEvent.
        if not self.ready_for(box, visible, dpr):
            return False
        spec = self.spec
        if spec.grid is not None:
            # One tile pixel per device pixel: a copy, not a resample.
            bx, by, _, _ = _device_box(box, dpr)
            painter.save()
            painter.scale(1 / dpr, 1 / dpr)
            painter.drawImage(QPoint(bx + spec.rel[0], by + spec.rel[1]), self.image)
            painter.restore()
            return True
        area, _ = _requested(self.shape, box, visible)
        painter.drawImage(visible, self.image, area.translated(-spec.region[0], -spec.region[1]))
        return True


class Canvas(QWidget):
    stroke_done = Signal(object)
    stroke_moved = Signal(object)       # 2.8: the stroke so far, at every step of the mask brush ('light')
    sample_chosen = Signal(object)
    zoom_changed = Signal(float)
    photos_dropped = Signal(object)
    color_picked = Signal(object)
    light_mask_drawn = Signal(object)
    # 2.8: a gradient is shown while it is made (owner 2026-12-24: as in Lightroom, not drawn blind). (start, end)
    # at every step of the drag that draws one, and of the drag that holds a part of the selected one.
    light_mask_drawing = Signal(object)
    light_mask_moving = Signal(object)
    light_mask_moved = Signal(object)   # the held part was let go
    LIGHT_GRAB = 11.                    # px around a handle of the selected gradient in which a press takes hold of it
    LIGHT_NEAR = 7.                     # px beside its line or outline
    LIGHT_TURN = 24.                    # px outside an ellipse: the handle that turns it; 3.3
    LIGHT_REACH = .5                    # how far outside the frame (in frame sizes) a handle may be taken
    grade_tool_cancelled = Signal()
    geometry_changed = Signal()         # 3.1: the photo is shown turned, mirrored or straightened another way
    crop_drawn = Signal(object)         # the crop window after the user moved it
    guide_drawn = Signal(object)        # a line drawn for Guided Upright, in fractions of the developed frame
    guides_edited = Signal(object, object)  # 2.8: the lines after one was moved or removed, and the one selected now
    GUIDE_GRAB = 12.                    # px around an end of a line in which a press takes hold of that end
    GUIDE_NEAR = 6.                     # px beside a line in which a press selects it

    def __init__(self):
        super().__init__()
        self.setObjectName('Pane')
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.before = QImage()
        self.after = QImage()
        self.detail_before = None
        self.detail_after = None
        self.live_after = None          # DetailImage.tile of the newest interactive frame (drag preview, 2.4.1)
        self._tile_view = None
        self._reduced = []              # device-pixel copies of the newest preview images (see _device_image)
        self._detail_tiles = QTimer(self)
        self._detail_tiles.setSingleShot(True)
        self._detail_tiles.timeout.connect(self._prepare_detail_tiles)
        self.native_size = QSize()
        self.mask = QPixmap()
        self.effect_mask = QPixmap()
        self.grade_overlay = QPixmap()
        self.pose_guides = ((), ())
        self.show_mask = False
        self.mode = 'split'
        self.split = .5
        self.zoom = 1.
        self.one_to_one = False
        self.pan = QPointF()
        self.pointer = None
        self.stroke = []
        self.brush = None
        self.radius = .012
        self.source = None
        self.drag_kind = None
        self.drag_button = None         # the button that began that drag: another one neither ends nor replaces it
        self.drag_start = QPointF()
        self.pick_color = False
        self.draw_light = None
        self.light_outline = None
        self.light_gizmo = None
        self.people = None              # 3.2: one_person_panel.PersonMarks while a person can be chosen by a click
        self.people_press = None        # where a press on a person began, until it is a click or a drag
        self.lens_panel = None
        self.wheel_here = True          # 3.3: the wheel is this view's only while the pointer is over it (`WheelGuard`)
        self.wheel_tool = None          # 3.3: asked with a wheel event; True: the held brush took it (brush_wheel)
        self.rays_panel = None
        self.light_start = self.light_end = None
        self.stroke_alt = False         # 2.8: Alt was down when the stroke began (the mask brush erases)
        self.light_grab = None          # 2.8: (part, start, end, pointer) of the selected gradient when it was taken hold of
        self.light_edit = None          # 2.8: (start, end) of that gradient while it is held
        self._light_hover = False
        # The photo's crop: (left, top, right, bottom) as fractions of the frame (crop.py). The view shows this
        # window of the photo; every position the tools use stays a position in the whole frame. `crop_edit` is
        # the window being drawn while the crop tool is open, when the whole frame is shown.
        self.crop = (0., 0., 1., 1.)
        self.crop_edit = None
        self.crop_ratio = None
        self.crop_drag = None
        # The photo's geometry (geometry.py): turns, mirror, straighten, perspective. The frame is drawn through
        # it; the crop is a window of the result. The tools go on working in the frame as it was developed:
        # `photo_rect` is where that frame would lie, and `_warp` takes a position there to where it is drawn.
        self.geometry = Geometry()
        self.guide_draw = False         # Guided Upright: a drag on the photo draws a line
        self._guides = ()               # the lines drawn so far (`guides`)
        self.guide_line = None          # the line being drawn, or the moved line while one of its ends is held
        self.guide_selected = None      # 2.8: the index of the selected line (Delete removes it)
        self.guide_grab = None          # 2.8: (index, end 0 or 1) while an end of a line is moved
        self.setMinimumSize(340, 240)

    def set_images(self, before, after, native_size=None):
        self._detail_tiles.stop()
        self.before = before
        self.after = after
        self.detail_before = None
        self.detail_after = None
        self.live_after = None
        self.native_size = QSize(*native_size) if native_size else before.size()
        self.update()

    def _window(self):
        """The part of the frame the view shows: the crop, or everything while the crop tool is open."""
        return (0., 0., 1., 1.) if self.crop_edit is not None else self.crop

    def frame_size(self):
        """(width, height) of the picture as it is shown: the developed frame's, swapped by a quarter turn."""
        width, height = self.native_size.width(), self.native_size.height()
        return (height, width) if self.geometry.turns % 2 else (width, height)

    def _fit_scale(self):
        if self.native_size.isEmpty():
            return 1.
        x0, y0, x1, y1 = self._window()
        width, height = self.frame_size()
        return min(max(10, self.width() - 32) / (width * (x1 - x0)), max(10, self.height() - 32) / (height * (y1 - y0)))

    def set_geometry(self, geometry):
        if geometry != self.geometry:
            turned = geometry.turns % 2 != self.geometry.turns % 2
            self.geometry = geometry
            if turned:                              # the frame has another shape: fit it again
                self.zoom, self.pan, self.one_to_one = 1., QPointF(), False
                self.zoom_changed.emit(self.zoom)
            self.update()
            self.geometry_changed.emit()

    def _warp(self):
        """The transform from a position the tools use (in `photo_rect`) to where it is drawn, or None when the
        photo is drawn as it was developed."""
        if self.geometry.plain or self.before.isNull():
            return None
        box, frame = self.photo_rect(), self.frame_rect()
        if box.isEmpty() or frame.isEmpty():
            return None
        m = unit_matrix(self.geometry, self.native_size.width(), self.native_size.height())
        m = (np.array([[frame.width(), 0, frame.x()], [0, frame.height(), frame.y()], [0, 0, 1.]]) @ m
             @ np.array([[1 / box.width(), 0, -box.x() / box.width()], [0, 1 / box.height(), -box.y() / box.height()],
                         [0, 0, 1.]]))
        return QTransform(m[0, 0], m[1, 0], m[2, 0], m[0, 1], m[1, 1], m[2, 1], m[0, 2], m[1, 2], m[2, 2])

    def virtual_pos(self, pos):
        """A widget position as the tools see it: the place in `photo_rect` that is drawn there."""
        warp = self._warp()
        if warp is None:
            return QPointF(pos)
        inverse, fine = warp.inverted()
        return inverse.map(QPointF(pos)) if fine else QPointF(pos)

    def _virtual_event(self, event):
        if self.geometry.plain:
            return event
        return QMouseEvent(event.type(), self.virtual_pos(event.position()), event.globalPosition(), event.button(),
                           event.buttons(), event.modifiers())

    def _visible(self, warp, clip, box):
        """The part of `box` (tool positions) that is drawn inside the widget rectangle `clip`."""
        drawn = warp.map(QPolygonF(box)).intersected(QPolygonF(clip))
        inverse, fine = warp.inverted()
        if drawn.isEmpty() or not fine:
            return QRectF()
        return inverse.map(drawn).boundingRect().intersected(box)

    def set_crop(self, crop):
        if tuple(crop) != self.crop:
            self.crop = tuple(crop)
            self.show_split()
            self.zoom, self.pan, self.one_to_one = 1., QPointF(), False
            self.zoom_changed.emit(self.zoom)
            self.update()

    def show_split(self):
        """The dividing line of the compare view lies in the part of the photo the crop leaves: in its middle when
        it would be outside (the line is a place in the whole frame, and half the photo was 'original' unseen)."""
        if self.before.isNull() or self.crop_edit is not None:
            return
        box, warp, shown = self.photo_rect(), self._warp(), self.crop_rect()
        if warp is not None:
            shown = self._visible(warp, shown, box)
        if box.isEmpty() or shown.isEmpty():
            return
        low, high = ((x - box.x()) / box.width() for x in (shown.left(), shown.right()))
        if not low + .02 * (high - low) <= self.split <= high - .02 * (high - low):
            self.split = (low + high) / 2

    def begin_crop(self, crop, ratio=None):
        """Open the crop tool: the whole frame is shown with the window `crop` on it."""
        self.crop_edit, self.crop_ratio, self.crop_drag = tuple(crop), ratio, None
        self.zoom, self.pan, self.one_to_one = 1., QPointF(), False
        self.zoom_changed.emit(self.zoom)
        self.update()

    def edit_crop(self, crop):
        if self.crop_edit is not None:
            self.crop_edit = tuple(crop)
            self.update()

    def end_crop(self):
        """Close the crop tool and give the window that was drawn."""
        drawn, self.crop_edit, self.crop_drag = self.crop_edit, None, None
        self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
        self.update()
        return drawn

    def crop_rect(self):
        """Where the shown window of the photo lies in the widget."""
        box = self.frame_rect()
        x0, y0, x1, y1 = self.crop_edit if self.crop_edit is not None else self.crop
        return QRectF(box.x() + x0 * box.width(), box.y() + y0 * box.height(), (x1 - x0) * box.width(), (y1 - y0) * box.height())

    def _crop_handle(self, pos):
        """The handle of the crop window under a widget position: a corner, a side, 'move' inside, or None."""
        frame, reach = self.crop_rect(), 12.
        near = lambda a, b: abs(a - b) <= reach
        inside_x = frame.left() - reach <= pos.x() <= frame.right() + reach
        inside_y = frame.top() - reach <= pos.y() <= frame.bottom() + reach
        if not (inside_x and inside_y):
            return None
        side = ('t' if near(pos.y(), frame.top()) else 'b' if near(pos.y(), frame.bottom()) else '') \
            + ('l' if near(pos.x(), frame.left()) else 'r' if near(pos.x(), frame.right()) else '')
        return side or ('move' if frame.contains(pos) else None)

    def _draw_crop(self, painter):
        frame, box = self.crop_rect(), self.frame_rect()
        painter.setClipping(False)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 150))
        for dim in (QRectF(box.left(), box.top(), box.width(), frame.top() - box.top()),
                    QRectF(box.left(), frame.bottom(), box.width(), box.bottom() - frame.bottom()),
                    QRectF(box.left(), frame.top(), frame.left() - box.left(), frame.height()),
                    QRectF(frame.right(), frame.top(), box.right() - frame.right(), frame.height())):
            painter.drawRect(dim)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 70), 1))
        for third in (1 / 3, 2 / 3):
            x, y = frame.left() + third * frame.width(), frame.top() + third * frame.height()
            painter.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
            painter.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
        painter.setPen(QPen(QColor('#f3efe9'), 1.5))
        painter.drawRect(frame)
        painter.setBrush(QColor('#f3efe9'))
        for fx in (0., .5, 1.):
            for fy in (0., .5, 1.):
                if (fx, fy) != (.5, .5):
                    painter.drawRect(QRectF(frame.left() + fx * frame.width() - 4, frame.top() + fy * frame.height() - 4, 8, 8))

    def native_scale(self):
        return self._fit_scale() * self.zoom * self.devicePixelRatioF()

    def needs_detail(self):
        if self.before.isNull() or self.native_size == self.before.size():
            return False
        box = self.photo_rect()
        dpr = self.devicePixelRatioF()
        return (box.width() * dpr > self.before.width() * 1.02
                or box.height() * dpr > self.before.height() * 1.02)

    def exceeds(self, shape, fraction=1.):
        """Whether the photo is drawn with more device pixels than `fraction` of a (h, w) frame holds."""
        box = self.photo_rect()
        dpr = self.devicePixelRatioF()
        return box.width() * dpr > shape[1] * fraction or box.height() * dpr > shape[0] * fraction

    def actual_size(self):
        self.one_to_one = True
        self.zoom_to(1. / (self._fit_scale() * self.devicePixelRatioF()), allow_below_fit=True)

    def zoom_to(self, zoom, anchor=None, *, allow_below_fit=False):
        if not allow_below_fit:
            self.one_to_one = False
        old = self.zoom
        limit = 4. / (self._fit_scale() * self.devicePixelRatioF())
        floor = min(1., old, zoom) if allow_below_fit else min(1., old)
        self.zoom = min(max(8., limit), max(floor, zoom))
        center = QPointF(self.width() / 2, self.height() / 2)
        if self.zoom == 1.:
            self.pan = QPointF()
        elif anchor is not None:
            self.pan = anchor - center - (anchor - center - self.pan) * (self.zoom / old)
        self.zoom_changed.emit(self.zoom)
        self.update()

    def fit(self):
        self.zoom_to(1.)

    def photo_rect(self):
        """Where the frame as it was developed lies for the tools. With a geometry this is not where it is
        drawn (see `_warp`): it is the frame at the drawn scale about the centre of `frame_rect`."""
        frame = self.frame_rect()
        if self.geometry.plain or frame.isEmpty():
            return frame
        scale = frame.width() / self.frame_size()[0]
        width, height = self.native_size.width() * scale, self.native_size.height() * scale
        return QRectF(frame.center().x() - width / 2, frame.center().y() - height / 2, width, height)

    def frame_rect(self):
        """Where the picture's frame, as it is shown (after the geometry), lies in the widget."""
        if self.before.isNull():
            return QRectF()
        width, height = self.frame_size()
        scale = self._fit_scale() * self.zoom
        w, h = width * scale, height * scale
        x0, y0, x1, y1 = self._window()            # the shown window is centred, not the frame
        left = (self.width() - (x1 - x0) * w) * .5 - x0 * w + self.pan.x()
        top = (self.height() - (y1 - y0) * h) * .5 - y0 * h + self.pan.y()
        if self.one_to_one:
            dpr = self.devicePixelRatioF()
            left, top = round(left * dpr) / dpr, round(top * dpr) / dpr
        return QRectF(left, top, w, h)

    def image_point(self, pos):
        """The position in the developed frame (fractions) that is drawn at a widget position, or None."""
        box = self.photo_rect()
        if not self.crop_rect().contains(pos):                                  # outside the crop
            return None
        pos = self.virtual_pos(pos)
        if not box.contains(pos):                                               # outside the picture
            return None
        return ((pos.x() - box.x()) / box.width(), (pos.y() - box.y()) / box.height())

    def _frame_point(self, pos, clamp=False):
        """The position in the developed frame (fractions) drawn at a widget position, whatever the crop; None
        outside the picture unless `clamp`."""
        box, pos = self.photo_rect(), self.virtual_pos(pos)
        if box.isEmpty():
            return None
        x, y = (pos.x() - box.x()) / box.width(), (pos.y() - box.y()) / box.height()
        if clamp:
            return min(max(x, 0.), 1.), min(max(y, 0.), 1.)
        return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None

    def _view_point(self, pt, rect):
        return QPointF(rect.x() + pt[0] * rect.width(), rect.y() + pt[1] * rect.height())

    # --- Guided Upright: the lines (2.8: an end can be moved, a line selected and removed) --------------
    @property
    def guides(self):
        return self._guides

    @guides.setter
    def guides(self, lines):
        lines = tuple(lines)
        if lines != self._guides:
            self._guides = lines
            self.guide_selected = self.guide_grab = None    # (whoever changed them says which one is selected)
            self.update()

    def _guide_pos(self, point):
        """Where a position of the developed frame (fractions) is drawn in the widget."""
        place, warp = self._view_point(point, self.photo_rect()), self._warp()
        return place if warp is None else warp.map(place)

    def guide_at(self, pos):
        """The line at a widget position: (index, 0 or 1) on one of its ends, (index, None) on the line between
        them, or None. Ends come first, and of two that are equally near the line drawn last."""
        pos = QPointF(pos)
        best = None
        for index, line in enumerate(self._guides):
            ends = [self._guide_pos(point) for point in line]
            for end, place in enumerate(ends):
                distance = math.hypot(pos.x() - place.x(), pos.y() - place.y())
                if distance <= self.GUIDE_GRAB and (best is None or best[0] != 0 or distance <= best[1]):
                    best = 0, distance, (index, end)
            if best is None or best[0] != 0:
                (ax, ay), (bx, by) = ((place.x(), place.y()) for place in ends)
                length = (bx - ax) ** 2 + (by - ay) ** 2
                along = 0. if length <= 0 else min(max(((pos.x() - ax) * (bx - ax) + (pos.y() - ay) * (by - ay)) / length, 0.), 1.)
                distance = math.hypot(pos.x() - ax - along * (bx - ax), pos.y() - ay - along * (by - ay))
                if distance <= self.GUIDE_NEAR and (best is None or distance <= best[1]):
                    best = 1, distance, (index, None)
        return best[2] if best is not None else None

    def remove_guide(self, index=None):
        """Take one line away (the selected one by default). False when there is none to take."""
        index = self.guide_selected if index is None else index
        if not self.guide_draw or index is None or not 0 <= index < len(self._guides):
            return False
        self.guide_line = self.guide_grab = None
        self.guides_edited.emit(self._guides[:index] + self._guides[index + 1:], None)
        return True

    def _draw_guides(self, painter, box):
        """The lines through the painter's transform, as the photo is drawn; their ends as handles of one size."""
        lines = list(self._guides)
        if self.guide_grab is not None and self.guide_line is not None and self.guide_grab[0] < len(lines):
            lines[self.guide_grab[0]] = self.guide_line             # the line as it is being moved
        elif self.guide_line is not None:
            lines.append(self.guide_line)                           # the line being drawn
        world = painter.worldTransform()
        for index, (start, end) in enumerate(lines):
            a, b = self._view_point(start, box), self._view_point(end, box)
            chosen = index == self.guide_selected
            painter.setPen(QPen(QColor(16, 17, 19, 200), 4.4 if chosen else 3.4))
            painter.drawLine(a, b)
            painter.setPen(QPen(QColor('#ffe27a' if chosen else '#6ef9de'), 2.2 if chosen else 1.6))
            painter.drawLine(a, b)
        painter.save()
        painter.resetTransform()                                    # (a handle stays round under a perspective)
        for index, line in enumerate(lines):
            chosen = index == self.guide_selected
            for point in line:
                place = world.map(self._view_point(point, box))
                painter.setPen(QPen(QColor(16, 17, 19, 220), 1.6))
                painter.setBrush(QColor('#ffe27a' if chosen else '#6ef9de'))
                painter.drawEllipse(place, 6.5 if chosen else 5., 6.5 if chosen else 5.)
        painter.restore()

    def _guide_press(self, event):
        pos, hit = event.position(), self.guide_at(event.position())
        self.setFocus(Qt.FocusReason.MouseFocusReason)              # Delete and Backspace come here first
        if event.button() == Qt.MouseButton.RightButton:
            if hit is not None:
                self.remove_guide(hit[0])
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.guide_line = self.guide_grab = None
        if hit is not None:
            self.guide_selected = hit[0]
            if hit[1] is not None:
                self.guide_grab = hit
                self.guide_line = self._guides[hit[0]]
        else:
            self.guide_selected = None
            point = self._frame_point(pos)
            self.guide_line = (point, point) if point else None
        self.update()

    def _guide_move(self, pos):
        if self.guide_line is None:
            hit = self.guide_at(pos)
            self.setCursor(QCursor(Qt.CursorShape.CrossCursor if hit is None else Qt.CursorShape.SizeAllCursor
                                   if hit[1] is not None else Qt.CursorShape.PointingHandCursor))
            return
        point = self._frame_point(pos, clamp=True)
        if self.guide_grab is not None:
            line = list(self.guide_line)
            line[self.guide_grab[1]] = point
            self.guide_line = tuple(line)
        else:
            self.guide_line = (self.guide_line[0], point)
        self.update()

    def _guide_release(self):
        line, grab, self.guide_line, self.guide_grab = self.guide_line, self.guide_grab, None, None
        long_enough = line is not None and abs(line[0][0] - line[1][0]) + abs(line[0][1] - line[1][1]) > .03
        if grab is not None:
            # An end pulled onto the other one would leave no direction: the line then stays as it was.
            if long_enough and grab[0] < len(self._guides) and line != self._guides[grab[0]]:
                self.guides_edited.emit(self._guides[:grab[0]] + (line,) + self._guides[grab[0] + 1:], grab[0])
        elif long_enough:
            self.guide_drawn.emit(line)
        self.update()

    def _draw_tag(self, painter, x, y, text, *, right=False):
        text = tr(text)
        w = painter.fontMetrics().horizontalAdvance(text) + 16
        if right:
            x -= w
        world = painter.worldTransform()
        if not world.isIdentity():                  # under a geometry: the tag stays upright, at its place
            place = world.map(QPointF(x, y))
            painter.save()
            painter.resetTransform()
            painter.setClipping(False)
            self._draw_tag(painter, place.x(), place.y(), text)
            painter.restore()
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(13, 14, 15, 184))
        painter.drawRoundedRect(QRectF(x, y, w, 24), 5, 5)
        painter.setPen(QColor('#f5ebdf'))
        painter.drawText(QRectF(x, y, w, 24), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_light_guide(self, painter, box):
        if self.draw_light and self.light_start is not None and self.light_end is not None:
            kind, start, end, angle = self.draw_light, self.light_start, self.light_end, None     # (it can be turned once it is there)
        elif self.light_outline is not None:
            kind = self.light_outline.kind
            start, end, *turned = self.light_edit or (self.light_outline.start, self.light_outline.end)
            angle = turned[0] if turned else getattr(self.light_outline, 'angle', 0.)
        else:
            return
        origin, stop = self._view_point(start, box), self._view_point(end, box)
        gold, dark = QColor('#f5d39f'), QColor(17, 19, 21, 150)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        handles = [origin, stop]
        if kind == 'radial':
            # `end` is a corner of the box around the ellipse (the drag that drew it). The handles are where
            # Lightroom has them: the centre, and one on the outline at each side.
            rx, ry = radii = self._light_radii(origin, stop, box)
            painter.save()
            painter.translate(origin)
            painter.rotate(angle or 0.)
            knob = self._light_knob(origin, rx, ry, angle) if angle is not None else None
            for pen in (QPen(dark, 3.2), QPen(gold, 1.4, Qt.PenStyle.DashLine)):
                painter.setPen(pen)
                painter.drawEllipse(QPointF(), *radii)
            if knob is not None:
                edge = QPointF(rx if knob.x() > 0 else -rx, 0) if knob.x() else QPointF(0, ry if knob.y() > 0 else -ry)
                for pen in (QPen(dark, 3.2), QPen(gold, 1.3)):
                    painter.setPen(pen)
                    painter.drawLine(edge, knob)
            painter.restore()
            handles = [origin, *(origin + self._light_turned(QPointF(x, y), angle or 0.)
                                 for x, y in ((rx, 0), (-rx, 0), (0, ry), (0, -ry)))]
            if knob is not None:
                at = origin + self._light_turned(knob, angle)
                painter.setPen(QPen(dark, 1.5))
                painter.setBrush(gold)
                painter.drawEllipse(at, 5.5, 5.5)
                painter.setBrush(Qt.BrushStyle.NoBrush)
        else:
            # The gradient runs from the line through `start` (full strength) to the line through `end` (none);
            # both are drawn across the picture, with the middle one between them, as Lightroom shows them.
            along = stop - origin
            length = math.hypot(along.x(), along.y())
            middle = (origin + stop) / 2
            painter.save()
            painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
            if length > 1e-6:
                reach = (box.width() + box.height()) * 2
                across = QPointF(-along.y() / length * reach, along.x() / length * reach)
                for point, style in ((origin, Qt.PenStyle.SolidLine), (middle, Qt.PenStyle.DashLine),
                                     (stop, Qt.PenStyle.SolidLine)):
                    for pen in (QPen(dark, 3.2), QPen(gold, 1.3, style)):
                        painter.setPen(pen)
                        painter.drawLine(point - across, point + across)
            painter.setPen(QPen(gold, 1.2, Qt.PenStyle.DotLine))
            painter.drawLine(origin, stop)
            painter.restore()
            handles.append(middle)
        painter.setPen(QPen(gold, 1.5))
        painter.setBrush(QColor(17, 19, 21, 200))
        for point in handles:
            painter.drawEllipse(point, 4.5, 4.5)

    @staticmethod
    def _light_radii(origin, stop, box):
        return (max(abs(origin.x() - stop.x()), box.width() * .013),
                max(abs(origin.y() - stop.y()), box.height() * .013))

    @staticmethod
    def _light_turned(point, angle):
        """A place seen from the middle of an ellipse, turned with it (`-angle`: back into the upright one)."""
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        return QPointF(point.x() * cos - point.y() * sin, point.x() * sin + point.y() * cos)

    def _light_knob(self, origin, rx, ry, angle):
        """Where the handle that turns the ellipse is, seen from its middle and before it is turned: outside it on the first
        side where it can be seen, else inside above its middle."""
        seen = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        for place in (QPointF(0, -ry - self.LIGHT_TURN), QPointF(0, ry + self.LIGHT_TURN), QPointF(rx + self.LIGHT_TURN, 0),
                      QPointF(-rx - self.LIGHT_TURN, 0)):
            if seen.contains(origin + self._light_turned(place, angle)):
                return place
        return QPointF(0, -max(ry - self.LIGHT_TURN, ry / 2))

    def _light_part(self, pos):
        """The part of the selected gradient (`light_outline`) a press at widget position `pos` takes hold of:
        'start' or 'end' (that point of a linear one alone), 'rx' or 'ry' (a side handle of a radial one: that
        radius), 'turn' (its handle outside the outline), 'move' (the whole gradient), 'scale' (elsewhere on the outline of a radial one: larger or
        smaller about its centre), or None."""
        mask = self.light_outline
        if (mask is None or self.draw_light or self.pick_color or self.brush or self.before.isNull()
                or self.mode == 'before'):
            return None
        box, at = self.photo_rect(), self.virtual_pos(pos)
        if box.isEmpty():
            return None
        origin, stop = self._view_point(mask.start, box), self._view_point(mask.end, box)

        def apart(a, b):
            return math.hypot(a.x() - b.x(), a.y() - b.y())

        if mask.kind == 'radial':
            rx, ry = self._light_radii(origin, stop, box)
            angle = getattr(mask, 'angle', 0.)
            if apart(at, origin + self._light_turned(self._light_knob(origin, rx, ry, angle), angle)) <= self.LIGHT_GRAB:
                return 'turn'
            if angle:
                at = origin + self._light_turned(at - origin, -angle)       # (from here on it is an upright one)
            for part, (x, y) in (('rx', (rx, 0)), ('rx', (-rx, 0)), ('ry', (0, ry)), ('ry', (0, -ry))):
                if apart(at, origin + QPointF(x, y)) <= self.LIGHT_GRAB:
                    return part
            if apart(at, origin) <= self.LIGHT_GRAB:
                return 'move'
            ray = apart(at, origin)
            reach = math.hypot((at.x() - origin.x()) / rx, (at.y() - origin.y()) / ry)
            # (along the ray from the centre the outline is at ray / reach)
            return 'scale' if reach > 0 and abs(ray - ray / reach) <= self.LIGHT_NEAR else None
        if apart(at, stop) <= self.LIGHT_GRAB:
            return 'end'
        if apart(at, origin) <= self.LIGHT_GRAB:
            return 'start'
        along = stop - origin
        length = apart(stop, origin)
        if length < 1e-6:
            return None
        t = ((at.x() - origin.x()) * along.x() + (at.y() - origin.y()) * along.y()) / (length * length)
        beside = apart(at, origin + along * min(1., max(0., t)))
        return 'move' if beside <= (self.LIGHT_GRAB if abs(t - .5) < .12 else self.LIGHT_NEAR) else None

    def _light_pointer(self):
        """The pointer in fractions of the developed frame, also outside it."""
        box = self.photo_rect()
        return (self.pointer.x() - box.x()) / box.width(), (self.pointer.y() - box.y()) / box.height()

    def _light_held(self):
        """The selected gradient with its held part at the pointer."""
        part, start, end, pressed, _ = self.light_grab
        low, high = -self.LIGHT_REACH, 1 + self.LIGHT_REACH
        x, y = self._light_pointer()
        at = min(high, max(low, x)), min(high, max(low, y))
        if part == 'start':
            return at, end
        if part == 'end':
            return start, at
        if self.light_outline.kind == 'radial' and part in ('turn', 'rx', 'ry', 'scale'):
            # Round its middle, in pixels: the frame is no square.
            box = self.photo_rect()
            angle = self.light_grab[4]

            def seen(point):
                return QPointF((point[0] - start[0]) * box.width(), (point[1] - start[1]) * box.height())
            if part == 'turn':
                at, was = seen((x, y)), seen(pressed)
                if math.hypot(at.x(), at.y()) < 1e-6:
                    return start, end, angle
                turned = angle + math.degrees(math.atan2(at.y(), at.x()) - math.atan2(was.y(), was.x()))
                if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
                    turned = 15. * round(turned / 15.)
                turned = round(180. - (180. - turned) % 360., 1)        # (-180, 180]
                return start, end, turned + 0.
            if angle:                               # (as if it stood upright)
                x, y = ((value / size + middle) for value, size, middle in zip(
                    self._light_turned(seen((x, y)), -angle).toTuple(), (box.width(), box.height()), start))
                pressed = tuple(value / size + middle for value, size, middle in zip(
                    self._light_turned(seen(pressed), -angle).toTuple(), (box.width(), box.height()), start))
        if part in ('rx', 'ry'):                    # one radius: the side handle goes to the pointer's distance
            axis = part == 'ry'
            sign = -1. if end[axis] < start[axis] else 1.
            moved = start[axis] + sign * min(1 + self.LIGHT_REACH, max(.013, abs((x, y)[axis] - start[axis])))
            return start, ((end[0], moved) if axis else (moved, end[1]))
        if part == 'scale':
            def reach(point):
                return math.hypot((point[0] - start[0]) / max(abs(end[0] - start[0]), .013),
                                  (point[1] - start[1]) / max(abs(end[1] - start[1]), .013))
            factor = min(8., max(.05, reach((x, y)) / max(reach(pressed), 1e-6)))
            return start, (start[0] + (end[0] - start[0]) * factor, start[1] + (end[1] - start[1]) * factor)
        # The whole gradient: its centre (a radial one) or its middle (a linear one) stays in the frame.
        anchor = start if self.light_outline.kind == 'radial' else ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        dx = min(1 - anchor[0], max(-anchor[0], x - pressed[0]))
        dy = min(1 - anchor[1], max(-anchor[1], y - pressed[1]))
        return (start[0] + dx, start[1] + dy), (end[0] + dx, end[1] + dy)

    def _prepare_detail_tiles(self):
        if self.before.isNull() or not self.needs_detail() or not self.isVisible():
            return
        box, visible, dpr = self.view()
        if visible.isEmpty():
            return
        changed = False
        details = (self.detail_before, self.detail_after)
        for index, detail in enumerate(details):
            if detail is None or (index == 1 and detail is details[0]):
                continue
            changed = detail.prepare(box, visible, dpr) or changed
        if changed:
            self.update()

    def view(self):
        """(photo box, visible part, device pixel ratio) of the current view: enough to cut a tile elsewhere."""
        box, warp = self.photo_rect(), self._warp()
        if warp is None:
            return box, box.intersected(QRectF(self.rect())), self.devicePixelRatioF()
        return box, self._visible(warp, self.frame_rect().intersected(QRectF(self.rect())), box), self.devicePixelRatioF()

    def live_tile(self, shape, margin=48):
        """TileSpec for an interactive frame of a `shape` (h, w) base in the current view, or None."""
        return view_tile(shape, *self.view(), margin=margin)

    def _draw_visible(self, painter, image, box, visible):
        if isinstance(image, DetailImage):
            image.draw(painter, box, visible, self.devicePixelRatioF())
            return
        if image.isNull() or box.isEmpty() or visible.isEmpty():
            return
        dpr = self.devicePixelRatioF()
        reduced = self._device_image(image, box, dpr)
        if reduced is not None:
            # The preview has more pixels than the view: draw the cached device-pixel copy 1:1.
            bx, by, _, _ = _device_box(box, dpr)
            painter.save()
            painter.scale(1 / dpr, 1 / dpr)
            painter.drawImage(QPoint(bx, by), reduced)
            painter.restore()
            return
        scale_x, scale_y = image.width() / box.width(), image.height() / box.height()
        area = QRectF((visible.x() - box.x()) * scale_x, (visible.y() - box.y()) * scale_y,
                      visible.width() * scale_x, visible.height() * scale_y)
        painter.drawImage(visible, image, area)

    def _device_image(self, image, box, dpr):
        """`image` area-averaged to the photo's size in device pixels, or None when it is not larger than that.

        2.4.0 let the painter shrink the 1560 px preview on every paint (about 12 ms for a 16-bit image, and a
        different filter from the one the interactive frames use). The copy is made once per image and view
        with the same averaging as `tile_pixels`, then copied to the screen."""
        if image.format() != QImage.Format.Format_RGBX64:
            return None
        _, _, bw, bh = _device_box(box, dpr)
        if view_shrink((image.height(), image.width()), box, dpr) <= 1 or bw * bh > 40_000_000:
            return None
        key = image.cacheKey(), bw, bh
        for index, (held, reduced) in enumerate(self._reduced):
            if held == key:
                if index:
                    self._reduced.insert(0, self._reduced.pop(index))
                return reduced
        reduced = reduced_image(image, bw, bh)
        if reduced is None:
            return None
        self._reduced = [(key, reduced)] + self._reduced[:2]
        return reduced

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._keep_zoom()

    def _keep_zoom(self):
        """The view has another number of device pixels: 100 % is another scale, and the frame may be too small."""
        if self.one_to_one:
            self.actual_size()
        else:
            self.zoom_changed.emit(self.zoom)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#101113'))
        if self.before.isNull():
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = self.photo_rect()
        shown = self.frame_rect() if self.crop_edit is not None else self.crop_rect()
        outside = shown.intersected(QRectF(self.rect()))
        if outside.isEmpty():
            return
        painter.setClipRect(outside)
        plain_world, warp = painter.worldTransform(), self._warp()
        if warp is not None:
            # What lies outside the picture is white, as an export leaves it. From here on the painter draws in
            # the tools' positions; `outside` is the part of the frame that is needed.
            painter.fillRect(outside, QColor('#ffffff'))
            outside = self._visible(warp, outside, box)
            painter.setWorldTransform(warp, True)
            if outside.isEmpty():
                painter.setWorldTransform(plain_world)
                if self.crop_edit is not None:
                    self._draw_crop(painter)
                return
        after = self.after if not self.after.isNull() else self.before
        original = self.before
        dpr = self.devicePixelRatioF()
        live = self.live_after if (self.live_after is not None
                                   and self.live_after.ready_for(box, outside, dpr)) else None
        if self.needs_detail():
            # During resize/pan keep the regular preview visible until the currently visible detail crop
            # has been prepared.
            missing = False
            if self.detail_before is not None:
                if self.detail_before.ready_for(box, outside, dpr):
                    original = self.detail_before
                elif not self.detail_before.failed:
                    missing = True
            if self.detail_after is not None:
                # A settled full-size frame is never older than the interactive tile (every new edit clears it).
                if self.detail_after.ready_for(box, outside, dpr):
                    after, live = self.detail_after, None
                elif not self.detail_after.failed:
                    missing = True
            if missing:
                # Frame pixels are cut on the next event-loop turn; an averaged tile (fit view of a large
                # photo) waits until the view has been still for a moment, so zooming stays fluid.
                view = (box, dpr)
                moved, self._tile_view = view != self._tile_view, view
                shape = self.native_size.height(), self.native_size.width()
                if view_shrink(shape, box, dpr) > 1:
                    if moved or not self._detail_tiles.isActive():
                        self._detail_tiles.start(90)
                elif not self._detail_tiles.isActive():
                    self._detail_tiles.start(0)
        if live is not None:
            after = live
        if self.mode == 'before' or self.pick_color:
            self._draw_visible(painter, original, box, outside)
            if self.show_mask and not self.mask.isNull():
                painter.drawPixmap(box, self.mask, QRectF(self.mask.rect()))
        else:
            self._draw_visible(painter, after, box, outside)
            if self.show_mask and not self.effect_mask.isNull():
                painter.drawPixmap(box, self.effect_mask, QRectF(self.effect_mask.rect()))
            if not self.grade_overlay.isNull():
                painter.drawPixmap(box, self.grade_overlay, QRectF(self.grade_overlay.rect()))
        if self.mode == 'split' and not self.pick_color:
            line = box.x() + box.width() * self.split
            painter.save()
            painter.setClipRect(QRectF(box.x(), box.y(), box.width() * self.split, box.height()),
                                Qt.ClipOperation.IntersectClip)
            self._draw_visible(painter, original, box, outside)
            if self.show_mask and not self.mask.isNull():
                painter.drawPixmap(box, self.mask, QRectF(self.mask.rect()))
            painter.restore()
            painter.setPen(QPen(QColor(250, 234, 217, 225), 1.6))
            painter.drawLine(QPointF(line, box.y()), QPointF(line, box.bottom()))
            center = QPointF(line, outside.center().y())
            painter.setBrush(QColor(24, 23, 21, 205))
            painter.drawEllipse(center, 12, 12)
            painter.drawText(QRectF(center.x() - 11, center.y() - 9, 22, 18),
                             Qt.AlignmentFlag.AlignCenter, '↔')
            if outside.width() > 125:                   # (each name only where that side is in view)
                if line > outside.left():
                    self._draw_tag(painter, outside.left() + 9, outside.top() + 9, '原圖')
                if line < outside.right():
                    self._draw_tag(painter, outside.right() - 9, outside.top() + 9, '套用後', right=True)
        self._draw_light_guide(painter, box)
        lines, markers = self.pose_guides
        if lines or markers:
            painter.setPen(QPen(QColor('#91e1d2'), 1.8))
            painter.setBrush(QColor('#91e1d2'))
            for start, end in lines:
                a, b = self._view_point(start, box), self._view_point(end, box)
                painter.drawLine(a, b)
                painter.drawEllipse(a, 2.8, 2.8)
                painter.drawEllipse(b, 2.8, 2.8)
            for name, point in markers:
                marker = self._view_point(point, box)
                if name == '胸部':
                    painter.setPen(QPen(QColor('#191817'), 1.2))
                    painter.setBrush(QColor('#f0cc9c'))
                    painter.drawEllipse(marker, 4.5, 4.5)
                self._draw_tag(painter, marker.x() + 6, marker.y() - 12, name)
        if self.brush:
            radius = self.radius * min(box.width(), box.height())
            if self.brush == 'clone' and self.source:
                mark = self._view_point(self.source, box)
                painter.setPen(QPen(QColor('#68d7d1'), 1.4))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(mark, 6, 6)
                painter.drawLine(mark + QPointF(-9, 0), mark + QPointF(9, 0))
                painter.drawLine(mark + QPointF(0, -9), mark + QPointF(0, 9))
            if self.stroke and self.brush != 'light':       # (the mask brush shows its tint instead)
                painter.setPen(QPen(QColor(236, 178, 108, 120), max(2, radius * 2),
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                    Qt.PenJoinStyle.RoundJoin))
                path = [self._view_point(point, box) for point in self.stroke]
                if len(path) == 1:
                    painter.drawPoint(path[0])
                else:
                    painter.drawPolyline(path)
            if self.pointer is not None and box.contains(self.pointer):
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor('#101113'), 3))
                painter.drawEllipse(self.pointer, radius, radius)
                painter.setPen(QPen(QColor('#f6e2bf'), 1))
                painter.drawEllipse(self.pointer, radius, radius)

        if self.lens_panel is not None:
            self.lens_panel.paint(painter, box)
        if self.rays_panel is not None:
            self.rays_panel.paint(painter, box)
        if self.light_gizmo is not None:
            painter.setClipping(False)
            self.light_gizmo.paint(painter)
        if self.guide_draw:
            painter.setClipping(False)
            self._draw_guides(painter, box)
        painter.setWorldTransform(plain_world)
        if self.people is not None:
            self.people.paint(painter, self)
        if self.crop_edit is not None and not self.guide_draw:
            self._draw_crop(painter)

    def let_go(self):
        """End what the mouse holds on the photo as if its button had been let go here."""
        held = self.drag_kind is not None or self.crop_drag is not None
        release_button(self, self.drag_button if held else Qt.MouseButton.LeftButton)

    def mousePressEvent(self, event):
        if event.buttons() & ~event.button():       # a second button while one is held: that drag goes on
            return
        self.drag_button = event.button()
        if self.guide_draw:                         # Guided Upright: a line from here, or an end of one taken hold of
            self._guide_press(event)
            return
        if self.crop_edit is not None:              # the crop tool has the pointer while it is open
            handle = self._crop_handle(event.position()) if event.button() == Qt.MouseButton.LeftButton else None
            self.crop_drag = (handle, event.position(), self.crop_edit) if handle else None
            return
        if self.light_gizmo is not None and self.light_gizmo.press(self._virtual_event(event)):
            return
        point = self.image_point(event.position())
        if event.button() == Qt.MouseButton.MiddleButton or (
                event.button() == Qt.MouseButton.RightButton and self.zoom > 1.):
            self.drag_kind = 'pan'
            self.drag_start = event.position() - self.pan
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
        elif event.button() == Qt.MouseButton.LeftButton and (part := self._light_part(event.position())):
            # 2.8: a handle, the line or the outline of the selected gradient: it is moved where it lies.
            self.pointer = self.virtual_pos(event.position())
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.drag_kind = 'light_edit'
            self.light_grab = part, self.light_outline.start, self.light_outline.end, self._light_pointer(), getattr(self.light_outline, 'angle', 0.)
            self.light_edit = self.light_outline.start, self.light_outline.end
            self.light_went = False
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
        elif event.button() == Qt.MouseButton.LeftButton and point:
            if self.people is not None and not (self.pick_color or self.draw_light or self.brush) and self.people.over(point):
                self.people_press = event.position(), point     # (a click chooses the person, a drag does what it always does)
            elif self.pick_color:
                self.color_picked.emit(point)
            elif self.draw_light:
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self.drag_kind = 'light_mask'
                self.light_start = self.light_end = point
            elif self.brush:
                if self.brush == 'clone' and event.modifiers() & Qt.KeyboardModifier.AltModifier:
                    self.source = point
                    self.sample_chosen.emit(point)
                else:
                    self.drag_kind = 'brush'
                    self.stroke = [point]
                    self.stroke_alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
                    if self.brush == 'light':
                        self.stroke_moved.emit(tuple(self.stroke))
            elif self.mode == 'split':
                self.drag_kind = 'split'
                self.split = point[0]
            elif self.zoom > 1.:
                self.drag_kind = 'pan'
                self.drag_start = event.position() - self.pan
        self.update()

    def mouseMoveEvent(self, event):
        seen = event.position()                     # where the pointer is in the widget (panning goes by this)
        self.pointer = self.virtual_pos(seen)       # where it is for the tools
        if self.guide_draw:
            self._guide_move(seen)
            return
        if self.crop_edit is not None:
            from .crop import drag
            if self.crop_drag is not None:
                handle, start, window = self.crop_drag
                box = self.frame_rect()
                moved = event.position() - start
                dx, dy = moved.x() / box.width(), moved.y() / box.height()
                if self.geometry.constrain or self.geometry.angle:      # (as when an angle or a ratio is chosen)
                    self.crop_edit = drag_crop(window, handle, dx, dy, self.crop_ratio, self.geometry,
                                               self.native_size.width(), self.native_size.height())
                else:
                    self.crop_edit = drag(window, handle, dx, dy, self.crop_ratio)
                self.update()
            else:
                shapes = {'move': Qt.CursorShape.SizeAllCursor, 'l': Qt.CursorShape.SizeHorCursor, 'r': Qt.CursorShape.SizeHorCursor,
                          't': Qt.CursorShape.SizeVerCursor, 'b': Qt.CursorShape.SizeVerCursor, 'tl': Qt.CursorShape.SizeFDiagCursor,
                          'br': Qt.CursorShape.SizeFDiagCursor, 'tr': Qt.CursorShape.SizeBDiagCursor, 'bl': Qt.CursorShape.SizeBDiagCursor}
                self.setCursor(QCursor(shapes.get(self._crop_handle(event.position()), Qt.CursorShape.ArrowCursor)))
            return
        if self.light_gizmo is not None and self.light_gizmo.move(self.pointer):
            return
        point = self.image_point(seen)
        if self.people_press is not None and (seen - self.people_press[0]).manhattanLength() > 5:
            began, self.people_press = self.people_press[0], None
            if self.mode == 'split':
                self.drag_kind = 'split'
            elif self.zoom > 1.:
                self.drag_kind, self.drag_start = 'pan', began - self.pan
        if self.drag_kind == 'pan':
            self.pan = seen - self.drag_start
        elif self.drag_kind == 'split':
            box = self.photo_rect()
            self.split = min(.98, max(.02, (self.pointer.x() - box.x()) / box.width()))
        elif self.drag_kind == 'light_mask':
            box = self.photo_rect()
            self.light_end = (min(1., max(0., (self.pointer.x() - box.x()) / box.width())),
                              min(1., max(0., (self.pointer.y() - box.y()) / box.height())))
            self.light_mask_drawing.emit((self.light_start, self.light_end))
        elif self.drag_kind == 'light_edit':
            held = self._light_held()
            if held != self.light_edit:
                self.light_edit, self.light_went = held, True
                self.light_mask_moving.emit(held)
        elif self.drag_kind is None and not event.buttons():
            # Over a part of the selected gradient that can be taken hold of, the pointer says so.
            over = self._light_part(seen) is not None
            if over != self._light_hover:
                self._light_hover = over
                if over:
                    self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
                elif not self.pick_color and not self.draw_light:
                    self.unsetCursor()
        elif self.drag_kind == 'brush' and point != self.stroke[-1] and point is not None:
            self.stroke.append(point)
            if self.brush == 'light':
                self.stroke_moved.emit(tuple(self.stroke))
        self.update()

    def mouseReleaseEvent(self, event):
        if self.guide_draw:
            if event.button() == Qt.MouseButton.LeftButton:
                self._guide_release()
            return
        if (self.drag_kind is not None or self.crop_drag is not None) and event.button() != self.drag_button:
            return                                  # another button than the one that holds something
        if self.crop_edit is not None:
            if self.crop_drag is not None and self.crop_edit != self.crop_drag[2]:
                self.crop_drawn.emit(self.crop_edit)
            self.crop_drag = None
            return
        if self.light_gizmo is not None and self.light_gizmo.release(self._virtual_event(event)):
            return
        if self.people_press is not None and event.button() == Qt.MouseButton.LeftButton:
            point, self.people_press = self.people_press[1], None
            if self.people is not None:
                self.people.pick(point)
        elif self.drag_kind == 'brush' and event.button() == Qt.MouseButton.LeftButton:
            self.stroke_done.emit(tuple(self.stroke))
            self.stroke = []
        elif self.drag_kind == 'light_mask' and event.button() == Qt.MouseButton.LeftButton:
            self.light_mask_drawn.emit((self.light_start, self.light_end))
            self.light_start = self.light_end = None
        elif self.drag_kind == 'light_edit' and event.button() == Qt.MouseButton.LeftButton:
            held, grabbed = self.light_edit, self.light_grab
            self.light_grab = self.light_edit = None
            self._light_hover = False
            # (3.3: also when it was brought back to where it was: its steps are an edit that has to end)
            if held is not None and (held != grabbed[1:3] or self.light_went):
                self.light_mask_moved.emit(held)
        self.drag_kind = None
        if not self.pick_color and not self.draw_light:
            self.unsetCursor()
        self.update()

    def event(self, event):
        # Delete and Backspace are the window's "delete photo" keys. While the lines of Guided Upright are being
        # drawn they belong to the lines: the canvas takes the key before the window's shortcut sees it.
        if (event.type() == QEvent.Type.ShortcutOverride and self.guide_draw
                and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)):
            event.accept()
            return True
        if touchpad.owned(event):
            spread = touchpad.pinch(self, event)
            if spread is not None and not self.before.isNull() and self.drag_kind is None and not (
                    self.light_gizmo is not None and self.light_gizmo.drag):
                self.zoom_to(self.zoom * spread[0], spread[1])
            event.accept()
            return True
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            # The window was moved to a screen of another scale (or the scale was changed): no resize comes with it.
            # 100 % was 50 % or 200 % from then on, and the photo stayed as coarse as the former screen needed.
            handled = super().event(event)
            self._keep_zoom()
            return handled
        return super().event(event)

    def keyPressEvent(self, event):
        if self.guide_draw and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_guide()                     # (never the photo while lines are being drawn)
            return
        if event.key() == Qt.Key.Key_Escape and self.light_gizmo is not None and self.light_gizmo.drag:
            self.light_gizmo.finish(cancel=True)
            return
        if event.key() == Qt.Key.Key_Escape and (self.pick_color or self.draw_light or self.brush == 'light'
                                                  or self.drag_kind == 'light_edit'):
            self.grade_tool_cancelled.emit()
        else:
            super().keyPressEvent(event)

    def leaveEvent(self, _event):
        self.pointer = None
        self.update()

    def wheelEvent(self, event):
        if self.light_gizmo is not None and self.light_gizmo.drag:
            event.accept()
            return
        if self.before.isNull():
            return
        slid = touchpad.slide(event)
        if slid is not None:
            self._slide(slid)
            event.accept()
            return
        if (self.wheel_tool is not None and not event.modifiers() & Qt.KeyboardModifier.ControlModifier
                and self.wheel_tool(event)):            # 3.3: the size or the feather of the brush; Ctrl+wheel zooms
            event.accept()
            return
        change = 1.19 ** (event.angleDelta().y() / 120)
        self.zoom_to(self.zoom * change, event.position())
        event.accept()

    def _slide(self, step):
        """Two fingers on a touchpad take the photo along, as far as its edges. (Not while the mouse holds something.)"""
        if self.drag_kind is not None or self.crop_drag is not None:
            return
        frame, (x0, y0, x1, y1) = self.frame_rect(), self._window()
        pan = QPointF(touchpad.held_back(self.pan.x(), step.x(), (x1 - x0) * frame.width(), self.width()),
                      touchpad.held_back(self.pan.y(), step.y(), (y1 - y0) * frame.height(), self.height()))
        if pan != self.pan:
            self.pan = pan
            self.update()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        files = [entry.toLocalFile() for entry in event.mimeData().urls() if entry.isLocalFile()]
        if files:
            self.photos_dropped.emit(files)
            event.acceptProposedAction()
