"""Studio 2.5 (2026-12-23): 細節 › 偽色抑制, the colour LibRaw's interpolation invents on fine texture.

Owner, looking at a 100 % comparison with Lightroom: "did we develop false colour? Look at the cord on the chest."
On that braided cord the colour changed from pixel to pixel 3.3 times as much as in Lightroom's rendering of the
same file, green and pink on neutral gold; the noise step keeps it, because it is far above the noise. He asked for
the suppression, on by default with a slider (`RawOptions.false_colour`, 0.5; `raw_clean.suppress_false_colour`).

The frames here are made by the test; the last class develops the X-T5 fixture.
"""
from dataclasses import fields, replace
import json
import os
from pathlib import Path
import unittest
from unittest import mock
import zlib

import cv2
import numpy as np

from tone_relay import edit_state, raw_clean, raw_develop
from tone_relay.raw_engine import CLEAN_FIELDS, COLOUR_FIELDS, LEGACY, LENS_FIELDS, SHADE_FIELDS, RawOptions

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
LUMA = raw_develop.PROPHOTO_LUMINANCE
W = LUMA.astype(np.float64) / LUMA.astype(np.float64).sum()


def frame_of(light, first, second):
    """A 16-bit linear frame with the luminance `light` (0..1) and the two colour planes the step works on:
    (R - Y) / (Y + EASE) and (B - Y) / (Y + EASE)."""
    y = light * 65535.
    ease = y + raw_clean.EASE
    red, blue = y + first * ease, y + second * ease
    green = (y - W[0] * red - W[2] * blue) / W[1]
    frame = np.stack([red, green, blue], -1)
    assert frame.min() >= 0 and frame.max() <= 65535, 'the test frame must not clip'
    return np.rint(frame).astype(np.uint16)


def planes_of(frame):
    """Luminance (16-bit units) and the two colour planes of a frame."""
    values = frame.astype(np.float64)
    y = values @ W
    ease = y + raw_clean.EASE
    return y, (values[..., 0] - y) / ease, (values[..., 2] - y) / ease


def weave(height=320, width=360, low=.1, high=.4):
    """Luminance with a pattern about three pixels wide: what an interpolation cannot place colour on."""
    yy, xx = np.mgrid[0:height, 0:width]
    return np.where(np.sin(xx * 2.1 + yy * 1.3) > 0, high, low).astype(np.float64)


def invented(shape, seed=4, single=.08, patches=.05):
    """Colour that changes from pixel to pixel, and in patches of a few pixels, around zero."""
    rng = np.random.default_rng(seed)
    planes = []
    for _ in range(2):
        wide = cv2.GaussianBlur(rng.normal(0, 1, shape), (0, 0), 1.5)
        planes.append(rng.normal(0, single, shape) + wide / wide.std() * patches)
    return planes


def suppress(frame, amount=raw_clean.FALSE_COLOUR, **options):
    return raw_clean.suppress_false_colour(frame.copy(), amount, luma=LUMA, **options)


