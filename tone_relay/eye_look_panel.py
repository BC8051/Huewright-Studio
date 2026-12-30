"""眼影、眼線、睫毛、虹膜 on the page 人像 › 五官與妝感 (3.2): seven sliders, two colours and which of the eyes.

The sliders are among `MainWindow.retouch_knobs`, so that undo, dragging and the person who is chosen work as for all others. Here is
what is no slider. What the make-up is and how it is painted: eye_look.py.
"""
from dataclasses import replace

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QColorDialog, QHBoxLayout, QToolButton, QWidget

from . import eye_look
from .i18n import set_text, set_tooltip, tr
from .panel_widgets import Fold, Segmented
from .widgets import label

TITLE = '眼影、眼線、睫毛、虹膜'
# (slider, its title, the colour beside it or None, (the title of that, what its button does))
ROWS = (('eye_shadow', '眼影', 'eye_shadow_colour', ('眼影顏色', '選擇眼影顏色')), ('eye_shadow_size', '眼影範圍', None, None),
        ('eye_liner', '眼線', None, None), ('eye_liner_length', '眼線長度', None, None), ('eye_lashes', '睫毛', None, None),
        ('iris_tint', '虹膜顏色', 'iris_colour', ('虹膜的顏色', '選擇虹膜的顏色')))
SIDES = '左邊的眼睛', '右邊的眼睛'
SIDES_TIP = '照片上看到的左邊與右邊。按一下關掉那隻眼睛的眼影、眼線、睫毛和虹膜顏色。'
SWATCH = 26


def _swatch(colour):
    picture = QPixmap(2 * SWATCH, 2 * SWATCH)
    picture.setDevicePixelRatio(2.)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(255, 255, 255, 70), 1))
    painter.setBrush(colour)
    painter.drawRoundedRect(QRectF(4.5, 4.5, SWATCH - 9, SWATCH - 9), 4, 4)
    painter.end()
    return QIcon(picture)


class EyeLooks:
    """Part of the main window."""

    def _eye_look_panel(self, effects):
        """`effects(layout, ((name, title),))` makes the slider of a retouch setting."""
        fold = self.eye_look_fold = Fold(TITLE, 'eye-look', self.settings, expanded=False, nested=True)
        self.eye_colours = {}
        for name, title, colour, texts in ROWS:
            row = QHBoxLayout()
            row.setSpacing(4)
            effects(row, ((name, title),))
            if colour is None:
                row.addSpacing(SWATCH + 4)          # (the sliders end at one place)
            else:
                pick = self.eye_colours[colour] = QToolButton()
                pick.setFixedSize(SWATCH, SWATCH)
                pick.setIconSize(QSize(SWATCH, SWATCH))
                pick.setAutoRaise(True)
                pick.setAccessibleName(texts[0])
                set_tooltip(pick, texts[1])
                pick.clicked.connect(lambda _, colour=colour, texts=texts: self._pick_eye_colour(colour, *texts))
                row.addWidget(pick)
            fold.addLayout(row)
        for name in ('eye_shadow_size', 'eye_liner_length'):
            knob = self.retouch_knobs[name]
            knob.default = round(100 * self._no_eye_look()[name])
            knob.set_value(knob.default)
        fold.addWidget(label('畫在', 'Meta'))
        self.eye_sides = Segmented(SIDES, '畫在')
        self.eye_sides.group.setExclusive(False)
        set_tooltip(self.eye_sides, SIDES_TIP)
        self.eye_sides.changed.connect(self._eye_side_clicked)
        fold.addWidget(self.eye_sides)
        self.eye_note = label('', 'Meta', True)
        self.eye_note.hide()
        fold.addWidget(self.eye_note)
        return fold

    @staticmethod
    def _no_eye_look():
        from .retouch import EYE_LOOK
        return EYE_LOOK

    def _eye_choices(self):
        """What the panel has beside its sliders, for the retouch the sliders make."""
        seen = self._seen()
        return {name: getattr(seen, name) for name in ('eye_shadow_colour', 'iris_colour', 'eye_left_off', 'eye_right_off')}

    def _change_eye_look(self, title, **values):
        portrait = self._kept(replace(self._seen(), **values))
        if self._change_photo(title, portrait=portrait):
            self._sync()
            self._request_detection()
            self._queue_preview()

    def _pick_eye_colour(self, name, title, question):
        if self.current is None or self.current.photo is None:
            return
        colour = QColorDialog.getColor(QColor.fromRgbF(*eye_look.unpacked(getattr(self._seen(), name))), self, tr(question))
        if colour.isValid():
            self._change_eye_look(title, **{name: eye_look.packed((colour.redF(), colour.greenF(), colour.blueF()))})

    def _eye_fields(self):
        """The settings of the eye on the left and on the right as the photo is shown: mirrored, they are the other way round."""
        fields = 'eye_left_off', 'eye_right_off'
        return fields[::-1] if self.current is not None and self.current.geometry.flip else fields

    def _eye_side_clicked(self, index):
        if self.current is None or self.current.photo is None or self.syncing:
            return
        name = self._eye_fields()[index]
        self._change_eye_look(SIDES[index], **{name: 0. if getattr(self._seen(), name) else 1.})

    def _sync_eye_look(self):
        """The colours, the eyes, and why nothing is to be seen."""
        shot = self.current
        ready = shot is not None and shot.photo is not None
        seen = self._seen() if shot is not None else None
        for name, button in self.eye_colours.items():
            button.setEnabled(ready)
            button.setIcon(_swatch(QColor.fromRgbF(*eye_look.unpacked(getattr(seen, name) if seen is not None else self._no_eye_look()[name]))))
        self.eye_sides.setEnabled(ready)
        for index, name in enumerate(self._eye_fields()):
            self.eye_sides.group.button(index).setChecked(seen is None or not getattr(seen, name))
        text = eye_look.note(shot.analysis, seen, bool(shot.geometry.flip)) if ready and shot.analysis is not None else ''
        set_text(self.eye_note, text)
        self.eye_note.setVisible(bool(text))
