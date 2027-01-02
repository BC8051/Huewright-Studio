"""3.3: the mask page (owner 2027-01-02: the controls of masks, one long strip at the bottom of the edit page, were hard
to use). The rail button 遮罩 opens it; the graph and the capture line of the edit page stand on top of it while it is open.

What it shows follows Lightroom's desktop panel: a page for a new mask (three large buttons, rows with their keys,
人物); the list of masks with their components and 加入 / 減去, which can be pulled out over the photo and put back; under
it the chosen component and the chosen mask's adjustments in 亮度, 顏色, 效果 and 細節.

The state and the logic are the window's (`desktop.MainWindow._arm_light_mask`, `_add_light_part`, `_light_adjusted` …),
and so are the controls of 2.8 (`_light_mask_controls`): this module places them and draws the list. `light_picker` and
`light_parts`, the two lists of 2.8, are kept out of sight: they say which mask and which component is chosen."""
from dataclasses import replace

import numpy as np
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPen, QPixmap
from PySide6.QtGui import QIcon, QPainterPath
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
                               QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from . import colour_range, mask_object, mask_people, people_select
from .grade_choices import mask_shape, mask_type_icon
from .mask_numbers import number_of
from .i18n import set_text, set_tooltip, tr
from .panel_widgets import Fold
from .widgets import Knob

MASK_PAGE = 9                       # of the window's pages
HEAD = ('scopes', 'capture_line', 'fuji_panel', 'scope_picker')     # of the edit page; on top of this one while it is open
BIG = (('subject', '主體'), ('sky', '天空'), ('background', '背景'))
SCENERY = (('architecture', '建築'), ('vegetation', '植物'), ('mountain', '山'), ('water', '水面'), ('ground', '地面'))
RANGES = (('bright_range', '亮度 · 高光'), ('dark_range', '亮度 · 陰影'), ('depth_near', '深度 · 近景'), ('depth_far', '深度 · 遠景'))
DRAWN = (('brush', '筆刷', 'B'), ('linear', '線性漸層', 'L'), ('radial', '放射漸層', 'R'))
THUMB = QSize(56, 41)
FLOAT_WIDTH = 300
# The tint of 顯示遮罩 (red, green, blue of the overlay): Lightroom's red first.
TINTS = (('紅', (216, 50, 42)), ('青綠', (52, 211, 178)), ('藍', (64, 132, 255)), ('白', (240, 240, 240)))

STYLE = '''
QFrame#MaskList { background: #202124; border: 1px solid #2c2e31; border-radius: 7px; }
QFrame#MaskList[floating="true"] { border: 1px solid #50545a; }
QWidget#MaskListBar { background: transparent; }
QLabel#MaskListTitle { font-weight: 600; color: #e4e4e4; }
QLabel#MaskGrip { color: #8f9396; }
QPushButton#MaskSmall { background: transparent; border: 1px solid #50545a; border-radius: 4px; padding: 4px 9px;
                        color: #dcdee0; }
QPushButton#MaskSmall:hover { background: #2a2c30; color: #ffffff; }
QPushButton#MaskSmall:checked { background: #3a3128; color: #ffdbad; border-color: #e2b27a; }
QPushButton#MaskLink { background: transparent; border: 0; padding: 6px 4px; color: #e2b27a; font-weight: 600;
                       text-align: left; }
QPushButton#MaskLink:hover { color: #ffd9a8; }
QPushButton#MaskQuiet { background: transparent; border: 0; padding: 6px 4px; color: #c4c7ca; }
QPushButton#MaskQuiet:hover { color: #ffffff; }
QPushButton#MaskQuiet:checked { color: #ffdbad; }
QFrame#MaskRow { background: transparent; border: 0; border-radius: 6px; }
QFrame#MaskRow[chosen="true"] { background: #2d2f33; }
QPushButton#MaskName { background: transparent; border: 0; padding: 4px 2px; color: #e4e4e4; text-align: left; }
QPushButton#MaskName:hover { color: #ffffff; }
QFrame#MaskRow[dimmed="true"] QPushButton#MaskName { color: #8f9396; }
QPushButton#MaskPart { background: transparent; border: 0; border-radius: 4px; padding: 6px 8px; color: #dcdee0;
                       text-align: left; }
QPushButton#MaskPart:hover { background: #33363a; }
QPushButton#MaskPart:checked { background: #43332a; color: #ffd2aa; }
QToolButton#MaskTool { background: transparent; border: 0; border-radius: 4px; padding: 4px 5px; color: #c4c7ca; }
QToolButton#MaskTool:hover { background: #33363a; color: #ffffff; }
QToolButton#MaskTool::menu-indicator { image: none; }
QToolButton#MaskBig { background: transparent; border: 1px solid #50545a; border-radius: 6px; padding: 10px 2px 8px;
                      color: #e4e4e4; }
QToolButton#MaskBig:hover { background: #2a2c30; border-color: #8f9396; }
QPushButton#MaskEntry { background: transparent; border: 0; border-radius: 5px; padding: 0 6px; color: #e4e4e4;
                        text-align: left; font-size: 14px; min-height: 40px; }
QPushButton#MaskEntry:hover { background: #2a2c30; }
QPushButton#MaskEntry:checked { background: #3a3128; color: #ffdbad; }
QLabel#MaskKey { border: 1px solid #50545a; border-radius: 3px; color: #b4b7ba; font-size: 12px; }
QPushButton#MaskChip { background: #2a2c2f; border: 0; border-radius: 4px; padding: 6px 11px; color: #dcdee0; }
QPushButton#MaskChip:hover { background: #3a3d42; color: #ffffff; }
QLabel#MaskHead { font-size: 14px; font-weight: 600; color: #e4e4e4; }
QFrame#MaskRule { background: #2c2e31; }
QFrame#MaskDockMark { border: 2px solid #e2b27a; border-radius: 4px; background: rgba(226, 178, 122, 28); }
QToolButton#MaskPerson { background: transparent; border: 0; border-radius: 6px; padding: 2px; color: #dcdee0; }
QToolButton#MaskPerson:hover { background: #2a2c30; color: #ffffff; }
QToolButton#MaskSwatch { border: 1px solid #50545a; border-radius: 9px; }
QToolButton#MaskSwatch::menu-indicator { image: none; }
'''


# The persons of a photo are looked for on one thread of the program, whatever window asks: the networks of the analysis
# are kept by the thread that ran them, and one thread keeps one set of them.
_PEOPLE_THREAD = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mask-people')


class Errand(QObject):
    """Work for that thread, and its answer brought back to the interface thread."""
    arrived = Signal(int, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.waiting, self.last = {}, 0
        self.arrived.connect(self._arrived, Qt.ConnectionType.QueuedConnection)

    def run(self, work, done):
        self.last += 1
        token = self.last
        self.waiting[token] = done

        def errand():
            try:
                answer, error = work(), ''
            except Exception as problem:            # noqa: BLE001 - said on the page, whatever it is
                answer, error = None, str(problem) or type(problem).__name__
            try:
                self.arrived.emit(token, answer, error)
            except RuntimeError:                    # (the window is gone)
                pass
        _PEOPLE_THREAD.submit(errand)

    def _arrived(self, token, answer, error):
        done = self.waiting.pop(token, None)
        if done is not None:
            done(answer, error)


def rule():
    divider = QFrame()
    divider.setObjectName('MaskRule')
    divider.setFixedHeight(1)
    return divider


def plain(text, name, action=None, checkable=False):
    """A button that never takes the keyboard: the keys of the masks stay the window's."""
    control = QPushButton(text)
    control.setObjectName(name)
    control.setCheckable(checkable)
    control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    if action is not None:
        control.clicked.connect(action)
    return control


def eye_icon(shut):
    """The eye of a row: open, or struck through for a mask that is hidden."""
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor('#8f9396' if shut else '#dcdee0'), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        lid = QPainterPath()
        lid.moveTo(5, 20)
        lid.quadTo(20, 5, 35, 20)
        lid.quadTo(20, 35, 5, 20)
        painter.drawPath(lid)
        painter.drawEllipse(15, 15, 10, 10)
        if shut:
            painter.drawLine(8, 33, 32, 7)
    pixmap.setDevicePixelRatio(2.)
    return QIcon(pixmap)


class NameEdit(QLineEdit):
    """The name of a mask while it is typed: Enter keeps it, Esc or a press elsewhere does not."""

    def __init__(self, text, done):
        super().__init__(text)
        self.setObjectName('MaskNameEdit')
        self.setMaxLength(60)
        self.done = done
        self.returnPressed.connect(lambda: self.finish(True))

    def finish(self, keep):
        done, self.done = self.done, None
        if done is not None:
            done(self.text().strip() if keep else None)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.finish(False)
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.finish(True)


def kind_label(window, kind):
    """What a kind of selection is called, in the language of the interface. One person: 人物 2 · 頭髮、衣服 (his number
    while the persons of the photo are known and he is one of them); a colour: 顏色範圍."""
    from .i18n import listed
    person = people_select.parse(kind)
    if person is not None:
        place, parts = person
        people = window.mask_page.people() if getattr(window, 'mask_page', None) is not None else None
        number = next((index + 1 for index, one in enumerate(people) if tuple(one.place) == tuple(place)), None) \
            if isinstance(people, tuple) else None
        who = tr('人物') if number is None else f'{tr("人物")} {number}'
        return f'{who} · {listed([tr(people_select.TITLES[part]) for part in parts])}'
    return tr(window.mask_labels.get(kind) or kind)


def default_name(mask, row):
    """遮罩 N: the number it was made with (mask_numbers.py), which is its place for a mask that says nothing else."""
    return f'{tr("遮罩")} {number_of(mask, row)}'


def shown_name(mask, row):
    return getattr(mask, 'name', '') or default_name(mask, row)


def coverage_picture(mask, mattes, shape, size=THUMB):
    """The coverage of `mask` in white on black, for a frame of `shape` (height, width); None while an AI selection it is
    made of is not there yet."""
    if any(mattes.get(kind) is None for kind in mask.ai_kinds):
        return None
    width, height = size.width() * 2, size.height() * 2
    ratio = min(width / shape[1], height / shape[0])
    w, h = max(1, round(shape[1] * ratio)), max(1, round(shape[0] * ratio))
    primary, operand = mask.matte_inputs(mattes)
    cover = np.clip(mask.coverage((h, w), matte=primary, operand=operand), 0., 1.)
    grey = np.ascontiguousarray((cover * 255).astype(np.uint8))
    tile = QImage(grey.data, w, h, grey.strides[0], QImage.Format.Format_Grayscale8).copy()
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor('#000000'))
    with QPainter(pixmap) as painter:
        painter.drawImage((width - w) // 2, (height - h) // 2, tile)
    pixmap.setDevicePixelRatio(2.)
    return pixmap


class KeyMark(QWidget):
    """The key of a row, in its little box. (Drawn: a letter is no text to be put into another language.)"""

    def __init__(self, key):
        super().__init__()
        self.key = key
        self.setFixedSize(22, 22)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor('#50545a'), 1))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 3, 3)
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor('#b4b7ba'))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.key)


