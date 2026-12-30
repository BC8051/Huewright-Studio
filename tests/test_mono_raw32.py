"""3.2 (2-4): RAW files of a sensor without colour filters (black and white) could not be opened: "Expected a non-empty RGB16
image".

LibRaw gives one channel for them and every step after it expects three. They are developed as three equal channels now, by
both engines, without the steps that are about colour. No file of such a camera was at hand: the files here are written to the
DNG standard (PhotometricInterpretation LinearRaw, one sample a pixel, 16 bits), and the program says no more than that such
files can be tried."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from tone_relay import cameras, exports, i18n, imaging, raw_denoise  # noqa: E402
from tone_relay.color import build_cube, srgb_to_linear  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.imaging import load_photo, open_raw, quick_preview, thumbnail_photo  # noqa: E402
from tone_relay.raw_engine import LOOKS, RawOptions  # noqa: E402

BLACK, WHITE = 512, 15000


def scene(height=360, width=540, noise=.003):
    """Linear light, 0 to 1 and a little above: a ramp, a dark square top left, a white line, some texture."""
    y, x = np.mgrid[:height, :width].astype(np.float32)
    light = .02 + .5 * (x / width) ** 2 + .10 * np.sin(y / 23) * np.cos(x / 31) * (x / width)
    light[:40, :40] = .001
    light[180:200] = 1.1
    return np.clip(light + np.random.default_rng(3).normal(0, noise, light.shape), 0, None).astype(np.float32)


def write(path, light, *, orientation=1, active=None, crop=None, black=BLACK, samples=1):
    """A DNG as a camera without colour filters writes one. `active`: ActiveArea (top, left, bottom, right); `crop`:
    DefaultCrop (left, top, width, height)."""
    values = np.clip(np.rint(light * (WHITE - black) + black), 0, 65535).astype(np.uint16)
    tags = [(271, 's', 0, 'Test', True), (272, 's', 0, 'One Channel', True), (274, 'H', 1, orientation, True),
            (34855, 'H', 1, 800, True), (50706, 'B', 4, bytes((1, 4, 0, 0)), True), (50707, 'B', 4, bytes((1, 1, 0, 0)), True),
            (50708, 's', 0, 'Test One Channel', True), (50714, 'H', samples, (black,) * samples if samples > 1 else black, True),
            (50717, 'I', samples, (WHITE,) * samples if samples > 1 else WHITE, True)]
    if active:
        tags.append((50829, 'I', 4, active, True))
    if crop:
        tags += [(50719, 'I', 2, crop[:2], True), (50720, 'I', 2, crop[2:], True)]
    if samples > 1:
        tifffile.imwrite(path, np.repeat(values[..., None], samples, -1), photometric=34892, metadata=None, extratags=tags)
        return path
    tifffile.imwrite(path, values, photometric='minisblack', metadata=None, extratags=tags, rowsperstrip=len(values))
    with tifffile.TiffFile(path, mode='r+b') as tif:        # (tifffile writes LinearRaw with three channels only)
        tif.pages[0].tags[262].overwrite(34892, dtype='H')
    return path


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.light = scene()
        self.plain = write(self.folder / 'plain.dng', self.light)

    def grey(self, image, about=None):
        self.assertEqual((image.dtype, image.ndim, image.shape[2]), (np.uint16, 3, 3), about)
        for channel in (0, 2):
            np.testing.assert_array_equal(image[..., channel], image[..., 1], about)
        return image[..., 1]

    def follows(self, picture, light, about=None):
        """The picture is the scene: brighter where it is brighter, over the whole range."""
        light = light[:picture.shape[0], :picture.shape[1]]
        levels = [float(np.median(picture[(light > low) & (light <= high)]))
                  for low, high in ((0, .004), (.02, .03), (.08, .1), (.2, .24), (.38, .44), (1., 2.))]
        self.assertEqual(levels, sorted(levels), about)
        self.assertGreater(levels[-1] - levels[0], 40000, about)


class Develops(Files):
    def test_every_engine_and_look_gives_the_scene_in_grey(self):
        options = [RawOptions(look=look) for look in LOOKS] + [
            RawOptions('fp32', method) for method in ('auto', 'linear', 'ahd', 'lmmse')] + [
            RawOptions(luma_noise=1., colour_noise=1., false_colour=1., hot_pixels=1., sharpen=1.5),
            RawOptions(colour_noise=0., false_colour=0., hot_pixels=0., sharpen=0.), RawOptions(distortion=30.)]
        for option in options:
            for side in (300, None):
                about = option, side
                photo = load_photo(self.plain, side, raw_options=option)
                picture = self.grey(photo.image, about)
                self.assertEqual((photo.size, photo.is_raw), ((540, 360), True), about)
                self.assertEqual(max(picture.shape), 270 if side and option.engine == 'legacy' else side or 540, about)
                if side is None and not option.distortion:
                    self.follows(picture, self.light, about)
                    if option.engine == 'fp32':
                        self.assertEqual((photo.diagnostics.method, photo.diagnostics.fallback), ('FP32 monochrome', ''), about)

    def test_the_tone_is_applied_to_the_light_the_sensor_measured(self):
        """The first step is exact: LibRaw's linear channel is (value - black) / (white - black)."""
        from tone_relay import raw_develop
        seen, tone = [], raw_develop._tone_curve
        with patch.object(raw_develop, '_tone_curve', lambda image, *more: (seen.append(image.copy()), tone(image, *more))[1]):
            load_photo(self.plain, raw_options=RawOptions(hot_pixels=0.))
        with closing(open_raw(self.plain)) as raw:
            values = raw.raw_image_visible.astype(np.float64)
        wanted = np.clip((values - BLACK) / (WHITE - BLACK), 0, 1) * 65535
        self.assertLess(np.abs(self.grey(seen[0]).astype(np.float64) - wanted).max(), 4)

    def test_a_masked_border_and_a_camera_held_upright(self):
        padded = np.zeros((380, 570), np.float32)
        padded[12:372, 20:560] = self.light
        cropped = write(self.folder / 'crop.dng', padded, active=(12, 20, 372, 560), crop=(4, 4, 532, 352))
        plain = self.grey(load_photo(self.plain).image)
        for option in (RawOptions(), RawOptions('fp32')):
            photo = load_photo(cropped, raw_options=option)
            self.assertEqual(photo.size, (540, 360))
            self.follows(self.grey(photo.image), self.light, option)
        np.testing.assert_array_equal(self.grey(load_photo(cropped).image), plain)          # (the border is no part of it)
        for orientation, turns in ((6, 3), (8, 1), (3, 2)):
            turned = write(self.folder / f'turned{orientation}.dng', self.light, orientation=orientation)
            for option in (RawOptions(), RawOptions('fp32')):
                photo = load_photo(turned, raw_options=option)
                upright = self.grey(load_photo(self.plain, raw_options=option).image)
                self.assertEqual(photo.size, (360, 540) if turns % 2 else (540, 360))
                apart = np.abs(self.grey(photo.image).astype(int) - np.rot90(upright, turns)).max()
                self.assertLessEqual(apart, 4, (orientation, option.engine))    # (the tone is fitted on a small copy)

    def test_other_black_levels(self):
        for black in (0, 64, 2048):
            path = write(self.folder / f'black{black}.dng', self.light, black=black)
            for engine in ('legacy', 'fp32'):
                self.follows(self.grey(load_photo(path, raw_options=RawOptions(engine)).image), self.light, (black, engine))

    def test_the_settings_about_colour_do_nothing_and_do_no_harm(self):
        plain = load_photo(self.plain).image
        for change in (dict(colour_noise=1.), dict(false_colour=0.), dict(wb_kelvin=3200), dict(wb_kelvin=12000)):
            for side in (400, None):                    # (a file with a temperature that cannot be applied is refused otherwise)
                photo = load_photo(self.plain, side, raw_options=RawOptions(**change))
                self.assertIsNone(photo.as_shot_wb, change)
                if side is None:
                    np.testing.assert_array_equal(photo.image, plain, change)
        self.assertGreater(np.abs(load_photo(self.plain, raw_options=RawOptions(luma_noise=1.)).image.astype(int) - plain).max(), 50)

    def test_a_hot_site_is_repaired(self):
        spotted = self.light.copy()
        spotted[60, 100] = spotted[250, 60] = .8
        path = write(self.folder / 'hot.dng', spotted)
        kept, repaired = (self.grey(load_photo(path, raw_options=RawOptions(hot_pixels=amount, sharpen=0.)).image)
                          for amount in (0., .25))
        for y, x in ((60, 100), (250, 60)):
            self.assertGreater(int(kept[y, x]) - int(repaired[y, x]), 8000)

    def test_the_ai_raw_noise_reduction_brings_no_colour(self):
        def network(image, *, key=None, **_):           # (its model is fetched on request: what it may answer, with a cast)
            soft = np.repeat(image[..., 1:2], 3, 2).astype(np.float32) * (1.03, 1., .96)
            return np.clip(soft, 0, 65535).astype(np.uint16)
        with patch.object(raw_denoise, 'available', lambda: True), patch.object(raw_denoise, 'clean', network):
            for side in (400, None):
                self.grey(load_photo(self.plain, side, raw_options=RawOptions(ai_denoise=.8)).image, side)

    def test_film_negatives(self):
        for mode in ('mono', 'color'):
            for engine in ('legacy', 'fp32'):
                image = load_photo(self.plain, raw_options=RawOptions(engine), negative=Negative(mode)).image
                self.assertEqual(image.shape, (360, 540, 3))
                if mode == 'mono':
                    self.grey(image, engine)


