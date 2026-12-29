"""Glow of version 2 (glow2.py, `Optics.glow_model`): coloured lamps, halation as a ring, no veil and no wash, one picture at
every size; what is stored; and that a version travels with copied settings by the rules in glow2's docstring.

The pictures are made here (dark rooms with lamps, surfaces of a colour); no model runs. Version 1 against version 3.0.1, pixel by
pixel on real photos, is benchmarks/glow2.py: here only that version 1 never enters the new code."""
from dataclasses import replace
from itertools import product
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
import tifffile

import test_edit_qa28 as qa
from tone_relay import adobe, copy_settings, glow2, look_thumbnail
from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, build_cube, srgb_to_linear
from tone_relay.edit_state import EditSettings, EditStore, decode_state, encode_state, file_signature, look_digest
from tone_relay.exports import Formats, export_photo
from tone_relay.film import BUILTINS, Film
from tone_relay.imaging import LightMask, Optics, load_photo, render_color, resize_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import StudioLight
from tone_relay.retouch import Retouch

IDENTITY = build_cube(None, 1., 1., 0., Color())
CINESTILL = Film.for_preset(BUILTINS['cinestill800t'])
VISION = Film.for_preset(BUILTINS['vision500t'])
PORTRA = Film.for_preset(BUILTINS['portra400'])         # (no halation)
MIST = Optics(diffusion_amount=1.)
KINDS = {'glow': Optics(glow=1.), 'bloom': Optics(bloom=1.), 'mist': MIST}


def new(optics):
    return replace(optics, glow_model=2)


def draw(image, optics, cube=IDENTITY, **options):
    return render_color(image, cube, optics, use_gpu=False, depth=None, **{'ai_mattes': {}, **options})


def light(image):
    return srgb_to_linear(image.astype(np.float32) / 65535)


def room(colour, radius=30, back=.02, shape=(520, 780), value=1.):
    """A lamp in a room. The colours are code values."""
    h, w = shape
    disc = np.zeros((h * 4, w * 4), np.uint8)
    cv2.circle(disc, (w * 2, h * 2), radius * 4, 255, -1)
    disc = cv2.resize(disc, (w, h), interpolation=cv2.INTER_AREA)[..., None] / 255.
    return np.rint((back * (1 - disc) + np.multiply(colour, value) * disc) * 65535).astype(np.uint16)


