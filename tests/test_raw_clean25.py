"""Studio 2.5 (2026-12-23): what the camera-RAW develop does about noise before its tone curve.

Owner reports on the M4: coloured speckle in the dark parts of X-Trans photos that Lightroom does not show (also
with its colour noise reduction at 0), single bright dots, and a develop whose deepest blacks lean to magenta.
`tone_relay/raw_clean.py`: hot photosites are repaired before the interpolation, values near black are kept from
LibRaw's cut at black, and colour noise is removed after the interpolation without touching luminance.
"""
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import cv2
import numpy as np
import rawpy

from tone_relay import imaging, libraw_threads as L, raw_clean, raw_develop
from tone_relay.raw_engine import LEGACY, RawOptions

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
R, G, B = 0, 1, 2
XTRANS = np.array([[G, B, G, G, R, G],
                   [R, G, R, B, G, B],
                   [G, B, G, G, R, G],
                   [G, R, G, G, B, G],
                   [B, G, B, R, G, R],
                   [G, R, G, G, B, G]], np.uint8)
BAYER = np.array([[0, 1], [3, 2]], np.uint8)
XT5 = np.array([[1.1809, -.5358, -.1141], [-.4248, 1.2164, .2343], [-.0514, .1097, .5848], [0, 0, 0]], np.float32)
LUMA = raw_develop.PROPHOTO_LUMINANCE
BLACK, WHITE = 1022, 16383


