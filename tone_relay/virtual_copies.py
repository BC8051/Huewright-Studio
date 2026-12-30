"""Virtual copies (虛擬副本, 3.2): the part of the window. photo_copies.py says what a copy is and why its path is what it is.

A copy is a photo of the list like any other (`desktop.Edit`), behind the photo it is of. What is different:

  * its file is `shot.file`, not `shot.path`;
  * it is made and deleted in one step of the history. `Edit.gone` says that it is not there; it stays in the index, so
    that Ctrl+Z brings it back with everything it had;
  * nothing of it is written beside the photo. An earlier version drops what it does not know from the .xmp when it saves an edit,
    and leaves no word about it: whether a copy was deleted there or never known, nobody could say. Said in the interface.

A photo that leaves the list (deleted, removed, filtered away with its folder) takes its copies along, and brings them back."""
from dataclasses import replace

from PySide6.QtCore import QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QListWidgetItem, QMessageBox

from . import photo_grid
from .edit_state import EditSettings
from .i18n import exec_localized, tr
from .photo_copies import number_of, path_of

MAKE, DROP = '建立虛擬副本', '刪除虛擬副本'
ONLY_HERE = '虛擬副本只存在這台電腦的編輯目錄裡，不會寫進照片旁邊的設定檔（XMP），也不會跟著資料夾到別的電腦。'
TOLD = 'copies/told'            # the setting: that was said once in a box


def title_of(path):
    """What a photo is called in the list."""
    number = number_of(path)
    return f'{path.name} · {tr(f"副本 {number}")}' if number else path.name


