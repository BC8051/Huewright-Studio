"""Shared output finishing controls for single-photo and batch exports."""
from io import BytesIO
from math import ceil
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFileDialog, QFontComboBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLineEdit, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from . import file_dialogs
from .i18n import set_text, tr
from .output_finish import ANCHORS, EncodingOptions, Sharpening, Watermark, finish_output, resize_output
from .output_space import OutputSpace, smooth_box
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


def stored(settings, key, default):
    """A preference as a value of `default`'s kind, or `default`: a preferences file that was damaged or edited by
    hand holds anything ("nan", a number of 13 digits), and reading it raised in the middle of opening a dialog."""
    try:
        value = settings.value(key, default, type=type(default))
    except (TypeError, ValueError, OverflowError):
        return default
    if isinstance(default, int) and not isinstance(default, bool) and not -2**31 < value < 2**31:
        return default
    return value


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
        self.edge.setValue(stored(settings, 'export_long_edge', 0))
        size = QFormLayout()
        size.addRow(label('輸出長邊上限'), self.edge)
        self.sharp_medium = self._choice(size, '輸出銳化', 'export_sharpen_medium',
                                         [('關閉', 'none'), ('螢幕', 'screen'),
                                          ('霧面相紙', 'matte'), ('亮面相紙', 'glossy')])
        self.sharp_strength = self._spin(size, '銳化強度', 'export_sharpen_strength', 0, 100, 60, '%')
        self.output_space = OutputSpace(settings.value('export_space', 'srgb', type=str))
        size.addRow(label('色彩空間'), self.output_space)
        self.smooth = smooth_box(settings.value('export_smooth', False, type=bool))
        size.addRow(self.smooth)
        box.addLayout(size)
        box.addWidget(label('尺寸、銳化與浮水印適用 JPEG、PNG、TIFF、WebP 與 PSD。', 'Muted', True))

        encoder = QGroupBox('輸出編碼')
        encoding = QFormLayout(encoder)
        self.jpeg_quality = self._spin(encoding, 'JPEG 品質', 'export_jpeg_quality', 1, 100, 96)
        self.jpeg_quality.setToolTip('99 與 100 是最高的兩級：檔案大小與畫質和 Lightroom 的 100 相當。')
        self.jpeg_sampling = self._choice(encoding, 'JPEG 色度取樣', 'export_jpeg_subsampling',
                                         [('4:4:4', 0), ('4:2:2', 1), ('4:2:0', 2)])
        self.webp_mode = self._choice(encoding, 'WebP 壓縮', 'export_webp_lossless',
                                      [('無損', True), ('有損', False)])
        self.webp_quality = self._spin(encoding, 'WebP 品質', 'export_webp_quality', 0, 100, 80)
        self.webp_mode.currentIndexChanged.connect(self._sync_webp)
        self._sync_webp()
        self.tiff_mode = self._choice(encoding, 'TIFF 壓縮', 'export_tiff_compression',
                                      [('Deflate · 無損', 'deflate'), ('不壓縮', 'none')])
        self.png_compression = self._spin(encoding, 'PNG 壓縮等級', 'export_png_compression', 0, 9, 4)
        self.capture_metadata = QCheckBox('保留拍攝與著作資料')
        self.capture_metadata.setChecked(settings.value('export_preserve_metadata', False, type=bool))
        encoding.addRow(self.capture_metadata)
        box.addWidget(encoder)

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
        box.addWidget(self.preview)
        self.note = label('', 'Meta', True)
        box.addWidget(self.note)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._preview)
        self.mark.toggled.connect(self._queue_preview)
        self.mode.currentIndexChanged.connect(self._queue_preview)
        self.text.textChanged.connect(self._queue_preview)
        self.font.currentFontChanged.connect(self._queue_preview)
        self.graphic.textChanged.connect(self._queue_preview)
        self.anchor.currentIndexChanged.connect(self._queue_preview)
        self.sharp_medium.currentIndexChanged.connect(self._queue_preview)
        for control in (self.width, self.opacity, self.inset, self.edge, self.sharp_strength):
            control.valueChanged.connect(self._queue_preview)
        self._queue_preview()

    def _choice(self, rows, title, key, choices):
        control = QComboBox()
        for text, value in choices:
            control.addItem(text, value)
        default = choices[0][1]
        selection = stored(self.settings, key, default)
        control.setCurrentIndex(max(0, control.findData(selection)))
        rows.addRow(label(title), control)
        return control

    def _spin(self, rows, title, key, minimum, maximum, default, suffix=''):
        knob = QSpinBox()
        knob.setRange(minimum, maximum)
        knob.setSuffix(suffix)
        knob.setValue(stored(self.settings, key, default))
        rows.addRow(label(title), knob)
        return knob

    def _percent(self, rows, title, key, minimum, maximum, default):
        return self._spin(rows, title, 'watermark_' + key, minimum, maximum, default, '%')

    def _sync_webp(self):
        self.webp_quality.setEnabled(not self.webp_mode.currentData())

    def sharpening(self):
        return Sharpening(self.sharp_medium.currentData(), self.sharp_strength.value() / 100.)

    def encoding(self):
        return EncodingOptions(jpeg_quality=self.jpeg_quality.value(), jpeg_subsampling=self.jpeg_sampling.currentData(),
                               webp_lossless=self.webp_mode.currentData(), webp_quality=self.webp_quality.value(),
                               tiff_compression=self.tiff_mode.currentData(), png_compression=self.png_compression.value(),
                               preserve_metadata=self.capture_metadata.isChecked())

    def _pick_color(self):
        chosen = QColorDialog.getColor(self.ink, self, tr('文字顏色'))
        if chosen.isValid():
            self.ink = chosen
            self._queue_preview()

    def _pick_logo(self):
        selected, _ = file_dialogs.getOpenFileName(self, tr('選擇浮水印圖檔'), '',
                                                   tr('圖檔 (*.png *.PNG *.jpg *.JPG *.jpeg *.JPEG)'))
        if selected:
            self.graphic.setText(selected)

    def _queue_preview(self, *_):
        enabled = self.mark.isChecked()
        self.sharp_strength.setEnabled(self.sharp_medium.currentData() != 'none')
        self.text_fields.setVisible(enabled and self.mode.currentData() == 'text')
        self.image_fields.setVisible(enabled and self.mode.currentData() == 'image')
        preview = self.sample is not None and (enabled or self.sharpening().active)
        self.preview.setVisible(preview)
        self.note.setVisible(enabled or preview)
        if enabled or preview:
            self.preview_timer.start(45)
        else:
            self.preview_timer.stop()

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
        try:
            mark = self.watermark(preview=True)
            if self.sample is not None:
                pixels = finish_output(self.sample, self.edge.value(), mark, sharpening=self.sharpening())
                self.preview.setPixmap(photo_pixmap(pixels, 370))
            set_text(self.note, '輸出效果縮圖預覽')
        except (OSError, ValueError, ImageCms.PyCMSError) as error:
            self.preview.clear()
            set_text(self.note, str(error))

    def save(self):
        values = {'export_long_edge': self.edge.value(), 'watermark_enabled': self.mark.isChecked(),
                  'watermark_type': self.mode.currentData(), 'watermark_text': self.text.text(),
                  'watermark_font': self.font.currentFont().family(), 'watermark_color': self.ink.name(),
                  'watermark_logo': self.graphic.text(), 'watermark_anchor': self.anchor.currentData(),
                  'watermark_width': self.width.value(), 'watermark_opacity': self.opacity.value(),
                  'watermark_inset': self.inset.value(),
                  'export_sharpen_medium': self.sharp_medium.currentData(),
                  'export_sharpen_strength': self.sharp_strength.value(),
                  'export_jpeg_quality': self.jpeg_quality.value(),
                  'export_jpeg_subsampling': self.jpeg_sampling.currentData(),
                  'export_webp_lossless': self.webp_mode.currentData(),
                  'export_webp_quality': self.webp_quality.value(),
                  'export_tiff_compression': self.tiff_mode.currentData(),
                  'export_png_compression': self.png_compression.value(),
                  'export_preserve_metadata': self.capture_metadata.isChecked(),
                  'export_space': self.output_space.space(), 'export_smooth': self.smooth.isChecked()}
        for key, value in values.items():
            self.settings.setValue(key, value)
