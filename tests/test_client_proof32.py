"""Selection by the client (3.2, orders 4-11): the page, the numbers, what comes back. Without a window."""
from io import BytesIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from tone_relay import client_proof
from tone_relay.client_proof import Cancelled, Entry, Options, Selections, codes_in, locate, make, parse
from tone_relay.output_finish import Watermark

NASTY = '</title><script>alert(1)</script> "A" & \'B\' <img src=x onerror=alert(2)>'
DATA = re.compile(r'data:image/jpeg;base64,[A-Za-z0-9+/=]+')


def photo(path, number=1, extra=b''):
    """A JPEG with everything in it that is nobody's business: the camera's number, a place, the author."""
    exif = Image.Exif()
    exif[271], exif[272], exif[315], exif[33432] = 'SECRET-MAKE', 'SECRET-MODEL', 'SECRET-AUTHOR', 'SECRET-RIGHTS'
    exif.get_ifd(0x8769)[42033] = 'SECRET-SERIAL'
    exif.get_ifd(0x8825)[1], exif.get_ifd(0x8825)[2] = 'N', (35., 41., 2.)
    data = BytesIO()
    pixels = np.random.default_rng(number).integers(0, 255, (60, 90, 3), np.uint8)
    Image.fromarray(pixels).resize((900, 600)).save(data, 'JPEG', quality=93, exif=exif, comment=b'SECRET-COMMENT')
    path.write_bytes(data.getvalue() + extra)
    return path


def segments(data):
    """The markers of a JPEG before its pixels."""
    at, found = 2, []
    while data[at + 1] != 0xda:
        found.append(data[at + 1])
        at += 2 + int.from_bytes(data[at + 2:at + 4], 'big')
    return found


