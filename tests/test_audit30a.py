"""Audit of 2026-12-26 before 3.0 (worker A): the window as one workspace, and the seams of what was merged in the
two days before. Each class names its case."""
import os
from dataclasses import replace
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature  # noqa: E402


def photo(path, level=120, seed=3, size=(300, 400)):
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(max(0, level - 40), level + 40, (*size, 3), dtype=np.uint8)).save(path)
    return path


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
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=folder.name, XDG_CONFIG_HOME=folder.name))
        self.alerts, self.raised = [], []
        self.enterContext(patch.object(sys, 'excepthook', lambda kind, error, trace: self.raised.append(error)))
        self.addCleanup(lambda: self.assertEqual(self.raised, []))
        self.enterContext(patch.object(desktop, 'exec_localized', lambda box, *_: None))    # (no box may wait here)
        self.w = self.window()

    def window(self, name='p.ini'):
        w = self.desktop.MainWindow(settings=QSettings(str(self.folder / name), QSettings.Format.IniFormat),
                                    data_dir=self.folder)
        w._alert = lambda title, error: self.alerts.append((title, error))
        w.show()
        self.addCleanup(self.close_window, w)
        return w

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(f'{message}; said meanwhile: {self.alerts}')

    def close_window(self, w):
        if not w.closed:
            w.warm_timer.stop()
            if w.batch_cancel is not None:
                w.batch_cancel.set()
            self.wait(lambda: w.batch_job is None or w.closing, 'the export')
            w.close()
            self.wait(lambda: w.closed, 'closed')
        w.deleteLater()

    def settled(self, w=None):
        w = w or self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def open(self, *names, w=None):
        w = w or self.w
        for index, name in enumerate(names):
            if not (self.folder / name).exists():
                photo(self.folder / name, 60 + 40 * index, seed=index)
        w.add_files([str(self.folder / name) for name in names])
        self.settled(w)


class APanelAskedForInFocusView(Window):
    """Focus view hides the three panels whatever their own settings say. The tab row's buttons, which went with the
    classic workspace, knew that; F6 / F7 / F8, the arrows at the photo's edges and the open tool of the rail went
    by the setting: the first press switched the setting off behind the hidden panel and nothing was seen."""

    def cases(self):
        w = self.w
        return (('F8', w.editor_action.trigger, w.editor_panel), ('right arrow', w.edge_right.click, w.editor_panel),
                ('open rail tool', lambda: w.tool_rail.buttons[w.rail_tool].click(), w.editor_panel),
                ('F7', w.folder_action.trigger, w.folder_panel), ('left arrow', w.edge_left.click, w.folder_panel),
                ('P', w.key_actions['photos_panel'].trigger, w.folder_panel),
                ('F6', w.filmstrip_action.trigger, w.list), ('bottom arrow', w.edge_bottom.click, w.list),
                ('/', w.key_actions['filmstrip'].trigger, w.list))

    def test_the_first_press_brings_the_panel_back(self):
        w = self.w
        self.open('a.png', 'b.png')
        for name, press, panel in self.cases():
            for key in ('folders', 'editor', 'filmstrip'):
                w._set_panel_preference(key, True)
            self.app.processEvents()
            self.assertTrue(panel.isVisible(), name)
            w.focus_action.trigger()
            self.app.processEvents()
            self.assertTrue(w.focus_mode and not panel.isVisible(), name)
            press()
            self.app.processEvents()
            self.assertTrue(panel.isVisible(), name)
            self.assertFalse(w.focus_mode or w.focus_action.isChecked(), name)
            for action in (w.folder_action, w.editor_action, w.filmstrip_action):
                self.assertTrue(action.isChecked(), name)           # (no setting was switched off on the way)

    def test_outside_focus_view_they_still_put_the_panel_away(self):
        w = self.w
        self.open('a.png', 'b.png')
        for name, press, panel in self.cases():
            for key in ('folders', 'editor', 'filmstrip'):
                w._set_panel_preference(key, True)
            self.app.processEvents()
            press()
            self.app.processEvents()
            self.assertFalse(panel.isVisible(), name)
            press()
            self.app.processEvents()
            self.assertTrue(panel.isVisible(), name)


