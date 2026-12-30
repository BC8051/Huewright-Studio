"""3.2: 臉部立體 (tone_relay/face_form.py), more form in a face by light and shade alone (the owner wanted it on 2026-12-30, after
the samples)."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import test_shortcuts25 as keys  # noqa: E402
from tone_relay import face_form as F, one_person as P  # noqa: E402
from tone_relay.color import Color, as_float, build_cube, rgb_to_lab, srgb_to_linear  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.imaging import LUMA, load_photo, resize_photo  # noqa: E402
from tone_relay.retouch import Analysis, Retouch, analyze, has_retouch, needs_method, on_the_window, render_retouch  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
PERSON = ASSETS / 'demo_source.jpg'
MODELS = unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and PERSON.is_file(),
                             'pinned models and demo_source.jpg are staged from the source package')
FULL = Retouch(face_form=1.)


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


def stops(before, after):
    light = [np.maximum(srgb_to_linear(as_float(image)) @ LUMA, 1e-4) for image in (before, after)]
    return np.log2(light[1] / light[0])


class Settings(unittest.TestCase):
    def test_at_zero_a_record_is_what_it_was(self):
        state = EditSettings(portrait=Retouch(smooth=.4))
        self.assertNotIn('face_form', record(state)['portrait'])
        self.assertEqual(newer_features(json.loads(zlib.decompress(encode_state(state)))), newer_features({}))
        self.assertFalse(has_retouch(Retouch(), ()))

    def test_in_use_it_is_kept_and_said(self):
        state = EditSettings(portrait=replace(FULL, face_form=.45))
        packed = json.loads(zlib.decompress(encode_state(state)))
        self.assertEqual(packed['settings']['portrait']['face_form'], .45)
        self.assertEqual(decode_state(encode_state(state)).portrait, state.portrait)
        self.assertNotEqual(look_digest(state), look_digest(EditSettings()))
        for odd, kept in ((7, 1.), (-1, 0.), ('x', 0.), (float('nan'), 0.), (None, 0.)):
            packed['settings']['portrait']['face_form'] = odd
            self.assertEqual(decode_state(zlib.compress(json.dumps(packed).encode())).portrait.face_form, kept, odd)

    def test_it_names_no_method(self):
        """A photo retouched with the first steps keeps them when this slider is moved."""
        self.assertFalse(needs_method(FULL, ()))
        self.assertTrue(has_retouch(FULL, ()))
        self.assertTrue(on_the_window(replace(FULL, method=1)))
        self.assertFalse(on_the_window(Retouch(smooth=.5, method=1)))       # (as in 3.0.1, to the bit)

    def test_why_it_does_nothing(self):
        analysis = Analysis(np.empty((0, 15), np.float32), None)
        self.assertEqual(F.note(analysis), '')                              # (not looked for yet)
        image = np.full((300, 400, 3), 30000, np.uint16)
        self.assertIsNone(F.laid(image, FULL, analysis))
        self.assertIn('沒有找到', F.note(analysis))
        far = np.zeros((1, 15), np.float32)
        far[0, :4], far[0, 14] = (.5, .5, .02, .03), .9
        analysis = Analysis(far, None)
        self.assertIsNone(F.laid(image, FULL, analysis))
        self.assertIn('太小', F.note(analysis))


@MODELS
class Picture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo = load_photo(PERSON).image
        cls.small = resize_photo(cls.photo, 1100)
        cls.analysis = analyze(cls.small)
        cls.after = render_retouch(cls.small, FULL, (), cls.analysis)
        cls.form = cls.analysis.found['face_form'][1]

    def test_light_and_shade_on_the_face_only(self):
        self.assertEqual(len(self.form.reliefs), 1)
        change = stops(self.small, self.after)
        self.assertGreater(change.max(), .12)
        self.assertLess(change.min(), -.12)
        self.assertLess(np.abs(change).max(), .9)
        h, w = change.shape
        left, top, right, bottom = self.form.reliefs[0].box
        outside = np.ones((h, w), bool)
        outside[int(top * h):int(np.ceil(bottom * h)), int(left * w):int(np.ceil(right * w))] = False
        self.assertTrue(np.array_equal(self.after[outside], self.small[outside]))

    def test_the_hue_stays(self):
        a, b = (rgb_to_lab(as_float(image)) for image in (self.small, self.after))
        moved = np.any(self.small != self.after, axis=-1) & (np.hypot(a[..., 1], a[..., 2]) > .03)
        turn = np.degrees(np.arctan2(b[..., 2], b[..., 1]) - np.arctan2(a[..., 2], a[..., 1]))[moved]
        self.assertLess(np.quantile(np.abs((turn + 180) % 360 - 180), .99), .5)

    def test_eyes_and_lips_stay(self):
        import cv2
        h, w = self.small.shape[:2]
        kept = np.zeros((h, w), np.uint8)
        for ring in (*(eye for pair in self.analysis.eyes for eye in pair), *self.analysis.lips):
            if ring is not None:
                cv2.fillPoly(kept, [np.round(np.asarray(ring) * (w, h)).astype(np.int32)], 1)
        self.assertGreater(kept.sum(), 50)
        self.assertLess(np.abs(stops(self.small, self.after)[kept > 0]).max(), .12)

    def test_half_is_half_and_nothing_is_nothing(self):
        half = render_retouch(self.small, replace(FULL, face_form=.5), (), self.analysis)
        whole, less = stops(self.small, self.after), stops(self.small, half)
        shade = whole < -.1                             # (light is held back near white: a shoulder)
        np.testing.assert_allclose(less[shade], whole[shade] / 2, atol=.01)
        self.assertIs(render_retouch(self.small, Retouch(), (), self.analysis), self.small)

    def test_every_size_has_the_same_light(self):
        large = render_retouch(self.photo, FULL, (), self.analysis)
        away = np.abs(resize_photo(large, 1100).astype(int) - self.after).max(axis=-1) / 257
        self.assertLess((away > 4).mean(), .001)
        self.assertLess(np.quantile(away, .999), 2.5)

    def test_both_methods_and_beside_the_other_steps(self):
        former = render_retouch(self.small, replace(FULL, method=1), (), self.analysis)
        self.assertTrue(np.array_equal(former, self.after))
        dodge = Retouch(local_dodge=.6, smooth=.4)
        plain, both = (render_retouch(self.small, cfg, (), self.analysis) for cfg in (dodge, replace(dodge, face_form=1.)))
        change = stops(plain, both)
        self.assertGreater(change.max(), .1)
        self.assertLess(change.min(), -.1)

    def test_a_turned_photo(self):
        turned = np.ascontiguousarray(np.rot90(self.small))
        analysis = analyze(turned)
        after = np.rot90(render_retouch(turned, FULL, (), analysis), -1)
        first, second = stops(self.small, self.after), stops(self.small, after)
        there = (np.abs(first) > .05) | (np.abs(second) > .05)
        self.assertGreater(np.corrcoef(first[there], second[there])[0, 1], .8)

    def test_a_file_of_a_photo_never_opened(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'a.tif'
            Image.fromarray(np.uint8(self.small >> 8)).save(source)
            for cfg in (FULL, replace(FULL, method=1)):
                state = EditSettings(portrait=cfg)
                shown = load_photo(source, 1560).image
                files = []
                for name, analysis in (('opened', analyze(shown)), ('never', None)):
                    made = export_photo(source, Path(folder), f'{name}{cfg.method}', Formats(tiff=True), build_cube(None, 0, 0, 0, Color()), state.optics, cfg,
                                        (), analysis, state=state)
                    files.append(load_photo(next(file for file in made if Path(file).suffix.lower().startswith('.tif'))).image)
                self.assertTrue(np.array_equal(*files))
                self.assertGreater(np.abs(files[0].astype(int) - load_photo(source).image).max(), 257 * 5)

    def test_one_person_alone(self):
        pair = np.concatenate((self.small, self.small[:, ::-1]), axis=1)
        analysis = analyze(pair)
        people = P.of(analysis, pair)
        self.assertEqual(sum(person.face is not None for person in people.persons), 2)
        first, second = (person.place for person in people.persons if person.face is not None)
        middle = pair.shape[1] // 2
        cfg = P.kept(Retouch(), first, replace(Retouch(), face_form=1.))
        after = render_retouch(pair, cfg, (), analysis)
        self.assertTrue(np.array_equal(after[:, middle:], pair[:, middle:]))
        self.assertLess(stops(pair, after)[:, :middle].min(), -.1)
        everybody = render_retouch(pair, FULL, (), analysis)
        without = render_retouch(pair, P.kept(FULL, first, replace(FULL, face_form=0.)), (), analysis)
        self.assertTrue(np.array_equal(without[:, middle:], everybody[:, middle:]))
        self.assertLess(np.abs(stops(pair, without)[:, :middle]).max(), .06)


class Panel(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, wait, close_window, setUp = keys.Window.settled, keys.Window.wait, keys.Window.close_window, keys.Window.setUp

    @MODELS
    def test_the_slider_its_note_and_undo(self):
        w = self.w                                                          # (a photo with nobody on it)
        w._navigate(2) if hasattr(w, '_navigate') else w.pages.setCurrentIndex(2)
        self.assertTrue(w.form_note.isHidden())
        w.retouch_knobs['face_form'].slider.setValue(60)
        self.wait(lambda: w.current.portrait.face_form == .6, 'the slider')
        self.wait(lambda: w.current.analysis is not None and not w.form_note.isHidden(), 'the note')
        self.settled()
        self.assertIn('臉部立體不會作用', w.form_note.text())
        w._finish_drag_edit()
        w._undo()
        self.settled()
        self.assertEqual(w.current.portrait.face_form, 0.)
        self.assertTrue(w.form_note.isHidden())


if __name__ == '__main__':
    unittest.main()
