"""The panel 步驟與快照 (3.2, 4-5): the steps of the history to go to, and the named snapshots of the photo that is shown.

It shares the column at the left edge with the folders (Lightroom Classic has both lists there; the row of tools at the right
edge has no room for one more at the smallest height of the window).

The steps are those of `undo_history` and `redo_history`: one row for the session and for all photos, the newest on top. A list of
the shown photo's steps alone would not say what a click does: going back three of them takes back what was done on other
photos in between as well, as Ctrl+Z does. So all are there, those of other photos quieter and with the name of the photo.

A snapshot is kept in the catalog (snapshots.py); to apply one is a step like any other. Going through the steps:
history_steps.py."""
from datetime import datetime
import logging

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QFrame, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QStackedWidget,
                               QStyle, QStyledItemDelegate, QStyleOptionButton, QStylePainter, QToolTip, QVBoxLayout)

from .adobe import xml_text
from .edit_state import EditSettings, _key
from .history_steps import HistorySteps
from .i18n import exec_localized, set_tooltip, tr
from .widgets import label

TITLE = '步驟與快照'
MAKE = '建立快照'
ONLY_HERE = '快照只存在這台電腦的編輯目錄裡，不會寫進照片旁邊的設定檔（XMP）。評分、旗標和標籤不在快照裡。'
PAGE = 'workspace/side'                 # the setting: which of these the left column has
PAGES = 'folders', 'steps', 'albums'    # (album_panel.py)
NOTE, STATE, ENTRY = (Qt.ItemDataRole.UserRole + role for role in (1, 2, 3))
NOW, DONE, UNDONE = range(3)            # STATE of a step
START = object()                        # ENTRY of the row before the first step

INK, QUIET, FADED = QColor('#e4e4e4'), QColor('#9a9da0'), QColor('#6a6d71')
MARK, MARKED, HOVER = QColor('#e8a33d'), QColor('#34302a'), QColor('#292b2f')

_LOG = logging.getLogger(__name__)


class Rows(QStyledItemDelegate):
    """A title and under it, smaller, whose it is. The place the history is at has a bar."""

    def sizeHint(self, option, index):
        return QSize(60, 38 if index.data(NOTE) else 25)

    def paint(self, painter, option, index):
        painter.save()
        box, state, note = option.rect.adjusted(0, 0, 0, -1), index.data(STATE), index.data(NOTE)
        if state == NOW:
            painter.fillRect(box, MARKED)
            painter.fillRect(QRect(box.left(), box.top(), 3, box.height()), MARK)
        elif option.state & QStyle.StateFlag.State_MouseOver and option.state & QStyle.StateFlag.State_Enabled:
            painter.fillRect(box, HOVER)
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setPen(MARK)
            painter.drawRect(box.adjusted(0, 0, -1, 0))
        font = QFont(option.font)
        painter.setFont(font)
        faded = state == UNDONE or not option.state & QStyle.StateFlag.State_Enabled
        painter.setPen(FADED if faded else QUIET if index.data(ENTRY + 1) else INK)
        text = box.adjusted(9, 0, -5, 0)
        if note:
            text.setHeight(22)
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextSingleLine,
                         painter.fontMetrics().elidedText(index.data(Qt.ItemDataRole.DisplayRole), Qt.TextElideMode.ElideRight, text.width()))
        if note:
            font.setPixelSize(10)
            painter.setFont(font)
            painter.setPen(FADED if faded else QUIET)
            text.translate(0, 17)
            text.setHeight(16)
            painter.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextSingleLine,
                             painter.fontMetrics().elidedText(note, Qt.TextElideMode.ElideMiddle, text.width()))
        painter.restore()


class ShortButton(QPushButton):
    """A button of the narrow column: in a language, or with fonts, that need more room than there is its text is shortened, and the
    tip begins with the whole of it. (It asked for its width before, and the column with it.)"""

    def shown_text(self):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        room = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self).width()
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, room)

    def minimumSizeHint(self):
        return QSize(60, super().minimumSizeHint().height())

    def paintEvent(self, _event):
        painter, option = QStylePainter(self), QStyleOptionButton()
        self.initStyleOption(option)
        option.text = self.shown_text()
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self.shown_text() != self.text():
            QToolTip.showText(event.globalPos(), '\n'.join(filter(None, (self.text(), self.toolTip()))), self)
            return True
        return super().event(event)