class OnTexture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.light = weave()
        cls.colour = invented(cls.light.shape)
        cls.frame = frame_of(cls.light, *cls.colour)
        cls.inner = (slice(24, -24), slice(24, -24))

    def left(self, frame):
        """Deviation of the two colour planes away from the frame's borders (the true colour is none)."""
        _, first, second = planes_of(frame)
        return float(np.hypot(first[self.inner].std(), second[self.inner].std()))

    def test_the_invented_colour_goes_and_the_luminance_stays(self):
        before = self.left(self.frame)
        done = suppress(self.frame)
        self.assertGreater(before, .12)
        self.assertLess(self.left(done), before * .35)
        luminance = [planes_of(frame)[0] for frame in (self.frame, done)]
        self.assertLess(float(np.abs(luminance[1] - luminance[0]).max()), 1.)       # rounding of three channels
        self.assertLess(abs(float(planes_of(done)[1][self.inner].mean())), .01)     # and no colour of its own

    def test_single_pixels_go_with_the_medians_and_patches_with_the_guided_smoothing(self):
        single = frame_of(self.light, *invented(self.light.shape, patches=0.))
        patches = frame_of(self.light, *invented(self.light.shape, single=0., patches=.08))
        with mock.patch.object(raw_clean, 'FALSE_GATE_STRONG', (9., 10.)):          # the medians alone
            self.assertLess(self.left(suppress(single)), self.left(single) * .45)
            medians = self.left(suppress(patches))
        self.assertGreater(medians, self.left(patches) * .7)                        # patches survive 3 x 3 medians
        self.assertLess(self.left(suppress(single)), self.left(single) * .2)
        self.assertLess(self.left(suppress(patches)), medians * .7)
        self.assertLess(self.left(suppress(patches, 1.)), self.left(suppress(patches)))

    def test_more_of_it_goes_with_a_higher_amount(self):
        left = [self.left(suppress(self.frame, amount)) for amount in (0., .25, .5, 1.)]
        self.assertEqual(left[0], self.left(self.frame))
        self.assertTrue(all(a > b for a, b in zip(left, left[1:])), left)

    def test_at_zero_the_frame_is_handed_back_as_it_is(self):
        frame = self.frame.copy()
        self.assertIs(raw_clean.suppress_false_colour(frame, 0., luma=LUMA), frame)
        self.assertTrue(np.array_equal(frame, self.frame))

    def test_a_frame_too_small_is_left(self):
        small = self.frame[:60, :200].copy()
        self.assertTrue(np.array_equal(suppress(small), small))

    def test_striped_over_threads_it_is_the_frame_done_in_one_piece(self):
        for half_size in (False, True):
            for cut in ((slice(None), slice(None)), (slice(0, 311), slice(0, 353))):       # even and odd sizes
                frame = np.ascontiguousarray(self.frame[cut])
                with mock.patch.object(raw_clean, 'FALSE_STRIPE', 100_000):
                    whole = suppress(frame, half_size=half_size)
                with mock.patch.object(raw_clean, 'workers', return_value=3), \
                        mock.patch.object(raw_clean, 'FALSE_STRIPE', 96):
                    striped = suppress(frame, half_size=half_size)
                self.assertFalse(np.array_equal(whole, frame))
                self.assertTrue(np.array_equal(whole, striped), (half_size, frame.shape))

    def counts(self, amount=raw_clean.FALSE_COLOUR, **options):
        with mock.patch.object(raw_clean.cv2, 'medianBlur', wraps=cv2.medianBlur) as median, \
                mock.patch.object(raw_clean.cv2, 'resize', wraps=cv2.resize) as resize, \
                mock.patch.object(raw_clean.cv2, 'blur', wraps=cv2.blur) as blur, \
                mock.patch.object(raw_clean, 'workers', return_value=1), \
                mock.patch.object(raw_clean, 'FALSE_STRIPE', 100_000):
            done = suppress(self.frame, amount, **options)
        return done, median.call_count, resize.call_count, blur.call_count

    def test_a_half_size_frame_gets_the_narrower_form(self):
        """One median a colour plane instead of two, none for a pixel's own brightness, and the guided smoothing
        at the frame's own size: the same detail is half as wide there."""
        full, medians, resizes, _ = self.counts()
        self.assertEqual(medians, 1 + 2 * 2)                # the luminance's, and two for each colour plane
        self.assertGreater(resizes, 0)
        half, medians, resizes, _ = self.counts(half_size=True)
        self.assertEqual((medians, resizes), (2, 0))
        self.assertLess(self.left(half), self.left(self.frame) * .5)
        self.assertFalse(np.array_equal(half, full))

    def test_a_second_guided_pass_only_above_the_default(self):
        blurs = [self.counts(amount)[3] for amount in (.25, .5, .75, 1.)]
        self.assertEqual(blurs[0], blurs[1])
        self.assertEqual(blurs[2] - blurs[1], 2 * 4)        # four more for each of the two colour planes
        self.assertEqual(blurs[2], blurs[3])


