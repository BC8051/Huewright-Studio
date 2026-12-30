"""Photos that were renamed or moved outside of the application (2.8, owner decision 2026-12-25: "make it an option:
when a changed file name is noticed, ask whether to bring the earlier edits over").

The catalog knows a photo by its path. A photo opened under a path it has nothing for is looked up by size and time
(edit_state.EditStore.find_moved) among the records whose file is gone. What is found is applied as one ordinary
step of the history (Ctrl+Z takes it back) and stored under the new path; the old record stays where it is, because
"gone" may also be a disk that is not connected.

3.2: the uncompressed RAW files of a burst have one size, and from a memory card one time. Their content is asked then: a
fingerprint is stored beside the edits a moment after them (photo_prints.py), and read from the photos only where size and
time leave a choice. With it photos are found as well that have changed names among themselves, where each showed the
edits of the other: they are in the same question, and in the same step.
"""
from dataclasses import replace
from functools import lru_cache
import logging
from pathlib import Path
import sys

from PySide6.QtCore import QStorageInfo, QThreadPool, QTimer
from PySide6.QtGui import QActionGroup, QIcon
from PySide6.QtWidgets import QCheckBox, QMessageBox

from .edit_state import CatalogMark, EditSettings, _kin
from .i18n import exec_localized, tr
from .photo_copies import file_of, number_of

SETTING = 'catalog/moved'
CHOICES = (('ask', '每次詢問'), ('always', '一律套用之前的編輯'), ('never', '不套用'))
# Fingerprints are read this long after the edits were stored (ms), so many photos in one job, with a pause in between; and
# not while a folder is being opened or thumbnails are read, but no longer than so many looks.
PRINTS_AFTER, PRINTS_EACH, PRINTS_PAUSE, PRINTS_PATIENCE = 1_500, 24, 150, 40

_LOG = logging.getLogger(__name__)


@lru_cache(maxsize=512)
def numbers_stay(folder):
    """Whether the numbers the file system gives its files are good for knowing a renamed one again. On a memory card (FAT,
    exFAT) they are a place in the folder's list or are given out anew each time the card is put in."""
    kind = bytes(QStorageInfo(str(folder)).fileSystemType()).lower()
    return b'fat' not in kind and kind != b'msdos'


def _node(signature):
    return getattr(signature, 'node', '')


