"""3.0 (owner, 2026-12-26): a copy of the catalog a day, five kept, and a damaged catalog gets back from the newest
copy what it has lost. Every edit is in one file; a record on a damaged page was gone for good (the repair of 2.8.1
keeps what can still be read)."""
from contextlib import closing
from datetime import date
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tone_relay import i18n  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import BACKUPS, CatalogMark, EditSettings, EditStore, file_signature  # noqa: E402


class Copies(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.file = self.folder / 'photo-edits.sqlite3'
        self.paths = []
        for index in range(60):
            path = self.folder / f'{index:03d}.jpg'
            path.write_bytes(b'x' * (index + 1))
            self.paths.append(path)

    def record(self, index, value, revision=1):
        return self.paths[index], file_signature(self.paths[index]), revision, EditSettings(grade=Color(exposure=value))

    def values(self, store):
        return {path.name: state.grade.exposure for path, state in store.read_many(self.paths).items()}

    def test_one_copy_a_day_and_five_are_kept(self):
        store = EditStore(self.file)
        self.assertIsNone(store.backup('2026-12-01'))                   # nothing in it: no copy
        self.assertEqual(store.backups(), [])
        store.save_many([self.record(0, .5)])
        made = store.backup('2026-12-01')
        self.assertEqual((made.name, made.parent.name), ('photo-edits-2026-12-01.sqlite3', 'catalog-backups'))
        self.assertEqual(self.values(EditStore(made)), {'000.jpg': .5})
        store.save_many([self.record(1, .25)])
        self.assertIsNone(store.backup('2026-12-01'))                   # the day has its copy
        self.assertEqual(self.values(EditStore(made)), {'000.jpg': .5})
        for day in range(2, 9):
            self.assertIsNotNone(store.backup(f'2026-12-{day:02d}'))
        self.assertEqual(BACKUPS, 5)
        self.assertEqual([copy.name[12:22] for copy in store.backups()],
                         [f'2026-12-{day:02d}' for day in (8, 7, 6, 5, 4)])
        self.assertEqual(sorted(path.name for path in store.backup_folder.iterdir()),
                         sorted(copy.name for copy in store.backups()))  # nothing else is left there
        self.assertEqual(self.values(store), {'000.jpg': .5, '001.jpg': .25})

    def test_a_catalog_that_cannot_be_read_is_not_copied(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        good = store.backup('2026-12-01')
        self.file.write_bytes(b'junk' * 3000)
        self.assertIsNone(store.backup('2026-12-02'))
        self.assertEqual(store.backups(), [good])

    def test_a_catalog_that_is_no_database_any_more_gets_its_edits_back(self):
        store = EditStore(self.file)
        store.save_many([self.record(index, index / 100) for index in range(40)],
                        marks=[(self.paths[3], file_signature(self.paths[3]), 1, CatalogMark(4, 'a', 1))])
        copy = store.backup('2026-12-01')
        self.file.write_bytes(b'junk' * 3000)
        store = EditStore(self.file)
        self.assertEqual(self.values(store), {f'{index:03d}.jpg': index / 100 for index in range(40)})
        self.assertEqual((store.recovered[1], store.refilled), (0, (copy, 40)))
        self.assertEqual(store.read_marks(self.paths), {self.paths[3]: CatalogMark(4, 'a', 1)})
        self.assertTrue(copy.is_file())                                  # the copy stays what it was

    def test_what_could_still_be_read_is_the_later_state_and_stays(self):
        store = EditStore(self.file)
        store.save_many([self.record(index, .1) for index in range(60)])
        copy = store.backup('2026-12-01')
        store.save_many([self.record(index, .9, revision=2) for index in range(60)])     # edited on, after the copy
        readable = self.folder / 'what-was-there.sqlite3'
        readable.write_bytes(self.file.read_bytes())
        self.file.write_bytes(b'junk' * 3000)
        salvage = EditStore._salvage

        def partly(location, table):
            """Of the damaged catalog 25 edits can still be read (the pages of the others are gone)."""
            if Path(location) != self.file:
                yield from salvage(location, table)
            elif table == 'edits':
                yield from list(salvage(readable, table))[:25]

        with patch.object(EditStore, '_salvage', staticmethod(partly)):
            store = EditStore(self.file)
            values = self.values(store)
        self.assertEqual((store.recovered[1], store.refilled), (25, (copy, 35)))
        self.assertEqual(len(values), 60)                               # every photo has its edits
        self.assertEqual(sorted(values.values()), [.1] * 35 + [.9] * 25)  # the later ones where they could be read

    def test_a_record_that_came_with_damaged_bytes_is_taken_from_the_copy(self):
        """3.1 integration test: SQLite reads a record whose page was damaged in the middle without an error, so the repair
        kept the damaged bytes although the daily copy had the edit."""
        store = EditStore(self.file)
        store.save_many([self.record(index, index / 100) for index in range(60)])
        store.backup('2026-12-01')
        store.save_many([self.record(3, .9, 2)])
        with closing(sqlite3.connect(self.file)) as db, db:
            whole = db.execute('SELECT state FROM edits WHERE path LIKE ?', ('%007.jpg',)).fetchone()[0]
            bad = whole[:20] + bytes(len(whole) - 20)
            db.execute('UPDATE edits SET state = ? WHERE path LIKE ?', (bad, '%007.jpg'))
            db.execute('UPDATE edits SET state = ? WHERE path LIKE ?', (bad, '%003.jpg'))
        store._repair()
        values = self.values(EditStore(self.file))
        self.assertEqual(values['007.jpg'], .07)
        self.assertEqual(values['003.jpg'], .03)                        # (its later state is damaged: the copy's)
        self.assertEqual(len(values), 60)
        with closing(sqlite3.connect(self.file)) as db:                 # nothing is thrown away
            self.assertEqual([row[0] for row in db.execute('SELECT state FROM unread_edits')], [bad, bad])

    def test_a_damaged_record_without_a_copy_stays_where_it_was(self):
        store = EditStore(self.file)
        store.save_many([self.record(index, index / 100) for index in range(5)])
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute('UPDATE edits SET state = ? WHERE path LIKE ?', (b'nothing', '%002.jpg'))
        store._repair()
        self.assertEqual(sorted(self.values(EditStore(self.file))), ['000.jpg', '001.jpg', '003.jpg', '004.jpg'])
        with closing(sqlite3.connect(self.file)) as db:
            self.assertEqual(db.execute('SELECT state FROM edits WHERE path LIKE ?', ('%002.jpg',)).fetchone()[0], b'nothing')

    def test_a_copy_that_is_damaged_itself_is_passed_over(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        older = store.backup('2026-12-01')
        newer = store.backup('2026-12-02')
        newer.write_bytes(b'junk' * 3000)
        self.file.write_bytes(b'junk' * 3000)
        store = EditStore(self.file)
        self.assertEqual((self.values(store), store.refilled), ({'000.jpg': .5}, (older, 1)))

    def damage(self, *tables):
        """The catalog as it is, with the first page of these tables written over."""
        with closing(sqlite3.connect(self.file)) as db:
            size, = db.execute('PRAGMA page_size').fetchone()
            pages = [db.execute('SELECT rootpage FROM sqlite_master WHERE name = ?', (table,)).fetchone()[0]
                     for table in tables]
        data = bytearray(self.file.read_bytes())
        for page in pages:
            data[(page - 1) * size:page * size] = b'\xff' * size
        self.file.write_bytes(bytes(data))

    def test_what_was_taken_out_since_the_copy_stays_out(self):
        """A deleted photo the user has taken back, and earlier edits that were not brought over after all: the
        damaged catalog still gave both tables whole, and the copy put the photo among the deleted ones again."""
        store = EditStore(self.file)
        store.save_many([self.record(index, .1) for index in range(3)])
        store.set_deleted(self.paths[:2], 5)
        store.note_moved({self.paths[2]: self.folder / 'new.jpg'})
        copy = store.backup('2026-12-01')
        store.set_deleted(self.paths[:1], None)
        store.forget_moved({self.paths[2]: self.folder / 'new.jpg'})
        self.damage('edits')
        store = EditStore(self.file)
        self.assertEqual(self.values(store), {f'{index:03d}.jpg': .1 for index in range(3)})
        self.assertEqual((store.recovered[1], store.refilled), (0, (copy, 3)))
        self.assertEqual(set(store.deleted()), {self.paths[1]})
        with closing(sqlite3.connect(self.file)) as db:
            self.assertEqual(db.execute('SELECT * FROM moved_photos').fetchall(), [])

    def test_a_table_that_is_lost_comes_from_the_newest_copy_alone(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .1)])
        store.set_deleted(self.paths[:1], 5)
        store.backup('2026-12-01')
        store.set_deleted(self.paths[:1], None)
        store.backup('2026-12-02')
        self.damage('deleted_photos')
        self.assertEqual(EditStore(self.file).deleted(), {})

    def test_copies_of_a_clock_that_was_ahead_do_not_push_the_new_ones_out(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        for day in range(1, 6):
            store.backup(f'{date.today().year + 3}-05-0{day}')
        today = date.today().isoformat()
        made = store.backup()
        self.assertEqual((made.name[12:22], made.is_file()), (today, True))
        self.assertEqual((store.backups()[0], len(store.backups())), (made, 5))

    def test_a_copy_does_not_hold_the_catalog_and_ends_with_the_program(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        with closing(sqlite3.connect(self.file)) as db, db:
            db.executemany('INSERT INTO unread_edits VALUES (?, 1, 1, 1, ?)', ((str(i), b'x' * 2**20) for i in range(20)))
        steps, waited = [], []

        def stop():                                                     # (asked between two steps)
            steps.append(1)
            if len(steps) == 2:
                began = monotonic()
                store.set_deleted(self.paths[:1], 5, .5)                # the interface thread writes meanwhile
                waited.append(monotonic() - began)
            return False
        made = store.backup('2026-12-01', stop=stop)
        self.assertEqual((len(waited), set(EditStore(made).deleted())), (1, {self.paths[0]}))
        left = store.backup_folder / '.photo-edits-2026-11-01.sqlite3.1.part'       # of a program that was ended
        left.write_bytes(b'x')
        os.utime(left, (1e9, 1e9))
        steps.clear()
        self.assertIsNone(store.backup('2026-12-02', stop=lambda: len(steps) > 1 or steps.append(1)))
        self.assertEqual([path.name for path in store.backup_folder.iterdir()], [made.name])

    def test_a_catalog_that_was_cut_to_nothing_gets_its_edits_back(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        copy = store.backup('2026-12-01')
        self.file.write_bytes(b'')
        store = EditStore(self.file)
        self.assertEqual((self.values(store), store.refilled), ({'000.jpg': .5}, (copy, 1)))

    def test_without_a_copy_the_repair_is_what_it_was(self):
        store = EditStore(self.file)
        store.save_many([self.record(0, .5)])
        self.file.write_bytes(b'junk' * 3000)
        store = EditStore(self.file)
        self.assertEqual((self.values(store), store.recovered[1], store.refilled), ({}, 0, None))


class Window(unittest.TestCase):
    def wait(self, predicate, message, seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def open(self):
        from PySide6.QtCore import QSettings
        import tone_relay.desktop as desktop
        window = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=str(self.folder))
        window._alert = lambda title, text: self.alerts.append((title, i18n.tr(text)))
        window.show()
        return window

    def close(self, window):
        window.warm_timer.stop()
        window._save_catalog()
        self.wait(lambda: not window.pending_saves and not window.jobs and not window.thumbnail_running, 'jobs')
        window.close()
        self.wait(lambda: not window.isVisible(), 'close')
        window.deleteLater()

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.alerts = []
        self.photo = self.folder / 'a.jpg'
        self.photo.write_bytes(b'x' * 40)

    def test_the_window_makes_the_days_copy_and_says_what_a_repair_took_from_it(self):
        store = EditStore(self.folder / 'photo-edits.sqlite3')
        store.save_many([(self.photo, file_signature(self.photo), 1, EditSettings(grade=Color(exposure=.5)))])
        window = self.open()
        window._backup_catalog()
        self.wait(lambda: window.catalog.backups() and not window.jobs, 'the copy')
        copy, = window.catalog.backups()
        self.close(window)
        (self.folder / 'photo-edits.sqlite3').write_bytes(b'junk' * 3000)
        window = self.open()
        window.catalog.read_many([self.photo])
        window._tell_catalog()
        self.close(window)
        (title, text), = self.alerts
        self.assertEqual(title, '照片設定資料庫已修復')
        self.assertIn(f'從 {copy.stem[-10:]} 的備份補回 1 張', text)
        self.assertIn('.damaged-', text)

    def test_the_sentence_has_its_languages(self):
        text = '資料庫檔案損壞，已重新建立並取回 3 張照片的設定，另外從 2026-12-25 的備份補回 7 張。損壞的檔案保留為「a.sqlite3」。'
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            said = i18n.tr(text)
            self.assertNotEqual(said, text)
            self.assertTrue(all(part in said for part in ('3', '7', '2026-12-25', 'a.sqlite3')), said)


if __name__ == '__main__':
    unittest.main()
