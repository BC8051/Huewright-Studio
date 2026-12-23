"""Studio 2.5 (2026-12-24): 背景平整 and 衣服平整 in the portrait page.

Owner: which of Retouch4me's functions (the backdrop, clothes) can go into the application. Made-up scenes with
known answers; the segmentation models are replaced by the masks of the scene.
"""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tone_relay import surfaces  # noqa: E402
from tone_relay.portrait_segments import PortraitSegments  # noqa: E402
from tone_relay.retouch import Analysis, Retouch, has_retouch, render_retouch  # noqa: E402

H, W = 900, 1200
Y, X = np.mgrid[:H, :W].astype(np.float32)
PERSON = (((X - 600) / 170) ** 2 + ((Y - 560) / 330) ** 2 < 1).astype(np.float32)


def soft(mask, sigma=3.):
    return cv2.GaussianBlur(mask.astype(np.float32), (0, 0), sigma)


def segments(clothes=None):
    zero = np.zeros((H, W), np.float32)
    clothes = zero if clothes is None else clothes
    return PortraitSegments(zero, zero, 1 - soft(PERSON), clothes, clothes=clothes)


def folds(count=7, width=16, height=.045, seed=4):
    rng, out = np.random.default_rng(seed), np.zeros((H, W), np.float32)
    for _ in range(count):
        centre, angle, reach = rng.uniform(0, 1, 2) * (W, H), rng.uniform(0, np.pi), rng.uniform(150, 420)
        step = np.linspace(-1, 1, 30)[:, None] * reach * np.array([np.cos(angle), np.sin(angle)])
        line = np.zeros((H, W), np.float32)
        cv2.polylines(line, [(centre + step).astype(np.int32)], False, 1., 3)
        line = soft(line, width)
        out += rng.choice([-1, 1]) * height * line / line.max()
    return out


def rgb(plane):
    return np.clip(plane[..., None] * np.array([1., .98, .95], np.float32), 0, 1)


