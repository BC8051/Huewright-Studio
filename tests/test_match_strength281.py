"""2.8.1 (2026-12-25): the reference match (追色) in its default mode carried almost nothing of a look over.

Owner: "the effect of the colour match seems not very noticeable". Measured on seven photographs with seven known
looks (a look applied to the photograph itself is the ideal result; "arrived" is the part of that change the match
makes, in OKLab): with the photograph itself as the graded reference, where the whole look can be seen, the default
mode at its default strengths brought 3 % of a brightening, 6 % of a contrast curve, 12 % of a faded film look,
18 % of a low-saturation look and 38 % of a split tone; at 100 % it was 5 %, 8 %, 18 %, 22 % and 45 %. A reference
of another scene without any look moved the photo as far (1.1 delta E) as one with a strong look did.

Why, each with its test below:
* tone: the curve was held at black and white, each quantile's move was cut at .062 and multiplied by .56 and by a
  trust that is 0 once the two histograms overlap by less than 60 % or their medians differ by .148, which is what
  a look with a tone of its own does to them. The strongest tone looks were the ones refused (class Tone).
* saturation: a hue's colourfulness was measured on colours of chroma .060 and more. A look that takes saturation
  away pushes most colours under that line, and those left above it are as colourful as before: it measured as no
  change. A reference without any colour shared no hue and changed nothing at all (class Saturation).
* casts (white balance, split tone) are measured as in 2.8.0, at half to two thirds of their size: greys are
  looked for around zero chroma, and in a toned photograph they lie beside it. A search that follows them was
  tried and taken out again: it gave more from one reference (a warm balance 55 -> 71 % from the same photo) and
  less from several, where 2.8.0 is at its best (six references: 58 -> 40 %), because greys found further from
  zero are trusted less. Open; see QA_RESULTS/M1.md.
* the cube of an edit that changes nothing changed the most saturated colours by up to 4/255
  (tests/test_gamut281.py).

What protects the picture stays, and is tested here too: a reference equal to the photo changes nothing; a fit is
made from the original and repeats bit for bit; the grey axis never reverses or flattens; the tone of a scene that
is clearly another one (a night for a day) is not taken; a more colourful reference cannot add more than a quarter
of saturation; a hue four times as colourful stays another material; a stored match of 2.8.0 renders as it did.

Everything is made by the test itself.
"""
from dataclasses import replace
import unittest

import cv2
import numpy as np

from tone_relay.color import (Match, apply_cube, as_float, build_cube, fit_match, lab_to_rgb, rgb_to_lab,
                              smoothstep, to_u16)
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.scene_match import (SATURATION_LIMIT, TONE_FLOOR, TONE_LIMIT, TONE_RANGE, TONE_SLOPES, SceneStyle, _tone_curve,
                                    _tone_trust, combine_scenes, match_scene, sample_scene)


def scene(seed, shape=(300, 450), vivid=1.):
    """A photograph-like frame: a grey ramp, grey and coloured discs of moderate chroma, a little noise."""
    rng = np.random.default_rng(seed)
    h, w = shape
    lab = np.zeros((h, w, 3), np.float32)
    lab[..., 0] = np.linspace(.12, .93, w, dtype=np.float32)[None, :]
    for index in range(26):
        light = float(rng.uniform(.2, .88))
        chroma = 0. if index % 3 == 0 else float(rng.uniform(.04, .13)) * vivid
        hue = float(rng.uniform(0, 2 * np.pi))
        cv2.circle(lab, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(18, 70)),
                   (light, chroma * np.cos(hue), chroma * np.sin(hue)), -1, cv2.LINE_AA)
    rgb = lab_to_rgb(lab.reshape(-1, 3)).reshape(h, w, 3)
    return to_u16(np.clip(rgb + rng.normal(0, .006, rgb.shape), 0, 1))


