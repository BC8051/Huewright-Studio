"""Studio 2.5 (2026-12-23): the 'standard' look of the Legacy camera-RAW develop, its capture sharpening, and the
stage times of a develop.

Owner, after comparing the same RAW files in Lightroom: "Lightroom's colour is still better and it seems to have
more detail", and "the develop is still slow". Measured on his files (docs/studio/LR-PARITY-2.5.md): shadows 2 L
above Lightroom's, highlights 2 to 4 L below, 0.84 of its chroma, 1.2 to 1.4 times less fine contrast. He approved a
new default look with a switch back to the former one (`RawOptions.look`: 'standard', 'camera').

Everything here is made by the test itself except the last class, which develops the X-T5 fixture.
"""
from dataclasses import fields, replace
import json
import os
from pathlib import Path
import unittest
from unittest import mock
import zlib

import numpy as np

from tone_relay import edit_state, raw_clean, raw_develop
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.raw_engine import CLEAN_FIELDS, FORMER_LOOK, LEGACY, LOOKS, RawOptions

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
TO_SRGB = raw_develop.PROPHOTO_TO_SRGB.astype(np.float64)
WEIGHTS = raw_develop.LUMINANCE.astype(np.float64)[0]


def camera_curve(value):
    """A camera's tone curve for the scenes below: concave, 0 at 0 and 1 at 1."""
    return 4. * value / (1 + 3. * value)


