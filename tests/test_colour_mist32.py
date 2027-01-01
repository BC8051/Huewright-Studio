"""藍柔, 橘柔 and 綠柔 (colour_mist.py): what each filter does to light, dark and colour, what counts as a lamp, the ring around a sun,
one picture at every size, and records.

The pictures are made here; no model runs, and nothing comes from the maker's pictures. The numbers that the filters are held to were
measured on those: docs/studio/COLOUR-MIST-3.2.md."""
from dataclasses import replace
import hashlib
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
import tifffile

from tone_relay import adobe, colour_mist, copy_settings
from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, apply_cube, build_cube, linear_to_srgb, srgb_to_linear
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest
from tone_relay.exports import Formats, export_photo
from tone_relay.film import Film
from tone_relay.imaging import Optics, load_photo, render_color, resize_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import StudioLight
from tone_relay.retouch import Retouch
from tone_relay.scene_effects import EffectEdit

IDENTITY = build_cube(None, 1., 1., 0., Color())
LUMA = colour_mist.LUMA
BLUE, ORANGE, GREEN = (Optics(diffusion_mode=mode, diffusion_amount=.5) for mode in colour_mist.MODES)
FILTERS = {'blue': BLUE, 'orange': ORANGE, 'green': GREEN}
SIDE = 1100                                         # longer side of most pictures here


def ringed(optics, much=1.):
    return replace(optics, diffusion_ring=much)


def through(optics):
    return np.float32(colour_mist.GLASS[optics.diffusion_mode].through)


def draw(image, optics, cube=IDENTITY, **options):
    return render_color(image, cube, optics, use_gpu=False, depth=None, **{'ai_mattes': {}, **options})


def light(image):
    return srgb_to_linear(image.astype(np.float32) / 65535)


def before(image):
    """The light as the filter gets it, which is where it adds and takes."""
    return colour_mist._before(light(image))


def veil(image, optics=BLUE):
    """The light that a place has from elsewhere (and a little less than that: what it has lost of its own)."""
    return before(draw(image, optics)) - before(image) * through(optics)


def stored(image, soft=.8):
    return np.rint(np.clip(cv2.GaussianBlur(image, (0, 0), soft) if soft else image, 0, 1) * 65535).astype(np.uint16)


def plain(colour, height=733, width=SIDE):
    return np.full((height, width, 3), colour, np.float32)


def away(x, y, height=733, width=SIDE):
    return np.hypot(np.arange(width, dtype=np.float32) - x, np.arange(height, dtype=np.float32)[:, None] - y)


def landscape(sky=(.78, .80, .84), ground=(.30, .25, .20), dark=(.14, .14, .11)):
    """Much sky, a hill, something dark on it: as the pictures that the strengths were measured on. Code values."""
    image = plain(sky)
    image[520:] = ground
    image[560:690, 480:620] = dark
    return stored(image)


def lamp(colour=(1, 1, 1), radius=8, back=.02, x=400., y=250., glow=.5, value=1.):
    """A clipped lamp on a wall; `glow`: what the lens has left around it, as around a street lamp."""
    far = away(x, y)[..., None]
    wall = np.clip(back + glow * np.exp(-np.maximum(far - radius, 0) / 14) * np.float32(colour), 0, .97)
    disc = np.clip(radius + .5 - far, 0, 1)
    return stored(wall * (1 - disc) + np.multiply(colour, value, dtype=np.float32) * disc, 0)


def sunset(radius=9, x=400., y=250.):
    """A clipped sun whose glow is orange, over a dark horizon."""
    far = away(x, y)[..., None]
    image = np.float32([.16, .18, .26]) + .8 * np.exp(-np.maximum(far - radius, 0) / 45) * np.float32([1., .62, .25])
    image[480:] *= .3
    return stored(np.where(far <= radius, 1., np.clip(image, 0, .97)).astype(np.float32))


def street(rows=5, columns=10):
    image = plain((.02,) * 3)
    for y in range(rows):
        for x in range(columns):
            far = away(80 + 105 * x, 80 + 140 * y)[..., None]
            image = np.maximum(image, np.where(far <= 8, 1., .5 * np.exp(-np.maximum(far - 8, 0) / 14)).astype(np.float32))
    return stored(image, 0)


def bright_room():
    """White wall, a clipped window, a dark cabinet and a black curtain beside it."""
    image = plain((.80, .78, .74))
    image[85:465, 422:790] = 1.
    image[56:564, 324:402] = .035
    image[465:, :366] = (.12, .09, .07)
    image[564:, 366:] = (.42, .33, .26)
    return stored(image + np.random.default_rng(5).normal(0, .006, image.shape).astype(np.float32))