class WhatStays(unittest.TestCase):
    def test_a_smooth_area_and_its_colour_edges_are_not_touched(self):
        """No fine structure in the luminance: nothing is done, not even to colour that looks invented."""
        height, width = 200, 260
        yy, xx = np.mgrid[0:height, 0:width]
        light = .15 + .2 * xx / width                                               # a gradient
        first, second = invented(light.shape)
        first = first + np.where(yy < 100, .5, -.3)                                 # two colours, one brightness
        frame = frame_of(light, first, second)
        self.assertTrue(np.array_equal(suppress(frame), frame))
        self.assertTrue(np.array_equal(suppress(frame, 1.), frame))

    def test_noise_alone_does_not_open_the_gate(self):
        rng = np.random.default_rng(9)
        light = np.clip(.2 + rng.normal(0, .004, (200, 260)), .01, 1)               # sqrt deviation about 0.0045
        frame = frame_of(light, *invented(light.shape))
        self.assertTrue(np.array_equal(suppress(frame), frame))

    def test_two_colours_that_meet_at_a_step_in_brightness_stay_two_colours(self):
        """Texture on both sides (the gates are open), a dark red against a light neutral."""
        light = weave(240, 320, .05, .09)
        light[:, 160:] = weave(240, 320, .3, .5)[:, 160:]
        first, second = invented(light.shape, single=.05, patches=.03)
        first[:, :160] += .6
        frame = frame_of(light, first, second)
        before = planes_of(frame)[1][24:-24]
        done = planes_of(suppress(frame))[1][24:-24]
        self.assertAlmostEqual(float(done[:, 100:150].mean()), .6, delta=.03)       # away from the edge
        self.assertAlmostEqual(float(done[:, 170:220].mean()), 0., delta=.03)
        self.assertGreater(float(done[:, 154:158].mean()), .5)                      # and next to it
        self.assertLess(float(done[:, 162:166].mean()), .1)
        self.assertLess(float(done[:, 170:220].std()), float(before[:, 170:220].std()) * .45)     # less invented
        self.assertLess(float(done[:, 100:150].std()), float(before[:, 100:150].std()) * .75)     # colour, both sides

    def test_the_colour_of_larger_things_is_the_same(self):
        """Blocks of 16 x 16 keep their mean colour: only how it is spread inside them changes."""
        light = weave()
        yy, xx = np.mgrid[0:light.shape[0], 0:light.shape[1]]
        first, second = invented(light.shape)
        first = first + .4 * np.sin(xx / 40.)
        second = second + .3 * np.cos(yy / 50.)
        frame = frame_of(light, first, second)
        done = suppress(frame)

        def blocks(plane):
            return plane[:320, :352].reshape(20, 16, 22, 16).mean((1, 3))[2:-2, 2:-2]
        for before, after in zip(planes_of(frame)[1:], planes_of(done)[1:]):
            self.assertLess(float(np.abs(blocks(after) - blocks(before)).max()), .03)

    def test_a_single_light_thread_and_a_dark_gap_keep_their_own_colour(self):
        """A neutral thread a pixel wide, much lighter than the red weave it lies on: the medians would make it
        as red as the weave (0.6 here). And thin neutral gaps, much darker than a weave of red and neutral."""
        xx = np.mgrid[0:240, 0:320][1]
        light = weave(240, 320, .08, .12)
        first, second = invented(light.shape, single=.03, patches=.02)
        first = first + .6
        thread = xx % 24 == 0
        frame = frame_of(np.where(thread, .5, light), np.where(thread, 0., first), np.where(thread, 0., second))
        inner = (slice(24, -24), slice(24, -24))
        done = planes_of(suppress(frame))[1][inner]
        self.assertLess(float(done[thread[inner]].mean()), .2)
        self.assertAlmostEqual(float(done[~thread[inner]].mean()), .6, delta=.03)
        with mock.patch.object(raw_clean, 'FALSE_ALONE', (9., 10.)):                # what it is there for
            self.assertGreater(float(planes_of(suppress(frame))[1][inner][thread[inner]].mean()), .45)

        light = weave(240, 320)
        first, second = invented(light.shape, single=.03, patches=.02)
        first = first + np.where(light > .2, .35, 0.)
        gaps = xx % 20 < 2
        frame = frame_of(np.where(gaps, .02, light), np.where(gaps, 0., first), np.where(gaps, 0., second))
        done = planes_of(suppress(frame))[1][inner]
        self.assertLess(float(np.abs(done[gaps[inner]]).mean()), .05)

    def test_a_weave_is_not_taken_for_single_threads(self):
        """Where most pixels are far from their neighbours' median brightness, that is the texture itself."""
        light = weave()
        frame = frame_of(light, *invented(light.shape))
        inner = (slice(24, -24), slice(24, -24))

        def left(done):
            return float(np.hypot(*(plane[inner].std() for plane in planes_of(done)[1:])))
        with mock.patch.object(raw_clean, 'FALSE_CROWD', (9., 10.)):                # every such pixel kept
            kept = left(suppress(frame))
        self.assertLess(left(suppress(frame)), kept * .7)