def stamped(path, seed, stamp):
    """A photo with a time of its own (two of one size got the same time from the clock of Windows)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    photo(path, 100, seed, size=(96, 144))
    os.utime(path, ns=(stamp, stamp))
    return path


def exposed(value):
    plain = EditSettings()
    return replace(plain, grade=replace(plain.grade, exposure=value))


class APhotoThatCameBack(unittest.TestCase):
    """A photo's edits were brought over to its new path (moved_photos) and the record of the old path stays, in
    case that disk is only not connected. Back at the old path (a folder moved to another disk and home again, a
    name changed and changed back) the photo showed that old record: everything done on the way was out of sight,
    and the next save went on from the old state."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')
        self.clock = time_ns()

    def save(self, path, state=None, mark=None):
        self.clock += 10**9                                         # (later than the last save, whatever the clock)
        signature = file_signature(path)
        self.store.save_many([(path, signature, self.clock, state)] if state else [],
                             marks=[(path, signature, self.clock, mark)] if mark else [])

    def find(self, path, known=True):
        """As the window asks: a photo with a record of its own is asked about as one that may be back."""
        signature = {path: file_signature(path)}
        found, _ = self.store.find_moved({} if known else signature, back=signature if known else None)
        return {where: (record.old, record.state.grade.exposure if record.state else None, record.mark.rating)
                for where, record in found.items()}

    def journey(self, *, edit_away=True):
        a = stamped(self.root / 'x' / 'a.jpg', 1, 10**18)
        self.save(a, exposed(.6), CatalogMark(5))
        b = self.root / 'y' / 'a.jpg'
        b.parent.mkdir()
        shutil.move(a, b)
        self.assertEqual(self.find(b, known=False), {b: (str(a), .6, 5)})
        self.save(b, exposed(.6), CatalogMark(5))                   # the window stores it under the new path
        self.store.note_moved({str(a): b})
        if edit_away:
            self.save(b, exposed(-.9), CatalogMark(3))
        shutil.move(b, a)
        return a, b

    def test_the_edits_made_on_the_way_come_back_with_it(self):
        a, b = self.journey()
        self.assertEqual(self.find(a), {a: (str(b), -.9, 3)})
        self.save(a, exposed(-.9), CatalogMark(3))
        self.store.note_moved({str(b): a})
        self.assertEqual(self.find(a), {})                          # (once)
        c = a.rename(a.with_name('c.jpg'))                          # and its record is the photo's again
        self.assertEqual(self.find(c, known=False), {c: (str(a), -.9, 3)})

    def test_a_reset_on_the_way_comes_back_too(self):
        a, b = self.journey(edit_away=False)
        shutil.move(a, b)
        self.save(b, EditSettings(), CatalogMark())
        shutil.move(b, a)
        self.assertEqual(self.find(a), {a: (str(b), 0., 0)})

    def test_nothing_is_offered_when_nothing_was_done_on_the_way(self):
        a, b = self.journey(edit_away=False)
        self.assertEqual(self.find(a), {})
        self.save(a, exposed(.2))                                   # edited at home again, then given a new name
        c = a.rename(a.with_name('c.jpg'))
        self.assertEqual(self.find(c, known=False), {c: (str(a), .2, 5)})

    def test_edits_made_after_coming_back_are_not_replaced(self):
        a, b = self.journey()
        self.save(a, exposed(.1))                                   # ("no" was answered, and the photo edited here)
        self.assertEqual(self.find(a), {})

    def test_a_copy_that_is_still_there_is_another_photo(self):
        a, b = self.journey()
        shutil.copy2(a, b)                                          # both files exist: each keeps its own record
        self.assertEqual(self.find(a), {})

    def test_through_two_other_places(self):
        a, b = self.journey()
        c = self.root / 'z' / 'a.jpg'
        c.parent.mkdir()
        shutil.move(a, c)
        self.assertEqual(self.find(c, known=False), {c: (str(b), -.9, 3)})
        self.save(c, exposed(1.5), CatalogMark(1))
        self.store.note_moved({str(b): c})
        shutil.move(c, a)
        self.assertEqual(self.find(a), {a: (str(c), 1.5, 1)})


