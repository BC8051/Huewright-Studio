"""The list of versions in the export window, and the window in which one of them is changed (3.2).

Beside the settings that were always there, not in place of them: with nothing ticked the export is what it was. Ticked
versions (`export_presets.Preset`) are all written by one export, from one computed picture. The layout follows Lightroom
Classic's export presets: the list on the left with a box to tick, what is ticked summed up on the right.
"""
from dataclasses import replace
from datetime import datetime

from PIL import ImageCms
from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSlider, QSpinBox,
                               QToolButton, QVBoxLayout, QWidget)

from . import capture_info, export_presets, file_dialogs, file_names
from .export_presets import BUILT_IN
from .exports import keeps_grain
from .file_names import NameRule, Part
from .i18n import exec_localized, localize, set_text, set_tooltip, tr
from .output_dialog import OutputFinishControls
from .output_finish import finish_output
from .output_space import TITLES as SPACES, OutputSpace, smooth_box
from .social_layout import PHOTO, WHITE, Frame, colour_name, frame_plan, framed
from .widgets import label, photo_pixmap

RATIOS = {PHOTO: '照片的比例', '4:5': '4:5 直式', '1:1': '1:1 方形', '9:16': '9:16 限時動態', '3:2': '3:2 橫式'}
KINDS = {'jpeg': 'JPG', 'tiff': 'TIFF · 16-bit', 'png': 'PNG · 16-bit', 'webp': 'WebP', 'psd': 'PSD · 16-bit',
         'raw_dng': 'DNG · 保留 RAW ＋ Lightroom 描述檔'}
MEDIA = {'none': '不銳利化', 'screen': '螢幕', 'matte': '霧面相紙', 'glossy': '亮面相紙'}
PARTS = {'original': '原檔名', 'date': '拍攝日期', 'time': '拍攝時間', 'text': '固定文字', 'role': '角色', 'number': '編號', 'version': '版本名稱'}
SEPARATORS = (('底線 _', '_'), ('連字號 -', '-'), ('空格', ' '), ('不分隔', ''))
SAMPLE_DATE = datetime(2026, 12, 15, 21, 7, 56)         # for the names shown where the photo's own date is not known
NEW = '新的版本'
PANEL = 214                                             # pixels: the width of the list
# The boxes to tick look like those of the settings beside them (without a rule Qt draws them dark on dark).
LIST_STYLE = '''
QListWidget { outline: 0; }
QListWidget::indicator { width: 13px; height: 13px; border: 1px solid #6a6d71; border-radius: 3px; background: #1b1c1e; }
QListWidget::indicator:hover { border-color: #a0a3a7; }
QListWidget::indicator:checked { background: #d9a35b; border-color: #d9a35b; }
'''


def shown_name(preset):
    """The examples have a name in each language until the user gives them one."""
    first = next((one for one in BUILT_IN if one.key == preset.key), None)
    return tr(preset.name) if first is not None and first.name == preset.name else preset.name


def in_words(preset):
    """'JPG · 長邊 2048 px · 品質 90%'"""
    if not preset.known:
        return tr('這個版本是用較新的 Huewright 建立的，這裡不能匯出。')
    if not preset.flattened:
        return tr(KINDS[preset.kind])
    said = [KINDS[preset.kind], tr(f'長邊 {preset.long_edge} px') if preset.long_edge else tr('原始尺寸')]
    if preset.kind in ('jpeg', 'webp'):
        said.append(tr(f'品質 {preset.quality}%'))
    if preset.sharpen != 'none' and preset.amount:
        said.append(tr('輸出銳利化'))
    if preset.watermark is not None:
        said.append(tr('浮水印'))
    if preset.space != 'srgb':
        said.append(SPACES[preset.space])
    if preset.frame is not None and preset.frame.active:
        if preset.frame.ratio in RATIOS and preset.frame.ratio != PHOTO:
            said.append(tr(RATIOS[preset.frame.ratio]))
        if preset.frame.border:
            said.append(tr(f'邊框 {100 * preset.frame.border:g}%'))
    return ' · '.join(said)


class Stored(dict):
    """The settings of one preset's watermark, in the way `OutputFinishControls` asks for them (as QSettings)."""

    def value(self, key, default=None, type=None):
        value = self.get(key, default)
        if type is None or value is None:
            return value
        return value if isinstance(value, type) and not (type is int and isinstance(value, bool)) else default

    def setValue(self, key, value):
        self[key] = value


def watermark_of(preset, image=None, parent=None):
    """The controls that hold a preset's own watermark, and draw it. (Kept by who asks: they keep what was drawn.)"""
    controls = OutputFinishControls(Stored(preset.watermark or {}), image, parent)
    controls.hide()
    controls.mark.setChecked(preset.watermark is not None)
    return controls


