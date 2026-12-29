"""Controls for non-destructive lights and procedural light shafts.

A photo without lamps gets lamps of version 2 (relight2.py: `Optics.light_model`). One that has lamps of version 1 stays
with version 1, also when lamps are added to it, until the user presses 改用新版打光: an edited photo keeps its look."""
from dataclasses import replace
import os

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QHBoxLayout, QPushButton, QTabWidget,
                               QSizePolicy, QVBoxLayout, QWidget)

from .i18n import localize, set_text, set_tooltip, tr
from .light_gizmo import Shown
from .light_scene import turned_about
from .relight import LightShafts, MAX_STUDIO_LIGHTS, SHAFT_PRESETS, StudioLight
from .widgets import Knob, label

# The way to the lamps: the panel, the handles on the photo and the entry of the tool search. 2.3.2 took it out of the
# window (docs/studio/RELEASE-2.3.2.md); the owner had it put back on 2026-12-29. HUEWRIGHT_RELIGHT_PANEL=0 closes it
# again without a new build: the window is then as in 3.0.1. A photo that has lamps is drawn and exported with
# them either way.
ENTRY = True


def entry_open():
    asked = os.environ.get('HUEWRIGHT_RELIGHT_PANEL', '').strip()
    return ENTRY if asked not in ('0', '1') else asked == '1'


_LIGHT_TYPES = (('點光源', 'point'), ('方向光', 'directional'), ('聚光燈', 'spot'),
                ('柔光箱', 'softbox'), ('環形燈', 'ring'))
_SCOPES = (('全圖', 'all'), ('近景', 'near'), ('遠景', 'far'),
           ('主體', 'subject'), ('背景', 'background'))
_SHAFT_MASKS = (('關閉', 'none'), ('保護區域', 'protect'), ('恢復區內光束', 'restore'))
_LIGHT_PARAMETERS = (
    ('strength', '打光強度', 0, 100, 100, '%'),
    ('x', '燈光水平位置', -100, 200, 100, '%'),
    ('y', '燈光垂直位置', -100, 200, 100, '%'),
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
    ('density', '散射密度', 0, 100, 100, '%'),
    ('azimuth', '光束方向', 0, 359, 1, '°'),
    ('length', '光束長度', 5, 300, 100, '%'),
    ('spread', '光束擴散', 0, 100, 100, '%'),
    ('width', '光束寬度', 0, 100, 100, '%'),
    ('count', '光束數量', 1, 16, 1, ''),
    ('occlusion', '前景遮擋', 0, 100, 100, '%'),
    ('temperature', '光源色溫', 2000, 10000, 1, ' K'),
)
_SHAFT_ADVANCED = (
    ('x', '光束水平位置', -100, 200, 100, '%'),
    ('y', '光束垂直位置', -100, 200, 100, '%'),
    ('spacing', '光束間距', 0, 100, 100, '%'),
    ('softness', '邊緣柔和度', 0, 100, 100, '%'),
    ('haze', '霧氣強度', 0, 100, 100, '%'),
    ('depth_fade', '深度衰減', 0, 100, 100, '%'),
    ('anisotropy', '散射方向性', 0, 100, 100, '%'),
    ('particles', '微粒強度', 0, 100, 100, '%'),
    ('seed', '隨機種子', 0, 9999, 1, ''),
)


def _choice(layout, title, options):
    row = QHBoxLayout()
    row.addWidget(label(title))
    combo = QComboBox()
    combo.setAccessibleName(title)
    for name, key in options:
        combo.addItem(name, key)
    row.addWidget(combo, 1)
    layout.addLayout(row)
    return combo


def _show_tint(button, rgb):
    color = QColor.fromRgbF(*rgb)
    if button.property('tint') != color.name():
        swatch = QPixmap(16, 16)
        swatch.fill(color)
        button.setIcon(QIcon(swatch))
        button.setProperty('tint', color.name())
    set_text(button, f'光色 {color.name().upper()}')


