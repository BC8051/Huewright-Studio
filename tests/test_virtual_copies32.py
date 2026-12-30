"""3.2 (4-2): virtual copies: several versions of one photo, each with its own edits, rating, flag and label.

The acceptance of the owner's list: deleting a copy does not touch the photo; after a rename and after the folder has moved the
copies are there; the daily copy of the catalog has them. And the one thing that must never happen: that something of a
copy ends up in the record, the settings file or the exported file of its photo."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path, PureWindowsPath
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QThreadPool, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tone_relay import photo_copies, photo_grid, sidecar  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, _key, file_signature  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.photo_copies import file_of, number_of, path_of  # noqa: E402

STAMP = 1_700_000_000 * 10**9


def photo(path, seed=3, size=(120, 160), stamp=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    pixels = np.random.default_rng(seed).integers(60, 150, (*size, 3), np.uint8)
    Image.fromarray(pixels).save(path, **({'quality': 90} if path.suffix == '.jpg' else {}))
    if stamp is not None:
        os.utime(path, ns=(stamp, stamp))
    return path


def exposure(value):
    plain = EditSettings()
    return replace(plain, grade=replace(plain.grade, exposure=value))


class Paths(unittest.TestCase):
    def test_a_copy_has_the_name_of_its_photo_and_a_place_that_cannot_be(self):
        file = Path('/photos/夏/DSCF0001.RAF')
        self.assertEqual((number_of(file), file_of(file), path_of(file, 0)), (0, file, file))
        for number in (1, 2, 37):
            copy = path_of(file, number)
            self.assertEqual((number_of(copy), file_of(copy)), (number, file))
            self.assertEqual((copy.name, copy.suffix, copy.stem), (file.name, file.suffix, file.stem))
            self.assertNotEqual(copy, file)
        self.assertEqual(len({path_of(file, number) for number in range(5)}), 5)

    def test_what_only_looks_like_one(self):
        for name in ('/p/<copy 1>/a.jpg', '/p/a.jpg/<copy 0>/a.jpg', '/p/a.jpg/<copy x>/a.jpg', '/p/b.jpg/<copy 1>/a.jpg',
                     '/p/<copy 1>.jpg', '/p/a.jpg/<copy 1> /a.jpg', '<copy 1>'):
            self.assertEqual((number_of(Path(name)), file_of(Path(name))), (0, Path(name)), name)

    def test_windows_writes_it_the_same_way(self):
        file = PureWindowsPath('C:/photos/A.RAF')
        copy = file / '<copy 3>' / file.name
        self.assertEqual((copy.name, copy.suffix, copy.parent.parent, copy.parts[-2]), ('A.RAF', '.RAF', file, '<copy 3>'))

    def test_whoever_takes_it_for_a_photo_gets_an_error_and_changes_nothing(self):
        with TemporaryDirectory() as folder:
            file = photo(Path(folder) / 'a.jpg')
            before, copy = file.read_bytes(), path_of(file, 1)
            for attempt in (lambda: open(copy, 'rb'), lambda: open(copy, 'wb'), copy.stat, copy.unlink,
                            lambda: copy.with_suffix('.xmp').write_text('x'), lambda: copy.with_name('a.jpg.xmp').write_text('x'),
                            lambda: copy.parent.mkdir(parents=True), lambda: copy.rename(file.with_name('b.jpg')),
                            lambda: shutil.copy(copy, file.with_name('b.jpg')), lambda: os.replace(copy, file.with_name('b.jpg'))):
                with self.assertRaises(OSError):
                    attempt()
            self.assertEqual((os.listdir(folder), file.read_bytes()), (['a.jpg'], before))


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')

    def save(self, path, value=None, mark=None, store=None):
        signature = file_signature(path)
        (store or self.store).save_many([(path, signature, time_ns(), exposure(value))] if value is not None else [],
                                        marks=[(path, signature, time_ns(), mark)] if mark else [])

    def of(self, file, store=None):
        """{number: (exposure, mark)} of the copies the catalog has of a photo, read as a new session does."""
        store = store or EditStore(self.store.location)
        store.read_many([file])
        return {copy.number: (round(copy.state.grade.exposure, 2), copy.mark) for copy in store.copies.get(file, ())}

    def tables(self):
        with closing(sqlite3.connect(self.store.location)) as db:
            return {name: db.execute(f'SELECT * FROM {name}').fetchall()
                    for name in ('edits', 'photo_marks', 'photo_flags', 'photo_copies', 'deleted_photos')}

    def test_a_copy_is_in_its_own_table_and_nowhere_else(self):
        a = photo(self.root / 'a.jpg')
        self.save(a, .1, CatalogMark(1, 'photo', 0))
        before = self.tables()
        self.save(path_of(a, 1), .5, CatalogMark(5, 'copy', 1))
        self.save(path_of(a, 2), -.5)
        after = self.tables()
        for name in ('edits', 'photo_marks', 'photo_flags', 'deleted_photos'):
            self.assertEqual(after[name], before[name], name)
        self.assertEqual([row[:2] for row in after['photo_copies']], [(str(a), 1), (str(a), 2)])
        self.assertEqual(self.of(a), {1: (.5, CatalogMark(5, 'copy', 1)), 2: (-.5, CatalogMark())})
        self.assertEqual(round(EditStore(self.store.location).read_many([a])[a].grade.exposure, 2), .1)

    def test_the_tables_of_the_photos_refuse_a_copy(self):
        a = photo(self.root / 'a.jpg')
        self.save(a, .1)
        with self.assertRaises(ValueError):
            self.store.set_deleted([path_of(a, 1)], time_ns())
        with closing(sqlite3.connect(self.store.location)) as db, self.assertRaises(ValueError):
            EditStore._save_many(db, [(_key(path_of(a, 1)), 1, 1, 1, b'')], [], ())
        with self.assertRaises(ValueError):
            sidecar.write(sidecar.Record(path_of(a, 1), exposure(.5)), sidecar.Ledger(self.root / 'l.sqlite3'))
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ['a.jpg', 'data', 'l.sqlite3'] if (
            self.root / 'l.sqlite3').exists() else ['a.jpg', 'data'])

    def test_a_late_save_does_not_replace_a_newer_one_and_a_deleted_copy_is_away(self):
        a = photo(self.root / 'a.jpg')
        copy, now = path_of(a, 1), file_signature(a)
        self.store.save_many([(copy, now, 200, exposure(.2))], marks=[(copy, now, 200, CatalogMark(2))])
        self.store.save_many([(copy, now, 100, exposure(.1))], marks=[(copy, now, 100, CatalogMark(1))])
        self.assertEqual(self.of(a), {1: (.2, CatalogMark(2))})
        self.store.gone_copies.add(_key(copy))
        self.store.save_many([(copy, now, 300, exposure(.2))])
        store = EditStore(self.store.location)
        self.assertEqual(self.of(a, store), {})
        self.assertEqual(store.last_copy[a], 1)                     # (its number is not given to another one)
        self.store.gone_copies.clear()
        self.store.save_many([(copy, now, 400, exposure(.2))])
        self.assertEqual(self.of(a), {1: (.2, CatalogMark(2))})

    def find(self, *paths):
        store = EditStore(self.store.location)
        stored = store.read_many(paths)
        have = {path for path in paths if path in stored or store.copies.get(path)}
        return store.find_moved({path: file_signature(path) for path in paths if path not in have},
                                back={path: file_signature(path) for path in have})

    def brought(self, record):
        return {copy.number: (round(copy.state.grade.exposure, 2), copy.mark) for copy in record.copies}

    def test_a_rename_and_another_folder_bring_the_copies_also_of_an_unedited_photo(self):
        for edited in (True, False):
            with self.subTest(edited=edited):
                a = photo(self.root / f'x{edited}' / 'a.jpg', 1 + edited)
                if edited:
                    self.save(a, .1)
                self.save(path_of(a, 1), .5, CatalogMark(4))
                self.save(path_of(a, 3), .7)
                for target in (a.with_name('b.jpg'), self.root / f'y{edited}' / 'a.jpg'):
                    target.parent.mkdir(exist_ok=True)
                    shutil.move(a, target)
                    found, unsure = self.find(target)
                    self.assertEqual((found[target].old, unsure), (str(a), 0))
                    self.assertEqual(self.brought(found[target]), {1: (.5, CatalogMark(4)), 3: (.7, CatalogMark())})
                    shutil.move(target, a)
                self.assertEqual(self.find(a), ({}, 0))

    def test_names_exchanged_take_the_copies_along(self):
        a, b = (photo(self.root / f'{name}.tif', seed, stamp=STAMP) for seed, name in enumerate('ab'))
        self.save(a, .1)
        self.save(path_of(a, 1), .11)
        self.save(path_of(b, 1), .21)                               # (b itself was never edited)
        self.save(path_of(b, 2), .22)
        for path in (a, b):
            self.store.make_prints({path: file_signature(path)})
        a.rename(self.root / 'c')
        b.rename(a)
        (self.root / 'c').rename(b)
        found, unsure = self.find(a, b)
        self.assertEqual((set(found), unsure), ({a, b}, 0))
        self.assertEqual((self.brought(found[a]), found[a].state is None), ({1: (.21, CatalogMark()), 2: (.22, CatalogMark())}, True))
        self.assertEqual((self.brought(found[b]), round(found[b].state.grade.exposure, 2)), ({1: (.11, CatalogMark())}, .1))
        # one of them alone gets its own; what gives way is kept for the other, with its copies
        store = EditStore(self.store.location)
        store.bind({a: found[a].own})
        records = [(a, EditSettings()), *((path_of(a, copy.number), copy.state) for copy in found[a].copies)]
        store.save_many([(path, file_signature(path), time_ns(), state) for path, state in records])
        self.assertEqual(self.of(a), {1: (.21, CatalogMark()), 2: (.22, CatalogMark())})
        found, unsure = self.find(b)
        self.assertEqual((self.brought(found[b]), unsure), ({1: (.11, CatalogMark())}, 0))
        self.assertEqual(round(found[b].state.grade.exposure, 2), .1)

    def by_an_earlier_version(self, path, value, former=None):
        """What 3.1.0 stores for a photo: a record, and which path it was brought over from. Nothing about copies."""
        with closing(sqlite3.connect(self.store.location)) as db, db:
            from tone_relay.edit_state import encode_state
            db.execute('INSERT OR REPLACE INTO edits VALUES (?, ?, ?, ?, ?)',
                       (str(path), *file_signature(path), time_ns(), encode_state(exposure(value))))
            if former is not None:
                db.execute('INSERT OR REPLACE INTO moved_photos VALUES (?, ?)', (str(former), str(path)))

    def test_an_earlier_version_was_the_first_to_open_the_renamed_photo(self):
        """It brought the edits over, or read them from the settings file that came along, and knows of no copies. They were left
        under the former name, and the photo has a record now: nobody looked for them any more."""
        for noted in (True, False):
            with self.subTest(noted=noted):
                a = photo(self.root / f'{noted}' / 'a.jpg', 20 + noted)
                self.save(a, .1)
                self.save(path_of(a, 1), .5, CatalogMark(4))
                b = a.rename(a.with_name('b.jpg'))
                self.by_an_earlier_version(b, .3, a if noted else None)
                found, unsure = self.find(b)
                self.assertEqual((self.brought(found[b]), unsure), ({1: (.5, CatalogMark(4))}, 0))
                self.assertEqual((found[b].state, found[b].mark), (None, None))     # (its own edits stay)
                self.store.note_moved({str(a): b})
                self.save(path_of(b, 1), .5, CatalogMark(4))
                self.assertEqual(self.find(b), ({}, 0))                 # once
                c = b.rename(a.with_name('c.jpg'))                      # and again: of the two former places the last one
                self.by_an_earlier_version(c, .3, b)
                self.assertEqual(self.brought(self.find(c)[0][c]), {1: (.5, CatalogMark(4))})

    def test_copies_the_user_has_deleted_are_not_offered_again(self):
        a = photo(self.root / 'a.jpg')
        self.save(a, .1)
        self.save(path_of(a, 1), .5)
        b = a.rename(self.root / 'b.jpg')
        self.by_an_earlier_version(b, .3, a)
        self.store.gone_copies.add(_key(path_of(b, 1)))
        self.save(path_of(b, 1), .5)                                # (brought over, and deleted there)
        self.assertEqual(self.find(b), ({}, 0))

    def test_copies_left_by_a_burst_go_by_the_content_or_not_at_all(self):
        """20 of one size and time, renamed and opened by an earlier version first."""
        paths = [photo(self.root / f'{index:02d}.tif', index, stamp=STAMP) for index in range(20)]
        for index, path in enumerate(paths):
            self.save(path, .1)
            self.save(path_of(path, 1), index / 100 + .01)
            if index != 7:
                self.store.make_prints({path: file_signature(path)})
        content = {path.read_bytes(): index for index, path in enumerate(paths)}
        new = [path.rename(self.root / f'n{(index * 7) % 20:02d}.tif') for index, path in enumerate(paths)]
        for path in new:
            self.by_an_earlier_version(path, .3)
        found, unsure = self.find(*new)
        self.assertEqual((len(found), unsure), (19, 0))             # (the one without a fingerprint: nobody's)
        for path, record in found.items():
            self.assertEqual(self.brought(record)[1][0], round(content[path.read_bytes()] / 100 + .01, 2))

    def test_a_photo_that_another_program_has_changed(self):
        a = photo(self.root / 'a.jpg')
        self.save(a, .1)
        self.save(path_of(a, 1), .5, CatalogMark(4))
        photo(a, 9)
        store = EditStore(self.store.location)
        self.assertEqual(store.read_many([a]), {})
        self.assertEqual([(copy.number, copy.state.grade.exposure, copy.mark) for copy in store.copies[a]], [(1, 0., CatalogMark())])
        self.assertEqual(store.changed, {str(a), str(path_of(a, 1))})
        both = [a, path_of(a, 1)]
        self.assertEqual({path: round(state.grade.exposure, 2) for path, state in store.read_changed(both).items()},
                         {a: .1, path_of(a, 1): .5})
        self.assertEqual(store.read_changed_marks(both), {path_of(a, 1): CatalogMark(4)})
        self.save(path_of(a, 1), .9, store=store)                   # edited anew: the former settings are kept
        self.assertEqual(self.of(a)[1][0], .9)
        with closing(sqlite3.connect(self.store.location)) as db:
            self.assertEqual(db.execute('SELECT path FROM unread_edits').fetchall(), [(str(path_of(a, 1)),)])

    def test_the_daily_copy_and_the_repair_have_them(self):
        a = photo(self.root / 'a.jpg')
        self.save(path_of(a, 1), .5, CatalogMark(4))                # (nothing else is in the catalog)
        made = self.store.backup('2026-12-01')
        self.assertIsNotNone(made)
        self.assertEqual(self.of(a, EditStore(made)), {1: (.5, CatalogMark(4))})
        self.store.location.write_bytes(b'junk' * 3000)
        self.assertEqual(self.of(a), {1: (.5, CatalogMark(4))})

    def test_one_nobody_can_read_does_not_close_the_folder(self):
        a = photo(self.root / 'a.jpg')
        self.save(a, .1)
        self.save(path_of(a, 1), .5)
        self.save(path_of(a, 2), .6)
        with closing(sqlite3.connect(self.store.location)) as db, db:
            db.execute("UPDATE photo_copies SET state = x'00ff' WHERE number = 1")
        store = EditStore(self.store.location)
        self.assertIn(a, store.read_many([a]))
        self.assertEqual([copy.number for copy in store.copies[a]], [1, 2])
        self.assertEqual(store.unread, {str(path_of(a, 1))})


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
        self.asked, self.told, self.moved, self.changed = [], [], [], []
        self.answer = True
        cls = desktop.MainWindow
        self.enterContext(patch.object(cls, '_alert', lambda w, title, error: self.fail(f'{title}: {error}')))
        self.enterContext(patch.object(cls, '_ask_copies', lambda w, count: (self.asked.append(count), self.answer)[1]))
        self.enterContext(patch.object(cls, '_tell_copies', lambda w: self.told.append(True)))
        self.enterContext(patch.object(cls, '_ask_moved', lambda w, found, doubt: (self.moved.append(found), True)[1]))
        self.enterContext(patch.object(cls, '_ask_changed', lambda w, text: (self.changed.append(text), True)[1]))
        self.enterContext(patch.object(cls, '_ask_gone', lambda w, count: self.fail('asked about files that are gone')))
        for index, name in enumerate(('a.jpg', 'b.jpg', 'c.jpg')):
            photo(self.photos / name, index, stamp=STAMP + index * 10**9)
        self.a, self.b, self.c = (self.photos / name for name in ('a.jpg', 'b.jpg', 'c.jpg'))
        self.bytes = {path: path.read_bytes() for path in (self.a, self.b, self.c)}

    def tearDown(self):
        for path, content in self.bytes.items():                    # whatever was done: no photo was written to
            if path.exists():
                self.assertEqual(path.read_bytes(), content)

    def wait(self, predicate, message, seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self, w):
        quiet = lambda: not (w.jobs or w.preview_running or w.pending_saves or w.pending_marks or w.sidecar_waiting    # noqa: E731
                             or w.sidecar_busy or w.save_timer.isActive() or w.preview_timer.isActive() or w.loading)
        self.wait(quiet, 'settled')
        end = monotonic() + .15
        while monotonic() < end:
            self.app.processEvents()
        self.wait(quiet, 'settled')

    def window(self, folder=None):
        w = self.desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=str(self.folder / 'data'))
        w.background_looks = False
        self.addCleanup(self.let_go, w)
        w.show()
        w.browse_folder(folder or self.photos)
        self.wait(lambda: w.photos and w.folder == (folder or self.photos), 'folder')
        self.settled(w)
        return w

    def let_go(self, w):
        """(A hidden window keeps its 33 MB, and a hundred tests have the machine out of memory.)"""
        self.close(w)
        # (A worker that has just said its result still needs the interpreter for a moment. The window's destructor waits for it and does
        # not give the interpreter away: they would wait for each other for ever.)
        for pool in w.findChildren(QThreadPool):
            self.wait(lambda: pool.waitForDone(50), 'workers')
        w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def close(self, w):
        if w.isVisible():
            w.close()
            self.wait(lambda: not w.isVisible(), 'closed')

    def select(self, w, *shots):
        w.list.clearSelection()
        w.list.setCurrentItem(shots[0].entry)
        for shot in shots:
            shot.entry.setSelected(True)
        self.settled(w)

    def edit(self, w, shot, value, rating=None):
        w._set_gallery(False)
        self.select(w, shot)
        self.wait(lambda: w.current is shot and shot.photo is not None, 'the photo')
        self.assertTrue(w._change_photo('曝光度', grade=replace(shot.grade, exposure=value)))
        if rating is not None:
            w._set_photo_mark(rating=rating)
        self.settled(w)

    def copy(self, w, shot):
        self.select(w, shot)
        w._make_copies()
        self.settled(w)
        return w.current

    def shown(self, w):
        return [(file_of(shot.path).name, number_of(shot.path), round(shot.grade.exposure, 2), shot.catalog_mark.rating)
                for shot in w.photos]

    def stored(self):
        """What catalog and settings files have of the photos themselves."""
        with closing(sqlite3.connect(self.folder / 'data' / 'photo-edits.sqlite3')) as db:
            tables = [db.execute(f'SELECT * FROM {name} ORDER BY path').fetchall() for name in ('edits', 'photo_marks', 'photo_flags')]
        return tables, {file.name: file.read_bytes() for file in sorted(self.photos.iterdir())}

    def test_a_copy_has_its_own_edits_and_marks_and_its_photo_keeps_its_own(self):
        w = self.window()
        a = w.photo_index[self.a]
        self.edit(w, a, .3, rating=2)
        before = self.stored()
        self.assertIn('a.jpg.xmp', before[1])
        copy = self.copy(w, a)
        self.assertEqual(self.shown(w), [('a.jpg', 0, .3, 2), ('a.jpg', 1, .3, 2), ('b.jpg', 0, 0., 0), ('c.jpg', 0, 0., 0)])
        self.assertEqual((copy.path, w._selected_photos(), self.told), (path_of(self.a, 1), [copy], [True]))
        self.assertIsNotNone(copy.photo)                            # (it is not developed again to be shown)
        self.assertEqual(copy.entry.text(), '★2 a.jpg · 副本 1')
        self.assertEqual((copy.entry.data(photo_grid.COPY_ROLE), a.entry.data(photo_grid.COPY_ROLE)), (1, None))
        self.edit(w, copy, -.4, rating=5)
        w._set_photo_mark(flag=1)
        w._set_photo_mark(tag='第二版')
        self.settled(w)
        again = self.copy(w, copy)                                  # a copy of the copy: of the same photo, with its settings
        self.assertEqual((number_of(again.path), again.grade.exposure, again.catalog_mark), (2, -.4, CatalogMark(5, '第二版', 1)))
        self.edit(w, again, .8, rating=0)
        expected = [('a.jpg', 0, .3, 2), ('a.jpg', 1, -.4, 5), ('a.jpg', 2, .8, 0), ('b.jpg', 0, 0., 0), ('c.jpg', 0, 0., 0)]
        self.assertEqual(self.shown(w), expected)
        self.assertEqual(self.stored(), before)                     # record, rating and .xmp of the photo: to the byte
        self.assertEqual(self.told, [True])                         # (said once)
        self.close(w)
        w = self.window()
        self.assertEqual(self.shown(w), expected)
        self.assertEqual(w.photo_index[path_of(self.a, 1)].catalog_mark, CatalogMark(5, '第二版', 1))
        self.assertTrue(w.photo_index[path_of(self.a, 2)].edited)
        self.assertEqual(self.stored(), before)

    def test_the_photo_is_edited_beside_its_copies(self):
        w = self.window()
        a = w.photo_index[self.a]
        copy = self.copy(w, a)
        self.edit(w, copy, .5)
        self.edit(w, a, -.7, rating=3)
        self.assertEqual(self.shown(w)[:2], [('a.jpg', 0, -.7, 3), ('a.jpg', 1, .5, 0)])
        contents = sidecar.find(self.a).contents
        self.assertEqual((round(contents.state.grade.exposure, 2), contents.rating), (-.7, 3))

    def test_deleted_brought_back_and_deleted_again(self):
        w = self.window()
        a = w.photo_index[self.a]
        self.edit(w, a, .3)
        one, two = self.copy(w, a), None
        self.edit(w, one, .5, rating=4)
        two = self.copy(w, a)
        self.edit(w, two, .6)
        before = self.stored()
        self.select(w, one)
        self.answer = False
        QTest.keyClick(w, Qt.Key.Key_Delete)
        self.assertEqual((self.asked, len(w.photos)), ([1], 5))
        self.answer = True
        QTest.keyClick(w, Qt.Key.Key_Delete)
        self.settled(w)
        self.assertEqual(self.shown(w)[:3], [('a.jpg', 0, .3, 0), ('a.jpg', 2, .6, 0), ('b.jpg', 0, 0., 0)])
        self.assertIs(w.current, a)
        self.assertEqual(self.stored(), before)
        self.close(w)
        w = self.window()
        self.assertEqual([row[:2] for row in self.shown(w)], [('a.jpg', 0), ('a.jpg', 2), ('b.jpg', 0), ('c.jpg', 0)])
        third = self.copy(w, w.photo_index[self.a])                 # (a number is not given twice)
        self.assertEqual(number_of(third.path), 3)
        self.select(w, w.photo_index[path_of(self.a, 2)], third)
        w._delete_copies(w._selected_apart()[1])
        self.settled(w)
        self.assertEqual(len(w.photos), 3)
        w._undo()
        self.settled(w)
        self.assertEqual([row[1] for row in self.shown(w)], [0, 2, 3, 0, 0])
        w._undo()                                                   # and the making of the third
        self.assertEqual([row[1] for row in self.shown(w)], [0, 2, 0, 0])
        w._redo()
        w._redo()
        self.settled(w)
        self.assertEqual([row[1] for row in self.shown(w)], [0, 0, 0])
        w._undo()
        self.settled(w)
        self.close(w)
        self.assertEqual([row[:3] for row in self.shown(self.window())],
                         [('a.jpg', 0, .3), ('a.jpg', 2, .6), ('a.jpg', 3, .3), ('b.jpg', 0, 0.), ('c.jpg', 0, 0.)])
        self.assertEqual(self.stored(), before)

    def test_a_deleted_photo_takes_its_copies_along_and_brings_them_back(self):
        w = self.window()
        w.settings.setValue('delete/confirm', False)
        self.edit(w, self.copy(w, w.photo_index[self.a]), .5)
        b_copy = self.copy(w, w.photo_index[self.b])
        self.select(w, w.photo_index[self.a], b_copy)               # a photo, and a copy of another one
        w._delete_photos()
        self.settled(w)
        self.assertEqual([row[:2] for row in self.shown(w)], [('b.jpg', 0), ('c.jpg', 0)])
        self.assertEqual(w.catalog.deleted().keys(), {self.a})
        self.copy(w, w.photo_index[self.c])                         # (the list is put together again)
        self.assertEqual([row[:2] for row in self.shown(w)], [('b.jpg', 0), ('c.jpg', 0), ('c.jpg', 1)])
        self.close(w)
        w = self.window()
        self.assertEqual([row[:2] for row in self.shown(w)], [('b.jpg', 0), ('c.jpg', 0), ('c.jpg', 1)])
        w._restore_deleted([self.a])
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 5, 'the photo and its copy')
        self.assertEqual(self.shown(w)[:3], [('a.jpg', 0, 0., 0), ('a.jpg', 1, .5, 0), ('b.jpg', 0, 0., 0)])

    def test_taken_from_the_list(self):
        w = self.window()
        copy = self.copy(w, w.photo_index[self.a])
        self.select(w, copy)
        w._remove_selected()
        self.assertEqual([row[1] for row in self.shown(w)], [0, 0, 0])
        self.select(w, w.photo_index[self.b])
        self.copy(w, w.current)
        self.assertEqual([row[:2] for row in self.shown(w)], [('a.jpg', 0), ('b.jpg', 0), ('b.jpg', 1), ('c.jpg', 0)])
        self.select(w, w.photo_index[self.b])
        w._remove_selected()                                        # (the photo: with its copy)
        self.assertEqual([row[:2] for row in self.shown(w)], [('a.jpg', 0), ('c.jpg', 0)])
        w.browse_folder(self.photos)                                # as long as the program runs
        self.settled(w)
        self.assertEqual([row[:2] for row in self.shown(w)], [('a.jpg', 0), ('c.jpg', 0)])

    def test_photos_that_were_added_one_by_one(self):
        w = self.window()
        w.add_files([str(self.b), str(self.a)])
        self.wait(lambda: w.folder is None and len(w.photos) == 2, 'added')
        copy = self.copy(w, w.photo_index[self.a])
        self.assertEqual([row[:2] for row in self.shown(w)], [('b.jpg', 0), ('a.jpg', 0), ('a.jpg', 1)])
        w.add_files([str(self.c)])
        self.wait(lambda: len(w.photos) == 4, 'one more')
        self.assertEqual([row[:2] for row in self.shown(w)], [('b.jpg', 0), ('a.jpg', 0), ('a.jpg', 1), ('c.jpg', 0)])
        self.assertIs(w.photo_index[copy.path], copy)

    def test_copied_settings_filters_and_a_reset(self):
        w = self.window()
        a = w.photo_index[self.a]
        self.edit(w, a, .3, rating=2)
        copy = self.copy(w, a)
        self.edit(w, copy, .9, rating=5)
        w._copy_photo_settings()
        self.select(w, w.photo_index[self.b], a)
        w._paste_photo_settings()
        self.settled(w)
        self.assertEqual([row[2] for row in self.shown(w)], [.9, .9, .9, 0.])
        self.select(w, copy)
        w._reset_selected_photos()
        self.settled(w)
        self.assertEqual([row[2] for row in self.shown(w)], [.9, 0., .9, 0.])
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(5))
        self.assertEqual(w.photos, [copy])
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(0))
        w.edit_filter.setCurrentIndex(w.edit_filter.findData(False))
        self.assertEqual([row[:2] for row in self.shown(w)], [('a.jpg', 1), ('c.jpg', 0)])
        w.edit_filter.setCurrentIndex(w.edit_filter.findData(None))
        self.select(w, copy)
        w._set_photo_mark(flag=-1)
        w.flag_filter.setCurrentIndex(w.flag_filter.findData(-1))
        self.assertEqual(w.photos, [copy])

    def test_in_another_order_a_copy_stays_behind_its_photo(self):
        """The list can be ordered (photo_filter.py): the versions of one file follow each other in it."""
        w = self.window()
        self.edit(w, w.photo_index[self.a], .1, rating=1)
        self.edit(w, w.photo_index[self.c], .3, rating=5)
        self.edit(w, self.copy(w, w.photo_index[self.a]), .2, rating=4)
        for order, names in (('rating', ['c.jpg', 'a.jpg', 'a.jpg', 'b.jpg']), ('name', ['a.jpg', 'a.jpg', 'b.jpg', 'c.jpg']),
                             ('taken', ['a.jpg', 'a.jpg', 'b.jpg', 'c.jpg'])):
            w._sort_chosen(order)
            self.settled(w)
            self.assertEqual([row[0] for row in self.shown(w)], names, order)
            self.assertEqual([row[1] for row in self.shown(w) if row[0] == 'a.jpg'], [0, 1])
        w._sort_chosen('rating')
        self.settled(w)
        made = self.copy(w, w.photo_index[self.c])                  # made while the list is ordered
        self.assertEqual([row[:2] for row in self.shown(w)], [('c.jpg', 0), ('c.jpg', 1), ('a.jpg', 0), ('a.jpg', 1), ('b.jpg', 0)])
        self.assertIs(w.current, made)
        for _ in range(9):
            self.copy(w, w.photo_index[self.c])
        w._sort_chosen('')                                          # as the folder is by itself: 10 after 9, not after 1
        self.settled(w)
        self.assertEqual([row[:2] for row in self.shown(w)],
                         [('a.jpg', 0), ('a.jpg', 1), ('b.jpg', 0), *(('c.jpg', number) for number in range(11))])
        w.add_files([str(self.c), str(self.a)])
        self.wait(lambda: w.folder is None, 'added one by one')
        w._sort_chosen('rating')
        w._sort_chosen('')
        self.settled(w)
        self.assertEqual([row[:2] for row in self.shown(w)],
                         [*(('c.jpg', number) for number in range(11)), ('a.jpg', 0), ('a.jpg', 1)])

    def test_each_is_exported_into_its_own_file(self):
        out = self.folder / 'out'
        out.mkdir()
        w = self.window()
        a = w.photo_index[self.a]
        self.edit(w, a, -.9)
        copy = self.copy(w, a)
        self.edit(w, copy, .9)
        with patch.object(QMessageBox, 'exec', lambda box: 0), patch('tone_relay.desktop.exec_localized', lambda box, *_: 0):
            w._run_batch(w.photos, None, out, '', Formats(jpeg=True, plain_names=True))
            self.wait(lambda: w.batch_job is None, 'exported')
            self.assertEqual(sorted(path.name for path in out.iterdir()), ['a.jpg', 'a_02.jpg', 'b.jpg', 'c.jpg'])
            light = {path.name: np.asarray(Image.open(path)).mean() for path in out.iterdir()}
            self.assertLess(light['a.jpg'] + 20, light['b.jpg'])
            self.assertGreater(light['a_02.jpg'], light['b.jpg'] + 20)
            # a copy alone, into the folder that has the photo's file already: the name is free, or it is not written
            before = {path.name: path.read_bytes() for path in out.iterdir()}
            w.settings.setValue('output_folder', str(out))
            w.settings.setValue('export/done', True)
            self.select(w, copy)
            self.wait(lambda: copy.photo is not None, 'the copy')
            w._export_previous()
            self.wait(lambda: w.export_job is None and len(list(out.iterdir())) == 5, 'exported alone')
        self.assertEqual({name: (out / name).read_bytes() for name in before}, before)
        self.settled(w)
        self.assertEqual({row[:3] for row in self.shown(w)}, {('a.jpg', 0, -.9), ('a.jpg', 1, .9), ('b.jpg', 0, 0.), ('c.jpg', 0, 0.)})

    def test_the_batch_that_matches_gives_each_its_own(self):
        w = self.window()
        w.reference_loading = False
        copy = self.copy(w, w.photo_index[self.a])
        self.edit(w, copy, .4)
        w._load_reference(self.c)
        self.wait(lambda: w.reference is not None and not w.reference_loading, 'the reference')
        self.settled(w)
        a = w.photo_index[self.a]
        self.select(w, a, copy, w.photo_index[self.b])
        with patch('tone_relay.desktop.exec_localized', lambda box, *_: 0):
            w._match_batch()
            self.wait(lambda: w.batch_job is None, 'matched')
        self.settled(w)
        self.assertEqual([shot.match is not None for shot in w.photos], [True, True, True, False])
        self.assertIsNot(a.match, copy.match)
        self.assertEqual([round(shot.grade.exposure, 2) for shot in w.photos], [0., .4, 0., 0.])

    def test_the_thumbnail_shows_the_copy(self):
        w = self.window()
        w._set_gallery(True)
        a = w.photo_index[self.a]
        copy = self.copy(w, a)
        for shot, value in ((a, -1.), (copy, 1.5)):
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=value))])
        w.background_looks = True
        w.look_wait = 1
        self.wait(lambda: all(shot.thumb_look and shot.thumb_stamp == shot.edit_stamp for shot in (a, copy)), 'drawn')
        light = lambda shot: np.asarray(shot.entry.icon().pixmap(168, 168).toImage().convertToFormat(    # noqa: E731
            __import__('PySide6.QtGui', fromlist=['QImage']).QImage.Format.Format_Grayscale8).constBits()).mean()
        self.assertGreater(light(copy), light(a) + 40)
        self.settled(w)
        self.close(w)
        w = self.window()                                           # kept on disk, each for itself
        a, copy = w.photo_index[self.a], w.photo_index[path_of(self.a, 1)]
        w._set_gallery(True)
        self.wait(lambda: not copy.entry.icon().isNull() and not a.entry.icon().isNull(), 'thumbnails')
        self.assertEqual((a.thumb_look, copy.thumb_look), (True, True))
        self.assertGreater(light(copy), light(a) + 40)

    def test_the_eyes_are_looked_for_in_the_file(self):
        w = self.window()
        copy = self.copy(w, w.photo_index[self.a])
        with patch('tone_relay.eye_view.eyes.find', lambda path, **_: self.assertEqual(path, self.a)):
            record, _ = w.eyes._look(copy.path, 0, None, False, None, None, False, lambda: False)
        self.assertEqual(record.state, 'bare')

    def test_a_copy_was_taken_as_its_photo_was(self):
        """The line under the histogram (3.1.1) and the information of key I read the file of the photo."""
        exif = Image.Exif()
        exif[271], exif[272] = 'FUJIFILM', 'X-T5'
        exif.get_ifd(0x8769).update({34855: 640, 33437: 2.8, 33434: 1 / 250, 37386: 35.})
        Image.open(self.b).save(self.photos / 'd.jpg', quality=90, exif=exif)
        w = self.window()
        d = w.photo_index[self.photos / 'd.jpg']
        copy = self.copy(w, d)
        self.assertEqual(number_of(copy.path), 1)
        line = lambda: [cell.text() for cell in w.capture_line.cells]       # noqa: E731
        self.wait(lambda: line()[0] == 'ISO 640', 'the numbers of the photo, for its copy')
        self.assertIn('X-T5', w.capture_line.names.text())
        of_copy = line()
        self.select(w, d)
        self.wait(lambda: line() == of_copy, 'the same for the photo')

    def test_renamed_and_moved(self):
        w = self.window()
        self.edit(w, w.photo_index[self.a], .3)
        self.edit(w, self.copy(w, w.photo_index[self.a]), .5, rating=4)
        self.edit(w, self.copy(w, w.photo_index[self.b]), .6)       # (b itself has no edits, and no file beside it)
        self.close(w)
        self.a.rename(self.photos / 'x.jpg')
        self.b.rename(self.photos / 'y.jpg')
        w = self.window()
        expected = [('c.jpg', 0, 0., 0), ('x.jpg', 0, .3, 0), ('x.jpg', 1, .5, 4), ('y.jpg', 0, 0., 0), ('y.jpg', 1, .6, 0)]
        self.assertEqual((self.shown(w), len(self.moved)), (expected, 1))
        w._undo()
        self.assertEqual([row[1] for row in self.shown(w)], [0, 0, 0])
        w._redo()
        self.settled(w)
        self.assertEqual(self.shown(w), expected)
        self.close(w)
        moved = self.folder / 'elsewhere'
        shutil.move(self.photos, moved)                             # with the settings files, which say nothing of copies
        w = self.window(moved)
        self.assertEqual((self.shown(w), len(self.moved)), (expected, 2))
        self.close(w)
        w = self.window(moved)
        self.assertEqual((self.shown(w), len(self.moved)), (expected, 2))
        self.assertEqual(sorted(file.name for file in moved.iterdir()), ['c.jpg', 'x.jpg', 'x.jpg.xmp', 'y.jpg'])

    def test_renamed_and_opened_by_an_earlier_version_first(self):
        w = self.window()
        self.edit(w, w.photo_index[self.a], .3)
        self.edit(w, self.copy(w, w.photo_index[self.a]), .5, rating=4)
        self.close(w)
        for path in (self.a, self.a.with_name('a.jpg.xmp')):
            path.rename(path.with_name(path.name.replace('a.', 'x.')))
        x = self.photos / 'x.jpg'
        from tone_relay.edit_state import encode_state
        with closing(sqlite3.connect(self.folder / 'data' / 'photo-edits.sqlite3')) as db, db:
            db.execute('INSERT INTO edits VALUES (?, ?, ?, ?, ?)', (str(x), *file_signature(x), time_ns(), encode_state(exposure(.3))))
        for _ in range(2):
            w = self.window()
            self.assertEqual([row for row in self.shown(w) if row[0] == 'x.jpg'], [('x.jpg', 0, .3, 0), ('x.jpg', 1, .5, 4)])
            self.assertEqual(len(self.moved), 1)
            self.close(w)

    def test_two_photos_that_change_names_with_their_copies(self):
        for name, seed in (('m.tif', 5), ('n.tif', 6)):
            photo(self.photos / name, seed, stamp=STAMP)
        m, n = self.photos / 'm.tif', self.photos / 'n.tif'
        w = self.window()
        self.edit(w, w.photo_index[m], .1)
        self.edit(w, self.copy(w, w.photo_index[m]), .11)
        self.edit(w, self.copy(w, w.photo_index[n]), .21)
        self.edit(w, self.copy(w, w.photo_index[n]), .22)
        self.wait(lambda: not w.prints_waiting and w.prints_job is None, 'fingerprints')
        self.close(w)
        m.rename(self.photos / 'o')
        n.rename(m)
        (self.photos / 'o').rename(n)
        for _ in range(2):
            w = self.window()
            self.assertEqual([row[:3] for row in self.shown(w) if row[0].endswith('.tif')],
                             [('m.tif', 0, 0.), ('m.tif', 1, .21), ('m.tif', 2, .22), ('n.tif', 0, .1), ('n.tif', 1, .11)])
            self.assertEqual(len(self.moved), 1)
            self.close(w)

    def test_a_photo_that_another_program_has_changed(self):
        w = self.window()
        self.edit(w, w.photo_index[self.a], .3)
        self.edit(w, self.copy(w, w.photo_index[self.a]), .5, rating=4)
        self.close(w)
        photo(self.a, 77)
        self.bytes[self.a] = self.a.read_bytes()
        w = self.window()
        self.settled(w)
        self.assertEqual((len(self.changed), self.shown(w)[:2]), (1, [('a.jpg', 0, .3, 0), ('a.jpg', 1, .5, 4)]))
        self.assertIn('有 2 張照片', self.changed[0])

    def test_nothing_is_written_beside_the_photo_for_a_copy(self):
        w = self.window()
        copy = self.copy(w, w.photo_index[self.a])
        self.edit(w, copy, .5, rating=4)
        w._save_selected_sidecars()
        w._xmp_versions()
        w._set_beside(False)
        w._set_beside(True)                                         # (looks at every photo of the list again)
        self.settled(w)
        self.assertEqual(sorted(file.name for file in self.photos.iterdir()), ['a.jpg', 'b.jpg', 'c.jpg'])
        self.assertIsNone(w._settings_brought(copy.path))

    def test_the_key_the_menus_and_the_languages(self):
        from tone_relay import i18n, shortcuts
        w = self.window()
        self.assertEqual(shortcuts.clashes(w), [])
        self.select(w, w.photo_index[self.a])
        self.assertFalse(w.drop_copy_action.isEnabled())
        QTest.keyClick(w, Qt.Key.Key_M, Qt.KeyboardModifier.ShiftModifier)
        self.settled(w)
        self.assertEqual([row[1] for row in self.shown(w)], [0, 1, 0, 0])
        self.assertTrue(w.drop_copy_action.isEnabled())
        w._set_gallery(False)
        self.wait(lambda: w.current.photo is not None, 'the copy is shown')
        self.settled(w)
        self.assertIn('a.jpg · 副本 1', w.file_status.text())
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        w._select_language('en')
        self.assertEqual(w.current.entry.text(), 'a.jpg · Copy 1')
        self.assertIn('a.jpg · Copy 1', w.file_status.text())
        self.assertEqual(w.drop_copy_action.text(), 'Delete Virtual Copy')
        from tone_relay import virtual_copies
        texts = (virtual_copies.MAKE, virtual_copies.DROP, virtual_copies.ONLY_HERE, '刪除 3 個虛擬副本？', '已刪除 3 個虛擬副本，可復原',
                 '3 個虛擬副本也會帶過來。', '已建立 2 個虛擬副本', '另外選取的 2 個虛擬副本會刪除，可以用復原取回。')
        for text in texts:
            self.assertNotRegex(i18n.tr(text), '[\u3400-\u9fff]')
        i18n.set_language('zh-Hans')
        for text in texts:
            self.assertNotEqual(i18n.tr(text), text)


if __name__ == '__main__':
    unittest.main()
