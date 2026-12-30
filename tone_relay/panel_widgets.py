"""Studio 2.4 develop-panel building blocks: collapsible sections, group sub-headings, segmented choices and
coloured slider tracks. The panel order and grouping follow the familiar Lightroom Develop workflow; the look
is Huewright's own (no third-party artwork)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .i18n import set_text, set_tooltip, tr


class Fold(QWidget):
    """A develop-panel section: a header row (title, ▾/▸) and a body. Click the header to open or close; the
    state is remembered per section. With `reset`, a category shows a 重設 button on its header that puts back
    only that category; a nested section (a sub-category inside another) resets on a double-click of its title."""
    toggled = Signal(bool)

    def __init__(self, title, key, settings: QSettings | None = None, *, expanded=True, reset=None, nested=False):
        super().__init__()
        self.setObjectName('Fold')
        self.key = key
        self.settings = settings
        self.reset = reset
        self.nested = nested
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = QPushButton()
        self.header.setObjectName('FoldHeaderSub' if nested else 'FoldHeader')
        self.header.setCheckable(True)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setAccessibleName(title)
        self.title = title
        tip = '按一下展開或收合' + ('；按兩下標題重設此區' if reset else '')
        set_tooltip(self.header, tip)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(4)
        head.addWidget(self.header, 1)
        self.reset_button = QPushButton('重設')
        self.reset_button.setObjectName('FoldReset')
        self.reset_button.setAccessibleName(f'重設 {title}')
        self.reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        set_tooltip(self.reset_button, '只重設這個類別，其他調整不變')
        self.reset_button.setVisible(reset is not None and not nested)
        if reset is not None:
            self.reset_button.clicked.connect(lambda: self.reset())
        head.addWidget(self.reset_button)
        outer.addLayout(head)
        self.body = QWidget()
        self.body.setObjectName('FoldBody')
        self.layout_ = QVBoxLayout(self.body)
        self.layout_.setContentsMargins(0 if nested else 2, 6, 0, 8 if nested else 12)   # sliders inside a
        # sub-category start where the category's own do
        self.layout_.setSpacing(7)
        outer.addWidget(self.body)
        rule = QFrame()
        rule.setObjectName('FoldRule')
        rule.setFixedHeight(1)
        rule.setVisible(not nested)
        outer.addWidget(rule)
        stored = settings.value(f'panel/{key}', None) if settings is not None else None
        open_ = expanded if stored is None else str(stored).lower() in ('true', '1')
        self.header.setChecked(open_)
        self._apply(open_)
        self.header.toggled.connect(self._toggled)
        self.header.mouseDoubleClickEvent = self._double_click

    def addWidget(self, widget, *args):
        self.layout_.addWidget(widget, *args)

    def addLayout(self, layout, *args):
        self.layout_.addLayout(layout, *args)

    def addSpacing(self, size):
        self.layout_.addSpacing(size)

    @property
    def expanded(self):
        return self.header.isChecked()

    def set_expanded(self, on):
        if self.header.isChecked() != on:
            self.header.setChecked(on)

    def _apply(self, on):
        # The whole caption is one message ('效果' alone is also the name of the edited view).
        set_text(self.header, ('▾  ' if on else '▸  ') + self.title)
        self.body.setVisible(on)

    def _toggled(self, on):
        self._apply(on)
        if self.settings is not None:
            self.settings.setValue(f'panel/{self.key}', on)
        self.toggled.emit(on)

    def _double_click(self, event):
        # The first click of the two opened or closed the section: the second does the same, as for any other
        # button, so that it is as it was (it stayed closed, over the sliders that had just been reset).
        QPushButton.mouseDoubleClickEvent(self.header, event)
        if self.reset is not None:
            self.reset()

    def retranslate(self):
        self._apply(self.expanded)


class SubHead(QLabel):
    """Group label inside a section (Lightroom: 白平衡 / 色調 / 外觀). Double-click resets the group."""

    def __init__(self, text, reset=None):
        super().__init__(text)
        self.setObjectName('SubHead')
        self.reset = reset
        if reset is not None:
            set_tooltip(self, '按兩下重設這一組')

    def mouseDoubleClickEvent(self, event):
        if self.reset is not None:
            self.reset()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class Segmented(QWidget):
    """A row of exclusive text choices (色相｜飽和度｜明亮度…)."""
    changed = Signal(int)

    def __init__(self, titles, name=''):
        super().__init__()
        self.setObjectName('Segmented')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for index, title in enumerate(titles):
            b = QPushButton(title)
            b.setObjectName('Segment')
            b.setCheckable(True)
            b.name_parts = tuple(filter(None, (name, title)))       # (each is translated for itself: i18n.localize)
            b.setAccessibleName(' '.join(b.name_parts))
            self.group.addButton(b, index)
            row.addWidget(b, 1)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.changed.emit)

    def index(self):
        return self.group.checkedId()

    def set_index(self, index):
        b = self.group.button(index)
        if b is not None:
            b.setChecked(True)


def track(knob, *stops):
    """Paint a knob's slider groove with a gradient (white balance, HSL), like a colour-aware develop panel."""
    n = len(stops) - 1
    parts = ', '.join(f'stop:{i / n:.3f} {c}' for i, c in enumerate(stops))
    knob.slider.setStyleSheet(
        'QSlider::groove:horizontal { height: 3px; border-radius: 1px; '
        f'background: qlineargradient(x1:0, y1:0, x2:1, y2:0, {parts}); }}'
        'QSlider::sub-page:horizontal { background: transparent; }')