def textured_scene(seed=3, height=832, width=1248, texture=.8):
    """Scene luminance from deep shadow to near white, every pixel far from its neighbours (texture or noise)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    wave = .5 + .5 * np.sin(xx / width * 5.1 + yy / height * 2.3)
    base = np.exp(np.log(.004) + (np.log(.85) - np.log(.004)) * wave ** 1.3)
    return np.clip(base * rng.lognormal(-texture * texture / 2, texture, base.shape), 0, 1)


def grey_frame(light):
    return np.rint(np.repeat(light[..., None], 3, 2) * 65535).astype(np.uint16)


def camera_preview(light, tint=None):
    """What the camera would embed: its curve on the scene averaged two by two (a JPEG has no pixel-level noise
    of the RAW), display-encoded, 8 bit."""
    height, width = light.shape
    cells = light.reshape(height // 2, 2, width // 2, 2).mean((1, 3))
    rgb = np.repeat(camera_curve(cells)[..., None], 3, 2)
    if tint is not None:
        rgb = rgb * tint.reshape(height // 2, 2, width // 2, 2, 3).mean((1, 3))
    return np.rint(linear_to_srgb(np.clip(rgb, 0, 1).astype(np.float32)) * 255).astype(np.uint8)


def to_linear(pixels):
    """16-bit display pixels as linear sRGB, 64-bit."""
    return srgb_to_linear(pixels.astype(np.float64) / 65535)


def develop(frame, preview, **options):
    """`develop_camera_raw` on a frame LibRaw would have returned, the cleaning steps left out."""
    raw = mock.MagicMock()
    raw.postprocess.return_value = frame.copy()
    with mock.patch.object(raw_develop, '_embedded_preview', return_value=preview), \
            mock.patch.object(raw_develop, 'deterministic'), \
            mock.patch.object(raw_develop, 'demosaic_options', return_value={}), \
            mock.patch.object(raw_clean, 'repair_outliers', return_value=0), \
            mock.patch.object(raw_clean, 'lift_darks', return_value=None), \
            mock.patch.object(raw_clean, 'finish'):
        return raw_develop.develop_camera_raw(raw, False, **options)


def former_tone(frame, x, y):
    """The look up to 2.5.0-dev.1 written out in 64-bit: the curve on luminance, colour ratios kept, colours
    outside the display gamut pulled toward grey."""
    linear = (frame.astype(np.float64) / 65535) @ TO_SRGB.T
    scene = np.clip(linear @ WEIGHTS, 0, 1)
    light = np.interp(scene, x, y)
    colour = linear * (light / np.maximum(scene, 1.e-8))[..., None] - light[..., None]
    low = light / np.maximum(-colour.min(-1), 1.e-8)
    high = (1 - light) / np.maximum(colour.max(-1), 1.e-8)
    keep = np.minimum(1., np.minimum(low, high))
    shown = np.clip(light[..., None] + keep[..., None] * colour, 0, 1)
    encoded = np.where(shown <= .0031308, 12.92 * shown, 1.055 * shown ** (1 / 2.4) - .055)
    return np.rint(encoded * 65535).astype(np.uint16)


class Curve(unittest.TestCase):
    """The curve is fitted on averaged cells and applied to pixels."""

    @classmethod
    def setUpClass(cls):
        cls.light = textured_scene()
        cls.frame, cls.preview = grey_frame(cls.light), camera_preview(cls.light)

    def toned_cells(self, look):
        """Quantiles of the frame toned pixel by pixel and averaged over 3 x 3 cells, over the reference's."""
        x, y = raw_develop._tone_curve(self.frame, self.preview, None, look)
        crop = raw_develop._analysis_crop(self.frame, 1.5)[..., 1].astype(np.float64) / 65535
        rows, cols = crop.shape[0] // 3, crop.shape[1] // 3
        toned = np.interp(crop, x, y)[:rows * 3, :cols * 3].reshape(rows, 3, cols, 3).mean((1, 3)).ravel()
        reference = srgb_to_linear(raw_develop._analysis_image(self.preview).astype(np.float32) / 255)[..., 1].ravel()
        at = np.linspace(.05, .98, 40)
        return np.quantile(toned, at) / np.quantile(reference, at) - 1

    def test_the_former_fit_comes_out_darker_than_the_camera_and_the_new_one_does_not(self):
        """A concave curve applied to pixels gives less than applied to their average."""
        former, standard = self.toned_cells('camera'), self.toned_cells('standard')
        self.assertLess(former[20:].mean(), -.06)                       # the upper half: 10 % under the camera's
        self.assertLess(abs(standard[20:].mean()), .035)
        self.assertLess(abs(standard[20:].mean()), abs(former[20:].mean()) / 3)
        self.assertLess(np.abs(standard).max(), .08)
        self.assertLess(np.abs(standard[:20]).mean(), np.abs(former[:20]).mean() + .01)     # shadows no worse

    def test_the_new_curve_is_monotonic_and_ends_at_white(self):
        x, y = raw_develop._tone_curve(self.frame, self.preview, None, 'standard')
        self.assertEqual((x[0], y[0], x[-1]), (0., 0., 1.))
        self.assertTrue(np.all(np.diff(x) > 0) and np.all(np.diff(y) >= 0))
        self.assertLessEqual(y[-1], 1.)
        self.assertGreater(y[-1], .97)

    def test_the_former_look_has_the_former_curve(self):
        x, y = raw_develop._tone_curve(self.frame, self.preview, None, 'camera')
        with mock.patch.object(raw_develop, '_refit', side_effect=AssertionError('refit')), \
                mock.patch.object(raw_develop, '_shoulder', side_effect=AssertionError('shoulder')):
            again = raw_develop._tone_curve(self.frame, self.preview, None)
        self.assertEqual(len(x), len(again[0]))
        self.assertTrue(np.array_equal(x, again[0]) and np.array_equal(y, again[1]))
        self.assertLessEqual(len(x), len(raw_develop.QUANTILES) + 2)

    def test_without_a_camera_preview_both_looks_use_the_plain_gain_curve(self):
        curves = [raw_develop._tone_curve(self.frame, None, None, look) for look in LOOKS]
        self.assertEqual(len(curves[0][0]), 257)
        self.assertTrue(np.array_equal(curves[0][1], curves[1][1]))

    def test_a_frame_no_finer_than_the_analysis_image_is_not_fitted_again(self):
        small = self.frame[::4, ::4]                                    # 312 wide: one pixel a cell
        x, y = np.array([0., .1, .3, .6, 1.]), np.array([0., .3, .6, .85, 1.])
        self.assertIs(raw_develop._refit(x, y, raw_develop._analysis_crop(small, 1.5), np.linspace(0, 1, 500)), y)

    def test_an_upright_frame_is_analysed_as_it_lies(self):
        """Resized in place and turned afterwards: one 16-bit step apart at most, and the same shape."""
        upright = np.ascontiguousarray(self.frame.swapaxes(0, 1))
        turned = raw_develop._analysis_image(upright, 1.5)
        in_place = raw_develop._analysis_image(upright, 1.5, in_place=True)
        self.assertEqual(turned.shape, in_place.shape)
        self.assertLessEqual(int(np.abs(turned.astype(np.int32) - in_place).max()), 1)
        level = raw_develop._analysis_image(self.frame, 1.5)
        self.assertTrue(np.array_equal(level, raw_develop._analysis_image(self.frame, 1.5, in_place=True)))


