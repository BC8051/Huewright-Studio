"""Point curves, a color wheel, and scopes for the native editor."""
from dataclasses import dataclass
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QConicalGradient, QImage, QPainter, QPen, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QWidget

from . import zone_scope
from .i18n import tr
from .curves import IDENTITY, evaluate_curve

CURVE_COLORS = ('#e7b678', '#f0efeb', '#ec848b', '#7ad2a0', '#83b7ec')
SCOPE_SIZE = 208
LUMA = np.array([.2126, .7152, .0722], dtype=np.float32)
PRIMARIES = (
    ('R', (1., 0., 0.), '#fc817d'), ('Mg', (1., 0., 1.), '#dd8edc'),
    ('B', (0., 0., 1.), '#83acfb'), ('Cy', (0., 1., 1.), '#7adbe1'),
    ('G', (0., 1., 0.), '#8bd799'), ('Y', (1., 1., 0.), '#e8cd84'),
)


def _chroma(rgb, y):
    return (rgb[..., 2] - y) / 1.8556, (rgb[..., 0] - y) / 1.5748


@dataclass(frozen=True)
class ScopeData:
    histogram: np.ndarray
    waveform: np.ndarray
    parade: tuple[np.ndarray, ...]
    vectors: np.ndarray
    blacks: float
    whites: float

    SIDE = 560                      # the scopes count a frame of at most this size

    @classmethod
    def step(cls, shape):
        """Every which pixel of a frame of `shape` is counted."""
        return max(1, math.ceil(max(shape[:2]) / cls.SIDE))

    @classmethod
    def sample(cls, image):
        step = cls.step(image.shape)
        sampled = image[::step, ::step]
        rgb = sampled.astype(np.float32) / 65535.
        y = rgb @ LUMA
        n = SCOPE_SIZE
        column = np.minimum(n - 1, np.arange(rgb.shape[1]) * n // rgb.shape[1])

        def density(signal):
            rows = np.rint((1 - signal) * (n - 1)).astype(np.int32)
            return np.bincount((rows * n + column).ravel(), minlength=n*n).reshape(n, n)

        cb, cr = _chroma(rgb, y)
        vx = np.rint(np.clip(cb + .5, 0, 1) * (n - 1)).astype(np.int32)
        vy = np.rint(np.clip(.5 - cr, 0, 1) * (n - 1)).astype(np.int32)
        vectors = np.bincount((vy * n + vx).ravel(), minlength=n*n).reshape(n, n)
        histogram = np.stack([np.bincount((channel >> 8).ravel(), minlength=256)
                              for channel in np.moveaxis(sampled, -1, 0)])
        return cls(histogram, density(y), tuple(density(rgb[..., i]) for i in range(3)), vectors,
                   float(np.all(sampled == 0, axis=2).mean()),
                   float(np.any(sampled == 65535, axis=2).mean()))


def _pixel(point, box):
    return QPointF(box.left() + point[0] * box.width(), box.bottom() - point[1] * box.height())


def _grid(painter, box):
    painter.setPen(QPen(QColor('#34383b'), 1))
    for fraction in (0., .25, .5, .75, 1.):
        row = box.top() + fraction * box.height()
        col = box.left() + fraction * box.width()
        painter.drawLine(QPointF(box.left(), row), QPointF(box.right(), row))
        painter.drawLine(QPointF(col, box.top()), QPointF(col, box.bottom()))


def _graph(painter, box, x, y, color, weight=1.):
    painter.setPen(QPen(QColor(color), weight))
    painter.drawPolyline([_pixel((a, b), box) for a, b in zip(x, y)])


# 3.3: what lies under each curve of an RGB histogram is filled with a dark tint of its channel and the three are
# ADDED: the three tints sum to a neutral grey, two of them to their mix (red + green: olive yellow …), as
# Lightroom draws its histogram. One polygon a channel; nothing is worked out for the overlaps.
HISTOGRAM_FILLS = ((60, 16, 16), (16, 60, 16), (16, 16, 60))


def fill_curves(painter, curves, base, fills=HISTOGRAM_FILLS):
    """Fill under each of `curves` (lists of QPointF, left to right) down to the row `base`, added together."""
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)      # the line drawn on top is the smooth edge
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    for points, fill in zip(curves, fills):
        painter.setBrush(QColor(*fill))
        painter.drawPolygon(QPolygonF([QPointF(points[0].x(), base), *points, QPointF(points[-1].x(), base)]))
    painter.restore()


