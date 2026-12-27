"""3.0.1 (2026-12-27): white dots in an even sky, Legacy with the look 'standard'.

The curve of that look is fitted a second time to the frame's pixels (`_refit`). Under an even area the spread of the
pixels is noise, and the second fit could put a step there: the noise of the sky was multiplied by up to 40. `_calm_steps`
takes the curve back to the first fit there, and only there. Owner, 2026-12-27: a correction aimed at the photos that
have the problem, everything else stays as it is.

Everything here is made by the test itself. The real files are in docs/studio/NEW-CAMERAS-3.0.1.md.
"""
import os
import unittest
from unittest import mock

import cv2
import numpy as np

from test_raw_look25 import develop, grey_frame, textured_scene, to_linear, camera_preview
from tone_relay import raw_develop
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.raw_engine import SCENE_LOOKS

SKY = slice(40, 480)            # rows of the scenes below that are sky, away from its edges


def sky_scene(noise, seed=3, height=832, width=1248, cloud=0.):
    """(scene luminance, the same with a sensor's noise): a sky that gets a quarter lighter toward the horizon, over
    dark ground that is all texture. `cloud`: a soft layer in the middle of the sky, this much lighter."""
    rng = np.random.default_rng(seed)
    horizon = int(height * .62)
    clean = np.empty((height, width))
    clean[:horizon] = np.linspace(.085, .104, horizon)[:, None]
    if cloud:
        rows = np.arange(horizon)[:, None]
        clean[:horizon] *= 1 + cloud * np.exp(-((rows - horizon * .5) / (height * .02)) ** 2)
    ground = cv2.GaussianBlur(rng.normal(size=(height - horizon, width)), (0, 0), 6)
    clean[horizon:] = .02 * np.exp(.7 * ground / ground.std())
    return clean, np.clip(clean * (1 + noise * rng.normal(size=clean.shape)), 0, 1)


def camera_shows(clean, steep):
    """The camera's JPEG of the scene, 416 wide: a plain curve, or one that is steeper in the middle of the sky."""
    height, width = clean.shape
    small = cv2.resize(clean, (416, round(416 * height / width)), interpolation=cv2.INTER_AREA)
    knots = ([0, .02, .085, .099, .101, .104, 1], [0, .05, .42, .46, .54, .55, 1]) if steep else (
        [0, .02, .085, .104, 1], [0, .05, .42, .50, 1])
    rgb = np.repeat(np.interp(small, *knots)[..., None], 3, 2)
    return np.rint(linear_to_srgb(np.clip(rgb, 0, 1).astype(np.float32)) * 255).astype(np.uint8)


def slopes(x, y):
    """d log y / d log x between the fitted knots of a curve `_tone_curve` gave (the shoulder's 64 points left out)."""
    inner = slice(1, len(x) - 64)
    return np.diff(np.log(y[inner])) / np.diff(np.log(x[inner]))


def grain(image, clean):
    """The noise of the developed sky: L* of every pixel less the mean of its row, as (spread, highest in a thousand)."""
    light = raw_develop._lightness(to_linear(image[SKY])[..., 1])
    light -= light.mean(1, keepdims=True)
    return float(light.std()), float(np.quantile(light, .999))


def switched_off():
    return mock.patch.dict(os.environ, {'TONERELAY_TONE_STEPS': '0'})


