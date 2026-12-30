"""場景特效 in the 光學 panel: petals, snow, sparks or rain. Every change is an edit of `Optics.scene_effects` (scene_effects.py)."""
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QCheckBox, QColorDialog, QPushButton

from . import depth, scene_effects
from .i18n import set_text, set_tooltip, tr
from .panel_widgets import Fold, Segmented
from .scene_effects import COLOURS, KINDS, STARTS, EffectEdit
from .widgets import Knob, label

TITLE = '場景特效'
NAMES = ('無', '花瓣', '雪', '火花', '雨')
MODEL = '沒有安裝深度模型：大部分放在人物後面，只有少量在前面。安裝後會照遠近分布。'
FRONT = '這張照片分不出人物和背景，特效全部在前面。'
# (field, title, slider min, slider max, suffix, hint); a slider step is a hundredth, of the angle a degree
KNOBS = (
    ('amount', '數量', 0, 100, '%', '加多時，已經在畫面上的不會移動。'),
    ('size', '大小', 30, 300, '%', '近的大、遠的小，這裡一起放大或縮小。'),
    ('angle', '方向', -90, 90, '°', '0 是垂直落下（火花是往上飄）。往右拉就往右斜。'),
    ('motion', '動態模糊', 0, 100, '%', '快門開著時移動了多遠：越大，拖得越長。'),
    ('focus', '失焦', 0, 100, '%', '離人物越遠、越靠近鏡頭的越模糊。0 是全部清楚。'),
)


class EffectsPanel(Fold):
    def __init__(self, editor):
        super().__init__(TITLE, 'scene_effects', editor.settings, expanded=False, reset=self._reset)
        self.editor = editor
        self.kinds = Segmented(NAMES, TITLE)
        self.kinds.changed.connect(self._chosen)
        self.note = label('', 'Meta', True)
        self.model_button = QPushButton('開啟模型庫…')
        self.model_button.clicked.connect(lambda: editor._model_center())
        for widget in (self.kinds, self.note, self.model_button):
            self.addWidget(widget)
        self.knobs = {}
        for name, title, low, high, suffix, tip in KNOBS:
            knob = Knob(title, low, high, 0, 1, suffix)
            knob.changed.connect(lambda name=name, knob=knob: self._moved(name, knob))
            knob.slider.sliderReleased.connect(editor._finish_drag_edit)
            for part in (knob.slider, knob):
                set_tooltip(part, tip)
            self.knobs[name] = knob
            self.addWidget(knob)
        self.colour = QPushButton('顏色…')
        self.colour.clicked.connect(self._colour)
        self.plain = QPushButton('恢復原本的顏色')
        self.plain.clicked.connect(lambda: self._edited('恢復特效顏色', colour=''))
        self.other = QPushButton('換一種排列')
        self.other.clicked.connect(self._other)
        set_tooltip(self.other, '數量和樣子不變，位置重新排過。')
        self.face = QCheckBox('避開臉')
        self.face.toggled.connect(self._face)
        set_tooltip(self.face, '落在臉上的會淡到看不見。')
        for widget in (self.colour, self.plain, self.other, self.face):
            self.addWidget(widget)
        self.display(None)

    # --- the edit ---------------------------------------------------------------------------------------------------------

    def _edit(self):
        shot = self.editor.current
        return shot.optics.scene_effects if shot is not None and shot.photo is not None else EffectEdit()

    def _commit(self, title, edit, knob=None):
        editor = self.editor
        if editor._change_photo(title, knob=knob, optics=replace(editor.current.optics, scene_effects=edit)):
            self.display(editor.current)
            if knob is None:
                editor._queue_preview(1)
            else:
                editor._queue_preview()

    def _edited(self, title, **changes):
        if self._edit().kind and not self.editor.syncing:
            self.editor._let_go()
            self._commit(title, replace(self._edit(), **changes))

    def _chosen(self, index):
        edit, editor = self._edit(), self.editor
        kind = ('', *KINDS)[index]
        if editor.current is None or editor.current.photo is None or kind == edit.kind:
            self.display(editor.current)
            return
        editor._let_go()
        if not kind:
            self._commit('移除場景特效', EffectEdit())
        else:                       # (each kind begins as it looks best; the arrangement and the face stay)
            seed = edit.seed if edit.kind else scene_effects.another_seed()
            self._commit(f'{TITLE} · {NAMES[index]}', replace(scene_effects.start(kind), seed=seed, face=edit.face))

    def _moved(self, name, knob):
        edit = self._edit()
        if edit.kind and not self.editor.syncing:
            value = float(knob.value) if name == 'angle' else knob.value / 100
            self._commit(f'{TITLE} · {knob.name}', replace(edit, **{name: value}), knob)

    def _face(self, on):
        self._edited('避開臉', face=on)

    def _other(self):
        self._edited('換一種排列', seed=scene_effects.another_seed())

    def _colour(self):
        edit = self._edit()
        if not edit.kind:
            return
        self.editor._let_go()
        chosen = QColorDialog.getColor(QColor(edit.colour or COLOURS[edit.kind]), self, tr('選擇特效的顏色'))
        if chosen.isValid():
            self._edited('特效顏色', colour='' if chosen.name() == COLOURS[edit.kind] else chosen.name())

    def _reset(self):
        editor = self.editor
        editor._let_go()
        if self._edit().kind:
            self._commit('重設場景特效', EffectEdit())
        elif editor.current is not None:
            editor._message('這個類別沒有需要重設的調整')

    # --- what is shown ----------------------------------------------------------------------------------------------------

    def display(self, shot):
        edit, ready = self._edit(), self.editor.current is not None and self.editor.current.photo is not None
        self.kinds.setEnabled(ready)
        self.kinds.set_index(('', *KINDS).index(edit.kind))
        for (name, knob), rest in zip(self.knobs.items(), STARTS.get(edit.kind, STARTS['petals'])):
            unit = 1 if name == 'angle' else 100
            knob.default = round(rest * unit)
            knob.set_value(getattr(edit, name) * unit)
        with QSignalBlocker(self.face):
            self.face.setChecked(edit.face)
        for widget in (*self.knobs.values(), self.colour, self.other, self.face):
            widget.setVisible(bool(edit.kind))
        self.plain.setVisible(bool(edit.kind and edit.colour))
        swatch = QPixmap(14, 14)
        swatch.fill(QColor(edit.colour or COLOURS.get(edit.kind, '#ffffff')))
        self.colour.setIcon(QIcon(swatch))
        self.show_result(self.editor.display_ai_mattes)

    def show_result(self, mattes):
        """What the settled preview says: why there is none, or that it cannot tell near from far."""
        edit, plan = self._edit(), mattes.get('_effects')
        why, model = (mattes.get('_skipped') or {}).get('scene_effects', ''), False
        if not why and plan is not None and plan.scene.how != 'depth':
            why = MODEL if plan.scene.how == 'subject' else FRONT
            model = self.editor.models_checked and not depth.ready()
        if not edit.active:
            why, model = '', False
        set_text(self.note, why)
        self.note.setVisible(bool(why))
        self.model_button.setVisible(model)