class EntryButton(QPushButton):
    """A row of the new-mask page: a symbol, a name and at the right its key or the mark of what it opens."""

    def __init__(self, text, kind=None, key='', opens=False):
        super().__init__(text)
        self.setObjectName('MaskEntry')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(opens)
        if kind is not None:
            self.setIcon(mask_type_icon(kind))
            self.setIconSize(QSize(30, 22))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 8, 0)
        row.addStretch(1)
        self.mark = KeyMark(key) if key else QLabel('▾' if opens else '')
        self.mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self.mark)
        if opens:
            self.toggled.connect(lambda on: self.mark.setText('▴' if on else '▾'))


class TitleBar(QWidget):
    """The bar the list is held by: dragged, it takes the list out over the photo, moves it there and brings it back."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setObjectName('MaskListBar')
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.held = None                # (pointer, place of the list) when the button went down

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.held = event.globalPosition().toPoint(), self.panel.place_in_host()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event):
        if self.held is None:
            return
        pointer = event.globalPosition().toPoint()
        moved = pointer - self.held[0]
        if not self.panel.floating:
            if moved.manhattanLength() < 12:
                return
            self.panel.set_floating(True, self.held[1] + moved)
            self.grabMouse()            # (it has another parent now: the drag goes on)
        else:
            self.panel.move_to(self.held[1] + moved)
        self.panel.page.mark_dock(self.panel.over_dock(pointer))

    def mouseReleaseEvent(self, event):
        if self.held is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.held = None
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.panel.page.mark_dock(False)
        if self.panel.floating:
            # (let go beyond the edge of the window, the list lay on top of the panel it belongs to)
            middle = self.panel.mapToGlobal(self.panel.rect().center())
            if self.panel.over_dock(event.globalPosition().toPoint()) or self.panel.over_dock(middle):
                self.panel.set_floating(False)
            else:
                self.panel.remember()


def round_picture(pixels, size=64, ring='#50545a'):
    """A person's picture (uint8 RGB) in a circle, as the page shows him."""
    pixels = np.ascontiguousarray(pixels)
    h, w = pixels.shape[:2]
    image = QImage(pixels.data, w, h, pixels.strides[0], QImage.Format.Format_RGB888).copy()
    side = size * 2
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        circle = QPainterPath()
        circle.addEllipse(3, 3, side - 6, side - 6)
        painter.setClipPath(circle)
        painter.drawImage(QRect(0, 0, side, side), image)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(ring), 4))
        painter.drawEllipse(3, 3, side - 6, side - 6)
    pixmap.setDevicePixelRatio(2.)
    return pixmap


