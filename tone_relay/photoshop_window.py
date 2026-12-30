"""在 Photoshop 編輯 (3.2): the part of the window. `photoshop` has what needs no window.

The photo with its edit becomes a TIFF beside it, Photoshop opens that, and once it is saved it stands in the list behind the photo.
It is a photo of its own then, without edits, and the first one keeps its file and everything that was done to it.
"""
from concurrent.futures import CancelledError
import os
from pathlib import Path
import sys
from threading import Event

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton, QSizePolicy, QWidget
from shiboken6 import isValid

from . import file_dialogs, photoshop
from .batch import as_edited
from .beside import ASSETS
from .exports import Formats, Target, _delivered, export_targets
from .failures import describe
from .i18n import current_language, exec_localized, set_text, set_tooltip, tr
from .output_finish import EncodingOptions
from .photo_copies import file_of
from .widgets import label, menu_action

PROGRAM, TOLD = 'photoshop/program', 'photoshop/told'       # settings: the program the user chose ('': found by itself); that it was explained
HANDED = Formats(tiff=True, plain_names=True, encoding=EncodingOptions(preserve_metadata=True))
PSD = 'PSD 檔 Huewright 讀不了。請在 Photoshop 用「另存新檔」選 TIFF（可以保留圖層），存在同一個資料夾。'


class Told(QObject):
    """What the thread that looks at the files has to say, on the interface thread."""
    event = Signal(str, object, object)

    def __call__(self, *what):
        try:
            if isValid(self):
                self.event.emit(*what)
        except RuntimeError:                    # (the window went away in between)
            if isValid(self):
                raise


def chosen_program(settings):
    """The program of the preferences, or None: Photoshop is looked for. Whether it is still there is not asked here."""
    program = settings.value(PROGRAM, '', type=str)
    return Path(program) if program else None


def ask_program(parent, now=None):
    """The program the user chooses to open photos in, or None. `now`: the one he has."""
    start = {'darwin': '/Applications', 'win32': os.environ.get('ProgramFiles', '')}.get(sys.platform, '/usr/bin')
    kinds = tr('程式') + ' (*.exe)' if sys.platform == 'win32' else ''
    program, _ = file_dialogs.getOpenFileName(parent, tr('選擇修圖程式'), str(now or start), kinds)
    if not program:
        return None
    if not photoshop.usable(program):
        QMessageBox.warning(parent, tr('選擇修圖程式'), tr(f'「{Path(program).name}」不是可以執行的程式。'))
        return None
    return Path(program)


class ProgramRow(QWidget):
    """For the preferences: which program it is, and another one. Stored with the preferences, not before."""

    def __init__(self, settings):
        super().__init__()
        self.settings, self.program = settings, chosen_program(settings)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.name = label('', 'Muted')
        self.name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        choose = QPushButton('選擇…')
        choose.clicked.connect(self._choose)
        self.usual = QPushButton('自動')
        set_tooltip(self.usual, '使用這台電腦上最新版的 Photoshop')
        self.usual.clicked.connect(lambda: self._take(None))
        for button in (choose, self.usual):
            button.setAutoDefault(False)
        for one in (self.name, choose, self.usual):
            row.addWidget(one)
        self._take(self.program)

    def _choose(self):
        program = ask_program(self, self.program)
        if program is not None:
            self._take(program)

    def _take(self, program):
        self.program = program
        set_text(self.name, '自動尋找 Photoshop' if program is None else program.stem)
        self.name.setToolTip(str(program or ''))
        self.usual.setEnabled(program is not None)

    def store(self):
        self.settings.setValue(PROGRAM, str(self.program or ''))


