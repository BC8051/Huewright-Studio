"""Import from a memory card (3.2, orders 4-7): the engine, without a window."""
import errno
import hashlib
from datetime import datetime, timedelta
from io import BytesIO
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from tone_relay import card_import, card_journal, sidecar
from tone_relay.card_import import Choice, MAIN, SECOND, make_plan, recover, refusal, run, scan
from tone_relay.card_journal import Busy, Journal
from tone_relay.file_names import NameRule, Part

ROOT = Path(__file__).resolve().parents[1]
BEGUN = datetime(2026, 12, 15, 10, 0, 0)
ORIGINAL = NameRule((Part('original'),), use_changed=True)


def photo(path, number, taken=None, *, dated=True, size=0):
    """A JPEG with its time; `number` makes its content."""
    taken = taken or BEGUN + timedelta(minutes=number)
    path.parent.mkdir(parents=True, exist_ok=True)
    data, exif = BytesIO(), Image.Exif()
    if dated:
        exif.get_ifd(0x8769)[36867] = taken.strftime('%Y:%m:%d %H:%M:%S')
    Image.new('RGB', (48, 32), (number * 7 % 256, number * 3 % 256, 90)).save(data, 'JPEG', exif=exif)
    write(path, data.getvalue() + bytes([number % 251]) * size, taken)
    return path


def write(path, data, taken=BEGUN):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (taken.timestamp(), taken.timestamp()))
    return path


def raw(path, number, size=300_000):
    """Not a real RAW file: its ending is all the import looks at, its time is that of the file."""
    return write(path, b'RAW %06d ' % number + bytes([number % 251]) * size + b' %06d' % number, BEGUN + timedelta(minutes=number))


def content(folder):
    """name below the folder -> SHA-256"""
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(folder).rglob('*')) if path.is_file()}


def state(folder):
    """Everything of a folder that can be seen from outside: names, sizes, times, content, permissions."""
    seen = {}
    for path in sorted((Path(folder), *Path(folder).rglob('*'))):
        entry = path.stat()
        seen[path.relative_to(folder).as_posix()] = (
            entry.st_size, entry.st_mtime_ns, entry.st_ctime_ns, entry.st_mode, entry.st_ino,
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else '')
    return seen