def look(image, name):
    """Known looks, written in OKLab without the program's own colour pipeline."""
    lab = rgb_to_lab(as_float(image).reshape(-1, 3)).astype(np.float64)
    light = lab[:, 0]
    if name == 'bright':
        lab[:, 0] = light + .09 * np.sin(np.pi * light)
    elif name == 'contrast':
        lab[:, 0] = light - .10 * np.sin(2 * np.pi * light)
    elif name == 'faded':
        lab[:, 0] = .07 + .88 * light
    elif name == 'low saturation':
        lab[:, 1:] *= .45
    elif name == 'black and white':
        lab[:, 1:] = 0
    elif name == 'vivid':
        lab[:, 1:] *= 1.9
    elif name == 'split':
        shadow, high = 1 - smoothstep(.15, .65, light), smoothstep(.45, .9, light)
        lab[:, 1] += -.030 * shadow + .018 * high
        lab[:, 2] += -.026 * shadow + .038 * high
    elif name == 'night':
        lab[:, 0] = light ** 3
    else:
        raise KeyError(name)
    return to_u16(lab_to_rgb(lab.astype(np.float32)).reshape(image.shape))


def matched(source, reference, tone=1., chroma=1., protect=0.):
    return to_u16(apply_cube(source, build_cube(fit_match(source, reference, 'scene'), tone, chroma, protect)))


def arrived(source, result, ideal, axes=(0, 1, 2)):
    """The part of the change source -> ideal that the result shows (1 = all of it, 0 = none)."""
    a, b, c = (rgb_to_lab(as_float(image).reshape(-1, 3)).astype(np.float64)[:, list(axes)]
               for image in (source, result, ideal))
    return float(((b - a) * (c - a)).sum() / ((c - a) ** 2).sum())


def grey_axis(cube):
    return rgb_to_lab(np.array([cube[i, i, i] for i in range(len(cube))]).reshape(-1, 3))[:, 0]


class Tone(unittest.TestCase):
    def test_a_tone_look_arrives_from_the_same_photograph(self):
        source = scene(1)
        for name, least in (('bright', .80), ('contrast', .55), ('faded', .70)):   # 2.8.0: .01, .07, .11 at most
            ideal = look(source, name)
            self.assertGreater(arrived(source, matched(source, ideal), ideal, (0,)), least, name)
            # at the default strengths (亮度匹配 65) about two thirds of that
            self.assertGreater(arrived(source, matched(source, ideal, .65, .85, .4), ideal, (0,)), least * .6, name)

    def test_it_arrives_from_another_frame_of_the_same_kind(self):
        source, other = scene(1), scene(1, (300, 450))[:, ::-1]      # the same tones, laid out the other way
        ideal = look(source, 'bright')
        self.assertGreater(arrived(source, matched(source, look(other, 'bright')), ideal, (0,)), .75)

    def test_a_faded_reference_lifts_black_and_lowers_white(self):
        source = scene(2)
        style = match_scene(source, look(source, 'faded'))
        self.assertGreater(float(style.light_y[0]), .03)          # the curve was held at 0 and 1 before
        self.assertLess(float(style.light_y[-1]), .985)

    def test_the_curve_keeps_the_order_of_tones_and_presses_none_flat(self):
        rng = np.random.default_rng(3)
        lowest = 9.
        for _ in range(400):
            source, target = np.sort(rng.uniform(0, 1, (2, len(TONE_RANGE))), axis=1)
            if rng.random() < .2:
                source[:] = source[0]                             # one flat tone
            x, y = _tone_curve(source, target)
            slopes = np.diff(y) / np.diff(x)
            lowest = min(lowest, float(slopes.min()))
            self.assertTrue(np.isfinite(y).all())
            self.assertGreaterEqual(float(y.min()), 0.)
            self.assertLessEqual(float(y.max()), 1.)
            self.assertLessEqual(float(slopes.max()), TONE_SLOPES[1] + 1e-6)
            self.assertLess(float(np.abs(y - x).max()), TONE_LIMIT + .08)
        self.assertGreaterEqual(lowest, TONE_FLOOR - 1e-6)        # the bound that holds without exception
        x, y = _tone_curve(np.linspace(.1, .9, 11), np.linspace(.1, .9, 11))
        np.testing.assert_array_equal(x, y)

    def test_the_tone_of_another_scene_is_not_taken(self):
        source = scene(4)
        night = look(source, 'night')
        self.assertEqual(_tone_trust(sample_scene(source).tone_range, sample_scene(night).tone_range), 0.)
        style = match_scene(source, night)
        np.testing.assert_array_equal(style.light_x, style.light_y)
        bright = sample_scene(look(source, 'bright'))
        self.assertGreater(_tone_trust(sample_scene(source).tone_range, bright.tone_range), .7)

    def test_the_grey_axis_never_reverses(self):
        source = scene(5)
        references = [look(source, name) for name in ('bright', 'contrast', 'faded', 'night', 'split')]
        references += [scene(6), scene(7, vivid=1.6), look(scene(8), 'contrast'), look(scene(9), 'faded')]
        for index, reference in enumerate(references):
            for strengths in ((1., 1., 0.), (.65, .85, .4)):
                axis = grey_axis(build_cube(fit_match(source, reference, 'scene'), *strengths))
                self.assertGreater(float(np.diff(axis).min()), .2 / 32 * .5, index)

    def test_several_references_share_one_tone_curve(self):
        source = scene(10)
        one = sample_scene(look(source, 'bright'))
        moved = lambda style: float(np.abs(style.light_y - style.light_x).max())
        same = combine_scenes((one, one, one), (1., 2., 1.))
        np.testing.assert_allclose(same.tone_range, one.tone_range, atol=1e-6)
        self.assertAlmostEqual(moved(match_scene(source, same)), moved(match_scene(source, one)), places=5)
        # two references that pull opposite ways are weaker evidence (combine_scenes lowers tone_reliability)
        shift = lambda amount: replace(one, tone=np.clip(one.tone + amount, 0, 1))
        opposed = combine_scenes((shift(.25), shift(-.25)), (1., 1.))
        self.assertLess(moved(match_scene(source, opposed)), .4 * moved(match_scene(source, one)))