class Backdrop(unittest.TestCase):
    def setUp(self):
        self.light = .62 - .14 * (((X - 500) / W) ** 2 + ((Y - 300) / H) ** 2)
        self.grain = np.random.default_rng(1).normal(0, .010, (H, W)).astype(np.float32)
        self.inside = PERSON > 0

    def photo(self, extra=0.):
        scene = self.light + self.grain + extra
        return rgb(np.where(self.inside, .3 + .1 * np.sin(X / 30), scene))

    def test_folds_go_grain_and_person_stay(self):
        photo = self.photo(folds())
        change = surfaces.even_backdrop(photo, segments(), soft(PERSON), 1.)
        away = cv2.erode((~self.inside).astype(np.uint8), np.ones((71, 71), np.uint8), borderValue=1) > 0

        def uneven(image):
            return float((soft(image[..., 0], 5) - self.light)[away].std())
        self.assertLess(uneven(photo + change), .35 * uneven(photo))
        np.testing.assert_array_equal(change[cv2.erode(PERSON.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0], 0)
        fine = lambda image: float((image[..., 0] - soft(image[..., 0], 1.5))[away].std())      # noqa: E731
        self.assertAlmostEqual(fine(photo + change), fine(photo), delta=.0003)

    def test_a_prop_keeps_its_place(self):
        prop = np.zeros((H, W), np.float32)
        prop[120:240, 900:1040] = -.3
        change = surfaces.even_backdrop(self.photo(prop), segments(), soft(PERSON), 1.)
        self.assertLess(np.abs(change[135:225, 915:1025]).max(), .01)

    def test_a_background_that_is_not_a_plain_surface_is_left_alone(self):
        rng = np.random.default_rng(2)
        street = cv2.resize(rng.uniform(.05, .9, (18, 24)).astype(np.float32), (W, H), interpolation=cv2.INTER_NEAREST)
        night = .02 + .12 * cv2.resize(rng.uniform(0, 1, (30, 40)).astype(np.float32) ** 3, (W, H))
        for scene in (street, night):
            photo = rgb(np.where(self.inside, .4, scene))
            np.testing.assert_array_equal(surfaces.even_backdrop(photo, segments(), soft(PERSON), 1.), 0)

    def test_without_a_background_or_an_amount_nothing_happens(self):
        photo = self.photo()
        self.assertFalse(surfaces.even_backdrop(photo, segments(), soft(PERSON), 0.).any())
        self.assertFalse(surfaces.even_backdrop(photo, None, None, 1.).any())
        self.assertFalse(surfaces.even_backdrop(photo, segments(), np.ones((H, W), np.float32), 1.).any())


class Clothes(unittest.TestCase):
    def setUp(self):
        self.mask = soft(PERSON)
        self.weave = (.014 * np.sin(X * 2 * np.pi / 3.1) * np.sin(Y * 2 * np.pi / 3.1)).astype(np.float32)
        self.creases = folds(9, 5, .05, 8) * PERSON
        self.face = np.zeros((1, 15), np.float32)
        self.face[0, :8] = 500 / W, 240 / H, 160 / W, 180 / H, 550 / W, 310 / H, 620 / W, 310 / H

    def change(self, photo, amount=1.):
        with patch.object(surfaces, '_dressed', lambda *a: self.mask):
            return surfaces.smooth_cloth(photo, segments(self.mask), self.mask, self.face, amount)

    def test_creases_soften_and_the_weave_stays(self):
        plain = .5 + .06 * np.sin(X / 260)
        photo = rgb(plain + self.weave + self.creases)
        change = self.change(photo)
        body = cv2.erode(PERSON.astype(np.uint8), np.ones((61, 61), np.uint8)) > 0
        where = body & (np.abs(self.creases) > .01)
        left = float((change[..., 0][where] * self.creases[where]).sum() / (self.creases[where] ** 2).sum()) + 1
        self.assertLess(left, .55)
        fine = lambda image: float((image[..., 0] - soft(image[..., 0], 1.2))[body].std())      # noqa: E731
        self.assertAlmostEqual(fine(photo + change) / fine(photo), 1., delta=.03)
        self.assertLess(np.abs(change[PERSON == 0]).max(), .012)

    def test_a_seam_keeps_most_of_its_depth(self):
        seam = -.2 * np.exp(-.5 * ((X - 600) / 2.) ** 2).astype(np.float32)
        change = self.change(rgb(.5 + self.weave + seam))
        self.assertLess(change[450:650, 600, 0].mean(), .2 * .3)

    def test_ribbons_and_dark_pleats_are_not_turned_grey(self):
        ribbon, y = np.zeros((H, W), bool), 560
        for x in range(500, 710, 30):
            ribbon |= ((X - x) / 9) ** 2 + ((Y - y) / 5) ** 2 < 1
        plain = np.where(ribbon, .05, .8).astype(np.float32)
        change = self.change(rgb(plain + self.weave))
        self.assertLess(np.abs(change[ribbon]).max(), .04)
        pleats = .04 + .08 * (np.sin(X * 2 * np.pi / 36) > 0)
        change = self.change(rgb(pleats.astype(np.float32)))[450:650, 540:660, 0]
        kept = (pleats[450:650, 540:660] + change).std() / pleats[450:650, 540:660].std()
        self.assertGreater(kept, .7)

    def test_half_the_amount_does_less(self):
        photo = rgb(.5 + self.weave + self.creases)
        self.assertLess(np.abs(self.change(photo, .4)).sum(), .75 * np.abs(self.change(photo)).sum())

    def test_a_slider_step_does_not_compute_it_again_but_another_photo_does(self):
        photo, found, calls = rgb(.5 + self.weave + self.creases), segments(self.mask), []
        real = surfaces.skin.correction
        with patch.object(surfaces, '_dressed', lambda *a: self.mask), \
                patch.object(surfaces.skin, 'correction', lambda *a: calls.append(1) or real(*a)):
            full, half = (surfaces.smooth_cloth(photo, found, self.mask, self.face, amount) for amount in (1., .5))
            np.testing.assert_allclose(half, full * .5, atol=1e-6)
            self.assertEqual(len(calls), 1)
            surfaces.smooth_cloth(photo * .9, found, self.mask, self.face, 1.)
            self.assertEqual(len(calls), 2)

    def test_the_person_is_looked_at_again_once(self):
        calls = []

        def model(part):
            calls.append(part.shape)
            seen = np.zeros((256, 256, 6), np.float32)
            seen[..., 4], seen[..., 5] = .5, .4          # an apron the model takes for an accessory
            return seen
        photo, found = rgb(np.full((H, W), .5, np.float32)), segments()
        with patch.object(surfaces, 'segment_rgb', model):
            first = surfaces.cloth_mask(photo, found, self.mask)
            count = len(calls)
            surfaces.cloth_mask(photo, found, self.mask)
        self.assertGreaterEqual(count, 2)                       # down the body
        self.assertEqual(len(calls), count)                     # and kept
        self.assertGreater(first[560, 600], .95)
        self.assertEqual(first[20, 20], 0)


class Pipeline(unittest.TestCase):
    def test_the_two_settings_reach_the_photo(self):
        self.assertEqual((Retouch().backdrop_even, Retouch().cloth_even), (0., 0.))
        self.assertTrue(has_retouch(Retouch(backdrop_even=.5), ()))
        photo = rgb(np.where(PERSON > 0, .4 + folds(9, 5, .05, 8), .6 + folds()))
        image = np.clip(photo * 65535 + .5, 0, 65535).astype(np.uint16)
        analysis = Analysis(np.empty((0, 15), np.float32), soft(PERSON), segments(soft(PERSON)))
        with patch.object(surfaces, '_dressed', lambda *a: soft(PERSON)):
            both = render_retouch(image, Retouch(backdrop_even=1., cloth_even=1.), analysis=analysis)
            back = render_retouch(image, Retouch(backdrop_even=1.), analysis=analysis)
        moved = lambda a, area: np.abs(a.astype(int) - image)[area].max()                     # noqa: E731
        core = cv2.erode(PERSON.astype(np.uint8), np.ones((41, 41), np.uint8)) > 0
        self.assertGreater(moved(both, core), 500)
        self.assertLessEqual(moved(back, core), 1)
        self.assertGreater(moved(back, PERSON == 0), 500)


if __name__ == '__main__':
    unittest.main()
