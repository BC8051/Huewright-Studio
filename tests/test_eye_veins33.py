"""3.3: 眼白血絲 (tone_relay/eye_veins.py): the red vessels on the white of the eye go, everything else stays.

The eyes here are drawn (no photo is in the repository): skin, an opening with a white that is darker towards its rim, an
iris with a pattern, lashes across the white, a pink corner, a glint. Measured on photos: docs in the report of 3.3."""
from dataclasses import replace
import json
import unittest
import zlib

import cv2
import numpy as np

import test_shortcuts25 as keys
from tone_relay import copy_settings, edit_state, eye_veins
from tone_relay.color import linear_to_srgb, srgb_to_linear
from tone_relay.imaging import resize_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.imaging import Optics
from tone_relay.color import Color
from tone_relay.retouch import Analysis, Retouch, Stroke, has_retouch, needs_method, render_retouch

SIZE = 640, 900          # height, width of the drawn photo; the eye's iris has a radius of 80
CENTRE, RADIUS = np.array((450., 320.)), 80.
ANGLES = np.linspace(np.pi, -np.pi, 17)[:-1]


def outline():
    """The opening, from the outer corner over the upper lid to the inner corner (index 8) and back."""
    x, y = np.cos(ANGLES), np.sin(ANGLES)
    return CENTRE + np.stack((x * 230, -np.sign(y) * np.abs(y) ** 1.3 * 82 + 6), axis=1)


def layer(draw, scale=4):
    big = np.zeros((SIZE[0] * scale, SIZE[1] * scale), np.uint8)
    draw(big, lambda points: np.round((np.asarray(points, float) + .5) * scale).astype(np.int32), scale)
    return cv2.resize(big, SIZE[::-1], interpolation=cv2.INTER_AREA).astype(np.float32)[..., None] / 255.


def vessel(points, width):
    return layer(lambda big, at, s: cv2.polylines(big, [at(points)], False, 255, round(width * s), cv2.LINE_AA))


def bent(start, end, bow=8.):
    t = np.linspace(0, 1, 30)[:, None]
    line = np.array(start) + t * (np.array(end) - np.array(start))
    return line + np.sin(t * np.pi * 2.5) * (0, bow)


VESSELS = ((bent((290, 330), (352, 312)), 3.2), (bent((300, 350), (345, 352), 5.), 2.4), (bent((560, 340), (610, 325), 5.), 3.))


def eye(vessels=1., lashes=False, noise=0., lens=None, flush=0.):
    """(photo, cover of the vessels) of a drawn eye."""
    y, x = np.mgrid[:SIZE[0], :SIZE[1]].astype(np.float32)
    away = np.hypot(x - CENTRE[0], y - CENTRE[1])
    photo = np.zeros((*SIZE, 3), np.float32) + (.60, .37, .27)
    white = np.array((.76, .72, .69)) * (1 - .35 * (np.abs(x - CENTRE[0]) / 240) ** 2 - .25 * (np.abs(y - CENTRE[1]) / 90) ** 2)[..., None]
    corner = np.clip((x - 635) / 14, 0, 1)[..., None]
    white = white * (1 - corner) + np.array((.62, .30, .28)) * corner
    open_ = layer(lambda big, at, s: cv2.fillPoly(big, [at(outline())], 255, cv2.LINE_AA))
    cover = np.zeros((*SIZE, 1), np.float32)
    for points, width in VESSELS:
        cover = np.maximum(cover, vessel(points, width))
    white = white * np.exp2(-.5 * vessels * cover * (.22, 1., .85))
    if flush:               # the red around a strong vessel
        spot = np.exp(-.5 * ((x - 322) ** 2 + (y - 322) ** 2) / 11 ** 2)[..., None]
        white = white * np.exp2(-flush * spot * (.10, 1., .9))
    size = RADIUS * (1.35 if lens is not None else 1.)
    turn = np.arctan2(y - CENTRE[1], x - CENTRE[0])
    colour = np.array((.10, .055, .03) if lens is None else lens) * (1 + .5 * np.sin(turn * 24))[..., None]
    colour = np.where((away < 28)[..., None], .008, colour)
    iris = np.clip(size - away + .5, 0, 1)[..., None]
    ball = white * (1 - iris) + colour * iris
    ball += np.clip(9 - np.hypot(x - 330, y - 300), 0, 1)[..., None]           # a glint on the white
    photo = photo * (1 - open_) + ball * open_
    if lashes:
        hairs = np.zeros((*SIZE, 1), np.float32)
        for k in range(9):
            hairs = np.maximum(hairs, vessel(bent((262 + 9 * k, 262), (276 + 9 * k, 318), 2.), 2.2))
        photo = photo * (1 - .93 * hairs)
    photo = linear_to_srgb(np.clip(photo, 0, 1))
    if noise:
        photo = photo + np.random.default_rng(3).normal(0, noise, photo.shape)
    return (np.clip(photo, 0, 1) * 65535).round().astype(np.uint16), cover[..., 0]