class Saturation(unittest.TestCase):
    def test_a_look_that_takes_saturation_away_is_seen(self):
        source = scene(11)
        ideal = look(source, 'low saturation')
        self.assertGreater(arrived(source, matched(source, ideal), ideal, (1, 2)), .45)        # 2.8.0: -.01
        self.assertGreater(arrived(source, matched(source, look(scene(12), 'low saturation')), ideal, (1, 2)), .10)

    def test_a_reference_without_colour_takes_most_of_it_away(self):
        source = scene(11)
        ideal = look(source, 'black and white')
        for reference in (ideal, look(scene(12), 'black and white')):
            self.assertGreater(arrived(source, matched(source, reference), ideal, (1, 2)), .55)   # 2.8.0: .00

    def test_a_more_colourful_reference_adds_little(self):
        source = scene(13)
        style = match_scene(source, look(source, 'vivid'))
        self.assertLessEqual(float(style.hue_adjustments[:, 1].max()), SATURATION_LIMIT[1] + .29 * .72 + 1e-6)
        self.assertGreaterEqual(float(style.hue_adjustments[:, 1].min()), 0.)

    def test_one_hue_far_more_colourful_is_another_material(self):
        source = scene(14)
        sample = sample_scene(source)
        hues = sample.hues.copy()
        hues[:, 1] *= 4.
        saturation = sample.saturation.copy()
        saturation[:, 0] *= 4.
        style = match_scene(source, replace(sample, hues=hues, saturation=saturation))
        self.assertLess(float(np.abs(style.hue_adjustments[:, 1]).max()), .035)

    def test_a_sample_without_the_new_figures_still_matches(self):
        source = scene(15)
        old = replace(sample_scene(look(source, 'low saturation')), tone_range=None, saturation=None)
        style = match_scene(source, old)
        np.testing.assert_array_equal(style.light_x, style.light_y)
        self.assertTrue(np.isfinite(style.hue_adjustments).all())
        self.assertIsNone(combine_scenes((old, old), (1., 1.)).saturation)


