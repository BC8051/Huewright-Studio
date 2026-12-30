"""Several versions of a photo in one export (3.2): `exports.export_targets`, `export_presets`, and the batch with them."""
from concurrent.futures import CancelledError
from dataclasses import replace
import itertools
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import sleep
import tracemalloc
import unicodedata
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import batch, export_presets, exports  # noqa: E402
from tone_relay.batch import BatchPhoto, process_batch  # noqa: E402
from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.export_presets import BUILT_IN, VersionNames, Preset, Version, ready  # noqa: E402
from tone_relay.exports import Formats, Target, export_photo, export_targets  # noqa: E402
from tone_relay.file_names import NameRule, Part  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.output_finish import Sharpening, Watermark  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402

GRADE = Color(exposure=.3, contrast=.2)


class Settings(dict):
    """The two calls of QSettings that are used."""

    def value(self, key, default=None, type=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.out = self.folder / 'out'
        self.out.mkdir()
        self.source = self.photo('IMG_0007.jpg')
        self.state = EditSettings(grade=GRADE, crop=(.1, .1, .8, .7))
        self.cube = build_cube(None, .65, .85, .4, GRADE, film=self.state.film)

    def photo(self, name, size=(360, 240), seed=3, exif=None):
        noise = np.random.default_rng(seed).normal(0, 6, (size[1], size[0], 3))
        ramp = np.linspace(20, 230, size[0])[None, :, None]
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        Image.fromarray(np.clip(ramp + noise, 0, 255).astype(np.uint8)).save(path, quality=95, **({} if exif is None else {'exif': exif}))
        return path

    def entry(self, path):
        return BatchPhoto(path, None, GRADE, Optics(), Retouch(), (), None, None, .65, .85, .4, crop=self.state.crop)

    def versions(self, *presets):
        return [ready(preset, self.out, preset.name) for preset in presets]

    def write(self, targets, **options):
        return export_targets(self.source, targets, self.cube, state=self.state, **options)

    def files(self, folder=None):
        """Every file there, with those that must not be left behind."""
        return sorted(str(path.relative_to(folder or self.out)) for path in (folder or self.out).rglob('*') if not path.is_dir())

    def no_pieces(self):
        self.assertEqual([path for path in self.folder.rglob('.tonerelay-*')], [])
        self.assertEqual(exports._UNFINISHED, set())


MARK = np.zeros((20, 60, 4), np.uint8)
MARK[4:16, 5:55] = 255, 240, 200, 220
KINDS = (Formats(tiff=True, plain_names=True), Formats(jpeg=True, long_edge=200, sharpening=Sharpening('screen', .6), plain_names=True),
         Formats(jpeg=True, long_edge=120, watermark=Watermark(MARK), plain_names=True), Formats(png=True, plain_names=True), Formats(cube=True),
         Formats(linear_dng=True, plain_names=True), Formats(webp=True, psd=True, long_edge=90), Formats(editable_dng=True, tiff=True, cube=True))


class OnePicture(Folder):
    def test_each_version_is_the_file_it_would_be_alone(self):
        single, together = {}, self.out / 'together'
        together.mkdir()
        for index, formats in enumerate(KINDS):
            for path in export_photo(self.source, self.out, f'v{index}', formats, self.cube, state=self.state):
                single[path.name] = path.read_bytes()
        outcomes = self.write([Target(together, f'v{index}', formats, f'name {index}') for index, formats in enumerate(KINDS)])
        self.assertEqual([outcome.error for outcome in outcomes], [None] * len(KINDS))
        self.assertEqual({path.name: path.read_bytes() for outcome in outcomes for path in outcome.outputs}, single)
        self.no_pieces()

    def test_opened_and_computed_once(self):
        calls = []
        spies = [patch.object(exports, name, lambda *a, _real=getattr(exports, name), _name=name, **k: calls.append(_name) or _real(*a, **k))
                 for name in ('load_photo', 'render_color', 'read_metadata')]
        for spy in spies:
            self.enterContext(spy)
        keep = replace(KINDS[0].encoding, preserve_metadata=True)
        self.write([Target(self.out, f'v{index}', replace(formats, encoding=keep), 'x') for index, formats in enumerate(KINDS[:4])])
        self.assertEqual(sorted(calls), ['load_photo', 'read_metadata', 'render_color'])
        calls.clear()
        self.write([Target(self.out, 'only', Formats(cube=True), 'x'), Target(self.folder / 'gone', 'y', KINDS[0], 'y')])
        self.assertEqual(calls, [])                         # (nothing to compute: the one picture has nowhere to go)

    def test_the_picture_is_not_kept_once_for_every_version(self):
        self.source = self.photo('large.jpg', (1500, 1000))

        def peak(count):
            tracemalloc.start()
            self.addCleanup(tracemalloc.stop)
            self.write([Target(self.out, f'{count}-{index}', KINDS[index % 2], 'x') for index in range(count)])
            most = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            return most
        peak(1)
        one, eight = peak(1), peak(8)
        self.assertLess(eight, 1.1 * one)

    def test_the_progress_names_the_version(self):
        said = []
        self.write([Target(self.out, 'a', KINDS[1], '社群'), Target(self.out, 'b', KINDS[0], '原尺寸')], progress=said.append)
        self.assertIn('版本 1/2 · 社群 · 正在寫入 JPEG…', said)
        self.assertIn('版本 2/2 · 原尺寸 · 正在寫入 16-bit TIFF…', said)
        self.assertIn('正在套用局部修飾和顏色…', said)
        said.clear()
        export_photo(self.source, self.out, 'c', KINDS[1], self.cube, state=self.state, progress=said.append)
        self.assertFalse([text for text in said if '版本' in text])


class Failures(Folder):
    def test_one_that_fails_holds_up_none(self):
        def full(path, *arguments, **options):
            Path(path).write_bytes(b'half a file')
            raise OSError(28, 'No space left on device')
        with patch.object(exports, 'write_rendered_tiff', full), patch.object(exports, 'write_png16', side_effect=ValueError('broken')):
            first, second, third = self.write([Target(self.out, 'a', KINDS[0], 'a'), Target(self.out, 'b', KINDS[1], 'b'), Target(self.out, 'c', KINDS[3], 'c')])
        self.assertIsInstance(first.error, OSError)
        self.assertEqual(str(third.error), 'broken')
        self.assertIsNone(first.error.__traceback__)
        self.assertEqual([path.name for path in second.outputs], ['b.jpg'])
        self.assertEqual(self.files(), ['b.jpg'])
        self.no_pieces()

    def test_a_photo_that_cannot_be_computed_fails_in_every_version(self):
        with patch.object(exports, 'render_color', side_effect=MemoryError('no room')):
            outcomes = self.write([Target(self.out, 'a', KINDS[0], 'a'), Target(self.out, 'b', Formats(editable_dng=True), 'b')])
        self.assertEqual([str(outcome.error) for outcome in outcomes], ['no room'] * 2)
        self.assertEqual(self.files(), [])
        self.no_pieces()

    def test_stopped_in_the_middle(self):
        """What is finished stays, the rest leaves nothing, and nothing more is begun."""
        written = []

        def stop(text):
            written.append(text)
            if '版本 2/3' in text and 'TIFF' in text:
                raise CancelledError('stop')
        outcomes = self.write([Target(self.out, 'a', KINDS[1], 'a'), Target(self.out, 'b', KINDS[0], 'b'), Target(self.out, 'c', KINDS[1], 'c')], progress=stop)
        self.assertEqual([type(outcome.error) for outcome in outcomes], [type(None), CancelledError, CancelledError])
        self.assertEqual(self.files(), ['a.jpg'])
        self.assertFalse([text for text in written if '版本 3/3' in text])
        self.no_pieces()
        with self.assertRaises(CancelledError):
            export_photo(self.source, self.out, 'd', KINDS[0], self.cube, state=self.state, progress=lambda _text: (_ for _ in ()).throw(CancelledError('x')))

    def test_a_name_taken_meanwhile_is_not_written_over(self):
        (self.out / 'a.jpg').write_bytes(b'mine')
        first, second = self.write([Target(self.out, 'a', KINDS[1], 'a'), Target(self.out, 'b', KINDS[1], 'b')])
        self.assertIsInstance(first.error, FileExistsError)
        self.assertEqual((self.out / 'a.jpg').read_bytes(), b'mine')
        self.assertEqual(len(second.outputs), 1)

    def test_a_raw_copy_beside_the_others(self):
        """A copy of the RAW is not made from the picture: it is made for itself, first, and may fail for itself."""
        def copy(_source, dest, *_):
            raise ValueError('no converter')
        raw, load = self.photo('fake.jpg').rename(self.folder / 'fake.raf'), exports.load_photo
        with patch.object(exports, '_camera_raw_copy', copy), patch.object(exports, 'load_photo', lambda *_, **__: load(self.source)):
            outcomes = export_targets(raw, [Target(self.out, 'a', KINDS[1], 'a'), Target(self.out, 'b', Formats(raw_dng=True), 'b')], self.cube, state=self.state)
        self.assertEqual([str(outcome.error) for outcome in outcomes], ['None', 'no converter'])
        outcome, = export_targets(self.source, [Target(self.out, 'c', Formats(raw_dng=True), 'c')], self.cube, state=self.state)
        self.assertIn('RAW 來源', str(outcome.error))


class Batch(Folder):
    def test_photos_that_were_never_opened(self):
        photos = [self.photo(f'in/IMG_{number}.jpg', seed=number) for number in range(3)]
        said = []
        for workers in (1, 2):
            results = process_batch([self.entry(path) for path in photos], destination=self.out, workers=workers, names=VersionNames(self.versions(*BUILT_IN)),
                                    progress=lambda event: said.append(event.text))
            self.assertEqual([result.problems for result in results], [[]] * 3)
        self.assertEqual(self.files(), sorted(f'IMG_{number}{tail}' for number in range(3) for tail in (
            '.tif', '_02.tif', '_web.jpg', '_web_02.jpg', '_small.jpg', '_small_02.jpg')))
        self.assertIn('2/3 · IMG_1.jpg\n版本 2/3 · 社群 JPEG 2048 · 正在寫入 JPEG…', said)

    def test_the_results_come_in_the_order_of_the_photos(self):
        """The same file may be in the list more than once (a copy with an edit of its own): only the place tells them apart."""
        exposures = [round(.1 * number, 1) for number in range(8)]
        entries = [replace(self.entry(self.source), grade=Color(exposure=exposure)) for exposure in exposures]
        real = batch.export_groups

        def uneven(photo, *arguments, **options):           # (the first ones take longest: they end last)
            sleep(.05 * (.8 - photo.grade.exposure))
            return real(photo, *arguments, **options)
        with patch.object(batch, 'export_groups', uneven):
            for workers, options in itertools.product((1, 4), (dict(names=VersionNames(self.versions(*BUILT_IN[1:]))), dict(suffix='', formats=KINDS[1]))):
                results = process_batch(entries, destination=self.out, workers=workers, **options)
                self.assertEqual([result.photo.grade.exposure for result in results], exposures, (workers, options))
                self.assertEqual([result.problems for result in results], [[]] * 8)
                names = [[path.name for path in result.outputs] for result in results]
                self.assertEqual(len({name for row in names for name in row}), sum(map(len, names)))
                levels = [float(np.asarray(Image.open(result.outputs[0])).mean()) for result in results]
                self.assertEqual(levels, sorted(levels), (workers, options))        # (each file is of its own entry)

    def test_one_preset_is_the_export_there_was(self):
        """The same file, by its bytes, and the same name as the batch of 3.1 with the same settings."""
        preset = Preset('k', 'one', 'jpeg', 200, 88, True, 'screen', 60)
        former, now = self.out / 'former', self.out / 'now'
        former.mkdir(), now.mkdir()
        for folder, options in ((former, dict(suffix='', formats=preset.formats())), (now, dict(names=VersionNames([ready(preset, now, 'one')])))):
            process_batch([self.entry(self.source), self.entry(self.source)], destination=folder, **options)
        self.assertEqual({name: (former / name).read_bytes() for name in self.files(former)}, {name: (now / name).read_bytes() for name in self.files(now)})
        self.assertEqual(self.files(now), ['IMG_0007.jpg', 'IMG_0007_02.jpg'])

    def test_which_photo_which_version_and_why(self):
        damaged = self.folder / 'damaged.jpg'
        damaged.write_bytes(b'\xff\xd8 nothing')
        versions = [*self.versions(BUILT_IN[1]), Version('失蹤', KINDS[0], self.folder / 'gone')]
        first, second = process_batch([self.entry(damaged), self.entry(self.source)], destination=self.out, names=VersionNames(versions))
        self.assertEqual(len(first.problems), 2)
        self.assertTrue(first.problems[0].startswith('版本「社群 JPEG 2048」· '))
        self.assertEqual(second.problems, ['版本「失蹤」· 找不到輸出資料夾「gone」。它可能已被移動或刪除，或所在的磁碟沒有連接。'])
        self.assertEqual([path.name for path in second.outputs], ['IMG_0007_web.jpg'])


class FileNames(Folder):
    def names(self, *versions, role='', sources=None):
        names = VersionNames(versions, role)
        return [[target.stem for target in names.targets(source, index)] for index, source in enumerate(sources or [self.source])]

    def test_two_presets_with_one_name_in_one_folder(self):
        plain = Version('a', KINDS[1], self.out)
        self.assertEqual(self.names(plain, replace(plain, name='b'), Version('c', KINDS[1], self.out, NameRule())), [['IMG_0007', 'IMG_0007_02', 'IMG_0007_03']])
        self.assertEqual(self.names(plain, Version('b', KINDS[0], self.out)), [['IMG_0007', 'IMG_0007']])          # (.jpg and .tif)
        again = self.out / '..' / self.out.name         # (the same folder, written another way; a link needs a right on Windows)
        self.assertNotEqual(again, self.out)
        self.assertEqual(self.names(plain, replace(plain, folder=again)), [['IMG_0007', 'IMG_0007_02']])

    def test_never_the_photo_itself(self):
        before = self.source.read_bytes()
        for rule in (None, NameRule()):
            version = Version('a', KINDS[1], self.folder, rule)
            target, = VersionNames([version]).targets(self.source, 0)
            self.assertNotEqual(target.stem, 'IMG_0007')
            outcome, = self.write([target])
            self.assertIsNone(outcome.error)
        self.assertEqual(self.source.read_bytes(), before)

    def test_without_a_rule_the_name_keeps_its_bytes(self):
        apart = unicodedata.normalize('NFD', 'Café が')
        source = Path(self.folder / f'{apart}.jpg')
        self.assertEqual(self.names(Version('a', KINDS[1], self.out), sources=[source]), [[apart]])
        self.assertEqual(self.names(Version('a', KINDS[1], self.out, NameRule()), sources=[source]), [[unicodedata.normalize('NFC', apart)]])
        self.assertEqual(export_presets.example(Preset('k', 'n'), source), apart + '.jpg')

    def test_a_rule_with_everything(self):
        exif = Image.Exif()
        exif.get_ifd(34665)[36867] = '2026:12:15 21:07:56'
        dated = self.photo('dated.jpg', exif=exif)
        rule = NameRule((Part('date'), Part('role'), Part('number', start=5), Part('version')))
        version = Version('小圖', KINDS[1], self.out, rule)
        self.assertEqual(self.names(version, role='初音', sources=[dated, self.source]), [['20261215_初音_005_小圖'], ['無日期_初音_006_小圖']])
        os.utime(self.source, (1e9, 1e9))
        changed, = self.names(Version('x', KINDS[1], self.out, replace(rule, use_changed=True)))
        self.assertTrue(changed[0].startswith('20010909_'))

    def test_folders(self):
        place = export_presets.place
        self.assertEqual(place(self.out, ''), (self.out, False))
        self.assertEqual(place(self.out, 'web/large'), (self.out / 'web' / 'large', True))
        self.assertEqual(place(self.out, '../../etc'), (self.out / 'etc', True))
        self.assertEqual(place(self.out, '..'), (self.out, False))
        self.assertEqual(place(self.out, 'a:b\\CON'), (self.out / 'a_b' / '_CON', True))
        self.assertEqual(place(self.out, str(self.folder)), (self.folder, False))
        version = ready(Preset('k', 'n', folder='web'), self.out, 'n')
        VersionNames([version])
        self.assertTrue((self.out / 'web').is_dir())
        VersionNames([replace(version, folder=self.out / 'web' / 'x', made=False)])
        self.assertFalse((self.out / 'web' / 'x').exists())


class Kept(unittest.TestCase):
    def test_there_and_back(self):
        settings = Settings()
        presets, ticked = export_presets.load(settings)
        self.assertEqual((presets, ticked), (BUILT_IN, set()))
        mine = Preset('k', '客戶', 'webp', 1234, 70, False, 'matte', 85, {'watermark_text': '© 林'}, 'web', NameRule((Part('date'), Part('number'))))
        export_presets.store(settings, (mine, *presets))
        export_presets.store_ticked(settings, {'k', 'long gone'})
        self.assertEqual(export_presets.load(settings), ((mine, *presets), {'k'}))
        export_presets.store(settings, ())
        self.assertEqual(export_presets.load(settings), ((), set()))            # (the examples were deleted: they stay away)

    def test_what_a_later_version_wrote_is_kept(self):
        data = {'layout': 9, 'presets': [{'key': 'a', 'name': 'x', 'kind': 'avif', 'depth': 10}, {'key': 'b', 'name': 'y', 'kind': 'jpeg', 'border': {'width': 3}}]}
        first, second = export_presets.from_json(json.dumps(data))
        self.assertFalse(first.known)
        self.assertEqual((first.to_data()['kind'], first.to_data()['depth'], second.to_data()['border']), ('avif', 10, {'width': 3}))
        settings = Settings({export_presets.LIST: json.dumps(data), export_presets.TICKED: '["a", "b"]'})
        self.assertEqual(export_presets.load(settings)[1], {'b'})

    def test_damaged_settings(self):
        for text in ('{', '[]', '{"presets": 1}', 'null', '[' * 99999):
            settings = Settings({export_presets.LIST: text, export_presets.TICKED: '{'})
            self.assertEqual(export_presets.load(settings), (BUILT_IN, set()))
            self.assertEqual(settings[export_presets.ASIDE], text)
        self.assertEqual(export_presets.load(Settings({export_presets.LIST: 5, export_presets.TICKED: 'null'})), (BUILT_IN, set()))
        found = export_presets.from_json(json.dumps({'presets': [3, {}, {'kind': 5}, {'kind': 'jpeg', 'key': 'a', 'long_edge': 1e9, 'quality': -4, 'sharpen': 'x', 'amount': None,
                                                                                  'name': 7, 'rule': 5, 'watermark': 'x', 'metadata': 'no', 'folder': []}, {'kind': 'png', 'key': 'a'}]}))
        self.assertEqual([preset.kind for preset in found], ['jpeg', 'png'])
        self.assertEqual(found[0], Preset('a', '?', 'jpeg', 0, 10))
        self.assertNotEqual(found[0].key, found[1].key)
        for preset in found:
            preset.formats()

    def test_the_encoder_is_set_as_in_the_simple_window(self):
        for quality, sampling in ((95, 0), (90, 0), (89, 2), (100, 0)):
            encoding = export_presets.encoding_for(quality, True)
            self.assertEqual((encoding.jpeg_quality, encoding.jpeg_subsampling, encoding.webp_lossless), (quality, sampling, quality == 100))
        for preset in BUILT_IN:
            self.assertTrue(preset.formats().plain_names)


if __name__ == '__main__':
    unittest.main()
