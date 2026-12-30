"""Exports in Display P3 and Adobe RGB, and gradients without steps in 8 bits (3.2): `colour_spaces`, `exports`, the windows."""
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import imagecodecs  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageCms  # noqa: E402

import test_export_versions32 as versions32  # noqa: E402
import test_export_versions_window32 as window32  # noqa: E402
from tone_relay import colour_spaces, export_presets, export_versions, exports, output_space  # noqa: E402
from tone_relay.export_presets import Preset  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.output_finish import EncodingOptions  # noqa: E402
from tone_relay.social_layout import Frame  # noqa: E402

WIDER = 'p3', 'adobe'
FLAT = 'tiff', 'png', 'psd', 'jpeg', 'webp'


def pixels(seed=1, shape=(90, 120, 3)):
    made = np.random.default_rng(seed).integers(0, 65536, shape, np.uint16)
    made[0, :8] = [(65535,) * 3, (0,) * 3, (65535, 0, 0), (0, 65535, 0), (0, 0, 65535), (65535, 65535, 0), (32768,) * 3, (3, 2, 1)]
    return made


def through(engine, image, source, target):
    """An RGB16 picture through LittleCMS: `imagecodecs` with floats, Pillow with 8 bits."""
    if engine == 'floats':
        return imagecodecs.cms_transform(image / 65535, source, target, colorspace='rgb', outcolorspace='rgb', outdtype='f8', intent=1)
    small = Image.fromarray(((image.astype(np.uint32) + 128) // 257).astype(np.uint8))
    profiles = [ImageCms.ImageCmsProfile(BytesIO(data)) for data in (source, target)]
    return np.asarray(ImageCms.profileToProfile(small, *profiles, renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)) / 255


class Spaces(unittest.TestCase):
    def test_the_profiles_are_what_was_published(self):
        """Apple's Display P3 and Adobe's description of Adobe RGB (1998): the columns in the connection space."""
        for key, columns in (('p3', ((.51512, .24120, -.00105), (.29198, .69225, .04189), (.15710, .06657, .78407))),
                             ('adobe', ((.60974, .31111, .01947), (.20528, .62567, .06087), (.14919, .06322, .74457)))):
            data = colour_spaces.profile(key)
            self.assertEqual((int.from_bytes(data[:4], 'big'), data[36:40], data), (len(data), b'acsp', colour_spaces.profile(key)))
            self.assertLess(len(data), 600)
            for name, wanted in zip((b'rXYZ', b'gXYZ', b'bXYZ'), columns):
                at = int.from_bytes(data[data.index(name, 128) + 4:][:4], 'big')
                found = np.frombuffer(data[at + 8:at + 20], '>i4') / 65536
                np.testing.assert_allclose(found, wanted, atol=4e-5)
            opened = ImageCms.ImageCmsProfile(BytesIO(data))
            self.assertEqual(ImageCms.getProfileDescription(opened).strip(), colour_spaces.SPACES[key].name)
        self.assertEqual((colour_spaces.known('p3'), colour_spaces.known('rec2020')), ('p3', 'srgb'))

    def test_the_numbers_are_those_of_littlecms(self):
        image, srgb = pixels(), colour_spaces.profile('srgb')
        for key in WIDER:
            made, profile = colour_spaces.convert(image, key), colour_spaces.profile(key)
            light = colour_spaces.decode(image / 65535) @ np.linalg.solve(
                colour_spaces.to_xyz(colour_spaces.SPACES[key]), colour_spaces.to_xyz(colour_spaces.SPACES['srgb'])).T
            self.assertGreater(light.min(), -1e-9)          # (sRGB lies within both: nothing has to be cut)
            self.assertLess(light.max(), 1 + 1e-9)
            exact = colour_spaces.encode(np.clip(light, 0, 1), colour_spaces.SPACES[key].gamma) * 65535
            self.assertLessEqual(np.abs(made - exact).max(), 1.)
            apart = np.abs(through('floats', image, srgb, profile) * 65535 - made)
            self.assertLess(np.quantile(apart, .999), 30)
            self.assertLessEqual(np.abs(through('small', image, srgb, profile) * 255 -
                                        (colour_spaces.convert(((image.astype(np.uint32) + 128) // 257 * 257).astype(np.uint16), key) / 257).round()).max(), 2)
            self.assertLess(np.quantile(np.abs(through('floats', made, profile, srgb) * 65535 - image), .999), 40)       # and back
            grey = np.arange(65536, dtype=np.uint16)[None, :, None].repeat(3, 2)
            found = colour_spaces.convert(grey, key).astype(int)
            self.assertLessEqual(np.ptp(found, axis=2).max(), 1)        # (grey stays grey, black black and white white)
            self.assertTrue((np.diff(found[0, :, 1]) >= 0).all())
            self.assertEqual((found[0, 0].tolist(), found[0, -1].tolist()), ([0] * 3, [65535] * 3))

    def test_the_picture_is_only_read(self):
        image = pixels()
        image.flags.writeable = False
        kept = image.copy()
        self.assertIs(colour_spaces.convert(image, 'srgb'), image)
        self.assertIsNot(colour_spaces.convert(image, 'p3'), image)
        np.testing.assert_array_equal(image, kept)


class Files(versions32.Folder):
    def written(self, name, **formats):
        return export_photo(self.source, self.out, name, Formats(plain_names=True, **formats), self.cube, state=self.state)

    def icc(self, path):
        if path.suffix == '.psd':
            data = path.read_bytes()
            at = data.index(b'8BIM' + (1039).to_bytes(2, 'big'))
            return data[at + 12:at + 12 + int.from_bytes(data[at + 8:at + 12], 'big')]
        with Image.open(path) as image:
            return image.info['icc_profile']

    def test_every_type_shows_the_same_colours_in_every_space(self):
        encoding = EncodingOptions(jpeg_quality=100, preserve_metadata=True)
        exif = Image.Exif()
        exif[271] = 'FUJIFILM'
        with Image.open(self.source) as image:              # (a photo that says how it was taken: the exports say so too)
            image.load()
        image.save(self.source, quality=95, exif=exif)
        HIGH, WIDE = load_photo(self.written('size', tiff=True)[0]).image.shape[:2]
        for kind in FLAT:
            plain, = self.written(f'{kind}-srgb', **{kind: True}, encoding=encoding)
            for key in WIDER:
                path, = self.written(f'{kind}-{key}', **{kind: True}, encoding=encoding, space=key)
                self.assertEqual(self.icc(path), colour_spaces.profile(key), path.name)
                self.assertNotEqual(self.icc(plain), self.icc(path))
                if kind == 'psd':
                    made, former = (np.moveaxis(np.frombuffer(one.read_bytes()[-WIDE * HIGH * 6:], '>u2').reshape(3, HIGH, WIDE), 0, -1).astype(np.uint16)
                                    for one in (path, plain))
                    np.testing.assert_array_equal(made, colour_spaces.convert(np.ascontiguousarray(former), key))
                    continue
                apart = np.abs(load_photo(path).image.astype(int) - load_photo(plain).image) / 257
                self.assertLess(np.quantile(apart, .99), 8 if kind == 'jpeg' else 4 if kind == 'webp' else .2, path.name)
                if kind not in ('jpeg', 'webp', 'tiff'):
                    continue
                with Image.open(path) as image:
                    exif = image.getexif().get_ifd(34665)
                    if kind != 'tiff':
                        self.assertEqual(exif.get(40961), 65535)
                        self.assertEqual(image.getexif().get_ifd(40965).get(1), 'R03' if key == 'adobe' else None)

    def test_the_paper_and_the_watermark_go_along(self):
        frame, mark = Frame(.1, '1:1', '#c04020'), exports.Watermark(versions32.MARK)
        plain, = self.written('a', tiff=True, frame=frame, watermark=mark, long_edge=100)
        for key in WIDER:
            path, = self.written(key, tiff=True, frame=frame, watermark=mark, long_edge=100, space=key)
            found = load_photo(path).image
            self.assertLess(np.abs(found.astype(int) - load_photo(plain).image).max(), 257)
            np.testing.assert_allclose(found[1, 1] / 257, (0xc0, 0x40, 0x20), atol=.2)

    def test_srgb_never_comes_near_it(self):
        with patch.object(colour_spaces, 'convert', side_effect=AssertionError('converted')), patch.object(exports, '_grain', side_effect=AssertionError('grain')):
            for number, formats in enumerate((*versions32.KINDS, Preset('k', 'n', 'jpeg', 100).formats())):
                self.assertTrue(export_photo(self.source, self.out, str(number), formats, self.cube, state=self.state))


class Smooth(versions32.Folder):
    def test_no_steps_in_a_gradient(self):
        ramp = np.linspace(20000, 23000, 1500)[None, :, None].repeat(400, 0).repeat(3, 2).astype(np.uint16)
        plain, smooth = (np.asarray(exports._encoder_rgb8(ramp, on)).astype(float) for on in (False, True))
        column = lambda found: found[..., 0].mean(0) - ramp[0, :, 0] / 257
        self.assertGreater(np.abs(column(plain)).max(), .45)                        # half a step off, along every line
        self.assertLess(np.abs(column(smooth)).max(), .1)
        self.assertLessEqual(np.abs(smooth - ramp / 257).max(), 1.)                 # never by more than a step
        self.assertTrue((np.ptp(smooth, axis=2) == 0).all())                        # no colour in it

    def test_the_same_each_time_and_what_is_exact_stays(self):
        image = pixels(shape=(700, 530, 3))
        first = np.asarray(exports._encoder_rgb8(image, True))
        exports._grain.cache_clear()
        np.testing.assert_array_equal(np.asarray(exports._encoder_rgb8(image, True)), first)
        often = np.bincount(exports._grain().ravel())
        self.assertEqual((len(often), int(np.ptp(often))), (257, 1))        # (each number as often as the others)
        self.assertEqual((exports._grain()[:2, :4].tolist()), GRAIN)
        exact = (image // 257 * 257).astype(np.uint16)
        np.testing.assert_array_equal(np.asarray(exports._encoder_rgb8(exact, True)), exact // 257)

    def test_only_files_of_8_bits(self):
        for kind in FLAT:
            files = [export_photo(self.source, self.folder / name, 'a', Formats(plain_names=True, **{kind: True}, smooth=smooth, encoding=EncodingOptions(jpeg_quality=95)), self.cube, state=self.state)[0]
                     for name, smooth in (('one', False), ('two', True), ('three', True)) if (self.folder / name).mkdir(exist_ok=True) or True]
            data = [path.read_bytes() if kind not in ('tiff', 'png', 'psd') else load_photo(path).image.tobytes() if kind != 'psd' else path.read_bytes()[-9000:] for path in files]
            self.assertEqual((data[0] == data[1], data[1] == data[2] or kind == 'webp'), (kind not in ('jpeg', 'webp'), True), kind)
            for path in files:
                path.unlink()

    def test_not_where_the_compression_takes_it_away(self):
        self.assertEqual([exports.keeps_grain(*one) for one in (('jpeg', 94), ('jpeg', 95), ('webp', 99), ('webp', 100), ('tiff', 100))], [False, True, False, True, False])
        for more in ({'jpeg': True, 'encoding': EncodingOptions(jpeg_quality=94)}, {'webp': True, 'encoding': EncodingOptions(webp_lossless=False, webp_quality=100)}):
            data = [export_photo(self.source, self.out, f'{sorted(more)[-1]}-{smooth}', Formats(plain_names=True, smooth=smooth, **more), self.cube,
                                 state=self.state)[0].read_bytes() for smooth in (False, True)]
            self.assertEqual(*data)


class Presets(unittest.TestCase):
    def test_kept_only_where_it_is_not_the_usual(self):
        usual = Preset('k', 'n')
        self.assertFalse({'space', 'smooth'} & set(usual.to_data()))
        for preset in (usual, replace(usual, space='adobe'), replace(usual, space='p3', smooth=True)):
            self.assertEqual(export_presets.from_json(export_presets.to_json([preset])), (preset,))
            self.assertEqual((preset.formats().space, preset.formats().smooth), (preset.space, preset.smooth))
        later = Preset.from_data({**usual.to_data(), 'space': 'rec2020', 'smooth': 'much'})
        self.assertEqual((later.space, later.smooth, later.to_data()['space']), ('srgb', False, 'rec2020'))
        self.assertEqual(json.loads(export_presets.to_json([later]))['presets'][0]['space'], 'rec2020')
        self.assertIn('Display P3', export_versions.in_words(replace(usual, space='p3')))


class Windows(window32.Window):
    STYLED = False

    def test_the_choice_and_what_is_said_beside_it(self):
        self.open()
        dialog = self.dialog()
        dialog.show()
        self.assertEqual((dialog.space.space(), dialog.space.note.isHidden(), dialog.smooth.isChecked()), ('srgb', True, False))
        dialog.space.choice.setCurrentIndex(1)
        self.assertEqual((dialog.space.space(), dialog.space.note.isHidden(), dialog.space.note.text()), ('p3', False, output_space.SAME_COLOURS))
        self.assertEqual(dialog._as_preset().space, 'p3')
        dialog.kind.setCurrentIndex(dialog.kind.findData('jpeg'))
        dialog.quality.setValue(94)
        self.assertFalse(dialog.smooth.isEnabled())
        dialog.quality.setValue(95)
        self.assertTrue(dialog.smooth.isEnabled())
        dialog.smooth.setChecked(True)
        dialog.check()
        self.assertEqual((dialog.formats.space, dialog.formats.smooth), ('p3', True))
        again = self.dialog()
        self.assertEqual((again.space.space(), again.smooth.isChecked()), ('p3', True))
        again.kind.setCurrentIndex(again.kind.findData('tiff'))
        self.assertFalse(again.smooth.isEnabled())

    def test_the_classic_window(self):
        from tone_relay.desktop import ExportDialog
        self.open()
        dialog = ExportDialog(self.w, self.w.current, self.out, None)
        self.addCleanup(dialog.deleteLater)
        dialog.finish.output_space.choice.setCurrentIndex(2)
        dialog.finish.smooth.setChecked(True)
        dialog.filename.setText('classic')
        dialog.tiff.setChecked(True)
        dialog.check()
        self.assertEqual((dialog.formats.space, dialog.formats.smooth, self.settings.value('export_space')), ('adobe', True, 'adobe'))


GRAIN = [[133, 78, 104, 137], [33, 249, 230, 107]]          # (the same numbers on every computer)

if __name__ == '__main__':
    unittest.main()