def analysis(eyes=True, scale=1.):
    size = np.array(SIZE[::-1], float)
    found = ((tuple((CENTRE + .5) / size), RADIUS / size[0], tuple(map(tuple, (outline() + .5) / size))),) if eyes else ()
    return Analysis(np.empty((0, 15), np.float32), None, found={'eyes': (1560, found)})


def levels(a, b):
    return np.abs(a.astype(np.float32) - b.astype(np.float32)).max(axis=-1) / 257.


class Vessels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clean, cls.cover = eye(0.)
        cls.photo, _ = eye(1.)
        cls.done = render_retouch(cls.photo, Retouch(eye_veins=1.), (), analysis())

    def left(self, picture, clean=None, photo=None):
        """How much of the vessels' contrast is left in green, over the vessels."""
        clean, photo = self.clean if clean is None else clean, self.photo if photo is None else photo
        on = self.cover > .5
        lost = (clean.astype(float) - photo)[..., 1][on]
        return float(((clean.astype(float) - picture)[..., 1][on] * lost).sum() / (lost * lost).sum())

    def test_they_go_and_nothing_else_does(self):
        self.assertLess(self.left(self.done), .15)
        half = render_retouch(self.photo, Retouch(eye_veins=.5), (), analysis())
        self.assertAlmostEqual(self.left(half), .5 + self.left(self.done) / 2, delta=.02)
        away = cv2.dilate(np.uint8(self.cover > 0), np.ones((15, 15), np.uint8)) == 0
        np.testing.assert_array_equal(self.done[away], self.photo[away])                    # iris, lids, corner, glint, white
        shade = [cv2.GaussianBlur(p.astype(np.float32) @ np.float32((.2126, .7152, .0722)), (0, 0), 14) / 257.
                 for p in (self.clean, self.done)]
        self.assertLess(np.abs(shade[0] - shade[1]).max(), 1.)

    def test_an_eye_without_vessels_is_left_alone(self):
        for picture in (self.clean, eye(0., lashes=True)[0], eye(0., noise=.012)[0], eye(0., lens=(.05, .10, .30))[0],
                        eye(0., lens=(.45, .08, .08))[0], eye(0., lashes=True, lens=(.30, .10, .32))[0]):
            found = render_retouch(picture, Retouch(eye_veins=1.), (), analysis())
            self.assertIs(found, picture)                                                   # not even copied

    def test_lashes_across_them_stay(self):
        photo, clean = (eye(v, lashes=True)[0] for v in (1., 0.))
        done = render_retouch(photo, Retouch(eye_veins=1.), (), analysis())
        self.assertLess(self.left(done, clean, photo), .4)              # (under the lashes some of it is left)
        dark = (levels(clean, self.clean) > 60) & (self.cover < .05)
        self.assertGreater(np.count_nonzero(dark), 300)
        self.assertLess(np.quantile(levels(done, photo)[dark], .99), 4)

    def test_a_strong_vessel_with_red_around_it_goes_as_well(self):
        # Its red was no longer "white": it made a hole in the white, and the clearest vessel was the one that stayed.
        photo, clean = (eye(v, flush=.9)[0] for v in (1.6, 0.))
        done = render_retouch(photo, Retouch(eye_veins=1.), (), analysis())
        x = np.arange(SIZE[1])[None]
        on = (self.cover > .5) & (x < 360) & (np.arange(SIZE[0])[:, None] < 340)             # (the one through the spot)
        lost = (clean.astype(float) - photo)[..., 1][on]
        self.assertLess(((clean.astype(float) - done)[..., 1][on] * lost).sum() / (lost * lost).sum(), .45)

    def test_grain_stays_on_the_white(self):
        photo, clean = (eye(v, noise=.008)[0] for v in (1., 0.))
        done = render_retouch(photo, Retouch(eye_veins=1.), (), analysis())
        self.assertLess(self.left(done, clean, photo), .35)

    def test_too_small_closed_or_no_eye(self):
        small = resize_photo(self.photo, 120)
        self.assertIs(render_retouch(small, Retouch(eye_veins=1.), (), analysis()), small)
        self.assertIs(render_retouch(self.photo, Retouch(eye_veins=1.), (), analysis(eyes=False)), self.photo)
        dark = (self.photo // 40).astype(np.uint16)
        self.assertIs(render_retouch(dark, Retouch(eye_veins=1.), (), analysis()), dark)

    def test_turned_and_mirrored(self):
        done = levels(self.done, self.photo) > 3
        size = np.array(SIZE[::-1], float)
        (centre, radius, points), = analysis().found['eyes'][1]
        for turn in (lambda a: np.rot90(a), lambda a: a[:, ::-1]):
            photo = np.ascontiguousarray(turn(self.photo))
            if photo.shape == self.photo.shape:
                move = lambda p: (1 - p[0], p[1])                                            # noqa: E731
            else:
                move = lambda p: (p[1], 1 - p[0])                                            # noqa: E731
            own = analysis()
            own.found['eyes'] = 1560, ((move(centre), radius * size[0] / photo.shape[1], tuple(map(move, points))),)
            other = levels(render_retouch(photo, Retouch(eye_veins=1.), (), own), photo) > 3
            both, either = (done_ := turn(done)) & other, done_ | other
            self.assertGreater(both.sum() / either.sum(), .8)

    def test_a_large_eye_is_looked_at_smaller_and_done_at_its_size(self):
        big = cv2.resize(self.photo, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        done = render_retouch(big, Retouch(eye_veins=1.), (), analysis())
        self.assertLess(self.left(cv2.resize(done, SIZE[::-1], interpolation=cv2.INTER_AREA)), .2)


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo, _ = eye(1.)

    def test_both_methods_and_with_other_steps(self):
        found = analysis()
        one, two = (render_retouch(self.photo, Retouch(eye_veins=.7, method=method), (), found) for method in (1, 2))
        np.testing.assert_array_equal(one, two)
        # Together with a step that goes over the whole photo: the same vessels, taken out before it.
        light = render_retouch(self.photo, Retouch(shine=.0, eye_light=1e-9, eye_veins=.7), (), found)
        self.assertLessEqual(np.abs(light.astype(int) - two.astype(int)).max(), 1)
        spot = Stroke('dodge', ((.2, .2),), .02, .5)
        brushed = render_retouch(self.photo, Retouch(eye_veins=.7), (spot,), found)
        region = np.s_[250:400, 270:640]
        np.testing.assert_array_equal(brushed[region], two[region])

    def test_the_drag_and_the_full_size_frame(self):
        found = analysis()
        colour = (None, .65, .85, .4, Color(), None)
        full = PreviewRenderer(scopes=False).render(self.photo, colour, Optics(), Retouch(eye_veins=1.), (), found)[0]
        np.testing.assert_array_equal(full, render_retouch(self.photo, Retouch(eye_veins=1.), (), found))
        np.testing.assert_array_equal(full, render_retouch(self.photo.copy(), Retouch(eye_veins=1.), (), analysis()))
        self.assertEqual(eye_veins.note(found, SIZE[1], SIZE[1]), '')

    def test_a_smaller_preview_shows_what_the_full_size_gets(self):
        full = render_retouch(self.photo, Retouch(eye_veins=1.), (), analysis())
        small = resize_photo(self.photo, 600)
        shown, meant = render_retouch(small, Retouch(eye_veins=1.), (), analysis()), resize_photo(full, 600)
        self.assertGreater((levels(meant, small) > 4).sum(), 60)
        self.assertLess((levels(shown, meant) > 6).mean(), .001)

    def test_notes(self):
        self.assertEqual(eye_veins.note(Analysis(np.empty((0, 15)), None), 900, 900), '')    # not looked for yet
        self.assertIn('沒有找到張開的眼睛', eye_veins.note(analysis(eyes=False), 900, 900))
        self.assertIn('太小', eye_veins.note(analysis(), 60, 120))
        found = analysis()
        eye_veins.vessels(resize_photo(self.photo, 100), found)
        self.assertIn('100%', eye_veins.note(found, 100, 900))
        eye_veins.vessels(self.photo, found)
        self.assertEqual(eye_veins.note(found, 100, 900), '')
        found = analysis()
        clean = eye(0.)[0]
        eye_veins.vessels(clean, found)
        self.assertIn('沒有找到血絲', eye_veins.note(found, 900, 900))


class Records(unittest.TestCase):
    @staticmethod
    def stored(**portrait):
        return edit_state.encode_state(edit_state.EditSettings(portrait=Retouch(**portrait)))

    def test_left_out_at_nothing(self):
        for portrait in ({}, dict(smooth=.4), dict(smooth=.4, method=1)):
            data = json.loads(zlib.decompress(self.stored(**portrait)))['settings']
            self.assertNotIn('eye_veins', data['portrait'])
            self.assertNotIn('eye_veins', data.get('features', {}))
        self.assertEqual(edit_state.decode_state(self.stored(smooth=.4)).portrait.eye_veins, 0.)

    def test_stored_and_told_to_an_earlier_build(self):
        notes = {}
        state = edit_state.decode_state(self.stored(eye_veins=.6), notes)
        self.assertEqual((state.portrait, notes), (Retouch(eye_veins=.6), {}))
        self.assertEqual(edit_state.feature_levels(state), {'eye_veins': 1})
        self.assertNotIn('method', json.loads(zlib.decompress(self.stored(eye_veins=.6)))['settings']['portrait'])
        both = edit_state.decode_state(self.stored(eye_veins=.6, smooth=.2, method=1)).portrait
        self.assertEqual((both.method, both.eye_veins), (1, .6))
        self.assertTrue(has_retouch(Retouch(eye_veins=.1), ()) and not needs_method(Retouch(eye_veins=.1), ()))

    def test_values_that_make_no_sense(self):
        data = json.loads(zlib.decompress(self.stored(eye_veins=.6)))
        for value, meant in (('x', 0.), (None, 0.), (True, 0.), ([.5], 0.), (float('nan'), 0.), (-1, 0.), (7, 1.), (1, 1.)):
            data['settings']['portrait']['eye_veins'] = value
            self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).portrait.eye_veins, meant)

    def test_copied_with_the_portrait(self):
        source = edit_state.EditSettings(portrait=Retouch(eye_veins=.6))
        self.assertEqual(copy_settings.modified(source), {'portrait'})
        got = copy_settings.chosen(source, edit_state.EditSettings(), {'portrait'})
        self.assertEqual(got['portrait'].eye_veins, .6)


class Panel(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.show(0)
        self.settled()

    def test_the_slider_its_undo_and_its_note(self):
        w = self.w
        knob = w.retouch_knobs['eye_veins']
        self.assertEqual((knob.value, knob.default, knob.slider.minimum(), knob.slider.maximum()), (0, 0, 0, 100))
        self.assertTrue(w.veins_note.isHidden())
        w.current.analysis = analysis(eyes=False)               # (no face on the drawn photo of these tests)
        w.current.portrait = replace(w.current.portrait)
        knob.slider.setValue(60)
        self.assertEqual(w.current.portrait.eye_veins, .6)
        self.wait(lambda: not w.preview_running and not w.live_running, 'the preview')
        w._sync_veins_note()
        self.assertFalse(w.veins_note.isHidden())
        self.assertIn('沒有找到張開的眼睛', w.veins_note.text())
        w._undo()
        self.assertEqual((w.current.portrait.eye_veins, knob.value), (0., 0))
        self.assertTrue(w.veins_note.isHidden())


if __name__ == '__main__':
    unittest.main()