def watermark_values(finish):
    """The settings of the watermark in these controls, as a preset keeps them. Nothing is stored by this."""
    owner, finish.settings = finish.settings, Stored()
    try:
        finish.save()
        return {key: value for key, value in finish.settings.items() if key.startswith('watermark_')}
    finally:
        finish.settings = owner


def edit_watermark(parent, finish):
    """The watermark group of the classic window, its preview and its note, in a window of their own."""
    box = QDialog(parent)
    box.setWindowTitle('匯出浮水印')
    box.setMinimumWidth(430)
    layout = QVBoxLayout(box)
    parts = finish.mark, finish.preview, finish.note
    finish.mark.setChecked(True)
    for part in parts:
        layout.addWidget(part)
    finish.mark.show()
    finish._queue_preview()
    done = QPushButton('完成')
    done.setObjectName('Primary')
    done.clicked.connect(box.accept)
    layout.addWidget(done, 0, Qt.AlignmentFlag.AlignRight)
    exec_localized(box)
    for part in parts:                              # back to their owner before the window goes
        part.setParent(finish)


def _pick(entries, chosen=None):
    """A list to choose from that gives way: its longest entry does not widen the window (English is longer)."""
    control = QComboBox()
    control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    control.setMinimumContentsLength(5)
    for title, value in entries:
        control.addItem(title, value)
    control.setCurrentIndex(max(0, control.findData(chosen)))
    return control


class Share(QWidget):
    """A slider for a share of the picture, with its number: 0 to 25 %, in halves."""
    changed = Signal()

    def __init__(self, title, share, most=25):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 2 * most)
        self.slider.setValue(round(200 * share))
        self.slider.setAccessibleName(title)
        self.first = self.slider.value(), share         # (a stored share between two steps stays while the slider does)
        self.number = label('', 'Muted')
        self.number.setMinimumWidth(42)
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.slider, 1)
        row.addWidget(self.number)
        self.slider.valueChanged.connect(self._moved)
        self._moved()

    def _moved(self, *_):
        self.number.setText(f'{100 * self.share():.3g}%')
        self.changed.emit()

    def share(self):
        return self.first[1] if self.slider.value() == self.first[0] else self.slider.value() / 200


class Colour(QWidget):
    """White, black, or a colour of the user's own, for the paper round a photo."""
    changed = Signal()

    def __init__(self, title, name):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.own = name if name not in (WHITE, '#000000') else '#e8e1d5'
        self.picker = _pick((('純白', WHITE), ('純黑', '#000000'), ('自訂…', '')), name if name in (WHITE, '#000000') else '')
        self.picker.setAccessibleName(title)
        self.swatch = QPushButton()
        self.swatch.setAccessibleName('選擇顏色')
        self.swatch.setFixedSize(34, 28)
        self.swatch.setAutoDefault(False)
        self.swatch.clicked.connect(self._ask)
        row.addWidget(self.picker, 1)
        row.addWidget(self.swatch)
        self.picker.activated.connect(lambda _: self._ask() if not self.picker.currentData() else None)
        self.picker.currentIndexChanged.connect(self._sync)
        self._sync()

    def name(self):
        return self.picker.currentData() or self.own

    def _ask(self):
        chosen = QColorDialog.getColor(QColor(self.name()), self, tr('底色'))
        if chosen.isValid():
            self.own = chosen.name()
            self.picker.setCurrentIndex(self.picker.count() - 1)
            self._sync()

    def _sync(self, *_):
        shown = QPixmap(18, 18)
        shown.fill(QColor(self.name()))
        self.swatch.setIcon(QIcon(shown))
        self.changed.emit()


def wide_enough(side, scroll, least):
    """The settings beside a picture are `least` pixels wide, or as wide as their longest row in the language and the letters
    there are: these rows cannot be scrolled sideways, and were cut on a computer with wider ones."""
    margins, bar = side.layout().contentsMargins(), scroll.verticalScrollBar().sizeHint().width()
    rows = scroll.widget().minimumSizeHint().width() + bar + 2 * scroll.frameWidth() + margins.left() + margins.right()
    side.setFixedWidth(max(least, rows, side.layout().minimumSize().width()))


# ---- the name of a file ------------------------------------------------------------------------------------------------------

