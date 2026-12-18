"""Qt desktop controls and an interactive original/edited photo view."""
import logging
import math

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QColorSpace, QCursor, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QSizePolicy, QSlider,
                               QVBoxLayout, QWidget)

from .buffers import owned_rgb16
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
QProgressBar { background: #24272a; border: 0; border-radius: 2px; height: 4px; text-align: center; }
QProgressBar::chunk { background: #dfaa70; border-radius: 2px; }
QToolTip { background: #2e3033; color: #f1ebe3; border: 1px solid #55565a; }
'''

def label(text='', role='', wrap=False):
    widget = QLabel(text)
    widget.setWordWrap(wrap)
    if role:
        widget.setObjectName(role)
    return widget

def photo_pixmap(values, max_side=None):
    rgb = np.ascontiguousarray((values >> 8).astype(np.uint8))
    h, w = rgb.shape[:2]
    image = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    pix = QPixmap.fromImage(image)
    if max_side and max(w, h) > max_side:
        pix = pix.scaled(QSize(max_side, max_side), Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return pix

def photo_image(values):
    # Input may be a strided crop. Copy directly into a contiguous RGBX64
    # staging array and detach QImage before that staging array leaves scope.
    if (values.ndim != 3 or values.shape[2] != 3 or
            values.dtype != np.dtype(np.uint16) or min(values.shape[:2]) < 1):
        raise ValueError('Invalid RGB16 preview buffer.')
    h, w = values.shape[:2]
    rgba = np.empty((h, w, 4), dtype=np.uint16)
    rgba[..., :3] = values
    rgba[..., 3] = 65535
    image = QImage(rgba.data, w, h, rgba.strides[0], QImage.Format.Format_RGBX64).copy()
    if image.isNull():
        raise MemoryError("Could not allocate the preview image.")
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    return image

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


class Knob(QWidget):
    changed = Signal()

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
        self.box.setFixedWidth(54)
        self.box.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.box.installEventFilter(self)
        self.box.lineEdit().installEventFilter(self)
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
        if event.type() == QEvent.Type.ShortcutOverride:
            editor = self.box.lineEdit()
            if ((event.matches(QKeySequence.StandardKey.Undo) and not editor.isUndoAvailable())
                    or (event.matches(QKeySequence.StandardKey.Redo) and not editor.isRedoAvailable())):
                # Forward the shortcut to the window when there's no text edit to revert.
                event.ignore()
                return True
        return super().eventFilter(watched, event)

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
            self.box.setValue(self.slider.value() / self.divisor)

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

    def set_values(self, rgb):
        if rgb is None:
            self.counts = None
        else:
            samples = rgb[::4, ::4].reshape(-1, 3)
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
        for index, color in enumerate(('#ed867d', '#91c69d', '#8fb0e3')):
            painter.setPen(QPen(QColor(color), 1.35))
            path = [QPointF(1 + x * w / 63, h - 1 - y * (h - 5) / maximum)
                    for x, y in enumerate(self.counts[index])]
            painter.drawPolyline(path)

class DetailImage:
    """Long-lived RGB16 pixels, with a detached Qt tile prepared outside paintEvent."""

    def __init__(self, pixels):
        self.pixels = owned_rgb16(pixels)
        self.region = QRect()
        self.image = QImage()
        self.failed = False

    def _geometry(self, box, visible):
        height, width = self.pixels.shape[:2]
        if box.isEmpty() or visible.isEmpty():
            return QRectF(), QRect()
        sx, sy = width / box.width(), height / box.height()
        area = QRectF((visible.x() - box.x()) * sx, (visible.y() - box.y()) * sy,
                      visible.width() * sx, visible.height() * sy)
        bounds = QRect(0, 0, width, height)
        requested = area.toAlignedRect().adjusted(-2, -2, 2, 2).intersected(bounds)
        return area, requested

    def ready_for(self, box, visible):
        _, requested = self._geometry(box, visible)
        return (not requested.isEmpty() and not self.image.isNull()
                and self.region.contains(requested))

    def prepare(self, box, visible):
        """Return True only when a new, fully detached tile is published."""
        if self.failed:
            return False
        _, requested = self._geometry(box, visible)
        if requested.isEmpty() or self.ready_for(box, visible):
            return False
        height, width = self.pixels.shape[:2]
        region = requested.adjusted(-48, -48, 48, 48).intersected(QRect(0, 0, width, height))
        x, y, w, h = region.getRect()
        if w < 1 or h < 1:
            return False
        try:
            image = photo_image(self.pixels[y:y+h, x:x+w])
        except (ValueError, RuntimeError, MemoryError, OverflowError):
            self.failed = True
            logging.exception('Full-resolution preview tile preparation failed')
            return False
        # Commit the geometry only after the image has been allocated successfully.
        self.image, self.region = image, region
        return True

    def draw(self, painter, box, visible):
        # No NumPy reads, writes or foreign-buffer wrapping from Qt paintEvent.
        area, requested = self._geometry(box, visible)
        if requested.isEmpty() or self.image.isNull() or not self.region.contains(requested):
            return False
        painter.drawImage(visible, self.image, area.translated(-self.region.x(), -self.region.y()))
        return True


class Canvas(QWidget):
    stroke_done = Signal(object)
    sample_chosen = Signal(object)
    zoom_changed = Signal(float)
    photos_dropped = Signal(object)
    color_picked = Signal(object)
    light_mask_drawn = Signal(object)
    grade_tool_cancelled = Signal()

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
        self.drag_start = QPointF()
        self.pick_color = False
        self.draw_light = None
        self.light_outline = None
        self.light_gizmo = None
        self.lens_panel = None
        self.rays_panel = None
        self.light_start = self.light_end = None
        self.setMinimumSize(340, 240)

    def set_images(self, before, after, native_size=None):
        self._detail_tiles.stop()
        self.before = before
        self.after = after
        self.detail_before = None
        self.detail_after = None
        self.native_size = QSize(*native_size) if native_size else before.size()
        self.update()

    def _fit_scale(self):
        if self.native_size.isEmpty():
            return 1.
        return min(max(10, self.width() - 32) / self.native_size.width(),
                   max(10, self.height() - 32) / self.native_size.height())

    def native_scale(self):
        return self._fit_scale() * self.zoom * self.devicePixelRatioF()

    def needs_detail(self):
        if self.before.isNull() or self.native_size == self.before.size():
            return False
        box = self.photo_rect()
        dpr = self.devicePixelRatioF()
        return (box.width() * dpr > self.before.width() * 1.02
                or box.height() * dpr > self.before.height() * 1.02)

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
        if self.before.isNull():
            return QRectF()
        width, height = self.native_size.width(), self.native_size.height()
        scale = self._fit_scale() * self.zoom
        w, h = width * scale, height * scale
        left = (self.width() - w) * .5 + self.pan.x()
        top = (self.height() - h) * .5 + self.pan.y()
        if self.one_to_one:
            dpr = self.devicePixelRatioF()
            left, top = round(left * dpr) / dpr, round(top * dpr) / dpr
        return QRectF(left, top, w, h)

    def image_point(self, pos):
        box = self.photo_rect()
        if not box.contains(pos):
            return None
        return ((pos.x() - box.x()) / box.width(), (pos.y() - box.y()) / box.height())

    def _view_point(self, pt, rect):
        return QPointF(rect.x() + pt[0] * rect.width(), rect.y() + pt[1] * rect.height())

    def _draw_tag(self, painter, x, y, text, *, right=False):
        text = tr(text)
        w = painter.fontMetrics().horizontalAdvance(text) + 16
        if right:
            x -= w
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(13, 14, 15, 184))
        painter.drawRoundedRect(QRectF(x, y, w, 24), 5, 5)
        painter.setPen(QColor('#f5ebdf'))
        painter.drawText(QRectF(x, y, w, 24), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_light_guide(self, painter, box):
        if self.draw_light and self.light_start is not None and self.light_end is not None:
            kind, start, end = self.draw_light, self.light_start, self.light_end
        elif self.light_outline is not None:
            kind, start, end = self.light_outline.kind, self.light_outline.start, self.light_outline.end
        else:
            return
        origin, stop = self._view_point(start, box), self._view_point(end, box)
        painter.setPen(QPen(QColor('#f5d39f'), 1.4, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if kind == 'radial':
            painter.drawEllipse(origin, max(abs(origin.x() - stop.x()), box.width() * .013),
                                max(abs(origin.y() - stop.y()), box.height() * .013))
        else:
            painter.drawLine(origin, stop)
        painter.setPen(QPen(QColor('#f5d39f'), 1.5))
        painter.setBrush(QColor(17, 19, 21, 180))
        painter.drawEllipse(origin, 4, 4)
        painter.drawEllipse(stop, 4, 4)

    def _prepare_detail_tiles(self):
        if self.before.isNull() or not self.needs_detail() or not self.isVisible():
            return
        box = self.photo_rect()
        visible = box.intersected(QRectF(self.rect()))
        if visible.isEmpty():
            return
        changed = False
        details = (self.detail_before, self.detail_after)
        for index, detail in enumerate(details):
            if detail is None or (index == 1 and detail is details[0]):
                continue
            changed = detail.prepare(box, visible) or changed
        if changed:
            self.update()

    @staticmethod
    def _draw_visible(painter, image, box, visible):
        if isinstance(image, DetailImage):
            image.draw(painter, box, visible)
            return
        if image.isNull() or box.isEmpty() or visible.isEmpty():
            return
        scale_x, scale_y = image.width() / box.width(), image.height() / box.height()
        area = QRectF((visible.x() - box.x()) * scale_x, (visible.y() - box.y()) * scale_y,
                      visible.width() * scale_x, visible.height() * scale_y)
        painter.drawImage(visible, image, area)

    def resizeEvent(self, event):
        super().resizeEvent(event)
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
        outside = box.intersected(QRectF(self.rect()))
        if outside.isEmpty():
            return
        painter.setClipRect(outside)
        after = self.after if not self.after.isNull() else self.before
        original = self.before
        if self.needs_detail():
            # During resize/pan keep the regular preview visible until the next
            # event-loop turn has prepared the currently visible detail crop.
            missing = False
            if self.detail_before is not None:
                if self.detail_before.ready_for(box, outside):
                    original = self.detail_before
                elif not self.detail_before.failed:
                    missing = True
            if self.detail_after is not None:
                if self.detail_after.ready_for(box, outside):
                    after = self.detail_after
                elif not self.detail_after.failed:
                    missing = True
            if missing and not self._detail_tiles.isActive():
                self._detail_tiles.start(0)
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
            if outside.width() > 125:
                self._draw_tag(painter, outside.left() + 9, outside.top() + 9, '原圖')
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
            if self.stroke:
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

    def mousePressEvent(self, event):
        if self.light_gizmo is not None and self.light_gizmo.press(event):
            return
        point = self.image_point(event.position())
        if event.button() == Qt.MouseButton.MiddleButton or (
                event.button() == Qt.MouseButton.RightButton and self.zoom > 1.):
            self.drag_kind = 'pan'
            self.drag_start = event.position() - self.pan
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
        elif event.button() == Qt.MouseButton.LeftButton and point:
            if self.pick_color:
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
            elif self.mode == 'split':
                self.drag_kind = 'split'
                self.split = point[0]
            elif self.zoom > 1.:
                self.drag_kind = 'pan'
                self.drag_start = event.position() - self.pan
        self.update()

    def mouseMoveEvent(self, event):
        self.pointer = event.position()
        if self.light_gizmo is not None and self.light_gizmo.move(self.pointer):
            return
        point = self.image_point(self.pointer)
        if self.drag_kind == 'pan':
            self.pan = self.pointer - self.drag_start
        elif self.drag_kind == 'split':
            box = self.photo_rect()
            self.split = min(.98, max(.02, (self.pointer.x() - box.x()) / box.width()))
        elif self.drag_kind == 'light_mask':
            box = self.photo_rect()
            self.light_end = (min(1., max(0., (self.pointer.x() - box.x()) / box.width())),
                              min(1., max(0., (self.pointer.y() - box.y()) / box.height())))
        elif self.drag_kind == 'brush' and point != self.stroke[-1] and point is not None:
            self.stroke.append(point)
        self.update()

    def mouseReleaseEvent(self, event):
        if self.light_gizmo is not None and self.light_gizmo.release(event):
            return
        if self.drag_kind == 'brush' and event.button() == Qt.MouseButton.LeftButton:
            self.stroke_done.emit(tuple(self.stroke))
            self.stroke = []
        elif self.drag_kind == 'light_mask' and event.button() == Qt.MouseButton.LeftButton:
            self.light_mask_drawn.emit((self.light_start, self.light_end))
            self.light_start = self.light_end = None
        self.drag_kind = None
        if not self.pick_color and not self.draw_light:
            self.unsetCursor()
        self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.light_gizmo is not None and self.light_gizmo.drag:
            self.light_gizmo.finish(cancel=True)
            return
        if event.key() == Qt.Key.Key_Escape and (self.pick_color or self.draw_light):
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
        change = 1.19 ** (event.angleDelta().y() / 120)
        self.zoom_to(self.zoom * change, event.position())
        event.accept()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        files = [entry.toLocalFile() for entry in event.mimeData().urls() if entry.isLocalFile()]
        if files:
            self.photos_dropped.emit(files)
            event.acceptProposedAction()
