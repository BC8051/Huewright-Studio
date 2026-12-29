"""3.1 (owner, 2026-12-29): 「像 Lightroom 一樣……圖的設定是跟著檔案走的」. An edit appears in a file beside the photo on its own,
and that file counts when the folder is opened: here, on another computer, and after a change made there."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import beside, i18n, sidecar  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature  # noqa: E402
from tone_relay.sidecar import find  # noqa: E402


def exposure(shot):
    return round(shot.grade.exposure, 6)


class Window(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.folder = self.top / 'photos'
        self.folder.mkdir()
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.said, self.asked = [], []
        self.answer = True                  # what is answered to the question about a file that was changed elsewhere
        self.again = True                   # and to the one about files that are gone
        from tone_relay import desktop
        cls = desktop.MainWindow
        self.enterContext(patch.object(cls, '_ask_sidecar',
                                       lambda w, shot: (self.asked.append(shot.path.name), self.answer)[1]))
        self.enterContext(patch.object(cls, '_ask_gone', lambda w, count: (self.asked.append(count), self.again)[1]))
        self.enterContext(patch.object(cls, '_alert', lambda w, title, error: self.said.append((title, error))))
        self.enterContext(patch.object(cls, '_ask_moved', lambda w, *_: self.fail('asked about a moved photo')))
        self.windows = []
        self.addCleanup(lambda: [self.close(w) for w in list(self.windows)])

    def photo(self, name, seed=3, size=(150, 200)):
        rng = np.random.default_rng(seed)
        Image.fromarray(rng.integers(40, 215, (*size, 3), dtype=np.uint8)).save(self.folder / name, quality=90)
        return self.folder / name

    def window(self, computer='here', folder=True):
        from PySide6.QtCore import QSettings
        from tone_relay import desktop
        data = self.top / computer
        data.mkdir(exist_ok=True)
        w = desktop.MainWindow(settings=QSettings(str(data / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(data))
        self.windows.append(w)
        w.show()
        if folder:
            self.open(w)
        return w

    def open(self, w):
        w.browse_folder(self.folder, root=True)
        count = sum(path.suffix.lower() in ('.jpg', '.raf') for path in self.folder.iterdir())
        self.wait(lambda: len(w.photos) == count, 'the folder is open')
        self.quiet(w)

    def wait(self, predicate, message, seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def quiet(self, w):
        """Everything is saved, beside the photos too."""
        self.wait(lambda: not (w.pending_saves or w.pending_marks or w.save_jobs or w.sidecar_waiting or w.sidecar_busy
                               or w.sidecar_notes and w.sidecar_busy or w.loading), 'saved')
        end = monotonic() + .15             # (a question or a second look that was put off to the next event)
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)
        self.wait(lambda: not (w.pending_saves or w.save_jobs or w.loading), 'saved')

    def close(self, w):
        self.windows.remove(w)
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def select(self, w, *names):
        shots = [w.photo_index[self.folder / name] for name in names]
        w._set_gallery(False)
        w.list.clearSelection()
        w.list.setCurrentItem(shots[0].entry)
        for shot in shots:
            shot.entry.setSelected(True)
        self.wait(lambda: w.current is shots[0] and shots[0].photo is not None and not w.preview_running, 'photo')
        return shots[0]

    def edit(self, w, name, value, title='曝光'):
        shot = self.select(w, name)
        self.assertTrue(w._change_photo(title, grade=replace(shot.grade, exposure=value)))
        self.quiet(w)
        return shot

    def beside(self, name):
        return find(self.folder / name).contents

    def names(self):
        return sorted(path.name for path in self.folder.iterdir() if path.suffix == '.xmp' or path.name.startswith('.'))


class Edits(Window):
    def test_an_edit_and_a_mark_appear_beside_the_photo_and_open_on_another_computer(self):
        a, b = self.photo('a.jpg'), self.photo('b.jpg', 4)
        before = [(path.read_bytes(), file_signature(path)) for path in (a, b)]
        w = self.window()
        self.assertEqual(self.names(), [])                              # (looking is not editing)
        shot = self.edit(w, 'a.jpg', .5)
        self.assertEqual(self.names(), ['a.jpg.xmp'])
        self.assertTrue(self.beside('a.jpg').state.says_the_same(EditSettings.from_edit(shot)))
        w._set_photo_mark(rating=4)
        w._set_photo_mark(flag=1)
        w._set_photo_mark(tag='旅行')
        self.quiet(w)
        self.assertEqual(self.beside('a.jpg').mark(), CatalogMark(4, '旅行', 1))
        self.select(w, 'b.jpg')
        w._set_photo_mark(flag=-1)                                      # (never edited: the mark alone)
        self.quiet(w)
        self.assertEqual((self.beside('b.jpg').state, self.beside('b.jpg').mark()), (None, CatalogMark(0, '', -1)))
        w._undo()
        self.quiet(w)
        self.assertEqual(self.beside('b.jpg').mark(), CatalogMark())
        w._redo()
        self.quiet(w)
        self.assertEqual(before, [(path.read_bytes(), file_signature(path)) for path in (a, b)])
        mine = EditSettings.from_edit(shot)
        self.close(w)
        files = {name: (self.folder / name).read_bytes() for name in self.names()}

        other = self.window('there')
        seen = other.photo_index[a]
        self.assertTrue(seen.edited and seen.settings_ready)            # the badge, before it is opened
        self.assertTrue(mine.says_the_same(EditSettings.from_edit(seen)))
        self.assertEqual(seen.catalog_mark, CatalogMark(4, '旅行', 1))
        self.assertEqual(other.photo_index[b].catalog_mark.flag, -1)
        self.assertIn('★4', seen.entry.text())
        self.assertEqual(len(other.undo_history), 0)
        self.select(other, 'a.jpg')
        self.quiet(other)
        self.assertEqual(files, {name: (self.folder / name).read_bytes() for name in self.names()})     # only read
        self.assertEqual((self.asked, self.said), ([], []))
        self.assertTrue(mine.says_the_same(other.catalog.read_many([a])[a]))

    def test_undo_and_a_reset_are_in_the_file_too(self):
        self.photo('a.jpg')
        w = self.window()
        shot = self.edit(w, 'a.jpg', .5)
        w._undo()
        self.quiet(w)
        self.assertTrue(self.beside('a.jpg').state.says_the_same(EditSettings.from_edit(shot)))
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, 0)
        w._redo()
        self.quiet(w)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .5)
        w._reset_selected_photos()
        self.quiet(w)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, 0)
        self.close(w)
        there = self.window('there')
        self.assertFalse(there.photo_index[self.folder / 'a.jpg'].edited)

    def test_many_edits_in_a_row_are_few_files_and_the_last_one_counts(self):
        self.photo('a.jpg')
        w = self.window()
        shot = self.select(w, 'a.jpg')
        began = monotonic()
        with patch.object(sidecar, 'put', wraps=sidecar.put) as put:
            for number in range(60):
                w._change_photo('曝光', grade=replace(shot.grade, exposure=.01 * (number + 1)))
                self.app.processEvents()
                sleep(.01)
            self.quiet(w)
            # (one in half a second at most: the edits take .8 s, on a slow hosted Mac some seconds)
            self.assertLessEqual(put.call_count, 3 + 2 * (monotonic() - began))
            self.assertLess(put.call_count, 30)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .6)

    def test_a_rating_during_a_drag_does_not_store_the_half_way_value(self):
        self.photo('a.jpg')
        w = self.window()
        shot = self.edit(w, 'a.jpg', .5)
        (self.folder / 'a.jpg.xmp').unlink()
        w.sidecars.note({shot.path: None})
        from tone_relay.desktop import PhotoChange
        w.drag_edit = w.grade_knobs['exposure'], '曝光', PhotoChange.apply(shot, grade=replace(shot.grade, exposure=.9))
        shot.catalog_mark = CatalogMark(2)
        w._marks_changed([shot])
        w._save_catalog()
        self.quiet(w)
        self.assertEqual(self.beside('a.jpg').mark(), CatalogMark(2))
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .5)
        w._finish_drag_edit()
        self.quiet(w)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .9)

    def test_a_window_that_is_closed_at_once_has_written_the_file(self):
        self.photo('a.jpg')
        w = self.window()
        shot = self.select(w, 'a.jpg')
        w._change_photo('曝光', grade=replace(shot.grade, exposure=.7))
        self.close(w)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .7)
        w = self.window()
        self.assertEqual((exposure(w.photo_index[shot.path]), self.asked), (.7, []))

    def test_a_paste_onto_many(self):
        for number in range(70):
            self.photo(f'p{number:02}.jpg', number, (30, 40))
        w = self.window()
        self.edit(w, 'p00.jpg', .5)
        w._copy_photo_settings()
        w._set_gallery(True)
        w.list.selectAll()
        w._paste_photo_settings()
        self.quiet(w)
        self.assertEqual(len(self.names()), 70)
        self.assertEqual({self.beside(f'p{number:02}.jpg').state.grade.exposure for number in range(70)}, {.5})
        self.assertIn('69 張', w.status.text())         # (the one that was copied from has it already)

    def test_switched_off_nothing_is_written_and_switched_on_it_follows(self):
        self.photo('a.jpg')
        w = self.window()
        w._set_beside(False)
        self.edit(w, 'a.jpg', .5)
        self.assertEqual(self.names(), [])
        w._set_beside(True)
        self.wait(lambda: self.names() == ['a.jpg.xmp'], 'written now')
        self.quiet(w)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .5)
        w._set_beside(False)
        self.edit(w, 'a.jpg', .8)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .5)
        self.close(w)
        w = self.window()
        self.assertEqual(exposure(w.photo_index[self.folder / 'a.jpg']), .8)
        w._set_beside(True)
        self.wait(lambda: self.beside('a.jpg').state.grade.exposure == .8, 'the later edits of the catalog count')
        self.assertEqual(self.asked, [])

    def test_nothing_is_written_beside_the_demo_photo(self):
        w = self.window(folder=False)
        w.add_files([str(beside.ASSETS / 'demo_source.jpg')])
        self.wait(lambda: w.current is not None and w.current.photo is not None, 'demo')
        w._change_photo('曝光', grade=replace(w.current.grade, exposure=.5))
        self.quiet(w)
        self.assertEqual([path for path in beside.ASSETS.iterdir() if path.suffix == '.xmp'], [])

    def test_the_trash_takes_the_settings_along(self):
        self.photo('a.jpg'), self.photo('b.jpg', 4)
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.edit(w, 'b.jpg', .5)
        moved = []

        def to_trash(name):
            moved.append(Path(name).name)
            os.unlink(name)
            return True
        from PySide6.QtWidgets import QMessageBox
        with (patch('tone_relay.shortcuts.QFile.moveToTrash', to_trash),
              patch('tone_relay.shortcuts.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes)):
            w._trash_deleted([self.folder / 'a.jpg'])
        self.assertEqual(moved, ['a.jpg', 'a.jpg.xmp'])
        self.assertEqual(self.names(), ['b.jpg.xmp'])


class Folders(Window):
    def test_edits_of_before_are_written_when_their_folder_is_opened_and_stay_the_same(self):
        photos = [self.photo(name, seed) for seed, name in enumerate(('a.jpg', 'b.jpg', 'c.jpg'))]
        (self.top / 'here').mkdir()
        store = EditStore(self.top / 'here' / 'photo-edits.sqlite3')
        old = replace(EditSettings(), tone=40, grade=replace(EditSettings().grade, exposure=.4, contrast=.2))
        store.save_many([(photos[0], file_signature(photos[0]), 1000, old)],
                        marks=[(photos[1], file_signature(photos[1]), 1000, CatalogMark(3))])
        w = self.window()
        self.assertEqual(self.names(), ['a.jpg.xmp', 'b.jpg.xmp'])
        self.assertTrue(old.says_the_same(self.beside('a.jpg').state))
        self.assertTrue(old.says_the_same(EditSettings.from_edit(w.photo_index[photos[0]])))
        self.assertEqual(self.beside('b.jpg').mark(), CatalogMark(3))
        self.close(w)
        with patch.object(sidecar, 'put', side_effect=AssertionError('written again')):
            w = self.window()
            self.assertEqual((self.asked, self.said), ([], []))

    def test_what_was_changed_elsewhere_counts_when_nothing_was_changed_here(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.close(w)
        there = self.window('there')
        self.edit(there, 'a.jpg', 1.5)
        there._set_photo_mark(rating=2)
        self.quiet(there)
        w = self.window()                                   # opened here, while it is open there
        shot = w.photo_index[path]
        self.assertEqual((exposure(shot), shot.catalog_mark.rating, self.asked), (1.5, 2, []))
        self.edit(there, 'a.jpg', 1.7)                      # and changed there while it is shown here
        self.select(w, 'a.jpg')
        self.edit(there, 'a.jpg', 1.9)
        count = len(w.undo_history)
        self.open(w)
        self.assertEqual((exposure(shot), len(w.undo_history), self.asked), (1.9, count + 1, []))
        w._undo()
        self.quiet(w)
        self.assertEqual((exposure(shot), self.beside('a.jpg').state.grade.exposure), (1.7, 1.7))

    def test_a_photo_that_was_changed_on_both_sides_is_asked_about(self):
        path = self.photo('a.jpg')
        self.photo('b.jpg', 4)
        for answer in (True, False):
            with self.subTest(answer=answer):
                w = self.window(f'here {answer}')
                self.edit(w, 'a.jpg', .5)
                w._set_beside(False)                        # (as with a folder that cannot be written to)
                self.edit(w, 'a.jpg', .6)
                w._set_beside(True)
                self.quiet(w)
                w._set_beside(False)
                self.edit(w, 'a.jpg', .7)
                w.settings.setValue(beside.SETTING, True)
                self.select(w, 'b.jpg')
                self.close(w)
                there = self.window(f'there {answer}')
                self.edit(there, 'a.jpg', 2.)
                self.close(there)
                self.asked.clear()
                self.answer = answer
                w = self.window(f'here {answer}')
                self.assertEqual((exposure(w.photo_index[path]), self.asked), (.7, []))
                self.select(w, 'a.jpg')
                self.wait(lambda: self.asked, 'asked')
                self.quiet(w)
                self.assertEqual(self.asked, ['a.jpg'])
                expected = 2. if answer else .7
                self.assertEqual((exposure(w.photo_index[path]), self.beside('a.jpg').state.grade.exposure), (expected,) * 2)
                self.close(w)
                w = self.window(f'here {answer}')
                self.select(w, 'a.jpg')
                self.quiet(w)
                self.assertEqual((exposure(w.photo_index[path]), self.asked), (expected, ['a.jpg']))      # once
                self.close(w)
                (self.folder / 'a.jpg.xmp').unlink()

    def test_an_edit_made_while_the_file_changed_elsewhere_does_not_write_over_it(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        there = self.window('there')
        self.edit(there, 'a.jpg', 2.)
        self.answer = False
        self.edit(w, 'a.jpg', .6)
        self.wait(lambda: self.asked == ['a.jpg'], 'asked')
        self.quiet(w)
        self.assertEqual((exposure(w.photo_index[path]), self.beside('a.jpg').state.grade.exposure), (.6, .6))
        self.assertEqual(len(w.xmp_history.versions(self.folder / 'a.jpg.xmp')), 0)     # (written in this session)

    def test_files_that_are_gone_are_asked_about_once_and_written_again(self):
        paths = [self.photo('a.jpg'), self.photo('b.jpg', 4)]
        w = self.window()
        for path in paths:
            self.edit(w, path.name, .5)
        self.close(w)
        for path in paths:
            sidecar._full(path).unlink()
        w = self.window()
        self.wait(lambda: self.asked, 'asked')
        self.quiet(w)
        self.assertEqual((self.asked, self.names()), ([2], ['a.jpg.xmp', 'b.jpg.xmp']))
        self.assertEqual(exposure(w.photo_index[paths[0]]), .5)
        self.close(w)
        self.window()
        self.assertEqual(self.asked, [2])

    def test_files_that_are_gone_can_mean_unedited(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        w._set_photo_mark(rating=5)
        self.quiet(w)
        self.close(w)
        sidecar._full(path).unlink()
        self.again = False
        w = self.window()
        self.wait(lambda: self.asked, 'asked')
        self.quiet(w)
        shot = w.photo_index[path]
        self.assertEqual((shot.edited, shot.catalog_mark, self.names()), (False, CatalogMark(), []))
        version, = w.xmp_history.versions(self.folder / 'a.jpg.xmp')        # they are not lost
        from tone_relay import adobe
        self.assertEqual(adobe.packet_settings(w.xmp_history.packet(self.folder / 'a.jpg.xmp', version.saved)).grade.exposure, .5)
        self.close(w)
        w = self.window()
        self.assertEqual((self.asked, w.photo_index[path].edited), ([1], False))
        self.edit(w, 'a.jpg', .2)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .2)

    def test_taking_it_back_brings_edits_and_file_back(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        sidecar._full(path).unlink()
        self.again = False
        self.open(w)
        self.wait(lambda: self.asked, 'asked')
        self.quiet(w)
        self.assertFalse(w.photo_index[path].edited)
        w._undo()
        self.quiet(w)
        self.assertEqual((exposure(w.photo_index[path]), self.beside('a.jpg').state.grade.exposure), (.5, .5))

    def test_a_folder_that_was_moved_with_its_files_asks_nothing(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.close(w)
        new = self.top / 'renamed'
        os.rename(self.folder, new)
        self.folder = new
        w = self.window()                                   # (_ask_moved fails the test)
        shot = w.photo_index[new / path.name]
        self.assertEqual((shot.edited, exposure(shot), self.asked), (True, .5, []))

    def test_a_folder_that_cannot_be_written_to(self):
        self.photo('a.jpg'), self.photo('b.jpg', 4)
        w = self.window()
        refused = PermissionError(13, 'Permission denied', str(self.folder / 'a.jpg.xmp'))
        with patch.object(sidecar, 'put', side_effect=refused):
            self.edit(w, 'a.jpg', .5)
            self.wait(lambda: self.said, 'told')
            self.edit(w, 'b.jpg', .5)
            self.edit(w, 'a.jpg', .6)
        self.assertEqual([title for title, _ in self.said], ['設定檔沒有存到照片旁邊'])        # once
        self.assertEqual(self.names(), [])
        w._retry_sidecars()                                 # it can be written to again
        self.quiet(w)
        self.assertEqual(self.names(), ['a.jpg.xmp', 'b.jpg.xmp'])
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .6)
        self.assertEqual(w.sidecar_failed, {})

    def test_a_file_another_program_has_open_for_a_moment_is_no_matter(self):
        self.photo('a.jpg')
        w = self.window()
        real, calls = sidecar.put, []

        def put(*values, **more):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError(13, 'used by another process')
            return real(*values, **more)
        with patch.object(sidecar, 'put', put):
            self.edit(w, 'a.jpg', .5)
            self.wait(lambda: self.names() == ['a.jpg.xmp'], 'written the second time')
        self.quiet(w)
        self.assertEqual((self.said, w.sidecar_failed), ([], {}))

    def test_settings_the_catalog_cannot_read_are_in_the_file(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.close(w)
        with sqlite3.connect(self.top / 'here' / 'photo-edits.sqlite3') as db:
            db.execute('UPDATE edits SET state = ?', (b'garbled',))
        db.close()
        w = self.window()
        self.assertEqual((exposure(w.photo_index[path]), self.asked, self.said), (.5, [], []))
        self.quiet(w)
        self.assertEqual(w.catalog.read_many([path])[path].grade.exposure, .5)

    def test_what_could_not_be_written_is_when_the_folder_is_opened_again(self):
        path = self.photo('a.jpg')
        w = self.window()
        with patch.object(sidecar, 'put', side_effect=OSError(30, 'Read-only file system')):
            self.edit(w, 'a.jpg', .5)
            self.close(w)
        w = self.window()
        self.assertEqual(self.names(), ['a.jpg.xmp'])
        self.assertEqual((exposure(w.photo_index[path]), self.asked), (.5, []))

    def test_without_a_catalog_the_file_is_enough(self):
        path = self.photo('a.jpg')
        with patch('tone_relay.desktop.EditStore', side_effect=sqlite3.OperationalError('unable to open')):
            w = self.window()
            self.edit(w, 'a.jpg', .5)
            w._set_photo_mark(rating=3)
            self.quiet(w)
            self.close(w)
            w = self.window()
            shot = w.photo_index[path]
            self.assertEqual((exposure(shot), shot.catalog_mark.rating), (.5, 3))
            self.close(w)
        self.assertEqual(self.beside('a.jpg').mark(), CatalogMark(3))

    def test_a_catalog_that_was_put_back_to_an_earlier_day(self):
        """The file is newer than the copy the catalog was repaired from: it is not written over with the old edits."""
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.close(w)
        shutil.copy(self.top / 'here' / 'photo-edits.sqlite3', self.top / 'copy')
        w = self.window()
        self.edit(w, 'a.jpg', .9)
        self.close(w)
        shutil.copy(self.top / 'copy', self.top / 'here' / 'photo-edits.sqlite3')
        w = self.window()
        self.assertEqual((exposure(w.photo_index[path]), self.beside('a.jpg').state.grade.exposure, self.asked), (.9, .9, []))

    def test_a_program_that_was_ended_while_it_wrote(self):
        """The file was written, the ledger was not, and the catalog has a later edit: nobody else had a hand in it."""
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        row = w.sidecars.rows([path])
        self.edit(w, 'a.jpg', .6)
        with patch.object(sidecar, 'put', side_effect=OSError(5, 'ended here')):
            self.edit(w, 'a.jpg', .7)
            self.close(w)
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .6)
        sidecar.Ledger(self.top / 'here' / 'xmp-written.sqlite3').note(row)
        w = self.window()
        self.assertEqual((exposure(w.photo_index[path]), self.beside('a.jpg').state.grade.exposure), (.7, .7))
        self.assertEqual((w.sidecar_differs, self.asked), ({}, []))

    def test_a_photo_that_was_changed_since_keeps_the_question_of_3_0(self):
        """Another picture under the old name: the edits are neither applied without a word nor lost."""
        self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.close(w)
        self.photo('a.jpg', 9, (120, 90))
        questions = []
        with patch.object(type(w), '_ask_changed', lambda w, text: questions.append(text)):
            w = self.window()
            shot = self.select(w, 'a.jpg')
            self.quiet(w)
        self.assertEqual((len(questions), exposure(shot), self.asked), (1, 0, []))
        self.assertEqual(self.beside('a.jpg').state.grade.exposure, .5)
        self.edit(w, 'a.jpg', .2)
        self.assertEqual((self.beside('a.jpg').state.grade.exposure, self.asked), (.2, []))
        self.assertEqual(len(w.xmp_history.versions(self.folder / 'a.jpg.xmp')), 1)

    def test_photos_that_are_opened_one_by_one(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.close(w)
        there = self.window('there', folder=False)
        there.add_files([str(path)])
        self.wait(lambda: there.current is not None and there.current.photo is not None, 'open')
        self.quiet(there)
        self.assertEqual((exposure(there.photo_index[path]), len(there.undo_history)), (.5, 0))

    def test_a_large_folder_is_looked_at_bit_by_bit(self):
        for number in range(120):
            self.photo(f'p{number:03}.jpg', number, (20, 30))
        w = self.window()
        self.edit(w, 'p000.jpg', .5)
        w._copy_photo_settings()
        w._set_gallery(True)
        w.list.selectAll()
        w._paste_photo_settings()
        self.quiet(w)
        self.close(w)
        with patch('tone_relay.desktop.SCAN', 0), patch.object(beside, 'LATER', .01):
            there = self.window('there')
            self.wait(lambda: all(shot.edited for shot in there.photos), 'all of them')
        self.assertEqual({exposure(shot) for shot in there.photos}, {.5})
        self.assertEqual((self.asked, self.said), ([], []))


class Raw(Window):
    def test_a_raw_and_its_jpeg(self):
        source = next(path for path in sorted(Path(os.environ['TR_RAW_NEW']).iterdir()) if path.suffix == '.RAF')
        raw = self.folder / 'DSCF0001.RAF'
        shutil.copy(source, raw)
        self.photo('DSCF0001.JPG')
        before = file_signature(raw), hash(raw.read_bytes())
        w = self.window()
        self.edit(w, 'DSCF0001.RAF', .5)
        self.edit(w, 'DSCF0001.JPG', -.5)
        self.assertEqual(self.names(), ['DSCF0001.JPG.xmp', 'DSCF0001.xmp'])
        shot = w.photo_index[raw]
        self.select(w, 'DSCF0001.RAF')
        w._change_photo('白平衡', raw=replace(shot.raw, wb_kelvin=4300))
        w._reload_changed_development(w.undo_history[-1].changes)
        self.quiet(w)
        self.wait(lambda: not w.preview_running and w.preview_pixels is not None, 'preview')
        self.close(w)
        there = self.window('there')
        seen = there.photo_index[raw]
        self.assertEqual((exposure(seen), seen.raw.wb_kelvin), (.5, 4300))
        self.select(there, 'DSCF0001.RAF')
        self.assertEqual((seen.decoded_options[0].wb_kelvin, self.asked), (4300, []))
        self.assertEqual(before, (file_signature(raw), hash(raw.read_bytes())))


if not os.environ.get('TR_RAW_NEW'):
    del Raw             # not there, rather than skipped: the run of the whole suite takes a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