class _PartRow(QWidget):
    """One part of the name: what it is, what belongs to it, and the buttons to move it and take it away."""
    changed = Signal()
    moved = Signal(int)
    gone = Signal()

    def __init__(self, part):
        super().__init__()
        self.part = part
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.kind = _pick(((title, kind) for kind, title in PARTS.items()), part.kind)
        if part.kind not in PARTS:              # (of a later version: kept as it is)
            self.kind.insertItem(0, part.kind, part.kind)
            self.kind.setCurrentIndex(0)
        self.kind.setMinimumWidth(122)
        row.addWidget(self.kind)
        self.dates = self._forms(part, 'date', (('YYYYMMDD', '%Y%m%d'), ('YYYY-MM-DD', '%Y-%m-%d'), ('YYMMDD', '%y%m%d'), ('YYYY-MM', '%Y-%m'), ('MMDD', '%m%d')))
        self.times = self._forms(part, 'time', (('HHMMSS', '%H%M%S'), ('HHMM', '%H%M'), ('HH-MM-SS', '%H-%M-%S'), ('HHMMSSFFF', '%H%M%S250')))
        self.text = QLineEdit(part.text)
        self.text.setMaxLength(60)
        self.start = QSpinBox()
        self.start.setRange(0, 999999)
        self.start.setValue(part.start)
        self.start.setMinimumHeight(28)
        self.start.setAccessibleName('編號從幾號開始')
        self.digits = _pick(((f'{1:0{count}}', count) for count in range(1, 7)), min(6, part.digits))
        self.digits.setAccessibleName('編號的位數')
        self.digits.setMinimumContentsLength(4)
        for control in (self.dates, self.times, self.text, self.start, self.digits):
            row.addWidget(control, 1)
        row.addStretch(0)
        for sign, name, act in (('▴', '上移', lambda: self.moved.emit(-1)), ('▾', '下移', lambda: self.moved.emit(1)), ('×', '移除', self.gone.emit)):
            small = QToolButton()
            small.setText(sign)
            small.setAccessibleName(name)
            set_tooltip(small, name)
            small.setAutoRaise(True)
            small.clicked.connect(act)
            row.addWidget(small)
        self.kind.currentIndexChanged.connect(self._sync)
        for control in (self.dates, self.times, self.digits):
            control.currentIndexChanged.connect(lambda _=0: self.changed.emit())
        self.text.textChanged.connect(lambda _='': self.changed.emit())
        self.start.valueChanged.connect(lambda _=0: self.changed.emit())
        self._sync()

    @staticmethod
    def _forms(part, kind, known):
        entries = [(SAMPLE_DATE.strftime(shown), form) for form, shown in known]
        if part.kind == kind and part.form and part.form not in dict(known):
            entries.append((part.form, part.form))      # (one that is not offered here stays as it is)
        return _pick(entries, part.form or known[0][0])

    def _sync(self, *_):
        kind = self.kind.currentData()
        for control, kinds in ((self.dates, 'date'), (self.times, 'time'), (self.text, ('text', 'role')), (self.start, 'number'), (self.digits, 'number')):
            control.setVisible(kind == kinds or kind in kinds and isinstance(kinds, tuple))
        self.text.setPlaceholderText(tr('沒有輸入時用的文字') if kind == 'role' else '')
        self.changed.emit()

    def result(self):
        kind = self.kind.currentData()
        if kind not in PARTS:
            return self.part
        form = {'date': self.dates, 'time': self.times}.get(kind)
        return Part(kind, self.text.text() if kind in ('text', 'role') else '', form.currentData() if form is not None else '',
                    self.start.value() if kind == 'number' else 1, self.digits.currentData() if kind == 'number' else 3,
                    self.part.more if kind == self.part.kind else {})