class TheRestOfTheProgram(Files):
    def test_thumbnail_and_quick_look(self):
        self.grey(thumbnail_photo(self.plain, 112))
        self.assertIsNone(quick_preview(self.plain))            # (no JPEG in it: the develop is waited for)

    def test_exports(self):
        state = EditSettings()
        cube = build_cube(None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade)
        whole = load_photo(self.plain).image
        files = {file.name: file for file in export_photo(self.plain, self.folder, 'out', Formats(
            raw_dng=True, editable_dng=True, linear_dng=True, tiff=True, jpeg=True, png=True), cube, state=state)}
        np.testing.assert_array_equal(load_photo(files['out_Rendered.tif']).image, whole)
        jpeg = load_photo(files['out_Rendered.jpg']).image
        self.assertLess(np.abs(jpeg.astype(int) - whole).max(), 257 * 40)
        self.assertLess(np.ptp(jpeg.astype(int), axis=2).max(), 257 * 3)
        # the copy of the RAW: the sensor's values, and developed again the same picture
        copy = next(file for name, file in files.items() if name.endswith('_RAW.dng'))
        with closing(open_raw(self.plain)) as first, closing(open_raw(copy)) as second:
            np.testing.assert_array_equal(first.raw_image, second.raw_image)
        np.testing.assert_array_equal(load_photo(copy).image, whole)
        editable = load_photo(next(file for name, file in files.items() if name.endswith('_Editable.dng'))).image
        self.assertLess(np.abs(editable.astype(int) - whole).max(), 200)

    def test_a_finished_linear_dng_of_three_channels_is_still_no_raw_to_copy(self):
        linear = write(self.folder / 'linear.dng', self.light, samples=3)
        self.assertFalse(exports._of_the_sensor(linear))
        with self.assertRaisesRegex(ValueError, '線性 DNG'):
            exports._camera_raw_copy(linear, self.folder / 'copy.dng', False)

    def test_what_is_said_of_it(self):
        """No camera is named, and nothing is promised: no file of a real one has been seen."""
        note = load_photo(self.plain, 400).camera_note
        self.assertEqual(note, cameras.MONO)
        self.assertIn('可以嘗試開啟', note)
        self.assertNotIn('支援', note)
        for language in ('en', 'zh-Hans'):
            self.assertIn(note, i18n._catalog()[language])

    def test_in_the_window(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from tone_relay import desktop
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                               data_dir=self.folder / 'data')
        w._alert = lambda *said: self.fail(said)

        def wait(ready, what):
            end = monotonic() + 90
            while not ready():
                self.assertLess(monotonic(), end, what)
                app.processEvents()
                sleep(.003)

        def rest():
            wait(lambda: w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                 and not w.preview_running and w.last_preview == w.preview_revision and not w.preview_failed, w.status.text())
        w.show()
        w.add_files([str(self.plain)])
        rest()
        shot = w.current
        self.assertTrue(w.kelvin_knob.isHidden())               # no colour temperature to set
        self.assertFalse(w.grade_knobs['warmth'].isHidden())    # (a tone laid over the finished picture works on any)
        self.assertEqual(w.camera_note.text(), cameras.MONO)
        self.grey(w.preview_pixels)
        for change in (dict(raw=replace(shot.raw, wb_kelvin=4300)), dict(raw=replace(shot.raw, engine='fp32')),
                       dict(raw=replace(shot.raw, look='adaptive', luma_noise=.6)),
                       dict(grade=replace(shot.grade, exposure=.4, contrast=.3))):
            w._change_photo('x', **change)
            w._sync()
            w._queue_preview(1)
            rest()
            # (the develop is grey to the last code; a grade rounds the channels for itself, on any grey photo: one of 65535)
            self.assertLessEqual(np.ptp(w.preview_pixels.astype(int), axis=2).max(), 1 if 'grade' in change else 0, change)
        w._arm_neutral_picker(True)
        w._sample_point_color((.6, .5))                         # the picker on a grey: nothing to balance
        rest()
        self.assertLess(np.ptp(w.preview_pixels.astype(int), axis=2).max(), 400)
        w._set_neutral_sample(srgb_to_linear(np.array([.5, .5, .5], np.float32)))
        w.close()
        wait(lambda: w.closed, 'closed')
        w.deleteLater()


class NotOfACamera(unittest.TestCase):
    def test_a_file_that_is_no_picture_is_told_as_before(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = Path(folder) / 'a.dng'
            path.write_bytes(b'II*\0' + bytes(64))
            with self.assertRaises(ValueError):
                imaging.load_photo(path)


if __name__ == '__main__':
    unittest.main()
