"""Similar photos as groups in the grid and the film strip, and the mark 可能閉眼 (3.2, orders 4-10; docs/studio/GROUPS-3.2.md).

`photo_groups` says which photos belong together, `eyelids` whether eyes may be shut; both on a thread of their own, from the thumbnails and
the camera's JPEG that are there anyway, and only when they were asked for.

**What is folded away is not touched.** A folded group is one photo in the list: the others are not in `MainWindow.photos`, as those a filter
has taken away. So stars, flags, paste, delete and export go to the photo that is seen and to no other; the window says how many were left as
they are, and an export of the list asks first. Nothing is folded by itself: groups come up open, and one that gets another photo opens."""
import logging
import sys
from threading import Event
from time import monotonic

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QThreadPool, QTimer
from PySide6.QtGui import QAction, QFontMetrics
from PySide6.QtWidgets import QMenu, QMessageBox

from . import eyelids, eyes, photo_facts, photo_grid, photo_groups
from .edit_state import file_signature
from .i18n import exec_localized, localize, set_text, set_tooltip, tr
from .imaging import thumbnail_photo
from .narrow_rows import SignButton, sheets

GROUPS_ON, LIDS_ON = 'library/similar', 'library/shut_eyes'
SIDE = 168                      # of the thumbnails the window keeps
RETRY = 400                     # ms until the search for shut eyes asks again whether the editor has nothing to do
KEPT = 20_000                   # photos whose looks stay in memory


def _is(held, signature):
    """Whether what is held (its signature first) is still of this file: also when a name got another file of the same size and time."""
    return held is not None and held[0] == signature and getattr(held[0], 'node', '') == getattr(signature, 'node', '')


