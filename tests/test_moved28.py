"""Photos renamed or moved outside of the application: the earlier edits are offered under the new path."""
import os
import shutil
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature

HOUR = 3600 * 10**9


def photo(path, seed, stamp=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    pixels = np.random.default_rng(seed).integers(0, 255, (6, 9, 3), np.uint8)
    Image.fromarray(np.kron(pixels, np.ones((16, 16, 1), np.uint8))).save(path, quality=90)
    if stamp is not None:
        os.utime(path, ns=(stamp, stamp))
    return path


def edited(exposure=.5):
    plain = EditSettings()
    return replace(plain, grade=replace(plain.grade, exposure=exposure))


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')

    def save(self, path, state=None, mark=None):
        signature = file_signature(path)
        self.store.save_many([(path, signature, time_ns(), state)] if state else [],
                             marks=[(path, signature, time_ns(), mark)] if mark else [])

    def find(self, *paths):
        return self.store.find_moved({path: file_signature(path) for path in paths})

    def test_a_new_name_and_another_folder(self):
        a = photo(self.root / 'x' / 'a.jpg', 1)
        self.save(a, edited(), CatalogMark(4, 'blue', 1))
        for target in (self.root / 'x' / 'renamed.jpg', self.root / 'y' / 'a.jpg', self.root / 'y' / 'both.jpg'):
            target.parent.mkdir(exist_ok=True)
            shutil.move(a, target)
            found, unsure = self.find(target)
            self.assertEqual((found[target].old, found[target].mark, unsure), (str(a), CatalogMark(4, 'blue', 1), 0))
            self.assertEqual(found[target].state.grade.exposure, .5)
            shutil.move(target, a)

    def test_only_a_rating(self):
        a = photo(self.root / 'a.jpg', 1)
        self.save(a, mark=CatalogMark(3))
        b = a.rename(self.root / 'b.jpg')
        self.assertEqual(self.find(b)[0][b].mark.rating, 3)

    def test_a_copy_is_not_a_move(self):
        a = photo(self.root / 'a.jpg', 1)
        self.save(a, edited())
        b = Path(shutil.copy2(a, self.root / 'b.jpg'))
        self.assertEqual(self.find(b), ({}, 0))

    def test_another_photo_or_one_without_edits(self):
        a, c = photo(self.root / 'a.jpg', 1, 10**18), photo(self.root / 'c.jpg', 2, 10**18 + 10**9)
        self.save(a, edited())
        self.save(c, EditSettings())
        a.unlink()
        moved = c.rename(self.root / 'd.jpg')
        self.assertEqual(self.find(photo(self.root / 'new.jpg', 3), moved), ({}, 0))

    def burst(self, folder, names=('1.jpg', '2.jpg')):
        """Two frames of one size and one time, as uncompressed RAW files on a memory card are."""
        first = photo(self.root / folder / names[0], 1, 10**18)
        second = Path(shutil.copy2(first, self.root / folder / names[1]))
        return first, second

    def test_frames_of_a_burst_are_not_mixed_up(self):
        first, second = self.burst('card')
        self.save(first, edited())
        shutil.move(self.root / 'card', self.root / 'disk')         # moved: the names tell them apart
        one, two = self.root / 'disk' / '1.jpg', self.root / 'disk' / '2.jpg'
        found, unsure = self.find(one, two)
        self.assertEqual((set(found), unsure), ({one}, 0))
        renamed = one.rename(self.root / 'disk' / 'A.jpg'), two.rename(self.root / 'disk' / 'B.jpg')
        found, unsure = self.find(*renamed)                         # renamed: nothing does
        self.assertEqual((found, unsure), ({}, 2))

    def test_a_disk_with_local_times(self):
        a = photo(self.root / 'x' / 'a.jpg', 1, 10**18)
        self.save(a, edited())
        a.unlink()
        moved = photo(self.root / 'y' / 'a.jpg', 1, 10**18 + 8 * HOUR)
        self.assertIn(moved, self.find(moved)[0])
        other = photo(self.root / 'y' / 'b.jpg', 1, 10**18 + 8 * HOUR)
        moved.unlink()
        self.assertEqual(self.find(other), ({}, 0))                 # (another name asks for the exact time)

    def test_deleted_and_brought_over_records_are_left_alone(self):
        a = photo(self.root / 'a.jpg', 1)
        self.save(a, edited())
        b = a.rename(self.root / 'b.jpg')
        self.store.note_moved({str(a): b})
        self.assertEqual(self.find(b), ({}, 0))
        c = photo(self.root / 'c.jpg', 2)
        self.save(c, edited())
        self.store.set_deleted([c], time_ns())
        self.assertEqual(self.find(c.rename(self.root / 'd.jpg')), ({}, 0))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.photos = self.folder / 'photos'
        self.asked = []

    def wait(self, predicate, message, seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def window(self, answer=None, tick=False):
        """The main window; its question is answered with the button of that text."""
        w = self.desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=str(self.folder))
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()

        def reply():
            box = self.app.activeModalWidget()
            if isinstance(box, QMessageBox) and box.parent() is w:
                self.asked.append((box.text(), box.detailedText()))
                box.checkBox().setChecked(tick)
                button = [button for button in box.buttons() if button.text() == answer]
                self.assertTrue(button, [box.text(), [b.text() for b in box.buttons()]])
                button[0].click()
        timer = QTimer(w)
        timer.timeout.connect(reply)
        timer.start(30)
        self.addCleanup(self.close, w)
        return w

    def close(self, w):
        if w.isVisible():
            w.close()
            self.wait(lambda: not w.isVisible(), 'closed')

    def settled(self, w):
        self.wait(lambda: not w.jobs and not w.preview_running, 'settled')
        end = monotonic() + .3
        while monotonic() < end:
            self.app.processEvents()

    def open_and_edit(self):
        for index in range(3):
            # (a time for each: two of them have the same size, and the clock of Windows gave both the same time)
            photo(self.photos / f'p{index}.jpg', index, 10**18 + index * 10**9)
        w = self.window()
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 3, 'folder')
        w.list.setCurrentRow(1)
        w._set_gallery(False)
        self.wait(lambda: w.current is not None and w.current.photo is not None, 'the photo')
        self.settled(w)
        w._change_photo('曝光度', grade=replace(w.current.grade, exposure=.6))
        w._set_photo_mark(rating=5)
        self.settled(w)
        self.close(w)
        self.assertEqual(self.asked, [])

    def edits(self, w):
        return {path.name: (shot.grade.exposure, shot.catalog_mark.rating) for path, shot in w.photo_index.items()}

    def test_asked_once_applied_undone_and_stored(self):
        self.open_and_edit()
        (self.photos / 'p1.jpg').rename(self.photos / 'wedding.jpg')
        w = self.window('套用之前的編輯')
        w.browse_folder(self.photos)
        self.wait(lambda: self.asked, 'the question')
        self.settled(w)
        (text, details), = self.asked
        self.assertIn('有 1 張照片', text)
        self.assertEqual(details, 'p1.jpg → wedding.jpg')
        self.assertEqual(self.edits(w), {'p0.jpg': (0., 0), 'p2.jpg': (0., 0), 'wedding.jpg': (.6, 5)})
        self.assertTrue(w.photo_index[self.photos.resolve() / 'wedding.jpg'].edited)
        w._undo()
        self.assertEqual(self.edits(w)['wedding.jpg'], (0., 0))
        w._redo()
        self.settled(w)
        self.close(w)
        w = self.window('不要')                                     # the next session: stored under the new name
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 3, 'folder')
        self.settled(w)
        self.assertEqual(self.edits(w)['wedding.jpg'], (.6, 5))
        self.assertEqual(len(self.asked), 1)

    def test_taken_back_with_undo_they_are_offered_again_at_the_next_start(self):
        """They were marked as brought over for good, and nothing could reach the earlier edits any more."""
        self.open_and_edit()
        (self.photos / 'p1.jpg').rename(self.photos / 'wedding.jpg')
        w = self.window('套用之前的編輯')
        w.browse_folder(self.photos)
        self.wait(lambda: self.asked, 'the question')
        self.settled(w)
        w._undo()
        self.assertEqual(self.edits(w)['wedding.jpg'], (0., 0))
        self.close(w)
        w = self.window('套用之前的編輯')
        w.browse_folder(self.photos)
        self.wait(lambda: len(self.asked) == 2, 'the question, again')
        self.settled(w)
        self.assertEqual(self.edits(w)['wedding.jpg'], (.6, 5))
        w._undo()
        w._redo()                                                   # taken back and done again: brought over
        self.settled(w)
        self.close(w)
        w = self.window('不要')
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 3, 'folder')
        self.settled(w)
        self.assertEqual((self.edits(w)['wedding.jpg'], len(self.asked)), ((.6, 5), 2))

    def test_the_file_beside_the_photo_goes_after_it(self):
        """3.1: what was left behind under the old name would be taken for the next photo of that name."""
        self.open_and_edit()
        (self.photos / 'p1.jpg').rename(self.photos / 'wedding.jpg')
        self.assertTrue((self.photos / 'p1.jpg.xmp').is_file())
        w = self.window('套用之前的編輯')
        w.browse_folder(self.photos)
        self.wait(lambda: self.asked, 'the question')
        self.settled(w)
        self.close(w)
        self.assertEqual(sorted(path.name for path in self.photos.iterdir() if path.suffix == '.xmp'), ['wedding.jpg.xmp'])
        from tone_relay.sidecar import find
        contents = find(self.photos / 'wedding.jpg').contents
        self.assertEqual((contents.state.grade.exposure, contents.rating, contents.photo), (.6, 5, 'wedding.jpg'))

    def test_a_folder_that_moves_with_the_files_asks_nothing(self):
        self.open_and_edit()
        shutil.move(self.photos, self.folder / 'elsewhere')
        w = self.window('不要')
        w.browse_folder(self.folder / 'elsewhere')
        self.wait(lambda: len(w.photos) == 3, 'folder')
        self.settled(w)
        self.assertEqual((self.edits(w)['p1.jpg'], self.asked), ((.6, 5), []))

    def test_no_and_never_again(self):
        self.open_and_edit()
        shutil.move(self.photos, self.folder / 'elsewhere')
        (self.folder / 'elsewhere' / 'p1.jpg.xmp').unlink()         # (left behind)
        w = self.window('不要')
        w.browse_folder(self.folder / 'elsewhere')
        self.wait(lambda: self.asked, 'the question')
        self.settled(w)
        self.assertEqual(self.edits(w)['p1.jpg'], (0., 0))
        w.browse_folder(self.folder / 'elsewhere')                  # (once a session)
        self.settled(w)
        self.assertEqual(len(self.asked), 1)
        self.close(w)
        w = self.window('不要', tick=True)
        w.browse_folder(self.folder / 'elsewhere')
        self.wait(lambda: len(self.asked) == 2, 'the question')
        self.settled(w)
        self.assertEqual(w._moved_choice(), 'never')
        self.assertTrue(w.moved_actions['never'].isChecked())
        self.close(w)
        w = self.window('不要')
        w.browse_folder(self.folder / 'elsewhere')
        self.wait(lambda: len(w.photos) == 3, 'folder')
        self.settled(w)
        self.assertEqual(len(self.asked), 2)
        w._set_moved_choice('always')                               # the menu: applied now, without a question
        self.wait(lambda: self.edits(w)['p1.jpg'] == (.6, 5), 'applied')
        self.settled(w)
        self.assertEqual(len(self.asked), 2)


if __name__ == '__main__':
    unittest.main()
