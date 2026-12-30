"""The window for the import from a memory card (3.2, orders 4-7): the choices on the left, the names to come on the right.

`CardImport` is `MainWindow.card_import`; `card_import.py` does the work, on a thread of its own. The window is no question that waits
for its answer: the program can be used while an import runs, and the window can be put away meanwhile.

Whoever reads it may empty the card afterwards. So what does not come along is said as plainly as what does (videos, folders that cannot be
read, files that failed, those that are not found any more), numbers are given instead of a "done", and nothing here says that
the card may be erased."""
from collections import Counter
from datetime import datetime
from functools import partial
from pathlib import Path
import sys
from threading import Event

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt, QThreadPool, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QProgressBar,
                               QPushButton, QScrollArea, QSpinBox, QTableView, QVBoxLayout, QWidget)

from . import file_dialogs
from .card_import import (FOLDERS, MAIN, SECOND, Choice, NoRoom, Progress, Stopped, cards, make_plan, refusal, rooms, run, same_disk, scan,
                          tidy)
from .card_journal import Busy, Journal
from .file_names import DATE_FORMS, NameRule, Part
from .i18n import listed, localize, set_text, tr
from .widgets import ACCENT, label

PLACES = {MAIN: '目的地', SECOND: '備份'}
REFUSED = {'source': '無法讀取來源資料夾。請重新插入記憶卡，或選擇另一個資料夾。',
           'target': '請選擇目的地資料夾。',
           'second': '請選擇備份的資料夾，或取消勾選備份。',
           'missing': '找不到目的地或備份的資料夾。請連接那個磁碟，或重新選擇。',
           'inside': '目的地或備份在來源資料夾裡。請選擇另一個資料夾。',
           'card': '目的地或備份在記憶卡上。匯入不會寫入記憶卡，請選擇另一個資料夾。',
           'same': '備份和目的地是同一個資料夾。請選擇另一個資料夾。'}
FAILED = {'full': '磁碟空間不足', 'gone': '磁碟已中斷連線', 'different': '讀回的內容和卡上的不同，沒有保留', 'short': '卡上的檔案讀到一半就結束了',
          'photo': '它的照片沒有匯入'}
MUTED, BAD, GOOD = '#8f9394', '#f0907a', '#a9cfa4'
ALL, COPIED, SKIPPED, MISSING, NOT_COPIED = range(5)        # what the list shows


def size_text(size):
    """As the makers of cards count: 1 GB is 1,000,000,000 bytes."""
    for unit, value in (('TB', 1e12), ('GB', 1e9), ('MB', 1e6), ('KB', 1e3)):
        if size >= value:
            return f'{size / value:.1f} {unit}' if size < value * 100 else f'{size / value:.0f} {unit}'
    return f'{size} B'


def pace_text(speed, left):
    seconds = left / speed
    return (tr(f'每秒 {size_text(speed)}，約剩 {round(seconds / 60)} 分鐘') if seconds >= 90 else
            tr(f'每秒 {size_text(speed)}，約剩 {max(1, round(seconds))} 秒'))


def others_text(others):
    """'MOV × 12、MP4 × 3': the files an import leaves on the card."""
    most = others.most_common(6)
    named = [f'{ending.lstrip(".") if ending != "?" else tr("沒有副檔名")} × {count}' for ending, count in most]
    rest = sum(others.values()) - sum(count for _, count in most)
    return listed(named + ([f'{tr("其他")} × {rest}'] if rest else []))


def row_text(row, states, over=False):
    """(what becomes, or became, of one file; the colour it is said in). `over`: the import has ended."""
    failed = {place: state for place, state in states.items() if state != 'copied'}
    if failed:
        why = [f'{tr(PLACES[place])}: {tr(FAILED.get(state, state))}' for place, state in sorted(failed.items())]
        done = [f'{tr(PLACES[place])}: {tr("已匯入")}' for place, state in sorted(states.items()) if state == 'copied']
        return ' · '.join(why + done), BAD
    if row.places and len(states) == len(row.places):
        return tr('已匯入，讀回比對相同'), GOOD
    if row.places and over:
        return tr('沒有匯入'), BAD
    when = datetime.fromtimestamp(row.made).strftime('%Y-%m-%d') if row.made else ''
    if row.why in ('missing', 'away'):
        why = '找不到先前那一份' if row.why == 'missing' else '先前的磁碟沒有連接'
        return f'{tr("再匯入") if row.places else tr("不匯入")} · {tr(why)}', ACCENT
    if row.places:
        return (tr('只補備份') if row.there and row.places == (SECOND,) else tr('匯入')), None
    return {'imported': tr(f'跳過 · {when} 已匯入'), 'there': tr('跳過 · 目的地已有相同的照片'), 'twice': tr('跳過 · 和卡上另一張照片相同'),
            'settings': tr('不複製 · 照片先前已匯入')}[row.why], MUTED