class VirtualCopies:
    """Part of the main window."""

    def _start_copies(self):
        self.copy_numbers = {}              # photo -> the numbers of its copies in `photo_index`, also of deleted ones
        self.copies_away = set()            # copies that were taken from the list in this session, by themselves or with their photo
        self.drop_copy_action = QAction(DROP, self)
        self.drop_copy_action.triggered.connect(lambda: self._delete_copies(self._selected_apart()[1]))

    # ---- which there are ----
    def _copies_of(self, file):
        """The copies of a photo that are there, by number."""
        shots = (self.photo_index.get(path_of(file, number)) for number in self.copy_numbers.get(file, ()))
        return [shot for shot in shots if shot is not None and not shot.gone]

    def _with_copies(self, paths):
        """A list of photos with their copies, each behind its photo. In an album: what is in it."""
        if self.album is not None:
            return self._in_album(tuple(paths))
        listed = []
        for path in paths:
            if not number_of(path):
                listed.append(path)
                listed += [shot.path for shot in self._copies_of(path) if shot.path not in self.copies_away]
        return listed

    def _along_with_copies(self, removed):
        """Photos and copies that leave the list: with the copies of those photos."""
        removed = set(removed)
        removed.update(shot.path for path in tuple(removed) if not number_of(path) for shot in self._copies_of(path))
        self.copies_away.update(path for path in removed if number_of(path))
        return removed

    def _copies_back(self, paths):
        """These photos are in the list again, with their copies."""
        self.copies_away.difference_update(shot.path for path in paths for shot in self._copies_of(path))

    def _selected_apart(self):
        """(the selected photos, the selected copies whose photo is not selected too)."""
        selected = self._selected_photos()
        photos = [shot for shot in selected if not number_of(shot.path)]
        files = {shot.path for shot in photos}
        return photos, [shot for shot in selected if number_of(shot.path) and shot.file not in files]

    def _sync_copies(self, selected, idle):
        self.key_actions['virtual_copy'].setEnabled(idle and bool(selected))
        self.drop_copy_action.setEnabled(idle and any(number_of(shot.path) for shot in selected))

    # ---- into the list ----
    def _new_copy(self, file, number, signature):
        """An entry for copy `number` of a photo, unedited and not there yet."""
        from .desktop import Edit
        entry = QListWidgetItem()
        entry.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        entry.setData(photo_grid.COPY_ROLE, number)
        shot = Edit(path_of(file, number), entry, signature=signature, settings_ready=True, gone=True)
        self._mark_label(shot)
        self.photo_index[shot.path] = shot
        self.copy_numbers[file] = sorted({*self.copy_numbers.get(file, ()), number})
        return shot

    def _register_copies(self, shot):
        """A photo has come into the index: with the copies the catalog has of it (EditStore.read_many)."""
        from .desktop import PhotoChange
        file = shot.path
        for number in self.copy_numbers.pop(file, ()):          # (of the file as it was before)
            self.photo_index.pop(path_of(file, number), None)
        for copy in self.catalog.copies.get(file, ()) if self.catalog is not None else ():
            one = self._new_copy(file, copy.number, shot.signature)
            PhotoChange.apply(one, **copy.state.changes(), catalog_mark=copy.mark, gone=False)
            self._mark_label(one)
            self._mark_edited(one)
            self.catalogued.add(file)

    def _copy_stored(self, shot, moment):
        """A copy is about to be stored: whole, with its mark, whatever of it has changed; and whether it is there."""
        if number_of(shot.path):
            (self.catalog.gone_copies.add if shot.gone else self.catalog.gone_copies.discard)(str(shot.path))
            self.pending_marks[shot.path] = shot.path, shot.signature, moment, shot.catalog_mark

    def _list_copies(self, chosen=(), focus=None):
        """Put the list together again after copies came or went; `chosen` are selected then."""
        chosen = [shot for shot in chosen if not shot.gone]
        self._display_photos(self._with_copies(self.display_paths), chosen[0].path if chosen else focus)
        for shot in chosen[1:]:
            if shot in self.photos:
                self.list.selectionModel().select(self.list.model().index(self.photos.index(shot), 0),
                                                  QItemSelectionModel.SelectionFlag.Select)

    # ---- made ----
    def _make_copies(self):
        """Lightroom's virtual copy: of each selected photo one that looks the same, behind it, and chosen."""
        from .desktop import PhotoChange
        selected = self._selected_photos()
        if not selected or self.batch_job is not None or self.export_job is not None:
            return
        if self.catalog is None or not self.catalog.has_prints:
            self._message('無法使用照片設定資料庫，不能建立虛擬副本')
            return
        self._let_go()
        self._commit_crop()
        self._finish_drag_edit()
        steps = []
        for shot in selected:
            if shot.signature is None:
                continue
            self._read_external_settings(shot)
            file = shot.file
            last = max((self.catalog.last_copy.get(file, 0), *self.copy_numbers.get(file, ())))
            copy = self._new_copy(file, last + 1, shot.signature)
            PhotoChange.apply(copy, **EditSettings.from_edit(shot).changes(), reference_epoch=shot.reference_epoch,
                              catalog_mark=shot.catalog_mark)
            self._lend_picture(shot, copy)
            self._mark_label(copy)
            steps.append(PhotoChange.apply(copy, gone=False))
        if not steps:
            return
        made = [step.shot for step in steps]
        self._copies_join(made)
        self._list_copies(made)
        self._record_edit(MAKE, steps)
        self._sync()
        self._message(f'已建立 {len(made)} 個虛擬副本' if len(made) > 1 else f'已建立副本 {number_of(made[0].path)}')
        if not self.settings.value(TOLD, False, type=bool):
            self.settings.setValue(TOLD, True)
            QTimer.singleShot(0, self, self._tell_copies)

    @staticmethod
    def _lend_picture(shot, copy):
        """The developed photo that is there already is that of its copy: it is not developed again to be shown."""
        if shot.photo is not None and shot.decoded_options == (shot.raw, shot.negative):
            copy.photo = replace(shot.photo)
            copy.compare_photo = copy.photo if shot.compare_photo is shot.photo else (
                replace(shot.compare_photo) if shot.compare_photo is not None else None)
            copy.decoded_options, copy.compare_options = shot.decoded_options, shot.compare_options

    def _tell_copies(self):
        if self.closing or self.closed:
            return
        box = QMessageBox(QMessageBox.Icon.Information, '虛擬副本',
                          '同一張照片現在有兩個版本，各有自己的編輯、評分、旗標和標籤，可以分別匯出。硬碟上的照片還是一個檔案。', parent=self)
        box.setInformativeText(ONLY_HERE)
        box.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
        exec_localized(box)

    # ---- deleted ----
    def _delete_copies(self, copies):
        """Delete these copies, after the question of `Delete`. The photo, its edits and its file are not touched."""
        if not copies or self.batch_job is not None or self.export_job is not None:
            return
        if self.settings.value('delete/confirm', True, type=bool) and not self._ask_copies(len(copies)):
            return
        self._drop_copies(copies)

    def _ask_copies(self, count):
        box = QMessageBox(QMessageBox.Icon.Question, DROP, tr(f'刪除 {count} 個虛擬副本？'), parent=self)
        box.setInformativeText('原照片和它的編輯不受影響。可以用復原（Ctrl+Z）取回。')
        delete = box.addButton(DROP, QMessageBox.ButtonRole.DestructiveRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(delete)
        box.setEscapeButton(leave)
        exec_localized(box)
        return box.clickedButton() is delete

    def _drop_copies(self, copies):
        from .desktop import PhotoChange
        self._let_go()
        self._commit_crop()
        self.removal.stop_for(copies)
        if self.current in copies:
            self._stop_spot()
        steps = [step for shot in copies if (step := PhotoChange.apply(shot, gone=True)) is not None]
        if not steps:
            return
        self._record_edit(DROP, steps)
        self._list_copies(focus=self.current.file if self.current in copies else None)
        self._message(f'已刪除 {len(steps)} 個虛擬副本，可復原')

    def _copies_stepped(self, steps):
        """Undo or redo has passed steps in which copies came or went. Those that came are chosen, but for a photo that is shown
        and was itself on the way of a longer move."""
        changed = list(dict.fromkeys(change.shot for step in steps for change in step.changes if 'gone' in change.after))
        if changed:
            stays = (len(steps) > 1 and self.current is not None and not self.current.gone
                     and any(change.shot is self.current for step in steps for change in step.changes))
            self.copies_away.difference_update(shot.path for shot in changed)
            self._list_copies(() if stays else changed, self.current.file if self.current in changed and self.current.gone else None)

    # ---- after a rename (moved_photos.py) ----
    def _bring_copies(self, shot, copies):
        """The copies of a photo become these ones (edit_state.Copy): the changes, for the step that brings its edits."""
        from .desktop import PhotoChange
        here = {number: self.photo_index[path_of(shot.path, number)] for number in self.copy_numbers.get(shot.path, ())}
        steps = []
        for copy in copies:
            one = here.pop(copy.number, None) or self._new_copy(shot.path, copy.number, shot.signature)
            self._invalidate_match(one)
            steps.append(PhotoChange.apply(one, **copy.state.changes(), catalog_mark=copy.mark, gone=False))
        steps += [PhotoChange.apply(one, gone=True) for one in here.values()]
        return [step for step in steps if step is not None]