def pane(half, wall=(.75, .73, .68), frame=.05):
    """A clipped window with a dark frame: no lamp, whatever its size."""
    image = plain(wall)
    cv2.rectangle(image, (550 - half - 14, 360 - half - 14), (550 + half + 14, 360 + half + 14), (frame,) * 3, -1)
    cv2.rectangle(image, (550 - half, 360 - half), (550 + half, 360 + half), (1, 1, 1), -1)
    return stored(image)


def dress(ground=(.35, .45, .25)):
    """A white dress with folds, clipped where they face the light, in a garden."""
    image = plain(ground)
    folds = np.clip(.93 + .16 * np.sin(np.arange(SIDE, dtype=np.float32) / 10), 0, 1)
    cloth = np.zeros(image.shape[:2], np.float32)
    cv2.fillPoly(cloth, [np.array([[500, 120], [600, 120], [690, 660], [410, 660]], np.int32)], 1.)
    cloth = cv2.GaussianBlur(cloth, (0, 0), 1.5)[..., None]
    return stored(image * (1 - cloth) + folds[None, :, None] * cloth)


def page():
    image = plain((.08, .08, .08))
    image[150:580, 400:700] = 1.
    image[180:550:12, 430:670] = .3
    return stored(image)


def white_sky():
    image = plain((.25, .3, .15))
    image[:400] = 1.
    return stored(image, 2.)


NO_LAMPS = {'bright room': bright_room(), 'pane': pane(33), 'small pane': pane(16), 'window of a dark room': pane(100, (.10, .09, .08)),
            'dress': dress(), 'dress in the dark': dress((.03, .03, .04)), 'page': page(), 'white sky': white_sky(),
            'all white': np.full((400, 600, 3), 65535, np.uint16)}


def lamp_light(image):
    """What `_light` gives to lamps beyond white: together by area (the longer side = 1), and the most in one place."""
    extra = colour_mist._light(*colour_mist._seen(image, IDENTITY), 1.)[1]
    if extra is None:
        return 0., 0.
    extra = extra @ LUMA
    return float(extra.sum()) / max(extra.shape) ** 2, float(extra.max())


def ring(image):
    """The strength of the ring that a picture has."""
    sun = colour_mist.ring_source(image, IDENTITY, BLUE)
    return 0. if sun is None else sun[2]


