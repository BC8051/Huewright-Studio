"""Lens Blur controls and gestures in the native editor's edited-frame coordinates."""
from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QPushButton, QVBoxLayout, QWidget)

from .i18n import set_text
from . import lens_backends
from .lens_analysis import DEVICE, pin_models
from .lens_blur import Correction, LensBlur, SHAPES, STYLES, focus_range, subject_focus_v2
from .model_store import MODNET
from .widgets import Knob, label


def pupil_icon(kind):
    icon = QPixmap(72, 72)
    icon.setDevicePixelRatio(2.)
    icon.fill(Qt.GlobalColor.transparent)
    p = QPainter(icon)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor('#f4cc95'), 2.5 if kind == 'ring' else 1.5))
    p.setBrush(QColor('#eec18d') if kind not in ('bubble', 'ring') else
               QColor(237, 193, 142, 66 if kind == 'bubble' else 0))
    if kind == 'five':
        p.drawPolygon([QPointF(18+12*math.sin(t), 18-12*math.cos(t)) for t in np.arange(5)*math.tau/5])
    else:
        p.drawEllipse(QPointF(18, 18), 6 if kind == 'anamorphic' else 11, 11)
    p.end()
    return QIcon(icon)


class FocusBand(QWidget):
    """Near at left. Report ascending inverse-depth values to the renderer."""
    changed = Signal(float, float, bool)
    finished = Signal()
    reset = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(66)
        self.setAccessibleName('焦點範圍')
        self.setToolTip('拖曳兩端或中間區段，雙擊回到主體對焦')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.hist = np.zeros(72)
        self.bounds = (.55, .8)
        self.drag = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor('#121416'))
        width = self.width() - 16
        for i, height in enumerate(self.hist[::-1]):
            x = 8 + width*i/len(self.hist)
            color = QColor.fromHsvF(.64*i/len(self.hist) + .04, .49, .88)
            p.fillRect(QRectF(x, 54-45*height, width/len(self.hist)+.25, 45*height), color)
        lo, hi = self.bounds
        x, y = 8+(1-hi)*width, 8+(1-lo)*width
        p.setPen(QPen(QColor('#fff0dc'), 1.5))
        p.setBrush(QColor(244, 207, 168, 42))
        p.drawRoundedRect(QRectF(x, 4, y-x, 56), 3., 3.)
        for pos in (x, y):
            p.fillRect(QRectF(pos-3, 23, 6, 18), QColor('#f4cc95'))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))

    def position(self, event):
        return min(1., max(0., 1 - (event.position().x()-8)/max(1, self.width()-16)))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        lo, hi = self.bounds
        z = self.position(event)
        margin = 7 / max(1, self.width()-16)
        mode = 'move' if lo+margin < z < hi-margin else ('high' if z >= (lo+hi)/2 else 'low')
        self.drag = mode, z, lo, hi
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag:
            mode, start, lo, hi = self.drag
            z = self.position(event)
            if mode == 'move':
                delta = max(-lo, min(1-hi, z-start))
                lo, hi = lo+delta, hi+delta
            elif mode == 'high':
                hi = max(lo, z)
            else:
                lo = min(hi, z)
            self.changed.emit(lo, hi, True)

    def mouseReleaseEvent(self, event):
        if self.drag:
            self.drag = None
            self.finished.emit()

    def mouseDoubleClickEvent(self, event):
        self.drag = None
        self.finished.emit()
        self.reset.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            lo, hi = self.bounds
            step = .01 if event.key() == Qt.Key.Key_Left else -.01
            shift = max(-lo, min(1-hi, step))
            self.changed.emit(lo+shift, hi+shift, False)
        else:
            super().keyPressEvent(event)


def transfer(source, target, *, style=True, interval=None):
    """Reuse a style, never the other photo's localized painting or device map."""
    if style:
        target = replace(target, enabled=source.enabled, amount=source.amount, shape=source.shape,
                         cat_eye=source.cat_eye, boost=source.boost)
    if interval is not None:
        return replace(target, mode='manual', low=interval[0], high=interval[1])
    return replace(target, mode='subject')