class Sensor:
    """The parts of a RawPy object the three steps read."""
    num_colors = 3
    white_level = WHITE
    color_matrix = np.zeros((3, 4), np.float32)
    rgb_xyz_matrix = XT5
    camera_whitebalance = [675., 302., 442., 0.]

    def __init__(self, pattern=XTRANS, shape=(96, 120), level=BLACK + 10, noise=6., seed=1, iso=None, seconds=1 / 60):
        if iso is not None:         # what the file says about the exposure; without it the frame counts as an ordinary one
            self.other = SimpleNamespace(iso_speed=float(iso), shutter_speed=float(seconds))
        tiles = [-(-shape[i] // pattern.shape[i]) for i in (0, 1)]
        self.raw_colors_visible = np.tile(pattern, tiles)[:shape[0], :shape[1]]
        field = np.random.default_rng(seed).normal(level, noise, shape) if noise else np.full(shape, float(level))
        self.raw_image_visible = np.clip(np.rint(field), 0, 65535).astype(np.uint16)
        self.black_level_per_channel = [BLACK] * 4


def chroma_spread(image):
    values = image.astype(np.float64)
    return float(np.hypot((values[..., 0] - values[..., 1]).std(), (values[..., 2] - values[..., 1]).std()))


def luminance(image):
    return image.astype(np.float64) @ (LUMA / LUMA.sum())


class Outliers(unittest.TestCase):
    def test_a_hot_site_on_a_dark_field_takes_its_brightest_same_colour_neighbour(self):
        for pattern in (XTRANS, BAYER):
            with self.subTest(pattern=pattern.shape):
                raw = Sensor(pattern)
                before = raw.raw_image_visible.copy()
                raw.raw_image_visible[40, 50] = BLACK + 900
                self.assertEqual(raw_clean.repair_outliers(raw), 1)
                after = raw.raw_image_visible
                kind = np.where(raw.raw_colors_visible == 3, 1, raw.raw_colors_visible)
                window, same = before[38:43, 48:53].copy(), kind[38:43, 48:53] == kind[40, 50]
                same[2, 2] = False
                self.assertEqual(int(after[40, 50]), int(window[same].max()))
                after[40, 50] = before[40, 50]
                np.testing.assert_array_equal(after, before)        # nothing else was touched

    def test_a_point_of_light_that_also_lights_its_neighbours_is_left_alone(self):
        raw = Sensor()
        raw.raw_image_visible[40, 50] = BLACK + 4000
        raw.raw_image_visible[39:42, 49:52] = np.maximum(raw.raw_image_visible[39:42, 49:52], BLACK + 280)   # 7 %
        raw.raw_image_visible[40, 50] = BLACK + 4000
        before = raw.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(raw), 0)
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_a_bright_site_inside_a_bright_area_is_left_alone(self):
        raw = Sensor(level=BLACK + 3000, noise=40.)
        raw.raw_image_visible[40, 50] = BLACK + 9000                # three times its surroundings: could be detail
        before = raw.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(raw), 0)
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_sites_at_the_frame_edge_are_left_alone(self):
        raw = Sensor()
        for y, x in ((0, 0), (1, 60), (95, 119), (50, 1)):
            raw.raw_image_visible[y, x] = BLACK + 2000
        before = raw.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(raw), 0)
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_a_frame_full_of_spikes_is_left_alone(self):
        raw = Sensor(shape=(240, 240))
        spikes = np.random.default_rng(6).random((240, 240)) < .03  # 3 % of the sites: not single faults
        raw.raw_image_visible[spikes] = BLACK + 3000
        before = raw.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(raw), 0)
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_several_hot_sites_are_all_repaired(self):
        raw = Sensor(shape=(240, 300))
        places = [(20, 31), (77, 140), (150, 222), (201, 64), (120, 121)]
        for y, x in places:
            raw.raw_image_visible[y, x] = BLACK + 1500
        self.assertEqual(raw_clean.repair_outliers(raw), len(places))
        self.assertLess(int(raw.raw_image_visible.max()), BLACK + 80)

    def test_a_source_without_a_mosaic_is_left_alone(self):
        self.assertEqual(raw_clean.repair_outliers(object()), 0)
        raw = Sensor()
        raw.raw_image_visible = raw.raw_image_visible.astype(np.float32)
        self.assertEqual(raw_clean.repair_outliers(raw), 0)

    # --- the strength (2026-12-23): a noise-relative rule for dark areas, on frames where warm sites are expected

    @staticmethod
    def weak(pattern=XTRANS, **exposure):
        """A site 90 above a dark field with a noise of 6: fifteen standard deviations, yet not four times its
        surroundings plus the margin."""
        raw = Sensor(pattern, shape=(240, 300), **exposure)
        raw.raw_image_visible[120, 151] = BLACK + 100
        return raw

    def test_a_weak_hot_site_in_the_dark_is_repaired_on_a_high_iso_or_long_exposure(self):
        for pattern in (XTRANS, BAYER):
            for exposure, expected in ((dict(iso=1600), 1), (dict(iso=100, seconds=2.), 1), (dict(iso=200), 0), ({}, 0)):
                with self.subTest(pattern=pattern.shape, exposure=exposure):
                    raw = self.weak(pattern, **exposure)
                    before = raw.raw_image_visible.copy()
                    self.assertEqual(raw_clean.repair_outliers(raw), expected)
                    changed = np.argwhere(raw.raw_image_visible != before)
                    self.assertEqual(changed.tolist(), [[120, 151]] * expected)
                    if expected:
                        self.assertLess(int(raw.raw_image_visible[120, 151]), BLACK + 40)

    def test_a_raised_strength_also_finds_it_on_an_ordinary_frame_and_zero_repairs_nothing(self):
        for strength, expected in ((0., 0), (.1, 0), (.25, 0), (.5, 1), (1., 1)):
            with self.subTest(strength=strength):
                self.assertEqual(raw_clean.repair_outliers(self.weak(iso=200), strength), expected)
        strong = Sensor()
        strong.raw_image_visible[40, 50] = BLACK + 5000
        before = strong.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(strong, 0.), 0)
        np.testing.assert_array_equal(strong.raw_image_visible, before)
        self.assertEqual(raw_clean.repair_outliers(strong, .1), 1)      # far out: found at any strength above 0

    def test_the_demands_fall_as_the_strength_rises(self):
        self.assertEqual(raw_clean._sensitivity(raw_clean.DEFAULT_AMOUNT), (8., 4.))
        demands = [raw_clean._sensitivity(strength) for strength in (.05, .25, .5, .75, 1.)]
        for weaker, stronger in zip(demands, demands[1:]):
            self.assertTrue(stronger[0] < weaker[0] and stronger[1] < weaker[1])

    def test_noise_alone_is_not_taken_for_hot_sites(self):
        """Poisson light and read noise as on the X-T5 at ISO 1250 (0.26 electrons a unit, 2.7 units), no faults."""
        rng = np.random.default_rng(7)
        light = np.linspace(0, 120, 720)[None, :].repeat(600, 0)          # a dark ramp, in sensor units
        field = BLACK + rng.poisson(light * .26) / .26 + rng.normal(0, 2.7, light.shape)
        for strength, most in ((.25, 0), (.5, 2)):
            raw = Sensor(shape=light.shape, iso=1250)
            raw.raw_image_visible = np.clip(np.rint(field), 0, WHITE).astype(np.uint16)
            self.assertLessEqual(raw_clean.repair_outliers(raw, strength), most)

    def test_a_dim_point_of_light_in_the_dark_is_left_alone(self):
        """A site that also raised its neighbours (here by a third of its own excess) came through the lens."""
        raw = self.weak(iso=1600)
        raw.raw_image_visible[119:122, 150:153] = np.maximum(raw.raw_image_visible[119:122, 150:153], BLACK + 40)
        raw.raw_image_visible[120, 151] = BLACK + 100
        before = raw.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(raw), 0)
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_dark_texture_is_not_repaired_at_the_default_on_an_ordinary_frame(self):
        """Fine dark detail that came through a lens (every point also lights its neighbours) has no single faults."""
        rng = np.random.default_rng(3)
        field = BLACK + cv2.GaussianBlur(rng.gamma(.6, 120., (240, 300)), (0, 0), .8)
        raw = Sensor(shape=field.shape, iso=160)
        raw.raw_image_visible = np.clip(np.rint(field), 0, WHITE).astype(np.uint16)
        before = raw.raw_image_visible.copy()
        self.assertEqual(raw_clean.repair_outliers(raw), 0)
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_a_coloured_area_with_many_candidates_costs_no_repairs(self):
        """In a saturated area every site of one colour is far above its eight neighbours: none is a fault."""
        for pattern in (XTRANS, BAYER):
            with self.subTest(pattern=pattern.shape):
                raw = Sensor(pattern, shape=(240, 300), noise=4.)
                blue = np.where(raw.raw_colors_visible == B)
                raw.raw_image_visible[blue] = np.clip(np.random.default_rng(4).normal(BLACK + 3000, 60, len(blue[0])),
                                                      0, WHITE).astype(np.uint16)
                before = raw.raw_image_visible.copy()
                self.assertEqual(raw_clean.repair_outliers(raw), 0)
                raw.raw_image_visible[121, 150] = WHITE          # whatever its colour: far above all around it
                self.assertEqual(raw_clean.repair_outliers(raw), 1)
                raw.raw_image_visible[121, 150] = before[121, 150]
                self.assertLessEqual(int((raw.raw_image_visible != before).sum()), 0)


