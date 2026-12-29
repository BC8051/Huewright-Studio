"""Creative Rays (Studio 2.4) controls: light list, per-light parameters, Kelvin slider, colour wheel and
canvas handles. Every change is an Optics.rays edit, so Undo/Redo, copy/paste, batch and catalog replay
work through the editor's existing edit history."""
from __future__ import annotations

from dataclasses import replace
import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen, QRadialGradient, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from . import creative_rays as R
from .i18n import set_text, set_tooltip, tr
from .light_gizmo import Shown
from .widgets import Knob, label, show_number

# (field, title, slider min, slider max, divisor, suffix). Slider value / divisor = engine value.
LIGHT_KNOBS = (
    ('intensity_ev', '照射強度', -400, 400, 100, ' EV'),
    ('x', '水平位置', -200, 300, 100, ''),
    ('y', '垂直位置', -200, 300, 100, ''),
    ('threshold', '發光門檻', 40, 100, 100, ''),      # (below .4 in a night photo the whole picture shines)
    ('density', '散射密度', 0, 400, 100, ''),
    ('haze', '霧氣', 0, 400, 100, ''),
    ('density_var', '霧的濃淡變化', 0, 100, 100, ''),
    ('surface', '地面受光', 0, 200, 100, ''),
    ('extinction', '光線衰減', 0, 400, 100, ''),
    ('phase_g', '前向散射', -20, 95, 100, ''),
    ('beam_softness', '光束柔度', 0, 100, 100, ''),
    ('penumbra', '半影柔邊', 0, 300, 100, ''),
    ('source_size', '光源尺寸', 0, 50, 100, ''),
    ('angular_size', '光源角徑', 0, 200, 10, '°'),
    ('beam_count', '光束數量', 0, 96, 1, ''),
    ('beam_width', '光紋寬度', 0, 100, 100, ''),
    ('spread', '光束覆蓋角', 2, 360, 1, '°'),
    ('direction', '光束方向', -180, 180, 1, '°'),
    ('length', '光束長度', 0, 100, 100, ''),
    ('cone_softness', '邊緣柔和', 0, 100, 100, ''),
    ('toward_camera', '朝向鏡頭', -100, 100, 100, ''),
    ('subject_light', '主體受光', 0, 100, 100, ''),
)
SCENE_KNOBS = (
    ('subject_protect', '主體保護', 0, 100, 100, ''),
    ('material_protect', '場景色彩保護', 0, 100, 100, ''),
    ('depth_trust', '深度遮擋', 0, 100, 100, ''),
    ('opacity', '整體強度', 0, 100, 100, ''),
)
TIPS = {
    'threshold': '照片裡多亮的地方才會射出光。調低：更多亮處一起發光；調高：只剩最亮的地方，例如太陽、窗戶、燈。',
    'density_var': '空氣裡的霧均不均勻。0 是平滑的光，數值越高越像一團一團的煙。',
    'surface': '光束照到的地板、牆面和物體跟著亮多少。0 只有空氣裡的光。',
    'beam_width': '光柱裡細條紋的粗細，不是整道光的寬度；整道光的寬度請用「光柱寬度」。',
}
COLOUR_MODES = (('natural', '色溫'), ('custom', '自訂色'), ('creative', '色溫＋色片'))
HANDLE = 11.
ARROW = 64.
EDGE_GRAB = 7.           # how close to a beam's edge line a press takes hold of it


def _direction(angle):
    return QPointF(math.cos(math.radians(angle)), math.sin(math.radians(angle)))


class ColorWheel(QWidget):
    """Hue around the rim (360°), saturation from the neutral centre to the rim. Click or drag to pick."""
    changed = Signal(float, float, bool)     # hue, saturation, still dragging
    finished = Signal()
    reset = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedSize(176, 176)
        self.setAccessibleName('光源色輪')
        self.setToolTip('點擊或拖曳選色；中心為中性白，外圈為高飽和度。雙擊恢復此光源的原始顏色。')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.hue, self.sat = 0., 0.
        self.dragging = False

    def set_value(self, hue, sat):
        self.hue, self.sat = hue % 360., min(max(sat, 0.), 1.)
        self.update()

    def _geometry(self):
        r = min(self.width(), self.height()) / 2 - 6
        return QPointF(self.width() / 2, self.height() / 2), r

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, r = self._geometry()
        ring = QConicalGradient(c, 0)
        for i in range(13):
            # Qt's conical gradient runs counter-clockwise; hue increases counter-clockwise from +x.
            ring.setColorAt(i / 12, QColor.fromHsvF((i / 12) % 1., 1., 1.))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ring)
        p.drawEllipse(c, r, r)
        centre = QRadialGradient(c, r)
        centre.setColorAt(0., QColor(255, 255, 255, 255))
        centre.setColorAt(1., QColor(255, 255, 255, 0))
        p.setBrush(centre)
        p.drawEllipse(c, r, r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor('#2a2c2f'), 1.))
        p.drawEllipse(c, r, r)
        a = math.radians(self.hue)
        m = c + QPointF(math.cos(a), -math.sin(a)) * self.sat * r
        p.setPen(QPen(QColor('#111214'), 3.))
        p.drawEllipse(m, 7, 7)
        p.setPen(QPen(QColor('#ffffff'), 1.6))
        p.drawEllipse(m, 7, 7)
        if self.hasFocus():
            p.setPen(QPen(QColor('#f4cc95'), 1.))
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def _pick(self, pos, dragging):
        c, r = self._geometry()
        d = pos - c
        sat = min(1., math.hypot(d.x(), d.y()) / r)
        hue = math.degrees(math.atan2(-d.y(), d.x())) % 360.
        self.set_value(hue, sat)
        self.changed.emit(self.hue, self.sat, dragging)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self._pick(event.position(), True)

    def mouseMoveEvent(self, event):
        if self.dragging:
            self._pick(event.position(), True)

    def mouseReleaseEvent(self, event):
        if self.dragging:
            self.dragging = False
            self.finished.emit()

    def mouseDoubleClickEvent(self, event):
        self.dragging = False
        self.reset.emit()

    def keyPressEvent(self, event):
        steps = {Qt.Key.Key_Left: (-2., 0.), Qt.Key.Key_Right: (2., 0.), Qt.Key.Key_Up: (0., .02),
                 Qt.Key.Key_Down: (0., -.02)}
        if event.key() in steps:
            dh, ds = steps[event.key()]
            self.set_value(self.hue + dh, self.sat + ds)
            self.changed.emit(self.hue, self.sat, False)
        else:
            super().keyPressEvent(event)


