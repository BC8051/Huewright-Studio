"""The settings of the photos in files beside them: the part of the window (3.1; sidecar.py says what and why).

An edit goes to the catalog first (`_save_catalog`), then to the file beside the photo, on a thread of its own: a slow
network drive holds up neither the window nor the next save. A folder that is opened is compared with the catalog
(sidecar.look), and `_sidecars_found` decides:

  * the file was changed elsewhere, the catalog was not: the file counts;
  * the catalog has something the file does not (edits of before 3.1, a folder that could not be written to): it is
    written now;
  * both were changed: the user is asked when the photo is shown (`_tell_sidecar`, since 3.0);
  * the file is gone although there was one: asked once for the folder. The edits are not dropped without a word."""
from dataclasses import replace
import logging
from pathlib import Path
import sqlite3
from time import monotonic

from PySide6.QtCore import QThreadPool, QTimer
from PySide6.QtWidgets import QMessageBox

from . import copy_settings
from .adobe import read_photo_settings
from .edit_state import CatalogMark, EditSettings
from .failures import describe
from .i18n import exec_localized, tr
from .photo_copies import number_of
from .sidecar import LATE, Found, Ledger, Record, Row, Written, find, joined, look, new_place, packet_for, write

SETTING = 'xmp/auto'
TITLE = '編輯時自動把設定存到照片旁邊（XMP）'
ASSETS = Path(__file__).with_name('assets').resolve()
AT_ONCE = 40                # photos written in one job: the window hears of them in between
FEW = 12                    # photos whose settings are compared with those in the file at once (2 to 3 ms each)
SCAN, LATER = 1.5, 2.5      # seconds the opening of a folder waits for the files beside its photos; and each job after it
# A file that could not be written is tried again after so many ms. The first time without a word: another program (a
# backup, a cloud drive, Lightroom) has it open for a moment.
AGAIN = 1_500, 30_000, 30_000

_LOG = logging.getLogger(__name__)