class Shoulder(unittest.TestCase):
    def test_a_low_key_curve_keeps_its_slope_above_the_last_fitted_point(self):
        x, y = np.array([0., .05, .1, .2, 1.]), np.array([0., .15, .3, .5, 1.])
        more_x, more_y = raw_develop._shoulder(x, y)
        self.assertEqual(len(more_x), len(x) - 1 + 64)
        self.assertTrue(np.array_equal(more_x[:4], x[:4]) and np.array_equal(more_y[:4], y[:4]))
        self.assertTrue(np.all(np.diff(more_x) > 0) and np.all(np.diff(more_y) > 0))
        self.assertEqual(more_x[-1], 1.)
        self.assertLessEqual(more_y[-1], 1.)
        first = (more_y[4] - more_y[3]) / (more_x[4] - more_x[3])
        self.assertAlmostEqual(first, 2., delta=.1)                     # the slope from 0.1 to 0.2
        straight = .5 + (.4 - .2) * .5 / .8
        self.assertGreater(float(np.interp(.4, more_x, more_y)), straight + .12)

    def test_it_is_never_below_the_straight_line_to_white(self):
        x, y = np.array([0., .2, .5, .6, 1.]), np.array([0., .2, .5, .55, 1.])        # the line is the steeper one
        more_x, more_y = raw_develop._shoulder(x, y)
        line = .55 + (more_x[3:] - .6) * .45 / .4
        self.assertTrue(np.allclose(more_y[3:], line, atol=1.e-12))

    def test_a_curve_of_three_points_is_left_alone(self):
        x, y = np.array([0., .5, 1.]), np.array([0., .7, 1.])
        self.assertIs(raw_develop._shoulder(x, y)[1], y)