class Character(unittest.TestCase):
    """What the pictures with and without the glass show."""

    def dark(self, image):
        return linear_to_srgb(light(image)[590:660, 520:580].mean((0, 1))) * 255

    def test_what_happens_to_black_beside_a_bright_sky(self):
        """Measured (darkest 2 % of the landscape, red green blue): 35 37 29 without, 64 70 70 blue, 41 43 26 orange, 36 50 37 green."""
        image = landscape()
        none, blue, orange, green = (self.dark(each) for each in (image, *(draw(image, optics) for optics in FILTERS.values())))
        self.assertTrue(np.all((blue - none > 22) & (blue - none < (48, 48, 64))), blue - none)
        self.assertGreater(blue[2] - none[2], blue[0] - none[0] + 3)
        self.assertTrue(np.all((orange - none > -6) & (orange - none < 13)), orange - none)
        self.assertGreater(orange[0] - none[0], orange[2] - none[2] + 5)
        self.assertTrue(np.all((green - none > -4) & (green - none < 20)), green - none)
        self.assertGreater(green[1] - none[1], max(green[0] - none[0], green[2] - none[2]) + 4)

    def test_an_even_grey_keeps_its_luminance_and_gets_the_colour_of_the_glass(self):
        for name, optics in FILTERS.items():
            for value in (.25, .46, .65):
                drawn = before(draw(stored(plain((value,) * 3, 400, 600), 0), optics))[200, 300]
                grey = before(np.full((1, 1, 3), round(value * 65535), np.uint16))[0, 0]
                with self.subTest(name, value=value):
                    np.testing.assert_allclose(drawn / grey, through(optics), rtol=.01)
                    self.assertAlmostEqual(float(drawn @ LUMA / (grey @ LUMA)), 1., delta=.01)
        # Little colour in blue, much in the other two (blue against red, as in the measured pictures).
        ratios = [through(optics)[2] / through(optics)[0] for optics in FILTERS.values()]
        self.assertTrue(1.05 < ratios[0] < 1.15 and ratios[1] < .65 and .95 < ratios[2] < 1.1, ratios)

    def test_a_blue_sky_at_its_end_turns_pale_and_not_lavender(self):
        """Orange glass, measured: a sky of 199 217 242 is 210 218 225 with it. One step brighter its blue is clipped, and was 255 afterwards."""
        def sky(*colour, optics=ORANGE):
            return draw(np.rint(np.full((300, 450, 3), colour, np.float32) * 257).astype(np.uint16), optics)[150, 225] / 257
        np.testing.assert_allclose(sky(199, 217, 242), (210, 218, 225), atol=5)
        for colour in ((212, 228, 255), (225, 236, 255), (236, 243, 255)):
            red, green, blue = sky(*colour)
            self.assertLess(blue, 244)
            self.assertLess(blue - red, .55 * (255 - colour[0]))
            self.assertGreater(green, red - 2)                                      # (lavender has less green than red)
        self.assertLess(sky(212, 228, 255, optics=GREEN)[2], 251)                   # towards cyan
        self.assertLess(sky(255, 200, 20, optics=GREEN)[0], 250)                    # a yellow petal
        # White and grey are not touched by that rule.
        for optics in FILTERS.values():
            self.assertGreater(sky(255, 255, 255, optics=optics).min(), 253)
        np.testing.assert_allclose(*(sky(246, 246, 246, optics=optics)[1] for optics in (replace(GREEN, diffusion_amount=1e-4), Optics())), atol=.1)

    def test_from_white_to_a_colour_at_its_end_there_is_no_crease(self):
        along = np.linspace(0, 1, SIDE, dtype=np.float32)[None, :, None]
        for end in ((.1, .3, 1), (1, .8, 0), (1, .05, .05), (.7, .85, 1)):
            image = np.repeat(1 - along + along * np.float32(end), 300, 0)
            image = np.rint(image * 65535).astype(np.uint16)
            for name, optics in FILTERS.items():
                row = draw(image, optics)[150].astype(np.float32) / 257
                slopes = np.diff(row[row.min(1) > 25], axis=0)                      # (the code values themselves bend near black)
                with self.subTest(name, end=end):
                    self.assertLess(np.abs(slopes).max(), .6)                       # (a level in two pixels; the picture has a fourth)
                    self.assertLess(np.abs(np.diff(slopes, axis=0)).max(), .15)
            np.testing.assert_allclose(draw(image, replace(ORANGE, diffusion_amount=1e-4)) / 257., image / 257., atol=.05)

    def test_light_is_moved_and_not_added(self):
        image = landscape()
        for name, optics in FILTERS.items():
            for amount in (.25, .5, 1.):
                drawn = before(draw(image, replace(optics, diffusion_amount=amount)))
                with self.subTest(name, amount=amount):
                    np.testing.assert_allclose(drawn.mean((0, 1)) / through(optics) ** (2 * amount), before(image).mean((0, 1)), rtol=.03)
        flat = before(draw(image, BLUE)) / through(BLUE)
        self.assertLess(flat[200, 550, 1], before(image)[200, 550, 1] * .99)        # what the ground has more, the sky has less

    def test_twice_the_slider_is_two_filters(self):
        grey = stored(plain((.46,) * 3, 400, 600), 0)
        for name, optics in FILTERS.items():
            one, two = (before(draw(image, replace(optics, diffusion_amount=amount)))[200, 300]
                        for image, amount in ((draw(grey, optics), .5), (grey, 1.)))
            with self.subTest(name):
                np.testing.assert_allclose(one, two, rtol=.005)

    def test_without_an_amount_nothing_is_touched(self):
        image = lamp()
        with patch.object(colour_mist, '_seen', side_effect=AssertionError('calculated')):
            for mode in colour_mist.MODES:
                optics = Optics(diffusion_mode=mode, diffusion_ring=1.)
                self.assertFalse(colour_mist.active(optics) or optics.active)
                np.testing.assert_array_equal(draw(image, optics), image)
                np.testing.assert_array_equal(draw(image, replace(optics, vignette=.3)), draw(image, Optics(vignette=.3)))

    def test_no_other_mode_enters_the_new_code(self):
        image = lamp()
        with patch.object(colour_mist, '_seen', side_effect=AssertionError('calculated')):
            for mode in ('orton', 'black_mist', 'glimmer'):
                for model in (1, 2):
                    optics = Optics(diffusion_mode=mode, diffusion_amount=.5, glow=.3, glow_model=model)
                    np.testing.assert_array_equal(draw(image, ringed(optics)), draw(image, optics))


