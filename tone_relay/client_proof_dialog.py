"""The two windows for the selection by the client (3.2, orders 4-11): one makes the page (`client_proof.make`), one takes what came back.

Only photos the user sees go to the client (`Groups.asked`), and what comes back is shown before anything is flagged. Flagged are the photos of the
numbers and no others; those that were not chosen stay as they are."""
import logging
from pathlib import Path
from threading import Event

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QSlider, QVBoxLayout)
import numpy as np

from . import client_proof, file_dialogs
from .client_proof import SIZES, Entry, Options, Selections
from .exports import Formats
from .i18n import LANGUAGES, exec_localized, listed, set_text, tr
from .output_finish import EncodingOptions, Watermark
from .photo_copies import number_of, path_of
from .widgets import ACCENT, label

_LOG = logging.getLogger(__name__)
FLAGGED, TITLE = '客戶選片', '客戶選片'
A_PHOTO = {'small': 142_000, 'medium': 229_000, 'large': 375_000}       # bytes in the page, measured with 200 photos (benchmarks/client32)
PLACES = (('bottom-right', '右下'), ('bottom-left', '左下'), ('bottom', '下方'), ('center', '中央'), ('top-right', '右上'), ('top-left', '左上'))


def number_tile(number):
    """The number on a dark tile, for the picture itself: who looks at the pictures without the page knows which is which. On any thread."""
    font = QFont()
    font.setPixelSize(44)
    font.setBold(True)
    metrics = QFontMetrics(font)
    width, height = metrics.horizontalAdvance(str(number)) + 34, 60
    image = QImage(width, height, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(12, 13, 14, 190))
    painter.drawRoundedRect(QRectF(0, 0, width, height), 12, 12)
    painter.setFont(font)
    painter.setPen(QColor('#ffffff'))
    painter.drawText(QRect(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, str(number))
    painter.end()
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(height, image.bytesPerLine() // 4, 4)[:, :width].copy()
    return Watermark(pixels, width=min(.5, .05 * width / height), opacity=1., inset=.015, anchor='top-left')


def size_text(size):
    return f'{size / 1e6:.0f} MB' if size >= 9.5e6 else f'{max(size, 1e5) / 1e6:.1f} MB'


# ---- making the page ------------------------------------------------------------------------------------------------------------------

class ProofDialog(QDialog):
    def __init__(self, window, count, title):
        super().__init__(window)
        self.window_, self.count = window, count
        get, on = window.settings.value, lambda name, usual: window.settings.value(f'client/{name}', usual, type=bool)
        self.setWindowTitle('客戶選片')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(label('做成一個可以離線打開的網頁。客戶勾選照片，把編號傳回來，貼進程式就會標成留用。程式不會上傳任何東西。', 'Muted', True))
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        self.title = QLineEdit(title)
        self.title.setMaxLength(80)
        self.title.setMinimumWidth(380)         # (not a least width of the window: that would let its longest line be cut off with large type)
        form.addRow('標題', self.title)
        self.language = QComboBox()
        for code, name in LANGUAGES:
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(get('client/language', window.language, type=str))))
        form.addRow('網頁語言', self.language)
        self.edge = QComboBox()
        for name, text in (('small', '小（1000 px）'), ('medium', '中（1400 px）'), ('large', '大（2000 px）')):
            self.edge.addItem(text, name)
        self.edge.setCurrentIndex(max(0, self.edge.findData(get('client/size', 'medium', type=str))))
        form.addRow('圖片大小', self.edge)
        row = QHBoxLayout()
        self.folder = QLineEdit(get('client/folder', '', type=str))
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText('還沒有選擇')
        choose = QPushButton('選擇…')
        choose.setAutoDefault(False)
        choose.clicked.connect(self._choose)
        row.addWidget(self.folder, 1)
        row.addWidget(choose)
        form.addRow('存放資料夾', row)
        layout.addLayout(form)
        self.inside = QCheckBox('把圖片放進網頁（只要傳一個檔案，手機也能打開）')
        self.inside.setChecked(on('inside', True))
        self.stamp = QCheckBox('在圖片左上角印上編號')
        self.stamp.setChecked(on('stamp', True))
        self.names = QCheckBox('在編號下面顯示檔名')
        self.names.setChecked(on('names', False))
        self.mark = QCheckBox('加上浮水印')
        self.mark.setChecked(on('mark', False))
        for box in (self.inside, self.stamp, self.names, self.mark):
            layout.addWidget(box)
        row = QHBoxLayout()
        self.mark_text = QLineEdit(get('client/mark_text', '', type=str))
        self.mark_text.setMaxLength(60)
        self.mark_text.setPlaceholderText('浮水印文字')
        self.mark_place = QComboBox()
        for name, text in PLACES:
            self.mark_place.addItem(text, name)
        self.mark_place.setCurrentIndex(max(0, self.mark_place.findData(get('client/mark_place', 'bottom-right', type=str))))
        self.mark_place.setAccessibleName('浮水印位置')
        self.mark_strength = QSlider(Qt.Orientation.Horizontal)
        self.mark_strength.setRange(10, 100)
        self.mark_strength.setValue(get('client/mark_strength', 45, type=int))
        self.mark_strength.setAccessibleName('浮水印濃度')
        row.addSpacing(22)
        row.addWidget(self.mark_text, 2)
        row.addWidget(self.mark_place)
        row.addWidget(label('濃度', ''))
        row.addWidget(self.mark_strength, 1)
        layout.addLayout(row)
        self.note = label('', 'Muted', True)
        layout.addWidget(self.note)
        row = QHBoxLayout()
        self.start, cancel = QPushButton('製作'), QPushButton('取消')
        self.start.setObjectName('Primary')
        self.start.setDefault(True)
        cancel.setAutoDefault(False)
        self.start.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.start)
        layout.addLayout(row)
        for changed in (self.edge.currentIndexChanged, self.inside.toggled, self.names.toggled, self.mark.toggled, self.mark_text.textChanged, self.title.textChanged):
            changed.connect(self.sync)
        self.sync()

    def _choose(self):
        chosen = file_dialogs.getExistingDirectory(self, tr('選擇存放資料夾'), self.folder.text())
        if chosen:
            self.folder.setText(chosen)
            self.sync()

    def sync(self, *_):
        for field in (self.mark_text, self.mark_place, self.mark_strength):
            field.setEnabled(self.mark.isChecked())
        self.start.setEnabled(bool(self.folder.text() and self.title.text().strip() and (not self.mark.isChecked() or self.mark_text.text().strip())))
        size = size_text(self.count * A_PHOTO[self.edge.currentData()] * (1. if self.inside.isChecked() else .75))
        set_text(self.note, f'{self.count} 張照片，網頁大約 {size}。客戶收到的圖片不含檔名、相機、地點和拍攝時間。' if self.inside.isChecked() and not self.names.isChecked()
                 else f'{self.count} 張照片，圖片大約 {size}。客戶收到的圖片不含相機、地點和拍攝時間。')

    def keep(self):
        keep = self.window_.settings.setValue
        for name, value in (('language', self.language.currentData()), ('size', self.edge.currentData()), ('folder', self.folder.text()),
                            ('inside', self.inside.isChecked()), ('stamp', self.stamp.isChecked()), ('names', self.names.isChecked()),
                            ('mark', self.mark.isChecked()), ('mark_text', self.mark_text.text()), ('mark_place', self.mark_place.currentData()),
                            ('mark_strength', self.mark_strength.value())):
            keep(f'client/{name}', value)

    def options(self):
        mark = None
        if self.mark.isChecked():
            from .output_dialog import text_rgba
            text = self.mark_text.text().strip()
            mark = Watermark(text_rgba(text, QApplication.font().family(), QColor('#ffffff')), width=min(.8, .1 + .03 * len(text)),
                             opacity=self.mark_strength.value() / 100, anchor=self.mark_place.currentData())
        return Options(self.title.text().strip(), self.language.currentData(), SIZES[self.edge.currentData()], self.inside.isChecked(),
                       self.names.isChecked(), mark, number_tile if self.stamp.isChecked() else None)


