"""Controls for non-destructive lights and depth-aware light shafts."""
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QComboBox, QHBoxLayout, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from .i18n import set_text, tr
from .relight import LightShafts, MAX_STUDIO_LIGHTS, StudioLight
from .widgets import Knob, label


_LIGHT_TYPES = (('點光源', 'point'), ('方向光', 'directional'), ('聚光燈', 'spot'),
                ('柔光箱', 'softbox'), ('環形燈', 'ring'))
_SCOPES = (('全圖', 'all'), ('近景', 'near'), ('遠景', 'far'),
           ('主體', 'subject'), ('背景', 'background'))
_LIGHT_PARAMETERS = (
    ('strength', '打光強度', 0, 100, 100, '%'),
    ('x', '燈光水平位置', 0, 100, 100, '%'),
    ('y', '燈光垂直位置', 0, 100, 100, '%'),
    ('distance', '燈光距離', 0, 100, 100, '%'),
    ('size', '光源尺寸', 0, 100, 100, '%'),
    ('azimuth', '光源方向', 0, 359, 1, '°'),
    ('tilt', '光源傾角', 0, 75, 1, '°'),
    ('cone', '聚光角度', 5, 85, 1, '°'),
    ('softness', '陰影柔和度', 0, 100, 100, '%'),
    ('temperature', '光源色溫', 2000, 10000, 1, ' K'),
)
_SHAFT_PARAMETERS = (
    ('amount', '光束強度', 0, 100, 100, '%'),
    ('x', '光束水平位置', 0, 100, 100, '%'),
    ('y', '光束垂直位置', 0, 100, 100, '%'),
    ('azimuth', '光束方向', 0, 359, 1, '°'),
    ('spread', '光束擴散', 0, 100, 100, '%'),
    ('density', '散射密度', 0, 100, 100, '%'),
    ('temperature', '光源色溫', 2000, 10000, 1, ' K'),
)


def _choice(layout, title, options):
    row = QHBoxLayout()
    row.addWidget(label(title))
    combo = QComboBox()
    for name, key in options:
        combo.addItem(name, key)
    row.addWidget(combo, 1)
    layout.addLayout(row)
    return combo


