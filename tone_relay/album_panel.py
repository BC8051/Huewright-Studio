"""Albums (相簿, 3.2, 4-8): the part of the window. albums.py has the tables.

An open album is the list of photos, as a folder is: `folder` is None then and `album` says which. Filters, orders, the eye view, two
photos side by side, copying settings and exports know nothing of it.

Taking a photo out of an album is not deleting it. The key Delete takes out here, as in Lightroom Classic, where the album is what one
is working on; the entry of the menu has other words then, and so has the question. To delete a photo from the program one goes to its
folder (在資料夾中顯示).

What can be away. A photo of an album is often on a disk that is not connected, or was renamed. It stays in the list with what the
catalog has of it (`missing`), is shown as 找不到, and can be rated: its record is under its path as ever. Whether the files are there
is asked by threads of their own, one for each disk: a network drive that is not connected answers after half a minute, and the album
comes up without it after a second. A photo that was renamed is found again when its new place is opened (moved_photos.py)."""
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import sys
from threading import Event, Lock, Thread
from time import monotonic

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFrame, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QVBoxLayout)

from . import photo_grid
from .adobe import xml_text
from .albums import LONGEST, Album
from .edit_state import EditSettings, file_signature, look_digest
from .failures import describe
from .i18n import exec_localized, set_text, set_tooltip, tr
from .photo_copies import file_of, number_of
from .photo_facts import Facts
from .widgets import label

ONLY_HERE = '相簿收集各資料夾的照片，檔案留在原處，不會搬動或複製。相簿只存在這台電腦的編輯目錄裡。'
MISSING = '找不到這張照片'
OPEN = 'albums/open'            # the setting: the album that was open last, '' when it was a folder
SOON = 1.                       # seconds an album waits for the disks its photos are on before it is shown
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class AlbumStep:
    """A step of the history that changes no photo but an album. `parts`: (what, album, before, after)."""
    title: str
    name: str
    parts: tuple                    # (in any order: none of them depends on another)
    changes: tuple = ()


def disk_of(path):
    """What answers for a file, as far as its name says: the drive, on Linux and macOS the first folders (/Volumes/NAS)."""
    return path.anchor if sys.platform == 'win32' else path.parts[:3]


class Reach:
    """Which of these files are there: asked by one thread for each disk, none of which anybody has to wait for."""

    def __init__(self, files):
        self.there, self.away = {}, set()       # file -> its signature now; files that are not there
        self.files, self._lock, self._more = set(files), Lock(), Event()
        disks = {}
        for file in files:
            disks.setdefault(disk_of(file), {}).setdefault(file.parent, []).append(file)
        self.left = len(disks)
        for folders in disks.values():
            Thread(target=self._ask, args=(folders,), daemon=True).start()     # (one that hangs does not hold up the program's end)

    def _ask(self, folders):
        there, away = {}, set()
        try:
            for folder, files in folders.items():
                if not os.path.isdir(folder):
                    away.update(files)              # (one question for all of its photos)
                    continue
                for file in files:
                    try:
                        there[file] = file_signature(file)
                    except (OSError, ValueError):
                        away.add(file)
        finally:
            with self._lock:
                self.there.update(there)
                self.away |= away
                self.left -= 1
            self._more.set()

    def wait(self, seconds):
        until = monotonic() + seconds
        while self.left and self._more.wait(max(0., until - monotonic())):
            self._more.clear()

    def answers(self):
        """(the files that are there, those that are not, those whose disk has not answered yet)."""
        with self._lock:
            return dict(self.there), set(self.away), self.files - self.there.keys() - self.away


class AlbumName(QDialog):
    """A new album, or another name for one."""

    def __init__(self, parent, title, names, name='', selected=0):
        super().__init__(parent)
        self.names = {one.casefold() for one in names} - {name.casefold()}
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.addWidget(label('相簿的名稱'))
        self.line = QLineEdit(name)
        self.line.setMaxLength(LONGEST)
        self.line.selectAll()
        layout.addWidget(self.line)
        self.note = label('', 'Meta', True)
        layout.addWidget(self.note)
        self.include = QCheckBox(f'加入選取的 {selected} 張照片')
        self.include.setVisible(selected > 0)
        self.include.setChecked(selected > 1)
        layout.addWidget(self.include)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('確定')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.line.textChanged.connect(self._look)
        self._look()

    def name(self):
        return xml_text(self.line.text()).strip()[:LONGEST].rstrip()

    def _look(self, *_):
        name = self.name()
        taken = name.casefold() in self.names
        set_text(self.note, '已經有這個名稱的相簿。' if taken else ONLY_HERE)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(name) and not taken)