# ---- what came back --------------------------------------------------------------------------------------------------------------------

class ReturnDialog(QDialog):
    """A text, the selection it is of, and the photos it names. `exec` gives Accepted after `photos()` is to be flagged."""

    def __init__(self, center, text=''):
        super().__init__(center.window)
        self.center, self.window_ = center, center.window
        self.selections = center.store.all()
        self.reading, self.places, self.named, self.asked = None, {}, set(), 0
        self.over = False                       # (a worker may still be looking for the photos when the user closes this)
        self.setWindowTitle('貼上客戶的選片')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(9)
        layout.addWidget(label('貼上客戶傳回的文字。整封信也可以，也可以直接打編號，例如 3, 12, 18-20。', 'Muted', True))
        self.text = QPlainTextEdit(text)
        self.text.setAccessibleName('客戶傳回的文字')
        self.text.setMaximumHeight(110)
        self.text.setTabChangesFocus(True)
        layout.addWidget(self.text)
        row = QHBoxLayout()
        row.addWidget(label('選片', ''))
        self.which = QComboBox()
        self.which.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.which.setAccessibleName('選片')
        row.addWidget(self.which, 1)
        layout.addLayout(row)
        self.summary = label('', '', True)
        layout.addWidget(self.summary)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setSelectionMode(QListView.SelectionMode.NoSelection)
        self.list.setIconSize(QSize(110, 80))
        self.list.setGridSize(QSize(128, 112))
        self.list.setMinimumSize(584, 236)
        self.list.setAccessibleName('會標為留用的照片')
        layout.addWidget(self.list, 1)
        self.extra = QCheckBox('')
        layout.addWidget(self.extra)
        self.odd = label('', '', True)
        self.odd.setStyleSheet(f'color: {ACCENT}')
        layout.addWidget(self.odd)
        row = QHBoxLayout()
        self.open_button, self.flag_button, close = QPushButton('開啟照片的資料夾'), QPushButton('標為留用'), QPushButton('關閉')
        self.flag_button.setObjectName('Primary')
        for each in (self.open_button, close):
            each.setAutoDefault(False)
        self.open_button.clicked.connect(self._open_folder)
        self.flag_button.clicked.connect(self.accept)
        close.clicked.connect(self.reject)
        row.addWidget(self.open_button)
        row.addStretch(1)
        row.addWidget(close)
        row.addWidget(self.flag_button)
        layout.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.read)
        self.text.textChanged.connect(lambda: self.timer.start(200))
        self.which.activated.connect(lambda _: self.read(chosen=True))
        self.extra.toggled.connect(lambda _: self._show())
        self.read()

    def _named(self, selection):
        from datetime import datetime
        made = datetime.fromtimestamp(selection.made).strftime('%Y-%m-%d')
        return f'{selection.title} · {made} · {selection.count} · {selection.code}'

    def read(self, chosen=False):
        """Read the text anew. `chosen`: the user has said which selection it is of."""
        codes = [selection.code for selection in self.selections]
        readings = client_proof.parse(self.text.toPlainText(), codes)
        said = [reading.code for reading in readings if reading.code]
        wanted = self.which.currentData() if chosen or not said else said[0]
        self.unsure = not said                  # (typed by hand: the user has to see which selection it is taken for)
        self.which.clear()
        for selection in sorted(self.selections, key=lambda each: each.code not in said):       # (sorted keeps the order, the last one made first)
            self.which.addItem(self._named(selection), selection.code)
        self.which.setCurrentIndex(max(0, self.which.findData(wanted)) if self.which.count() else -1)
        code = self.which.currentData()
        self.others = [each for each in said if each != code]
        self.reading = next((reading for reading in readings if reading.code in (code, None)), None)
        items = {item.number: item for item in self.center.store.items(code)} if code is not None else {}
        self.items, self.places, self.named = items, {}, set()
        with_extra = self.reading is not None and [number for number in self.reading.extra if number in items]
        self.extra.setVisible(bool(with_extra))
        self.extra.setChecked(False)
        set_text(self.extra, f'文字裡另外還有 {listed(map(str, with_extra or ()))}，也標為留用')
        self._locate()

    def _numbers(self):
        """The numbers that are meant, of this selection or not."""
        if self.reading is None:
            return ()
        extra = [number for number in self.reading.extra if number in self.items] if self.extra.isChecked() else ()
        return tuple(sorted({*self.reading.numbers, *extra}))

    def _locate(self):
        """Which photos of the window those are now: on a worker, it reads a little of each."""
        self.asked += 1
        asked, window = self.asked, self.window_
        wanted = [self.items[number] for number in ({*self.reading.numbers, *self.reading.extra} if self.reading is not None else ()) if number in self.items]
        listing = {path: shot.signature for path, shot in window.photo_index.items() if not number_of(path) and shot.signature is not None}

        def there(found, error):
            if asked == self.asked and not self.over and not window.closed:
                if error:
                    _LOG.warning('Client selection: %s', error)
                self.places, self.named = found or ({}, set())
                self._show()
        if wanted:
            self.places = None
            window._job(lambda _: client_proof.locate(wanted, listing), there, busy=False)
        self._show()

    def photos(self):
        """The photos of the numbers, in the order of the numbers."""
        found = []
        for number in self._numbers():
            item = self.items.get(number)
            file = (self.places or {}).get(number)
            shot = self.window_.photo_index.get(path_of(file, item.version) if item.version else file) if file is not None else None
            if shot is not None and not shot.gone:
                found.append((number, shot))
        return found

    def _show(self):
        numbers = self._numbers()
        known = [number for number in numbers if number in self.items]
        photos = self.photos()
        self.list.clear()
        for number, shot in photos:
            self.list.addItem(QListWidgetItem(shot.entry.icon(), f'{number} · {shot.title}'))
        searching = self.places is None
        missing = [number for number in known if number not in dict(photos)] if not searching else []
        if not self.selections:
            text = '還沒有做過選片。先用「檔案」選單的「客戶選片」製作。'
        elif not self.text.toPlainText().strip():
            text = ''
        elif not numbers:
            text = '沒有看到照片編號。'
        elif searching:
            text = '正在找照片…'
        else:
            text = f'會把 {len(photos)} 張照片標為留用，其他照片不變。'
        parts = [tr(text)]
        if photos:
            rejected = sum(shot.catalog_mark.flag < 0 for _, shot in photos)
            already = sum(shot.catalog_mark.flag > 0 for _, shot in photos)
            parts += [tr(f'其中 {already} 張已經是留用。')] if already else []
            parts += [tr(f'其中 {rejected} 張現在標為排除，會改成留用。')] if rejected else []
        if self.unsure and numbers and self.selections:
            parts.append(tr('文字裡沒有選片代碼，請確認上面選的是正確的選片。'))
        self.summary.setText('\n'.join(filter(None, parts)))
        odd, reading = [], self.reading
        if reading is not None and self.selections:
            strange = [number for number in numbers if number not in self.items]
            if strange:
                odd.append(tr(f'這組選片沒有這些編號：{listed(map(str, strange[:20]))}'))
            if missing:
                odd.append(tr(f'目前的清單裡找不到這些編號的照片：{listed(map(str, missing[:20]))}'))
            named = sorted(self.named & set(numbers))
            if named:
                odd.append(tr(f'這些編號的照片只有檔名相同，檔案內容和製作時不一樣，請看清楚縮圖：{listed(map(str, named[:20]))}'))
            if reading.promised is not None and reading.promised != len(reading.numbers):
                odd.append(tr(f'網頁上選了 {reading.promised} 張，但文字裡只有 {len(reading.numbers)} 個編號，可能沒有貼完整。'))
            if reading.repeated:
                odd.append(tr(f'重複的編號只算一次：{listed(map(str, reading.repeated[:20]))}'))
            if reading.odd:
                odd.append(tr(f'沒有當成編號的部分：{listed(reading.odd[:8])}'))
            if self.others:
                odd.append(tr(f'文字裡還有另一組選片：{listed(self.others)}。標好這一組後再選它。'))
        self.odd.setText('\n'.join(odd))
        self.odd.setVisible(bool(odd))
        self.missing = missing
        self.open_button.setVisible(bool(missing) and any(self._folder(number) is not None for number in missing))
        self.flag_button.setEnabled(bool(photos) and not searching)

    def _folder(self, number):
        folder = self.items[number].file.parent
        return folder if folder != self.window_.folder else None

    def _open_folder(self):
        """The folder the missing photos were in; the text is kept, and looked at again once the folder is there."""
        folder = next((self._folder(number) for number in self.missing if self._folder(number) is not None), None)
        if folder is None:
            return
        window, before = self.window_, self.window_.folder
        window.browse_folder(folder, root=True)
        timer, tries = QTimer(self), []

        def look():
            tries.append(1)
            if window.folder != before or len(tries) > 100:
                timer.stop()
                self._locate()
        timer.timeout.connect(look)
        timer.start(100)


