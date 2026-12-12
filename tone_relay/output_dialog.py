"""Export sizing and watermark controls shared by the single and batch dialogs."""
from io import BytesIO
from math import ceil
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import (QColorDialog, QComboBox, QFileDialog, QFontComboBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLineEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from .i18n import set_text, tr
from .output_finish import ANCHORS, Watermark, apply_watermark, resize_output
from .widgets import label, photo_pixmap

_ANCHOR_LABELS = ('左上', '上方', '右上', '左方', '中央', '右方', '左下', '下方', '右下')
_MAX_LOGO_PIXELS = 12_000_000


def logo_rgba(path):
    try:
        source = Image.open(path)
    except Image.DecompressionBombError as error:
        raise ValueError('浮水印圖檔最多支援 1,200 萬像素。') from error
    with source as logo:
        if logo.width * logo.height > _MAX_LOGO_PIXELS:
            raise ValueError('浮水印圖檔最多支援 1,200 萬像素。')
        oriented = ImageOps.exif_transpose(logo)
        rgba = oriented.convert('RGBA')
        profile = oriented.info.get('icc_profile')
        if profile:
            color = oriented if oriented.mode in ('RGB', 'CMYK', 'L') else rgba.convert('RGB')
            rgb = ImageCms.profileToProfile(color, BytesIO(profile), ImageCms.createProfile('sRGB'),
                                            outputMode='RGB')
            rgba = rgb.convert('RGBA')
            rgba.putalpha(oriented.convert('RGBA').getchannel('A'))
        return np.array(rgba)


def text_rgba(text, family, color):
    font = QFont(family)
    font.setPixelSize(192)
    font.setWeight(QFont.Weight.DemiBold)
    glyphs = QPainterPath()
    glyphs.addText(0, 0, font, text)
    bounds = glyphs.boundingRect()
    if bounds.isEmpty():
        raise ValueError('請輸入浮水印文字。')
    scale = min(3072 / bounds.width(), 1160 / bounds.height())
    canvas = QImage(ceil(bounds.width() * scale) + 8, ceil(bounds.height() * scale) + 8,
                    QImage.Format.Format_RGBA8888)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(4 - bounds.left() * scale, 4 - bounds.top() * scale)
        painter.scale(scale, scale)
        painter.fillPath(glyphs, color)
    return np.frombuffer(canvas.constBits(), dtype=np.uint8).reshape(canvas.height(), canvas.width(), 4).copy()


class OutputFinishControls(QWidget):
    def __init__(self, settings, image, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.sample = resize_output(image, 440) if image is not None else None
        self.ink = QColor(settings.value('watermark_color', '#ffffff', type=str))
        if not self.ink.isValid():
            self.ink = QColor('#ffffff')
        self._logo_cache = None
        self._text_cache = None
        self._sample_mark = None

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.edge = QSpinBox()
        self.edge.setRange(0, 20000)
        self.edge.setSingleStep(100)
        self.edge.setSuffix(' px')
        self.edge.setSpecialValueText('原始尺寸')
        self.edge.setValue(settings.value('export_long_edge', 0, type=int))
        size = QFormLayout()
        size.addRow(label('輸出長邊上限'), self.edge)
        box.addLayout(size)
        box.addWidget(label('尺寸與浮水印適用 JPEG、PNG、TIFF、WebP 與 PSD。', 'Muted', True))

        self.mark = QGroupBox('匯出浮水印')
        self.mark.setCheckable(True)
        self.mark.setChecked(settings.value('watermark_enabled', False, type=bool))
        box.addWidget(self.mark)
        group = QVBoxLayout(self.mark)
        rows = QFormLayout()
        group.addLayout(rows)
        self.mode = QComboBox()
        self.mode.addItem('文字', 'text')
        self.mode.addItem('圖檔', 'image')
        self.mode.setCurrentIndex(max(0, self.mode.findData(settings.value('watermark_type', 'text'))))
        rows.addRow(label('類型'), self.mode)
        self.text = QLineEdit(settings.value('watermark_text', '', type=str))
        self.text.setMaxLength(140)
        self.text.setPlaceholderText('例如 © Billy')
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont(settings.value('watermark_font', QFont().family(), type=str)))
        self.color = QPushButton('文字顏色…')
        self.color.clicked.connect(self._pick_color)
        self.text_fields = QWidget()
        text_form = QFormLayout(self.text_fields)
        text_form.setContentsMargins(0, 0, 0, 0)
        text_form.addRow(label('文字'), self.text)
        text_form.addRow(label('字型'), self.font)
        text_form.addRow(self.color)
        rows.addRow(self.text_fields)

        self.graphic = QLineEdit(settings.value('watermark_logo', '', type=str))
        self.graphic.setReadOnly(True)
        select = QPushButton('選擇圖檔…')
        select.clicked.connect(self._pick_logo)
        self.image_fields = QWidget()
        logo_row = QHBoxLayout(self.image_fields)
        logo_row.setContentsMargins(0, 0, 0, 0)
        logo_row.addWidget(self.graphic, 1)
        logo_row.addWidget(select)
        rows.addRow(self.image_fields)

        self.anchor = QComboBox()
        for title, anchor in zip(_ANCHOR_LABELS, ANCHORS):
            self.anchor.addItem(title, anchor)
        self.anchor.setCurrentIndex(max(0, self.anchor.findData(settings.value('watermark_anchor', 'bottom-right'))))
        rows.addRow(label('位置'), self.anchor)
        self.width = self._percent(rows, '寬度（短邊比例）', 'width', 1, 80, 22)
        self.opacity = self._percent(rows, '不透明度', 'opacity', 0, 100, 70)
        self.inset = self._percent(rows, '邊距（短邊比例）', 'inset', 0, 20, 3)
        self.preview = label()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        group.addWidget(self.preview)
        self.note = label('', 'Meta', True)
        group.addWidget(self.note)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._preview)
        self.mark.toggled.connect(self._queue_preview)
        self.mode.currentIndexChanged.connect(self._queue_preview)
        self.text.textChanged.connect(self._queue_preview)
        self.font.currentFontChanged.connect(self._queue_preview)
        self.graphic.textChanged.connect(self._queue_preview)
        self.anchor.currentIndexChanged.connect(self._queue_preview)
        for control in (self.width, self.opacity, self.inset):
            control.valueChanged.connect(self._queue_preview)
        self._queue_preview()

    def _percent(self, rows, title, key, minimum, maximum, default):
        knob = QSpinBox()
        knob.setRange(minimum, maximum)
        knob.setSuffix('%')
        knob.setValue(self.settings.value('watermark_' + key, default, type=int))
        rows.addRow(label(title), knob)
        return knob

    def _pick_color(self):
        chosen = QColorDialog.getColor(self.ink, self, tr('文字顏色'))
        if chosen.isValid():
            self.ink = chosen
            self._queue_preview()

    def _pick_logo(self):
        selected, _ = QFileDialog.getOpenFileName(self, tr('選擇浮水印圖檔'), '',
                                                   tr('圖檔 (*.png *.PNG *.jpg *.JPG *.jpeg *.JPEG)'))
        if selected:
            self.graphic.setText(selected)

    def _queue_preview(self, *_):
        enabled = self.mark.isChecked()
        self.text_fields.setVisible(enabled and self.mode.currentData() == 'text')
        self.image_fields.setVisible(enabled and self.mode.currentData() == 'image')
        self.preview.setVisible(enabled and self.sample is not None)
        self.note.setVisible(enabled)
        if enabled:
            self.preview_timer.start(45)

    def watermark(self, *, preview=False):
        if not self.mark.isChecked():
            return None
        if self.mode.currentData() == 'text':
            text = self.text.text().strip()
            if not text:
                raise ValueError('請輸入浮水印文字。')
            key = text, self.font.currentFont().family(), self.ink.name()
            if self._text_cache is None or self._text_cache[0] != key:
                self._text_cache = key, text_rgba(*key[:2], self.ink)
            rgba = self._text_cache[1]
        else:
            path = Path(self.graphic.text())
            if not path.is_file():
                raise ValueError('請選擇浮水印圖檔。')
            stats = path.stat()
            key = path, stats.st_size, stats.st_mtime_ns
            if self._logo_cache is None or self._logo_cache[0] != key:
                self._logo_cache = key, logo_rgba(path)
            rgba = self._logo_cache[1]
        if preview and max(rgba.shape[:2]) > 480:
            if self._sample_mark is None or self._sample_mark[0] is not rgba:
                thumbnail = Image.fromarray(rgba)
                thumbnail.thumbnail((480, 480), Image.Resampling.LANCZOS)
                self._sample_mark = rgba, np.array(thumbnail)
            rgba = self._sample_mark[1]
        return Watermark(rgba, self.width.value()/100, self.opacity.value()/100,
                         self.inset.value()/100, self.anchor.currentData())

    def _preview(self):
        if not self.mark.isChecked():
            return
        try:
            mark = self.watermark(preview=True)
            if self.sample is not None:
                self.preview.setPixmap(photo_pixmap(apply_watermark(self.sample, mark), 370))
            set_text(self.note, '浮水印位置預覽')
        except (OSError, ValueError, ImageCms.PyCMSError) as error:
            self.preview.clear()
            set_text(self.note, str(error))

    def save(self):
        values = {'export_long_edge': self.edge.value(), 'watermark_enabled': self.mark.isChecked(),
                  'watermark_type': self.mode.currentData(), 'watermark_text': self.text.text(),
                  'watermark_font': self.font.currentFont().family(), 'watermark_color': self.ink.name(),
                  'watermark_logo': self.graphic.text(), 'watermark_anchor': self.anchor.currentData(),
                  'watermark_width': self.width.value(), 'watermark_opacity': self.opacity.value(),
                  'watermark_inset': self.inset.value()}
        for key, value in values.items():
            self.settings.setValue(key, value)
