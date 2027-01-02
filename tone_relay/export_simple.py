"""Studio 2.5: the simple export sheet, beside the classic export dialog.

Owner 2026-12-23: the classic dialog (every format as a check box, each with its options) is hard to use; make
one like Lightroom's export sheet, and let the user choose between the two. Here: the photo on the left, one
short column on the right (type, size, quality, metadata, file name, output sharpening), one output type at a
time, and files named after the photo ("DSCF0278.jpg"). It produces the same `Formats` as the classic dialog,
which stays for several formats at once, the editable and linear DNG, the .cube and the converter set-up.
"""
import os
from pathlib import Path

from PIL import ImageCms
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from .crop import crop_pixels, cropped_size
from .export_presets import Preset, encoding_for, ready
from .export_versions import Photo, Summary, VersionPanel, edit_watermark, show_version, shown_name, watermark_of, watermark_values
from .exports import Formats, find_adobe, find_dnglab, keeps_grain, output_tail, photo_stem, safe_stem
from .failures import describe
from .file_names import NameRule, Part
from .geometry import apply_pixels, output_size
from . import file_dialogs
from .i18n import set_text, set_tooltip, tr
from .imaging import RAW_EXTS
from .memory_budget import recent_bytes
from .output_dialog import OutputFinishControls, stored as stored_value
from .output_finish import Sharpening, finish_output, resize_output
from .output_space import OutputSpace, smooth_box
from .widgets import label, photo_pixmap

INTERFACES = 'simple', 'classic'                # the stored choice ('export/interface')
DEFAULT_INTERFACE = 'simple'
TAKE_REFERENCE = '匯出前，幫還沒追色的照片追色'
TAKE_REFERENCE_TIP = '只幫還沒有追色的照片套用目前的參考照。已經個別追色的照片保留自己的追色與強度。'
# The output types: (shown, field of Formats, the ending of its file)
TYPES = (('JPG', 'jpeg', '_Rendered.jpg'), ('TIFF · 16-bit', 'tiff', '_Rendered.tif'),
         ('PNG · 16-bit', 'png', '_Rendered.png'), ('WebP', 'webp', '_Rendered.webp'),
         ('PSD · 16-bit', 'psd', '_Rendered.psd'), ('DNG · 保留 RAW ＋ Lightroom 描述檔', 'raw_dng', '_RAW.dng'))
SIZES = (('原始尺寸', 0), ('長邊 4096 px', 4096), ('長邊 2560 px', 2560), ('長邊 2048 px', 2048), ('自訂…', -1))
AMOUNTS = (('低', 35), ('標準', 60), ('高', 85))
PREVIEW_SIDE = 1200
SIDE = 372                  # pixels: the width of the settings, where the letters are not wider than usual


FOLDER_NOTE = '按「匯出」後，會請你選擇要存到哪個資料夾。'


def chosen_folder(dialog):
    """Ask for the folder of an export, beginning at that of last time; False when none was chosen."""
    selection = file_dialogs.getExistingDirectory(dialog, tr('選擇輸出資料夾'), dialog.folder.text())
    if selection:
        dialog.folder.setText(selection)
    return bool(selection)


def interface(settings):
    """Which export dialog the user chose."""
    chosen = settings.value('export/interface', DEFAULT_INTERFACE, type=str)
    return chosen if chosen in INTERFACES else DEFAULT_INTERFACE


