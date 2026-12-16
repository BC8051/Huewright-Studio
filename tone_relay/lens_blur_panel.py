"""Lens Blur controls and gestures in the native editor's edited-frame coordinates."""
from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QPushButton, QVBoxLayout, QWidget)

from .i18n import set_text
from .lens_analysis import DEVICE, pin_models
from .lens_blur import Correction, LensBlur, SHAPES, STYLES, focus_range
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
        if source.renderer == 1:
            target = replace(target, gradient=(), planes=(), full_plane=False, layers=False)
        target = replace(target, enabled=source.enabled, amount=source.amount, shape=source.shape,
                         cat_eye=source.cat_eye, boost=source.boost,
                         renderer=source.renderer, foreground=source.foreground,
                         background=source.background)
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
        self.lab = QCheckBox('進階景深（研究版）')
        self.lab.setToolTip('僅供測試圖庫使用，舊版無法讀取進階景深')
        self.lab.clicked.connect(lambda on: self.change(renderer=2 if on else 1, gradient=(), planes=(),
                                                        layers=False))
        v.addWidget(self.lab)
        knob('foreground', '前景模糊', 100)
        knob('background', '背景模糊', 100)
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
        line = row()
        self.gradient = button(line, '畫出平面（遠 → 近）', lambda: self.choose('gradient'))
        self.gradient.setCheckable(True)
        self.gradient.setToolTip('從遠端拖到近端。分離主體時只改背景，否則取代整張深度圖。')
        self.clear_gradient = button(line, '恢復深度圖', lambda: self.change(gradient=(), planes=()))
        self.advice = label('深度方向不確定。若是單一平面，請從遠往近畫線。', wrap=True)
        self.advice.hide()
        v.addWidget(self.advice)
        self.suggest = button(row(), '套用建議方向', self.apply_suggestion)
        self.suggest.setToolTip('由透視紋理估計的遠→近方向。這是使用者修正，不是自動結果。')
        self.suggest.hide()
        self.layers = QCheckBox('多層景深合成（F5 研究版）')
        self.layers.setToolTip('主體、前伸道具與背後行人各用自己的深度；前乘透明度合成。僅限測試圖庫。')
        self.layers.clicked.connect(lambda on: self.change(layers=on, planes=() if on else self.settings.planes))
        v.addWidget(self.layers)
        self.full = QCheckBox('沿畫線方向延伸至全圖')
        self.full.clicked.connect(lambda on: self.change(full_plane=on))
        v.addWidget(self.full)
        self.separate = QCheckBox('分離主體與背景平面')
        self.separate.setToolTip('需開啟人像透明度。主體使用固定深度，畫線只調整背景。')
        self.separate.clicked.connect(lambda on: self.change(planes=(.1, .6, .8) if on else (),
                                                             layers=False if on else self.settings.layers))
        v.addWidget(self.separate)
        self.sheets = []
        for i, title in enumerate(('背景遠端', '背景近端（畫線後）', '主體深度')):
            box = QDoubleSpinBox()
            box.setAccessibleName(title)
            box.setDecimals(1)
            box.setSuffix('%')
            box.setKeyboardTracking(False)
            line = row()
            caption = label(title)
            line.addWidget(caption)
            line.addWidget(box)
            box.valueChanged.connect(lambda value, k=i: self.set_plane(k, value/100))
            self.sheets.append((caption, box))
        self.viz = QCheckBox('深度視覺化')
        self.viz.setToolTip('暖色為近景，冷色為遠景，綠色為焦內')
        self.viz.clicked.connect(lambda: editor._queue_preview(1))
        line = row()
        line.addWidget(self.viz)
        self.views = QComboBox()
        self.views.setAccessibleName('遮罩預覽')
        for key, title in (('depth','深度與焦段'), ('focus','焦內遮罩'), ('foreground','近焦前景'),
                           ('subject','主體遮罩'), ('alpha','人像透明度')):
            self.views.addItem(title, key)
        self.views.activated.connect(self.activate_view)
        line.addWidget(self.views, 1)
        self.device = QCheckBox('使用裝置深度（GDepth）')
        self.device.clicked.connect(lambda on: self.change(depth_model=DEVICE if on else ''))
        v.addWidget(self.device)
        self.matte = QCheckBox('人像透明度（MODNet）')
        self.matte.clicked.connect(lambda on: self.change(
            alpha_model=MODNET.version if on else '', planes=(),
            gradient=() if self.settings.planes else self.settings.gradient))
        v.addWidget(self.matte)
        line = row()
        button(line, '開啟模型庫…', editor._model_center)
        button(line, '改用目前模型', lambda: self.change(depth_model='', subject_model=''))
        self.backend = label('', 'Meta', True)
        v.addWidget(self.backend)
        v.addWidget(label('焦點與模糊修正', 'Section'))
        line = row()
        self.tools = {'area': self.area, 'gradient': self.gradient}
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

    def apply_suggestion(self):
        evidence = getattr(self.maps, 'evidence', None)
        line = evidence.suggestion() if evidence is not None else None
        if line:
            self.change(gradient=tuple(min(1., max(0., v)) for v in line), full_plane=True)

    def set_plane(self, index, value):
        far, near, front = self.settings.planes
        if index == 0:
            far, near = value, max(near, value)
        elif index == 1:
            near = value
        else:
            near, front = min(near, value), value
        self.change(planes=(far, near, front))

    def preview_mode(self):
        return self.views.currentData() if self.viz.isChecked() else False

    def activate_view(self, _index):
        self.viz.setChecked(True)
        self.editor._queue_preview(1)

    def change(self, settings=None, *, knob=None, gesture=None, **fields):
        w = self.editor
        if w.syncing or w.current is None or w.current.photo is None:
            return
        if 'gradient' in fields and not fields['gradient']:
            fields['full_plane'] = False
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
        self.views.setEnabled(settings.enabled)
        self.views.model().item(self.views.findData('alpha')).setEnabled(bool(settings.alpha_model))
        if not settings.alpha_model and self.views.currentData() == 'alpha':
            self.views.setCurrentIndex(0)
        lab = settings.renderer == 2
        self.lab.setChecked(lab)
        if not lab and self.tool == 'gradient':
            self.choose(None)
        for control in (self.params['foreground'], self.params['background'],
                        self.gradient, self.clear_gradient):
            control.setVisible(lab)
        self.clear_gradient.setEnabled(bool(settings.gradient or settings.planes))
        self.full.setVisible(lab and bool(settings.gradient))
        self.full.setChecked(settings.full_plane)
        self.separate.setVisible(lab)
        self.layers.setVisible(lab)
        self.layers.setChecked(settings.layers)
        self.separate.setEnabled(bool(settings.alpha_model))
        self.separate.setChecked(bool(settings.planes))
        for i, (caption, box) in enumerate(self.sheets):
            visible = lab and bool(settings.planes)
            caption.setVisible(visible)
            box.setVisible(visible)
            if visible:
                far, near, front = settings.planes
                limits = ((0, near if settings.gradient else front), (far, front),
                          (near if settings.gradient else far, 1))
                with QSignalBlocker(box):
                    box.setRange(*(100*x for x in limits[i]))
                    box.setValue(100*settings.planes[i])
                box.setEnabled(i != 1 or bool(settings.gradient))
        self.matte.setChecked(bool(settings.alpha_model))
        self.device.setChecked(settings.depth_model == DEVICE)
        for name in ('amount', 'cat_eye', 'boost', 'foreground', 'background'):
            self.params[name].set_value(getattr(settings, name)*100)
        self.pupils.button(SHAPES.index(settings.shape)).setChecked(True)
        self.show_maps(self.maps)

    def show_maps(self, maps):
        show = bool(self.settings.renderer == 2 and self.settings.enabled
                    and not self.settings.gradient and not self.settings.planes
                    and maps is not None and maps.ambiguous)
        evidence = getattr(maps, 'evidence', None) if show else None
        text = '深度方向不確定。若是單一平面，請從遠往近畫線。'
        if evidence is not None and evidence.mode == 'conflict':
            text = '模型深度與透視紋理方向不一致。可套用建議方向，或自行從遠往近畫線。'
        elif evidence is not None and evidence.mode == 'stationary':
            text = '畫面紋理沒有透視變化，無法判斷斜面方向。請從遠往近畫線。'
        set_text(self.advice, text)
        self.advice.setVisible(show)
        self.suggest.setVisible(bool(evidence is not None and evidence.suggestion()))
        key = None if maps is None else (id(maps), self.settings.mode, self.settings.region,
                                        self.settings.low, self.settings.high)
        if maps is not None and self.maps is maps and getattr(self, '_band_key', None) == key:
            return
        self._band_key = key
        self.maps = maps
        s = self.settings
        if maps is None:
            self.band.hist[:] = 0.
            bounds = s.low, s.high
            set_text(self.backend, '')
        else:
            self.band.hist = np.sqrt(np.histogram(maps.depth, 72, (0., 1.))[0])
            self.band.hist /= max(1., self.band.hist.max())
            bounds = focus_range(maps.depth, s, maps.subject)
            set_text(self.backend, ' · '.join(filter(None, maps.backends)) + '  /  Bokeh CPU')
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
            if self.tool == 'gradient':
                if math.dist(points[0], points[-1]) >= .025:
                    if self.settings.planes:
                        self.change(gradient=points[0]+points[-1])
                    else:
                        self.change(gradient=points[0]+points[-1], mode='manual', low=.46, high=.54)
                self.choose(None)
            elif self.tool == 'area':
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
        if self.tool == 'gradient':
            if points:
                painter.drawLine(points[0], points[-1])
                for pt, color in ((points[0], '#5d97ff'), (points[-1], '#ff995b')):
                    painter.setBrush(QColor(color))
                    painter.drawEllipse(pt, 5., 5.)
        elif self.tool == 'area':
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