class StudioControls(QTabWidget):
    changed = Signal(str, object, dict)
    gesture_finished = Signal()
    selection_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lights = ()
        self.shafts = LightShafts()
        self.model = 1              # the version of the lamps of the photo shown
        self.selected = 0
        self.depth_available = True
        self.ask_depth = None       # says whether there is a depth model, for a lamp added before that is known
        self.shown = Shown()        # the photo's turns and mirror: position and direction are shown as they are seen
        self.tabBar().setObjectName('FineTabs')
        self.tabBar().setExpanding(True)
        self.setDocumentMode(True)
        self.show_guides = QCheckBox('顯示控制點')
        self.show_guides.setChecked(True)
        self.show_guides.setToolTip('控制點不會出現在輸出的照片。')
        self.light_enabled = QCheckBox('啟用光源')
        self.shaft_enabled = QCheckBox('啟用丁達爾')
        self._headers = []

        page, light_layout = self._page(self.light_enabled)
        self.light_selection = QComboBox()
        self.light_selection.setAccessibleName('選取光源')
        self.add_light = QPushButton('新增光源')
        self.add_light.setObjectName('Primary')
        self.duplicate_light = QPushButton('複製光源')
        self.remove_light = QPushButton('移除光源')
        self.tint = QPushButton()
        self.light_hint = label('', 'Meta', True)
        light_layout.addWidget(self.light_hint)
        self.upgrade_lights = QPushButton('改用新版打光')
        self.upgrade_lights.setToolTip('保留每盞燈的位置、方向與滑桿設定，照片的樣子會改變。可使用復原回到原有打光。')
        light_layout.addWidget(self.upgrade_lights)
        # The light the photo was taken in: one setting of the photo, not of a lamp.
        self.ambient = Knob('壓暗環境光', 0, 100, 0, suffix='%')
        self.ambient.layout().itemAt(0).widget().setMinimumWidth(94)
        set_tooltip(self.ambient, '調低照片原本的光，讓新的燈決定主體的明暗。0% 保留原本的光。整張照片共用，不屬於單一盞燈。')
        self.ambient.changed.connect(lambda: self.changed.emit(
            self.ambient.name, self.ambient, {'light_ambient': self.ambient.value / 100}))
        self.ambient.slider.sliderReleased.connect(self.gesture_finished.emit)
        light_layout.addWidget(self.ambient)
        light_layout.addWidget(self.light_selection)
        row = QHBoxLayout()
        row.addWidget(self.add_light)
        row.addWidget(self.duplicate_light)
        row.addWidget(self.remove_light)
        light_layout.addLayout(row)
        self.snap = QPushButton('吸附到最近的亮處')
        set_tooltip(self.snap, '把選取的光源移到離它最近、看起來像光源的亮處中央：燈、太陽、窗戶、樹葉間的天空。方向不變。')
        light_layout.addWidget(self.snap)
        self.light_editors = QWidget()
        editors = QVBoxLayout(self.light_editors)
        editors.setContentsMargins(0, 0, 0, 0)
        self.light_kind = _choice(editors, '類型', _LIGHT_TYPES)
        self.light_scope = _choice(editors, '套用範圍', _SCOPES)
        self.light_depth = QCheckBox('使用 AI 深度')
        self.light_depth.setToolTip('使用本機深度模型，讓光源依場景表面起伏變化。')
        editors.addWidget(self.light_depth)
        editors.addWidget(self.tint)
        self.light_knobs = self._knobs(editors, _LIGHT_PARAMETERS, StudioLight(), self._change_light)
        light_layout.addWidget(self.light_editors)
        light_layout.addStretch()
        self.addTab(page, '多光源')

        shafts, shaft_layout = self._page(self.shaft_enabled)
        self.shaft_hint = label('光束可離線使用。在照片上拖曳光源、方向與範圍。', 'Meta', True)
        shaft_layout.addWidget(self.shaft_hint)
        row = QHBoxLayout()
        self.shaft_preset = QComboBox()
        self.shaft_preset.setAccessibleName('光束預設')
        for title, _ in SHAFT_PRESETS:
            self.shaft_preset.addItem(title)
        self.apply_preset = QPushButton('套用')
        self.apply_preset.setObjectName('Primary')
        row.addWidget(self.shaft_preset, 1)
        row.addWidget(self.apply_preset)
        shaft_layout.addLayout(row)
        self.upgrade_shafts = QPushButton('改用新版光束')
        self.upgrade_shafts.setToolTip('保留光源位置與滑桿設定。可使用復原回到原有光束。')
        shaft_layout.addWidget(self.upgrade_shafts)
        self.shaft_scope = _choice(shaft_layout, '套用範圍',
                                   tuple(item for item in _SCOPES if item[1] != 'subject'))
        self.shaft_knobs = self._knobs(shaft_layout, _SHAFT_PARAMETERS, LightShafts(), self._change_shaft)
        self.shaft_knobs['length'][0].setToolTip('長度依照片長邊計算。')
        self.shaft_knobs['spread'][0].setToolTip('調整光束扇形角度，或平行光帶的總寬度。')
        self.shaft_knobs['occlusion'][0].setToolTip('光束太暗時可降低遮擋。背景模式仍會保護主體。')
        self.shaft_assists = QWidget()
        assists = QVBoxLayout(self.shaft_assists)
        assists.setContentsMargins(0, 0, 0, 0)
        self.manual_mask = _choice(assists, '手動遮擋', _SHAFT_MASKS)
        self.manual_mask.setToolTip('拖曳照片上的遮擋區中心與外框。適合保護臉部與前景，或修正遮罩。')
        row = QHBoxLayout()
        self.depth_occlusion = QCheckBox('使用 AI 深度')
        self.depth_occlusion.setToolTip('選用相對深度以近似遮擋。')
        self.subject_holdout = QCheckBox('保護 AI 主體')
        self.subject_holdout.setToolTip('沿用本機主體遮罩，可透過手動遮擋修正。')
        row.addWidget(self.depth_occlusion)
        row.addWidget(self.subject_holdout)
        assists.addLayout(row)
        shaft_layout.addWidget(self.shaft_assists)
        self.shaft_tint = QPushButton()
        shaft_layout.addWidget(self.shaft_tint)
        self.advanced = QPushButton('進階光束設定')
        self.advanced.setCheckable(True)
        shaft_layout.addWidget(self.advanced)
        detail = QWidget()
        extra_layout = QVBoxLayout(detail)
        extra_layout.setContentsMargins(0, 0, 0, 0)
        self.parallel = QCheckBox('平行投射')
        extra_layout.addWidget(self.parallel)
        self.window_aperture = QCheckBox('窗面入光')
        self.window_aperture.setToolTip('依垂直窗面限制平行光束的入口。')
        extra_layout.addWidget(self.window_aperture)
        self.shaft_knobs.update(self._knobs(extra_layout, _SHAFT_ADVANCED, LightShafts(), self._change_shaft))
        detail.hide()
        self.advanced.toggled.connect(detail.setVisible)
        shaft_layout.addWidget(detail)
        shaft_layout.addStretch()
        self.addTab(shafts, '丁達爾／體積光')
        self.currentChanged.connect(self._tab_changed)
        self._tab_changed(0)

        self.upgrade_lights.clicked.connect(self._upgrade_lights)
        self.duplicate_light.clicked.connect(self._duplicate_light)
        self.light_enabled.clicked.connect(lambda on: self._change_light('啟用光源', None, 'enabled', on))
        self.shaft_enabled.clicked.connect(self._toggle_shafts)
        self.apply_preset.clicked.connect(self._apply_preset)
        self.upgrade_shafts.clicked.connect(self._upgrade_shafts)
        self.parallel.clicked.connect(lambda on: self._change_shaft('平行投射', None, 'parallel', on))
        self.window_aperture.clicked.connect(lambda on: self._change_shaft('窗面入光', None, 'window_aperture', on))
        self.depth_occlusion.clicked.connect(lambda on: self._change_shaft('使用 AI 深度', None, 'use_depth', on))
        self.subject_holdout.clicked.connect(
            lambda on: self._change_shaft('保護 AI 主體', None, 'protect_subject', on))
        self.manual_mask.currentIndexChanged.connect(
            lambda: self._change_shaft('手動遮擋', None, 'mask_mode', self.manual_mask.currentData()))
        self.shaft_tint.clicked.connect(self._choose_shaft_color)
        self.light_selection.currentIndexChanged.connect(self._select_light)
        self.add_light.clicked.connect(self._add_light)
        self.remove_light.clicked.connect(self._remove_light)
        self.light_kind.currentIndexChanged.connect(
            lambda: self._change_light('光源類型', None, 'kind', self.light_kind.currentData()))
        self.light_scope.currentIndexChanged.connect(
            lambda: self._change_light('光源範圍', None, 'scope', self.light_scope.currentData()))
        self.light_depth.clicked.connect(lambda on: self._change_light('使用 AI 深度', None, 'use_depth', on))
        self.shaft_scope.currentIndexChanged.connect(
            lambda: self._change_shaft('光束範圍', None, 'scope', self.shaft_scope.currentData()))
        self.tint.clicked.connect(self._choose_color)
        self._sync_light()
        self._sync_shafts()

    def show_turned(self, geometry):
        shown = Shown.of(geometry)
        if shown != self.shown:
            self.shown = shown
            self._sync_light()

    def lamps_only(self):
        """Without the old light shafts, which have no way in (Creative Rays took their place in 2.4)."""
        self.setCurrentIndex(0)
        self.setTabVisible(1, False)
        self.tabBar().hide()

    def sizeHint(self):
        # QTabWidget reserves the tallest hidden tab's preferred height. Use
        # the visible page so the single-light and bloom sections stay in reach.
        return self.minimumSizeHint()

    def heightForWidth(self, width):
        page = self.currentWidget()
        if page is None:
            return super().heightForWidth(width)
        extra = max(0, page.heightForWidth(width) - page.minimumSizeHint().height())
        return self.minimumSizeHint().height() + extra

    def _page(self, checkbox):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 9, 2, 0)
        layout.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(checkbox)
        row.addStretch()
        self._headers.append(row)
        layout.addLayout(row)
        return page, layout

    def _tab_changed(self, index):
        for i in range(self.count()):
            policy = QSizePolicy.Policy.Preferred if index == i else QSizePolicy.Policy.Ignored
            self.widget(i).setSizePolicy(policy, policy)
        self._headers[index].addWidget(self.show_guides)
        self.show_guides.show()
        self.updateGeometry()

    def _knobs(self, layout, parameters, defaults, update):
        controls = {}
        for key, title, lower, upper, factor, suffix in parameters:
            knob = Knob(title, lower, upper, round(getattr(defaults, key) * factor), suffix=suffix)
            knob.layout().itemAt(0).widget().setMinimumWidth(94)
            if suffix == ' K':
                knob.box.setFixedWidth(68)
            knob.changed.connect(lambda field=key, control=knob, scale=factor:
                                 update(control.name, control, field, control.value / scale if scale > 1
                                        else control.value))
            knob.slider.sliderReleased.connect(self.gesture_finished.emit)
            controls[key] = knob, factor
            layout.addWidget(knob)
        return controls

    def display(self, optics):
        self.lights = optics.studio_lights
        self.model = optics.light_model
        self.ambient.set_value(optics.light_ambient * 100)
        self.shafts = optics.light_shafts
        self.selected = min(self.selected, max(0, len(self.lights) - 1))
        labels = [f'光源 {i + 1}' for i in range(len(self.lights))]
        with QSignalBlocker(self.light_selection):
            if self.light_selection.count() != len(labels):
                self.light_selection.clear()
                self.light_selection.addItems(labels)
                localize(self.light_selection)
            self.light_selection.setCurrentIndex(self.selected if self.lights else -1)
        self._sync_shafts()
        self._sync_light()

    def _sync_shafts(self):
        self.shaft_enabled.setChecked(self.shafts.active)
        self.parallel.setChecked(self.shafts.parallel)
        self.upgrade_shafts.setVisible(not self.shafts.procedural)
        set_text(self.shaft_hint, ('程序化光束 · CPU。拖曳光源、方向與範圍。'
                                   if self.shafts.procedural else '此照片沿用舊版光束。'))
        self.shaft_assists.setVisible(self.shafts.procedural)
        self.depth_occlusion.setEnabled(self.depth_available)
        self.depth_occlusion.setChecked(self.shafts.use_depth)
        self.subject_holdout.setChecked(self.shafts.protect_subject)
        self.window_aperture.setVisible(self.shafts.procedural and self.shafts.parallel)
        self.window_aperture.setChecked(self.shafts.window_aperture)
        item_model = self.shaft_scope.model()
        for scope in ('near', 'far'):
            item_model.item(self.shaft_scope.findData(scope)).setEnabled(self.depth_available)
        self.shaft_knobs['spacing'][0].setEnabled(self.shafts.count > 1)
        _show_tint(self.shaft_tint, self.shafts.color)
        with QSignalBlocker(self.shaft_scope), QSignalBlocker(self.manual_mask):
            self.shaft_scope.setCurrentIndex(self.shaft_scope.findData(self.shafts.scope))
            self.manual_mask.setCurrentIndex(self.manual_mask.findData(self.shafts.mask_mode))
        for key, (knob, scale) in self.shaft_knobs.items():
            knob.set_value(getattr(self.shafts, key) * scale)

    def set_depth_available(self, available):
        if self.depth_available == available:
            return
        self.depth_available = available
        self._sync_light()
        self._sync_shafts()

    def _select_light(self, index):
        if 0 <= index < len(self.lights):
            self.gesture_finished.emit()
            self.selected = index
            self._sync_light()
            self.selection_changed.emit()

    def _sync_light(self):
        exists = bool(self.lights)
        self.light_selection.setVisible(exists)
        self.light_editors.setVisible(exists)
        self.light_enabled.setVisible(exists)
        self.remove_light.setVisible(exists)
        self.duplicate_light.setVisible(exists)
        self.duplicate_light.setEnabled(exists and len(self.lights) < MAX_STUDIO_LIGHTS)
        released = exists and self.model == 1
        hint = ('先新增光源，再拖曳照片上的控制點。最多可放置四盞燈。' if not exists else
                '此照片沿用舊版打光：燈只會加亮，沒有影子。' if released else '拖曳數字移動光源，拖曳外圈調整範圍。')
        set_text(self.light_hint, hint)
        self.upgrade_lights.setVisible(released)
        self.ambient.setVisible(exists and not released)
        self.ambient.setEnabled(any(light.active for light in self.lights))     # (without a lamp that is on: no effect)
        set_tooltip(self.light_knobs['softness'][0], '讓燈光的邊緣變柔。舊版打光沒有影子。' if released else
                    '影子邊緣的軟硬。0% 邊緣清楚，數值越高越柔、散得越開。')
        set_tooltip(self.light_knobs['azimuth'][0], '舊版打光：方向光是光的來處，其他燈是光照去的方向。' if released else
                    '光從哪一邊來：0° 右、90° 下、180° 左、270° 上。')
        self.add_light.setEnabled(len(self.lights) < MAX_STUDIO_LIGHTS)
        for control in (self.remove_light, self.light_kind, self.light_scope, self.tint):
            control.setEnabled(exists)
        light = self.lights[self.selected] if exists else StudioLight()
        self.snap.setVisible(exists and light.kind != 'directional')        # (that one is infinitely far away)
        self.light_enabled.setChecked(exists and light.enabled)
        self.light_depth.setChecked(exists and light.needs_depth)
        self.light_depth.setEnabled(exists and light.scope not in ('near', 'far')
                                    and (self.depth_available or light.use_depth))
        for scope in ('near', 'far'):
            self.light_scope.model().item(self.light_scope.findData(scope)).setEnabled(self.depth_available)
        with QSignalBlocker(self.light_kind), QSignalBlocker(self.light_scope):
            self.light_kind.setCurrentIndex(self.light_kind.findData(light.kind))
            self.light_scope.setCurrentIndex(self.light_scope.findData(light.scope))
        _show_tint(self.tint, light.color)
        for field, (knob, scale) in self.light_knobs.items():
            applicable = (field not in ('x', 'y', 'size', 'distance') or light.kind != 'directional')
            if field in ('azimuth', 'tilt'):
                applicable = light.kind != 'point'
            if field == 'cone':
                applicable = light.kind == 'spot'
            knob.setVisible(applicable)
            knob.setEnabled(exists and applicable)
            value = getattr(light, field)
            if field in ('x', 'y'):
                value = self.shown.point(light.x, light.y)[field == 'y']
            elif field == 'azimuth':
                value = self.shown.angle(value)
            knob.set_value(value * scale)

    def _add_light(self):
        if len(self.lights) < MAX_STUDIO_LIGHTS:
            self.selected = len(self.lights)
            x, y = ((.38, .3), (.7, .3), (.3, .7), (.7, .7))[self.selected]
            first = {} if self.lights else {'light_model': 2, 'light_ambient': 0.}
            # (the relief and the shadows of version 2 come from the depth: on, where its model is installed)
            if not self.depth_available and self.ask_depth is not None:
                self.set_depth_available(self.ask_depth())
            deep = self.depth_available and (first or self.model != 1)
            x, y = self.shown.stored_point(x, y)
            lamp = StudioLight(x=x, y=y, use_depth=bool(deep))
            self.changed.emit('新增光源', None, {'studio_lights': (*self.lights, lamp), **first})

    def _duplicate_light(self):
        if self.lights and len(self.lights) < MAX_STUDIO_LIGHTS:
            original = self.lights[self.selected]
            x = original.x + (.1 if original.x <= .85 else -.1)
            y = original.y + (.1 if original.y <= .85 else -.1)
            self.selected = len(self.lights)
            duplicate = replace(original, x=x, y=y)
            self.changed.emit('複製光源', None, {'studio_lights': (*self.lights, duplicate)})

    def _remove_light(self):
        if self.lights:
            remaining = self.lights[:self.selected] + self.lights[self.selected + 1:]
            # (without lamps the photo is as if it had never had any: not edited, and the next lamp is version 2)
            last = {} if remaining else {'light_model': 1, 'light_ambient': 0.}
            self.changed.emit('移除光源', None, {'studio_lights': remaining, **last})

    def _upgrade_lights(self):
        self.changed.emit('改用新版打光', None, {'light_model': 2, 'light_ambient': 0.,
                                           'studio_lights': tuple(turned_about(light) for light in self.lights)})

    def _change_light(self, title, knob, key, value):
        if self.lights:
            light = self.lights[self.selected]
            light = replace(light, **self.shown.moved(light, key, value))
            if key in ('kind', 'azimuth') and light.kind != 'point' and not light.tilt:
                light = replace(light, tilt=30.)
            updated = self.lights[:self.selected] + (light,) + self.lights[self.selected + 1:]
            self.changed.emit(title, knob, {'studio_lights': updated})

    def move_light(self, title, x, y):
        lights = list(self.lights)
        lights[self.selected] = replace(lights[self.selected], x=x, y=y)
        self.changed.emit(title, None, {'studio_lights': tuple(lights)})

    def _change_shaft(self, title, knob, key, value):
        updated = replace(self.shafts, **{key: value})
        if key == 'amount' and value:
            updated = replace(updated, enabled=True, density=updated.density or LightShafts().density)
        self.changed.emit(title, knob, {'light_shafts': updated})

    def _toggle_shafts(self, on):
        updated = replace(self.shafts, enabled=on)
        if on:
            updated = replace(updated, amount=updated.amount or .43, density=updated.density or .55)
        self.changed.emit('啟用丁達爾', None, {'light_shafts': updated})

    def _apply_preset(self):
        name, settings = SHAFT_PRESETS[self.shaft_preset.currentIndex()]
        self.changed.emit(name, None, {'light_shafts': settings})

    def _upgrade_shafts(self):
        updated = replace(self.shafts, engine='procedural', legacy=False)
        self.changed.emit('改用新版光束', None, {'light_shafts': updated})

    def _choose_shaft_color(self):
        color = QColorDialog.getColor(QColor.fromRgbF(*self.shafts.color), self, tr('選擇光色'))
        if color.isValid():
            self._change_shaft('光色', None, 'color', (color.redF(), color.greenF(), color.blueF()))

    def _choose_color(self):
        if not self.lights:
            return
        color = QColorDialog.getColor(QColor.fromRgbF(*self.lights[self.selected].color),
                                      self, tr('選擇光色'))
        if color.isValid():
            self._change_light('光色', None, 'color', (color.redF(), color.greenF(), color.blueF()))
