"""QA 2026-12-25, the catalog of edits: a damaged file, a damaged record, a locked database, a full disk. Edits were
lost in each of these, most of the time without a word."""
from contextlib import closing
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, file_signature  # noqa: E402


def settings(value):
    return EditSettings(grade=Color(exposure=value))


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.file = self.folder / 'photo-edits.sqlite3'
        self.paths = []
        for index in range(60):
            path = self.folder / f'{index:03d}.jpg'
            path.write_bytes(b'x' * (index + 1))
            self.paths.append(path)

    def record(self, index, value, revision=1):
        return self.paths[index], file_signature(self.paths[index]), revision, settings(value)

    def values(self, store):
        return {path.name: state.grade.exposure for path, state in store.read_many(self.paths).items()}

    def test_a_file_that_is_no_database_is_put_aside(self):
        self.file.write_bytes(b'junk' * 3000)
        store = EditStore(self.file)
        aside, kept = store.recovered
        self.assertEqual((aside.read_bytes(), kept), (b'junk' * 3000, 0))
        store.save_many([self.record(0, .5)])
        self.assertEqual(self.values(EditStore(self.file)), {'000.jpg': .5})
        self.assertIsNone(EditStore(self.file).recovered)

    def test_damage_while_running(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        self.file.write_bytes(b'junk' * 3000)
        store.save_many([self.record(1, .25)])
        self.assertIsNotNone(store.recovered)
        self.assertEqual(self.values(store), {'001.jpg': .25})

    def test_the_readable_records_of_a_damaged_catalog_are_kept(self):
        store = EditStore(self.file)
        rng = np.random.default_rng(1)
        store.save_many([self.record(index, index / 100) for index in range(60)],
                        marks=[(self.paths[3], file_signature(self.paths[3]), 1, CatalogMark(4, 'a', 1))])
        with closing(store.connect()) as db, db:         # long records: several pages of the table
            for path in self.paths:
                data = {'version': 1, 'settings': {'grade': {'exposure': .5}, 'x': rng.integers(0, 9, 3000).tolist()}}
                db.execute('UPDATE edits SET state = ? WHERE path = ?', (zlib.compress(json.dumps(data).encode()), str(path)))
        data = bytearray(self.file.read_bytes())
        with closing(store.connect()) as db, db:
            root, = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'sqlite_autoindex_edits_1'").fetchone()
            page, = db.execute('PRAGMA page_size').fetchone()
        data[(root - 1) * page:root * page] = b'\xff' * page
        self.file.write_bytes(data)
        store = EditStore(self.file)
        found = store.read_many(self.paths)
        self.assertEqual(store.recovered[1], 60)
        self.assertEqual(len(found), 60)
        self.assertEqual(store.read_marks(self.paths), {self.paths[3]: CatalogMark(4, 'a', 1)})

    def test_a_locked_catalog_is_not_taken_for_a_damaged_one(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        real = sqlite3.connect
        with patch('tone_relay.edit_state.sqlite3.connect', lambda location, timeout: real(location, timeout=.05)):
            holder = real(self.file)
            try:
                holder.execute('BEGIN EXCLUSIVE')
                with self.assertRaises(sqlite3.OperationalError):
                    store.save_many([self.record(1, .5)])
                with self.assertRaises(sqlite3.OperationalError):
                    store.read_many(self.paths)
            finally:
                holder.close()
        self.assertIsNone(store.recovered)
        self.assertEqual(self.values(store), {'000.jpg': .5})

    def test_one_damaged_record_leaves_the_others_and_is_kept(self):
        store = EditStore(self.file)
        store.save_many([self.record(index, .5) for index in range(4)])
        broken = [zlib.compress(json.dumps({'version': 1, 'settings': value}).encode()) for value in
                  ({'optics': [1]}, {'grade': {'neutral_balance': [{}]}}, {'portrait': {'shape': [1]}})]
        with closing(store.connect()) as db, db:
            for index, state in enumerate(broken):
                db.execute('UPDATE edits SET state = ? WHERE path = ?', (state, str(self.paths[index])))
        store = EditStore(self.file)
        self.assertEqual(self.values(store), {'003.jpg': .5})
        self.assertEqual(len(store.unread), 3)
        store.save_many([self.record(0, .7, 2)])
        self.assertEqual(self.values(store), {'000.jpg': .7, '003.jpg': .5})
        with closing(store.connect()) as db, db:
            self.assertEqual(db.execute('SELECT path, state FROM unread_edits').fetchall(), [(str(self.paths[0]), broken[0])])

    def test_a_repair_that_does_not_fit_on_the_disk_changes_nothing(self):
        store = EditStore(self.file)
        store.save_many([self.record(index, .5) for index in range(4)])
        data = bytearray(self.file.read_bytes())
        with closing(store.connect()) as db:
            root, = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'sqlite_autoindex_edits_1'").fetchone()
            page, = db.execute('PRAGMA page_size').fetchone()
        data[(root - 1) * page:root * page] = b'\xff' * page
        self.file.write_bytes(data)
        with patch.object(EditStore, '_salvage', side_effect=sqlite3.OperationalError('database or disk is full')):
            with self.assertRaises(sqlite3.OperationalError):
                store.read_many(self.paths)
        self.assertEqual(self.file.read_bytes(), data)
        self.assertEqual([path.name for path in self.folder.glob('photo-edits*')], [self.file.name])
        self.assertEqual(len(self.values(store)), 4)            # (and the next access repairs it)
        self.assertEqual(store.recovered[1], 4)

    def test_an_older_catalog_that_is_locked_at_the_start(self):
        # Without the tables of later versions, which can only be made once the lock is gone.
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute('CREATE TABLE edits (path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER, state BLOB)')
        holder = sqlite3.connect(self.file, isolation_level=None)
        self.addCleanup(holder.close)
        holder.execute('BEGIN EXCLUSIVE')
        with patch.object(EditStore, 'connect', lambda store, wait=0.: sqlite3.connect(store.location, timeout=.05)):
            store = EditStore(self.file)
        holder.execute('ROLLBACK')
        store.save_many([self.record(0, .5)], marks=[(self.paths[0], file_signature(self.paths[0]), 1, CatalogMark(3, '', 1))])
        self.assertEqual(self.values(store), {'000.jpg': .5})
        self.assertEqual(store.read_marks(self.paths), {self.paths[0]: CatalogMark(3, '', 1)})

    def shift(self, path, seconds):
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + round(seconds * 10**9)))

    def test_a_disk_with_local_times_after_a_journey(self):
        # FAT: every file has another time once the computer's time zone or summer time changes.
        store = EditStore(self.file)
        store.save_many([self.record(index, .5) for index in range(6)],
                        marks=[(self.paths[0], file_signature(self.paths[0]), 1, CatalogMark(3, '', 1))])
        for path, seconds in zip(self.paths, (3600, -8 * 3600, 5.75 * 3600, 1800.5, 48 * 3600)):
            self.shift(path, seconds)
        self.assertEqual(sorted(self.values(store)), ['000.jpg', '001.jpg', '002.jpg', '005.jpg'])
        self.assertEqual(store.read_marks(self.paths), {self.paths[0]: CatalogMark(3, '', 1)})
        self.assertEqual({Path(name).name for name in store.changed}, {'003.jpg', '004.jpg'})

    def test_the_edits_of_a_file_that_was_changed_are_kept(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5), self.record(1, .5)])
        self.paths[0].write_bytes(b'another picture under the same name')
        store = EditStore(self.file)
        self.assertEqual(self.values(store), {'001.jpg': .5})
        store.save_many([self.record(0, .7, 2)])
        self.assertEqual((self.values(store)['000.jpg'], store.changed), (.7, set()))
        with closing(store.connect()) as db, db:
            (name, state), = db.execute('SELECT path, state FROM unread_edits').fetchall()
        self.assertEqual((name, decode_state(state).grade.exposure), (str(self.paths[0]), .5))

    if sys.platform == 'linux':     # defined where it can run: CI accepts no skipped test
        def test_a_name_that_is_not_unicode(self):
            path = self.folder / os.fsdecode(b'latin1-\xe9.jpg')
            path.write_bytes(b'x')
            store = EditStore(self.file)
            store.save_many([(path, file_signature(path), 1, settings(.5)), self.record(0, .25)],
                            marks=[(path, file_signature(path), 1, CatalogMark(2))])
            store.set_deleted([path], 5)
            self.assertEqual(len(store.read_many([path, *self.paths])), 2)
            self.assertEqual(store.read_marks([path]), {path: CatalogMark(2)})