class Protection(unittest.TestCase):
    def test_a_reference_equal_to_the_photo_changes_nothing(self):
        for seed in (17, 18):
            source = scene(seed)
            style = match_scene(source, source.copy())
            self.assertEqual(float(np.abs(style.gains).max()), 0.)
            self.assertEqual(float(np.abs(style.hue_adjustments).max()), 0.)
            np.testing.assert_array_equal(style.light_x, style.light_y)
            result = apply_cube(source, build_cube(Match(scene=style), 1., 1., 0.))
            self.assertLess(float(np.abs(result - as_float(source)).max()), 2e-4)

    def test_a_fit_repeats_and_survives_storage(self):
        source, reference = scene(19), look(scene(20), 'faded')
        first, second = fit_match(source, reference, 'scene'), fit_match(source, reference, 'scene')
        cube = build_cube(first, .65, .85, .4)
        np.testing.assert_array_equal(cube, build_cube(second, .65, .85, .4))
        restored = decode_state(encode_state(EditSettings(match=first))).match
        np.testing.assert_allclose(cube, build_cube(restored, .65, .85, .4), atol=1e-5)

    def test_matching_the_result_again_settles(self):
        """The editor always fits from the original. Should someone match an exported result to the same reference
        again, the steps must die away, toward the reference and not past it."""
        source = scene(21)
        for reference in (look(source, 'contrast'), look(scene(22), 'faded'), look(scene(23), 'low saturation')):
            frame, steps = source, []
            for _ in range(5):
                after = matched(frame, reference)
                steps.append(float(np.abs(as_float(after) - as_float(frame)).mean()))
                frame = after
            self.assertLess(steps[-1], max(.004, .35 * max(steps)), steps)
            luma = lambda image: as_float(image) @ np.array([.2126, .7152, .0722], np.float32)
            self.assertGreater(float(np.corrcoef(luma(source).ravel(), luma(frame).ravel())[0, 1]), .9)

    def test_a_match_stored_by_2_8_0_renders_as_it_did(self):
        """The rendering of a stored style is untouched; these figures are 2.8.0's for this style."""
        grid = np.linspace(0., 1., 65)
        style = SceneStyle(np.linspace(-.2, .2, 18, dtype=np.float32).reshape(6, 3),
                           np.column_stack((np.linspace(-6, 6, 8), np.linspace(-.2, .2, 8))).astype(np.float32),
                           grid, grid + .03 * np.sin(np.pi * grid), .5, chroma_falloff=.47)
        cube = build_cube(Match(scene=style), .65, .85, .4, size=5)
        expected = np.array(STORED_280, np.float64)
        np.testing.assert_allclose(cube[1:4, 1:4, 1:4].reshape(-1, 3)[::3], expected, atol=2e-5)

    def test_another_framing_of_the_same_scene_is_not_a_look(self):
        """M3, 2026-12-25: an unedited crop of the photo as reference moved the photo 2.9 dE00 and skin 5.1 (2.8.0:
        1.5 and 1.0). A crop has other tone quantiles, as far apart as a tone look puts them; the colours of the
        photo do not follow the curve those quantiles ask for (`_tone_evidence`), so it is not applied, and a
        small difference of saturation is not carried to skin hues (SKIN_MARGIN)."""
        skin = lab_to_rgb(np.array([[.68, .055, .062]], np.float32))[0]
        worst_curve, worst_skin = 0., 0.
        for seed in (31, 32, 33, 34):
            source = scene(seed)
            source[40:110, 60:150] = to_u16(skin)
            for window in ((slice(0, 200), slice(0, 290)), (slice(90, 300), slice(150, 450)),
                           (slice(30, 250), slice(40, 360))):
                style = match_scene(source, source[window])
                worst_curve = max(worst_curve, float(np.abs(style.light_y - style.light_x).max()))
                patch = np.tile(skin, (8, 8, 1))
                moved = apply_cube(patch, build_cube(Match(scene=style), .65, .85, .4)) - patch
                worst_skin = max(worst_skin, float(np.abs(moved).max()))
        self.assertLess(worst_curve, CROP_CURVE)
        self.assertLess(worst_skin, CROP_SKIN)

    def test_skin_keeps_its_protection(self):
        source = scene(24)
        skin = np.tile(lab_to_rgb(np.array([[.68, .055, .062]], np.float32)), (40, 40, 1))
        fit = fit_match(source, look(source, 'low saturation'), 'scene')
        change = lambda protect: float(np.abs(apply_cube(skin, build_cube(fit, 0., 1., protect)) - skin).mean())
        self.assertLess(change(1.), .25 * change(0.))


CROP_CURVE, CROP_SKIN = .01, .012     # 2.8.0 on these frames: .027 and .0156; e8162e8 failed both

STORED_280 = (
    (0.263343, 0.269939, 0.272639),
    (0.272320, 0.522613, 0.277357),
    (0.289536, 0.767662, 0.279161),
    (0.503629, 0.283519, 0.294882),
    (0.519436, 0.521747, 0.291253),
    (0.522556, 0.766422, 0.285453),
    (0.744416, 0.306482, 0.323265),
    (0.759623, 0.525556, 0.314753),
    (0.766392, 0.763464, 0.310281),
)


if __name__ == '__main__':
    unittest.main()