class MovedPhotos:
    """Part of the main window."""

    # ---- what the photos look like (3.2) ----
    def _start_prints(self):
        self.prints_pool = QThreadPool(self)
        self.prints_pool.setMaxThreadCount(1)
        if sys.platform == 'darwin':
            self.prints_pool.setStackSize(8 * 1024 * 1024)
        self.prints_waiting = {}            # path -> signature of photos whose edits were stored: their files are read soon
        self.prints_job = None
        self.prints_looks = 0               # how often reading them was put off
        self.prints_opened = 0              # the folder request that was the last to be done
        # Photos with a name in doubt: they are not compared with their settings files before it is known whose name that is
        # (`_look_beside`). And, by path, the signatures of these and of all of the same size and time (set on a worker).
        self.names_doubted, self.names_held = set(), {}
        self.names_left = {}                # path -> fingerprint of photos the user has said no for: once a session
        self.prints_timer = QTimer(self)
        self.prints_timer.setSingleShot(True)
        self.prints_timer.timeout.connect(self._make_prints)
        if self.catalog is not None:
            self.catalog.numbers_stay = numbers_stay

    def _quiet_job(self, *work, **options):
        """`_job` for what goes on in the background by itself. It is no work of the user's, for which a thumbnail that is being drawn
        in the background gives way (and is drawn again from the beginning)."""
        look, self.look_job = getattr(self, 'look_job', None), None
        try:
            return self._job(*work, **options)
        finally:
            self.look_job = look

    def _prints_soon(self, paths, stored=True):
        """The edits of these photos have just been stored: what the photos look like is stored too, in a while.
        (`stored` False: they were a long time ago.)"""
        if self.catalog is None or self.closing or self.closed:
            return
        paths = {file_of(path) for path in paths}
        if stored:
            self._snapshots_saved(paths)
        for path in paths:
            shot = self.photo_index.get(path)
            if (shot is not None and shot.signature is not None
                    and not (stored and self.catalog.has_read(path, shot.signature))):
                self.prints_waiting[path] = shot.signature
        if self.prints_waiting and self.prints_job is None and not self.prints_timer.isActive():
            self.prints_looks = 0
            self.prints_timer.start(PRINTS_AFTER)

    def _make_prints(self):
        if self.closing or self.closed or self.prints_job is not None or not self.prints_waiting:
            return                              # (what a closing window leaves is read when the folder is opened next)
        if (self.folder_request != self.prints_opened or self.loading or self.thumbnail_running
                or self.batch_job is not None or self.export_job is not None) and self.prints_looks < PRINTS_PATIENCE:
            self.prints_looks += 1
            self.prints_timer.start(PRINTS_AFTER // 2)
            return
        group = {path: self.prints_waiting.pop(path) for path in list(self.prints_waiting)[:PRINTS_EACH]}
        catalog, stop = self.catalog, self.close_stop.is_set

        def done(_, error):
            self.prints_job = None
            if error:                           # (the catalog is held by another program: with the next edit, or folder)
                _LOG.info('Fingerprints were not stored: %s', error[:200])
            if self.prints_waiting and not self.closing and not self.closed:
                self.prints_timer.start(PRINTS_PAUSE)
        self.prints_job = self._quiet_job(lambda _: catalog.make_prints(group, stop=stop), done, busy=False, pool=self.prints_pool)

    def _names_in_doubt(self, signatures):
        """On the worker that opens a folder: the photos whose file can be another one than their record was made for."""
        if self.catalog is None or self._moved_choice() == 'never':
            return ()
        try:
            doubted = self.catalog.doubtful(signatures)
        except Exception as error:      # noqa: BLE001 - the folder opens with what the catalog has
            _LOG.warning('The names of the photos were not looked at: %r', error)
            return ()
        if doubted:
            kinds = {_kin(signatures[path]) for path in doubted}
            self.names_held.update({path: now for path, now in signatures.items() if _kin(now) in kinds})
            self.names_doubted.update(doubted)
        return doubted

    def _names_settled(self, doubted, brought=()):
        """It is known whose names these are: the settings files count again. Not at once for the photos that got their own
        edits: what is stored for them is compared with the file, or takes its place (sidecar.write)."""
        self.names_doubted -= doubted
        self._look_later(tuple(path for path in doubted if path not in brought))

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
            self.names_left.clear()
            self._look_for_moved(tuple(self.photo_index))

    def _look_for_moved(self, paths):
        """Look, on a worker, for the earlier records of photos that were just opened without any."""
        self.prints_opened = self.folder_request
        held = {path: now for path, now in self.names_held.items() if path in self.photo_index}
        for path in held:
            del self.names_held[path]
        doubted = self.names_doubted & held.keys()
        # (3.2: the place of a photo in an album is no edit. It follows without a question, also where edits are not to.)
        if self.catalog is None or self._moved_choice() == 'never' and not (self.album_list or self.catalog.given):
            self._names_settled(doubted)
            return
        photos, back, came, others = {}, {}, {}, set()
        for path in dict.fromkeys((*paths, *held)):
            shot = self.photo_index.get(path)
            if (shot is None or shot.signature is None or number_of(path)
                    or path in self.moved_asked and path not in held):
                continue
            now = held.get(path, shot.signature)
            with_rows = path in self.catalog.with_snapshots or path in self.catalog.with_albums or path in self.catalog.given
            plain = self._says_nothing(shot) and not with_rows
            if not shot.edited and shot.catalog_mark == CatalogMark() and self.catalog.of_another(path, now):
                others.add(path)
                plain = True
            since = self.sidecar_since.pop(path, None)
            if since is not None:               # (3.1: it has the settings of the file that came with it)
                came[path] = now, *since
                if self.catalog.of_another(path, now):      # (its file came along; copies and snapshots under this name are still the other one's)
                    others.add(path)
            elif not plain and (path in self.catalogued or path in held or with_rows):
                back[path] = now                # (its record may be the one of before a journey: EditStore._came_back)
            elif plain:                         # (also with a record that says nothing: earlier edits taken back)
                photos[path] = now
        if not photos and not back and not came:
            return
        asked = {*photos, *back, *came}
        before = self.moved_asked & held.keys()         # (open here since before they were looked at again)
        self.moved_asked.update(asked)
        catalog, stop = self.catalog, self.close_stop.is_set
        signatures = {**photos, **back, **{path: now for path, (now, *_) in came.items()}}
        brought = {path: own and name == path.name for path, (_, _, own, name) in came.items()}

        def find(_):
            found, unsure = catalog.find_moved({**photos, **{path: signatures[path] for path in came}}, back=back,
                                               stop=stop, brought=brought, others=others)
            # Edits made after the file was last written here (it could not be, or was not to be; or the folder was renamed
            # while the photo was open) are in the catalog alone, under the former path.
            there = {path: found.pop(path) for path in came if path in found}
            rows = self.sidecars.rows([Path(record.old) for record in there.values() if record.old]) if there else {}
            shown = set()                       # what these photos show stays, and all else under their names is exchanged
            for path, record in there.items():
                row = rows.get(Path(record.old))
                later = record.revision > (came[path][1] if row is None else max(row.stored))
                if record.takes or later:
                    found[path] = record
                    if path in others and not later:
                        shown.add(path)
                elif record.copies or record.snapshots or record.albums or record.opened:   # (3.2: the file has the photo's edits, and says nothing of these)
                    found[path] = replace(record, state=None, mark=None)
            return found, unsure, catalog.unprinted(signatures), {path: record for path, record in there.items() if path not in found}, shown

        def completed(result, error):
            if error:                           # (a catalog that is locked just now: the next opening looks again)
                self.moved_asked.difference_update(asked)
                self.sidecar_since.update({path: tuple(since) for path, (_, *since) in came.items()})
                self._names_settled(doubted)
                return
            found, unsure, bare, known, shown = result
            self._prints_soon(bare, stored=False)
            found = {path: replace(record, state=EditSettings.from_edit(self.photo_index[path]), mark=self.photo_index[path].catalog_mark)
                     if path in shown and path in self.photo_index else record
                     for path, record in found.items() if self.names_left.get(path, '') != (record.own or None)}
            if before & found.keys():
                self._open_again(held, before)
                return
            offered = {path: record for path, record in ((path, self._later_than_the_file(path, record, came)) for path, record in found.items()) if record}
            # Photos that brought all the record has in their files are at another place too. (Not noted, two records were theirs after the next
            # change of name, and nobody knew which: their copies, snapshots and places in albums stayed behind.)
            known.update((path, record) for path, record in found.items() if path not in offered)
            if pairs := {record.old: path for path, record in known.items() if record.old and not (record.there or record.takes or record.kept)}:
                self._quiet_job(lambda _: catalog.note_moved(pairs), lambda *_: None, busy=False, pool=self.prints_pool)
            self._offer_moved(offered, unsure, doubted)
        self._job(find, completed, busy=False, pool=self.prints_pool)

    def _open_again(self, held, before):
        """Photos changed names while they were open here. What is held of them under those names (`before`) is another
        photo's: its picture, its steps of the history (`_is_listed`). They are opened as if for the first time. `held`: path
        -> signature of all of their size and time."""
        if self.closing or self.closed:
            return
        self._let_go()
        self._commit_crop()
        if (self.batch_job is not None or self.export_job is not None or self._dialog_open()
                or self.pending_saves or self.pending_marks or self.save_jobs):
            QTimer.singleShot(700, self, lambda: self._open_again(held, before))
            return
        changed = []
        for path in before & self.photo_index.keys():
            was, now = _node(self.photo_index[path].signature), _node(held[path])
            if not (was and was == now and numbers_stay(path.parent)):      # (else it is still the file it was)
                changed.append(path)
        self._forget_pictures(changed)
        for path in changed:
            del self.photo_index[path]
        self.moved_asked.difference_update(held)
        self.names_doubted.difference_update(held)
        if self.folder is not None:
            self.browse_folder(self.folder)
        elif self.album is not None:
            self._open_album(self.album)
        else:
            self.add_files([path for path in self.display_paths if path in held])

    def _forget_pictures(self, paths):
        """The thumbnails and eyes kept for these names are of the photos that had them before."""
        cache, eyes, asked = self.thumb_cache, self.eyes, []
        for path in paths:
            shot = self.photo_index.get(path)
            if shot is None:
                continue
            asked.append((path, shot.signature))
            shot.entry.setIcon(QIcon())
            shot.thumb_stamp, shot.thumb_look = -1, False
            self.thumbnail_requested.discard(shot)
            self.quick_looks.pop(path, None)
            record = eyes.records.get(path)
            if record is not None:
                record.signature = None         # (Eyes.known: of an earlier state of the file)

        def forget(_):
            for path, signature in asked:
                cache.forget(path, signature)
                eyes._kept('replaced', path)
        self._job(forget, lambda *_: self._queue_thumbnails(), busy=False, pool=self.prints_pool)

    def _later_than_the_file(self, path, record, came):
        """What the catalog has of a photo that came with its file (`came`), as it is to be offered; None: nothing else."""
        shot = self.photo_index.get(path)
        if path not in came or shot is None or record.takes:
            return record
        if record.mark is None:
            return record
        mark = record.mark
        if not came[path][2]:                   # (the file was written elsewhere: no mark of it is taken away)
            mark = CatalogMark(mark.rating or shot.catalog_mark.rating, mark.tag or shot.catalog_mark.tag,
                               mark.flag or shot.catalog_mark.flag)
        same = record.state is None or record.state.says_the_same(EditSettings.from_edit(shot))
        rows = record.copies or record.snapshots or record.albums or record.opened
        return None if same and mark == shot.catalog_mark and not rows else replace(record, mark=mark)

    def _says_nothing(self, shot):
        """The photo has no edits, marks, copies or snapshots."""
        return (not shot.edited and shot.catalog_mark == CatalogMark() and not self._copies_of(shot.path)
                and shot.path not in self.catalog.with_snapshots)

    def _only_albums(self, path, record):
        """The photo has changed its name, and nothing but its place in albums goes with it, or what the rules gave it: nothing to
        ask about."""
        return (bool(record.albums or record.opened or record.takes) and record.state is None and record.mark in (None, CatalogMark())
                and not record.copies and not record.snapshots and self._says_nothing(self.photo_index[path]))

    def _offer_moved(self, found, unsure, doubted=frozenset()):
        """`doubted`: photos that were not compared with their settings files yet (`_names_settled`)."""
        if self.closing or self.closed:
            return
        if self.batch_job is not None or self.export_job is not None or self._dialog_open():
            QTimer.singleShot(700, lambda: self._offer_moved(found, unsure, doubted))       # (not on top of another question)
            return
        touched = {change.shot.file for entry in self.undo_history for change in entry.changes if self._is_listed(change.shot)}
        found = {path: record for path, record in found.items() if path in self.photo_index and path not in touched
                 and (record.old or record.takes)}
        quiet = {path: record for path, record in found.items() if self._only_albums(path, record)}
        if quiet:
            self._apply_moved(quiet)
            found = {path: record for path, record in found.items() if path not in quiet}
        choice = self._moved_choice()
        unsure = 0 if choice == 'never' else unsure
        doubt = tr(f'另有 {unsure} 張無法確定是哪一張，沒有套用。') if unsure else ''
        if not found or choice == 'never' or choice == 'ask' and not self._ask_moved(found, doubt):
            self.names_left.update((path, record.own) for path, record in found.items() if record.own)
            self._bring_rows({path: replace(record, state=None, mark=None, copies=(), snapshots=()) for path, record in found.items()
                              if (record.albums or record.opened) and not record.takes})
            if unsure and not found:
                # 3.0: said. Frames of a burst (uncompressed RAW: one size, and on a card one time) that were renamed
                # came up without their edits and without a word; the question below is only asked when at least
                # one photo was recognised.
                self._tell_unsure(unsure)
            self._names_settled(doubted)
            return
        self._apply_moved(found)
        self._names_settled(doubted, found)
        if unsure and self._moved_choice() != 'ask':        # (when asked, the question itself said so)
            self._tell_unsure(unsure)
        self._message(f'已為 {len(found)} 張改名或搬移的照片套用之前的編輯')

    def _moved_stepped(self, entry, forward):
        """Undo or redo has passed the step that applied earlier edits."""
        held = getattr(self, 'moved_steps', None)
        if held is None or held[0] is not entry or self.catalog is None:
            return
        self.catalog.bind({path: own if forward else before for path, (before, own) in held[3].items()}, own=forward)
        try:
            (self.catalog.note_moved if forward else self.catalog.forget_moved)(held[1], kept=held[2])
        except Exception as error:      # noqa: BLE001 - a catalog that is busy just now: the step itself stands
            _LOG.warning('The earlier records could not be marked: %r', error)
        self._snapshots_stepped(held[4], forward)

    def _tell_unsure(self, count):
        box = QMessageBox(QMessageBox.Icon.Information, '照片改名或搬移',
                          tr(f'有 {count} 張照片無法確定是之前編輯過的哪一張，之前的編輯沒有套用。'), parent=self)
        box.setInformativeText('這些照片的檔案大小和時間與另一張完全相同（連拍的未壓縮 RAW 常會這樣）。3.2 之前存的編輯沒有記下照片的內容，'
                               '內容也相同的檔案則無從分辨，改名之後就認不出來。把檔名改回原來的名稱，之前的編輯就會回來。')
        box.addButton('知道了', QMessageBox.ButtonRole.AcceptRole)
        exec_localized(box)

    @staticmethod
    def _dialog_open():
        from PySide6.QtWidgets import QApplication
        return QApplication.activeModalWidget() is not None

    def _ask_moved(self, found, doubt):
        text = tr(f'有 {len(found)} 張照片看起來是改過檔名或搬過位置的，要套用之前的編輯嗎？')
        box = QMessageBox(QMessageBox.Icon.Question, '照片改名或搬移', text, parent=self)
        empty = sum(not record.old for record in found.values())
        copies = sum(len(record.copies) for record in found.values())
        snapshots = sum(len(record.snapshots) for record in found.values())
        box.setInformativeText('\n'.join(filter(None, (
            tr('編輯、評分、旗標和標籤都會帶過來，可以用復原取消。'),
            tr(f'{copies} 個虛擬副本也會帶過來。') if copies else '',
            tr(f'{snapshots} 個快照也會帶過來。') if snapshots else '',
            tr(f'其中 {empty} 張沒有編輯過，現在顯示的是之前同名照片的編輯，會拿掉。') if empty else '', doubt))))
        box.setDetailedText('\n'.join(self._moved_line(record.old, path) if record.old else tr(f'{path.name}（沒有編輯過）')
                                      for path, record in found.items()))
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
            # (What another photo of this name had goes, whatever this one has.)
            state = EditSettings() if record.state is None and record.takes else record.state
            values = state.changes() if state is not None else {}
            if state is not None:
                shot.settings_ready = True
            change = PhotoChange.apply(shot, **values, catalog_mark=shot.catalog_mark if record.mark is None else record.mark)
            if change is not None:
                changes.append(change)
            changes += self._bring_copies(shot, record.copies)
        # (Not of a name that another photo has by now: the record there gives way when that photo gets its own.)
        pairs = {record.old: path for path, record in found.items() if record.old and not record.there and not record.kept}
        kept = {(record.kept, record.old): path for path, record in found.items() if record.kept}
        former = {path: (record.takes, record.own) for path, record in found.items() if record.takes}
        self.catalog.note_moved(pairs, kept=kept)
        self.catalog.bind({path: record.own for path, record in found.items()})
        self._bring_rows(found)
        self._given_moved(found)
        # 3.1: the settings file that was left behind goes after its photo (sidecar._bring)
        self.sidecar_former.update({path: Path(old) for old, path in pairs.items()})
        self._forget_pictures([path for path, record in found.items() if record.takes or record.there or record.kept])
        whole = [shot for path in former for shot in (self.photo_index[path], *self._copies_of(path))]
        if not changes:                     # (a photo that is back where it was, with what it already shows)
            self._mark_saved(whole)         # (it is its own from now on)
            return
        self._record_edit('套用之前的編輯', changes)
        self._mark_saved(whole)             # (what was there gives way as a whole, also where it was the same)
        if any('gone' in change.after for change in changes):
            self._list_copies()
        # 3.0 (owner: decide the best): taken back with undo, the earlier edits are offered again at the next start,
        # as after 不要. They were marked as brought over for good, and nothing could reach them any more.
        self.moved_steps = self.undo_history[-1], pairs, kept, former, found
        self._marks_changed([change.shot for change in changes if 'catalog_mark' in change.after])
        self._sync()
        if self.current is not None and self.current.path in found:
            if self.current.portrait.in_use:
                self._request_detection()
            self._queue_preview(1)