class _Rows(QAbstractTableModel):
    HEADS = '卡片上的檔案', '新檔名', '狀態'

    def __init__(self, parent):
        super().__init__(parent)
        self.top, self.rows, self.states, self.shown, self.wanted, self.over = Path(), [], {}, [], ALL, False

    def fill(self, source, rows, wanted, states=None):
        """`states`: those of an import that has ended (`Result.states`)."""
        self.beginResetModel()
        self.rows, self.wanted = list(rows), wanted
        # (All photos of a card are below DCIM: that says nothing, and the names are long.)
        below = str(source / 'DCIM' / 'x')[:-1]
        self.top = source / 'DCIM' if all(str(row.item.path).startswith(below) for row in self.rows) else source
        self.states, self.over = {} if states is None else states, states is not None
        self.shown = [at for at in range(len(self.rows)) if self._fits(at)]
        self.endResetModel()

    def choose(self, wanted):
        self.beginResetModel()
        self.wanted = wanted
        self.shown = [at for at in range(len(self.rows)) if self._fits(at)]
        self.endResetModel()

    def count(self, wanted):
        return sum(self._fits(at, wanted) for at in range(len(self.rows)))

    def _fits(self, at, wanted=None):
        row, wanted = self.rows[at], self.wanted if wanted is None else wanted
        return (wanted == ALL or wanted == COPIED and bool(row.places) or wanted == SKIPPED and not row.places
                or wanted == MISSING and row.why in ('missing', 'away')
                or wanted == NOT_COPIED and any(self.states.get(at, {}).get(place) != 'copied' for place in row.places))

    def change(self, at, row=None, place=None, state=None):
        if row is not None:
            self.rows[at] = row
        else:
            self.states.setdefault(at, {})[place] = state
        if self.wanted == ALL and at < len(self.shown):     # (else the row may not be in the list; it is looked at when it is painted)
            self.dataChanged.emit(self.index(at, 0), self.index(at, 2))

    def _said(self, at):
        return row_text(self.rows[at], self.states.get(at, {}), self.over)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.shown)

    def columnCount(self, _parent=QModelIndex()):
        return len(self.HEADS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.HEADS[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        at = self.shown[index.row()]
        row, column = self.rows[at], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return (str(row.item.path.relative_to(self.top)) if column == 0 else row.name if column == 1 else
                    self._said(at)[0])
        if role == Qt.ItemDataRole.ForegroundRole and column:
            color = self._said(at)[1]
            return None if color is None else QColor(color)
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 2:
                text = self._said(at)[0]
                when = datetime.fromtimestamp(row.made).strftime('%Y-%m-%d %H:%M') if row.made else ''
                return '\n'.join(filter(None, (text, row.was, when))) if row.was else text
            return str(row.item.path) if column == 0 else row.name
        return None


class _Table(QTableView):
    SHARES = .31, .38, .31                  # of the width; the new names are the longest

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for column, share in enumerate(self.SHARES[:-1]):
            self.setColumnWidth(column, round(self.viewport().width() * share))


class CardImportDialog(QDialog):
    def __init__(self, window, center):
        super().__init__(window)
        self.center = center
        self.setWindowTitle('從記憶卡匯入')
        self.setMinimumSize(880, 560)
        self.resize(980, 630)
        whole = QHBoxLayout(self)
        whole.setContentsMargins(16, 14, 16, 14)
        whole.setSpacing(16)
        whole.addWidget(self._choices())
        whole.addLayout(self._list(), 1)

    # ---- the left side ----
    def _choices(self):
        self.choices = QWidget()
        # (While an import runs they are shown and cannot be changed: a box that is on must still look so.)
        self.choices.setStyleSheet('QCheckBox::indicator:checked:disabled { background: #80603d; border-color: #80603d; }')
        side = QVBoxLayout(self.choices)
        side.setContentsMargins(0, 0, 10, 0)
        side.setSpacing(7)
        side.addWidget(label('來源', 'Section'))
        self.source = QComboBox()
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setAccessibleName('來源')
        side.addWidget(self.source)
        row = QHBoxLayout()
        self.source_button, self.again_button = QPushButton('選擇資料夾…'), QPushButton('重新尋找')
        row.addWidget(self.source_button, 1)
        row.addWidget(self.again_button, 1)
        side.addLayout(row)
        self.found = label('', 'Muted', True)
        side.addWidget(self.found)
        side.addSpacing(5)
        side.addWidget(label('目的地', 'Section'))
        self.target, self.target_button = self._place('目的地')
        side.addLayout(self._beside(self.target, self.target_button))
        self.backup = QCheckBox('同時備份到第二個位置')
        side.addWidget(self.backup)
        self.second, self.second_button = self._place('備份')
        side.addLayout(self._beside(self.second, self.second_button))
        self.same_disk = label('備份和目的地在同一個磁碟，磁碟損壞時兩份會一起失去。', 'Muted', True)
        side.addWidget(self.same_disk)
        side.addSpacing(5)
        side.addWidget(label('檔名', 'Section'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.date, self.role, self.original, self.number = (QCheckBox(text) for text in ('日期', '角色', '原檔名', '編號'))
        self.date_form = QComboBox()
        example = datetime(2026, 12, 15)
        for form in DATE_FORMS:
            self.date_form.addItem(dated(form, example), form)
        self.role_text = QLineEdit()
        self.role_text.setMaxLength(80)
        self.role_text.setPlaceholderText('例如 初音')
        self.start, self.digits = QSpinBox(), QComboBox()
        self.start.setRange(0, 999_999)
        self.start.setAccessibleName('第一個編號')
        for digits in (2, 3, 4, 5):
            self.digits.addItem(f'{1:0{digits}}', digits)
        self.digits.setAccessibleName('編號的位數')
        grid.addWidget(self.date, 0, 0)
        grid.addWidget(self.date_form, 0, 1, 1, 2)
        grid.addWidget(self.role, 1, 0)
        grid.addWidget(self.role_text, 1, 1, 1, 2)
        grid.addWidget(self.original, 2, 0, 1, 3)
        grid.addWidget(self.number, 3, 0)
        grid.addWidget(self.start, 3, 1)
        grid.addWidget(self.digits, 3, 2)
        self.go_on = QCheckBox('接在已有的編號後面')
        grid.addWidget(self.go_on, 4, 1, 1, 2)
        side.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(label('子資料夾', ''))
        self.folders = QComboBox()
        for form in FOLDERS:
            self.folders.addItem('不分' if not form else '/'.join(dated(part, example) for part in form.split('/')), form)
        self.folders.setAccessibleName('子資料夾')
        row.addWidget(self.folders, 1)
        side.addLayout(row)
        self.again = QCheckBox('先前匯入過的全部再匯入一次')
        side.addWidget(self.again)
        side.addStretch(1)
        self.choices.setMinimumWidth(300)
        scroll = self.choices_scroll = QScrollArea()
        scroll.setWidget(self.choices)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.fit_choices()
        return scroll

    def fit_choices(self):
        """As wide as the words are in this language and with the fonts of this computer; the list gets the rest."""
        self.choices.ensurePolished()
        self.choices.layout().invalidate()
        self.choices_scroll.setFixedWidth(max(322, min(self.choices.minimumSizeHint().width() + 14, 430)))

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_choices()                              # (the buttons have their style from here on)

    def _place(self, name):
        field, choose = QLineEdit(), QPushButton('選擇…')
        field.setReadOnly(True)
        field.setPlaceholderText('還沒有選擇')
        field.setAccessibleName(name)
        return field, choose

    @staticmethod
    def _beside(field, choose):
        row = QHBoxLayout()
        row.addWidget(field, 1)
        row.addWidget(choose)
        return row

    # ---- the right side ----
    def _list(self):
        side = QVBoxLayout()
        side.setSpacing(8)
        self.left_over = QFrame()
        self.left_over.setObjectName('Side')
        row = QHBoxLayout(self.left_over)
        row.setContentsMargins(10, 7, 8, 7)
        self.left_over_text = label('', '', True)
        self.go_on_button = QPushButton('接著匯入')
        row.addWidget(self.left_over_text, 1)
        row.addWidget(self.go_on_button)
        side.addWidget(self.left_over)
        self.which = QComboBox()
        self.which.setAccessibleName('清單顯示')
        side.addWidget(self.which)
        self.rows = _Rows(self)
        self.table = _Table()
        self.table.setModel(self.rows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAccessibleName('匯入的檔案')
        head = self.table.horizontalHeader()
        head.setStretchLastSection(True)
        head.setMinimumSectionSize(60)
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        side.addWidget(self.table, 1)
        self.missing = QCheckBox('')
        self.missing_note = label('先前的那一份可能搬走或刪除了，也可能只剩卡上這一份。', 'Muted', True)
        side.addWidget(self.missing)
        side.addWidget(self.missing_note)
        self.summary = label('', '', True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.addWidget(self.summary)
        self.not_copied = label('', '', True)
        self.not_copied.setStyleSheet(f'color: {ACCENT}')
        self.not_copied.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.addWidget(self.not_copied)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        side.addWidget(self.bar)
        row = QHBoxLayout()
        self.show_folder = QCheckBox('完成後開啟資料夾')
        self.start_button, self.cancel_button, self.close_button = QPushButton('開始匯入'), QPushButton('取消匯入'), QPushButton('關閉')
        self.folder_button = QPushButton('開啟資料夾')
        self.start_button.setObjectName('Primary')
        self.start_button.setDefault(True)
        for each in (self.source_button, self.again_button, self.target_button, self.second_button, self.go_on_button, self.close_button,
                     self.cancel_button, self.folder_button):
            each.setAutoDefault(False)
        row.addWidget(self.show_folder)
        row.addStretch(1)
        for each in (self.folder_button, self.close_button, self.cancel_button, self.start_button):
            row.addWidget(each)
        side.addLayout(row)
        return side

    def reject(self):
        """Esc and the close button put the window away; an import goes on."""
        self.center.put_away()


def dated(form, moment):
    """A date form as the user sees it: '20261215'."""
    return moment.strftime(form.replace('YYYY', '%Y').replace('YY', '%y').replace('MM', '%m').replace('DD', '%d'))


class CardImport:
    """`window.card_import`."""

    def __init__(self, window, journal):
        self.window, self.journal = window, Path(journal)
        self.dialog = None
        self.pool = QThreadPool(window)
        self.pool.setMaxThreadCount(1)
        if sys.platform == 'darwin':
            self.pool.setStackSize(8 * 1024 * 1024)
        self.asked = Event()            # set: the last question is not asked any more
        self.cancel = None              # of the import that runs
        self.found = self.plan = self.result = self.at = None
        self.refused, self.rooms, self.one_disk, self.stored, self.trouble = '', (), False, None, ''
        self.reading = ''               # what is being read, said while there is no list yet
        self.told = None                # the import's progress in words, for the row at the bottom of the program

    @property
    def under_way(self):
        return self.cancel is not None

    # ---- the window ----
    def open(self):
        first = self.dialog is None
        if first:
            self._make()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        if not self.under_way:
            self.look()

    def _make(self):
        self.dialog = dialog = CardImportDialog(self.window, self)
        get, on = self.window.settings.value, lambda name, usual: self.window.settings.value(f'card_import/{name}', usual, type=bool)
        dialog.target.setText(get('card_import/target', '', type=str))
        dialog.second.setText(get('card_import/second', '', type=str))
        dialog.backup.setChecked(on('backup', False))
        dialog.date.setChecked(on('date', True))
        dialog.role.setChecked(on('role', True))
        dialog.original.setChecked(on('original', False))
        dialog.number.setChecked(on('number', True))
        dialog.go_on.setChecked(on('go_on', True))
        dialog.show_folder.setChecked(on('show_folder', True))
        dialog.role_text.setText(get('card_import/role_text', '', type=str))
        dialog.start.setValue(get('card_import/start', 1, type=int))
        for box, name, usual in ((dialog.date_form, 'date_form', DATE_FORMS[0]), (dialog.digits, 'digits', 3), (dialog.folders, 'folders', '')):
            box.setCurrentIndex(max(0, box.findData(get(f'card_import/{name}', usual, type=type(usual)))))
        dialog.missing.setChecked(True)                 # (asked anew each time, see card_import.py)
        self.timer = QTimer(dialog)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._ask_plan)
        dialog.source.activated.connect(lambda _: self._ask_card())
        dialog.source_button.clicked.connect(self._choose_source)
        dialog.again_button.clicked.connect(self.look)
        dialog.target_button.clicked.connect(partial(self._choose_place, dialog.target, 'target'))
        dialog.second_button.clicked.connect(partial(self._choose_place, dialog.second, 'second'))
        for box in (dialog.backup, dialog.date, dialog.role, dialog.original, dialog.number, dialog.go_on, dialog.missing, dialog.again):
            box.toggled.connect(self.changed)
        for box in (dialog.date_form, dialog.digits, dialog.folders):
            box.currentIndexChanged.connect(self.changed)
        dialog.role_text.textChanged.connect(self.changed)
        dialog.start.valueChanged.connect(self.changed)
        dialog.which.activated.connect(lambda _: dialog.rows.choose(dialog.which.currentData()))
        dialog.go_on_button.clicked.connect(self._as_before)
        dialog.start_button.clicked.connect(self.start)
        dialog.cancel_button.clicked.connect(self.give_up)
        dialog.close_button.clicked.connect(self.put_away)
        dialog.folder_button.clicked.connect(self._show_folder)
        localize(dialog)                                # (it is made when it is first opened: the language was chosen before)
        self.retranslate()

    def put_away(self):
        self.dialog.hide()
        if self.under_way:
            self.window._message('匯入在背景繼續，可從「檔案」選單再打開視窗。')
        else:
            self.asked.set()                            # (a card that is still being read is left alone)

    def retranslate(self):
        if self.dialog is None:
            return
        self._list_choices()
        self.dialog.fit_choices()
        self.dialog.rows.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 2)
        self.dialog.table.viewport().update()
        self._tell()

    # ---- what is asked ----
    def _ask(self, work, done):
        """Something that only reads: which cards there are, what is on one, what an import would do. The next question ends it."""
        self.asked.set()
        self.asked = asked = Event()

        def answered(result, error):
            if self.asked is asked and not asked.is_set() and not self.under_way:
                self.reading = ''
                self.trouble = error
                done(result)
                self._tell()

        def progress(event):
            if self.asked is asked and not self.under_way:
                self.reading = (tr(f'正在讀取卡片：{event[1]} 個檔案') if event[0] == 'files' else
                                tr(f'正在讀取拍攝時間：{event[1]} / {event[2]}'))
                self._tell()
        self.window._job(lambda report: work(asked.is_set, report), answered, busy=False, pool=self.pool, progress=progress)

    def look(self):
        """Which cards there are; the one that was chosen stays chosen, else it is the first card."""
        chosen = self.dialog.source.currentData()
        self.reading = tr('正在尋找記憶卡…')
        self.found = self.plan = self.result = None
        self._ask(lambda stopped, report: cards(), lambda found: self._cards(found or (), chosen))
        self._tell()

    def _cards(self, found, chosen):
        box = self.dialog.source
        paths = [str(card.path) for card in found]
        with QSignalBlocker(box):
            box.clear()
            for card in found:
                box.addItem(card.name, str(card.path))
                box.setItemData(box.count() - 1, str(card.path), Qt.ItemDataRole.ToolTipRole)
            if chosen and chosen not in paths:
                self._add_folder(chosen)
            box.setCurrentIndex(max(0, box.findData(chosen)) if box.count() else -1)
        if box.count():
            self._ask_card()

    def _add_folder(self, path):
        box = self.dialog.source
        if box.findData(path) < 0:
            box.addItem(Path(path).name or path, path)
            box.setItemData(box.count() - 1, path, Qt.ItemDataRole.ToolTipRole)

    def _choose_source(self):
        chosen = file_dialogs.getExistingDirectory(self.dialog, tr('選擇要匯入的資料夾'), self.dialog.source.currentData() or '')
        if chosen:
            with QSignalBlocker(self.dialog.source):
                self._add_folder(chosen)
                self.dialog.source.setCurrentIndex(self.dialog.source.findData(chosen))
            self._ask_card()

    def _choose_place(self, field, name, _=False):
        chosen = file_dialogs.getExistingDirectory(self.dialog, tr('選擇目的地資料夾') if name == 'target' else tr('選擇備份的資料夾'), field.text())
        if chosen:
            field.setText(chosen)
            self.window.settings.setValue(f'card_import/{name}', chosen)
            self.changed()

    def _ask_card(self):
        source = self.dialog.source.currentData()
        self.found = self.plan = self.result = None
        self.reading = tr('正在讀取卡片…')

        def read(found):
            self.found = found
            if found is not None:
                self._ask_plan()
        self._ask(lambda stopped, report: scan(source, stopped, report), read)
        self._tell()

    def choice(self):
        dialog = self.dialog
        parts = ((dialog.date, Part('date', form=dialog.date_form.currentData())), (dialog.role, Part('role')),
                 (dialog.original, Part('original')), (dialog.number, Part('number', start=dialog.start.value(), digits=dialog.digits.currentData())))
        rule = NameRule(tuple(part for box, part in parts if box.isChecked()) or (Part('original'),), use_changed=True)
        target, second = dialog.target.text(), dialog.second.text()
        return Choice(Path(dialog.source.currentData()), Path(target) if target else '', (Path(second) if second else ' ') if dialog.backup.isChecked()
                      else None, rule, dialog.role_text.text(), dialog.folders.currentData(), dialog.go_on.isChecked(), dialog.missing.isChecked(),
                      dialog.again.isChecked())

    def changed(self, *_):
        """A choice was changed: the names are made anew, a moment after the last key."""
        if self.under_way:
            return
        self.result = None
        if self.found is not None:                      # (else the card is being read, and the names come after it)
            self.asked.set()
            self.timer.start(200)
        self._sync()

    def _ask_plan(self):
        if self.found is None or self.under_way:
            return
        found, choice, journal = self.found, self.choice(), self.journal

        def planned(stopped, _report):
            refused = refusal(choice)
            with Journal(journal) as book:
                tidy(book)
                stored = book.left_open((item.path.name, item.size, item.changed) for item in found.items.values())
                stored = stored and (Choice.from_json(stored[1], choice.source), stored[0])
                if refused:
                    return refused, None, (), False, stored
                plan = make_plan(found, choice, book, stopped)
            return '', plan, rooms(choice, plan.need), same_disk(choice), stored

        def shown(answer):
            self.refused, self.plan, self.rooms, self.one_disk, self.stored = answer or ('', None, (), False, None)
            self.dialog.rows.fill(found.source, self.plan.rows if self.plan is not None else (), ALL)
            self._list_choices()
        self._ask(planned, shown)

    def _as_before(self):
        """The settings of the import that was not carried through."""
        choice, dialog = self.stored[0], self.dialog
        kinds = {part.kind: part for part in choice.rule.parts}
        for box, on in ((dialog.backup, choice.second is not None), (dialog.date, 'date' in kinds), (dialog.role, 'role' in kinds),
                        (dialog.original, 'original' in kinds), (dialog.number, 'number' in kinds), (dialog.go_on, choice.go_on),
                        (dialog.again, choice.again)):
            box.setChecked(on)
        dialog.target.setText(str(choice.target))
        dialog.second.setText(str(choice.second or dialog.second.text()))
        dialog.role_text.setText(choice.role)
        if 'number' in kinds:
            dialog.start.setValue(kinds['number'].start)
            dialog.digits.setCurrentIndex(max(0, dialog.digits.findData(kinds['number'].digits)))
        if 'date' in kinds:
            dialog.date_form.setCurrentIndex(max(0, dialog.date_form.findData(kinds['date'].form)))
        dialog.folders.setCurrentIndex(max(0, dialog.folders.findData(choice.folders)))
        self.changed()

    # ---- the import ----
    def start(self):
        if self.under_way or self.found is None or self.plan is None:
            return
        self._keep()
        self.timer.stop()
        self.asked.set()
        found, choice, journal, cancel = self.found, self.choice(), self.journal, Event()
        self.cancel, self.result, self.at, self.trouble = cancel, None, None, ''
        ended = self.window.close_stop

        def copied(report):
            try:
                with Journal(journal) as book:
                    return run(found, choice, book, lambda: cancel.is_set() or ended.is_set(), report)
            except NoRoom as error:
                return error
            except (Busy, Stopped) as error:
                return error
        self.window._job(copied, self._ended, busy=False, pool=self.pool, progress=self._heard, writes_file=True)
        self._tell()

    def _keep(self):
        dialog, keep = self.dialog, self.window.settings.setValue
        for name, value in (('target', dialog.target.text()), ('second', dialog.second.text()), ('backup', dialog.backup.isChecked()), ('date', dialog.date.isChecked()), ('role', dialog.role.isChecked()),
                            ('original', dialog.original.isChecked()), ('number', dialog.number.isChecked()), ('go_on', dialog.go_on.isChecked()),
                            ('show_folder', dialog.show_folder.isChecked()), ('role_text', dialog.role_text.text()),
                            ('start', dialog.start.value()), ('date_form', dialog.date_form.currentData()), ('digits', dialog.digits.currentData()),
                            ('folders', dialog.folders.currentData())):
            keep(f'card_import/{name}', value)

    def _heard(self, event):
        """From the thread of the import."""
        rows = self.dialog.rows
        if isinstance(event, Progress):
            self.at = event
            self._tell()
        elif event[0] == 'plan':
            self.plan = event[1]
            rows.fill(self.found.source, self.plan.rows, rows.wanted)
        elif event[0] == 'row':
            rows.change(event[1], row=event[2])
        else:
            rows.change(event[1], place=event[2], state=event[3])

    def give_up(self):
        if self.cancel is not None:
            self.cancel.set()
            self._tell()

    def stop(self):
        """The program closes."""
        self.asked.set()
        if self.cancel is not None:
            self.cancel.set()
        if self.dialog is not None:
            self.timer.stop()
            self.dialog.hide()

    def _ended(self, result, error):
        self.cancel = self.at = None
        dialog = self.dialog
        self.trouble = error or (tr('另一個 Huewright 視窗正在匯入。等它完成後再開始。') if isinstance(result, Busy) else '')
        if isinstance(result, NoRoom):
            self.rooms, result = tuple(result.rooms), None
        self.result = result = None if isinstance(result, Exception) else result
        if result is not None:
            self.plan = result.plan
            dialog.rows.fill(self.found.source, result.plan.rows, NOT_COPIED if result.left else ALL, result.states)
        self._list_choices()
        self._tell()
        self.window._message(f'已匯入 {result.copied} 個檔案' if result is not None else '匯入沒有進行')
        if self.window.close_waits is not None:         # (the program waits for this to close: closing.py)
            if result is not None and not result.left:
                return
            self.window._stay_open()                    # something did not come along: that is to be seen first
        if not dialog.isVisible():
            dialog.show()                               # (what did not come along is not to be missed)
        if result is not None and result.copied and dialog.show_folder.isChecked() and not self.window.closing:
            self._show_folder()

    def _show_folder(self):
        """The folder of the last day that was imported, in the grid."""
        if self.result is not None and self.result.folders:
            self.window.browse_folder(Path(self.result.plan.choice.target, self.result.folders[-1]), root=True)

    # ---- what is said ----
    def _list_choices(self):
        """The entries of the list above the files, with their numbers."""
        box, rows = self.dialog.which, self.dialog.rows
        texts = {ALL: '全部檔案', COPIED: '匯入的', SKIPPED: '跳過的', MISSING: '匯入過但找不到的', NOT_COPIED: '沒有匯入成功的'}
        with QSignalBlocker(box):
            box.clear()
            for which, text in texts.items():
                count = rows.count(which)
                if which in (ALL, rows.wanted) or count and (which != NOT_COPIED or self.result is not None):
                    box.addItem(f'{tr(text)}（{count}）' if self.window.language != 'en' else f'{tr(text)} ({count})', which)
            box.setCurrentIndex(max(0, box.findData(rows.wanted)))

    def _sync(self):
        """What can be pressed now."""
        dialog, busy, plan = self.dialog, self.under_way, self.plan
        dialog.choices.setEnabled(not busy)
        for field, box in ((dialog.second, dialog.backup), (dialog.second_button, dialog.backup), (dialog.date_form, dialog.date),
                           (dialog.role_text, dialog.role), (dialog.start, dialog.number), (dialog.digits, dialog.number),
                           (dialog.go_on, dialog.number)):
            field.setEnabled(box.isChecked())
        dialog.same_disk.setVisible(dialog.backup.isChecked() and self.one_disk)
        ready = not busy and self.found is not None and plan is not None and not self.timer.isActive() and not self.trouble
        work = ready and any(row.places or row.check for row in plan.rows) and all(room.enough for room in self.rooms)
        dialog.start_button.setEnabled(bool(work) and (self.result is None or bool(self.result.left)))
        set_text(dialog.start_button, '接著匯入' if self.result is not None and self.result.left else '開始匯入')
        dialog.start_button.setVisible(not busy)
        dialog.cancel_button.setVisible(busy)
        dialog.cancel_button.setEnabled(busy and not self.cancel.is_set())
        set_text(dialog.close_button, '在背景繼續' if busy else '關閉')
        dialog.folder_button.setVisible(not busy and self.result is not None and bool(self.result.folders))
        dialog.bar.setVisible(busy)
        dialog.missing.setEnabled(not busy and self.result is None)

    def _tell(self):
        """All the texts that are put together from several."""
        if self.dialog is None:
            return
        dialog, found = self.dialog, self.found
        dialog.found.setText(tr(f'{len(found.shots)} 張照片，{len(found.items)} 個檔案，{size_text(found.size)}') if found is not None else '')
        lost = sum(row.why in ('missing', 'away') for row in self.plan.rows) if self.plan is not None and self.result is None else 0
        away = sum(row.why == 'away' for row in self.plan.rows) if lost else 0
        set_text(dialog.missing, f'再匯入 {lost} 個先前匯入過、現在找不到的檔案')
        set_text(dialog.missing_note, f'其中 {away} 個當時匯入到的磁碟現在沒有連接。先前的那一份可能還在，也可能只剩卡上這一份。' if away else
                 '先前的那一份可能搬走或刪除了，也可能只剩卡上這一份。')
        for widget in (dialog.missing, dialog.missing_note):
            widget.setVisible(bool(lost) and not self.under_way)
        stored = self.stored[0] if self.stored and self.result is None and not self.under_way else None
        dialog.left_over.setVisible(stored is not None)
        if stored is not None:
            same = stored == self.choice()
            dialog.left_over_text.setText(tr('上次從這張卡匯入沒有完成。按「開始匯入」就從中斷的地方接著。') if same else
                                          tr(f'上次從這張卡匯入到「{stored.target}」沒有完成。'))
            dialog.go_on_button.setVisible(not same)
        if self.under_way:
            lines, left = self._running(), []
        elif self.result is not None:
            lines, left = self._result()
        else:
            lines, left = self._before()
        dialog.summary.setText('\n'.join(lines))
        dialog.not_copied.setText('\n'.join(left))
        dialog.not_copied.setVisible(bool(left))
        self._sync()

    def _left_on_card(self):
        """What an import does not take along, whatever happens."""
        lines = []
        if self.found.others:
            lines.append(tr(f'不會複製的其他檔案：{others_text(self.found.others)}。這裡只匯入照片和它們的設定檔。'))
        if self.found.unread:
            lines.append(tr(f'無法讀取的資料夾：{listed(str(path.relative_to(self.found.source)) for path, _ in self.found.unread)}。裡面的檔案不會複製。'))
        return lines

    def _before(self):
        if self.trouble:
            return [tr(self.trouble)], []
        if self.reading:
            return [self.reading], []
        if self.dialog.source.currentIndex() < 0:
            return [tr('沒有找到記憶卡。插入記憶卡後按「重新尋找」，或選擇資料夾。')], []
        if self.refused:
            return [tr(REFUSED[self.refused])], self._left_on_card() if self.found is not None else []
        if self.plan is None:
            return [''], []
        plan, left = self.plan, self._left_on_card()
        copied = plan.copied
        lines = [tr(f'要匯入 {len(copied)} 個檔案，{size_text(sum(row.item.size for row in copied))}。') if copied else tr('沒有要匯入的檔案。')]
        skipped = Counter(row.why for row in plan.skipped)
        there = skipped['imported'] + skipped['there'] + skipped['twice']
        if there:
            lines[0] += tr(f'跳過 {there} 個已有的檔案。')
        if any(row.check for row in plan.rows):
            lines.append(tr(f'其中 {sum(row.check for row in plan.rows)} 個名稱或時間不同，會先讀完整個檔案比對內容，才決定跳過。'))
        if plan.first is not None:
            lines.append(tr(f'目的地已有同一組檔名，編號從 {plan.first} 開始。'))
        if skipped['missing'] + skipped['away']:
            left.append(tr(f'{skipped["missing"] + skipped["away"]} 個先前匯入過、現在找不到的檔案不會匯入。'))
        if skipped['settings']:
            left.append(tr(f'{skipped["settings"]} 個設定檔不會複製：照片先前已匯入，那裡的設定不會被覆蓋。'))
        for room in self.rooms:
            if room.free is not None and room.need:
                places = listed(tr(PLACES[place]) for place in room.places)
                text = tr(f'{places}需要 {size_text(room.need)}，可用 {size_text(room.free)}。')
                if room.enough:
                    lines.append(text)
                else:
                    left.insert(0, text + tr('空間不足，無法開始。'))
        return lines, left

    def _running(self):
        at = self.at
        if self.cancel.is_set():
            self.told = tr('正在停止…')
            return [self.told]
        if at is None:
            self.dialog.bar.setValue(0)
            return [tr('正在準備…')]
        self.dialog.bar.setValue(round(1000 * at.bytes / at.all_bytes) if at.all_bytes else 0)
        self.told = tr(f'匯入中：{at.files} / {at.all_files} 個檔案，{size_text(at.bytes)} / {size_text(at.all_bytes)}')
        if not self.dialog.isVisible():
            self.window._message(self.told)
        return [self.told, pace_text(at.speed, at.all_bytes - at.bytes) if at.speed else '']

    def _result(self):
        """After an import. Numbers, and what is not there; whether that is enough is not for the program to say."""
        result, left = self.result, []
        total, tally = len(result.plan.rows), result.tally
        lines = [tr(f'這次匯入 {result.copied} 個檔案，每個都寫入後讀回，和卡上的內容比對相同。') if result.copied else tr('這次沒有匯入檔案。')]
        in_main, in_second = (sum(count for places, count in tally.items() if place in places) for place in (MAIN, SECOND))
        if result.plan.choice.second:
            both = tally[MAIN, SECOND]
            lines.append(tr(f'卡上的照片和設定檔共 {total} 個：兩個位置都有的 {both} 個，只在目的地的 {in_main - both} 個，只在備份的 {in_second - both} 個。'))
        else:
            lines.append(tr(f'卡上的照片和設定檔共 {total} 個，目的地有 {in_main} 個。'))
        if tally[()]:
            left.append(tr(f'{tally[()]} 個照片或設定檔沒有複製，見清單。'))
        if result.cancelled:
            left.append(tr('已取消。按「接著匯入」會從中斷的地方繼續。'))
        if result.card_gone:
            left.append(tr('記憶卡讀不到了，可能已拔出。插回後按「重新尋找」，再接著匯入。'))
        for place, why in sorted(result.given_up.items()):
            left.append(tr(f'{tr(PLACES[place])}的磁碟已滿，後面的檔案沒有寫到那裡。') if why == 'full' else
                        tr(f'{tr(PLACES[place])}的磁碟中斷連線，後面的檔案沒有寫到那裡。'))
        if result.lost:
            left.append(tr('先前的匯入紀錄損壞，已另外保存；以前匯入過的檔案只能從目的地資料夾認出。'))
        return lines, left + self._left_on_card()
