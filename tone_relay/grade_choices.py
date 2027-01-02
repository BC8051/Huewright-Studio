"""Native swatches and photo-aligned thumbnails for the grading panel."""
import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QListWidget, QListWidgetItem, QToolButton, QWidget

from .ai_masks import FINE_LOST
from .color import as_float
from .i18n import tr


_SWATCHES = ('#d87879', '#df9669', '#e0bd69', '#76ae84', '#59b9b0', '#739ed3', '#a08ace', '#cb7daa')
_THUMB = QSize(68, 51)
_TEAL = np.array((76, 219, 188), dtype=np.float32)


class HueSwatches(QWidget):
    currentIndexChanged = Signal(int)

    def __init__(self, names):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self._buttons = QButtonGroup(self)
        for index, (name, color) in enumerate(zip(names, _SWATCHES)):
            item = QToolButton()
            item.setObjectName('HueSwatch')
            item.setFixedSize(27, 29)
            item.setAccessibleName(name)
            item.setToolTip(name)
            item.setCheckable(True)
            pixmap = QPixmap(32, 32)
            pixmap.fill(Qt.GlobalColor.transparent)
            with QPainter(pixmap) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                painter.drawEllipse(QRectF(2, 2, 28, 28))
            pixmap.setDevicePixelRatio(2.)
            item.setIcon(QIcon(pixmap))
            item.setIconSize(QSize(16, 16))
            self._buttons.addButton(item, index)
            layout.addWidget(item)
        layout.addStretch(1)
        self._buttons.button(0).setChecked(True)
        self._buttons.idToggled.connect(self._toggled)
        self.setStyleSheet('''
            QToolButton#HueSwatch { border: 1px solid #383f44; border-radius: 6px; background: #21272b; }
            QToolButton#HueSwatch:hover { border-color: #74848d; }
            QToolButton#HueSwatch:checked { border: 2px solid #ebb178; background: #332c25; }
            QToolButton#HueSwatch:focus { border-color: #f6c798; }
        ''')

    def _toggled(self, index, checked):
        if checked:
            self.currentIndexChanged.emit(index)

    def currentIndex(self):
        return self._buttons.checkedId()

    def setCurrentIndex(self, index):
        if item := self._buttons.button(index):
            item.setChecked(True)


