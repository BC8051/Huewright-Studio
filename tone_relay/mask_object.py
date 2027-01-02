"""物件 on the mask page (3.3): brush roughly over a thing or drag a rectangle round it, as Lightroom's Objects.

This module is the page's part for `object_select.py`; the page itself (`mask_page.py`) needs three lines to have it:

    at the end of MaskPage.__init__:    mask_object.install(self)      (the row 物件 with its key S under 放射漸層)
    in MaskPage.escape, first:          if self.object_entry.put_down(): return True
    in MaskPage.retranslate:            self.object_entry.retranslate()
    the key S (shortcuts.py):           ('object', '工具', '物件遮罩', ('S',), lambda w: w.mask_page.object_entry.key())

Nothing else of the window is changed: the tool is a transparent sheet over the photo that takes the mouse while it is in
hand, so the canvas (`widgets.py`) has no code for it; 加入 and 減去 of the chosen mask get an entry 物件 each (the window's own
menus, at run time); the tool puts itself down when another tool is taken up, the page is left or the photo changes.

The mask that is made is an AI selection like any other (`object_select.mask_for`): the preview resolves it off the
interface thread, the first of a photo after the model has looked at the photo (a few seconds, said in the status line).
Whether the model is installed is asked off the interface thread as well; without it the page says what to install.
"""
from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import object_select
from .i18n import set_text, tr

HINT = '在物件上大致刷過，或拖出一個方框。'
LEAST = .012                # of the frame: a rectangle smaller than this is a slip of the hand
MODES = (('brush', '筆刷選取'), ('box', '框選'))


