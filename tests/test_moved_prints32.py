"""3.2 (4-1): the frames of a burst, all of one size and one time, get their edits back after they were renamed.

The acceptance of the owner's list: 20 files of exactly one size and time, all renamed, names exchanged, the folder moved:
every edit at its right photo, none at another. Every photo here says in its own pixels which one it is."""
import builtins
from contextlib import closing
from dataclasses import replace
from itertools import count as counted
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QThreadPool  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import moved_photos, photo_prints  # noqa: E402
from tone_relay import edit_state  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, Signature, file_signature  # noqa: E402
from tone_relay.sidecar import find  # noqa: E402

STAMP, COUNT = 1_700_000_000 * 10**9, 20


def frame(path, number, size=(300, 420)):
    """An uncompressed TIFF: one size for every picture, as the RAW files of a burst. Its first pixel is its number."""
    pixels = np.random.default_rng(number).integers(0, 255, (*size, 3), np.uint8)
    pixels[0, 0] = number
    Image.fromarray(pixels).save(path)
    os.utime(path, ns=(STAMP, STAMP))
    return path


def number_of(path):
    with Image.open(path) as image:
        return image.getpixel((0, 0))[0]


def change_names(names, companions=False):
    """{path: new path}, all at once: also where the new name is another photo's until now. `companions`: with their files."""
    pairs = dict(names)
    if companions:
        for old, new in names.items():
            for ending in ('.xmp',):
                if old.with_name(old.name + ending).exists():
                    pairs[old.with_name(old.name + ending)] = new.with_name(new.name + ending)
    held = {old: old.rename(old.with_name(f'~{index}')) for index, old in enumerate(pairs)}
    for old, new in pairs.items():
        new.parent.mkdir(exist_ok=True, parents=True)
        held[old].rename(new)


def numbered(number):
    """file_signature on a drive whose numbers are given by `number()`."""
    def signature(path):
        stat = path.stat()
        made = Signature((stat.st_size, stat.st_mtime_ns))
        made.node = number()
        return made
    return signature


# A drive without numbers; one that gives another number at each look (some network drives); one that gives all files the same.
DRIVES = {'none': lambda: numbered(lambda: ''), 'never the same': lambda: numbered(lambda given=counted(1): str(next(given))),
          'all the same': lambda: numbered(lambda: '7')}


def exposure(value):
    plain = EditSettings()
    return replace(plain, grade=replace(plain.grade, exposure=value))