class Lamps(unittest.TestCase):
    """How bright a clipped place is taken to be."""

    def test_a_blue_sky_at_its_end_is_no_lamp(self):
        """(It was taken for a blue lamp four times as bright as white, and the ground turned violet.)"""
        below, clipped = (veil(landscape((.50, .75, blue), (.2, .2, .1)))[600, 300] for blue in (.93, 1.))
        self.assertLess(clipped[2], below[2] * 1.45)
        self.assertLess(clipped[2], 5.5 * clipped[1])                             # (18 times as much in the first attempt)
        for colour in ((.5, .75, 1), (1, .78, .02), (1, .1, .12)):                  # sky, petals, a red dress
            image = plain((.18, .2, .15))
            image[200:600, 300:800] = colour
            self.assertEqual(lamp_light(stored(image))[1], 0., colour)

    def test_a_small_clipped_place_in_the_dark_is_one(self):
        for glow, least in ((.5, .05), (0., .012)):                                 # with the glow of a lens, and without any
            with_lamp, without = (veil(lamp(glow=glow * value, value=value))[250, 400 + 50] for value in (1., .7))
            self.assertGreater(with_lamp.min(), least)
            self.assertGreater(with_lamp.min(), 5 * without.max())

    def test_its_halo_falls_off_as_it_was_measured(self):
        """Green, before the curve, around a street lamp, by the distance in % of the longer side: 3.5 .187, 7 .099, 11 .053, 18.5 .020,
        27.5 .007."""
        image = lamp(y=366)
        seen = veil(image)[366, [400 + round(part * SIDE) for part in (.035, .07, .11, .185, .275)], 1]
        for part, wanted, least, most in zip(seen / seen[0], (1, .53, .28, .11, .04), (1, .42, .20, .04, 0), (1, .75, .50, .18, .06)):
            self.assertTrue(least <= part <= most, (seen / seen[0], wanted))
        # Far from all lamps the night stays black: 0 0 1 without the filter, 5 2 17 with it.
        corner = draw(image, BLUE)[620:, 950:].mean((0, 1)) / 257
        self.assertLess(corner.max(), 12)

    def test_it_has_the_colour_of_its_glow(self):
        red, green, blue = veil(sunset())[250, 400 + 66]
        self.assertTrue(red > 1.4 * green and green > 1.4 * blue, (red, green, blue))       # golden
        for colour in ((1, .05, .03), (.05, .1, 1)):                                # a red and a blue lamp in the dark
            light_ = veil(lamp(colour))[250, 400 + 40]
            strong = int(np.argmax(colour))
            self.assertGreater(light_[strong], .03)
            self.assertGreater(light_[strong], 4 * np.delete(light_, strong).max())
            for optics in FILTERS.values():
                self.assertGreater(draw(lamp(colour), optics)[250, 400, strong] / 257, 240)         # (and does not go dull)

    def test_windows_walls_paper_and_a_dress_are_none(self):
        for name, image in NO_LAMPS.items():
            with self.subTest(name):
                self.assertLess(lamp_light(image)[0], .004)
        self.assertGreater(lamp_light(sunset())[0], .06)
        self.assertGreater(lamp_light(lamp())[0], .02)

    def test_a_bright_room_does_not_go_milky(self):
        """5th percentile of the light: .009 without. The first attempt had .125 with blue; a former one of black mist .115."""
        image = bright_room()
        self.assertLess(np.percentile(light(image) @ LUMA, 5), .01)
        for optics, most in ((BLUE, .065), (ORANGE, .035), (GREEN, .045)):
            self.assertLess(np.percentile(light(draw(image, optics)) @ LUMA, 5), most, optics.diffusion_mode)
        for name in ('page', 'white sky', 'window of a dark room', 'dress'):
            added = np.percentile(light(draw(NO_LAMPS[name], BLUE)) @ LUMA, 5) - np.percentile(light(NO_LAMPS[name]) @ LUMA, 5)
            self.assertLess(added, .13, name)

    def test_many_lamps_share(self):
        """A lit street is not fifty times as foggy as one lamp."""
        self.assertGreater(lamp_light(street())[0], 20 * lamp_light(lamp())[0])
        drawn = draw(street(), BLUE)
        self.assertLess(np.median(light(drawn) @ LUMA), .06)
        self.assertLess(np.percentile(veil(street()) @ LUMA, 50), .25)

    def test_nothing_switches(self):
        """Brightness, surroundings, size and place of a lamp in small steps: the picture follows in small steps."""
        def steps(images):
            effects = [(draw(image, ringed(BLUE)).astype(np.float32) - image)[::4, ::4] / 257 for image in images]
            far = away(400, 250)[::4, ::4] > 30
            return max(np.percentile(np.abs(b - a)[far], 99) for a, b in zip(effects[:-1], effects[1:]))
        # (the worst places, of 255: from white to a lamp is a factor of thousands)
        self.assertLess(steps([lamp(value=value) for value in np.arange(.82, .96, .01)]), 42)
        self.assertLess(steps([lamp(back=back) for back in np.arange(.24, .42, .015)]), 55)
        self.assertLess(steps([lamp(radius=radius) for radius in (5, 6, 7, 8, 9, 10, 12, 14, 16, 18, 20, 22, 24, 26)]), 20)
        self.assertLess(steps([lamp(x=400 + part) for part in (0, .25, .5, .75)]), 1.5)

    def test_the_wide_veil_has_no_steps(self):
        """Along a dark wall beside a lamp, in a file four times as wide: neither edges in 16 bits nor more than one level in 8."""
        image = cv2.resize(lamp(radius=12), (4400, 2932), interpolation=cv2.INTER_LINEAR)
        for optics, level in ((BLUE, 1), (ORANGE, 1), (GREEN, 1), (ringed(BLUE), 6)):       # (the ring has an outer edge of 1 %)
            row = draw(image, optics)[1000, 1900:].astype(np.int32)
            self.assertLessEqual(np.abs(np.diff(np.rint(row / 257), axis=0)).max(), level)
            self.assertLess(np.abs(np.diff(row, 2, axis=0)).max(), 160 * level)     # (of 65535: no crease where maps meet)