class Tables(unittest.TestCase):
    """`_look_tables`: by scene luminance, the display luminance and what scales the colour around it."""

    def test_the_toe_deepens_the_shadows_and_nothing_else(self):
        x = y = np.array([0., 1.])
        depth, low, high = raw_develop.TOE
        light = raw_develop._look_tables(x, y)[0].astype(np.float64)
        scene = np.arange(65536) / 65535
        below, above = scene < low, scene > high
        self.assertTrue(np.allclose(light[below], scene[below] * depth, atol=1.e-6))
        self.assertTrue(np.allclose(light[above], scene[above], atol=1.e-6))
        self.assertTrue(np.all(np.diff(light) >= 0))
        self.assertTrue(np.allclose(raw_develop._look_tables(x, y, deep=False)[0], scene, atol=1.e-6))

    def test_colour_follows_the_curve_only_in_part(self):
        """A tone the curve darkens against mid grey keeps more colour than its luminance alone would give it;
        the deepest shadows are left as they are."""
        x = np.array([0., .02, .18, .6, 1.])
        y = np.array([0., .006, .18, .85, 1.])                         # more contrast around mid grey
        light, scale, shift = (table.astype(np.float64) for table in raw_develop._look_tables(x, y, deep=False))
        scene = np.arange(65536) / 65535
        gain = light[1:] / scene[1:]                                    # entry 0 is black: no colour to scale
        colour = scale[1:] / gain
        light, shift = light[1:], shift[1:]
        middle = int(np.searchsorted(light, raw_develop.MID_GREY))
        self.assertAlmostEqual(colour[middle], raw_develop.SATURATION, delta=.005)
        dark, bright = int(.05 * 65535) - 1, int(.5 * 65535) - 1
        self.assertLess(gain[dark], gain[middle])
        self.assertGreater(colour[dark], raw_develop.SATURATION + .1)
        self.assertAlmostEqual(colour[dark],
                               raw_develop.SATURATION * (gain[dark] / gain[middle]) ** (raw_develop.FOLLOW_DARK - 1),
                               delta=.01)
        self.assertGreater(gain[bright], gain[middle])
        self.assertLess(colour[bright], raw_develop.SATURATION)
        self.assertGreater(colour[bright], raw_develop.SATURATION * .9)
        self.assertTrue(np.all(colour >= raw_develop.SATURATION_RANGE[0] - 1.e-4))
        self.assertTrue(np.all(colour <= raw_develop.SATURATION_RANGE[1] + 1.e-4))
        deepest = light < raw_develop.SHADOW_COLOUR[0]
        self.assertTrue(np.allclose(colour[deepest], 1., atol=1.e-4))
        self.assertTrue(np.allclose(shift, -light * colour, atol=1.e-6))

    def stripes(self, seed=5):
        rng = np.random.default_rng(seed)
        stripe = (rng.random((64, 400, 3)) ** 2.2 * 60000).astype(np.uint16)
        stripe[:8] = stripe[:8, :, :1]                                  # some neutral rows
        stripe[8:12] //= 400                                            # and some very dark ones
        x = np.array([0., .02, .18, .6, 1.])
        y = np.array([0., .008, .2, .82, 1.])
        return stripe, x, y

    def test_the_stripe_is_the_plain_formula(self):
        stripe, x, y = self.stripes()
        tables = raw_develop._look_tables(x, y)
        light_of, scale_of, shift_of = (table.astype(np.float64) for table in tables)
        linear = (stripe.astype(np.float64) / 65535) @ TO_SRGB.T
        index = np.floor(np.clip(linear @ WEIGHTS, 0, 1) * 65535 + .5).astype(np.int64)
        light = light_of[index]
        colour = linear * scale_of[index][..., None] + shift_of[index][..., None]
        low = light / np.maximum(-colour.min(-1), 1.e-8)
        high = (1 - light) / np.maximum(colour.max(-1), 1.e-8)
        keep = np.minimum(1., np.minimum(low, high))
        shown = np.clip(light[..., None] + keep[..., None] * colour, 0, 1)
        expected = np.rint(np.where(shown <= .0031308, 12.92 * shown, 1.055 * shown ** (1 / 2.4) - .055) * 65535)
        toned = stripe.copy()
        raw_develop._standard_stripe(toned, tables)
        apart = np.abs(toned.astype(np.int64) - expected.astype(np.int64))
        # 32-bit sums and the encode's table: a step or two; a luminance on the edge of two table entries: more
        self.assertGreater(float((apart <= 2).mean()), .999)
        self.assertLessEqual(int(apart.max()), 128)

    def test_grey_stays_grey_and_the_luminance_is_the_curves(self):
        stripe, x, y = self.stripes()
        tables = raw_develop._look_tables(x, y)
        toned = stripe.copy()
        raw_develop._standard_stripe(toned, tables)
        grey = toned[:8].astype(np.int64)
        self.assertLessEqual(int(np.abs(grey - grey[..., :1]).max()), 2)
        # luminance: the table's, wherever the colour did not have to be pulled into the display gamut
        linear = (stripe[12:].astype(np.float64) / 65535) @ TO_SRGB.T
        index = np.floor(np.clip(linear @ WEIGHTS, 0, 1) * 65535 + .5).astype(np.int64)
        out = to_linear(toned[12:])
        inside = (out.min(-1) > .002) & (out.max(-1) < .995)
        self.assertGreater(int(inside.sum()), 2000)
        shown = out @ WEIGHTS
        self.assertLess(float(np.abs(shown[inside] / tables[0].astype(np.float64)[index][inside] - 1).max()), .01)

    def test_a_dark_colour_keeps_more_of_itself_than_in_the_former_look(self):
        x = np.array([0., .02, .18, .6, 1.])
        y = np.array([0., .006, .18, .85, 1.])
        # a dark red-brown patch in linear ProPhoto: luminance about 0.05, well inside sRGB
        patch = np.empty((32, 64, 3), np.uint16)
        patch[:] = np.rint(np.array([.085, .045, .03]) * 65535)
        former, standard = patch.copy(), patch.copy()
        raw_develop._tone_stripe(former, x, y)
        raw_develop._standard_stripe(standard, raw_develop._look_tables(x, y, deep=False))

        def chroma(pixels):
            linear = to_linear(pixels[0, :1])[0]
            return float((linear.max() - linear.min()) / (linear @ WEIGHTS))
        ratio = chroma(standard) / chroma(former)                       # 1.15 * 0.8 ** -0.5: the curve's gain there
        self.assertGreater(ratio, 1.22)
        self.assertLess(ratio, 1.35)
        luminance = [float(to_linear(p[0, :1])[0] @ WEIGHTS) for p in (former, standard)]
        self.assertAlmostEqual(luminance[0], luminance[1], delta=luminance[0] * .02)       # as light as before


