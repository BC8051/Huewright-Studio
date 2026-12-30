"""Studio 2.8 (2026-12-24): the 'scene' look of the Legacy camera-RAW develop, a third look to choose.

Owner, comparing nine of his photos with Lightroom's default (Adobe Color, every slider 0): the brightness differs
from photo to photo, some darker and some brighter (-6.0 to +5.2 L at our L 50). The looks of 2.5 take the tone
curve from the camera's JPEG by matching luminance ranks, and the camera does not render luminance alone: its film
simulation makes some colours lighter and some darker, so the same exposure got another curve in another photo.
Lightroom's rendering of the nine is one curve of the sensor's exposure times what the file says it was held
back by (a RAF's raw exposure bias: 0.72 stops at DR100, 1.72 at DR200). 'scene' does that
(`raw_develop._scene_curve`, `raw_exposure.lift`): against Lightroom -0.6 to +1.0 L at our L 50 on the nine.

It is not the look of a new photo. The condition for that was that highlights are not clipped harder than with
'standard', and on the nine photos they are: the share of pixels with a channel at the top grows on six (by up
to 5.9 points of the frame), and on one backlit photo 14.7 % of the frame is within 5 of white in all channels
where 'standard' has 11.3 % and Lightroom 11.9 %. So 'standard' stays the default and every stored photo keeps
the look it was made with; `RawOptions.look` is the one place that says which look a new photo gets.

The same day the owner asked for that to be mended and for several versions to try: 'scene_soft' and 'scene_wide'
(class Variants) have the same mid tones and a bright end at which no channel reaches the display's limit.

Everything here is made by the test itself except the last class, which develops the X-T5 fixture.
"""
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest import mock
import zlib

import numpy as np

from tone_relay import copy_settings, edit_state, raw_clean, raw_develop, raw_exposure, same_scene
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.film_negative import Negative
from tone_relay.raw_engine import (COLOUR_FIELDS, DETAIL_FIELDS, FORMER_LOOK, FRAME_FIELDS, LEGACY, LENS_FIELDS, LOOK_FIELDS, LOOKS, SCENE_LOOKS,
                                   SHADE_FIELDS, RawOptions)

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
WEIGHTS = raw_develop.LUMINANCE.astype(np.float64)[0]
STOPS = raw_develop._scene_stops()


def lightness(luminance):
    """CIE L* of a relative luminance, written out."""
    luminance = np.asarray(luminance, np.float64)
    return np.where(luminance > 216 / 24389, 116 * np.cbrt(luminance) - 16, 24389 / 27 * luminance)


def scene(low=.002, high=.5, height=416, width=624, seed=5):
    """Scene luminance in smooth patches from deep shadow to `high` (nothing near the sensor's white)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    wave = .5 + .25 * np.sin(xx / width * 9.1 + yy / height * 3.3) + .25 * np.sin(yy / height * 7.7 - xx / width * 2.1)
    light = np.exp(np.log(low) + (np.log(high) - np.log(low)) * wave)
    return np.clip(light * rng.lognormal(0, .02, light.shape), 0, 1)


def grey_frame(light):
    return np.rint(np.repeat(light[..., None], 3, 2) * 65535).astype(np.uint16)


def jpeg_of(light, exposure, gain=1., tint=None):
    """What a camera would embed for the scene: the scene curve at `exposure` stops (times `gain`, a film
    simulation that renders lighter or darker; `tint`, one that colours the picture), display-encoded, 8 bit."""
    x, y = raw_develop._scene_curve(grey_frame(light), None, exposure)
    shown = np.repeat(np.clip(np.interp(light, x, y) * gain, 0, 1)[..., None], 3, 2)
    if tint is not None:
        shown = np.clip(shown * np.asarray(tint, np.float64), 0, 1)
    return np.rint(linear_to_srgb(shown.astype(np.float32)) * 255).astype(np.uint8)


def to_linear(pixels):
    return srgb_to_linear(pixels.astype(np.float64) / 65535)


def develop(frame, preview, multipliers=(2., 1., 1.5, 0.), **options):
    """`develop_camera_raw` on a frame LibRaw would have returned, the cleaning steps left out."""
    raw = mock.MagicMock()
    raw.postprocess.return_value = frame.copy()
    if multipliers is not None:
        raw.camera_whitebalance = list(multipliers)
    with mock.patch.object(raw_develop, '_embedded_preview', return_value=preview), \
            mock.patch.object(raw_develop, 'deterministic'), \
            mock.patch.object(raw_develop, 'demosaic_options', return_value={}), \
            mock.patch.object(raw_clean, 'repair_outliers', return_value=0), \
            mock.patch.object(raw_clean, 'lift_darks', return_value=None), \
            mock.patch.object(raw_clean, 'finish'):
        return raw_develop.develop_camera_raw(raw, False, **options)


def raf(folder, entries, name='a.RAF', magic=b'FUJIFILMCCD-RAW '):
    """A file with a RAF's head and its own directory (tag, bytes), nothing else."""
    directory = struct.pack('>I', len(entries)) + b''.join(struct.pack('>2H', tag, len(value)) + value
                                                           for tag, value in entries)
    head = bytearray(160)
    head[:len(magic)] = magic
    head[92:100] = struct.pack('>2I', 160, len(directory))
    path = Path(folder) / name
    path.write_bytes(bytes(head) + directory)
    return path


class StatedExposure(unittest.TestCase):
    """`raw_exposure.lift`: the stops a RAF says its data lie below the camera's rendering."""

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_a_raf_states_its_raw_exposure_bias(self):
        other = (0x0100, struct.pack('>2H', 5152, 7728))
        for (above, below), stops in (((-72, 100), .72), ((-172, 100), 1.72), ((-272, 100), 2.72), ((0, 100), 0.),
                                      ((-36, 50), .72), ((25, 100), -.25)):
            path = raf(self.folder, [other, (0x9650, struct.pack('>2h', above, below)), (0x9651, b'\0\0\0\1')])
            self.assertAlmostEqual(raw_exposure.lift(path), stops, places=9, msg=(above, below))
            self.assertEqual(raw_exposure.lift(str(path)), raw_exposure.lift(path))

    def test_a_file_that_does_not_say_gives_none(self):
        bias = (0x9650, struct.pack('>2h', -72, 100))
        self.assertIsNone(raw_exposure.lift(None))
        self.assertIsNone(raw_exposure.lift(Path(self.folder) / 'missing.RAF'))
        self.assertIsNone(raw_exposure.lift(raf(self.folder, [(0x0100, b'\0\0\0\0')])))               # no such tag
        self.assertIsNone(raw_exposure.lift(raf(self.folder, [bias], magic=b'II*\0' + bytes(12))))    # not a RAF
        self.assertIsNone(raw_exposure.lift(raf(self.folder, [(0x9650, struct.pack('>2h', -72, 0))])))
        self.assertIsNone(raw_exposure.lift(raf(self.folder, [(0x9650, struct.pack('>2h', -72, -100))])))
        self.assertIsNone(raw_exposure.lift(raf(self.folder, [(0x9650, struct.pack('>2h', -3000, 100))])))   # 30 stops
        self.assertIsNone(raw_exposure.lift(raf(self.folder, [(0x9650, b'\xff\xb8')])))                # two bytes
        plain = Path(self.folder) / 'short.RAF'
        plain.write_bytes(b'FUJIFILMCCD-RAW ')
        self.assertIsNone(raw_exposure.lift(plain))

    def test_a_damaged_directory_is_read_as_far_as_it_goes(self):
        path = raf(self.folder, [(0x9650, struct.pack('>2h', -72, 100))])
        data = bytearray(path.read_bytes())
        data[160:164] = struct.pack('>I', 900)                  # claims 900 entries, holds one
        path.write_bytes(bytes(data))
        self.assertAlmostEqual(raw_exposure.lift(path), .72)
        data[96:100] = struct.pack('>I', 1 << 30)               # a directory of a gigabyte
        path.write_bytes(bytes(data))
        self.assertIsNone(raw_exposure.lift(path))
        self.assertEqual(raw_exposure.raf_directory(path), {})


