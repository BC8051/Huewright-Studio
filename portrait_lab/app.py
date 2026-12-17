"""Portrait Lab window. Run with:  python -m portrait_lab  [photo]"""
import sys
from time import monotonic
import traceback

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QImage, QKeySequence, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSlider, QVBoxLayout, QWidget)

from tone_relay.portrait_v2 import body_reshape, face_reshape, face_topology as T, facemesh, models, overlay, surface, wholebody
from . import VERSION, model_fetch
from .session import REGIONS_FOR_TOOL, Session, TOOLS

TOOL_LABELS = (('all', '全部'), ('face_shape', '臉型'), ('brows', '眉毛'), ('eyes', '眼睛'), ('nose', '鼻子'), ('mouth', '嘴巴'), ('skin', '膚質'), ('stray_hair', '去雜毛'),
               ('shoulders', '肩膀'), ('arms', '手臂'), ('chest', '胸圍'), ('waist', '腰部'), ('hips', '臀部'),
               ('thighs', '大腿'), ('calves', '小腿'), ('legs', '腿長'))
BODY_TOOLS = {'shoulders': ('shoulders', 'neck', 'head_size'), 'arms': ('upper_arms', 'forearms'), 'chest': ('chest', 'torso'),
              'waist': ('waist', 'torso'), 'hips': ('hips',), 'thighs': ('thighs',), 'calves': ('calves',), 'legs': ('leg_length', 'height')}
BODY_LABELS = {'head_size': '頭部大小', 'neck': '頸部粗細', 'shoulders': '肩寬', 'upper_arms': '上臂粗細', 'forearms': '前臂粗細', 'chest': '胸圍', 'torso': '軀幹寬度',
               'waist': '腰圍', 'hips': '臀圍', 'thighs': '大腿粗細', 'calves': '小腿粗細', 'leg_length': '腿長', 'height': '身高'}
LAYER_LABELS = (('boxes', '人物框'), ('ids', '人物編號'), ('face_contour', '臉部輪廓'), ('face_points', '五官控制點'),
                ('face_mesh', '密集臉部網格'), ('skeleton', '人體骨架'), ('silhouette', '身體外輪廓'),
                ('body_regions', '身體部位定位'), ('skin', '皮膚遮罩'), ('face_parts', '五官遮罩'), ('hair', '頭髮遮罩'),
                ('clothing', '衣物遮罩'), ('occlusion', '遮擋遮罩'), ('influence', '實際影響區域'), ('protected', '保護區域'),
                ('confidence', '可信度'), ('parts', '部位歸屬'), ('warp_grid', '變形網格'))
RASTER = {'silhouette', 'skin', 'face_parts', 'hair', 'clothing', 'occlusion', 'influence', 'protected', 'parts'}
SIMPLE = {'ids', 'face_points', 'skeleton', 'body_regions', 'silhouette'}
ADVANCED_ONLY = {'warp_grid', 'face_mesh', 'skin', 'face_parts', 'hair', 'clothing', 'occlusion', 'influence', 'protected', 'confidence', 'parts', 'boxes', 'face_contour'}


class Worker(QThread):
    progress = Signal(str, float)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job
        self.stop = False

    def run(self):
        try:
            self.finished_ok.emit(self.job(lambda name, fraction: self.progress.emit(name, fraction), lambda: self.stop))
        except Exception as error:      # shown to the user, never swallowed
            self.failed.emit(f'{type(error).__name__}: {error}\n{traceback.format_exc(limit=4)}')