class PeopleRow(QWidget):
    """所有人 and the persons of the photo, each a round picture with 人物 N under it."""

    def __init__(self, page, chosen=False):
        super().__init__()
        self.page, self.marks = page, chosen
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(8)
        self.everyone = self._button()
        set_text(self.everyone, '所有人')
        self.everyone.setAccessibleName('所有人')
        icon = QPixmap(128, 128)
        icon.fill(Qt.GlobalColor.transparent)
        with QPainter(icon) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor('#50545a'), 4))
            painter.setBrush(QColor('#2a2c2f'))
            painter.drawEllipse(3, 3, 122, 122)
            painter.setPen(QPen(QColor('#dcdee0'), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(38, 34, 26, 26)
            painter.drawArc(26, 66, 50, 44, 0, 180 * 16)
            painter.drawEllipse(74, 42, 20, 20)
            painter.drawArc(70, 70, 36, 36, 0, 100 * 16)
        icon.setDevicePixelRatio(2.)
        self.everyone.setIcon(QIcon(icon))
        self.everyone.clicked.connect(lambda: page.open_person(None))
        self.buttons = []
        self._of = None
        self.grid.addWidget(self.everyone, 0, 0)
        self.grid.setColumnStretch(4, 1)

    @staticmethod
    def _button():
        item = QToolButton()
        item.setObjectName('MaskPerson')
        item.setIconSize(QSize(64, 64))
        item.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        item.setCursor(Qt.CursorShape.PointingHandCursor)
        return item

    def show_people(self, people, chosen):
        key = tuple(id(person) for person in people), id(chosen) if self.marks else None, tr('人物')
        if key == self._of:
            return
        self._of = key
        for item in self.buttons:
            self.grid.removeWidget(item)
            item.hide()
            item.setParent(None)
            item.deleteLater()
        self.buttons = []
        for index, person in enumerate(people):
            item = self._button()
            name = f'{tr("人物")} {index + 1}'
            item.setText(name)
            item.setAccessibleName(name)
            item.setIcon(QIcon(round_picture(person.picture, ring='#e2b27a' if self.marks and person is chosen else '#50545a')))
            item.clicked.connect(lambda _=False, person=person: self.page.open_person(person))
            self.buttons.append(item)
            self.grid.addWidget(item, (index + 1) // 4, (index + 1) % 4)
            item.show()


class MaskRow(QFrame):
    """One mask of the list: its picture and name; while it is the chosen one, its components and 加入 / 減去 too."""

    def __init__(self, panel, row, mask, chosen, part):
        super().__init__()
        self.setObjectName('MaskRow')
        self.panel, self.row = panel, row
        w = panel.w
        self.setProperty('chosen', chosen)
        self.setProperty('dimmed', bool(getattr(mask, 'hidden', False)))
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 5, 6, 5)
        box.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.thumb = QLabel()
        self.thumb.setFixedSize(THUMB + QSize(2, 2))
        self.thumb.setStyleSheet(f'border: 1px solid {"#e2b27a" if chosen else "#50545a"}; background: #000000;')
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.mousePressEvent = lambda event: panel.choose(row)
        top.addWidget(self.thumb)
        self.name = plain(shown_name(mask, row), 'MaskName', lambda: panel.choose(row))
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.name.setAccessibleName(shown_name(mask, row))
        self.name.whole = shown_name(mask, row)     # (a long name is shortened to the room it has: `fit_name`)
        top.addWidget(self.name, 1)
        self.top = top
        self.eye = QToolButton()
        self.eye.setObjectName('MaskTool')
        self.eye.setIcon(eye_icon(mask.hidden))
        self.eye.setIconSize(QSize(20, 20))
        self.eye.setAccessibleName(tr('顯示或隱藏這個遮罩'))     # (a row is made after the language was set)
        set_tooltip(self.eye, '顯示這個遮罩的效果' if mask.hidden else '隱藏這個遮罩的效果（遮罩保留）')
        self.eye.clicked.connect(lambda: panel.page.set_hidden(row, not mask.hidden))
        top.addWidget(self.eye)
        self.more = QToolButton()
        self.more.setObjectName('MaskTool')
        self.more.setText('⋯')
        self.more.setAccessibleName(tr('遮罩選單'))
        set_tooltip(self.more, '重新命名、複製、反轉、相交、刪除')
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setMenu(panel.page.row_menu(self.more, row))
        top.addWidget(self.more)
        for control in (self.eye, self.more):
            control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name.mouseDoubleClickEvent = lambda event: panel.rename(row)
        box.addLayout(top)
        self.parts = []
        if chosen:
            inner = QVBoxLayout()
            inner.setContentsMargins(22, 0, 0, 2)
            inner.setSpacing(2)
            signs = dict(add='＋', subtract='－', intersect='∩')
            for index, shape in enumerate((mask, *mask.parts)):
                sign = '' if index == 0 else signs[shape.mode] + ' '
                item = plain('', 'MaskPart', lambda _=False, index=index: panel.choose_part(index), checkable=True)
                item.setText(sign + kind_label(w, shape.kind))
                item.setIcon(mask_type_icon(shape.kind))
                item.setIconSize(QSize(26, 19))
                item.setChecked(index == part)
                self.parts.append(item)
                inner.addWidget(item)
            more = QHBoxLayout()
            more.setSpacing(8)
            more.setContentsMargins(0, 3, 0, 0)
            self.add = plain('', 'MaskSmall')
            self.subtract = plain('', 'MaskSmall')
            set_text(self.add, '加入')
            set_text(self.subtract, '減去')
            for control, mode in ((self.add, 'add'), (self.subtract, 'subtract')):
                control.setMenu(panel.page.part_menu(control, row, mode))
                control.setEnabled(len(mask.parts) < 16)
                control.setStyleSheet('QPushButton::menu-indicator { image: none; }')
                more.addWidget(control, 1)
            inner.addLayout(more)
            box.addLayout(inner)

    def fit_name(self):
        """A name longer than its room ends in … and is read whole in its tip."""
        name = self.name
        room = name.width() - 6
        if room <= 0:
            return
        short = name.fontMetrics().elidedText(name.whole, Qt.TextElideMode.ElideRight, room)
        if short != name.text():
            name.setText(short)
        name.setToolTip(name.whole if short != name.whole else '')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_name()


class MaskListPanel(QFrame):
    """The list of masks. It stands on top of the page, or floats over the photo (a child of the window, so it is never
    outside it nor above a dialog); which, and where, is remembered."""

    def __init__(self, page):
        super().__init__()
        self.setObjectName('MaskList')
        self.page, self.w = page, page.w
        self.floating = False
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)      # (Delete is for the mask after a press on its list)
        self.setStyleSheet(STYLE)
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 4, 10, 8)
        box.setSpacing(4)
        self.bar = TitleBar(self)
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 2, 0, 2)
        bar.setSpacing(8)
        grip = QLabel('⠿')
        grip.setObjectName('MaskGrip')
        bar.addWidget(grip)
        title = QLabel('遮罩清單')
        title.setObjectName('MaskListTitle')
        bar.addWidget(title, 1)
        for item in (grip, title):      # (the bar is what is held)
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.float_button = plain('拉出來', 'MaskSmall', lambda: self.set_floating(not self.floating))
        set_tooltip(self.float_button, '讓遮罩清單浮在照片上，可以拖曳標題列移動；再按一次放回右側。')
        bar.addWidget(self.float_button)
        set_tooltip(self.bar, '拖曳標題列可以把清單拉出來、移動，或拖回右側面板。')
        box.addWidget(self.bar)
        tools = QHBoxLayout()
        self.new_button = plain('＋ 新增遮罩', 'MaskLink', page.start_new)
        tools.addWidget(self.new_button)
        tools.addStretch(1)
        self.all_button = plain('隱藏全部效果', 'MaskQuiet', page.set_all_off, checkable=True)
        set_tooltip(self.all_button, '暫時不看所有遮罩的效果，方便比較。只影響畫面顯示，不會改動照片的編輯，匯出仍包含遮罩。')
        tools.addWidget(self.all_button)
        self.tools = tools
        box.addLayout(tools)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet('QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }')
        holder = QWidget()
        self.rows = QVBoxLayout(holder)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(2)
        self.scroll.setWidget(holder)
        box.addWidget(self.scroll)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.foot = foot
        box.addLayout(foot)
        self.items = []
        self._signature = None
        self._pictures = {}             # row -> (what the picture was made of, the picture)

    # --- what it shows ---------------------------------------------------------------------------------------
    def sync(self, masks):
        w = self.w
        row = w.light_picker.currentRow()
        part = max(0, w.light_parts.currentIndex())
        lost = w.display_ai_mattes.get('_lost', frozenset())
        people = self.page.people()
        signature = (id(w.current), row, part, id(people) if isinstance(people, tuple) else None, tuple(
            (mask.kind if not colour_range.is_kind(mask.kind) else 'colour', getattr(mask, 'name', ''), mask.number,
             getattr(mask, 'hidden', False),
             tuple((one.kind if not colour_range.is_kind(one.kind) else 'colour', one.mode) for one in mask.parts),
             bool(set(mask.ai_kinds) & lost)) for mask in masks))
        if signature != self._signature:
            self._signature = signature
            typed = self._put_editor_away()     # (its row is made again: the name that is being typed goes on after it)
            for item in self.items:
                self.rows.removeWidget(item)
                item.hide()
                item.setParent(None)
                item.deleteLater()
            self.items = [MaskRow(self, index, mask, index == row, part) for index, mask in enumerate(masks)]
            for index, item in enumerate(self.items):
                self.rows.addWidget(item)
                item.show()
                if set(masks[index].ai_kinds) & lost:       # (3.0: made by the coarser network)
                    item.name.whole += ' ⚠️'
                    item.name.setText(item.name.whole)
            self.page.dress(self)
            if typed is not None and typed[0] is w.current and typed[1] == len(masks) and typed[2] < len(self.items):
                self.rename(typed[2], typed[3])
        self.new_button.setEnabled(bool(w.current and w.current.photo and len(masks) < 12))
        self.pictures()
        self.fit()

    def pictures(self):
        """The pictures of the masks, each made again only when its mask or a selection it is made of is another."""
        w = self.w
        shot = w.current
        if shot is None or shot.photo is None:
            return
        mattes, shape = w.display_ai_mattes, shot.photo.image.shape[:2]
        for row, (item, mask) in enumerate(zip(self.items, shot.optics.masks)):
            of = mask_shape(mask), shape, tuple(mattes.get(kind) for kind in mask.ai_kinds)
            held = self._pictures.get(row)
            if (held is None or held[0][:2] != of[:2] or len(held[0][2]) != len(of[2])
                    or any(a is not b for a, b in zip(held[0][2], of[2]))):
                picture = coverage_picture(mask, mattes, shape)
                held = self._pictures[row] = of, picture
            if held[1] is None:
                item.thumb.setPixmap(mask_type_icon(mask.kind).pixmap(THUMB))
            else:
                item.thumb.setPixmap(held[1])
        for row in [row for row in self._pictures if row >= len(self.items)]:
            del self._pictures[row]

    def fit(self):
        """As high as its masks need, up to what the page (or, floating, the window) has room for."""
        self.scroll.widget().layout().activate()
        wanted = self.scroll.widget().sizeHint().height()
        limit = 300
        if self.floating:
            limit = max(120, self.host().height() - 150)
        self.scroll.setFixedHeight(max(0, min(wanted, limit)))
        if self.floating:
            self.adjustSize()
            self.resize(FLOAT_WIDTH, self.sizeHint().height())
            self.settle()

    def choose(self, row):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.page.show_list()
        if self.w.light_picker.currentRow() != row:
            self.w.light_picker.setCurrentRow(row)
        else:
            self.page.sync()

    def choose_part(self, index):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if self.w.light_parts.currentIndex() != index:
            self.w.light_parts.setCurrentIndex(index)
        else:
            self.page.sync()

    def mousePressEvent(self, event):
        event.accept()                  # (a press between the rows is not one on the photo under a floating list)

    def _put_editor_away(self):
        """The field a name is typed in is closed without keeping the name. What it was of: (photo, how many masks, row,
        the text so far), or None where none was open."""
        editor, self.editor = getattr(self, 'editor', None), None
        if editor is None:
            return None
        of, editor.done = editor.of, None
        try:
            of = (*of, editor.text())
            editor.hide()
            editor.setParent(None)
            editor.deleteLater()
        except RuntimeError:            # (it went with its row)
            return None
        return of

    def rename(self, row, text=None):
        """The name of mask `row` becomes a field to type in (`text`: what was typed so far, where it is opened again)."""
        if not 0 <= row < len(self.items) or getattr(self, 'editor', None) is not None:
            return
        item, page = self.items[row], self.page
        shot = self.w.current
        mask = shot.optics.masks[row]

        def done(name):
            editor, self.editor = self.editor, None
            editor.hide()
            editor.setParent(None)
            editor.deleteLater()
            item.name.show()
            self.setFocus(Qt.FocusReason.OtherFocusReason)
            if name is not None and self.w.current is shot:     # (never the mask of another photo)
                page.set_name(row, name)
        self.editor = NameEdit(shown_name(mask, row) if text is None else text, done)
        self.editor.of = shot, len(shot.optics.masks), row
        item.top.replaceWidget(item.name, self.editor)
        item.name.hide()
        self.editor.show()
        if text is None:
            self.editor.selectAll()
        self.editor.setFocus(Qt.FocusReason.OtherFocusReason)

    # --- pulled out and put back -----------------------------------------------------------------------------
    def host(self):
        return self.w.centralWidget()

    def place_in_host(self):
        return self.mapTo(self.host(), QPoint(0, 0)) if self.isVisible() or self.floating else QPoint(0, 0)

    def clamped(self, point):
        host = self.host()
        x = max(0, min(point.x(), host.width() - self.width()))
        y = max(0, min(point.y(), host.height() - min(self.height(), host.height())))
        return QPoint(x, y)

    def move_to(self, point):
        """Put where the user wants it, as far as the window has room."""
        if self.floating:
            self.wanted = QPoint(point)
            self.move(self.clamped(point))

    def settle(self):
        """Where it was put, as far as the window has room now: in a window that was small for a while (full screen and
        back, a window made smaller and larger again) it comes back to its place."""
        if self.floating:
            self.move(self.clamped(getattr(self, 'wanted', None) or self.pos()))

    def over_dock(self, pointer):
        """Whether the pointer (a place on the screen) is over the panel at the right: let go there, the list is put back."""
        side = self.w.editor_panel
        return side.isVisible() and QRect(side.mapToGlobal(QPoint(0, 0)), side.size()).contains(pointer)

    def default_place(self):
        """Over the photo, at its upper right corner."""
        stage, host = self.w.canvas, self.host()
        corner = stage.mapTo(host, QPoint(stage.width() - FLOAT_WIDTH - 14, 14))
        return QPoint(max(0, corner.x()), max(0, corner.y()))

    def set_floating(self, on, point=None, save=True):
        on = bool(on)
        if on != self.floating:
            self.floating = on
            self.setProperty('floating', on)
            if on:
                if point is None:
                    stored = self.w.settings.value('mask_page/list_place', '')
                    try:
                        x, y = (int(value) for value in str(stored).split(','))
                        point = QPoint(x, y)
                    except ValueError:
                        point = self.default_place()
                self.page.dock_slot.removeWidget(self)
                self.setParent(self.host())
                self.setFixedWidth(FLOAT_WIDTH)
            else:
                self.setMinimumWidth(0)
                self.setMaximumWidth(16777215)
                self.page.dock_slot.addWidget(self)
            set_text(self.float_button, '放回右側' if on else '拉出來')
            self.style().unpolish(self)
            self.style().polish(self)
        if on:
            self.fit()
            if point is not None:
                self.move_to(point)
        if save:
            self.remember()
        self.page.place()

    def remember(self):
        settings = self.w.settings
        settings.setValue('mask_page/list_floating', self.floating)
        if self.floating:
            self.wanted = self.pos()
            settings.setValue('mask_page/list_place', f'{self.x()},{self.y()}')