class Sheet(QWidget):
    """Over the photo while the tool is in hand: takes the drag and shows it. `drawn`: the kind of what was pointed at."""
    drawn = Signal(str)
    given_up = Signal()

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas, self.mode = canvas, 'brush'
        self.places, self.trail = [], []            # in fractions of the frame, and where they are on the sheet
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        self.setAccessibleName('物件選取')
        self.hide()

    def take(self, mode):
        self.mode, self.places, self.trail = mode, [], []
        self.setGeometry(self.canvas.rect())
        self.show()
        self.raise_()
        self.update()

    def _place(self, position):
        point = self.canvas.image_point(QPointF(position))
        return None if point is None else (min(max(float(point[0]), 0.), 1.), min(max(float(point[1]), 0.), 1.))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()                          # (the canvas pans with the other buttons)
            return
        place = self._place(event.position())
        if place is None:
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.places, self.trail = [place], [event.position()]
        self.update()

    def mouseMoveEvent(self, event):
        if not self.places or not event.buttons() & Qt.MouseButton.LeftButton:
            event.ignore()
            return
        place = self._place(event.position())
        if place is not None:
            self.places.append(place)
            self.trail.append(event.position())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.places:
            event.ignore()
            return
        places, self.places, self.trail = self.places, [], []
        self.update()
        if self.mode == 'box':
            (x0, y0), (x1, y1) = places[0], places[-1]
            kind = object_select.box_kind(places[0], places[-1]) if min(abs(x1 - x0), abs(y1 - y0)) >= LEAST else None
        else:
            kind = object_select.stroke_kind(places)
        if kind:
            self.drawn.emit(kind)

    def wheelEvent(self, event):
        event.ignore()                              # (the canvas zooms)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.given_up.emit()
        else:
            event.ignore()

    def paintEvent(self, _):
        if not self.trail:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.mode == 'box':
            box = QRectF(self.trail[0], self.trail[-1]).normalized()
            for pen in (QPen(QColor(17, 19, 21, 170), 3.2), QPen(QColor('#f5d39f'), 1.4, Qt.PenStyle.DashLine)):
                painter.setPen(pen)
                painter.drawRect(box)
        else:
            path = QPainterPath(self.trail[0])
            for point in self.trail[1:]:
                path.lineTo(point)
            if len(self.trail) == 1:
                path.lineTo(self.trail[0] + QPointF(.1, .1))
            pen = QPen(QColor(216, 50, 42, 120), 22, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPath(path)
        painter.end()


class Entry(QObject):
    """The row 物件 of the new-mask page with what opens under it, and the tool."""

    def __init__(self, page):
        super().__init__(page)
        from .mask_page import EntryButton, plain
        self.page, self.w = page, page.w
        self.part = None                            # 'add' / 'subtract': a component of the chosen mask, not a new mask
        self.photo = None                           # the photo the tool was taken up on
        self.button = EntryButton('物件', 'subject')      # (no key on the row: S is the similar photos' since 3.2)
        self.button.setAccessibleName('物件')
        self.button.clicked.connect(lambda _=False: self.take_up())
        page.kind_buttons['object'] = self.button
        self.strip = QWidget()
        box = QVBoxLayout(self.strip)
        box.setContentsMargins(36, 2, 0, 8)
        box.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.modes = QButtonGroup(self.strip)
        self.mode_buttons = {}
        for mode, name in MODES:
            chip = plain(name, 'MaskChip', lambda _=False, mode=mode: self.set_mode(mode), checkable=True)
            self.modes.addButton(chip)
            self.mode_buttons[mode] = chip
            row.addWidget(chip)
        row.addStretch(1)
        self.mode_buttons['brush'].setChecked(True)
        box.addLayout(row)
        self.note = QLabel('')
        self.note.setObjectName('Meta')
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self.library = plain('開啟模型庫', 'MaskLink', lambda _=False: self.w._model_center())
        self.library.hide()
        box.addWidget(self.library, 0, Qt.AlignmentFlag.AlignLeft)
        self.strip.hide()
        self.sheet = Sheet(self.w.canvas)
        self.sheet.drawn.connect(self._drawn)
        self.sheet.given_up.connect(self.put_down)
        self.w.canvas.installEventFilter(self)
        page.installEventFilter(self)
        for mode, control in getattr(self.w, 'part_buttons', {}).items():       # 加入 / 減去 of the chosen mask
            menu = control.menu() if mode in ('add', 'subtract') else None
            if menu is not None:
                action = menu.addAction(tr('物件'))
                action.setObjectName('ObjectPart')
                action.triggered.connect(lambda _=False, mode=mode: self.take_up(mode))

    # --- the tool -----------------------------------------------------------------------------------------------------
    @property
    def in_hand(self):
        return self.sheet.isVisible()

    def mode(self):
        return next(mode for mode, chip in self.mode_buttons.items() if chip.isChecked())

    def set_mode(self, mode):
        self.mode_buttons[mode].setChecked(True)
        if self.in_hand:
            self.sheet.take(mode)

    def key(self):
        """S: the tool is taken up on the mask page (which is opened for it), and put down again."""
        if self.in_hand:
            self.put_down()
            return
        w = self.w
        if hasattr(w, '_open_fine'):
            w._open_fine('mask')
        w._with_photo(self.take_up) if hasattr(w, '_with_photo') else self.take_up()

    def take_up(self, part=None):
        """The tool in hand, for a new mask or (`part`) for a component of the chosen one."""
        w = self.w
        shot = w.current
        if shot is None or shot.photo is None:
            return
        if part is None and len(shot.optics.masks) >= 12:
            return
        if part is not None and (w._active_light_mask() is None or len(w._active_light_mask().parts) >= 16):
            return
        w._cancel_grade_tool()
        self.part, self.photo = part, shot.photo
        self.library.hide()
        set_text(self.note, HINT)
        self.strip.show()
        w.modes.button(2).setChecked(True)          # as every tool that makes a mask: what it makes is seen in 效果,
        w._set_view(2)                              # and 原圖 showed neither the mask nor its red
        self.sheet.take(self.mode())
        w._message(tr(HINT))

        def answered(there, error):
            if w.closing or w.closed or not self.in_hand or there:
                return
            self.put_down()
            self.strip.show()
            set_text(self.note, object_select.NEEDS)
            self.library.show()
            w._message(tr(object_select.NEEDS))
        self.page.errand.run(object_select.available, answered)

    def put_down(self):
        """The tool out of hand. Whether it was in hand."""
        held = self.in_hand
        self.sheet.hide()
        self.sheet.places, self.sheet.trail = [], []
        self.part = self.photo = None
        if held:
            self.strip.hide()
            self.w.canvas.update()
        return held

    def _drawn(self, kind):
        w, part = self.w, self.part
        shot = w.current
        if shot is None or shot.photo is None or shot.photo is not self.photo:
            self.put_down()
            return
        masks = list(shot.optics.masks)
        if part is None:
            if len(masks) >= 12:
                self.put_down()
                return
            masks.append(object_select.mask_for(kind))
            row, title = len(masks) - 1, '建立物件遮罩'
        else:
            row, mask = w.light_picker.currentRow(), w._active_light_mask()
            if mask is None or not 0 <= row < len(masks) or len(mask.parts) >= 16:
                self.put_down()
                return
            masks[row] = replace(mask, parts=(*mask.parts, object_select.part_for(kind, part)))
            title = '遮罩組成'
        self.put_down()
        self.page.adding = False
        if self.page._set(title, masks, row):
            if part is not None:
                w.light_parts.setCurrentIndex(len(masks[row].parts))
            w.show_light_range.setChecked(True)
        self.page.sync()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.w.canvas:
            if kind == QEvent.Type.Resize and self.in_hand:
                self.sheet.setGeometry(self.w.canvas.rect())
            elif kind == QEvent.Type.Paint and self.in_hand:
                canvas, shot = self.w.canvas, self.w.current
                if (canvas.brush or canvas.draw_light or canvas.pick_color or shot is None or shot.photo is not self.photo
                        or not self.page.shown()):
                    self.put_down()                 # (another tool, another photo, another page)
        elif watched is self.page and kind == QEvent.Type.Hide:
            self.put_down()
        return False

    def retranslate(self):
        set_text(self.button, '物件')
        for mode, name in MODES:
            set_text(self.mode_buttons[mode], name)
        set_text(self.library, '開啟模型庫')


def install(page):
    """The row 物件 on the page for a new mask, under the last of the drawn kinds (放射漸層), with what opens under it. The
    page then has `object_entry`."""
    entry = page.object_entry = Entry(page)
    after = page.kind_buttons.get('radial')

    def rows(layout):
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item.widget() is after:
                return layout, index
            if item.layout() is not None:
                found = rows(item.layout())
                if found is not None:
                    return found
        return None
    found = rows(page.new_view.layout()) if after is not None else None
    layout, index = found if found is not None else (page.new_view.layout(), page.new_view.layout().count() - 1)
    layout.insertWidget(index + 1, entry.button)
    layout.insertWidget(index + 2, entry.strip)
    return entry