class EvenSky(unittest.TestCase):
    """The whole way: a frame with an even noisy sky, and the camera's JPEG of it."""

    @classmethod
    def setUpClass(cls):
        cls.cases = []
        for steep, noise in ((True, .01), (True, .02), (False, .01), (False, .02)):
            clean, noisy = sky_scene(noise)
            cls.cases.append((steep, clean, grey_frame(noisy), camera_shows(clean, steep)))

    def test_the_curve_has_no_step_in_the_sky(self):
        for steep, _clean, frame, preview in self.cases:
            with self.subTest(steep=steep):
                with switched_off():
                    before = slopes(*raw_develop._tone_curve(frame, preview, None, 'standard')).max()
                x, y = raw_develop._tone_curve(frame, preview, None, 'standard')
                self.assertGreater(before, 4.)                                  # the defect: 4.2 to 9
                self.assertLessEqual(slopes(x, y).max(), raw_develop.STEP_SLOPE[0] + 1.e-9)
                self.assertEqual((x[0], y[0], x[-1]), (0., 0., 1.))
                self.assertTrue(np.all(np.diff(x) > 0) and np.all(np.diff(y) >= 0))

    def test_the_sky_has_no_more_grain_than_in_the_camera_look(self):
        for steep, clean, frame, preview in self.cases:
            with self.subTest(steep=steep):
                camera, now = (grain(develop(frame, preview, look=look), clean) for look in ('camera', 'standard'))
                with switched_off():
                    before = grain(develop(frame, preview, look='standard'), clean)
                self.assertLess(now[0], camera[0] * 1.1)
                self.assertLess(now[1], camera[1] * 1.1)
                self.assertGreater(before[1], now[1] * (1.5 if steep else 1.05))

    def test_the_frame_follows_the_cameras_picture_no_worse_than_before(self):
        at = np.linspace(.02, .98, 49)
        for steep, _clean, frame, preview in self.cases:
            wanted = np.quantile(srgb_to_linear(preview[..., 1].astype(np.float64) / 255), at)

            def error():
                x, y = raw_develop._tone_curve(frame, preview, None, 'standard')
                toned = np.interp(frame[..., 1] / 65535., x, y).astype(np.float32)
                cells = cv2.resize(toned, preview.shape[1::-1], interpolation=cv2.INTER_AREA)
                return np.abs(raw_develop._lightness(np.quantile(cells, at)) - raw_develop._lightness(wanted))

            with self.subTest(steep=steep):
                now = error()
                with switched_off():
                    before = error()
                self.assertLess(float(now.mean()), float(before.mean()) + .15)
                self.assertLess(float(now.max()), 2.5)

    def test_a_cloud_layer_stays(self):
        """Its contrast against the sky is the camera look's: the dots do not go by making the sky flat."""
        clean, noisy = sky_scene(.02, cloud=.03)
        frame, preview = grey_frame(noisy), camera_shows(clean, True)
        horizon = int(len(clean) * .62)

        def contrast(look):
            light = raw_develop._lightness(to_linear(develop(frame, preview, look=look))[..., 1].mean(1))
            middle = horizon // 2
            return light[middle - 4:middle + 4].mean() - (light[middle - 60:middle - 50].mean()
                                                          + light[middle + 50:middle + 60].mean()) / 2

        with switched_off():
            self.assertGreater(slopes(*raw_develop._tone_curve(frame, preview, None, 'standard')).max(), 4.)
        self.assertGreater(contrast('camera'), .5)
        self.assertGreater(contrast('standard'), contrast('camera') * .9)

    def test_preview_and_export_agree(self):
        """The export has twice the pixels a side and twice the noise. Each fits a curve of its own."""
        for steep in (True, False):
            clean, noisy = sky_scene(.02, height=1664, width=2496)
            preview = camera_shows(clean, steep)
            half = cv2.resize(noisy, (1248, 832), interpolation=cv2.INTER_AREA)
            tones = np.linspace(.086, .103, 200)

            def shown(light):
                return raw_develop._lightness(np.interp(tones, *raw_develop._tone_curve(grey_frame(light), preview, None,
                                                                                         'standard')))

            with self.subTest(steep=steep):
                now = np.abs(shown(noisy) - shown(half)).max()
                with switched_off():
                    before = np.abs(shown(noisy) - shown(half)).max()
                self.assertLess(now, .8)
                self.assertLess(now, before)