def mask_type_icon(kind):
    """Show a selection symbol while its actual thumbnail is being calculated."""
    pixmap = QPixmap(_THUMB * 2)
    pixmap.fill(QColor('#151c20'))
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(_THUMB.width(), _THUMB.height())
        pen = QPen(QColor('#78c5b4'), 3.)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        if kind == 'person' or kind.startswith('person@'):      # (3.3: one person, or parts of him)
            painter.drawEllipse(QRectF(-9, -21, 18, 18))
            painter.drawArc(QRectF(-18, 1, 36, 33), 0, 180 * 16)
        elif kind == 'sky':
            curve = QPainterPath(QPointF(-23, 7))
            curve.cubicTo(-31, -9, -13, -19, -6, -10)
            curve.cubicTo(-1, -29, 22, -19, 20, -6)
            curve.cubicTo(36, -1, 24, 15, 15, 13)
            curve.lineTo(-15, 13)
            curve.quadTo(-22, 13, -23, 7)
            painter.drawPath(curve)
        elif kind == 'architecture':
            painter.drawRect(QRectF(-22, -18, 18, 34))
            painter.drawRect(QRectF(-4, -6, 24, 22))
            for x, y in ((-16, -9), (-16, 2), (4, 3)):
                painter.drawLine(QPointF(x, y), QPointF(x + 6, y))
        elif kind == 'vegetation':
            painter.drawEllipse(QRectF(-14, -22, 28, 26))
            painter.drawLine(QPointF(0, -8), QPointF(0, 19))
        elif kind == 'mountain':
            painter.drawPolyline([QPointF(-29, 15), QPointF(-8, -18), QPointF(6, 5), QPointF(13, -5), QPointF(28, 15)])
        elif kind in ('water', 'ground'):
            for y in (-10, 2, 14):
                line = QPainterPath(QPointF(-25, y))
                if kind == 'water':
                    line.cubicTo(-14, y - 9, -8, y + 9, 1, y)
                    line.cubicTo(9, y - 9, 15, y + 9, 25, y)
                else:
                    line.lineTo(25, y)
                painter.drawPath(line)
        elif kind == 'background':
            curve = QPainterPath(QPointF(-29, 13))
            curve.lineTo(-12, -7)
            curve.lineTo(0, 5)
            curve.lineTo(11, -11)
            curve.lineTo(28, 13)
            painter.drawPath(curve)
            painter.drawEllipse(QRectF(-24, -20, 10, 10))
        elif kind == 'radial':
            painter.drawEllipse(QRectF(-26, -15, 52, 30))
            painter.drawEllipse(QRectF(-14, -8, 28, 16))
        elif kind == 'brush':
            stroke = QPainterPath(QPointF(-25, 10))
            stroke.cubicTo(-12, -22, 2, 24, 25, -11)
            painter.setPen(QPen(QColor('#78c5b4'), 7., Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(stroke)
        elif kind == 'linear':
            for shift in (-9, 0, 9):
                painter.drawLine(QPointF(-22, shift + 9), QPointF(22, shift - 9))
        elif kind.startswith('colour@'):            # 3.3: a colour picked on the photo
            painter.drawEllipse(QRectF(-24, -12, 24, 24))
            painter.drawEllipse(QRectF(-8, -12, 24, 24))
            painter.drawEllipse(QRectF(8, -12, 16, 24))
        else:
            painter.drawEllipse(QRectF(-10, -10, 20, 20))
            for x in (-1, 1):
                for y in (-1, 1):
                    painter.drawLine(QPointF(24*x, 19*y), QPointF(24*x, 11*y))
                    painter.drawLine(QPointF(24*x, 19*y), QPointF(16*x, 19*y))
    pixmap.setDevicePixelRatio(2.)
    return QIcon(pixmap)


def mask_shape(mask):
    """What the coverage of a mask depends on besides the AI selections: not what it does to the photo."""
    return (mask.kind, mask.start, mask.end, mask.feather, mask.inverted,
            mask.operation, mask.operand, mask.strokes, mask.parts, mask.flipped, mask.angle)


class MaskThumbnails(QListWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName('MaskThumbnails')
        self.setAccessibleName('照片局部遮罩')
        self.setIconSize(_THUMB)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet('''
            QListWidget#MaskThumbnails { background: #1b2125; border: 1px solid #383f44; border-radius: 7px; }
            QListWidget#MaskThumbnails::item { margin: 1px 3px; padding: 2px 5px; border-radius: 5px; }
            QListWidget#MaskThumbnails::item:hover { background: #282f33; }
            QListWidget#MaskThumbnails::item:selected { background: #43332a; color: #ffd2aa; }
        ''')
        self._source = None
        self._appearance = None
        self._gray = None
        self._cached = []

    def set_masks(self, masks, labels, source, mattes, index=None, *, appearance=None):
        switched = source is not self._source
        self._source = source
        display = source if appearance is None else appearance
        if switched or display is not self._appearance:
            self._appearance = display
            self._gray = None
            self._cached.clear()
            if display is not None:
                h, w = display.shape[:2]
                ratio = min((_THUMB.width()*2 - 8) / w, (_THUMB.height()*2 - 8) / h)
                small = cv2.resize(display, (max(1, round(w * ratio)), max(1, round(h * ratio))),
                                   interpolation=cv2.INTER_AREA)
                self._gray = cv2.cvtColor(as_float(small), cv2.COLOR_RGB2GRAY) * 112. + 10.
        row = (0 if switched else self.currentRow()) if index is None else index
        with QSignalBlocker(self):
            while self.count() > len(masks):
                self.takeItem(self.count() - 1)
            del self._cached[len(masks):]
            for slot, mask in enumerate(masks):
                name = f'{tr(labels[mask.kind])} {getattr(mask, "number", 0) or slot + 1}'       # (3.3: mask_numbers.py)
                lost = bool(set(mask.ai_kinds) & mattes.get('_lost', frozenset()))
                if lost:                    # (3.0: made by the coarser network, the fine model is damaged or gone)
                    name += ' ⚠️'
                if slot == self.count():
                    entry = QListWidgetItem(name)
                    entry.setSizeHint(QSize(180, 58))
                    self.addItem(entry)
                else:
                    entry = self.item(slot)
                    if entry.text() != name:
                        entry.setText(name)
                entry.setToolTip(tr(FINE_LOST) if lost else name)
                matte = mattes.get(mask.kind) if mask.is_ai else None
                # 2.8: the AI selections of its operand and of its parts (compared one by one, by identity)
                others = tuple(mattes.get(kind) for kind in mask.ai_kinds if kind != mask.kind)
                signature = mask_shape(mask)
                if slot >= len(self._cached):
                    self._cached.append((None, None, ()))
                old, previous, previous_others = self._cached[slot]
                if (old != signature or previous is not matte or len(previous_others) != len(others)
                        or any(a is not b for a, b in zip(previous_others, others))):
                    entry.setIcon(self._thumbnail(mask, matte, mattes))
                    self._cached[slot] = (signature, matte, others)
            self.setCurrentRow(min(max(0, row), len(masks) - 1) if masks else -1)
        self.setVisible(bool(masks))
        if masks:
            self.setFixedHeight(min(238, 58*len(masks) + 6))

    def _thumbnail(self, mask, matte, mattes):
        if self._gray is None or (mask.is_ai and matte is None):
            return mask_type_icon(mask.kind)
        primary, operand = mask.matte_inputs(mattes)
        alpha = mask.coverage(self._gray.shape, matte=primary, operand=operand).astype(np.float32)[..., None]
        lifted = _TEAL * .69 + self._gray[..., None] * .34
        rgb = np.ascontiguousarray(np.clip(self._gray[..., None] * (1 - alpha) + lifted * alpha, 0, 255),
                                   dtype=np.uint8)
        h, w = rgb.shape[:2]
        tile = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
        width, height = _THUMB.width()*2, _THUMB.height()*2
        pixmap = QPixmap(width, height)
        pixmap.fill(QColor('#151c20'))
        with QPainter(pixmap) as painter:
            painter.drawImage((width - w)//2, (height - h)//2, tile)
        pixmap.setDevicePixelRatio(2.)
        return QIcon(pixmap)
