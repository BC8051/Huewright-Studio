"""Photos that were renamed or moved outside of the application (2.8, owner decision 2026-12-25: "make it an option:
when a changed file name is noticed, ask whether to bring the earlier edits over").

The catalog knows a photo by its path. A photo opened under a path it has nothing for is looked up by size and time
(edit_state.EditStore.find_moved) among the records whose file is gone. What is found is applied as one ordinary
step of the history (Ctrl+Z takes it back) and stored under the new path; the old record stays where it is, because
"gone" may also be a disk that is not connected.
"""
import logging
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QCheckBox, QMessageBox

from .edit_state import CatalogMark
from .i18n import exec_localized, tr

SETTING = 'catalog/moved'
CHOICES = (('ask', '每次詢問'), ('always', '一律套用之前的編輯'), ('never', '不套用'))

_LOG = logging.getLogger(__name__)


class MovedPhotos:
    """Part of the main window."""

    def _build_moved_menu(self, menu):
        menu = menu.addMenu('照片改名或搬移後')
        self.moved_choices = QActionGroup(self)
        self.moved_actions = {}
        for key, title in CHOICES:
            action = menu.addAction(title)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, name=key: self._set_moved_choice(name))
            self.moved_choices.addAction(action)
            self.moved_actions[key] = action
        self.moved_actions[self._moved_choice()].setChecked(True)

    def _moved_choice(self):
        value = self.settings.value(SETTING, 'ask')
        return value if value in dict(CHOICES) else 'ask'

    def _set_moved_choice(self, name):
        self.settings.setValue(SETTING, name)
        self.moved_actions[name].setChecked(True)
        if name == 'always':
            self.moved_asked.clear()
            self._look_for_moved(tuple(self.photo_index))

    def _look_for_moved(self, paths):
        """Look, on a worker, for the earlier records of photos that were just opened without any."""
        if self.catalog is None or self._moved_choice() == 'never':
            return
        photos, back = {}, {}
        for path in paths:
            shot = self.photo_index.get(path)
            if shot is None or shot.signature is None or path in self.moved_asked:
                continue
            plain = not shot.edited and shot.catalog_mark == CatalogMark()
            if path in self.catalogued and not plain:
                back[path] = shot.signature     # (its record may be the one of before a journey: EditStore._came_back)
            elif plain:                         # (also with a record that says nothing: earlier edits taken back)
                photos[path] = shot.signature
        if not photos and not back:
            return
        self.moved_asked.update(photos)
        self.moved_asked.update(back)
        catalog = self.catalog

        def completed(result, error):
            if not error and any(result):       # (a catalog that is locked just now: the next opening looks again)
                self._offer_moved(*result)
            elif error:
                self.moved_asked.difference_update(photos)
                self.moved_asked.difference_update(back)
        self._job(lambda _: catalog.find_moved(photos, back=back), completed, busy=False)

    def _offer_moved(self, found, unsure):
        if self.closing or self.closed:
            return
        if self.batch_job is not None or self.export_job is not None or self._dialog_open():
            QTimer.singleShot(700, lambda: self._offer_moved(found, unsure))       # (not on top of another question)
            return
        touched = {change.shot.path for entry in self.undo_history for change in entry.changes}
        found = {path: record for path, record in found.items() if path in self.photo_index and path not in touched}
        doubt = tr(f'另有 {unsure} 張無法確定是哪一張，沒有套用。') if unsure else ''
        if not found:
            if unsure:
                # 3.0: said. Frames of a burst (uncompressed RAW: one size, and on a card one time) that were renamed
                # came up without their edits and without a word; the question below is only asked when at least
                # one photo was recognised.
                self._tell_unsure(unsure)
            return
        if self._moved_choice() == 'ask' and not self._ask_moved(found, doubt):
            return
        self._apply_moved(found)
        if unsure and self._moved_choice() != 'ask':        # (when asked, the question itself said so)
            self._tell_unsure(unsure)
        self._message(f'已為 {len(found)} 張改名或搬移的照片套用之前的編輯')

    def _moved_stepped(self, entry, forward):
        """Undo or redo has passed the step that applied earlier edits."""
        held = getattr(self, 'moved_steps', None)
        if held is None or held[0] is not entry or self.catalog is None:
            return
        try:
            (self.catalog.note_moved if forward else self.catalog.forget_moved)(held[1])
        except Exception as error:      # noqa: BLE001 - a catalog that is busy just now: the step itself stands
            _LOG.warning('The earlier records could not be marked: %r', error)

    def _tell_unsure(self, count):
        box = QMessageBox(QMessageBox.Icon.Information, '照片改名或搬移',
                          tr(f'有 {count} 張照片無法確定是之前編輯過的哪一張，之前的編輯沒有套用。'), parent=self)
        box.setInformativeText('這些照片的檔案大小和時間與另一張完全相同（連拍的未壓縮 RAW 常會這樣），改名之後分不出來。'
                               '把檔名改回原來的名稱，之前的編輯就會回來。')
        box.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
        exec_localized(box)

    @staticmethod
    def _dialog_open():
        from PySide6.QtWidgets import QApplication
        return QApplication.activeModalWidget() is not None

    def _ask_moved(self, found, doubt):
        text = tr(f'有 {len(found)} 張照片看起來是改過檔名或搬過位置的，要套用之前的編輯嗎？')
        box = QMessageBox(QMessageBox.Icon.Question, '照片改名或搬移', text, parent=self)
        box.setInformativeText('\n'.join(filter(None, (
            tr('編輯、評分、旗標和標籤都會帶過來，可以用復原取消。'), doubt))))
        box.setDetailedText('\n'.join(self._moved_line(record.old, path) for path, record in found.items()))
        apply = box.addButton('套用之前的編輯', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('不要', QMessageBox.ButtonRole.RejectRole)
        always = QCheckBox('以後都這樣做，不再詢問')
        box.setCheckBox(always)
        box.setDefaultButton(apply)
        box.setEscapeButton(leave)
        exec_localized(box)
        accepted = box.clickedButton() is apply
        if always.isChecked() and box.clickedButton() is not None:
            name = 'always' if accepted else 'never'
            self.settings.setValue(SETTING, name)
            self.moved_actions[name].setChecked(True)
        return accepted

    @staticmethod
    def _moved_line(old, new):
        old, new = Path(old), Path(new)
        return f'{old.name} → {new.name}' if old.parent == new.parent else f'{old} → {new}'

    def _apply_moved(self, found):
        from .desktop import PhotoChange
        self._let_go()
        self._commit_crop()
        changes = []
        for path, record in found.items():
            shot = self.photo_index[path]
            self._invalidate_match(shot)
            values = record.state.changes() if record.state is not None else {}
            if record.state is not None:
                shot.settings_ready = True
            change = PhotoChange.apply(shot, **values, catalog_mark=record.mark)
            if change is not None:
                changes.append(change)
        self.catalog.note_moved({record.old: path for path, record in found.items()})
        # 3.1: the settings file that was left behind goes after its photo (sidecar._bring)
        self.sidecar_former.update({path: Path(record.old) for path, record in found.items()})
        if not changes:                     # (a photo that is back where it was, with what it already shows)
            return
        self._record_edit('套用之前的編輯', changes)
        # 3.0 (owner: decide the best): taken back with undo, the earlier edits are offered again at the next start,
        # as after 不要. They were marked as brought over for good, and nothing could reach them any more.
        self.moved_steps = self.undo_history[-1], {record.old: path for path, record in found.items()}
        self._marks_changed([change.shot for change in changes if 'catalog_mark' in change.after])
        self._sync()
        if self.current is not None and self.current.path in found:
            if self.current.portrait.in_use:
                self._request_detection()
            self._queue_preview(1)