class CardImport32Tests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.card, self.target, self.second = (self.base / name for name in ('card', 'photos', 'backup'))
        for each in (self.card / 'DCIM', self.target, self.second):
            each.mkdir(parents=True)

    def choice(self, **more):
        more.setdefault('role', '初音')
        return Choice(**{'source': self.card, 'target': self.target, **more})

    def journal(self):
        return Journal(self.base / 'data' / 'card-import.sqlite3')

    def run_it(self, choice=None, stopped=lambda: False, report=lambda event: None):
        choice = choice or self.choice()
        with self.journal() as journal:
            return run(scan(choice.source), choice, journal, stopped, report)

    def plan(self, choice=None):
        choice = choice or self.choice()
        with self.journal() as journal:
            return make_plan(scan(choice.source), choice, journal)

    def names(self, plan):
        return {row.item.path.relative_to(self.card / 'DCIM').as_posix(): row.name for row in plan.rows}

    def burst(self, count=4, folder='100_FUJI', first=1):
        for number in range(first, first + count):
            photo(self.card / f'DCIM/{folder}/DSCF{number:04}.JPG', number)

    def nothing_half(self):
        """No temporary file is left, and nothing is under way in the journal."""
        for place in (self.target, self.second):
            self.assertEqual([path.name for path in place.rglob('*.part')], [])
        with self.journal() as journal:
            self.assertEqual(journal.unfinished(), [])

    # ---- names ----
    def test_date_role_and_number_in_the_order_of_taking(self):
        photo(self.card / 'DCIM/100_FUJI/DSCF9999.JPG', 1)
        photo(self.card / 'DCIM/101_FUJI/DSCF0001.JPG', 2)              # (the counter of the camera has started again)
        photo(self.card / 'DCIM/100_FUJI/DSCF0002.JPG', 3, datetime(2026, 12, 16, 9, 0))
        plan = self.plan()
        self.assertEqual(self.names(plan), {'100_FUJI/DSCF9999.JPG': '20261215_初音_001.JPG', '101_FUJI/DSCF0001.JPG': '20261215_初音_002.JPG',
                                            '100_FUJI/DSCF0002.JPG': '20261216_初音_003.JPG'})
        self.assertEqual(list(self.target.iterdir()), [])               # (a plan makes nothing)
        result = self.run_it()
        self.assertEqual((result.copied, result.left, result.failed), (3, 0, []))
        self.assertEqual(sorted(content(self.target)), sorted(row.name for row in plan.rows))
        self.nothing_half()

    def test_all_files_of_a_shot_get_one_name(self):
        folder = self.card / 'DCIM/100_FUJI'
        photo(folder / 'DSCF0278.JPG', 1)
        raw(folder / 'DSCF0278.RAF', 1)
        write(folder / 'DSCF0278.xmp', b'<x:xmpmeta xmlns:x="adobe:ns:meta/"/>')
        write(folder / 'DSCF0278.JPG.xmp', b'<x:xmpmeta  xmlns:x="adobe:ns:meta/"/>')
        photo(folder / 'DSCF0279.JPG', 2)
        write(folder / 'DSCF0300.xmp', b'<x/>')                         # (of no photo: it stays, and is counted)
        found = scan(self.card)
        self.assertEqual(found.others['.XMP'], 1)
        result = self.run_it(self.choice(second=self.second))
        self.assertEqual(result.left, 0)
        names = ['20261215_初音_001.JPG', '20261215_初音_001.JPG.xmp', '20261215_初音_001.RAF', '20261215_初音_001.xmp',
                 '20261215_初音_002.JPG']
        self.assertEqual(sorted(content(self.target)), names)
        self.assertEqual(content(self.target), content(self.second))
        self.assertEqual((self.target / names[3]).read_bytes(), (folder / 'DSCF0278.xmp').read_bytes())
        self.assertEqual([path.name for path in sidecar.companions(self.target / names[0])], [names[1]])

    def test_the_settings_beside_a_raw_are_found_under_its_new_name(self):
        """Written by the program for DSCF0278.RAF, with that name in it: they are those of the renamed photo."""
        from tone_relay.adobe import EditSettings
        from dataclasses import replace
        path = raw(self.card / 'DCIM/100_FUJI/DSCF0278.RAF', 1)
        settings = EditSettings()
        settings = replace(settings, grade=replace(settings.grade, exposure=.75))
        sidecar.write(sidecar.Record(path, settings), sidecar.Ledger(self.base / 'ledger.sqlite3'))
        before = state(self.card)
        self.assertEqual(self.run_it().left, 0)
        self.assertEqual(state(self.card), before)
        found = sidecar.find(self.target / '20261215_初音_001.RAF')
        self.assertIsNotNone(found)
        self.assertAlmostEqual(found.contents.state.grade.exposure, .75)

    def test_two_folders_with_equal_names(self):
        photo(self.card / 'DCIM/100_FUJI/DSCF0001.JPG', 1)
        photo(self.card / 'DCIM/101_FUJI/DSCF0001.JPG', 2)
        raw(self.card / 'DCIM/101_FUJI/DSCF0001.RAF', 2)
        plan = self.plan(self.choice(rule=ORIGINAL))
        self.assertEqual(self.names(plan), {'100_FUJI/DSCF0001.JPG': 'DSCF0001.JPG', '101_FUJI/DSCF0001.JPG': 'DSCF0001_02.JPG',
                                            '101_FUJI/DSCF0001.RAF': 'DSCF0001_02.RAF'})
        self.assertEqual(self.run_it(self.choice(rule=ORIGINAL)).left, 0)
        self.assertEqual((self.target / 'DSCF0001_02.JPG').read_bytes(), (self.card / 'DCIM/101_FUJI/DSCF0001.JPG').read_bytes())

    def test_nothing_that_is_there_is_written_over(self):
        self.burst(2)
        mine = write(self.target / 'DSCF0001.JPG', b'another photo')
        other = write(self.second / 'DSCF0002.xmp', b'settings of another photo')
        result = self.run_it(self.choice(rule=ORIGINAL, second=self.second))
        self.assertEqual(result.left, 0)
        self.assertEqual((mine.read_bytes(), other.read_bytes()), (b'another photo', b'settings of another photo'))
        self.assertEqual(sorted(content(self.target)), ['DSCF0001.JPG', 'DSCF0001_02.JPG', 'DSCF0002_02.JPG'])
        self.assertEqual(sorted(content(self.second)), ['DSCF0001_02.JPG', 'DSCF0002.xmp', 'DSCF0002_02.JPG'])

    def test_the_numbers_go_on_behind_those_of_the_first_card(self):
        self.burst(3)
        self.run_it()
        other = self.base / 'other'
        for number in (7, 8):
            photo(other / f'DCIM/100_FUJI/DSCF{number:04}.JPG', number)
        plan = self.plan(self.choice(source=other))
        self.assertEqual((plan.first, [row.name for row in plan.rows]), (4, ['20261215_初音_004.JPG', '20261215_初音_005.JPG']))
        plan = self.plan(self.choice(source=other, go_on=False))
        self.assertEqual((plan.first, [row.name for row in plan.rows]), (None, ['20261215_初音_001_02.JPG', '20261215_初音_002_02.JPG']))
        plan = self.plan(self.choice(source=other, role='綾波'))          # (another role is another series)
        self.assertEqual([row.name for row in plan.rows], ['20261215_綾波_001.JPG', '20261215_綾波_002.JPG'])

    def test_folders_by_date(self):
        photo(self.card / 'DCIM/100_FUJI/DSCF0001.JPG', 1)
        photo(self.card / 'DCIM/100_FUJI/DSCF0002.JPG', 2, datetime(2026, 12, 16, 9, 0))
        result = self.run_it(self.choice(folders='YYYY/YYYY-MM-DD', second=self.second))
        self.assertEqual(result.folders, ['2026/2026-12-15', '2026/2026-12-16'])
        self.assertEqual(sorted(content(self.target)), ['2026/2026-12-15/20261215_初音_001.JPG', '2026/2026-12-16/20261216_初音_002.JPG'])
        self.assertEqual(content(self.target), content(self.second))

    def test_a_photo_without_a_time_has_that_of_its_file(self):
        photo(self.card / 'DCIM/100_FUJI/DSCF0001.JPG', 5, dated=False)
        self.assertEqual(self.names(self.plan()), {'100_FUJI/DSCF0001.JPG': '20261215_初音_001.JPG'})

    def test_the_time_of_the_file_is_kept(self):
        self.burst(1)
        self.run_it()
        copy, = self.target.iterdir()
        self.assertEqual(copy.stat().st_mtime_ns, (self.card / 'DCIM/100_FUJI/DSCF0001.JPG').stat().st_mtime_ns)

    def test_what_is_no_photo_is_counted_and_what_the_system_made_is_not_seen(self):
        self.burst(1)
        for name in ('DCIM/100_FUJI/DSCF0002.MOV', 'DCIM/100_FUJI/._DSCF0001.JPG', '.Trashes/501/DSCF0009.JPG',
                     'System Volume Information/DSCF0008.JPG', 'DCIM/100_FUJI/DSCF0003.MOV', 'FOUND.000/FILE0000.CHK'):
            write(self.card / name, b'x')
        found = scan(self.card)
        self.assertEqual([path.name for path in found.items], ['DSCF0001.JPG'])
        self.assertEqual(found.others, {'.MOV': 2, '.CHK': 1})

    # ---- the card ----
    def test_nothing_on_the_card_is_touched(self):
        """In a process of its own that is told of every file it opens, makes, changes, renames or removes (`sys.addaudithook`):
        the listing of the card is the same before and after, and no file of it was opened for anything but reading."""
        self.burst(3)
        raw(self.card / 'DCIM/100_FUJI/DSCF0001.RAF', 1)
        write(self.card / 'DCIM/100_FUJI/DSCF0001.xmp', b'<x/>')
        before = state(self.card)
        report = self.audited()
        self.assertEqual(state(self.card), before)
        self.assertEqual(report['left'], 0)
        self.assertGreater(report['read'], 5)
        self.assertEqual(report['bad'], [])
        self.assertEqual(len(content(self.target)), 5)
        self.assertEqual(content(self.target), content(self.second))

    def audited(self, *more):
        code = '''
import json, os, sys
root, target, second, data = sys.argv[1:5]
if len(sys.argv) > 5: os.setgid(65534); os.setuid(65534)
bad, read = [], 0
WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
def heard(event, values):
    global read
    if event == 'open':
        path, mode, flags = values
        if isinstance(path, int) or not str(os.fsdecode(path)).startswith(root): return
        if (isinstance(mode, str) and set(mode) & set('wax+')) or (flags or 0) & WRITING: bad.append([event, str(path), str(mode), flags])
        else: read += 1
    elif event in ('os.listdir', 'os.scandir', 'os.walk', 'import', 'compile', 'exec'): return
    elif event.startswith(('os.', 'shutil.', 'pathlib.', 'sqlite3.', 'tempfile.', 'subprocess.')):
        if any(str(os.fsdecode(value) if isinstance(value, bytes) else value).startswith(root) for value in values): bad.append([event, *map(str, values)])
from pathlib import Path
from tone_relay.card_import import Choice, run, scan
from tone_relay.card_journal import Journal
sys.addaudithook(heard)
with Journal(Path(data)) as journal:
    result = run(scan(root), Choice(Path(root), Path(target), Path(second)), journal)
seen = list(bad)
if len(sys.argv) <= 5:                      # (the hook hears: a file made here is told)
    bad.clear(); open(root + '-probe', 'w').close(); os.utime(root + '-probe'); os.unlink(root + '-probe')
    assert len(bad) == 3, bad
print(json.dumps({'left': result.left, 'read': read, 'bad': seen}))
'''
        import json
        done = subprocess.run([sys.executable, '-c', code, str(self.card), str(self.target), str(self.second),
                               str(self.base / 'data' / 'j.sqlite3'), *more], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_card_without_write_permission(self):
        self.burst(3)
        (self.base / 'data').mkdir()
        inside = [Path(folder, name) for folder, folders, files in os.walk(self.card) for name in (*files, '')]
        for path in inside:
            os.chmod(path, 0o444 if path.is_file() else 0o555)
        self.addCleanup(lambda: [os.chmod(path, 0o755) for path in reversed(inside)])
        # (An administrator may write anywhere: then the import runs as a user without rights.)
        root = hasattr(os, 'geteuid') and os.geteuid() == 0
        if root:
            for each in (self.target, self.second, self.base / 'data', self.base):
                os.chmod(each, 0o777)
        before = state(self.card)
        report = self.audited(*(['nobody'] if root else []))
        self.assertEqual((report['left'], report['bad']), (0, []))
        self.assertEqual(state(self.card), before)
        self.assertEqual(len(content(self.target)), 3)

    def test_a_destination_on_the_card_is_refused(self):
        self.burst(1)
        inside = self.card / 'DCIM' / 'copy'
        inside.mkdir()
        link = self.base / 'link'
        try:
            link.symlink_to(inside)
        except OSError:                                         # (Windows lets not every user make one)
            link = inside
        self.assertEqual(refusal(self.choice()), '')
        for place in (self.card, inside, link):
            self.assertEqual(refusal(self.choice(target=place)), 'inside')
            self.assertEqual(refusal(self.choice(second=place)), 'inside')
        self.assertEqual(refusal(self.choice(second=self.target)), 'same')
        self.assertEqual(refusal(self.choice(target=self.base / 'not there')), 'missing')
        self.assertEqual(refusal(self.choice(target='')), 'target')
        self.assertEqual(refusal(self.choice(source=self.base / 'not there')), 'source')
        # DCIM/100_FUJI is chosen, the destination is another folder of the same card.
        with patch.object(card_import, '_volume', lambda path: self.card if self.card in (Path(path), *Path(path).parents) else self.base):
            aside = self.card / 'MISC'
            aside.mkdir()
            source = self.card / 'DCIM/100_FUJI'
            self.assertEqual(refusal(self.choice(source=source, target=aside)), 'card')
            self.assertEqual(refusal(self.choice(source=source, second=aside)), 'card')
            (self.card / 'My pictures').mkdir()                 # (a disk with a folder of that name, not a card)
            self.assertEqual(refusal(self.choice(source=source, target=aside)), '')
            with patch.object(card_import, '_volumes', lambda: [(self.card, 'X', True)]):
                self.assertEqual(refusal(self.choice(source=source, target=aside)), 'card')

    def test_the_cards_come_first(self):
        disk = self.base / 'disk'
        (disk / 'DCIM').mkdir(parents=True)
        volumes = [(self.base / 'plain', 'plain', True), (disk, 'disk', False), (self.card, 'FUJI', True)]
        with patch.object(card_import, '_volumes', lambda: volumes):
            self.assertEqual([(card.name, card.removable) for card in card_import.cards()], [('FUJI', True), ('disk', False)])
        card_import.cards()                                     # (those of this computer: no error)

    # ---- once is enough ----
    def test_what_was_imported_is_skipped_by_its_content(self):
        self.burst(3)
        self.run_it(self.choice(second=self.second))
        # Another card, another folder, other names, another time of the files, another destination.
        renamed = self.base / 'renamed'
        for number, path in enumerate(sorted((self.card / 'DCIM/100_FUJI').iterdir())):
            write(renamed / f'DCIM/ABC/IMG_{number}.JPG', path.read_bytes(), BEGUN + timedelta(days=3))
        photo(renamed / 'DCIM/ABC/IMG_9.JPG', 9)
        elsewhere = self.base / 'elsewhere'
        elsewhere.mkdir()
        choice = self.choice(source=renamed, target=elsewhere, second=self.second)
        plan = self.plan(choice)
        self.assertEqual([(row.why, row.check, bool(row.places)) for row in plan.rows],
                         [('imported', True, False)] * 3 + [('', False, True)])
        self.assertEqual({Path(row.was).name for row in plan.skipped}, {f'20261215_初音_00{n}.JPG' for n in (1, 2, 3)})
        read = []
        former = card_import.digest_of
        with patch.object(card_import, 'digest_of', lambda path, *more: (read.append(Path(path)), former(path, *more))[1]):
            result = self.run_it(choice)
        self.assertEqual((result.copied, len(result.skipped), result.left), (1, 3, 0))
        self.assertEqual(len([path for path in read if renamed in path.parents]), 3)    # (read in full before they are skipped)
        self.assertEqual(len(content(elsewhere)), 1)
        # The same card once more: their names and times are those they had, nothing is read in full.
        read.clear()
        with patch.object(card_import, 'digest_of', lambda path, *more: read.append(path)):
            self.assertEqual((len(self.run_it(self.choice(second=self.second)).skipped), read), (3, []))
        again = self.run_it(self.choice(again=True))
        self.assertEqual((again.copied, sorted(content(self.target))[-1]), (3, '20261215_初音_006.JPG'))

    def test_a_photo_that_only_looks_like_an_imported_one_is_copied(self):
        """The same size, the same first and last 64 KB, another middle."""
        data = bytearray(os.urandom(400_000))
        write(self.card / 'DCIM/A/DSCF0001.RAF', data)
        self.run_it()
        data[200_000] ^= 1
        other = self.base / 'other'
        write(other / 'DCIM/A/DSCF0777.RAF', data)
        plan = self.plan(self.choice(source=other))
        self.assertEqual([(row.why, row.check) for row in plan.rows], [('imported', True)])
        events = []
        result = self.run_it(self.choice(source=other), report=events.append)
        self.assertEqual((result.copied, len(result.skipped), result.left), (1, 0, 0))
        self.assertEqual((self.target / '20261215_初音_002.RAF').read_bytes(), bytes(data))
        last = [event for event in events if isinstance(event, card_import.Progress)][-1]
        self.assertEqual((last.files, last.bytes), (last.all_files, last.all_bytes))

    def test_one_that_was_imported_and_is_gone_is_imported_again(self):
        """It may be nowhere but on the card. Only what is gone, and only as long as the user leaves it so."""
        self.burst(3)
        note = write(self.card / 'DCIM/100_FUJI/DSCF0001.JPG.xmp', b'<x/>')
        self.run_it()
        self.assertEqual([row.why for row in self.plan().rows], ['imported'] * 4)
        (self.target / '20261215_初音_001.JPG').unlink()
        (self.target / '20261215_初音_001.JPG.xmp').unlink()
        plan = self.plan()
        self.assertEqual([(row.why, row.places, row.name) for row in plan.rows],
                         [('missing', (MAIN,), '20261215_初音_004.JPG'), ('missing', (MAIN,), '20261215_初音_004.JPG.xmp'),
                          ('imported', (), ''), ('imported', (), '')])
        self.assertEqual(plan.rows[0].was, str(self.target / '20261215_初音_001.JPG'))
        left = self.run_it(self.choice(missing=False))
        self.assertEqual((left.copied, [row.why for row in left.skipped], left.tally),
                         (0, ['missing', 'missing', 'imported', 'imported'], {(): 2, (MAIN,): 2}))
        result = self.run_it()
        self.assertEqual((result.copied, result.tally), (2, {(MAIN,): 4}))
        self.assertEqual((self.target / '20261215_初音_004.JPG.xmp').read_bytes(), note.read_bytes())
        # One that is there with another size is not the photo any more.
        with open(self.target / '20261215_初音_002.JPG', 'ab') as file:
            file.write(b'changed')
        self.assertEqual([row.why for row in self.plan().rows], ['imported', 'imported', 'missing', 'imported'])

    def test_a_drive_that_is_not_connected_is_told_from_a_photo_that_is_gone(self):
        self.burst(1)
        self.run_it()
        away = self.target.rename(self.base / 'unplugged')
        elsewhere = self.base / 'elsewhere'
        elsewhere.mkdir()
        row, = self.plan(self.choice(target=elsewhere)).rows
        self.assertEqual((row.why, row.places, row.name), ('away', (MAIN,), '20261215_初音_001.JPG'))
        away.rename(self.target)
        row, = self.plan(self.choice(target=elsewhere)).rows
        self.assertEqual((row.why, row.places), ('imported', ()))

    def test_what_was_sorted_out_does_not_come_back_while_the_backup_has_it(self):
        self.burst(2)
        self.run_it(self.choice(second=self.second))
        (self.target / '20261215_初音_001.JPG').unlink()
        for choice in (self.choice(second=self.second), self.choice()):
            row, other = self.plan(choice).rows
            self.assertEqual((row.why, row.places, row.was), ('imported', (), str(self.second / '20261215_初音_001.JPG')))
        self.assertEqual(self.run_it(self.choice(second=self.second)).tally, {(SECOND,): 1, (MAIN, SECOND): 1})
        # The backup is what is there for nothing but this: it is made again.
        (self.second / '20261215_初音_002.JPG').unlink()
        plan = self.plan(self.choice(second=self.second))
        self.assertEqual([(row.places, row.name) for row in plan.rows], [((), ''), ((SECOND,), '20261215_初音_002.JPG')])
        # And with the last one gone too it is only on the card.
        (self.second / '20261215_初音_001.JPG').unlink()
        self.assertEqual([row.places for row in self.plan(self.choice(second=self.second)).rows], [(MAIN, SECOND), (SECOND,)])

    def test_only_the_backup_has_it(self):
        """The destination was full: the next import, without a backup, still brings it into the destination."""
        self.burst(1)
        with patch.object(card_import._Out, 'write', self.full_at(MAIN, 0)):
            self.assertEqual(self.run_it(self.choice(second=self.second)).tally, {(SECOND,): 1})
        result = self.run_it()
        self.assertEqual((result.copied, len(content(self.target))), (1, 1))

    def full_at(self, place, size):
        """What writes, on a disk that has room for `size` bytes in this place."""
        former, used = card_import._Out.write, []

        def written(out, view):
            if out.place == place:
                used.append(len(view))
                if sum(used) > size:
                    return out.fail(OSError(errno.ENOSPC, 'No space left on device'))
            former(out, view)
        return written

    def test_a_backup_added_later_gets_the_names_of_the_first_copies(self):
        self.burst(3)
        write(self.card / 'DCIM/100_FUJI/DSCF0002.JPG.xmp', b'<x/>')
        self.run_it()
        photo(self.card / 'DCIM/100_FUJI/DSCF0004.JPG', 4)
        result = self.run_it(self.choice(second=self.second))
        self.assertEqual((result.copied, result.left), (5, 0))
        self.assertEqual(content(self.target), content(self.second))
        self.assertEqual(len(content(self.second)), 5)

    def test_a_photo_copied_by_hand_is_known_by_its_content(self):
        self.burst(2)
        source = self.card / 'DCIM/100_FUJI/DSCF0001.JPG'
        write(self.target / 'mine.jpg', source.read_bytes())
        plan = self.plan()
        self.assertEqual([(row.why, row.name) for row in plan.rows], [('there', ''), ('', '20261215_初音_001.JPG')])
        self.assertEqual(plan.rows[0].was, str(self.target / 'mine.jpg'))
        self.assertEqual(self.run_it().copied, 1)
        self.assertEqual(sorted(content(self.target)), ['20261215_初音_001.JPG', 'mine.jpg'])
        with patch.object(card_import, 'digest_of', side_effect=AssertionError('read again')):
            self.assertEqual(len(self.run_it().skipped), 2)             # (the journal knows it now)

    def test_the_same_photo_twice_on_one_card(self):
        source = photo(self.card / 'DCIM/100_FUJI/DSCF0001.JPG', 1)
        write(self.card / 'DCIM/101_FUJI/COPY0001.JPG', source.read_bytes())
        write(self.card / 'DCIM/101_FUJI/COPY0001.JPG.xmp', b'<x/>')
        result = self.run_it()
        self.assertEqual((result.copied, result.left, [row.why for row in result.skipped]), (1, 0, ['twice', 'settings']))
        self.assertEqual(sorted(content(self.target)), ['20261215_初音_001.JPG'])
        self.nothing_half()

    def test_equal_settings_of_two_photos_are_both_copied(self):
        self.burst(2)
        for number in (1, 2):
            write(self.card / f'DCIM/100_FUJI/DSCF000{number}.JPG.xmp', b'<x/>')
        self.assertEqual((self.run_it().copied, len(content(self.target))), (4, 4))
        self.assertEqual([row.why for row in self.plan().rows], ['imported'] * 4)

    def test_settings_changed_on_the_card_do_not_replace_those_that_are_there(self):
        self.burst(1)
        note = write(self.card / 'DCIM/100_FUJI/DSCF0001.JPG.xmp', b'<x/>')
        self.run_it()
        note.write_bytes(b'<x changed="1"/>')
        self.assertEqual([row.why for row in self.plan().rows], ['imported', 'settings'])
        self.run_it()
        self.assertEqual((self.target / '20261215_初音_001.JPG.xmp').read_bytes(), b'<x/>')
        self.assertEqual(len(content(self.target)), 2)

    def test_the_raw_of_a_jpeg_that_is_there_gets_its_name(self):
        self.burst(3)
        self.run_it()
        raw(self.card / 'DCIM/100_FUJI/DSCF0002.RAF', 2)
        self.assertEqual(self.run_it().copied, 1)
        self.assertIn('20261215_初音_002.RAF', content(self.target))

    # ---- what can go wrong ----
    def test_a_copy_that_is_not_the_photo_never_gets_a_name(self):
        """The disk gives back something else than what was written: once (it is copied again), always (it is reported)."""
        self.burst(3)
        former, times = card_import.digest_of, []

        def spoiled(path, *more):
            if self.second in Path(path).parents:
                times.append(path)
                if bad(len(times)):
                    return 'f' * 64
            return former(path, *more)

        bad = lambda count: count == 2
        with patch.object(card_import, 'digest_of', spoiled), self.assertLogs(card_import._LOG, 'ERROR'):
            result = self.run_it(self.choice(second=self.second))
        self.assertEqual((result.left, len(times)), (0, 4))
        self.assertEqual(content(self.target), content(self.second))
        photo(self.card / 'DCIM/100_FUJI/DSCF0004.JPG', 4)
        times.clear()
        bad = lambda count: True
        with patch.object(card_import, 'digest_of', spoiled), self.assertLogs(card_import._LOG, 'ERROR'):
            result = self.run_it(self.choice(second=self.second))
        self.assertEqual([(row.item.path.name, place, why) for row, place, why in result.failed], [('DSCF0004.JPG', SECOND, 'different')])
        self.assertEqual((len(content(self.target)), len(content(self.second)), result.left), (4, 3, 1))
        self.nothing_half()
        self.assertEqual(self.run_it(self.choice(second=self.second)).copied, 1)        # (the next run brings what is missing)
        self.assertEqual(content(self.target), content(self.second))

    def test_too_little_room_is_said_before_anything_is_copied(self):
        for number in range(1, 5):
            raw(self.card / f'DCIM/A/DSCF{number:04}.RAF', number)
        with patch.object(card_import, '_disk', lambda path: 2 if self.second in (Path(path), *Path(path).parents) else 1), \
                patch.object(card_import.shutil, 'disk_usage', lambda path: SimpleNamespace(
                    free=10 ** 6 if 'backup' in str(path) else 10 ** 12)), patch.object(card_import, 'SPARE', 0):
            with self.assertRaises(card_import.NoRoom) as caught:
                self.run_it(self.choice(second=self.second))
        room, = caught.exception.rooms
        self.assertEqual((room.places, room.need > 1_200_000, room.free), ((SECOND,), True, 10 ** 6))
        self.assertEqual((list(self.target.iterdir()), list(self.second.iterdir())), ([], []))
        # Two places on one disk need the room twice.
        both = card_import.rooms(self.choice(second=self.second), {MAIN: 5, SECOND: 7})
        self.assertEqual([(room.places, room.need) for room in both], [((MAIN, SECOND), 12)])

    def test_a_disk_that_becomes_full_is_said_and_the_other_place_goes_on(self):
        for number in range(1, 7):
            raw(self.card / f'DCIM/A/DSCF{number:04}.RAF', number)
        with patch.object(card_import._Out, 'write', self.full_at(SECOND, 1_000_000)):
            result = self.run_it(self.choice(second=self.second))
        self.assertEqual((result.given_up, result.copied, result.left), ({SECOND: 'full'}, 6, 3))
        self.assertEqual(result.tally, {(MAIN, SECOND): 3, (MAIN,): 3})
        self.assertEqual({why for _, _, why in result.failed}, {'full'})
        for name, digest in content(self.second).items():
            self.assertEqual(content(self.target)[name], digest)
        self.nothing_half()
        with patch.object(card_import._Out, 'write', self.full_at(MAIN, 0)):
            result = self.run_it(self.choice(again=True))
        self.assertEqual((result.given_up, result.copied, result.cancelled, result.left), ({MAIN: 'full'}, 0, False, 6))
        self.assertEqual(result.tally, {(): 6})
        self.nothing_half()

    def test_a_drive_that_is_pulled_out_is_given_up(self):
        """Its folder is gone, or still stands, now on the disk of the system: nothing may be written there."""
        self.burst(4)
        former = card_import._disk
        for stands in (False, True):
            with self.subTest(stands=stands):
                gone = []

                def disk(path):
                    if gone and self.second in (Path(path), *Path(path).parents):
                        if stands:
                            return former(path) + 1
                        raise FileNotFoundError(errno.ENOENT, 'gone', str(path))
                    return former(path)

                def report(event):
                    if isinstance(event, tuple) and event[0] == 'state' and event[2:] == (SECOND, 'copied'):
                        if len(content(self.second)) in (2, 6):
                            gone.append(True)
                with patch.object(card_import, '_disk', disk):
                    result = self.run_it(self.choice(second=self.second, again=True), report=report)
                self.assertEqual((result.given_up, result.copied, result.left), ({SECOND: 'gone'}, 4, 2))
                self.assertEqual(result.tally, {(MAIN, SECOND): 2, (MAIN,): 2})
                self.assertEqual(len(content(self.second)), 2 if not stands else 6)
                self.run_it(self.choice(second=self.second))

    def test_a_card_that_is_pulled_out(self):
        for number in range(1, 7):
            raw(self.card / f'DCIM/A/DSCF{number:04}.RAF', number)
        copied = []

        def report(event):
            if isinstance(event, tuple) and event[0] == 'state':
                copied.append(event)
                if len(copied) == 2:
                    self.card.rename(self.base / 'away')
        with patch.object(card_import._Ahead, 'begin', lambda *_: None):    # (Windows renames no folder with an open file)
            result = self.run_it(report=report)
        self.assertEqual((result.card_gone, result.copied, result.left, result.failed), (True, 2, 4, []))
        self.nothing_half()
        # The card is back, its drive has another name: the rest follows, with the numbers it would have had.
        back = self.base / 'E'
        (self.base / 'away').rename(back)
        choice = self.choice(source=back)
        with self.journal() as journal:
            files = [(item.path.name, item.size, item.changed) for item in scan(back).items.values()]
            number, stored, _ = journal.left_open(files)
            self.assertEqual(Choice.from_json(stored, back), choice)
        self.assertEqual((self.run_it(choice).copied, len(content(self.target))), (4, 6))
        self.assertEqual({row.name: row for row in self.plan(choice).rows}.keys(), {''})
        for number in range(1, 7):
            self.assertEqual((self.target / f'20261215_初音_{number:03}.RAF').read_bytes(), (back / f'DCIM/A/DSCF{number:04}.RAF').read_bytes())
        with self.journal() as journal:
            self.assertIsNone(journal.left_open(files))

    def test_one_file_that_cannot_be_read_does_not_stop_the_others(self):
        self.burst(3)
        former = open

        class Broken:
            def __init__(self, file):
                self.file = file

            def __getattr__(self, name):
                return getattr(self.file, name)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.file.close()

            def readinto(self, buffer):
                raise OSError(errno.EIO, 'Input/output error', 'DSCF0002.JPG')

        def opened(path, *args, **more):
            file = former(path, *args, **more)
            return Broken(file) if str(path).endswith('DSCF0002.JPG') and 'card' in str(path) else file
        write(self.card / 'DCIM/100_FUJI/DSCF0002.JPG.xmp', b'<x/>')
        with patch.object(card_import, 'open', opened, create=True):
            result = self.run_it()
        self.assertEqual((result.card_gone, result.copied, result.left), (False, 2, 2))
        (row, place, why), (note, _, whose) = result.failed
        self.assertEqual((row.item.path.name, place, note.item.path.name, whose), ('DSCF0002.JPG', MAIN, 'DSCF0002.JPG.xmp', 'photo'))
        self.assertIn('DSCF0002.JPG', why)
        self.assertEqual(sorted(content(self.target)), ['20261215_初音_001.JPG', '20261215_初音_003.JPG'])
        self.nothing_half()

    def test_cancelled_in_the_middle_of_a_file(self):
        self.burst(1)
        raw(self.card / 'DCIM/100_FUJI/DSCF0002.RAF', 2, 3_000_000)
        raw(self.card / 'DCIM/100_FUJI/DSCF0003.RAF', 3)
        stop, events = [], []

        def report(event):
            events.append(event)
            if isinstance(event, card_import.Progress) and event.name == 'DSCF0002.RAF':
                stop.append(True)
        with patch.object(card_import, 'CHUNK', 1 << 18), patch.object(card_import, 'TELL', 0.):
            result = self.run_it(stopped=lambda: bool(stop), report=report)
        self.assertEqual((result.cancelled, result.copied, result.left), (True, 1, 2))
        self.assertEqual(sorted(content(self.target)), ['20261215_初音_001.JPG'])
        self.nothing_half()

    def test_a_name_taken_during_the_run(self):
        """Another program puts a file under the next name: the whole shot gets another one."""
        self.burst(2)
        raw(self.card / 'DCIM/100_FUJI/DSCF0002.RAF', 2)
        done = []

        def report(event):
            if isinstance(event, tuple) and event[0] == 'state' and not done:
                done.append(write(self.target / '20261215_初音_002.JPG', b'another'))
        self.assertEqual(self.run_it(report=report).left, 0)
        names = sorted(content(self.target))
        self.assertEqual(names, ['20261215_初音_001.JPG', '20261215_初音_002.JPG', '20261215_初音_003.JPG', '20261215_初音_003.RAF'])
        self.assertEqual((self.target / names[1]).read_bytes(), b'another')

    def test_a_name_taken_at_the_last_moment(self):
        self.burst(1)
        former = card_import.into_place

        def late(stage, target):
            if target.name == '20261215_初音_001.JPG':
                write(target, b'another')
            former(stage, target)
        with patch.object(card_import, 'into_place', late):
            self.assertEqual(self.run_it().left, 0)
        self.assertEqual((self.target / '20261215_初音_001.JPG').read_bytes(), b'another')
        self.assertEqual((self.target / '20261215_初音_001_02.JPG').read_bytes(), (self.card / 'DCIM/100_FUJI/DSCF0001.JPG').read_bytes())
        self.assertEqual(self.plan().rows[0].was, str(self.target / '20261215_初音_001_02.JPG'))

    def test_the_last_step_never_writes_over_a_file(self):
        """By each of the ways there are: the system's call, a hard link, and neither (exFAT)."""
        def refused(*_):
            raise OSError(errno.EPERM, 'no hard links')
        for own, link in ((None, None), (False, None), (False, refused)):
            with self.subTest(own=own, link=bool(link)):
                stage, target = write(self.base / 'stage', b'new'), write(self.base / 'there', b'old')
                patches = [patch.object(card_import, '_renamed_new', lambda *_: False)] if own is False else []
                patches += [patch('tone_relay.adobe.os.link', link)] if link else []
                for each in patches:
                    each.start()
                try:
                    with self.assertRaises(FileExistsError):
                        card_import.into_place(stage, target)
                    self.assertEqual((stage.read_bytes(), target.read_bytes()), (b'new', b'old'))
                    target.unlink()
                    card_import.into_place(stage, target)
                    self.assertEqual((stage.exists(), target.read_bytes()), (False, b'new'))
                finally:
                    for each in patches:
                        each.stop()

    # ---- the program ends ----
    def test_ended_at_every_step(self):
        """The process is killed (SIGKILL; TerminateProcess on Windows) at each step of the second file: no partial or wrong file has a proper name, and the
        next run ends with exactly what a run without a fault gives."""
        self.burst(3)
        raw(self.card / 'DCIM/100_FUJI/DSCF0002.RAF', 2, 600_000)
        write(self.card / 'DCIM/100_FUJI/DSCF0002.xmp', b'<x/>')
        self.run_it(self.choice(second=self.second))
        wanted = content(self.target)
        self.assertEqual(wanted, content(self.second))
        steps = 'stage', 'chunk', 'flushed', 'read back', 'verified', 'named', 'done', 'moved both'
        for step in steps if os.name == 'nt' else (*steps, 'empty', 'linked'):
            with self.subTest(step=step):
                for place in (self.target, self.second):
                    for path in place.iterdir():
                        path.unlink()
                for path in (self.base / 'data').iterdir():
                    path.unlink()
                done = subprocess.run([sys.executable, str(ROOT / 'tests/card_import_child32.py'), step, str(self.card), str(self.target),
                                       str(self.second), str(self.base / 'data/card-import.sqlite3')], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(done.returncode, signal.SIGTERM if os.name == 'nt' else -signal.SIGKILL, done.stderr)
                for place in (self.target, self.second):
                    for name, digest in content(place).items():
                        if not name.endswith('.part') and not (step == 'empty' and not (place / name).stat().st_size):
                            self.assertEqual(digest, wanted[name])
                self.assertEqual(self.run_it(self.choice(second=self.second)).left, 0)
                self.assertEqual((content(self.target), content(self.second)), (wanted, wanted))
                self.nothing_half()

    def test_only_its_own_temporary_files_are_removed(self):
        self.burst(1)
        mine = write(self.target / '.huewright-note.part', b'mine')
        with self.journal() as journal:
            journal.under_way(1, MAIN, 'A.JPG', 5, 0, '', '', self.target, 'A.JPG', mine)
            journal.verified(journal.under_way(1, MAIN, 'B.JPG', 5, 0, '', '', self.target, 'B.JPG', self.target / 'x'),
                             hashlib.sha256(b'photo').hexdigest(), 'B.JPG')
            other = write(self.target / 'B.JPG', b'other')
            recover(journal)
            self.assertEqual((journal.unfinished(), mine.exists(), other.read_bytes()), ([], True, b'other'))

    def test_one_import_at_a_time(self):
        """Another window has the lock; a program that was killed does not keep it."""
        self.burst(1)
        code = ('import sys, time; from pathlib import Path; from tone_relay.card_journal import Journal\n'
                'with Journal(Path(sys.argv[1])) as journal, journal.alone(): print("held", flush=True); time.sleep(60)')
        other = subprocess.Popen([sys.executable, '-c', code, str(self.base / 'data/card-import.sqlite3')], cwd=ROOT, stdout=subprocess.PIPE)
        self.addCleanup(other.stdout.close)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline().strip(), b'held')
        with patch.object(card_journal, 'WAIT', 1), self.assertRaises(Busy):
            self.run_it()
        self.assertEqual(list(self.target.iterdir()), [])
        other.kill()
        self.assertEqual(self.run_it().copied, 1)
        self.assertTrue(Path(f'{self.base}/data/card-import.sqlite3.lock').exists())        # (the file stays, the lock does not)

    def test_a_disk_without_locks_does_not_keep_the_user_out(self):
        self.burst(1)
        locks = ('msvcrt.locking' if os.name == 'nt' else 'fcntl.flock')
        with patch(locks, side_effect=OSError(errno.ENOLCK, 'No locks available')), self.assertLogs('tone_relay.card_journal', 'WARNING'):
            self.assertEqual(self.run_it().copied, 1)

    def test_what_is_read_back_is_the_whole_file(self):
        """Whatever its length; on Windows it is read in whole sectors, past the memory of the system."""
        path = self.base / 'file'
        with patch.object(card_import, 'CHUNK', 1 << 16):
            for size in (0, 1, 511, 4095, 4096, 65535, 65536, 65537, 200_000):
                data = os.urandom(size)
                path.write_bytes(data)
                told = []
                self.assertEqual(card_import.digest_of(path, tell=told.append), hashlib.sha256(data).hexdigest())
                self.assertEqual(sum(told), size)
                if os.name == 'nt':
                    with card_import._unbuffered(path) as file:             # (it is not refused here)
                        self.assertEqual(file.read(0), b'')
        with self.assertRaises(FileNotFoundError):
            card_import.digest_of(self.base / 'not there')

    def test_a_damaged_journal_is_put_aside(self):
        self.burst(2)
        self.run_it()
        path = self.base / 'data/card-import.sqlite3'
        for ending in ('-wal', '-shm'):
            Path(f'{path}{ending}').unlink(missing_ok=True)
        path.write_bytes(b'not a database' * 500)
        with self.assertLogs('tone_relay.card_journal', 'ERROR'):
            result = self.run_it()
        self.assertTrue(result.lost and Path(result.lost).read_bytes().startswith(b'not a database'))
        self.assertEqual((result.copied, len(result.skipped)), (0, 2))          # (known by content: they lie there)


if __name__ == '__main__':
    unittest.main()