class ChooseAlbum(QDialog):
    """Which album the selected photos go into: one of the list, found by typing, or a new one of that name."""

    def __init__(self, parent, albums, inside, count):
        super().__init__(parent)
        self.albums, self.inside, self.count = albums, inside, count
        self.setWindowTitle('加入相簿')
        self.setMinimumSize(360, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(label(f'把選取的 {count} 張照片加入哪一本相簿？'))
        self.line = QLineEdit()
        self.line.setMaxLength(LONGEST)
        self.line.setPlaceholderText('搜尋相簿，或輸入新相簿的名稱')
        layout.addWidget(self.line)
        self.rows = QListWidget()
        layout.addWidget(self.rows, 1)
        layout.addWidget(label(ONLY_HERE, 'Meta', True))
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('加入')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.rows.itemActivated.connect(lambda _item: self.accept())
        self.rows.currentItemChanged.connect(self._sync)
        self.line.textChanged.connect(self._fill)
        self._fill()

    def typed(self):
        return xml_text(self.line.text()).strip()[:LONGEST].rstrip()

    def _fill(self, *_):
        typed = self.typed()
        with QSignalBlocker(self.rows):
            self.rows.clear()
            for album in self.albums:
                if typed.casefold() in album.name.casefold():
                    full = self.inside.get(album.id, 0) >= self.count
                    item = QListWidgetItem(f'{album.name}   ·   {album.count}' + (f'   ·   {tr("已經在裡面")}' if full else ''))
                    item.setData(Qt.ItemDataRole.UserRole, album)
                    if full:
                        item.setFlags(Qt.ItemFlag.NoItemFlags)
                    self.rows.addItem(item)
            if typed and not any(album.name.casefold() == typed.casefold() for album in self.albums):
                item = QListWidgetItem(tr(f'建立新相簿「{typed}」'))
                item.setData(Qt.ItemDataRole.UserRole, typed)
                self.rows.addItem(item)
            first = next((row for row in range(self.rows.count()) if self.rows.item(row).flags() & Qt.ItemFlag.ItemIsEnabled), -1)
            self.rows.setCurrentRow(first)
        self._sync()

    def chosen(self):
        """An Album, the name of a new one, or None."""
        item = self.rows.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None and item.flags() & Qt.ItemFlag.ItemIsEnabled else None

    def _sync(self, *_):
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self.chosen() is not None)