class PhotoshopTrip:
    """For `MainWindow`: the command, the export it begins, and the files that come back."""

    def _build_photoshop_menu(self, menu):
        self.photoshop_told = Told(self)
        self.photoshop_told.event.connect(self._photoshop_event)
        self.photoshop_watch = photoshop.Watch(self.photoshop_told)
        self.destroyed.connect(self.photoshop_watch.stop)
        self.photoshop_elsewhere = {}           # folder that cannot be written -> the one that was chosen for it, in this session
        self.photoshop_action = menu_action(menu, '在 Photoshop 編輯…', self._edit_in_photoshop)
        return self.photoshop_action,

    def _sync_photoshop_menu(self, selected, idle):
        self.photoshop_action.setEnabled(idle and bool(selected) and not self.matching)
        set_text(self.photoshop_action, f'在 {photoshop.title(chosen_program(self.settings))} 編輯…')

    # ---- there ----
    def _edit_in_photoshop(self):
        shots = self._selected_photos() or [shot for shot in (self.current,) if shot is not None]
        if not shots or not self._sheet_may_begin():
            return
        if not self.settings.value(TOLD, False, type=bool) and not self._explain_photoshop():
            return
        entries = self._sheet_entries(shots)
        chosen, elsewhere = chosen_program(self.settings), dict(self.photoshop_elsewhere)

        def look(_):
            """(the program, the folders of the photos that cannot be written; the sample photo lies among the program's own files)"""
            folders = dict.fromkeys(elsewhere.get(entry.photo.source.parent, entry.photo.source.parent) for entry in entries)
            return chosen if chosen is not None and photoshop.usable(chosen) else photoshop.find(), [folder for folder in folders if folder == ASSETS or not photoshop.writable(folder)]

        def looked(found, error):
            self.export_job = None
            self._sync()
            if error:
                self._alert('無法在 Photoshop 編輯', error)
                return
            program, closed = found
            if program is None:
                if self._ask_photoshop():
                    self._edit_in_photoshop()
                return
            for folder in closed:
                if not self._ask_elsewhere(folder):
                    return
            self._hand_over(entries, program)
        self._message('正在尋找 Photoshop…')
        self.export_job = self._job(look, looked)
        self._sync()

    def _explain_photoshop(self):
        box = QMessageBox(QMessageBox.Icon.Information, '在 Photoshop 編輯',
                          '會用目前的編輯做一個 16 位元 TIFF，放在原照片旁邊，再用 Photoshop 開啟。在 Photoshop 按「儲存」後，它會自動出現在清單裡。',
                          parent=self)
        box.setInformativeText('原照片和它的編輯不會被改動。請存成 TIFF，可以保留圖層；PSD 檔 Huewright 讀不了。')
        go_on = box.addButton('繼續', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(go_on)
        box.setEscapeButton(leave)
        exec_localized(box)
        if box.clickedButton() is not go_on:
            return False
        self.settings.setValue(TOLD, True)
        return True

    def _ask_photoshop(self):
        """There is no Photoshop on this computer, or it is where nobody looks. True: a program was chosen."""
        self._message('找不到 Photoshop')
        box = QMessageBox(QMessageBox.Icon.Question, '找不到 Photoshop', '在這台電腦上找不到 Photoshop。要自己選擇程式嗎？', parent=self)
        box.setInformativeText('也可以選其他能開啟 TIFF 的修圖程式。之後可在「偏好設定」更改。')
        choose = box.addButton('選擇程式…', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(choose)
        box.setEscapeButton(leave)
        exec_localized(box)
        program = ask_program(self) if box.clickedButton() is choose else None
        if program is not None:
            self.settings.setValue(PROGRAM, str(program))
        return program is not None

    def _ask_elsewhere(self, folder):
        """The photo's folder cannot be written (a card, a disc, someone else's): where the file goes. True: it is said."""
        box = QMessageBox(QMessageBox.Icon.Question, '原照片的資料夾無法寫入', tr(f'「{folder}」無法寫入。要把 TIFF 放在哪裡？'), parent=self)
        choose = box.addButton('選擇資料夾…', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(choose)
        box.setEscapeButton(leave)
        exec_localized(box)
        if box.clickedButton() is not choose:
            return False
        place = file_dialogs.getExistingDirectory(self, tr('選擇資料夾'), str(self.settings.value('output_folder') or Path.home()))
        if not place:
            return False
        self.photoshop_elsewhere[folder] = Path(place).resolve()
        return True

    def _hand_over(self, entries, program):
        """The photos become TIFFs on a worker, one after the other, and are opened together."""
        abort, language, watch = Event(), current_language(), self.photoshop_watch
        jobs = []                               # (the photo, where its file goes, what the window has of it at full size)
        for entry in entries:                   # (a folder chosen for one that was chosen before counts for both)
            folder = entry.photo.source.parent
            while folder in self.photoshop_elsewhere and self.photoshop_elsewhere[folder] != folder:
                folder = self.photoshop_elsewhere[folder]
            # (what the window keeps for its zoomed view is what the export needs: the photo is not developed again)
            jobs.append((entry, folder, self.full_frames.get((entry.photo.source, (entry.photo.raw, entry.photo.negative)))))

        def work(report):
            made, problems = [], []
            for number, (entry, folder, frame) in enumerate(jobs, 1):
                def say(text, number=number, entry=entry):
                    if abort.is_set():
                        raise CancelledError('已停止')
                    report(text if len(entries) == 1 else f'TIFF {number}/{len(entries)} · {entry.name} · {text}')
                try:
                    made.append((self._tiff_for(entry.photo, folder, language, say, frame, watch), entry.photo.source))
                except CancelledError:
                    break
                except Exception as error:      # noqa: BLE001 - one photo that cannot be computed: the others go on
                    problems.append((entry.name, describe(error)))
            if made and not abort.is_set():
                for path, source in made:       # (before the program has them: it may be quick)
                    watch.add(path, source)
                report('正在啟動…')
                photoshop.launch(program, [path for path, _ in made])
            return made, problems

        def completed(result, error):
            self.export_job = self.lens_export_abort = None
            self.lens_export_stop.hide()
            self._sync()
            if abort.is_set():
                self._message('已停止')
                return
            made, problems = result or ((), ())
            if error or problems:
                self._alert('無法在 Photoshop 編輯', error or '\n\n'.join(f'{name}\n{tr(why)}' for name, why in problems))
            if made and not error:
                name = photoshop.title(program)
                self._message(f'已在 {name} 開啟「{made[0][0].name}」，儲存後會自動加入清單' if len(made) == 1
                              else f'已在 {name} 開啟 {len(made)} 張照片，儲存後會自動加入清單')
        self._message('正在準備輸出…')
        self.lens_export_abort = abort
        set_text(self.lens_export_stop, '停止')
        self.lens_export_stop.show()
        self.export_job = self._job(work, completed)
        self._sync()

    def _tiff_for(self, photo, folder, language, say, frame, watch):
        """The file: as an export of this photo writes it, 16 bits, in full size."""
        photo = self._with_checked_match(photo)
        cube, state = as_edited(photo)
        stem = photoshop.name_for(photo.source, folder, language)
        watch.expect(folder / (stem + '.tif'))
        outcome, = export_targets(photo.source, (Target(folder, stem, HANDED),), cube, photo.optics, photo.portrait, photo.strokes, photo.analysis,
                                  None, say, state=state, light_frame=photo.preview, developed=frame.get if frame is not None else None)
        path, = _delivered(outcome)
        return path

    # ---- and back ----
    def _photoshop_event(self, what, path, source):
        if self.closing or self.closed:
            return
        if self._dialog_open() or self.batch_job is not None or self.export_job is not None:
            QTimer.singleShot(700, self, lambda: self._photoshop_event(what, path, source))      # (nothing moves under a question or an export)
            return
        if what == 'foreign':
            self._alert(f'已存成「{path.name}」', PSD)
            return
        self._bring_back(path, source)

    def _bring_back(self, path, source):
        """The file was saved: it stands in the list, as it is now, behind its photo. Another folder on screen is left alone."""
        from .desktop import _signatures, _stored_settings, _unread
        listed = source in self.display_paths or path in self.display_paths
        if not listed:
            self._message(f'「{path.name}」已儲存，在資料夾「{path.parent.name or path.parent}」')
            return
        catalog, known = self.catalog, {path: shot.signature for shot in (self.photo_index.get(path),) if shot is not None}

        def read(_):
            signatures = _signatures((path,))
            return *_stored_settings(catalog, _unread((path,), known, signatures)), signatures, self._look_beside(signatures, 5.)

        def there(result, error):
            if error or result is None or result[2].get(path) is None:      # (gone again, or the catalog is locked: the folder has it)
                self._message(f'「{path.name}」已儲存，重新開啟資料夾就會看到')
                return
            stored, marks, signatures, (found, left) = result
            if not (source in self.display_paths or path in self.display_paths):
                return
            again = path in self.display_paths
            looking = self.current is not None and self.current.path in (source, path) and not self.gallery_open
            self._register_photos((path,), stored, marks, signatures)
            self._sidecars_found(found)
            self._list_beside(path, source)
            if self.folder is None and self.album is None:             # (photos that were added one by one: the list is put together from these)
                self.imported_paths = dict.fromkeys(self.display_paths) | self.imported_paths
            self._display_photos(self.display_paths, focus=path if looking else None)
            self._look_later(left)
            self._tell_stored()
            self._message(f'「{path.name}」已更新' if again else f'「{path.name}」已加入清單，在原照片旁邊')
        self._job(read, there, busy=False)

    def _list_beside(self, path, source):
        """Into the order of the list: behind the photo, and behind the edited ones that are there already."""
        if path in self.display_paths:
            return
        paths = list(self.display_paths)
        at = paths.index(source) + 1
        stem = photoshop.photo_of(path.stem)
        while at < len(paths) and (photoshop.photo_of(paths[at].stem) or paths[at].stem) == stem and file_of(paths[at]).parent == source.parent:
            at += 1                             # (its JPEG, its virtual copies, and the edited ones that came before)
        self.display_paths = (*paths[:at], path, *paths[at:])
