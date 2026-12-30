"""3.2 (4-5): named snapshots of a photo's edits, kept in the catalog, there after the program was closed.

They follow the photo wherever its edits go (a rename, another folder, names exchanged between two frames of a burst), also when it
has nothing else; each version of a photo has its own; an earlier program leaves them alone; and nobody deletes one but the user."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from test_steps32 import STAMP, Window as StepsWindow  # noqa: E402
from tone_relay import photo_prints, snapshots  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, file_signature  # noqa: E402
from tone_relay.photo_copies import path_of  # noqa: E402


def photo(path, seed=3, stamp=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.random.default_rng(seed).integers(60, 150, (48, 64, 3), np.uint8)).save(path)
    if stamp is not None:
        os.utime(path, ns=(stamp, stamp))
    return path


def exposure(value):
    plain = EditSettings()
    return replace(plain, grade=replace(plain.grade, exposure=value))


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')

    def add(self, path, name, value, store=None):
        return (store or self.store).add_snapshot(path, file_signature(path), name, exposure(value))

    def save(self, path, value, store=None):
        (store or self.store).save_many([(path, file_signature(path), time_ns(), exposure(value))])

    def of(self, path, store=None):
        """[(name, exposure)], the newest first, as a new session reads them."""
        store = store or EditStore(self.store.location)
        return [(one.name, round(store.snapshot_state(path, one.made)[0].grade.exposure, 2)) for one in store.snapshots(path)]

    def tables(self):
        with closing(sqlite3.connect(self.store.location)) as db:
            return {name: db.execute(f'SELECT * FROM {name}').fetchall() for name in ('edits', 'photo_marks', 'photo_flags', 'photo_copies')}

    def find(self, *paths):
        store = EditStore(self.store.location)
        stored = store.read_many(paths)
        have = {path for path in paths if path in stored or path in store.with_snapshots or store.copies.get(path)}
        return store.find_moved({path: file_signature(path) for path in paths if path not in have},
                                back={path: file_signature(path) for path in have})

    def test_kept_renamed_and_deleted_beside_the_record_which_stays_as_it_is(self):
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        before = self.tables()
        first = self.add(a, '黑白', .5)
        second = self.add(a, '黑白', .6)                            # (the same name again: another one)
        self.add(path_of(a, 1), 'of the copy', .7)
        self.assertEqual(self.tables(), before)
        self.assertEqual((self.of(a), self.of(path_of(a, 1))), ([('黑白', .6), ('黑白', .5)], [('of the copy', .7)]))
        self.store.rename_snapshot(a, first.made, '夜景')
        self.store.delete_snapshot(a, second.made)
        self.assertEqual((self.of(a), self.of(path_of(a, 1))), ([('夜景', .5)], [('of the copy', .7)]))
        self.assertIsNone(self.store.snapshot_state(a, second.made))
        self.assertEqual(self.tables(), before)

    def test_two_of_one_moment(self):
        a = photo(self.root / 'a.tif')
        with patch('tone_relay.edit_state.time_ns', lambda: 10**18):
            one, two = self.add(a, 'one', .1), self.add(a, 'two', .2)
        self.assertNotEqual(one.made, two.made)
        self.assertEqual(self.of(a), [('two', .2), ('one', .1)])

    def test_the_record_is_that_of_the_edits(self):
        """What holds for stored edits holds for a snapshot: the way of older records, what a newer version put in, and a damaged one."""
        a = photo(self.root / 'a.tif')
        state = replace(exposure(.4), lens_kept=False)
        made = self.store.add_snapshot(a, file_signature(a), 'x', state).made
        with closing(sqlite3.connect(self.store.location)) as db, db:
            payload, = db.execute('SELECT state FROM photo_snapshots').fetchone()
            self.assertEqual(payload, encode_state(state))
            self.assertTrue(self.store.snapshot_state(a, made)[0].says_the_same(decode_state(payload, path=a)))
        asked = []
        real = decode_state

        def newer(payload, notes=None, path=None):
            asked.append(path)
            notes['something'] = 9
            return real(payload, path=path)
        with patch('tone_relay.edit_state.decode_state', newer):
            self.assertEqual(self.store.snapshot_state(path_of(a, 0), made)[1], {'something': 9})
        self.assertEqual(asked, [a])
        with closing(sqlite3.connect(self.store.location)) as db, db:
            db.execute("UPDATE photo_snapshots SET state = x'00ff'")
        with self.assertRaises(Exception):
            self.store.snapshot_state(a, made)
        self.assertEqual(len(self.store.snapshots(a)), 1)           # (it stays)

    def test_a_photo_with_nothing_but_snapshots_is_found_after_a_rename(self):
        a = photo(self.root / 'x' / 'a.tif')
        self.add(a, 'one', .5)
        self.add(path_of(a, 2), 'two', .6)
        for target in (a.with_name('b.tif'), self.root / 'y' / 'a.tif'):
            target.parent.mkdir(exist_ok=True)
            shutil.move(a, target)
            found, unsure = self.find(target)
            record = found[target]
            self.assertEqual((record.old, record.state, record.mark, unsure), (str(a), None, CatalogMark(), 0))
            self.assertEqual([(row[0], row[2]) for row in record.snapshots], [(0, 'one'), (2, 'two')])
            store = EditStore(self.store.location)
            store.note_moved({record.old: target})
            store.bring_snapshots({target: (file_signature(target), record.snapshots)})
            self.assertEqual((self.of(target), self.of(path_of(target, 2))), ([('one', .5)], [('two', .6)]))
            self.assertEqual(self.find(target), ({}, 0))
            store.take_back_snapshots({target: record.snapshots})
            store.forget_moved({record.old: target})
            self.assertEqual((self.of(target), len(self.of(a))), ([], 1))
            shutil.move(target, a)

    def test_twenty_frames_of_one_size_and_time_with_nothing_but_snapshots(self):
        paths = [photo(self.root / 'p' / f'{index:02d}.tif', index, STAMP) for index in range(20)]
        for index, path in enumerate(paths):
            self.add(path, f'n{index}', .1)
            self.store.make_prints({path: file_signature(path)})
        content = {path.read_bytes(): f'n{index}' for index, path in enumerate(paths)}
        for names in ([f'r{(index * 7) % 20}.tif' for index in range(20)], [f'{(index + 3) % 20:02d}.tif' for index in range(20)]):
            held = [path.rename(path.with_name(f'~{index}')) for index, path in enumerate(paths)]
            now = [one.rename(one.with_name(name)) for one, name in zip(held, names)]
            found, unsure = self.find(*now)
            self.assertEqual((len(found), unsure), (20, 0))
            for path, record in found.items():
                self.assertEqual([row[2] for row in record.snapshots], [content[path.read_bytes()]])
            held = [path.rename(path.with_name(f'~{index}')) for index, path in enumerate(now)]
            for one, path in zip(held, paths):
                one.rename(path)

    def test_one_photo_of_an_exchange_alone_and_the_other_later(self):
        a, b = (photo(self.root / f'{name}.tif', seed, STAMP) for seed, name in enumerate('ab'))
        for path, name in ((a, 'A'), (b, 'B')):
            self.save(path, .1 if name == 'A' else .2)
            self.add(path, name, .5)
            self.store.make_prints({path: file_signature(path)})
        a.rename(self.root / 'c')
        b.rename(a)
        (self.root / 'c').rename(b)

        def take(path):
            found, unsure = self.find(path)
            self.assertEqual(unsure, 0)
            record, store = found[path], EditStore(self.store.location)
            store.note_moved({}, kept={(record.kept, record.old): path} if record.kept else {})
            store.bind({path: record.own})
            store.due_snapshots[str(path)] = record.snapshots
            store.save_many([(path, file_signature(path), time_ns(), record.state)])
            return record
        self.assertEqual([row[2] for row in take(a).snapshots], ['B'])
        self.assertEqual([one for one, _ in self.of(a)], ['B'])
        record = take(b)                                            # (what gave way at a has waited for it)
        self.assertEqual((bool(record.kept), [row[2] for row in record.snapshots]), (True, ['A']))
        self.assertEqual(([one for one, _ in self.of(a)], [one for one, _ in self.of(b)]), (['B'], ['A']))
        self.assertEqual(self.find(a, b), ({}, 0))

    def test_an_earlier_version_was_the_first_to_open_the_renamed_photo(self):
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        self.add(a, 'one', .5)
        b = a.rename(self.root / 'b.tif')
        with closing(sqlite3.connect(self.store.location)) as db, db:
            db.execute('INSERT INTO edits VALUES (?, ?, ?, ?, ?)', (str(b), *file_signature(b), time_ns(), encode_state(exposure(.3))))
            db.execute('INSERT INTO moved_photos VALUES (?, ?)', (str(a), str(b)))
        found, unsure = self.find(b)
        self.assertEqual((found[b].state, found[b].mark, [row[2] for row in found[b].snapshots], unsure), (None, None, ['one'], 0))

    def test_a_file_changed_by_another_program_keeps_them_and_a_rename_after_it_too(self):
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        self.add(a, 'one', .5)
        with open(a, 'ab') as file:
            file.write(b'keyword')
        self.assertEqual(self.of(a), [('one', .5)])
        self.save(a, .2)                                            # (edited anew: record and snapshots are of the file as it is)
        b = a.rename(self.root / 'b.tif')
        self.assertEqual([row[2] for row in self.find(b)[0][b].snapshots], ['one'])
        with closing(sqlite3.connect(self.store.location)) as db, db:       # (and 3.1.0 was the first to open that one)
            db.execute('INSERT INTO edits VALUES (?, ?, ?, ?, ?)', (str(b), *file_signature(b), time_ns(), encode_state(exposure(.2))))
        self.assertEqual([row[2] for row in self.find(b)[0][b].snapshots], ['one'])

    def test_what_was_put_aside_is_no_record_of_the_photo_that_has_the_name_now(self):
        a = photo(self.root / 'a.tif')
        self.add(a, 'one', .5)
        self.store.make_prints({a: file_signature(a)})
        with closing(sqlite3.connect(self.store.location)) as db, db:
            held = photo_prints.kept(db, [str(a)])[str(a)]
            self.assertEqual(photo_prints.recorded(db, [str(a)]), {str(a)})
            photo_prints.put_aside(db, str(a), held)
            self.assertEqual(photo_prints.recorded(db, [str(a)]), set())
        self.assertEqual(self.of(a), [])

    def test_back_where_it_was_with_what_was_added_there(self):
        """A to B, a snapshot is made there, and back to A."""
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        b = a.rename(self.root / 'b.tif')
        self.store.note_moved({str(a): b})
        self.save(b, .1)
        self.add(b, 'made there', .5)
        b.rename(a)
        self.assertEqual([row[2] for row in self.find(a)[0][a].snapshots], ['made there'])

    def test_the_daily_copy_and_the_repair_have_them(self):
        a = photo(self.root / 'a.tif')
        self.add(a, 'one', .5)                                      # (nothing else is in the catalog)
        made = self.store.backup('2026-12-01')
        self.assertIsNotNone(made)
        self.assertEqual(self.of(a, EditStore(made)), [('one', .5)])
        self.store.location.write_bytes(b'junk' * 3000)
        self.assertEqual(self.of(a), [('one', .5)])

    def test_without_a_snapshot_nothing_is_other_than_before(self):
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        with closing(sqlite3.connect(self.store.location)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM photo_snapshots').fetchone(), (0,))
            self.assertEqual(db.execute('SELECT state FROM edits').fetchone()[0], encode_state(exposure(.1)))


class Panel(StepsWindow):
    def setUp(self):
        super().setUp()
        self.names, self.asked, self.sure = [], [], True
        cls = self.desktop.MainWindow

        def name(w, title, suggested):
            self.asked.append((title, suggested))
            return self.names.pop(0) if self.names else suggested
        self.asks = patch.object(cls, '_ask_name', name)
        self.asks.start()
        self.addCleanup(self.asks.stop)
        self.enterContext(patch.object(cls, '_ask_delete_snapshot', lambda w, name: (self.asked.append(('delete', name)), self.sure)[1]))
        self.a, self.b, self.c, self.d = (self.photos / f'{name}.tif' for name in 'abcd')

    def show(self, w, path):
        w.list.setCurrentItem(w.photo_index[path].entry)
        self.settled(w)

    def listed(self, w):
        self.settled(w)
        return [w.snapshot_rows.item(row).text() for row in range(w.snapshot_rows.count())]

    def one(self, w, name):
        from tone_relay.history_panel import ENTRY
        return next(item for row in range(w.snapshot_rows.count())
                    if (item := w.snapshot_rows.item(row)).text() == name).data(ENTRY)

    def edit(self, w, path, value):
        shot = w.photo_index[path]
        w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=value))])

    def make(self, w, name):
        self.names.append(name)
        w._make_snapshot()
        self.settled(w)

    def test_made_applied_renamed_deleted_and_there_the_next_day(self):
        w = self.window(beside=True)
        w._show_side_steps()
        self.show(w, self.a)
        self.assertEqual((self.listed(w), w.snapshot_note.isVisible()), ([], True))
        self.edit(w, self.a, .5)
        w._set_photo_mark(rating=2)
        self.settled(w)
        files = {file.name: file.read_bytes() for file in self.photos.iterdir()}
        self.make(w, '亮')
        self.assertRegex(self.asked[0][1], r'^\d{4}-\d\d-\d\d \d\d:\d\d$')
        self.assertEqual({file.name: file.read_bytes() for file in self.photos.iterdir()}, files)      # (nothing beside the photo)
        self.edit(w, self.a, -.5)
        w._set_photo_mark(rating=5)
        self.make(w, '暗')
        self.assertEqual((self.listed(w), w.snapshot_note.isVisible()), (['暗', '亮'], False))
        steps, shot = len(w.undo_history), w.photo_index[self.a]
        shot.reference_epoch = 3
        w._apply_snapshot(self.one(w, '亮'))
        self.settled(w)
        self.assertEqual((shot.grade.exposure, shot.catalog_mark.rating), (.5, 5))       # (the rating is not of a snapshot)
        self.assertEqual(shot.reference_epoch, -1)                  # (its match was not fitted for the reference of now)
        self.assertEqual((len(w.undo_history), w.undo_history[-1].title, w.undo_action.text()), (steps + 1, '快照：亮', '復原「快照：亮」'))
        w._apply_snapshot(self.one(w, '亮'))
        self.settled(w)
        self.assertEqual((len(w.undo_history), w.status.text()), (steps + 1, '這個快照和現在的編輯相同'))
        w._undo()
        self.assertEqual(shot.grade.exposure, -.5)
        w._redo()
        self.show(w, self.b)
        self.assertEqual(self.listed(w), [])
        self.show(w, self.a)
        self.assertEqual(self.listed(w), ['暗', '亮'])
        self.names.append('更亮')
        w._rename_snapshot(self.one(w, '亮'))
        self.assertEqual(self.listed(w), ['暗', '更亮'])
        self.sure = False
        w._delete_snapshot(self.one(w, '暗'))
        self.assertEqual(self.listed(w), ['暗', '更亮'])
        self.sure = True
        w._delete_snapshot(self.one(w, '暗'))
        self.assertEqual(self.listed(w), ['更亮'])
        w._go_to_step(None)                                         # (whatever is undone: snapshots stay)
        self.settled(w)
        self.close(w)
        w = self.window(beside=True)
        self.show(w, self.a)
        self.assertEqual((self.listed(w), w.photo_index[self.a].grade.exposure), (['更亮'], 0.))
        w._apply_snapshot(self.one(w, '更亮'))
        self.settled(w)
        self.assertEqual(w.photo_index[self.a].grade.exposure, .5)

    def test_one_made_in_the_last_moment_is_kept(self):
        w = self.window()
        self.show(w, self.a)
        self.edit(w, self.a, .5)
        self.settled(w)                                             # (or the window would wait for that)
        self.names.append('schnell')
        slow, store = Event(), w.catalog.add_snapshot
        w.catalog.add_snapshot = lambda *what: (slow.wait(20), store(*what))[1]
        w._make_snapshot()
        w.close()
        for _ in range(20):
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(w.isVisible() and w.closing)                # (it waits, as for the edits)
        self.assertTrue(w.save_jobs)
        slow.set()
        self.close(w)
        w = self.window()
        w._show_side_steps()
        self.show(w, self.a)
        self.assertEqual(self.listed(w), ['schnell'])

    def test_each_version_has_its_own_and_a_copy_begins_without(self):
        w = self.window()
        w._show_side_steps()
        self.show(w, self.a)
        self.edit(w, self.a, .5)
        self.make(w, 'of the photo')
        w._make_copies()
        self.assertEqual(self.listed(w), [])
        self.edit(w, path_of(self.a, 1), .7)
        self.make(w, 'of the copy')
        self.assertEqual(self.listed(w), ['of the copy'])
        self.show(w, self.a)
        self.assertEqual(self.listed(w), ['of the photo'])
        copy = w.photo_index[path_of(self.a, 1)]
        w._drop_copies([copy])
        self.settled(w)
        w._undo()                                                   # (the copy is back, with what it had)
        self.show(w, copy.path)
        self.assertEqual(self.listed(w), ['of the copy'])

    def test_nothing_but_snapshots_renamed_moved_and_exchanged(self):
        w = self.window(beside=True)
        w._show_side_steps()
        for path in (self.a, self.b):
            self.show(w, path)
            self.make(w, f'snapshot of {path.stem}')
        self.wait(lambda: w.prints_job is None and not w.prints_waiting, 'fingerprints')
        self.close(w)
        self.assertEqual(sorted(file.name for file in self.photos.iterdir()), ['a.tif', 'b.tif', 'c.tif', 'd.tif'])
        self.a.rename(self.photos / 'x')
        self.b.rename(self.a)
        (self.photos / 'x').rename(self.b)
        for session in range(2):                                    # names exchanged
            w = self.window(beside=True)
            for path, name in ((self.a, 'snapshot of b'), (self.b, 'snapshot of a')):
                self.show(w, path)
                self.assertEqual(self.listed(w), [name], session)
            self.assertEqual(len(self.moved), 1)
            self.assertFalse(w.photo_index[self.a].edited)
            self.close(w)
        self.a.rename(self.photos / 'r.tif')                        # renamed
        w = self.window(beside=True)
        self.show(w, self.photos / 'r.tif')
        self.assertEqual((self.listed(w), len(self.moved)), (['snapshot of b'], 2))
        self.assertEqual(len(w.undo_history), 0)                    # (nothing about the photo is another than before)
        self.edit(w, self.photos / 'r.tif', .3)
        self.settled(w)
        self.close(w)
        moved = self.folder / 'elsewhere'                           # the folder moved, with a settings file that knows of none
        shutil.move(self.photos, moved)
        self.photos = moved
        for session in range(2):
            w = self.window(beside=True)
            self.show(w, moved / 'r.tif')
            self.assertEqual((self.listed(w), w.photo_index[moved / 'r.tif'].grade.exposure), (['snapshot of b'], .3), session)
            self.assertEqual(len(self.moved), 3)
            self.close(w)

    def test_an_exchange_taken_back_and_done_again(self):
        w = self.window()
        w._show_side_steps()
        for path, value in ((self.a, .1), (self.b, .2)):
            self.show(w, path)
            self.edit(w, path, value)
            self.make(w, f'snapshot of {path.stem}')
        self.wait(lambda: w.prints_job is None and not w.prints_waiting, 'fingerprints')
        self.close(w)
        self.a.rename(self.photos / 'x')
        self.b.rename(self.a)
        (self.photos / 'x').rename(self.b)
        w = self.window()
        self.show(w, self.a)
        for _ in range(2):
            self.assertEqual(self.listed(w), ['snapshot of b'])
            w._undo()
            self.assertEqual((w.photo_index[self.a].grade.exposure, self.listed(w)), (.1, ['snapshot of a']))
            w._redo()
        self.assertEqual((w.photo_index[self.a].grade.exposure, self.listed(w)), (.2, ['snapshot of b']))
        w._undo()
        w._redo()                                                   # (faster than either is saved)
        self.assertEqual(self.listed(w), ['snapshot of b'])
        w._undo()
        self.assertEqual(self.listed(w), ['snapshot of a'])
        w._redo()
        w._undo()
        self.assertEqual(self.listed(w), ['snapshot of a'])
        w._redo()
        self.assertEqual(self.listed(w), ['snapshot of b'])
        self.close(w)
        w = self.window()
        self.show(w, self.b)
        self.assertEqual((self.listed(w), len(self.moved)), (['snapshot of a'], 1))
        self.close(w)
        renamed = self.b.rename(self.photos / 'r.tif')              # and a plain rename
        w = self.window()
        self.show(w, renamed)
        for _ in range(2):
            self.assertEqual((w.photo_index[renamed].grade.exposure, self.listed(w)), (.1, ['snapshot of a']))
            w._undo()
            self.assertEqual((w.photo_index[renamed].grade.exposure, self.listed(w)), (0., []))
            w._redo()
        self.assertEqual(self.listed(w), ['snapshot of a'])

    def test_a_snapshot_of_a_newer_version_and_one_nobody_can_read(self):
        w = self.window()
        w._show_side_steps()
        self.show(w, self.a)
        self.edit(w, self.a, .5)
        self.make(w, 'one')
        self.edit(w, self.a, .1)
        self.settled(w)
        said = []
        w._tell_newer = lambda shot: said.append(shot.path)
        real = w.catalog.snapshot_state
        w.catalog.snapshot_state = lambda path, made: (real(path, made)[0], {'texture': 9})
        w._apply_snapshot(self.one(w, 'one'))
        self.settled(w)
        self.assertEqual((said, w.photo_index[self.a].grade.exposure), ([self.a], .5))
        w.catalog.snapshot_state = real
        with closing(sqlite3.connect(w.catalog.location)) as db, db:
            db.execute("UPDATE photo_snapshots SET state = x'00ff'")
        alerts = []
        w._alert = lambda title, error: alerts.append(title)
        w._apply_snapshot(self.one(w, 'one'))
        self.settled(w)
        self.assertEqual((alerts, w.photo_index[self.a].grade.exposure, self.listed(w)), (['無法讀取快照'], .5, ['one']))

    def test_a_same_scene_match_in_a_snapshot_after_the_file_has_changed_is_refused_as_in_the_edits(self):
        from tone_relay import same_scene
        with Image.open(Path(same_scene.__file__).with_name('assets') / 'demo_source.jpg') as picture:
            picture.convert('RGB').save(self.a)
        os.utime(self.a, ns=(STAMP, STAMP))
        w = self.window()
        w._show_side_steps()
        self.show(w, self.a)
        shot = w.photo_index[self.a]
        frame = np.asarray(Image.open(self.a).convert('RGB')).astype(np.uint16) * 257
        route = same_scene.analyse(frame, (np.clip(frame * 1.15, 0, 65535).astype(np.uint16),), None, files=('x',))
        self.assertEqual(route.status, 'same-scene-paired')
        record = same_scene.record(route, frame, same_scene.decode_digest(shot.raw, shot.negative), same_scene.file_sha256(self.a))
        w._record_edit('同場景追色', [self.desktop.PhotoChange.apply(shot, match=same_scene.make_match(route), match_p1=record)])
        self.make(w, 'matched')
        w._record_edit('清除', [self.desktop.PhotoChange.apply(shot, match=None, match_p1=None)])
        self.settled(w)
        w._apply_snapshot(self.one(w, 'matched'))
        self.settled(w)
        w._file_digest(self.a)
        self.assertIsNone(w._same_scene_problem(shot))
        self.close(w)
        photo(self.a, 77, STAMP + 5 * 10**9)
        self.enterContext(patch.object(self.desktop.MainWindow, '_ask_changed', lambda w, text: False))
        w = self.window()
        self.show(w, self.a)
        shot = w.photo_index[self.a]
        w._apply_snapshot(self.one(w, 'matched'))
        self.settled(w)
        w._file_digest(self.a)
        self.assertIsNotNone(shot.match)
        self.assertIsNotNone(w._same_scene_problem(shot))
        self.assertIsNone(w._effective_match(shot))                 # (another picture: its colours are not laid on it)

    def test_the_catalog_is_busy(self):
        w = self.window()
        w._show_side_steps()
        self.show(w, self.a)
        alerts = []
        w._alert = lambda title, error: alerts.append(title)
        with patch.object(type(w.catalog), 'add_snapshot', side_effect=sqlite3.OperationalError('database is locked')):
            self.make(w, 'one')
            self.assertEqual((alerts, self.listed(w)), (['無法儲存快照'], []))
            self.names.append('two')                # and in a window that is closed at that moment
            w._make_snapshot()
            self.close(w)
        self.assertEqual(alerts, ['無法儲存快照'] * 2)

    def test_by_mouse_the_real_box_for_the_name_and_the_menu(self):
        w = self.window()
        w._show_side_steps()
        self.show(w, self.a)
        self.edit(w, self.a, .5)
        self.settled(w)
        self.asks.stop()                                            # (the real box)
        self.addCleanup(self.asks.start)
        shot = w.photo_index[self.a]

        def write(text, accept=True):
            box = QApplication.activeModalWidget()
            self.assertIsInstance(box, QInputDialog)
            self.suggested = box.textValue()
            box.setTextValue(text)
            box.accept() if accept else box.reject()
        QTimer.singleShot(150, lambda: write('  夜景 '))
        QTest.mouseClick(w.snapshot_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.listed(w), ['夜景'])
        self.assertRegex(self.suggested, r'^\d{4}-\d\d-\d\d \d\d:\d\d$')
        for text, accept in (('x', False), ('   ', True)):          # (given up, and without a name: none is made)
            QTimer.singleShot(150, lambda: write(text, accept))
            w.snapshot_action.trigger()
            self.assertEqual(self.listed(w), ['夜景'])
        self.edit(w, self.a, -.5)
        self.settled(w)

        def place():
            return w.snapshot_rows.visualItemRect(w.snapshot_rows.item(0)).center()
        QTest.mouseClick(w.snapshot_rows.viewport(), Qt.MouseButton.LeftButton, pos=place())
        self.settled(w)
        self.assertEqual(shot.grade.exposure, .5)
        self.edit(w, self.a, -.5)

        def choose(title):
            menu = QApplication.activePopupWidget()
            action = next(action for action in menu.actions() if action.text() == title)
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        for title in ('套用', '重新命名…', '刪除…'):
            QTimer.singleShot(150, lambda: choose(title))
            if title == '重新命名…':
                QTimer.singleShot(500, lambda: write('清晨'))
            w._snapshot_menu(place())
            self.settled(w)
            self.assertEqual((shot.grade.exposure, self.listed(w)),
                             (.5, {'套用': ['夜景'], '重新命名…': ['清晨'], '刪除…': []}[title]))
        self.assertEqual(self.asked, [('delete', '清晨')])

    def test_the_boxes_and_the_languages(self):
        from tone_relay import history_panel, i18n
        w = self.window()
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        texts = (history_panel.MAKE, history_panel.TITLE, history_panel.ONLY_HERE, '刪除快照「夜」？', '快照：夜'.replace('夜', 'x'),
                 '已退回 3 步', '已往後 2 步', '，其中 2 步在其他照片', '3 個快照也會帶過來。', '這個快照的內容已損壞，無法讀取。')
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in texts:
                if language == 'en':
                    self.assertNotRegex(i18n.tr(text.replace('夜', 'x')), '[\u3400-\u9fff]')
                elif text not in ('快照：x', '已退回 3 步', '，其中 2 步在其他照片'):             # (the same in both)
                    self.assertNotEqual(i18n.tr(text), text)
        i18n.set_language('zh-Hant')
        self.show(w, self.a)
        seen = []

        def answer():
            box = QApplication.activeModalWidget()
            if isinstance(box, QMessageBox):
                # (In which order the two stand is the style's affair, and another module may have set one.)
                seen.append((box.text(), {button.text() for button in box.buttons()}, box.defaultButton().text()))
                box.escapeButton().click()
        QTimer.singleShot(150, answer)
        real = history_panel.HistoryPanel._ask_delete_snapshot
        self.assertFalse(real(w, '夜'))
        self.assertEqual(seen, [('刪除快照「夜」？', {'刪除快照', '取消'}, '取消')])
        sleep(.01)


if __name__ == '__main__':
    unittest.main()
