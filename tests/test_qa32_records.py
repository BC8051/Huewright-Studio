"""3.2, the deep test of what is stored: faults found by the random runs of benchmarks/integration32 (damaged.py, wander.py), each made small."""
from base64 import b64encode
from contextlib import closing
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time_ns
import unittest
import unittest.mock
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import test_beside31 as beside  # noqa: E402
import test_moved_prints32 as moved  # noqa: E402
from tone_relay import card_import, export_presets, open_rules, scene_effects, sidecar, sky_store  # noqa: E402
from tone_relay.card_journal import Journal  # noqa: E402
from tone_relay.client_proof import Item, Selections  # noqa: E402
from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, encode_state, file_signature  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.open_rules import Gift  # noqa: E402
from tone_relay.output_finish import EncodingOptions  # noqa: E402
from tone_relay.photo_copies import path_of  # noqa: E402


def edited(exposure):
    return EditSettings(grade=Color(exposure=exposure))


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.store = EditStore(self.folder / 'data' / 'c.sqlite3')

    def photo(self, name, content=None):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content or name.encode() * 40)
        return path


class Damaged(Folder):
    """A bit of the catalog has changed on the disk. SQLite does not notice that; the photos beside the damaged one have to open."""
    def setUp(self):
        super().setUp()
        self.photos = [self.photo(f'IMG_{number:04}.jpg') for number in range(300)]
        self.now = {path: file_signature(path) for path in self.photos}
        self.store.save_many([(path, now, 5, edited(.5)) for path, now in self.now.items()],
                             marks=[(path, now, 5, CatalogMark(3, f'tag{path.stem[4:]}')) for path, now in self.now.items()])

    def places(self, text):
        data, at, found = self.store.location.read_bytes(), -1, []
        while (at := data.find(text, at + 1)) >= 0:
            found.append(at)
        return data, found

    def test_one_letter_of_a_tag_does_not_close_the_folder(self):
        data, (at, *_) = self.places(b'tag0200')
        self.store.location.write_bytes(data[:at] + b'\xf4' + data[at + 1:])
        marks = EditStore(self.store.location).read_marks(self.photos)
        self.assertEqual((len(marks), {mark.rating for mark in marks.values()}), (300, {3}))
        self.assertEqual(marks[self.photos[200]].tag, '\ufffdag0200')

    def test_nor_does_one_letter_of_a_name_wherever_it_stands(self):
        data, found = self.places(b'IMG_0200.jpg')
        self.assertGreaterEqual(len(found), 6)              # (in three tables and their indexes)
        for at in found:
            for letter in (b'O', b'\xf4'):
                with self.subTest(at=at, letter=letter):
                    self.store.location.write_bytes(data[:at + 1] + letter + data[at + 2:])
                    again = EditStore(self.store.location)
                    states, marks = again.read_many(self.photos), again.read_marks(self.photos)
                    self.assertGreaterEqual(min(len(states), len(marks)), 299)
                    with closing(sqlite3.connect(self.store.location)) as db:       # (the names were damaged in one place only)
                        self.assertEqual({count for count, in db.execute('SELECT count(*) FROM edits UNION ALL SELECT count(*) FROM photo_marks')}, {300})

    def test_nor_does_a_letter_of_a_column(self):
        self.store.backup()
        data, found = self.places(b'state BLOB')
        self.assertGreaterEqual(len(found), 3)
        for at in found:
            with self.subTest(at=at):
                self.store.location.write_bytes(data[:at] + b'\xf4' + data[at + 1:])
                again = EditStore(self.store.location)
                self.assertEqual((len(again.read_many(self.photos)), len(again.read_marks(self.photos))), (300, 300))

    def test_nor_does_a_comma_between_two_columns(self):
        self.store.save_many([(path_of(path, 1), self.now[path], 5, edited(.7)) for path in self.photos])
        self.store.backup()
        data, (at,) = self.places(b'flag INTEGER, deleted INTEGER')         # (of the copies: read as one column with a long type)
        at += len(b'flag INTEGER')
        self.store.location.write_bytes(data[:at] + b' ' + data[at + 1:])
        again = EditStore(self.store.location)
        self.assertEqual((len(again.read_many(self.photos)), sum(map(len, again.copies.values()))), (300, 300))
        self.assertIsNotNone(again.recovered)

    def test_rows_with_nothing_in_them_are_not_what_was_there(self):
        """The end of a page is missing: SQLite gives rows of nothing for it, and no error. The daily copy was not asked for the places."""
        album = self.store.add_album('A')
        self.store.put_in_album(album.id, list(self.now.items()))
        self.store.backup()
        data, found = self.store.location.read_bytes(), 0
        with closing(sqlite3.connect(self.store.location)) as db:
            root, = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'edits'").fetchone()
        for page in range(1, len(data) // 4096):
            broken = bytearray(data)
            broken[page * 4096 + 2048:(page + 1) * 4096] = bytes(2048)
            self.store.location.write_bytes(broken)
            try:
                with closing(sqlite3.connect(self.store.location)) as db:
                    empty, = db.execute('SELECT count(*) FROM album_photos NOT INDEXED WHERE path IS NULL').fetchone()
            except sqlite3.DatabaseError:
                continue
            if not empty:
                continue
            found += 1
            broken[(root - 1) * 4096:root * 4096] = b'\xff' * 4096         # (and something else that is noticed)
            self.store.location.write_bytes(broken)
            again = EditStore(self.store.location)
            again.read_many(self.photos)
            self.assertIsNotNone(again.recovered)
            self.assertEqual(len(again.album_photos(album.id)[0]), 300)
        self.assertGreater(found, 2)


class Nested(Folder):
    def test_a_record_nested_too_deep_is_one_that_cannot_be_read(self):
        photo = self.photo('a.jpg')
        packet = sidecar.packet_for(photo, edited(.5), CatalogMark(4), adobe=False)
        record = b64encode(encode_state(edited(.5), path=photo))
        self.assertIn(record, packet)
        deep = b64encode(zlib.compress(b'{"version":1,"settings":' + b'[' * 200_000))
        (self.folder / 'a.jpg.xmp').write_bytes(packet.replace(record, deep))
        contents = sidecar.find(photo).contents
        self.assertEqual((contents.unread, contents.state, contents.rating), (True, None, 4))


class Whose(Folder):
    """Whose edits, snapshots and places in albums are they? The catalog asked as the window asks it."""
    SIZE = 230_000

    def frame(self, name, number, stamp=0):
        """Of a burst (`stamp` 0): one size and one time."""
        path = self.photo(name, bytes([number]) * self.SIZE)
        os.utime(path, ns=(moved.STAMP + stamp * 10**9,) * 2)
        return path

    def save(self, path, exposure, file=None):
        now = file_signature(file or path)
        self.store.save_many([(path, now, time_ns(), edited(exposure))])
        self.store.make_prints({file or path: now})

    def find(self, *paths):
        store = EditStore(self.store.location)
        now, stored = {path: file_signature(path) for path in paths}, store.read_many(paths)
        others = {path for path in paths if path not in stored and store.of_another(path, now[path])}
        have = {path for path in paths if path in stored or path in store.with_snapshots or path in store.with_albums or store.copies.get(path)} - others
        return store.find_moved({path: now[path] for path in paths if path not in have}, back={path: now[path] for path in have}, others=others)

    def test_of_two_frames_the_one_that_is_left_does_not_get_what_the_deleted_one_had(self):
        for own in (False, True):
            with self.subTest('with edits of its own' if own else 'never edited'):
                a, b = (self.frame(f'{own}/{name}.raf', number, own * 60) for number, name in enumerate('ab'))
                if own:
                    self.save(b, .2)
                else:
                    self.save(a, .1)
                self.store.add_snapshot(a, file_signature(a), 'of a', edited(.3))
                self.store.make_prints({a: file_signature(a)})
                a.unlink()
                self.assertEqual(self.find(b), ({}, 0))

    def test_a_photo_that_was_reset_moved_edited_and_renamed(self):
        """Its empty record of before stood in the way of the one with the edits: nobody knew which of the two is meant."""
        a = self.frame('one/a.jpg', 1)
        self.save(a, .1)
        self.save(a, 0.)
        b = self.folder / 'two' / 'a.jpg'
        shutil.move(self.folder / 'one', self.folder / 'two')
        self.save(b, .4)
        c = b.rename(b.with_name('c.jpg'))
        found, unsure = self.find(c)
        self.assertEqual((found[c].old, found[c].state.grade.exposure, unsure), (str(b), .4, 0))

    def test_the_place_of_a_deleted_copy_does_not_come_along(self):
        a = self.frame('a.raf', 1)
        album = self.store.add_album('A')
        self.save(a, .1)
        self.save(path_of(a, 1), .2, a)
        self.store.put_in_album(album.id, [(a, file_signature(a)), (path_of(a, 1), file_signature(a))])
        self.store.gone_copies.add(str(path_of(a, 1)))
        self.save(path_of(a, 1), .2, a)
        b = a.rename(self.folder / 'b.raf')
        found, _ = self.find(b)
        self.assertEqual([row[0] for row in found[b].albums], [0])

    def test_a_photo_under_a_name_that_another_one_has_left(self):
        """a is renamed to b and gets its edits there. Then another photo comes and is called a."""
        for kind in ('album', 'snapshot', 'copy', 'rule'):
            with self.subTest(kind):
                self.store = EditStore(self.folder / kind / 'c.sqlite3')
                a, album = self.frame(f'{kind}/a.jpg', 1), self.store.add_album('A')
                self.save(a, .1)
                self.save(path_of(a, 1), .15, a)
                b = a.rename(a.with_name('b.jpg'))
                self.save(b, .1)
                self.save(path_of(b, 1), .15, b)
                self.store.note_moved({str(a): b})
                fresh = self.frame(f'{kind}/a.jpg', 7, 50)
                now = file_signature(fresh)
                if kind == 'album':
                    self.store.put_in_album(album.id, [(fresh, now)])
                elif kind == 'snapshot':
                    self.store.add_snapshot(fresh, now, 's', edited(.7))
                elif kind == 'copy':
                    self.save(path_of(fresh, 1), .8, fresh)
                else:
                    self.store.keep_given([self.store.give(fresh, now, Gift(edited(.9), ('r',)))])
                self.store.make_prints({fresh: now})
                there = fresh.rename(fresh.with_name('c.jpg'))
                found, unsure = self.find(there)
                self.assertEqual((set(found), unsure), ({there}, 0))
                record = found[there]
                self.assertIsNone(record.state)             # (nothing of the photo that was called a before)
                self.assertEqual([len(rows) for rows in (record.albums, record.snapshots, record.copies, record.opened)],
                                 [kind == one for one in ('album', 'snapshot', 'copy', 'rule')])

    def test_what_was_seen_last_in_this_folder_counts_before_an_older_record_of_the_same_name(self):
        """A burst. a and b were edited in `one`; the folder was renamed and the two exchanged; then they are exchanged back."""
        a, b, c = (self.frame(f'one/{name}.raf', number) for number, name in enumerate('abc', 1))
        for path in (a, b, c):
            self.save(path, .1)
        moved.change_names({a: b, b: a})
        shutil.move(self.folder / 'one', self.folder / 'two')
        a, b, c = (self.folder / 'two' / path.name for path in (a, b, c))
        found, _ = self.find(a, b, c)
        self.assertEqual({path.name: Path(record.old).name for path, record in found.items()}, {'a.raf': 'b.raf', 'b.raf': 'a.raf', 'c.raf': 'c.raf'})
        self.save(a, .2)
        self.save(b, .3)
        moved.change_names({a: b, b: a})
        found, _ = self.find(a, b)
        self.assertEqual((found[a].state.grade.exposure, found[b].state.grade.exposure), (.3, .2))

    def test_a_place_in_an_album_that_came_along_is_told_from_that_of_another_photo(self):
        """Two photos that have nothing but a place in an album. One of them has come from another folder with it."""
        a, b, album = self.frame('one/a.jpg', 1), self.frame('one/b.jpg', 2, 7), self.store.add_album('A')
        self.store.put_in_album(album.id, [(a, file_signature(a))])
        self.store.make_prints({a: file_signature(a)})
        shutil.move(self.folder / 'one', self.folder / 'two')
        a, b = self.folder / 'two' / 'a.jpg', self.folder / 'two' / 'b.jpg'
        found, _ = self.find(a, b)
        self.store.note_moved({found[a].old: a})
        self.store.bring_rows({a: (file_signature(a), found[a])})
        self.store.put_in_album(album.id, [(b, file_signature(b))])
        self.store.make_prints({b: file_signature(b)})
        self.assertEqual({one.path for one in self.store.album_photos(album.id)[0]}, {a, b})
        moved.change_names({a: b, b: a})
        store, now = EditStore(self.store.location), {path: file_signature(path) for path in (a, b)}
        store.read_many([a, b])
        self.assertTrue(store.of_another(a, now[a]) and store.of_another(b, now[b]))
        found, _ = store.find_moved(now, others={a, b})
        self.assertEqual({path: (record.old, len(record.albums), bool(record.takes)) for path, record in found.items()},
                         {a: (str(b), 1, True), b: (str(a), 1, True)})

    def test_a_snapshot_brought_to_a_name_with_the_edits_of_another_photo(self):
        """a has a snapshot, b is edited; they change names. Then their folder is moved."""
        a, b = self.frame('one/a.jpg', 1), self.frame('one/b.jpg', 2, 7)
        self.store.add_snapshot(a, file_signature(a), 's', edited(.9))
        self.save(b, .6)
        self.store.make_prints({a: file_signature(a)})
        moved.change_names({a: b, b: a})
        found, _ = self.find(a, b)
        self.assertEqual((len(found[b].snapshots), found[a].state.grade.exposure), (1, .6))
        self.store.note_moved({str(b): a})
        self.store.bind({path: record.own for path, record in found.items()})
        self.store.due_rows[str(a)] = found[a]
        self.store.bring_rows({b: (file_signature(b), found[b])})
        self.save(a, .6)
        shutil.move(self.folder / 'one', self.folder / 'two')
        a, b = self.folder / 'two' / 'a.jpg', self.folder / 'two' / 'b.jpg'
        found, _ = self.find(a, b)
        self.assertEqual({path.name: (record.state and record.state.grade.exposure, len(record.snapshots)) for path, record in found.items()},
                         {'a.jpg': (.6, 0), 'b.jpg': (None, 1)})

    def test_the_edits_under_a_name_that_is_somebody_elses_now_are_there_for_the_photo_that_had_it(self):
        """a and b change names, b goes to another folder, and the first folder is opened first: a got its edits there, and written over were
        those of b, which nobody had seen anywhere else yet."""
        a, b = self.frame('one/a.jpg', 1), self.frame('one/b.jpg', 2, 7)
        self.save(a, .6)
        self.save(b, .3)
        moved.change_names({a: b, b: a})
        there = b.rename(self.folder / 'b.jpg')
        found, _ = self.find(a)
        self.assertEqual((found[a].old, found[a].state.grade.exposure), (str(b), .3))
        self.store.note_moved({str(b): a})
        self.store.bind({a: found[a].own})
        self.save(a, .3)
        found, unsure = self.find(there)
        self.assertEqual((unsure, found[there].state.grade.exposure), (0, .6))

    def test_a_photo_that_was_only_rated_does_not_take_along_the_edits_of_the_one_that_had_its_name(self):
        """The edits row there is the other photo's: it got them under its new name, and nobody has written over them since."""
        a, b = self.frame('one/a.jpg', 1), self.frame('one/b.jpg', 2, 7)
        self.save(a, .6)
        moved.change_names({a: b, b: a})
        found, _ = self.find(a, b)
        self.assertEqual((set(found), found[b].state.grade.exposure), ({b}, .6))
        self.save(b, .6)
        now = file_signature(a)
        self.store.save_many([], marks=[(a, now, time_ns(), CatalogMark(4))])
        self.store.make_prints({a: now})
        shutil.move(self.folder / 'one', self.folder / 'two')
        found, _ = self.find(self.folder / 'two' / 'a.jpg', self.folder / 'two' / 'b.jpg')
        self.assertEqual({path.name: (record.state and record.state.grade.exposure, record.mark.rating) for path, record in found.items()},
                         {'a.jpg': (None, 4), 'b.jpg': (.6, 0)})

    def test_a_place_that_was_given_up_under_another_name_stays_given_up(self):
        a, b = self.frame('a.raf', 1), self.frame('b.raf', 2)
        album = self.store.add_album('A')
        for path in (a, b):
            now = file_signature(path)      # (each its own: with a's for both, b was noted with the number of a's file. Windows keeps the number
            self.save(path, .1)             # and the time of creation of a renamed file, so b under a's former number was "the file it was")
            self.store.put_in_album(album.id, [(path, now)])
            self.store.make_prints({path: now})

        def exchange():
            """And both are stored as the window does it (moved_photos._apply_moved)."""
            moved.change_names({a: b, b: a})
            found, _ = self.find(a, b)
            self.assertEqual({record.old for record in found.values()}, {str(a), str(b)})
            self.store.bind({path: record.own for path, record in found.items()})
            self.store.due_rows.update((str(path), record) for path, record in found.items())
            self.store.save_many([(path, file_signature(path), time_ns(), record.state) for path, record in found.items()])
            self.store.make_prints({path: file_signature(path) for path in found})
        exchange()
        self.store.set_in_album(album.id, [b], False)               # (it is the one that was called a)
        self.assertEqual([place.path for place in self.store.album_photos(album.id)[0]], [a])
        exchange()
        self.assertEqual([place.path for place in self.store.album_photos(album.id)[0]], [b])

    def test_a_photo_with_a_snapshot_and_no_edits_has_left_the_name_it_gave_to_another(self):
        a, b = self.frame('one/a.jpg', 1), self.frame('one/b.jpg', 2, 7)
        self.save(a, .6)
        self.store.add_snapshot(b, file_signature(b), 's', edited(.9))
        self.store.make_prints({b: file_signature(b)})
        moved.change_names({a: b, b: a})
        found, _ = self.find(a, b)
        self.assertEqual({path: (record.old, len(record.snapshots)) for path, record in found.items()}, {a: (str(b), 1), b: (str(a), 0)})
        now = {path: file_signature(path) for path in found}        # (as moved_photos._apply_moved does it)
        self.store.note_moved({str(a): b})
        self.store.bind({path: record.own for path, record in found.items()})
        self.store.due_rows[str(b)] = found[b]
        self.store.bring_rows({a: (now[a], found[a])})
        self.save(b, .6)
        self.save(path_of(a, 1), .3, a)
        for _ in range(2):          # (the other one leaves, and the folder is called something else)
            shutil.move(self.folder / 'one', self.folder / 'two')
            there = self.folder / 'two' / 'a.jpg'
            found, _ = self.find(there)
            self.assertEqual(([copy.number for copy in found[there].copies], len(found[there].snapshots)), ([1], 1))
            shutil.move(self.folder / 'two', self.folder / 'one')
            b.unlink(missing_ok=True)


class Exchanged(moved.Window):
    """Ordinary photos, each with a size and time of its own, that change names (a series that is numbered anew). Their edits have followed
    them since 2.8; with something else under the names since 3.2, a place in an album or what a rule gave, they did not any more."""
    locals().update(dict.fromkeys(name for name in dir(moved.Window) if name.startswith('test')))
    COUNT = 4

    def test_edits_places_and_snapshots_go_with_their_photos(self):
        paths = [moved.frame(self.photos / f'DSCF{number:04d}.tif', number, (40 + number, 60)) for number in range(self.COUNT)]
        for number, path in enumerate(paths):
            os.utime(path, ns=(moved.STAMP + number * 10**9,) * 2)
        w = self.open(self.window(beside=False))
        self.edited = self.COUNT
        self.edit_all(w)
        album = w.catalog.add_album('A')
        w.catalog.put_in_album(album.id, [(shot.path, shot.signature) for shot in w.photos[:2]])
        w.catalog.add_snapshot(paths[2], w.photo_index[paths[2]].signature, 'of 2', edited(.9))
        w._prints_soon(paths, stored=False)
        self.settled(w)
        self.close(w)
        moved.change_names({path: paths[(index + 1) % self.COUNT] for index, path in enumerate(paths)})
        said = []
        with unittest.mock.patch.object(self.desktop.MainWindow, '_ask_changed', lambda w, text: said.append(text)):
            for _ in range(2):          # (and the next day)
                w = self.open(self.window(beside=False))
                self.assertEqual((self.wrong(w), self.told), ({}, []))
                self.assertEqual([moved.number_of(place.path) for place in w.catalog.album_photos(album.id)[0]], [0, 1])
                self.assertEqual({moved.number_of(path): [one.name for one in w.catalog.snapshots(path)] for path in paths}, {0: [], 1: [], 2: ['of 2'], 3: []})
                self.close(w)
        self.assertEqual(len(self.asked), 1)

    def files_along(self, some=1):
        """Ordinary photos with their settings files. The first ones were edited."""
        paths = [moved.frame(self.photos / f'DSCF{number:04d}.tif', number, (40 + number, 60)) for number in range(3)]
        for number, path in enumerate(paths):
            os.utime(path, ns=(moved.STAMP + number * 10**9,) * 2)
        w = self.open(self.window())
        self.edited = some
        self.edit_all(w, some)
        return w, paths

    def snapshot(self, w, path):
        w.catalog.add_snapshot(path, w.photo_index[path].signature, 's', edited(.9))
        w._prints_soon([path], stored=False)
        self.settled(w)

    def snapshots(self, w):
        return {moved.number_of(shot.path): len(w.catalog.snapshots(shot.path)) for shot in w.photos}

    def test_renamed_twice_with_its_settings_file(self):
        """The first time the file says all there is. What was made afterwards goes along the second time."""
        w, (path, *_) = self.files_along()
        self.close(w)
        for name in ('b.tif', 'c.tif'):
            there = path.with_name(name)
            moved.change_names({path: there}, companions=True)
            path = there
            w = self.open(self.window())
            if name == 'b.tif':
                self.snapshot(w, path)
            self.assertEqual((self.wrong(w), self.snapshots(w)), ({}, {0: 1, 1: 0, 2: 0}))
            self.close(w)

    def test_what_another_photo_left_under_the_name_does_not_stay_with_one_that_brings_its_settings_file(self):
        w, (a, b, _) = self.files_along()
        self.snapshot(w, b)
        self.close(w)
        moved.change_names({a: b, b: a}, companions=True)
        said = []
        with unittest.mock.patch.object(self.desktop.MainWindow, '_ask_changed', lambda w, text: said.append(text)):
            for _ in range(2):
                w = self.open(self.window())
                self.assertEqual((self.wrong(w), self.snapshots(w)), ({}, {0: 0, 1: 1, 2: 0}))
                self.close(w)

    def test_a_settings_file_that_stayed_behind_in_a_folder_that_was_moved_then(self):
        """The first photo has the name of the second one, and the file there is of that one."""
        w, (a, b, _) = self.files_along(2)
        self.close(w)
        moved.change_names({a: b, b: a})
        self.photos = self.photos.rename(self.photos.with_name('moved'))
        for _ in range(2):
            w = self.open(self.window())
            self.assertEqual(self.wrong(w), {})
            self.close(w)


class Replaced(beside.Window):
    """A `.xmp` file that was changed elsewhere takes the place of the edits here, unasked where nothing was changed here since. An earlier
    version that changes the photo leaves out what it does not know (sky, light, ...): what was here is among the earlier versions."""
    locals().update(dict.fromkeys(name for name in dir(beside.Window) if name.startswith('test')))

    def test_what_was_here_is_among_the_earlier_versions(self):
        path = self.photo('a.jpg')
        w = self.window()
        self.edit(w, 'a.jpg', .5)
        self.assertTrue(w._change_photo('petals', optics=replace(w.current.optics, scene_effects=replace(scene_effects.start('petals'), amount=.6))))
        self.quiet(w)
        before = w.photo_index[path].optics.scene_effects
        self.close(w)
        file = self.folder / 'a.jpg.xmp'
        there = self.window('there')
        self.select(there, 'a.jpg')
        self.assertTrue(there._change_photo('earlier', optics=replace(there.current.optics, scene_effects=scene_effects.EffectEdit())))
        self.edit(there, 'a.jpg', 1.5)
        self.close(there)
        w = self.window()
        self.wait(lambda: w.xmp_history.versions(file), 'kept')
        self.assertEqual((beside.exposure(w.photo_index[path]), w.photo_index[path].optics.scene_effects, self.asked), (1.5, scene_effects.EffectEdit(), []))
        kept = [sidecar.read(w.xmp_history.packet(file, version.saved), path).state for version in w.xmp_history.versions(file)]
        self.assertIn((.5, before), [(round(state.grade.exposure, 6), state.optics.scene_effects) for state in kept])


class SmallDatabases(Folder):
    """The journal of the card import and the selections of the clients, damaged behind a sound first page."""
    def damaged(self, file, where=.55):
        data = bytearray(file.read_bytes())
        self.assertGreater(len(data), 5 * 4096)
        at = int(len(data) // 4096 * where) * 4096
        data[at:at + 4096] = bytes(range(256)) * 16
        file.write_bytes(data)

    def test_a_card_can_be_imported_and_nothing_comes_twice(self):
        for number in range(120):
            self.photo(f'card/DCIM/DSCF{number:04}.JPG')
        target, file = self.folder / 'photos', self.folder / 'data' / 'card-import.sqlite3'
        target.mkdir()

        def run():
            with Journal(file) as journal:
                return card_import.run(card_import.scan(self.folder / 'card'), card_import.Choice(self.folder / 'card', target), journal)
        self.assertEqual(run().copied, 120)
        self.damaged(file)
        result = run()
        self.assertEqual((result.copied, result.failed, Path(result.lost).is_file()), (0, [], True))
        self.assertEqual(len(list(target.iterdir())), 120)

    def test_which_number_is_which_photo_is_known_as_far_as_it_can_be_read(self):
        store = Selections(self.folder / 'data' / 'client-selections.sqlite3')
        items = [Item(number, self.folder / f'DSCF{number:04}.JPG', 0, 100, 5, f'1.{number}') for number in range(1, 201)]
        for code in ('BBBBB', 'CCCCC', 'DDDDD'):
            store.add(code, 'spring', items)
        self.damaged(store.file)
        again = Selections(store.file)
        again.add('FFFFF', 'summer', items)
        self.assertEqual({selection.code for selection in again.all()}, {'BBBBB', 'CCCCC', 'DDDDD', 'FFFFF'})
        self.assertEqual(again.items('FFFFF'), items)
        there = [item for code in ('BBBBB', 'CCCCC', 'DDDDD') for item in again.items(code)]
        self.assertGreater(len(there), 300)
        self.assertLessEqual({(item.number, item.file) for item in there}, {(item.number, item.file) for item in items})
        self.assertEqual(len(list(store.file.parent.glob('client-selections.damaged-*'))), 1)


class Kept(Folder):
    """What stands beside the catalog: a number no float can be, a list where a word was, brackets without an end."""
    DEEP = '[' * 200_000

    def test_one_damaged_sky_does_not_hide_the_others(self):
        for name, about in (('a' * 64, '{"name": "x", "horizon": 0.5, "kept": "%s"}' % ('0' * 64)), ('b' * 64, '{"horizon": 1%s}' % ('0' * 400)), ('c' * 64, self.DEEP)):
            (self.folder / f'{name}.json').write_text(about)
            (self.folder / f'{name}.jpg').write_bytes(b'')
        with unittest.mock.patch.object(sky_store, 'folder', lambda: self.folder), unittest.mock.patch.object(sky_store, '_small', lambda photo: None):
            self.assertEqual([one.photo for one in sky_store.listed()], ['a' * 64])

    def test_nor_does_one_version_to_export(self):
        good = export_presets.BUILT_IN
        stored = json.loads(export_presets.to_json(good))
        stored['presets'][0]['space'], stored['presets'][1]['frame'] = {}, {'border': 10 ** 400}
        found = export_presets.from_json(json.dumps(stored))
        self.assertEqual(([one.key for one in found], found[0].space), ([one.key for one in good], 'srgb'))

    def test_nor_a_rule_or_the_choices_of_the_import(self):
        for text in (self.DEEP, '{"denoise": 1e999, "on": true}'):
            self.assertFalse(open_rules.read_rule(text).on)
        self.assertIsNone(card_import.Choice.from_json(self.DEEP, self.folder))


class FullDisk(Folder):
    """A disk takes the beginning of a file and has no room for the rest."""
    def test_an_export_that_was_cut_off_is_not_done(self):
        path = self.folder / 'a.png'
        Image.fromarray(np.random.default_rng(1).integers(0, 255, (120, 160, 3), np.uint8)).save(path)
        out = self.folder / 'out'
        out.mkdir()
        cube = build_cube(None, .65, .85, .4, Color())
        for kind in ('jpeg', 'webp', 'tiff', 'png', 'psd', 'linear_dng', 'cube'):
            formats = Formats(**{kind: True}, encoding=EncodingOptions(jpeg_quality=96, tiff_compression='none'))
            whole, = export_photo(path, out, 'whole', formats, cube, state=EditSettings())
            short = subprocess.run([sys.executable, '-c', CUT_OFF, str(path), str(out), kind, str(whole.stat().st_size - 3)], capture_output=True, text=True,
                                   env={**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1])})
            self.assertEqual((short.returncode, short.stdout.strip()), (0, 'said'), (kind, short.stderr[-600:]))
            self.assertEqual([file.name for file in out.iterdir()], [whole.name], kind)
            whole.unlink()


# (A limit on the size of a file is met in the same way as the end of a disk: a call writes what there is room for, the next one fails.)
CUT_OFF = '''
import resource, signal, sys
from pathlib import Path
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay.output_finish import EncodingOptions
source, out, kind, size = sys.argv[1:]
cube = build_cube(None, .65, .85, .4, Color())
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (int(size),) * 2)
try:
    export_photo(Path(source), Path(out), 'cut', Formats(**{kind: True}, encoding=EncodingOptions(jpeg_quality=96, tiff_compression='none')), cube,
                 state=EditSettings())
    print('done')
except Exception:
    print('said')
'''
if os.name == 'nt':
    del FullDisk                                    # (Windows has no such limit)


if __name__ == '__main__':
    unittest.main()
