"""Studio 2.8 (2026-12-24): lateral chromatic aberration, measured on the frame and taken out in the lens step.

The table a RAF carries for it does not describe what the files show (docs/studio/LENS-CORRECTION-2.5.md), so
`lens_profile.find_fringes` measures on the developed frame how far the camera's red and blue lie from its green
along the radius, and `lens_profile.apply` reads those planes where the lens drew them. A frame that does not
support the measurement is not touched.

The frames here are made by the test: a textured scene in the camera's three channels, red and blue drawn larger
or smaller about the centre, taken to the frame's colours through a matrix.
"""
from dataclasses import replace
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest import mock

import cv2
import numpy as np

from tone_relay import lens_profile, raw_clean, raw_develop

SHAPE = 1600, 2400                                          # measured in 128-pixel windows
HALF = float(np.hypot(*SHAPE)) / 2
TO_CAMERA = np.array([[.9, .15, -.05], [.05, 1., -.05], [0., .1, .9]])      # the frame's colours to the camera's
KNOTS = tuple((i / 8) ** .5 for i in range(1, 10))
BARREL = (-1.2, -2.39, -3.6, -4.79, -5.96, -7.06, -8.11, -9.08, -10.06)
XT5 = np.array([[1.1809, -.5358, -.1141], [-.4248, 1.2164, .2343], [-.0514, .1097, .5848], [0, 0, 0]], np.float32)


def texture(seed=1, shape=SHAPE):
    """Detail at several scales, within -1..1."""
    rng = np.random.default_rng(seed)
    plane = sum(cv2.GaussianBlur(rng.normal(0, 1, shape).astype(np.float32), (0, 0), sigma) * sigma
                for sigma in (1.2, 3., 8.))
    return np.tanh((plane - plane.mean()) / plane.std() / 1.5)


def larger(plane, model):
    """The plane as a lens draws it that puts what belongs at radius r at r x (1 + a + b x rho^2)."""
    height, width = plane.shape
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    x, y = x - (width - 1) / 2, y - (height - 1) / 2
    factor = 1 + model[0] + model[1] * (x * x + y * y) / (np.hypot(width, height) / 2) ** 2
    return cv2.remap(plane, (x / factor + (width - 1) / 2).astype(np.float32),
                     (y / factor + (height - 1) / 2).astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)


def camera_planes(red=(0., 0.), blue=(0., 0.), where=None, seed=1, shape=SHAPE):
    """The camera's three planes of the scene; `where`: a mask outside which the scene is flat."""
    detail = texture(seed, shape)
    if where is not None:
        detail = detail * where
    planes = [9000 + 4000 * (larger(detail, red) if any(red) else detail), 12000 + 5000 * detail,
              7000 + 3000 * (larger(detail, blue) if any(blue) else detail)]
    return np.dstack(planes).astype(np.float32)


def frame(red=(0., 0.), blue=(0., 0.), noise=60., **scene):
    planes = camera_planes(red, blue, **scene)
    planes += np.random.default_rng(9).normal(0, noise, planes.shape).astype(np.float32)
    return in_frame_colours(planes)


def in_frame_colours(planes):
    colours = cv2.transform(planes, np.linalg.inv(TO_CAMERA).astype(np.float32))
    return np.clip(np.rint(colours), 0, 65535).astype(np.uint16)


def in_camera(image):
    return cv2.transform(image.astype(np.float32), TO_CAMERA.astype(np.float32))


def pixels(model, rho):
    """The displacement a model (a, b) stands for at this share of the half diagonal, in pixels."""
    return (model[0] * rho + model[1] * rho ** 3) * HALF