class Prints(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_only_three_small_places_are_read_and_they_tell_pictures_apart(self):
        head, piece = os.urandom(70_000), photo_prints.PIECE
        size = 9_000_000
        body = os.urandom(size - len(head))
        # as a RAF: one header for all, a filling at the end
        first, second = self.root / 'a.raf', self.root / 'b.raf'
        first.write_bytes(head + body[:-40_000] + bytes(40_000))
        second.write_bytes(head + body[::-1][:-40_000] + bytes(40_000))
        asked = []
        real = photo_prints._read
        with patch.object(photo_prints, '_read', lambda file, count: (asked.append((file.tell(), count)), real(file, count))[1]):
            one = photo_prints.fingerprint(first, size)
        self.assertEqual([count for _, count in asked], [piece] * 3)
        self.assertEqual(asked[0][0], 0)
        self.assertLess(asked[-1][0] + piece, size * .75)           # (never the end)
        two = photo_prints.fingerprint(second, size)
        self.assertNotEqual(one, two)
        self.assertFalse(photo_prints.same_picture(one, two))
        with open(first, 'r+b') as file:                            # the time in the header corrected
            file.seek(500)
            file.write(b'2026:12:30 10:00:00')
        self.assertNotEqual(photo_prints.fingerprint(first, size), one)
        self.assertTrue(photo_prints.same_picture(photo_prints.fingerprint(first, size), one))

    def test_small_files_and_files_that_change(self):
        a, b = self.root / 'a.jpg', self.root / 'b.jpg'
        a.write_bytes(b'x' * 1000)
        b.write_bytes(b'x' * 999 + b'y')
        self.assertFalse(photo_prints.same_picture(photo_prints.fingerprint(a, 1000), photo_prints.fingerprint(b, 1000)))
        self.assertEqual(photo_prints.fingerprint(a, 1000), photo_prints.fingerprint(a, 1000))
        with self.assertRaises(OSError):
            photo_prints.fingerprint(a, 1001)
        (self.root / 'none.jpg').write_bytes(b'')
        self.assertTrue(photo_prints.fingerprint(self.root / 'none.jpg', 0))


class Store(unittest.TestCase):
    """The catalog alone, without a window."""
    drive = None                    # one of DRIVES

    def setUp(self):
        if self.drive is not None:
            asked = DRIVES[self.drive]()
            self.enterContext(patch.object(edit_state, 'file_signature', asked))
            self.enterContext(patch('tone_relay.moved_search.file_signature', asked))
            self.enterContext(patch(f'{__name__}.file_signature', asked))
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')

    def burst(self, count=COUNT, edited=None, printed=True):
        paths = [frame(self.photos / f'DSCF{number:04d}.tif', number, (90, 120)) for number in range(count)]
        self.assertEqual(len({tuple(file_signature(path)) for path in paths}), 1)
        for path in paths if edited is None else paths[:edited]:
            self.save(path, number_of(path), printed)
        return paths

    def save(self, path, number, printed=True):
        signature = file_signature(path)
        self.store.save_many([(path, signature, time_ns(), exposure(number / 100))],
                             marks=[(path, signature, time_ns(), CatalogMark(number % 6, f'n{number}', 1))])
        if printed:
            self.store.make_prints({path: signature})

    def ask(self, paths, store=None, brought=None):
        """As the window asks: photos with a record in `back`, the others by themselves."""
        store = store or EditStore(self.store.location)             # (a new session)
        signatures = {path: file_signature(path) for path in paths}
        stored = store.read_many(paths)
        return store.find_moved({path: now for path, now in signatures.items() if path not in stored},
                                back={path: now for path, now in signatures.items() if path in stored}, brought=brought)

    def right(self, found, paths):
        for path in paths:
            number = number_of(path)
            self.assertIn(path, found)
            self.assertEqual((round(found[path].state.grade.exposure * 100), found[path].mark),
                             (number, CatalogMark(number % 6, f'n{number}', 1)))

    def test_all_renamed(self):
        paths = self.burst()
        new = {path: path.with_name(f'Alice-{(index * 7) % COUNT:02d}.tif') for index, path in enumerate(paths)}
        change_names(new)
        found, unsure = self.ask(new.values())
        self.assertEqual((len(found), unsure), (COUNT, 0))
        self.right(found, new.values())
        self.assertFalse(any(record.takes or record.there for record in found.values()))

    def test_names_exchanged_among_themselves(self):
        paths = self.burst()
        change_names({path: paths[(index * 3 + 1) % COUNT] for index, path in enumerate(paths)})
        stay = [path for index, path in enumerate(paths) if number_of(path) == index]
        found, unsure = self.ask(paths)
        self.assertEqual((set(found), unsure), (set(paths) - set(stay), 0))
        self.right(found, found)
        self.assertTrue(all(record.takes and record.there for record in found.values()))

    def test_the_folder_moved_and_the_names_exchanged_on_the_way(self):
        paths = self.burst()
        target = self.root / 'elsewhere'
        change_names({path: target / paths[(index + 5) % COUNT].name for index, path in enumerate(paths)})
        found, unsure = self.ask(sorted(target.iterdir()))
        self.assertEqual((len(found), unsure), (COUNT, 0))
        self.right(found, found)

    def test_the_folder_moved(self):
        self.burst()
        shutil.move(self.photos, self.root / 'elsewhere')
        found, unsure = self.ask(sorted((self.root / 'elsewhere').iterdir()))
        self.assertEqual((len(found), unsure), (COUNT, 0))
        self.right(found, found)

    def test_only_some_were_edited(self):
        paths = self.burst(edited=3)
        new = {path: path.with_name(f'r{index}.tif') for index, path in enumerate(paths)}
        change_names(new)
        found, unsure = self.ask(new.values())
        self.assertEqual(({number_of(path) for path in found}, unsure), ({0, 1, 2}, 0))     # (none of the others is unsure)
        self.right(found, found)

    def test_an_edited_and_an_unedited_photo_change_names(self):
        a, b = self.burst(count=2, edited=1)
        change_names({a: b, b: a})
        found, unsure = self.ask([a, b])
        self.assertEqual((set(found), unsure), ({a, b}, 0))
        self.right(found, [b])
        self.assertEqual((found[a].old, found[a].state, found[a].mark), ('', None, CatalogMark()))
        self.assertTrue(found[a].takes)

    def test_renumbered_by_one(self):
        """2 becomes 1, 3 becomes 2 ...: every photo but the last has a name another one had."""
        paths = self.burst()
        paths[0].unlink()
        change_names(dict(zip(paths[1:], paths)))
        found, unsure = self.ask(paths[:-1])
        self.assertEqual((len(found), unsure), (COUNT - 1, 0))
        self.right(found, found)

    def test_records_of_before_stay_as_they_were(self):
        """Without a fingerprint nothing is applied under another name, and by its name in another folder it is."""
        paths = self.burst(printed=False)
        new = {path: path.with_name(f'r{index}.tif') for index, path in enumerate(paths)}
        change_names(new)
        self.assertEqual(self.ask(new.values()), ({}, COUNT))
        change_names({path: old for old, path in new.items()})
        shutil.move(self.photos, self.root / 'elsewhere')
        found, unsure = self.ask(sorted((self.root / 'elsewhere').iterdir()))
        self.assertEqual((len(found), unsure), (COUNT, 0))

    def test_what_was_edited_before_gets_its_fingerprint_when_its_folder_is_open(self):
        paths = self.burst(printed=False, edited=5)
        store, signatures = EditStore(self.store.location), {path: file_signature(path) for path in paths}
        self.assertEqual(set(store.unprinted(signatures)), set(paths[:5]))
        single = frame(self.photos / 'single.tif', 77, (50, 60))
        self.save(single, 77, printed=False)
        signatures[single] = file_signature(single)
        self.assertEqual(set(store.unprinted(signatures)), set(paths[:5]))      # (nothing here can be taken for it)
        store.make_prints({path: signatures[path] for path in paths[:5]})
        self.assertEqual(store.unprinted(signatures), [])
        new = {path: path.with_name(f'r{index}.tif') for index, path in enumerate(paths)}
        change_names(new)
        found, unsure = self.ask(new.values())
        self.assertEqual((len(found), unsure), (5, 0))
        self.right(found, found)

    def test_two_files_with_the_same_content_stay_unsure(self):
        a, _ = self.burst(count=2, edited=1)
        twin = Path(shutil.copy2(a, self.photos / 'twin.tif'))
        change_names({a: a.with_name('x.tif'), twin: twin.with_name('y.tif')})
        self.assertEqual(self.ask([self.photos / 'x.tif', self.photos / 'y.tif']), ({}, 2))

    def test_a_copy_is_not_a_move(self):
        a, b = self.burst(count=2)
        twin = Path(shutil.copy2(a, self.photos / 'twin.tif'))
        self.assertEqual(self.ask([a, b, twin]), ({}, 0))

    def test_a_corrected_clock_is_not_another_photo(self):
        """exiftool -P -DateTimeOriginal+=1 on a burst: other files with other headers, their size and time as before."""
        paths = []
        for number in range(3):
            path = self.photos / f'{number}.raf'
            path.write_bytes(b'H' * 70_000 + np.random.default_rng(number).bytes(600_000))
            os.utime(path, ns=(STAMP, STAMP))
            self.save(path, number)
            paths.append(path)
        for path in paths:
            data = bytearray(path.read_bytes())
            data[100:104] = b'2027'
            other = path.with_name('other')
            other.write_bytes(data)
            os.utime(other, ns=(STAMP, STAMP))
            os.replace(other, path)
        self.assertEqual(self.ask(paths), ({}, 0))
        self.assertEqual(self.ask(paths), ({}, 0))
        change_names({path: path.with_name(f'r{index}.raf') for index, path in enumerate(paths)})
        found, unsure = self.ask(sorted(self.photos.iterdir()))     # (and renamed after that)
        self.assertEqual((len(found), unsure), (3, 0))
        for path, record in found.items():
            self.assertEqual(round(record.state.grade.exposure * 100), int(path.stem[1:]))

    def test_an_edit_by_an_earlier_version_takes_the_fingerprint_out_of_the_game(self):
        """3.1.0 stores edits and knows nothing of the table. Whether they were made for this file, nobody can say."""
        a, b = self.burst(count=2)
        with closing(sqlite3.connect(self.store.location)) as db, db:
            db.execute('UPDATE edits SET revision = ? WHERE path = ?', (time_ns() + 10**9, str(a)))
        store = EditStore(self.store.location)
        self.assertEqual(store.unprinted({path: file_signature(path) for path in (a, b)}), [a])
        change_names({a: b, b: a})
        found, unsure = self.ask([a, b])
        self.assertNotIn(a, [Path(record.old) for record in found.values()])

    def test_one_photo_of_an_exchange_opened_alone_and_the_other_later(self):
        """The record that gives way is kept until its own photo comes."""
        a, b = self.burst(count=2)
        change_names({a: b, b: a})
        found, _ = self.ask([a])
        self.right(found, [a])
        store = EditStore(self.store.location)
        store.bind({a: found[a].own})                               # (as the window does when it applies them)
        store.save_many([(a, file_signature(a), time_ns(), found[a].state)],
                        marks=[(a, file_signature(a), time_ns(), found[a].mark)])
        self.assertEqual(self.ask([a]), ({}, 0))                    # (it has its own now)
        found, unsure = self.ask([b])
        self.assertEqual(unsure, 0)
        self.right(found, [b])
        self.assertTrue(found[b].kept)
        store = EditStore(self.store.location)
        store.note_moved({}, kept={(found[b].kept, found[b].old): b})
        with closing(sqlite3.connect(store.location)) as db:
            self.assertEqual(db.execute('SELECT became FROM left_records').fetchall(), [(str(b),)])

    def test_a_folder_put_back_from_a_backup_is_read_once(self):
        """Every file has another number then. They are what they were, and are not read at each opening."""
        paths = self.burst()
        shutil.copytree(self.photos, self.root / 'backup')          # (copy2: the times stay)
        shutil.rmtree(self.photos)
        shutil.move(self.root / 'backup', self.photos)
        real, read = photo_prints.fingerprint, []
        with patch.object(photo_prints, 'fingerprint', lambda path, size: (read.append(path), real(path, size))[1]):
            self.assertEqual(self.ask(paths), ({}, 0))
            self.assertEqual(len(read), COUNT)
            self.assertEqual(self.ask(paths), ({}, 0))
            self.assertEqual(len(read), COUNT)

    def opened(self, work):
        """The photos that were opened, by whatever way, while `work` ran."""
        real, names = builtins.open, []

        def noted(file, *arguments, **options):
            if str(file).startswith(str(self.photos)):
                names.append(Path(file).name)
            return real(file, *arguments, **options)
        with patch.object(builtins, 'open', noted), patch('io.open', noted):
            work()
        return names

    def test_no_photo_is_opened_where_no_two_have_one_size_and_time(self):
        """Edited or not, renamed, put back from a backup: size and time say enough, as before 3.2."""
        paths = [frame(self.photos / f'{number:02d}.tif', number, (90, 120)) for number in range(12)]
        for number, path in enumerate(paths):
            os.utime(path, ns=(STAMP + number * 10**9, STAMP + number * 10**9))
            if number < 6:
                self.save(path, number)
        self.assertEqual(self.opened(lambda: self.assertEqual(self.ask(paths), ({}, 0))), [])
        shutil.copytree(self.photos, self.root / 'backup')
        shutil.rmtree(self.photos)
        shutil.move(self.root / 'backup', self.photos)              # (every file another number)
        self.assertEqual(self.opened(lambda: self.assertEqual(self.ask(paths), ({}, 0))), [])
        new = {path: path.with_name(f'r{path.name}') for path in paths}
        change_names(new)
        found = {}
        self.assertEqual(self.opened(lambda: found.update(self.ask(new.values())[0])), [])
        self.assertEqual({path.name for path in found}, {f'r{number:02d}.tif' for number in range(6)})
        store = EditStore(self.store.location)
        signatures = {path: file_signature(path) for path in new.values()}
        self.assertEqual(self.opened(lambda: self.assertEqual(store.unprinted(signatures), [])), [])
        self.assertEqual(len(self.opened(lambda: store.content(next(iter(new.values()))))), 1)     # (it would be noticed)

    def test_nothing_is_read_where_nothing_has_happened(self):
        paths = self.burst(edited=10)
        with patch.object(photo_prints, 'fingerprint', side_effect=AssertionError('read')):
            self.assertEqual(self.ask(paths), ({}, 0))
            self.assertEqual(EditStore(self.store.location).doubtful({path: file_signature(path) for path in paths}), {})

    def test_where_numbers_do_not_stay_with_their_files_the_files_are_read(self):
        """A memory card (FAT): the numbers of two files that changed names can be the ones these names had."""
        a, b = self.burst(count=2)
        change_names({a: b, b: a})
        with closing(sqlite3.connect(self.store.location)) as db, db:       # (as if they were)
            for path in (a, b):
                db.execute('UPDATE photo_prints SET node = ? WHERE path = ?', (file_signature(path).node, str(path)))
        self.assertEqual(self.ask([a, b]), ({}, 0))
        store = EditStore(self.store.location)
        store.numbers_stay = lambda folder: False
        found, _ = self.ask([a, b], store)
        self.right(found, [a, b])

    def test_a_number_given_out_again_gives_nobody_another_photos_edits(self):
        """A is deleted and another photo comes under its name; the file system gives it the number A had (`node` equal, size
        and time as well). Nothing of A is applied to it or to any other, and A's edits still find A."""
        a, b = self.burst(count=2)
        kept = Path(shutil.copy2(a, self.root / 'a.tif'))
        store, number = EditStore(self.store.location), file_signature(a).node
        store.content(a, file_signature(a))                         # (read in this session already)
        os.replace(frame(self.photos / 'c.tif', 9, (90, 120)), a)
        real = file_signature

        def reused(path):
            signature = real(path)
            if path == a:
                signature.node = number
            return signature
        with patch.object(edit_state, 'file_signature', reused), patch('tone_relay.moved_search.file_signature', reused), \
                patch(f'{__name__}.file_signature', reused):
            self.assertEqual(self.ask([a, b], store), ({}, 0))      # (as 3.1.0: nothing says that it is another)
            moved = self.photos / 'd.tif'
            a.rename(moved)                                         # the other photo, under a new name: not A's edits
            self.assertEqual(self.ask([moved, b], store), ({}, 0))
            kept.rename(self.photos / 'e.tif')
            found, unsure = self.ask([moved, b, self.photos / 'e.tif'], store)
            self.assertEqual((set(found), unsure), ({self.photos / 'e.tif'}, 0))
            self.right(found, found)

    def test_a_new_file_has_another_number_even_when_the_system_gives_the_old_one_again(self):
        path = self.photos / 'x.raf'
        seen = set()
        for number in range(40):
            path.write_bytes(bytes([number]) * 1000)
            os.utime(path, ns=(STAMP, STAMP))
            seen.add(file_signature(path).node)
            path.unlink()
        self.assertEqual(len(seen), 40)

    def test_edits_that_came_in_a_settings_file_are_not_called_lost(self):
        """Renamed with their files, stored before 3.2: which records they had is not known, and does not matter."""
        paths = self.burst(count=4, printed=False)
        new = {path: path.with_name(f'r{index}.tif') for index, path in enumerate(paths)}
        change_names(new)
        self.assertEqual(self.ask(new.values(), brought=dict.fromkeys(new.values(), False)), ({}, 0))

    def test_a_catalog_that_may_only_be_read_and_has_no_such_table(self):
        self.burst(count=3)
        with closing(sqlite3.connect(self.store.location)) as db, db:
            for name, _ in photo_prints.TABLES:
                db.execute(f'DROP TABLE {name}')
        real = sqlite3.connect
        with patch('tone_relay.edit_state.sqlite3.connect', lambda location, **options: real(
                f'file:{location}?mode=ro', uri=True, **options)):
            store = EditStore(self.store.location)
            self.assertFalse(store.has_prints)
            paths = sorted(self.photos.iterdir())
            self.assertEqual(len(store.read_many(paths)), 3)
            self.assertEqual(self.ask(paths, store), ({}, 0))
            self.assertEqual(store.unprinted({path: file_signature(path) for path in paths}), [])

    def test_the_daily_copy_and_the_repair_bring_them_back(self):
        paths = self.burst()
        self.assertIsNotNone(self.store.backup('2026-12-01'))
        self.store.location.write_bytes(b'junk' * 3000)
        store = EditStore(self.store.location)
        self.assertIsNotNone(store.recovered)
        new = {path: path.with_name(f'r{index}.tif') for index, path in enumerate(paths)}
        change_names(new)
        found, unsure = self.ask(new.values())
        self.assertEqual((len(found), unsure), (COUNT, 0))
        self.right(found, new.values())


class SettingsLeftBehind(unittest.TestCase):
    """Two records of one size and time, both files gone: the one whose settings file is still there was the photo's last place."""

    def found(self, ending, beside):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            store = EditStore(root / 'c.sqlite3')
            for value, stem in ((.1, 'a'), (.2, 'b')):
                path = root / f'{stem}{ending}'
                path.write_bytes(bytes(5000))
                os.utime(path, ns=(10**18, 10**18))
                store.save_many([(path, file_signature(path), 10**18, exposure(value))])
            (root / f'a{ending}').rename(root / f'n{ending}')
            (root / f'b{ending}').unlink()
            (root / beside).write_text('<x/>')
            new = root / f'n{ending}'
            found, unsure = store.find_moved({new: file_signature(new)})
            return [Path(record.old).name for record in found.values()], unsure

    def test_name_xmp_is_not_that_of_an_ori_or_a_dng(self):
        self.assertEqual(self.found('.raf', 'a.xmp'), (['a.raf'], 0))
        for ending in ('.ori', '.ORI', '.dng'):
            with self.subTest(ending):
                self.assertEqual(self.found(ending, f'a{ending}.xmp'), ([f'a{ending}'], 0))
                self.assertEqual(self.found(ending, 'a.xmp'), ([], 1))      # (NAME.xmp is of NAME.ORF, another photo)


class WithoutNumbers(Store):
    """The same on a drive that has no numbers for its files."""
    drive = 'none'

    # What these say is about numbers.
    test_nothing_is_read_where_nothing_has_happened = test_a_folder_put_back_from_a_backup_is_read_once = None
    test_a_number_given_out_again_gives_nobody_another_photos_edits = None
    test_a_new_file_has_another_number_even_when_the_system_gives_the_old_one_again = None
    test_where_numbers_do_not_stay_with_their_files_the_files_are_read = None


class OtherNumbersEachTime(WithoutNumbers):
    drive = 'never the same'


class OneNumberForAll(WithoutNumbers):
    """The worst a drive can do: no exchange is noticed on it. No edit goes to a wrong photo by it, and what was renamed or moved
    is found: that does not go by numbers."""
    drive = 'all the same'

    def nothing_more_wrong(self, paths, names):
        change_names(names)
        self.assertEqual(self.ask(paths), ({}, 0))

    def test_names_exchanged_among_themselves(self):
        paths = self.burst()
        self.nothing_more_wrong(paths, {path: paths[(index * 3 + 1) % COUNT] for index, path in enumerate(paths)})

    def test_an_edited_and_an_unedited_photo_change_names(self):
        a, b = self.burst(count=2, edited=1)
        self.nothing_more_wrong([a, b], {a: b, b: a})

    test_renumbered_by_one = test_one_photo_of_an_exchange_opened_alone_and_the_other_later = None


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
        self.photos.mkdir()
        self.asked, self.told, self.answer = [], [], True
        cls = desktop.MainWindow
        self.enterContext(patch.object(cls, '_ask_moved', lambda w, found, doubt: (
            self.asked.append(({path.name: record.old and Path(record.old).name for path, record in found.items()}, doubt)),
            self.answer)[1]))
        self.enterContext(patch.object(cls, '_tell_unsure', lambda w, count: self.told.append(count)))
        self.enterContext(patch.object(cls, '_alert', lambda w, title, error: self.fail(f'{title}: {error}')))
        self.enterContext(patch.object(cls, '_ask_sidecar', lambda w, shot: self.fail('asked about a settings file')))
        self.enterContext(patch.object(cls, '_ask_gone', lambda w, count: self.fail('asked about files that are gone')))
        self.enterContext(patch.object(cls, '_ask_changed', lambda w, text: self.fail('asked about a changed photo')))
        self.enterContext(patch.object(moved_photos, 'PRINTS_AFTER', 60))

    def wait(self, predicate, message, seconds=90):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def window(self, choice=None, beside=True):
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('xmp/auto', beside)
        if choice:
            settings.setValue('catalog/moved', choice)
        w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder / 'data'))
        self.addCleanup(self.let_go, w)
        w.show()
        return w

    def open(self, w, folder=None):
        count = sum(path.suffix == '.tif' for path in (folder or self.photos).iterdir())
        w.browse_folder(folder or self.photos)
        self.wait(lambda: len(w.photos) == count and w.folder == (folder or self.photos), 'folder')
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

    def settled(self, w):
        quiet = lambda: not (w.jobs or w.preview_running or w.pending_saves or w.pending_marks or w.sidecar_waiting
                             or w.sidecar_busy or w.prints_waiting or w.prints_job is not None or w.save_timer.isActive())
        self.wait(quiet, 'settled')
        end = monotonic() + .25
        while monotonic() < end:
            self.app.processEvents()
        self.wait(quiet, 'settled')

    def edit_all(self, w, some=None):
        for shot in w.photos if some is None else w.photos[:some]:
            number = number_of(shot.path)
            change = self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=(number + 1) / 100),
                                                    catalog_mark=CatalogMark(number % 6, f'n{number}'))
            shot.settings_ready = True
            w._record_edit('曝光度', [change])
            w._marks_changed([shot])
        self.settled(w)

    def session(self, count=COUNT, beside=True, some=None):
        """A first session: every frame edited, each in another way."""
        paths = [frame(self.photos / f'DSCF{number:04d}.tif', number, (40, 60)) for number in range(count)]
        w = self.open(self.window(beside=beside))
        self.edit_all(w, some)
        self.close(w)
        self.assertEqual((self.asked, self.told), ([], []))
        self.edited = count if some is None else some
        return paths

    def wrong(self, w):
        """The photos that show what is not theirs."""
        return {shot.path.name: (number, shot.grade.exposure, shot.catalog_mark) for shot in w.photos
                if (round(shot.grade.exposure * 100), shot.catalog_mark) != (
                    (number + 1, CatalogMark(number % 6, f'n{number}')) if (number := number_of(shot.path)) < self.edited
                    else (0, CatalogMark()))}

    def beside_right(self, folder=None, along=False):
        """The settings files say what the photos have. (`along`: one that was renamed with its photo is right as it is, and
        has the photo's former name in its note until the next edit, as in 3.1.0.)"""
        for path in (folder or self.photos).glob('*.tif'):
            opened, number = find(path), number_of(path)
            if opened is None:
                self.assertGreaterEqual(number, self.edited)
            else:
                self.assertEqual(round(opened.contents.state.grade.exposure * 100), number + 1 if number < self.edited else 0)
                if not along:
                    self.assertEqual(opened.contents.photo, path.name)

    def again(self, folder=None, beside=True):
        """The next session: all is right and nothing is asked."""
        asked, told = len(self.asked), len(self.told)
        w = self.open(self.window(beside=beside), folder)
        self.assertEqual((self.wrong(w), len(self.asked), len(self.told)), ({}, asked, told))
        self.close(w)

    def test_all_renamed(self):
        for beside in (False, True):
            with self.subTest(beside=beside):
                shutil.rmtree(self.folder / 'data', ignore_errors=True)
                for path in self.photos.iterdir():
                    path.unlink()
                self.asked.clear()
                paths = self.session(beside=beside)
                change_names({path: path.with_name(f'Alice-{(index * 7) % COUNT:02d}.tif') for index, path in enumerate(paths)})
                w = self.open(self.window(beside=beside))
                self.assertEqual((self.wrong(w), len(self.asked), self.told), ({}, 1, []))
                self.assertEqual(len(self.asked[0][0]), COUNT)
                self.close(w)
                if beside:
                    self.beside_right()
                    self.assertEqual(len(list(self.photos.glob('*.xmp'))), COUNT)
                self.again(beside=beside)

    def test_names_exchanged(self):
        """With the settings files left where they were, along with the photos, and without any."""
        for beside, along in ((False, False), (True, False), (True, True)):
            with self.subTest(beside=beside, along=along):
                shutil.rmtree(self.folder / 'data', ignore_errors=True)
                for path in self.photos.iterdir():
                    path.unlink()
                self.asked.clear()
                paths = self.session(beside=beside)
                change_names({path: paths[(index + 1) % COUNT] for index, path in enumerate(paths)}, companions=along)
                w = self.open(self.window(beside=beside))
                self.assertEqual((self.wrong(w), len(self.asked), self.told), ({}, 1, []))
                self.assertEqual(len(self.asked[0][0]), COUNT)
                self.close(w)
                if beside:
                    self.beside_right(along=along)
                self.again(beside=beside)

    def test_an_edited_and_an_unedited_photo_change_names(self):
        a, b, _ = self.session(count=3, some=1)
        change_names({a: b, b: a})
        w = self.open(self.window())
        self.assertEqual((self.wrong(w), self.told), ({}, []))
        self.assertEqual(self.asked, [({a.name: '', b.name: a.name}, '')])
        self.assertFalse(w.photo_index[a].edited)
        self.close(w)
        self.beside_right()
        self.again()

    def test_the_folder_moved(self):
        """Along with the settings files, without them, and the names exchanged on the way with the files left at theirs."""
        for index, kind in enumerate(('with', 'without', 'exchanged')):
            with self.subTest(kind):
                shutil.rmtree(self.folder / 'data', ignore_errors=True)
                self.photos = self.folder / f'photos{index}'
                self.photos.mkdir()
                self.asked.clear()
                paths = self.session()
                if kind == 'without':
                    for file in self.photos.glob('*.xmp'):
                        file.unlink()
                if kind == 'exchanged':
                    change_names({path: paths[(index + 1) % COUNT] for index, path in enumerate(paths)})
                target = self.folder / f'elsewhere{index}'
                shutil.move(self.photos, target)
                w = self.open(self.window(), target)
                self.assertEqual((self.wrong(w), self.told), ({}, []))
                self.assertEqual(len(self.asked), 0 if kind == 'with' else 1)
                self.close(w)
                self.beside_right(target)
                self.again(target)

    def test_undo_brings_the_question_back_and_no_is_no(self):
        paths = self.session(count=4)
        change_names({paths[0]: paths[1], paths[1]: paths[0]})
        self.answer = False
        w = self.open(self.window())
        self.assertEqual((set(self.wrong(w)), len(self.asked)), ({paths[0].name, paths[1].name}, 1))
        self.close(w)
        self.answer = True
        w = self.open(self.window())
        self.assertEqual((self.wrong(w), len(self.asked)), ({}, 2))
        w._undo()
        self.settled(w)
        self.assertEqual(set(self.wrong(w)), {paths[0].name, paths[1].name})
        self.close(w)
        w = self.open(self.window())
        self.assertEqual((self.wrong(w), len(self.asked)), ({}, 3))
        w._undo()
        w._redo()
        self.settled(w)
        self.close(w)
        self.again()
        self.beside_right()

    def test_always_and_never(self):
        paths = self.session(count=4)
        change_names({paths[0]: paths[1], paths[1]: paths[0]})
        w = self.open(self.window('never'))
        self.assertEqual((set(self.wrong(w)), self.asked), ({paths[0].name, paths[1].name}, []))
        w._set_moved_choice('always')
        self.settled(w)
        self.assertEqual((self.wrong(w), self.asked), ({}, []))
        self.close(w)
        self.again()

    def test_no_holds_for_the_session(self):
        paths = self.session(count=4)
        change_names({paths[0]: paths[1], paths[1]: paths[0]})
        self.answer = False
        w = self.open(self.window())
        self.open(w)
        self.open(w)
        self.assertEqual((set(self.wrong(w)), len(self.asked)), ({paths[0].name, paths[1].name}, 1))

    def test_exchanged_while_the_folder_is_open(self):
        """The photo on the screen, its thumbnail and its steps of the history are those of the photo that had the name."""
        paths = [frame(self.photos / f'DSCF{number:04d}.tif', number, (40, 60)) for number in range(4)]
        w = self.open(self.window())
        self.edited = 4
        self.edit_all(w)
        w.list.setCurrentRow(0)
        w._set_gallery(False)
        self.wait(lambda: w.current is not None and w.current.photo is not None and w.current.path == paths[0], 'photo')
        self.settled(w)
        change_names({paths[0]: paths[1], paths[1]: paths[0]})
        self.open(w)
        self.assertEqual((self.wrong(w), len(self.asked)), ({}, 1))
        w._set_gallery(False)
        shot = w.photo_index[paths[0]]
        w.list.setCurrentItem(shot.entry)
        self.wait(lambda: w.current is shot and shot.photo is not None, 'the photo, read again')
        self.assertEqual(round(shot.photo.image[0, 0, 0] / 257), 1)
        for _ in range(12):                             # the steps of before are of the other photos
            w._undo()
        self.settled(w)
        self.close(w)
        w = self.open(self.window())
        self.assertEqual(self.wrong(w).keys() & {paths[0].name, paths[1].name}, set())      # (the other two were undone)

    def test_the_words_have_their_languages(self):
        from tone_relay import i18n
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        texts = ('其中 3 張沒有編輯過，現在顯示的是之前同名照片的編輯，會拿掉。', 'DSCF0001.RAF（沒有編輯過）',
                 '這些照片的檔案大小和時間與另一張完全相同（連拍的未壓縮 RAW 常會這樣）。3.2 之前存的編輯沒有記下照片的內容，'
                 '內容也相同的檔案則無從分辨，改名之後就認不出來。把檔名改回原來的名稱，之前的編輯就會回來。')
        i18n.set_language('en')
        for text in texts:
            self.assertNotRegex(i18n.tr(text), '[\u3400-\u9fff]')
        i18n.set_language('zh-Hans')
        for text in texts:
            self.assertNotEqual(i18n.tr(text), text)


class WindowWithoutNumbers(Window):
    """On a drive without numbers for its files."""
    drive = 'none'

    def setUp(self):
        super().setUp()
        asked = DRIVES[self.drive]()
        for place in ('tone_relay.edit_state', 'tone_relay.moved_search', 'tone_relay.desktop'):
            self.enterContext(patch(f'{place}.file_signature', asked))

    # (nothing of a drive in them)
    test_the_words_have_their_languages = test_always_and_never = None


class WindowOtherNumbersEachTime(WindowWithoutNumbers):
    drive = 'never the same'


if __name__ == '__main__':
    unittest.main()
