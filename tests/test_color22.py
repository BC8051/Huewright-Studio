"""Cross-scene color matching regression tests."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from PIL import Image

from tone_relay.batch import BatchPhoto, BatchReference, process_batch
from tone_relay.color import Color, apply_cube, build_cube, fit_match, lab_to_rgb
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats
from tone_relay.imaging import Optics, load_photo
from tone_relay.retouch import Retouch
from tone_relay.scene_match import TONE_FLOOR, TONE_SLOPES, _tone_curve, combine_scenes, match_scene, sample_scene


def scene_fixture(cast=0.):
    y, x = np.indices((96, 176), dtype=np.float32)
    light = .28 + .51 * (x / (x.shape[1] - 1))
    a = np.where(y < 64, cast, .075 + cast)
    b = np.where(y < 64, -cast * .4, .064 - cast * .4)
    return lab_to_rgb(np.stack((light, a, b), axis=-1))


class CrossSceneTests(TestCase):
    def test_reference_consensus_rejects_a_conflicting_minority(self):
        neutral = sample_scene(scene_fixture())
        warm = np.broadcast_to([.06, -.02, -.04], neutral.neutral_log.shape)
        cold = np.broadcast_to([-.19, .06, .13], neutral.neutral_log.shape)
        support = np.ones_like(neutral.neutral_trust)
        good = replace(neutral, neutral_log=warm, neutral_trust=support)
        bad = replace(neutral, neutral_log=cold, neutral_trust=support)
        grouped = combine_scenes((good, good, bad), (1, 1, 1))
        arithmetic_mean = (2 * warm + cold) / 3
        self.assertLess(np.linalg.norm(grouped.neutral_log - warm),
                        .15 * np.linalg.norm(arithmetic_mean - warm))
        split = combine_scenes((good, bad), (1, 1))
        self.assertLess(float(split.neutral_trust.max()), .20)
        self.assertIs(combine_scenes((good, bad), (1e308, 0)), good)

    def test_opposing_tone_references_lower_tone_evidence(self):
        scene = sample_scene(scene_fixture())
        bright = replace(scene, tone=np.clip(scene.tone + .25, 0, 1))
        dark = replace(scene, tone=np.clip(scene.tone - .25, 0, 1))
        opposing = combine_scenes((bright, dark), (1., 1.))
        similar = combine_scenes((scene, scene), (1., 1.))
        self.assertLess(opposing.tone_reliability, .40)
        self.assertAlmostEqual(similar.tone_reliability, 1.)

    def test_analysis_sampling_does_not_alias_periodic_texture_into_a_flat_tone(self):
        stripes = (np.arange(512) % 2 * 65535).astype(np.uint16)
        image = np.broadcast_to(stripes[None, :, None], (512, 512, 3))
        before = sample_scene(image)
        phase_shift = sample_scene(np.roll(image, 1, axis=1))
        self.assertGreater(before.tone[3], .45)
        self.assertLess(before.tone[3], .72)
        np.testing.assert_allclose(before.tone[3], phase_shift.tone[3], atol=.01)

    def test_tone_curve_never_flattens_or_reverses(self):
        # 2.8.1: the curve of 2.2 was held at black and white with slopes of .72 to 1.28, and no tone look could
        # pass it (tests/test_match_strength281.py). The ends may now move inward; the order of tones holds.
        source = np.array([0., .2, .4, .50, .501, .502, .503, .504, .7, .9, 1.])
        target = np.array([0., .1, .2, .33, .34, .344, .7, .95, .96, .98, 1.])
        x, y = _tone_curve(source, target)
        slopes = np.diff(y) / np.diff(x)
        self.assertGreaterEqual(float(y[0]), 0.)
        self.assertLessEqual(float(y[-1]), 1.)
        self.assertGreaterEqual(float(slopes.min()), TONE_FLOOR - 1.e-6)
        self.assertLessEqual(float(slopes.max()), TONE_SLOPES[1] + 1.e-6)
        flat_x, flat_y = _tone_curve(np.full(11, .4), np.full(11, .9), .4)
        self.assertTrue(np.isfinite(flat_y).all())
        self.assertTrue((np.diff(flat_y) / np.diff(flat_x) > 0).all())

    def test_saturation_guard_rejects_same_hue_with_very_different_chroma(self):
        source = scene_fixture()
        sample = sample_scene(source)
        hues = sample.hues.copy()
        hues[:, 1] *= 4.
        style = match_scene(source, replace(sample, hues=hues))
        self.assertLess(float(np.abs(style.hue_adjustments[:, 1]).max()), .035)

    def test_refitting_the_original_and_persisted_style_are_stable(self):
        source, reference = scene_fixture(), scene_fixture(.024)
        original = source.copy()
        fit = fit_match(source, reference, mode='scene')
        second = fit_match(source, reference, mode='scene')
        restored = decode_state(encode_state(EditSettings(match=fit))).match
        cube = build_cube(fit, size=33)
        np.testing.assert_array_equal(cube, build_cube(second, size=33))
        np.testing.assert_allclose(cube, build_cube(restored, size=33), atol=1.e-5)
        np.testing.assert_array_equal(source, original)
        result = apply_cube(source, cube)
        self.assertTrue(np.isfinite(result).all())
        self.assertGreater(float(np.abs(result - original).max()), .005)
        self.assertGreaterEqual(float(result.min()), 0.)
        self.assertLessEqual(float(result.max()), 1.)

    def test_skin_strength_attenuates_chroma_change(self):
        source, reference = scene_fixture(), scene_fixture(.028)
        skin = source[-20:]
        fit = fit_match(source, reference, mode='scene')
        protected = apply_cube(skin, build_cube(fit, tone=0., chroma=1., protect=1.))
        unprotected = apply_cube(skin, build_cube(fit, tone=0., chroma=1., protect=0.))
        self.assertLess(float(np.mean(np.abs(protected - skin))),
                        .4 * float(np.mean(np.abs(unprotected - skin))))

    def test_refitting_and_exporting_a_batch_replaces_the_previous_match(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'scene.png'
            Image.fromarray(np.rint(scene_fixture() * 255).astype(np.uint8)).save(path)
            original = path.read_bytes()
            preview = load_photo(path).image
            start = BatchPhoto(source=path, preview=preview, grade=Color(), optics=Optics(),
                               portrait=Retouch(), strokes=(), analysis=None, match=None,
                               tone=.65, chroma=.85, protect=.4)
            reference = BatchReference(sample_scene(scene_fixture(.024)), 'scene', start, .65, .85, .4)
            formats = Formats(tiff=True)
            first, = process_batch((start,), reference, destination=root, formats=formats)
            previous = replace(start, match=first.fit, fitted_mode='scene')
            second, = process_batch((previous,), reference, destination=root, formats=formats)
            self.assertEqual(first.problems + second.problems, [])
            self.assertIsNotNone(second.fit)
            np.testing.assert_array_equal(load_photo(first.outputs[0]).image, load_photo(second.outputs[0]).image)
            self.assertEqual(path.read_bytes(), original)

    def test_invalid_images_and_weights_fail_clearly(self):
        for image in (np.empty((0, 3, 3)), np.empty((12, 12)), np.full((9, 13, 3), np.nan)):
            with self.assertRaises(ValueError):
                sample_scene(image)
        sample = sample_scene(scene_fixture())
        for weights in ((0., 0.), (float('nan'), 1.), (-1., 1.), ((1,), (1,))):
            with self.assertRaises(ValueError):
                combine_scenes((sample, sample), weights)