class Canvas(QWidget):
    changed = Signal()
    hovered = Signal(str)

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.pixmap = None
        self.raster = None
        self.layers = set(SIMPLE)
        self.engine = 'v2'
        self.zoom = 1.
        self.offset = QPointF(0, 0)
        self.active = None           # key being dragged
        self.selected_key = None
        self.pan_from = None
        self.box_from = None         # re-detect rubber band start (image px)
        self.box_to = None
        self.box_mode = None
        self.patches = []            # warped regions: (x0, y0, QPixmap) in full-resolution px
        self.fields = []
        self.show_edit = True
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(640, 480)

    # ---- view ---------------------------------------------------------------------------------------
    def set_image(self, rgb):
        h, w = rgb.shape[:2]
        self.pixmap = QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy())
        self.raster = None
        self.fit()

    def fit(self):
        if self.pixmap is None:
            return
        self.zoom = min(self.width() / self.pixmap.width(), self.height() / self.pixmap.height())
        self.offset = QPointF((self.width() - self.pixmap.width() * self.zoom) / 2, (self.height() - self.pixmap.height() * self.zoom) / 2)
        self.update()

    def actual(self, anchor=None):
        self.zoom_to(1., anchor or QPointF(self.width() / 2, self.height() / 2))

    def zoom_to(self, zoom, anchor):
        image = self.to_image(anchor)
        self.zoom = float(np.clip(zoom, .02, 16))
        self.offset = QPointF(anchor.x() - image[0] * self.zoom, anchor.y() - image[1] * self.zoom)
        self.update()

    @property
    def scale(self):
        """Displayed (full-resolution) pixels per analysis pixel."""
        photo = self.session.photo
        return photo.scale if photo is not None else 1.

    def to_image(self, point):
        """Widget position -> analysis pixels (the frame all Person geometry uses)."""
        k = self.scale
        return (((point.x() - self.offset.x()) / self.zoom + .5) / k - .5, ((point.y() - self.offset.y()) / self.zoom + .5) / k - .5)

    def to_view(self, xy):
        k = self.scale
        return QPointF(((xy[0] + .5) * k - .5) * self.zoom + self.offset.x(), ((xy[1] + .5) * k - .5) * self.zoom + self.offset.y())

    def refresh_edit(self):
        """Rebuild the reshaped regions from the current parameters and (possibly corrected) mesh."""
        s = self.session
        self.patches, self.fields = [], []
        if s.photo is not None:
            self.fields = s.fields()
            for x0, y0, patch in s.patches():
                h, w = patch.shape[:2]
                patch = np.ascontiguousarray(patch)
                self.patches.append((x0, y0, QPixmap.fromImage(QImage(patch.data, w, h, 3 * w, QImage.Format_RGB888).copy())))
        self.update()

    def refresh_raster(self):
        """Mask-type layers are rendered once per change, not per mouse move."""
        s = self.session
        wanted = sorted(self.layers & RASTER)
        if self.engine != 'v2' or s.photo is None or not wanted:
            self.raster = None
        else:
            tool = s.tool if s.tool in ('chest', 'waist', 'hips') else None
            # The layers are kept as a transparent sheet laid OVER the picture, not as a picture of their own: drawn as
            # a picture they replaced the photo on screen, and with it every reshaped or retouched region, so with the
            # outline layer on (the default) no slider appeared to do anything. Drawing the layers once on black and
            # once on white gives their colour and opacity exactly.
            black = overlay.draw(np.zeros_like(s.work), s.photo, wanted, tool=tool).astype(np.float32)
            white = overlay.draw(np.full_like(s.work, 255), s.photo, wanted, tool=tool).astype(np.float32)
            alpha = np.clip(1 - (white - black).mean(2) / 255, 0, 1)
            sheet = np.empty(black.shape[:2] + (4,), np.uint8)
            sheet[..., :3] = np.clip(black / np.maximum(alpha, 1e-3)[..., None], 0, 255)
            sheet[..., 3] = np.rint(alpha * 255)
            h, w = sheet.shape[:2]
            self.raster = QPixmap.fromImage(QImage(sheet.data, w, h, 4 * w, QImage.Format_RGBA8888).copy())
        self.update()

    # ---- painting -----------------------------------------------------------------------------------
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(30, 30, 32))
        if self.pixmap is None:
            painter.setPen(QColor(200, 200, 200))
            painter.drawText(self.rect(), Qt.AlignCenter, '開啟照片（檔案 → 開啟，或拖曳到視窗）')
            return
        painter.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1)
        painter.setRenderHint(QPainter.Antialiasing, True)
        target = QRectF(self.offset.x(), self.offset.y(), self.pixmap.width() * self.zoom, self.pixmap.height() * self.zoom)
        painter.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
        if self.show_edit and self.engine == 'v2':
            for x0, y0, patch in self.patches:
                painter.drawPixmap(QRectF(self.offset.x() + x0 * self.zoom, self.offset.y() + y0 * self.zoom,
                                          patch.width() * self.zoom, patch.height() * self.zoom), patch, QRectF(patch.rect()))
        if self.raster is not None:
            painter.drawPixmap(target, self.raster, QRectF(self.raster.rect()))
        if 'warp_grid' in self.layers and self.engine == 'v2':
            painter.setPen(QPen(QColor(120, 255, 200, 170), 1))
            for _, field in self.fields:
                x0, y0, x1, y1 = field.roi
                nodes = np.stack(np.meshgrid(np.linspace(x0, x1, 25), np.linspace(y0, y1, 25)), -1).astype(np.float32)
                moved = field.forward(nodes.reshape(-1, 2)).reshape(nodes.shape)
                for line in list(moved) + list(moved.transpose(1, 0, 2)):
                    self._line(painter, line)
        if self.engine == 'legacy':
            self._paint_legacy(painter)
        elif self.session.photo is not None:
            self._paint_v2(painter)
        if self.box_from is not None and self.box_to is not None:
            painter.setPen(QPen(QColor(255, 220, 60), 1.5, Qt.DashLine))
            painter.drawRect(QRectF(self.to_view(self.box_from), self.to_view(self.box_to)).normalized())

    def _line(self, painter, pts, closed=False):
        poly = QPolygonF([self.to_view(p) for p in pts])
        (painter.drawPolygon if closed else painter.drawPolyline)(poly)

    def _paint_v2(self, painter):
        s = self.session
        layers = self.layers
        show_conf = 'confidence' in layers
        for person in s.photo.people:
            chosen = person.id == s.selected
            if person.background and not chosen and 'boxes' not in layers:
                continue                      # bystanders stay out of the way until selected or boxes are shown
            color = QColor(*overlay.color(person.id))
            dim = QColor(color)
            dim.setAlpha(255 if chosen else 110)
            painter.setBrush(Qt.NoBrush)
            if 'boxes' in layers:
                painter.setPen(QPen(dim, 1.5))
                painter.drawRect(QRectF(self.to_view(person.box[:2]), self.to_view(person.box[2:])))
            if 'ids' in layers:
                painter.setPen(QPen(dim, 1))
                anchor = self.to_view(person.box[:2])
                painter.drawText(anchor + QPointF(4, 14), f'#{person.id}  {person.confidence:.2f}')
            if 'skeleton' in layers and person.keypoints is not None:
                ok = person.keypoint_scores >= surface.MIN_SCORE
                painter.setPen(QPen(dim, 2.2 if chosen else 1.4))
                for a, b in wholebody.SKELETON:
                    if ok[a] and ok[b]:
                        painter.drawLine(self.to_view(person.keypoints[a]), self.to_view(person.keypoints[b]))
            if 'body_regions' in layers and chosen:
                wanted = REGIONS_FOR_TOOL.get(s.tool, (s.tool,)) if s.tool != 'all' else tuple(person.regions)
                for name in wanted:
                    region = person.regions.get(name)
                    if region is None or region.center is None:
                        continue
                    rc = QColor(*overlay.confidence_color(region.confidence)) if show_conf else QColor(80, 255, 120) if region.editable else QColor(255, 90, 90)
                    painter.setPen(QPen(rc, 1.6))
                    for edge in (region.left_edge, region.right_edge):
                        if edge is not None and len(edge) > 1:
                            self._line(painter, edge)
                    if s.tool != 'all' and region.axis is not None:
                        c = region.center
                        painter.setPen(QPen(rc, 1, Qt.DashLine))
                        painter.drawLine(self.to_view(c - region.axis * region.half_length), self.to_view(c + region.axis * region.half_length))
                        painter.drawLine(self.to_view(c - region.normal * region.half_width), self.to_view(c + region.normal * region.half_width))
            face = person.face
            if face is not None:
                if 'face_mesh' in layers and (chosen or len(s.photo.people) < 4):
                    painter.setPen(QPen(QColor(255, 255, 255, 200), 1))
                    r = max(.8, min(2., self.zoom * .8))
                    for x, y in face.mesh[:, :2]:
                        painter.drawEllipse(self.to_view((x, y)), r, r)
                if 'face_contour' in layers or (chosen and s.tool in T.GROUPS):
                    shown = {'face_shape': ('face_oval', 'jawline', 'midline'), 'brows': ('left_brow', 'right_brow'),
                             'eyes': ('left_eye', 'right_eye', 'left_iris', 'right_iris'),
                             'nose': ('nose', 'nose_bridge', 'left_nostril', 'right_nostril'),
                             'mouth': ('lips_outer', 'lips_inner', 'philtrum')}.get(s.tool)
                    for name, region in facemesh.regions(face).items():
                        if shown is None and name in ('forehead', 'left_cheek', 'right_cheek', 'left_under_eye', 'right_under_eye',
                                                      'upper_lip', 'lower_lip', 'nose', 'philtrum', 'left_eye_bag', 'right_eye_bag',
                                                      'left_upper_lid', 'right_upper_lid', 'left_lower_lid', 'right_lower_lid'):
                            continue
                        if shown is not None and name not in shown:
                            continue
                        painter.setPen(QPen(dim if region['editable'] else QColor(150, 150, 150), 1.3,
                                            Qt.SolidLine if region['editable'] else Qt.DotLine))
                        self._line(painter, region['points'], region['kind'] == 'polygon')
        # Handles of the selected person, drawn last so they stay on top.
        if s.person is not None and ('face_points' in layers or 'skeleton' in layers or 'body_regions' in layers):
            for key, xy, meta in s.handles():
                kind = key.split('/')[0]
                if (kind == 'face' and 'face_points' not in layers) or (kind == 'body' and 'skeleton' not in layers) \
                        or (kind == 'region' and 'body_regions' not in layers):
                    continue
                fill = QColor(*overlay.confidence_color(meta['confidence'])) if show_conf else QColor(255, 235, 60)
                if meta['hidden']:
                    fill = QColor(150, 150, 150)
                if meta['corrected']:
                    fill = QColor(60, 200, 255)
                radius = 6 if kind == 'region' else 4.5 if kind == 'body' else 3.5
                painter.setPen(QPen(QColor(255, 255, 255) if key == self.selected_key else QColor(0, 0, 0), 2 if key == self.selected_key else 1))
                painter.setBrush(fill)
                center = self.to_view(xy)
                if kind == 'region':
                    painter.drawRect(QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius))
                    painter.drawText(center + QPointF(9, -6), meta['name'])
                else:
                    painter.drawEllipse(center, radius, radius)
                if meta['locked']:
                    painter.setBrush(Qt.NoBrush)
                    painter.setPen(QPen(QColor(255, 80, 80), 1.5))
                    painter.drawEllipse(center, radius + 3, radius + 3)

    def _paint_legacy(self, painter):
        legacy = self.session.legacy
        if legacy is None:
            return
        painter.setPen(QPen(QColor(255, 235, 60), 2))
        for a, b in legacy['lines']:
            painter.drawLine(self.to_view(a), self.to_view(b))
        for name, point in legacy['markers']:
            painter.setBrush(QColor(255, 60, 60) if name == '胸部' else QColor(60, 120, 255))
            painter.drawEllipse(self.to_view(point), 6, 6)
            painter.drawText(self.to_view(point) + QPointF(9, -6), name)
        for face, lip, eyes in zip(legacy['faces'], legacy['lips'], legacy['eyes']):
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 160, 40), 1.5))
            painter.drawRect(QRectF(self.to_view(face[:2]), self.to_view(face[:2] + face[2:4])))
            painter.setBrush(QColor(255, 160, 40))
            for x, y in face[4:14].reshape(5, 2):      # the five points the 2.3.3 warp uses
                painter.drawEllipse(self.to_view((x, y)), 4, 4)
            painter.setBrush(Qt.NoBrush)
            for outline in [lip, *eyes]:
                if outline is not None:
                    self._line(painter, outline, True)

    # ---- interaction --------------------------------------------------------------------------------
    def wheelEvent(self, event):
        self.zoom_to(self.zoom * (1.2 if event.angleDelta().y() > 0 else 1 / 1.2), event.position())

    def mousePressEvent(self, event):
        s = self.session
        x, y = self.to_image(event.position())
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and event.modifiers() & Qt.AltModifier):
            self.pan_from = (event.position(), QPointF(self.offset))
            return
        if self.engine != 'v2' or s.photo is None:
            return
        if self.box_mode and event.button() == Qt.LeftButton:
            self.box_from = self.box_to = (x, y)
            return
        if event.button() == Qt.LeftButton:
            key = s.pick(x, y, 9 / (self.zoom * self.scale))
            if key is None:
                if s.select_at(x, y) is not None:
                    self.selected_key = None
                    self.refresh_raster()
                    self.changed.emit()
                else:
                    self.pan_from = (event.position(), QPointF(self.offset))
                return
            self.selected_key = key
            if s.begin_drag(key):
                self.active = key
            self.changed.emit()
            self.update()
        elif event.button() == Qt.RightButton:
            self._context(event, x, y)

    def mouseMoveEvent(self, event):
        x, y = self.to_image(event.position())
        if self.pan_from is not None:
            start, origin = self.pan_from
            self.offset = origin + (event.position() - start)
            self.update()
        elif self.box_from is not None:
            self.box_to = (x, y)
            self.update()
        elif self.active is not None:
            self.session.drag(self.active, x, y, final=False)
            self.update()
        else:
            k = self.scale
            self.hovered.emit(f'{(x + .5) * k - .5:.1f}, {(y + .5) * k - .5:.1f}   {self.zoom * 100:.0f}%')

    def mouseReleaseEvent(self, event):
        x, y = self.to_image(event.position())
        if self.box_from is not None:
            x0, y0 = self.box_from
            box = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
            mode, self.box_mode, self.box_from, self.box_to = self.box_mode, None, None, None
            self.setCursor(Qt.ArrowCursor)
            if box[2] - box[0] > 12 and box[3] - box[1] > 12:
                self.session.redetect(box, face_only=mode == 'face')
                self.refresh_raster()
                self.changed.emit()
        if self.active is not None:
            self.session.drag(self.active, x, y, final=True)
            self.active = None
            self.refresh_edit()          # the reshape follows the corrected point
            self.refresh_raster()
            self.changed.emit()
        self.pan_from = None
        self.update()

    def _context(self, event, x, y):
        s = self.session
        key = s.pick(x, y, 9 / (self.zoom * self.scale))
        menu = QMenu(self)
        if key is not None:
            self.selected_key = key
            fix = s.person.corrections.get(key, {})
            menu.addAction('解除鎖定' if fix.get('locked') else '鎖定此點', lambda: (s.lock(key, not fix.get('locked')), self._after()))
            if key in s.person.corrections:
                menu.addAction('重設此點為 AI 判定', lambda: (s.reset(key), self._after()))
        if s.person is not None:
            menu.addAction('重設此人物全部手動修正', lambda: (s.reset(), self._after()))
            menu.addAction('局部重新辨識：此人物（原框）', lambda: (s.redetect(), self._after()))
            menu.addAction('局部重新辨識：框選人物範圍…', lambda: self.start_box('person'))
            menu.addAction('局部重新辨識：框選臉部範圍…', lambda: self.start_box('face'))
        menu.exec(event.globalPosition().toPoint())

    def start_box(self, mode):
        self.box_mode = mode
        self.setCursor(Qt.CrossCursor)

    def _after(self):
        self.refresh_edit()
        self.refresh_raster()
        self.changed.emit()

    def keyPressEvent(self, event):
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(event.key())
        if step and self.selected_key and self.engine == 'v2' and self.session.person is not None:
            size = .1 if event.modifiers() & Qt.ShiftModifier else 5. if event.modifiers() & Qt.ControlModifier else 1.
            self.session.nudge(self.selected_key, step[0] * size, step[1] * size)
            self._after()
        else:
            super().keyPressEvent(event)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.session = Session()
        self.worker = None
        self.setWindowTitle(f'ToneRelay Portrait Lab {VERSION}（研究測試版）')
        self.setAcceptDrops(True)
        self.canvas = Canvas(self.session)
        self.people = QListWidget()
        self.people.setMaximumHeight(130)
        self.tool = QComboBox()
        for key, label in TOOL_LABELS:
            self.tool.addItem(label, key)
        self.quality = QComboBox()
        for key, label in (('fast', 'Fast'), ('balanced', 'Balanced'), ('high', 'High Quality')):
            self.quality.addItem(label, key)
        self.quality.setCurrentIndex(1)
        self.engine = QComboBox()
        self.engine.addItem('Portrait V2', 'v2')
        self.engine.addItem('Legacy 2.3.3', 'legacy')
        self.advanced = QCheckBox('進階模式（完整分析圖層）')
        self.linked = QCheckBox('左右連動')
        self.layered = QCheckBox('人物圖層（背景不動）')
        self.layered.setChecked(True)
        self.ai_fill = QCheckBox('AI 補背景（LaMa；每個區域第一次較慢）')
        self.ai_fill.setChecked(True)
        self.layered.setToolTip('只變形人物，背景保持原樣；人物變瘦後露出的背景用周圍畫面補上。腿長與身高是整列拉伸，不受此選項影響。')
        self.checks = {}
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.cancel = QPushButton('取消分析')
        self.cancel.setVisible(False)
        side = QVBoxLayout()
        for widget in (QLabel('定位引擎'), self.engine, QLabel('分析品質'), self.quality, QLabel('人物'), self.people,
                       QLabel('目前功能'), self.tool, self.linked, self.layered, self.ai_fill, self.advanced):
            side.addWidget(widget)
        layer_box = QVBoxLayout()
        for key, label in LAYER_LABELS:
            box = QCheckBox(label)
            box.setChecked(key in SIMPLE)
            box.toggled.connect(self._layers_changed)
            self.checks[key] = box
            layer_box.addWidget(box)
        holder = QWidget()
        holder.setLayout(layer_box)
        scroll = QScrollArea()
        scroll.setWidget(holder)
        scroll.setWidgetResizable(True)
        side.addWidget(scroll, 1)
        self.reshape_title = QLabel('五官重塑（先在「目前功能」選臉型、眉、眼、鼻或嘴）')
        self.reshape_title.setWordWrap(True)
        side.addWidget(self.reshape_title)
        self.slider_host = QWidget()
        self.slider_layout = QVBoxLayout(self.slider_host)
        self.slider_layout.setContentsMargins(0, 0, 0, 0)
        slider_scroll = QScrollArea()
        slider_scroll.setWidget(self.slider_host)
        slider_scroll.setWidgetResizable(True)
        side.addWidget(slider_scroll, 1)
        self.sliders = {}
        side.addWidget(self.info, 1)
        side.addWidget(self.progress)
        side.addWidget(self.cancel)
        panel = QWidget()
        panel.setLayout(side)
        panel.setFixedWidth(300)
        layout = QHBoxLayout()
        layout.addWidget(panel)
        layout.addWidget(self.canvas, 1)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self._menus()
        self.people.currentRowChanged.connect(self._person_picked)
        self.tool.currentIndexChanged.connect(self._tool_changed)
        self.engine.currentIndexChanged.connect(self._engine_changed)
        self.advanced.toggled.connect(self._advanced_changed)
        self.linked.toggled.connect(lambda on: (setattr(self.session, 'linked', on), self._build_sliders()))
        # AI background repair takes seconds per region the first time, so while a slider moves the quick fill is shown
        # and the repair runs once the slider has been still for a moment.
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(700)
        self._settle.timeout.connect(self._settled)
        self.ai_fill.toggled.connect(lambda on: (setattr(self.session, 'ai_fill', on), self.canvas.refresh_edit(), self._sync()))
        self.layered.toggled.connect(lambda on: (setattr(self.session, 'layer_mode', on), self.canvas.refresh_edit(), self._sync()))
        self.canvas.changed.connect(self._sync)
        self.canvas.hovered.connect(self.statusBar().showMessage)
        self.cancel.clicked.connect(self._cancel)
        self._advanced_changed(False)
        self.resize(1400, 900)

    def _menus(self):
        def act(menu, text, slot, shortcut=None):
            action = QAction(text, self)
            if shortcut:
                action.setShortcut(shortcut)
            action.triggered.connect(slot)
            menu.addAction(action)
        file = self.menuBar().addMenu('檔案')
        act(file, '開啟照片…', self.open_dialog, QKeySequence.Open)
        act(file, '開啟範例照片（NASA 公有領域）', self.open_sample)
        act(file, '重新分析', self.analyze, 'Ctrl+R')
        act(file, '儲存定位修正', self.save, QKeySequence.Save)
        act(file, '匯出測試結果…', self.export, 'Ctrl+E')
        act(file, '匯出重塑後影像（全解析度）…', self.export_image, 'Ctrl+Shift+E')
        edit = self.menuBar().addMenu('編輯')
        act(edit, '復原', lambda: (self.session.undo(), self.canvas._after(), self._build_sliders()), QKeySequence.Undo)
        act(edit, '重做', lambda: (self.session.redo(), self.canvas._after(), self._build_sliders()), QKeySequence.Redo)
        view = self.menuBar().addMenu('檢視')
        act(view, '符合視窗', self.canvas.fit, 'Ctrl+0')
        act(view, '100%', lambda: self.canvas.actual(), 'Ctrl+1')
        act(view, '切換原圖／重塑結果', self.toggle_edit, 'Ctrl+B')
        help_menu = self.menuBar().addMenu('說明')
        act(help_menu, '操作說明', self.help)

    def help(self):
        QMessageBox.information(self, '操作說明', (
            '左鍵點人物：選取該人物\n拖曳控制點：手動修正（藍色＝已修正）\n方向鍵：移動 1 px；Shift 0.1 px；Ctrl 5 px\n'
            '右鍵：鎖定、重設、局部重新辨識\n滾輪：縮放；中鍵或 Alt＋左鍵：平移；Ctrl+1：100%\n'
            'Ctrl+S：儲存定位修正（照片旁的 .tonerelay-portrait.json）\n\n'
            '灰色點＝被遮擋或背向鏡頭的一側，不建議調整。\n紅色區域標記＝無法可靠判定，原因列在左側面板。'))

    # ---- files --------------------------------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.open(event.mimeData().urls()[0].toLocalFile())

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, '開啟照片', '', '照片 (*.jpg *.jpeg *.png *.tif *.tiff *.webp *.hif *.heif *.heic *.raf *.arw *.cr2 *.cr3 *.nef *.dng)')
        if path:
            self.open(path)

    def open(self, path):
        try:
            self.session.open(path)
        except Exception as error:
            QMessageBox.critical(self, '無法開啟', str(error))
            return
        self.canvas.set_image(self.session.rgb)
        self.setWindowTitle(f'ToneRelay Portrait Lab {VERSION} · {self.session.path.name}')
        self.analyze()

    def analyze(self):
        if self.session.rgb is None or self.worker is not None:
            return
        missing = model_fetch.missing()
        if missing:
            self._offer_download(missing)
            return
        quality = self.quality.currentData()
        if quality == 'high' and not models.available('wholebody_l'):
            quality = 'balanced'
            self.statusBar().showMessage('High Quality 模型未安裝，改用 Balanced')

        def job(progress, cancelled):
            photo = self.session.analyze(quality, progress, cancelled)
            self.session.analyze_legacy()
            return photo
        self.worker = Worker(job)
        self.worker.progress.connect(lambda name, fraction: (self.progress.setValue(int(fraction * 100)), self.progress.setFormat(f'{name} %p%')))
        self.worker.finished_ok.connect(self._analyzed)
        self.worker.failed.connect(self._failed)
        self.progress.setVisible(True)
        self.cancel.setVisible(True)
        self.worker.start()

    def _offer_download(self, missing):
        size = model_fetch.total_bytes(missing) / 1e6
        names = '\n'.join(f'• {models.REGISTRY[k].file}（{models.REGISTRY[k].license.split(";")[0]}）' for k in missing)
        answer = QMessageBox.question(self, '下載研究模型', (
            f'Portrait V2 需要下列模型（共 {size:.0f} MB），將從各發布者的固定版本下載並核對 SHA-256：\n{names}\n\n'
            f'存放位置：{models.model_dir()}\n下載後即可離線使用。現在下載？'))
        if answer != QMessageBox.Yes:
            return
        self.worker = Worker(lambda progress, cancelled: model_fetch.fetch(missing, progress, cancelled))
        self.worker.progress.connect(lambda name, fraction: (self.progress.setValue(int(fraction * 100)), self.progress.setFormat(f'下載 {name} %p%')))
        self.worker.finished_ok.connect(lambda _folder: (self._done(), self.analyze()))
        # A failed download also says how to put the files in place by hand.
        self.worker.failed.connect(lambda message: self._failed(message + '\n\n' + model_fetch.manual_steps(missing)))
        self.progress.setVisible(True)
        self.cancel.setVisible(True)
        self.worker.start()

    def open_sample(self):
        sample = models.ASSETS / 'demo_source.jpg'
        if sample.is_file():
            self.open(str(sample))

    def _cancel(self):
        if self.worker is not None:
            self.worker.stop = True

    def _done(self):
        self.progress.setVisible(False)
        self.cancel.setVisible(False)
        worker, self.worker = self.worker, None
        if worker is not None:
            # The result signal arrives just before the thread returns; dropping the object now would destroy a
            # running QThread and abort the process.
            worker.wait(5000)

    def _failed(self, message):
        self._done()
        if 'Cancelled' in message or 'InterruptedError' in message:
            self.statusBar().showMessage('已取消分析')
        else:
            QMessageBox.critical(self, '分析失敗', message)

    def _analyzed(self, photo):
        self._done()
        self.people.blockSignals(True)
        self.people.clear()
        for person in photo.people:
            face = '有臉' if person.face is not None else '無臉'
            kind = '背景人物（僅骨架，右鍵可完整辨識）' if person.background else '僅臉' if person.source != 'body' else ''
            self.people.addItem(f'#{person.id}  可信度 {person.confidence:.2f}  {face}  {kind}')
        self.people.blockSignals(False)
        if photo.people:
            self.people.setCurrentRow(0)
        t = photo.timings
        restored = f'；已還原 {self.session.restored} 個手動修正' if self.session.restored else ''
        frame = f' · 分析框 {photo.work_size[0]}×{photo.work_size[1]}' if photo.scale != 1 else ''
        self.statusBar().showMessage(f'{len(photo.people)} 人 · 分析 {t["total"]:.1f}s（{photo.backend}）{frame}{restored}')
        self._build_sliders()
        self.canvas.refresh_edit()
        self.canvas.refresh_raster()
        self._sync()

    def save(self):
        if self.session.photo is not None:
            self.statusBar().showMessage(f'已儲存 {self.session.save()}')

    def export(self):
        if self.session.photo is None:
            return
        folder = QFileDialog.getExistingDirectory(self, '匯出測試結果到資料夾')
        if folder:
            written = self.session.export(folder)
            self.statusBar().showMessage(f'已匯出 {len(written)} 個檔案到 {folder}')

    def export_image(self):
        if self.session.photo is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, '匯出重塑後影像', str(self.session.path.with_name(self.session.path.stem + '-reshaped.tif')),
                                              'TIFF（保留原位元深度） (*.tif);;PNG (*.png);;JPEG (*.jpg)')
        if path:
            self.statusBar().showMessage(f'已匯出 {self.session.export_image(path)}')

    def toggle_edit(self):
        self.canvas.show_edit = not self.canvas.show_edit
        self.statusBar().showMessage('顯示：重塑結果' if self.canvas.show_edit else '顯示：原圖')
        self.canvas.update()

    def _build_sliders(self):
        """Sliders for the current tool's controls; two-sided controls split into 左/右 unless 左右連動 is on."""
        while self.slider_layout.count():
            item = self.slider_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.sliders = {}
        s = self.session
        person = s.person
        tool = s.tool
        if tool in BODY_TOOLS:
            return self._build_body_sliders(person, BODY_TOOLS[tool])
        if tool in ('skin', 'stray_hair'):
            return self._build_skin_sliders(person, only_stray=tool == 'stray_hair')
        names = [n for n, g in face_reshape.GROUP_OF.items() if g == tool]
        usable = person is not None and person.face is not None and person.face.source == 'mesh' and self.canvas.engine == 'v2'
        if not names:
            self.reshape_title.setText('五官重塑（先在「目前功能」選臉型、眉毛、眼睛、鼻子或嘴巴）')
            return
        if not usable:
            self.reshape_title.setText('五官重塑：此人物沒有可用的臉部網格')
            return
        self.reshape_title.setText('五官重塑（雙擊滑桿歸零；Ctrl+B 切換原圖）')
        guard = s.protection(person)
        glasses = QCheckBox('保護眼鏡鏡框（眼部一帶不調整）' + ('' if 'glasses' in person.protect else '　自動：' + ('有眼鏡' if guard.glasses else '未偵測到')))
        glasses.setChecked(guard.glasses)
        glasses.clicked.connect(lambda on: (self.session.set_protect('glasses', on), self._build_sliders(), self.canvas.refresh_edit(), self._sync()))
        self.slider_layout.addWidget(glasses)
        values = dict(face_reshape.default_params(), **person.reshape)
        for name in names:
            label, sided = face_reshape.CONTROLS[name]
            sides = [None] if not sided or self.linked.isChecked() else ['left', 'right']
            for side in sides:
                hidden = side is not None and person.face.visibility[side] < .35
                if sided and side is None:
                    hidden = min(person.face.visibility.values()) < .35 and max(person.face.visibility.values()) < .35
                value = values[name] if not sided else values[name][0 if side in (None, 'left') else 1]
                title = QLabel()
                slider = QSlider(Qt.Horizontal)
                slider.setRange(-100, 100)
                slider.setValue(round(value * 100))
                slider.setEnabled(not hidden)
                suffix = '' if side is None else '（左）' if side == 'left' else '（右）'

                def show(v, title=title, label=label, suffix=suffix, hidden=hidden):
                    title.setText(f'{label}{suffix}　{v:+d}' + ('　被遮擋側，不可調整' if hidden else ''))
                show(slider.value())
                slider.valueChanged.connect(lambda v, n=name, sd=side, show=show: (show(v), self._slide(n, v, sd)))
                slider.mouseDoubleClickEvent = lambda _e, sl=slider: sl.setValue(0)
                self.slider_layout.addWidget(title)
                self.slider_layout.addWidget(slider)
                self.sliders[(name, side)] = slider
        reset = QPushButton('重設此人物的五官重塑')
        reset.clicked.connect(lambda: (self.session.reset_reshape(), self._build_sliders(), self.canvas.refresh_edit(), self._sync()))
        self.slider_layout.addWidget(reset)
        self.slider_layout.addStretch(1)

    def _build_body_sliders(self, person, names):
        """Body sliders. A control whose region was not measured is shown disabled with the reason, never silently dead."""
        if person is None or self.canvas.engine != 'v2':
            self.reshape_title.setText('身形調整：請先選取人物（Portrait V2）')
            return
        self.reshape_title.setText('身形調整（雙擊滑桿歸零；實際套用情形見右側說明）')
        state = body_reshape.availability(person)
        values = dict(body_reshape.default_params(), **person.body)
        for name in names:
            sided = name in body_reshape.CONTROLS and body_reshape.CONTROLS[name][0]
            sides = [None] if not sided or self.linked.isChecked() else ['left', 'right']
            for side in sides:
                info = state[name] if side is None else state[name][side]
                why = info.get('reasons') or [r for k in ('left', 'right') if k in info for r in info[k]['reasons']]
                enabled = bool(info['editable'])
                value = 0. if name not in values else values[name] if not sided else values[name][0 if side in (None, 'left') else 1]
                if sided and side is None and not state[name]['left']['editable']:
                    value = values[name][1]
                title = QLabel()
                title.setWordWrap(True)
                slider = QSlider(Qt.Horizontal)
                slider.setRange(-100, 100)
                slider.setValue(round(value * 100))
                slider.setEnabled(enabled)
                suffix = '' if side is None else '（左）' if side == 'left' else '（右）'
                note = '' if enabled else '　不可調整：' + '；'.join(why or ['無法量測'])
                if enabled and sided and side is None:
                    off = [('左' if k == 'left' else '右') for k in ('left', 'right') if not state[name][k]['editable']]
                    note = f'　（{"、".join(off)}側無法量測，僅調整另一側）' if off else ''

                def show(v, title=title, label=BODY_LABELS[name], suffix=suffix, note=note):
                    title.setText(f'{label}{suffix}　{v:+d}{note}')
                show(slider.value())
                slider.valueChanged.connect(lambda v, n=name, sd=side, show=show: (show(v), self._slide_body(n, v, sd)))
                slider.mouseDoubleClickEvent = lambda _e, sl=slider: sl.setValue(0)
                self.slider_layout.addWidget(title)
                self.slider_layout.addWidget(slider)
                self.sliders[(name, side)] = slider
        reset = QPushButton('重設此人物的全部重塑')
        reset.clicked.connect(lambda: (self.session.reset_reshape(), self._build_sliders(), self.canvas.refresh_edit(), self._sync()))
        self.slider_layout.addWidget(reset)
        self.slider_layout.addStretch(1)

    def _build_skin_sliders(self, person, only_stray=False):
        if person is None or self.canvas.engine != 'v2':
            self.reshape_title.setText('膚質：請先選取人物（Portrait V2）')
            return
        usable = person.parsing is not None
        self.reshape_title.setText('膚質（雙擊滑桿歸零；Ctrl+B 切換原圖）' if usable else '膚質：此人物尚未完整辨識（背景人物請先選取）')
        if only_stray:
            self.reshape_title.setText('去雜毛（Ctrl+B 切換原圖）' if usable else '去雜毛：此人物尚未完整辨識（背景人物請先選取）')
        for name, label in () if only_stray else (('smooth', '磨皮（保留毛孔與輪廓）'), ('even', '均勻膚色（較大範圍）'),
                            ('unify', '膚色統一度（臉、頸、手腳拉回同一膚色，不改明暗）')):
            title = QLabel()
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(round(person.retouch.get(name, 0.) * 100))
            slider.setEnabled(usable)

            def show(v, title=title, label=label):
                title.setText(f'{label}　{v:d}')
            show(slider.value())
            slider.valueChanged.connect(lambda v, n=name, show=show: (show(v), self._slide_skin(n, v)))
            slider.mouseDoubleClickEvent = lambda _e, sl=slider: sl.setValue(0)
            self.slider_layout.addWidget(title)
            self.slider_layout.addWidget(slider)
            self.sliders[(name, None)] = slider
        title = QLabel()
        title.setWordWrap(True)
        stray = QSlider(Qt.Horizontal)
        stray.setRange(0, 100)
        stray.setValue(round(person.retouch.get('flyaway', 0.) * 100))
        stray.setEnabled(usable)
        show_stray = lambda v: title.setText(f'去雜毛（放開滑桿後計算，大圖需數秒）　{v:d}')
        show_stray(stray.value())
        stray.valueChanged.connect(show_stray)
        stray.sliderReleased.connect(lambda: self._slide_skin('flyaway', stray.value()))
        stray.mouseDoubleClickEvent = lambda _e: (stray.setValue(0), self._slide_skin('flyaway', 0))
        self.slider_layout.addWidget(title)
        self.slider_layout.addWidget(stray)
        soft = QCheckBox('塗抹式（散景背景：把散髮整片抹回背景；背景有清楚紋理處自動只去髮絲）')
        soft.setChecked(self.session.soft_hair)
        soft.toggled.connect(lambda on: (setattr(self.session, 'soft_hair', on), self.canvas.refresh_edit(), self._sync()))
        self.slider_layout.addWidget(soft)
        self.sliders[('flyaway', None)] = stray
        reset = QPushButton('重設此人物的全部調整')
        reset.clicked.connect(lambda: (self.session.reset_reshape(), self._build_sliders(), self.canvas.refresh_edit(), self._sync()))
        self.slider_layout.addWidget(reset)
        self.slider_layout.addStretch(1)

    def _slide_skin(self, name, value):
        now = monotonic()
        fresh = getattr(self, '_gesture', None) != (name, None) or now - getattr(self, '_gesture_time', 0.) > .8
        self._gesture, self._gesture_time = (name, None), now
        self.session.set_retouch(name, value / 100, remember=fresh)
        self.canvas.refresh_edit()
        self._sync()

    def _settled(self):
        s = self.session
        if not s.live:
            return
        s.live = False
        if s.layer_mode and s.ai_fill and s.photo is not None and any(p.reshape or p.body for p in s.photo.people):
            self.statusBar().showMessage('AI 補背景中（每個區域只算一次）…')
            QApplication.processEvents()
            self.canvas.refresh_edit()
            self.statusBar().showMessage('')
            self._sync()

    def _moving(self):
        self.session.live = True
        self._settle.start()

    def _slide_body(self, name, value, side):
        now = monotonic()
        fresh = getattr(self, '_gesture', None) != (name, side) or now - getattr(self, '_gesture_time', 0.) > .8
        self._gesture, self._gesture_time = (name, side), now
        self.session.set_body(name, value / 100, side, remember=fresh)
        self._moving()
        self.canvas.refresh_edit()
        report = getattr(self.session, 'body_report', {}).get(self.session.selected, {}).get(name, {})
        if value and not report.get('applied'):
            self.statusBar().showMessage('此項未套用：' + '；'.join(report.get('reasons', ['輪廓被其他部位擋住'])))
        else:
            limited = [f for _, f in self.canvas.fields if f.limited < 1]
            self.statusBar().showMessage(f'幅度已自動限制為 {limited[0].limited:.0%}，避免影像翻摺' if limited else '')
        self._sync()

    def _slide(self, name, value, side):
        # One undo step per gesture: a new control, or a pause, starts a new step.
        now = monotonic()
        fresh = getattr(self, '_gesture', None) != (name, side) or now - getattr(self, '_gesture_time', 0.) > .8
        self._gesture, self._gesture_time = (name, side), now
        self.session.set_reshape(name, value / 100, side, remember=fresh)
        self._moving()
        self.canvas.refresh_edit()
        limited = [f for _, f in self.canvas.fields if f.limited < 1]
        if limited:
            self.statusBar().showMessage(f'幅度已自動限制為 {limited[0].limited:.0%}，避免影像翻摺')

    # ---- state --------------------------------------------------------------------------------------
    def _person_picked(self, row):
        if self.session.photo is not None and 0 <= row < len(self.session.photo.people):
            self.session.selected = self.session.photo.people[row].id
            self.canvas.selected_key = None
            self.canvas.refresh_raster()
            self._build_sliders()
            self._sync()

    def _tool_changed(self):
        self.session.tool = self.tool.currentData()
        self.canvas.selected_key = None
        self._build_sliders()
        self.canvas.refresh_raster()

    def _engine_changed(self):
        self.canvas.engine = self.engine.currentData()
        self._build_sliders()
        self.canvas.refresh_raster()
        self._sync()

    def _advanced_changed(self, on):
        for key, box in self.checks.items():
            box.setVisible(on or key not in ADVANCED_ONLY)
            if not on and key in ADVANCED_ONLY:
                box.setChecked(False)

    def _layers_changed(self):
        self.canvas.layers = {key for key, box in self.checks.items() if box.isChecked()}
        self.canvas.refresh_raster()

    def _sync(self):
        s = self.session
        if s.photo is not None and s.selected:
            row = next((i for i, p in enumerate(s.photo.people) if p.id == s.selected), -1)
            self.people.blockSignals(True)
            self.people.setCurrentRow(row)
            self.people.blockSignals(False)
        if self.canvas.engine == 'legacy':
            legacy = s.legacy or {}
            self.info.setPlainText(f'Legacy 2.3.3：{len(legacy.get("faces", []))} 張臉，每張 5 個點；'
                                   f'{"1 組人體骨架（主要人物）" if legacy.get("has_pose") else "未取得人體骨架"}\n此模式僅供對照，不可拖曳。')
            return
        text = s.describe()
        key = self.canvas.selected_key
        if key and s.person is not None:
            found = {k: (p, m) for k, p, m in s.handles()}.get(key)
            if found:
                original = s.person.detected.get(key)
                full = s.photo.to_oriented(found[0])
                text += f'\n\n選取點 {found[1]["name"]}：{full[0]:.1f}, {full[1]:.1f}（原圖像素）'
                if original:
                    was = s.photo.to_oriented(original['xy'])
                    text += f'\n　AI 原判定 {was[0]:.1f}, {was[1]:.1f}'
        self.info.setPlainText(text)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    model_fetch.configure()
    window = Window()
    window.show()
    if len(argv) > 1:
        window.open(argv[1])
    return app.exec()