class LeftAlone(unittest.TestCase):
    """What has no step under an even area keeps every pixel."""

    def setUp(self):
        self.x = np.array([0., .02, .05, .085, .095, .1, .3, 1.])
        self.y = np.array([0., .03, .15, .40, .46, .49, .8, 1.])                # 2.3 at the steepest

    def even(self, low=.08, high=.11):
        return np.linspace(low, high, 277, dtype=np.float32)[:, None].repeat(416, 1)

    def test_a_curve_without_a_step_is_handed_back(self):
        self.assertIs(raw_develop._calm_steps(self.x, self.y, self.y, self.even()), self.y)

    def test_a_step_without_an_even_area_is_handed_back(self):
        """Foliage, or a sky at other tones."""
        stepped = np.array([0., .03, .15, .40, .41, .60, .8, 1.])               # 7 between .095 and .1
        rough = np.random.default_rng(1).permuted(self.even().ravel()).reshape(277, 416)
        self.assertIsNot(raw_develop._calm_steps(self.x, self.y, stepped, self.even()), stepped)
        self.assertIs(raw_develop._calm_steps(self.x, self.y, stepped, rough), stepped)
        self.assertIs(raw_develop._calm_steps(self.x, self.y, stepped, self.even(.2, .25)), stepped)

    def test_a_step_in_foliage_keeps_the_whole_curve(self):
        """Texture from black to white, and a refit that put a step into it."""
        light = textured_scene()
        frame, preview = grey_frame(light), camera_preview(light)
        given = []

        def stepped(x, y, _crop, _reference):
            y = y.copy()
            y[8] = y[9] * (x[8] / x[9]) ** 6
            y[:9] = np.minimum(y[:9], y[8])
            given.append(y)
            return y

        with mock.patch.object(raw_develop, '_refit', side_effect=stepped):
            x, y = raw_develop._tone_curve(frame, preview, None, 'standard')
        self.assertAlmostEqual(slopes(x, y).max(), 6., places=6)
        self.assertTrue(np.array_equal(y[:len(given[0]) - 1], given[0][:-1]))

    def test_a_textured_photo_keeps_every_pixel(self):
        light = textured_scene()
        frame, preview = grey_frame(light), camera_preview(light)
        now = develop(frame, preview, look='standard')
        with switched_off():
            self.assertTrue(np.array_equal(now, develop(frame, preview, look='standard')))

    def test_the_other_looks_do_not_come_here(self):
        clean, noisy = sky_scene(.02)
        frame, preview = grey_frame(noisy), camera_shows(clean, True)
        with mock.patch.object(raw_develop, '_calm_steps', side_effect=AssertionError('look')):
            develop(frame, preview, look='camera')
            for look in SCENE_LOOKS:
                develop(frame, preview, look=look, exposure=1.)
            develop(frame, None, look='standard')                               # no JPEG in the file

    def test_it_can_be_turned_off(self):
        stepped = np.array([0., .03, .15, .40, .41, .60, .8, 1.])
        with switched_off():
            self.assertIs(raw_develop._calm_steps(self.x, self.y, stepped, self.even()), stepped)


class Gradual(unittest.TestCase):
    """The preview's curve may lie on one side of a limit and the export's on the other."""

    x = np.array([0., .02, .05, .085, .095, .1, .3, 1.])
    first = np.array([0., .03, .15, .40, .46, .49, .8, 1.])

    def curve(self, slope):
        """The first fit with the interval .095 to .1 this steep, by lowering its left end."""
        y = self.first.copy()
        y[4] = y[5] * (.095 / .1) ** slope
        return y

    def change(self, y, sample):
        return np.abs(raw_develop._lightness(raw_develop._calm_steps(self.x, self.first, y, sample))
                      - raw_develop._lightness(y)).max()

    def test_it_grows_from_zero_with_the_slope(self):
        sky = np.linspace(.08, .11, 277, dtype=np.float32)[:, None].repeat(416, 1)
        sweep = np.arange(1.5, 6, .02)
        change = np.array([self.change(self.curve(slope), sky) for slope in sweep])
        self.assertEqual(change[sweep <= 3.].max(), 0.)
        self.assertGreater(change[-1], 4.)
        self.assertTrue(np.all(np.diff(change) >= -1.e-9))
        self.assertLess(np.abs(np.diff(change)).max(), .12)                     # L* for .02 of slope: no jump

    def test_it_grows_from_zero_with_the_even_share(self):
        rough = np.random.default_rng(1).uniform(.02, .3, (277, 416)).astype(np.float32)
        change = []
        for rows in range(0, 13):                                               # 0 to 4 % of the frame
            sample = rough.copy()
            sample[:rows] = .0975
            change.append(self.change(self.curve(6.), sample))
        self.assertEqual(change[0], 0.)
        self.assertEqual(change[1], 0.)
        self.assertTrue(np.all(np.diff(change) >= -1.e-9))
        self.assertTrue(any(0 < value < change[-1] * .9 for value in change))
        self.assertGreater(change[-1], 4.)


if __name__ == '__main__':
    unittest.main()
