"""The windows in which several photos, or one before and after its edit, are put on a sheet for social media (3.2).

What lies where is `social_layout`, the files are `social_export`; here is what the user sees and sets. Nothing about the photos is
changed: the sheet is a file of its own, and its settings are kept for the next one, not with the photos.

The photos are computed for the preview on a thread of their own, one after the other (`PictureReader`), each once. All the rest, a
wider gap, another order, pulling a photo about in its place, only draws them anew.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from concurrent.futures import CancelledError
from threading import Event, Thread

from PySide6.QtCore import QModelIndex, QObject, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetricsF, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QVBoxLayout, QWidget)
from shiboken6 import isValid

import numpy as np

from . import file_dialogs, social_export, social_layout
from .export_presets import encoding_for
from .export_versions import KINDS, RATIOS, Colour, Share, _pick, wide_enough
from .exports import Formats, Target, photo_stem, planned_tails
from .file_names import NameRule, Part, Subject, stem as safe_name
from .i18n import current_language, exec_localized, set_text, set_tooltip, tr
from .output_finish import Watermark, apply_watermark
from .social_layout import ARRANGEMENTS, FEWEST, MOST, PHOTO, SHEETS, Cell, Collage, Pair
from .widgets import label, menu_action, photo_image, thumbnail_icon

PREVIEW_SIDE = 1200                 # pixels: each photo of the preview
EDGES = 1350, 1920, 2048, 2560, 4096
LARGEST = 8192                      # pixels: the long side of a sheet
ACCENT = '#d9a35b'
STRIP_STYLE = '''
QScrollBar:horizontal { height: 6px; background: transparent; }
QScrollBar::handle:horizontal { background: #52545a; min-width: 24px; border-radius: 3px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
'''
LABELS = {'none': None, 'zh-Hant': ('修圖前', '修圖後'), 'zh-Hans': ('修图前', '修图后'), 'en': ('Before', 'After')}
LABEL_HEIGHT, LABEL_INSET = .075, .03       # shares of a photo's short side


@dataclass(frozen=True)
class Entry:
    """A photo for a sheet: what the export needs of it (`batch.BatchPhoto`), what it is called, and the size of the finished picture
    where that is known."""
    photo: object
    name: str
    size: tuple | None = None


# ---- the pictures ------------------------------------------------------------------------------------------------------------

def levels(pixels):
    """The picture as Qt draws it, and at half and a quarter of the size, reduced in linear light as an export is: a small place on
    the sheet takes a small one, and no detail flickers in it."""
    made = [photo_image(pixels).convertToFormat(QImage.Format.Format_RGB32)]
    for _ in range(2):
        height, width = pixels.shape[:2]
        if min(height, width) < 32:
            break
        pixels = social_layout.resized(pixels, (width + 1) // 2, (height + 1) // 2)
        made.append(photo_image(pixels).convertToFormat(QImage.Format.Format_RGB32))
    return made


class PictureReader(QObject):
    """Computes the photos of a window, one after the other, on a daemon thread. A photo that cannot be computed arrives as its error."""
    arrived = Signal(int, object, object)       # number; (pixels, `levels`) or None; '' or what is to be said of it

    def __init__(self, tasks, parent=None):
        """`tasks`: a function for each photo, which gives (pixels, whether all of the edit is in them)."""
        super().__init__(parent)
        self.tasks, self.stopped = tuple(tasks), Event()

    def start(self):
        Thread(target=self._run, name='sheet-preview', daemon=True).start()

    def _run(self):
        for number, task in enumerate(self.tasks):
            if self.stopped.is_set():
                return
            try:
                pixels, whole = task()
                found = (pixels, levels(pixels)), '' if whole else '部分編輯沒有顯示在預覽中，匯出時會套用。'
            except Exception as error:          # (whatever a file does to a decoder: said in its place, the others go on)
                found = None, str(error) or type(error).__name__
            try:
                if self.stopped.is_set() or not isValid(self):
                    return
                self.arrived.emit(number, *found)
            except RuntimeError:                # (the window went away in between)
                return


def label_mark(text, size):
    """The word in a corner of a photo of this (width, height): white on a dark plate, as high on every photo of that shape."""
    font = QFont()
    font.setPixelSize(40)
    font.setWeight(QFont.Weight.DemiBold)
    metrics = QFontMetricsF(font)
    high = 72
    wide = round(metrics.horizontalAdvance(text) + 52)
    image = QImage(wide, high, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 150))
    painter.drawRoundedRect(QRectF(0, 0, wide, high), 14, 14)
    painter.setPen(QColor('white'))
    painter.setFont(font)
    painter.drawText(QRectF(0, 0, wide, high), Qt.AlignmentFlag.AlignCenter, text)
    painter.end()
    rgba = np.frombuffer(image.constBits(), np.uint8).reshape(high, image.bytesPerLine() // 4, 4)[:, :wide].copy()
    share = min(LABEL_HEIGHT * wide / high, .8, .45 * size[0] / min(size))      # (never over more than half of the photo's width)
    return Watermark(rgba, width=max(.01, share), opacity=1., inset=LABEL_INSET, anchor='top-left')


class SheetView(QWidget):
    """The sheet with its photos. A click chooses a place; pulling moves the photo in it."""
    picked = Signal(int)                # the place
    pulled = Signal(int, object)        # the place, its new `Cell`

    def __init__(self, choosing):
        super().__init__()
        self.choosing = choosing
        self.setMinimumSize(300, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(choosing)
        self.size_, self.places, self.cells, self.colour = (4, 5), (), (), social_layout.WHITE
        self.pictures, self.words, self.chosen, self.held = (), (), -1, None
        self.setAccessibleName('版面預覽')

    def show_sheet(self, size, places, cells, colour, pictures, words, chosen=-1):
        """`pictures`: the `levels` for each place, None where there is none yet; `words`: what stands there instead."""
        self.size_, self.places, self.cells, self.colour = size, tuple(places), tuple(cells), colour
        self.pictures, self.words, self.chosen = tuple(pictures), tuple(words), chosen
        self.update()

    def _area(self):
        """(left, top, scale) of the sheet in the widget."""
        room = self.width() - 8, self.height() - 8
        scale = max(1e-6, min(room[0] / self.size_[0], room[1] / self.size_[1]))
        return (self.width() - self.size_[0] * scale) / 2, (self.height() - self.size_[1] * scale) / 2, scale

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        left, top, scale = self._area()
        on_screen = lambda box: QRectF(left + box[0] * scale, top + box[1] * scale, box[2] * scale, box[3] * scale)
        painter.fillRect(on_screen((0, 0, *self.size_)), QColor(self.colour))
        for number, (box, cell, picture, words) in enumerate(zip(self.places, self.cells, self.pictures, self.words)):
            if picture is None:
                painter.fillRect(on_screen(box), QColor('#3a3b3e'))
                painter.setPen(QColor('#c9cacc'))
                painter.drawText(on_screen(box).adjusted(8, 8, -8, -8), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, tr(words))
                continue
            whole = picture[0].width(), picture[0].height()
            source, target = social_layout.part(whole, box, cell)
            smaller = target[2] * scale * self.devicePixelRatioF() / source[2]
            level = next((index for index in reversed(range(len(picture))) if smaller <= .5 ** index), 0)
            image = picture[level]
            across, down = image.width() / whole[0], image.height() / whole[1]
            painter.drawImage(on_screen(target), image, QRectF(source[0] * across, source[1] * down, source[2] * across, source[3] * down))
            if number == self.chosen:
                painter.setPen(QPen(QColor(ACCENT), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(on_screen(box).adjusted(1, 1, -1, -1))
        painter.end()

    def place_at(self, point):
        left, top, scale = self._area()
        x, y = (point.x() - left) / scale, (point.y() - top) / scale
        return next((number for number, (at, up, wide, high) in enumerate(self.places) if at <= x < at + wide and up <= y < up + high), -1)

    def mousePressEvent(self, event):
        number = self.place_at(event.position())
        if self.choosing and event.button() == Qt.MouseButton.LeftButton and number >= 0:
            self.held = number, event.position(), self.cells[number]
            self.picked.emit(number)

    def mouseMoveEvent(self, event):
        if self.held is None or not event.buttons() & Qt.MouseButton.LeftButton:
            over = self.place_at(event.position()) if self.choosing else -1
            loose = over >= 0 and self.pictures[over] is not None and self.cells[over].fill
            self.setCursor(Qt.CursorShape.OpenHandCursor if loose else Qt.CursorShape.ArrowCursor)
            return
        number, start, cell = self.held
        picture = self.pictures[number] if number < len(self.pictures) else None
        if picture is not None and cell.fill:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            by = (event.position() - start) / self._area()[2]
            self.pulled.emit(number, social_layout.moved(cell, (picture[0].width(), picture[0].height()), self.places[number], (by.x(), by.y())))

    def mouseReleaseEvent(self, _event):
        self.held = None
        if self.choosing:
            self.unsetCursor()


# ---- the windows -------------------------------------------------------------------------------------------------------------

class SheetWindow(QDialog):
    """What both windows have: the sheet on the left, on the right the paper, the file, and what the window adds in `_above`.
    `target`, `long_edge` and `layout_()` are the result after it was accepted."""
    TITLE, KEY, SUFFIX = '', '', ''
    RATIOS = tuple(SHEETS)

    def __init__(self, parent, entries, folder, settings):
        super().__init__(parent)
        self.entries, self.settings, self.target = tuple(entries), settings, None
        self.kept = self._kept()
        self.setWindowTitle(self.TITLE)
        self.resize(1000, 650)
        self.setMinimumSize(820, 500)
        shell = QHBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.left = QVBoxLayout()
        self.left.setContentsMargins(18, 16, 12, 12)
        self.sheet = SheetView(self.KEY == 'collage')
        self.left.addWidget(self.sheet, 1)
        self.facts = label('', 'Meta')
        self.note = label('', 'Meta', True)
        self.left.addWidget(self.facts)
        self.left.addWidget(self.note)
        shell.addLayout(self.left, 1)
        side = QWidget()
        side.setObjectName('ExportSide')
        self.side = side
        column = QVBoxLayout(side)
        column.setContentsMargins(14, 14, 10, 12)
        head = QHBoxLayout()
        head.addWidget(label(self.TITLE, 'Heading'), 1)
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        self.go = QPushButton('匯出')
        self.go.setObjectName('Primary')
        self.go.setDefault(True)
        self.go.clicked.connect(self.check)
        head.addWidget(cancel)
        head.addWidget(self.go)
        column.addLayout(head)
        self.scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.form = QFormLayout(body)
        self.form.setContentsMargins(0, 6, 8, 6)
        self.form.setVerticalSpacing(9)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        scroll.setWidget(body)
        column.addWidget(scroll, 1)
        shell.addWidget(side)

        self._above()
        self.ratio = _pick(((RATIOS[ratio] if ratio != PHOTO else '不補邊', ratio) for ratio in self.RATIOS), self.kept.get('ratio'))
        self._row('版面比例', self.ratio)
        self.gap = Share('間距', self._share('gap', .015), 10)
        self._row('間距', self.gap)
        self.margin = Share('外框', self._share('margin', self.MARGIN), 15)
        self._row('外框', self.margin)
        self.paper = Colour('底色', social_layout.colour_name(self.kept.get('colour')))
        self._row('底色', self.paper)
        self.form.addRow(self._line())
        self._between()
        kinds = [(title, kind) for kind, title in KINDS.items() if kind != 'raw_dng']
        self.kind = _pick(kinds, self.kept.get('kind'))
        self._row('檔案類型', self.kind)
        edge = self.kept.get('edge')
        edge = min(LARGEST, max(200, edge)) if isinstance(edge, int) and not isinstance(edge, bool) else 2048
        self.dimensions = _pick((*((f'長邊 {known} px', known) for known in EDGES), ('自訂…', -1)), edge if edge in EDGES else -1)
        self.edge = QSpinBox()
        self.edge.setRange(200, LARGEST)
        self.edge.setSingleStep(100)
        self.edge.setSuffix(' px')
        self.edge.setValue(edge)
        self._row('尺寸', self.dimensions, self.edge)
        quality = self.kept.get('quality')
        self.quality = QSlider(Qt.Orientation.Horizontal)
        self.quality.setRange(10, 100)
        self.quality.setValue(quality if isinstance(quality, int) else 90)
        self.quality_value = label('', 'Muted')
        self.quality_value.setMinimumWidth(42)
        self.quality_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.quality_label = self._row('品質', self.quality, self.quality_value)
        self.name = QLineEdit(photo_stem(self.entries[0].name, self.SUFFIX))
        self.name.setMaxLength(120)
        self._row('檔名', self.name)
        self.folder = QLineEdit(str(folder))
        choose = QPushButton('選擇…')
        choose.clicked.connect(self._choose_folder)
        self._row('資料夾', self.folder, choose)

        self.found = {}                 # number of the picture -> (pixels, levels); or None, when it cannot be had
        self.said = {}                  # number -> what is to be said of it
        for control in (self.ratio, self.kind, self.dimensions):
            control.currentIndexChanged.connect(self._sync)
        for control in (self.gap, self.margin, self.paper):
            control.changed.connect(self._sync)
        self.edge.valueChanged.connect(self._sync)
        self.quality.valueChanged.connect(self._sync)
        self.name.textChanged.connect(self._sync)
        self.reader = PictureReader(self._tasks(), self)
        self.reader.arrived.connect(self._arrived)
        self._sync()
        self.reader.start()

    def showEvent(self, event):
        wide_enough(self.side, self.scroll, 400)
        super().showEvent(event)

    # ---- for each window ----
    MARGIN = 0.

    def _above(self):
        pass

    def _between(self):
        pass

    def _tasks(self):
        raise NotImplementedError

    def layout_(self):
        raise NotImplementedError

    def _show(self):
        raise NotImplementedError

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

    def _kept(self):
        """The settings of the last sheet; whatever is in the preferences, a dict comes of it."""
        try:
            kept = json.loads(self.settings.value('social/' + self.KEY, '{}', type=str))
        except (TypeError, ValueError, RecursionError):
            kept = {}
        return kept if isinstance(kept, dict) else {}

    def _share(self, name, usual):
        return social_layout._share(self.kept.get(name), usual)

    def _choose_folder(self):
        selection = file_dialogs.getExistingDirectory(self, tr('選擇輸出資料夾'), self.folder.text())
        if selection:
            self.folder.setText(selection)

    def words_for(self, number):
        """What stands where a picture is missing."""
        return '' if number in self.found and self.found[number] is not None else self.said.get(number) or '計算中…'

    def _arrived(self, number, found, said):
        self.found[number], self.said[number] = found, said
        self._sync()

    def _sync(self, *_):
        lossy = self.kind.currentData() in ('jpeg', 'webp')
        self.quality.setEnabled(lossy)
        self.quality_label.setEnabled(lossy)
        self.quality_value.setText(f'{self.quality.value()}%' if lossy else '—')
        self.edge.setVisible(self.dimensions.currentData() == -1)
        self.go.setEnabled(bool(self.name.text().strip()))
        size = self._show()
        self.facts.setText(f'{size[0]} × {size[1]} px · {size[0] * size[1] / 1e6:.1f} MP')
        said = [text for number, text in sorted(self.said.items()) if text and self.found.get(number) is not None]
        set_text(self.note, said[0] if said else '')
        self.note.setVisible(bool(said))

    @property
    def long_edge(self):
        chosen = self.dimensions.currentData()
        return self.edge.value() if chosen == -1 else chosen

    # ---- the result ----
    def formats(self):
        return Formats(**{self.kind.currentData(): True}, encoding=encoding_for(self.quality.value(), False), plain_names=True)

    def _to_keep(self):
        return {'ratio': self.ratio.currentData(), 'gap': self.gap.share(), 'margin': self.margin.share(), 'colour': self.paper.name(),
                'kind': self.kind.currentData(), 'edge': self.long_edge, 'quality': self.quality.value()}

    def check(self):
        from .export_simple import free_stem
        folder = Path(self.folder.text().strip()).expanduser()
        if not self.folder.text().strip() or not os.path.isdir(folder):
            QMessageBox.warning(self, tr('請檢查匯出位置'), tr('請選擇已存在的資料夾。'))
            return
        formats = self.formats()
        name = safe_name(NameRule((Part('text', self.name.text().strip()),)), Subject(self.SUFFIX.strip('_')))
        try:
            name = free_stem(folder, name, planned_tails(formats))
        except OSError as error:
            QMessageBox.warning(self, tr('請檢查匯出位置'), str(error))
            return
        self.target = Target(folder, name, formats)
        self.settings.setValue('social/' + self.KEY, json.dumps({**self.kept, **self._to_keep()}, ensure_ascii=False))
        self.accept()

    def done(self, result):
        self.reader.stopped.set()       # (the photo that is being computed ends; the next one does not begin)
        super().done(result)


class CollageWindow(SheetWindow):
    TITLE, KEY, SUFFIX, MARGIN = '拼圖', 'collage', '_collage', .02

    def __init__(self, parent, entries, folder, settings):
        self.cells = [Cell() for _ in entries]          # of each photo: they go with it to another place
        self.chosen = 0                                 # a place
        super().__init__(parent, entries, folder, settings)

    def _above(self):
        count = len(self.entries)
        self.strip = QListWidget()
        self.strip.setFlow(QListView.Flow.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.strip.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.strip.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.strip.setIconSize(QSize(64, 48))
        self.strip.setFixedHeight(74)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.strip.setAccessibleName('照片順序')
        set_tooltip(self.strip, '拖曳可調整順序')
        self.strip.setStyleSheet(STRIP_STYLE)
        for number, entry in enumerate(self.entries):
            blank = QPixmap(64, 48)
            blank.fill(QColor('#3a3b3e'))
            item = QListWidgetItem(QIcon(blank), '')
            item.setSizeHint(QSize(86, 58))
            item.setToolTip(entry.name)
            item.setData(Qt.ItemDataRole.UserRole, number)
            self.strip.addItem(item)
        self.strip.setCurrentRow(self.chosen)
        self.left.addWidget(self.strip)
        kept = self.kept.get('rows')
        kept = tuple(kept) if isinstance(kept, list) else None
        self.rows = QComboBox()
        self.rows.setIconSize(QSize(26, 26))
        for rows in ARRANGEMENTS[count]:
            self.rows.addItem(self._drawn(rows), ' + '.join(map(str, rows)), rows)
        self.rows.setCurrentIndex(max(0, ARRANGEMENTS[count].index(kept) if kept in ARRANGEMENTS[count] else 0))
        self._row('排列', self.rows)

    def _drawn(self, rows):
        """The arrangement as a small picture."""
        picture = QPixmap(52, 52)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        for box in social_layout.boxes(Collage(rows, (Cell(),) * sum(rows), '1:1', .08, .04), 52, 52):
            painter.fillRect(*box, QColor('#c9cacc'))
        painter.end()
        return QIcon(picture)

    def _between(self):
        self.which = label('', 'Muted')
        self.which.setMinimumWidth(10)
        self.which.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._row('選取的照片', self.which)
        self.fill = _pick((('填滿格子（裁切）', True), ('完整放入', False)), True)
        self.centre = QPushButton('置中')
        self.centre.setAutoDefault(False)
        set_tooltip(self.centre, '把裁切的位置放回照片中央')
        self._row('放法', self.fill, self.centre)
        self.earlier, self.later = QPushButton('往前移'), QPushButton('往後移')
        for button in (self.earlier, self.later):
            button.setAutoDefault(False)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.earlier, 1)
        row.addWidget(self.later, 1)
        self.form.addRow(label('順序'), row)
        self.form.addRow(label('', 'Meta'), label('在畫面上拖曳照片，可調整裁切的位置。', 'Meta', True))
        self.form.addRow(self._line())
        self.rows.currentIndexChanged.connect(self._sync)
        self.fill.currentIndexChanged.connect(self._filled)
        self.centre.clicked.connect(lambda: self._put(self.chosen, Cell(self.fill.currentData())))
        self.earlier.clicked.connect(lambda: self._shift(-1))
        self.later.clicked.connect(lambda: self._shift(1))
        self.sheet.picked.connect(self.choose)
        self.sheet.pulled.connect(self._put)
        self.strip.currentRowChanged.connect(self.choose)
        self.strip.model().rowsMoved.connect(self._reordered)
        self.strip.model().rowsInserted.connect(self._reordered)        # (how Qt puts down what it could not move)

    def _tasks(self):
        window = self.parent()
        return [lambda photo=entry.photo: social_export.shown(window._with_checked_match(photo), PREVIEW_SIDE) for entry in self.entries]

    # ---- the photos and their places ----
    @property
    def order(self):
        """The number of the photo in each place, as they lie in the strip."""
        return [self.strip.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.strip.count())]

    def choose(self, place):
        if 0 <= place < len(self.order):
            self.chosen = place
            if self.strip.currentRow() != place:
                self.strip.setCurrentRow(place)
            self._sync()

    def _put(self, place, cell):
        self.cells[self.order[place]] = cell
        self._sync()

    def _filled(self, *_):
        kept = self.cells[self.order[self.chosen]]
        if kept.fill != self.fill.currentData():
            self._put(self.chosen, Cell(self.fill.currentData(), kept.x, kept.y))

    def _shift(self, step):
        """The chosen photo changes places with the one before or behind it."""
        end = self.chosen + step
        if 0 <= end < len(self.entries):
            nowhere = QModelIndex()
            self.strip.model().moveRow(nowhere, self.chosen, nowhere, end + (step > 0))

    def _reordered(self, *_):
        self.chosen = max(0, self.strip.currentRow())
        self._sync()

    def _arrived(self, number, found, said):
        if found is not None:
            for row in range(self.strip.count()):
                if self.strip.item(row).data(Qt.ItemDataRole.UserRole) == number:
                    self.strip.item(row).setIcon(thumbnail_icon(found[0], 128))
        super()._arrived(number, found, said)

    # ---- what it comes to ----
    def layout_(self):
        """(the numbers of the photos in their order, the `Collage`)"""
        return tuple(self.order), Collage(self.rows.currentData(), tuple(self.cells[number] for number in self.order), self.ratio.currentData(),
                                          self.gap.share(), self.margin.share(), self.paper.name())

    def _show(self):
        if len(self.order) != len(self.entries):        # (between the taking out and the putting in of a photo that is dragged)
            return social_layout.sheet_size(self.ratio.currentData(), self.long_edge)
        order, layout = self.layout_()
        size = social_layout.sheet_size(layout.ratio, self.long_edge)
        found = [self.found.get(number) for number in order]
        self.sheet.show_sheet(size, social_layout.boxes(layout, *size), layout.cells, layout.colour, [one and one[1] for one in found],
                              [self.words_for(number) for number in order], self.chosen)
        cell = layout.cells[self.chosen]
        name = self.entries[order[self.chosen]].name
        self.which.setText(f'{self.chosen + 1}. {name}')
        self.which.setToolTip(name)
        self.fill.setCurrentIndex(self.fill.findData(cell.fill))
        self.centre.setEnabled(cell.fill and (cell.x, cell.y) != (.5, .5))
        self.earlier.setEnabled(self.chosen > 0)
        self.later.setEnabled(self.chosen < len(order) - 1)
        return size

    def _to_keep(self):
        return {**super()._to_keep(), 'rows': self.rows.currentData()}


class PairWindow(SheetWindow):
    TITLE, KEY, SUFFIX = '修圖前後對照', 'pair', '_before-after'
    RATIOS = PHOTO, *SHEETS

    def _above(self):
        wide, high = self.entries[0].size
        self.beside = _pick((('左右並排', True), ('上下排列', False)), wide <= high)
        self._row('排列', self.beside)
        self.beside.currentIndexChanged.connect(lambda: self._sync())
        self.drawn = {}                                 # (number, language) -> the levels with the label on them

    def _between(self):
        marks = self.kept.get('labels')
        self.labels = _pick((('不標示', 'none'), ('修圖前／修圖後', 'zh-Hant'), ('修图前／修图后', 'zh-Hans'), ('Before / After', 'en')),
                            marks if marks in LABELS else current_language())
        self._row('文字標示', self.labels)
        self.labels.currentIndexChanged.connect(lambda: self._sync())
        self.form.addRow(self._line())

    def _tasks(self):
        window, photo = self.parent(), self.entries[0].photo
        return [lambda: social_export.shown(social_export.without_edit(photo), PREVIEW_SIDE),
                lambda: social_export.shown(window._with_checked_match(photo), PREVIEW_SIDE)]

    def layout_(self):
        return Pair(self.beside.currentData(), self.ratio.currentData(), self.gap.share(), self.margin.share(), self.paper.name())

    def marks(self):
        words = LABELS[self.labels.currentData()]
        return (None, None) if words is None else tuple(label_mark(word, self.entries[0].size) for word in words)

    def _picture(self, number, marks):
        """The levels of a picture with its label. They are made again only for another label."""
        if self.found.get(number) is None:
            return None
        key = number, self.labels.currentData()
        if marks[number] is None:
            return self.found[number][1]
        if key not in self.drawn:
            self.drawn = {known: made for known, made in self.drawn.items() if known[0] != number}
            self.drawn[key] = levels(apply_watermark(self.found[number][0], marks[number]))
        return self.drawn[key]

    def _show(self):
        layout, marks = self.layout_(), self.marks()
        size, places = social_layout.pair_plan(*self.entries[0].size, layout, self.long_edge)
        # (the preview shows them whole: it may be a pixel off the shape of the finished photo)
        self.sheet.show_sheet(size, places, (Cell(), Cell()), layout.colour, [self._picture(number, marks) for number in range(2)],
                              [self.words_for(number) for number in range(2)])
        return size

    def _to_keep(self):
        return {**super()._to_keep(), 'labels': self.labels.currentData()}


# ---- the main window ---------------------------------------------------------------------------------------------------------

class SocialSheets:
    """For `MainWindow`: the two commands, and the export they begin."""

    def _build_social_menu(self, menu):
        self.collage_action = menu_action(menu, '拼圖…', self._make_collage)
        self.pair_action = menu_action(menu, '修圖前後對照…', self._make_pair)
        return self.collage_action, self.pair_action

    def _sync_social_menu(self, selected, idle):
        idle = idle and not self.matching
        fits = FEWEST <= len(selected) <= MOST
        self.collage_action.setEnabled(idle and fits)
        set_text(self.collage_action, '拼圖…' if fits else '拼圖…（先選取 2～9 張照片）')
        self.pair_action.setEnabled(idle and self.current is not None and self.current.photo is not None)

    def _sheet_entries(self, shots):
        """The photos as they are now. Nothing of a file is read here but the settings of a photo that was not opened yet."""
        from .export_simple import exported_size
        self._let_go()
        self._commit_crop()
        self._finish_drag_edit()
        for shot in shots:
            self._read_external_settings(shot)
        return tuple(Entry(self._snapshot(shot, checked=False), shot.title, exported_size(shot) if shot.photo is not None else None)
                     for shot in shots)

    def _sheet_may_begin(self):
        return self.batch_job is None and self.export_job is None and not self.matching

    def _make_collage(self):
        shots = self._selected_photos()
        if not FEWEST <= len(shots) <= MOST or not self._sheet_may_begin():
            return
        entries = self._sheet_entries(shots)
        dialog = self._ask_sheet(CollageWindow, entries, shots[0])
        if dialog is not None:
            order, layout = dialog.layout_()
            photos, long_edge = [entries[number].photo for number in order], dialog.long_edge
            self._write_sheet(dialog.target, lambda target, report: social_export.collage(
                [self._with_checked_match(photo) for photo in photos], layout, long_edge, target, report))

    def _make_pair(self):
        shot = self.current
        if shot is None or shot.photo is None or not self._sheet_may_begin():
            return
        entry, = self._sheet_entries((shot,))
        dialog = self._ask_sheet(PairWindow, (entry,), shot)
        if dialog is not None:
            layout, long_edge, marks = dialog.layout_(), dialog.long_edge, dialog.marks()
            self._write_sheet(dialog.target, lambda target, report: social_export.before_after(
                self._with_checked_match(entry.photo), layout, long_edge, target, report, marks=marks))

    def _ask_sheet(self, window, entries, shot):
        from .desktop import usable_folder
        folder = usable_folder(self.settings.value('output_folder') or str(shot.file.parent), Path.home())
        dialog = window(self, entries, folder, self.settings)
        if exec_localized(dialog) != QDialog.DialogCode.Accepted:
            return None
        self.settings.setValue('output_folder', str(dialog.target.destination))
        return dialog

    def _write_sheet(self, target, make):
        """`make(target, report)` writes the files, on a worker, and can be stopped as an export can (`closing`, 停止匯出)."""
        abort = Event()

        def work(report):
            def checked(message):
                if abort.is_set():
                    raise CancelledError('已停止匯出')
                report(message)
            return make(target, checked)

        def completed(paths, error):
            self.export_job = self.lens_export_abort = None
            self.lens_export_stop.hide()
            self._sync()
            if error and abort.is_set():
                self._message('已停止匯出')
                return
            if error:
                self._alert('匯出失敗', error)
                return
            self._message(f'已匯出 {len(paths)} 個檔案')
            if self.close_waits is not None:
                return
            box = QMessageBox(QMessageBox.Icon.Information, '匯出完成', '\n'.join(path.name for path in paths), parent=self)
            reveal = box.addButton('開啟資料夾', QMessageBox.ButtonRole.ActionRole)
            done = box.addButton('完成', QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(done)
            box.setEscapeButton(done)
            exec_localized(box)
            if box.clickedButton() is reveal:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.destination)))
        self._message('正在準備輸出…')
        self.lens_export_abort = abort
        set_text(self.lens_export_stop, '停止匯出')
        self.lens_export_stop.show()
        self.export_job = self._job(work, completed)
        self._sync()