class Ring(unittest.TestCase):
    """`Optics.diffusion_ring`. The sun of these pictures is at 400, 250 and their middle at 550, 366: the centre of the ring is
    at 460, 296."""
    CENTRE = 399.5 + .4 * 150, 249.5 + .4 * 116.5

    def added(self, image, optics, much=1.):
        return before(draw(image, ringed(optics, much))) - before(draw(image, optics))

    def profile(self, added):
        """The mean of what the ring adds by the distance from its centre, in pixels."""
        far = np.rint(away(*self.CENTRE)).astype(int).ravel()
        return np.stack([np.bincount(far, added[..., c].ravel())[:420] / np.maximum(np.bincount(far), 1)[:420] for c in range(3)], -1)

    def test_at_0_it_is_not_calculated(self):
        with patch.object(colour_mist, '_sun', side_effect=AssertionError('calculated')):
            draw(sunset(), BLUE)

    def test_size_follows_the_radius_slider(self):
        """Measured: 11 % of the longer side at 28 mm, 26 % at 60, 37 % at 80."""
        for slider, wanted in ((.35, .125), (.55, .191), (.69, .258), (.85, .363)):
            profile = self.profile(self.added(sunset(), replace(ORANGE, diffusion_radius=slider)))[:, 1]
            start = round(.06 * SIDE)
            self.assertAlmostEqual((start + int(np.argmax(profile[start:]))) / SIDE, wanted, delta=.1 * wanted)

    def test_it_is_thin_and_a_rainbow(self):
        profile = self.profile(self.added(sunset(), ORANGE))[round(.09 * SIDE):round(.17 * SIDE)]
        red, green, blue = (int(np.argmax(profile[:, channel])) for channel in range(3))
        self.assertTrue(red + 3 < green < blue - 2, (red, green, blue))             # red inside, blue outside
        wide = np.flatnonzero(profile[:, 1] > .5 * profile[:, 1].max())
        self.assertLess(len(wide) / SIDE, .025)

    def test_the_colour_is_what_the_coating_reflects(self):
        def colour(optics):
            return self.profile(self.added(sunset(), optics))[round(.10 * SIDE):round(.15 * SIDE)].sum(0)
        red, green, blue = colour(BLUE)
        self.assertTrue(red > 1.25 * green and green > 3 * blue, (red, green, blue))        # orange to yellow
        red, green, blue = colour(ORANGE)
        self.assertTrue(green > 1.5 * blue and blue > 1.5 * red, (red, green, blue))        # green to cyan
        red, green, blue = colour(GREEN)
        self.assertTrue(red > blue > 1.15 * green, (red, green, blue))              # pink

    def test_it_lies_between_the_sun_and_the_middle_and_the_ghost_beyond(self):
        x, y, strength = colour_mist.ring_source(sunset(), IDENTITY, BLUE)
        np.testing.assert_allclose((x * SIDE - .5, y * 733 - .5), (400, 250), atol=1.)
        self.assertEqual(strength, 1.)
        added = self.added(sunset(), GREEN) @ LUMA
        far = away(399.5 + 1.7 * 150, 249.5 + 1.7 * 116.5)
        self.assertGreater(added[far < 6].mean(), .05)
        self.assertLess(abs(added[(far > 30) & (far < 40)]).mean(), .01)
        # The side towards the sun is the brighter one.
        added = self.added(sunset(), ORANGE)[..., 1]
        at = np.rint(away(*self.CENTRE)) == round(.124 * SIDE)
        side = (np.arange(SIDE) - self.CENTRE[0]) * 150 + (np.arange(733)[:, None] - self.CENTRE[1]) * 116.5
        self.assertGreater(added[at & (side < 0)].mean(), added[at & (side > 0)].mean() * 1.4)

    def test_seen_over_dark_and_hardly_over_white(self):
        sun = colour_mist._sun(*colour_mist._light(*colour_mist._seen(sunset(), IDENTITY), 1.)[1:])
        image = sunset()
        image[:, 420:] = np.maximum(image[:, 420:], round(.985 * 65535))            # a white wall on the right half
        with patch.object(colour_mist, '_sun', return_value=sun):                   # (with the wall there it would be no sun)
            added = (light(draw(image, ringed(ORANGE))) - light(draw(image, ORANGE)))[..., 1]
        at = np.abs(away(*self.CENTRE) - .124 * SIDE) < 2
        dark, bright = (added[at & there].mean() for there in (np.arange(SIDE) < 400, np.arange(SIDE) > 480))
        self.assertGreater(dark, .03)
        self.assertLess(bright, .1 * dark)

    def test_none_without_a_sun(self):
        for name, image in NO_LAMPS.items():
            with self.subTest(name):
                self.assertEqual(ring(image), 0.)
                np.testing.assert_array_equal(draw(image, ringed(BLUE)), draw(image, BLUE))
        for start, end in ((370, 431), (300, 700)):                                 # a short tube and a long one
            tube = np.max([lamp(radius=3, x=x) for x in range(start, end, 4)], 0)
            self.assertGreater(lamp_light(tube)[0], .02)
            self.assertLess(ring(tube), .05)

    def test_it_fades(self):
        by_value = [ring(lamp(value=value)) for value in np.arange(.80, 1.001, .01)]
        by_size = [ring(lamp(radius=radius)) for radius in range(4, 40)]
        for strengths in (by_value, by_size):
            self.assertEqual(max(strengths), 1.)
            self.assertLess(np.abs(np.diff(strengths)).max(), .6)
        self.assertEqual((by_value[0], by_size[-1]), (0., 0.))

    def test_one_ring_at_the_strongest_and_none_among_equals(self):
        """A street at night has none in the maker's picture; and it must not jump from one lamp to another that is a little stronger."""
        weak = np.maximum(lamp(radius=4, glow=.15, x=850, y=500), sunset())
        found = colour_mist.ring_source(weak, IDENTITY, BLUE)
        np.testing.assert_allclose(found[:2], colour_mist.ring_source(sunset(), IDENTITY, BLUE)[:2], atol=.003)
        self.assertGreater(found[2], .9)
        self.assertEqual(ring(np.maximum(lamp(), lamp(x=800))), 0.)
        self.assertEqual(ring(street()), 0.)
        self.assertEqual(ring(street(1, 3)), 0.)

    def test_the_sliders_scale_it(self):
        half, whole = (self.added(sunset(), BLUE, much) for much in (.5, 1.))
        weak = self.added(sunset(), replace(BLUE, diffusion_amount=.25))
        at = np.abs(away(*self.CENTRE) - .125 * SIDE) < 2
        np.testing.assert_allclose(half[at].mean(0), whole[at].mean(0) / 2, rtol=.02, atol=2e-4)
        np.testing.assert_allclose(weak[at].mean(0), whole[at].mean(0) / 2, rtol=.02, atol=2e-4)