class Measuring(unittest.TestCase):
    def test_a_frame_without_aberration_is_left_alone(self):
        self.assertIsNone(lens_profile.find_fringes(frame(), TO_CAMERA))

    def test_what_was_planted_is_found(self):
        red, blue = (1.2e-3, 0.), (-8e-4, 0.)
        found = lens_profile.find_fringes(frame(red, blue), TO_CAMERA, half_size=True)
        self.assertIsNotNone(found)
        for rho in (.5, .8):
            self.assertAlmostEqual(pixels(found.red, rho), pixels(red, rho), delta=.25)       # 0.87 and 1.38 px
            self.assertAlmostEqual(pixels(found.blue, rho), pixels(blue, rho), delta=.25)
        np.testing.assert_allclose(found.to_camera, TO_CAMERA)

    def test_a_line_that_bends_is_followed(self):
        red = (9e-4, -5e-4)                     # 0.56 px half way out, 0.67 px at 0.8, less again in the corner
        found = lens_profile.find_fringes(frame(red), TO_CAMERA, half_size=True)
        self.assertIsNotNone(found)
        self.assertIsNone(found.blue)
        for rho in (.5, .8):
            self.assertAlmostEqual(pixels(found.red, rho), pixels(red, rho), delta=.2)

    def test_a_full_size_frame_gets_a_share_of_it(self):
        """The interpolation of a full-size frame makes the finest detail show more displacement than the rest
        (`FRINGE_SHARE`): less is taken out there than is read."""
        image = frame((1.2e-3, 0.))
        whole, part = (lens_profile.find_fringes(image, TO_CAMERA, half_size=half) for half in (True, False))
        self.assertEqual(lens_profile.FRINGE_SHARE, (.7, 1.))
        np.testing.assert_allclose(part.red, np.array(whole.red) * .7, rtol=1e-9)
        self.assertEqual(part, lens_profile.find_fringes(image, TO_CAMERA))

    def test_the_threads_do_not_change_what_is_found(self):
        image = frame((1.2e-3, 0.))
        self.assertEqual(lens_profile.find_fringes(image, TO_CAMERA, 1), lens_profile.find_fringes(image, TO_CAMERA, 3))

    def test_less_than_is_worth_a_resampling_is_left_alone(self):
        self.assertIsNone(lens_profile.find_fringes(frame((1e-4, 0.)), TO_CAMERA))             # 0.14 px in the corner

    def test_more_than_the_limit_is_not_touched(self):
        """A displacement beyond `FRINGE_LIMIT` is more likely a mistake of the measurement than a lens: the line is
        cut to the limit, measuring again finds most of it still there, and the plane stays."""
        self.assertIsNone(lens_profile.find_fringes(frame((4e-3, 0.)), TO_CAMERA))             # 5.8 px in the corner

    def test_texture_in_one_quarter_only_does_not_support_a_line(self):
        where = np.zeros(SHAPE, np.float32)
        where[:SHAPE[0] // 2, :SHAPE[1] // 2] = 1
        self.assertIsNone(lens_profile.find_fringes(frame((1.2e-3, 0.), where=where), TO_CAMERA))

    def test_a_plane_moved_sideways_is_not_taken_for_it(self):
        planes = camera_planes()
        planes[..., 0] = np.roll(planes[..., 0], 1, axis=1)
        planes += np.random.default_rng(9).normal(0, 60, planes.shape).astype(np.float32)
        self.assertIsNone(lens_profile.find_fringes(in_frame_colours(planes), TO_CAMERA))

    def test_noise_alone_gives_nothing(self):
        flat = np.random.default_rng(2).normal((9000, 12000, 7000), 300, (*SHAPE, 3))
        self.assertIsNone(lens_profile.find_fringes(np.clip(np.rint(flat), 0, 65535).astype(np.uint16), np.eye(3)))

    def test_a_small_frame_and_an_unknown_camera_give_nothing(self):
        small = frame((2.4e-3, 0.), shape=(800, 1200))
        self.assertIsNone(lens_profile.find_fringes(small, TO_CAMERA))
        self.assertIsNone(lens_profile.find_fringes(frame((1.2e-3, 0.), shape=(400, 2400)), TO_CAMERA))    # a strip
        self.assertIsNone(lens_profile.find_fringes(frame((1.2e-3, 0.)), None))


class Applying(unittest.TestCase):
    RED, BLUE = (1.2e-3, 0.), (-8e-4, 0.)

    @classmethod
    def setUpClass(cls):
        cls.image = frame(cls.RED, cls.BLUE)
        cls.clean = frame()
        cls.known = lens_profile.Fringes(cls.RED, cls.BLUE, tuple(map(tuple, TO_CAMERA)))
        cls.inner = (slice(40, -40), slice(40, -40))

    def error(self, image):
        """How far the camera's red and blue are from the scene without aberration (root mean square)."""
        difference = (in_camera(image) - in_camera(self.clean))[self.inner]
        return [float(np.sqrt((difference[..., channel] ** 2).mean())) for channel in (0, 2)]

    def test_the_planes_are_read_where_the_lens_drew_them(self):
        before, after = self.error(self.image), self.error(lens_profile.apply(self.image, None, 1, self.known))
        self.assertGreater(before[0], 500)
        self.assertGreater(before[1], 250)
        self.assertLess(after[0], before[0] / 6)            # what is left is the noise, resampled
        self.assertLess(after[1], before[1] / 4)

    def test_the_measured_line_takes_most_of_it_out(self):
        found = lens_profile.find_fringes(self.image, TO_CAMERA, half_size=True)
        before, after = self.error(self.image), self.error(lens_profile.apply(self.image, None, 1, found))
        self.assertLess(after[0], before[0] / 3.5)
        self.assertLess(after[1], before[1] / 4)
        # the share a full-size frame gets leaves the rest of a displacement that is the same at every scale
        found = lens_profile.find_fringes(self.image, TO_CAMERA)
        after = self.error(lens_profile.apply(self.image, None, 1, found))
        self.assertLess(after[0], before[0] * .55)
        self.assertLess(after[1], before[1] * .45)

    def test_green_stays_where_it_is(self):
        fixed = lens_profile.apply(self.image, None, 1, self.known)
        self.assertIsNot(fixed, self.image)
        self.assertLess(float(np.abs(in_camera(fixed) - in_camera(self.image))[..., 1].max()), 1.5)      # rounding

    def test_green_is_read_exactly_as_without(self):
        """With the distortion too: the frame is resampled as without, and the camera's green gets nothing added."""
        tables = lens_profile.LensTables(KNOTS, BARREL, None, True)
        difference = in_camera(lens_profile.apply(self.image, tables, 1, self.known)) - in_camera(
            lens_profile.apply(self.image, tables))
        self.assertLess(float(np.abs(difference[..., 1]).max()), 1.5)
        self.assertGreater(float(np.abs(difference[..., 0]).mean()), 100)

    def test_with_its_weights_the_luminance_is_the_one_of_the_frame_without(self):
        """What the develop asks for: only the colour moves. The luminance is the frame's without the step, pixel
        for pixel; the colour (the camera's red and blue against its green) is the one of the planes replaced."""
        luma = np.array([.27, .71, .02])
        held = replace(self.known, luma=tuple(luma))
        for tables in (None, lens_profile.LensTables(KNOTS, BARREL, None, True)):
            with self.subTest(distortion=tables is not None):
                without = lens_profile.apply(self.image, tables) if tables else self.image
                replaced = in_camera(lens_profile.apply(self.image, tables, 1, self.known))
                kept = lens_profile.apply(self.image, tables, 1, held)
                light = lambda picture: picture.astype(np.float64) @ luma
                self.assertLess(float(np.abs(light(kept) - light(without)).max()), 1.01)       # rounding of 3 channels
                camera = in_camera(kept)
                for channel in (0, 2):
                    colour = (camera[..., channel] - camera[..., 1]) - (replaced[..., channel] - replaced[..., 1])
                    self.assertLess(float(np.abs(colour).max()), 3.)
                self.assertGreater(float(np.abs(kept.astype(np.int32) - without).mean()), 50)   # and it did something

    def test_one_plane_alone(self):
        fixed = lens_profile.apply(self.image, None, 1, replace(self.known, blue=None))
        difference = np.abs(in_camera(fixed) - in_camera(self.image))
        self.assertLess(float(difference[..., 1:].max()), 1.5)
        self.assertGreater(float(difference[..., 0].mean()), 100)

    def test_with_the_distortion_it_is_one_resampling(self):
        tables = lens_profile.LensTables(KNOTS, BARREL, None, True)
        straight = lens_profile.apply(self.image, tables)
        both = lens_profile.apply(self.image, tables, 1, self.known)
        # green: the same resampling, in 32-bit floats here and in 16-bit integers there (OpenCV reads a place to
        # 1/32 of a pixel: where the two ways round it to different steps a few values differ by that much)
        self.assertLess(float(np.percentile(np.abs(in_camera(both) - in_camera(straight))[..., 1], 99.5)), 2.)
        # red and blue: as the scene without aberration comes out of the distortion step
        wanted = in_camera(lens_profile.apply(self.clean, tables))[self.inner]
        for channel, most in ((0, 150), (2, 110)):
            now = float(np.sqrt(((in_camera(both)[self.inner][..., channel] - wanted[..., channel]) ** 2).mean()))
            was = float(np.sqrt(((in_camera(straight)[self.inner][..., channel] - wanted[..., channel]) ** 2).mean()))
            self.assertLess(now, most)
            self.assertGreater(was, 4 * now)

    def test_the_vignetting_is_taken_out_as_without(self):
        light = (96.5, 88.2, 80.8, 73.8, 66.7, 55.7, 43.5, 31.8, 31.8)
        tables = lens_profile.LensTables(KNOTS, None, light, True)
        plain = lens_profile.apply(self.image.copy(), None, 1, self.known)
        gained = lens_profile.apply(self.image.copy(), tables, 1, self.known)
        only = lens_profile.apply(self.image.copy(), tables)
        ratio = gained[5, 5].astype(np.float64) / plain[5, 5]
        np.testing.assert_allclose(ratio, only[5, 5].astype(np.float64) / self.image[5, 5], rtol=.01)

    def test_threads_give_the_same_pixels(self):
        tables = lens_profile.LensTables(KNOTS, BARREL, None, True)
        for given in (None, tables):
            np.testing.assert_array_equal(lens_profile.apply(self.image, given, 1, self.known),
                                          lens_profile.apply(self.image, given, 4, self.known))

    def test_nothing_measured_is_the_step_as_it_was(self):
        tables = lens_profile.LensTables(KNOTS, BARREL, None, True)
        np.testing.assert_array_equal(lens_profile.apply(self.image, tables, 1, None),
                                      lens_profile.apply(self.image, tables))
        self.assertIs(lens_profile.apply(self.image, None, 1, None), self.image)


class InTheDevelop(unittest.TestCase):
    def tables(self, mode='embedded'):
        from test_lens_correction25 import raf
        with TemporaryDirectory() as folder:
            return lens_profile.read(raf(folder), mode)

    def test_only_the_mode_that_moves_pixels_asks_for_it(self):
        self.assertTrue(self.tables().fringes)
        self.assertFalse(self.tables('vignetting').fringes)
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_CA': '0'}):
            self.assertFalse(self.tables().fringes)
        self.assertFalse(lens_profile.LensTables(KNOTS, BARREL, None).fringes)

    def test_the_matrix_takes_the_frame_back_to_the_cameras_channels(self):
        raw = SimpleNamespace(num_colors=3, color_matrix=np.zeros((3, 4), np.float32), rgb_xyz_matrix=XT5)
        matrix = raw_clean.to_camera(raw, raw_develop.SRGB_TO_PROPHOTO)
        mixed = XT5[:3].astype(np.float64) @ raw_clean.XYZ_FROM_SRGB
        from_camera = (np.asarray(raw_develop.SRGB_TO_PROPHOTO, np.float64)
                       @ np.linalg.inv(mixed / mixed.sum(1, keepdims=True)))
        np.testing.assert_allclose(matrix @ from_camera, np.eye(3), atol=1e-9)
        # a neutral pixel is neutral in the camera's channels too
        np.testing.assert_allclose(matrix @ np.ones(3), np.ones(3) * (matrix @ np.ones(3))[1], rtol=.02)
        self.assertIsNone(raw_clean.to_camera(replace_fields(raw, num_colors=4), raw_develop.SRGB_TO_PROPHOTO))
        stored = np.zeros((3, 4), np.float32)
        stored[0, 0] = 1
        self.assertIsNone(raw_clean.to_camera(replace_fields(raw, color_matrix=stored), raw_develop.SRGB_TO_PROPHOTO))
        self.assertIsNone(raw_clean.to_camera(SimpleNamespace(), raw_develop.SRGB_TO_PROPHOTO))

    def develop(self, lens, image):
        raw = mock.MagicMock()
        raw.postprocess.return_value = image
        raw.num_colors, raw.color_matrix, raw.rgb_xyz_matrix = 3, np.zeros((3, 4), np.float32), XT5
        with mock.patch.object(raw_develop, '_embedded_preview', return_value=None), \
                mock.patch.object(raw_develop, 'deterministic'), \
                mock.patch.object(raw_develop, 'demosaic_options', return_value={}), \
                mock.patch.object(raw_clean, 'repair_outliers', return_value=0), \
                mock.patch.object(raw_clean, 'lift_darks', return_value=None), \
                mock.patch.object(raw_clean, 'to_camera', return_value=TO_CAMERA), \
                mock.patch.object(raw_clean, 'finish'), \
                mock.patch.object(lens_profile, 'apply', wraps=lens_profile.apply) as apply:
            raw_develop.develop_camera_raw(raw, False, lens=lens)
        return apply, raw_develop.last_fringes(), raw_develop.stage_times()

    def test_the_develop_measures_and_passes_it_on(self):
        image = frame((1.2e-3, 0.))
        apply, found, times = self.develop(self.tables(), image)
        self.assertIsNotNone(found)
        self.assertAlmostEqual(pixels(found.red, .8), .7 * pixels((1.2e-3, 0.), .8), delta=.2)
        self.assertEqual(found, lens_profile.find_fringes(image, TO_CAMERA, half_size=False,
                                                          luma=raw_develop.PROPHOTO_LUMINANCE))
        np.testing.assert_allclose(found.luma, raw_develop.PROPHOTO_LUMINANCE)      # the develop holds its luminance
        self.assertIs(apply.call_args.args[3], found)
        self.assertIn('fringes', times)
        self.assertIn('lens', times)
        # the session's timing line adds the stages up
        self.assertTrue(all(isinstance(value, (int, float)) for value in times.values()))

    def test_the_other_modes_and_the_switch_leave_it_out(self):
        image = frame((1.2e-3, 0.))
        for lens in (self.tables('vignetting'), replace(self.tables(), fringes=False)):
            apply, found, times = self.develop(lens, image)
            self.assertIsNone(found)
            self.assertIsNone(apply.call_args.args[3])
            self.assertNotIn('fringes', times)
        apply, found, times = self.develop(None, image)
        self.assertIsNone(found)
        apply.assert_not_called()

    def test_it_is_measured_on_the_frame_as_it_was_interpolated(self):
        """Before the cleaning steps: their settings must not move the planes (two develops of one file that
        differ in the colour noise amount would otherwise differ in luminance too)."""
        image = frame((1.2e-3, 0.))
        order = []
        raw = mock.MagicMock()
        raw.postprocess.return_value = image
        with mock.patch.object(raw_develop, '_embedded_preview', return_value=None), \
                mock.patch.object(raw_develop, 'deterministic'), \
                mock.patch.object(raw_develop, 'demosaic_options', return_value={}), \
                mock.patch.object(raw_clean, 'repair_outliers', return_value=0), \
                mock.patch.object(raw_clean, 'lift_darks', return_value=None), \
                mock.patch.object(raw_clean, 'to_camera', return_value=TO_CAMERA), \
                mock.patch.object(raw_clean, 'suppress_false_colour', side_effect=lambda *a, **k: order.append('false')), \
                mock.patch.object(raw_clean, 'finish', side_effect=lambda *a, **k: order.append('noise')), \
                mock.patch.object(lens_profile, 'find_fringes', side_effect=lambda *a: order.append('fringes')), \
                mock.patch.object(lens_profile, 'apply', side_effect=lambda image, *a: order.append('lens') or image):
            raw_develop.develop_camera_raw(raw, False, lens=self.tables(), false_colour=.5)
        self.assertEqual(order, ['fringes', 'false', 'noise', 'lens'])

    def test_a_frame_that_supports_nothing_is_developed_as_before(self):
        image = frame()
        apply, found, times = self.develop(self.tables(), image)
        self.assertIsNone(found)
        self.assertIsNone(apply.call_args.args[3])


def replace_fields(namespace, **fields):
    return SimpleNamespace(**{**vars(namespace), **fields})


if __name__ == '__main__':
    unittest.main()