class Sharpening(unittest.TestCase):
    def noisy(self, level=20000, sigma=300., seed=11, shape=(460, 320)):
        rng = np.random.default_rng(seed)
        return np.clip(np.rint(level + rng.normal(0, sigma, (*shape, 3))), 0, 65535).astype(np.uint16)

    def whole(self, frame, amount, noise=None):
        image = frame.copy()
        radius = raw_develop.SHARPEN_RADIUS
        noise = raw_develop._detail_noise(frame, radius) if noise is None else noise
        none = frame[:0]
        raw_develop._sharpen_stripe(image, (0, len(image)), (none, none), amount * raw_develop.SHARPEN_GAIN, radius,
                                    noise)
        return image

    def test_striped_over_threads_it_is_the_frame_sharpened_in_one_piece(self):
        frame = self.noisy(sigma=900.)
        frame[200:260, 100:200] += 9000
        plain = develop(frame, None, look='camera', sharpen=0.)
        with mock.patch.object(raw_clean, 'workers', return_value=3):
            sharpened = develop(frame, None, look='camera', sharpen=.8)
        self.assertFalse(np.array_equal(plain, sharpened))
        self.assertTrue(np.array_equal(sharpened, self.whole(plain, .8)))

    def test_detail_within_the_noise_is_left_and_an_edge_is_not(self):
        frame = self.noisy()
        frame[:, 160:] += 6000                                         # an edge down the middle
        floor = raw_develop._detail_noise(frame, raw_develop.SHARPEN_RADIUS)
        self.assertGreater(floor, 100)                                  # the noise's own detail, 16-bit steps
        self.assertLess(floor, 300)
        held = self.whole(frame, .4).astype(np.int64) - frame
        free = self.whole(frame, .4, noise=0.).astype(np.int64) - frame
        flat = (slice(None), slice(8, 150))
        self.assertLess(np.abs(held[flat]).mean(), np.abs(free[flat]).mean() * .3)
        # the edge: darker just before it, lighter just after, by hundreds of steps
        self.assertLess(held[:, 159].mean(), -300)
        self.assertGreater(held[:, 160].mean(), 300)

    def test_the_change_is_limited_and_the_same_in_the_three_channels(self):
        frame = np.full((300, 300, 3), 4000, np.uint16)
        frame[:, 150:] = (60000, 50000, 40000)
        change = self.whole(frame, 1.5, noise=0.).astype(np.int64) - frame
        limit = raw_develop.SHARPEN_LIMIT * 65535
        self.assertLessEqual(int(np.abs(change).max()), int(limit) + 1)
        self.assertGreater(int(np.abs(change).max()), int(limit * .9))
        left = change[:, 140:150]                                       # no channel clips there
        self.assertLessEqual(int(np.abs(left - left[..., :1]).max()), 1)

    def test_at_zero_nothing_is_sharpened(self):
        frame = self.noisy()
        with mock.patch.object(raw_develop, '_sharpen_stripe', side_effect=AssertionError('sharpened')), \
                mock.patch.object(raw_develop, '_detail_noise', side_effect=AssertionError('measured')):
            develop(frame, None, look='camera', sharpen=0.)
            develop(frame, None, look='standard')                       # the function's own default is 0

    def test_a_frame_too_small_to_measure_has_no_floor(self):
        self.assertEqual(raw_develop._detail_noise(np.zeros((40, 40, 3), np.uint16), 1.), 0.)

    def test_the_rows_a_stripe_borrows_cover_the_blur(self):
        import cv2
        for radius in (.75, 1., 1.25, 2.):
            kernel = cv2.getGaussianKernel((int(round(radius * 8 + 1)) | 1), radius)
            self.assertEqual(raw_develop._blur_reach(radius), len(kernel) // 2)


class Develop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        light = textured_scene(seed=8, texture=.45)
        rng = np.random.default_rng(2)
        yy, xx = np.mgrid[0:light.shape[0], 0:light.shape[1]]
        tint = np.stack([1 + .45 * np.sin(xx / 97.), np.ones_like(light), 1 + .45 * np.cos(yy / 71.)], -1)
        tint = tint / (tint @ raw_develop.PROPHOTO_LUMINANCE.astype(np.float64))[..., None]
        cls.frame = np.rint(np.clip(light[..., None] * tint, 0, 1) * 65535).astype(np.uint16)
        cls.preview = camera_preview(light, tint)
        del rng

    def test_the_former_look_takes_the_former_path_and_gives_the_former_pixels(self):
        refused = AssertionError('a step of the standard look')
        with mock.patch.object(raw_develop, '_refit', side_effect=refused), \
                mock.patch.object(raw_develop, '_shoulder', side_effect=refused), \
                mock.patch.object(raw_develop, '_look_tables', side_effect=refused), \
                mock.patch.object(raw_develop, '_standard_stripe', side_effect=refused), \
                mock.patch.object(raw_develop, '_sharpen_stripe', side_effect=refused):
            by_name = develop(self.frame, self.preview, look='camera', sharpen=0.)
            by_default = develop(self.frame, self.preview)             # the function's defaults are the former look
        self.assertTrue(np.array_equal(by_name, by_default))
        x, y = raw_develop._tone_curve(self.frame, self.preview, None, 'camera')
        expected = former_tone(self.frame, x, y)
        self.assertLessEqual(int(np.abs(by_name.astype(np.int64) - expected).max()), 2)

    def test_the_standard_look_is_deeper_brighter_and_more_colourful(self):
        former = to_linear(develop(self.frame, self.preview, look='camera'))
        standard = to_linear(develop(self.frame, self.preview, look='standard'))
        light = [image @ WEIGHTS for image in (former, standard)]
        dark = light[0] < np.quantile(light[0], .05)
        self.assertLess(light[1][dark].mean(), light[0][dark].mean() * .85)             # the toe
        upper = light[0] > np.quantile(light[0], .6)
        self.assertGreater(light[1][upper].mean(), light[0][upper].mean() * 1.01)       # the refit
        middle = (light[0] > .08) & (light[0] < .5)
        chroma = [(image.max(-1) - image.min(-1))[middle] / np.maximum(y[middle], 1.e-6) for image, y in
                  zip((former, standard), light)]
        self.assertGreater(float(np.median(chroma[1] / np.maximum(chroma[0], 1.e-6))), 1.08)

    def test_the_stages_seconds_are_kept_for_one_reading(self):
        raw_develop.stage_times()
        raw_develop.note_time('unpack', 1.5)
        develop(self.frame, self.preview, look='standard', sharpen=.4)
        times = raw_develop.stage_times()
        self.assertEqual(list(times), ['unpack', 'preview', 'hot pixels', 'darks', 'LibRaw', 'noise', 'tone fit',
                                       'tone', 'sharpen', 'threads'])
        self.assertEqual(times['unpack'], 1.5)
        self.assertTrue(all(value >= 0 for value in times.values()))
        self.assertEqual(times['threads'], raw_clean.workers(self.frame.shape[0] * self.frame.shape[1]))
        self.assertEqual(raw_develop.stage_times(), {})                # read once
        develop(self.frame, self.preview)                              # the noted unpack belonged to the first
        self.assertNotIn('unpack', raw_develop.stage_times())

    def test_a_large_frame_is_worked_on_by_most_of_the_cores(self):
        counts = {}
        for cores in (1, 2, 4, 6, 8, 10, 16, None):
            with mock.patch.object(raw_clean.os, 'cpu_count', return_value=cores):
                counts[cores] = raw_clean.workers(40_000_000), raw_clean.workers(3_000_000)
        self.assertEqual({cores: count[0] for cores, count in counts.items()},
                         {1: 1, 2: 2, 4: 4, 6: 4, 8: 6, 10: 8, 16: 8, None: 1})
        self.assertEqual({count[1] for count in counts.values()}, {1})


class Options(unittest.TestCase):
    def test_the_defaults_are_the_standard_look_and_lightrooms_sharpening(self):
        self.assertEqual((LEGACY.look, LEGACY.sharpen), ('standard', .4))
        # 2.8: the scene looks between them, tests/test_scene_look28.py
        self.assertEqual(LOOKS, ('standard', 'adaptive', 'scene', 'scene_soft', 'scene_wide', 'camera'))
        self.assertEqual(FORMER_LOOK, 'camera')

    def test_the_detail_settings_are_the_last_fields_in_order(self):
        """The develop dialog hands them on by position."""
        from tone_relay.raw_engine import DETAIL_FIELDS        # those and the lens correction, added later
        from tone_relay.raw_engine import COLOUR_FIELDS, FRAME_FIELDS, LENS_FIELDS, LOOK_FIELDS, SHADE_FIELDS    # (those of the loaded frame, of one look, of the lens)
        after = (*FRAME_FIELDS, *LOOK_FIELDS, *LENS_FIELDS, *SHADE_FIELDS, *COLOUR_FIELDS)
        self.assertEqual(tuple(field.name for field in fields(RawOptions))[-len(DETAIL_FIELDS) - len(after):],
                         (*DETAIL_FIELDS, *after))
        self.assertEqual(DETAIL_FIELDS[:len(CLEAN_FIELDS)], CLEAN_FIELDS)
        self.assertEqual(CLEAN_FIELDS[3:5], ('sharpen', 'look'))

    def test_values_outside_the_range_are_refused(self):
        for bad in (dict(sharpen=-.1), dict(sharpen=1.6), dict(sharpen=float('nan')), dict(look='vivid'),
                    dict(look='')):
            with self.assertRaises(ValueError):
                RawOptions(**bad)
        RawOptions(sharpen=0., look='camera')
        RawOptions(sharpen=1.5)

    def state(self, raw):
        return edit_state.encode_state(replace(edit_state.EditSettings(), raw=raw))

    def test_an_edit_keeps_them(self):
        chosen = replace(LEGACY, sharpen=.9, look='camera')
        self.assertEqual(edit_state.decode_state(self.state(chosen)).raw, chosen)

    def test_an_edit_from_before_them_gets_the_new_defaults(self):
        """Owner 2026-12-23: the photos already edited change with the default look."""
        data = json.loads(zlib.decompress(self.state(replace(LEGACY, sharpen=.9, look='camera'))))
        for name in ('sharpen', 'look'):
            del data['settings']['raw'][name]
        older = zlib.compress(json.dumps(data).encode())
        self.assertEqual(edit_state.decode_state(older).raw, LEGACY)

    def test_a_damaged_value_becomes_the_default_or_the_nearest_allowed(self):
        data = json.loads(zlib.decompress(self.state(LEGACY)))
        data['settings']['raw'].update(sharpen=9, look='vivid')
        raw = edit_state.decode_state(zlib.compress(json.dumps(data).encode())).raw
        self.assertEqual((raw.sharpen, raw.look), (1.5, 'standard'))


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Fixture(unittest.TestCase):
    """The X-T5 fixture through `load_photo`, as the preview develops it."""

    @classmethod
    def setUpClass(cls):
        from tone_relay import imaging
        cls.imaging = imaging
        cls.calls = []
        real = imaging.develop_camera_raw

        def seen(*args, **options):
            cls.calls.append(options)
            return real(*args, **options)
        with mock.patch.object(imaging, 'develop_camera_raw', seen):
            cls.frames = {name: imaging.load_photo(QA / 'X-T5.RAF', 3800, raw_options=options).image for name, options
                          in (('standard', LEGACY), ('plain', replace(LEGACY, sharpen=0.)),
                              ('former', replace(LEGACY, look='camera', sharpen=0.)))}
            cls.times = raw_develop.stage_times()

    def test_the_options_reach_the_develop(self):
        self.assertEqual([(call['look'], call['sharpen']) for call in self.calls],
                         [('standard', .4), ('standard', 0.), ('camera', 0.)])

    def test_the_unpack_is_among_the_stages(self):
        self.assertIn('unpack', self.times)
        self.assertGreater(self.times['LibRaw'], 0)

    def test_the_standard_look_against_the_former_one(self):
        former, standard = (to_linear(self.frames[name]) for name in ('former', 'plain'))
        light = [image @ WEIGHTS for image in (former, standard)]
        dark = light[0] < np.quantile(light[0], .05)
        self.assertLess(light[1][dark].mean(), light[0][dark].mean())
        coloured = (light[0] > .05) & (light[0] < .6)
        chroma = [(image.max(-1) - image.min(-1))[coloured] / y[coloured] for image, y in zip((former, standard), light)]
        self.assertGreater(float(chroma[1].mean() / chroma[0].mean()), 1.05)
        self.assertLess(float(chroma[1].mean() / chroma[0].mean()), 1.6)
        # the same picture: by rank its luminance is within a third of a stop above the shadows, and nowhere
        # further off than the toe's depth
        at = np.linspace(.1, .99, 30)
        stops = np.log2(np.quantile(light[1], at) / np.quantile(light[0], at))
        self.assertLess(float(np.abs(stops[at > .4]).max()), .34)
        self.assertLess(float(np.abs(stops).max()), -np.log2(raw_develop.TOE[0]) + .15)

    def test_sharpening_adds_fine_contrast_and_leaves_the_tones(self):
        import cv2
        plain, sharp = (self.frames[name] for name in ('plain', 'standard'))
        grey = [cv2.cvtColor(image, cv2.COLOR_RGB2GRAY).astype(np.float32) for image in (plain, sharp)]
        fine = [float(np.abs(y - cv2.GaussianBlur(y, (0, 0), 1.)).mean()) for y in grey]
        self.assertGreater(fine[1], fine[0] * 1.08)
        coarse = [cv2.resize(y, None, fx=1 / 16, fy=1 / 16, interpolation=cv2.INTER_AREA) for y in grey]
        self.assertLess(float(np.abs(coarse[1] - coarse[0]).mean()), 40.)        # of 65535


if __name__ == '__main__':
    unittest.main()