class RuleEditor(QWidget):
    """How the files are called: as the photo (None), or by a rule put together from parts."""
    changed = Signal()

    def __init__(self, rule):
        super().__init__()
        self.first = rule or NameRule((Part('original'), Part('text', 'web')), undated=tr(file_names.NO_DATE))
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        self.way = _pick((('原檔名', False), ('自訂…', True)), rule is not None)
        self.own = QWidget()                            # (`way` is placed by the window, beside its title)
        inner = QVBoxLayout(self.own)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(5)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        inner.addLayout(self.rows)
        foot = QHBoxLayout()
        self.more = QPushButton('＋ 加入項目')
        self.more.setObjectName('Quiet')
        self.more.clicked.connect(lambda: self._add(Part('number')))
        foot.addWidget(self.more)
        foot.addStretch(1)
        foot.addWidget(label('分隔', 'Muted'))
        entries = SEPARATORS if self.first.separator in dict(map(reversed, SEPARATORS)) else (*SEPARATORS, (self.first.separator,) * 2)
        self.separator = _pick(entries, self.first.separator)
        self.separator.setMinimumContentsLength(9)
        foot.addWidget(self.separator)
        inner.addLayout(foot)
        self.dateless = QWidget()
        undated = QHBoxLayout(self.dateless)
        undated.setContentsMargins(0, 0, 0, 0)
        undated.addWidget(label('沒有拍攝日期時', 'Muted'))
        self.undated_by = _pick((('用檔案的日期', True), ('寫這段文字', False)), self.first.use_changed)
        undated.addWidget(self.undated_by, 1)
        self.undated = QLineEdit(self.first.undated)
        self.undated.setMaxLength(30)
        undated.addWidget(self.undated, 1)
        inner.addWidget(self.dateless)
        box.addWidget(self.own)
        for part in self.first.parts:
            self._add(part)
        self.way.currentIndexChanged.connect(self._sync)
        self.separator.currentIndexChanged.connect(self._sync)
        self.undated_by.currentIndexChanged.connect(self._sync)
        self.undated.textChanged.connect(self._sync)
        self._sync()

    def _all(self):
        return [self.rows.itemAt(index).widget() for index in range(self.rows.count())]

    def _add(self, part):
        row = _PartRow(part)
        row.changed.connect(self._sync)
        row.moved.connect(lambda step: self._move(row, step))
        row.gone.connect(lambda: self._drop(row))
        self.rows.addWidget(row)
        localize(row)
        self._sync()

    def _move(self, row, step):
        at = self.rows.indexOf(row) + step
        if 0 <= at < self.rows.count():
            self.rows.removeWidget(row)
            self.rows.insertWidget(at, row)
            self._sync()

    def _drop(self, row):
        if self.rows.count() > 1:
            self.rows.removeWidget(row)
            row.hide()
            row.deleteLater()
            self._sync()

    def _sync(self, *_):
        self.own.setVisible(bool(self.way.currentData()))
        self.more.setEnabled(self.rows.count() < 8)
        rule = self.rule() or self.first
        self.dateless.setVisible(any(part.kind in ('date', 'time') for part in rule.parts))
        self.undated.setVisible(not self.undated_by.currentData())
        self.changed.emit()

    def rule(self):
        if not self.way.currentData():
            return None
        return replace(self.first, parts=tuple(row.result() for row in self._all()), separator=self.separator.currentData(),
                       undated=self.undated.text().strip() or file_names.NO_DATE, use_changed=bool(self.undated_by.currentData()))


# ---- one version ----------------------------------------------------------------------------------------------------------------

class Photo:
    """What the windows show of the photo the export was begun on: its path, its frame as an export cuts it (at most as large as the
    preview) and the size of the finished picture, either None where it is not known; whether a copy of its RAW can be made."""

    def __init__(self, path, sample=None, size=None, keeps_raw=False):
        self.path, self.sample, self.size, self.keeps_raw = path, sample, size, keeps_raw
        found = capture_info.remembered(path)
        self.taken = found.taken if found is not None else SAMPLE_DATE


