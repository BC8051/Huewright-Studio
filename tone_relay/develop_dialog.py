"""Non-destructive RAW and negative development controls."""
from concurrent.futures import CancelledError
from threading import Event

import cv2
import numpy as np
import rawpy
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGroupBox,
                               QHBoxLayout, QProgressBar, QPushButton, QVBoxLayout)

from .i18n import set_text
from .film_negative import Negative
from .imaging import load_photo
from .raw_engine import LEGACY, RawOptions
from .widgets import Canvas, Knob, label, photo_image


class DevelopDialog(QDialog):
    def __init__(self, parent, shot, selected):
        super().__init__(parent)
        self.path = shot.path
        self.wb_kelvin = shot.raw.wb_kelvin
        self.sample = shot.negative.sample
        self.cancel = Event()
        self.base = self.result = None
        self.setWindowTitle('RAW 顯影與底片轉正')
        self.resize(1000, 660)
        row = QHBoxLayout(self)
        preview = QVBoxLayout()
        preview.addWidget(label('左側 Legacy／原掃描，右側試算結果', 'Meta', True))
        self.canvas = Canvas()
        self.canvas.color_picked.connect(self._sample_base)
        self.canvas.set_images(photo_image(shot.photo.image), QImage())
        preview.addWidget(self.canvas, 1)
        self.overlay = QCheckBox('RAW 高光 · 橙色部分截斷／紅色全部截斷／綠色估算')
        self.overlay.setEnabled(False)
        self.overlay.toggled.connect(self._overlay)
        preview.addWidget(self.overlay)
        row.addLayout(preview, 1)
        controls = QVBoxLayout()
        raw_box = QGroupBox('RAW 顯影')
        raw_box.setEnabled(shot.photo.is_raw)
        raw = QVBoxLayout(raw_box)
        self.engine = self._combo(raw, (('Legacy', 'legacy'), ('RAW Engine 2.2 · FP32', 'fp32')), shot.raw.engine)
        choices = [('自動', 'auto'), ('FP32 邊緣／色差', 'edge'), ('FP32 線性插值', 'linear'),
                   ('LibRaw AHD／Markesteijn 對照', 'ahd')]
        if rawpy.flags.get('DEMOSAIC_PACK_GPL2'):
            choices.append(('LibRaw LMMSE', 'lmmse'))
        self.method = self._combo(raw, choices, shot.raw.method)
        self.recovery = self._knob(raw, 'RAW 高光重建', 0, 100, 80, shot.raw.recovery)
        self.shadow = self._knob(raw, '陰影恢復', 0, 100, 0, shot.raw.shadows)
        self.noise = self._knob(raw, 'CFA 陰影降噪', 0, 100, 0, shot.raw.noise)
        controls.addWidget(raw_box)
        film_box = QGroupBox('底片轉正')
        film = QVBoxLayout(film_box)
        self.negative_mode = self._combo(film, (('關閉', 'off'), ('彩色負片', 'color'), ('黑白負片', 'mono')),
                                         shot.negative.mode)
        self.exposure = self._knob(film, '密度曝光 × 0.01', -300, 300, 0, shot.negative.exposure, suffix='')
        self.contrast = self._knob(film, '密度對比', 50, 200, 100, shot.negative.contrast)
        self.sample_button = QPushButton('點選透明片基')
        self.sample_button.clicked.connect(self._pick_base)
        film.addWidget(self.sample_button)
        clear = QPushButton('以邊緣自動估計片基')
        clear.clicked.connect(lambda: self._sample_base(None))
        film.addWidget(clear)
        controls.addWidget(film_box)
        self.apply_to_selection = QCheckBox(f'套用至已選取的 {selected} 張照片')
        self.apply_to_selection.setVisible(selected > 1)
        controls.addWidget(self.apply_to_selection)
        self.preview_button = QPushButton('試算並比較')
        self.preview_button.clicked.connect(self.preview)
        controls.addWidget(self.preview_button)
        self.stop_button = QPushButton('取消本次試算')
        self.stop_button.clicked.connect(self.cancel.set)
        self.stop_button.setEnabled(False)
        controls.addWidget(self.stop_button)
        self.progress = QProgressBar()
        self.progress.hide()
        controls.addWidget(self.progress)
        self.status = label('', 'Meta', True)
        controls.addWidget(self.status)
        controls.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Close)
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        set_text(self.apply_button, '套用')
        self.apply_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        controls.addWidget(buttons)
        row.addLayout(controls)
        for selector in (self.engine, self.method, self.negative_mode):
            selector.currentIndexChanged.connect(self._sync)
        self.finished.connect(lambda _: self.cancel.set())
        self._sync()

    @staticmethod
    def _combo(layout, choices, selected):
        widget = QComboBox()
        for caption, value in choices:
            widget.addItem(caption, value)
        widget.setCurrentIndex(max(0, widget.findData(selected)))
        layout.addWidget(widget)
        return widget

    @staticmethod
    def _knob(layout, title, low, high, default, value, suffix='%'):
        knob = Knob(title, low, high, default, suffix=suffix)
        knob.slider.setValue(round(value * 100))
        layout.addWidget(knob)
        return knob

    def changes(self):
        raw = RawOptions(self.engine.currentData(), self.method.currentData(), self.recovery.slider.value() / 100,
                         self.shadow.slider.value() / 100, self.noise.slider.value() / 100, self.wb_kelvin)
        mode = self.negative_mode.currentData()
        negative = (Negative() if mode == 'off' else Negative(mode, self.sample, self.exposure.slider.value() / 100,
                                                              self.contrast.slider.value() / 100))
        return raw, negative

    def _sync(self):
        fp32 = self.engine.currentData() == 'fp32'
        self.method.setEnabled(fp32)
        self.shadow.setEnabled(fp32)
        for knob in (self.recovery, self.noise):
            knob.setEnabled(fp32 and self.method.currentData() != 'ahd' and self.method.currentData() != 'lmmse')
        active = self.negative_mode.currentData() != 'off'
        self.exposure.setEnabled(active)
        self.contrast.setEnabled(active)
        self.sample_button.setEnabled(active and self.base is not None)

    def _pick_base(self):
        self.canvas.pick_color = True
        self.canvas.update()
        set_text(self.status, '在未曝光的片基點一下，避開齒孔、相框和影像區。')

    def _sample_base(self, point):
        self.sample = tuple(point) if point is not None else None
        self.canvas.pick_color = False
        self.canvas.update()
        set_text(self.status, '已更新片基取樣。可重新試算。')

    def _overlay(self):
        self.canvas.grade_overlay = QPixmap()
        diag = self.result.diagnostics if self.result is not None else None
        if self.overlay.isChecked() and diag is not None and diag.mask is not None:
            height, width = self.result.image.shape[:2]
            bits = cv2.resize(diag.mask, (width, height), interpolation=cv2.INTER_NEAREST)
            rgba = np.zeros((height, width, 4), np.uint8)
            for mask, color in ((1, (241, 152, 48, 180)), (2, (253, 60, 69, 190)), (4, (51, 220, 144, 190))):
                rgba[(bits & mask) != 0] = color
            image = QImage(rgba.data, width, height, rgba.strides[0], QImage.Format.Format_RGBA8888)
            self.canvas.grade_overlay = QPixmap.fromImage(image.copy())
        self.canvas.update()

    def preview(self):
        raw, negative = self.changes()
        self.cancel.clear()
        self.preview_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress.setRange(0, 0)
        self.progress.show()
        set_text(self.status, '讀取來源影像…')
        base = self.base

        def work(report):
            def stage(name, done, total):
                if self.cancel.is_set():
                    raise CancelledError('已取消試算')
                report((name, done, total))
            original = base or load_photo(self.path, 1560)
            stage('準備比較', 0, 0)
            developed = (original if raw == LEGACY and negative.mode == 'off' else
                         load_photo(self.path, 1560, raw_options=raw, negative=negative, progress=stage))
            stage('完成比較', 1, 1)
            return original, developed

        def completed(result, error):
            if not self.isVisible():
                return
            self.preview_button.setEnabled(True)
            self.stop_button.setEnabled(False)
            self.apply_button.setEnabled(True)
            self.progress.hide()
            if error or self.cancel.is_set():
                set_text(self.status, error or '已取消試算')
                return
            self.base, self.result = result
            self.canvas.set_images(photo_image(self.base.image), photo_image(self.result.image))
            self.canvas.fit()
            diag = self.result.diagnostics
            self.overlay.setEnabled(diag is not None and diag.mask is not None)
            if diag is None:
                set_text(self.status, 'Legacy／掃描顯影完成')
            else:
                sensor = diag.sensor
                fraction = (f'\n碰到白電平的原始取樣 {diag.sensor_saturated:.4%}'
                            if diag.sensor_saturated is not None else '')
                iso = f' · ISO {sensor.iso:g}' if sensor.iso else ''
                levels = ', '.join(f'{b:g}→{w:g}' for b, w in zip(sensor.black, sensor.white))
                set_text(self.status, f'{sensor.family} · {diag.method}{iso}\n黑／白電平 {levels}{fraction}'
                                    f'\n{diag.fallback}'.rstrip())
            self._overlay()
            self._sync()

        def update(event):
            if self.isVisible():
                name, done, total = event
                self.progress.setRange(0, total)
                self.progress.setValue(done)
                set_text(self.status, f'{name} {done}/{total}' if total else name)

        self.parent()._job(work, completed, busy=False, progress=update)