def _refuses(folder):
    """Whether asking for the folder is an error here (not: it is not there)."""
    try:
        os.stat(folder)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.alerts = []
        self.paths = []
        for index in range(3):
            path = self.folder / f'photo{index}.jpg'
            Image.fromarray(np.full((120, 160, 3), 60 + 50 * index, np.uint8)).save(path)
            self.paths.append(path)

    def open(self):
        from tone_relay.desktop import MainWindow
        window = MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.folder)
        window._alert = lambda title, error: self.alerts.append((title, error))
        # (3.0: the photos changed by another program are asked about: test_changed_apply30)
        window._ask_changed = lambda text: self.alerts.append(('照片先前的編輯', text)) or False
        window.show()
        window.add_files([str(path) for path in self.paths])
        self.wait(lambda: window.current is not None and window.current.photo is not None, 'photo')
        return window

    def close(self, window):
        window.close()
        self.wait(lambda: not window.isVisible(), 'close')
        window.deleteLater()

    def expose(self, window, value):
        window._change_photo('曝光', grade=replace(window.current.grade, exposure=value))

    def stored(self):
        found = EditStore(self.folder / 'photo-edits.sqlite3').read_many(self.paths)
        return found[self.paths[0]].grade.exposure if self.paths[0] in found else None

    def test_an_edit_that_could_not_be_saved_is_saved_later(self):
        window = self.open()
        save, tried = window.catalog.save_many, []

        def full(*args, **kwargs):
            tried.append(1)
            if len(tried) == 1:
                raise sqlite3.OperationalError('database or disk is full')
            return save(*args, **kwargs)

        window.catalog.save_many = full
        self.expose(window, .5)
        window._save_catalog()
        self.wait(lambda: not window.jobs, 'save')
        self.assertIn('磁碟空間不足', window.catalog_error)
        self.assertEqual(list(window.pending_saves), [self.paths[0]])
        self.assertTrue(window.save_timer.isActive())
        window._save_catalog()
        self.wait(lambda: not window.jobs, 'second save')
        self.assertEqual((window.catalog_error, window.pending_saves), ('', {}))
        self.close(window)
        self.assertEqual(self.stored(), .5)

    def test_closing_asks_before_edits_are_lost(self):
        window = self.open()
        asked = []

        def full(*args, **kwargs):
            raise sqlite3.OperationalError('database or disk is full')

        def ask(box):
            asked.append(box.text())
            choice = '再試一次' if len(asked) == 1 else '不儲存並關閉'
            box.chosen = next(button for button in box.buttons() if button.text() == choice)

        window.catalog.save_many = full
        with patch.object(QMessageBox, 'exec', ask), patch.object(QMessageBox, 'clickedButton', lambda box: box.chosen):
            self.expose(window, .75)
            window.close()
            self.wait(lambda: not window.isVisible(), 'closed after another try')
        self.assertEqual(len(asked), 2)
        self.assertIn('1 張照片的編輯還沒有儲存', asked[0])
        self.assertIn('磁碟空間不足', asked[0])
        self.assertIsNone(self.stored())

    def test_the_user_is_told_of_a_damaged_and_of_a_missing_catalog(self):
        (self.folder / 'photo-edits.sqlite3').write_bytes(b'junk' * 3000)
        window = self.open()
        self.wait(lambda: self.alerts, 'message')
        self.expose(window, .5)
        self.close(window)
        self.assertEqual([title for title, _ in self.alerts], ['照片設定資料庫已修復'])
        self.assertEqual(self.stored(), .5)
        self.alerts.clear()
        with patch('tone_relay.desktop.EditStore', side_effect=sqlite3.OperationalError('unable to open database file')):
            window = self.open()
        self.wait(lambda: self.alerts, 'message')
        self.assertEqual(self.alerts[0][0], '無法使用照片設定資料庫')
        self.close(window)

    def test_photos_are_not_opened_as_unedited_while_the_catalog_is_locked(self):
        window = self.open()
        extra = self.folder / 'later.jpg'
        extra.write_bytes(self.paths[0].read_bytes())
        with patch.object(window.catalog, 'read_many', side_effect=sqlite3.OperationalError('database is locked')):
            window.add_files([str(extra)])
            self.wait(lambda: self.alerts, 'message')
        self.assertNotIn(extra, window.photo_index)
        self.assertEqual(self.alerts[-1][0], '無法讀取照片設定')
        self.assertIn('照片設定資料庫正被另一個程式使用', self.alerts[-1][1])
        self.assertIn('照片沒有開啟', self.alerts[-1][1])
        self.close(window)

    def test_a_photo_changed_by_another_program_is_not_opened_as_unedited_without_a_word(self):
        window = self.open()
        self.expose(window, .5)
        self.wait(lambda: self.stored() == .5, 'stored')
        for step in range(2):                       # while it is open here, and in the next session
            Image.fromarray(np.full((120, 160, 3), 90 + step, np.uint8)).save(self.paths[0])
            if step:
                self.close(window)
                self.alerts.clear()
                window = self.open()
            else:
                window.add_files([str(self.paths[0])])
            self.wait(lambda: self.alerts, 'message')
            self.assertIn('有 1 張照片的檔案在編輯之後被其他程式改過', self.alerts[-1][1])
            self.assertEqual(len(self.alerts), 1)
            window.add_files([str(path) for path in self.paths])
            self.app.processEvents()
            self.assertEqual(len(self.alerts), 1)               # said once
        self.close(window)

    def test_a_slow_folder_of_the_last_session_does_not_hold_the_start(self):
        from tone_relay import desktop
        window = self.open()
        window._remove_selected()
        window.photos, window.folder = [], None
        window.settings.setValue('last_photo_folder', str(self.folder))
        real, answers = os.path.isdir, []

        def slow(path):
            if str(path) == str(self.folder):
                sleep(1.)
                answers.append(path)
            return real(path)

        with patch.object(desktop.os.path, 'isdir', slow):
            began = monotonic()
            window.open_last_folder()
            self.assertLess(monotonic() - began, .5)
            self.wait(lambda: answers and window.folder == self.folder.resolve() and len(window.photos) == 3, 'folder')
        self.close(window)

    if _refuses('/proc/1/root/photos'):     # defined where it can run: CI accepts no skipped test
        def test_folders_that_answer_with_an_error(self):
            # A network folder that wants a login (Windows error 1326) raises in Path.is_dir: with it as the place of the
            # folder tree the application did not start, with it as the last export folder Export did nothing.
            refused = '/proc/1/root/photos'
            with self.assertRaises(OSError):
                Path(refused).is_dir()
            settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
            for key in ('browse_root', 'last_photo_folder', 'output_folder'):
                settings.setValue(key, refused)
            settings.sync()
            window = self.open()
            window.open_last_folder()
            self.wait(lambda: not window.jobs, 'folder')
            asked = []
            window._ask_export = lambda shot, folder, converter, **options: asked.append(folder)
            window._export()
            window._export_batch()
            self.assertEqual(asked, [str(Path.home())] * 2)
            with patch('tone_relay.shortcuts.exec_localized', return_value=0):
                window.catalog.set_deleted([Path(refused) / 'a.jpg'], 5)
                window._deleted_dialog()
            self.close(window)

    def test_photos_can_be_dropped_on_the_grid_and_the_strip(self):
        window = self.open()
        extra = self.folder / 'later.jpg'
        for place in (window.gallery, window.list):
            extra = extra.with_name('x' + extra.name)
            extra.write_bytes(self.paths[0].read_bytes())
            window._set_gallery(place is window.gallery)
            self.app.processEvents()
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(str(extra))])
            spot = QPointF(place.mapTo(window, place.rect().center()))
            keys = Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
            handle = window.windowHandle()                  # as the system delivers it
            self.app.sendEvent(handle, QDragEnterEvent(spot.toPoint(), *keys))
            self.app.sendEvent(handle, QDropEvent(spot, *keys))
            self.assertIn(extra, window.photo_index)
        self.wait(lambda: window.current is not None and not window.loading, 'loaded')
        self.close(window)


if __name__ == '__main__':
    unittest.main()