class VersionEditor(QDialog):
    """Everything one version is, with the photo as it will look. `preset` is the result after it was accepted."""

    def __init__(self, parent, preset, photo, folder, role=''):
        from .export_simple import AMOUNTS, SIZES, _Picture
        super().__init__(parent)
        self.preset, self.photo, self.main, self.role = preset, photo, folder, role
        self.setWindowTitle('版本設定')
        self.resize(980, 640)
        self.setMinimumSize(820, 500)
        shell = QHBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        left = QVBoxLayout()
        left.setContentsMargins(18, 16, 12, 12)
        self.picture = _Picture()
        self.picture.setMinimumSize(240, 200)
        left.addWidget(self.picture, 1)
        self.facts = label('', 'Meta')
        left.addWidget(self.facts)
        self.example = label('', 'Meta', True)
        self.example.setContentsMargins(0, 0, 0, 3)
        self.example.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        left.addWidget(self.example)
        shell.addLayout(left, 1)
        side = QWidget()
        side.setObjectName('ExportSide')
        self.side = side
        column = QVBoxLayout(side)
        column.setContentsMargins(14, 14, 10, 12)
        head = QHBoxLayout()
        head.addWidget(label('版本設定', 'Heading'), 1)
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        self.done_button = QPushButton('儲存')
        self.done_button.setObjectName('Primary')
        self.done_button.setDefault(True)
        self.done_button.clicked.connect(self.check)
        head.addWidget(cancel)
        head.addWidget(self.done_button)
        column.addLayout(head)
        self.scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.form = rows = QFormLayout(body)
        rows.setContentsMargins(0, 6, 8, 6)
        rows.setVerticalSpacing(9)
        rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        scroll.setWidget(body)
        column.addWidget(scroll, 1)
        shell.addWidget(side)

        self.name = QLineEdit(shown_name(preset))
        self.name.setMaxLength(export_presets.NAME)
        rows.addRow(label('名稱'), self.name)
        self.kind = _pick(((title, kind) for kind, title in KINDS.items()), preset.kind)
        rows.addRow(label('檔案類型'), self.kind)
        known = {edge for _, edge in SIZES}
        self.dimensions = _pick(SIZES, preset.long_edge if preset.long_edge in known else -1)
        self.edge = QSpinBox()
        self.edge.setRange(200, export_presets.LONGEST_EDGE)
        self.edge.setSingleStep(100)
        self.edge.setSuffix(' px')
        self.edge.setValue(preset.long_edge or 1600)
        self.size_label = self._row('尺寸', self.dimensions, self.edge)
        self.quality = QSlider(Qt.Orientation.Horizontal)
        self.quality.setRange(10, 100)
        self.quality.setValue(preset.quality)
        self.quality_value = label('', 'Muted')
        self.quality_value.setMinimumWidth(42)
        self.quality_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.quality_label = self._row('品質', self.quality, self.quality_value)
        self.sharpen = _pick(((title, medium) for medium, title in MEDIA.items()), preset.sharpen)
        amounts = AMOUNTS if preset.amount in dict(map(reversed, AMOUNTS)) else (*AMOUNTS, (f'{preset.amount}%', preset.amount))
        self.amount = _pick(amounts, preset.amount)
        self.sharpen_label = self._row('輸出銳利化', self.sharpen, self.amount)
        self.finish = watermark_of(preset, photo.sample, self)
        self.mark = QCheckBox('加上浮水印')
        self.mark.setChecked(preset.watermark is not None)
        self.mark_settings = QPushButton('設定…')
        self.mark_settings.setObjectName('Quiet')
        self.mark_settings.clicked.connect(self._edit_watermark)
        self._row('浮水印', self.mark, self.mark_settings)
        self.metadata = _pick((('保留拍攝與著作資料', True), ('不包含', False)), preset.metadata)
        self.metadata_label = self._row('中繼資料', self.metadata)
        self.space = OutputSpace(preset.space)
        self.space_label = self._row('色彩空間', self.space)
        self.smooth = smooth_box(preset.smooth)
        rows.addRow('', self.smooth)
        rows.addRow(self._line())
        frame = preset.frame or Frame()
        ratios = [(title, ratio) for ratio, title in RATIOS.items() if ratio != '3:2']
        if frame.ratio not in dict(map(reversed, ratios)):
            ratios.append((frame.ratio, frame.ratio))           # (of a later version: kept as it is)
        self.ratio = _pick(ratios, frame.ratio)
        self.ratio_label = self._row('版面比例', self.ratio)
        self.border = Share('邊框', frame.border)
        self.border_label = self._row('邊框', self.border)
        self.paper = Colour('底色', frame.colour)
        self.paper_label = self._row('底色', self.paper)
        rows.addRow(self._line())
        self.rule = RuleEditor(preset.rule)
        rows.addRow(label('檔名'), self.rule.way)
        rows.addRow(self.rule)                          # (its parts take the whole width: in English they need it)
        rows.addRow(self._line())
        self.where = _pick((('匯出視窗的資料夾', 'main'), ('匯出資料夾裡的子資料夾', 'inside'), ('固定的資料夾', 'fixed')), self._where(preset.folder))
        rows.addRow(label('資料夾'), self.where)
        self.folder = QLineEdit(preset.folder)
        self.choose = QPushButton('選擇…')
        self.choose.clicked.connect(self._choose_folder)
        self._row('', self.folder, self.choose)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._preview)
        for control in (self.kind, self.dimensions, self.sharpen, self.amount, self.metadata, self.where, self.ratio):
            control.currentIndexChanged.connect(self._sync)
        for control in (self.border, self.paper, self.space):
            control.changed.connect(self._sync)
        for control in (self.edge, self.quality):
            control.valueChanged.connect(self._sync)
        self.name.textChanged.connect(self._sync)
        self.folder.textChanged.connect(self._sync)
        self.mark.toggled.connect(self._mark_toggled)
        self.rule.changed.connect(self._sync)
        self._sync()

    def showEvent(self, event):
        wide_enough(self.side, self.scroll, 452)
        super().showEvent(event)

    # ---- small parts ----
    def _row(self, title, *controls):
        row = QHBoxLayout()
        row.setSpacing(6)
        for index, control in enumerate(controls):
            row.addWidget(control, 1 if index == 0 else 0)
        said = label(title)
        self.form.addRow(said, row)
        return said

    @staticmethod
    def _line():
        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet('background: #343638;')
        return divider

    def _where(self, folder):
        place, made = export_presets.place(self.main, folder)
        return 'main' if place == export_presets.place(self.main, '')[0] else 'inside' if made else 'fixed'

    def _choose_folder(self):
        selection = file_dialogs.getExistingDirectory(self, tr('選擇輸出資料夾'), self.folder.text() or str(self.main))
        if selection:
            self.folder.setText(selection)

    def _mark_toggled(self, on):
        self.finish.mark.setChecked(on)
        if on and not self._has_watermark():
            self._edit_watermark()          # (a new one has no text yet)
        self._sync()

    def _has_watermark(self):
        try:
            return self.finish.watermark(preview=True) is not None
        except (OSError, ValueError, ImageCms.PyCMSError):
            return False

    def _edit_watermark(self):
        edit_watermark(self, self.finish)
        with QSignalBlocker(self.mark):
            self.mark.setChecked(self.finish.mark.isChecked())
        self._sync()

    # ---- what it comes to ----
    def result_preset(self):
        chosen = self.dimensions.currentData()
        where = self.where.currentData()
        mark = watermark_values(self.finish) if self.mark.isChecked() else None
        folder = '' if where == 'main' else self.folder.text().strip()
        name = self.name.text().strip()
        frame = replace(self.preset.frame or Frame(), border=self.border.share(), ratio=self.ratio.currentData(),
                        colour=colour_name(self.paper.name()))
        if not frame.active and self.preset.frame is None:
            frame = None
        return replace(self.preset, frame=frame, name=self.preset.name if name == shown_name(self.preset) else name, kind=self.kind.currentData(),
                       long_edge=self.edge.value() if chosen == -1 else chosen, quality=self.quality.value(),
                       metadata=bool(self.metadata.currentData()), sharpen=self.sharpen.currentData(), amount=self.amount.currentData(),
                       watermark=mark, folder=folder, rule=self.rule.rule(),
                       space=self.space.space(), smooth=self.smooth.isChecked())

    def _sync(self, *_):
        flat = self.kind.currentData() != 'raw_dng'
        lossy = self.kind.currentData() in ('jpeg', 'webp')
        for control in (self.dimensions, self.edge, self.sharpen, self.mark, self.mark_settings, self.metadata, self.size_label,
                        self.sharpen_label, self.metadata_label, self.ratio, self.ratio_label, self.border, self.border_label,
                        self.space, self.space_label):
            control.setEnabled(flat)
        self.smooth.setEnabled(keeps_grain(self.kind.currentData(), self.quality.value()))
        paper = flat and (self.border.share() > 0 or self.ratio.currentData() != PHOTO)
        self.paper.setEnabled(paper)
        self.paper_label.setEnabled(paper)
        self.edge.setVisible(self.dimensions.currentData() == -1)
        self.quality.setEnabled(lossy)
        self.quality_label.setEnabled(lossy)
        self.quality_value.setText(f'{self.quality.value()}%' if lossy else '—')
        self.amount.setEnabled(flat and self.sharpen.currentData() != 'none')
        where = self.where.currentData()
        self.folder.setVisible(where != 'main')
        self.choose.setVisible(where == 'fixed')
        self.folder.setReadOnly(where == 'fixed')
        self.folder.setPlaceholderText(tr('例如 web') if where == 'inside' else '')
        self.done_button.setEnabled(bool(self.name.text().strip()))
        self.timer.start(60)

    def _preview(self):
        show_version(self.result_preset(), self.photo, self.main, self.role, self.finish, self.picture, self.facts, self.example)

    def check(self):
        where, folder = self.where.currentData(), self.folder.text().strip()
        if where != 'main' and (not folder or self._where(folder) != where):
            QMessageBox.warning(self, tr('版本設定'), tr('請輸入子資料夾的名稱。' if where == 'inside' else '請選擇資料夾。'))
            return
        if self.mark.isChecked() and self.kind.currentData() != 'raw_dng' and not self._has_watermark():
            QMessageBox.warning(self, tr('匯出浮水印'), tr('請先設定浮水印的文字或圖檔。'))
            return
        self.preset = self.result_preset()
        self.accept()