def develop(frame, **options):
    """`develop_camera_raw` on a frame LibRaw would have returned, recording the steps around it."""
    calls = []
    raw = mock.MagicMock()
    raw.postprocess.side_effect = lambda **k: calls.append('LibRaw') or frame.copy()
    real = raw_clean.suppress_false_colour
    with mock.patch.object(raw_develop, '_embedded_preview', return_value=None), \
            mock.patch.object(raw_develop, 'deterministic'), \
            mock.patch.object(raw_develop, 'demosaic_options', return_value={}), \
            mock.patch.object(raw_clean, 'repair_outliers', return_value=0), \
            mock.patch.object(raw_clean, 'lift_darks', return_value=None), \
            mock.patch.object(raw_clean, 'finish', side_effect=lambda *a, **k: calls.append('finish')), \
            mock.patch.object(raw_clean, 'suppress_false_colour', side_effect=lambda image, amount, **k: (
                calls.append(('false colour', amount, k.get('half_size'))), real(image, amount, **k))[1]):
        image = raw_develop.develop_camera_raw(raw, options.pop('half_size', False), **options)
    return image, calls


class InTheDevelop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = frame_of(weave(200, 260), *invented((200, 260)))

    def test_it_runs_between_libraw_and_the_noise_step(self):
        raw_develop.stage_times()
        _, calls = develop(self.frame, false_colour=.7)
        self.assertEqual(calls, ['LibRaw', ('false colour', .7, False), 'finish'])
        self.assertIn('false colour', raw_develop.stage_times())
        _, calls = develop(self.frame, false_colour=.5, half_size=True)
        self.assertEqual(calls[1], ('false colour', .5, True))

    def test_the_function_itself_leaves_it_off_and_so_does_the_switch_for_comparisons(self):
        raw_develop.stage_times()
        plain, calls = develop(self.frame)
        self.assertEqual(calls, ['LibRaw', 'finish'])
        self.assertNotIn('false colour', raw_develop.stage_times())
        with mock.patch.dict(os.environ, TONERELAY_RAW_CLEAN='0'):
            off, calls = develop(self.frame, false_colour=.5)
        self.assertEqual(calls, ['LibRaw'])
        self.assertTrue(np.array_equal(off, plain))
        on, _ = develop(self.frame, false_colour=.5)
        self.assertFalse(np.array_equal(on, plain))