def automatic_workers():
    """Photos exported at a time when the user has not set a number: a third of the processors (each photo's
    develop already uses several), at most three, and no more than the free memory holds at 3 GB a photo."""
    count = max(1, min(3, (os.cpu_count() or 2) // 3))
    free = recent_bytes()
    if free is not None:
        count = max(1, min(count, int(free // (3 * 2**30))))
    return count


def free_stem(folder, stem, tails):
    """`stem`, or `stem_02`, `stem_03`, ... : the first for which none of the files to write exists in `folder`."""
    taken = {item.name.casefold() for item in Path(folder).iterdir()}
    name, serial = stem, 2
    while any((name + tail).casefold() in taken for tail in tails):
        count = f'_{serial:02d}'
        name = stem[:len(stem) - len(count) if len(stem.encode('utf-8')) > 190 or len(stem) > 96 - len(count) else len(stem)] + count
        serial += 1
    return name


def as_exported(pixels, shot):
    """The photo's frame as an export cuts it: turned and straightened, then cropped. The dialogs showed (and put
    the watermark on) the whole frame, and named its size, for a photo that is cropped or turned."""
    return crop_pixels(apply_pixels(pixels, shot.geometry), shot.crop)


def exported_size(shot):
    width, height = output_size(shot.geometry, shot.photo.size)
    return cropped_size((round(width), round(height)), shot.crop)


class _Picture(QLabel):
    """The photo, scaled to the space it has."""

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.source = None

    def show_photo(self, pixmap):
        self.source = pixmap
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        if self.source is None or self.source.isNull():
            self.clear()
            return
        self.setPixmap(self.source.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))


class SimpleExportDialog(QDialog):
    """Takes what `desktop.ExportDialog` takes and leaves what it leaves: `formats`, `workers`, `converter`,
    `folder` and `filename` (objects with `text()`), `take_reference` and `take_portrait` (None for one photo).
    `switch_to` is 'classic' when the user asked for the other dialog instead. 3.2: `versions`, the ticked ones of the
    list on the left (`export_presets.Version`), and `role`, what was typed for their names; none ticked, and the dialog
    is what it was."""

    def __init__(self, window, shot, folder, converter, *, batch=(), reference_ready=False,
                 paired=False, stylize_portraits=False):
        super().__init__(window)
        self.shot, self.batch, self.settings = shot, bool(batch), window.settings
        self.switch_to = None
        entries = batch or (shot,)
        self.entries = entries
        raw_sources = [p.photo.is_raw if p.photo is not None else p.path.suffix.lower() in RAW_EXTS for p in entries]
        self.needs_converter = any(
            p.path.suffix.lower() in RAW_EXTS - {'.dng'} and (p.photo is None or p.photo.is_raw) for p in entries)
        self.converter = converter or find_adobe()
        self.formats, self.workers = None, 1
        self.versions = ()
        count = len(entries)
        self.setWindowTitle('匯出')
        self.resize(1160, 690)
        self.setMinimumSize(940, 520)

        pixels = window.preview_pixels if shot is window.current else None
        if pixels is None and shot.photo is not None:
            pixels = shot.photo.image
        if pixels is not None:
            pixels = as_exported(pixels, shot)
        self.sample = resize_output(pixels, PREVIEW_SIDE) if pixels is not None else None
        self.full_size = exported_size(shot) if shot.photo is not None else None    # (width, height) without a limit
        # The watermark's own settings and their preview are the classic dialog's (one set of stored values).
        self.finish = OutputFinishControls(self.settings, pixels, self)
        self.finish.hide()

        shell = QHBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        can_keep_raw = any(raw_sources) and not (self.needs_converter and not (self.converter or find_dnglab()))
        self.photo = Photo(shot.file, self.sample, self.full_size, can_keep_raw)
        self.panel = VersionPanel(self.settings, self.photo, lambda: self.folder.text().strip() or str(folder), self._as_preset)
        shell.addWidget(self.panel)
        left = QVBoxLayout()
        left.setContentsMargins(18, 16, 12, 12)
        self.picture = _Picture()
        left.addWidget(self.picture, 1)
        self.facts = label('', 'Meta')
        left.addWidget(self.facts)
        shell.addLayout(left, 1)

        side = QWidget()
        side.setObjectName('ExportSide')
        side.setFixedWidth(SIDE)
        self.side = side
        column = QVBoxLayout(side)
        column.setContentsMargins(14, 14, 16, 12)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label('匯出', 'Heading'), 1)
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        self.go = QPushButton(f'匯出 {count} 張照片')
        self.go.setObjectName('Primary')
        self.go.setDefault(True)
        self.go.clicked.connect(self.ask_folder)
        head.addWidget(cancel)
        head.addWidget(self.go)
        column.addLayout(head)
        if self.batch:
            column.addWidget(label(f'處理清單中的 {count} 張照片。', 'Muted'))
        self.one, self.several = QWidget(), QWidget()       # the settings of one file; the sum of the ticked versions
        whole = column
        whole.addWidget(self.one)
        whole.addWidget(self.several, 1)
        column = QVBoxLayout(self.one)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)

        rows = QFormLayout()
        rows.setVerticalSpacing(9)
        self.kind = QComboBox()
        for title, field, _ in TYPES:
            if field != 'raw_dng' or can_keep_raw:
                self.kind.addItem(title, field)
        self._restore(self.kind, 'type', 'jpeg')
        rows.addRow(label('檔案類型'), self.kind)

        self.dimensions = QComboBox()
        for title, edge in SIZES:
            self.dimensions.addItem(title, edge)
        self.edge = QSpinBox()
        self.edge.setRange(200, 20000)
        self.edge.setSingleStep(100)
        self.edge.setSuffix(' px')
        self.edge.setValue(stored_value(self.settings, 'export_simple/edge', 3000))
        stored = stored_value(self.settings, 'export_simple/size', 0)
        self.dimensions.setCurrentIndex(max(0, self.dimensions.findData(stored)))
        size_row = QHBoxLayout()
        size_row.addWidget(self.dimensions, 1)
        size_row.addWidget(self.edge)
        rows.addRow(label('尺寸'), size_row)

        self.quality = QSlider(Qt.Orientation.Horizontal)
        self.quality.setRange(10, 100)
        self.quality.setValue(stored_value(self.settings, 'export_simple/quality', 95))
        self.quality.setToolTip('99 與 100 是最高的兩級：檔案大小與畫質和 Lightroom 的 100 相當。')
        self.quality_value = label('', 'Muted')
        self.quality_value.setMinimumWidth(42)
        self.quality_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        quality_row = QHBoxLayout()
        quality_row.addWidget(self.quality, 1)
        quality_row.addWidget(self.quality_value)
        self.quality_label = label('品質')
        rows.addRow(self.quality_label, quality_row)
        column.addLayout(rows)

        mark_row = QHBoxLayout()
        self.mark = QCheckBox('加上浮水印')
        self.mark.setChecked(self.finish.mark.isChecked())
        mark_row.addWidget(self.mark, 1)
        self.mark_settings = QPushButton('設定…')
        self.mark_settings.setObjectName('Quiet')
        self.mark_settings.clicked.connect(self._edit_watermark)
        mark_row.addWidget(self.mark_settings)
        column.addLayout(mark_row)
        column.addWidget(self._line())

        more = QFormLayout()
        more.setVerticalSpacing(9)
        self.metadata = QComboBox()
        self.metadata.addItem('保留拍攝與著作資料', True)
        self.metadata.addItem('不包含', False)
        self.metadata.setCurrentIndex(0 if self.settings.value('export_simple/metadata', True, type=bool) else 1)
        more.addRow(label('中繼資料'), self.metadata)

        self.naming = QComboBox()
        self.naming.addItem('原檔名', False)
        self.naming.addItem('原檔名＋後綴', True)
        self.naming.setCurrentIndex(1 if self.settings.value('export_simple/add_suffix', False, type=bool) else 0)
        self.suffix = QLineEdit(self.settings.value('export_simple/suffix', '_Huewright', type=str))
        self.suffix.setMaxLength(40)
        name_row = QHBoxLayout()
        name_row.addWidget(self.naming, 1)
        name_row.addWidget(self.suffix, 1)
        more.addRow(label('檔名'), name_row)
        self.example = label('', 'Meta')
        more.addRow(label(''), self.example)

        self.sharpen = QComboBox()
        for title, medium in (('不銳利化', 'none'), ('螢幕', 'screen'), ('霧面相紙', 'matte'), ('亮面相紙', 'glossy')):
            self.sharpen.addItem(title, medium)
        self._restore(self.sharpen, 'sharpen', 'none')
        self.amount = QComboBox()
        for title, percent in AMOUNTS:
            self.amount.addItem(title, percent)
        self.amount.setCurrentIndex(max(0, self.amount.findData(
            stored_value(self.settings, 'export_simple/sharpen_amount', 60))))
        sharpen_row = QHBoxLayout()
        sharpen_row.addWidget(self.sharpen, 1)
        sharpen_row.addWidget(self.amount)
        more.addRow(label('輸出銳利化'), sharpen_row)
        self.space = OutputSpace(self.settings.value('export_simple/space', 'srgb', type=str))
        more.addRow(label('色彩空間'), self.space)
        self.smooth = smooth_box(self.settings.value('export_simple/smooth', False, type=bool))
        more.addRow(label(''), self.smooth)
        column.addLayout(more)

        inner = QVBoxLayout(self.several)
        inner.setContentsMargins(0, 0, 0, 0)
        self.role_row = QWidget()
        role_row = QHBoxLayout(self.role_row)
        role_row.setContentsMargins(0, 0, 0, 4)
        role_row.addWidget(label('角色'))
        self.role = QLineEdit(self.settings.value('export_versions/role', '', type=str))
        self.role.setMaxLength(60)
        self.role.setPlaceholderText('放進檔名，例如 初音')
        role_row.addWidget(self.role, 1)
        inner.addWidget(self.role_row)
        self.summary = Summary()
        inner.addWidget(self.summary, 1)
        column = whole
        column.addWidget(self._line())

        # 3.3 (owner 2027-01-02: one exported into the folder of last time by mistake, as it had to be chosen before): the
        # folder is asked for when 匯出 is pressed. The one of last time is where that window opens.
        self.folder = QLineEdit(str(folder))
        self.folder.hide()
        column.addWidget(label(FOLDER_NOTE, 'Meta', True))

        self.take_reference = self.take_portrait = None
        if self.batch:
            self.take_reference = QCheckBox(TAKE_REFERENCE)
            set_tooltip(self.take_reference, TAKE_REFERENCE_TIP)
            self.take_reference.setEnabled(reference_ready)
            self.take_reference.setChecked(reference_ready)
            self.take_reference.setVisible(reference_ready)
            column.addWidget(self.take_reference)
            self.take_portrait = QCheckBox()            # offered by the classic dialog only
            self.take_portrait.hide()
        self.filename = QLineEdit()                     # what the window reads: the stem, or the batch's suffix
        self.filename.hide()

        column.addStretch(0)
        other = QPushButton('經典匯出介面（多種格式、DNG、.cube）…')
        other.setObjectName('Quiet')
        other.clicked.connect(self._to_classic)
        column.addWidget(other)
        shell.addWidget(side)

        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._preview)
        for control in (self.kind, self.dimensions, self.naming, self.sharpen):
            control.currentIndexChanged.connect(self._sync)
        self.edge.valueChanged.connect(self._sync)
        self.quality.valueChanged.connect(self._sync)
        self.suffix.textChanged.connect(self._sync)
        self.mark.toggled.connect(self._mark_toggled)
        self.panel.changed.connect(self._sync)
        self.role.textChanged.connect(self._sync)
        self.folder.textChanged.connect(lambda _: self.panel.ticked() and self._sync())
        self.marks = {}                                 # of the versions with a watermark of their own: its controls
        self._sync()

    def showEvent(self, event):
        self.side.setFixedWidth(max(SIDE, self.side.layout().minimumSize().width()))
        super().showEvent(event)

    # --- small parts

    @staticmethod
    def _line():
        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet('background: #343638;')
        return divider

    def _restore(self, control, key, default):
        control.setCurrentIndex(max(0, control.findData(self.settings.value('export_simple/' + key, default, type=str))))

    def ask_folder(self):
        """匯出 was pressed: where to, then the export. Without a folder the window stays as it is. Not asked where every version
        that is ticked has a folder of its own."""
        ticked = self.panel.ticked()
        if not ticked or any(not os.path.isabs(os.path.expanduser(preset.folder or '')) for preset in ticked):
            if not chosen_folder(self):
                return
        self.check()

    def _to_classic(self):
        self.switch_to = 'classic'
        self.reject()

    def _mark_toggled(self, enabled):
        self.finish.mark.setChecked(enabled)
        self._sync()

    def _edit_watermark(self):
        edit_watermark(self, self.finish)
        self.mark.setChecked(self.finish.mark.isChecked())
        self._sync()

    # --- the versions

    def _as_preset(self):
        """What the window is set to, for a new version of that kind."""
        mark = watermark_values(self.finish) if self.mark.isChecked() else None
        suffix = self.name_suffix()
        return Preset('', '', self.kind_field(), self.long_edge(), self.quality.value(), bool(self.metadata.currentData()),
                      self.sharpen.currentData(), self.amount.currentData(), mark,
                      rule=NameRule((Part('original'), Part('text', suffix)), '') if suffix else None,
                      space=self.space.space(), smooth=self.smooth.isChecked())

    def _mark_of(self, preset):
        """The controls with the watermark of a version: they keep what was drawn."""
        kept = self.marks.get(preset.key)
        if kept is None or kept[0] != preset.watermark:
            kept = self.marks[preset.key] = preset.watermark, watermark_of(preset, None, self)
        return kept[1]

    def _show_versions(self, ticked):
        """The right side with the ticked versions, the picture with the one that is chosen in the list."""
        folder, role = self.panel.folder(), self.role.text()
        self.role_row.setVisible(any(preset.asks_role() for preset in ticked))
        self.summary.tell(ticked, self.photo, folder, role)
        chosen = self.panel.current()
        if chosen not in ticked:
            chosen = ticked[0]
        show_version(chosen, self.photo, folder, role, self._mark_of(chosen) if chosen.watermark is not None else None, self.picture, self.facts, self.example)
        count = len(self.entries)
        set_text(self.go, f'匯出 {count} 張 × {len(ticked)} 個版本' if self.batch else f'匯出 {len(ticked)} 個版本')

    def _check_versions(self, folder, ticked):
        """The ticked versions as they are exported; None after a word on what is wrong with one of them."""
        made = []
        for preset in ticked:
            name = shown_name(preset)
            try:
                mark = self._mark_of(preset).watermark() if preset.flattened and preset.watermark is not None else None
            except (OSError, ValueError, ImageCms.PyCMSError) as error:
                QMessageBox.warning(self, tr('匯出浮水印'), f'{name}\n{tr(describe(error))}')
                return None
            version = ready(preset, folder, name, mark)
            if not version.made and not os.path.isdir(version.folder):
                QMessageBox.warning(self, tr('請檢查匯出位置'), tr(f'版本「{name}」的資料夾不存在：{version.folder}'))
                return None
            if preset.kind == 'raw_dng' and self.needs_converter and not (self.converter or find_dnglab()):
                QMessageBox.warning(self, tr('需要 RAW 轉換器'), tr('請安裝或指定 Adobe DNG Converter。'))
                return None
            made.append(version)
        return tuple(made)

    # --- what the settings come to

    def kind_field(self):
        return self.kind.currentData()

    def flattened(self):
        return self.kind_field() != 'raw_dng'

    def long_edge(self):
        chosen = self.dimensions.currentData()
        return self.edge.value() if chosen == -1 else chosen

    def sharpening(self):
        return Sharpening(self.sharpen.currentData(), self.amount.currentData() / 100.)

    def encoding(self):
        return encoding_for(self.quality.value(), self.metadata.currentData())

    def name_suffix(self):
        return self.suffix.text().strip() if self.naming.currentData() else ''

    def tails(self):
        field = self.kind_field()
        if field == 'raw_dng':
            return '_RAW.dng', '_Profile.xmp'
        return (output_tail(next(tail for _, name, tail in TYPES if name == field), Formats(plain_names=True)),)

    def output_size(self):
        if self.full_size is None:
            return None
        width, height = self.full_size
        edge = self.long_edge() if self.flattened() else 0
        if edge and edge < max(width, height):
            scale = edge / max(width, height)
            width, height = max(1, round(width * scale)), max(1, round(height * scale))
        return width, height

    def _sync(self, *_):
        ticked = self.panel.ticked()
        self.one.setVisible(not ticked)
        self.several.setVisible(bool(ticked))
        if ticked:
            self.preview_timer.stop()
            self._show_versions(ticked)
            return
        set_text(self.go, f'匯出 {len(self.entries)} 張照片')
        flat = self.flattened()
        field = self.kind_field()
        lossy = field in ('jpeg', 'webp')
        for control in (self.dimensions, self.mark, self.mark_settings, self.sharpen, self.metadata, self.space):
            control.setEnabled(flat)
        self.smooth.setEnabled(keeps_grain(field, self.quality.value()))
        self.edge.setVisible(self.dimensions.currentData() == -1)
        self.edge.setEnabled(flat)
        self.quality.setEnabled(lossy)
        self.quality_label.setEnabled(lossy)
        set_text(self.quality_value, f'{self.quality.value()}%' if lossy else '—')
        self.amount.setEnabled(flat and self.sharpen.currentData() != 'none')
        self.suffix.setVisible(bool(self.naming.currentData()))
        stem = photo_stem(self.shot.path, self.name_suffix())
        self.example.setText(tr('範例') + ' ' + stem + self.tails()[0])       # a file name is not translated
        size = self.output_size()
        if size is None:
            set_text(self.facts, '')
        else:
            set_text(self.facts, f'{size[0]} × {size[1]} px · {size[0] * size[1] / 1e6:.1f} MP')
        self.preview_timer.start(60)

    def _preview(self):
        if self.sample is None:
            self.picture.clear()
            return
        pixels = self.sample
        if self.flattened() and self.mark.isChecked():
            try:
                pixels = finish_output(pixels, 0, self.finish.watermark(preview=True))
            except (OSError, ValueError, ImageCms.PyCMSError):
                pixels = self.sample                    # said when the export is started
        self.picture.show_photo(photo_pixmap(pixels))

    def check(self):
        folder = Path(self.folder.text()).expanduser()
        if not self.folder.text().strip() or not os.path.isdir(folder):
            QMessageBox.warning(self, tr('請檢查匯出位置'), tr('請選擇已存在的資料夾。'))
            return
        ticked = self.panel.ticked()
        if ticked:
            versions = self._check_versions(folder, ticked)
            if versions is None:
                return
            self.versions, self.formats = versions, Formats()
            self.workers = stored_value(self.settings, 'export_workers', automatic_workers())
            self.settings.setValue('export_versions/role', self.role.text())
            self.panel.save_ticks()
            self.accept()
            return
        field = self.kind_field()
        flat = self.flattened()
        try:
            suffix = self.name_suffix()
            if self.batch:
                name = suffix
                safe_stem('x' + suffix)
            else:
                name = free_stem(folder, photo_stem(self.shot.path, suffix), self.tails())
            mark = self.finish.watermark() if flat and self.mark.isChecked() else None
        except (OSError, ValueError, ImageCms.PyCMSError) as error:
            QMessageBox.warning(self, tr('匯出'), tr(describe(error)))
            return
        if field == 'raw_dng':
            self.formats = Formats(raw_dng=True)
        else:
            self.formats = Formats(**{field: True}, long_edge=self.long_edge(), watermark=mark,
                                   sharpening=self.sharpening(), encoding=self.encoding(), plain_names=True,
                                   space=self.space.space(), smooth=self.smooth.isChecked())
        self.filename.setText(name)
        self.workers = stored_value(self.settings, 'export_workers', automatic_workers())
        self.panel.save_ticks()
        self.finish.save()                              # the watermark's settings (the rest is as it was read)
        for key, value in (('type', field), ('size', self.dimensions.currentData()), ('edge', self.edge.value()),
                           ('quality', self.quality.value()), ('metadata', bool(self.metadata.currentData())),
                           ('add_suffix', bool(self.naming.currentData())), ('suffix', self.suffix.text()),
                           ('sharpen', self.sharpen.currentData()), ('sharpen_amount', self.amount.currentData()),
                           ('space', self.space.space()), ('smooth', self.smooth.isChecked())):
            self.settings.setValue('export_simple/' + key, value)
        self.accept()
