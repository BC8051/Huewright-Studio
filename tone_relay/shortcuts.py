"""Studio 2.5: the keyboard, as in Lightroom.

Owner 2026-12-24: "many important shortcuts are missing, for example Delete to delete a photo; I want the
Lightroom shortcuts we commonly use to work in our software", and: follow what Lightroom already does, he is used
to it. The keys are those of Lightroom desktop (Adobe's list, helpx.adobe.com/lightroom-cc/using/keyboard-shortcuts,
read 2026-12-22); where Lightroom has a command this application lacked, the command is added here in its way
(flags, Delete with its confirmation and the Deleted list, full screen, the photo's information, Auto, Preferences).

Rules: a Lightroom key does what it does in Lightroom or nothing; every key is in COMMANDS, the one table the
actions, the menus and the overview are made from; a single letter or digit acts only while no text field has
the keyboard (a text field claims its keys before the window's shortcuts are looked at).
"""
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import sys
from time import time_ns

import numpy as np
from PySide6.QtCore import QFile, QItemSelectionModel, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import brush_wheel, capture_info
from .beside import TITLE as BESIDE_TITLE
from .failures import describe
from .i18n import LANGUAGES, exec_localized, listed as in_a_row, tr
from .photoshop_window import ProgramRow
from .sidecar import companions
from .widgets import label