def pin_place(mask, mattes):
    """Where the pin of a mask stands, in fractions of the frame: the middle of a gradient, where a brush began, the
    middle of what an AI selection found; None while that is not known."""
    if mask.kind == 'linear':
        return (mask.start[0] + mask.end[0]) / 2, (mask.start[1] + mask.end[1]) / 2
    if mask.kind == 'radial':
        return mask.start
    if mask.kind == 'brush':
        return mask.strokes[0][2][0] if mask.strokes and mask.strokes[0][2] else None
    person = people_select.parse(mask.kind)
    if person is not None:
        return person[0]
    matte = mattes.get(mask.kind)
    if matte is None:
        return None
    small = matte[::8, ::8] > .5
    if not small.any():
        return None
    ys, xs = np.nonzero(small)
    # (the point of the selection nearest to its middle: the middle of a ring is not on the ring)
    nearest = np.argmin((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2)
    return (xs[nearest] * 8 + .5) / matte.shape[1], (ys[nearest] * 8 + .5) / matte.shape[0]


class Pins(QObject):
    """A pin on the photo for every mask but the chosen one (which shows its handles or its tint): a press chooses that
    mask, as in Lightroom. They stand on the photo while the list is shown and no tool is in hand."""
    SIDE = 22

    def __init__(self, page):
        super().__init__(page)
        self.page, self.w = page, page.w
        self.items = []
        self.w.canvas.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Paint, QEvent.Type.Resize):
            self.place()
        return False

    def wanted(self):
        w, page = self.w, self.page
        canvas, shot = w.canvas, w.current
        if (shot is None or shot.photo is None or not page.shown() or getattr(page, 'view', '') != 'list' or w.gallery_open
                or w.compare.on or w.eyes.single or canvas.mode != 'after' or canvas.brush or canvas.draw_light
                or canvas.pick_color or canvas.drag_kind or canvas.before.isNull()):
            return []
        chosen, mattes = w.light_picker.currentRow(), w.display_ai_mattes
        # Where a place of the frame is drawn: through the turn, the mirror, the straightening and the perspective of the
        # photo (`Canvas._warp`), and only inside the window of the photo that is shown (its crop).
        box, warp, window = canvas.photo_rect(), canvas._warp(), canvas.crop_rect()
        found = []
        for row, mask in enumerate(shot.optics.masks):
            place = pin_place(mask, mattes) if row != chosen else None
            if place is not None and 0 <= place[0] <= 1 and 0 <= place[1] <= 1:
                point = QPointF(box.x() + place[0] * box.width(), box.y() + place[1] * box.height())
                if warp is not None:
                    point = warp.map(point)
                if window.contains(point):
                    found.append((row, QPoint(round(point.x()) - self.SIDE // 2, round(point.y()) - self.SIDE // 2),
                                  number_of(mask, row)))
        return found

    def place(self):
        wanted = self.wanted()
        while len(self.items) < len(wanted):
            item = QToolButton(self.w.canvas)
            item.setObjectName('MaskPin')
            item.setFixedSize(self.SIDE, self.SIDE)
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.setStyleSheet('QToolButton#MaskPin { background: rgba(32, 33, 36, 215); border: 2px solid #f0f0f0; '
                               'border-radius: 11px; color: #f0f0f0; font-size: 11px; font-weight: 600; padding: 0; }'
                               'QToolButton#MaskPin:hover { border-color: #e2b27a; color: #ffdbad; }')
            item.clicked.connect(lambda _=False, item=item: self.page.list_panel.choose(item.row))
            self.items.append(item)
        for item, (row, point, number) in zip(self.items, wanted):
            item.row = row
            if item.text() != str(number):
                item.setText(str(number))
                item.setAccessibleName(f'{tr("遮罩")} {number}')
            if item.pos() != point:
                item.move(point)
            if not item.isVisible():
                item.show()
        for item in self.items[len(wanted):]:
            if item.isVisible():
                item.hide()


class MaskPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.w = w = window
        self.adding = False             # 「＋ 新增遮罩」 was pressed: the page for a new mask, though there are masks
        self.person = None              # the person whose page is open (people_select.Person)
        # (the photo, its analysis, its persons | None while they are looked for | a text: why not, how fine the outline
        # is ('fine', 'coarse', 'plain'), the frame they were found on, the preview's cache of that frame)
        self._people = None
        self._person_tint = None        # (what it is of, the matte) of the person's page
        self._person_wait = None        # what the matte asked for last is of, while it is made
        self._person_error = ''
        self.colour_for = None          # 顏色範圍 waits for a press on the photo: (row | None for a new mask, mode)
        self.view = 'new'               # 'new', 'person' or 'list': what the page shows
        self.errand = Errand(self)
        self._shot = None
        self._count = 0
        self._head_home = None          # where the graph and the capture line stand on the edit page
        self.setStyleSheet(STYLE)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        self.head = QVBoxLayout(head)
        self.head.setContentsMargins(16, 12, 15, 2)
        self.head.setSpacing(4)
        outer.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contents = QWidget()
        body = QVBoxLayout(contents)
        body.setContentsMargins(16, 6, 15, 18)
        body.setSpacing(8)
        self.scroll.setWidget(contents)
        outer.addWidget(self.scroll, 1)

        # The controls of 2.8, made where they always were; those shown here are taken out of this holder below.
        self.holder = QWidget(self)
        self.holder.hide()
        held = QVBoxLayout(self.holder)
        w._light_mask_controls(held)
        from .desktop import LOCAL_MASK_LABELS          # (the module that makes this page: it is loaded)
        w.mask_labels = LOCAL_MASK_LABELS
        # What a mask can do since this page: the window reads and sets every knob of `light_knobs` by its name.
        for key, name, low, high, default in (('whites', '白色', -100, 100, 0), ('blacks', '黑色', -100, 100, 0),
                                              ('amount', '總量', 0, 200, 100)):
            knob = w.light_knobs[key] = Knob(name, low, high, default, suffix='%')
            w._bind_edit_knob(knob, w._light_adjusted)
        w.light_knobs['hue'] = Knob('色相', -180, 180, 0, suffix='°')
        w._bind_edit_knob(w.light_knobs['hue'], w._light_adjusted)
        set_tooltip(w.light_knobs['hue'], '把遮罩範圍內的所有顏色沿色環轉動這個角度；亮度與鮮豔程度不變。')
        set_tooltip(w.light_knobs['amount'], '這個遮罩所有調整的總量：100% 是原本的效果，0% 完全不套用，200% 是兩倍。')
        self.all_off = False            # 「隱藏全部效果」: what is looked at, not an edit

        self.dock_slot = QVBoxLayout()
        self.dock_slot.setContentsMargins(0, 0, 0, 0)
        body.addLayout(self.dock_slot)
        self.list_panel = MaskListPanel(self)
        self.dock_slot.addWidget(self.list_panel)
        w.show_light_range.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        set_tooltip(w.show_light_range, '在照片上用顏色標出選取的遮罩（O）。')
        self.list_panel.foot.addWidget(w.show_light_range, 1)
        self.swatch = QToolButton()
        self.swatch.setObjectName('MaskSwatch')
        self.swatch.setFixedSize(18, 18)
        self.swatch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.swatch.setAccessibleName('遮罩顯示顏色')
        set_tooltip(self.swatch, '遮罩顯示顏色')
        self.swatch.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.list_panel.foot.addWidget(self.swatch)
        self._tint_menu()

        self.new_view = self._new_view()
        body.addWidget(self.new_view)
        self.person_view = self._person_view()
        body.addWidget(self.person_view)
        self.adjust_view = self._adjust_view()
        body.addWidget(self.adjust_view)
        body.addStretch(1)

        self.dock_mark = QFrame(w)
        self.dock_mark.setObjectName('MaskDockMark')
        self.dock_mark.setStyleSheet(STYLE)
        self.dock_mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.dock_mark.hide()
        mask_object.install(self)           # 3.3: the row 物件 (MobileSAM, on demand), `self.object_entry`
        self.dress(self)
        QTimer.singleShot(0, self._restore)

    def dress(self, root):
        """Nothing of this page takes the keyboard by Tab or a press, but the fields of numbers."""
        from PySide6.QtWidgets import QAbstractButton
        for control in root.findChildren(QAbstractButton):
            if control.focusPolicy() != Qt.FocusPolicy.NoFocus and control.objectName().startswith('Mask'):
                control.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    # --- the page for a new mask -----------------------------------------------------------------------------
    def _new_view(self):
        w = self.w
        view = QWidget()
        box = QVBoxLayout(view)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel('新增遮罩')
        title.setObjectName('Heading')
        top.addWidget(title, 1)
        self.back_button = plain('回到清單', 'MaskLink', self.show_list)
        top.addWidget(self.back_button)
        box.addLayout(top)
        big = QGridLayout()
        big.setSpacing(10)
        self.kind_buttons = {}
        for column, (kind, name) in enumerate(BIG):
            control = QToolButton()
            control.setObjectName('MaskBig')
            control.setText(name)
            control.setAccessibleName(name)
            control.setIcon(mask_type_icon(kind))
            control.setIconSize(QSize(54, 40))
            control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.clicked.connect(lambda _=False, kind=kind: self.create(kind))
            self.kind_buttons[kind] = control
            big.addWidget(control, 0, column)
        box.addLayout(big)
        box.addWidget(rule())
        rows = QVBoxLayout()
        rows.setSpacing(0)

        def chips(entries):
            strip = QWidget()
            grid = QGridLayout(strip)
            grid.setContentsMargins(36, 2, 0, 8)
            grid.setSpacing(6)
            for index, (kind, name) in enumerate(entries):
                chip = plain(name, 'MaskChip', lambda _=False, kind=kind: self.create(kind))
                self.kind_buttons[kind] = chip
                grid.addWidget(chip, index // 3, index % 3)
            strip.hide()
            return strip

        self.scenery_button = EntryButton('風景', 'mountain', opens=True)
        self.scenery = chips(SCENERY)
        self.scenery_button.toggled.connect(self.scenery.setVisible)
        rows.addWidget(self.scenery_button)
        rows.addWidget(self.scenery)
        for kind, name, key in DRAWN:
            control = EntryButton(name, kind, key)
            control.clicked.connect(lambda _=False, kind=kind: self.create(kind))
            self.kind_buttons[kind] = control
            rows.addWidget(control)
        self.range_button = EntryButton('範圍', 'depth_near', opens=True)
        self.ranges = chips(RANGES)
        # 3.3: 顏色範圍 — a colour is picked on the photo (colour_range.py); no model
        self.colour_button = plain('顏色範圍', 'MaskChip', lambda: self.pick_colour(None, 'new'))
        set_tooltip(self.colour_button, '在照片上點一個顏色，選取照片裡相同顏色的地方；範圍可以再調整。')
        self.kind_buttons['colour'] = self.colour_button
        self.ranges.layout().addWidget(self.colour_button, len(RANGES) // 3 + (1 if len(RANGES) % 3 else 0), 0)
        self.range_button.toggled.connect(self.ranges.setVisible)
        rows.addWidget(self.range_button)
        rows.addWidget(self.ranges)
        box.addLayout(rows)
        box.addWidget(rule())
        self.people_title = QLabel('人物')
        self.people_title.setObjectName('MaskHead')
        box.addWidget(self.people_title)
        self.people_note = QLabel('')
        self.people_note.setObjectName('Meta')
        self.people_note.setWordWrap(True)
        self.people_note.hide()
        box.addWidget(self.people_note)
        self.people_row = PeopleRow(self)
        self.kind_buttons['person'] = self.everyone = self.people_row.everyone
        box.addWidget(self.people_row)
        self.new_note = QLabel('')
        self.new_note.setObjectName('Meta')
        self.new_note.setWordWrap(True)
        box.addWidget(self.new_note)
        return view

    def create(self, kind):
        """A new mask of `kind`, by the window's own way of making one (`_arm_light_mask`)."""
        w = self.w
        if w.current is None or w.current.photo is None:
            return
        index = w.light_kind.findData(kind)
        if index < 0 or len(w.current.optics.masks) >= 12:
            return
        w.light_kind.setCurrentIndex(index)
        w._arm_light_mask(True, False)
        self.sync()

    def start_new(self):
        self.w._cancel_grade_tool()
        self.adding = True
        self.sync()

    def show_list(self):
        if self.adding or self.person is not None:
            self.w._cancel_grade_tool()
            self.adding, self.person = False, None
            self.sync()
            self.w._refresh_grade_overlay()

    # --- 人物 --------------------------------------------------------------------------------------------------
    def _person_view(self):
        view = QWidget()
        box = QVBoxLayout(view)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(10)
        title = QLabel('新增遮罩')
        title.setObjectName('Heading')
        box.addWidget(title)
        self.person_row = PeopleRow(self, chosen=True)
        box.addWidget(self.person_row)
        self.whole_box = QCheckBox('整個人')
        self.whole_box.setChecked(True)
        box.addWidget(self.whole_box)
        box.addWidget(rule())
        self.part_boxes = {}
        for name, title in mask_people.PARTS:
            item = self.part_boxes[name] = QCheckBox(title)
            box.addWidget(item)
        self.parts_rule = rule()
        box.addWidget(self.parts_rule)
        self.all_box = QCheckBox('全選')
        box.addWidget(self.all_box)
        for item in (self.whole_box, self.all_box, *self.part_boxes.values()):
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            item.clicked.connect(lambda _=False, item=item: self._part_ticked(item))
        self.person_wait = QLabel('')      # while the selection is made (the first of a photo takes its time)
        self.person_wait.setObjectName('Meta')
        self.person_wait.setWordWrap(True)
        # (its room is kept while it says nothing: the boxes above and the buttons below do not move under the pointer)
        self.person_wait.setMinimumHeight(self.person_wait.fontMetrics().lineSpacing() * 3 + 4)
        self.person_wait.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.person_wait)
        self.person_note = QLabel('')      # the outline is the coarser one, and how to get the fine one
        self.person_note.setObjectName('Meta')
        self.person_note.setWordWrap(True)
        box.addWidget(self.person_note)
        ends = QHBoxLayout()
        ends.addStretch(1)
        self.cancel_button = plain('取消', 'MaskSmall', self.leave_person)
        self.make_button = plain('建立', 'MaskSmall', self.make_person)
        self.make_button.setObjectName('Primary')
        ends.addWidget(self.cancel_button)
        ends.addWidget(self.make_button)
        box.addLayout(ends)
        return view

    def find_people(self):
        """The persons of the photo are looked for, once, in the background, when the page for a new mask is shown."""
        w = self.w
        shot = w.current
        if shot is None or shot.photo is None or not self.shown():
            return
        source = shot.photo
        if self._people is not None and self._people[0] is source:
            return
        # On the frame the preview finds its selections on, with what that preview already knows of the photo: the mask
        # made next is then not found a second time, and the tint of the person's page is the mask's own selection.
        image, known = mask_people.frame_of(w, shot)
        analysis = shot.analysis
        self._people = source, analysis, None, 'fine', image, known

        def work():
            analysis_, found = mask_people.persons(image, analysis, known)
            return analysis_, found, mask_people.outline(image)

        def done(output, error):
            if w.closing or w.closed or self._people is None or self._people[0] is not source:
                return
            if error or output is None:
                self._people = source, None, error or '無法辨識人物', 'fine', image, known
            else:
                self._people = source, output[0], output[1], output[2], image, known
            self.sync()
        self.errand.run(work, done)

    def people(self):
        """The persons of the photo that is shown: a tuple, None while they are looked for, or a text (why not)."""
        shot = self.w.current
        held = self._people
        if shot is None or shot.photo is None or held is None or held[0] is not shot.photo:
            return None
        return held[2]

    def open_person(self, person):
        if person is None:                  # 所有人: one mask, each person a component of it
            self.person = None
            self.make_everybody()
            return
        self.w._cancel_grade_tool()
        self.person, self._person_error = person, ''
        with QSignalBlocker(self.whole_box), QSignalBlocker(self.all_box):
            self.whole_box.setChecked(True)
            self.all_box.setChecked(False)
        for item in self.part_boxes.values():
            with QSignalBlocker(item):
                item.setChecked(False)
        self.sync()
        self._tint_person()

    def leave_person(self):
        self.person, self._person_tint, self._person_wait = None, None, None
        self.sync()
        self.w._refresh_grade_overlay()

    def chosen_parts(self):
        """() for 整個人, else the parts that are ticked."""
        if self.whole_box.isChecked():
            return ()
        return tuple(name for name, item in self.part_boxes.items() if item.isChecked() and not item.isHidden())

    def _part_ticked(self, item):
        offered = [box for name, box in self.part_boxes.items() if self.person is not None and name in self.person.parts]
        if item is self.all_box:
            for box in offered:
                box.setChecked(self.all_box.isChecked())
            self.whole_box.setChecked(not self.all_box.isChecked() or not offered)
        elif item is self.whole_box:
            if self.whole_box.isChecked():
                for box in (*offered, self.all_box):
                    box.setChecked(False)
            elif not any(box.isChecked() for box in offered):
                self.whole_box.setChecked(True)         # (something is always selected)
        else:
            ticked = [box.isChecked() for box in offered]
            self.whole_box.setChecked(not any(ticked))
            self.all_box.setChecked(all(ticked))
        self._tint_person()

    def _tint_person(self):
        """What would be selected is shown on the photo in the colour of 顯示遮罩, at once."""
        w, person = self.w, self.person
        held = self._people
        if person is None or held is None or not isinstance(held[2], tuple):
            return
        source, analysis, _, _, image, known = held
        parts = self.chosen_parts()
        key = source, person, parts

        def work():
            return mask_people.matte(image, analysis, person, parts, known), mask_people.outline(image)

        def done(output, error):
            if w.closing or w.closed:
                return
            mine = self.person is person and self.chosen_parts() == parts
            if self._person_wait == key:
                self._person_wait = None
            if not error and output is not None and self._people is not None and self._people[0] is source:
                self._people = (*self._people[:3], output[1], *self._people[4:])       # (how it was made, now that it is)
            if mine:
                self._person_error = error or ''
                if not error and output is not None:
                    self._person_tint = key, output[0]
                self.sync()
                w._refresh_grade_overlay()
        if self._person_tint is not None and self._person_tint[0] == key:
            self._person_wait = None
            self.sync()
            w._refresh_grade_overlay()
        else:
            # Never on the interface thread: the first selection of a photo runs the fine network (15 to 40 s on a slow
            # computer). The page says so meanwhile and everything else goes on.
            self._person_wait, self._person_error = key, ''
            self.sync()
            self.errand.run(work, done)

    def person_cover(self, size):
        """For `_refresh_grade_overlay`: what the person's page shows on the photo, as it takes a coverage (what it is of,
        the objects it is made of, how it is made), or None."""
        held = self._person_tint
        shot = self.w.current
        if (self.person is None or held is None or held[0][1] is not self.person or shot is None or shot.photo is None
                or held[0][0] is not shot.photo):
            return None
        matte, warp = held[1], self.w.display_warp
        h, w = size

        def cover():
            import cv2
            opacity = cv2.resize(matte, (w, h), interpolation=cv2.INTER_LINEAR)
            return opacity if warp is None else warp.apply(opacity)
        return ('person', held[0][2]), (matte, warp), cover

    def make_person(self):
        w, person = self.w, self.person
        shot = w.current
        if person is None or shot is None or shot.photo is None or len(shot.optics.masks) >= 12:
            return
        mask = mask_people.mask_for(person, self.chosen_parts())
        self.person, self._person_tint, self._person_wait, self.adding = None, None, None, False
        self._append(mask, '建立人物遮罩')

    def make_everybody(self):
        """所有人: ONE mask whose components are the persons, so that one of them can be taken out afterwards."""
        people = self.people()
        shot = self.w.current
        if not isinstance(people, tuple) or not people or shot is None or shot.photo is None or len(shot.optics.masks) >= 12:
            return
        self.adding = False
        self._append(mask_people.everybody(people), '建立人物遮罩')

    def _append(self, mask, title):
        """One more mask after those of the photo, chosen and shown on the photo."""
        w = self.w
        masks = (*w.current.optics.masks, mask)
        if self._set(title, masks, len(masks) - 1):
            w.show_light_range.setChecked(True)
            w.modes.button(2).setChecked(True)
            w._set_view(2)
        self.sync()

    def add_component(self, row, part):
        """加入 / 減去 / 相交 with a selection that is made here (a person, parts of him, a colour)."""
        w = self.w
        masks = self._masks(row)
        if masks is None or len(masks[row].parts) >= 16:
            return
        masks[row] = replace(masks[row], parts=(*masks[row].parts, part))
        if self._set('遮罩組成', masks, row):
            w.light_parts.setCurrentIndex(len(masks[row].parts))
            w.show_light_range.setChecked(True)
        self.sync()

    # --- 顏色範圍 ------------------------------------------------------------------------------------------------
    def pick_colour(self, row, mode):
        """The next press on the photo picks the colour of a new mask (`row` None) or of a component of mask `row`."""
        w = self.w
        shot = w.current
        w._cancel_grade_tool()
        if shot is None or shot.photo is None:
            return
        if row is None and len(shot.optics.masks) >= 12 or row is not None and (
                self._masks(row) is None or len(shot.optics.masks[row].parts) >= 16):
            return
        if row is not None and w.light_picker.currentRow() != row:
            w.light_picker.setCurrentRow(row)
        self.colour_for = row, mode
        w.canvas.pick_color = 'range'
        w.canvas.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        w.canvas.update()
        w._message('點一下照片上要選取的顏色。')

    def colour_picked(self, position):
        """The colour at that place of the frame the selections are found on becomes a selection."""
        w = self.w
        shot, asked = w.current, self.colour_for
        w._cancel_grade_tool()
        self.colour_for = None
        if asked is None or shot is None or shot.photo is None:
            return
        colour = colour_range.sample(mask_people.frame_of(w, shot)[0], position)
        raw, negative = shot.decoded_options or (shot.raw, shot.negative)       # (of the frame that is seen)
        kelvin = raw.wb_kelvin if colour_range.as_shot_of(shot.photo) is not None and negative.mode == 'off' else 0
        row, mode = asked
        if row is None:
            if len(shot.optics.masks) < 12:
                self.adding = False
                self._append(colour_range.mask_for(colour, kelvin=kelvin), '建立顏色範圍遮罩')
        else:
            self.add_component(row, colour_range.part_for(colour, mode=mode, kelvin=kelvin))
        w._message('已選取這個顏色，可以用「範圍」調整選取的多寡。')

    def _range_changed(self, knob=None):
        """範圍 of the chosen component, a colour: more or less of what is like it."""
        w = self.w
        mask, shape, row = w._active_light_mask(), w._light_shape(), w.light_picker.currentRow()
        if mask is None or shape is None or not colour_range.is_kind(shape.kind):
            return
        kind = colour_range.with_range(shape.kind, self.range_knob.value / 100)
        if kind == shape.kind:
            return
        shot = w.current
        masks = list(shot.optics.masks)
        masks[row] = w._with_shape(mask, w._light_part_index(), kind=kind)
        # What it selects is known at once (no model: a comparison of colours on the frame of the preview), so the tint
        # and the photo follow the slider; the preview then finds the same.
        from .imaging import LightMask, Optics
        raw, negative = shot.decoded_options or (shot.raw, shot.negative)
        told = colour_range.on_frame(Optics(masks=(LightMask(kind, (0., 0.), (1., 1.)),)), raw, negative,
                                     colour_range.as_shot_of(shot.photo), shot.file).masks[0].kind
        selection = colour_range.matte(mask_people.frame_of(w, shot)[0], told, make=False)
        if w._change_photo('顏色範圍', knob=knob, optics=replace(shot.optics, masks=tuple(masks))):
            for former in [name for name in w.display_ai_mattes if name == shape.kind]:
                if not any(former in one.ai_kinds for one in masks):
                    del w.display_ai_mattes[former]
            w.display_ai_mattes[kind] = selection
            w._queue_preview()
            if w.drag_edit is None:
                w._refresh_grade_overlay()
            elif w.show_light_range.isChecked():
                w.canvas.grade_overlay = w._light_tint(w._active_light_mask(), w.LIGHT_OVERLAY_SIDE)
                w.canvas.update()
            self.sync()

    @staticmethod
    def without_own(mask):
        """`mask` without its own selection, the first added component taking its place (所有人 without the first person);
        None where nothing can take it."""
        if not mask.parts or mask.parts[0].mode != 'add' or mask.operation != 'none':
            return None
        first = mask.parts[0]
        return replace(mask, kind=first.kind, start=first.start, end=first.end, feather=first.feather,
                       inverted=first.inverted, strokes=first.strokes, angle=first.angle, parts=mask.parts[1:])

    def remove_own(self):
        """移除組成 while the mask's own selection is the chosen component."""
        w = self.w
        mask, row = w._active_light_mask(), w.light_picker.currentRow()
        changed = self.without_own(mask) if mask is not None and w._light_part_index() is None else None
        if changed is None:
            return False
        masks = self._masks(row)
        masks[row] = changed
        self._set('移除遮罩組成', masks, row)
        return True

    def _same_photo(self):
        """A function that says whether the photo shown is still the one shown now, with as many masks."""
        shot = self.w.current
        count = len(shot.optics.masks) if shot is not None else 0
        return lambda: self.w.current is shot and shot is not None and len(shot.optics.masks) == count

    def part_menu(self, parent, row, mode, menu=None):
        """What 加入 / 減去 (and 相交於… of the row's menu) offer: the fixed kinds as 2.8 has them, and since 3.3 the
        persons of the photo, each whole or by his parts."""
        w = self.w
        menu = QMenu(parent) if menu is None else menu
        mine = self._same_photo()       # (a menu is of the photo it was made for: never a component for another photo's mask)

        def fixed(kind):
            if not mine():
                return
            if w.light_picker.currentRow() != row:
                w.light_picker.setCurrentRow(row)
            w._add_light_part(mode, kind)
        for kind, title in w.mask_labels.items():
            menu.addAction(mask_type_icon(kind), title).triggered.connect(lambda _=False, kind=kind: fixed(kind))
        menu.addAction(mask_type_icon(colour_range.PREFIX), '顏色範圍').triggered.connect(
            lambda _=False: mine() and self.pick_colour(row, mode))
        if mode in ('add', 'subtract'):

            def thing():
                if not mine():
                    return
                if w.light_picker.currentRow() != row:
                    w.light_picker.setCurrentRow(row)
                self.object_entry.take_up(mode)
            menu.addAction(mask_type_icon('object@'), '物件').triggered.connect(lambda _=False: thing())
        people = self.people()
        if isinstance(people, tuple) and people:
            menu.addSeparator()
            for number, person in enumerate(people):
                one = menu.addMenu(QIcon(round_picture(person.picture, 20)), f'{tr("人物")} {number + 1}')
                for name, title in (('whole', '整個人'), *((name, title) for name, title in mask_people.PARTS
                                                         if name in person.parts)):
                    one.addAction(title).triggered.connect(
                        lambda _=False, person=person, name=name: mine() and self.add_component(
                            row, mask_people.part_for(person, () if name == 'whole' else (name,), mode)))
        from .i18n import localize
        localize(menu)
        return menu

    # --- the chosen component and the chosen mask ------------------------------------------------------------
    def _adjust_view(self):
        w = self.w
        view = QWidget()
        box = QVBoxLayout(view)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(7)
        top = QHBoxLayout()
        self.part_title = QLabel('')
        self.part_title.setObjectName('MaskHead')
        top.addWidget(self.part_title, 1)
        set_text(w.invert_light, '反轉')
        w.invert_light.setAccessibleName('反轉遮罩')
        top.addWidget(w.invert_light)
        box.addLayout(top)
        box.addWidget(w.light_feather)
        self.range_knob = Knob('範圍', 0, 100, round(colour_range.DEFAULT * 100), suffix='%')
        set_tooltip(self.range_knob, '選取多少與點選的顏色相近的地方：數值越大，選到的顏色越多。')
        w._bind_edit_knob(self.range_knob, self._range_changed)
        box.addWidget(self.range_knob)
        brush = QHBoxLayout()
        brush.addWidget(w.light_brush_button)
        brush.addWidget(w.light_brush_erase, 1)
        box.addLayout(brush)
        box.addWidget(w.light_brush_size)
        for control in (w.light_operation, w.light_operand):        # (only a mask of 2.4 to 2.7 that has one shows them)
            box.addWidget(control)
        actions = QHBoxLayout()
        actions.addWidget(w.redraw_light_button)
        actions.addWidget(w.remove_part_button)
        actions.addStretch(1)
        box.addLayout(actions)
        box.addWidget(w.light_status)
        box.addWidget(rule())
        self.mask_title = QLabel('')
        self.mask_title.setObjectName('MaskHead')
        box.addWidget(self.mask_title)
        box.addWidget(w.light_knobs['amount'])
        self.folds = {}
        knobs = w.light_knobs
        for key, title, names in (('light', '亮度', ('exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks')),
                                  ('color', '顏色', ('temperature', 'tint', 'hue', 'saturation')),
                                  ('effects', '效果', ('texture', 'clarity')),
                                  ('detail', '細節', ())):
            fold = Fold(title, f'mask_{key}', w.settings, expanded=key == 'light',
                        reset=lambda key=key: self.reset_fold(key))
            fold.fields = list(names)
            fold.toggled.connect(lambda _: w._let_go())
            for name in names:
                fold.addWidget(knobs[name])
            self.folds[key] = fold
            box.addWidget(fold)
        w._light_wheel_controls(self.folds['color'])
        self.folds['detail'].hide()             # (nothing in it yet)
        return view

    def reset_fold(self, key):
        """重設 on a category: those adjustments of the chosen mask go back to nothing."""
        w = self.w
        mask = w._active_light_mask()
        if mask is None:
            return
        w._let_go()
        plain_mask = type(mask)(mask.kind, mask.start, mask.end, exposure=0.)
        changes = {name: getattr(plain_mask, name) for name in self.folds[key].fields}
        if key == 'color':
            changes['wheels'] = plain_mask.wheels
        masks, row = list(w.current.optics.masks), w.light_picker.currentRow()
        masks[row] = replace(mask, **changes)
        if w._change_photo('重設遮罩調整', optics=replace(w.current.optics, masks=tuple(masks))):
            w._sync_light_controls()
            w._queue_preview()

    # --- what the list does to a mask ------------------------------------------------------------------------
    def _set(self, title, masks, row=None):
        """The masks of the photo become `masks` (one step of the history); mask `row` is the chosen one then."""
        w = self.w
        w._let_go()
        w._cancel_grade_tool()
        if not w._change_photo(title, optics=replace(w.current.optics, masks=tuple(masks))):
            return False
        w._sync_light_masks(w.light_picker.currentRow() if row is None else row)
        w._queue_preview()
        return True

    def _masks(self, row):
        shot = self.w.current
        masks = list(shot.optics.masks) if shot is not None and shot.photo is not None else []
        return masks if 0 <= row < len(masks) else None

    def set_hidden(self, row, hidden):
        if (masks := self._masks(row)) is not None:
            masks[row] = replace(masks[row], hidden=bool(hidden))
            self._set('隱藏遮罩' if hidden else '顯示遮罩', masks)

    def set_name(self, row, name):
        masks = self._masks(row)
        if masks is None:
            return
        name = '' if name == default_name(masks[row], row) else name[:60]
        if name != masks[row].name:
            masks[row] = replace(masks[row], name=name)
            self._set('重新命名遮罩', masks)

    @staticmethod
    def turned(mask):
        """`mask` covering what it did not and the other way round. One that is a single shape is turned as 2.8 turns
        it (反轉 of its shape, which 3.2.0 reads); one made of several is turned as a whole."""
        if mask.parts or mask.operation != 'none':
            return replace(mask, flipped=not mask.flipped)
        return replace(mask, inverted=not mask.inverted)

    def invert(self, row):
        if (masks := self._masks(row)) is not None:
            masks[row] = self.turned(masks[row])
            self._set('反轉遮罩', masks, row)

    def duplicate(self, row, turn=False):
        masks = self._masks(row)
        if masks is None or len(masks) >= 12:
            return
        # A copy of a mask the user named says whose copy it is; one of 遮罩 N is a mask with the next free number
        # (`mask_numbers.settled`, by the window's `_change_photo`).
        copy = replace(masks[row], name=f'{masks[row].name} {tr("複本")}'[:60] if masks[row].name else '')
        masks.insert(row + 1, self.turned(copy) if turn else copy)
        self._set('複製並反轉遮罩' if turn else '複製遮罩', masks, row + 1)

    def delete(self, row):
        w = self.w
        if self._masks(row) is not None:
            if w.light_picker.currentRow() != row:
                w.light_picker.setCurrentRow(row)
            w._remove_light_mask()

    def intersect(self, row, kind):
        w = self.w
        if self._masks(row) is not None:
            if w.light_picker.currentRow() != row:
                w.light_picker.setCurrentRow(row)
            w._add_light_part('intersect', kind)

    def row_menu(self, parent, row):
        w = self.w
        menu = QMenu(parent)
        mine = self._same_photo()
        full = w.current is not None and len(w.current.optics.masks) >= 12
        for title, action, enabled in (('重新命名', lambda: self.list_panel.rename(row), True),
                                       ('複製', lambda: self.duplicate(row), not full),
                                       ('複製並反轉', lambda: self.duplicate(row, True), not full),
                                       ('反轉', lambda: self.invert(row), True)):
            item = menu.addAction(title)
            item.setEnabled(enabled)
            item.triggered.connect(lambda _=False, action=action: mine() and action())
        more = menu.addMenu('相交於…')
        self.part_menu(None, row, 'intersect', more)
        more.setEnabled(w.current is not None and len(w.current.optics.masks[row].parts) < 16)
        menu.addSeparator()
        menu.addAction('刪除').triggered.connect(lambda _=False: mine() and self.delete(row))
        from .i18n import localize
        localize(menu)
        return menu

    def set_all_off(self, off):
        """「隱藏全部效果」: the photo is shown without what its masks do. Nothing of the photo is changed by it."""
        self.all_off = bool(off)
        with QSignalBlocker(self.list_panel.all_button):
            self.list_panel.all_button.setChecked(self.all_off)
        set_text(self.list_panel.all_button, '顯示全部效果' if self.all_off else '隱藏全部效果')
        self.w._queue_preview()

    def viewed(self, optics):
        """The optics the preview and the 100 % view draw: without the masks' effect while 「隱藏全部效果」 is on."""
        if not self.all_off or not optics.masks:
            return optics
        return replace(optics, masks=tuple(replace(mask, hidden=True) for mask in optics.masks))

    # --- the tint of 顯示遮罩 ---------------------------------------------------------------------------------
    def _tint_menu(self):
        w = self.w
        menu = QMenu(self.swatch)
        for name, colour in TINTS:
            action = menu.addAction(name)
            action.triggered.connect(lambda _=False, colour=colour: self.set_tint(colour))
        self.swatch.setMenu(menu)
        stored = str(w.settings.value('mask_page/tint', ''))
        try:
            colour = tuple(int(value) for value in stored.split(','))
        except ValueError:
            colour = ()
        self.set_tint(colour if len(colour) == 3 and all(0 <= value <= 255 for value in colour) else TINTS[0][1],
                      save=False)

    def set_tint(self, colour, save=True):
        w = self.w
        w.mask_tint = tuple(colour)
        self.swatch.setStyleSheet('QToolButton#MaskSwatch { background: rgb(%d, %d, %d); border: 1px solid #50545a; '
                                  'border-radius: 9px; } QToolButton#MaskSwatch::menu-indicator { image: none; }' % w.mask_tint)
        if save:
            w.settings.setValue('mask_page/tint', '%d,%d,%d' % w.mask_tint)
            w.grade_tints = []
            w._refresh_grade_overlay()

    # --- the page among the window's pages -------------------------------------------------------------------
    def shown(self):
        pages = getattr(self.w, 'pages', None)
        return pages is not None and pages.currentWidget() is self

    def page_changed(self):
        """Another page of the window is open, or this one: the graph and the capture line go where the eye is."""
        w = self.w
        if self.shown():
            if self._head_home is None:
                home = []
                for name in HEAD:
                    widget = getattr(w, name)
                    layout = widget.parentWidget().layout()
                    home.append((layout.indexOf(widget), layout, widget))
                self._head_home = sorted(home, key=lambda entry: entry[0])
                for _, _, widget in self._head_home:
                    self.head.addWidget(widget)
            self.sync()
        else:
            if self._head_home is not None:
                for index, layout, widget in self._head_home:
                    layout.insertWidget(index, widget)
                self._head_home = None
            self.adding, self.person = False, None
        w._update_active_group()
        self.place()

    def escape(self):
        """Esc with no tool in hand: from the page for a new mask back to the list; from the list back to the edit page."""
        if not self.shown() or self.w.gallery_open:
            return False
        if self.object_entry.put_down():        # (the object tool in hand goes first)
            return True
        held = QApplication.focusWidget()
        if isinstance(held, (QLineEdit, QAbstractSpinBox)) and self.isAncestorOf(held):
            held.clearFocus()                   # (Esc in a field of numbers ends the typing, it does not close the page)
            self.w.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        if self.person is not None:
            self.leave_person()
        elif self.adding and self.w.current is not None and self.w.current.optics.masks:
            self.show_list()
        else:
            self.w._change_page(1)
        return True

    def tool_in_hand(self):
        """A tool of this page waits for the photo: a gradient to be drawn, a colour to be picked, a thing to be pointed
        at, or the page of one person is open. (The mask brush paints a mask that is there: not this.)"""
        if not self.shown() or self.w.gallery_open or self.w.eyes.single:
            return False
        canvas = self.w.canvas
        return bool(canvas.draw_light or canvas.pick_color == 'range' or self.object_entry.in_hand or self.person is not None)

    def has_keys(self):
        """What was touched last is the list of masks (Delete is then for the mask, not for the photo)."""
        held = QApplication.focusWidget()
        return held is not None and (held is self.list_panel or self.list_panel.isAncestorOf(held))

    def sync(self):
        w = self.w
        shot = w.current
        masks = shot.optics.masks if shot is not None else ()
        if shot is not self._shot:
            self._shot, self.adding = shot, False
        elif len(masks) > self._count:
            self.adding = False         # (the one asked for is there)
        self._count = len(masks)
        if self.person is not None and (shot is None or self._people is None or self._people[0] is not shot.photo):
            self.person = None          # (another photo, or this one developed again)
        view = 'person' if self.person is not None else 'new' if not masks or self.adding else 'list'
        self.view = view
        self.new_view.setVisible(view == 'new')
        self.person_view.setVisible(view == 'person')
        if view == 'new':
            self.find_people()
        people = self.people()
        found = isinstance(people, tuple)
        for row in (self.people_row, self.person_row):
            row.show_people(people if found else (), self.person)
        # Nothing of 人物 where there is nobody; a line while they are looked for.
        self.people_title.setVisible(people is None or bool(people))
        set_text(self.people_note, '正在尋找照片裡的人物…' if people is None else people if isinstance(people, str) else '')
        self.people_note.setVisible(bool(self.people_note.text()))
        self.people_row.setVisible(found and bool(people))
        if view == 'person':
            offered = self.person.parts
            for name, item in self.part_boxes.items():
                item.setVisible(name in offered)
            self.parts_rule.setVisible(bool(offered))
            self.all_box.setVisible(bool(offered))
            key = self._people[0], self.person, self.chosen_parts()
            self.person_wait.setText(tr('無法選取這個人：') + self._person_error[:140] if self._person_error else
                                     tr('正在選取這個人… 每張照片第一次選取人物需要一點時間（較慢的電腦大約半分鐘），之後就很快。')
                                     if self._person_wait == key else '')
            how = self._people[3]
            set_text(self.person_note, {'coarse': mask_people.COARSE, 'plain': mask_people.PLAIN}.get(how, ''))
            self.person_note.setVisible(how != 'fine')
            self.make_button.setEnabled(bool(shot is not None and shot.photo is not None and len(masks) < 12))
        self.adjust_view.setVisible(view == 'list')
        self.back_button.setVisible(bool(masks))
        ready = bool(shot is not None and shot.photo is not None and len(masks) < 12)
        for control in self.kind_buttons.values():
            control.setEnabled(ready)
        self.people_row.setEnabled(ready)
        set_text(self.new_note, '' if shot is None or len(masks) < 12 else '一張照片最多 12 個遮罩。')
        self.new_note.setVisible(bool(self.new_note.text()))
        self.list_panel.sync(masks)
        mask, shape = w._active_light_mask(), w._light_shape()
        if mask is not None:
            if shape is mask and self.without_own(mask) is not None:
                w.remove_part_button.setEnabled(True)
            self.part_title.setText(kind_label(w, shape.kind))
            self.mask_title.setText(shown_name(mask, w.light_picker.currentRow()))
        coloured = mask is not None and shape is not None and colour_range.is_kind(shape.kind)
        self.range_knob.setVisible(coloured)
        if coloured and not self.range_knob.slider.isSliderDown():
            self.range_knob.set_value(colour_range.parse(shape.kind)[1] * 100)
        self.place()

    def thumbnails(self):
        if self.shown():
            self.list_panel.pictures()

    def place(self):
        """Whether the list is seen, and where: docked it belongs to the list view; floating it is over the photo on the
        page for a new mask too, and never while another page, the grid or a comparison is shown."""
        w, panel = self.w, self.list_panel
        shot = w.current
        masks = bool(shot is not None and shot.optics.masks)
        if panel.floating:
            on = (self.shown() and masks and not w.gallery_open and not w.focus_mode and not w.compare.on
                  and not w.eyes.single)
            if on:
                panel.settle()
                panel.raise_()
            panel.setVisible(on)
        else:
            panel.setVisible(masks and getattr(self, 'view', 'new') == 'list')
        if getattr(self, 'pins', None) is not None:
            self.pins.place()

    def mark_dock(self, on):
        side = self.w.editor_panel
        if on and side.isVisible():
            self.dock_mark.setGeometry(QRect(side.mapTo(self.w, QPoint(0, 0)), side.size()).adjusted(2, 2, -2, -2))
            self.dock_mark.raise_()
        self.dock_mark.setVisible(bool(on and side.isVisible()))

    def _restore(self):
        w = self.w
        w.centralWidget().installEventFilter(self)
        self.pins = Pins(self)
        if w.settings.value('mask_page/list_floating', False, type=bool):
            self.list_panel.set_floating(True, save=False)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.list_panel.floating:
            self.list_panel.fit()
        return False

    def retranslate(self):
        self.list_panel._signature = None       # (the names the program gave are in the language chosen)
        self.people_row._of = self.person_row._of = None
        self.object_entry.retranslate()
        self.sync()
