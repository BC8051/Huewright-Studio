"""3.2: 眼影、眼線、睫毛、虹膜顏色 (eye_look.py, eye_look_panel.py)."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402

import test_shortcuts25 as keys  # noqa: E402
from tone_relay import copy_settings, eye_look as K, eye_look_panel as panel, i18n, one_person as P  # noqa: E402
from tone_relay.color import Color, as_float, build_cube, linear_to_lab, linear_to_srgb, srgb_to_linear, to_u16  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, newer_features  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import Optics, load_photo, resize_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import EYE_LOOK, Analysis, Retouch, analyze, needs_method, on_the_window, render_retouch  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets'
PERSON = ASSETS / 'demo_source.jpg'
MODELS = unittest.skipUnless((ASSETS / 'portrait.onnx').is_file() and PERSON.is_file(), 'the pinned models are staged from the source package')
ALL = dict(eye_shadow=.8, eye_liner=.9, eye_lashes=.7, iris_tint=.8)


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


def drawn(length=200., shut=False, skin=(.55, .36, .27), light=1.):
    """(image, Analysis with its eyes known) of an eye drawn in flat colours, `length` pixels long, on skin with a fold, a shade
    from left to right and some grain."""
    h, w = round(1.9 * length), round(2.4 * length)
    y, x = np.mgrid[:h, :w].astype(np.float32)
    u, v = (x - 1.2 * length) / length, (y - 1.15 * length) / length
    curve = (.03 if shut else .16) * (1 - (2 * K.X) ** 2)
    upper, lower = np.where(np.abs(K.X) < .5, -curve, 0.), np.where(np.abs(K.X) < .5, .0 if shut else .10 * (1 - (2 * K.X) ** 2), 0.)
    top, bottom = np.interp(u, K.X, upper), np.interp(u, K.X, lower)
    grain = 1 + .05 * np.random.default_rng(2).normal(size=(h, w)).astype(np.float32)
    rgb = np.array(skin, np.float32) * (light * (1 + .35 * u) * grain)[..., None]
    inside = (v > top) & (v < bottom) & (np.abs(u) < .5)
    rgb[inside] = np.float32((.70, .70, .68)) * light
    away = np.hypot(u, v + .02) / .15
    ring = inside & (away < 1)
    rgb[ring] = (np.float32((.10, .055, .03)) * (1 + .3 * np.sin(24 * np.arctan2(v, u)))[..., None])[ring] * light
    rgb[inside & (away < .36)] = .004
    glint = inside & (np.hypot(u - .05, v + .07) < .02)
    rgb[glint] = 1.
    rgb[(np.abs(v - top) < .012) & (np.abs(u) < .5)] = .01
    image = to_u16(linear_to_srgb(np.clip(rgb, 0, 1)))
    place = lambda a, b: ((1.2 * length + a * length) / w, (1.15 * length + b * length) / h)        # noqa: E731
    eye = K.Eye(0, 1, place(-.5, 0), place(.5, 0), (0., 1.), upper - .012, np.maximum(lower, upper + .03), np.full(len(K.X), -.52),
                None if shut else (0., -.02, .15), shut)
    analysis = Analysis(np.array([[.1, .1, .8, .8, *[0.] * 11]], np.float32), None)
    analysis.found['eye_look'] = 1e9, K.Eyes((eye,))
    return image, analysis, (u, v, inside, ring, away, glint)


def painted(image, analysis, **settings):
    return K.paint(image.copy(), image, Retouch(**settings), analysis)


def changed(first, second):
    return np.abs(first.astype(np.int32) - second).max(-1) > 4 * 257


class Settings(unittest.TestCase):
    def test_a_photo_without_it_has_the_record_of_before(self):
        self.assertEqual(set(EYE_LOOK), set(K.NAMES))
        for portrait in (Retouch(), Retouch(smooth=.3)):
            data = record(EditSettings(portrait=portrait))
            self.assertFalse(set(K.NAMES) & set(data['portrait']))
            self.assertNotIn('eye_look', data.get('features', {}))
        self.assertFalse(needs_method(Retouch(**ALL), ()))
        self.assertTrue(on_the_window(Retouch(eye_lashes=.1)))
        self.assertFalse(K.used(Retouch(eye_shadow_colour=.3)))

    def test_stored_and_read(self):
        colour = K.packed((.2, .4, 1.))
        cfg = Retouch(**ALL, eye_shadow_colour=colour, eye_shadow_size=.9, eye_liner_length=0., eye_right_off=1.)
        data = record(EditSettings(portrait=cfg))
        self.assertEqual(data['features']['eye_look'], 1)
        self.assertNotIn('iris_colour', data['portrait'])           # (left at its default)
        self.assertEqual(decode_state(encode_state(EditSettings(portrait=cfg))).portrait, cfg)
        self.assertEqual(newer_features(data), {})
        data['portrait'].update(eye_shadow=7, eye_liner='x', iris_tint=float('inf') if False else True, eye_shadow_size=None)
        read = decode_state(zlib.compress(json.dumps({**json.loads(zlib.decompress(encode_state(EditSettings()))), 'settings': data}).encode())).portrait
        self.assertEqual((read.eye_shadow, read.eye_liner, read.iris_tint, read.eye_shadow_size), (1., 0., 0., .5))

    def test_a_colour_is_one_number(self):
        for rgb in ((0., 0., 0.), (1., 1., 1.), (18 / 255, 200 / 255, 77 / 255)):
            back = K.unpacked(json.loads(json.dumps(K.packed(rgb))))
            np.testing.assert_allclose(back, rgb, atol=1e-9)

    def test_one_person_and_another_photo(self):
        base, place = Retouch(eye_shadow=.4), (.25, .5)
        own = P.kept(base, place, replace(P.seen(base, place), eye_shadow=.9, eye_shadow_colour=K.packed((0., 0., 1.)), eye_left_off=1.))
        self.assertEqual({name for name, _ in dict(own.people)[place]}, {'eye_shadow', 'eye_shadow_colour', 'eye_left_off'})
        self.assertEqual(decode_state(encode_state(EditSettings(portrait=own))).portrait, own)
        only = P.kept(Retouch(), place, replace(P.seen(Retouch(), place), eye_lashes=.5))
        self.assertTrue(K.used(only))
        self.assertEqual(record(EditSettings(portrait=only))['features'].get('eye_look'), 1)
        source, target = EditSettings(portrait=Retouch(**ALL)), EditSettings()
        self.assertEqual(copy_settings.portrait_for(source.portrait, target).eye_liner, .9)


class Paint(unittest.TestCase):
    def test_powder_keeps_the_skin_a_surface(self):
        image, analysis, (u, v, inside, *_) = drawn()
        done = painted(image, analysis, eye_shadow=1., eye_shadow_colour=K.packed((.2, .3, .8)))
        lid = (np.abs(u) < .3) & (v < -.22) & (v > -.30)
        first, second = (srgb_to_linear(as_float(picture))[lid] for picture in (image, done))
        self.assertLess(second[:, 0].mean() / first[:, 0].mean(), .55)          # it is blue now
        self.assertGreater(second[:, 2].mean() / second[:, 0].mean(), 1.5 * first[:, 2].mean() / first[:, 0].mean())
        ratio = [np.std(np.log(part[:, 1] / cv2.GaussianBlur(srgb_to_linear(as_float(picture))[..., 1], (0, 0), 4)[lid]))
                 for part, picture in ((first, image), (second, done))]
        self.assertGreater(ratio[1], .8 * ratio[0])                             # and has the grain it had
        self.assertFalse(changed(image, done)[inside & (v > np.interp(u, K.X, analysis.found['eye_look'][1].eyes[0].upper) + .03)].any())
        higher = painted(image, analysis, eye_shadow=1., eye_shadow_size=1.)
        self.assertGreater(changed(image, higher).sum(), 1.3 * changed(image, painted(image, analysis, eye_shadow=1., eye_shadow_size=.1)).sum())
        self.assertFalse(changed(image, higher)[v < -.56].any())                # nothing beyond the brow

    def test_what_is_burnt_out_stays_so(self):
        image, analysis, (u, v, *_) = drawn(skin=(1.6, 1.5, 1.45))
        self.assertLess(changed(image, painted(image, analysis, eye_shadow=1.))[(image.min(-1) == 65535)].mean(), .02)

    def test_not_on_hair_nor_on_a_rim(self):
        image, analysis, (u, v, inside, *_) = drawn()
        for name, there, colour in (('dark strand', np.abs(u - .1 + .3 * (v + .3)) < .012, (.02, .015, .01)), ('fair strand', np.abs(u + .1 - .3 * (v + .3)) < .012, (.95, .80, .50)),
                                    ('pink strand', np.abs(u) < .015, (.80, .12, .35)), ('black rim', np.abs(v + .42) < .035, (.004, .004, .004))):
            with self.subTest(name):
                covered = image.copy()
                covered[there & ~inside] = to_u16(linear_to_srgb(np.float32(colour)))
                fresh = Analysis(analysis.faces, None)
                fresh.found['eye_look'] = analysis.found['eye_look']
                done = painted(covered, fresh, eye_shadow=1., eye_shadow_size=1., eye_shadow_colour=K.packed((.1, .5, .9)))
                core = cv2.erode(np.uint8(there & ~inside & (v < -.2)), np.ones((3, 3), np.uint8)) > 0
                self.assertLess(changed(covered, done)[core].mean(), .03)
                self.assertGreater(changed(covered, done)[(np.abs(u) < .3) & (v < -.2) & (v > -.34) & ~(cv2.dilate(np.uint8(there), np.ones((15, 15), np.uint8)) > 0)].mean(), .95)

    def test_the_fold_of_the_lid_is_skin(self):
        image, analysis, (u, v, inside, *_) = drawn()
        fold = (np.abs(v - np.interp(u, K.X, analysis.found['eye_look'][1].eyes[0].upper) + .09) < .012) & (np.abs(u) < .4)
        rgb = srgb_to_linear(as_float(image))
        rgb[fold] *= np.float32((.42, .34, .30))
        image = to_u16(linear_to_srgb(rgb))
        done = painted(image, analysis, eye_shadow=1., eye_shadow_colour=K.packed((.1, .3, .8)))
        part = fold & (np.abs(u) < .25)
        first, second = (srgb_to_linear(as_float(picture))[part].mean(0) for picture in (image, done))
        self.assertLess((second[0] / second[2]) / (first[0] / first[2]), .35)

    def test_the_iris_gets_a_colour_and_keeps_the_rest(self):
        image, analysis, (u, v, inside, ring, away, glint) = drawn()
        blue = painted(image, analysis, iris_tint=1., iris_colour=K.packed((.3, .5, .9)))
        lab = [linear_to_lab(srgb_to_linear(as_float(picture))) for picture in (image, blue)]
        band = ring & (away > .55) & (away < .8) & (v > -.05)
        self.assertGreater(lab[0][band][:, 2].mean(), .02)
        self.assertLess(lab[1][band][:, 2].mean(), -.04)
        self.assertGreater(lab[1][band][:, 0].mean(), lab[0][band][:, 0].mean() + .05)      # (a dark eye has to become lighter)
        self.assertGreater(np.corrcoef(lab[0][band][:, 0], lab[1][band][:, 0])[0, 1], .8)   # its pattern
        for kept in (glint & (away < 1), ring & (away < .28), inside & (away > 1.08), ~inside):
            self.assertLess(changed(image, blue)[kept].mean(), .01)

    def test_a_pale_iris_with_rings_of_other_colours(self):
        image, analysis, (u, v, inside, ring, away, glint) = drawn()
        rgb = srgb_to_linear(as_float(image))
        rays = (1 + .25 * np.sin(24 * np.arctan2(v, u)))[..., None]
        iris = ring & (away > .30) & ~glint
        rgb[iris] = (np.float32((.30, .42, .50)) * rays)[iris]
        gold = iris & ((away < .62) | (np.abs(np.arctan2(v, u)) < .5))              # a ring round the pupil and a sector to the rim
        rgb[gold] = (np.float32((.66, .54, .28)) * rays)[gold]
        image = to_u16(linear_to_srgb(np.clip(rgb, 0, 1)))
        done = painted(image, analysis, iris_tint=1., iris_colour=K.packed((.2, .3, .8)))
        lab = linear_to_lab(srgb_to_linear(as_float(done)))
        for part in (gold & (away > .34) & (away < .42), gold & (away > .34) & (away < .9), iris & ~gold & (away < .9)):
            self.assertGreater((lab[..., 2][part] < -.05).mean(), .95)              # blue, all of it
        for part in (glint, inside & (away < .24)):
            np.testing.assert_allclose(as_float(done)[part], as_float(image)[part], atol=.02)

    def test_a_wide_pupil_is_not_the_iris(self):
        size, x0, y0 = 128., -.85, -1.1
        y, x = np.mgrid[:230, :256].astype(np.float32)
        x, y = (x + .5) / size + x0, (y + .5) / size + y0
        away = np.hypot(x - .05, y + .02)
        light = np.where(away < .10, .003, np.where(away < .21, .16, .45)).astype(np.float32)
        light[(np.abs(x - .13) < .025) & (np.abs(y + .06) < .03)] = .95              # (a lamp in it, on the edge of the pupil)
        tone = np.log2(cv2.GaussianBlur(light, (0, 0), 1.) + K.FLOOR)
        lids = np.full(len(K.X), -.20), np.full(len(K.X), .20)
        iris, pupil = K._round_the_pupil(tone, size, x0, y0, np.array((.12, -.02)), .18, *lids)      # (the pupil's edge on its right)
        np.testing.assert_allclose(iris, (.05, -.02, .21), atol=.02)
        self.assertAlmostEqual(pupil, .10, delta=.02)
        tone = np.log2(np.where(away < .21, .02, .45).astype(np.float32) + K.FLOOR)
        self.assertIsNone(K._round_the_pupil(tone, size, x0, y0, np.array((.12, -.02)), .18, *lids)[0])      # a dark eye shows none

    def lashed(self, dense):
        """An eye whose lid ends .03 above a dark band, with or without lashes on it; the way from the photo to the Window."""
        image, analysis, (u, v, *_) = drawn(256.)
        eye = analysis.found['eye_look'][1].eyes[0]
        rgb = srgb_to_linear(as_float(image))
        band = np.interp(u, K.X, eye.upper)
        rgb[(v > band + .02) & (v < band + .05) & (np.abs(u) < .5)] = .008
        rgb[(v > band - .01) & (v <= band + .02) & (np.abs(u) < .5)] = (.40, .26, .20)      # the edge of the lid
        if dense:
            rgb[(v > band - .16) & (v < band + .03) & (np.abs(u) < .5) & (np.mod(u, .035) < .012)] = .02
        image = to_u16(linear_to_srgb(np.clip(rgb, 0, 1)))
        tone = np.log2(srgb_to_linear(as_float(image)) + K.FLOOR) @ np.float32((.3, .6, .1))
        view = cv2.resize(tone, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        root, thick = K._own_lashes(view, 128., -1.2, -1.15, eye.upper, False)
        analysis = Analysis(analysis.faces, None)
        analysis.found['eye_look'] = 1e9, K.Eyes((replace(eye, root=root, thick=thick),))
        return image, analysis

    def test_lashes_grow_out_of_the_dark_band(self):
        image, analysis = self.lashed(False)
        window, = K.windows(image, analysis)
        cover = K.lashes(window, 1.) > .5
        x0, y0, x1, y1 = window.box
        light = srgb_to_linear(as_float(image[y0:y1, x0:x1])).mean(axis=-1)
        roots = [light[rows.max(), columns[rows.argmax()]] for rows, columns in
                 (np.nonzero(cover & (np.abs(window.x - x) < .012)) for x in np.arange(-.36, .44, .04)) if len(rows)]
        self.assertGreater(len(roots), 15)
        self.assertLess(np.quantile(roots, .8), .05)                                 # (the lid is .26 there)
        thickness = [(cover & (np.abs(window.over - at) < .01)).sum() for at in (.03, .15)]
        self.assertGreater(thickness[0], 1.5 * thickness[1])

    def test_lashes_that_are_there_are_deepened(self):
        few, analysis = self.lashed(False)
        many, dense = self.lashed(True)
        self.assertLess(analysis.found['eye_look'][1].eyes[0].thick[20:50].max(), .2)
        self.assertGreater(np.median(dense.found['eye_look'][1].eyes[0].thick[20:50]), .8)
        drawn_ = [(K.lashes(K.windows(*pair)[0], 1.) > .5).sum() for pair in ((few, analysis), (many, dense))]
        self.assertLess(drawn_[1], .6 * drawn_[0])
        grey = many.copy()
        lashes = (as_float(many)[..., 1] < .2) & (as_float(few)[..., 1] > .4)        # those that were there
        rgb = srgb_to_linear(as_float(grey))
        rgb[lashes] = .06
        grey = to_u16(linear_to_srgb(rgb))
        done = painted(grey, dense, eye_lashes=1.)
        self.assertLess(np.median(srgb_to_linear(as_float(done))[lashes]), .035)

    def test_a_closed_eye(self):
        image, analysis, (u, v, *_) = drawn(shut=True)
        np.testing.assert_array_equal(painted(image, analysis, iris_tint=1.), image)
        self.assertTrue(changed(image, painted(image, analysis, eye_shadow=1.))[(np.abs(u) < .3) & (v < -.08) & (v > -.15)].mean() > .95)
        lashes = changed(image, painted(image, analysis, eye_lashes=1.))
        self.assertGreater(lashes[v > .03].sum(), 5 * max(1, lashes[v < -.08].sum()))       # they hang down
        image, analysis, (u, v, *_) = drawn()
        lashes = changed(image, painted(image, analysis, eye_lashes=1.))
        self.assertGreater(lashes[v < -.2].sum(), 5 * max(1, lashes[v > .05].sum()))        # those of an open eye stand up

    def test_lines_as_thick_as_the_eye_is_large(self):
        shares = []
        for length in (60., 240.):
            image, analysis, (u, v, *_) = drawn(length)
            done = painted(image, analysis, eye_liner=1.)
            shares.append(changed(image, done).sum() / length ** 2)
            np.testing.assert_array_equal(done, painted(image, analysis, eye_liner=1.))
        self.assertAlmostEqual(shares[0] / shares[1], 1., delta=.30)
        longer = [changed(image, painted(image, analysis, eye_liner=1., eye_liner_length=much))[u > .55].sum() for much in (0., .5, 1.)]
        self.assertLess(longer[0] * 2, longer[1])
        self.assertLess(longer[1], longer[2])

    def test_as_soft_as_the_photo(self):
        image, analysis, _ = drawn(120.)
        far = cv2.GaussianBlur(image, (0, 0), 5.)
        edges = []
        for picture in (image, far):
            fresh = Analysis(analysis.faces, None)
            fresh.found['eye_look'] = analysis.found['eye_look']
            done = painted(picture, fresh, eye_lashes=1.)
            edges.append(np.abs(np.diff(as_float(done)[..., 1] - as_float(picture)[..., 1], axis=1)).max())
        self.assertLess(edges[1], .45 * edges[0])

    def test_behind_the_haze(self):
        image, analysis, _ = drawn()
        plain = painted(image, analysis, eye_liner=1.)
        light = .20                                                 # of the sun in the lens, over the whole photo
        hazy = to_u16(linear_to_srgb(srgb_to_linear(as_float(image)) * .8 + light))
        fresh = Analysis(analysis.faces, None)
        fresh.found['eye_look'] = analysis.found['eye_look']
        done = painted(hazy, fresh, eye_liner=1.)
        self.assertLess(srgb_to_linear(as_float(plain)[changed(image, plain)]).min(), .04)
        lines = srgb_to_linear(as_float(done))[changed(hazy, done)]
        self.assertGreater(len(lines), 200)
        self.assertGreater(lines.min(), .8 * light)
        np.testing.assert_array_equal(done[~(done != hazy).any(-1)], hazy[~(done != hazy).any(-1)])

    def test_the_line_ends_in_a_point_on_a_falling_lid(self):
        image, analysis, _ = drawn()
        eye = analysis.found['eye_look'][1].eyes[0]
        falls = replace(eye, upper=np.interp(K.X, (-.5, -.2, .3, .5), (0., -.17, -.17, .02)))
        fresh = Analysis(analysis.faces, None)
        fresh.found['eye_look'] = 1e9, K.Eyes((falls,))
        window, = K.windows(image, fresh)
        cover = K.line(window, .4, 1.)
        column = lambda x: cover[(np.abs(window.x - x) < .5 / window.length)].sum() / window.length        # noqa: E731
        self.assertGreater(column(.30), .03)
        self.assertLess(max(column(x) for x in np.arange(.30, .62, .02)), .12)
        self.assertLess(column(.61), .5 * column(.45))

    def test_not_on_a_face_out_of_focus(self):
        image, analysis, _ = drawn(128.)
        eye = analysis.found['eye_look'][1].eyes[0]
        x0, y0 = .5 - 1.2, .4 - 1.15                                 # (in units of the eye, of a cut that has the whole lid)
        for sigma, blurred in ((0, False), (2., False), (12., True)):
            photo = cv2.GaussianBlur(image, (0, 0), sigma) if sigma else image
            tone = (np.log2(srgb_to_linear(as_float(photo)) + K.FLOOR) @ np.float32((.3, .6, .1)))[round(.4 * 128):, 64:]
            self.assertEqual(K._blur(tone, 128., x0, y0, eye.upper) > K.BLURRED, blurred, sigma)

    def test_one_eye_only(self):
        image, analysis, _ = drawn()                                # (it is the one on the right)
        np.testing.assert_array_equal(painted(image, analysis, **ALL, eye_right_off=1.), image)
        np.testing.assert_array_equal(painted(image, analysis, **ALL, eye_left_off=1.), painted(image, analysis, **ALL))

    def test_why_there_is_nothing(self):
        analysis = Analysis(np.empty((0, 15), np.float32), None)
        self.assertEqual(K.note(analysis, Retouch(**ALL)), '')      # (nobody has looked yet)
        for why, word in (('small', '太小'), ('covered', '墨鏡'), ('none', '沒有找到')):
            analysis.found['eye_look'] = 1560, K.Eyes(why=why)
            self.assertIn(word, K.note(analysis, Retouch(**ALL)))
            self.assertEqual(K.note(analysis, Retouch()), '')
        _, shut, _ = drawn(shut=True)
        self.assertIn('虹膜', K.note(shut, Retouch(iris_tint=.5)))
        self.assertNotIn('虹膜', K.note(shut, Retouch(eye_shadow=.5)))

    def test_which_eye_is_left_out(self):
        _, one, _ = drawn()                     # (the eye on the right of the frame)
        shadow = Retouch(eye_shadow=.5)
        self.assertEqual(K.note(one, shadow), '左邊的眼睛看不清楚，沒有畫。')
        self.assertEqual(K.note(one, shadow, mirrored=True), '右邊的眼睛看不清楚，沒有畫。')
        self.assertEqual(K.note(one, replace(shadow, eye_left_off=1.)), '')           # (it is not wanted)
        self.assertEqual(K.note(one, Retouch()), '')
        eye, = one.found['eye_look'][1].eyes
        one.found['eye_look'] = 1560, K.Eyes((eye, replace(eye, side=0)))
        self.assertEqual(K.note(one, shadow), '')


@MODELS
class OnAPhoto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        one = cv2.imread(str(PERSON))
        scale = 2600 / max(one.shape[:2])
        cls.path = cls.folder / 'person.png'
        cv2.imwrite(str(cls.path), cv2.resize(one, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        cls.full, cls.small = load_photo(cls.path).image, load_photo(cls.path, 1560).image
        cls.analysis = analyze(cls.small)
        cls.eyes = K._found(cls.analysis, 'eye_look', cls.small, K.find).eyes

    def test_two_eyes_and_nothing_beside_them(self):
        self.assertEqual([eye.side for eye in sorted(self.eyes, key=lambda eye: eye.inner)], [0, 1])
        done = render_retouch(self.small, Retouch(**ALL), (), self.analysis)
        beside = np.ones(self.small.shape[:2], bool)
        for window in K.windows(self.small, self.analysis):
            x0, y0, x1, y1 = window.box
            beside[y0:y1, x0:x1] = False
        np.testing.assert_array_equal(done[beside], self.small[beside])
        self.assertTrue(changed(done, self.small).any())
        left = render_retouch(self.small, Retouch(**ALL, eye_right_off=1.), (), self.analysis)
        middle = sum(eye.inner[0] for eye in self.eyes) / 2 * self.small.shape[1]
        columns = np.flatnonzero(changed(left, self.small).any(0))
        self.assertLess(columns.max(), middle)

    def test_window_file_and_a_photo_nobody_opened(self):
        cfg, plain, written = Retouch(**ALL), (None, .65, .85, .4, Color()), []
        view = PreviewRenderer(gpu=False, scopes=False).render(self.full, plain, Optics(), cfg, (), self.analysis, Film(), origin=self.small)[0]
        for name, analysis in (('opened', self.analysis), ('unseen', None)):
            file, = export_photo(self.path, self.folder, name, Formats(tiff=True), build_cube(*plain), Optics(), cfg, (), analysis, state=EditSettings(portrait=cfg))
            written.append(load_photo(file).image)
        np.testing.assert_array_equal(view, written[0])
        np.testing.assert_array_equal(*written)
        turned, = export_photo(self.path, self.folder, 'turned', Formats(tiff=True), build_cube(*plain), Optics(), cfg, (), self.analysis,
                               state=EditSettings(portrait=cfg, geometry=Geometry(turns=1, flip=True)))
        plain_turned, = export_photo(self.path, self.folder, 'plain', Formats(tiff=True), build_cube(*plain), Optics(), Retouch(), (), self.analysis,
                                     state=EditSettings(geometry=Geometry(turns=1, flip=True)))
        self.assertEqual(int(changed(load_photo(turned).image, load_photo(plain_turned).image).sum()), int(changed(view, self.full).sum()))

    def test_the_same_with_both_methods_and_beside_others(self):
        one, two = (render_retouch(self.small, Retouch(**ALL, method=method), (), self.analysis) for method in (1, 2))
        np.testing.assert_array_equal(one, two)
        smooth = render_retouch(self.small, Retouch(smooth=.5), (), self.analysis)
        both = render_retouch(self.small, Retouch(smooth=.5, **ALL), (), self.analysis)
        self.assertTrue(changed(both, smooth).any())
        self.assertIs(render_retouch(self.small, Retouch(), (), self.analysis), self.small)

    def test_no_colour_on_the_white(self):
        with mock.patch.object(K, 'iris_of', side_effect=lambda logs, centre, radius, outline: (centre + np.array((-.45 * radius, 0)), radius)):
            beside = K.find(self.small, self.analysis)              # (found half a radius too far to the left)
        self.assertEqual(len(beside.eyes), len(self.eyes))
        self.assertTrue(all(eye.iris is not None for eye in self.eyes))
        self.assertTrue(all(eye.iris is None for eye in beside.eyes))

    def test_a_photo_out_of_focus(self):
        photo = load_photo(PERSON, 1560).image
        length = self.lengths(photo)
        far = cv2.GaussianBlur(photo, (0, 0), .10 * length)
        analysis = analyze(photo)                                   # (the face is where it was)
        self.assertEqual(K.find(far, analysis).eyes, ())

    @staticmethod
    def lengths(photo):
        analysis = analyze(photo)
        return max(window.length for window in K.windows(photo, analysis))

    def test_a_lying_head(self):
        for turns in (1, 2, 3):
            image = np.ascontiguousarray(np.rot90(self.small, turns))
            found = K.find(image, analyze(image)).eyes
            self.assertEqual(sorted(eye.side for eye in found), [0, 1], turns)


class Window(keys.Window):
    def setUp(self):
        super().setUp()
        self.w._request_detection = lambda *_, **__: None           # (no model runs here)
        self.w._change_page(2)
        self.w.portrait_tabs.button(1).click()
        self.w.eye_look_fold.header.click()
        self.settled()

    def slide(self, name, value):
        self.w.retouch_knobs[name].slider.setValue(value)
        self.settled()

    def test_sliders_colours_and_eyes(self):
        w = self.w
        shot = w.current
        self.assertEqual((w.retouch_knobs['eye_shadow_size'].value, w.retouch_knobs['eye_liner_length'].value), (50, 40))
        with mock.patch.object(panel.QColorDialog, 'getColor', return_value=QColor('#123456')) as asked:
            w.eye_colours['eye_shadow_colour'].click()
        self.assertEqual(asked.call_args[0][0].name(), '#9c5a62')
        self.slide('eye_shadow', 70)
        self.slide('smooth', 20)                                    # another slider leaves the colour alone
        self.assertEqual((shot.portrait.eye_shadow, shot.portrait.smooth), (.7, .2))
        self.assertEqual(tuple(round(v * 255) for v in K.unpacked(shot.portrait.eye_shadow_colour)), (0x12, 0x34, 0x56))
        with mock.patch.object(panel.QColorDialog, 'getColor', return_value=QColor()):
            w.eye_colours['iris_colour'].click()                    # (cancelled)
        self.assertEqual(shot.portrait.iris_colour, EYE_LOOK['iris_colour'])
        buttons = [w.eye_sides.group.button(index) for index in (0, 1)]
        self.assertEqual([b.isChecked() for b in buttons], [True, True])
        buttons[0].click()
        self.assertEqual((shot.portrait.eye_left_off, shot.portrait.eye_right_off, [b.isChecked() for b in buttons]), (1., 0., [False, True]))
        self.assertTrue(w._change_photo('水平翻轉', geometry=Geometry(flip=True)))
        w._sync()
        self.assertEqual([b.isChecked() for b in buttons], [True, False])       # the same eye, now seen on the other side
        for _ in range(2):
            w._undo()
        self.assertEqual((shot.portrait.eye_left_off, [b.isChecked() for b in buttons]), (0., [True, True]))
        w._reset_retouch()
        self.assertEqual((shot.portrait, w.retouch_knobs['eye_shadow_size'].value), (Retouch(), 50))

    def test_three_languages(self):
        w = self.w
        w.resize(1030, 670)
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        for language, title, side in (('en', 'Eye Shadow, Liner, Lashes, Iris', 'Left Eye'), ('zh-Hans', '眼影、眼线、睫毛、虹膜', '左边的眼睛')):
            w._select_language(language)
            self.app.processEvents()
            self.assertIn(title, w.eye_look_fold.header.text())
            self.assertEqual(w.eye_sides.group.button(0).text(), side)


for name in dir(keys.Window):           # (the former tests of that window run in their own file)
    if name.startswith('test_') and name not in Window.__dict__:
        setattr(Window, name, None)


if __name__ == '__main__':
    unittest.main()
