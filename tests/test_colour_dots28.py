"""Studio 2.8 (2026-12-24): single coloured pixels that the default colour-noise step let through.

Owner report on X-T5 night photos (ISO 1250): dark areas sprinkled with single red, blue and green pixels that
Lightroom's rendering of the same file does not show. The noise of a frame has more large values than its measured
spread allows for, so at the finest scale a few of every hundred pixels of such an area passed the threshold and
were kept whole. `tone_relay/raw_clean.py` now asks more (`LONE` times the height) of a colour difference one or
two pixels across that has nothing of its kind beside it; lines, edges and patches pass as before.

Everything here runs on synthetic frames: flat fields with independent noise in each channel, with colour planted
on them that leaves the luminance alone.
"""
import unittest
from unittest import mock

import numpy as np

from tone_relay import raw_clean, raw_develop

LUMA = raw_develop.PROPHOTO_LUMINANCE
WEIGHTS = LUMA / LUMA.sum()
COLOUR = np.array((9000., 8000., 7000.))
NOISE = 300.
SHAPE = 600, 800
# red up and green down by what keeps the luminance: a change of colour only
RED = np.array([1., -WEIGHTS[0] / WEIGHTS[1], 0.])


def field(seed=3):
    return np.random.default_rng(seed).normal(COLOUR, NOISE, (*SHAPE, 3))


def to16(values):
    return np.clip(np.rint(values), 0, 65535).astype(np.uint16)


def places(kind):
    """Where the colour is planted: single pixels, pairs, 2 x 2 and 3 x 3 patches on a grid, upright lines one
    pixel wide, or diagonal ones."""
    mask = np.zeros(SHAPE, bool)
    if kind == 'pixels':
        mask[40:-40:23, 40:-40:29] = True
    elif kind == 'pairs':
        mask[40:-40:23, 40:-40:29] = mask[40:-40:23, 41:-39:29] = True
    elif kind in ('2 x 2', '3 x 3'):
        for down in range(int(kind[0])):
            for along in range(int(kind[0])):
                mask[41 + down:-40:23, 41 + along:-40:29] = True
    elif kind == 'lines':
        mask[40:-40, 41:-40:37] = True
    elif kind == 'diagonals':
        rows = np.arange(40, SHAPE[0] - 40)
        for start in (40, 200):
            mask[rows, start + rows % 500] = True
    else:
        raise ValueError(kind)
    return mask


def left(kind, heights, amount=raw_clean.DEFAULT_AMOUNT, coarse=4):
    """The share of colour planted `heights` noise deviations high that is still there after the noise step: the
    difference between the cleaned frame with it and the cleaned frame without, at the planted pixels."""
    mask = places(kind)
    plain = to16(field())
    raw_clean.finish(plain, None, amount, luma=LUMA, coarse=coarse)
    shares = []
    for height in heights:
        values = field()
        values[mask] += RED * height * NOISE
        image = to16(values)
        raw_clean.finish(image, None, amount, luma=LUMA, coarse=coarse)
        change = image.astype(np.float64) - plain
        shares.append(float(change[mask][:, 0].mean() / (height * NOISE)))
    return shares


def tailed(share=.03, times=3., seed=3):
    """A flat field whose noise has more large values than its spread says: `share` of the pixels have `times`
    the deviation."""
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, NOISE, (*SHAPE, 3))
    noise[rng.random(SHAPE) < share] *= times
    return to16(COLOUR + noise)


def coloured(image, limit=3 * NOISE):
    """Pixels whose colour (red and blue against luminance) is more than `limit` from the field's."""
    values = image.astype(np.float64)
    light = values @ WEIGHTS
    flat = COLOUR @ WEIGHTS
    far = np.hypot(values[..., 0] - light - (COLOUR[0] - flat), values[..., 2] - light - (COLOUR[2] - flat))
    return int((far[8:-8, 8:-8] > limit).sum())


class LonePixels(unittest.TestCase):
    def test_single_coloured_pixels_and_pairs_go_at_heights_the_threshold_alone_let_through(self):
        for kind in ('pixels', 'pairs'):
            with self.subTest(kind=kind):
                shares = left(kind, (5, 7))
                self.assertLess(shares[0], .03, shares)
                self.assertLess(shares[1], .05, shares)

    def test_without_the_rule_the_same_pixels_stay(self):
        """`LONE` = 1 is the step as it was: seven deviations high is above `FULL` thresholds and was kept."""
        with mock.patch.object(raw_clean, 'LONE', 1.):
            for kind in ('pixels', 'pairs'):
                with self.subTest(kind=kind):
                    self.assertGreater(left(kind, (7,))[0], .7)

    def test_noise_with_more_large_values_than_its_spread_leaves_few_coloured_pixels(self):
        image = tailed()
        before = coloured(image)
        self.assertGreater(before, 20000)
        former = image.copy()
        with mock.patch.object(raw_clean, 'LONE', 1.):
            raw_clean.finish(former, None, luma=LUMA)
        raw_clean.finish(image, None, luma=LUMA)
        self.assertGreater(coloured(former), 1000)              # what the threshold alone left: a few per thousand
        self.assertLess(coloured(image), 30)
        self.assertLess(coloured(image, NOISE), coloured(former, NOISE) / 10)

    def test_the_half_size_frame_gets_the_same(self):
        self.assertLess(left('pixels', (7,), coarse=3)[0], .05)
        image = tailed()
        raw_clean.finish(image, None, luma=LUMA, coarse=3)
        self.assertLess(coloured(image), 30)

    def test_luminance_is_the_same_before_and_after(self):
        image = tailed()
        image[places('pixels')] = to16(COLOUR + RED * 7 * NOISE)
        before = image.astype(np.float64) @ WEIGHTS
        raw_clean.finish(image, None, luma=LUMA)
        self.assertLess(float(np.abs(image.astype(np.float64) @ WEIGHTS - before).max()), 1.01)

    def test_the_demand_follows_the_amount_and_zero_does_nothing(self):
        image = tailed()
        image[places('pixels')] = to16(COLOUR + RED * 7 * NOISE)
        same = image.copy()
        raw_clean.finish(same, None, 0., luma=LUMA)
        np.testing.assert_array_equal(same, image)
        low, default, high = left('pixels', (9,), .1)[0], left('pixels', (9,))[0], left('pixels', (16,), .5)[0]
        self.assertGreater(low, .9)             # a low amount asks little: the pixel is far above its threshold
        self.assertLess(default, .1)
        self.assertLess(high, .3)               # a raised amount also takes what the default keeps
        self.assertGreater(left('pixels', (16,))[0], .6)