class CurveEditor(QWidget):
    changed = Signal(object)
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(205)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('色調曲線控制點')
        self.setToolTip('拖曳端點可調整黑點和白點的輸入與輸出。點一下加入控制點，按 Delete 或右鍵移除。')
        self.points = IDENTITY
        self.channel = 0
        self.selected = None
        self.dragging = False
        self.before_drag = IDENTITY
        self.histogram = None

    def set_curve(self, channel, points):
        if self.channel != channel or (self.points != points and not self.dragging):
            self.selected = None
        self.channel, self.points = channel, points
        self.update()

    def plot(self):
        return QRectF(self.rect()).adjusted(12, 12, -12, -22)

    def _update_points(self, points):
        if self.points != points:
            self.points = points
            self.changed.emit(points)
        self.update()

    def _position(self, position):
        box = self.plot()
        return float(np.clip((position.x() - box.left()) / box.width(), 0, 1)), float(
            np.clip((box.bottom() - position.y()) / box.height(), 0, 1))

    def _move_point(self, position):
        if self.selected is None:
            return
        x, y = self._position(position)
        index = self.selected
        left = self.points[index - 1][0] + .012 if index else 0.
        right = self.points[index + 1][0] - .012 if index + 1 < len(self.points) else 1.
        # Imported curves can already have closer points. Keep the selected point movable.
        x = float(np.clip(x, min(left, self.points[index][0]), max(right, self.points[index][0])))
        points = list(self.points)
        points[index] = (round(x, 4), round(y, 4))
        self._update_points(tuple(points))

    def _remove_point(self):
        index = self.selected
        if index is not None and 0 < index < len(self.points) - 1:
            self.selected = None
            self._update_points(self.points[:index] + self.points[index + 1:])

    def mousePressEvent(self, event):
        position = event.position()
        box = self.plot()
        if not box.adjusted(-7, -7, 7, 7).contains(position):
            return
        distances = [(_pixel(point, box) - position).manhattanLength() for point in self.points]
        nearest = min(range(len(self.points)), key=distances.__getitem__)
        self.selected = nearest if distances[nearest] < 13 else None
        self.update()
        if event.button() == Qt.MouseButton.RightButton:
            self._remove_point()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.before_drag = self.points
            if self.selected is None:
                x, y = self._position(position)
                index = int(np.searchsorted([point[0] for point in self.points], x))
                if (len(self.points) >= 20 or index in (0, len(self.points))
                        or min(x - self.points[index-1][0], self.points[index][0] - x) < .024):
                    return
                self.dragging = True
                self.selected = index
                self._update_points(self.points[:index] + ((round(x, 4), round(y, 4)),) + self.points[index:])
            else:
                self.dragging = True

    def mouseMoveEvent(self, event):
        if self.dragging:
            self._move_point(event.position())

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            self._move_point(event.position())
            self.dragging = False
            self.finished.emit()

    def let_go(self):
        """End a drag where it is, as if the button had been let go."""
        if self.dragging:
            self.dragging = False
            self.finished.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._remove_point()
        elif event.key() == Qt.Key.Key_Escape and self.dragging:
            self._update_points(self.before_drag)
            self.dragging = False
            self.finished.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = self.plot()
        painter.fillRect(self.rect(), QColor('#111315'))
        if self.histogram is not None:
            counts = self.histogram[self.channel - 2] if self.channel >= 2 else self.histogram.sum(axis=0)
            curve = np.sqrt(counts[::2])
            curve = curve / max(1., curve.max()) * .56
            _graph(painter, box, np.linspace(0, 1, len(curve)), curve, '#495155')
        _grid(painter, box)
        painter.setPen(QPen(QColor('#64696d'), 1, Qt.PenStyle.DashLine))
        painter.drawLine(box.bottomLeft(), box.topRight())
        x = np.linspace(0, 1, 220, dtype=np.float32)
        color = CURVE_COLORS[self.channel]
        _graph(painter, box, x, evaluate_curve(self.points, x), color, 2.)
        painter.setPen(QPen(QColor(color), 1.6))
        for index, point in enumerate(self.points):
            painter.setBrush(QColor('#f5eddf') if index == self.selected else QColor('#1b1d20'))
            painter.drawEllipse(_pixel(point, box), 4.4, 4.4)
        painter.setPen(QColor('#b1b8bd'))
        if self.selected is not None and self.selected < len(self.points):
            value = self.points[self.selected]
            text = f'輸入 {value[0] * 100:.1f}   輸出 {value[1] * 100:.1f}'
        else:
            text = '輸入 0–100'
        painter.drawText(QRectF(box.left(), box.bottom() + 3, box.width(), 16),
                         Qt.AlignmentFlag.AlignCenter, tr(text))


