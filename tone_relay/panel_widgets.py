"""Studio 2.4 develop-panel building blocks: collapsible sections, group sub-headings, segmented choices and
coloured slider tracks. The panel order and grouping follow the familiar Lightroom Develop workflow; the look
is ToneRelay's own (no third-party artwork)."""
from __future__ import annotations

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .i18n import set_text, tr


class Fold(QWidget):
    """A develop-panel section: a header row (title, ▾/▸) and a body. Click the header to open or close; the
    state is remembered per section. Double-clicking the title resets the section when `reset` is given."""
    toggled = Signal(bool)

    def __init__(self, title, key, settings: QSettings | None = None, *, expanded=True, reset=None):
        super().__init__()
        self.setObjectName('Fold')
        self.key = key
        self.settings = settings
        self.reset = reset
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = QPushButton()
        self.header.setObjectName('FoldHeader')
        self.header.setCheckable(True)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setAccessibleName(title)
        self.title = title
        tip = '按一下展開或收合' + ('；按兩下標題重設此區' if reset else '')
        self.header.setToolTip(tr(tip))
        outer.addWidget(self.header)
        self.body = QWidget()
        self.body.setObjectName('FoldBody')
        self.layout_ = QVBoxLayout(self.body)
        self.layout_.setContentsMargins(2, 6, 0, 12)
        self.layout_.setSpacing(7)
        outer.addWidget(self.body)
        rule = QFrame()
        rule.setObjectName('FoldRule')
        rule.setFixedHeight(1)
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
        self.header.setText(('▾  ' if on else '▸  ') + tr(self.title))
        self.body.setVisible(on)

    def _toggled(self, on):
        self._apply(on)
        if self.settings is not None:
            self.settings.setValue(f'panel/{self.key}', on)
        self.toggled.emit(on)

    def _double_click(self, event):
        if self.reset is not None:
            self.reset()
            event.accept()
        else:
            QPushButton.mouseDoubleClickEvent(self.header, event)

    def retranslate(self):
        self._apply(self.expanded)


class SubHead(QLabel):
    """Group label inside a section (Lightroom: 白平衡 / 色調 / 外觀). Double-click resets the group."""

    def __init__(self, text, reset=None):
        super().__init__(text)
        self.setObjectName('SubHead')
        self.reset = reset
        if reset is not None:
            self.setToolTip(tr('按兩下重設這一組'))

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
            b.setAccessibleName(f'{name} {title}'.strip())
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