def make_rows(name):
    rows = QListWidget()
    rows.setObjectName('Steps')
    rows.setAccessibleName(name)
    rows.setItemDelegate(Rows(rows))
    rows.setMouseTracking(True)
    rows.setFrameShape(QFrame.Shape.NoFrame)
    rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    rows.setSelectionMode(QListWidget.SelectionMode.NoSelection)        # (what is marked is where the history is)
    rows.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    rows.setStyleSheet('QListWidget#Steps { background: transparent; border: 0; }')
    return rows


class HistoryPanel(HistorySteps):
    """Part of the main window."""

    # ---- the column at the left edge ----
    def _build_steps(self, folders):
        """The folders' panel, and this one in its place when it is asked for."""
        panel = QFrame()
        panel.setObjectName('Side')
        column = QVBoxLayout(panel)
        column.setContentsMargins(12, 14, 8, 12)
        column.setSpacing(7)
        column.addWidget(label('快照', 'Section'))
        self.snapshot_button = ShortButton(MAKE + '…')
        self.snapshot_button.clicked.connect(self._make_snapshot)
        set_tooltip(self.snapshot_button, ONLY_HERE)
        column.addWidget(self.snapshot_button)
        self.snapshot_note = label('快照用一個名字記住照片現在的編輯，隨時可以回來。', 'Meta', True)
        column.addWidget(self.snapshot_note)
        self.snapshot_rows = make_rows('快照')
        self.snapshot_rows.itemClicked.connect(lambda item: self._apply_snapshot(item.data(ENTRY)))
        self.snapshot_rows.itemActivated.connect(self._row_activated)
        self.snapshot_rows.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.snapshot_rows.customContextMenuRequested.connect(self._snapshot_menu)
        column.addWidget(self.snapshot_rows)
        column.addSpacing(6)
        column.addWidget(label('編輯步驟', 'Section'))
        self.step_note = label('做過的編輯會一步一步列在這裡，點一下就回到那一步。', 'Meta', True)
        column.addWidget(self.step_note)
        self.step_rows = make_rows('編輯步驟')
        self.step_rows.itemClicked.connect(self._step_clicked)
        self.step_rows.itemActivated.connect(self._row_activated)
        column.addWidget(self.step_rows, 1)
        column.addStretch(0)
        self.snapshot_rows.hide()
        self.step_rows.hide()

        self.side = QStackedWidget()
        self.side.setMinimumWidth(folders.minimumWidth())
        self.side.setMaximumWidth(folders.maximumWidth())
        self.side.addWidget(folders)
        self.side.addWidget(panel)
        self.side.addWidget(self._build_album_page())
        kept = self.settings.value(PAGE)
        self.side.setCurrentIndex(PAGES.index(kept) if kept in PAGES else 0)
        self.snapshots_known = {}           # path -> [Snapshot] as read last
        self.snapshots_stale = set()        # photos whose snapshots are exchanged with their next save
        self.steps_shown = None             # what the list of the steps was made from
        self.steps_timer = QTimer(self)
        self.steps_timer.setSingleShot(True)
        self.steps_timer.timeout.connect(self._show_steps)
        self.left_rail.buttons['steps'].clicked.connect(self._show_side_steps)
        self.left_rail.buttons['folders'].clicked.connect(lambda _on: self._side_page(0))
        self.left_rail.buttons['albums'].clicked.connect(self._show_albums)
        set_tooltip(self.left_rail.buttons['albums'], '相簿：收集各資料夾的照片')
        set_tooltip(self.left_rail.buttons['steps'], '編輯步驟與快照')
        return self.side

    def _build_step_actions(self, edit_menu, view_menu):
        edit_menu.addSeparator()
        self.snapshot_action = edit_menu.addAction(MAKE + '…', self._make_snapshot)
        view_menu.addAction(TITLE, self._show_side_steps)
        self.folder_action.triggered.connect(lambda on: self._side_page(0) if on else None)     # (F7 is for the folders)

    def _show_side(self, name, on):
        if on:
            self._side_page(PAGES.index(name))
        self._set_panel_preference('folders', on)

    def _show_side_steps(self, on=True):
        self._show_side('steps', on)

    def _side_page(self, index):
        self.side.setCurrentIndex(index)
        self.settings.setValue(PAGE, PAGES[index])
        self._sync_side()

    def _sync_side(self):
        """Which of them the column has is said by the buttons beside it."""
        shown, page = self.side.isVisibleTo(self), PAGES[self.side.currentIndex()]
        for key in PAGES:
            button = self.left_rail.buttons[key]
            if button.isChecked() != (shown and key == page):
                button.setChecked(shown and key == page)
        self._give_waiting()
        if page == 'steps':
            set_tooltip(self.edge_left, tr('隱藏步驟與快照' if shown else '顯示步驟與快照'))
        elif page == 'albums':
            set_tooltip(self.edge_left, tr('隱藏相簿' if shown else '顯示相簿'))
        self._steps_changed()

    def _steps_open(self):
        return self.side.currentIndex() == 1 and self.side.isVisibleTo(self)

    def _steps_changed(self):
        """The history or the photo has changed (asked at every move of a slider): the lists follow in a moment, once."""
        if self.parts_waiting and self.current in self.parts_waiting:
            QTimer.singleShot(0, self, self._parts_shown)
        if hasattr(self, 'steps_timer') and self._steps_open() and not self.steps_timer.isActive():
            self.steps_timer.start(0)

    # ---- the steps ----
    def _show_steps(self):
        if self.closing or self.closed or not self._steps_open():
            return
        undone, redone, idle = self.undo_history, self.redo_history, self.batch_job is None
        self.step_rows.setEnabled(idle)
        self.snapshot_rows.setEnabled(idle)
        self.snapshot_button.setEnabled(idle and self.current is not None and self.catalog is not None and self.catalog.has_prints)
        now = (self.current, self.language, len(undone), tuple(map(id, undone)), tuple(map(id, redone)))
        if now == self.steps_shown:
            return
        other = self.steps_shown is None or self.steps_shown[:2] != now[:2]
        self.steps_shown = now
        self._fill_steps([*((step, UNDONE) for step in redone), *((step, DONE) for step in reversed(undone))])
        if other:
            self._fill_snapshots()
            self._look_for_snapshots()

    def _fill_steps(self, steps):
        rows, held = self.step_rows, self.step_rows.verticalScrollBar().value()
        rows.clear()
        self.step_note.setVisible(not steps)
        rows.setVisible(bool(steps))
        if not steps:
            return
        first = '最早可以退回的樣子' if len(steps) >= self.undo_history.maxlen else '一開始的樣子'
        place, marked = len(self.redo_history), None
        for index, (step, state) in enumerate((*steps, (START, DONE))):
            title, note, elsewhere = (tr(first), '', False) if step is START else self._about_step(step)
            item = QListWidgetItem(title)
            state = NOW if index == place else state
            for role, value in ((NOTE, note), (STATE, state), (ENTRY, step), (ENTRY + 1, elsewhere and state != NOW)):
                item.setData(role, value)
            item.setToolTip('\n'.join(filter(None, (title, note, tr('已復原，點一下就重做到這裡') if state == UNDONE else ''))))
            rows.addItem(item)
            marked = item if state == NOW else marked
        rows.verticalScrollBar().setValue(held)
        rows.scrollToItem(marked)

    def _about_step(self, step):
        """(its name, whose it is when that is not the shown photo alone, whether it was only elsewhere)."""
        if not step.changes:                # (a step of an album: album_panel.AlbumStep)
            return tr(step.title), getattr(step, 'name', ''), False
        shots = list(dict.fromkeys(change.shot for change in step.changes))
        here = self.current in shots
        note = '' if here and len(shots) == 1 else tr(f'共 {len(shots)} 張照片') if len(shots) > 1 else shots[0].title if shots else ''
        return tr(step.title), note, not here

    def _step_clicked(self, item):
        step = item.data(ENTRY)
        if item.data(STATE) != NOW:
            self._go_to_step(None if step is START else step)

    def _row_activated(self, item):
        """Return on a row of the keyboard; a double click has been two clicks already."""
        if item.listWidget().hasFocus():
            item.listWidget().itemClicked.emit(item)

    # ---- the snapshots of the photo that is shown ----
    def _look_for_snapshots(self):
        shot, catalog = self.current, self.catalog
        if shot is None or catalog is None:
            return

        def read(known, error):
            if error:
                _LOG.warning('The snapshots were not read: %s', error[:200])
                return
            self.snapshots_known[shot.path] = known
            while len(self.snapshots_known) > 200:
                self.snapshots_known.pop(next(iter(self.snapshots_known)))
            if self.current is shot:
                self._fill_snapshots()
        self._job(lambda _: catalog.snapshots(shot.path), read, busy=False)

    def _fill_snapshots(self):
        known = self.snapshots_known.get(self.current.path, ()) if self.current is not None else ()
        rows = self.snapshot_rows
        rows.clear()
        self.snapshot_note.setVisible(not known)
        rows.setVisible(bool(known))
        for one in known:
            item = QListWidgetItem(one.name)
            when = datetime.fromtimestamp(one.made / 1e9).strftime('%Y-%m-%d %H:%M')
            for role, value in ((NOTE, '' if when in one.name else when), (STATE, DONE), (ENTRY, one)):
                item.setData(role, value)
            item.setToolTip(f'{one.name}\n{when}\n' + tr('點一下套用，按右鍵可以重新命名或刪除'))
            rows.addItem(item)
        wanted = sum(rows.sizeHintForRow(row) for row in range(min(len(known), 5)))
        rows.setFixedHeight(wanted + 2 * rows.frameWidth())

    def _store_snapshot(self, work, done, quiet=False):
        """`work(catalog)` on the thread of the catalog's saves; `done(what it gave)` when it is stored. A closing window waits.
        `quiet`: the user has not asked for it."""
        catalog = self.catalog

        def complete(result, error):
            self.save_jobs.discard(key)
            if error:
                asking, self.close_asking = self.close_asking, True         # (a closing window stays until this is read)
                try:
                    self._alert('無法儲存快照', error)
                finally:
                    self.close_asking = asking
            elif not self.closing:
                done(result)
                self._look_for_snapshots()
        key = (self._quiet_job if quiet else self._job)(lambda _: work(catalog), complete, busy=False, pool=self.save_pool)
        self.save_jobs.add(key)

    def _ask_name(self, title, name):
        """The name the user gives, or '' when he does not."""
        text, accepted = QInputDialog.getText(self, tr(title), tr('快照的名稱') + '\n\n' + tr(ONLY_HERE), text=name)
        return xml_text(text).strip()[:80].rstrip() if accepted else ''

    def _make_snapshot(self):
        shot = self.current
        if shot is None or shot.signature is None or self.catalog is None or not self.catalog.has_prints or self.batch_job is not None:
            return
        self._let_go()
        self._commit_crop()
        self._finish_drag_edit()
        name = self._ask_name(MAKE, datetime.now().strftime('%Y-%m-%d %H:%M'))
        if not name:
            return
        self._read_external_settings(shot)
        state, path, signature = EditSettings.from_edit(shot), shot.path, shot.signature

        def made(_):
            self.catalogued.add(shot.file)
            self._prints_soon([path])
            self._message(f'已建立快照「{name}」')
        self._store_snapshot(lambda catalog: catalog.add_snapshot(path, signature, name, state), made)

    def _apply_snapshot(self, one):
        """The edits of a snapshot, as one step of the history."""
        shot, catalog = self.current, self.catalog
        if shot is None or catalog is None or self.batch_job is not None:
            return

        def read(result, error):
            if self.closing or self.closed or self.current is not shot or self.batch_job is not None:
                return
            if error:
                self._alert('無法讀取快照', error)
            elif result is None:
                self._message('這個快照已經不在了')
                self._look_for_snapshots()
            else:
                self._take_settings(shot, one.name, *result)

        def work(_):
            try:
                return catalog.snapshot_state(shot.path, one.made)
            except (KeyError, TypeError, AttributeError) as error:      # (a damaged record: what it says is for a programmer)
                raise ValueError('這個快照的內容已損壞，無法讀取。') from error
        self._job(work, read, busy=False)

    def _take_settings(self, shot, name, state, newer):
        from .desktop import PhotoChange
        self._let_go()
        self._commit_crop()
        self._finish_drag_edit()
        self._read_external_settings(shot)
        self._invalidate_match(shot)
        change = PhotoChange.apply(shot, **state.changes(), reference_epoch=-1)
        if change is None or not change.after.keys() - {'reference_epoch'}:
            self._message('這個快照和現在的編輯相同')
            return
        shot.settings_ready = True
        self._record_edit(f'快照：{name}', (change,))
        self._sync()
        if newer:
            self._tell_newer(shot)
        if shot.photo is not None:
            if shot.portrait.in_use:
                self._request_detection()
            self._queue_preview(1)
        self._message(f'已套用快照：{name}')

    def _snapshot_menu(self, position):
        item = self.snapshot_rows.itemAt(position)
        if item is None or self.batch_job is not None:
            return
        one, menu = item.data(ENTRY), QMenu(self.snapshot_rows)
        menu.addAction('套用', lambda: self._apply_snapshot(one))
        menu.addAction('重新命名…', lambda: self._rename_snapshot(one))
        menu.addSeparator()
        menu.addAction('刪除…', lambda: self._delete_snapshot(one))
        exec_localized(menu, self.snapshot_rows.viewport().mapToGlobal(position))

    def _rename_snapshot(self, one):
        shot = self.current
        name = self._ask_name('重新命名快照', one.name) if shot is not None else ''
        if name and name != one.name:
            self._store_snapshot(lambda catalog: catalog.rename_snapshot(shot.path, one.made, name), lambda _: None)

    def _delete_snapshot(self, one):
        shot = self.current
        if shot is None or not self._ask_delete_snapshot(one.name):
            return
        self._store_snapshot(lambda catalog: catalog.delete_snapshot(shot.path, one.made),
                             lambda _: self._message(f'已刪除快照「{one.name}」'))

    def _ask_delete_snapshot(self, name):
        box = QMessageBox(QMessageBox.Icon.Question, '刪除快照', tr(f'刪除快照「{name}」？'), parent=self)
        box.setInformativeText('照片現在的編輯不受影響。刪除的快照無法復原。')
        delete = box.addButton('刪除快照', QMessageBox.ButtonRole.DestructiveRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(leave)
        box.setEscapeButton(leave)
        exec_localized(box)
        return box.clickedButton() is delete

    # ---- after a rename (moved_photos.py) ----
    def _bring_rows(self, found):
        """The snapshots, and the places in albums, of photos that get their earlier edits (path -> MovedRecord). Where another photo
        gives way to one, both are exchanged with the save of its record; else they are brought now."""
        exchanged = {path: record for path, record in found.items() if record.takes}
        self.catalog.due_rows.update((_key(path), record) for path, record in exchanged.items())
        self.snapshots_stale.update(exchanged)
        photos = {path: (self.photo_index[path].signature, record) for path, record in found.items()
                  if (record.snapshots or record.albums or record.opened) and not record.takes}
        if photos:
            self._store_snapshot(lambda catalog: catalog.bring_rows(photos), lambda _: self._albums_moved())

    def _snapshots_saved(self, files):
        """The records of these photos are stored: the exchanged snapshots are with them."""
        stale = self.snapshots_stale.intersection(files)
        self.snapshots_stale -= stale
        if self.current is not None and self.current.file in stale and self._steps_open():
            self._look_for_snapshots()
        if stale:
            self._albums_moved()

    def _snapshots_stepped(self, found, forward):
        """Undo or redo has passed the step that brought them."""
        if forward:
            self._bring_rows(found)
            return
        for path, record in found.items():
            if record.takes:
                self.catalog.due_rows.pop(_key(path), None)
                self.snapshots_stale.add(path)
        rows = {path: record for path, record in found.items() if (record.snapshots or record.albums or record.opened)
                and not record.takes}
        if rows:
            self._store_snapshot(lambda catalog: catalog.take_back_rows(rows), lambda _: self._albums_moved())