class OnePicture(unittest.TestCase):
    """The preview, a part of the 100 % view, the file, a batch."""
    ALL = {**FILTERS, **{f'{name} with ring': ringed(optics) for name, optics in FILTERS.items()}}

    @staticmethod
    def scene(side=3000):
        image = cv2.resize(np.maximum(sunset(), lamp((1, .1, .06), 4, x=900, y=300)), (side, side * 2 // 3), interpolation=cv2.INTER_CUBIC)
        rng = np.random.default_rng(4)
        for _ in range(40):                             # things with edges
            x, y = int(rng.uniform(.05, .9) * side), int(rng.uniform(.5, .6) * side)
            cv2.rectangle(image, (x, y), (x + side // 50, y + side // 30), tuple(int(v) for v in rng.uniform(0, 40000, 3)), -1)
        return image

    def test_the_preview_is_the_file_made_smaller(self):
        full = self.scene()
        small = resize_photo(full, 1560)
        crisp = np.abs(cv2.Laplacian(small.astype(np.float32) / 65535, cv2.CV_32F)).max(-1) > .01
        smooth = cv2.dilate(crisp.astype(np.uint8), np.ones((5, 5), np.uint8)) == 0
        self.assertEqual(ring(full), 1.)
        for name, optics in self.ALL.items():
            file = cv2.resize(draw(full, optics).astype(np.float32) / 257, small.shape[1::-1], interpolation=cv2.INTER_AREA)
            off = np.abs(draw(small, optics).astype(np.float32) / 257 - file)[smooth]
            with self.subTest(name):
                self.assertLess(off.mean(), .03)
                self.assertLess(np.percentile(off, 99), .35)
                self.assertLess(off.max(), 1.5)

    def test_a_part_of_the_full_frame_is_that_part_of_the_file(self):
        full = self.scene(2100)
        for name, optics in self.ALL.items():
            whole = draw(full, optics)
            np.testing.assert_array_equal(draw(full, optics, workers=3), whole)
            for x0, y0, x1, y1 in ((500, 300, 1203, 797), (0, 0, 1, 1), (1337, 5, 2100, 1400), (701, 411, 733, 412)):
                part = draw(full, optics, region=(x0, y0, x1, y1), maps_source=resize_photo(full, 1100))
                with self.subTest(name, x0=x0):
                    np.testing.assert_array_equal(part, whole[y0:y1, x0:x1])

    def test_the_maps_are_of_the_frame_at_hand(self):
        """`maps_source` is the window's copy of the frame for the other effects, made before a sky or petals were laid: the filter sees
        the frame as it is."""
        first, second = self.scene(1560), landscape()
        optics = ringed(BLUE)
        alone = draw(second, optics)
        draw(first, optics)
        np.testing.assert_array_equal(draw(second, optics), alone)
        np.testing.assert_array_equal(draw(second, optics, maps_source=resize_photo(first, 1100)), alone)

    def test_a_new_sky_and_petals_are_seen(self):
        """What is laid on the photo (sky.Plan, scene_effects.Plan) is there before the filter: here a plan that lays a sunset."""
        class Laid:
            def lay(self, image, *_):
                return cv2.resize(sunset(), image.shape[1::-1], interpolation=cv2.INTER_AREA)
        edit = EffectEdit('snow')
        dark = stored(plain((.05,) * 3))
        for region, maps in ((None, None), ((300, 200, 700, 500), resize_photo(dark, 1000))):
            drawn = draw(dark, replace(ringed(BLUE), scene_effects=edit), effects=Laid(), region=region, maps_source=maps)
            np.testing.assert_array_equal(drawn, draw(sunset(), ringed(BLUE), region=region))

    def test_the_lamps_of_the_relighting_are_seen(self):
        lit = Optics(studio_lights=(StudioLight(x=.5, y=.5, strength=1., use_depth=False),))
        image = landscape((.50, .52, .56))
        made = before(draw(image, lit))
        self.assertGreater(np.abs(made - before(image)).max(), .05)
        both = before(draw(image, replace(lit, diffusion_mode='mist_blue', diffusion_amount=.5)))
        np.testing.assert_allclose(both.mean((0, 1)) / through(BLUE), made.mean((0, 1)), rtol=.02)      # (moved from the lit picture)

    def test_only_where_it_is_wanted(self):
        image, matte = sunset(), np.zeros((733, SIDE), np.float32)
        matte[:, :500] = 1.
        for optics in (BLUE, ringed(GREEN)):
            scoped = replace(optics, diffusion_scope='subject')
            drawn = draw(image, scoped, ai_mattes={'subject': matte})
            np.testing.assert_array_equal(drawn[:, 510:], image[:, 510:])
            np.testing.assert_array_equal(drawn[:, :490], draw(image, optics)[:, :490])
            np.testing.assert_array_equal(draw(image, scoped), image)               # (no selection: left out, as black mist)

    def test_a_match_on_parts_of_the_person_is_seen(self):
        """`parts` colour the picture before the filter: a lamp made red by them has a red halo."""
        red = IDENTITY.copy()
        red[..., 1:] *= .1

        class LeftHalfIsRed:
            layers = (True,)

            def mix(self, pixels, guide, plain, shape, y, stop, guard=None, kept=None):
                half = shape[1] // 2
                return np.concatenate((apply_cube(pixels[:, :half], red), plain[:, half:]), 1)

            def whole(self, image, cube):
                return self.mix(image, image, apply_cube(image, cube), image.shape[:2], 0, len(image))
        changed = (before(draw(lamp(x=500), BLUE, parts=LeftHalfIsRed())) - before(lamp(x=500)))[250, 590]      # (on the other half)
        self.assertGreater(changed[0], .03)
        self.assertGreater(changed[0], 2 * changed[1:].max())

    def test_a_film_look_that_prints_white_lower_still_has_lamps(self):
        cube = IDENTITY * np.float32(.7)
        extra = colour_mist._light(*colour_mist._seen(lamp(), cube), 1.)[1]
        self.assertGreater(float(extra.max()), 50.)
        self.assertEqual(colour_mist.ring_source(sunset(), cube, BLUE)[2], 1.)

    def test_odd_sizes(self):
        for shape in ((1, 1, 3), (1, 40, 3), (40, 1, 3), (7, 9, 3), (3, 2000, 3)):
            image = np.full(shape, 65535, np.uint16)
            image[:, :shape[1] // 2] = 900
            for optics in (ringed(BLUE), ringed(replace(GREEN, diffusion_radius=1., diffusion_amount=1.)),
                           replace(ORANGE, diffusion_radius=0.)):
                self.assertEqual(draw(image, optics).shape, shape)

    def test_the_window_the_file_and_a_batch_of_a_photo_never_opened(self):
        optics = ringed(GREEN, .8)
        state = EditSettings(optics=optics)
        colour = None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'photo.tif'
            tifffile.imwrite(path, sunset(), photometric='rgb')
            image = load_photo(path, 1560).image
            settled = PreviewRenderer(scopes=False, gpu=False)
            shown = settled.render(image, (*colour, None), optics, Retouch(), (), None, Film())[0]
            dragged = PreviewRenderer(live=True, gpu=False).render(image, (*colour, None), optics, Retouch(), (), None, Film(),
                                                                   base=settled.base)[0]
            file, = export_photo(path, folder, 'one', Formats(tiff=True), build_cube(*colour), optics, state=state)
            photo = BatchPhoto(path, None, Color(), optics, Retouch(), (), None, None, *colour[1:4])
            result, = process_batch([photo], destination=Path(folder), suffix='_b', formats=Formats(tiff=True))
            file, batch = tifffile.imread(file), tifffile.imread(result.outputs[0])
        np.testing.assert_array_equal(shown, file)
        np.testing.assert_array_equal(batch, file)
        self.assertLessEqual(np.abs(dragged.astype(int) - file.astype(int)).max(), 1)
        self.assertGreater(np.abs(file.astype(int) - image.astype(int)).max(), 3000)


# ------------------------------------------------------------------------------------------------------------ records
def record(state):
    return json.loads(zlib.decompress(encode_state(state)))


def packed(data):
    return zlib.compress(json.dumps(data).encode())


class Records(unittest.TestCase):
    def test_there_and_back(self):
        for optics in (*FILTERS.values(), ringed(GREEN, .35), replace(BLUE, diffusion_scope='sky', diffusion_radius=.9)):
            state, notes = EditSettings(optics=optics), {}
            self.assertEqual(record(state)['settings']['features'], {'colour_mist': 1})     # (an earlier build says that it cannot draw it)
            self.assertEqual(decode_state(encode_state(state), notes).optics, optics)
            self.assertEqual(notes, {})
            packet = adobe.editable_packet(state, adobe.adobe_look(state, 'x'), linear=False)
            self.assertEqual(adobe.packet_settings(packet).optics, optics)
        self.assertNotEqual(look_digest(EditSettings(optics=BLUE)), look_digest(EditSettings(optics=ringed(BLUE))))

    def test_other_photos_have_the_record_they_had(self):
        for optics, digest in ((Optics(), '8b625ab5911b60bc'), (Optics(diffusion_amount=.5), 'eada95c40debe4ef'),
                               (Optics(diffusion_mode='orton', diffusion_amount=.3, glow=.2), 'cde75c74258bc499')):
            data = record(EditSettings(optics=optics))
            self.assertNotIn('diffusion_ring', data['settings']['optics'])
            self.assertNotIn('features', data['settings'])
            # What 3.2.0 (de951ef) wrote for the optics of these photos.
            self.assertEqual(hashlib.sha256(json.dumps(data['settings']['optics'], sort_keys=True).encode()).hexdigest()[:16], digest)

    def test_what_cannot_be_read_is_left_out(self):
        for value in (None, 'x', '1', [], {}, [1], float('nan'), float('inf'), -3, 7, True):
            data = record(EditSettings(optics=ringed(BLUE)))
            data['settings']['optics']['diffusion_ring'] = value
            optics = decode_state(packed(data)).optics
            self.assertTrue(0. <= optics.diffusion_ring <= 1., value)
            self.assertEqual(optics.diffusion_mode, 'mist_blue')
        for value in (None, 7, [], {}, ['mist_blue'], 'mist_violet', 'MIST_BLUE', '', True, float('nan')):
            data = record(EditSettings(optics=ringed(BLUE)))
            data['settings']['optics']['diffusion_mode'] = value
            optics = decode_state(packed(data)).optics
            self.assertEqual((optics.diffusion_mode, optics.diffusion_amount), ('black_mist', .5), value)
        data = record(EditSettings(optics=BLUE))
        data['settings']['features'] = {'colour_mist': 2}
        notes = {}
        self.assertEqual(decode_state(packed(data), notes).optics, BLUE)
        self.assertEqual(notes, {'colour_mist': 2})

    def test_it_is_copied_with_the_effects(self):
        self.assertEqual(copy_settings.modified(EditSettings(optics=ringed(ORANGE))), {'effects'})
        taken = copy_settings.chosen(EditSettings(optics=ringed(ORANGE, .4)), EditSettings(), {'effects'})['optics']
        self.assertEqual((taken.diffusion_ring, taken.diffusion_mode, taken.diffusion_amount), (.4, 'mist_orange', .5))


if __name__ == '__main__':
    unittest.main()