class ANameThatOnlyChangedItsCase(unittest.TestCase):
    """IMG_1.JPG became IMG_1.jpg (what a renaming tool does to a whole card). On Windows and macOS the old name
    still answers, with the photo itself, so its record did not count as one whose file is gone and the edits were
    offered to nobody. Where the disk tells the two names apart, the answer of such a disk is played."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')
        probe = self.root / 'Probe.TMP'
        probe.write_bytes(b'')
        self.ignores_case = (self.root / 'probe.tmp').exists()
        probe.unlink()

    def rename(self, old, new):
        """`old` gets the name `new`, which differs by case only; then the disk is one that ignores case."""
        os.rename(old, new)
        if self.ignores_case:
            return
        from tone_relay import edit_state
        exists, same = os.path.lexists, os.path.samefile

        def spelled(name):
            folder = Path(name).parent
            found = [item for item in (folder.iterdir() if folder.is_dir() else ())
                     if item.name.casefold() == Path(name).name.casefold()]
            return found[0] if found else Path(name)
        self.enterContext(patch.object(edit_state.os.path, 'lexists', lambda name: exists(spelled(name))))
        self.enterContext(patch.object(edit_state.os.path, 'samefile',
                                       lambda one, other: same(spelled(one), spelled(other))))

    def saved(self, name, seed=1):
        path = stamped(self.root / 'card' / name, seed, 10**18 + seed * 10**9)
        self.store.save_many([(path, file_signature(path), time_ns(), exposed(.5))])
        return path

    def test_the_edits_are_offered_under_the_new_spelling(self):
        old = self.saved('IMG_1.JPG')
        new = old.with_name('IMG_1.jpg')
        self.rename(old, new)
        found, unsure = self.store.find_moved({new: file_signature(new)})
        self.assertEqual(({path: record.old for path, record in found.items()}, unsure), ({new: str(old)}, 0))

    def test_a_copy_beside_it_is_still_no_move(self):
        old = self.saved('IMG_1.JPG')
        self.rename(old, old.with_name('IMG_1.jpg'))        # (so that the disk ignores case here as well)
        os.rename(old.with_name('IMG_1.jpg'), old)
        copy = Path(shutil.copy2(old, old.with_name('IMG_1 copy.JPG')))
        self.assertEqual(self.store.find_moved({copy: file_signature(copy)}), ({}, 0))


def plain_file(path, size, stamp):
    """A file of a size and time of its own (the catalog knows a photo's file by these)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'p' * size)
    os.utime(path, ns=(stamp, stamp))
    return path


class NamesThatAreUsedAgain(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')
        self.clock = time_ns()

    def save(self, path, value):
        self.clock += 10**9
        self.store.save_many([(path, file_signature(path), self.clock, exposed(value))])

    def find(self, *paths):
        found, unsure = self.store.find_moved({path: file_signature(path) for path in paths})
        return {path.name: (Path(record.old).name, record.state.grade.exposure) for path, record in found.items()}, unsure

    def bring(self, *paths):
        """As the window does with what was found: noted, then stored under the new path."""
        found, _ = self.store.find_moved({path: file_signature(path) for path in paths})
        self.store.note_moved({record.old: path for path, record in found.items()})
        for path, record in found.items():
            self.save(path, record.state.grade.exposure)
        return {path.name: record.state.grade.exposure for path, record in found.items()}

    def test_a_series_numbered_again(self):
        """2 became 3 and 1 became 2: the name 2 is still there, as another photo. Its record's own file is gone
        all the same, and the photo that is 3 now got nothing."""
        one = plain_file(self.root / '1.jpg', 1001, 10**18)
        two = plain_file(self.root / '2.jpg', 1002, 10**18 + 10**9)
        self.save(one, .5)
        self.save(two, .7)
        three = two.rename(self.root / '3.jpg')
        two = one.rename(self.root / '2.jpg')
        self.assertEqual(self.find(three, two), ({'3.jpg': ('2.jpg', .7), '2.jpg': ('1.jpg', .5)}, 0))

    def test_a_copy_under_another_name_is_still_no_move(self):
        one = plain_file(self.root / '1.jpg', 1001, 10**18)
        self.save(one, .5)
        copy = Path(shutil.copy2(one, self.root / 'copy.jpg'))
        self.assertEqual(self.find(copy), ({}, 0))

    def test_a_new_photo_under_a_name_whose_photo_was_moved_away(self):
        """The camera counts from DSCF0001 again. The name's first photo went to the archive with its edits; the
        record written for the second photo under that name is its own, and goes with it when it is moved."""
        first = plain_file(self.root / 'import' / 'DSCF0001.jpg', 2001, 10**18)
        self.save(first, .5)
        archived = self.root / 'archive' / '2025' / 'DSCF0001.jpg'
        archived.parent.mkdir(parents=True)
        shutil.move(first, archived)
        self.assertEqual(self.bring(archived), {'DSCF0001.jpg': .5})
        second = plain_file(self.root / 'import' / 'DSCF0001.jpg', 2002, 10**18 + 5 * 10**9)
        self.assertEqual(self.find(second), ({}, 0))                # (not the first one's edits)
        self.save(second, .7)
        later = self.root / 'archive' / '2026' / 'DSCF0001.jpg'
        later.parent.mkdir(parents=True)
        shutil.move(second, later)
        self.assertEqual(self.find(later), ({'DSCF0001.jpg': ('DSCF0001.jpg', .7)}, 0))

    def test_a_series_numbered_again_and_then_once_more(self):
        one = plain_file(self.root / '1.jpg', 1001, 10**18)
        two = plain_file(self.root / '2.jpg', 1002, 10**18 + 10**9)
        self.save(one, .5)
        self.save(two, .7)
        three = two.rename(self.root / '3.jpg')
        two = one.rename(self.root / '2.jpg')
        self.assertEqual(self.bring(three, two), {'3.jpg': .7, '2.jpg': .5})
        nine = two.rename(self.root / '9.jpg')
        self.assertEqual(self.find(nine), ({'9.jpg': ('2.jpg', .5)}, 0))


class AFolderMovedAndMovedBack(Window):
    def edits(self, w):
        return {path.name: (round(shot.grade.exposure, 2), shot.catalog_mark.rating)
                for path, shot in w.photo_index.items()}

    def session(self, folder, row=None, exposure=None, rating=None):
        w = self.window()
        w._set_moved_choice('always')
        w.browse_folder(folder)
        self.wait(lambda: len(w.photos) == 3 and not w.jobs, 'the folder')
        end = monotonic() + .4
        while monotonic() < end or w.jobs:
            self.app.processEvents()
        seen = self.edits(w)
        if row is not None:
            w.list.setCurrentRow(row)
            w._set_gallery(False)
            self.settled(w)
            w._change_photo('曝光度', grade=replace(w.current.grade, exposure=exposure))
            w._set_photo_mark(rating=rating)
            self.wait(lambda: not w.save_timer.isActive() and not w.save_jobs and not w.jobs, 'saved')
        self.close_window(w)
        return seen

    def test_the_photo_shows_its_last_edits(self):
        self.close_window(self.w)
        home, away = self.folder / 'photos', self.folder / 'elsewhere'
        for index in range(3):
            stamped(home / f'p{index}.jpg', index, 10**18 + index * 10**9)
        self.session(home, 1, .6, 5)
        shutil.move(home, away)
        self.assertEqual(self.session(away, 1, -.9, 3)['p1.jpg'], (.6, 5))
        shutil.move(away, home)
        self.assertEqual(self.session(home)['p1.jpg'], (-.9, 3))
        self.assertEqual(self.session(home)['p1.jpg'], (-.9, 3))       # and they are stored there


if __name__ == '__main__':
    unittest.main()