class Options(unittest.TestCase):
    def test_the_default_is_half_and_it_is_the_last_cleaning_setting(self):
        self.assertEqual(LEGACY.false_colour, raw_clean.FALSE_COLOUR)
        self.assertEqual(LEGACY.false_colour, .5)
        self.assertEqual(CLEAN_FIELDS, ('colour_noise', 'luma_noise', 'hot_pixels', 'sharpen', 'look', 'false_colour'))
        # In the options the lens correction and the AI noise reduction follow them (the develop dialog hands them on by position).
        names = tuple(field.name for field in fields(RawOptions))
        later = (*LENS_FIELDS, *SHADE_FIELDS, *COLOUR_FIELDS)       # (3.2)
        self.assertEqual(names[-len(CLEAN_FIELDS) - 4 - len(later):],
                         (*CLEAN_FIELDS, 'lens_correction', 'ai_denoise', 'distortion', 'adaptive', *later))

    def test_values_outside_the_range_are_refused(self):
        for bad in (-.1, 1.1, float('nan')):
            with self.assertRaises(ValueError):
                RawOptions(false_colour=bad)
        RawOptions(false_colour=0.)
        RawOptions(false_colour=1.)

    def state(self, raw):
        return edit_state.encode_state(replace(edit_state.EditSettings(), raw=raw))

    def test_an_edit_keeps_it_and_one_from_before_gets_the_default(self):
        chosen = replace(LEGACY, false_colour=.8)
        self.assertEqual(edit_state.decode_state(self.state(chosen)).raw, chosen)
        data = json.loads(zlib.decompress(self.state(chosen)))
        del data['settings']['raw']['false_colour']
        self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).raw, LEGACY)
        data['settings']['raw']['false_colour'] = 7
        self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).raw.false_colour, 1.)

    def test_a_stored_colour_match_keeps_its_digest_at_the_default(self):
        """It changes how colour is spread inside a few pixels, not the colours a match is fitted to."""
        from tone_relay import same_scene
        from tone_relay.film_negative import Negative
        former = replace(LEGACY, look='camera')
        digest = same_scene.decode_digest(former, Negative())
        self.assertNotEqual(same_scene.decode_digest(replace(former, false_colour=.8), Negative()), digest)
        self.assertNotEqual(same_scene.decode_digest(replace(former, false_colour=0.), Negative()), digest)


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Fixture(unittest.TestCase):
    """The X-T5 fixture through `load_photo` at preview size, with and without the step."""

    @classmethod
    def setUpClass(cls):
        from tone_relay import imaging
        cls.calls = []
        real = imaging.develop_camera_raw

        def seen(*args, **options):
            cls.calls.append(options)
            return real(*args, **options)
        with mock.patch.object(imaging, 'develop_camera_raw', seen):
            cls.on = imaging.load_photo(QA / 'X-T5.RAF', 3800, raw_options=LEGACY).image
            cls.times = raw_develop.stage_times()
            cls.off = imaging.load_photo(QA / 'X-T5.RAF', 3800, raw_options=replace(LEGACY, false_colour=0.)).image

    def lab(self, image):
        return cv2.cvtColor((image >> 8).astype(np.uint8).astype(np.float32) / 255., cv2.COLOR_RGB2Lab)

    def test_the_amount_reaches_the_develop_and_the_stage_is_timed(self):
        self.assertEqual([call['false_colour'] for call in self.calls], [.5, 0.])
        self.assertGreater(self.times['false colour'], 0)

    def test_lightness_is_the_same_and_the_colour_of_larger_things_nearly(self):
        on, off = self.lab(self.on), self.lab(self.off)
        self.assertLess(float(np.abs(on[..., 0] - off[..., 0]).mean()), .08)
        small = [cv2.resize(image, None, fx=1 / 16, fy=1 / 16, interpolation=cv2.INTER_AREA) for image in (on, off)]
        moved = np.hypot(small[0][..., 1] - small[1][..., 1], small[0][..., 2] - small[1][..., 2])
        self.assertLess(float(moved.mean()), .4)                                    # Lab units, blocks of 16 x 16
        self.assertLess(float((moved > 2.).mean()), .02)

    def test_colour_changes_less_from_pixel_to_pixel(self):
        fine = []
        for image in (self.lab(self.on), self.lab(self.off)):
            colour = image[..., 1:]
            fine.append(float(np.abs(colour - cv2.GaussianBlur(colour, (0, 0), 2.)).mean()))
        self.assertLess(fine[0], fine[1])


if __name__ == '__main__':
    unittest.main()