class Making(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.photos, self.out = self.base / 'SECRET-FOLDER', self.base / 'out'
        self.photos.mkdir()
        self.out.mkdir()
        self.store = Selections(self.base / 'data' / 'client-selections.sqlite3')

    def entries(self, count=3):
        return [Entry(path, path, 0, path.stem) for path in (photo(self.photos / f'DSCF{n:04}.JPG', n) for n in range(1, count + 1))]

    def render(self, photos, folder):
        """As the export: a file for each photo, with its metadata."""
        results = []
        for path in photos:
            if 'bad' in path.name:
                results.append(([], ['這張不行']))
                continue
            (folder / f'{path.stem}.jpg').write_bytes(path.read_bytes())
            results.append(([folder / f'{path.stem}.jpg'], []))
        return results

    def make(self, entries=None, render=None, **options):
        return make(self.entries() if entries is None else entries, Options(**{'title': '春日棚拍', **options}), self.out, self.store, render or self.render,
                    cancelled=options.pop('cancelled', lambda: False))

    # ---- the folder ----
    def test_a_folder_with_a_page_and_numbered_pictures(self):
        made = self.make()
        self.assertEqual((made.folder, made.count, made.failed), (self.out / '春日棚拍', 3, []))
        self.assertEqual(sorted(path.relative_to(made.folder).as_posix() for path in made.folder.rglob('*')),
                         ['photos', 'photos/001.jpg', 'photos/002.jpg', 'photos/003.jpg', '春日棚拍.html'])
        self.assertEqual((made.page, made.bytes), (made.folder / '春日棚拍.html', made.page.stat().st_size))
        text = made.page.read_text(encoding='utf-8')
        self.assertEqual((re.findall(r'data-n="(\d+)"', text), len(DATA.findall(text))), (['1', '2', '3'], 3))
        self.assertEqual([path.name for path in self.out.iterdir()], ['春日棚拍'])

    def test_nothing_of_the_photographer_goes_along(self):
        """No path, no file name, no EXIF, XMP or comment: neither in the page nor in the pictures."""
        made = self.make()
        everything = b''.join(path.read_bytes() for path in made.folder.rglob('*') if path.is_file())
        self.assertNotIn(b'SECRET', everything)
        for word in (str(self.base), 'DSCF0001', 'SECRET', self.base.name):
            self.assertNotIn(word, made.page.read_text(encoding='utf-8'))
        for path in (made.folder / 'photos').iterdir():
            kinds = segments(path.read_bytes())
            self.assertFalse(set(kinds) & {*range(0xe1, 0xf0), 0xfe}, [hex(kind) for kind in kinds])       # (only APP0, JFIF)
            with Image.open(path) as image:
                self.assertEqual((image.size, dict(image.getexif()), 'exif' in image.info, 'comment' in image.info), ((900, 600), {}, False, False))
        import base64
        inside = [base64.b64decode(found.split(',')[1]) for found in DATA.findall(made.page.read_text(encoding='utf-8'))]
        self.assertEqual(inside, [path.read_bytes() for path in sorted((made.folder / 'photos').iterdir())])

    def test_file_names_only_when_they_are_wanted(self):
        self.assertIn('<small>DSCF0002</small>', self.make(names=True).page.read_text(encoding='utf-8'))

    def test_the_page_asks_for_nothing_and_sends_nothing(self):
        for inside in (True, False):
            for language in client_proof.LANGUAGES:
                text = DATA.sub('data:', self.make(inside=inside, language=language).page.read_text(encoding='utf-8'))
                text = re.sub(r"'sha256-[A-Za-z0-9+/=]+'", '', text)
                for word in ('//', 'fetch', 'XMLHttpRequest', 'sendBeacon', '<form', 'WebSocket', 'EventSource', 'import(', '<link', '<iframe', 'eval('):
                    self.assertNotIn(word, text)
                self.assertEqual(re.findall('http[^ ]*', text), ['http-equiv="Content-Security-Policy"'])
                self.assertIn("connect-src 'none'", text)
                self.assertIn("form-action 'none'", text)
                self.assertEqual(set(re.findall(r'src="([^"]*)"', text)), {'data:'} if inside else {f'photos/00{n}.jpg' for n in (1, 2, 3)})

    def test_what_the_user_types_is_text_and_nothing_else(self):
        entries = [Entry(entry.photo, entry.file, 0, NASTY) for entry in self.entries()]
        made = self.make(entries, title=NASTY, names=True)
        text = made.page.read_text(encoding='utf-8')
        self.assertEqual((text.count('<script'), text.count('</script>'), text.count('<img src=x')), (2, 2, 0))
        self.assertIn('<title>&lt;/title&gt;&lt;script&gt;alert(1)&lt;/script&gt; &quot;A&quot; &amp; &#x27;B&#x27;', text)
        self.assertNotIn('onerror=alert(2)>', text.replace('onerror=alert(2)&gt;', ''))
        self.assertEqual(made.folder.parent, self.out)                  # (a title is no path either)
        self.assertEqual(self.make(title='../../etc/x').folder.parent, self.out)
        self.assertEqual(client_proof._json('</script><!--&\u2028'), '"\\u003c/script\\u003e\\u003c!--\\u0026\\u2028"')

    def test_the_words_of_the_page(self):
        self.assertEqual({tuple(sorted(words)) for words in client_proof.WORDS.values()}, {tuple(sorted(client_proof.WORDS['en']))})
        for language, words in client_proof.WORDS.items():
            text = self.make(language=language).page.read_text(encoding='utf-8')
            self.assertIn(f'<html lang="{language}">', text)
            self.assertIn(words['copy'], text)
        self.assertNotRegex(json.dumps(client_proof.WORDS['en'], ensure_ascii=False), '[\u3400-\u9fff]')
        self.assertEqual(set(json.dumps(client_proof.WORDS['zh-Hans'], ensure_ascii=False)) & set('選張個記這網頁關貼傳複製號請會覽瀏'), set())

    def test_a_watermark_is_the_export_s_and_the_number_is_in_the_picture(self):
        """The export draws the watermark (its `Formats`); the number is put in here."""
        tile = lambda number: Watermark(np.full((60, 90, 4), 255, np.uint8), width=.2, opacity=1., inset=0., anchor='top-left')
        plain, numbered = self.make(), self.make(stamp=tile)
        first, second = (np.asarray(Image.open(made.folder / 'photos' / '001.jpg')).astype(int) for made in (plain, numbered))
        self.assertGreater(second[5:70, 5:110].min(), 230)
        self.assertLess(np.abs(first - second)[200:, 300:].mean(), 1.)

    def test_what_looks_complete_is_complete(self):
        """Cancelled, a failure in the middle, a full disk: nothing is left, and no number is kept."""
        def cancelled(photos, folder):
            raise Cancelled

        def broken(photos, folder):
            self.render(photos, folder)
            raise OSError(28, 'No space left on device')
        for render, error in ((cancelled, Cancelled), (broken, OSError)):
            with self.assertRaises(error):
                self.make(render=render)
        with patch.object(client_proof, 'PIECE', 1), self.assertRaises(Cancelled):
            seen = []
            make(self.entries(), Options('x'), self.out, self.store, lambda photos, folder: (seen.append(1), self.render(photos, folder))[1],
                 cancelled=lambda: len(seen) > 1)
        with self.assertRaises(Cancelled):                              # (while the last photo was made: they are all there)
            ended = []
            make(self.entries(), Options('x'), self.out, self.store, lambda photos, folder: (self.render(photos, folder), ended.append(1))[0],
                 cancelled=lambda: bool(ended))
        with patch.object(client_proof.os, 'rename', side_effect=PermissionError(13, 'no')), self.assertRaises(PermissionError):
            self.make()
        with self.assertRaises(ValueError):
            self.make([])
        self.assertEqual((list(self.out.iterdir()), self.store.all()), ([], []))

    def test_never_into_a_folder_that_is_there(self):
        mine = self.out / '春日棚拍'
        mine.mkdir()
        (mine / 'mine.txt').write_text('mine')
        self.assertEqual([self.make().folder.name for _ in range(2)], ['春日棚拍_02', '春日棚拍_03'])
        self.assertEqual([path.name for path in mine.iterdir()], ['mine.txt'])

    def test_a_photo_that_fails_keeps_its_number_for_itself(self):
        entries = self.entries()
        bad = photo(self.photos / 'bad.JPG', 9)
        entries.insert(1, Entry(bad, bad, 0, 'bad'))
        made = self.make(entries)
        self.assertEqual((made.count, made.failed), (3, [(2, 'bad', '這張不行')]))
        self.assertEqual([item.number for item in self.store.items(made.code)], [1, 3, 4])
        self.assertEqual(re.findall(r'data-n="(\d+)"', made.page.read_text(encoding='utf-8')), ['1', '3', '4'])
        with self.assertRaisesRegex(ValueError, '這張不行'):
            self.make([entries[1]])

    def test_left_overs_of_a_program_that_was_ended(self):
        old, young, other = (self.out / name for name in ('.huewright-proof-' + 'a' * 32 + '.part', '.huewright-proof-' + 'b' * 32 + '.part', '.huewright-x.part'))
        for path in (old, young, other):
            path.mkdir()
        os.utime(old, (1, 1))
        self.make()
        self.assertEqual((old.exists(), young.exists(), other.exists()), (False, True, True))

    # ---- which is which ----
    def test_which_number_is_which_photo_stays_here(self):
        made = self.make()
        selection, = self.store.all()
        self.assertEqual((selection.code, selection.title, selection.count), (made.code, '春日棚拍', 3))
        self.assertRegex(made.code, f'^[{client_proof.LETTERS}]{{5}}$')
        self.assertEqual([(item.number, item.file.name, item.version) for item in self.store.items(made.code)],
                         [(1, 'DSCF0001.JPG', 0), (2, 'DSCF0002.JPG', 0), (3, 'DSCF0003.JPG', 0)])
        self.assertEqual(Selections(self.base / 'no such.sqlite3').all(), [])
        self.assertFalse((self.base / 'no such.sqlite3').exists())
        codes = {self.store.new_code() for _ in range(200)}
        self.assertGreater(len(codes), 195)

    def listed(self):
        return {path: (path.stat().st_size, path.stat().st_mtime_ns) for path in self.photos.iterdir()}

    def test_photos_are_found_after_a_rename_and_after_their_names_were_exchanged(self):
        items = self.store.items(self.make().code)
        one, two, three = (self.photos / f'DSCF000{n}.JPG' for n in (1, 2, 3))
        self.assertEqual(locate(items, self.listed()), ({1: one, 2: two, 3: three}, set()))
        one.rename(self.photos / 'renamed.JPG')
        two.rename(one)                                                 # (another photo has the name of the first now)
        self.assertEqual(locate(items, self.listed()), ({1: self.photos / 'renamed.JPG', 2: one, 3: three}, set()))
        three.write_bytes(three.read_bytes() + b'saved anew')           # (another program has changed it: the name counts, and that is told)
        self.assertEqual(locate(items, self.listed()), ({1: self.photos / 'renamed.JPG', 2: one, 3: three}, {3}))
        listed = self.listed()
        three.unlink()
        self.assertEqual((locate(items, listed)[0][3], locate(items, self.listed())[0][3]), (None, None))
        self.assertEqual(locate(items, {}), ({1: None, 2: None, 3: None}, set()))

    def test_photos_of_one_size_and_time(self):
        """Raw files of one camera have the same size; the time says nothing either."""
        entries = self.entries()
        longest = max(entry.file.stat().st_size for entry in entries)
        for entry in entries:
            entry.file.write_bytes(entry.file.read_bytes().ljust(longest, b'\0'))
            os.utime(entry.file, (1, 1))
        items = self.store.items(self.make(entries).code)
        names = [entry.file for entry in entries]
        for name in names:
            name.rename(name.with_suffix('.x'))
        for name, other in zip(names, names[1:] + names[:1]):
            name.with_suffix('.x').rename(other)
        self.assertEqual(locate(items, self.listed()), ({1: names[1], 2: names[2], 3: names[0]}, set()))


class Returning(unittest.TestCase):
    CODES = 'KRTWX', 'BCDFG'

    def read(self, text):
        return parse(text, self.CODES, 200)

    def test_what_the_page_copies_is_read_back(self):
        """The page's own function, run by itself."""
        from PySide6.QtQml import QJSEngine
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])               # (never a QCoreApplication: the other tests need a real one)
        engine = QJSEngine(app)
        self.assertFalse(engine.evaluate(client_proof.SCRIPT).isError())
        for numbers in ((3, 12, 18), (1,), tuple(range(1, 201))):
            text = engine.evaluate(f'said("KRTWX", {list(numbers)})').toString()
            reading, = self.read(text)
            self.assertEqual((reading.code, reading.numbers, reading.promised, reading.extra, reading.odd), ('KRTWX', numbers, len(numbers), (), ()))
        self.assertEqual(engine.evaluate('said("KRTWX", [3, 12])').toString(), 'KRTWX: 3, 12 (2)')

    def test_a_mail_around_it(self):
        text = ('你好，選好了，謝謝！\n\n> krtwx： ３，１２、 \n> 18 （3）\n\n王小明 0912-345-678\n2026年12月30日 14:30 於台北市 5 樓\n'
                'On 2026/12/30 someone <a.b9@example.com> wrote:')
        reading, = self.read(text)
        self.assertEqual((reading.code, reading.numbers, reading.promised), ('KRTWX', (3, 12, 18), 3))
        self.assertEqual(reading.extra, (5,))                           # (shown, and not taken unasked)
        self.assertTrue({'0912-345-678', '14:30', '2026/12/30'} <= set(reading.odd), reading.odd)

    def test_numbers_written_by_hand(self):
        for text, numbers in (('3 12 18', (3, 12, 18)), ('3、12，18;20', (3, 12, 18, 20)), ('３　１２', (3, 12)), ('12-15', (12, 13, 14, 15)), ('12～14, 3', (3, 12, 13, 14)),
                              ('12 到 14', (12, 13, 14)), ('5–8', (5, 6, 7, 8)), ('18-16', (16, 17, 18)), ('#3 No.4 第5張 6號', (3, 4, 5, 6)), ('003\n012', (3, 12)),
                              ('我要 3 和 12，謝謝', (3, 12)), ('1.5.7', (1, 5, 7)), ('3,3,12', (3, 12)), ('', ()), ('都很好', ())):
            with self.subTest(text):
                reading, = self.read(text)
                self.assertEqual((reading.code, reading.numbers), (None, numbers))
        self.assertEqual(self.read('3, 3, 12')[0].repeated, (3,))

    def test_digits_that_are_no_numbers_of_photos(self):
        for text in ('2026/12/30', '12月30日', '14:30', '0912-345-678', '+886 912 345 678', 'NT$3000', '3000 元', '10x15', '5 張', '5 photos', 'DSCF0278',
                     'a9@example.com', '1234567890'):
            with self.subTest(text):
                reading, = self.read(f'{text}, 7')
                self.assertEqual((reading.numbers, reading.odd), ((7,), (text,)))
        self.assertEqual(self.read('三、五、十二')[0].odd, ('三', '五', '十二'))

    def test_a_range_nobody_can_have_meant(self):
        self.assertEqual(self.read('3-99999')[0].numbers, (3, 99999))
        self.assertLess(len(parse('1-999999999', (), 9999)[0].numbers), 3)

    def test_two_selections_and_one_twice(self):
        readings = self.read('BCDFG: 1, 2 (2)\n再來是\nKRTWX: 5 (1)')
        self.assertEqual([(reading.code, reading.numbers) for reading in readings], [('BCDFG', (1, 2)), ('KRTWX', (5,))])
        reading, = self.read('改成這樣：KRTWX: 5, 6 (2)\n> KRTWX: 1, 2, 3 (3)')           # (the newest stands first in an answer)
        self.assertEqual(reading.numbers, (5, 6))

    def test_a_part_that_is_missing(self):
        reading, = self.read('KRTWX: 3, 12 (5)')
        self.assertEqual((len(reading.numbers), reading.promised), (2, 5))
        self.assertIsNone(self.read('KRTWX: 3, 12')[0].promised)

    def test_codes(self):
        self.assertEqual(codes_in('about krtwx and ＢＣＤＦＧ, not KRTWXY or ABCDE', self.CODES), ['KRTWX', 'BCDFG'])
        self.assertEqual(self.read('KRTWX 3, 12')[0], client_proof.Reading('KRTWX', (3, 12)))
        self.assertEqual(self.read('QQQQQ: 3')[0].code, None)

    def test_a_text_of_any_size_and_kind(self):
        """A whole mail with its history is read while the window waits: nothing in it may take the square of its length."""
        for piece in ('KRTWX:', '1-', '(', '9', '第', 'a', 'a1 ', '1 ', '1,111,', '一', ' ', '+1 ', '12/', '1.', 'a@', '1x', '$1', '\n', 'KRTWX 1, (', '3 張 '):
            for text in (piece * (100_000 // len(piece)), '3 ' + piece * (100_000 // len(piece)) + '!'):
                started = perf_counter()
                parse(text, self.CODES, 200)
                self.assertLess(perf_counter() - started, 5., repr(piece))
        self.assertEqual(self.read('KRTWX: ' + ', '.join(map(str, range(1, 5000))))[0].numbers, tuple(range(1, 5000)))
        self.assertEqual(self.read('\x00\ud800 3')[0].numbers, (3,))
        self.assertEqual(self.read('3,12,3000元')[0].numbers, (3, 12))
        self.assertEqual(self.read('3,000元、12')[0].numbers, (12,))


if __name__ == '__main__':
    unittest.main()