class ColorWheel(QWidget):
    changed = Signal(float, float)
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(138)
        self.setAccessibleName('顏色分級色輪')
        self.hue = self.saturation = 0.
        self.dragging = False

    def set_color(self, hue, saturation):
        self.hue, self.saturation = hue, saturation
        self.update()

    def geometry_for_plot(self):
        return QRectF(self.rect()).center(), max(1., min(self.width(), self.height()) * .5 - 10.)

    def _pick(self, position):
        center, radius = self.geometry_for_plot()
        vector = position - center
        distance = math.hypot(vector.x(), vector.y())
        hue = round(math.degrees(math.atan2(-vector.y(), vector.x()))) % 360 if distance else self.hue
        saturation = round(min(1., distance / radius) * 100) / 100
        self.set_color(hue, saturation)
        self.changed.emit(float(hue), saturation)

    def mousePressEvent(self, event):
        center, radius = self.geometry_for_plot()
        pos = event.position() - center
        if event.button() == Qt.MouseButton.LeftButton and math.hypot(pos.x(), pos.y()) <= radius + 7:
            self.dragging = True
            self._pick(event.position())

    def mouseMoveEvent(self, event):
        if self.dragging:
            self._pick(event.position())

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            self.dragging = False
            self.finished.emit()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center, radius = self.geometry_for_plot()
        wheel = QConicalGradient(center, 0.)
        for index in range(13):
            wheel.setColorAt(index / 12., QColor.fromHsvF((index % 12) / 12., .78, .90))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(wheel)
        painter.drawEllipse(center, radius, radius)
        fade = QRadialGradient(center, radius)
        fade.setColorAt(0., QColor('#414348'))
        fade.setColorAt(.20, QColor(65, 67, 72, 208))
        fade.setColorAt(1., QColor(65, 67, 72, 0))
        painter.setBrush(fade)
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QPen(QColor(235, 235, 235, 110), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius, radius)
        angle = math.radians(self.hue)
        point = center + QPointF(math.cos(angle), -math.sin(angle)) * self.saturation * radius
        painter.setPen(QPen(QColor('#101113'), 4))
        painter.drawEllipse(point, 6, 6)
        painter.setPen(QPen(QColor('#f5efe4'), 1.8))
        painter.drawEllipse(point, 6, 6)


