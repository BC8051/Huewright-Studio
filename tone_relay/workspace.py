"""The rails of the editor window (Studio 2.5, owner decision 2026-12-21).

The tools sit in a rail on the right edge and one panel is open at a time; photo sources sit in a rail on the left
edge; the photo gets the room. The second arrangement, "classic" (folder panel, tool tabs across the top, as in 2.4),
was taken out in 2.8 (owner, 2026-12-26); a stored choice of it is ignored.

The rail and its icons are Huewright's own drawing (strokes on a 24-unit grid).
"""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QToolButton, QVBoxLayout

# (rail key, label, nav page index). 'mask' opens the mask page (3.3: mask_page.MASK_PAGE).
TOOLS = (('edit', '編輯', 1), ('crop', '裁切', 8), ('presets', '預設集', 3), ('match', '追色', 0), ('portrait', '人像', 2),
         ('remove', '移除', 5), ('mask', '遮罩', 9), ('optics', '光學', 4), ('blur', '模糊', 6), ('rays', '光束', 7))
SOURCES = (('photos', '照片'), ('folders', '資料夾'), ('filter', '篩選'), ('albums', '相簿'), ('steps', '步驟'), ('models', '模型'))

# Icon strokes: ('M', x, y) move, ('L', x, y) line, ('Z',) close, ('C', cx, cy, r) circle, ('R', x, y, w, h) box.
ICONS = {
    'edit': (('M', 4, 7), ('L', 12, 7), ('M', 17, 7), ('L', 20, 7), ('C', 14.5, 7, 2.2),
             ('M', 4, 17), ('L', 7, 17), ('M', 12, 17), ('L', 20, 17), ('C', 9.5, 17, 2.2),
             ('M', 4, 12), ('L', 14, 12), ('M', 19, 12), ('L', 20, 12), ('C', 16.5, 12, 2.2)),
    'crop': (('M', 7, 3), ('L', 7, 17), ('L', 21, 17), ('M', 3, 7), ('L', 17, 7), ('L', 17, 21)),
    'presets': (('R', 4.5, 4.5, 6, 6), ('R', 13.5, 4.5, 6, 6), ('R', 4.5, 13.5, 6, 6), ('R', 13.5, 13.5, 6, 6)),
    'match': (('C', 12, 12, 8), ('C', 8.5, 10, 1.1), ('C', 12, 7.8, 1.1), ('C', 15.5, 10, 1.1), ('C', 14.5, 15, 2)),
    'portrait': (('C', 12, 8.5, 3.6), ('M', 5, 20), ('L', 6.2, 16.6), ('L', 9, 14.6), ('L', 15, 14.6),
                 ('L', 17.8, 16.6), ('L', 19, 20)),
    'remove': (('M', 5, 19), ('L', 13.5, 10.5), ('L', 18, 15), ('L', 14, 19), ('Z',),
               ('M', 11, 8), ('L', 13.5, 5.5), ('L', 19, 11), ('L', 16.5, 13.5)),
    'mask': (('C', 12, 12, 8), ('M', 12, 4), ('L', 12, 20), ('M', 12, 8), ('L', 18.9, 8),
             ('M', 12, 12), ('L', 20, 12), ('M', 12, 16), ('L', 18.9, 16)),
    'optics': (('C', 12, 12, 8), ('M', 12, 4), ('L', 15, 12), ('L', 12, 20), ('M', 12, 4), ('L', 9, 12), ('L', 12, 20)),
    'blur': (('C', 12, 12, 8), ('C', 12, 12, 3)),
    'rays': (('M', 12, 3), ('L', 12, 6), ('M', 5, 6), ('L', 7, 8), ('M', 19, 6), ('L', 17, 8),
             ('M', 8, 21), ('L', 12, 10), ('L', 16, 21)),
    'photos': (('R', 4, 6, 16, 12), ('M', 4, 15.5), ('L', 8.5, 11.5), ('L', 12, 14.5), ('L', 15, 12), ('L', 20, 16.5)),
    'folders': (('M', 3.5, 7), ('L', 9.5, 7), ('L', 11.5, 9), ('L', 20.5, 9), ('L', 20.5, 18), ('L', 3.5, 18), ('Z',)),
    'albums': (('R', 6, 4, 13, 16), ('M', 9.5, 4), ('L', 9.5, 20), ('M', 4, 8), ('L', 7.5, 8), ('M', 4, 16), ('L', 7.5, 16)),
    'steps': (('C', 6, 6.5, 1.8), ('M', 10.5, 6.5), ('L', 20, 6.5), ('C', 6, 12, 1.8), ('M', 10.5, 12), ('L', 20, 12),
              ('C', 6, 17.5, 1.8), ('M', 10.5, 17.5), ('L', 17, 17.5)),
    'filter': (('M', 4, 7), ('L', 20, 7), ('M', 7, 12), ('L', 17, 12), ('M', 10, 17), ('L', 14, 17)),
    'models': (('M', 12, 3.5), ('L', 19.5, 7.8), ('L', 19.5, 16.2), ('L', 12, 20.5), ('L', 4.5, 16.2), ('L', 4.5, 7.8),
               ('Z',), ('M', 4.5, 7.8), ('L', 12, 12), ('L', 19.5, 7.8), ('M', 12, 12), ('L', 12, 20.5)),
}