# (name, group, title, keys, what it does with the window). Lightroom's keys unless noted.
COMMANDS = (
    ('grid', '檢視', '格狀檢視', ('G',), lambda w: w._set_gallery(True) if w.photos else None),
    ('detail', '檢視', '單張檢視', ('D',), lambda w: w._show_single()),
    ('edit_panel', '檢視', '編輯面板', ('E',), lambda w: w._show_edit_panel()),
    ('previous', '檢視', '上一張照片', ('Left',), lambda w: w._step_photo(-1)),
    ('next', '檢視', '下一張照片', ('Right',), lambda w: w._step_photo(1)),
    ('original', '檢視', '顯示原圖', ('\\',), lambda w: w._toggle_original()),
    ('zoom_toggle', '檢視', '切換縮放（符合視窗／100%）', ('Space',), lambda w: w._toggle_zoom()),
    # 3.1, not Lightroom's: three keys that have no meaning there (Adobe's list, as of 2026-12-27).
    ('eyes', '檢視', '只看眼睛（格狀）／到眼睛（單張）', ('Y',), lambda w: w.eyes.toggle()),
    ('next_face', '檢視', '下一張臉', ('N',), lambda w: w.eyes.next_face()),
    ('eye_developed', '檢視', '到眼睛，顯影後 100%', ('Shift+Y',), lambda w: w.eyes.show_developed()),
    # 3.2: Lightroom's key (Alt+C; Option+C on a Mac) for its Compare view.
    ('side_by_side', '檢視', '兩張並排比較', ('Alt+C',), lambda w: w.compare.toggle()),
    # 3.2: folds and opens the similar photos of the selected ones (group_view.py); S was free here.
    ('fold_similar', '檢視', '收合／展開相似照片', ('S',), lambda w: w.groups.toggle()),
    ('zoom_in', '檢視', '放大', ('Ctrl+=', 'Ctrl++'), lambda w: w._zoom_step(1)),
    ('zoom_out', '檢視', '縮小', ('Ctrl+-',), lambda w: w._zoom_step(-1)),
    ('full_screen', '檢視', '全螢幕', ('F',), lambda w: w._toggle_full_screen()),
    ('filmstrip', '檢視', '顯示／隱藏底部照片列', ('/',), lambda w: w.filmstrip_action.trigger()),
    ('photos_panel', '檢視', '顯示／隱藏照片面板', ('P',), lambda w: w.folder_action.trigger()),
    ('info', '檢視', '照片資訊', ('I',), lambda w: w._toggle_info()),
    ('clipping', '檢視', '亮暗溢位指示', ('J',), lambda w: w.clipping_toggle.toggle()),
    ('histogram', '檢視', '顯示／隱藏色階分布圖', ('Ctrl+0',), lambda w: w._toggle_histogram()),
    ('shortcuts', '檢視', '鍵盤快捷鍵', ('?', 'Shift+/'), lambda w: w._show_shortcuts()),
    *((f'rate{n}', '照片', f'評分 {n} 星' if n else '清除評分', (str(n),),
       (lambda n: lambda w: w._set_photo_mark(rating=n))(n)) for n in range(6)),
    ('pick', '照片', '標記為留用', ('Z',), lambda w: w._set_photo_mark(flag=1)),
    ('reject', '照片', '標記為排除', ('X',), lambda w: w._set_photo_mark(flag=-1)),
    ('unflag', '照片', '取消旗標', ('U',), lambda w: w._set_photo_mark(flag=0)),
    ('delete', '照片', '刪除照片', ('Delete', 'Backspace'), lambda w: w._delete_pressed()),
    # 3.2. Lightroom for the desktop has no key there; Shift+M was free in both programs' lists.
    ('virtual_copy', '照片', '建立虛擬副本', ('Shift+M',), lambda w: w._make_copies()),
    ('select_none', '照片', '取消選取', ('Ctrl+D',), lambda w: w.list.clearSelection()),
    ('add', '照片', '加入照片', ('Ctrl+Shift+I',), lambda w: w.open_photos()),
    ('auto', '編輯', '自動色調', ('Shift+A',), lambda w: w._auto_tone()),
    ('white_balance', '編輯', '白平衡選取工具', ('W',), lambda w: w._white_balance_tool()),
    ('crop', '編輯', '裁切', ('C',), lambda w: w._toggle_crop()),
    ('rotate_left', '編輯', '向左旋轉 90°', ('Ctrl+[',), lambda w: w._turn_photo(-1)),
    ('rotate_right', '編輯', '向右旋轉 90°', ('Ctrl+]',), lambda w: w._turn_photo(1)),
    ('heal', '工具', '修復筆刷', ('H',), lambda w: w._open_tool('heal')),
    ('brush', '工具', '筆刷遮罩', ('B',), lambda w: w._mask_brush()),
    ('linear', '工具', '線性漸層遮罩', ('L',), lambda w: w._new_mask('linear')),
    ('radial', '工具', '放射狀漸層遮罩', ('R',), lambda w: w._new_mask('radial')),
    ('brush_larger', '工具', '筆刷放大', (']',), lambda w: w._brush_size(1)),
    ('brush_smaller', '工具', '筆刷縮小', ('[',), lambda w: w._brush_size(-1)),
    ('feather_more', '工具', '羽化增加', ('Shift+]', '}'), lambda w: w._brush_feather(1)),
    ('feather_less', '工具', '羽化減少', ('Shift+[', '{'), lambda w: w._brush_feather(-1)),
    ('mask_overlay', '工具', '顯示／隱藏遮罩', ('O',), lambda w: w._toggle_mask_overlay()),
    ('panel_light', '面板', '亮度面板', ('Ctrl+1',), lambda w: w._open_fine('light')),
    ('panel_color', '面板', '顏色面板', ('Ctrl+2',), lambda w: w._open_fine('color')),
    ('panel_effects', '面板', '效果面板', ('Ctrl+3',), lambda w: w._open_fine('effects')),
    ('panel_detail', '面板', '細節面板', ('Ctrl+4',), lambda w: w._open_fine('detail')),
    ('presets', '面板', '預設集', ('Shift+P',), lambda w: w._rail_tool('presets')),
    ('preferences', '面板', '偏好設定', ('Ctrl+,',), lambda w: w._preferences()),
)
GROUPS = '檢視', '照片', '編輯', '工具', '面板'