class RaysPanel(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.edit = R.RaysEdit()
        self.index = 0
        self.drag = None
        self.held = None        # the edit as it was when a handle was taken hold of
        self.shown = Shown()    # the photo's turns and mirror: position and direction are shown as they are seen
        self.edge_cursor = False
        ok, text = R.status()
        self.native_ok = ok
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(7)
        self.apply = QCheckBox('啟用創意光束')
        self.apply.clicked.connect(self._toggle)
        v.addWidget(self.apply)
        self.backend = label(text, 'Meta', True)
        v.addWidget(self.backend)

        line = QHBoxLayout()
        self.look = QButtonGroup(self)
        for i, (key, title) in enumerate((('natural', '自然'), ('dramatic', '戲劇化'))):
            b = QPushButton(title)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self._set_look(k))
            self.look.addButton(b, i)
            line.addWidget(b)
        v.addLayout(line)

        v.addWidget(label('光源', 'Section'))
        self.lights = QListWidget()
        self.lights.setAccessibleName('光源清單')
        self.lights.setMaximumHeight(112)
        self.lights.currentRowChanged.connect(self._select)
        self.lights.itemChanged.connect(self._item_toggled)
        v.addWidget(self.lights)
        line = QHBoxLayout()
        self.add_button = QPushButton('新增')
        self.add_button.clicked.connect(self._add)
        self.copy_button = QPushButton('複製')
        self.copy_button.clicked.connect(lambda: self._commit(R.duplicate_light(self.edit, self.index), '複製光源', select=-1))
        self.remove_button = QPushButton('刪除')
        set_tooltip(self.add_button, '新增光源（最多四盞）')
        self.remove_button.clicked.connect(self._remove)
        for b in (self.add_button, self.copy_button, self.remove_button):
            line.addWidget(b)
        v.addLayout(line)
        self.mode = QComboBox()
        self.mode.setAccessibleName('光效模式')
        for key in R.MODES:
            self.mode.addItem(R.MODE_NAMES[key], key)
        self.mode.activated.connect(lambda _: self._commit(
            R.change_mode(self.edit, self.index, self.mode.currentData()), '光效模式'))
        row = QHBoxLayout()
        row.addWidget(label('光效模式'))
        row.addWidget(self.mode, 1)
        v.addLayout(row)
        self.hint = label('', 'Meta', True)
        v.addWidget(self.hint)
        self.snap = QPushButton('吸附到最近的亮處')
        set_tooltip(self.snap, '把選取的光源移到離它最近、看起來像光源的亮處中央：燈、太陽、窗戶、樹葉間的天空。方向不變。')
        self.snap.clicked.connect(self._snap)
        v.addWidget(self.snap)
        self.small_note = label('這些光束是以前加的，沒有保護遠處的小主體。', 'Meta', True)
        self.small_button = QPushButton('保護小主體')
        set_tooltip(self.small_button, '小於畫面 2% 的人或動物也不會被光束蓋過。照片的樣子會改變，可使用復原。')
        self.small_button.clicked.connect(lambda: self._commit(R.set_scene(self.edit, subject_rule=2), '保護小主體'))
        self.small_seen = None, False
        for widget in (self.small_note, self.small_button):
            v.addWidget(widget)

        # 照射: how strong, and for a lamp (舞台聚光燈, 頂部光柱) how wide and how soft-edged. Filled below.
        v.addWidget(label('照射', 'Section'))
        self.shine = QVBoxLayout()
        self.shine.setSpacing(7)
        v.addLayout(self.shine)
        self.column_box = QWidget()
        self.column = QVBoxLayout(self.column_box)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(7)
        self.width_knob = Knob('光柱寬度', 1, 100, 10, suffix='%')
        self.width_knob.changed.connect(self._width_knob)
        self.width_knob.slider.sliderReleased.connect(editor._finish_drag_edit)
        self.column.addWidget(self.width_knob)
        self.width_note = label('', 'Meta', True)

        v.addWidget(label('光色', 'Section'))
        line = QGridLayout()
        line.setSpacing(3)
        self.colour_mode = QButtonGroup(self)
        for i, (key, title) in enumerate(COLOUR_MODES):
            b = QPushButton(title)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self._set_colour_mode(k))
            self.colour_mode.addButton(b, i)
            line.addWidget(b, 0 if i < 2 else 1, i if i < 2 else 0, 1, 1 if i < 2 else 2)
        v.addLayout(line)
        self.swatch = QWidget()
        self.swatch.setFixedHeight(14)
        self.swatch.setAccessibleName('目前光色')
        v.addWidget(self.swatch)

        self.kelvin_box = QWidget()
        kv = QVBoxLayout(self.kelvin_box)
        kv.setContentsMargins(0, 0, 0, 0)
        self.kelvin = Knob('色溫', *R.KELVIN_RANGE, 5600, suffix=' K')
        self.kelvin.changed.connect(lambda: self._kelvin(self.kelvin.value))
        self.kelvin.slider.sliderReleased.connect(editor._finish_drag_edit)
        kv.addWidget(self.kelvin)
        quick = QGridLayout()
        quick.setSpacing(3)
        for i, (kelvin, name) in enumerate(R.KELVIN_PRESETS):
            b = QPushButton(f'{kelvin}K')
            set_tooltip(b, name + '（色溫快捷設定，不是完整光譜模擬）')
            b.setAccessibleName(f'{kelvin} K · {name}')
            b.clicked.connect(lambda _=False, k=kelvin: self._kelvin(k, final=True))
            quick.addWidget(b, i // 3, i % 3)
        kv.addLayout(quick)
        self.kelvin_note = label('', 'Meta', True)
        kv.addWidget(self.kelvin_note)
        v.addWidget(self.kelvin_box)

        self.custom_box = QWidget()
        cv = QVBoxLayout(self.custom_box)
        cv.setContentsMargins(0, 0, 0, 0)
        wheel_row = QHBoxLayout()
        self.wheel = ColorWheel()
        self.wheel.changed.connect(self._wheel)
        self.wheel.finished.connect(editor._finish_drag_edit)
        self.wheel.reset.connect(self._reset_colour)
        wheel_row.addWidget(self.wheel)
        numbers = QGridLayout()
        numbers.setSpacing(4)
        self.hue_box = self._spin(0, 359, '°', '色相')
        self.sat_box = self._spin(0, 100, '%', '飽和度')
        self.hue_box.valueChanged.connect(lambda _: self._hs(self.hue_box.value(), self.sat_box.value() / 100))
        self.sat_box.valueChanged.connect(lambda _: self._hs(self.hue_box.value(), self.sat_box.value() / 100))
        numbers.addWidget(label('色相'), 0, 0)
        numbers.addWidget(self.hue_box, 0, 1)
        numbers.addWidget(label('飽和度'), 1, 0)
        numbers.addWidget(self.sat_box, 1, 1)
        self.rgb_boxes = []
        for i, name in enumerate('RGB'):
            box = self._spin(0, 255, '', name)
            box.valueChanged.connect(lambda _: self._rgb())
            numbers.addWidget(label(name), 2 + i, 0)
            numbers.addWidget(box, 2 + i, 1)
            self.rgb_boxes.append(box)
        self.hex = QLineEdit()
        self.hex.setAccessibleName('HEX 色碼')
        self.hex.setMaxLength(7)
        self.hex.setFixedWidth(78)
        self.hex.editingFinished.connect(self._hex)
        self.hex_shown = None
        numbers.addWidget(label('HEX'), 5, 0)
        numbers.addWidget(self.hex, 5, 1)
        wheel_row.addLayout(numbers)
        cv.addLayout(wheel_row)
        swatches = QHBoxLayout()
        swatches.setSpacing(3)
        for code, name in R.COLOR_PRESETS:
            b = QPushButton()
            b.setFixedSize(24, 20)
            set_tooltip(b, f'{name} {code}')
            b.setAccessibleName(name)
            b.setStyleSheet(f'background: {code}; border: 1px solid #3a3c3f; border-radius: 3px;')
            b.clicked.connect(lambda _=False, c=code: self._hs(*R.hex_to_hs(c), final=True))
            swatches.addWidget(b)
        swatches.addStretch(1)
        cv.addLayout(swatches)
        cv.addWidget(label('RGB／HEX 只決定色相與飽和度，亮度由「強度」控制。', 'Meta', True))
        v.addWidget(self.custom_box)
        reset = QPushButton('恢復此光源原始顏色')
        reset.clicked.connect(self._reset_colour)
        v.addWidget(reset)

        v.addWidget(label('光束', 'Section'))
        self.knobs = {}
        for key, title, lo, hi, div, suffix in LIGHT_KNOBS:
            k = Knob(title, lo, hi, lo, div, suffix)
            k.changed.connect(lambda key=key, k=k: self._light_knob(key, k))
            k.slider.sliderReleased.connect(editor._finish_drag_edit)
            self.knobs[key] = k
            (self.shine if key == 'intensity_ev' else self.column if key == 'cone_softness' else v).addWidget(k)
        self.column.addWidget(self.width_note)
        self.shine.addWidget(self.column_box)
        for key, tip in TIPS.items():
            set_tooltip(self.knobs[key], tip)
        v.addWidget(label('保護與整體', 'Section'))
        self.scene_knobs = {}
        for key, title, lo, hi, div, suffix in SCENE_KNOBS:
            k = Knob(title, lo, hi, lo, div, suffix)
            k.changed.connect(lambda key=key, k=k: self._scene_knob(key, k))
            k.slider.sliderReleased.connect(editor._finish_drag_edit)
            self.scene_knobs[key] = k
            v.addWidget(k)
        reset_all = QPushButton('重設創意光束')
        reset_all.clicked.connect(lambda: self._commit(self._as_seen(R.new_edit(self._first_mode())), '重設創意光束', select=0))
        v.addWidget(reset_all)
        v.addWidget(label('估計自單張照片的 2.5D 體積光；前景霧化、高調照片褪色與森林光束規律性為已知限制。', 'Meta', True))
        editor.canvas.installEventFilter(self)
        editor.canvas.rays_panel = self
        self._controls_enabled(False)
        self._show_presets()
        self.show_small_subject()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _spin(lo, hi, suffix, name):
        box = QSpinBox()
        box.setRange(lo, hi)
        box.setSuffix(suffix)
        box.setKeyboardTracking(False)
        box.setAccessibleName(name)
        box.setFixedWidth(68)
        return box

    def _first_mode(self):
        scene = self.edit.parsed()
        return scene.lights[0].mode if scene else 'window'

    def _light(self):
        scene = self.edit.parsed()
        return scene.lights[min(self.index, len(scene.lights) - 1)] if scene else None

    def _controls_enabled(self, on):
        for w in self.findChildren(QWidget):
            if w not in (self.apply, self.backend):
                w.setEnabled(on)

    def _commit(self, edit, title, *, gesture=None, knob=None, select=None):
        w = self.editor
        if w.syncing or w.current is None or w.current.photo is None:
            return False
        if select is not None:
            count = len(edit.parsed().lights) if edit.scene else 1
            self.index = count - 1 if select < 0 else min(select, count - 1)
        if w._change_photo(title, knob=knob, gesture=gesture, optics=replace(w.current.optics, rays=edit)):
            self.display(edit)
            w._queue_preview()
            return True
        return False

    def _set_light(self, title, *, gesture=None, knob=None, **fields):
        if self._light() is None:
            return
        self._commit(R.set_light(self.edit, self.index, **fields), title, gesture=gesture, knob=knob)

    # ------------------------------------------------------------------ actions
    def _as_seen(self, edit):
        """The last light, just made at its preset's position, put where that is SEEN: from the upper left also on a photo
        that was turned."""
        if self.shown == Shown():
            return edit
        light = edit.parsed().lights[-1]
        x, y = self.shown.stored_point(light.x, light.y)
        return R.set_light(edit, len(edit.parsed().lights) - 1, x=x, y=y, direction=self.shown.stored_angle(light.direction))

    def _add(self):
        self._commit(self._as_seen(R.add_light(self.edit)), '新增光源', select=-1)

    def _toggle(self, on):
        if on and not self.native_ok:
            self.apply.setChecked(False)
            return
        edit = ((replace(self.edit, enabled=True) if self.edit.scene else self._as_seen(R.new_edit())) if on
                else replace(self.edit, enabled=False))
        self._commit(edit, '創意光束', select=self.index if on else None)

    def _set_look(self, look):
        scene = self.edit.parsed()
        if scene is None or scene.look == look:
            return
        edit = R.set_scene(self.edit, look=look)
        for i in range(len(scene.lights)):
            edit = R.change_mode(edit, i, scene.lights[i].mode, look)
        self._commit(edit, '自然／戲劇化')

    def _select(self, row):
        if row >= 0:
            self.index = row
            self._display_light()
            self.editor.canvas.update()

    def _item_toggled(self, item):
        row = self.lights.row(item)
        if row >= 0 and not self.editor.syncing:
            self.index = row
            self._set_light('啟用光源', enabled=int(item.checkState() == Qt.CheckState.Checked))

    def _remove(self):
        self._commit(R.remove_light(self.edit, self.index), '刪除光源', select=max(0, self.index - 1))

    def _light_knob(self, key, knob):
        value = knob.value / knob.divisor
        fields = {key: int(value) if key == 'beam_count' else value}
        light = self._light()
        if light is not None and light.auto_strength:
            # From here on the automatic strength stays what it is at this value, and the slider acts.
            if key in ('density', 'haze') and light.auto_density < 0:
                fields.update(auto_density=light.density, auto_haze=light.haze)
            elif key in ('surface', 'density_var', 'threshold'):
                name = 'auto_' + key
                kept = getattr(light, name) if getattr(light, name) >= 0 else getattr(light, key)
                fields[name] = -1. if fields[key] == kept else kept         # (back where it was: as if never moved)
        if light is not None and key in ('x', 'y', 'direction'):
            fields = self.shown.moved(light, key, value, 'direction')
        self._set_light(knob.name, knob=knob, **fields)

    def _snap(self):
        light, editor = self._light(), self.editor
        if light is None or editor.current is None or editor.current.photo is None:
            return
        spot = editor.bright_spot((light.x, light.y))
        if spot is not None:
            self._set_light('吸附到最近的亮處', x=spot[0], y=spot[1])

    def show_small_subject(self):
        """The note about small subjects: for rays made before 3.1 on a photo that has one. Whether it has is known once the
        preview was made (`_rays_aux`)."""
        scene, shot = self.edit.parsed(), self.editor.current
        found = False
        if self.edit.active and scene.subject_rule < 2 and shot is not None and shot.photo is not None:
            subject = (self.editor.display_ai_mattes.get('_rays_aux') or (None, None))[1]
            if self.small_seen[0] is not subject:
                self.small_seen = subject, R.small_subject(shot.photo.image, subject)
            found = self.small_seen[1]
        self.small_note.setVisible(found)
        self.small_button.setVisible(found)

    def _width_knob(self):
        light = self._light()
        if R.has_beam_width(light):
            self._set_light(self.width_knob.name, knob=self.width_knob, **R.beam_width_fields(light, self.width_knob.value))

    def _scene_knob(self, key, knob):
        if self.edit.scene:
            self._commit(R.set_scene(self.edit, **{key: knob.value / knob.divisor}), knob.name, knob=knob)

    def _set_colour_mode(self, mode):
        light = self._light()
        if light is None:
            return
        fields = {'color_mode': mode}
        if mode == 'creative' and light.light_sat == 0.:
            fields['light_sat'] = .3
        if mode == 'custom' and light.light_sat == 0. and light.color_mode != 'custom':
            fields.update(light_hue=35., light_sat=.6)
        self._set_light('光色模式', **fields)

    def _kelvin(self, kelvin, final=False):
        light = self._light()
        if light is None:
            return
        mode = light.color_mode if light.color_mode in ('natural', 'creative') else 'natural'
        gesture = None if final else (self.kelvin if self.kelvin.slider.isSliderDown() else None)
        self._set_light('光源色溫', gesture=gesture, temperature=float(kelvin), kelvin_model='cie', color_mode=mode)

    def _wheel(self, hue, sat, dragging):
        self._hs(hue, sat, gesture=self.wheel if dragging else None)

    def _hs(self, hue, sat, *, gesture=None, final=False):
        light = self._light()
        if light is None:
            return
        mode = light.color_mode if light.color_mode in ('custom', 'creative') else 'custom'
        self._set_light('光源顏色', gesture=gesture, light_hue=float(hue % 360.), light_sat=float(sat), color_mode=mode)

    def _rgb(self):
        if self.editor.syncing:
            return
        r, g, b = (box.value() / 255. for box in self.rgb_boxes)
        self._hs(*R.rgb_to_hs(r, g, b))

    def _hex(self):
        try:
            self._hs(*R.hex_to_hs(self.hex.text()))
        except ValueError:
            light = self._light()
            if light is not None:
                self.hex.setText(R.hs_to_hex(light.light_hue, light.light_sat))

    def _reset_colour(self):
        if self._light() is not None:
            self.editor._finish_drag_edit()
            self._commit(R.reset_colour(self.edit, self.index), '恢復光源原始顏色')

    # ------------------------------------------------------------------ display
    def display(self, edit):
        if self.drag is not None and self.editor.drag_edit is None:
            self.drag = None
        self.edit = edit
        shot = self.editor.current
        self.shown = Shown() if shot is None else Shown.of(shot.geometry)
        scene = edit.parsed()
        self.apply.setChecked(edit.active)
        self.apply.setEnabled(self.native_ok)
        self._controls_enabled(edit.active)
        if scene is None:
            with QSignalBlocker(self.lights):
                self.lights.clear()
            self._show_presets()
            self.show_small_subject()
            self.editor.canvas.update()
            return
        self.index = min(self.index, len(scene.lights) - 1)
        with QSignalBlocker(self.lights):
            self.lights.clear()
            for i, light in enumerate(scene.lights):
                item = QListWidgetItem(f'{i + 1} · {tr(R.MODE_NAMES[light.mode])}')
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if light.enabled else Qt.CheckState.Unchecked)
                r, g, b = R.light_rgb(light)
                item.setForeground(QColor.fromRgbF(r, g, b))
                self.lights.addItem(item)
            self.lights.setCurrentRow(self.index)
        self.add_button.setEnabled(edit.active and len(scene.lights) < R.MAX_LIGHTS)
        self.copy_button.setEnabled(edit.active and len(scene.lights) < R.MAX_LIGHTS)
        with QSignalBlocker(self.look):
            self.look.button(R.LOOKS.index(scene.look)).setChecked(True)
        self._show_scene(scene)
        self._display_light()
        self.show_small_subject()
        self.editor.canvas.update()

    def _show_presets(self):
        """A photo without rays: what 啟用 would bring, not every slider at its left end nor the values of the photo before."""
        light = R.preset_light('window')
        x, y = self.shown.stored_point(light.x, light.y)
        if self.shown != Shown():
            light = light.with_(x=x, y=y, direction=self.shown.stored_angle(light.direction))
        self._show_light(light, 'natural')
        self._show_scene(R.default_scene('window'))

    def _show_scene(self, scene):
        for key, knob in self.scene_knobs.items():
            knob.default = round(getattr(R.default_scene(scene.lights[0].mode, scene.look), key) * knob.divisor)
            knob.set_value(getattr(scene, key) * knob.divisor)

    def _display_light(self):
        light = self._light()
        if light is not None:
            self._show_light(light, self.edit.parsed().look)

    def _show_light(self, light, look):
        preset = R.preset_light(light.mode, look)
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(R.MODES.index(light.mode))
        for key, knob in self.knobs.items():
            knob.default = round(getattr(preset, key) * knob.divisor)
            value = getattr(light, key)
            if key in ('x', 'y'):
                value = self.shown.point(light.x, light.y)[key == 'y']
            elif key == 'direction' and self.shown != Shown():
                value = (self.shown.angle(value) + 180.) % 360. - 180.
            knob.set_value(value * knob.divisor)
        lamp, idle = R.has_beam_width(light), R.idle_controls(light)
        self.column_box.setVisible(lamp)
        for key in ('threshold', 'source_size', 'beam_count', 'beam_width', 'direction'):
            self.knobs[key].setVisible(key not in idle)     # (a hidden slider keeps its value)
        self.knobs['spread'].setVisible(not lamp)           # a lamp's coverage is its 光柱寬度
        set_text(self.hint, '在照片上拖曳圓點移動光源（可拖到畫面外），拖曳箭頭端改變方向，拖曳光柱兩側的邊線改變寬度。' if lamp else
                 '在照片上拖曳圓點移動光源（可拖到畫面外）。' if 'direction' in idle else
                 '在照片上拖曳圓點移動光源（可拖到畫面外），拖曳箭頭端改變方向。')
        if lamp:
            column = R.beam_kind(light) == 'column'
            low, high = R.WIDTH_RANGE['column' if column else 'cone']
            with QSignalBlocker(self.width_knob.slider), QSignalBlocker(self.width_knob.box):
                self.width_knob.slider.setRange(round(low), round(high))
                self.width_knob.box.setRange(low, high)
                self.width_knob.box.setSuffix('%' if column else '°')
            self.width_knob.default = round(R.beam_width(preset))
            self.width_knob.set_value(R.beam_width(light))
            set_text(self.width_note, '光柱寬度：佔畫面對角線的百分比。也可以在照片上直接拖曳光柱兩側的邊線。' if column
                     else '光柱寬度：光錐的張角。也可以在照片上直接拖曳光錐兩側的邊線。')
        with QSignalBlocker(self.colour_mode):
            self.colour_mode.button([k for k, _ in COLOUR_MODES].index(light.color_mode)).setChecked(True)
        self.kelvin_box.setVisible(light.color_mode in ('natural', 'creative'))
        self.custom_box.setVisible(light.color_mode in ('custom', 'creative'))
        self.kelvin.default = round(R.kelvin_shown(preset))
        shown = R.kelvin_shown(light)
        self.kelvin.set_value(min(max(shown, R.KELVIN_RANGE[0]), R.KELVIN_RANGE[1]))
        note = ('P8 原始光色（約 {k} K）。拖曳色溫後改用 CIE 普朗克軌跡色溫。'.format(k=round(shown))
                if light.kelvin_model == 'p8' else 'CIE 普朗克軌跡色溫，於場景線性 sRGB 運算。')
        set_text(self.kelvin_note, note)
        self.wheel.set_value(light.light_hue, light.light_sat)
        boxes = (self.hue_box, self.sat_box, *self.rgb_boxes, self.hex)
        blockers = [QSignalBlocker(b) for b in boxes]
        show_number(self.hue_box, round(light.light_hue) % 360)
        show_number(self.sat_box, round(light.light_sat * 100))
        for box, value in zip(self.rgb_boxes, R.hs_to_rgb255(light.light_hue, light.light_sat)):
            show_number(box, value)
        colour = R.hs_to_hex(light.light_hue, light.light_sat)
        if not (self.hex.hasFocus() and self.hex.isModified()) or colour != self.hex_shown:
            self.hex.setText(colour)            # (not over a code that is being typed, as in the number fields)
        self.hex_shown = colour
        del blockers
        r, g, b = R.light_rgb(light)
        self.swatch.setStyleSheet(f'background: rgb({round(r * 255)}, {round(g * 255)}, {round(b * 255)});'
                                  'border-radius: 3px;')

    def leave(self):
        self.drag = None
        if self.edge_cursor:
            self.edge_cursor = False
            self.editor.canvas.unsetCursor()
        self.editor.canvas.update()

    # ------------------------------------------------------------------ canvas
    def _handles(self, box):
        """(index, light, shown origin, shown tip, off-frame) in canvas pixels. An origin outside the canvas is
        pinned to its edge, so every light stays reachable; its true position is in the X / Y controls."""
        scene = self.edit.parsed()
        if scene is None:
            return []
        frame = QRectF(self.editor.canvas.rect()).adjusted(HANDLE + 2, HANDLE + 2, -HANDLE - 2, -HANDLE - 2)
        # (`box` and what is returned are the tools' positions; the edge of the canvas is where things are drawn.
        # On a turned photo that is zoomed in the two differ: a light in view was pinned somewhere else.)
        warp = self.editor.canvas._warp()
        inverse = warp.inverted()[0] if warp is not None else None
        out = []
        for i, light in enumerate(scene.lights):
            origin = QPointF(box.x() + light.x * box.width(), box.y() + light.y * box.height())
            drawn = origin if warp is None else warp.map(origin)
            pinned = QPointF(min(max(drawn.x(), frame.left()), frame.right()),
                             min(max(drawn.y(), frame.top()), frame.bottom()))
            shown = origin if pinned == drawn else pinned if inverse is None else inverse.map(pinned)
            outside = pinned != drawn or not box.contains(origin)
            out.append((i, light, shown, shown + _direction(light.direction) * ARROW, outside))
        return out

    def _hit(self, pos, box):
        """(light index, 'width' | 'direction' | 'origin') under the pointer, or None. The width is taken by its
        square grip or anywhere along either edge line of the beam; the lamp and its arrow win where they overlap."""
        at = pos.x(), pos.y()
        handles = list(reversed(self._handles(box)))
        for i, light, origin, tip, _ in handles:
            if any(math.dist(at, (grip.x(), grip.y())) <= HANDLE for _, grip in self._beam_edges(light, origin, box)):
                return i, 'width'
            if math.dist(at, (tip.x(), tip.y())) <= HANDLE and 'direction' not in R.idle_controls(light):
                return i, 'direction'
            if math.dist(at, (origin.x(), origin.y())) <= HANDLE + 2:
                return i, 'origin'
        for i, light, origin, tip, _ in handles:
            for start, grip in self._beam_edges(light, origin, box):
                ex, ey = grip.x() - start.x(), grip.y() - start.y()
                along = ((at[0] - start.x()) * ex + (at[1] - start.y()) * ey) / max(ex * ex + ey * ey, 1e-6)
                near = start.x() + min(max(along, 0.), 1.) * ex, start.y() + min(max(along, 0.), 1.) * ey
                if math.dist(at, near) <= EDGE_GRAB:
                    return i, 'width'
        return None

    def _beam_edges(self, light, origin, box):
        """[(edge start, grip point)] for the two edges of a lamp's beam as drawn on the photo: a cone opens
        from the lamp by its angle; a column runs parallel to its axis at half its width on either side."""
        if not R.has_beam_width(light):
            return []
        reach = max(ARROW * 1.6, .3 * math.hypot(box.width(), box.height()))      # long enough to take hold of
        if R.beam_kind(light) == 'cone':
            return [(origin, origin + _direction(light.direction + side * light.spread) * reach) for side in (-.5, .5)]
        axis = _direction(light.direction)
        normal = QPointF(-axis.y(), axis.x())
        half = light.spread / 360. * math.hypot(box.width(), box.height())
        return [(origin + normal * (side * half), origin + normal * (side * half) + axis * reach) for side in (-1., 1.)]

    def _active(self):
        canvas = self.editor.canvas         # (as the handles of the lamps: not over the original, nor under another tool)
        return (self.edit.active and self.isVisible() and self.isEnabled()
                and not (canvas.mode == 'before' or canvas.pick_color or canvas.draw_light or canvas.brush)
                and self.editor.current is not None and self.editor.current.photo is not None)

    def _give_up(self):
        """Esc while a handle is held: the light is back where it was, and nothing is added to the history."""
        held, self.drag, self.held = self.held, None, None
        editor = self.editor
        if editor.drag_edit is not None and editor.drag_edit[0] is self:
            if editor._change_photo('移動光源', gesture=self, optics=replace(editor.current.optics, rays=held)):
                self.display(held)
            editor._finish_drag_edit()
        editor.canvas.update()

    def eventFilter(self, obj, event):
        if not self._active():
            return False
        kind = event.type()
        if kind == QEvent.Type.KeyPress and self.drag is not None and event.key() == Qt.Key.Key_Escape:
            self._give_up()
            return True
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        box = obj.photo_rect()
        if box.isEmpty():
            return False
        pos = obj.virtual_pos(event.position())    # (the photo may be drawn through a geometry)
        if kind == QEvent.Type.MouseMove and self.drag is None:
            # Over an edge of a beam the pointer says "drag me sideways"; elsewhere the canvas keeps its own.
            hit = self._hit(pos, box)
            over = hit is not None and hit[1] == 'width'
            if over != self.edge_cursor:
                self.edge_cursor = over
                if over:
                    obj.setCursor(Qt.CursorShape.SplitHCursor)
                else:
                    obj.unsetCursor()
            return False
        if kind == QEvent.Type.MouseButtonPress:
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            hit = self._hit(pos, box)
            if hit is None:
                return False
            self.index = hit[0]
            self.drag, self.held = hit, self.edit
            obj.setFocus(Qt.FocusReason.MouseFocusReason)       # (Esc comes here first)
            with QSignalBlocker(self.lights):
                self.lights.setCurrentRow(self.index)
            self._display_light()
            obj.update()
            return True
        if kind == QEvent.Type.MouseMove and self.drag is not None:
            i, what = self.drag
            light = self.edit.parsed().lights[i]
            if what == 'width':
                origin = next(h[2] for h in self._handles(box) if h[0] == i)
                d = pos - origin
                axis = _direction(light.direction)
                if R.beam_kind(light) == 'column':          # distance from the beam's axis → band width
                    across = abs(d.x() * -axis.y() + d.y() * axis.x())
                    value = across / max(math.hypot(box.width(), box.height()), 1.) * 360. / R.COLUMN_SPREAD_PER_PERCENT
                else:                                        # angle off the axis → opening angle
                    off = math.degrees(math.atan2(d.y(), d.x())) - light.direction
                    value = 2. * abs((off + 180.) % 360. - 180.)
                if math.hypot(d.x(), d.y()) > 4:
                    self._set_light('光柱寬度', gesture=self, **R.beam_width_fields(light, round(value, 1)))
            elif what == 'origin':
                x = (pos.x() - box.x()) / box.width()
                y = (pos.y() - box.y()) / box.height()
                self._set_light('移動光源', gesture=self, x=min(max(x, -2.), 3.), y=min(max(y, -2.), 3.))
            else:
                origin = next(h[2] for h in self._handles(box) if h[0] == i)
                d = pos - origin
                if math.hypot(d.x(), d.y()) > 4:
                    self._set_light('光束方向', gesture=self, direction=round(math.degrees(math.atan2(d.y(), d.x())), 1))
            return True
        if kind == QEvent.Type.MouseButtonRelease and self.drag is not None:
            if event.button() == Qt.MouseButton.LeftButton:     # (another button does not end the drag)
                self.drag = None
                self.editor._finish_drag_edit()
            return True
        return False

    def paint(self, painter, box):
        if not self._active():
            return
        painter.save()
        painter.setClipping(False)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, light, shown, tip, outside in self._handles(box):
            r, g, b = R.light_rgb(light)
            colour = QColor.fromRgbF(r, g, b)
            selected = i == self.index
            alpha = 255 if light.enabled else 110
            colour.setAlpha(alpha)
            if R.has_beam_width(light):
                # The beam's two edges, with a square grip on each to drag the width.
                for start, grip in self._beam_edges(light, shown, box):
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor(16, 18, 21, 170), 3.5))             # dark under-stroke: visible on
                    painter.drawLine(start, grip)                                  # bright photos too
                    painter.setPen(QPen(QColor(colour.red(), colour.green(), colour.blue(), 235 if selected else 150),
                                        1.6 if selected else 1.2))
                    painter.drawLine(start, grip)
                    painter.setPen(QPen(QColor(16, 18, 21, 220), 1.5))
                    painter.setBrush(QColor('#fff6e9') if selected else colour)
                    painter.drawRect(QRectF(grip.x() - 5, grip.y() - 5, 10, 10))
            elif light.emitter == 'both' and light.spread < 360:
                painter.setPen(QPen(QColor(colour.red(), colour.green(), colour.blue(), 120), 1., Qt.PenStyle.DashLine))
                for side in (-.5, .5):
                    painter.drawLine(shown, shown + _direction(light.direction + side * light.spread) * ARROW * 1.6)
            if 'direction' not in R.idle_controls(light):       # (no arrow that turns nothing)
                painter.setPen(QPen(QColor(16, 18, 21, 220), 4.))
                painter.drawLine(shown, tip)
                painter.setPen(QPen(colour, 2.))
                end = tip
                painter.drawLine(shown, end)
                head = _direction(light.direction)
                normal = QPointF(-head.y(), head.x())
                painter.setBrush(colour)
                painter.setPen(QPen(QColor(16, 18, 21, 220), 1.))           # (a white arrow on a window was not seen)
                painter.drawPolygon(QPolygonF([end + head * 6, end - head * 5 + normal * 5, end - head * 5 - normal * 5]))
            painter.setPen(QPen(QColor('#fff6e9') if selected else QColor(16, 18, 21, 220), 2.5 if selected else 1.5,
                                Qt.PenStyle.DashLine if outside else Qt.PenStyle.SolidLine))
            painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), 200 if light.enabled else 80))
            radius = HANDLE + (2 if selected else 0)
            if selected:
                ring = painter.pen()
                painter.setPen(QPen(QColor(16, 18, 21, 200), 5.))           # (nor was the white ring on the sun)
                painter.drawEllipse(shown, radius, radius)
                painter.setPen(ring)
            painter.drawEllipse(shown, radius, radius)
            painter.setPen(QColor('#111214'))
            place = painter.worldTransform().map(shown)
            painter.save()
            painter.resetTransform()                # (a turned or mirrored photo: the words stay upright)
            painter.drawText(QRectF(place.x() - radius, place.y() - radius, 2 * radius, 2 * radius),
                             Qt.AlignmentFlag.AlignCenter, str(i + 1))
            if outside:
                text = tr('畫面外')
                width = painter.fontMetrics().horizontalAdvance(text)
                left = place.x() + radius + 3
                if left + width > self.editor.canvas.width() - 4:       # (at the right edge it was cut off)
                    left = place.x() - radius - 3 - width
                painter.setPen(QColor('#f5ebdf'))
                painter.drawText(QPointF(left, max(place.y() - radius, painter.fontMetrics().ascent() + 2.)), text)
            painter.restore()
        painter.restore()