def icon_path(name):
    path = QPainterPath()
    for step in ICONS[name]:
        if step[0] == 'M':
            path.moveTo(step[1], step[2])
        elif step[0] == 'L':
            path.lineTo(step[1], step[2])
        elif step[0] == 'Z':
            path.closeSubpath()
        elif step[0] == 'C':
            path.addEllipse(QPointF(step[1], step[2]), step[3], step[3])
        else:
            path.addRect(QRectF(*step[1:]))
    return path


class RailButton(QToolButton):
    """An icon with its name underneath; checked items use the accent."""
    SIDE = QSize(58, 54)

    def __init__(self, key, text, checkable=True):
        super().__init__()
        self.key = key
        self.setText(text)
        self.setCheckable(checkable)
        self.setAutoRaise(True)
        self.setFixedSize(self.SIDE)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(text)
        self._path = icon_path(key)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        if on or self.underMouse() or self.hasFocus():
            painter.setPen(QPen(QColor('#e2b27a'), 1) if self.hasFocus() and not on else Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#34363b' if on else '#2a2c30'))
            painter.drawRoundedRect(QRectF(3, 2, self.width() - 6, self.height() - 4), 7, 7)
        ink = QColor('#5b5e62' if not self.isEnabled() else '#e8a33d' if on else '#b4b7ba')
        painter.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.save()
        painter.translate((self.width() - 20) / 2, 8)
        painter.scale(20 / 24, 20 / 24)
        painter.drawPath(self._path)
        painter.restore()
        font, text = self.caption()
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(QRectF(0, 31, self.width(), 18), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                         text)

    def caption(self):
        """(font, text) of the name under the icon: 11 px, down to 9 px and then shortened if a font is too wide for
        the button (fonts differ by platform and language)."""
        font = QFont(self.font())
        room = self.width() - 2
        for size in (11, 10, 9):
            font.setPixelSize(size)
            metrics = QFontMetrics(font)
            if metrics.horizontalAdvance(self.text()) <= room:
                return font, self.text()
        return font, metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, room)


class Rail(QFrame):
    """A vertical strip of RailButtons at a window edge."""

    def __init__(self, entries, checkable=True):
        super().__init__()
        self.setObjectName('Rail')
        self.setFixedWidth(64)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(3, 8, 3, 8)
        layout.setSpacing(2)
        self.buttons = {}
        for key, text, *_ in entries:
            item = RailButton(key, text, checkable)
            self.buttons[key] = item
            layout.addWidget(item, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)


WORKSPACE_MODE_STYLE = '''
QFrame#Rail { background: #1b1c1e; border: 0; }
QFrame#Segmented { background: #141516; border-radius: 7px; }
QPushButton#ModeSegment { background: transparent; border: 0; border-radius: 5px; padding: 5px 10px;
                          color: #a9acaf; font-weight: 600; }
QPushButton#ModeSegment:hover { color: #ffffff; }
QPushButton#ModeSegment:checked { background: #e8a33d; color: #17181a; }
QPushButton#ViewSegment { background: transparent; border: 0; border-radius: 5px; padding: 5px 10px; color: #a9acaf; }
QPushButton#ViewSegment:hover { color: #ffffff; }
QPushButton#ViewSegment:checked { background: #34363b; color: #ffffff; }
QListWidget#PresetGrid { background: #141516; border: 1px solid #2c2e31; border-radius: 4px; }
QListWidget#PresetGrid::item { color: #d9d9d9; padding: 3px; border-radius: 5px; border: 1px solid transparent; }
QListWidget#PresetGrid::item:selected { background: #2a2c30; border: 1px solid #e8a33d; color: #ffffff; }
QFrame#PresetDrop { border: 1px dashed #5a5d61; border-radius: 6px; }
'''