class StudioControls(QTabWidget):
    changed = Signal(str, object, dict)
    gesture_finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lights = ()
        self.shafts = LightShafts()
        self.selected = 0
        self.light_selection = QComboBox()
        self.add_light = QPushButton('新增光源')
        self.remove_light = QPushButton('移除光源')
        self.tint = QPushButton('選擇光色…')

        page = QWidget()
        light_layout = QVBoxLayout(page)
        light_layout.setSpacing(5)
        light_layout.addWidget(self.light_selection)
        row = QHBoxLayout()
        row.addWidget(self.add_light)
        row.addWidget(self.remove_light)
        light_layout.addLayout(row)
        self.light_kind = _choice(light_layout, '類型', _LIGHT_TYPES)
        self.light_scope = _choice(light_layout, '套用範圍', _SCOPES)
        light_layout.addWidget(self.tint)
        self.light_knobs = self._knobs(light_layout, _LIGHT_PARAMETERS, StudioLight(), self._change_light)
        self.addTab(page, '多光源')

        shafts = QWidget()
        shaft_layout = QVBoxLayout(shafts)
        shaft_layout.setSpacing(5)
        self.shaft_scope = _choice(shaft_layout, '套用範圍',
                                   tuple(item for item in _SCOPES if item[1] != 'subject'))
        self.shaft_knobs = self._knobs(shaft_layout, _SHAFT_PARAMETERS, LightShafts(), self._change_shaft)
        self.addTab(shafts, '體積光')
        self.light_selection.currentIndexChanged.connect(self._select_light)
        self.add_light.clicked.connect(self._add_light)
        self.remove_light.clicked.connect(self._remove_light)
        self.light_kind.currentIndexChanged.connect(
            lambda: self._change_light('光源類型', None, 'kind', self.light_kind.currentData()))
        self.light_scope.currentIndexChanged.connect(
            lambda: self._change_light('光源範圍', None, 'scope', self.light_scope.currentData()))
        self.shaft_scope.currentIndexChanged.connect(
            lambda: self._change_shaft('光束範圍', None, 'scope', self.shaft_scope.currentData()))
        self.tint.clicked.connect(self._choose_color)
        self._sync_light()

    def _knobs(self, layout, parameters, defaults, update):
        controls = {}
        for key, title, lower, upper, factor, suffix in parameters:
            knob = Knob(title, lower, upper, round(getattr(defaults, key) * factor), suffix=suffix)
            knob.changed.connect(lambda field=key, control=knob, scale=factor:
                                 update(control.name, control, field, control.value / scale if scale > 1
                                        else control.value))
            knob.slider.sliderReleased.connect(self.gesture_finished.emit)
            controls[key] = knob, factor
            layout.addWidget(knob)
        return controls

    def display(self, optics):
        self.lights = optics.studio_lights
        self.shafts = optics.light_shafts
        self.selected = min(self.selected, max(0, len(self.lights) - 1))
        labels = [f'光源 {i + 1}' for i in range(len(self.lights))]
        with QSignalBlocker(self.light_selection):
            if self.light_selection.count() != len(labels):
                self.light_selection.clear()
                for item in labels:
                    self.light_selection.addItem(tr(item))
            self.light_selection.setCurrentIndex(self.selected if self.lights else -1)
        with QSignalBlocker(self.shaft_scope):
            self.shaft_scope.setCurrentIndex(self.shaft_scope.findData(self.shafts.scope))
        for key, (knob, scale) in self.shaft_knobs.items():
            knob.set_value(getattr(self.shafts, key) * scale)
        self._sync_light()

    def _select_light(self, index):
        if 0 <= index < len(self.lights):
            self.gesture_finished.emit()
            self.selected = index
            self._sync_light()

    def _sync_light(self):
        exists = bool(self.lights)
        self.light_selection.setEnabled(exists)
        self.add_light.setEnabled(len(self.lights) < MAX_STUDIO_LIGHTS)
        for control in (self.remove_light, self.light_kind, self.light_scope, self.tint):
            control.setEnabled(exists)
        light = self.lights[self.selected] if exists else StudioLight()
        with QSignalBlocker(self.light_kind), QSignalBlocker(self.light_scope):
            self.light_kind.setCurrentIndex(self.light_kind.findData(light.kind))
            self.light_scope.setCurrentIndex(self.light_scope.findData(light.scope))
        tint = QColor.fromRgbF(*light.color)
        set_text(self.tint, f'光色 {tint.name().upper()}')
        for field, (knob, scale) in self.light_knobs.items():
            applicable = (field not in ('x', 'y', 'size', 'distance') or light.kind != 'directional')
            if field in ('azimuth', 'tilt'):
                applicable = light.kind != 'point'
            if field == 'cone':
                applicable = light.kind == 'spot'
            knob.setEnabled(exists and applicable)
            knob.set_value(getattr(light, field) * scale)

    def _add_light(self):
        if len(self.lights) < MAX_STUDIO_LIGHTS:
            self.selected = len(self.lights)
            self.changed.emit('新增光源', None, {'studio_lights': (*self.lights, StudioLight())})

    def _remove_light(self):
        if self.lights:
            remaining = self.lights[:self.selected] + self.lights[self.selected + 1:]
            self.changed.emit('移除光源', None, {'studio_lights': remaining})

    def _change_light(self, title, knob, key, value):
        if self.lights:
            light = replace(self.lights[self.selected], **{key: value})
            updated = self.lights[:self.selected] + (light,) + self.lights[self.selected + 1:]
            self.changed.emit(title, knob, {'studio_lights': updated})

    def _change_shaft(self, title, knob, key, value):
        self.changed.emit(title, knob, {'light_shafts': replace(self.shafts, **{key: value})})

    def _choose_color(self):
        if not self.lights:
            return
        color = QColorDialog.getColor(QColor.fromRgbF(*self.lights[self.selected].color),
                                      self, tr('選擇光色'))
        if color.isValid():
            self._change_light('光色', None, 'color', (color.redF(), color.greenF(), color.blueF()))