def beside(image, optics, radius=30, away=8):
    """The light an effect adds this far from the edge of the lamp in the middle, by channel."""
    h, w = image.shape[:2]
    return (light(draw(image, optics)) - light(image))[h // 2, w // 2 + radius + away]


def patch_of(colour, width=400, height=460, back=.35, shape=(520, 780)):
    h, w = shape
    image = np.full((h, w, 3), back, np.float32)
    image[(h - height) // 2:(h + height) // 2, (w - width) // 2:(w + width) // 2] = colour
    return np.rint(cv2.GaussianBlur(image, (0, 0), 1.) * 65535).astype(np.uint16)


def bright_room():
    """White wall, a window that is clipped, a dark cabinet and a black curtain beside it."""
    rng = np.random.default_rng(5)
    image = np.full((520, 780, 3), (.80, .78, .74), np.float32)
    image[60:330, 300:560] = 1.
    image[40:400, 230:285] = .035
    image[330:520, 0:260] = (.12, .09, .07)
    image[400:520, 260:780] = (.42, .33, .26)
    image += rng.normal(0, .006, image.shape).astype(np.float32)
    return np.rint(np.clip(image, 0, 1) * 65535).astype(np.uint16)


class Lamps(unittest.TestCase):
    def test_a_coloured_lamp_glows_as_much_as_a_white_one_and_in_its_colour(self):
        for (name, optics), radius in product(KINDS.items(), (30, 6)):
            white = beside(room((1, 1, 1), radius), new(optics), radius)
            self.assertGreater(white[0], .003)
            for colour in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)):
                with self.subTest(name, radius=radius, colour=colour):
                    np.testing.assert_allclose(beside(room(colour, radius), new(optics), radius), white * colour, atol=2e-4,
                                               rtol=.03)
        for colour in ((1, 0, 0), (0, 0, 1), (1, 0, 1)):        # (what was wrong)
            self.assertLess(beside(room(colour), KINDS['glow']).max(), 1e-4)

    def test_a_dim_lamp_in_the_dark_counts_by_the_same_threshold(self):
        white = beside(room((1, 1, 1), 6, value=.8), new(KINDS['glow']), 6)
        self.assertGreater(white[0], .001)
        for colour in ((1, 0, 0), (0, 0, 1), (1, 0, 1)):
            np.testing.assert_allclose(beside(room(colour, 6, value=.8), new(KINDS['glow']), 6), white * colour, atol=1e-4)
            self.assertLess(beside(room(colour, 6, value=.6), new(KINDS['glow']), 6).max(), 1e-4)

    def test_white_lamps_and_greys_look_as_in_version_1(self):
        for name, optics in KINDS.items():
            for image in (room((1, 1, 1)), room((1, 1, 1), 60, back=.3), bright_room() // 2 * 2):
                with self.subTest(name):
                    grey = np.repeat(image[..., 1:2], 3, 2)
                    first, second = (draw(grey, value).astype(int) for value in (optics, new(optics)))
                    self.assertLess(np.abs(first - second).mean() / 257, .12)
                    self.assertLess(np.percentile(np.abs(first - second), 99) / 257, 1.5)

    def test_the_hue_of_a_lamp_and_of_its_light_stays(self):
        def hue(value):
            low, middle, high = np.sort(value)
            return (middle - low) / (high - low)
        for name, optics in KINDS.items():
            for colour in ((1, .65, .1), (1, .85, .1), (.1, .9, 1), (1, .45, .05)):
                image = room(colour, 50)
                drawn = light(draw(image, new(optics)))
                wanted = hue(srgb_to_linear(np.array(colour, np.float32)))
                with self.subTest(name, colour=colour):
                    for x in (390, 390 + 46):                   # in the lamp, and just inside its edge
                        self.assertAlmostEqual(hue(drawn[260, x]), wanted, delta=.004)
                    self.assertAlmostEqual(hue((drawn - light(image))[260, 390 + 60]), wanted, delta=.01)
        yellow = room((1, .85, .1), 50)                         # (version 1 turned it)
        self.assertGreater(hue(light(draw(yellow, KINDS['bloom']))[260, 390]), hue(light(yellow)[260, 390]) + .05)

    def test_a_thin_tube_keeps_its_light(self):
        image = np.full((1040, 1560, 3), .02 * 65535, np.uint16)
        image[200:800, 780:782] = 65535
        first, second = ((light(draw(image, optics)) - light(image))[500, 788, 0] for optics in (KINDS['glow'], new(KINDS['glow'])))
        self.assertGreater(second, first * 1.1)

    def test_lamps_of_the_relighting_feed_the_glow(self):
        """A lamp put on the photo is in the picture before the glow: what it brightens glows in its colour."""
        image = np.full((300, 450, 3), .55 * 65535, np.uint16)
        lamp = StudioLight(kind='point', x=.5, y=.5, distance=0., size=.1, strength=1., color=(1., .1, .1), use_depth=False)
        lit = Optics(studio_lights=(lamp,))
        for model in (1, 2):
            optics = replace(lit, light_model=model, threshold=.55, radius=.2)
            glow = light(draw(image, new(replace(optics, glow=1.)))) - light(draw(image, optics))
            self.assertLess((light(draw(image, new(Optics(glow=1., threshold=.55, radius=.2)))) - light(image)).max(), .002)
            self.assertGreater(glow[..., 0].max(), .006)
            self.assertGreater(glow[..., 0].max(), 1.15 * glow[..., 2].max())

    def test_glow_and_bloom_together_and_the_order_do_not_matter(self):
        image = room((1, .9, .8))
        both = draw(image, new(Optics(glow=.7, bloom=.6)))
        self.assertTrue((both.astype(int) >= draw(image, new(Optics(bloom=.6))).astype(int) - 1).all())
        self.assertLessEqual(both.max(), 65535)


class Surfaces(unittest.TestCase):
    """What is no lamp does not begin to glow."""

    def glow(self, image, optics):
        return ((light(draw(image, optics)) - light(image)) @ glow2.LUMA).max()

    def test_dresses_and_skies(self):
        for name, colour in (('red dress', (.60, .05, .07)), ('red dress in light', (.80, .08, .10)), ('sky', (.45, .65, .90)),
                             ('deep sky', (.20, .42, .80)), ('blue wig', (.25, .45, .85)), ('leaf', (.45, .62, .12))):
            for kind, optics in KINDS.items():
                with self.subTest(name, kind=kind):
                    image = patch_of(colour)
                    self.assertLess(self.glow(image, new(optics)), self.glow(image, optics) + 1e-3)

    def test_skin(self):
        for name, colour in (('light', (.92, .75, .65)), ('warm light', (.95, .72, .55)), ('middle', (.80, .58, .45)),
                             ('dark', (.55, .38, .29)), ('dark, shining', (.78, .55, .42))):
            for (kind, optics), back in product(KINDS.items(), (.35, .08)):
                with self.subTest(name, kind=kind, back=back):
                    image = patch_of(colour, 260, 340, back)
                    self.assertLess(self.glow(image, new(optics)), self.glow(image, optics) * 1.15 + 1e-3)


class Halation(unittest.TestCase):
    RING = new(Optics(halation=1.))

    def test_orange_close_by_and_red_farther_out(self):
        image = room((1, 1, 1), 60, shape=(780, 1170))
        added = (light(draw(image, self.RING)) - light(image))[390, 585 + 60:]
        shares = [added[away, 1] / added[away, 0] for away in (2, 6, 12, 20)]
        self.assertGreater(shares[0], .11)
        self.assertLess(shares[-1], .07)
        self.assertEqual(shares, sorted(shares, reverse=True))
        self.assertTrue((np.diff(added[2:40, 0]) <= 1e-4).all())
        self.assertLess(added[2:, 2].max(), .05)
        self.assertLess(added[80:].max(), 1e-3)                 # a ring, not a veil

    def test_strong_for_white_and_warm_light_and_weak_for_blue(self):
        white, warm, red, green, blue = (beside(room(colour), self.RING)[0] for colour in (
            (1, 1, 1), (1, .86, .62), (1, 0, 0), (0, 1, 0), (0, 0, 1)))
        self.assertGreater(warm, .8 * white)
        self.assertGreater(red, .5 * white)
        self.assertLess(green, .4 * white)
        self.assertLess(blue, .06 * white)

    def test_clearer_the_darker_the_surroundings(self):
        shown = [beside(room((1, 1, 1), back=back), self.RING)[0] for back in (.02, .15, .30, .50, .75)]
        self.assertEqual(shown, sorted(shown, reverse=True))
        self.assertLess(shown[3], .25 * shown[0])
        self.assertLess(shown[4], .002)
        self.assertGreater(beside(room((1, 1, 1), back=.75), Optics(halation=1.))[0], .05)     # (version 1)

    def test_large_white_areas_stay_white(self):
        for value in (1., .95, .9, .8):
            image = patch_of((value,) * 3, 600, 460, .3)
            middle = draw(image, self.RING)[260, 390].astype(int)
            self.assertLessEqual(np.ptp(middle), 65)
            self.assertLessEqual(abs(middle[0] - value * 65535), 65)
            if value < 1.:
                self.assertGreater(np.ptp(draw(image, Optics(halation=1.))[260, 390].astype(int)), 600)

    def test_no_wash_over_a_face_beside_a_window(self):
        image = patch_of((.70, .52, .43), 240, 400, .3)
        image[:, 560:] = 65535
        face = np.s_[100:420, 290:500]
        first, second = ((draw(image, optics)[face].astype(int) - image[face])[..., 0].mean() / 257
                         for optics in (Optics(halation=1.), self.RING))
        self.assertLess(second, .5)
        self.assertLessEqual(second, first)

    def test_a_film_look_that_prints_white_at_nine_tenths_still_has_it(self):
        for film in (CINESTILL, VISION):
            cube = build_cube(None, 1., 1., 0., Color(), film=film)
            self.assertLess(cube[-1, -1, -1].max(), 1.)
            image = room((1, 1, 1), 20)
            optics = replace(film.apply_optics(new(Optics())), grain=0., vignette=0.)
            ring = light(draw(image, optics, cube)) - light(draw(image, Optics(), cube))
            self.assertGreater(ring[260, 390 + 26, 0], .12 * film.halation)
            self.assertGreater(ring[260, 390 + 26, 0], 4 * ring[260, 390 + 26, 1])


class Veil(unittest.TestCase):
    def test_the_dark_parts_of_a_bright_room_are_lifted_no_more_than_in_version_1(self):
        image = bright_room()

        def dark(pixels):
            return np.percentile((pixels.astype(np.float32) / 257) @ glow2.LUMA, 5)
        for name, optics in (*KINDS.items(), ('halation', Optics(halation=1.))):
            first, second = (dark(draw(image, value)) for value in (optics, new(optics)))
            with self.subTest(name):
                self.assertLessEqual(second, first + .15)
        self.assertLess(dark(draw(image, new(Optics(halation=1.)))) - dark(image), 1.)


class OnePicture(unittest.TestCase):
    """The preview, a part of the 100 % view, and the file."""
    ALL = new(Optics(glow=.6, halation=.6, bloom=.4, diffusion_amount=.5))

    @staticmethod
    def night(side=2600):
        rng = np.random.default_rng(3)
        h, w = side * 2 // 3, side
        image = np.full((h, w, 3), .03, np.float32)
        colours = ((1, .1, .05), (.1, .2, 1), (1, 1, 1), (1, .8, .5), (1, .05, .8), (.1, 1, .3))
        for i in range(24):
            at = tuple(int(v) for v in (rng.uniform(.05, .95) * w, rng.uniform(.05, .95) * h))
            if i % 3:
                cv2.circle(image, at, int(rng.uniform(.004, .03) * w), colours[i % 6], -1, cv2.LINE_AA)
            else:
                end = tuple(int(v) for v in (rng.uniform(.05, .95) * w, rng.uniform(.05, .95) * h))
                cv2.line(image, at, end, colours[i % 6], int(rng.integers(3, 12)), cv2.LINE_AA)
        return np.rint(np.clip(image, 0, 1) * 65535).astype(np.uint16)

    def test_the_preview_is_the_file_made_smaller(self):
        """The glow around lamps and thin tubes is the same in both. (On the few pixels a lamp fills in part, light that is
        added to a crisp edge and then averaged is not light added to the average: the same in every version.)"""
        full = self.night()
        small = resize_photo(full, 1560)
        steps = np.abs(cv2.Laplacian(small.astype(np.float32) / 65535, cv2.CV_32F)).max(-1) > .01
        around = cv2.dilate(steps.astype(np.uint8), np.ones((5, 5), np.uint8)) == 0

        def difference(optics):
            file = cv2.resize(draw(full, optics).astype(np.float32) / 257, small.shape[1::-1], interpolation=cv2.INTER_AREA)
            return np.abs(draw(small, optics).astype(np.float32) / 257 - file)[around]
        for name, optics in {**KINDS, 'halation': Optics(halation=1.), 'all': self.ALL}.items():
            with self.subTest(name):
                second = difference(new(optics))
                self.assertLess(second.mean(), .06)
                self.assertLess(np.percentile(second, 99), .5)
                self.assertLess(second.mean(), .3 * difference(replace(optics, glow_model=1)).mean())

    def test_a_part_of_the_full_frame_is_that_part_of_the_file(self):
        full = self.night(1900)
        part = draw(full, self.ALL, region=(500, 300, 1200, 800), maps_source=resize_photo(full, 1100))
        whole = draw(full, self.ALL)[300:800, 500:1200]
        self.assertLessEqual(np.abs(part.astype(int) - whole.astype(int)).max(), 1)

    def test_the_reduced_copy_is_of_the_frame_at_hand(self):
        first, second = room((1, 0, 0)), room((0, 0, 1))
        alone = draw(second, self.ALL)
        draw(first, self.ALL)
        np.testing.assert_array_equal(draw(second, self.ALL), alone)
        np.testing.assert_array_equal(draw(second.copy(), self.ALL), alone)

    def test_black_mist_only_where_it_is_wanted(self):
        image, matte = room((1, 0, 0)), np.zeros((520, 780), np.float32)
        matte[:, :390] = 1.
        scoped = replace(new(MIST), diffusion_scope='subject')
        drawn = draw(image, scoped, ai_mattes={'subject': matte})
        np.testing.assert_array_equal(drawn[:, 400:], image[:, 400:])
        self.assertGreater(int(drawn[260, 350, 0]) - int(image[260, 350, 0]), 500)
        np.testing.assert_array_equal(draw(image, scoped), image)       # (no selection: the effect is left out, as before)


class Version1(unittest.TestCase):
    def test_no_render_of_version_1_enters_the_new_code(self):
        image = bright_room()
        with patch.object(glow2, '_reduced', side_effect=AssertionError('version 2')), \
                patch.object(glow2, '_add', side_effect=AssertionError('version 2')):
            for optics in (*KINDS.values(), Optics(halation=1.), Optics(glow=.4, halation=.4, bloom=.4, diffusion_amount=.4),
                           CINESTILL.apply_optics(Optics()), Optics(glow=.5, masks=(LightMask('linear', (0, 0), (1, 1), .5),))):
                self.assertFalse(np.array_equal(draw(image, optics), image))

    def test_orton_and_glimmer_are_the_same_in_both(self):
        image = bright_room()
        for mode in ('orton', 'glimmer'):
            optics = Optics(diffusion_amount=.6, diffusion_mode=mode, clarity=.3)
            np.testing.assert_array_equal(draw(image, optics), draw(image, new(optics)))
            self.assertFalse(glow2.differs(optics))
        # Beside a glow of version 2 as well: black mist off, the light of glow, then Orton of version 1.
        both = draw(image, new(Optics(diffusion_amount=.6, diffusion_mode='orton', glow=.5)))
        self.assertFalse(np.array_equal(both, draw(image, new(Optics(diffusion_amount=.6, diffusion_mode='orton')))))


# ------------------------------------------------------------------------------------------------------------ records
def record(state):
    return json.loads(zlib.decompress(encode_state(state)))


def packed(data):
    return zlib.compress(json.dumps(data).encode())


class Records(unittest.TestCase):
    def test_version_1_leaves_no_trace(self):
        for state in (EditSettings(), EditSettings(optics=Optics(glow=.4, halation=.2, bloom=.3, diffusion_amount=.5)),
                      EditSettings(film=CINESTILL)):
            data = record(state)['settings']
            self.assertNotIn('glow_model', data['optics'])
            self.assertNotIn('features', data)
            self.assertEqual(decode_state(encode_state(state)).optics, state.optics)

    def test_version_2_is_stored_and_says_so(self):
        for state in (EditSettings(optics=new(Optics(glow=.4))), EditSettings(optics=new(MIST)),
                      EditSettings(optics=new(Optics()), film=CINESTILL), EditSettings(optics=new(Optics()), film=replace(CINESTILL, amount=0.))):
            data, notes = record(state)['settings'], {}
            self.assertEqual((data['optics']['glow_model'], data['features']), (2, {'glow': 2}))
            self.assertEqual(decode_state(encode_state(state), notes).optics, state.optics)
            self.assertEqual(notes, {})
            self.assertNotEqual(look_digest(state), look_digest(replace(state, optics=replace(state.optics, glow_model=1))))
        # Orton is the same in both: an older build draws it right and need not say anything.
        self.assertNotIn('features', record(EditSettings(optics=new(replace(MIST, diffusion_mode='orton'))))['settings'])

    def test_a_later_version_is_drawn_as_2_and_reported(self):
        data = record(EditSettings(optics=new(Optics(bloom=.4))))
        data['settings']['features'] = {'glow': 3}
        data['settings']['optics']['glow_model'] = 3
        notes = {}
        self.assertEqual(decode_state(packed(data), notes).optics, new(Optics(bloom=.4)))
        self.assertEqual(notes, {'glow': 3})

    def test_a_photo_without_glow_has_no_version(self):
        for optics, film in ((new(Optics(vignette=.2)), Film()), (new(Optics(threshold=.4)), PORTRA)):
            state = decode_state(encode_state(EditSettings(optics=optics, film=film)))
            self.assertEqual(state.optics.glow_model, 1)
            self.assertEqual(look_digest(state), look_digest(EditSettings(optics=replace(optics, glow_model=1), film=film)))
        for value in (None, '2', True, [], {}, 0, -4, 1.4, 1e9, 'x'):
            data = record(EditSettings(optics=Optics(glow=.5)))
            data['settings']['optics']['glow_model'] = value
            self.assertIn(decode_state(packed(data)).optics.glow_model, (1, 2), value)

    def test_the_xmp_and_the_editable_dng_carry_it(self):
        for state in (EditSettings(optics=new(Optics(glow=.4))), EditSettings(optics=Optics(glow=.4)),
                      EditSettings(optics=new(Optics()), film=CINESTILL), EditSettings(film=CINESTILL)):
            for linear in (False, True):
                packet = adobe.editable_packet(state, adobe.adobe_look(state, 'x'), linear=linear)
                self.assertEqual(adobe.packet_settings(packet).optics, state.optics)

    def test_a_film_with_halation_is_no_change_of_the_effects(self):
        self.assertEqual(copy_settings.modified(EditSettings(optics=new(Optics()), film=CINESTILL)), {'film'})
        self.assertEqual(copy_settings.modified(EditSettings(optics=new(Optics(glow=.2)))), {'effects'})


GLOW, HAL, BLOOM = Optics(glow=.3), Optics(halation=.3), Optics(bloom=.3)
ORTON = Optics(diffusion_amount=.4, diffusion_mode='orton')
OWN = (GLOW, HAL, BLOOM, MIST)


class AfterAnEdit(unittest.TestCase):
    """`glow2.settled`: rules 1 to 3."""

    def version(self, optics, film, before, film_before, shown=None):
        return glow2.settled(optics, film, before, film_before, shown).glow_model

    def test_the_first_glow_is_version_2_and_the_last_one_leaves_nothing(self):
        plain = Optics(vignette=.3, threshold=.5)
        for glow in (*OWN, ORTON):
            self.assertEqual(self.version(glow, Film(), plain, Film()), 2)
            self.assertEqual(self.version(plain, Film(), new(glow), Film()), 1)
            self.assertEqual(self.version(plain, PORTRA, glow, PORTRA), 1)
        for film in (CINESTILL, VISION, replace(PORTRA, halation=.2)):
            self.assertEqual(self.version(plain, film, plain, Film()), 2)
            self.assertEqual(self.version(plain, Film(), new(plain), film), 1)
        self.assertEqual(self.version(plain, PORTRA, plain, Film()), 1)

    def test_a_photo_with_glow_keeps_its_version(self):
        for before, film_before in ((GLOW, Film()), (MIST, Film()), (Optics(), CINESTILL), (GLOW, CINESTILL)):
            for model in (1, 2):
                start = replace(before, glow_model=model)
                for optics, film in ((replace(start, glow=.9), film_before), (replace(start, bloom=.5), film_before),
                                     (start, VISION), (replace(start, glow=.1, diffusion_amount=.2), Film()),
                                     (start, replace(film_before, amount=0.) if film_before.preset else CINESTILL)):
                    if glow2.has_glow(optics, film):
                        self.assertEqual(self.version(optics, film, start, film_before), model, (optics, film.preset))

    def test_orton_alone_holds_nothing_back(self):
        self.assertEqual(self.version(replace(ORTON, glow=.2), Film(), ORTON, Film()), 2)
        self.assertEqual(self.version(ORTON, CINESTILL, ORTON, Film()), 2)
        # But its mode turned to black mist does: an old photo's modes can be looked at in turn, and it comes back as it was.
        self.assertEqual(self.version(replace(ORTON, diffusion_mode='black_mist'), Film(), ORTON, Film()), 1)
        self.assertEqual(self.version(replace(new(ORTON), diffusion_mode='black_mist'), Film(), new(ORTON), Film()), 2)

    def test_a_drag_through_0_changes_nothing(self):
        for model in (1, 2):
            start = replace(GLOW, glow_model=model)
            zero = glow2.settled(replace(start, glow=0.), Film(), start, Film(), start)
            self.assertEqual(zero.glow_model, 1)
            self.assertEqual(self.version(replace(zero, glow=.3), Film(), start, Film(), zero), model)

    def test_the_button(self):
        self.assertTrue(glow2.former(GLOW))
        self.assertEqual(self.version(new(GLOW), Film(), GLOW, Film()), 2)
        self.assertFalse(glow2.former(new(GLOW)) or glow2.former(Optics()) or glow2.former(ORTON) or glow2.former(Optics(), PORTRA))
        self.assertTrue(glow2.former(Optics(), CINESTILL))


class Pasted(unittest.TestCase):
    """Rule 4, through `copy_settings.chosen`, for every way the two groups can go."""

    def paste(self, source, target, *groups):
        settings = {**target.changes(), **copy_settings.chosen(source, target, groups)}
        return EditSettings(**settings)

    def test_what_stays_keeps_its_picture_and_what_comes_alone_brings_its_own(self):
        sides = [EditSettings(optics=replace(own, glow_model=model if glow2.has_glow(own, film) else 1), film=film)
                 for own in (Optics(), GLOW, MIST, ORTON) for film in (Film(), CINESTILL, PORTRA) for model in (1, 2)]
        for source, target in product(sides, sides):
            for groups in (('effects',), ('film',), ('effects', 'film'), ('tone', 'masks', 'lighting'), copy_settings.IDS):
                result = self.paste(source, target, *groups)
                with self.subTest(groups=groups):
                    effects, film = 'effects' in groups, 'film' in groups
                    stays = (not effects and glow2.differs(target.optics)) or (not film and glow2.differs(Optics(), target.film))
                    came = (effects and glow2.differs(source.optics)) or (film and glow2.differs(Optics(), source.film))
                    if stays:                   # the glow that is not pasted looks as before
                        self.assertEqual(result.optics.glow_model, target.optics.glow_model)
                    elif came:                  # all of it is pasted: it looks as on the photo it came from
                        self.assertEqual(result.optics.glow_model, source.optics.glow_model)
                    if not glow2.has_glow(result.optics, result.film):
                        self.assertEqual(result.optics.glow_model, 1)
                    for name in ('glow', 'halation', 'bloom', 'diffusion_amount', 'diffusion_mode'):
                        self.assertEqual(getattr(result.optics, name), getattr((source if effects else target).optics, name))
                    # What is stored is what is shown.
                    self.assertEqual(decode_state(encode_state(result)).optics, result.optics)

    def test_the_owners_cases(self):
        old, renewed = EditSettings(optics=GLOW), EditSettings(optics=new(GLOW))
        film, old_film = EditSettings(optics=new(Optics()), film=CINESTILL), EditSettings(film=CINESTILL)
        self.assertEqual(self.paste(film, old, 'film').optics, GLOW)                    # a new film look on old glow
        self.assertEqual(self.paste(old_film, renewed, 'film').optics, new(GLOW))       # an old one on new glow
        self.assertEqual(self.paste(film, EditSettings(), 'film').optics, new(Optics()))
        self.assertEqual(self.paste(old_film, EditSettings(), 'film').optics, Optics())
        self.assertEqual(self.paste(old, renewed, 'effects').optics, GLOW)              # effects replace effects
        self.assertEqual(self.paste(renewed, old, 'effects').optics, new(GLOW))
        self.assertEqual(self.paste(EditSettings(), renewed, 'effects').optics, Optics())
        self.assertEqual(self.paste(old, film, 'effects').optics, new(GLOW))            # the film's halation stays
        self.assertEqual(self.paste(EditSettings(grade=Color(exposure=1.)), renewed, 'tone').optics, new(GLOW))


# ------------------------------------------------------------------------------------------------------------- window
class Window(qa.Driven):
    """In the real window: a night picture with a red lamp, a white one, and its settings."""

    def setUp(self):
        super().setUp()
        image = np.maximum(room((1, .02, .02), 40, shape=(600, 800)), np.roll(room((1, 1, 1), 25, shape=(600, 800)), (120, 200), (0, 1)))
        self.path = self.folder / 'night.png'
        Image.fromarray((image // 257).astype(np.uint8)).save(self.path)
        self.w.add_files([str(self.path)])
        self.wait(lambda: len(self.w.photos) == 4, 'the photo in the list')
        self.show(3)
        self.settled()

    @property
    def optics(self):
        return self.w.current.optics

    def reopen(self, state):
        """The photo with settings from the catalog, as after a start of the program."""
        from time import time_ns
        EditStore(self.folder / 'photo-edits.sqlite3').save_many([(self.path, file_signature(self.path), time_ns(), state)])
        self.close_window()
        self.w = qa.MainWindow(settings=self.w.settings, data_dir=str(self.folder)) if hasattr(qa, 'MainWindow') else \
            type(self.w)(settings=self.w.settings, data_dir=str(self.folder))
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.canvas = self.w.canvas
        self.w.add_files([str(self.path)])
        self.settled()
        return self.w.current

    def set(self, optics):
        self.w._change_photo('set', optics=optics)
        self.w._sync()
        self.w._queue_preview()
        self.settled()

    def notes(self):
        """The places that show the note (each with its button)."""
        shown = []
        for (note, renew, _), name in zip(self.w.glow_notes, ('effects', 'film', 'optical')):
            self.assertEqual(note.isHidden(), renew.isHidden())
            if not note.isHidden():
                shown.append(name)
        return shown

    def expected(self, optics=None, film=None):
        shot = self.w.current
        colour = (None, shot.tone / 100, shot.chroma / 100, shot.skin / 100, shot.grade, None)
        return PreviewRenderer(scopes=False).render(shot.photo.image, colour, optics or shot.optics, Retouch(), (), None,
                                                    film or shot.film, frame_shape=shot.photo.size[::-1])[0]

    def shown_is(self, picture):
        np.testing.assert_array_equal(self.w.preview_pixels, picture)

    def test_the_sliders_of_a_new_edit(self):
        plain = self.optics
        for page, key in ((1, 'glow'), (1, 'halation'), (5, 'bloom'), (5, 'diffusion_amount')):
            knob = self.w.optical_knobs[key]
            with self.subTest(key):
                knob.box.setValue(60)
                self.assertEqual((getattr(self.optics, key), self.optics.glow_model), (.6, 2))
                self.assertEqual(self.notes(), [])
                self.settled()
                self.shown_is(self.expected())
                self.assertFalse(np.array_equal(self.expected(), self.expected(replace(self.optics, glow_model=1))))
                self.assertTrue(self.w.current.edited)
                knob.box.setValue(0)
                self.assertEqual(self.optics, plain)
                self.assertFalse(self.w.current.edited)
                self.w._undo()
                self.assertEqual((getattr(self.optics, key), self.optics.glow_model), (.6, 2))
                self.w._undo()
                self.assertEqual(self.optics, plain)

    def test_an_older_photo_stays_as_it_is_until_the_button(self):
        old = Optics(glow=.5, radius=.6)
        self.reopen(EditSettings(optics=old))
        self.assertEqual(self.optics, old)
        self.shown_is(self.expected(old))
        self.assertEqual(self.notes(), ['effects', 'optical'])
        self.w.optical_knobs['bloom'].box.setValue(40)                  # added to it: of the same version
        self.w.optical_knobs['glow'].box.setValue(70)
        self.assertEqual((self.optics.glow_model, self.optics.bloom, self.optics.glow), (1, .4, .7))
        before, steps = self.optics, len(self.w.undo_history)
        self.w.glow_notes[0][1].click()
        self.assertEqual(self.optics, new(before))
        self.assertEqual((len(self.w.undo_history), self.w.undo_history[-1].title), (steps + 1, '改用新版光暈'))
        self.assertEqual(self.notes(), [])
        self.settled()
        self.shown_is(self.expected(new(before)))
        self.w._undo()
        self.assertEqual((self.optics, self.notes()), (before, ['effects', 'optical']))
        self.w._redo()
        self.assertEqual((self.optics, self.notes()), (new(before), []))
        self.settled()

    def test_a_drag_through_0_and_back(self):
        self.reopen(EditSettings(optics=Optics(glow=.5)))
        self.w._open_fine('effects')
        slider = self.w.optical_knobs['glow'].slider
        steps = len(self.w.undo_history)
        self.press(self.handle(slider))
        at = self.pointer
        seen = set()
        for dx in (-60, -200, -400, -60, 0, 8):
            self.move(at + QPoint(dx, 0))
            seen.add((self.optics.glow > 0, self.optics.glow_model))
        self.release()
        self.assertEqual(seen, {(True, 1), (False, 1)})
        self.assertGreater(self.optics.glow, 0)
        self.assertEqual(self.optics.glow_model, 1)
        self.assertLessEqual(len(self.w.undo_history), steps + 1)
        self.settled()

    def test_the_film_panel(self):
        def choose(key):
            self.w._change_page(3)
            row = next(i for i in range(self.w.film_list.count())
                       if self.w.film_list.item(i).data(Qt.ItemDataRole.UserRole).key == key)
            self.w.film_list.setCurrentRow(row)
        choose('cinestill800t')
        # Tried only (hover): drawn as it will be when applied, and nothing is changed.
        self.w.film_hover_pending = BUILTINS['cinestill800t']
        self.w._film_hover_show()
        self.settled()
        tried = self.w.preview_pixels.copy()
        self.assertEqual((self.optics, self.w.current.film), (Optics(), Film()))
        self.w._film_hover_end()
        self.w._apply_film(False)
        self.settled()
        self.assertEqual((self.optics, self.w.current.film.preset.key), (new(Optics()), 'cinestill800t'))
        self.shown_is(tried)
        self.shown_is(self.expected())
        self.assertEqual(self.w.undo_history[-1].changes[0].after.keys(), {'film', 'optics'})
        self.w._undo()
        self.assertEqual((self.optics, self.w.current.film.preset), (Optics(), None))
        self.w._redo()
        self.assertEqual(self.optics, new(Optics()))
        self.w.film_knobs['halation'].box.setValue(0)
        self.assertEqual(self.optics, Optics())
        self.w._clear_film()
        self.assertFalse(self.w.current.edited)
        self.settled()

    def test_a_film_look_on_a_photo_with_older_glow(self):
        self.reopen(EditSettings(optics=Optics(glow=.5)))
        alone = self.expected()
        self.w.film_hover_pending = BUILTINS['cinestill800t']
        self.w._change_page(3)
        self.w._film_hover_show()
        self.settled()
        self.shown_is(self.expected(Optics(glow=.5), CINESTILL))
        self.w._film_hover_end()
        self.w._change_photo('film', film=CINESTILL)
        self.assertEqual((self.optics, self.notes()), (Optics(glow=.5), ['effects', 'film', 'optical']))
        self.w._clear_film()
        self.settled()
        self.shown_is(alone)
        # The whole selection at once: each photo by its own rule.
        self.w.film_list.setCurrentRow(next(i for i in range(self.w.film_list.count()) if self.w.film_list.item(i).data(
            Qt.ItemDataRole.UserRole).key == 'cinestill800t'))
        self.w.list.selectAll()
        with patch.object(self.w, '_selected_photos', return_value=[self.w.current]):
            self.w._apply_film(True)
        self.assertEqual(self.optics.glow_model, 1)
        self.settled()

    def test_a_look_for_several_photos_and_a_paste(self):
        shots = self.w.photos
        self.w._change_photo('film', film=CINESTILL)
        source = shots[3]
        shots[0].settings_ready = shots[1].settings_ready = True
        shots[1].optics = Optics(glow=.4)                               # (edited by an older version)
        with patch.object(self.w, '_selected_photos', return_value=[shots[0], shots[1]]):
            self.w._copy_photo_settings(frozenset({'film'}))
            self.w._paste_photo_settings()
            self.assertEqual((shots[0].optics, shots[1].optics), (new(Optics()), Optics(glow=.4)))
            self.assertTrue(shots[0].film.preset is shots[1].film.preset is source.film.preset)
            self.w._undo()
            self.assertEqual((shots[0].optics, shots[1].optics), (Optics(), Optics(glow=.4)))
            self.w._copy_photo_settings()                               # everything
            self.w._paste_photo_settings()
            self.assertEqual((shots[0].optics, shots[1].optics), (new(Optics()), new(Optics())))
            self.w._undo()
            self.w.film_list.setCurrentRow(next(i for i in range(self.w.film_list.count()) if self.w.film_list.item(i).data(
                Qt.ItemDataRole.UserRole).key == 'cinestill800t'))
            self.w._apply_film(True)
            self.assertEqual((shots[0].optics, shots[1].optics), (new(Optics()), Optics(glow=.4)))
        self.w.list.setCurrentRow(3)
        self.settled()

    def test_resets(self):
        self.w._change_photo('set', optics=replace(Optics(), glow=.4, bloom=.3, vignette=.2))
        self.assertEqual(self.optics.glow_model, 2)
        self.w._reset_grade_group('effects')
        self.assertEqual(self.optics, new(Optics(bloom=.3)))
        self.w._reset_grade_group('optical')
        self.assertEqual(self.optics, Optics())
        self.w._undo()
        self.assertEqual(self.optics, new(Optics(bloom=.3)))
        self.w._reset_selected_photos()
        self.assertEqual(self.optics, Optics())
        self.assertFalse(self.w.current.edited)
        self.settled()

    def test_the_picture_kept_for_the_list_and_the_file(self):
        self.set(replace(Optics(), glow=.8, halation=.7))
        state = EditSettings.from_edit(self.w.current)
        drawn = look_thumbnail.render(self.path, state, source_side=1560)
        np.testing.assert_array_equal(drawn, look_thumbnail.view(self.expected(), state.geometry, state.crop))
        with TemporaryDirectory() as folder:
            cube = build_cube(None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade)
            path, = export_photo(self.path, folder, 'one', Formats(tiff=True), cube, state.optics, state=state)
            single = tifffile.imread(path)
            photo = BatchPhoto(self.path, None, Color(), state.optics, Retouch(), (), None, None, state.tone / 100,
                               state.chroma / 100, state.skin / 100)
            result, = process_batch([photo], destination=Path(folder), suffix='_b', formats=Formats(tiff=True))
            np.testing.assert_array_equal(single, tifffile.imread(result.outputs[0]))
        np.testing.assert_array_equal(single, self.w.preview_pixels)            # (the photo is smaller than the preview)
        self.assertGreater(int(single[300, 445, 0]), int(load_photo(self.path).image[300, 445, 0]) + 3000)

    def test_a_drag_frame_has_the_same_glow(self):
        self.set(replace(Optics(), glow=.8, halation=.7, bloom=.5, diffusion_amount=.5))
        base = self.w.preview_renderer.base
        shot = self.w.current
        colour = (None, shot.tone / 100, shot.chroma / 100, shot.skin / 100, shot.grade, None)
        frame = PreviewRenderer(live=True).render(shot.photo.image, colour, shot.optics, Retouch(), (), None, shot.film,
                                                  base=base, frame_shape=shot.photo.size[::-1])[0]
        self.assertLessEqual(np.abs(frame.astype(int) - self.w.preview_pixels.astype(int)).max(), 1)
        keys = {self.w._pace_key(replace(shot.optics, glow_model=model), Film()) for model in (1, 2)}
        self.assertEqual(len(keys), 2)


if __name__ == '__main__':
    unittest.main()
