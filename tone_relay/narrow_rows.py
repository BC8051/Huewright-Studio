"""Rows of buttons in a window that is too narrow for their words (3.2).

How wide a word is depends on the language and on the fonts of the system: a row that fits here did not fit on another computer, and Qt squeezed
the last button. Buttons that have a sign give up their words instead, one after the other in an agreed order, and take them back when there is
room again. `text()` stays what it is: the tip says it then, and so does a screen reader."""
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPalette, QPen
from PySide6.QtWidgets import QComboBox, QLayout, QPushButton, QStyle, QStyleOptionButton, QToolTip

SIZE = 16                       # pixels of a sign


def _lines(painter, *lines):
    for line in lines:
        painter.drawPolyline([QPointF(x, y) for x, y in line])


def side_by_side(painter):
    painter.drawRect(QRectF(1.5, 3.5, 5.5, 9))
    painter.drawRect(QRectF(9, 3.5, 5.5, 9))


def whole(painter):
    painter.drawRect(QRectF(1.5, 3., 13., 10.))


def halves(painter):
    whole(painter)
    painter.fillRect(QRectF(8., 3., 6.5, 10.), painter.pen().color())


def sheets(painter):
    painter.drawRect(QRectF(1.5, 5.5, 9, 8))
    _lines(painter, ((4.5, 2.5), (13.5, 2.5), (13.5, 10.5)))


def funnel(painter):
    _lines(painter, ((1.5, 3.), (14.5, 3.), (9.5, 8.5), (9.5, 13.5), (6.5, 12.), (6.5, 8.5), (1.5, 3.)))


def order(painter):
    _lines(painter, ((4.5, 2.5), (4.5, 13.5)), ((1.8, 5.2), (4.5, 2.5), (7.2, 5.2)), ((11.5, 2.5), (11.5, 13.5)), ((8.8, 10.8), (11.5, 13.5), (14.2, 10.8)))


def swap(painter):
    _lines(painter, ((2.5, 5.), (13.5, 5.)), ((10.8, 2.3), (13.5, 5.), (10.8, 7.7)), ((13.5, 11.), (2.5, 11.)), ((5.2, 8.3), (2.5, 11.), (5.2, 13.7)))


def to_the_left(painter):
    _lines(painter, ((2., 2.5), (2., 13.5)), ((14., 8.), (5., 8.)), ((8.2, 4.8), (5., 8.), (8.2, 11.2)))


def linked(painter):
    painter.drawRoundedRect(QRectF(1.5, 5., 7.5, 6.), 3., 3.)
    painter.drawRoundedRect(QRectF(7., 5., 7.5, 6.), 3., 3.)


def eye(painter):
    for bow in (2., 14.):
        painter.drawPolyline([QPointF(1.5 + 13 * at / 12, 8 + (bow - 8) * .8 * (1 - (at / 6 - 1) ** 2)) for at in range(13)])
    painter.drawEllipse(QPointF(8., 8.), 2.2, 2.2)