class RealColourDetail(unittest.TestCase):
    """What the rule must not touch: colour detail that has company, and single points far above the noise."""

    def test_lines_and_patches_well_above_the_noise_keep_their_colour(self):
        for kind in ('lines', 'diagonals', '2 x 2', '3 x 3'):
            with self.subTest(kind=kind):
                heights = (14, 20) if kind != '3 x 3' else (20, 30)
                now = left(kind, heights)
                with mock.patch.object(raw_clean, 'LONE', 1.):
                    former = left(kind, heights)
                for share, was in zip(now, former):
                    self.assertGreater(share, .94)
                    self.assertAlmostEqual(share, was, delta=.03)

    def test_a_single_point_of_colour_far_above_the_noise_stays(self):
        """A small coloured light is not noise: at `LONE` x `FULL` thresholds and above nothing is taken."""
        shares = left('pixels', (30, 45))
        self.assertGreater(shares[0], .97)
        self.assertGreater(shares[1], .99)

    def test_fainter_detail_keeps_most_of_what_it_kept(self):
        """Between one and `FULL` thresholds a line one pixel wide and a patch of two pixels lose some more than
        they did (at the 2-px scale most of the ring around them is empty): the price, measured here so that it
        does not grow unnoticed."""
        for kind, height, least, loss in (('lines', 10, .8, .05), ('diagonals', 10, .9, .05), ('2 x 2', 10, .75, .1),
                                          ('lines', 7, .25, .22), ('diagonals', 7, .6, .12), ('3 x 3', 10, .7, .05)):
            with self.subTest(kind=kind, height=height):
                now = left(kind, (height,))[0]
                with mock.patch.object(raw_clean, 'LONE', 1.):
                    former = left(kind, (height,))[0]
                self.assertGreater(now, least)
                self.assertGreater(now, former - loss)

    def edge(self, column, height):
        """(height, sharpness) of a colour edge before `column` after the noise step, as shares of what was
        planted: the difference of the two sides, and the step between the two columns next to it."""
        values = field()
        values[:, column:] += RED * height * NOISE
        image = to16(values)
        raw_clean.finish(image, None, luma=LUMA)
        profile = (image[..., 0].astype(np.float64) - image[..., 1]).mean(0)
        step = (RED[0] - RED[1]) * height * NOISE
        return ((profile[column + 10:].mean() - profile[:column - 10].mean()) / step,
                (profile[column] - profile[column - 1]) / step)

    def test_a_colour_edge_stays_as_sharp_as_it_was_wherever_it_falls(self):
        """An edge between two columns of one pair (an odd column here) has its detail at the 2-px scale one
        pixel to either side and none at its own place: without `REACH` it came out half as sharp."""
        for column in (400, 401):
            for height in (20, 30):
                with self.subTest(column=column, height=height):
                    now = self.edge(column, height)
                    with mock.patch.object(raw_clean, 'LONE', 1.):
                        former = self.edge(column, height)
                    self.assertAlmostEqual(now[0], 1., delta=.01)
                    self.assertAlmostEqual(now[1], former[1], delta=.01)
        self.assertAlmostEqual(self.edge(401, 30)[1], 1., delta=.02)
        with mock.patch.object(raw_clean, 'REACH', 0):
            self.assertLess(self.edge(401, 20)[1], .7)


class Constants(unittest.TestCase):
    def test_the_rule_asks_more_than_the_threshold_and_less_than_everything(self):
        self.assertGreater(raw_clean.LONE, 1.5)
        self.assertLessEqual(raw_clean.LONE, 4.)
        self.assertGreaterEqual(raw_clean.NEIGHBOURS, 4.)       # a straight line one pixel wide passes at 4

    def test_the_factors_for_the_finest_scale_run_from_the_full_demand_to_none(self):
        counted = np.array([[0., 1., (1 + raw_clean.FULL ** 2) / 2, raw_clean.FULL ** 2, 50.]], np.float32)
        rest = 1 / raw_clean.LONE ** 2
        with mock.patch.object(raw_clean, 'REACH', 0):
            factor = raw_clean._backing(counted)
        np.testing.assert_allclose(factor[0], [rest, rest, (1 + rest) / 2, 1., 1.], rtol=1e-5)
        self.assertIsNone(raw_clean._backing(None))

    def test_kept_detail_backs_the_pixels_next_to_it_and_no_further(self):
        counted = np.zeros((9, 9), np.float32)
        counted[4, 4] = 50.
        factor = raw_clean._backing(counted)
        self.assertEqual(raw_clean.REACH, 1)
        backed = np.zeros((9, 9), bool)
        backed[3:6, 4] = backed[4, 3:6] = True                  # along its row and its column, not across corners
        np.testing.assert_allclose(factor[backed], 1.)
        np.testing.assert_allclose(factor[~backed], 1 / raw_clean.LONE ** 2, rtol=1e-5)


if __name__ == '__main__':
    unittest.main()