class SettingsBeside:
    """Part of the main window."""

    def _start_sidecars(self, data_path):
        self.sidecars = Ledger(data_path / 'xmp-written.sqlite3')
        self.sidecar_pool = QThreadPool(self)
        self.sidecar_pool.setMaxThreadCount(1)      # (one at a time: no two jobs have the same file)
        self.sidecar_waiting = {}                   # path -> Record that is to be written
        self.sidecar_busy = {}                      # path -> Record being written
        self.sidecar_notes = {}                     # path -> Row (None: no file) for the ledger
        self.sidecar_taken = {}                     # path -> (file name, signature, revisions, mark): read, not to be written
        self.sidecar_seen = {}                      # path -> signature of the file the user is to be asked about
        self.sidecar_over = {}                      # path -> signature of the file the user has decided against
        self.sidecar_since = {}         # path -> (when, whether by this catalog, for a photo of which name) the file of a new photo was written
        self.sidecar_former = {}                    # path -> where a photo that was renamed or moved was before
        self.sidecar_failed = {}                    # path -> (Record, times tried)
        self.sidecar_told = set()
        self.sidecar_done = self.sidecar_total = 0  # of the photos under way, for the status line
        self.sidecar_first = True                   # nothing was written yet: the first file is named
        self.sidecar_retry = QTimer(self)
        self.sidecar_retry.setSingleShot(True)
        self.sidecar_retry.timeout.connect(self._retry_sidecars)

    def _beside_on(self):
        return self.settings.value(SETTING, True, type=bool)

    def _set_beside(self, on):
        if on == self._beside_on():
            return
        self.settings.setValue(SETTING, on)
        if on:                              # what was edited meanwhile follows
            self._look_later(tuple(self.display_paths))

    def _may_have_file(self, path):
        """Not beside the program's own pictures (the demo photo): in its folder nothing is written. And not a virtual copy
        (3.2, virtual_copies.py): it is in the catalog only."""
        return not number_of(path) and ASSETS not in path.parents and path not in self.missing      # (and it is there)

    def _stored_at(self, path):
        if self.catalog is None:
            return 0, 0
        # (Settings in the catalog that cannot be read are none: those in the file count.)
        return (0 if str(path) in self.catalog.unread else self.catalog.saved_at.get(path, 0),
                self.catalog.marked_at.get(path, 0))

    def _settings_brought(self, path, notes=None):
        """The settings a photo that is opened without any brings along. Not those beside a photo whose own file was changed
        since they were made: whether they are to be applied is asked (`_offer_changed`)."""
        if number_of(path):
            return None
        changed = self.catalog is not None and str(path) in self.catalog.changed
        brought = read_photo_settings(path, notes, beside=not changed)
        return brought if brought is not None else self._opened_with(path)      # (3.2: open_rules_dialog.py)

    # ---- edits that were just made ----
    def _write_beside(self, edits, marks, in_catalog=True, failed=()):
        """The edits and marks (path -> record) the catalog has just stored go beside their photos."""
        if in_catalog:
            self._prints_soon(path for path in {**edits, **marks} if path not in failed)
        if not self._beside_on():
            return
        for path in {**edits, **marks}:
            shot = self.photo_index.get(path)
            if shot is None or not self._may_have_file(path):
                continue
            stored = self._stored_at(path)
            stored = (edits[path][2] if path in edits else stored[0], marks[path][2] if path in marks else stored[1])
            kept = in_catalog and path not in failed
            taken = self.sidecar_taken.pop(path, None)
            if taken is not None and taken[2] == stored:
                if kept:
                    self.sidecar_notes[path] = Row(taken[0], taken[1], stored, taken[3])
                continue
            state = edits[path][3] if path in edits else None
            if state is None and shot.edited:               # (rated now, edited before there was a file)
                state = EditSettings.from_edit(shot)
                if self.drag_edit is not None and self.drag_edit[2].shot is shot:   # (as it was before a drag under way)
                    before = self.drag_edit[2].before
                    state = replace(state, **{name: before[name] for name in state.changes().keys() & before.keys()})
            mark = marks[path][3] if path in marks else shot.catalog_mark if stored[1] else None
            self._queue_record(path, state, mark, stored, self.sidecar_over.pop(path, None), kept,
                               self.sidecar_former.pop(path, None))
        self._run_sidecars()

    def _queue_record(self, path, state, mark, stored, over=None, in_catalog=True, former=None):
        waiting = self.sidecar_waiting.get(path)
        if waiting is None:
            self.sidecar_total += 1
        else:
            state, over, former = waiting.state if state is None else state, over or waiting.over, former or waiting.former
        plain = (state is None or not copy_settings.modified(state)) and mark in (None, CatalogMark())
        self.sidecar_waiting[path] = Record(path, state, mark, stored, plain, over, in_catalog, former)

    def _run_sidecars(self):
        if self.sidecar_busy or not (self.sidecar_waiting or self.sidecar_notes):
            return
        batch = {path: self.sidecar_waiting.pop(path) for path in list(self.sidecar_waiting)[:AT_ONCE]}
        notes, self.sidecar_notes = self.sidecar_notes, {}
        self.sidecar_busy = batch
        ledger, history = self.sidecars, self.xmp_history

        def work(_):
            ledger.note(notes)
            written, rows = [], {}
            for record in batch.values():
                try:
                    done = write(record, ledger, history)
                except Exception as error:      # noqa: BLE001 - one photo's file must not keep the others from theirs
                    done = Written(record.photo, error=error)
                written.append(done)
                if done.error is None and done.differs is None and record.in_catalog:
                    rows[record.photo] = (None if done.file is None else
                                          Row(done.file.name, done.signature, record.stored, done.mark))
            ledger.note(rows)
            return written

        def complete(written, error):
            self.save_jobs.discard(key)
            self.sidecar_busy = {}
            if error:                           # (cannot happen; the photos would wait for ever)
                _LOG.warning('Settings were not written beside the photos: %s', error)
            else:
                self._sidecars_written(batch, written)
            self._run_sidecars()

        key = self._job(work, complete, busy=False, pool=self.sidecar_pool)
        self.save_jobs.add(key)                 # (a window that is closed waits for them as for the catalog)

    def _sidecars_written(self, batch, written):
        self.sidecar_done += len(written)
        failures, created, differ = [], [], []
        for done in written:
            path = done.photo
            if done.error is not None:
                tries = self.sidecar_failed.get(path, (None, 0))[1] + 1
                self.sidecar_failed[path] = batch[path], tries
                failures.append((path, done.error))
                continue
            self.sidecar_failed.pop(path, None)
            if done.differs is not None:
                differ.append(Found(path, batch[path].stored, done.row, done.file, done.signature, done.differs, batch[path]))
            elif done.created:
                created.append(done.file)
        if self.closing or self.closed:
            return
        if self.sidecar_waiting:
            if self.sidecar_total >= 20:
                self._message(f'正在把設定存到照片旁邊 {self.sidecar_done} / {self.sidecar_total}')
        else:
            count, self.sidecar_done, self.sidecar_total = self.sidecar_done, 0, 0
            if count >= 20:
                self._message(f'已把 {count} 張照片的設定存到照片旁邊')
            elif created and self.sidecar_first:
                self._message(f'編輯會自動存到照片旁邊：{created[0].name}')
            if created:
                self.sidecar_first = False
        if failures:
            self._tell_failed(failures)
        self._sidecars_found(differ)
        shown = self.current
        if shown in self.sidecar_differs and shown.photo is not None:
            QTimer.singleShot(0, self, lambda: self._tell_sidecar(shown))

    def _tell_failed(self, failures):
        for path, error in failures:
            tries = self.sidecar_failed[path][1]
            _LOG.warning('No settings file for a photo (%d): %s', tries, type(error).__name__)
            if tries <= len(AGAIN) and not self.sidecar_retry.isActive():
                self.sidecar_retry.start(AGAIN[tries - 1])
            if tries == 1:
                continue
            of_folder = isinstance(error, OSError)
            about = path.parent if of_folder else path
            if about in self.sidecar_told:
                continue
            self.sidecar_told.add(about)
            if len(self.sidecar_told) > 3:
                self._message(f'有照片的設定檔沒有寫到「{path.parent.name}」，編輯仍存在程式裡')
                continue
            text = tr(f'「{path.parent.name}」裡的設定檔（XMP）無法寫入。') + '\n' + tr(describe(error))
            QTimer.singleShot(0, self, lambda text=text: self._say_failed(text))

    def _say_failed(self, text):
        if self.closing or self.closed:
            return
        if self._dialog_open():
            QTimer.singleShot(700, self, lambda: self._say_failed(text))
            return
        self._alert('設定檔沒有存到照片旁邊',
                    text + '\n' + tr('編輯已經存在這台電腦的程式裡，不會不見。資料夾可以寫入之後，會自動補上。'))

    def _retry_sidecars(self):
        if self.closing or self.closed:
            return
        for path, (record, tries) in self.sidecar_failed.items():
            if tries <= len(AGAIN) and path not in self.sidecar_waiting and path not in self.sidecar_busy:
                self.sidecar_waiting[path] = record
                self.sidecar_total += 1
        self._run_sidecars()

    # ---- a folder that is opened, a photo that is shown ----
    def _look_beside(self, paths, seconds, names=None):
        """On a worker: (what has to be compared, the photos there was no time for)."""
        if not self._beside_on():
            return (), ()
        # (3.2: a photo that may have another one's name by now is compared when that is known, `_look_for_moved`. The file
        # of its name can be the other one's, and which of the two is right cannot be seen from it.)
        waits = self._names_in_doubt(paths) if isinstance(paths, dict) else frozenset(self.names_doubted)
        photos = {path: self._stored_at(path) for path in paths if self._may_have_file(path) and path not in waits}
        try:
            return look(self.sidecars, photos, names, monotonic() + seconds)
        except Exception as error:      # noqa: BLE001 - the folder opens with what the catalog has
            _LOG.warning('The files beside the photos were not looked at: %r', error)
            return (), ()

    def _look_later(self, paths):
        """The rest of a large folder, a few seconds at a time."""
        if not paths or self.closing or self.closed:
            return

        def complete(result, error):
            if error:
                return
            found, left = result
            self._sidecars_found(found)
            rest = frozenset(left)
            self._look_for_moved(tuple(path for path in paths if path not in rest))
            self._look_later(left)
        self._job(lambda _: self._look_beside(paths, LATER), complete, busy=False, pool=self.sidecar_pool)

    def _compare(self, found):
        """Of many photos with edits here and in the file, whether the two are the same is worked out on a worker (a folder of
        2500 that was changed elsewhere held the window for ten seconds). The others of `found`, to be decided now."""
        pairs = {item.photo: (item.contents.state, EditSettings.from_edit(shot)) for item in found
                 if item.stored[0] and item.contents is not None and item.contents.state is not None
                 and (shot := self.photo_index.get(item.photo)) is not None}
        if len(pairs) <= FEW:
            return found

        def compared(same, error):
            if error:                           # (then here, one by one)
                _LOG.warning('Settings were not compared ahead: %s', error)
            if self.closing or self.closed:
                return                          # (looked at again when the folder is opened next)
            self._sidecars_found([item for item in found if item.photo in pairs], same or {})
            shown = self.current
            if shown in self.sidecar_differs and shown.photo is not None:
                QTimer.singleShot(0, self, lambda: self._tell_sidecar(shown))
        self._job(lambda _: {path: (mine, theirs.says_the_same(mine)) for path, (theirs, mine) in pairs.items()}, compared,
                  busy=False, pool=self.sidecar_pool)
        return [item for item in found if item.photo not in pairs]

    def _sidecars_found(self, found, same=None):
        """`same`: {path: (settings, whether the file has the same)} from `_compare`; it counts for a photo that still has them."""
        if same is None:
            found, same = self._compare(found), {}
        writes, unread, given_way, gone, steps, stored, marked = 0, 0, [], [], [], [], []
        touched = {change.shot.path for entry in self.undo_history for change in entry.changes} if found else ()
        for item in found:
            path = item.photo
            shot = self.photo_index.get(path)
            if (shot is None or path in self.pending_saves or path in self.pending_marks or path in self.sidecar_waiting
                    or path in self.sidecar_busy or path in self.sidecar_taken
                    or self.catalog is not None and self._stored_at(path) != item.stored
                    or self.catalog is not None and str(path) in self.catalog.changed):
                continue                    # (edited meanwhile: what is written then compares for itself)
            contents = item.contents
            has_edits = item.stored[0] != 0 or self.catalog is None and shot.edited
            has_mark = item.stored[1] != 0
            newer = self.catalog is not None and path in self.catalog.newer     # (saved only when the user edits them)
            state = EditSettings.from_edit(shot) if has_edits else None
            mark = shot.catalog_mark if has_mark else None
            if item.file is None:
                if not shot.edited and shot.catalog_mark == CatalogMark():
                    if item.row is not None:
                        self.sidecar_notes[path] = None
                elif item.row is not None:
                    gone.append(shot)
                elif not newer:
                    self._queue_record(path, state, mark, item.stored)
                    writes += 1
                continue
            if contents is None:            # the file is as it was, the catalog has something newer
                if not newer:
                    self._queue_record(path, state, mark, item.stored, item.signature)
                    writes += 1
                continue
            if contents.damaged:
                continue                    # (said when the photo is edited)
            if contents.unread and not shot.edited and str(path) not in self.stored_told:
                if contents.newer:
                    self._tell_newer(shot)
                else:
                    self.stored_told.add(str(path))
                    unread += 1
            against = contents.against(self.sidecars.identity, item.stored)     # (written by this very catalog?)
            same_edits = against > 0 or item.row is not None and item.row.stored[0] == item.stored[0]   # (nothing new here)
            mine, equal = same.get(path, (None, False))
            if state is not None and (mine is None or any(getattr(mine, name) is not value for name, value in state.changes().items())):
                equal = contents.state is not None and contents.state.says_the_same(state)
            other_state = contents.state is not None and (state is None or not equal)
            take_state = other_state and (not has_edits or same_edits)
            theirs = shot.catalog_mark
            if against >= 0:                    # (else: an earlier state of what the catalog has)
                base = theirs if against else item.row.base(theirs, item.stored) if item.row is not None else None
                theirs, lost = joined(theirs, contents, base, item.stored[1], item.signature[1])
                if lost:
                    given_way.append((item.file, path, shot.catalog_mark if lost == 'here' else None))
            take_mark = theirs != shot.catalog_mark
            asked = (other_state and not take_state and against >= 0
                     and (item.record is not None or item.row is not None or item.signature[1] > max(item.stored) + LATE))
            if asked:                           # changed on both sides: asked when it is shown
                self.sidecar_differs[shot] = contents.state
                self.sidecar_seen[path] = item.signature
            missing = (has_edits and not take_state and (contents.state is None or other_state)
                       or has_mark and not contents.says(None, theirs))
            if take_state or take_mark:
                values = contents.state.changes() if take_state else {}
                if take_mark:
                    values['catalog_mark'] = theirs
                shown = shot.photo is not None or path in touched
                if shown:                   # (a drag that is under way ends first: then the photo was edited here too)
                    self._let_go()
                    self._commit_crop()
                    if path in self.pending_saves:
                        continue
                if not asked:                   # (a file that is asked about is not written over before the answer)
                    self.sidecars.remember(path, item.signature, written=False)
                if take_state:
                    if has_edits and shot.edited:       # (what was here may have settings that an earlier version, which wrote the file, does not know)
                        given_way.append((item.file, path, (state, shot.catalog_mark)))
                    if shown:
                        self._invalidate_match(shot)
                    shot.settings_ready = True
                    stored.append(shot)
                    if contents.newer:
                        self._tell_newer(shot)
                    if self.catalog is not None and str(path) in self.catalog.unread:
                        self.stored_told.add(str(path))         # (not "opened without its edits": here they are)
                if take_mark:
                    marked.append(shot)
                if not has_edits and not has_mark:      # (a photo that was moved: the catalog can have something later)
                    own = contents.saved[0] == self.sidecars.identity
                    self.sidecar_since[path] = ((max(contents.saved[1:]) if own else item.signature[1] + LATE), own,
                                                Path(contents.photo).name)
                change = _change(shot, values)
                if change is not None and shown:
                    steps.append(change)
                if not missing:
                    self.sidecar_taken[path] = item.file.name, item.signature, None, theirs
            elif asked:
                continue
            elif item.record is not None:       # (looked at now, and nothing in it speaks against what was to be written)
                self._queue_record(path, item.record.state, item.record.mark, item.stored, item.signature,
                                   item.record.in_catalog, item.record.former)
            elif missing and not newer:
                self._queue_record(path, state, mark, item.stored, item.signature)
                writes += 1
            elif not missing:
                self.sidecar_notes[path] = Row(item.file.name, item.signature, item.stored, theirs)
        if given_way:
            self._keep_marks(given_way)
        self._store_taken(steps, stored, marked)
        if unread:
            text = '有 {count} 張照片先前的編輯無法讀取，以未編輯的樣子開啟；原來的記錄會保留。'
            QTimer.singleShot(0, self, lambda: None if self.closing or self.closed
                              else self._alert('照片先前的編輯', tr(text.format(count=unread))))
        if gone:
            QTimer.singleShot(0, self, lambda: self._offer_gone(gone))
        self._run_sidecars()

    def _keep_marks(self, given_way):
        """A rating, label or flag that was given here and elsewhere, and of which only one could stay: the other one is among
        the earlier versions (檔案 › 較早的 XMP 版本). `given_way`: (file, photo, the mark of here, None: the file as it is). So are the edits of
        here that make room for those of a file that was changed elsewhere: (settings, mark)."""
        history = self.xmp_history

        def work(_):
            for file, path, mark in given_way:
                try:
                    history.add(file, file.read_bytes() if mark is None else packet_for(path, *mark, adobe=False) if isinstance(mark, tuple)
                                else packet_for(path, None, mark))
                except (OSError, ValueError, sqlite3.Error) as error:
                    _LOG.warning('The former rating was not kept: %r', error)

        # (On the thread that writes the files, and before anything is written there.)
        key = self._job(work, lambda *_: self.save_jobs.discard(key), busy=False, pool=self.sidecar_pool)
        self.save_jobs.add(key)

    def _store_taken(self, steps, stored, marked):
        """What was read beside the photos goes into the catalog; on a photo that is open it is a step of the history."""
        if not stored and not marked:
            return
        if steps:
            self.undo_history.append(_step('讀取 XMP 的設定', steps))
            self.redo_history.clear()
            self._sync_history()
        self._mark_saved(stored)
        self._marks_changed(marked)
        for shot in (*stored, *marked):
            self.catalogued.add(shot.path)
            taken = self.sidecar_taken.get(shot.path)
            if taken is not None:
                self.sidecar_taken[shot.path] = *taken[:2], self._stored_at(shot.path), taken[3]
        if self.catalog is None:
            self.sidecar_taken.clear()
        if steps:
            self._reload_changed_development(steps)
            self._sync()
            if any(change.shot is self.current for change in steps) and self.current.photo is not None:
                if self.current.portrait.in_use:
                    self._request_detection()
                self._queue_preview(1)

    # ---- files that are gone ----
    def _offer_gone(self, shots):
        if self.closing or self.closed:
            return
        if self.batch_job is not None or self.export_job is not None or self._dialog_open():
            QTimer.singleShot(700, self, lambda: self._offer_gone(shots))       # (not on top of another question)
            return
        shots = [shot for shot in shots if self.photo_index.get(shot.path) is shot
                 and (shot.edited or shot.catalog_mark != CatalogMark())
                 and shot.path not in self.pending_saves and shot.path not in self.sidecar_waiting]
        if not shots:
            return
        if self._ask_gone(len(shots)):
            for shot in shots:
                stored = self._stored_at(shot.path)
                self._queue_record(shot.path, EditSettings.from_edit(shot) if stored[0] else None,
                                   shot.catalog_mark if stored[1] else None, stored)
            self._run_sidecars()
            self._message(f'已把 {len(shots)} 張照片的設定檔寫回照片旁邊')
        else:
            self._as_unedited(shots)

    def _ask_gone(self, count):
        """Whether the files are to be written again."""
        box = QMessageBox(QMessageBox.Icon.Question, '照片旁邊的設定檔不見了',
                          tr(f'有 {count} 張照片旁邊的設定檔（XMP）不見了，可能是被刪除，或搬移時沒有一起帶走。'), parent=self)
        box.setInformativeText('這台電腦裡還留有這些照片的編輯。要把設定檔寫回去，還是當作沒有編輯過？')
        again = box.addButton('寫回設定檔', QMessageBox.ButtonRole.AcceptRole)
        plain = box.addButton('當作沒有編輯過', QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(again)
        box.setEscapeButton(again)
        exec_localized(box)
        return box.clickedButton() is not plain

    def _as_unedited(self, shots):
        """The photos as they come from the camera, rating and flag too, as one step that can be undone. Their edits stay
        among the earlier versions of the file (檔案 › 較早的 XMP 版本)."""
        self._let_go()
        self._commit_crop()
        changes = []
        for shot in shots:
            try:
                self.xmp_history.add(new_place(shot.path), packet_for(
                    shot.path, EditSettings.from_edit(shot), shot.catalog_mark, adobe=False))
            except (OSError, ValueError, sqlite3.Error) as error:
                _LOG.warning('The earlier settings were not kept: %r', error)
            self._invalidate_match(shot)
            change = _change(shot, {**EditSettings().changes(), 'reference_epoch': -1, 'catalog_mark': CatalogMark()})
            if change is not None:
                changes.append(change)
        if not changes:
            return
        self._record_edit('當作沒有編輯過', changes)
        self._marks_changed([change.shot for change in changes if 'catalog_mark' in change.after])
        self._sync()
        if self.current is not None and self.current.photo is not None:
            self._queue_preview(1)
        self._message(f'已把 {len(changes)} 張照片還原成沒有編輯過，可復原。')

    # ---- the question about a file that was changed elsewhere ----
    def _keep_mine(self, shot):
        """The edits here count: they are stored again and take the place of what the file says."""
        seen = self.sidecar_seen.pop(shot.path, None)
        if seen is not None:
            self.sidecar_over[shot.path] = seen
        self._mark_saved([shot])

    def _file_of(self, path):
        """The settings file of a photo, also of one that has none yet."""
        opened = find(path)
        return new_place(path) if opened is None else opened.file


def _change(shot, values):
    from .desktop import PhotoChange
    return PhotoChange.apply(shot, **values)


def _step(title, changes):
    from .desktop import HistoryEntry
    return HistoryEntry(title, tuple(changes))