class ColorScopes(QWidget):
    zone_hovered = Signal()                 # 3.3: the pointer is over another zone of 明暗分區, or over none
    clip_clicked = Signal()                 # 3.3: a corner triangle of the histogram was pressed (亮暗溢位)
    CORNER = 11                             # the side of the square a corner triangle lies in

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(140)
        self.setAccessibleName('影像訊號示波器')
        self.mode = 'histogram'
        self.data = None
        self._trace_images = ()
        # 3.3, the scope 明暗分區 (zone_scope): the picture as it is shown, and what was counted of it
        self.shown = None                   # (the frame's sample, geometry, crop, that sample as shown, faces)
        self.zones = None                   # zone_scope.ZoneData of `shown`; made when the scope is looked at
        self.hover = None                   # the zone under the pointer
        self._faces = zone_scope.Faces()
        self.clip_shown = False             # 亮暗溢位 is on: the triangles are framed
        self.setMouseTracking(True)

    def set_mode(self, mode):
        self.mode = mode
        self.setMinimumHeight(196 if mode == 'zones' else 140)
        self._prepare_traces()
        self._hover(None)
        self.setToolTip('')
        self.update()

    def set_shown(self, frame, geometry, crop, shown, faces=None):
        """The picture as the canvas shows it: `frame`, a regular sample of the developed frame (RGB16), through
        `geometry` and inside `crop` is `shown`; `faces`: the faces an analysis has found (rows x, y, width,
        height in fractions of the frame) or None. Nothing is counted until 明暗分區 is the scope in view."""
        self.shown, self.zones = (frame, geometry, crop, shown, faces), None
        if self.mode == 'zones':
            self.update()

    def zone_data(self):
        if self.zones is None and self.shown is not None:
            frame, geometry, crop, shown, faces = self.shown
            self.zones = zone_scope.ZoneData.of(shown, self._faces.lightness(faces, frame.shape, geometry, crop, shown))
        return self.zones

    def set_clip_shown(self, shown):
        self.clip_shown = bool(shown)
        self.update()

    def corners(self):
        """The squares of the two triangles in the top corners of the histogram: pure black, at the limit."""
        box = QRectF(self.rect()).adjusted(24, 8, -10, -10)
        side = self.CORNER
        return (QRectF(box.left() + 2, box.top() + 2, side, side), QRectF(box.right() - side - 2, box.top() + 2, side, side))

    def _corner(self, position):
        if self.mode != 'histogram' or self.data is None:
            return None
        return next((index for index, square in enumerate(self.corners())
                     if square.adjusted(-3, -3, 3, 3).contains(position)), None)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._corner(event.position()) is not None:
            self.clip_clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def _triangles(self, painter):
        """Lit when the picture has such pixels, framed while 亮暗溢位 marks them on the photo; a press toggles that."""
        for square, share in zip(self.corners(), (self.data.blacks, self.data.whites)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#f0efeb' if share > 0 else '#4a5054'))
            painter.drawPolygon(QPolygonF([QPointF(square.left() + 1.5, square.bottom() - 2.5),
                                           QPointF(square.center().x(), square.top() + 2.5),
                                           QPointF(square.right() - 1.5, square.bottom() - 2.5)]))
            if self.clip_shown:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor('#aab6ba'), 1))
                painter.drawRect(square)

    def marked(self):
        """The zone to mark on the photo, or None."""
        return self.hover if self.mode == 'zones' and self.shown is not None else None

    def _hover(self, zone):
        if zone != self.hover:
            self.hover = zone
            self.update()
            self.zone_hovered.emit()

    def mouseMoveEvent(self, event):
        if self.mode == 'histogram':
            corner = self._corner(event.position())
            self.setToolTip('' if corner is None else tr(('全黑的地方：按一下，在照片上標出亮暗溢位。',
                                                          '到頂的地方：按一下，在照片上標出亮暗溢位。')[corner]))
        elif self.mode != 'zones':
            self.setToolTip('')
        if self.mode == 'zones':
            place = event.position()
            data = self.zone_data()
            self._hover(zone_scope.zone_at(self.rect(), self.font(), place, data))
            face = zone_scope.face_at(self.rect(), self.font(), data, place)
            whole = (zone_scope.sentence(data) if zone_scope.sentence_at(self.rect(), self.font(), data, place)
                     and zone_scope.cut(self.rect(), self.font(), data) else '')        # (the sentence, where it is cut)
            self.setToolTip('' if data is None else zone_scope.face_tip(data, face) if face is not None
                            else zone_scope.zone_tip(data, self.hover) if self.hover is not None else whole)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover(None)
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._hover(None)
        super().hideEvent(event)

    def set_data(self, data):
        self.data = data
        if data is None:
            self.shown = self.zones = None          # (no photo: nothing of the last one stays)
        self._prepare_traces()
        self.update()

    def _prepare_traces(self):
        # Convert density arrays once per data/mode change, never during resize.
        self._trace_images = ()
        if self.data is None:
            return
        teal = (130, 221, 199)
        if self.mode == 'waveform':
            self._trace_images = (self._trace_image(self.data.waveform, teal),)
        elif self.mode == 'parade':
            self._trace_images = tuple(
                self._trace_image(samples, color)
                for samples, color in zip(self.data.parade, ((239, 132, 141),
                                                             (122, 210, 160),
                                                             (131, 183, 236))))
        elif self.mode == 'vector':
            self._trace_images = (self._trace_image(self.data.vectors, teal),)


    @staticmethod
    def _trace_image(samples, color):
        counts = np.log1p(samples)
        alpha = (counts / max(1., counts.max()) * 255).astype(np.uint8)
        rgba = np.empty((*alpha.shape, 4), np.uint8)
        rgba[..., :3] = color
        rgba[..., 3] = alpha
        return QImage(rgba.data, alpha.shape[1], alpha.shape[0], rgba.strides[0],
                      QImage.Format.Format_RGBA8888).copy()

    def _vectors(self, painter, box):
        size = min(box.width(), box.height()) - 8
        area = QRectF(0, 0, size, size)
        area.moveCenter(box.center())
        center = area.center()
        painter.setPen(QPen(QColor('#373d41'), 1))
        for radius in (.19, .36, .5):
            painter.drawEllipse(center, size * radius, size * radius)
        painter.drawLine(QPointF(area.left(), center.y()), QPointF(area.right(), center.y()))
        painter.drawLine(QPointF(center.x(), area.top()), QPointF(center.x(), area.bottom()))
        cb, cr = _chroma(np.array([.73, .48, .36]), .524)
        direction = QPointF(cb, -cr) * size * .42 / math.hypot(cb, cr)
        painter.setPen(QPen(QColor('#826748'), 1, Qt.PenStyle.DotLine))
        painter.drawLine(center, center + direction)
        if self._trace_images:
            painter.drawImage(area, self._trace_images[0])
        for name, rgb, color in PRIMARIES:
            rgb = np.array(rgb)
            cb, cr = _chroma(rgb, rgb @ LUMA)
            point = center + QPointF(cb, -cr) * size * .77
            painter.setPen(QPen(QColor(color), 1))
            painter.drawRect(QRectF(point.x() - 3, point.y() - 3, 6, 6))
            painter.drawText(point + QPointF(5, 4), name)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#111315'))
        if self.mode == 'zones':
            zone_scope.paint(painter, self.rect(), self.zone_data(), self.hover)
            return
        box = QRectF(self.rect()).adjusted(24, 8, -10, -10)
        if self.mode == 'vector':
            self._vectors(painter, box)
            return
        _grid(painter, box)
        if self.mode != 'histogram':
            painter.setPen(QColor('#aab6ba'))
            painter.drawText(QPointF(1, box.top() + 8), '100')
            painter.drawText(QPointF(11, box.bottom()), '0')
        if self.data is None:
            return
        if self.mode == 'waveform':
            if self._trace_images:
                painter.drawImage(box, self._trace_images[0])
        elif self.mode == 'parade':
            width = box.width() / 3
            for index, image in enumerate(self._trace_images):
                painter.drawImage(QRectF(box.left() + width * index, box.top(), width - 2, box.height()), image)
        else:
            counts = np.sqrt(self.data.histogram[:, ::2])
            counts /= max(1., counts.max())
            x = np.linspace(0, 1, counts.shape[1])
            curves = [[_pixel((a, b), box) for a, b in zip(x, curve * .96)] for curve in counts]
            fill_curves(painter, curves, box.bottom())
            for points, color in zip(curves, CURVE_COLORS[2:]):
                painter.setPen(QPen(QColor(color), 1.55))
                painter.drawPolyline(points)
            self._triangles(painter)