def show_version(preset, photo, folder, role, finish, picture, facts, example):
    """The photo as this version has it, its size in pixels and the name of its file, into the three widgets."""
    pixels = photo.sample
    if pixels is None:
        picture.clear()
    else:
        mark = None
        if preset.flattened and preset.watermark is not None:
            try:
                mark = finish.watermark(preview=True)
            except (OSError, ValueError, ImageCms.PyCMSError):
                pass                                    # said when it is saved, and when the export is started
        if preset.flattened and preset.frame is not None and preset.frame.active:
            pixels = framed(pixels, preset.frame, 0, mark)      # (the sheet grows, the photo stays: nothing is scaled, 5 ms and not 80)
        elif mark is not None:
            pixels = finish_output(pixels, 0, mark)
        picture.show_photo(photo_pixmap(pixels))
    size = output_size(preset, photo.size)
    set_text(facts, '' if size is None else f'{size[0]} × {size[1]} px · {size[0] * size[1] / 1e6:.1f} MP')
    example.setText(where_to(preset, photo, folder, role))


def output_size(preset, size):
    if size is None:
        return None
    width, height = size
    edge = preset.long_edge if preset.flattened else 0
    if preset.flattened and preset.frame is not None and preset.frame.active:
        return frame_plan(width, height, preset.frame, edge)[0]
    if edge and edge < max(width, height):
        scale = edge / max(width, height)
        width, height = max(1, round(width * scale)), max(1, round(height * scale))
    return width, height