class Albums:
    """Part of the main window."""
    album = None                        # the album that is the list now

    def _start_albums(self):
        self.album_list = []            # [Album] as read last
        self.album_places = {}          # path -> the order it came in: what is in the open album
        self.album_ranks = {}           # the same with those that were taken out since: undo puts them back where they were
        self.album_told = None          # the language the list of the albums is in
        self.album_waits = 0            # photos of it that gave way to another one of their name and were not found yet
        self.missing = set()            # files of the open album that are not there, or whose disk has not answered
        self.album_reach = None         # the disks that were asked (Reach), while one has not answered
        self.album_timer = QTimer(self)
        self.album_timer.setInterval(400)
        self.album_timer.timeout.connect(self._album_heard)
        self.facts_lent = set()         # files of `missing` that nothing is known of: `facts` has an empty entry
        self.ready_lent = set()         # photos of `missing` whose file was never opened: what it says of settings is not asked for
        self.make_album_action = QAction('建立相簿…', self)
        self.make_album_action.setShortcut(QKeySequence('Ctrl+N'))      # (as in Lightroom Classic)
        self.make_album_action.triggered.connect(self._make_album)
        self.to_album_action = QAction('加入相簿…', self)
        self.to_album_action.triggered.connect(self._choose_album)
        self.from_album_action = QAction('從相簿移出', self)
        self.from_album_action.triggered.connect(self._take_from_album)
        self.to_folder_action = QAction('在資料夾中顯示', self)
        self.to_folder_action.triggered.connect(self._show_in_folder)
        QTimer.singleShot(0, self, self._read_albums)

    # ---- the list of the albums ----
    def _build_album_page(self):
        from .history_panel import ShortButton, make_rows
        panel = QFrame()
        panel.setObjectName('Side')
        column = QVBoxLayout(panel)
        column.setContentsMargins(12, 14, 8, 12)
        column.setSpacing(7)
        column.addWidget(label('相簿', 'Section'))
        self.album_button = ShortButton('建立相簿…')
        self.album_button.clicked.connect(self._make_album)
        set_tooltip(self.album_button, ONLY_HERE)
        column.addWidget(self.album_button)
        self.album_note = label(ONLY_HERE, 'Meta', True)
        column.addWidget(self.album_note)
        self.album_rows = make_rows('相簿')
        self.album_rows.itemClicked.connect(self._album_clicked)
        self.album_rows.itemActivated.connect(self._row_activated)
        self.album_rows.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.album_rows.customContextMenuRequested.connect(self._album_menu)
        self.album_rows.hide()
        column.addWidget(self.album_rows, 1)
        column.addStretch(0)
        return panel

    def _build_album_actions(self, photos_menu, view_menu):
        photos_menu.addSeparator()
        for action in (self.to_album_action, self.to_folder_action, self.make_album_action):    # (taking out: the key's own entry)
            photos_menu.addAction(action)
        photos_menu.addSeparator()
        photos_menu.addAction('開檔自動套用規則…', self._rules_dialog)     # (open_rules_dialog.py)
        view_menu.addAction('相簿', self._show_albums)

    def _show_albums(self, on=True):
        self._show_side('albums', on)

    def _read_albums(self):
        """Names and numbers, on a worker."""
        catalog = self.catalog
        if catalog is None:
            return

        def read(albums, error):
            if error:
                _LOG.warning('The albums were not read: %s', error[:200])
            else:
                self._albums_are(albums)
        self._quiet_job(lambda _: catalog.albums(), read, busy=False, pool=self.save_pool)      # (after what is being stored)

    def _albums_are(self, albums):
        self.album_list = albums
        if self.album is not None:
            mine = next((album for album in albums if album.id == self.album.id), None)
            if mine is None:
                self._leave_album()
            elif mine.name != self.album.name:
                self.album = mine
                self._sync_photo_menu()
        self._fill_albums()

    def _fill_albums(self):
        from .history_panel import DONE, ENTRY, NOTE, NOW, STATE
        if not hasattr(self, 'album_rows'):
            return
        self.album_told = self.language
        rows, held = self.album_rows, self.album_rows.verticalScrollBar().value()
        rows.clear()
        self.album_note.setVisible(not self.album_list)
        rows.setVisible(bool(self.album_list))
        for album in self.album_list:
            item = QListWidgetItem(album.name)
            here = self.album is not None and album.id == self.album.id
            for role, value in ((NOTE, tr(f'共 {album.count} 張照片')), (STATE, NOW if here else DONE), (ENTRY, album)):
                item.setData(role, value)
            item.setToolTip(f'{album.name}\n' + tr('點一下打開，按右鍵可以加入照片、重新命名或刪除'))
            rows.addItem(item)
        rows.verticalScrollBar().setValue(held)
        self.album_button.setEnabled(self.catalog is not None and self.catalog.has_prints)

    def _album_clicked(self, item):
        from .history_panel import ENTRY
        self._open_album(item.data(ENTRY))

    def _album_menu(self, position):
        from .history_panel import ENTRY
        item = self.album_rows.itemAt(position)
        if item is None:
            return
        album, menu, selected = item.data(ENTRY), QMenu(self.album_rows), self._selected_photos()
        menu.addAction('打開', lambda: self._open_album(album))
        add = menu.addAction(f'加入選取的 {len(selected)} 張照片' if selected else '加入選取的照片', lambda: self._add_to_album(album))
        add.setEnabled(bool(selected) and (self.album is None or album.id != self.album.id))
        menu.addSeparator()
        menu.addAction('重新命名…', lambda: self._rename_album(album))
        menu.addAction('刪除相簿…', lambda: self._delete_album(album))
        exec_localized(menu, self.album_rows.viewport().mapToGlobal(position))

    # ---- opening one ----
    def _open_album(self, album, quiet=False):
        """The photos of an album become the list. `quiet`: it is open already, and something about it has changed."""
        if self.catalog is None:
            return
        self.folder_request += 1
        request, catalog = self.folder_request, self.catalog
        if not quiet:
            self._message(f'讀取相簿「{album.name}」…')
        known = {path: shot.signature for path, shot in self.photo_index.items()}

        def read(_):
            from .desktop import SCAN, _stored_settings, _unread
            places, waits = catalog.album_photos(album.id)
            stored = {file_of(place.path): place.signature for place in places}
            reach = Reach(stored)
            reach.wait(SOON)
            there, away, silent = reach.answers()
            absent = {file: stored[file] for file in away | silent}
            now = {**absent, **there}
            with catalog.reading_away(absent):
                settings = _stored_settings(catalog, _unread(now, known, now))
            self._facts_ahead(there)
            return places, waits, reach, now, absent, settings, self.fact_store.recall(absent), self._look_beside(there, SCAN)

        def opened(result, error):
            if request != self.folder_request or self.closing or self.closed:
                return
            if error:
                self._alert('無法讀取相簿', error)
                return
            places, waits, reach, now, absent, (stored, marks), facts, (found, left) = result
            if not quiet:
                self._note_missing({}, {})          # (of the album that was open)
            self.folder = None
            self.album = album
            self.settings.setValue(OPEN, str(album.id))
            self.album_places = {place.path: rank for rank, place in enumerate(places)}
            self.album_ranks = dict(self.album_places)
            self.album_waits = waits
            self._register_photos(tuple(now), stored, marks, now)
            self._note_missing(absent, facts)
            self._sidecars_found(found)
            paths = self._ordered(self._in_album())
            if quiet:
                self.display_paths = paths
                self._relist_kept()
                self._sync_photo_menu()
            else:
                self._set_gallery(True)
                self._display_photos(paths)
            self._fill_albums()
            self._sync_album()
            self.album_reach = reach if reach.left else None
            (self.album_timer.start if reach.left else self.album_timer.stop)()
            self._say_album(reach)
            self._tell_stored()
            rest = frozenset(left)
            self._look_for_moved([path for path in now if path not in absent and path not in rest])
            self._look_later(left)

        self._job(read, opened, busy=False)

    def _say_album(self, reach):
        """How many photos, and of how many the file is not there."""
        _, away, silent = reach.answers()
        count = sum(shot.file in away for shot in self._album_shots()) + self.album_waits
        waiting = sum(shot.file in silent for shot in self._album_shots())
        name, total = self.album.name, len(self.display_paths)
        self._message(f'相簿「{name}」共 {total} 張照片，{count} 張找不到，{waiting} 張所在的磁碟還沒有回應' if count and waiting else
                      f'相簿「{name}」共 {total} 張照片，{count} 張找不到' if count else
                      f'相簿「{name}」共 {total} 張照片，{waiting} 張所在的磁碟還沒有回應' if waiting else
                      f'相簿「{name}」共 {total} 張照片')

    def _album_shots(self):
        return [self.photo_index[path] for path in self.album_places if path in self.photo_index]

    def _note_missing(self, absent, facts):
        """`absent`: file -> the signature it had. Nothing asks for these files until the album is opened again."""
        back, self.missing = self.missing - absent.keys(), set(absent)
        for file in self.facts_lent - absent.keys():
            self.facts.pop(file, None)
        self.facts_lent = set()
        for file in absent:
            if file in facts or file not in self.facts:
                self.facts[file] = absent[file], facts.get(file, Facts())
            if file not in facts:
                self.facts_lent.add(file)
        lent = []
        for shot in self._album_shots():
            gone = shot.file in absent
            if bool(shot.entry.data(photo_grid.MISSING_ROLE)) != gone:
                shot.entry.setData(photo_grid.MISSING_ROLE, True if gone else None)
            sets = self.load_failed, self.look_failed, self.thumbnail_requested
            if gone:
                for asked in sets:
                    asked.add(shot)
                if not shot.settings_ready:
                    shot.settings_ready = True
                    self.ready_lent.add(shot)
                if shot.entry.icon().isNull():
                    lent.append(shot)
            elif shot.file in back:
                for asked in sets:
                    asked.discard(shot)
                if shot in self.ready_lent and not shot.edited:
                    shot.settings_ready = False
                self.ready_lent.discard(shot)
        self._last_pictures(lent)

    def _last_pictures(self, shots):
        """What photos that are not there looked like: the thumbnails that were kept, and no look at their files."""
        cache = self.thumb_cache
        work = [(shot, shot.path, shot.signature, EditSettings.from_edit(shot) if shot.drawn else None) for shot in shots]

        def read(_):
            pictures = {}
            for shot, path, signature, settings in work:
                picture = cache.get_look(path, signature, 168, look_digest(settings, path)) if settings is not None else None
                picture = cache.get(path, signature, 168) if picture is None else picture
                if picture is not None:
                    pictures[shot] = picture
            return pictures

        def got(pictures, error):
            from .desktop import thumbnail_icon
            for shot, picture in ({} if error else pictures).items():
                if shot.entry.icon().isNull():
                    shot.entry.setIcon(thumbnail_icon(picture, 168))
        if work:
            self._job(read, got, busy=False, pool=self.thumbnail_pool)

    def _album_heard(self):
        """A disk that had not answered when the album was shown may have by now."""
        reach = self.album_reach
        if reach is None or self.album is None or self.closing or self.closed:
            self.album_reach = None
            self.album_timer.stop()
            return
        there, _, silent = reach.answers()
        if not silent:
            self.album_reach = None
            self.album_timer.stop()
        if there.keys() & self.missing:
            self._open_album(self.album, quiet=True)
        elif not silent:
            self._say_album(reach)

    def _is_missing(self, shot):
        return shot is not None and shot.file in self.missing

    def _show_missing(self, shot):
        """In place of the photo: that it is not there, where it was, and what can be done."""
        if not self.eyes.single:
            self.quick_look.show_image(self._first_look(shot), MISSING,
                                       tr('磁碟可能沒有連接，或檔案已改名、搬移或刪除。照片留在相簿裡；在程式裡打開它現在所在的資料夾，就會認回來。')
                                       + f'\n{shot.file}')
            self.stage_stack.setCurrentWidget(self.quick_look)
        self.eyes.sync_controls()
        self._message(MISSING)
        set_text(self.file_status, f'{shot.title}   ·   {tr(MISSING)}')
        album = self.album

        def looked(there, error):
            if there and not error and self.album is album and album is not None and self._is_missing(shot):
                self._open_album(album, quiet=True)         # (the disk is there again)
        if shot.file not in (self.album_reach.answers()[2] if self.album_reach is not None else ()):
            self._job(lambda _: os.path.exists(shot.file), looked, busy=False, pool=self.quick_pool)

    def _in_album(self, paths=()):
        """What the list shows of an open album, in the order it came, or `paths` in theirs and what else there is: a new copy
        behind its photo. Without what was deleted."""
        deleted = self._deleted_paths()
        there = [path for path in sorted(self.album_places, key=self.album_places.get)
                 if (shot := self.photo_index.get(path)) is not None and not shot.gone and shot.file not in deleted]
        inside = set(there)
        listed = [path for path in paths if path in inside]
        held = set(listed)
        for path in there:
            if path not in held:
                places = [at for at, one in enumerate(listed) if file_of(one) == file_of(path)] if listed and number_of(path) else ()
                listed.insert(places[-1] + 1 if places else len(listed), path)
        return listed

    def _leave_album(self):
        """The open album was deleted: back to the folder that was open before."""
        self._close_album()
        folder = self.settings.value('last_photo_folder')
        if folder and os.path.isabs(folder):
            self.browse_folder(Path(folder), root=True)
        else:
            self._show_imported()

    def _close_album(self):
        """Another list takes its place."""
        if self.album is None:
            return
        self._note_missing({}, {})
        self.album, self.album_reach = None, None
        self.album_places, self.album_ranks, self.album_waits = {}, {}, 0
        self.album_timer.stop()
        self.settings.setValue(OPEN, '')
        self._fill_albums()
        self._sync_album()

    def _open_last_album(self, folder):
        """At the start: the album that was open, else `folder()`."""
        try:
            wanted = int(self.settings.value(OPEN, '') or 0)
        except ValueError:
            wanted = 0
        if not wanted or self.catalog is None:
            folder()
            return

        def read(albums, error):
            if self.folder is not None or self.album is not None or self.photos or self.closing or self.closed:
                return
            album = next((one for one in albums or () if one.id == wanted), None) if not error else None
            self._open_album(album) if album is not None else folder()
        self._job(lambda _: self.catalog.albums(), read, busy=False)

    # ---- the words of the menus ----
    def _sync_album(self, selected=None, idle=True):
        """At the end of `_sync_photo_menu`, too. In an album the key Delete takes out of it, and its entry says so."""
        if not hasattr(self, 'key_actions'):
            return
        if self.album_told not in (None, self.language):
            self._fill_albums()
        selected = self._selected_photos() if selected is None else selected
        there = self.catalog is not None and self.catalog.has_prints
        inside = self.album is not None
        self.make_album_action.setEnabled(there)
        self.to_album_action.setEnabled(there and bool(selected))
        for action in (self.from_album_action, self.to_folder_action):
            action.setVisible(inside)
            action.setEnabled(bool(selected))
        self.remove_photo_action.setVisible(not inside)     # (it would mean the same, or not: nobody could tell)
        set_text(self.key_actions['delete'], '從相簿移出' if inside else '刪除照片')

    # ---- changes, each a step of the history ----
    def _change_albums(self, title, name, change):
        """`change(catalog)` -> the parts of the step, or None when nothing was changed. Stored at once: what the step takes back is
        what was really changed."""
        self._let_go()
        try:
            parts = change(self.catalog)
        except Exception as error:      # noqa: BLE001 - a catalog that is held by another program
            self._alert('無法儲存相簿', describe(error))
            return False
        if parts:
            self.undo_history.append(AlbumStep(title, name, tuple(parts)))
            self.redo_history.clear()
            self._sync_history()
            self._read_albums()
        return bool(parts)

    def _album_photos_of(self, shots):
        return [(shot.path, shot.signature) for shot in shots if shot.signature is not None]

    def _make_album(self):
        if self.catalog is None or not self.catalog.has_prints:
            return
        selected = self._selected_photos()
        dialog = AlbumName(self, '建立相簿', [album.name for album in self.album_list], selected=len(selected))
        if exec_localized(dialog) != QDialog.DialogCode.Accepted:
            return
        self._new_album(dialog.name(), selected if dialog.include.isChecked() else ())
        self._show_albums()

    def _new_album(self, name, shots=()):
        def make(catalog):
            album = catalog.add_album(name)
            new = catalog.put_in_album(album.id, self._album_photos_of(shots)) if shots else []
            return [('there', album.id, False, True), *([('photos', album.id, new, True)] if new else [])]
        if self._change_albums('建立相簿', name, make):
            self._photos_joined(shots)
            self._message(f'已建立相簿「{name}」，加入 {len(shots)} 張照片' if shots else f'已建立相簿「{name}」')

    def _choose_album(self):
        selected = self._selected_photos()
        if not selected or self.catalog is None:
            return
        try:
            albums, inside = self.catalog.albums(1.), self.catalog.albums_of([shot.path for shot in selected])
        except Exception as error:      # noqa: BLE001
            self._alert('無法讀取相簿', describe(error))
            return
        dialog = ChooseAlbum(self, albums, inside, len(selected))
        if exec_localized(dialog) != QDialog.DialogCode.Accepted:
            return
        chosen = dialog.chosen()
        if isinstance(chosen, Album):
            self._add_to_album(chosen, selected)
        elif chosen:
            self._new_album(chosen, selected)

    def _add_to_album(self, album, shots=None):
        shots = self._selected_photos() if shots is None else shots
        photos = self._album_photos_of(shots)
        if not photos:
            return
        new = []

        def put(catalog):
            new.extend(catalog.put_in_album(album.id, photos))
            return [('photos', album.id, list(new), True)] if new else None
        if self._change_albums('加入相簿', album.name, put):
            self._photos_joined(shots)
            self._message(f'已把 {len(new)} 張照片加入相簿「{album.name}」')
            if self.album is not None and self.album.id == album.id:
                self._places_changed(new, True)
        elif not new:
            self._message(f'選取的照片已經在相簿「{album.name}」裡')

    def _photos_joined(self, shots):
        """These have a record in the catalog now: they are known again by what they look like."""
        files = {shot.file for shot in shots if shot.file not in self.missing}
        self.catalogued |= files
        self._prints_soon(files, stored=False)

    def _copies_join(self, copies):
        """Virtual copies made in an open album are in it, as in Lightroom Classic."""
        if self.album is None:
            return
        paths = [shot.path for shot in copies]
        self._ranked(paths)
        album, photos = self.album, self._album_photos_of(copies)
        self._store_snapshot(lambda catalog: catalog.put_in_album(album.id, photos), lambda _: self._read_albums())

    def _take_from_album(self):
        """The selected photos leave the open album, and nothing else happens to them."""
        shots = self._selected_photos()
        if self.album is None or not shots or self.batch_job is not None or self.export_job is not None:
            return
        album = self.album
        if self.settings.value('delete/confirm', True, type=bool) and not self._ask_take_out(album, len(shots)):
            return
        paths = [shot.path for shot in shots]

        def take(catalog):
            catalog.set_in_album(album.id, paths, False)
            return [('photos', album.id, paths, False)]
        if self._change_albums('從相簿移出', album.name, take):
            self._places_changed(paths, False)
            self._message(f'已從相簿「{album.name}」移出 {len(paths)} 張。照片沒有刪除，可復原。')

    def _ask_take_out(self, album, count):
        box = QMessageBox(QMessageBox.Icon.Question, '從相簿移出', tr(f'把 {count} 張照片從相簿「{album.name}」移出？'), parent=self)
        box.setInformativeText('照片只離開這本相簿，不會刪除：它們留在原來的資料夾和其他相簿裡，編輯和評分都不變。可以用復原（Ctrl+Z）放回來。')
        take = box.addButton('從相簿移出', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(take)
        box.setEscapeButton(leave)
        exec_localized(box)
        return box.clickedButton() is take

    def _ranked(self, paths):
        last = max(self.album_ranks.values(), default=-1)
        for path in paths:
            if path not in self.album_ranks:
                self.album_ranks[path] = last = last + 1
            self.album_places[path] = self.album_ranks[path]

    def _places_changed(self, paths, there):
        """Photos came into the open album or left it: the list follows, and stays where it is."""
        if there:
            if any(path not in self.photo_index for path in paths):     # (they were not opened in this session)
                self._open_album(self.album, quiet=True)
                return
            self._ranked(paths)
        else:
            for path in paths:
                self.album_places.pop(path, None)
        self._display_photos(self._ordered(self._in_album()))

    def _rename_album(self, album):
        dialog = AlbumName(self, '重新命名相簿', [one.name for one in self.album_list], album.name)
        if exec_localized(dialog) != QDialog.DialogCode.Accepted or dialog.name() == album.name:
            return
        name = dialog.name()

        def change(catalog):
            catalog.change_album(album.id, name=name)
            return [('name', album.id, album.name, name)]
        self._change_albums('重新命名相簿', name, change)

    def _delete_album(self, album):
        if not self._ask_delete_album(album):
            return

        def delete(catalog):
            catalog.change_album(album.id, there=False)
            return [('there', album.id, True, False)]
        if self._change_albums('刪除相簿', album.name, delete):
            self._message(f'已刪除相簿「{album.name}」。照片沒有刪除，可復原。')

    def _ask_delete_album(self, album):
        box = QMessageBox(QMessageBox.Icon.Question, '刪除相簿', tr(f'刪除相簿「{album.name}」？'), parent=self)
        box.setInformativeText('只刪除這本相簿。裡面的照片、它們的編輯和硬碟上的檔案都不受影響。這次開啟期間可以用復原（Ctrl+Z）取回。')
        delete = box.addButton('刪除相簿', QMessageBox.ButtonRole.DestructiveRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(leave)
        box.setEscapeButton(leave)
        exec_localized(box)
        return box.clickedButton() is delete

    def _albums_stepped(self, steps, forward):
        """Undo or redo has passed these steps."""
        steps = [step for step in steps if isinstance(step, AlbumStep)]
        if not steps or self.catalog is None:
            return
        shown = []
        try:
            for step in steps:
                for what, album, before, after in step.parts:
                    if what == 'photos':
                        there = after if forward else not after
                        self.catalog.set_in_album(album, before, there)
                        if self.album is not None and self.album.id == album:
                            shown.append((before, there))
                    else:
                        self.catalog.change_album(album, **{what: after if forward else before})
        except Exception as error:      # noqa: BLE001 - a catalog that is held by another program
            self._alert('無法儲存相簿', describe(error))
        for paths, there in shown:
            self._places_changed(paths, there)
        self._read_albums()

    def _albums_moved(self):
        """Photos of albums were found at another path (moved_photos.py), or are again where they were."""
        if self.album is not None:
            self._open_album(self.album, quiet=True)
        self._read_albums()

    # ---- to the folder of a photo ----
    def _show_in_folder(self):
        shot = self.current
        if shot is None or self._is_missing(shot):
            self._message(MISSING)
            return
        if number_of(shot.path):
            self.copies_away.discard(shot.path)
        self.browse_folder(shot.file.parent, root=True)     # (the photo that is chosen stays chosen)