class SignButton(QPushButton):
    """A button that can be its sign alone."""

    def __init__(self, text, sign, parent=None):
        super().__init__(text, parent)
        self.sign, self.short = sign, False

    def set_short(self, on):
        if on != self.short:
            self.short = on
            self.updateGeometry()
            self.update()

    def saving(self):
        """The pixels it gives back as a sign (not below 0)."""
        return max(0, self.fontMetrics().horizontalAdvance(self.text()) - SIZE)

    def _narrow(self, size):
        if self.short:
            size.setWidth(size.width() - self.saving())
        return size

    def sizeHint(self):
        return self._narrow(super().sizeHint())

    def minimumSizeHint(self):
        return self._narrow(super().minimumSizeHint())

    def paintEvent(self, event):
        if not self.short:
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        painter = QPainter(self)
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
        painter.setPen(QPen(self.palette().color(group, QPalette.ColorRole.ButtonText), 1.3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.translate((self.width() - SIZE) / 2, (self.height() - SIZE) / 2)
        self.sign(painter)
        painter.end()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self.short:
            QToolTip.showText(event.globalPos(), '\n'.join(filter(None, (self.text(), self.toolTip()))), self)
            return True
        return super().event(event)


class NarrowRow(QObject):
    """A row, a widget with a horizontal layout, whose `buttons` give up their words in this order while it is too narrow. `room()`: how
    wide the row may be; what gives way by itself (a label that is elided to nothing) is in `without`."""

    def __init__(self, bar, layout, buttons, room=None, without=()):
        super().__init__(bar)
        self.bar, self.layout_, self.buttons, self.without = bar, layout, tuple(buttons), tuple(without)
        self.room = room or bar.width
        self.fitted = None
        self.watched = [bar, *(item for item in (layout.itemAt(at).widget() for at in range(layout.count())) if item is not None and item.layout())]
        for widget in self.watched:
            widget.installEventFilter(self)

    def _items(self):
        return [item for item in (self.layout_.itemAt(at).widget() for at in range(self.layout_.count()))
                if item is not None and not item.isHidden() and item not in self.without]

    def _state(self):
        return self.room(), tuple((id(item), item.sizeHint().width()) for item in self._items()), tuple(button.saving() for button in self.buttons)

    def eventFilter(self, _watched, event):
        # (Only when something is different: the fit asks for a layout itself, whose request comes back here.)
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize, QEvent.Type.Show) and self._state() != self.fitted:
            self.fit()
        return False

    def fit(self):
        items, margins = self._items(), self.layout_.contentsMargins()
        need = (sum(item.sizeHint().width() for item in items) + self.layout_.spacing() * max(0, len(items) - 1 + len(self.without))
                + margins.left() + margins.right() + sum(button.saving() for button in self.buttons if button.short and not button.isHidden()))
        for button in self.buttons:
            if button.isHidden():
                continue
            short = need > self.room()
            if short:
                need -= button.saving()
            button.set_short(short)
        self.fitted = self._state()


class FitTexts(QObject):
    """3.3: drop-down lists and a text field in a row that is too narrow keep the room their own words need. (Qt made the lists
    equally wide, each as wide as its longest entry asks, and squeezed them alike: at 1030 x 670 with a panel open at the left
    「已編輯與未編輯」 and the hint of the tag filter were cut while 「所有旗標」 had room to spare.) The widths follow the
    language and the entry that is chosen.

    Where the letters of the computer are so wide that the words of all do not fit in the row however the window is divided
    (a system without proportional fonts, a long language), each keeps its share of the row instead, so that the row ends
    where its bar ends; the tip of one that is cut then says its words first. `room()`: the widest the bar can be (`FitTexts.widest`);
    without it nothing is shared."""
    LIST, FIELD = 28, 14            # what a list and a field need beside their words (arrow, frame, padding)

    def __init__(self, bar, widgets, room=None):
        super().__init__(bar)
        self.bar, self.widgets, self.room = bar, tuple(widgets), room
        bar.installEventFilter(self)
        for widget in self.widgets:
            widget.installEventFilter(self)
        self.fit()

    def words(self, widget):
        return widget.currentText() if isinstance(widget, QComboBox) else widget.placeholderText()

    def needed(self, widget):
        return widget.fontMetrics().horizontalAdvance(self.words(widget)) + (self.LIST if isinstance(widget, QComboBox) else self.FIELD)

    def _row(self, layout):
        for at in range(layout.count() if layout is not None else 0):
            item = layout.itemAt(at)
            if item.widget() is self.widgets[0]:
                return layout
            if item.layout() is not None and (found := self._row(item.layout())) is not None:
                return found
        return None

    def most(self):
        """The width the widgets can have together: the widest bar without the margins and the spaces between them; None
        when that is not known."""
        width = self.room() if self.room is not None else None
        row = self._row(self.bar.layout())
        if width is None or row is None:
            return None
        width -= self.bar.width() - self.bar.contentsRect().width() + row.spacing() * (len(self.widgets) - 1)
        while row is not None:                      # (the row and the layouts it lies in)
            margins = row.contentsMargins()
            width -= margins.left() + margins.right()
            row = row.parent() if isinstance(row.parent(), QLayout) else None
        return width

    def cut(self, widget):
        """Whether the widget is narrower than its words need."""
        return widget.minimumWidth() < self.needed(widget)

    def fit(self):
        needs = [self.needed(widget) for widget in self.widgets]
        most = self.most()
        if most is not None and sum(needs) > most > 0:      # the words of all do not fit: shares of the row
            needs = [max(1, need * most // sum(needs)) for need in needs]
            needs[-1] += max(0, most - sum(needs))          # (what the rounding left)
        for widget, need in zip(self.widgets, needs):
            if widget.minimumWidth() != need:           # (only a change asks for a layout, which comes back here)
                widget.setMinimumWidth(need)

    def eventFilter(self, watched, event):
        if watched is self.bar:
            if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize, QEvent.Type.Show):
                self.fit()
        elif event.type() == QEvent.Type.ToolTip and self.cut(watched):
            QToolTip.showText(event.globalPos(), '\n'.join(filter(None, (self.words(watched), watched.toolTip()))), watched)
            return True
        return False

    @staticmethod
    def widest(splitter, part, bar):
        """The widest `bar`, a widget inside `part` of a splitter, can be while the window keeps its size: what is left when the
        other parts that are shown are as narrow as they may be. None while `part` is not in the splitter."""
        if splitter.indexOf(part) < 0:
            return None
        others = [splitter.widget(at) for at in range(splitter.count()) if splitter.widget(at) is not part and not splitter.widget(at).isHidden()]
        return (splitter.contentsRect().width() - splitter.handleWidth() * len(others) - sum(other.minimumWidth() for other in others)
                - (part.width() - bar.width()))