class LensPanel(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.settings = LensBlur()
        self.path = []
        self.pointer = None
        self.shot = None
        self.maps = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(7)
        self.apply = QCheckBox('啟用鏡頭模糊')
        self.apply.clicked.connect(lambda on: self.change(enabled=on))
        v.addWidget(self.apply)
        self.params = {}
        def knob(key, title, default, brush=False):
            k = Knob(title, 1 if key == 'size' else 0, 100, default, suffix='%')
            self.params[key] = k
            if not brush:
                k.changed.connect(lambda: self.change(knob=k, **{key: k.value/100}))
                k.slider.sliderReleased.connect(editor._finish_drag_edit)
            v.addWidget(k)

        def row():
            line = QHBoxLayout()
            line.setSpacing(4)
            v.addLayout(line)
            return line

        def button(line, name, callback):
            b = QPushButton(name)
            b.clicked.connect(lambda: callback())
            line.addWidget(b)
            return b

        knob('amount', '模糊量', 50)
        v.addWidget(label('散景形狀', 'Section'))
        self.pupils = QButtonGroup(self)
        shapes = row()
        for key, text in zip(SHAPES, ('圓形', '泡泡', '五葉光圈', '圓環', '橢圓散景')):
            b = button(shapes, '', lambda k=key: self.change(shape=k))
            b.setToolTip(text)
            b.setAccessibleName(text)
            b.setCheckable(True)
            b.setIcon(pupil_icon(key))
            b.setIconSize(QSize(28, 28))
            self.pupils.addButton(b, SHAPES.index(key))
        knob('cat_eye', '貓眼強度', 0)
        knob('boost', '亮點增強', 20)
        v.addWidget(label('前景／背景', 'Section'))
        knob('foreground', '前景模糊', 100)
        knob('background', '背景模糊', 100)
        knob('transition', '焦內焦外過渡', 0)
        v.addWidget(label('焦點範圍', 'Section'))
        self.band = FocusBand()
        self.band.changed.connect(lambda a, b, drag: self.change(
            mode='manual', low=a, high=b, gesture=self.band if drag else None))
        self.band.finished.connect(editor._finish_drag_edit)
        self.band.reset.connect(self.auto_focus)
        v.addWidget(self.band)
        line = row()
        self.ends = []
        for key, title in (('high', '近景'), ('low', '遠景')):
            box = QDoubleSpinBox()
            box.setAccessibleName(title)
            box.setDecimals(1)
            box.setRange(0., 100.)
            box.setSuffix('%')
            box.setKeyboardTracking(False)
            line.addWidget(label(title))
            line.addWidget(box)
            self.ends.append(box)
            box.valueChanged.connect(lambda value, k=key: self.endpoint(k, value/100))
        line = row()
        self.subject = button(line, '主體對焦', self.auto_focus)
        self.area = button(line, '點選或框選', lambda: self.choose('area'))
        self.area.setCheckable(True)
        self.focus_v2 = QCheckBox('自動對焦 v2：臉部優先＋完整主體（實驗性）')
        self.focus_v2.setToolTip('主體對焦改為涵蓋整個主體、頭部與臉部的深度，避免臉被當成背景模糊。'
                                 '只影響這張照片；拖曳焦點範圍兩端即可手動覆寫。')
        self.focus_v2.clicked.connect(lambda on: self.change(auto_focus=2 if on else 1, mode='subject', enabled=True))
        v.addWidget(self.focus_v2)
        self.falloff_v2 = QCheckBox('邊緣保護＋漸進景深（實驗性）')
        self.falloff_v2.setToolTip('主體（含髮絲、衣服邊緣）完整保持清晰，背景依與焦平面的距離逐漸變糊，'
                                   '不再在主體後方留下一片清晰區。同一強度下模糊會比較重，可再降低強度。只影響這張照片。')
        self.falloff_v2.clicked.connect(lambda on: self.change(falloff=2 if on else 1, mode='subject', enabled=True))
        v.addWidget(self.falloff_v2)
        self.falloff_v2.setVisible(False)   # failed blind test 2 (LENS-EDGE-241.md); shown only for edits that use it
        self.select_v2 = QCheckBox('主體選取 v2：精細遮罩＋邊緣保護（實驗性）')
        self.select_v2.setToolTip('主體改用 BiRefNet Lite 精細遮罩，排除明顯在主體後方的其他人或物，'
                                  '並保護主體邊緣（髮絲、衣服）不被背景模糊吃掉。需要安裝 BiRefNet Lite，'
                                  '首次分析較慢。只影響這張照片。')
        self.select_v2.clicked.connect(lambda on: self.change(subject_select=2 if on else 1, mode='subject', enabled=True))
        v.addWidget(self.select_v2)
        self.select_thin = QCheckBox('　＋對焦不受細長物影響（實驗性）')
        self.select_thin.setToolTip('從人物延伸出去的電線、桿子等細長物不再撐大對焦範圍（例如連到天花板的電線讓背景'
                                    '幾乎不模糊的情況）。遮罩與髮絲不受影響。只影響這張照片。')
        self.select_thin.clicked.connect(lambda on: self.change(subject_select=4 if on else 2, mode='subject', enabled=True))
        v.addWidget(self.select_thin)
        self.hair_full = QCheckBox('　＋髮絲完整保護（實驗性）')
        self.hair_full.setToolTip('髮梢與半透明髮絲完整保持清晰，不再半糊；主體旁的背景可能多保留一點清晰。'
                                  '只影響這張照片。')
        self.hair_full.clicked.connect(lambda on: self.change(hair=2 if on else 1, mode='subject', enabled=True))
        v.addWidget(self.hair_full)
        self.hair_full.setVisible(False)    # regression gate failed (LENS-HAIR-241.md); owner to decide
        self.grain_match = QCheckBox('顆粒匹配：模糊區補回原本的顆粒（實驗性）')
        self.grain_match.setToolTip('真實鏡頭的模糊發生在感光元件加入雜訊之前，所以背景也有和主體一樣的顆粒。'
                                    '開啟後依原圖的顆粒程度補回模糊區，避免清晰主體旁出現過度平滑的背景。只影響這張照片。')
        self.grain_match.clicked.connect(lambda on: self.change(grain=2 if on else 1, enabled=True))
        v.addWidget(self.grain_match)
        self.focus_note = label('', 'Meta', True)
        v.addWidget(self.focus_note)
        self.viz = QCheckBox('深度視覺化')
        self.viz.setToolTip('暖色為近景，冷色為遠景，綠色為焦內')
        self.viz.clicked.connect(lambda: editor._queue_preview(1))
        v.addWidget(self.viz)
        self.conf = QCheckBox('標示低可信度深度')
        self.conf.setToolTip('以左右翻轉推論比對深度，斜線處為最不一致的 10%（約兩倍誤差），建議用清晰／模糊筆刷修正。')
        self.conf.clicked.connect(lambda on: (self.viz.setChecked(True) if on else None, editor._queue_preview(1)))
        v.addWidget(self.conf)
        self.device = QCheckBox('使用裝置深度（GDepth）')
        self.device.clicked.connect(lambda on: self.change(depth_model=DEVICE if on else ''))
        v.addWidget(self.device)
        self.matte = QCheckBox('人像透明度（MODNet）')
        self.matte.clicked.connect(lambda on: self.change(alpha_model=MODNET.version if on else ''))
        v.addWidget(self.matte)
        line = row()
        button(line, '開啟模型庫…', editor._model_center)
        button(line, '改用目前模型', lambda: self.change(depth_model='', subject_model=''))
        v.addWidget(label('後端狀態', 'Section'))
        self.backend = label('', 'Meta', True)
        self.backend.setToolTip('每一段實際使用的運算後端與回退原因')
        v.addWidget(self.backend)
        v.addWidget(label('焦點與模糊修正', 'Section'))
        line = row()
        self.tools = {'area': self.area}
        self.tool = None
        for key, title in (('focus', '清晰'), ('blur', '模糊'), ('erase', '擦除')):
            b = button(line, title, lambda k=key: self.choose(k))
            b.setCheckable(True)
            self.tools[key] = b
        for key, title, value in (('size', '筆刷大小', 6), ('feather', '羽化', 60),
                                  ('flow', '流量', 100), ('strength', '修正量', 100)):
            knob(key, title, value, True)
        self.auto_mask = QCheckBox('自動遮罩')
        self.auto_mask.setChecked(True)
        v.addWidget(self.auto_mask)
        button(row(), '清除修正', lambda: self.change(strokes=()))
        self.presets = QComboBox()
        self.presets.setAccessibleName('散景預設')
        for key, name in zip(STYLES, ('自然淺景深', '柔和人像', '強烈人像散景', '夜景圓形散景',
                                      '泡泡', '五葉光圈', '圓環', '橢圓散景', '貓眼散景')):
            self.presets.addItem(name, key)
        line = row()
        line.addWidget(self.presets, 1)
        button(line, '套用預設', lambda: self.change(self.settings.preset(self.presets.currentData())))
        button(row(), '重設鏡頭模糊', lambda: self.change(LensBlur()))
        v.addWidget(label('跨照片同步', 'Section'))
        self.style_sync = QCheckBox('散景風格與模糊量')
        self.style_sync.setChecked(True)
        self.range_sync = QCheckBox('沿用相對焦段')
        v.addWidget(self.style_sync)
        v.addWidget(self.range_sync)
        line = row()
        button(line, '套用上一張', lambda: editor._sync_lens(previous=True))
        button(line, '同步到所選照片', editor._sync_lens)
        editor.canvas.installEventFilter(self)
        editor.canvas.lens_panel = self

    def change(self, settings=None, *, knob=None, gesture=None, **fields):
        w = self.editor
        if w.syncing or w.current is None or w.current.photo is None:
            return
        value = settings or replace(self.settings, **fields)
        if value.enabled:
            value = pin_models(value, w.models)
        if w._change_photo('鏡頭模糊', knob=knob, gesture=gesture, optics=replace(w.current.optics, lens=value)):
            self.display(value)
            w._queue_preview()

    def display(self, settings):
        if self.shot is not self.editor.current or not settings.enabled:
            self.shot = self.editor.current
            self.choose(None)
            self.viz.setChecked(False)
            self.maps = None
        self.settings = settings
        self.apply.setChecked(settings.enabled)
        self.viz.setEnabled(settings.enabled)
        self.matte.setChecked(bool(settings.alpha_model))
        self.device.setChecked(settings.depth_model == DEVICE)
        self.focus_v2.setChecked(settings.auto_focus == 2)
        self.falloff_v2.setChecked(getattr(settings, 'falloff', 1) == 2)
        self.falloff_v2.setVisible(getattr(settings, 'falloff', 1) == 2)
        self.select_v2.setChecked(getattr(settings, 'subject_select', 1) in (2, 3, 4))
        self.select_thin.setChecked(getattr(settings, 'subject_select', 1) == 4)
        self.select_thin.setEnabled(getattr(settings, 'subject_select', 1) in (2, 4))
        self.hair_full.setChecked(getattr(settings, 'hair', 1) == 2)
        self.hair_full.setEnabled(getattr(settings, 'subject_select', 1) in (2, 3, 4))
        self.hair_full.setVisible(getattr(settings, 'hair', 1) == 2)
        self.grain_match.setChecked(getattr(settings, 'grain', 1) == 2)
        for name in ('amount', 'cat_eye', 'boost', 'foreground', 'background', 'transition'):
            self.params[name].set_value(getattr(settings, name)*100)
        self.conf.setEnabled(settings.enabled)
        self.pupils.button(SHAPES.index(settings.shape)).setChecked(True)
        self.show_maps(self.maps)

    def view_mode(self):
        """False, True (depth view) or 'confidence' (depth view with the low-confidence hatch)."""
        if not self.viz.isChecked():
            return False
        return 'confidence' if self.conf.isChecked() else True

    def refresh_backend(self, maps=None):
        """2.4.1: what each stage actually ran on (depth, subject, convolution, compositing, colour)."""
        maps = self.maps if maps is None else maps
        try:
            set_text(self.backend, lens_backends.text(maps))
            self.backend.setToolTip(lens_backends.tooltip(maps))
        except Exception as error:      # noqa: BLE001 - a status line must never break the panel
            set_text(self.backend, f'後端狀態無法讀取 · {error}')

    def show_maps(self, maps):
        self.refresh_backend(maps)
        key = None if maps is None else (id(maps), self.settings.mode, self.settings.region,
                                        self.settings.low, self.settings.high)
        if maps is not None and self.maps is maps and getattr(self, '_band_key', None) == key:
            return
        self._band_key = key
        self.maps = maps
        s = self.settings
        set_text(self.focus_note, '')
        if maps is None:
            self.band.hist[:] = 0.
            bounds = s.low, s.high
        else:
            self.band.hist = np.sqrt(np.histogram(maps.depth, 72, (0., 1.))[0])
            self.band.hist /= max(1., self.band.hist.max())
            bounds = focus_range(maps.depth, s, maps.subject, getattr(maps, 'faces', ()))
            if s.mode == 'subject' and s.auto_focus == 2:
                _, note = subject_focus_v2(maps.depth, s, maps.subject, getattr(maps, 'faces', ()))
                faces = len(getattr(maps, 'faces', ()))
                set_text(self.focus_note, f'自動對焦 v2 · 臉部 {faces} 張' + (f' · ⚠ {note}' if note else ''))
            else:
                set_text(self.focus_note, '')
        self.band.bounds = bounds
        self.band.update()
        for box, value in zip(self.ends, reversed(bounds)):
            with QSignalBlocker(box):
                box.setValue(value*100)

    def endpoint(self, key, value):
        lo, hi = self.band.bounds
        if key == 'low':
            lo = min(value, hi)
        else:
            hi = max(value, lo)
        self.change(mode='manual', low=lo, high=hi)
        self.show_maps(self.maps)

    def auto_focus(self):
        self.choose(None)
        self.change(mode='subject', enabled=True)

    def choose(self, key):
        self.tool = None if key == self.tool else key
        self.path = []
        self.pointer = None
        for name, b in self.tools.items():
            b.setChecked(self.tool == name)
        self.editor.canvas.update()
        if self.tool and not self.settings.enabled:
            self.change(enabled=True)

    def eventFilter(self, obj, event):
        if not self.tool or not self.isVisible() or not self.isEnabled():
            return False
        kind = event.type()
        if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.choose(None)
            return True
        if kind == QEvent.Type.Leave:
            self.pointer = None
            obj.update()
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        point = obj.image_point(event.position())
        if kind == QEvent.Type.MouseMove:
            self.pointer = point
            obj.update()
            if not self.path:
                return False
            if point is not None:
                self.path.append(point)
            return True
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if kind == QEvent.Type.MouseButtonPress:
            if point is None:
                return False
            obj.setFocus()
            self.path = [point]
        elif self.path:
            points = tuple(self.path)
            if point is not None and points[-1] != point:
                points += (point,)
            self.path = []
            if self.tool == 'area':
                self.change(mode='area', region=points[0]+points[-1])
                self.choose(None)
            else:
                params = [self.params[k].value/100 for k in ('size', 'feather', 'flow', 'strength')]
                stroke = Correction(self.tool, points, *params, self.auto_mask.isChecked())
                self.change(strokes=self.settings.strokes+(stroke,))
        obj.update()
        return True

    def paint(self, painter, box):
        if not self.tool or not self.isVisible():
            return
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor('#ffe2ad'), 1.5)
        painter.setPen(pen)
        points = [self.editor.canvas._view_point(p, box) for p in self.path]
        if self.tool == 'area':
            if points:
                painter.drawRect(QRectF(points[0], points[-1]).normalized())
        else:
            radius = .005*self.params['size'].value*min(box.width(), box.height())
            if self.pointer:
                painter.drawEllipse(self.editor.canvas._view_point(self.pointer, box), radius, radius)
            if len(points) > 1:
                painter.setPen(QPen(QColor(252, 205, 131, 100), radius*2, Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawPolyline(points)
        painter.restore()