def install(window, photos_menu=None, edit_menu=None, help_menu=None, view_menu=None):
    """Make the table's actions on the window. Returns {name: QAction}."""
    actions = {}
    for name, _, title, keys, run in COMMANDS:
        action = QAction(title, window)
        action.setShortcuts([QKeySequence(key) for key in keys])
        action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        action.triggered.connect(lambda _=False, run=run, name=name: _run(window, run, name))
        window.addAction(action)
        actions[name] = action
    window.key_actions = actions
    if photos_menu is not None:
        photos_menu.addSeparator()
        for name in ('pick', 'reject', 'unflag'):
            photos_menu.addAction(actions[name])
        photos_menu.addSeparator()
        photos_menu.addAction(actions['virtual_copy'])
        photos_menu.addAction(window.drop_copy_action)
        photos_menu.addSeparator()
        photos_menu.addAction(actions['delete'])
        photos_menu.addAction('已刪除的照片…', window._deleted_dialog)
    if edit_menu is not None:
        edit_menu.addSeparator()
        edit_menu.addAction(actions['auto'])
        edit_menu.addAction(actions['preferences'])
    if help_menu is not None:
        help_menu.addAction(actions['shortcuts'])
    if view_menu is not None:
        view_menu.addSeparator()
        for name in ('eyes', 'next_face', 'eye_developed', 'side_by_side', 'fold_similar'):
            view_menu.addAction(actions[name])
    return actions


def _run(window, run, name=''):
    if QApplication.activeModalWidget() is None and not window.compare.takes(name):     # (two photos side by side have some keys)
        run(window)


def listed(window):
    """[(group, title, keys shown as the platform writes them)] of every action of the window that has a key:
    the table's first, then the menus' own (group '其他')."""
    rows, seen = [], set()
    mine = getattr(window, 'key_actions', {})
    for name, group, _, _, _ in COMMANDS:
        action = mine.get(name)
        if action is not None:
            rows.append((group, action.text(), _keys(action)))
            seen.add(action)
    for action in window.findChildren(QAction):
        if action not in seen and action.shortcuts() and action.text():
            rows.append(('其他', action.text().replace('&&', '&'), _keys(action)))
    return rows


def _keys(action):
    return in_a_row(key.toString(QKeySequence.SequenceFormat.NativeText) for key in action.shortcuts())


def clashes(window):
    """Keys that two actions of the window share (Qt then runs neither): [(key, titles)]."""
    owners = {}
    for action in window.findChildren(QAction):
        for key in action.shortcuts():
            owners.setdefault(key.toString(), []).append(action.text())
    return [(key, titles) for key, titles in owners.items() if len(titles) > 1]


# What two fingers on a touchpad do (touchpad.py). Elsewhere than on a Mac a slide cannot be told from the wheel.
TOUCHPAD = '觸控板：兩指開合可放大或縮小照片。'
TOUCHPAD_MAC = '觸控板：兩指開合可放大或縮小照片，兩指滑動可移動放大後的照片。按住 ⌘ 滑動也能縮放（妙控滑鼠適用）。'


class ShortcutsDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle('鍵盤快捷鍵')
        layout = QVBoxLayout(self)
        rows = listed(window)
        table = QTableWidget(len(rows), 3)
        table.setHorizontalHeaderLabels([tr('分類'), tr('功能'), tr('快捷鍵')])
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for row, (group, title, keys) in enumerate(rows):
            for column, text in enumerate((tr(group), tr(title), keys)):
                table.setItem(row, column, QTableWidgetItem(text))
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table = table
        layout.addWidget(table)
        table.ensurePolished()
        table.resizeColumnToContents(0)
        table.resizeColumnToContents(2)
        # Wide enough for the longest command (the rows cannot be widened by the user: the command has what is left over).
        self.resize(max(560, sum(table.sizeHintForColumn(column) for column in range(3)) + 60), 640)
        layout.addWidget(label(TOUCHPAD_MAC if sys.platform == 'darwin' else TOUCHPAD, 'Meta', True))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('關閉')
        layout.addWidget(buttons)