class Balance(unittest.TestCase):
    """`_balance_stops`: LibRaw scales the channels so that the largest white-balance multiplier is 1."""

    def test_it_is_the_largest_multiplier_over_the_smallest(self):
        raw = mock.MagicMock()
        raw.camera_whitebalance = [643., 302., 527., 0.]            # an X-T5 in daylight
        self.assertAlmostEqual(raw_develop._balance_stops(raw, None), np.log2(643 / 302))
        raw.camera_whitebalance = [376., 302., 909., 0.]            # under tungsten: half a stop more
        self.assertAlmostEqual(raw_develop._balance_stops(raw, None), np.log2(909 / 302))
        self.assertAlmostEqual(raw_develop._balance_stops(raw, [2., 1., 4., 1.]), 2.)      # a chosen white balance

    def test_unknown_multipliers_give_none(self):
        raw = mock.MagicMock()
        for bad in ([0., 0., 0., 0.], [2., 1.], [2., float('nan'), 1.5, 0.], [2., -1., 1.5, 0.], 'daylight'):
            raw.camera_whitebalance = bad
            self.assertIsNone(raw_develop._balance_stops(raw, None), bad)
        self.assertIsNone(raw_develop._balance_stops(mock.MagicMock(), None))       # a reader without them
        self.assertIsNone(raw_develop._balance_stops(object(), None))


class Curve(unittest.TestCase):
    """`_scene_curve`: one curve of the lifted scene luminance."""

    @classmethod
    def setUpClass(cls):
        cls.light = scene()
        cls.frame = grey_frame(cls.light)
        # Lifted by two or three stops the frame above has bright content and so the softer shoulder (class
        # Shoulder); this one stays under SCENE_BRIGHT[0] and has the plain curve at every exposure used here.
        cls.dim = grey_frame(scene(high=.12))

    def test_the_constants_are_a_rising_curve_to_white(self):
        curve = np.array(raw_develop.SCENE_CURVE)
        self.assertEqual(len(curve), 40)
        self.assertEqual((STOPS[0], STOPS[-1]), (-8., 1.75))
        self.assertTrue(np.all(np.diff(curve) > 0))
        self.assertEqual(curve[-1], 100.)
        self.assertLess(curve[0], 1.)
        # mid grey of the display (L* 50) for a scene luminance 2.7 stops under the lifted white
        self.assertAlmostEqual(float(np.interp(50., curve, STOPS)), -2.67, delta=.02)
        # steepest in the mid tones: 20 L a stop
        self.assertAlmostEqual(float(np.diff(curve).max() / raw_develop.SCENE_STEP), 20.4, delta=.3)

    def test_at_the_stated_exposure_it_is_the_fitted_curve(self):
        for exposure in (0., 1.79, 2.81):
            x, y = raw_develop._scene_curve(self.dim, None, exposure)
            self.assertEqual((len(x), x[0], x[-1], y[0]), (65536, 0., 1., 0.))
            self.assertTrue(np.all(np.diff(y) >= 0))
            self.assertLessEqual(float(y.max()), 1.)
            for stops, wanted in zip(STOPS[4::4], raw_develop.SCENE_CURVE[4::4]):
                luminance = 2. ** (stops - exposure)
                if 1.e-3 < luminance < 1:
                    self.assertAlmostEqual(float(lightness(np.interp(luminance, x, y))), wanted, delta=.05,
                                           msg=(exposure, stops))

    def test_a_stop_more_lifts_every_tone_by_a_stop(self):
        x, y = raw_develop._scene_curve(self.dim, None, 1.)
        again = raw_develop._scene_curve(self.dim, None, 2.)[1]
        at = np.geomspace(.001, .4, 60)
        self.assertTrue(np.allclose(np.interp(at, x, again), np.interp(2 * at, x, y), rtol=2.e-3, atol=1.e-5))

    def test_below_the_first_point_the_display_follows_the_scene(self):
        x, y = raw_develop._scene_curve(self.frame, None, 0.)
        first = 2. ** STOPS[0]
        at = np.array([first / 2, first / 4])
        self.assertTrue(np.allclose(np.interp(at, x, y) / np.interp(first, x, y), [.5, .25], rtol=.02))

    def test_the_cameras_jpeg_does_not_move_it(self):
        """The owner's finding in one line: with the looks of 2.5 another JPEG is another curve."""
        lighter, darker = jpeg_of(self.light, 1.8, gain=1.25), jpeg_of(self.light, 1.8, gain=.8)
        first = raw_develop._scene_curve(self.frame, lighter, 1.8)
        second = raw_develop._scene_curve(self.frame, darker, 1.8)
        self.assertTrue(np.array_equal(first[1], second[1]))
        self.assertTrue(np.array_equal(first[1], raw_develop._scene_curve(self.frame, None, 1.8)[1]))
        grey = 2. ** (float(np.interp(50., raw_develop.SCENE_CURVE, STOPS)) - 1.8)
        standard = [lightness(np.interp(grey, *raw_develop._tone_curve(self.frame, preview, None, 'standard')))
                    for preview in (lighter, darker)]
        self.assertGreater(float(standard[0] - standard[1]), 8.)

    def test_nothing_to_go_by_gives_no_curve(self):
        self.assertIsNone(raw_develop._scene_curve(self.frame, None, None))
        self.assertIsNone(raw_develop._scene_curve(self.frame, None, float('nan')))
        self.assertIsNone(raw_develop._scene_curve(self.frame, None, float('inf')))