class ClientProof:
    """`window.client_proof`."""

    def __init__(self, window, file):
        self.window, self.store = window, Selections(file)

    # ---- to the client ----
    def make(self):
        """The selected photos, or with one or none selected the whole list, as a batch export takes them."""
        window = self.window
        if not window.photos or window.batch_job is not None or window.export_job is not None or window.matching:
            return
        window._commit_crop()
        selected = window._selected_photos()
        shots = window.groups.asked(selected if len(selected) > 1 else window.photos, TITLE)
        if not shots:
            return
        dialog = ProofDialog(window, len(shots), window.folder.name if window.folder is not None else
                             window.album.name if window.album is not None else tr(TITLE))
        if exec_localized(dialog) != QDialog.DialogCode.Accepted:
            return
        dialog.keep()
        self._run(tuple(shots), dialog.options(), Path(dialog.folder.text()))

    def _run(self, shots, options, destination):
        from .batch import BatchProgress, process_batch
        from .desktop import PREVIEW, BatchActivity
        window = self.window
        window._finish_drag_edit()
        for shot in shots:
            window._read_external_settings(shot)
        entries = [Entry(window._snapshot(shot, checked=False), shot.file, number_of(shot.path), Path(shot.title).stem if not number_of(shot.path)
                         else shot.title) for shot in shots]
        formats = Formats(jpeg=True, long_edge=options.long_edge, watermark=options.watermark, plain_names=True,
                          encoding=EncodingOptions(jpeg_quality=client_proof.QUALITY_FROM))
        workers = max(1, min(int(window.settings.value('export_workers', 1, type=int)), 4))
        cancel = Event()
        progress = BatchActivity(window, TITLE, len(entries), cancel)
        window.batch_cancel, window.batch_progress = cancel, progress
        stopped = lambda: cancel.is_set() or window.close_stop.is_set()

        def work(report):
            done = [0]

            def render(photos, folder):
                begun = done[0]
                results = process_batch(tuple(window._with_checked_match(photo) for photo in photos), None, destination=folder, suffix='', formats=formats,
                                        preview_side=PREVIEW, cancelled=stopped, workers=workers, keep_matched=True,
                                        progress=lambda event: report(BatchProgress(begun + event.done, _counted(event.text, begun, len(entries)))))
                done[0] += len(photos)
                return [(result.outputs, result.problems) for result in results]
            try:
                return client_proof.make(entries, options, destination, self.store, render, cancelled=stopped)
            except client_proof.Cancelled:
                return None

        def completed(made, error):
            window.batch_job = window.batch_cancel = window.batch_progress = None
            progress.hide()
            progress.deleteLater()
            window._sync()
            if error:
                window._alert('選片沒有做成', error)
                return
            if made is None:
                window._message('已取消，沒有留下任何檔案')
                return
            self._tell(made, options)
        window.batch_job = window._job(work, completed)
        window._sync()
        progress.show()

    def _tell(self, made, options):
        window = self.window
        window._message(f'已做好 {made.count} 張照片的選片網頁')
        if window.close_waits is not None and not made.failed:
            return
        text = (tr(f'把「{made.page.name}」傳給客戶（{size_text(made.bytes)}）。圖片已經在裡面，不需要網路。') if options.inside else
                tr(f'把整個資料夾「{made.folder.name}」傳給客戶，網頁和圖片要放在一起。'))
        text += '\n' + tr('客戶傳回文字後，用「檔案」選單的「貼上客戶的選片」貼上。編號和照片的對照只存在這台電腦。')
        if made.failed:
            text += '\n' + tr(f'{len(made.failed)} 張沒有做出圖片，不在網頁裡。')
        box = QMessageBox(QMessageBox.Icon.Information, TITLE, text, parent=window)
        if made.failed:
            box.setDetailedText('\n\n'.join(f'{number} · {name}\n{tr(why)}' for number, name, why in made.failed))
        folder = box.addButton('開啟資料夾', QMessageBox.ButtonRole.ActionRole)
        look = box.addButton('在瀏覽器看', QMessageBox.ButtonRole.ActionRole)
        done = box.addButton('完成', QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(done)
        box.setEscapeButton(done)
        exec_localized(box)
        if box.clickedButton() in (folder, look):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(made.folder if box.clickedButton() is folder else made.page)))

    # ---- back from the client ----
    def take(self, text=None):
        """The window for what came back. The clipboard is put into it when it has the code of one of the selections in it."""
        window = self.window
        if window.batch_job is not None or window.export_job is not None:
            return
        if text is None:
            held = QApplication.clipboard().text()
            text = held if held and client_proof.codes_in(held, [selection.code for selection in self.store.all()]) else ''
        dialog = ReturnDialog(self, text)
        try:
            accepted = exec_localized(dialog) == QDialog.DialogCode.Accepted
            if accepted:
                self.flag([shot for _, shot in dialog.photos()])
        finally:
            dialog.over = True

    def flag(self, shots):
        """These photos are picked: one step of the history, whatever their number."""
        from .desktop import HistoryEntry, PhotoChange, replace
        window = self.window
        changes = tuple(change for change in (PhotoChange.apply(shot, catalog_mark=replace(shot.catalog_mark, flag=1)) for shot in dict.fromkeys(shots))
                        if change is not None)
        if changes:
            window._let_go()
            window.undo_history.append(HistoryEntry(FLAGGED, changes))
            window.redo_history.clear()
            window._sync_history()
            window._marks_changed([change.shot for change in changes])
        window._message(f'已把 {len(changes)} 張照片標為留用，按一次復原就會全部取回' if changes else '這些照片都已經是留用')


def _counted(text, begun, count):
    """The export counts within a part of the photos ('3/8 · a.RAF'); the window shows the place in all of them."""
    first, slash, rest = text.partition('/')
    _, point, name = rest.partition(' · ')
    return f'{begun + int(first)}/{count} · {name}' if slash and point and first.isdigit() else text