class DeletedDialog(QDialog):
    """The photos deleted from the application, as Lightroom's Deleted list: restore them, or delete them for
    good, which here moves the files to the system's trash."""

    def __init__(self, window, deleted):
        super().__init__(window)
        self.setWindowTitle('已刪除的照片')
        self.resize(620, 460)
        layout = QVBoxLayout(self)
        layout.addWidget(label('這些照片已從清單刪除，檔案仍在硬碟上。可以還原，或永久刪除（檔案會移到系統的垃圾桶）。', 'Meta', True))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for path in sorted(deleted, key=lambda item: -deleted[item]):
            item = QListWidgetItem(f'{path.name}　—　{path.parent}' + ('' if os.path.exists(path) else tr('（檔案已不在）')))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.list.addItem(item)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.restore_button = QPushButton('還原')
        self.trash_button = QPushButton('永久刪除（移到垃圾桶）')
        close = QPushButton('關閉')
        self.choice = None
        self.restore_button.clicked.connect(lambda: self._finish('restore'))
        self.trash_button.clicked.connect(lambda: self._finish('trash'))
        close.clicked.connect(self.reject)
        self.list.itemSelectionChanged.connect(self._sync)
        for button in (self.restore_button, self.trash_button):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self._sync()

    def _sync(self):
        chosen = bool(self.list.selectedItems())
        self.restore_button.setEnabled(chosen)
        self.trash_button.setEnabled(chosen)

    def paths(self):
        return [Path(item.data(Qt.ItemDataRole.UserRole)) for item in self.list.selectedItems()]

    def _finish(self, choice):
        self.choice = choice
        self.accept()