class Darks(unittest.TestCase):
    def test_only_values_near_black_are_raised_and_the_frame_can_be_taken_back(self):
        raw = Sensor(shape=(240, 300))
        raw.raw_image_visible[:, 150:] = np.clip(np.random.default_rng(2).normal(BLACK + 6000, 80, (240, 150)), 0, 65535)
        before = raw.raw_image_visible.astype(np.int64)
        floor = raw_clean.lift_darks(raw, None, raw_develop.SRGB_TO_PROPHOTO)
        self.assertIsNotNone(floor)
        after = raw.raw_image_visible.astype(np.int64)
        signal = before - BLACK
        self.assertTrue(8 <= floor.margin <= (WHITE - BLACK) // 64)
        self.assertEqual((floor.top, floor.run), (34 * floor.margin, 32 * floor.margin))
        np.testing.assert_array_equal(after[signal >= floor.top], before[signal >= floor.top])
        np.testing.assert_array_equal((after - before)[signal <= 2 * floor.margin], floor.margin)
        between = (signal > 2 * floor.margin) & (signal < floor.top)
        self.assertTrue(((after - before)[between] >= 0).all() and ((after - before)[between] <= floor.margin).all())
        order = np.argsort(before.ravel(), kind='stable')
        self.assertGreaterEqual(int(np.diff(after.ravel()[order]).min()), 0)       # the order of the values is kept
        # the two matrices are inverses, and a sensor unit of the brightest channel is 65535 / maximum output units
        np.testing.assert_allclose(np.array(floor.to_sites) @ np.array(floor.from_sites), np.eye(3), atol=1e-9)
        self.assertLess(float(before.min()), BLACK)                 # the field did read below black

    def test_nothing_is_done_when_no_site_reads_below_black(self):
        raw = Sensor(level=BLACK + 400, noise=20.)
        before = raw.raw_image_visible.copy()
        self.assertIsNone(raw_clean.lift_darks(raw, None, raw_develop.SRGB_TO_PROPHOTO))
        np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_nothing_is_done_where_the_arithmetic_is_not_known_to_hold(self):
        def changed(**fields):
            raw = Sensor()
            for name, value in fields.items():
                setattr(raw, name, value)
            before = raw.raw_image_visible.copy()
            result = raw_clean.lift_darks(raw, None, raw_develop.SRGB_TO_PROPHOTO)
            np.testing.assert_array_equal(raw.raw_image_visible, before)
            return result
        self.assertIsNotNone(raw_clean.lift_darks(Sensor(), None, raw_develop.SRGB_TO_PROPHOTO))
        matrix = np.zeros((3, 4), np.float32)
        matrix[0, 0] = 1.6
        for fields in (dict(num_colors=4), dict(color_matrix=matrix),
                       dict(black_level_per_channel=[BLACK, BLACK, BLACK + 4, BLACK]),
                       dict(black_level_per_channel=[0, 0, 0, 0]), dict(camera_whitebalance=[0., 1., 1., 0.]),
                       dict(camera_whitebalance=[float('nan'), 1., 1., 0.]),
                       dict(rgb_xyz_matrix=np.zeros((4, 3), np.float32))):
            with self.subTest(fields=list(fields)):
                self.assertIsNone(changed(**fields))
        self.assertIsNone(raw_clean.lift_darks(object(), None, raw_develop.SRGB_TO_PROPHOTO))

    def test_the_white_level_follows_libraws_rule(self):
        def unit(peak):
            raw = Sensor()
            raw.raw_image_visible[10, 10] = BLACK + peak
            floor = raw_clean.lift_darks(raw, None, raw_develop.SRGB_TO_PROPHOTO)
            # one sensor unit of the channel with the largest multiplier (red here), through the output matrix
            return float(np.linalg.norm(np.array(floor.from_sites)[:, 0]))
        span = WHITE - BLACK
        self.assertAlmostEqual(unit(int(span * .9)) / unit(span), 1 / .9, places=3)      # between 75 % and white
        self.assertAlmostEqual(unit(int(span * .5)) / unit(span), 1., places=6)          # below 75 %: the white level

    def test_given_white_balance_gains_replace_the_cameras(self):
        first = raw_clean.lift_darks(Sensor(), None, raw_develop.SRGB_TO_PROPHOTO)
        second = raw_clean.lift_darks(Sensor(), [1., 1., 1., 1.], raw_develop.SRGB_TO_PROPHOTO)
        self.assertFalse(np.allclose(first.from_sites, second.from_sites))


def frame(shape, colour, noise, seed=3):
    """A flat 16-bit frame of one colour with independent noise in each channel."""
    values = np.random.default_rng(seed).normal(colour, noise, (*shape, 3))
    return np.clip(np.rint(values), 0, 65535).astype(np.uint16)


class ColourNoise(unittest.TestCase):
    def test_luminance_is_the_same_before_and_after(self):
        for shape in ((300, 420), (257, 391), (640, 1001)):
            with self.subTest(shape=shape):
                image = frame(shape, (20000, 18000, 12000), 700)
                before = luminance(image)
                raw_clean.finish(image, None, luma=LUMA)
                self.assertEqual(image.shape, (*shape, 3))
                self.assertLess(float(np.abs(luminance(image) - before).max()), 1.01)       # rounding of 3 channels

    def test_colour_noise_on_a_flat_field_is_removed_and_its_colour_kept(self):
        image = frame((400, 520), (20000, 18000, 12000), 700)
        before, mean = chroma_spread(image), image.reshape(-1, 3).mean(0)
        raw_clean.finish(image, None, luma=LUMA)
        self.assertLess(chroma_spread(image), before / 4)
        np.testing.assert_allclose(image.reshape(-1, 3).mean(0), mean, rtol=.004)

    def test_a_colour_edge_well_above_the_noise_keeps_its_height_and_place(self):
        image = frame((320, 400), (20000, 18000, 12000), 250)
        image[:, 200:] = frame((320, 200), (12000, 18000, 21000), 250, seed=4)
        clean = image.astype(np.float64)
        step = (clean[:, 210:, 0] - clean[:, 210:, 2]).mean() - (clean[:, :190, 0] - clean[:, :190, 2]).mean()
        raw_clean.finish(image, None, luma=LUMA)
        after = image.astype(np.float64)
        profile = (after[..., 0] - after[..., 2]).mean(0)
        self.assertAlmostEqual((profile[210:].mean() - profile[:190].mean()) / step, 1., delta=.01)
        # the step is still between the same two columns
        self.assertAlmostEqual((profile[200] - profile[199]) / step, 1., delta=.06)

    def test_the_shading_of_a_coloured_surface_is_not_taken_for_colour_noise(self):
        """A saturated surface with light and shade: every channel follows the shading, so channel / luminance is
        constant. Smoothing channel - luminance instead would leave the colour following the brightness (the
        orange fabric of the owner's DSCF0002 came out mottled that way)."""
        rng = np.random.default_rng(5)
        shade = cv2.GaussianBlur(rng.normal(1., .25, (400, 520)).astype(np.float32), (0, 0), 3)
        shade = 1 + (shade - 1) / shade.std() * .12
        clean = shade[..., None] * np.array([24000., 14000., 4000.])
        image = np.clip(np.rint(clean + rng.normal(0, 150, clean.shape)), 0, 65535).astype(np.uint16)
        raw_clean.finish(image, None, luma=LUMA)
        after = image.astype(np.float64)
        ratio = after[..., 2] / luminance(image)
        truth = clean[..., 2] / (clean @ (LUMA / LUMA.sum()))
        self.assertLess(float(ratio[20:-20, 20:-20].std()), .004)       # blue / luminance stays flat (it is 0.25)
        self.assertAlmostEqual(float(ratio.mean()), float(truth.mean()), delta=.002)

    def test_amount_zero_changes_nothing_and_more_removes_more(self):
        image = frame((300, 420), (9000, 8000, 7000), 500)
        same = image.copy()
        raw_clean.finish(same, None, 0., luma=LUMA)
        np.testing.assert_array_equal(same, image)
        left = []
        for amount in (.05, .12, .25, 1.):
            work = image.copy()
            raw_clean.finish(work, None, amount, luma=LUMA)
            left.append(chroma_spread(work))
        self.assertTrue(chroma_spread(image) > left[0] > left[1] > left[2], left)
        self.assertLessEqual(left[3], left[2] * 1.02)
        self.assertLess(left[2], chroma_spread(image) / 3)

    def test_a_small_frame_is_left_alone(self):
        image = frame((48, 200), (9000, 8000, 7000), 500)
        same = image.copy()
        raw_clean.finish(same, None, luma=LUMA)
        np.testing.assert_array_equal(same, image)

    def test_the_same_pixels_whatever_the_number_of_workers(self):
        image = frame((2050, 2101), (9000, 8000, 7000), 500)
        image[700:1300, 400:1500] //= 6
        several = image.copy()
        raw_clean.finish(several, None, luma=LUMA)
        with mock.patch.object(raw_clean.os, 'cpu_count', return_value=1):
            single = image.copy()
            raw_clean.finish(single, None, luma=LUMA)
        np.testing.assert_array_equal(several, single)
        again = image.copy()
        raw_clean.finish(again, None, luma=LUMA)
        np.testing.assert_array_equal(several, again)

    def test_a_frame_with_no_flat_area_to_measure_is_left_as_it_is(self):
        image = np.zeros((300, 420, 3), np.uint16)       # no samples spread over brightness: nothing to fit
        same = image.copy()
        raw_clean.finish(same, None, luma=LUMA)
        np.testing.assert_array_equal(same, image)


class LuminanceNoise(unittest.TestCase):
    """Off unless asked for (Lightroom's default too); then grain goes and edges stay."""

    def test_it_is_off_by_default_and_then_removes_grain_from_a_flat_field(self):
        image = frame((400, 520), (20000, 18000, 12000), 700)
        before = float(luminance(image).std())
        left = []
        for amount in (0., .25, .5, 1.):
            work = image.copy()
            raw_clean.finish(work, None, luma=LUMA, luminance=amount)
            left.append(float(luminance(work).std()))
            np.testing.assert_allclose(work.reshape(-1, 3).mean(0), image.reshape(-1, 3).mean(0), rtol=.004)
        self.assertAlmostEqual(left[0], before, delta=before * .002)
        self.assertTrue(left[0] > left[1] > left[2] > left[3], left)
        self.assertLess(left[1], before * .75)
        self.assertLess(left[3], before * .25)

    def test_without_colour_noise_reduction_it_still_works(self):
        image = frame((300, 420), (20000, 18000, 12000), 700)
        work = image.copy()
        raw_clean.finish(work, None, 0., luma=LUMA, luminance=1.)
        self.assertLess(float(luminance(work).std()), float(luminance(image).std()) * .3)

    def test_a_luminance_edge_well_above_the_noise_keeps_its_height_and_place(self):
        image = frame((320, 400), (6000, 6000, 6000), 150)
        image[:, 200:] = frame((320, 200), (16000, 16000, 16000), 150, seed=4)
        raw_clean.finish(image, None, luma=LUMA, luminance=1.)
        profile = luminance(image).mean(0)
        self.assertAlmostEqual(profile[210:].mean() - profile[:190].mean(), 10000., delta=60)
        self.assertAlmostEqual(profile[200] - profile[199], 10000., delta=400)
        self.assertLess(float(luminance(image)[:, :190].std()), 60)        # and the grain beside it is gone

    def test_the_colour_of_a_pixel_follows_its_cleaned_luminance(self):
        image = frame((300, 420), (24000, 14000, 4000), 300)
        raw_clean.finish(image, None, luma=LUMA, luminance=1.)
        ratio = image[..., 2].astype(np.float64) / luminance(image)
        self.assertLess(float(ratio[20:-20, 20:-20].std()), .004)             # blue / luminance: one colour


class LowerRun(unittest.TestCase):
    """The noise curve follows the quiet brightness ranges, not the textured ones."""

    def test_texture_in_most_ranges_does_not_raise_the_curve(self):
        x = np.linspace(100, 30000, 16)
        noise = 400. + .5 * x
        textured = noise.copy()
        textured[5:] *= np.array([1, 6, 9, 1, 12, 7, 1, 8, 15, 6, 1])       # only four of the bright ranges are quiet
        floor, slope = raw_clean._fit(np.array([x, textured]))
        self.assertAlmostEqual(slope, .5, delta=.1)
        self.assertAlmostEqual(floor, 400., delta=120)

    def test_a_coarser_scale_takes_the_ratio_of_its_quiet_ranges(self):
        x = np.linspace(100, 30000, 16)
        curve = (400., .5)
        coarse = .3 * (curve[0] + curve[1] * x)
        coarse[6:] *= 20                                                       # real colour structure at this scale
        floor, slope = raw_clean._scaled(np.array([x, coarse]), curve)
        self.assertAlmostEqual(floor / curve[0], .3, delta=.02)
        self.assertAlmostEqual(slope / curve[1], .3, delta=.02)
        self.assertIsNone(raw_clean._scaled(None, curve))
        self.assertIsNone(raw_clean._scaled(np.array([x, coarse]), None))


class Options(unittest.TestCase):
    def test_the_amount_is_a_raw_option_with_a_default(self):
        self.assertEqual((LEGACY.colour_noise, LEGACY.luma_noise, LEGACY.hot_pixels),
                         (raw_clean.DEFAULT_AMOUNT, 0., raw_clean.DEFAULT_AMOUNT))
        options = RawOptions('legacy', 'auto', .8, 0., 0., 0, .6, .3, .9)
        self.assertEqual((options.colour_noise, options.luma_noise, options.hot_pixels), (.6, .3, .9))
        for bad in (-.1, 1.5, float('nan')):
            for name in ('colour_noise', 'luma_noise', 'hot_pixels'):
                with self.assertRaises(ValueError):
                    RawOptions(**{name: bad})

    def test_saved_edits_keep_the_amount_and_older_ones_get_the_default(self):
        from dataclasses import replace
        from tone_relay import edit_state
        import json
        import zlib
        state = edit_state.EditSettings()
        self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).raw, LEGACY)
        changed = replace(state.raw, colour_noise=.7, luma_noise=.4, hot_pixels=.6)
        stored = edit_state.encode_state(replace(state, raw=changed))
        self.assertEqual(edit_state.decode_state(stored).raw, replace(LEGACY, colour_noise=.7, luma_noise=.4, hot_pixels=.6))
        data = json.loads(zlib.decompress(stored))
        for name in ('colour_noise', 'luma_noise', 'hot_pixels'):       # saved before they existed
            del data['settings']['raw'][name]
        older = zlib.compress(json.dumps(data).encode())
        self.assertEqual(edit_state.decode_state(older).raw, LEGACY)

    def test_the_digest_of_stored_colour_matches_does_not_change_at_the_default(self):
        """A different digest switches a stored same-scene match off ('decode-changed')."""
        from dataclasses import asdict, replace
        from hashlib import sha256
        import json
        from tone_relay import same_scene
        from tone_relay.film_negative import Negative
        former = asdict(LEGACY)
        for name in ('colour_noise', 'luma_noise', 'hot_pixels', 'sharpen', 'look', 'false_colour', 'lens_correction',
                     'ai_denoise', 'distortion', 'adaptive', 'lens_known', 'lens_profile', 'lens_numbers', 'lens_settled', 'vignetting',
                     'vignetting_midpoint', 'camera_colours'):
            del former[name]
        text = json.dumps({'raw': former, 'negative': asdict(Negative())}, sort_keys=True, default=str)
        # The records made before the looks existed were fitted to the former look: with it their digest holds;
        # with the standard look of 2.5 (other tones and colour) the match says it needs a new analysis. The same
        # for the lens correction, which those records were made without.
        before = replace(LEGACY, look='camera', lens_correction='off')
        self.assertEqual(same_scene.decode_digest(before, Negative()), sha256(text.encode()).hexdigest())
        self.assertNotEqual(same_scene.decode_digest(LEGACY, Negative()), same_scene.decode_digest(before, Negative()))
        for changed in (replace(before, colour_noise=.5), replace(before, luma_noise=.5), replace(before, hot_pixels=.5),
                        replace(before, sharpen=.9), replace(before, false_colour=.9),
                        replace(before, ai_denoise=.5)):
            self.assertNotEqual(same_scene.decode_digest(changed, Negative()),
                                same_scene.decode_digest(before, Negative()))

    def test_the_develop_passes_the_amount_and_can_be_switched_off(self):
        calls = []
        raw = mock.MagicMock()
        raw.postprocess.return_value = np.full((80, 96, 3), 9000, np.uint16)
        with mock.patch.object(raw_develop, '_embedded_preview', return_value=None), \
                mock.patch.object(raw_develop, 'deterministic'), \
                mock.patch.object(raw_develop, 'demosaic_options', return_value={}), \
                mock.patch.object(raw_clean, 'repair_outliers',
                                  side_effect=lambda r, strength: calls.append(('outliers', strength)) or 0), \
                mock.patch.object(raw_clean, 'lift_darks', side_effect=lambda *a: calls.append('darks')), \
                mock.patch.object(raw_clean, 'finish', side_effect=lambda image, floor, amount, **k: calls.append(
                    ('finish', amount, k.get('coarse'), k.get('luminance')))):
            raw_develop.develop_camera_raw(raw, True, colour_noise=.4, luma_noise=.6, hot_pixels=.8)
            self.assertEqual(calls, [('outliers', .8), 'darks', ('finish', .4, 3, .6)])
            self.assertNotIn('user_black', raw.postprocess.call_args.kwargs)
            calls.clear()
            raw_develop.develop_camera_raw(raw, False)
            self.assertEqual(calls, [('outliers', raw_clean.DEFAULT_AMOUNT), 'darks',
                                     ('finish', raw_clean.DEFAULT_AMOUNT, 4, 0.)])
            calls.clear()
            with mock.patch.dict(os.environ, {'TONERELAY_RAW_CLEAN': '0'}):
                raw_develop.develop_camera_raw(raw, False)
            self.assertEqual(calls, [])


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class WithLibRaw(unittest.TestCase):
    """The arithmetic against LibRaw itself. The public sample has no site below black, so for these checks its
    mosaic is replaced in memory by five flat bands with the same noise (the file is not touched): two at the
    black level, then 60, 400 and 3000 sensor units above it. A file is opened anew for every develop: a second
    half-size develop of the same RawPy object gives other green values (LibRaw, with any build)."""
    path = QA / 'X-T5.RAF'
    LEVELS = (0, 0, 60, 400, 3000)

    def develop(self, lift, amount=0.):
        with imaging.open_raw(self.path) as raw:
            raw.unpack()
            mosaic = raw.raw_image_visible
            base = int(raw.black_level_per_channel[0])
            rng = np.random.default_rng(7)
            band = mosaic.shape[0] // len(self.LEVELS)
            for index, level in enumerate(self.LEVELS):
                rows = slice(index * band, mosaic.shape[0] if index == len(self.LEVELS) - 1 else (index + 1) * band)
                shape = mosaic[rows].shape
                mosaic[rows] = np.clip(np.rint(rng.normal(base + level, 7., shape)), 0, 65535)
            floor = raw_clean.lift_darks(raw, None, raw_develop.SRGB_TO_PROPHOTO) if lift else None
            with L.deterministic(raw, half_size=True):
                image = np.array(raw.postprocess(no_auto_bright=True, use_camera_wb=True, output_bps=16, half_size=True,
                                                 highlight_mode=rawpy.HighlightMode.Blend, gamma=(1., 1.), user_flip=0,
                                                 output_color=rawpy.ColorSpace.ProPhoto))
        if lift:
            self.assertIsNotNone(floor)
            self.assertLess(floor.top, 3000)
            raw_clean.finish(image, floor, amount, luma=LUMA, coarse=3)
        return image

    def band(self, image, index):
        """The inside of one band of the half-size frame, clear of its edges and of the frame's."""
        height = image.shape[0] * 2 // len(self.LEVELS) // 2
        return image[index * height + 12:(index + 1) * height - 12, 12:-12].astype(np.float64)

    def test_a_file_without_values_below_black_is_developed_as_before(self):
        with imaging.open_raw(self.path) as raw:
            raw.unpack()
            before = raw.raw_image_visible.copy()
            self.assertIsNone(raw_clean.lift_darks(raw, None, raw_develop.SRGB_TO_PROPHOTO))
            np.testing.assert_array_equal(raw.raw_image_visible, before)

    def test_above_the_raised_range_the_frame_is_the_one_libraw_gave_before(self):
        plain, lifted = self.develop(False), self.develop(True)
        difference = np.abs(self.band(lifted, 4) - self.band(plain, 4))
        self.assertGreater(difference.size, 3_000_000)
        self.assertLessEqual(float(difference.max()), 1.)
        self.assertLess(float(difference.mean()), .05)

    def test_inside_the_raised_range_the_frame_comes_back_to_the_same_values(self):
        """400 units above black lies on the run-out of the raise: LibRaw clips nothing there with or without it,
        so the two develops must agree to rounding (a wrong matrix, multiplier or white level would not)."""
        plain, lifted = self.develop(False), self.develop(True)
        difference = self.band(lifted, 3) - self.band(plain, 3)
        self.assertLess(float(np.abs(difference.reshape(-1, 3).mean(0)).max()), .5)
        self.assertLessEqual(float(np.percentile(np.abs(difference), 99.9)), 4.)
        self.assertLess(float(np.abs(self.band(plain, 3)).mean()), 4000)        # dark: the check is a strict one

    def test_the_cut_at_black_no_longer_tints_the_dark_part(self):
        """The first two bands' true signal is zero in every channel. LibRaw alone leaves red and blue well above
        green (their noise is cut at black like green's but amplified more); kept below black and cleaned of
        colour noise, the three agree."""
        plain = self.band(self.develop(False), 0).reshape(-1, 3).mean(0)
        clean = self.band(self.develop(True, raw_clean.DEFAULT_AMOUNT), 0).reshape(-1, 3).mean(0)
        self.assertGreater(plain[0] / plain[1], 1.25)
        self.assertGreater(plain.max() / plain.min(), 1.4)
        self.assertLess(clean.max() / clean.min(), 1.1)
        self.assertLess(clean.mean(), plain.mean())

    def test_the_whole_develop_keeps_luminance_and_loses_colour_noise(self):
        from tone_relay.imaging import load_photo
        # the noise steps, as this test was written for: the false-colour step has its own (test_false_colour25)
        cleaned = load_photo(self.path, 1560, keep_wide=True, raw_options=RawOptions(false_colour=0.)).wide
        with mock.patch.dict(os.environ, {'TONERELAY_RAW_CLEAN': '0'}):
            plain = load_photo(self.path, 1560, keep_wide=True).wide
        off = load_photo(self.path, 1560, keep_wide=True, raw_options=RawOptions(colour_noise=0., false_colour=0.)).wide
        np.testing.assert_array_equal(off, plain)                     # nothing below black here, no hot site: 2.5.0-dev.1
        self.assertEqual(cleaned.shape, plain.shape)

        def linear(image):
            return cv2.transform(np.power(image.astype(np.float32) / 65535, 2.2), np.array([[.2126729, .7151522, .072175]], np.float32))

        self.assertLess(float(np.abs(linear(cleaned) - linear(plain)).mean()), 2.e-4)
        lab = [cv2.cvtColor((image >> 8).astype(np.float32) / 255, cv2.COLOR_RGB2LAB) for image in (plain, cleaned)]
        fine = [float(np.hypot(*(np.median(np.abs(q[..., c] - cv2.GaussianBlur(q[..., c], (0, 0), 1.5))) for c in (1, 2))))
                for q in lab]
        self.assertLess(fine[1], fine[0] * .6)


if __name__ == '__main__':
    unittest.main()