HUE_TRACK = {   # display colours for the eight mixer bands (red … magenta)
    0: '#e5534b', 1: '#ee8a3c', 2: '#e8cf4a', 3: '#5cb85c', 4: '#4cc3c9', 5: '#4f79e0', 6: '#8e5bd6', 7: '#d655b4'}
NEIGHBOURS = {0: (7, 1), 1: (0, 2), 2: (1, 3), 3: (2, 4), 4: (3, 5), 5: (4, 6), 6: (5, 7), 7: (6, 0)}


def hue_track(knob, band, component):
    colour = HUE_TRACK[band]
    if component == 0:
        before, after = NEIGHBOURS[band]
        track(knob, HUE_TRACK[before], colour, HUE_TRACK[after])
    elif component == 1:
        track(knob, '#7d7d7d', colour)
    else:
        track(knob, '#151515', colour, '#f2f2f2')


class QuickLook(QWidget):
    """beta.2: the camera's embedded preview shown at once while the real decode runs (display only)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('QuickLook')
        self.pixmap = QPixmap()
        self.texts = '', ''
        self.caption = self.note = ''

    def show_image(self, pixmap, caption, note=''):
        """`note`: a few sentences under the picture (3.0.1: why this photo is shown as the camera's JPEG only).
        Both in the language of the source: they are translated here, and again when the language is changed."""
        self.pixmap = pixmap if pixmap is not None else QPixmap()
        self.texts = caption, note
        self.retranslate()

    def retranslate(self):
        self.caption, self.note = map(tr, self.texts)
        self.setAccessibleDescription(' '.join(filter(None, (self.caption, self.note))))
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#111213'))
        area = self.rect().adjusted(24, 24, -24, -24)
        if self.note:
            font = painter.font()
            font.setPixelSize(13)
            painter.setFont(font)
            flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom
            width = min(area.width(), 760)
            place = QRect(area.x() + (area.width() - width) // 2, area.y(), width, area.height())
            taken = painter.boundingRect(place, flags, self.note)
            painter.setPen(QColor('#d8d2c8'))
            painter.drawText(place, flags, self.note)
            area.setBottom(taken.top() - 14)
        if not self.pixmap.isNull() and area.width() > 10 and area.height() > 10:
            size = self.pixmap.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x = area.x() + (area.width() - size.width()) // 2
            y = area.y() + (area.height() - size.height()) // 2
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(QRect(x, y, size.width(), size.height()), self.pixmap)
        if self.caption:
            font = painter.font()
            font.setPixelSize(11)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            box = QRect(0, 0, metrics.horizontalAdvance(self.caption) + 20, metrics.height() + 10)
            box.moveTopLeft(self.rect().topLeft() + QPoint(14, 12))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 150))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor('#d8d2c8'))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.caption)


class EdgeToggle(QPushButton):
    """A Lightroom-style arrow on the edge of the photo area that hides or brings back a panel."""

    ARROWS = {'left': ('‹', '›'), 'right': ('›', '‹'), 'bottom': ('▾', '▴')}

    def __init__(self, side, parent):
        super().__init__(parent)
        self.side = side
        self.setObjectName('EdgeToggle')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(QSize(46, 14) if side == 'bottom' else QSize(14, 46))
        parent.installEventFilter(self)
        self.set_open(True)

    def set_open(self, shown):
        self.setText(self.ARROWS[self.side][0 if shown else 1])
        self.place()

    def place(self):
        area = self.parentWidget().rect()
        if self.side == 'left':
            self.move(0, (area.height() - self.height()) // 2)
        elif self.side == 'right':
            self.move(area.width() - self.width(), (area.height() - self.height()) // 2)
        else:
            self.move((area.width() - self.width()) // 2, area.height() - self.height())
        self.raise_()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show,
                                                                QEvent.Type.ChildAdded):
            self.place()
        return False