class Shoulder(unittest.TestCase):
    """A photo with much bright content gets the softer shoulder of Lightroom's highlight recovery."""

    @staticmethod
    def with_bright(share, top=.75, exposure=1.79):
        """The curve of a frame of which `share` is a blown window (in its middle: the analysis leaves the outer
        2 % of a frame out)."""
        light = scene(high=.12)
        height, width = light.shape
        rows, cols = round(height * share ** .5), round(width * share ** .5)
        if rows and cols:
            light[(height - rows) // 2:(height - rows) // 2 + rows, (width - cols) // 2:(width - cols) // 2 + cols] = top
        return raw_develop._scene_curve(grey_frame(light), None, exposure)

    def test_a_photo_without_bright_content_has_the_plain_curve(self):
        plain = self.with_bright(0.)
        self.assertTrue(np.array_equal(plain[1], self.with_bright(.001)[1]))        # under SCENE_BRIGHT[1]
        self.assertAlmostEqual(float(lightness(np.interp(2. ** (-1. - 1.79), *plain))), 82.73, delta=.05)

    def test_much_bright_content_softens_the_curve_above_the_join_only(self):
        x, plain = self.with_bright(0.)
        soft = self.with_bright(.1)[1]
        stops = np.log2(np.maximum(x, 1.e-12)) + 1.79
        below = stops < raw_develop.SCENE_JOIN - .01
        self.assertTrue(np.array_equal(soft[below], plain[below]))
        strength, end = raw_develop.SCENE_SHOULDER
        for at in (-1., 0., .5):                                 # stops: L* = 100 - a (end - stops)^2
            got = float(lightness(np.interp(2. ** (at - 1.79), x, soft)))
            self.assertAlmostEqual(got, 100 - strength * (end - at) ** 2, delta=.35, msg=at)
            self.assertLess(got, float(lightness(np.interp(2. ** (at - 1.79), x, plain))) - 1.)
        self.assertTrue(np.all(np.diff(soft) >= 0))
        # nowhere lighter than the plain curve, except in the last stop under the frame's own top, which is white
        top = np.log2(.75) + 1.79
        self.assertTrue(np.all(soft[stops < top - 1.] <= plain[stops < top - 1.] + 1.e-9))
        self.assertLess(float((lightness(soft) - lightness(plain)).max()), 1.)

    def test_the_frames_own_top_is_white(self):
        x, soft = self.with_bright(.1, top=.75)
        self.assertAlmostEqual(float(np.interp(.75, x, soft)), 1., delta=2.e-3)
        self.assertLess(float(lightness(np.interp(.40, x, soft))), 97.5)      # not the stop below it
        # held a stop further back (DR200), the same window lies a stop up the shoulder: white there too
        x, soft = self.with_bright(.1, top=.75, exposure=2.81)
        self.assertAlmostEqual(float(np.interp(.75, x, soft)), 1., delta=2.e-3)

    def test_the_share_of_bright_content_sets_how_much(self):
        x, plain = self.with_bright(0.)
        at = 2. ** (0. - 1.79)
        values = [float(lightness(np.interp(at, x, self.with_bright(share)[1]))) for share in (.001, .006, .011, .03, .3)]
        self.assertAlmostEqual(values[0], float(lightness(np.interp(at, x, plain))), delta=.01)
        self.assertTrue(all(a > b for a, b in zip(values[:-2], values[1:-1])), values)
        self.assertAlmostEqual(values[-2], values[-1], delta=.01)             # all of it from SCENE_BRIGHT[2] on


class Preview(unittest.TestCase):
    """`_preview_exposure`: a file that states nothing has its lift read from the camera's JPEG."""

    @classmethod
    def setUpClass(cls):
        cls.light = scene(seed=8)
        cls.frame = grey_frame(cls.light)

    def read(self, frame, preview):
        aspect = max(preview.shape[:2]) / min(preview.shape[:2])
        small = raw_develop._to_srgb_linear(raw_develop._analysis_image(frame, aspect, True))
        return raw_develop._preview_exposure(small, preview)

    def test_it_finds_the_exposure_the_jpeg_was_rendered_at(self):
        for exposure in (.9, 1.8, 2.8):
            self.assertAlmostEqual(self.read(self.frame, jpeg_of(self.light, exposure)), exposure, delta=.05)

    def test_a_jpeg_that_lies_the_other_way_round_is_laid_on_the_frame(self):
        preview = jpeg_of(self.light, 1.8)
        for turned in (preview[::-1, ::-1], preview[:, ::-1], preview[::-1]):
            self.assertAlmostEqual(self.read(self.frame, np.ascontiguousarray(turned)), 1.8, delta=.05)
        for turn in (1, 3):                                      # an upright frame, the JPEG as the sensor lies
            upright = np.ascontiguousarray(np.rot90(self.frame, turn))
            self.assertAlmostEqual(self.read(upright, preview), 1.8, delta=.05, msg=turn)

    def test_a_lighter_rendering_reads_as_more_exposure(self):
        lighter = self.read(self.frame, jpeg_of(self.light, 1.8, gain=1.25))
        self.assertGreater(lighter, 1.8 + .15)
        self.assertLess(lighter, 1.8 + .6)

    def test_pictures_that_do_not_belong_together_give_none(self):
        rng = np.random.default_rng(2)
        noise = np.repeat(np.repeat(rng.integers(30, 220, (52, 78, 1), dtype=np.uint8), 8, 0), 8, 1).repeat(3, 2)
        self.assertIsNone(self.read(self.frame, noise))
        self.assertIsNone(self.read(self.frame, np.full((416, 624, 3), 128, np.uint8)))            # nothing in it
        self.assertIsNone(self.read(grey_frame(np.full((416, 624), .05)), jpeg_of(self.light, 1.8)))
        self.assertIsNone(self.read(self.frame[:24, :36], jpeg_of(self.light, 1.8)))               # too small

    def test_the_curve_uses_it_when_the_file_states_nothing(self):
        preview = jpeg_of(self.light, 1.8)
        x, y = raw_develop._scene_curve(self.frame, preview, None)
        wanted = raw_develop._scene_curve(self.frame, None, self.read(self.frame, preview))[1]
        self.assertTrue(np.array_equal(y, wanted))
        grey = 2. ** (float(np.interp(50., raw_develop.SCENE_CURVE, STOPS)) - 1.8)
        self.assertAlmostEqual(float(lightness(np.interp(grey, x, y))), 50., delta=1.2)

    def test_a_statement_within_a_stop_of_the_jpeg_is_believed_and_one_further_off_is_not(self):
        preview = jpeg_of(self.light, 1.8)
        stated = raw_develop._scene_curve(self.frame, None, 1.8 + .6)[1]
        self.assertTrue(np.array_equal(raw_develop._scene_curve(self.frame, preview, 1.8 + .6)[1], stated))
        read = raw_develop._scene_curve(self.frame, preview, None)[1]
        for wrong in (1.8 + 1.4, 1.8 - 1.4):
            self.assertTrue(np.array_equal(raw_develop._scene_curve(self.frame, preview, wrong)[1], read), wrong)
        self.assertEqual(raw_develop.SCENE_AGREE, 1.)


class Develop(unittest.TestCase):
    """`develop_camera_raw(look='scene')`."""

    @classmethod
    def setUpClass(cls):
        cls.light = scene(seed=11)
        cls.frame = grey_frame(cls.light)
        cls.preview = jpeg_of(cls.light, 1.8)

    def shown(self, pixels):
        return to_linear(pixels) @ WEIGHTS

    def test_the_luminance_is_the_curve_at_the_stated_exposure_and_the_white_balance_scale(self):
        with mock.patch.object(raw_develop, '_scene_curve', wraps=raw_develop._scene_curve) as curve:
            pixels = develop(self.frame, self.preview, look='scene', exposure=.72)       # multipliers 2 : 1 : 1.5
        self.assertAlmostEqual(curve.call_args.args[2], 1.72, places=9)
        x, y = raw_develop._scene_curve(self.frame, None, 1.72)
        wanted = np.interp(self.frame[..., 1].astype(np.float64) / 65535, x, y)
        self.assertLess(float(np.abs(lightness(self.shown(pixels)) - lightness(wanted)).max()), .1)
        # a grey frame stays grey: within two steps of 65535, the rounding of the colour matrix (as in the looks of 2.5)
        self.assertLessEqual(int(np.abs(pixels.astype(np.int32) - pixels[..., 1:2]).max()), 2)
        # a chosen white balance has its own scale
        with mock.patch.object(raw_develop, '_scene_curve', wraps=raw_develop._scene_curve) as curve:
            develop(self.frame, self.preview, look='scene', exposure=.72, wb_gains=[1.5, 1., 3., 1.])
        self.assertAlmostEqual(curve.call_args.args[2], .72 + np.log2(3.), places=9)

    def test_the_same_exposure_is_the_same_brightness_whatever_the_cameras_jpeg(self):
        """Two photos of one exposure, the camera's JPEG of one rendered lighter (another film simulation, other
        colours in the scene): the looks of 2.5 follow it, 'scene' does not."""
        previews = jpeg_of(self.light, 1.8, gain=1.25), jpeg_of(self.light, 1.8, gain=.8, tint=(1., .9, .8))
        middle = (self.light > .035) & (self.light < .07)
        spread = {}
        for look in LOOKS:
            lights = [float(lightness(self.shown(develop(self.frame, preview, look=look, exposure=.8))[middle]).mean())
                      for preview in previews]
            spread[look] = abs(lights[0] - lights[1])
        self.assertLess(spread['scene'], .01)
        self.assertGreater(spread['standard'], 6.)
        self.assertGreater(spread['camera'], 6.)

    def test_a_file_that_states_nothing_is_placed_by_its_jpeg(self):
        read = develop(self.frame, self.preview, look='scene')
        x, y = raw_develop._scene_curve(self.frame, self.preview, None)
        wanted = np.interp(self.frame[..., 1].astype(np.float64) / 65535, x, y)
        self.assertLess(float(np.abs(lightness(self.shown(read)) - lightness(wanted)).max()), .1)
        # the same when the reader does not know the multipliers: the statement cannot be used without them
        self.assertTrue(np.array_equal(develop(self.frame, self.preview, None, look='scene', exposure=.72), read))

    def test_a_frame_with_nothing_to_go_by_is_rendered_as_the_standard_look(self):
        for exposure in (None, .72):
            scene_look = develop(self.frame, None, None, look='scene', exposure=exposure)
            self.assertTrue(np.array_equal(scene_look, develop(self.frame, None, None, look='standard')))
        # a camera JPEG that cannot be laid on the frame (another picture): the standard look's curve from it, toe and all
        rng = np.random.default_rng(2)
        strange = np.repeat(np.repeat(rng.integers(30, 220, (52, 78, 1), dtype=np.uint8), 8, 0), 8, 1).repeat(3, 2)
        aspect = strange.shape[1] / strange.shape[0]
        small = raw_develop._to_srgb_linear(raw_develop._analysis_image(self.frame, aspect, True))
        self.assertIsNone(raw_develop._preview_exposure(small, strange))
        self.assertTrue(np.array_equal(develop(self.frame, strange, None, look='scene'),
                                       develop(self.frame, strange, None, look='standard')))

    def test_the_looks_of_2_5_do_not_touch_it(self):
        def refused(*args, **options):
            raise AssertionError('the scene curve is not theirs')
        for look in ('standard', 'camera'):
            plain = develop(self.frame, self.preview, look=look)
            with mock.patch.object(raw_develop, '_scene_curve', side_effect=refused), \
                    mock.patch.object(raw_develop, '_preview_exposure', side_effect=refused), \
                    mock.patch.object(raw_develop, '_balance_stops', side_effect=refused):
                self.assertTrue(np.array_equal(develop(self.frame, self.preview, look=look, exposure=.72), plain))
        self.assertEqual(float(np.abs(develop(self.frame, self.preview, look='scene', exposure=.72).astype(np.int32)
                                      - develop(self.frame, self.preview, look='standard')).max() > 500), 1.)

    def test_colour_is_scaled_as_in_the_standard_look_without_its_toe(self):
        tint = np.array([1.15, 1., .8])
        frame = np.rint(np.clip(self.light[..., None] * tint, 0, 1) * 65535).astype(np.uint16)
        x, y = raw_develop._scene_curve(frame, None, 1.72)
        wanted = frame.copy()
        tables = raw_develop._look_tables(x, y, deep=False)
        for start in range(0, len(wanted), raw_develop.STANDARD_ROWS):
            raw_develop._standard_stripe(wanted[start:start + raw_develop.STANDARD_ROWS], tables)
        self.assertTrue(np.array_equal(develop(frame, None, look='scene', exposure=.72), wanted))


def coloured(light, tint):
    """A frame of one colour (`tint` in linear sRGB, of luminance 1) at the scene luminances `light`."""
    tint = np.asarray(tint, np.float64)
    tint = tint / float(tint @ WEIGHTS)
    prophoto = (light[..., None] * tint) @ raw_develop.SRGB_TO_PROPHOTO.T
    return np.rint(np.clip(prophoto, 0, 1) * 65535).astype(np.uint16)


def written_out(frame, tables, keep_of):
    """The variants' tone step, pixel by pixel in double precision (`raw_develop._scene_stripe`)."""
    light_of, scale_of, shift_of = (np.asarray(table, np.float64) for table in tables)
    linear = frame.reshape(-1, 3).astype(np.float64) / 65535 @ raw_develop.PROPHOTO_TO_SRGB.astype(np.float64).T
    index = np.rint(np.clip(linear @ WEIGHTS, 0, 1) * 65535).astype(int)
    light, keep = light_of[index], np.asarray(keep_of, np.float64)[index]
    colour = linear * scale_of[index][:, None] + shift_of[index][:, None]
    toward_black = np.minimum(light / np.maximum(-colour.min(1), 1.e-8), 1.)
    asked = np.maximum(colour.max(1) * toward_black, 1.e-8)
    room = np.maximum(raw_develop.SCENE_WHITE - light, 1.e-6)
    ratio = np.minimum(asked / room, 1.e3)
    share = 1 / np.cbrt(1 + ratio ** 3)
    darker = (light + asked * share) / (light + asked)
    pale = light[:, None] + colour * (toward_black * share)[:, None]
    kept = (light[:, None] + colour * toward_black[:, None]) * darker[:, None]
    shown = np.clip(pale + keep[:, None] * (kept - pale), 0, 1)
    encoded = np.where(shown <= .0031308, 12.92 * shown, 1.055 * shown ** (1 / 2.4) - .055)
    return np.rint(encoded * 65535).reshape(frame.shape)


class Variants(unittest.TestCase):
    """'scene_soft' and 'scene_wide': the scene look with a bright end that stays inside the display's range."""

    BALANCE = 1.                       # the multipliers 2 : 1 : 1.5 of `develop`

    @classmethod
    def setUpClass(cls):
        cls.light = scene(high=.12, seed=21)
        cls.dim = grey_frame(cls.light)
        # a light, strong orange and pink, from the mid tones to two stops over the lifted white
        cls.bright = np.exp(np.linspace(np.log(.02), np.log(.45), 416))[:, None] * np.ones((1, 624))
        cls.orange = coloured(cls.bright, (1., .45, .12))

    def curve(self, frame, look, exposure=1.72):
        return raw_develop._scene_curve(frame, None, exposure, look, self.BALANCE)

    def test_the_curves_are_the_scene_curve_up_to_the_lights(self):
        x, plain = self.curve(self.dim, 'scene')
        soft = self.curve(self.dim, 'scene_soft')[1]
        below = plain <= raw_develop.SCENE_CAP_FROM
        self.assertTrue(np.array_equal(soft[below], plain[below]))
        self.assertTrue(np.all(np.diff(soft) >= 0))
        self.assertAlmostEqual(float(soft.max()), raw_develop.SCENE_WHITE, delta=1.e-3)    # white: 253 of 255
        self.assertLessEqual(float(soft.max()), raw_develop.SCENE_WHITE)
        self.assertTrue(np.all(soft <= plain + 1.e-12))
        self.assertEqual((raw_develop.SCENE_WHITE, raw_develop.SCENE_CAP_FROM), (.98, .90))

    def test_the_wide_variant_has_the_softer_shoulder_for_every_frame_and_white_at_the_sensors_limit(self):
        x, plain = self.curve(self.dim, 'scene')                # a frame without bright content: the plain curve
        wide = self.curve(self.dim, 'scene_wide')[1]
        stops = np.log2(np.maximum(x, 1.e-12)) + 1.72
        self.assertTrue(np.array_equal(wide[stops < raw_develop.SCENE_JOIN - .01], plain[stops < raw_develop.SCENE_JOIN - .01]))
        strength, end = raw_develop.SCENE_SHOULDER
        for at in (-1., -.25):
            got = float(lightness(np.interp(2. ** (at - 1.72), x, wide)))
            self.assertAlmostEqual(got, 100 - strength * (end - at) ** 2, delta=.6, msg=at)
            self.assertLess(got, float(lightness(np.interp(2. ** (at - 1.72), x, plain))) - 2.)
        # the sensor's first channel is full at 2^-balance of the range (stops 0.72): white half a stop above
        self.assertAlmostEqual(float(np.interp(2. ** (-self.BALANCE + .5), x, wide)), raw_develop.SCENE_WHITE, delta=2.e-3)
        under = [float(lightness(np.interp(2. ** (-self.BALANCE - .5), x, y))) for y in (wide, plain)]
        self.assertLess(under[0], 96.)                          # a stop under white: the plain curve is nearly there
        self.assertGreater(under[1], under[0] + 1.)

    def test_the_share_kept_by_darkening_ends_where_the_sensor_is_full(self):
        display = self.curve(self.dim, 'scene_soft')[1]
        self.assertIsNone(raw_develop._scene_keep('scene', self.BALANCE, display))
        self.assertEqual(raw_develop.SCENE_KEEP, {'scene_soft': .25, 'scene_wide': .5})
        for look, share in raw_develop.SCENE_KEEP.items():
            keep = raw_develop._scene_keep(look, self.BALANCE, display)
            self.assertEqual((keep.shape, keep.dtype), ((65536,), np.float32))
            limit = round(65535 * 2. ** -self.BALANCE)
            self.assertTrue(np.all(keep[:limit] == np.float32(share)))
            self.assertTrue(np.all(np.diff(keep) <= 0))
            self.assertTrue(np.all(keep[round(65535 * 2. ** (-self.BALANCE + .5)) + 1:] == 0))
            # a reader that does not know the multipliers: by the display's lightness
            unknown = raw_develop._scene_keep(look, None, display)
            self.assertTrue(np.all(unknown[display <= raw_develop.SCENE_UNKNOWN[0]] == np.float32(share)))
            self.assertTrue(np.all(unknown[display >= raw_develop.SCENE_UNKNOWN[1]] == 0))

    def test_the_tone_step_is_the_written_out_one(self):
        for look in ('scene_soft', 'scene_wide'):
            curve = self.curve(self.orange, look)
            tables = raw_develop._look_tables(*curve, deep=False)
            keep = raw_develop._scene_keep(look, self.BALANCE, curve[1])
            got = self.orange[::16, ::48].copy()
            wanted = written_out(got, tables, keep)
            raw_develop._scene_stripe(got, tables, keep)
            self.assertLessEqual(float(np.abs(got - wanted).max()), 24., look)        # of 65535: single precision
            self.assertLess(float(np.abs(got - wanted).mean()), 4., look)
            self.assertTrue(np.array_equal(develop(self.orange, None, look=look, exposure=.72)[::16, ::48], got))

    def test_no_channel_reaches_the_limit_where_the_scene_look_lays_whole_areas_on_it(self):
        limit = 65024                                            # 254 of 255
        pinned = {look: float((develop(self.orange, None, look=look, exposure=.72).max(-1) >= limit).mean())
                  for look in SCENE_LOOKS}
        self.assertGreater(pinned['scene'], .4)
        self.assertEqual((pinned['scene_soft'], pinned['scene_wide']), (0., 0.))
        white = np.rint((1.055 * raw_develop.SCENE_WHITE ** (1 / 2.4) - .055) * 65535)
        for look in ('scene_soft', 'scene_wide'):
            self.assertLessEqual(int(develop(self.orange, None, look=look, exposure=.72).max()), white + 2)

    def test_a_light_colour_keeps_more_of_itself_and_is_darker(self):
        """Rows where the sensor's data are whole and the orange is too strong for its lightness."""
        rows = (self.bright[:, 0] > .2) & (self.bright[:, 0] < .45)
        strength, light = {}, {}
        for look in SCENE_LOOKS:
            shown = to_linear(develop(self.orange, None, look=look, exposure=.72)[rows])
            strength[look] = float(((shown.max(-1) - shown.min(-1)) / shown.max(-1)).mean())
            light[look] = float(lightness(shown @ WEIGHTS).mean())
        self.assertGreater(strength['scene_soft'], strength['scene'] * 1.2)
        self.assertGreater(strength['scene_wide'], strength['scene_soft'] * 1.2)
        self.assertLess(light['scene_soft'], light['scene'] - 1.)
        self.assertLess(light['scene_wide'], light['scene_soft'] - 3.)

    def test_the_mid_tones_and_a_grey_frame_are_those_of_the_scene_look(self):
        plain = develop(self.dim, None, look='scene', exposure=.72)
        soft = develop(self.dim, None, look='scene_soft', exposure=.72)
        middle = lightness(to_linear(plain) @ WEIGHTS) < 85
        self.assertGreater(float(middle.mean()), .9)
        self.assertLessEqual(int(np.abs(soft.astype(np.int32) - plain)[middle].max()), 3)
        wide = develop(self.dim, None, look='scene_wide', exposure=.72)
        low = lightness(to_linear(plain) @ WEIGHTS) < 55                     # under the shoulder's join
        self.assertLessEqual(int(np.abs(wide.astype(np.int32) - plain)[low].max()), 3)
        self.assertLessEqual(int(np.abs(soft.astype(np.int32) - soft[..., 1:2]).max()), 2)       # grey stays grey

    def test_where_the_sensor_is_full_a_cast_is_paled_and_not_kept(self):
        """What LibRaw blends in above the sensor's limit is not the scene's colour: there the variants pale a
        pixel toward white as the scene look does, and do not darken it to keep the colour."""
        light = np.full((64, 96), 2. ** (-self.BALANCE + .6))
        cast = coloured(light, (1.08, 1., .9))
        for look in ('scene_soft', 'scene_wide'):
            curve = self.curve(cast, look, exposure=1.72)
            tables = raw_develop._look_tables(*curve, deep=False)
            got, none = cast.copy(), cast.copy()
            raw_develop._scene_stripe(got, tables, raw_develop._scene_keep(look, self.BALANCE, curve[1]))
            raw_develop._scene_stripe(none, tables, np.zeros(65536, np.float32))
            self.assertTrue(np.array_equal(got, none), look)
            shown = to_linear(got)
            self.assertLess(float(((shown.max(-1) - shown.min(-1)) / shown.max(-1)).max()), .03, look)

    def test_without_a_statement_and_with_nothing_to_go_by_they_do_as_the_scene_look(self):
        light = scene(seed=11)
        frame, preview = grey_frame(light), jpeg_of(light, 1.8)
        for look in ('scene_soft', 'scene_wide'):
            with mock.patch.object(raw_develop, '_scene_curve', wraps=raw_develop._scene_curve) as curve:
                develop(frame, preview, look=look)                      # no statement: placed by the JPEG
            self.assertEqual((curve.call_args.args[2], curve.call_args.args[3]), (None, look))
            self.assertIsNotNone(raw_develop._scene_curve(frame, preview, None, look, 1.))
            self.assertTrue(np.array_equal(develop(frame, None, None, look=look, exposure=.72),
                                           develop(frame, None, None, look='standard')), look)


class Options(unittest.TestCase):
    """The looks to choose from, the one of a new photo, and what the photos stored before keep."""

    def state(self, raw):
        return edit_state.encode_state(replace(edit_state.EditSettings(), raw=raw))

    def stored(self, change):
        data = json.loads(zlib.decompress(self.state(LEGACY)))
        change(data['settings']['raw'])
        return edit_state.decode_state(zlib.compress(json.dumps(data).encode())).raw

    def test_scene_is_a_look_to_choose_and_standard_stays_the_look_of_a_new_photo(self):
        self.assertEqual(LOOKS, ('standard', 'adaptive', 'scene', 'scene_soft', 'scene_wide', 'camera'))
        self.assertEqual(SCENE_LOOKS, ('scene', 'scene_soft', 'scene_wide'))
        self.assertEqual(RawOptions().look, 'standard')
        self.assertEqual(edit_state.EditSettings().raw.look, 'standard')
        self.assertEqual(LEGACY.look, 'standard')
        self.assertEqual(FORMER_LOOK, 'camera')
        for look in LOOKS:
            self.assertEqual(RawOptions(look=look).look, look)
        with self.assertRaises(ValueError):
            RawOptions(look='Scene')

    def test_a_stored_photo_keeps_the_look_it_names(self):
        for look in LOOKS:
            chosen = replace(LEGACY, look=look, sharpen=.7)
            self.assertEqual(edit_state.decode_state(self.state(chosen)).raw, chosen)
            self.assertEqual(self.stored(lambda raw, look=look: raw.update(look=look)).look, look)

    def test_a_record_that_names_no_look_stays_on_the_standard_look(self):
        """Such a record was rendered with 'standard' (owner 2026-12-23): it keeps those pixels, whichever look
        a new photo gets."""
        self.assertEqual(self.stored(lambda raw: raw.pop('look')), replace(LEGACY, look='standard'))
        self.assertEqual(self.stored(lambda raw: raw.update(look='vivid')).look, 'standard')
        self.assertEqual(self.stored(lambda raw: raw.update(look=None)).look, 'standard')
        # a record from before the looks, the sharpening and the lens correction altogether
        older = self.stored(lambda raw: [raw.pop(name) for name in ('look', 'sharpen', 'false_colour', 'lens_correction')])
        self.assertEqual((older.look, older.sharpen), ('standard', .4))

    def test_the_digests_of_stored_colour_matches_hold_for_the_looks_of_2_5(self):
        """A different digest switches a stored same-scene match off ('decode-changed')."""
        plain = asdict(LEGACY)
        for name in (*DETAIL_FIELDS, *FRAME_FIELDS, *LOOK_FIELDS, *LENS_FIELDS, *SHADE_FIELDS, *COLOUR_FIELDS):
            del plain[name]

        def digest(**more):
            text = json.dumps({'raw': {**plain, **more}, 'negative': asdict(Negative())}, sort_keys=True, default=str)
            return sha256(text.encode()).hexdigest()
        before = replace(LEGACY, look='camera', lens_correction='off')
        self.assertEqual(same_scene.decode_digest(before, Negative()), digest())
        self.assertEqual(same_scene.decode_digest(replace(before, look='standard'), Negative()), digest(look='standard'))
        for look in SCENE_LOOKS:
            self.assertEqual(same_scene.decode_digest(replace(before, look=look), Negative()), digest(look=look))
        self.assertEqual(len({digest(), digest(look='standard'), *(digest(look=look) for look in SCENE_LOOKS)}), 5)

    def test_the_look_is_copied_with_the_detail_settings_and_marks_a_photo_as_changed(self):
        self.assertEqual(copy_settings.complete(), [])
        plain = edit_state.EditSettings()
        self.assertEqual(copy_settings.modified(plain), frozenset())
        for look in LOOKS:
            changed = copy_settings.modified(replace(plain, raw=replace(LEGACY, look=look)))
            self.assertEqual(changed, frozenset() if look == LEGACY.look else {'detail'}, look)

    def test_the_selector_offers_three_looks_and_every_text_has_its_translations(self):
        source = Path(raw_develop.__file__).with_name('desktop.py').read_text(encoding='utf-8')
        start = source.index('self.look_combo = combo(')
        block = source[start:source.index('look_row = QHBoxLayout()', start)]
        names = {'scene': '場景曝光（亮度比照 Lightroom）', 'scene_soft': '場景曝光＋保護亮部（色版不頂到上限）',
                 'scene_wide': '場景曝光＋壓低亮部（只有飽和處是白）'}
        entries = ["('標準', 'standard')", "('自適應色彩（依這張照片決定）', 'adaptive')", *("('%s', '%s')" % (names[look], look) for look in SCENE_LOOKS),
                   "('3.0 之前（跟隨相機 JPEG 的亮度）', 'camera')"]
        places = [block.index(entry) for entry in entries]
        self.assertEqual(places, sorted(places))
        self.assertEqual(block.count("', '"), len(LOOKS))                # an entry for every look, no other
        tip = ('標準：亮度跟隨相機 JPEG，暗部較深、高光較亮、顏色隨對比加強。'
               '自適應色彩：分析這張照片的明暗、主體與天空，各處自動調整亮度和顏色，當作修圖的起點；其他滑桿不會動。'
               '三種「場景曝光」：同樣的曝光在每張照片都顯影成同樣的亮度（中間調與 Lightroom 預設一致）。'
               '「亮度比照 Lightroom」的亮部最亮，鮮豔的亮色與強光比「標準」更容易頂到全白；'
               '「保護亮部」沒有色版頂到上限，白色停在 253，亮部的顏色留得較多、略暗；'
               '「壓低亮部」每張照片的亮部都壓低，只有感光元件飽和處才是白色，亮部最暗、反差較平。'
               '「3.0 之前」是舊版的顯影色調，用來對照或維持舊照片的樣子。')
        self.assertIn(tip[:24], block)
        self.assertIn(tip[-28:], block)
        catalog = json.loads(Path(raw_develop.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for language in ('en', 'zh-Hans'):
            for text in ('標準', *names.values(), '3.0 之前（跟隨相機 JPEG 的亮度）', '顯影風格', tip):
                self.assertIn(text, catalog[language], (language, text))
        self.assertEqual(catalog['en'][names['scene']], 'Scene exposure (brightness in line with Lightroom)')
        self.assertEqual(len({catalog['en'][name] for name in names.values()}), 3)


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Fixture(unittest.TestCase):
    """The X-T5 fixture (DR100, as shot) through `load_photo`, as the preview develops it."""

    @classmethod
    def setUpClass(cls):
        from tone_relay import imaging
        cls.imaging = imaging
        cls.calls = []
        real = imaging.develop_camera_raw

        def seen(*args, **options):
            cls.calls.append(options)
            return real(*args, **options)
        plain = replace(LEGACY, look='scene', sharpen=0.)
        with mock.patch.object(imaging, 'develop_camera_raw', seen):
            cls.frames = {name: imaging.load_photo(QA / 'X-T5.RAF', 1560, raw_options=options, negative=negative).image
                          for name, options, negative in (
                              ('scene', plain, Negative()),
                              ('standard', replace(plain, look='standard'), Negative()),
                              ('negative', plain, Negative('color')),
                              ('soft', replace(plain, look='scene_soft'), Negative()),
                              ('wide negative', replace(plain, look='scene_wide'), Negative('color')))}

    def test_the_file_states_its_exposure(self):
        self.assertAlmostEqual(raw_exposure.lift(QA / 'X-T5.RAF'), .72)

    def test_the_statement_reaches_the_develop_of_the_scene_look_only(self):
        self.assertEqual([call['look'] for call in self.calls], ['scene', 'standard', 'standard', 'scene_soft', 'standard'])
        self.assertAlmostEqual(self.calls[3]['exposure'], .72)
        self.assertAlmostEqual(self.calls[0]['exposure'], .72)
        self.assertIsNone(self.calls[1]['exposure'])

    def test_a_negative_keeps_the_look_its_conversion_was_made_for(self):
        self.assertEqual((self.calls[2]['look'], self.calls[2]['exposure']), ('standard', None))
        self.assertEqual((self.calls[4]['look'], self.calls[4]['exposure']), ('standard', None))

    def test_the_variant_of_the_fixture_has_the_scene_looks_mid_tones_and_no_channel_at_the_limit(self):
        scene_look, soft = self.frames['scene'], self.frames['soft']
        light = [lightness(to_linear(frame) @ WEIGHTS) for frame in (scene_look, soft)]
        at = np.linspace(5, 60, 12)
        self.assertLess(float(np.abs(np.percentile(light[1], at) - np.percentile(light[0], at)).max()), .5)
        self.assertEqual(int((soft.max(-1) >= 65024).sum()), 0)
        self.assertGreater(int((scene_look.max(-1) >= 65024).sum()), 100)

    def test_the_tones_of_the_fixture(self):
        """Its lightness by rank, as measured when the look was made (two cores, patched and stock RawPy)."""
        light = lightness(to_linear(self.frames['scene']) @ WEIGHTS)
        got = np.percentile(light, [5, 25, 50, 75, 95])
        for value, wanted in zip(got, (5.7, 16.4, 43.4, 78.6, 92.6)):
            self.assertAlmostEqual(float(value), wanted, delta=1.2, msg=got)

    def test_against_the_standard_look_it_is_the_same_picture(self):
        scene_look, standard = (lightness(to_linear(self.frames[name]) @ WEIGHTS) for name in ('scene', 'standard'))
        self.assertEqual(scene_look.shape, standard.shape)
        # this file's JPEG (Provia, a neutral scene) puts the mid tones where the scene curve does: within 3 L
        at = np.linspace(20, 95, 16)
        self.assertLess(float(np.abs(np.percentile(scene_look, at) - np.percentile(standard, at)).max()), 3.)
        self.assertGreater(float(np.abs(scene_look - standard).mean()), .2)             # and not the same pixels
        self.assertGreater(float(np.corrcoef(scene_look.ravel(), standard.ravel())[0, 1]), .995)

    def test_the_stated_exposure_and_the_one_read_from_its_jpeg_agree(self):
        with self.imaging.open_raw(QA / 'X-T5.RAF') as raw:
            balance = raw_develop._balance_stops(raw, None)
        self.assertAlmostEqual(balance, np.log2(635 / 302), delta=.01)
        seen = []
        real = raw_develop._preview_exposure

        def kept(small, preview):
            seen.append(real(small, preview))
            return seen[-1]
        with mock.patch.object(raw_develop, '_preview_exposure', kept):
            self.imaging.load_photo(QA / 'X-T5.RAF', 1560, raw_options=replace(LEGACY, look='scene', sharpen=0.))
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(seen[0], .72 + balance, delta=.3)


# The X-T5 fixture as 7783d1e (2.8.0-dev.1, before this look existed) developed it through `load_photo(path, 1560)`
# with the settings of an untouched photo, sharpening off: the mean of the green channel in 4 x 6 tiles, of 65535.
# Measured on Linux (x86-64), the same with the patched and with the stock RawPy 0.28; the margins below leave room
# for another platform's decoder. The 'scene' look of the file is up to 1194 away from the first (479 on average),
# the two looks of 2.5 up to 1341 from each other.
STANDARD_AT_7783D1E = (47519, 52146, 52137, 54777, 58966, 57841, 29787, 34335, 30860, 30082, 18318, 20941,
                       6863, 18877, 16506, 11891, 12901, 10424, 7071, 15653, 13050, 28447, 28144, 28675)
CAMERA_AT_7783D1E = (47525, 52053, 52037, 54668, 58844, 57713, 30319, 34731, 31407, 30697, 19289, 21822,
                     8204, 19811, 17524, 13118, 14063, 11568, 8236, 16654, 14034, 28947, 28707, 29237)


def green_tiles(image, rows=4, cols=6):
    height, width = image.shape[0] // rows * rows, image.shape[1] // cols * cols
    green = image[:height, :width, 1].astype(np.float64)
    return green.reshape(rows, height // rows, cols, width // cols).mean((1, 3)).ravel()


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class StoredPhotos(unittest.TestCase):
    """A photo stored before 2.8 keeps its pixels: its record develops as it did, step for step and number for
    number (measured here against 7783d1e: the arrays of both records below were identical to that commit's)."""

    @classmethod
    def setUpClass(cls):
        from tone_relay import imaging
        # what 2.5 stored for an untouched photo (it named the look), and the same without the look's name
        state = edit_state.encode_state(replace(edit_state.EditSettings(),
                                                raw=replace(LEGACY, look='standard', sharpen=0.)))
        data = json.loads(zlib.decompress(state))
        del data['settings']['raw']['look']
        cls.named = edit_state.decode_state(state).raw
        cls.unnamed = edit_state.decode_state(zlib.compress(json.dumps(data).encode())).raw
        cls.calls, cls.inputs, cls.outputs = [], [], []
        real, real_curve = imaging.develop_camera_raw, raw_develop._tone_curve

        def seen(*args, **options):
            image = real(*args, **options)
            cls.calls.append(options)
            cls.outputs.append(image.copy())
            return image

        def curve(image, preview, baseline_ev, look='camera'):
            cls.inputs.append((image.copy(), preview, baseline_ev, look))
            return real_curve(image, preview, baseline_ev, look)

        def refused(*args, **options):
            raise AssertionError('the scene look has no part in a photo stored with another')
        with mock.patch.object(imaging, 'develop_camera_raw', seen), \
                mock.patch.object(raw_develop, '_tone_curve', curve), \
                mock.patch.object(raw_develop, '_scene_curve', side_effect=refused), \
                mock.patch.object(raw_develop, '_preview_exposure', side_effect=refused), \
                mock.patch.object(raw_develop, '_balance_stops', side_effect=refused):
            cls.frames = {name: imaging.load_photo(QA / 'X-T5.RAF', 1560, raw_options=options).image
                          for name, options in (('standard', cls.unnamed), ('camera', replace(cls.named, look='camera')))}

    def test_both_records_are_the_standard_look(self):
        self.assertEqual(self.named.look, 'standard')
        self.assertEqual(self.unnamed, self.named)

    def test_the_develop_is_asked_for_the_look_of_the_record_and_no_exposure(self):
        self.assertEqual([(call['look'], call['exposure']) for call in self.calls],
                         [('standard', None), ('camera', None)])
        self.assertEqual([entry[3] for entry in self.inputs], ['standard', 'camera'])

    def test_the_standard_look_is_the_tone_step_of_2_5(self):
        """Written out as it stood in 7783d1e: the curve from the camera's JPEG, the look's tables with the toe,
        stripe by stripe. Exactly the develop's pixels."""
        image, preview, baseline_ev, _look = self.inputs[0]
        wanted = image.copy()
        x, y = raw_develop._tone_curve(wanted, preview, baseline_ev, 'standard')
        self.assertNotEqual(len(x), 257)                                   # this file's JPEG gave the curve
        tables = raw_develop._look_tables(x, y, deep=True)
        for start in range(0, len(wanted), raw_develop.STANDARD_ROWS):
            raw_develop._standard_stripe(wanted[start:start + raw_develop.STANDARD_ROWS], tables)
        self.assertTrue(np.array_equal(self.outputs[0], wanted))

    def test_the_camera_look_is_the_tone_step_before_2_5(self):
        image, preview, baseline_ev, _look = self.inputs[1]
        wanted = image.copy()
        x, y = raw_develop._tone_curve(wanted, preview, baseline_ev, 'camera')
        for start in range(0, len(wanted), 96):
            raw_develop._tone_stripe(wanted[start:start + 96], x, y)
        self.assertTrue(np.array_equal(self.outputs[1], wanted))

    def test_the_pixels_are_those_of_the_version_before(self):
        for name, wanted in (('standard', STANDARD_AT_7783D1E), ('camera', CAMERA_AT_7783D1E)):
            self.assertEqual(self.frames[name].shape, (1042, 1560, 3))
            off = np.abs(green_tiles(self.frames[name]) - wanted)
            self.assertLess(float(off.max()), 300., (name, off.round()))
            self.assertLess(float(off.mean()), 100., (name, off.round()))

    def test_the_numbers_tell_the_looks_apart(self):
        """The check above is not one any look passes: the scene look of the same file is outside it."""
        from tone_relay import imaging
        scene_look = imaging.load_photo(QA / 'X-T5.RAF', 1560, raw_options=replace(self.named, look='scene')).image
        off = np.abs(green_tiles(scene_look) - STANDARD_AT_7783D1E)
        self.assertGreater(float(off.max()), 600.)
        self.assertGreater(float(off.mean()), 200.)
        self.assertGreater(float(np.abs(np.subtract(STANDARD_AT_7783D1E, CAMERA_AT_7783D1E)).max()), 600.)


if __name__ == '__main__':
    unittest.main()