class Groups:
    """`window.groups`."""

    def __init__(self, window):
        self.window = window
        self.on = window.settings.value(GROUPS_ON, False, type=bool)
        self.lids_on = window.settings.value(LIDS_ON, False, type=bool)
        self.found = ()                 # the groups: tuples of files, in the order of taking
        self.of = {}                    # file -> its group
        self.folded = set()             # groups
        self.tops = {}                  # folded group -> the file that is seen
        self.hidden = {}                # folded group -> the paths that are not in the list for it
        self.files = ()                 # the photos the groups are of
        self.looks = {}                 # file -> (signature, photo_groups.Look)
        self.lids = {}                  # file -> (signature, (eyelids.Lids, ...))
        self.said = {}                  # file -> (faces that may have shut eyes, that could be judged, faces)
        self.job = None                 # the Event that stops the comparing under way
        self.search = None              # that of the search for shut eyes: (Event, the file)
        self.share = ''                 # how far the comparing is
        self.recalled = None            # the files whose kept lids were asked for
        self.pool = QThreadPool(window)
        self.pool.setMaxThreadCount(1)
        if sys.platform == 'darwin':
            self.pool.setStackSize(8 * 1024 * 1024)
        self.timer, self.lid_timer = QTimer(window), QTimer(window)
        for timer, what in ((self.timer, self._compare), (self.lid_timer, self._next_lids)):
            timer.setSingleShot(True)
            timer.timeout.connect(what)

    # ---- the button and the menu ----
    def build(self, row):
        self.menu = QMenu('相似照片', self.window)
        self.on_action = self._action('把相似的照片分組', self.set_on, True)
        self.fold_action = self._action('全部收合', lambda: self.fold_all(True))
        self.open_action = self._action('全部展開', lambda: self.fold_all(False))
        self.menu.addSeparator()
        self.lids_action = self._action('標示可能閉眼', self.set_lids, True)
        self.menu.aboutToShow.connect(self.sync)
        self.button = SignButton('相似照片', sheets)
        self.button.setObjectName('Quiet')
        self.button.clicked.connect(self._open_menu)
        row.addWidget(self.button)
        self.sync()

    def _open_menu(self):
        # (Not `exec_localized`, which deletes what it has shown: this menu stays, it is the one in 檢視 too.)
        localize(self.menu)
        self.menu.popup(self.button.mapToGlobal(self.button.rect().bottomLeft()))

    def _action(self, title, run, checkable=False):
        action = QAction(title, self.menu)
        action.setCheckable(checkable)
        action.triggered.connect(run if checkable else lambda _=False: run())
        self.menu.addAction(action)
        return action

    def sync(self):
        self.on_action.setChecked(self.on)
        self.lids_action.setChecked(self.lids_on)
        self.fold_action.setEnabled(self.on and any(group not in self.folded for group in self.found))
        self.open_action.setEnabled(self.on and bool(self.folded))
        text = tr('相似照片')
        if self.on and self.found and not self.share:
            text += f' · {len(self.found)}'
        self.button.setText(f'{text} {self.share}'.strip())
        self.button.setStyleSheet('color: #f0a43c;' if self.away() else '')
        set_tooltip(self.button, '把連續拍攝、畫面相近的照片分成一組，可以收合成一張（S）。收合時，評分、刪除、匯出只對看得到的那一張。')

    def retranslate(self):
        localize(self.menu)
        self.sync()
        self._show_badges()

    # ---- on and off ----
    def set_on(self, on):
        self.on = bool(on)
        self.window.settings.setValue(GROUPS_ON, self.on)
        if not self.on:
            self.folded.clear()
            self._again()
        self._show_badges()
        self.list_changed()
        self.sync()

    def set_lids(self, on):
        self.lids_on = bool(on)
        self.window.settings.setValue(LIDS_ON, self.lids_on)
        if not self.lids_on and self.search is not None:
            self.search[0].set()
        self._judge()
        self.list_changed()
        self.sync()

    # ---- what is in the list ----
    def shown(self, photos):
        """The photos that pass the filter, without those that are folded away (`MainWindow._filtered`)."""
        self.hidden = {}
        if not (self.on and self.folded):
            return photos
        together = {}
        for shot in photos:
            group = self.of.get(shot.file)
            if group in self.folded:
                together.setdefault(group, {}).setdefault(shot.file, []).append(shot)
        away = set()
        for group, files in together.items():
            top = self.tops.get(group)
            if top not in files:
                marks = lambda file: max((shot.catalog_mark.flag, shot.catalog_mark.rating) for shot in files[file])
                top = self.tops[group] = photo_groups.first([file for file in group if file in files], marks)
            paths = [shot.path for file, shots in files.items() if file != top for shot in shots]
            if paths:
                self.hidden[group] = paths
                away.update(paths)
        return [shot for shot in photos if shot.path not in away] if away else photos

    def away(self, shots=None):
        """How many photos are folded away; `shots`: behind these."""
        if shots is None:
            return sum(map(len, self.hidden.values()))
        return sum(len(self.hidden[group]) for group in {self.of.get(shot.file) for shot in shots} if group in self.hidden)

    def _again(self):
        """The list anew after something was folded or opened; the selection stays, and what was on screen or its group."""
        window = self.window
        photos = window._filtered(window.display_paths)
        if photos == window.photos:
            return
        there = {shot.path for shot in photos}
        # (For one that is folded away now, the one that stands for it.)
        stand_in = lambda shot: shot.path if shot.path in there else next(
            (other.path for other in photos if other.file == self.tops.get(self.of.get(shot.file))), None)
        selected = {stand_in(shot) for shot in window._selected_photos()}
        self._relist(selected, stand_in(window.current) if window.current is not None else None)

    def _relist(self, selected, focus):
        """The list anew, with these paths selected and `focus` on screen (else what comes next to the photo that was there)."""
        window = self.window
        window._display_photos(window.display_paths, focus)
        rows = [row for row, shot in enumerate(window.photos) if shot.path in selected]
        if not rows:
            return
        model, chosen = window.list.model(), QItemSelection()
        for row in rows:
            chosen.select(model.index(row, 0), model.index(row, 0))
        if window.list.currentRow() not in rows:
            window.list.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.NoUpdate)
        window.list.selectionModel().select(chosen, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def list_changed(self):
        """The list was put together (`MainWindow._display_photos`)."""
        window = self.window
        if window.closing or window.closed:
            return
        files = self._there()
        if (self.on or self.lids_on) and files != self.files:
            if set(files) != set(self.files):
                if self.job is not None:
                    self.job.set()
                self.timer.start(250)
            else:
                self.files = files
        self._show_badges()
        if self.lids_on:
            self.lid_timer.start(RETRY)
        self.sync()

    def _show_badges(self):
        """The signs on the photos of the list."""
        window, roles = self.window, (photo_grid.GROUP_ROLE, photo_grid.SHUT_ROLE)
        here = {window.photo_index[path].file for path in window.display_paths if path in window.photo_index} if self.on else set()
        places = {file: (at + 1, len(members), group in self.folded and group in self.hidden)
                  for group in self.found if self.on for members in [[file for file in group if file in here]] if len(members) > 1
                  for at, file in enumerate(members)}
        for path in window.display_paths:
            shot = window.photo_index.get(path)
            if shot is None:
                continue
            for role, value in zip(roles, (places.get(shot.file), self._words(shot.file))):
                if shot.entry.data(role) != value:
                    shot.entry.setData(role, value)

    # ---- comparing ----
    def _there(self):
        """The files of the list. Not those of an album that are not there now (album_panel.py): a disk that does not answer would hold
        the worker up, and what a file did not say would count when it is back."""
        window = self.window
        return tuple(file for file in dict.fromkeys(window.photo_index[path].file for path in window.display_paths if path in window.photo_index)
                     if file not in window.missing)

    def _compare(self):
        """Groups for the photos of the list, on a worker: thumbnails that are kept, times that were read."""
        window = self.window
        if self.job is not None or window.closing or window.closed or not (self.on or self.lids_on):
            return
        files = self._there()
        signatures = {file: window.photo_index[file].signature for file in files if file in window.photo_index}
        stop, cache, facts, store, looks = Event(), window.thumb_cache, window.facts, window.fact_store, self.looks
        self.job = stop

        def work(report):
            shots, came, told = [], {}, monotonic()
            for at, file in enumerate(sorted(files, key=photo_facts_order)):
                if stop.is_set():
                    return None
                signature = signatures.get(file)
                held = looks.get(file)
                if not _is(held, signature):
                    image = cache.get(file, signature, SIDE)
                    if image is None:
                        try:
                            image = thumbnail_photo(file, SIDE)
                            cache.put(file, signature, SIDE, image)
                        except Exception:       # noqa: BLE001 - a photo that cannot be shown belongs to no group
                            image = None
                    held = looks[file] = signature, photo_groups.look(image)
                known = facts.get(file)
                if known is None or known[0] != signature:
                    came[file] = photo_facts.read(file)
                    known = facts[file] = signature, came[file]
                shots.append(photo_groups.Shot(file, known[1].taken, held[1]))
                if monotonic() - told > .25:
                    told = monotonic()
                    report(f'{100 * at // len(files)}%')
            store.keep(came, signatures)
            return photo_groups.grouped(shots, stop.is_set)

        def ended(found, error):
            self.job, self.share = None, ''
            if error:
                logging.warning('Similar photos: %s', error)
                self.sync()
                return
            if stop.is_set() or found is None:
                self.timer.start(50)            # (the list is another one by now)
                return
            self._learn(files, found)

        def heard(share):
            self.share = share
            self.sync()
        window._job(work, ended, busy=False, pool=self.pool, progress=heard)

    def _learn(self, files, found):
        while len(self.looks) > KEPT:
            self.looks.pop(next(iter(self.looks)))
        folded = {file for group in self.folded for file in group}
        self.files, self.found = files, found
        self.of = {file: group for group in found for file in group}
        # A group stays folded when it is what it was, or less: a photo that has just come does not vanish into it.
        self.folded = {group for group in found if all(file in folded for file in group)}
        self.tops = {group: self.tops.get(group) or next((top for top in self.tops.values() if top in group), None) for group in self.folded}
        self._judge()
        self._again()
        self._show_badges()
        self.sync()

    # ---- folding ----
    def fold_all(self, on):
        self.folded = set(self.found) if on else set()
        self.tops = {}
        self._folded()

    def fold(self, groups, on):
        """Fold or open these groups. The photo that stands for one is chosen now, and stays (photo_groups.first)."""
        for group in groups:
            self.tops.pop(group, None)
            (self.folded.add if on else self.folded.discard)(group)
        self._folded()

    def _folded(self):
        self._again()
        self._show_badges()
        self.sync()
        away = self.away()
        self.window._message(f'{away} 張照片收合在相似組裡。評分、刪除、匯出只對看得到的照片。' if away else '相似照片已展開')

    def toggle(self):
        """The key: the groups of the selected photos, folded when one of them is open."""
        if self.window.compare.on:                      # (the two photos on screen are not taken away)
            return
        if not self.on:
            self.window._message('先在「相似照片」開啟分組。')
            return
        groups = self._chosen()
        if not groups:
            self.window._message('選取的照片沒有相似的照片。')
            return
        self.fold(groups, any(group not in self.folded for group in groups))

    def _chosen(self):
        """The groups of the selected photos that have more than one photo in the list."""
        found = dict.fromkeys(self.of.get(shot.file) for shot in self.window._selected_photos()) if self.on else ()
        return [group for group in found if group is not None]

    def select_whole(self):
        """The groups of the selected photos, opened, with all their photos selected: what is done next is done to all of them."""
        groups = self._chosen()
        if not groups:
            return
        for group in groups:
            self.folded.discard(group)
        self._again()
        window, chosen = self.window, {file for group in groups for file in group}
        self._relist({shot.path for shot in window.photos if shot.file in chosen}, window.current.path if window.current is not None else None)
        self._show_badges()
        self.sync()

    def add_to(self, menu):
        """The commands for the group under the pointer, in the menu of a photo."""
        groups = self._chosen()
        if not groups:
            return
        opened = any(group not in self.folded for group in groups)
        menu.addAction('收合這一組' if opened else '展開這一組', lambda: self.fold(groups, opened))
        menu.addAction('選取整組', self.select_whole)
        menu.addSeparator()

    def pressed(self, view, index, position):
        """A click on the number of a group folds or opens it, and selects nothing. True: it was one."""
        group = index.data(photo_grid.GROUP_ROLE) if index.isValid() else None
        if not group or not self.on:
            return False
        cells = view.itemDelegate()
        low = hasattr(cells, 'eyes')                    # (只看眼睛: the badge is below there)
        cell = view.visualRect(index)
        picture = photo_grid.picture_box(cell) if low else cells.picture_rect(cell, index.data(0x1))      # DecorationRole
        if picture.isEmpty():
            return False
        font = view.font()
        font.setPixelSize(10)
        font.setBold(True)
        if not photo_grid.group_badge_rect(picture, group, QFontMetrics(font), low).adjusted(-4, -4, 4, 4).contains(position):
            return False
        whole = self.of.get(self.window.photos[index.row()].file)
        if whole is None:
            return False
        self.fold([whole], whole not in self.folded)
        return True

    # ---- what is said when something is done to a folded group ----
    def tell(self, shots):
        """After something was done to these photos: how many behind them are as they were."""
        count = self.away(shots)
        if count:
            self.window._message(f'收合在相似組裡的 {count} 張沒有變更')

    def asked(self, shots, title):
        """Before an export or a batch: the photos it is for, or None when the user goes back. Photos that are folded away behind
        `shots` come along only when he says so here."""
        window, count = self.window, self.away(shots)
        if not count:
            return shots
        box = QMessageBox(QMessageBox.Icon.Question, title,
                          tr(f'有 {count} 張照片收合在相似組裡，現在看不到。要包含它們嗎？'), parent=window)
        seen = box.addButton(f'只處理看得到的 {len(shots)} 張', QMessageBox.ButtonRole.AcceptRole)
        every = box.addButton(f'全部 {len(shots) + count} 張', QMessageBox.ButtonRole.YesRole)
        back = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(seen)
        box.setEscapeButton(back)
        exec_localized(box)
        pressed = box.clickedButton()
        if pressed is seen:
            return shots
        if pressed is not every:
            return None
        files = {self.of.get(shot.file) for shot in shots}
        away = {path for group in files if group in self.hidden for path in self.hidden[group]}
        chosen = {shot.path for shot in shots} | away
        return [window.photo_index[path] for path in window.display_paths if path in chosen]

    # ---- shut eyes ----
    def _words(self, file):
        """What stands on a photo: '' where nothing is to be said."""
        shut, _, faces = self.said.get(file, (0, 0, 0)) if self.lids_on else (0, 0, 0)
        if not shut:
            return None
        return tr('可能閉眼') if faces == 1 else f'{tr("可能閉眼")} {shut}/{faces}'

    def _judge(self, files=None):
        """The marks of the photos, by what is known of their lids: of these files and all in their groups."""
        groups = {self.of.get(file, (file,)) for file in (self.files if files is None else files)}
        for group in groups:
            for file, answer in zip(group, eyelids.judged([self.lids[file][1] if file in self.lids else () for file in group])):
                self.said[file] = answer
        if files is not None:
            self._show_badges_of({file for group in groups for file in group})

    def _show_badges_of(self, files):
        for path in self.window.display_paths:
            shot = self.window.photo_index.get(path)
            if shot is not None and shot.file in files and shot.entry.data(photo_grid.SHUT_ROLE) != self._words(shot.file):
                shot.entry.setData(photo_grid.SHUT_ROLE, self._words(shot.file))

    def _lidless(self):
        """The next photo whose lids are not known: those in view first."""
        window = self.window
        view = window.gallery if window.gallery_open else window.list
        area = view.viewport().rect()
        begin, end = view.indexAt(area.topLeft() + area.center() / 8).row(), view.indexAt(area.center()).row()
        near = [shot.file for shot in window.photos[max(0, begin):(end if end >= 0 else begin + 30) + 12]]
        for file in (*near, *self.files):
            shot = window.photo_index.get(file)
            if shot is not None and file not in window.missing and not _is(self.lids.get(file), shot.signature):
                return shot
        return None

    def _next_lids(self):
        """One photo after the other, while the editor has nothing to do."""
        window = self.window
        if self.search is not None or not self.lids_on or window.closing or window.closed or not self.files:
            return
        if self.job is not None or window.look_timer.isActive() or window.look_job is not None or not window._editor_idle():
            self.lid_timer.start(RETRY)
            return
        if self.recalled != self.files:
            self._recall_lids()
            return
        shot = self._lidless()
        if shot is None:
            return
        stop, path, signature, store = Event(), shot.file, shot.signature, window.eyes.store
        self.search = stop, path

        def work(_report):
            now = file_signature(path)
            kept = store().lids_of(path, now, eyelids.VERSION)      # (a frame of a burst of equal files, see `EyeStore`)
            if kept is not None:
                return eyelids.read(kept)
            found = store().get(path, now)
            if found is None:
                found = eyes.find(path, cancelled=stop.is_set)
                if stop.is_set():
                    return None
                if found is not None:
                    store().put(path, now, found)
            lids = eyelids.look(path, found, cancelled=stop.is_set)
            if stop.is_set():
                return None
            store().keep_lids(path, now, eyelids.written(lids or ()), eyelids.VERSION)
            return lids or ()

        def ended(lids, error):
            self.search = None
            if stop.is_set() and lids is None:
                return
            self.lids[path] = signature, lids or ()     # (one that cannot be read is not asked again)
            if error:
                logging.info('Lids of %s: %s', path.name, error[:200])
            self._judge([path])
            left = sum(file not in self.lids for file in self.files)
            if not left and self.lids_on:
                shut = sum(bool(self.said.get(file, (0,))[0]) for file in self.files)
                window._message(f'已看過 {len(self.files)} 張照片的眼睛，{shut} 張標示可能閉眼')
            self.lid_timer.start(0)
        window._job(work, ended, busy=False, pool=self.pool)

    def _recall_lids(self):
        """What is kept of the photos of the list, in one question."""
        window, files = self.window, self.files
        signatures = {file: window.photo_index[file].signature for file in files
                      if file in window.photo_index and window.photo_index[file].signature is not None}
        store, stop = window.eyes.store, Event()
        self.search = stop, None

        def ended(kept, error):
            self.search, self.recalled = None, files
            for file, text in (kept or {}).items():
                try:
                    self.lids[file] = signatures[file], eyelids.read(text)
                except (ValueError, TypeError):
                    continue
            self._judge(files)
            self.lid_timer.start(0)
        window._job(lambda _: store().lids(signatures, eyelids.VERSION), ended, busy=False, pool=self.pool)

    def stop(self):
        """The window closes."""
        self.timer.stop()
        self.lid_timer.stop()
        if self.job is not None:
            self.job.set()
        if self.search is not None:
            self.search[0].set()


def photo_facts_order(path):
    """The order in which photos without a time are neighbours: by name, whatever the list is sorted by."""
    return str(path.parent).casefold(), path.name.casefold(), path.name
