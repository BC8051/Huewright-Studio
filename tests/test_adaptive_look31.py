"""The RAW look 自適應色彩 (adaptive_tone, 3.1): tone and colour chosen for one photo."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock
from zlib import compress, decompress

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2
import numpy as np

from test_noise_sliders25 import Sliders
from test_raw_look25 import camera_preview, develop, grey_frame
from tone_relay import adaptive_tone, edit_state, raw_develop, same_scene
from tone_relay.color import rgb_to_lab
from tone_relay.film_negative import Negative
from tone_relay.imaging import load_photo
from tone_relay.raw_engine import LEGACY, RawOptions

QA = Path(os.environ.get('TR_RAW_QA', '')) if os.environ.get('TR_RAW_QA') else None
TO_PROPHOTO = raw_develop.SRGB_TO_PROPHOTO


def frame_of(rgb):
    """16-bit linear ProPhoto, as LibRaw gives it, of a linear sRGB picture."""
    return np.rint(np.clip(rgb @ TO_PROPHOTO.T, 0, 1) * 65535).astype(np.uint16)


def lightness(pixels):
    return rgb_to_lab(pixels.astype(np.float32) / 65535)[..., 0] * 100


def against_the_light(height=600, width=900):
    """(linear sRGB, subject matte): a bright sky, a dark ground, and somebody darker than both the sky and the middle."""
    rng = np.random.default_rng(4)
    rgb = np.empty((height, width, 3), np.float64)
    rgb[:height // 2] = np.linspace(.62, .40, height // 2)[:, None, None] * (.86, .96, 1.12)
    rgb[height // 2:] = (.10, .11, .06)
    subject = np.zeros((height, width), np.float32)
    subject[150:560, 360:540] = 1
    rgb[subject > 0] = (.030, .024, .020)
    return rgb * rng.normal(1, .02, (height, width, 1)), subject


def found(subject=None, sky=None):
    def find(picture):
        size = picture.shape[1::-1]
        return tuple(None if plane is None else cv2.resize(plane, size, interpolation=cv2.INTER_AREA) for plane in (subject, sky))
    return mock.patch.object(adaptive_tone, '_find', side_effect=find)


class Look(unittest.TestCase):
    def setUp(self):
        self.rgb, self.subject = against_the_light()
        self.frame = frame_of(self.rgb)
        light = self.rgb @ np.array([.2126729, .7151522, .0721750])
        self.preview = camera_preview(np.clip(light, 0, 1))

    def test_strength_0_is_the_standard_look_pixel_for_pixel(self):
        standard = develop(self.frame, self.preview, look='standard')
        with mock.patch.object(adaptive_tone, 'plan', side_effect=AssertionError('nothing to look at')):
            np.testing.assert_array_equal(develop(self.frame, self.preview, look='adaptive', adaptive=0.), standard)
            np.testing.assert_array_equal(develop(self.frame, self.preview, look='standard', adaptive=2.), standard)

    def test_somebody_against_the_light_is_lifted_and_the_sky_comes_down(self):
        with found(self.subject), mock.patch.object(raw_develop, '_balance_stops', return_value=0.):      # (nothing clipped)
            plain, shown = (lightness(develop(self.frame, self.preview, look=look)) for look in ('standard', 'adaptive'))
        inside = self.subject > 0
        self.assertGreater(shown[inside].mean() - plain[inside].mean(), 5)
        self.assertLess(shown[inside].mean() - plain[inside].mean(), 22)
        self.assertLess(shown[:120].mean(), plain[:120].mean() - .5)
        self.assertGreater(shown[:120].mean(), shown[inside].mean() + 15)         # the scene keeps its order

    def test_the_strength_is_a_scale(self):
        with found(self.subject):
            half, whole, double = (lightness(develop(self.frame, self.preview, look='adaptive', adaptive=amount))[self.subject > 0].mean()
                                   for amount in (.5, 1., 2.))
        self.assertLess(half, whole)
        self.assertLess(whole, double)

    def test_no_halo_at_the_edge_of_the_subject(self):
        """The ground beside the subject is as light as the ground far from it."""
        with found(self.subject):
            shown = lightness(develop(self.frame, self.preview, look='adaptive'))
        beside, far = shown[400:540, 546:552].mean(), shown[400:540, 700:800].mean()
        self.assertLess(abs(beside - far), 3.5)

    def test_grey_stays_grey_and_black_black(self):
        frame = grey_frame(np.clip(self.rgb[..., 1], 0, 1))
        frame[-60:] = 0
        with found():
            shown = develop(frame, self.preview, look='adaptive', adaptive=2.).astype(np.int64)
        self.assertLessEqual(np.ptp(shown, axis=2).max(), 16)
        self.assertLess(shown[-60:].max(), 400)

    def test_what_the_sensor_clipped_stays_white(self):
        rgb = self.rgb.copy()
        rgb[40:160, 60:260] = 1.
        frame = frame_of(rgb)
        with found(self.subject, np.r_[np.ones((300, 900), np.float32), np.zeros((300, 900), np.float32)]), \
                mock.patch.object(raw_develop, '_balance_stops', return_value=0.):
            shown = lightness(develop(frame, self.preview, look='adaptive', adaptive=2.))
        self.assertGreater(shown[60:140, 80:240].min(), 94)

    def test_what_the_sensor_clipped_gets_no_colour_the_standard_look_does_not_show(self):
        """Tester B, Z6 III: glints on leaves that 'standard' shows white came out yellow."""
        rgb = self.rgb.copy()
        rgb[40:160, 60:260] = (1., .97, .55)                            # red and green at the limit
        with found(), mock.patch.object(raw_develop, '_balance_stops', return_value=0.):
            plain, shown = (develop(frame_of(rgb), self.preview, look=look, adaptive=2.)[60:140, 80:240].astype(np.float64)
                            for look in ('standard', 'adaptive'))
        spread = [np.median(np.ptp(picture, axis=2)) for picture in (plain, shown)]
        self.assertLess(spread[1], spread[0] * 1.35 + 200)

    def test_night_stays_night(self):
        rng = np.random.default_rng(6)
        light = .004 * rng.lognormal(0, .2, (600, 900))
        light[280:300, 440:460] = .5
        with found():
            plain, shown = (lightness(develop(grey_frame(light), camera_preview(light), look=look)) for look in ('standard', 'adaptive'))
        self.assertLess(np.median(shown), np.median(plain) + 6)

    def test_the_lift_is_held_back_at_high_iso(self):
        small = self.rgb[::3, ::3].astype(np.float32)
        x, y = raw_develop._tone_curve(self.frame, self.preview, None, 'standard')
        tables = raw_develop._look_tables(x, y)
        picture = np.zeros((*small.shape[:2], 3), np.uint8) + 90
        with found():
            low, high = (adaptive_tone.plan(small, picture, tables, -1., iso, 1.) for iso in (100., 25600.))
        self.assertAlmostEqual(float(low.most.max()), adaptive_tone.LIFT_MOST, 5)
        self.assertAlmostEqual(float(high.most.max()), adaptive_tone.LIFT_NOISY, 5)

    def test_the_half_size_frame_gets_the_same_look(self):
        """The preview is developed at half size: the same gains, place by place."""
        half = np.rint(self.frame.reshape(300, 2, 450, 2, 3).mean((1, 3))).astype(np.uint16)
        with found(self.subject):
            full = develop(self.frame, self.preview, look='adaptive')
            small = develop(half, self.preview, look='adaptive')
        apart = np.abs(lightness(full).reshape(300, 2, 450, 2).mean((1, 3)) - lightness(small))
        self.assertLess(np.quantile(apart, .99), 1.2)

    def test_every_stripe_knows_its_place(self):
        plan = adaptive_tone.Plan(*(np.random.default_rng(n).normal(size=(40, 60)).astype(np.float32) for n in range(3)), None, None, None)
        rows = adaptive_tone.Rows(plan, (511, 700))
        whole = rows.at(0, 511)
        for plane, parts in zip(whole, zip(*(rows.at(start, min(start + 32, 511)) for start in range(0, 511, 32)))):
            np.testing.assert_array_equal(plane, np.vstack(parts))

    def test_a_tiny_and_an_odd_frame(self):
        for height, width in ((24, 40), (9, 500), (500, 9)):
            frame = np.full((height, width, 3), 9000, np.uint16)
            with found():
                shown = develop(frame, None, look='adaptive')
            self.assertEqual(shown.shape, frame.shape)

    def test_a_network_that_cannot_run_is_left_out(self):
        with mock.patch.object(adaptive_tone.ai_masks, '_u2net', side_effect=RuntimeError('no memory')), \
                self.assertLogs('tone_relay.adaptive_tone', 'WARNING') as log:
            shown = develop(self.frame, self.preview, look='adaptive')
        self.assertEqual(len(log.output), 2)
        self.assertTrue(np.isfinite(shown.astype(float)).all())
        self.assertFalse(np.array_equal(shown, develop(self.frame, self.preview, look='standard')))

    def test_the_networks_run_once_for_a_picture(self):
        adaptive_tone._kept.clear()
        matte = np.zeros((320, 320), np.float32)
        with mock.patch.object(adaptive_tone.ai_masks, '_u2net', return_value=matte) as net:
            for amount in (1., .5, 1.5):
                develop(self.frame, self.preview, look='adaptive', adaptive=amount)
        self.assertEqual(net.call_count, 2)
        adaptive_tone._kept.clear()


def record(state):
    return json.loads(decompress(edit_state.encode_state(state)))['settings']


def read(data):
    return edit_state.decode_state(compress(json.dumps({'version': 1, 'settings': data}).encode()))


class Records(unittest.TestCase):
    def test_the_strength_is_stored_only_where_it_was_changed(self):
        self.assertNotIn('adaptive', record(edit_state.EditSettings())['raw'])
        chosen = edit_state.EditSettings(raw=replace(LEGACY, look='adaptive', adaptive=1.4))
        stored = record(chosen)
        self.assertEqual(stored['raw']['adaptive'], 1.4)
        self.assertEqual(read(stored).raw, chosen.raw)
        stored['raw'].pop('adaptive')
        self.assertEqual(read(stored).raw, replace(LEGACY, look='adaptive'))

    def test_a_bad_strength_does_not_cost_the_record(self):
        stored = record(edit_state.EditSettings(raw=replace(LEGACY, look='adaptive', sharpen=.9)))
        for bad, held in ((7, 2.), (-1, 0.)):
            stored['raw']['adaptive'] = bad
            self.assertEqual(read(stored).raw, replace(LEGACY, look='adaptive', sharpen=.9, adaptive=held))
        for bad in (-.1, 2.1, float('nan')):
            with self.assertRaises(ValueError):
                RawOptions(adaptive=bad)

    def test_an_older_build_is_told(self):
        self.assertEqual(edit_state.feature_levels(edit_state.EditSettings(raw=replace(LEGACY, look='adaptive'))), {'look': 2})
        self.assertEqual(edit_state.feature_levels(edit_state.EditSettings()), {})

    def test_the_digest_of_a_match_made_before_holds(self):
        self.assertEqual(same_scene.decode_digest(LEGACY, Negative()),
                         same_scene.decode_digest(replace(LEGACY, adaptive=1.), Negative()))
        looks = [replace(LEGACY, look='adaptive'), replace(LEGACY, look='adaptive', adaptive=.5), LEGACY]
        self.assertEqual(len({same_scene.decode_digest(raw, Negative()) for raw in looks}), 3)


@unittest.skipUnless(QA and (QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Photo(unittest.TestCase):
    def test_a_real_photo_and_its_negative(self):
        path = QA / 'X-T5.RAF'
        plain, shown = (load_photo(path, 900, raw_options=replace(LEGACY, look=look)).image for look in ('standard', 'adaptive'))
        self.assertGreater(np.abs(lightness(shown) - lightness(plain)).mean(), 1)
        self.assertLess((shown == 65535).all(-1).mean(), .02)
        negative = Negative('color')
        np.testing.assert_array_equal(load_photo(path, 500, raw_options=replace(LEGACY, look='adaptive'), negative=negative).image,
                                      load_photo(path, 500, negative=negative).image)


@unittest.skipUnless(QA and (QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Window(unittest.TestCase):
    """編輯 › 細節 › 顯影風格 › 自適應色彩 and its 自適應強度."""
    # (the window of the slider tests, without their tests)
    setUpClass = classmethod(Sliders.setUpClass.__func__)
    setUp, close_window, wait, settled, open_raw, let_go_at = (
        Sliders.setUp, Sliders.close_window, Sliders.wait, Sliders.settled, Sliders.open_raw, Sliders.let_go_at)

    def test_the_strength_is_there_with_the_look_and_every_step_can_be_undone(self):
        w = self.w
        with found():
            self.open_raw()
            knob, looks = w.adaptive_knob, w.look_combo
            self.assertTrue(knob.isHidden())
            standard = w.current.photo.image
            looks.setCurrentIndex(looks.findData('adaptive'))
            looks.activated.emit(looks.currentIndex())
            self.settled()
            self.assertEqual((w.current.raw.look, w.current.raw.adaptive), ('adaptive', 1.))
            self.assertFalse(knob.isHidden())
            self.assertEqual(knob.value, 100)
            shown = w.current.photo.image
            self.assertFalse(np.array_equal(shown, standard))
            self.let_go_at(knob, 0)
            self.settled()
            self.assertEqual(w.current.raw.adaptive, 0.)
            np.testing.assert_array_equal(w.current.photo.image, standard)
            w._undo()
            self.settled()
            self.assertEqual((w.current.raw.adaptive, knob.value), (1., 100))
            np.testing.assert_array_equal(w.current.photo.image, shown)
            # Another look takes the strength with it: the photo is not left marked as edited.
            self.let_go_at(knob, 160)
            self.settled()
            looks.setCurrentIndex(looks.findData('standard'))
            looks.activated.emit(looks.currentIndex())
            self.settled()
            self.assertEqual(w.current.raw, LEGACY)
            self.assertTrue(knob.isHidden())
            for _ in range(3):
                w._undo()
            self.settled()
            self.assertEqual(w.current.raw.look, 'standard')
            self.assertTrue(knob.isHidden())


if __name__ == '__main__':
    unittest.main()
