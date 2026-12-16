"""ToneRelay · AI Color Matching P1 research viewer (PySide6, product stylesheet).

Research tool, not the Studio editor. Every preview is rendered from the immutable
original with the current recipe; undo/redo steps through recipe states, never pixels.
Run:  PYTHONPATH=. python -m research.color_match_p1.app [image] [--ref ref.jpg ...]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QMainWindow, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.imaging import load_photo
from tone_relay.widgets import STYLE, Knob, label
from tone_relay.workspace_style import WORKSPACE_STYLE

from . import engine as G
from . import match as M
from .masks import REGIONS, Refine, Stroke, model_masks

NAMES = dict(face='臉部', skin='膚色', hair='頭髮', clothes='服裝', background='背景', sky='天空', custom='自訂遮罩')
MODE_NAMES = [('person', '人物保護'), ('scene', '場景保護'), ('full', '完整風格追色'), ('custom', '自訂混合')]
VIEWS = [('result', '追色結果'), ('original', '原圖'), ('split', '分割比較'), ('masks', '保護區疊圖'),
         ('heat', '色差熱圖 ΔE00'), ('weight', '保護力度圖')]
OVERLAY = dict(face=(255, 170, 120), skin=(240, 140, 90), hair=(160, 110, 255), clothes=(90, 200, 255),
               background=(90, 220, 140), sky=(120, 170, 255), custom=(255, 230, 90))
PREVIEW = 1100


def to_qimage(rgb8):
    rgb8 = np.ascontiguousarray(rgb8)
    h, w = rgb8.shape[:2]
    return QImage(rgb8.data, w, h, rgb8.strides[0], QImage.Format.Format_RGB888).copy()


class Stage(QWidget):
    stroke_finished = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName('Stage')
        self.setMinimumSize(520, 420)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.image = self.second = None
        self.split = .5
        self.brush = False
        self.brush_radius = .03
        self.points = []

    def show(self, image, second=None):
        self.image, self.second = image, second
        self.update()

    def _rect(self):
        if self.image is None:
            return None
        w, h = self.image.width(), self.image.height()
        s = min(self.width() / w, self.height() / h)
        return (self.width() - w * s) / 2, (self.height() - h * s) / 2, w * s, h * s

    def to_norm(self, pos):
        r = self._rect()
        if r is None:
            return None
        x, y, w, h = r
        return ((pos.x() - x) / w, (pos.y() - y) / h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#101113'))
        r = self._rect()
        if r is None:
            p.setPen(QColor('#aeb1b2'))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, '開啟原圖，再加入一張或多張參考照')
            return
        x, y, w, h = r
        from PySide6.QtCore import QRectF
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(x, y, w, h), self.image)
        if self.second is not None:
            cut = w * self.split
            p.drawImage(QRectF(x, y, cut, h), self.second, QRectF(0, 0, self.second.width() * self.split, self.second.height()))
            p.setPen(QPen(QColor('#e7b678'), 2))
            p.drawLine(QPointF(x + cut, y), QPointF(x + cut, y + h))
            p.drawText(QPointF(x + 8, y + 18), '原圖')
            p.drawText(QPointF(x + w - 44, y + 18), '追色')
        if self.points:
            p.setPen(QPen(QColor(231, 182, 120, 200), max(1, 2 * self.brush_radius * min(w, h)), Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap))
            for a, b in zip(self.points[:-1], self.points[1:]):
                p.drawLine(QPointF(x + a[0] * w, y + a[1] * h), QPointF(x + b[0] * w, y + b[1] * h))

    def mousePressEvent(self, e):
        if self.second is not None and not self.brush:
            self._split(e)
            return
        if self.brush and (n := self.to_norm(e.position())):
            self.points = [n]

    def mouseMoveEvent(self, e):
        if self.second is not None and not self.brush:
            self._split(e)
            return
        if self.brush and self.points and (n := self.to_norm(e.position())):
            self.points.append(n)
            self.update()

    def mouseReleaseEvent(self, e):
        if self.brush and self.points:
            pts = [tuple(np.clip(p, 0, 1)) for p in self.points]
            self.points = []
            self.stroke_finished.emit(pts)
            self.update()

    def _split(self, e):
        r = self._rect()
        if r:
            self.split = float(np.clip((e.position().x() - r[0]) / r[2], 0, 1))
            self.update()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('ToneRelay · AI 追色 P1 研究')
        self.resize(1440, 900)
        self.original = self.preview = None
        self.references, self.ref_paths = [], []
        self.masks = self.provenance = None
        self.recipe = None
        self.history, self.future = [], []
        self.syncing = False
        self.last_output = self.last_weight = None
        shell = QWidget()
        shell.setObjectName('Shell')
        self.setCentralWidget(shell)
        root = QVBoxLayout(shell)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # ---- top bar
        top = QFrame()
        top.setObjectName('Top')
        bar = QHBoxLayout(top)
        bar.setContentsMargins(14, 8, 14, 8)
        bar.addWidget(label('拾色 · AI 追色 P1', 'Brand'))
        bar.addWidget(label('研究介面 · 不會修改原檔', 'Chip'))
        bar.addStretch(1)
        for text, slot, role in [('開啟原圖…', self.open_image, ''), ('加入參考照…', self.add_reference, ''),
                                 ('清除參考', self.clear_references, 'Quiet'), ('分析並追色', self.analyse, 'Primary'),
                                 ('復原', self.undo, 'Quiet'), ('重做', self.redo, 'Quiet'),
                                 ('匯出…', self.export, ''), ('批次追色…', self.batch, '')]:
            b = QPushButton(text)
            if role:
                b.setObjectName(role)
            b.clicked.connect(slot)
            bar.addWidget(b)
            setattr(self, f'btn_{slot.__name__}', b)
        root.addWidget(top)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)
        # ---- stage + view switch + reference strip
        centre = QVBoxLayout()
        centre.setContentsMargins(10, 10, 10, 10)
        views = QHBoxLayout()
        self.view_group = QButtonGroup(self)
        for i, (key, text) in enumerate(VIEWS):
            b = QPushButton(text)
            b.setObjectName('Tab')
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setProperty('key', key)
            self.view_group.addButton(b, i)
            views.addWidget(b)
        views.addStretch(1)
        self.view_group.idClicked.connect(lambda _i: self.refresh_view())
        centre.addLayout(views)
        self.stage = Stage()
        self.stage.stroke_finished.connect(self.add_stroke)
        centre.addWidget(self.stage, 1)
        self.ref_strip = QHBoxLayout()
        self.ref_strip.addWidget(label('參考照：尚未加入', 'Muted'))
        self.ref_strip.addStretch(1)
        centre.addLayout(self.ref_strip)
        body.addLayout(centre, 1)
        # ---- side panel
        side = QFrame()
        side.setObjectName('Side')
        side.setFixedWidth(360)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        panel = QVBoxLayout(inner)
        panel.setContentsMargins(14, 12, 14, 12)
        panel.setSpacing(6)
        panel.addWidget(label('模式', 'Section'))
        self.mode = QComboBox()
        for key, text in MODE_NAMES:
            self.mode.addItem(text, key)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        panel.addWidget(self.mode)
        self.strength = Knob('整體強度', 0, 100, 100, suffix='%')
        self.tone_pass = Knob('色調通過', 0, 100, 100, suffix='%')
        self.tone_pass.setToolTip('受保護區仍跟隨參考的明暗曲線，避免輪廓亮度斷層；0% 為完全鎖定')
        for k in (self.strength, self.tone_pass):
            k.changed.connect(self.controls_changed)
            panel.addWidget(k)
        panel.addWidget(label('語意保護力度（0 = 跟隨風格，100 = 保留原色）', 'Section'))
        self.region_knobs = {}
        for r in REGIONS:
            k = Knob(NAMES[r], 0, 100, 0, suffix='%')
            k.changed.connect(self.controls_changed)
            self.region_knobs[r] = k
            panel.addWidget(k)
        panel.addWidget(label('邊界', 'Section'))
        self.edge = Knob('邊緣貼合', 0, 40, 12, divisor=1000 / 1, suffix='')
        self.feather = Knob('柔和過渡', 0, 30, 4, divisor=1000 / 1)
        self.grow = Knob('擴張／收縮', -30, 30, 0, divisor=1000 / 1)
        for k in (self.edge, self.feather, self.grow):
            k.changed.connect(self.controls_changed)
            panel.addWidget(k)
        panel.addWidget(label('局部修正筆刷', 'Section'))
        row = QHBoxLayout()
        self.brush_region = QComboBox()
        for r in REGIONS:
            self.brush_region.addItem(NAMES[r], r)
        self.brush_mode = QComboBox()
        self.brush_mode.addItem('加入保護', 'add')
        self.brush_mode.addItem('移除保護', 'subtract')
        row.addWidget(self.brush_region)
        row.addWidget(self.brush_mode)
        panel.addLayout(row)
        self.brush_size = Knob('筆刷大小', 5, 120, 30, divisor=1000 / 1)
        panel.addWidget(self.brush_size)
        brow = QHBoxLayout()
        self.brush_toggle = QPushButton('啟用筆刷')
        self.brush_toggle.setCheckable(True)
        self.brush_toggle.toggled.connect(self.toggle_brush)
        clear = QPushButton('清除筆刷')
        clear.setObjectName('Quiet')
        clear.clicked.connect(self.clear_strokes)
        brow.addWidget(self.brush_toggle)
        brow.addWidget(clear)
        panel.addLayout(brow)
        panel.addWidget(label('跨場景策略', 'Section'))
        self.cross_policy = QComboBox()
        self.cross_policy.addItem('P2 候選：Scene 2.2 75%＋內容保護', 'p2')
        self.cross_policy.addItem('P1：Scene 2.2 原強度＋人物保護', 'p1')
        self.cross_policy.setToolTip('只影響「不同照片」的參考；同一張照片的參考一律逐像素配對，相同照片不改色')
        self.cross_policy.currentIndexChanged.connect(lambda _i: self.analyse() if self.recipe is not None else None)
        panel.addWidget(self.cross_policy)
        panel.addWidget(label('輸出', 'Section'))
        self.cube_size = QComboBox()
        self.cube_size.addItem('全域色表 33³', 33)
        self.cube_size.addItem('全域色表 64³', 64)
        self.cube_size.currentIndexChanged.connect(self.controls_changed)
        panel.addWidget(self.cube_size)
        panel.addWidget(label('分析證據', 'Section'))
        self.evidence = label('', 'Muted', wrap=True)
        self.evidence.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        panel.addWidget(self.evidence)
        self.diag = label('', 'Meta', wrap=True)
        panel.addWidget(self.diag)
        panel.addStretch(1)
        scroll.setWidget(inner)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.addWidget(scroll)
        body.addWidget(side)
        foot = QFrame()
        foot.setObjectName('Footer')
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(14, 5, 14, 5)
        self.status = label('單張 RGB 無法唯一分離材質反射、光源與調色；本工具只轉移證據足夠的全域風格，並以獨立遮罩保護局部原色。', 'Meta')
        fl.addWidget(self.status)
        root.addWidget(foot)
        self.mode_changed()

    # ------------------------------------------------------------ data
    def load(self, path):
        self.original = load_photo(Path(path)).image
        self.preview = load_photo(Path(path), PREVIEW).image
        self.masks, self.provenance = model_masks(self.preview)
        self.base_masks = self.masks
        self.recipe = None
        self.history.clear()
        self.future.clear()
        self.source_path = Path(path)
        self.refresh_view()

    def add_ref(self, path):
        self.references.append(load_photo(Path(path), 1600).image)
        self.ref_paths.append(Path(path))
        self._ref_strip()

    def _ref_strip(self):
        while self.ref_strip.count():
            item = self.ref_strip.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        if not self.references:
            self.ref_strip.addWidget(label('參考照：尚未加入', 'Muted'))
        for i, r in enumerate(self.references):
            thumb = QLabel()
            small = r[::max(1, r.shape[0] // 72), ::max(1, r.shape[0] // 72)]
            thumb.setPixmap(QPixmap.fromImage(to_qimage((small >> 8).astype(np.uint8))))
            thumb.setToolTip(str(self.ref_paths[i]))
            self.ref_strip.addWidget(thumb)
        self.ref_strip.addStretch(1)

    # ------------------------------------------------------------ actions
    def open_image(self):
        name, _ = QFileDialog.getOpenFileName(self, '開啟原圖')
        if name:
            self.load(name)

    def add_reference(self):
        names, _ = QFileDialog.getOpenFileNames(self, '加入參考照')
        for n in names:
            self.add_ref(n)

    def clear_references(self):
        self.references.clear()
        self.ref_paths.clear()
        self._ref_strip()

    def analyse(self):
        if self.preview is None or not self.references:
            self.status.setText('需要原圖與至少一張參考照。')
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            from research.color_match_p2.route import recipe as p2_recipe
            policy = self.cross_policy.currentData()
            rec, masks = p2_recipe(self.preview, self.references, self.base_masks, cross_policy=policy,
                                   cfg=M.MatchConfig(cube_size=self.cube_size.currentData()))
            self.masks = masks
            if rec.mode == 'p2-content':
                # show the P2 content guard in the sliders so the user can edit it
                self.syncing = True
                self.mode.setCurrentIndex(3)
                for r in REGIONS:
                    self.region_knobs[r].set_value(round(dict((x.name, x.strength) for x in rec.regions).get(r, 0) * 100))
                self.syncing = False
            self._push(self._settings_recipe(cube=rec.cube, fit=rec.fit))
        finally:
            QApplication.restoreOverrideCursor()

    def _settings_recipe(self, **over):
        base = self.recipe or G.Recipe(G.sha(self.preview))
        regions = tuple(G.Region(r, self.region_knobs[r].value / 100, self.tone_pass.value / 100) for r in REGIONS)
        rf = Refine(self.edge.value / 1000, 1e-3, self.feather.value / 1000, self.grow.value / 1000)
        return replace(base, source_sha=G.sha(self.preview), regions=regions, refine=rf, strength=self.strength.value / 100,
                       mode=self.mode.currentData(), cube_size=self.cube_size.currentData(),
                       mask_provenance=self.provenance or {}, **over)

    def mode_changed(self):
        key = self.mode.currentData()
        if key in G.MODES:
            self.syncing = True
            for r in REGIONS:
                self.region_knobs[r].set_value(round(G.MODES[key].get(r, 0) * 100))
            self.syncing = False
        self.controls_changed()

    def controls_changed(self):
        if self.syncing or self.recipe is None:
            return
        if self.mode.currentData() in G.MODES and any(
                self.region_knobs[r].value != round(G.MODES[self.mode.currentData()].get(r, 0) * 100) for r in REGIONS):
            self.syncing = True
            self.mode.setCurrentIndex(3)            # custom mix once the user departs from a preset
            self.syncing = False
        self._push(self._settings_recipe())

    def toggle_brush(self, on):
        self.stage.brush = on
        self.stage.brush_radius = self.brush_size.value / 1000

    def add_stroke(self, points):
        if self.recipe is None:
            return
        s = Stroke(self.brush_region.currentData(), self.brush_mode.currentData(), tuple(points),
                   radius=self.brush_size.value / 1000, hardness=.6)
        self._push(replace(self.recipe, strokes=self.recipe.strokes + (s,)))

    def clear_strokes(self):
        if self.recipe and self.recipe.strokes:
            self._push(replace(self.recipe, strokes=()))

    def _push(self, recipe):
        if self.recipe is not None:
            self.history.append(self.recipe)
        self.future.clear()
        self.recipe = recipe
        self.render()

    def undo(self):
        if self.history:
            self.future.append(self.recipe)
            self.recipe = self.history.pop()
            self.render()

    def redo(self):
        if self.future:
            self.history.append(self.recipe)
            self.recipe = self.future.pop()
            self.render()

    # ------------------------------------------------------------ rendering & diagnostics
    def render(self):
        rec = self.recipe
        if rec is None or self.preview is None:
            return
        self.last_output, self.last_weight = G.render(self.preview, rec, self.masks, return_weight=True)
        ev = rec.fit or {}
        shift = ev.get('expected_shift')
        lines = [f"判定：{ev.get('status', '—')}",
                 f"預期色彩位移（依像素佔比加權，約 ΔE）：{'—' if shift is None else f'{shift:.2f}'}"]
        for r in ev.get('references', []):
            lines.append(f"參考 {r['index'] + 1}：{r['kind']} · ECC {r['ecc']} · 紋理 {r.get('texture')}")
        lines += [f'• {x}' for x in ev.get('reasons', [])]
        self.evidence.setText('\n'.join(lines))
        d = deltaE_ciede2000(rgb2lab(self.preview / 65535.), rgb2lab(self.last_output / 65535.))
        w = self.last_weight
        msg = [f'整體變化 ΔE00 中位數 {np.median(d):.2f} / P95 {np.percentile(d, 95):.2f}']
        if w is not None and (w > .9).any():
            msg.append(f'保護區（力度>90%）ΔE00 中位數 {np.median(d[w > .9]):.2f}')
            msg.append(f'非保護區（力度<10%）ΔE00 中位數 {np.median(d[w < .1]):.2f}')
        msg.append(f'配方：{rec.mode} · 筆刷 {len(rec.strokes)} · 色表 {rec.cube_size}³（全域，不含空間保護）')
        self.diag.setText('\n'.join(msg))
        self.heat = d
        self.refresh_view()

    def refresh_view(self):
        if self.preview is None:
            self.stage.show(None)
            return
        key = self.view_group.checkedButton().property('key')
        orig8 = (self.preview >> 8).astype(np.uint8)
        out8 = (self.last_output >> 8).astype(np.uint8) if self.last_output is not None else orig8
        if key == 'original':
            self.stage.show(to_qimage(orig8))
        elif key == 'split':
            self.stage.show(to_qimage(out8), to_qimage(orig8))
        elif key == 'masks':
            base = orig8.astype(np.float32) * .55
            for r, c in OVERLAY.items():
                m = self.masks.get(r) if self.masks else None
                if m is not None:
                    base += m[..., None] * np.array(c, np.float32) * .45
            self.stage.show(to_qimage(np.clip(base, 0, 255).astype(np.uint8)))
        elif key == 'heat' and getattr(self, 'heat', None) is not None:
            h = np.clip(self.heat / 10, 0, 1)
            rgb = np.stack([h, np.sqrt(h) * .75, (1 - h) * .35], -1) * 255
            self.stage.show(to_qimage((orig8 * .25 + rgb * .75).astype(np.uint8)))
        elif key == 'weight' and self.last_weight is not None:
            w = self.last_weight[..., None]
            self.stage.show(to_qimage((orig8 * .35 + w * np.array([231, 182, 120]) * .65).astype(np.uint8)))
        else:
            self.stage.show(to_qimage(out8))

    # ------------------------------------------------------------ export / batch
    def export(self, folder=None):
        if self.recipe is None:
            return None
        folder = folder or QFileDialog.getExistingDirectory(self, '匯出資料夾')
        if not folder:
            return None
        return export_full(self.source_path, self.original, self.references, self.recipe, Path(folder))

    def batch(self):
        names, _ = QFileDialog.getOpenFileNames(self, '選擇要批次追色的照片')
        folder = QFileDialog.getExistingDirectory(self, '輸出資料夾') if names else None
        if names and folder and self.ref_paths:
            from .batch import run
            m = run([Path(n) for n in names], self.ref_paths, Path(folder) / 'p1-batch', mode=self.recipe.mode if self.recipe else 'person')
            self.status.setText(f"批次完成：{len(m['rows'])} 張，輸出 {folder}/p1-batch")


def export_full(source_path, original, references, preview_recipe, folder):
    """Full-resolution export from the immutable original. The fit is re-run at full size
    (resolution-independent settings are copied); masks are recomputed for the full image."""
    import tifffile
    from tone_relay.exports import write_cube
    masks, prov = model_masks(original)
    from research.color_match_p2.route import recipe as p2_recipe
    policy = 'p2' if (preview_recipe.fit or {}).get('p2') else 'p1'
    fitted, masks = p2_recipe(original, references, masks, cross_policy=policy,
                              cfg=M.MatchConfig(cube_size=preview_recipe.cube_size))
    rec = replace(preview_recipe, source_sha=G.sha(original), cube=fitted.cube, fit=fitted.fit, mask_provenance=prov)
    out = G.render(original, rec, masks)
    stem = Path(source_path).stem
    folder.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(folder / f'{stem}.p1.tif', out, photometric='rgb', metadata=None, software='ToneRelay P1 research')
    (folder / f'{stem}.p1.recipe.json').write_text(rec.to_json())
    write_cube(folder / f'{stem}.p1.global-only.cube', G.export_cube(rec))
    return dict(tiff=str(folder / f'{stem}.p1.tif'), output_sha=G.sha(out), status=rec.fit['status'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('image', nargs='?')
    p.add_argument('--ref', action='append', default=[])
    p.add_argument('--mode', default='person', choices=[k for k, _ in MODE_NAMES])
    a = p.parse_args()
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE + WORKSPACE_STYLE)
    w = Window()
    if a.image:
        w.load(a.image)
    for r in a.ref:
        w.add_ref(r)
    w.mode.setCurrentIndex([k for k, _ in MODE_NAMES].index(a.mode))
    if a.image and a.ref:
        w.analyse()
    w.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
