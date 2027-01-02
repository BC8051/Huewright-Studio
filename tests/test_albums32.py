"""3.2 (4-8): albums. Photos of any folders under a name, in the catalog and nowhere else.

A place in an album follows its photo wherever its edits go, also when it has nothing else and without a question; a photo that is not
there stays in its albums and says so; taking one out is not deleting it, and nothing here deletes a photo."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from test_steps32 import STAMP, Window as StepsWindow, fits  # noqa: E402
from tone_relay import album_panel, beside, photo_filter, photo_grid, photo_prints  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, encode_state, file_signature  # noqa: E402
from tone_relay.i18n import localize  # noqa: E402
from tone_relay.photo_copies import number_of, path_of  # noqa: E402
from test_snapshots32 import exposure, photo  # noqa: E402

RECORDS = 'edits', 'photo_marks', 'photo_flags', 'photo_copies', 'photo_snapshots', 'moved_photos', 'deleted_photos'


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')

    def put(self, album, *paths, store=None):
        store = store or self.store
        return store.put_in_album(album.id, [(path, file_signature(path if not number_of(path) else path.parents[1])) for path in paths])

    def of(self, album, store=None):
        return [place.path for place in (store or EditStore(self.store.location)).album_photos(album.id)[0]]

    def albums(self):
        return [(album.name, album.count) for album in EditStore(self.store.location).albums()]

    def save(self, path, value):
        self.store.save_many([(path, file_signature(path), time_ns(), exposure(value))])

    def tables(self):
        with closing(sqlite3.connect(self.store.location)) as db:
            return {name: db.execute(f'SELECT * FROM {name}').fetchall() for name in RECORDS}

    def find(self, *paths):
        store = EditStore(self.store.location)
        stored = store.read_many(paths)
        have = {path for path in paths if path in stored or path in store.with_albums}
        return store.find_moved({path: file_signature(path) for path in paths if path not in have},
                                back={path: file_signature(path) for path in have})

    def follow(self, found):
        """What the window does with photos that have nothing but their places in albums."""
        store = EditStore(self.store.location)
        store.note_moved({record.old: path for path, record in found.items() if record.old and not record.there and not record.kept},
                         kept={(record.kept, record.old): path for path, record in found.items() if record.kept})
        store.bind({path: record.own for path, record in found.items()})
        store.due_rows.update((str(path), record) for path, record in found.items() if record.takes)
        store.bring_rows({path: (file_signature(path), record) for path, record in found.items() if not record.takes})
        store.save_many([(path, file_signature(path), time_ns(), EditSettings()) for path, record in found.items() if record.takes])

    def test_made_filled_renamed_deleted_and_nothing_else_is_touched(self):
        a, b, c = (photo(self.root / folder / 'x.tif', seed) for seed, folder in enumerate('abc'))
        self.save(a, .1)
        before = self.tables()
        first, second = self.store.add_album('夜景'), self.store.add_album('Best')
        self.assertEqual(self.put(first, b, a), [b, a])
        self.assertEqual(self.put(first, a, c), [c])                # (a is in it: once)
        self.assertEqual(self.put(second, a, path_of(a, 2)), [a, path_of(a, 2)])
        self.assertEqual((self.of(first), self.of(second)), ([b, a, c], [a, path_of(a, 2)]))
        self.assertEqual(self.albums(), [('Best', 2), ('夜景', 3)])
        self.assertEqual(self.store.albums_of([a, c]), {first.id: 2, second.id: 1})
        self.store.set_in_album(first.id, [a], False)
        self.assertEqual((self.of(first), self.of(second)), ([b, c], [a, path_of(a, 2)]))
        self.store.set_in_album(first.id, [a], True)
        self.assertEqual(self.of(first), [b, a, c])                 # (at its place again)
        self.store.set_in_album(first.id, [b], False)
        self.assertEqual(self.put(first, b), [b])
        self.assertEqual(self.of(first), [a, c, b])                 # (put in anew: the last)
        self.store.change_album(first.id, name='夜')
        self.store.change_album(second.id, there=False)
        self.assertEqual(self.albums(), [('夜', 3)])
        self.store.change_album(second.id, there=True)
        self.assertEqual((self.albums(), self.of(second)), ([('Best', 2), ('夜', 3)], [a, path_of(a, 2)]))
        self.assertEqual(self.tables(), before)

    def test_what_was_deleted_from_the_program_is_not_seen_and_comes_back(self):
        a, b = (photo(self.root / f'{name}.tif', seed) for seed, name in enumerate('ab'))
        self.save(a, .1)
        copy = path_of(a, 1)
        self.store.save_many([(copy, file_signature(a), time_ns(), exposure(.2))])
        album = self.store.add_album('x')
        self.put(album, a, copy, b)
        self.store.set_deleted([b], time_ns())
        self.assertEqual((self.of(album), self.albums()), ([a, copy], [('x', 2)]))
        self.store.set_deleted([b], None)
        self.store.gone_copies.add(str(copy))
        self.store.save_many([(copy, file_signature(a), time_ns(), exposure(.2))])
        self.assertEqual(self.of(album), [a, b])

    def test_a_photo_with_nothing_but_a_place_in_an_album_is_found_after_a_rename(self):
        a = photo(self.root / 'x' / 'a.tif')
        album = self.store.add_album('x')
        self.put(album, a, path_of(a, 1))
        at = a
        for target in (a.with_name('b.tif'), self.root / 'y' / 'c.tif', a):      # (renamed, moved, and back where it was)
            target.parent.mkdir(exist_ok=True)
            shutil.move(at, target)
            self.assertEqual(self.of(album), [at, path_of(at, 1)])  # (as long as nobody knows: where it was)
            found, unsure = self.find(target)
            self.assertEqual((found[target].old, found[target].state, len(found[target].albums), unsure), (str(at), None, 2, 0))
            self.follow(found)
            self.assertEqual(self.of(album), [target, path_of(target, 1)])      # (once: not at both places)
            self.assertEqual(self.find(target), ({}, 0))
            at = target

    def test_taken_back_it_is_where_it_was(self):
        a = photo(self.root / 'a.tif')
        album = self.store.add_album('x')
        self.put(album, a)
        b = a.rename(self.root / 'b.tif')
        found, _ = self.find(b)
        self.store.bring_rows({b: (file_signature(b), found[b])})
        self.assertEqual(self.of(album), [b])
        self.store.take_back_rows({b: found[b]})
        self.assertEqual(self.of(album), [a])

    def test_twenty_frames_of_one_size_and_time_that_change_names(self):
        paths = [photo(self.root / 'p' / f'{index:02d}.tif', index, STAMP) for index in range(20)]
        album, other = self.store.add_album('x'), self.store.add_album('y')
        self.put(album, *paths[::-1])
        self.put(other, *paths[:3])
        self.store.make_prints({path: file_signature(path) for path in paths})
        order = [path.read_bytes() for path in paths[::-1]]
        held = [path.rename(path.with_name(f'~{index}')) for index, path in enumerate(paths)]
        now = [one.rename(one.with_name(f'{(index + 3) % 20:02d}.tif')) for index, one in enumerate(held)]
        found, unsure = self.find(*now)
        self.assertEqual((len(found), unsure), (20, 0))
        self.follow(found)
        self.assertEqual([path.read_bytes() for path in self.of(album)], order)
        self.assertEqual([path.read_bytes() for path in self.of(other)], order[::-1][:3])
        self.assertEqual(self.find(*now), ({}, 0))

    def test_one_photo_of_an_exchange_alone_and_the_other_later(self):
        a, b = (photo(self.root / f'{name}.tif', seed, STAMP) for seed, name in enumerate('ab'))
        album, other = self.store.add_album('x'), self.store.add_album('y')
        self.put(album, a, b)
        self.put(other, a)
        self.store.make_prints({path: file_signature(path) for path in (a, b)})
        first, second = a.read_bytes(), b.read_bytes()
        a.rename(self.root / 'c')
        b.rename(a)
        (self.root / 'c').rename(b)
        found, _ = self.find(a)
        self.follow(found)
        self.assertEqual([path.read_bytes() for path in self.of(album)], [second])      # (of the other it is not known yet)
        found, _ = self.find(b)
        self.follow(found)
        self.assertEqual([path.read_bytes() for path in self.of(album)], [first, second])
        self.assertEqual([path.read_bytes() for path in self.of(other)], [first])
        self.assertEqual(self.find(a, b), ({}, 0))

    def test_the_fingerprint_of_a_photo_that_had_the_name_is_not_taken_for_this_one(self):
        a, frame = (photo(self.root / f'{name}.tif', seed, STAMP) for seed, name in enumerate(('a', 'n')))
        album = self.store.add_album('x')
        self.put(album, a, frame)
        self.store.make_prints({path: file_signature(path) for path in (a, frame)})
        self.store.set_in_album(album.id, [a], False)
        photo(a, 9, STAMP)                                          # (it has no record any more, and another photo has its name)
        self.put(album, a)
        self.assertEqual(self.find(a, frame), ({}, 0))
        self.assertEqual(self.of(album), [frame, a])

    def test_a_name_that_a_stranger_has_now(self):
        """The photo of the album was renamed, and one that never was in it has its name. Only the stranger is seen at first."""
        a = photo(self.root / 'x' / 'a.tif', 1, STAMP)
        album = self.store.add_album('x')
        self.put(album, a)
        frame = photo(self.root / 'x' / 'n.tif', 3, STAMP)          # (another frame of that burst: names say little there)
        self.save(frame, .1)
        self.store.make_prints({path: file_signature(path) for path in (a, frame)})
        (self.root / 'y').mkdir()
        away = Path(shutil.move(a, self.root / 'y' / 'b.tif'))
        photo(a, 2, STAMP)
        found, _ = self.find(a)
        self.assertEqual((found[a].old, bool(found[a].takes)), ('', True))
        self.follow(found)
        self.assertEqual(EditStore(self.store.location).album_photos(album.id), ([], 1))       # (not the stranger; one is missing)
        found, _ = self.find(away)
        self.assertTrue(found[away].kept)
        self.follow(found)
        self.assertEqual(EditStore(self.store.location).album_photos(album.id)[1], 0)
        self.assertEqual(self.of(album), [away])

    def test_an_earlier_version_was_the_first_to_open_the_renamed_photo(self):
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        album = self.store.add_album('x')
        self.put(album, a)
        b = a.rename(self.root / 'b.tif')
        with closing(sqlite3.connect(self.store.location)) as db, db:
            db.execute('INSERT INTO edits VALUES (?, ?, ?, ?, ?)', (str(b), *file_signature(b), time_ns(), encode_state(exposure(.3))))
            db.execute('INSERT INTO moved_photos VALUES (?, ?)', (str(a), str(b)))
        found, unsure = self.find(b)
        self.assertEqual((found[b].state, len(found[b].albums), unsure), (None, 1, 0))
        self.follow(found)
        self.assertEqual(self.of(album), [b])

    def test_an_edit_of_another_version_makes_the_fingerprint_void_and_an_album_does_not(self):
        a = photo(self.root / 'a.tif')
        self.save(a, .1)
        self.store.make_prints({a: file_signature(a)})
        album = self.store.add_album('x')
        self.put(album, a)
        with closing(sqlite3.connect(self.store.location)) as db, db:
            self.assertEqual(len(photo_prints.kept(db, [str(a)])), 1)
            db.execute('UPDATE edits SET revision = ?', (time_ns() + 10**9,))
            self.assertEqual(len(photo_prints.kept(db, [str(a)])), 0)

    def test_the_daily_copy_and_the_repair_have_them(self):
        a = photo(self.root / 'a.tif')
        album = self.store.add_album('leer')                        # (nothing else is in the catalog)
        made = self.store.backup('2026-12-01')
        self.assertIsNotNone(made)
        self.put(album, a)
        made = self.store.backup('2026-12-02')
        self.assertEqual(self.of(album, EditStore(made)), [a])
        self.store.set_in_album(album.id, [a], False)
        self.store.location.write_bytes(b'junk' * 3000)
        self.assertEqual((self.albums(), self.of(album)), ([('leer', 1)], [a]))

    def test_read_for_photos_that_are_away(self):
        a, b = (photo(self.root / f'{name}.tif', seed) for seed, name in enumerate('ab'))
        for path in (a, b):
            self.save(path, .4)
        self.store.save_many([], marks=[(a, file_signature(a), time_ns(), CatalogMark(4, 'x', 1))])
        signatures = {path: file_signature(path) for path in (a, b)}
        a.unlink()
        b.unlink()
        self.assertEqual((self.store.read_many([a, b]), self.store.read_marks([a, b])), ({}, {}))
        with self.store.reading_away({a: signatures[a], b: (1, 1)}):
            self.assertEqual((list(self.store.read_many([a, b])), self.store.read_marks([a])), ([a], {a: CatalogMark(4, 'x', 1)}))
        self.assertEqual(self.store.read_many([a]), {})


class Window(StepsWindow):
    def setUp(self):
        super().setUp()
        self.takes, self.sure = [], True
        cls = self.desktop.MainWindow
        self.enterContext(patch.object(cls, '_ask_take_out', lambda w, album, count: (self.takes.append((album.name, count)), self.sure)[1]))
        self.enterContext(patch.object(cls, '_ask_delete_album', lambda w, album: (self.takes.append(('delete', album.name)), self.sure)[1]))
        self.a, self.b, self.c, self.d = (self.photos / f'{name}.tif' for name in 'abcd')
        self.other = self.folder / 'other'
        for index in range(3):
            photo(self.other / f'{"xyz"[index]}.tif', 20 + index, STAMP + (index + 1) * 10**9)
        self.x, self.y, self.z = (self.other / f'{name}.tif' for name in 'xyz')

    def settled(self, w):
        super().settled(w)
        self.wait(lambda: not w.jobs and not w.prints_waiting and w.prints_job is None, 'settled')

    def select(self, w, *paths):
        w.list.clearSelection()
        for path in paths:
            w.photo_index[path].entry.setSelected(True)
        w.list.setCurrentItem(w.photo_index[paths[0]].entry, w.list.selectionModel().SelectionFlag.NoUpdate)

    def browse(self, w, folder):
        w.browse_folder(folder)
        self.wait(lambda: w.folder == folder, 'folder')
        self.settled(w)

    def open(self, w, name):
        album = next(one for one in w.album_list if one.name == name)
        request = w.folder_request
        w._open_album(album)
        self.wait(lambda: w.album is not None and w.album.id == album.id and w.folder_request > request and not w.jobs, 'album')
        self.settled(w)
        return album

    def shown(self, w):
        return [shot.title for shot in w.photos]

    def filled(self, w, name='Best', first=('a', 'c'), second=('y',)):
        """An album with photos of both folders; `other` is open afterwards."""
        self.select(w, *(self.photos / f'{one}.tif' for one in first))
        w._new_album(name, w._selected_photos())
        self.settled(w)
        self.browse(w, self.other)
        self.select(w, *(self.other / f'{one}.tif' for one in second))
        w._add_to_album(next(one for one in w.album_list if one.name == name))
        self.settled(w)

    def counts(self, w):
        return [(album.name, album.count) for album in w.album_list]

    def test_an_album_is_a_list_like_a_folder(self):
        w = self.window()
        w._show_albums()
        self.filled(w)
        self.assertEqual(self.counts(w), [('Best', 3)])
        self.open(w, 'Best')
        self.assertEqual((self.shown(w), w.folder, w.gallery_open), (['a.tif', 'c.tif', 'y.tif'], None, True))
        self.assertIn('Best · 3', w.strip_status.text())
        self.assertEqual(w.status.text(), '相簿「Best」共 3 張照片')
        self.assertEqual([w.album_rows.item(0).text(), w.album_rows.count()], ['Best', 1])
        # Edits, ratings, filters and orders
        shot = w.photo_index[self.y]
        shot.settings_ready = True
        w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=.5))])
        self.select(w, self.y, self.a)
        w._set_photo_mark(rating=4)
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(4))
        self.assertEqual(self.shown(w), ['a.tif', 'y.tif'])
        w.rating_filter.setCurrentIndex(0)
        w._sort_chosen('name', True)
        self.assertEqual(self.shown(w), ['y.tif', 'c.tif', 'a.tif'])
        w._sort_chosen(photo_filter.AS_ADDED)
        self.assertEqual(self.shown(w), ['a.tif', 'c.tif', 'y.tif'])
        self.settled(w)
        # Copying settings from the photo of one folder to that of another, and an export of the album
        self.select(w, self.y)
        w._copy_photo_settings()
        self.select(w, self.c)
        w._paste_photo_settings()
        self.assertEqual(w.photo_index[self.c].grade.exposure, .5)
        out = self.folder / 'out'
        out.mkdir()
        from tone_relay.exports import Formats
        with patch.object(self.desktop, 'exec_localized', lambda box: None):
            w._run_batch(w.photos, None, out, '_x', Formats(jpeg=True))
            self.wait(lambda: w.batch_job is None and not w.jobs, 'batch')
        self.assertEqual(sorted(file.name for file in out.iterdir()), ['a_x_Rendered.jpg', 'c_x_Rendered.jpg', 'y_x_Rendered.jpg'])
        # Another folder, and the album again the next day
        self.browse(w, self.photos)
        self.assertEqual((w.album, self.shown(w)), (None, ['a.tif', 'b.tif', 'c.tif', 'd.tif']))
        self.open(w, 'Best')
        self.close(w)
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder / 'data'))
        self.addCleanup(self.let_go, w)
        w.show()
        w._open_last_album(w.open_last_folder)
        self.wait(lambda: len(w.photos) == 3, 'the album of yesterday')
        self.assertEqual((w.album.name, w.photo_index[self.y].grade.exposure, w.photo_index[self.a].catalog_mark.rating), ('Best', .5, 4))
        self.settled(w)
        self.assertEqual(sorted(file.name for file in self.photos.iterdir()), ['a.tif', 'b.tif', 'c.tif', 'd.tif'])

    def test_taking_out_is_not_deleting(self):
        w = self.window()
        self.filled(w)
        self.open(w, 'Best')
        self.assertEqual(w.key_actions['delete'].text(), '從相簿移出')
        self.assertFalse(w.remove_photo_action.isVisible())
        self.select(w, self.c)
        self.sure = False
        w.key_actions['delete'].trigger()
        self.assertEqual((self.takes, self.shown(w)), ([('Best', 1)], ['a.tif', 'c.tif', 'y.tif']))
        self.sure = True
        w.key_actions['delete'].trigger()
        self.assertEqual((self.shown(w), w.current.path), (['a.tif', 'y.tif'], self.y))
        self.assertEqual(w.status.text(), '已從相簿「Best」移出 1 張。照片沒有刪除，可復原。')
        self.assertEqual((w.catalog.deleted(), self.c.is_file()), ({}, True))
        self.settled(w)
        self.assertEqual(self.counts(w), [('Best', 2)])
        w._undo()
        self.assertEqual(self.shown(w), ['a.tif', 'c.tif', 'y.tif'])       # (where it was)
        w._redo()
        self.assertEqual(self.shown(w), ['a.tif', 'y.tif'])
        w.settings.setValue('delete/confirm', False)
        self.takes.clear()
        self.select(w, self.a, self.y)
        w._delete_photos()
        self.assertEqual((self.takes, self.shown(w)), ([], []))
        w._undo()
        self.assertEqual(self.shown(w), ['a.tif', 'y.tif'])
        self.browse(w, self.photos)
        self.assertEqual((w.key_actions['delete'].text(), w.remove_photo_action.isVisible()), ('刪除照片', True))
        self.assertEqual(self.shown(w), ['a.tif', 'b.tif', 'c.tif', 'd.tif'])

    def test_every_change_is_a_step_and_a_click_goes_over_them(self):
        w = self.window()
        w._show_side_steps()
        self.filled(w)
        album = w.album_list[0]
        with patch.object(album_panel, 'AlbumName') as dialog:
            dialog.return_value.name.return_value = 'Beste'
            with patch.object(album_panel, 'exec_localized', lambda box: QDialog.DialogCode.Accepted):
                w._rename_album(album)
        self.settled(w)
        w._delete_album(w.album_list[0])
        self.settled(w)
        self.assertEqual((self.takes, self.counts(w)), ([('delete', 'Beste')], []))
        from tone_relay.history_panel import NOTE
        rows = [(w.step_rows.item(row).text(), w.step_rows.item(row).data(NOTE)) for row in range(w.step_rows.count())]
        self.assertEqual(rows, [('刪除相簿', 'Beste'), ('重新命名相簿', 'Beste'), ('加入相簿', 'Best'), ('建立相簿', 'Best'), ('一開始的樣子', '')])
        steps = list(w.undo_history)
        for place, expected in ((2, [('Beste', 3)]), (1, [('Best', 3)]), (0, [('Best', 2)]), (None, []), (2, [('Beste', 3)]), (3, [])):
            w._go_to_step(None if place is None else steps[place])
            self.assertNotIn('在其他照片', w.status.text())
            self.settled(w)
            self.assertEqual(self.counts(w), expected, place)
        w._undo()
        self.settled(w)
        self.open(w, 'Beste')
        w._go_to_step(None)                                         # (the open album is not there any more)
        self.wait(lambda: w.album is None and w.folder == self.other, 'back to the folder')
        self.settled(w)

    def test_a_filter_by_camera_ends_with_the_album(self):
        w = self.window()
        self.filled(w)
        w._new_album('Neu', w._selected_photos())
        self.settled(w)
        self.open(w, 'Best')
        w._facts_go()
        self.wait(lambda: not w._facts_missing(), 'read')
        w._facts_want(photo_filter.Wanted(camera='nobody'))
        self.assertEqual(self.shown(w), [])
        self.open(w, 'Neu')
        self.assertEqual((self.shown(w), w.facts_wanted.count), (['y.tif'], 0))

    def test_a_copy_has_its_own_place_and_a_new_one_joins(self):
        w = self.window()
        self.select(w, self.a)
        w._make_copies()
        first = path_of(self.a, 1)
        self.select(w, first)
        w._new_album('x', w._selected_photos())
        self.settled(w)
        self.open(w, 'x')
        self.assertEqual(self.shown(w), ['a.tif · 副本 1'])         # (without its photo)
        self.select(w, first)
        w._make_copies()
        self.assertEqual(self.shown(w), ['a.tif · 副本 1', 'a.tif · 副本 2'])
        self.settled(w)
        self.assertEqual(self.counts(w), [('x', 2)])
        w._undo()
        self.assertEqual(self.shown(w), ['a.tif · 副本 1'])
        w._redo()
        self.assertEqual(self.shown(w), ['a.tif · 副本 1', 'a.tif · 副本 2'])
        w._delete_photos()                                          # (the key: out of the album; the copy is still there)
        self.assertEqual((self.shown(w), w.photo_index[path_of(self.a, 2)].gone), (['a.tif · 副本 1'], False))
        self.settled(w)
        self.browse(w, self.photos)
        self.assertEqual(self.shown(w)[:3], ['a.tif', 'a.tif · 副本 1', 'a.tif · 副本 2'])

    def test_deleted_from_the_program_and_restored(self):
        w = self.window()
        self.filled(w)
        self.browse(w, self.photos)
        self.select(w, self.c)
        w.settings.setValue('delete/confirm', False)
        w._delete_photos()
        self.settled(w)
        self.open(w, 'Best')
        self.assertEqual(self.shown(w), ['a.tif', 'y.tif'])
        w._restore_deleted([self.c])
        self.wait(lambda: len(w.photos) == 3, 'restored')
        self.settled(w)
        self.assertEqual(self.shown(w), ['a.tif', 'c.tif', 'y.tif'])

    def test_photos_that_are_not_there(self):
        w = self.window(beside=True)
        w._set_gallery(False)
        self.filled(w, second=('x', 'y'))
        shot = w.photo_index[self.y]
        shot.settings_ready = True
        w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=.5))])
        self.settled(w)
        self.close(w)
        away = self.other.rename(self.folder / 'unplugged')
        asked = []
        real = self.desktop.thumbnail_photo
        with patch.object(self.desktop, 'thumbnail_photo', lambda path, side: (asked.append(path), real(path, side))[1]):
            w = self.window(beside=True)
            w._show_albums()
            self.wait(lambda: w.album_list, 'albums')
            self.open(w, 'Best')
        self.assertFalse([path for path in asked if self.other in path.parents])
        self.assertEqual((self.shown(w), w.missing), (['a.tif', 'c.tif', 'x.tif', 'y.tif'], {self.x, self.y}))
        self.assertEqual(w.status.text(), '相簿「Best」共 4 張照片，2 張找不到')
        y, x = w.photo_index[self.y], w.photo_index[self.x]
        self.assertTrue(y.entry.data(photo_grid.MISSING_ROLE) and not w.photo_index[self.a].entry.data(photo_grid.MISSING_ROLE))
        self.assertFalse(y.entry.icon().isNull())                   # (its last picture, which was kept)
        self.assertEqual((y.grade.exposure, y.edited), (.5, True))
        self.assertEqual(self.counts(w), [('Best', 4)])
        w._set_gallery(False)
        w.list.setCurrentItem(y.entry)
        self.settled(w)
        self.assertEqual((w.quick_look.texts[0], w.status.text()), (album_panel.MISSING, album_panel.MISSING))
        self.assertIn(str(self.y), w.quick_look.texts[1])
        self.assertIs(w.stage_stack.currentWidget(), w.quick_look)
        written, write = [], beside.write
        with patch.object(beside, 'write', lambda record, *rest: (written.append(record.photo), write(record, *rest))[1]):
            w._set_photo_mark(rating=5)                             # (rated all the same)
            self.select(w, self.y)
            w._copy_photo_settings()
            self.select(w, self.x)
            w._paste_photo_settings()
            self.settled(w)
        self.assertEqual(written, [])                               # (nobody goes to a disk that is not there)
        self.assertFalse(self.other.exists())
        # Exported with the others, and said of those that are not there
        out = self.folder / 'out'
        out.mkdir()
        from tone_relay.exports import Formats
        boxes = []
        with patch.object(self.desktop, 'exec_localized', lambda box: boxes.append((box.text(), box.detailedText()))):
            w._run_batch(w.photos, None, out, '_x', Formats(jpeg=True))
            self.wait(lambda: w.batch_job is None and not w.jobs, 'batch')
        self.assertEqual(sorted(file.name for file in out.iterdir()), ['a_x_Rendered.jpg', 'c_x_Rendered.jpg'])
        self.assertIn('y.tif', boxes[0][1])
        # The disk is there again: found when one of them is looked at
        away.rename(self.other)
        w.list.setCurrentItem(w.photo_index[self.a].entry)
        self.settled(w)
        w.list.setCurrentItem(w.photo_index[self.x].entry)
        self.wait(lambda: not w.missing, 'there again')
        self.settled(w)
        self.assertFalse(w.photo_index[self.y].entry.data(photo_grid.MISSING_ROLE))
        self.assertEqual((w.photo_index[self.y].catalog_mark.rating, w.photo_index[self.x].grade.exposure), (5, .5))
        w.list.setCurrentItem(w.photo_index[self.y].entry)
        self.wait(lambda: w.photo_index[self.y].photo is not None, 'its photo')
        self.settled(w)
        self.close(w)
        w = self.window(beside=True)
        self.browse(w, self.other)
        self.assertEqual((w.photo_index[self.y].catalog_mark.rating, w.photo_index[self.x].grade.exposure), (5, .5))
        self.assertEqual(self.moved, [])
        self.assertIn('xmp:Rating="5"', (self.other / 'y.tif.xmp').read_text(encoding='utf-8'))     # (written now that it can be)
        w._facts_go()
        self.wait(lambda: w._facts_of(self.x) is not None, 'read')

    def test_what_a_missing_photo_says_of_its_camera_is_asked_again_when_it_is_there(self):
        w = self.window()
        self.filled(w)
        self.close(w)
        shutil.rmtree(self.folder / 'data' / 'cache', ignore_errors=True)
        away = self.other.rename(self.folder / 'unplugged')
        w = self.window()
        self.wait(lambda: w.album_list, 'albums')
        w.facts.clear()
        asked, real = [], photo_filter.read
        pictures, make = [], self.desktop.thumbnail_photo
        with patch.object(type(w.fact_store), 'recall', lambda store, signatures: {}), \
                patch.object(type(w.thumb_cache), 'get', lambda *_: None), \
                patch.object(self.desktop, 'thumbnail_photo', lambda path, side: (pictures.append(path), make(path, side))[1]), \
                patch.object(photo_filter, 'read', lambda path: (asked.append(path), real(path))[1]):
            self.open(w, 'Best')
            w._facts_go()
            # (Drawn now, or already when their folder was open.)
            self.wait(lambda: not any(w.photo_index[path].entry.icon().isNull() for path in (self.a, self.c)), 'the pictures of those that are there')
            self.settled(w)
        self.assertEqual((sorted(asked), w.facts_lent, w._facts_missing()), ([self.a, self.c], {self.y}, []))     # (or that it says
        self.assertNotIn(self.y, pictures)                          # (nor is a picture of it asked for)
        away.rename(self.other)
        self.open(w, 'Best')
        self.assertEqual((w.facts_lent, w.missing), (set(), set()))     # nothing would be kept for good)

    def test_a_disk_that_does_not_answer_holds_nobody_up(self):
        w = self.window()
        self.filled(w)
        self.browse(w, self.photos)
        answer, real = Event(), os.path.isdir
        self.addCleanup(answer.set)
        with patch.object(album_panel, 'SOON', .3), \
                patch.object(album_panel, 'disk_of', lambda path: path.parent), \
                patch.object(album_panel.os.path, 'isdir', lambda path: (Path(path) != self.other or answer.wait(30)) and real(path)):
            began, held = monotonic(), 0.
            w._open_album(w.album_list[0])
            while w.album is None:
                before = monotonic()
                self.app.processEvents()
                held = max(held, monotonic() - before)
                sleep(.002)
            self.assertLess(monotonic() - began, 5)
            self.assertLess(held, .5)
            self.assertEqual((self.shown(w), w.missing), (['a.tif', 'c.tif', 'y.tif'], {self.y}))
            self.assertEqual(w.status.text(), '相簿「Best」共 3 張照片，1 張所在的磁碟還沒有回應')
            answer.set()
            self.wait(lambda: not w.missing, 'it answered')
        self.settled(w)
        self.assertEqual((w.album_reach, w.album_timer.isActive()), (None, False))

    def renamed(self, w, choice, edited):
        self.filled(w)
        if edited:
            shot = w.photo_index[self.y]
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=.5))])
        self.settled(w)
        self.close(w)
        self.y.rename(self.other / 'new.tif')
        QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat).setValue('catalog/moved', choice)
        w = self.window()
        self.wait(lambda: w.album_list, 'albums')
        self.browse(w, self.other)
        value = w.photo_index[self.other / 'new.tif'].grade.exposure
        self.open(w, 'Best')
        return w, value

    def test_a_renamed_photo_is_followed_without_a_question(self):
        w, value = self.renamed(self.window(), 'ask', False)
        self.assertEqual((self.shown(w), self.moved, w.missing, len(w.undo_history)), (['a.tif', 'c.tif', 'new.tif'], [], set(), 0))

    def test_a_renamed_photo_with_edits_is_asked_about_and_undo_takes_both_back(self):
        w, value = self.renamed(self.window(), 'ask', True)
        self.assertEqual((self.shown(w), len(self.moved), value), (['a.tif', 'c.tif', 'new.tif'], 1, .5))
        w._undo()
        self.wait(lambda: w.missing == {self.y}, 'where it was')
        self.settled(w)
        self.assertEqual((self.shown(w), w.photo_index[self.other / 'new.tif'].grade.exposure), (['a.tif', 'c.tif', 'y.tif'], 0.))

    def test_the_place_follows_also_where_the_edits_are_not_to(self):
        with patch.object(self.desktop.MainWindow, '_ask_moved', lambda w, found, doubt: False):
            w, value = self.renamed(self.window(), 'ask', True)
        self.assertEqual((self.shown(w), w.missing, value), (['a.tif', 'c.tif', 'new.tif'], set(), 0.))

    def test_with_never_too(self):
        w, value = self.renamed(self.window(), 'never', True)
        self.assertEqual((self.shown(w), self.moved, w.missing, value), (['a.tif', 'c.tif', 'new.tif'], [], set(), 0.))

    def test_names_exchanged_while_the_album_has_one_of_them(self):
        w = self.window()
        self.select(w, self.a)
        w._new_album('x', w._selected_photos())
        self.settled(w)
        self.close(w)
        self.a.rename(self.photos / 'q')
        self.b.rename(self.a)
        (self.photos / 'q').rename(self.b)
        for session in range(2):
            w = self.window()
            self.wait(lambda: w.album_list, 'albums')
            self.open(w, 'x')
            self.assertEqual((self.shown(w), w.missing, self.moved), (['b.tif'], set(), []), session)
            self.close(w)

    def test_the_boxes(self):
        w = self.window()
        w._show_albums()
        self.wait(lambda: w.album_button.isEnabled(), 'albums')
        self.select(w, self.a, self.b)

        def make(name, include=None):
            def answer():
                box = QApplication.activeModalWidget()
                self.assertIsInstance(box, album_panel.AlbumName)
                self.assertFalse(box.buttons.button(box.buttons.StandardButton.Ok).isEnabled())
                box.line.setText(name)
                ok = box.buttons.button(box.buttons.StandardButton.Ok)
                self.free.append((ok.isEnabled(), box.include.isChecked()))
                box.accept() if ok.isEnabled() else box.reject()
            return answer
        self.free = []
        for name in ('  夜景  ', '夜景'):
            QTimer.singleShot(150, make(name))
            QTest.mouseClick(w.album_button, Qt.MouseButton.LeftButton)
            self.settled(w)
        self.assertEqual((self.free, self.counts(w)), ([(True, True), (False, True)], [('夜景', 2)]))     # (no two of one name)
        # Into an album, found by typing; a new one of that name when there is none
        self.select(w, self.b, self.c)

        def choose(text, expected):
            def answer():
                box = QApplication.activeModalWidget()
                box.line.setText(text)
                self.seen = [box.rows.item(row).text() for row in range(box.rows.count())]
                box.accept()
            QTimer.singleShot(150, answer)
            w.to_album_action.trigger()
            self.settled(w)
            self.assertEqual((self.seen, self.counts(w)), expected)
        choose('夜', (['夜景   ·   2', '建立新相簿「夜」'], [('夜景', 3)]))
        choose('Neu', (['建立新相簿「Neu」'], [('Neu', 2), ('夜景', 3)]))
        choose('neu', (['Neu   ·   2   ·   已經在裡面'], [('Neu', 2), ('夜景', 3)]))
        # A click opens one, and the menu
        row = w.album_rows.visualItemRect(w.album_rows.item(1)).center()
        QTest.mouseClick(w.album_rows.viewport(), Qt.MouseButton.LeftButton, pos=row)
        self.wait(lambda: w.album is not None, 'opened')
        self.settled(w)
        self.assertEqual(self.shown(w), ['a.tif', 'b.tif', 'c.tif'])
        titles = []

        def look():
            menu = QApplication.activePopupWidget()
            titles.extend((action.text(), action.isEnabled()) for action in menu.actions() if action.text())
            menu.close()
        QTimer.singleShot(150, look)
        w._album_menu(row)
        self.assertEqual([title for title, _ in titles], ['打開', '加入選取的 1 張照片', '重新命名…', '刪除相簿…'])
        self.assertFalse(titles[1][1])                              # (they are in it)

    def test_two_hundred_albums_at_the_smallest_window_in_three_languages(self):
        w = self.window()
        w.resize(1030, 670)
        w._show_albums()
        self.settled(w)
        # (3.3: measured with the column open. The filter row under the photo asks for what its words need, 360 px where it
        # asked for 441, so at this size the 3 px that are over go to this column: 178, and 175 — its least — when the longer
        # English words of that row need them. What this test is about: the albums and their names widen nothing.)
        wide, least = w.folder_panel.width(), w.folder_panel.minimumWidth()
        for index in range(200):
            w.catalog.add_album(f'An album with a rather long name for this column {index:03d}')
        w._read_albums()
        self.wait(lambda: w.album_rows.count() == 200, 'albums')
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            w._select_language(language)
            self.settled(w)
            self.assertEqual((w.width(), w.height()), (1030, 670))
            self.assertTrue(least <= w.folder_panel.width() <= wide, (language, w.folder_panel.width(), wide))
            for part in (w.album_button, w.album_rows):
                corner = part.mapTo(w.folder_panel, QPoint(part.width(), part.height()))
                self.assertLessEqual(corner.x(), w.folder_panel.width())
                self.assertLessEqual(corner.y(), w.folder_panel.height())
            fits(self, w.album_button)
            self.assertGreater(w.album_rows.height(), 200)
            self.assertIn('000', w.album_rows.item(0).toolTip())    # (the whole of what is cut off)
            for box in (album_panel.AlbumName(w, '建立相簿', [], selected=2), album_panel.ChooseAlbum(w, w.album_list[:3], {}, 2)):
                localize(box)
                box.show()
                self.app.processEvents()
                self.assertLessEqual(box.width(), 1030)
                self.assertLessEqual(box.height(), 670)
                box.close()

    def test_the_questions_say_what_is_not_done(self):
        w = self.window()
        self.filled(w)
        album = self.open(w, 'Best')
        for name, arguments in (('_ask_take_out', (album, 2)), ('_ask_delete_album', (album,))):
            seen = []

            def answer():
                box = QApplication.activeModalWidget()
                if isinstance(box, QMessageBox):
                    seen.append((box.windowTitle(), box.informativeText(), box.defaultButton().text()))
                    box.escapeButton().click()
            QTimer.singleShot(150, answer)
            self.assertFalse(getattr(album_panel.Albums, name)(w, *arguments))
            self.assertIn('照片只離開這本相簿，不會刪除' if 'take' in name else '只刪除這本相簿', seen[0][1])
            self.assertEqual(seen[0][2], '從相簿移出' if 'take' in name else '取消')

    def test_the_catalog_is_busy(self):
        w = self.window()
        self.filled(w)
        self.open(w, 'Best')
        alerts, steps = [], len(w.undo_history)
        w._alert = lambda title, error: alerts.append(title)
        self.select(w, self.a)
        with patch.object(type(w.catalog), 'set_in_album', side_effect=sqlite3.OperationalError('database is locked')):
            w._delete_photos()
        self.assertEqual((alerts, self.shown(w), len(w.undo_history)), (['無法儲存相簿'], ['a.tif', 'c.tif', 'y.tif'], steps))


if __name__ == '__main__':
    unittest.main()