class PreferencesDialog(QDialog):
    """The switches that were spread over the menus, in one place (Lightroom: Preferences, Ctrl+,)."""

    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle('偏好設定')
        form = QFormLayout(self)
        form.setContentsMargins(18, 16, 18, 14)
        self.language = QComboBox()
        for code, title in LANGUAGES:
            self.language.addItem(title, code)
        self.language.setCurrentIndex(max(0, self.language.findData(window.language)))
        self.export = QComboBox()
        self.export.addItem('簡潔（Lightroom 式）', 'simple')
        self.export.addItem('經典（多種格式）', 'classic')
        self.export.setCurrentIndex(max(0, self.export.findData(window.settings.value('export/interface', 'simple', type=str))))
        self.fast = QCheckBox('富士 RAW 快速顯影（放大與匯出較快）')
        self.fast.setChecked(window.xtrans_fast_action.isChecked())
        self.parallel = QCheckBox('鏡頭模糊平行處理（依可用記憶體自動調整）')
        self.parallel.setChecked(window.lens_parallel_action.isChecked())
        self.confirm = QCheckBox('刪除照片前先確認')
        self.confirm.setChecked(window.settings.value('delete/confirm', True, type=bool))
        form.addRow(label('語言'), self.language)
        form.addRow(label('匯出介面'), self.export)
        self.editor = ProgramRow(window.settings)
        form.addRow(label('修圖程式'), self.editor)
        self.beside = QCheckBox(BESIDE_TITLE)
        self.beside.setToolTip('RAW 是「DSCF0001.xmp」，其他照片是「DSCF0001.JPG.xmp」。照片複製到別的電腦時一起帶走，'
                               '編輯、評分、旗標和標籤就會跟著走。原始照片不會被改動。虛擬副本不在裡面，只存在這台電腦。')
        self.beside.setChecked(window._beside_on())
        for box in (self.beside, self.fast, self.parallel, self.confirm):
            form.addRow(box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('確定')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


# ---- the photo's information ----------------------------------------------------------------------------------------

def photo_info(path, found=None):
    """Camera, lens, exposure and date of a photo file as text ({} when it says nothing), from `capture_info`.
    `found`: its `CaptureInfo` where the caller has it; the file is read without."""
    found = capture_info.read(path) if found is None else found
    info = {'camera': found.camera, 'lens': found.lens, 'date': capture_info.taken_text(found.taken),
            'focal': capture_info.focal_text(found.focal), 'aperture': capture_info.aperture_text(found.aperture),
            'shutter': capture_info.shutter_text(found.shutter), 'iso': capture_info.iso_text(found.iso)}
    return {key: value for key, value in info.items() if value}


def info_text(path, size=None, found=None):
    info = photo_info(path, found)
    lines = [' · '.join(part for part in (info.get('camera'), info.get('lens')) if part),
             ' · '.join(info[key] for key in ('focal', 'aperture', 'shutter', 'iso') if key in info),
             ' · '.join(part for part in (info.get('date'), f'{size[0]} × {size[1]}' if size else '') if part),
             Path(path).name]
    return '\n'.join(line for line in lines if line)


# ---- Auto ------------------------------------------------------------------------------------------------------------

def auto_tone(image):
    """Tone settings for a photo from its own histogram, for Shift+A: {setting: value} in the units of the grade
    (exposure in stops, the others -1..1). `image`: the developed frame, 16-bit sRGB. Not Lightroom's Auto (which is
    a trained model): a plain rule - bring the median towards middle grey by part of the way, open shadows that
    sit near black, hold highlights that sit near white, set the black and white points near the ends."""
    sample = image[::4, ::4].astype(np.float32) / 65535.
    light = sample @ np.array([.2126, .7152, .0722], np.float32)
    low, dark, middle, bright, high = (float(v) for v in np.percentile(light, [.5, 5, 50, 95, 99.5]))
    linear = lambda v: v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    exposure = float(np.clip(.6 * np.log2(linear(.46) / max(linear(middle), 1e-4)), -1.5, 1.5))
    gain = 2. ** exposure
    after = lambda v: min(1., (gain * linear(v)) ** (1 / 2.2))          # where a level lands, roughly
    result = {
        'exposure': exposure,
        'highlights': -np.clip((after(high) - .93) * 6, 0, .6),
        'shadows': np.clip((.10 - after(dark)) * 5, 0, .5),
        'whites': np.clip((.97 - after(high)) * .8, -.2, .25),
        'blacks': -np.clip((after(low) - .02) * 1.2, -.15, .25),
        'contrast': np.clip((.5 - (after(bright) - after(dark))) * .5, 0, .2),
    }
    result = {name: round(float(value), 2) + 0. for name, value in result.items()}       # + 0.: no negative zero
    return result


# ---- the window's side -----------------------------------------------------------------------------------------------

class LightroomCommands:
    """What the keys of COMMANDS do, for MainWindow (mixed into it)."""

    @staticmethod
    def _click(button):
        if button.isEnabled() and button.isVisibleTo(button.window()):
            button.click()

    def _show_edit_panel(self):
        if self.gallery_open:
            self._set_gallery(False)
        if not self.editor_action.isChecked():
            self._set_panel_preference('editor', True)
        self._change_page(1)

    def _step_photo(self, delta):
        if not self.photos:
            return
        row = self.list.currentRow()
        row = max(0, min(len(self.photos) - 1, (row if row >= 0 else 0) + delta))
        self.list.setCurrentRow(row, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _toggle_original(self):
        if not self.gallery_open and not self.eyes.single and self.current is not None:
            self._set_view(2 if self.canvas.mode == 'before' else 0)

    def _toggle_zoom(self):
        canvas = self.canvas
        if self.eyes.single:                    # (the eye view is a zoom too: back to the whole photo)
            self.eyes.leave()
            return
        if self.gallery_open or canvas.before.isNull():
            return
        if canvas.zoom == 1. and not canvas.one_to_one:
            canvas.actual_size()
        else:
            canvas.fit()

    def _zoom_step(self, direction):
        if self.eyes.single:
            self.eyes.view.zoom_step(direction)
        elif not self.gallery_open and not self.canvas.before.isNull():
            self.canvas.zoom_to(self.canvas.zoom * 1.19 ** (2 * direction))

    def _toggle_full_screen(self):
        """Lightroom's F: the photo alone on the whole screen; F again brings the window back."""
        if self.isFullScreen():
            before = getattr(self, '_before_full_screen', (False, False))
            self._set_focus_view(before[1])
            self.showMaximized() if before[0] else self.showNormal()
        else:
            self._before_full_screen = self.isMaximized(), self.focus_mode
            self._set_focus_view(True)
            self.showFullScreen()

    def _with_photo(self, take_up):
        """Take a tool up by its key: at once, or, while the photo is still being opened (the key was pressed in
        the grid, or right after going to the next photo), as soon as it is there. The key did nothing then."""
        shot = self.current
        if shot is not None and shot.photo is None and shot not in self.load_failed and not self.gallery_open:
            self.tool_waiting = shot, take_up
        else:
            take_up()

    def _take_up_waiting_tool(self, shot):
        """The photo is there: the tool whose key was pressed meanwhile (see `_with_photo`)."""
        waiting, self.tool_waiting = self.tool_waiting, None
        if waiting is not None and waiting[0] is shot and self.current is shot and self.pages.currentIndex() in (1, 9):
            waiting[1]()

    def _new_mask(self, kind):
        self._open_fine('mask')
        self._with_photo(lambda: self._add_mask(kind))

    def _add_mask(self, kind):
        index = self.light_kind.findData(kind)
        if index >= 0:
            self.light_kind.setCurrentIndex(index)
        if self.add_light_button.isEnabled() and self.mask_page.shown():   # (3.3: the button itself is out of sight)
            self._arm_light_mask(not self.add_light_button.isChecked(), False)

    def _white_balance_tool(self):
        """Lightroom's W, wherever the panel is: the picker is a button of 顏色, and with that section closed or
        another page open the key did nothing."""
        self.eyes.leave()
        if not self.neutral_button.isVisibleTo(self) or self.gallery_open or not self.editor_action.isChecked():
            self._open_fine('color')
        self._with_photo(lambda: self._click(self.neutral_button))

    def _mask_brush(self):
        """Lightroom's B: the mask brush (2.8; before there was one the key opened the removal brush, which is H's
        page): of the chosen component when that is a brush, else a new mask."""
        self._open_fine('mask')

        def take_up():
            shape = self._light_shape()
            if shape is not None and shape.kind == 'brush':
                self._arm_light_brush(True)
            else:
                self._add_mask('brush')
        self._with_photo(take_up)

    def _toggle_histogram(self):
        """The graph over the adjustments with what stands under it, and the one of the colour match page. (The key asked the second one, which
        is out of sight on the edit page, whether it was visible: nothing happened there.)"""
        shown = self.scopes.isHidden()
        for widget in (self.scopes, self.capture_line, self.scope_picker, self.histogram):
            widget.setVisible(shown)
        self.fuji_panel.place()

    def _brush_size(self, direction):
        # (2.8: the mask brush's size while that brush is in use; 3.3: of whichever brush is held)
        if brush_wheel.size(self, direction):
            return
        knob = self.light_brush_size if self.canvas.brush == 'light' else self.removal.radius
        if knob is self.light_brush_size or (knob.isVisibleTo(self) and knob.isEnabled()):
            step = max(1, round(knob.value * .12))
            knob.slider.setValue(knob.value + direction * step)

    def _brush_feather(self, direction):
        """Shift+[ / ]: the feather of the tool in use: the healing brush's when its panel is open, else the
        selected mask's. 3.3: first that of the brush that is held (the lens-blur brush has one too)."""
        if brush_wheel.feather(self, direction):
            return
        for knob, step in ((self.removal.feather, 1), (self.light_feather, 5)):
            if knob.isVisibleTo(self) and knob.isEnabled():
                knob.slider.setValue(knob.slider.value() + direction * step)
                return

    def _toggle_mask_overlay(self):
        if self.show_light_range.isEnabled():
            self.show_light_range.toggle()

    def _show_shortcuts(self):
        exec_localized(ShortcutsDialog(self))

    # ---- the photo's information (I) ----
    def _toggle_info(self):
        if self.eyes.single:                    # (the panel lies on the photo, which is not shown now)
            return
        panel = getattr(self, 'info_label', None)
        if panel is None:
            panel = self.info_label = QLabel(self.canvas)
            panel.setObjectName('PhotoInfo')
            panel.setStyleSheet('QLabel#PhotoInfo { background: rgba(16, 17, 19, 205); color: #f3efe9; padding: 9px 12px;'
                                ' border: 1px solid #3a3d40; border-radius: 6px; font-size: 12px; }')
            panel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            panel.setTextFormat(Qt.TextFormat.PlainText)
            panel.move(14, 14)
            panel.hide()
            self.capture_line.changed.connect(self._refresh_info)       # another photo, or its numbers have come
        panel.setVisible(panel.isHidden())      # isHidden: the panel's own state, also while the canvas is away
        self._refresh_info()

    def _refresh_info(self):
        panel = getattr(self, 'info_label', None)
        if panel is None or panel.isHidden() or self.eyes.single:       # (read again when the photo is shown)
            return
        row = self.list.currentRow()        # the photo being opened; `current` follows once it is loaded
        shot = self.photos[row] if 0 <= row < len(self.photos) else self.current
        if shot is None:
            panel.setText('')
        else:
            size = getattr(shot.photo, 'size', None) if shot.photo is not None else None
            # (never read here: the line under the histogram has asked for it, and says when it is there)
            found = capture_info.remembered(shot.file) or capture_info.EMPTY
            panel.setText(info_text(shot.file, tuple(size) if size else None, found))
        panel.adjustSize()

    # ---- Delete, as in Lightroom ----
    def _deleted_paths(self):
        if getattr(self, '_deleted_cache', None) is None:
            try:
                self._deleted_cache = set(self.catalog.deleted(1.)) if self.catalog is not None else set()
            except Exception:           # an unreadable catalog must not keep a folder from opening
                return set()            # (asked again the next time)
        return self._deleted_cache

    def _note_deleted(self, paths, when):
        """Put photos among the deleted ones in the catalog, or take them out (`when` None). False, and the user
        is told, when the catalog cannot be written: the list must not say what the next session will not know."""
        if self.catalog is not None:
            try:
                self.catalog.set_deleted(paths, when, 1.)
            except (sqlite3.Error, OSError) as error:
                self._alert('無法儲存本機照片設定', describe(error))
                return False
        if when is None:
            self._deleted_paths().difference_update(paths)
        else:
            self._deleted_paths().update(paths)
        return True

    def _delete_photos(self):
        """Lightroom's Delete: after a confirmation the photos leave the list for the Deleted list, from which
        they can be restored. The files are not touched (Lightroom's are in its cloud; ours are the user's
        originals on disk): only 'delete for good' in the Deleted list moves a file, to the system's trash.
        In an album (3.2) the key takes the photos out of it, as in Lightroom Classic, and deletes nothing."""
        if self.album is not None:
            self._take_from_album()
            return
        selected, copies = self._selected_apart()
        if not selected:                    # (3.2: only virtual copies, which are deleted for themselves)
            self._delete_copies(copies)
            return
        if self.batch_job is not None or self.export_job is not None:
            return
        if self.settings.value('delete/confirm', True, type=bool):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(tr('刪除照片'))
            box.setText(tr(f'刪除 {len(selected)} 張照片？'))
            box.setInformativeText(tr('照片會從清單移到「已刪除」，硬碟上的檔案不會被刪除。'
                                      '之後可以在「照片 › 已刪除的照片」還原，或在那裡永久刪除。')
                                   + ('\n' + tr('它們的虛擬副本會一起離開清單，還原時一起回來。')
                                      if any(self._copies_of(shot.path) for shot in selected) else '')
                                   + ('\n' + tr(f'另外選取的 {len(copies)} 個虛擬副本會刪除，可以用復原取回。') if copies else '')
                                   + ('\n' + tr(f'收合在相似組裡的 {away} 張不會刪除，會留在清單裡。')
                                      if (away := self.groups.away(selected)) else ''))
            delete = box.addButton(tr('刪除照片'), QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(tr('取消'), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(delete)
            box.exec()
            if box.clickedButton() is not delete:
                return
        paths = [shot.path for shot in selected]
        if not self._note_deleted(paths, time_ns()):
            return
        if copies:
            self._drop_copies(copies)
        self._remove_selected()
        self._message(f'已刪除 {len(paths)} 張照片，可在「已刪除的照片」還原')

    def _deleted_dialog(self):
        if self.catalog is None:
            return
        try:
            deleted = self.catalog.deleted(1.)
        except (sqlite3.Error, OSError) as error:
            self._alert('無法讀取已刪除的照片', describe(error))
            return
        dialog = DeletedDialog(self, deleted)
        if exec_localized(dialog) != QDialog.DialogCode.Accepted or not dialog.paths():
            return
        paths = dialog.paths()
        if dialog.choice == 'restore':
            self._restore_deleted(paths)
        elif dialog.choice == 'trash':
            self._trash_deleted(paths)

    def _restore_deleted(self, paths):
        if not self._note_deleted(paths, None):
            return
        for hidden in self.folder_hidden.values():
            hidden.difference_update(paths)
        self._copies_back(paths)
        back = [path for path in paths if path in self.photo_index and self.folder is not None
                and path.parent == self.folder and path not in self.display_paths]
        if back:
            self._display_photos(self._ordered(self._with_copies(
                sorted((*self.display_paths, *back), key=lambda path: path.name.casefold()))))
        elif self.album is not None:
            self._open_album(self.album, quiet=True)
        elif self.folder is None:           # photos that were added one by one: add them again
            again = [str(path) for path in paths if os.path.exists(path)]
            if again:
                self.add_files(again)
        self._message(f'已還原 {len(paths)} 張照片')

    def _trash_deleted(self, paths):
        answer = QMessageBox.question(
            self, tr('永久刪除'), tr(f'把 {len(paths)} 個檔案移到系統的垃圾桶？') + '\n'
            + tr('這會把原始檔從資料夾移走；需要時可以從垃圾桶拿回來。'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        gone, failed = [], []
        for path in paths:
            # (gone: only when its folder is there and it is not; a disk that is not connected keeps its photos here)
            settings = companions(path)     # (3.1: its settings go with it)
            if QFile.moveToTrash(str(path)) or (os.path.isdir(path.parent) and not os.path.lexists(path)):
                gone.append(path)
                for file in settings:
                    QFile.moveToTrash(str(file))
            else:
                failed.append(path)
        if not self._note_deleted(gone, None):      # (they stay in the list; the files are in the trash)
            return
        self._message(f'已把 {len(gone)} 個檔案移到垃圾桶' if not failed
                      else f'已把 {len(gone)} 個檔案移到垃圾桶，{len(failed)} 個移不了')

    # ---- Auto (Shift+A) ----
    def _auto_tone(self):
        shot = self.current
        if shot is None or shot.photo is None or self.gallery_open:
            return
        self.eyes.leave()               # (3.1: to be seen on the photo, not on the camera's JPEG)
        values = auto_tone(shot.photo.image)
        if self._change_photo('自動色調', grade=replace(shot.grade, **values)):
            self._sync()
            self._queue_preview()

    # ---- Preferences (Ctrl+,) ----
    def _preferences(self):
        dialog = PreferencesDialog(self)
        if exec_localized(dialog) != QDialog.DialogCode.Accepted:
            return
        self.settings.setValue('export/interface', dialog.export.currentData())
        self.settings.setValue('delete/confirm', dialog.confirm.isChecked())
        self._set_beside(dialog.beside.isChecked())
        dialog.editor.store()
        for box, action in ((dialog.fast, self.xtrans_fast_action), (dialog.parallel, self.lens_parallel_action)):
            if box.isChecked() != action.isChecked():
                action.trigger()
        if dialog.language.currentData() != self.language:
            self._select_language(dialog.language.currentData())

    # ---- Ctrl+E ----
    def _export_previous(self):
        """Lightroom's export with the previous settings: no dialog once an export has been set up."""
        self.export_quietly = self.settings.value('export/done', False, type=bool)
        self._export()
        self.export_quietly = False     # (nothing to export: the next export must not go out without its dialog)