def where_to(preset, photo, folder, role=''):
    """'web / DSCF0278_web.jpg': the file, with its folder where that is not the one of the window."""
    name = export_presets.example(replace(preset, name=shown_name(preset)), photo.path, photo.taken, role)
    place, made = export_presets.place(folder, preset.folder)
    if made:
        return f'{place.name} / {name}'
    return f'{place} / {name}' if preset.folder.strip() and place.is_absolute() and str(place) != str(folder) else name


# ---- the list -------------------------------------------------------------------------------------------------------------------

class VersionPanel(QWidget):
    """The versions with their boxes to tick. The list is stored as soon as it is changed; the ticks with the export."""
    changed = Signal()

    def __init__(self, settings, photo, folder, new_preset, parent=None):
        """`folder()`: the one of the window; `new_preset()`: a preset with what the window is set to."""
        super().__init__(parent)
        self.settings, self.photo, self.folder, self.new_preset = settings, photo, folder, new_preset
        self.presets, ticked = export_presets.load(settings)
        self.setFixedWidth(PANEL)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 16, 0, 12)
        box.setSpacing(7)
        box.addWidget(label('版本', 'Heading'))
        box.addWidget(label('勾選幾個，按一次就全部匯出。都不勾，就照右邊的設定匯出一個檔案。', 'Muted', True))
        self.list = QListWidget()
        self.list.setAccessibleName('版本')
        self.list.setStyleSheet(LIST_STYLE)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.add = QPushButton('新增')
        set_tooltip(self.add, '用右邊目前的設定建立一個版本')
        self.add.clicked.connect(self._add)
        self.edit = QPushButton('編輯…')
        self.edit.clicked.connect(self._edit)
        self.others = QPushButton('更多 ▾')
        self.others.setStyleSheet('QPushButton::menu-indicator { image: none; width: 0; }')
        self.menu = QMenu(self.others)
        self.actions_ = [self.menu.addAction(title, act) for title, act in (
            ('複製', self._copy), ('改名', self._rename), ('上移', lambda: self._shift(-1)), ('下移', lambda: self._shift(1)), ('刪除', self._delete))]
        self.menu.addSeparator()
        self.menu.addAction('加回三個範例', self._examples)
        self.others.setMenu(self.menu)
        for button in (self.add, self.edit, self.others):
            button.setObjectName('Quiet')
            button.setAutoDefault(False)
            row.addWidget(button)
        box.addLayout(row)
        self._fill(ticked)
        self.list.itemChanged.connect(self._item_changed)
        self.list.currentRowChanged.connect(self._sync)
        self.list.itemDoubleClicked.connect(lambda _: self._edit())
        self.list.model().rowsMoved.connect(self._moved)
        self._sync()

    def showEvent(self, event):
        self.setFixedWidth(max(PANEL, self.layout().minimumSize().width()))     # (its three buttons, in the language there is)
        super().showEvent(event)

    # ---- the list and what it shows ----
    def _fill(self, ticked, row=0):
        with QSignalBlocker(self.list):
            self.list.clear()
            for preset in self.presets:
                item = QListWidgetItem(shown_name(preset))
                item.setData(Qt.ItemDataRole.UserRole, preset.key)
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsEditable
                if preset.known:
                    flags |= Qt.ItemFlag.ItemIsUserCheckable
                    item.setCheckState(Qt.CheckState.Checked if preset.key in ticked else Qt.CheckState.Unchecked)
                item.setFlags(flags)
                item.setToolTip(f'{shown_name(preset)}\n{in_words(preset)}')
                self.list.addItem(item)
            self.list.setCurrentRow(min(max(0, row), len(self.presets) - 1))

    def keys(self):
        """The keys of the ticked versions."""
        return {item.data(Qt.ItemDataRole.UserRole) for item in map(self.list.item, range(self.list.count())) if item.checkState() == Qt.CheckState.Checked}

    def ticked(self):
        keys = self.keys()
        return tuple(preset for preset in self.presets if preset.known and preset.key in keys)

    def current(self):
        row = self.list.currentRow()
        return self.presets[row] if 0 <= row < len(self.presets) else None

    def save_ticks(self):
        export_presets.store_ticked(self.settings, self.keys())

    def _put(self, presets, row, ticked=None):
        ticked = self.keys() if ticked is None else ticked
        self.presets = tuple(presets)
        export_presets.store(self.settings, self.presets)
        self._fill(ticked, row)
        self._sync()

    def _sync(self, *_):
        preset, row = self.current(), self.list.currentRow()
        self.add.setEnabled(len(self.presets) < export_presets.MOST)
        self.edit.setEnabled(preset is not None and preset.known)
        copy, rename, up, down, delete = self.actions_
        copy.setEnabled(preset is not None and self.add.isEnabled())
        for action in (rename, delete):
            action.setEnabled(preset is not None)
        up.setEnabled(row > 0)
        down.setEnabled(0 <= row < len(self.presets) - 1)
        self.changed.emit()

    def _item_changed(self, item):
        """Ticked, or renamed in its place."""
        row = self.list.row(item)
        preset = self.presets[row] if row < len(self.presets) else None
        if preset is not None and item.data(Qt.ItemDataRole.UserRole) == preset.key and item.text() != shown_name(preset):
            name = ' '.join(item.text().split())[:export_presets.NAME]
            presets = list(self.presets)
            presets[row] = replace(preset, name=name) if name else preset
            self._put(presets, row)
            return
        self._sync()

    def _moved(self, *_):
        """Dragged to another place."""
        by_key = {preset.key: preset for preset in self.presets}
        self.presets = tuple(by_key[self.list.item(row).data(Qt.ItemDataRole.UserRole)] for row in range(self.list.count()))
        export_presets.store(self.settings, self.presets)
        self._sync()

    # ---- the buttons ----
    def _open(self, preset, role=''):
        editor = VersionEditor(self.window(), preset, self.photo, self.folder(), role)
        accepted = exec_localized(editor) == QDialog.DialogCode.Accepted
        editor.deleteLater()
        return editor.preset if accepted else None

    def _add(self):
        made = self._open(replace(self.new_preset(), key=export_presets.new_key(), name=tr(NEW)))
        if made is not None:
            self._put((*self.presets, made), len(self.presets), {*self.keys(), made.key})

    def _edit(self):
        preset, row = self.current(), self.list.currentRow()
        if preset is None or not preset.known:
            return
        made = self._open(preset)
        if made is not None:
            self._put((*self.presets[:row], made, *self.presets[row + 1:]), row)

    def _copy(self):
        preset, row = self.current(), self.list.currentRow()
        if preset is not None and self.add.isEnabled():
            self._put((*self.presets[:row + 1], export_presets.copy_of(preset, tr(f'{shown_name(preset)} 複本')), *self.presets[row + 1:]), row + 1)

    def _rename(self):
        if self.list.currentItem() is not None:
            self.list.editItem(self.list.currentItem())

    def _shift(self, step):
        row, presets = self.list.currentRow(), list(self.presets)
        if 0 <= row and 0 <= row + step < len(presets):
            presets.insert(row + step, presets.pop(row))
            self._put(presets, row + step)

    def _delete(self):
        preset, row = self.current(), self.list.currentRow()
        if preset is None:
            return
        box = QMessageBox(QMessageBox.Icon.Question, '刪除版本', tr(f'要刪除版本「{shown_name(preset)}」嗎？已匯出的檔案不受影響。'), parent=self.window())
        delete = box.addButton('刪除', QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay)
        box.setEscapeButton(stay)
        exec_localized(box)
        if box.clickedButton() is delete:
            self._put((*self.presets[:row], *self.presets[row + 1:]), row)

    def _examples(self):
        keys = {preset.key for preset in self.presets}
        self._put((*self.presets, *(preset for preset in BUILT_IN if preset.key not in keys)), len(self.presets))


class Summary(QScrollArea):
    """What the ticked versions come to, one under the other."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def tell(self, presets, photo, folder, role):
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(0, 0, 8, 0)
        box.setSpacing(3)
        for preset in presets:
            name = QLabel(shown_name(preset))
            name.setObjectName('Section')
            name.setWordWrap(True)
            box.addWidget(name)
            box.addWidget(label(in_words(preset), 'Muted', True))
            file = label(where_to(preset, photo, folder, role), 'Meta', True)
            box.addWidget(file)
            if preset.kind == 'raw_dng' and not photo.keeps_raw:
                box.addWidget(label(tr('這個版本只適用 RAW 照片。'), 'Notice', True))
            box.addSpacing(9)
        box.addStretch(1)
        self.setWidget(body)
