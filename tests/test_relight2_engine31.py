"""Lamps of version 2 (relight2.py) against scenes whose answer is known (benchmarks/relight2_truth.py). No model."""
from dataclasses import replace
import gc
from pathlib import Path
import sys
from threading import Thread
import unittest
import warnings
import weakref

import cv2
import numpy as np

from tone_relay import relight, relight2
from tone_relay.color import srgb_to_linear
from tone_relay.imaging import Optics
from tone_relay.relight import LightShafts, STUDIO_LIGHT_KINDS, STUDIO_LIGHT_SCOPES, StudioLight, apply_studio_light

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
import relight2_truth as truth      # noqa: E402

SIZE = 224


def edit(*lamps, ambient=0.):
    return Optics(studio_lights=lamps, light_model=2, light_ambient=ambient)


def answer(scene):
    """What a perfect depth model would say of a truth scene."""
    return (1. / (1. - scene.height)).astype(np.float32)


def light(scene, *lamps, live=False, shape=(SIZE, SIZE)):
    """The lamps' light as an array, on the grid of the rig."""
    return np.stack([np.asarray(plane) for plane in relight2.fields(scene, edit(*lamps), shape, live=live).gain])


def picture(rig, linear):
    h, w = linear.shape[:2]
    return np.concatenate([rig.apply(linear[y:y + 96], (h, w), y, min(h, y + 96)) for y in range(0, h, 96)])


def grey(shape, value=.2):
    return np.full((*shape, 3), value, np.float32)


def two_walls(size=(200, 300), near=1., far=.35):
    """A thing on the left half close by, a wall on the right half behind it; matte and photo three times the size."""
    h, w = size
    depth = np.full(size, far, np.float32)
    depth[:, :w // 2] = near
    matte = np.zeros((3 * h, 3 * w), np.float32)
    matte[:, :3 * (w // 2)] = 1.
    photo = np.where(matte[..., None] > .5, np.uint16([42000, 30000, 24000]), np.uint16([9000, 9500, 11000]))
    return depth, matte, photo


class Surface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenes = {name: truth.scene(solids, wall, SIZE) for name, solids, wall in
                      (('sphere', truth.SPHERE, -.3), ('head', truth.HEAD, -.12), ('far', truth.HEAD, -1.2))}

    def test_normals_are_much_nearer_the_truth_than_those_of_version_1(self):
        for name, scene in self.scenes.items():
            with self.subTest(scene=name):
                body = cv2.erode((scene.part >= 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                relative = answer(scene)
                near, far = np.percentile(relative, [96, 4])
                old = relight._surface(np.clip((relative - far) / (near - far), 0, 1).astype(np.float32))[1]
                new = relight2._Relief(relight2.prepare(relative, scene.subject)).normal
                old, new = (truth.angle(n, scene.normal, body) for n in (old, new))
                self.assertLess(new, 14.5)
                self.assertLess(new, .9 * old)

    def test_no_ring_on_the_wall_around_the_subject(self):
        scene = truth.scene(truth.HEAD, -.3, SIZE)
        ring = (scene.part < 0) & (cv2.dilate(scene.subject, np.ones((13, 13))) > 0)
        normal = relight2._Relief(relight2.prepare(answer(scene), scene.subject)).normal
        lean = np.degrees(np.arccos(np.clip(normal[2][ring], -1, 1)))
        self.assertLess(float(np.percentile(lean, 98)), 6.)

    def test_a_tilted_wall_has_no_line_along_the_frame(self):
        # The slope of the outermost pixels was that of a flat wall: a dark or a bright line on every side of the photo.
        rows, columns = np.mgrid[0:140, 0:200].astype(np.float32)
        for plane in (columns, columns[:, ::-1], rows, rows[::-1]):
            relative = 4. + 3. * plane / plane.max()
            for azimuth in (0., 90., 180., 270.):
                plane = light(relight2.prepare(relative), StudioLight(kind='directional', azimuth=azimuth, tilt=60.))[0]
                for side, within in ((plane[:, :4], plane[:, 6:10]), (plane[:, -4:], plane[:, -10:-6]),
                                     (plane[:4], plane[6:10]), (plane[-4:], plane[-10:-6])):
                    self.assertLess(abs(float(side.mean()) - float(within.mean())), .06 * float(within.mean()) + .005)

    def test_the_seam_that_the_depth_model_leaves_behind_an_edge_is_not_lit(self):
        # Real answers rise toward the subject over a few pixels before the edge (measured on portraits: 10 % of the
        # step within 5 grid pixels), and have one or two pixels halfway.
        depth, matte, photo = two_walls()
        clean = relight2.prepare(depth, matte, photo)
        bled = depth.copy()
        bled[:, 150] = .8
        for i in range(1, 7):
            bled[:, 150 + i] += .10 * (1. - i / 7.) ** 2
        lamp = StudioLight(kind='directional', azimuth=0., tilt=60., strength=.6)
        a, b = (light(relight2.prepare(d, matte, photo), lamp)[0] for d in (depth, bled))
        self.assertLess(float(np.abs(a - b).max()), .2 * float(a.max()))
        self.assertGreater(clean.work.surface(clean).steps.sum(), 0)

    def test_relief_without_a_matte_and_with_a_wrong_one(self):
        scene = self.scenes['head']
        lamp = StudioLight(x=.05, y=.2, distance=.1)
        good = light(relight2.prepare(answer(scene), scene.subject), lamp)[0]
        wrong = np.zeros((SIZE, SIZE), np.float32)
        wrong[SIZE // 2:, :SIZE // 3] = 1.                # covers a corner of the shoulder and some wall
        for matte in (None, np.zeros((SIZE, SIZE), np.float32), np.ones((SIZE, SIZE), np.float32), wrong):
            other = light(relight2.prepare(answer(scene), matte), lamp)[0]
            seam = np.abs(np.diff(other - good, axis=1))
            self.assertGreater(float(np.corrcoef(good.ravel(), other.ravel())[0, 1]), .8)
            self.assertLess(float(np.percentile(seam, 99.5)), .25)      # nothing bends along the wrong matte's border


    def test_the_relief_may_have_its_own_matte(self):
        scene = self.scenes['head']
        other = np.zeros((SIZE, SIZE), np.float32)
        other[SIZE // 2:, 20:-20] = 1.
        lamp = StudioLight(x=.05, y=.2, distance=.1)
        plain, split, wrong = (light(relight2.prepare(answer(scene), *mattes), lamp) for mattes in
                               ((scene.subject,), (other, None, False, scene.subject), (other,)))
        np.testing.assert_array_equal(split, plain)
        self.assertGreater(float(np.abs(wrong - plain).max()), 1e-3)


class Shadows(unittest.TestCase):
    def test_no_light_where_the_truth_has_none(self):
        lamps = (dict(x=.02, y=.25, distance=.15), dict(x=.92, y=-.05, distance=.2))
        for solids in (truth.HEAD, truth.HEAD + truth.ARM):
            scene = truth.scene(solids, -.12, SIZE)
            relative = answer(scene)
            near, far = np.percentile(relative, [96, 4])
            flat = np.clip((relative - far) / (near - far), 0, 1).astype(np.float32)
            front = float(np.percentile(scene.height[scene.part >= 0], 85))
            for spot in lamps:
                lamp = StudioLight(softness=.2, strength=1., **spot)
                place = spot['x'], spot['y'], front + relight2.CLEAR + relight2.REACH * spot['distance']
                lit, plain = truth.irradiance(scene, place, reach=.495)
                dark = (plain > .1) & (lit == 0.)
                new = light(relight2.prepare(relative, scene.subject), lamp)[0] / relight2.GAIN
                old = (relight.studio_fields(flat, Optics(studio_lights=(lamp,)))[1] - 1.) / 2.6
                self.assertGreater(int(dark.sum()), 800)
                self.assertGreater(float(old[dark].mean()), .10)
                self.assertLess(float(new[dark].mean()), .45 * float(old[dark].mean()))
                self.assertGreater(float(np.corrcoef(new.ravel(), lit.ravel())[0, 1]), .85)

    def step(self, gap=.5, **lamp):
        """Light along a row across the edge of a thing that stands before a wall, lamp on its left."""
        depth = np.full((160, 320), 1., np.float32)
        depth[:, 160:] = np.exp(-gap)
        matte = (depth == 1.).astype(np.float32)
        lamp = StudioLight(**{**dict(kind='directional', azimuth=180., tilt=45., strength=1.), **lamp})
        return light(relight2.prepare(depth, matte), lamp)[0][80] / relight2.GAIN

    def width(self, row):
        """Grid pixels from the first to the last tenth of the shadow's soft edge on the wall."""
        wall = row[164:300] / row[300]
        dark, bright = np.nonzero(wall < .1)[0], np.nonzero(wall > .9)[0]
        self.assertTrue(len(dark), 'no full shadow at all')
        return int(bright[bright > dark[-1]][0] - dark[-1])

    def test_softness_and_distance_widen_the_edge_of_the_shadow(self):
        crisp, middle, soft = (self.width(self.step(softness=s)) for s in (0., .45, .8))
        self.assertLessEqual(crisp, 6)
        self.assertGreater(middle, crisp + 2)
        self.assertGreater(soft, middle + 3)
        # the same lamp, the blocker farther from the wall: a wider half shadow
        self.assertGreater(self.width(self.step(gap=.6, softness=.45)), self.width(self.step(gap=.2, softness=.45)) + 2)
        small, large = (self.width(self.step(kind='point', x=.05, y=.5, distance=.35, softness=.6, size=s))
                        for s in (.05, .8))
        self.assertGreater(large, small + 2)

    def test_every_kind_casts_a_shadow(self):
        turned = dict(azimuth=180., tilt=45.)
        for kind in STUDIO_LIGHT_KINDS:
            with self.subTest(kind=kind):
                row = self.step(kind=kind, x=.12, y=.5, distance=.3, cone=80., softness=.2,
                                **(turned if kind != 'ring' else {}))
                self.assertGreater(float(row[120]), .05)
                self.assertLess(float(row[165:172].max()), .25 * float(row[120]))

    def test_no_black_slab_on_a_far_background_and_none_from_the_border(self):
        near, far = self.step(gap=.5, softness=.1), self.step(gap=3., softness=.1)
        self.assertLess(float(near[165]), .02)
        self.assertGreater(float(far[165:].min()), .9 * float(far[300]))
        depth = np.full((160, 240), .5, np.float32)
        clean = light(relight2.prepare(depth), StudioLight(x=-.3, y=.5, distance=.05, softness=.2))[0]
        depth[:, :2] = 1.                               # an error of the depth model along the border
        odd = light(relight2.prepare(depth), StudioLight(x=-.3, y=.5, distance=.05, softness=.2))[0]
        ratio = odd[:, 12:] / clean[:, 12:]
        self.assertLess(float(ratio.max() / ratio.min()), 1.35)

    def test_an_even_surface_does_not_shade_itself(self):
        y, x = np.mgrid[0:220, 0:220].astype(np.float32) / 220.
        slope = 1. + .5 * x + .2 * y                    # a wall that recedes to the left
        for lamp in (StudioLight(x=.9, y=.1, distance=.1, softness=0.),
                     StudioLight(x=.9, y=.1, distance=.1, softness=.7),
                     StudioLight(kind='directional', azimuth=0., tilt=55., softness=0.)):
            scene = relight2.prepare(slope)
            relief = scene.work.surface(scene)
            self.assertGreater(float(relight2._visibility(relief, lamp, False)[8:-8, 8:-8].min()), .97)
            ball = truth.scene(truth.SPHERE, -1.5, SIZE)
            ball_scene = relight2.prepare(answer(ball), ball.subject)
            seen = relight2._visibility(ball_scene.work.surface(ball_scene), lamp, False)
            way = (np.float64([.9, .1, .22 + .175]) - ball.points if lamp.kind == 'point' else
                   np.broadcast_to(relight2._toward(lamp), ball.points.shape))
            facing = (way * ball.normal).sum(-1) > .3 * np.linalg.norm(way, axis=-1)
            facing &= cv2.erode(ball.subject, np.ones((5, 5))) > 0
            self.assertGreater(float(seen[facing].min()), .9)

    def test_live_and_settled_differ_little(self):
        scene = truth.scene(truth.HEAD + truth.ARM, -.12, SIZE)
        known = relight2.prepare(answer(scene), scene.subject)
        for lamp in (StudioLight(), StudioLight(x=-.1, y=.2, distance=.1, softness=.2),
                     StudioLight(kind='softbox', x=1.1, y=.2, azimuth=0., tilt=40., softness=.8, size=.7),
                     StudioLight(kind='directional', azimuth=250., tilt=60., softness=0.)):
            live, settled = light(known, lamp, live=True), light(known, lamp)
            stops = np.abs(np.log2((1. + live) / (1. + settled)))
            self.assertLess(float(stops.mean()), .03)
            self.assertLess(float(np.percentile(stops, 99)), .30)


class Edges(unittest.TestCase):
    def leak(self, scene, lamp, side):
        """Stops of light just outside the subject, less what the wall has anyway, at an output `side` pixels long."""
        shape = side * 2 // 3, side
        rig = relight2.fields(scene, edit(lamp), shape)
        row = rig.apply(grey((1, side), .1), shape, shape[0] // 2, shape[0] // 2 + 1)[0, :, 0]
        stops = np.log2(row / .1)
        edge, reach = side // 2, round(.012 * side)
        away = float(stops[edge + 6 * reach])
        return float(np.maximum(stops[edge + 1:edge + reach] - away, 0.).mean()), float(stops[edge - 3 * reach])

    def test_light_on_the_subject_does_not_glow_past_it_whatever_the_output_size(self):
        depth, matte, photo = two_walls()
        scene = relight2.prepare(depth, matte, photo, fine=True)
        for lamp in (StudioLight(kind='directional', azimuth=0., tilt=0., strength=.8, scope='subject'),
                     StudioLight(kind='spot', x=.35, y=.5, cone=30., softness=1., strength=1., scope='subject'),
                     StudioLight(kind='point', x=.2, y=.5, distance=0., size=0., strength=1., softness=.1)):
            small, inside = self.leak(scene, lamp, 1560)
            large, _ = self.leak(scene, lamp, 4320)
            self.assertGreater(inside, .4)
            self.assertLess(small, .03)
            self.assertLess(large, .03)
            self.assertAlmostEqual(small, large, delta=.015)

    def test_the_edge_follows_the_fine_matte_where_the_photo_shows_none(self):
        depth, matte, photo = two_walls()
        depth = np.roll(depth, 2, axis=1)                       # the depth model is two of its pixels off
        depth[:, :2] = 1.
        photo[:] = 20000
        lamp = StudioLight(kind='directional', azimuth=0., tilt=60., softness=0.)
        rows = {}
        for fine in (False, True):
            scene = relight2.prepare(depth, matte, photo, fine=fine)
            scene.work.surface(scene).normal[2][:, 152:] = .5   # (another light on the wall than on the thing)
            rows[fine] = light(scene, lamp)[0][300]
        near, far = float(rows[True][430]), float(rows[True][470])
        self.assertGreater(abs(near - far), .2)
        right = np.where(np.arange(430, 470) < 450, near, far)
        error = {fine: float(np.abs(row[430:470] - right).mean()) for fine, row in rows.items()}
        self.assertLess(error[True], .6 * error[False])

    def test_background_light_stays_off_the_subject(self):
        depth, matte, photo = two_walls()
        scene = relight2.prepare(depth, matte, photo, fine=True)
        lamp = StudioLight(x=.5, y=.5, distance=.2, strength=1., scope='background')
        rig = relight2.fields(scene, edit(lamp), (1000, 1500))
        out = picture(rig, grey((1000, 1500)))
        self.assertEqual(float(np.abs(out[:, :740] - .2).max()), 0.)
        self.assertGreater(float(out[:, 760:900].min()), .24)

    def test_the_light_of_a_scope_reaches_its_edge(self):
        depth, matte, photo = two_walls()
        scene = relight2.prepare(depth, matte, photo, fine=True)
        lamp = StudioLight(kind='directional', azimuth=0., tilt=0., strength=.8)
        for scope, inner, edge in (('subject', 700, 748), ('background', 800, 752)):
            rig = relight2.fields(scene, edit(replace(lamp, scope=scope)), (1000, 1500))
            row = rig.apply(grey((1, 1500)), (1000, 1500), 500, 501)[0, :, 0]
            self.assertAlmostEqual(float(row[edge]), float(row[inner]), delta=.01)

    def test_one_light_for_every_output_size(self):
        scene = truth.scene(truth.HEAD, -.12, SIZE)
        photo = (truth.photograph(scene) * 65535).astype(np.uint16)
        known = relight2.prepare(answer(scene), scene.subject, photo)
        rig = edit(StudioLight(x=-.1, y=.2, distance=.1, temperature=3500), ambient=.2)
        outputs = [picture(relight2.fields(known, rig, (side, side)), grey((side, side))) for side in (1560, 520, 3120)]
        small = [cv2.resize(p, (260, 260), interpolation=cv2.INTER_AREA) for p in outputs]
        for other in small[1:]:
            self.assertLess(float(np.abs(other - small[0]).max()), .012)
            self.assertLess(float(np.abs(other - small[0]).mean()), .0006)


class Tones(unittest.TestCase):
    def rig(self, gain, keep=1.):
        planes = np.asarray(gain, np.float32)
        return relight2.Rig(planes.reshape(len(planes), 1, -1), keep)

    def through(self, colour, gain, keep=1.):
        gain = np.atleast_2d(np.asarray(gain, np.float32))
        n = gain.shape[1]
        row = np.broadcast_to(np.float32(colour), (1, n, 3)).copy()
        return self.rig(gain, keep).apply(row, (1, n), 0, 1)[0]

    def test_untouched_pixels_are_bit_exact(self):
        values = np.random.default_rng(3).random((40, 60, 3), np.float32) * 1.2 - .1
        rig = relight2.Rig(np.zeros((1, 10, 15), np.float32), 1.)
        np.testing.assert_array_equal(rig.apply(values, (40, 60), 0, 40), values)
        depth, matte, photo = two_walls()
        scene = relight2.prepare(depth, matte, photo, fine=True)
        rig = relight2.fields(scene, edit(StudioLight(scope='subject')), (40, 60))
        out = rig.apply(values, (40, 60), 0, 40)
        np.testing.assert_array_equal(out[:, 33:], values[:, 33:])
        self.assertGreater(float(np.abs(out[:, :27] - values[:, :27]).max()), .05)

    def test_ambient_takes_the_photo_down_everywhere_whites_too(self):
        depth, matte, photo = two_walls()
        scene = relight2.prepare(depth, matte, photo, fine=True)
        lamp = StudioLight(kind='directional', azimuth=0., tilt=0., scope='subject')
        for ambient in (.25, 1.):
            rig = relight2.fields(scene, edit(lamp, ambient=ambient), (60, 90))
            # The middle tones go down by the stops asked for. White, which was brighter than the photo shows, by less:
            # a white shirt in the lamps' shadow would be a dead grey otherwise.
            for value, least, most in ((.02, 1., 1.001), (.2, 1., 1.02), (.5, 1.02, 1.1), (1., 1.35, 1.7)):
                out = rig.apply(grey((60, 90), value), (60, 90), 0, 60)
                loss = out[:, 50:] / (value * 2. ** (-relight2.AMBIENT_STOPS * ambient))
                self.assertGreater(float(loss.min()), least - 1e-4)
                self.assertLess(float(loss.max()), most)
                self.assertGreater(float(out[:, :40].min()), 1.2 * float(out[:, 50:].max()))

    def test_no_pixel_stays_white_while_its_neighbours_go_down(self):
        # The white dot of the prototype (P_p3m_22_face, right edge): `apply_studio_light` puts clipped pixels back
        # as they were, which is right as long as light is only added; with the ambient light turned down they stay
        # at 1 among neighbours that dim.
        values = np.float32([.9, .97, .999, 65534 / 65535, 1., 1.001, .999, .97])
        row = np.repeat(values[None, :, None], 3, axis=2)
        planes = tuple(np.full((1, 8), v, np.float32) for v in (.55, .55, .55, 0.))
        self.assertEqual(float(apply_studio_light(row, planes, LightShafts())[0, 4, 0]), 1.)      # the cause
        for gain in (0., .05, .6, 3.):
            out = self.rig(np.full((1, 8), gain), .55).apply(row, (1, 8), 0, 1)[0, :, 0]
            self.assertLess(float(np.abs(np.diff(out[2:7])).max()), .004)       # (the values lie up to .001 apart)
            self.assertTrue((np.diff(out[:6]) > 0.).all())

    def test_more_light_is_always_brighter_and_never_over_white(self):
        gain = np.linspace(0., 10., 400)
        rng = np.random.default_rng(4)
        lamps = np.float32([(1., 1., 1.), (1., .6, .3), (.6, .8, 1.), (1., 0., 0.), (0., 0., 1.), (.3, 1., .2)])
        colours = np.vstack([rng.random((40, 3)),
                             [(.02, .015, .01), (.9, .55, .42), (.99, .97, .95), (0., .3, .9), (1., 1., .1)]])
        for keep, lamp in ((k, lamp) for k in (1., .5, .1) for lamp in lamps):
            for colour in colours:
                out = self.through(colour, lamp[:, None] * gain, keep)
                self.assertGreaterEqual(float(np.diff(out, axis=0).min()), -2e-6)
                self.assertLessEqual(float(out.max()), 1. + 1e-6)
        self.assertTrue((self.through((1., 1., 1.), gain) > 1. - 1e-6).all())         # clipped white stays white

    def test_bright_skin_goes_to_the_lamps_colour_without_a_break(self):
        cold = np.float32([.45, .75, 1.])[:, None]
        reach = np.linspace(0., 8., 500)
        for skin in ((.48, .30, .22), (.62, .42, .33), (.88, .55, .44), (.97, .85, .78)):
            out = self.through(skin, cold * reach)
            ratio = out[:, 2] / out[:, 0]                               # blue over red: from skin toward cold
            self.assertGreater(float(np.diff(ratio)[:200].min()), -1e-5)
            self.assertGreater(float(ratio[60]), float(ratio[0]) + .1)          # a gain of 1.4, 1.7, 2 in R, G, B
        self.assertGreater(float(self.through((.62, .42, .33), cold * 8.).min()), .9)       # in the end white
        # Along a forehead: version 1 stopped tinting from 0.63 on; the same lamp now changes neighbours alike.
        ramp = np.repeat(np.linspace(.3, .999, 700, dtype=np.float32)[None, :, None], 3, 2) * np.float32([1., .7, .58])
        out = self.rig(np.repeat(cold, 700, 1) * 1.2).apply(ramp, (1, 700), 0, 1)[0]
        self.assertLess(float(np.abs(np.diff(out, 2, axis=0)).max()), 2e-4)
        self.assertGreater(float((out[:, 2] / out[:, 0]).min()), .58 * 1.2)

    def test_neutral_light_keeps_the_hue_of_skin(self):
        out = self.through((.62, .42, .33), np.linspace(0., 4., 50))
        share = (out[:, 1] - out[:, 2]) / (out[:, 0] - out[:, 2])
        self.assertLess(float(np.ptp(share)), .005)

    def test_no_steps_in_a_smooth_sky(self):
        depth = np.zeros((120, 180), np.float32) + .1
        depth[90:] = np.linspace(.1, 1., 30)[:, None]
        scene = relight2.prepare(depth, None, np.full((720, 1080, 3), 40000, np.uint16))
        rig = relight2.fields(scene, edit(StudioLight(x=.2, y=.1, distance=.6), ambient=.3), (720, 1080))
        sky = np.repeat(np.linspace(.4, .8, 1080, dtype=np.float32)[None, :, None], 3, 2)
        out = np.concatenate([rig.apply(sky, (720, 1080), y, y + 1) for y in range(0, 480, 8)])[..., 0]
        self.assertLess(float(np.abs(np.diff(out, 2, axis=1)).max()), 1.5 / 255 / 4)
        self.assertLess(float(np.abs(np.diff(out, axis=1)).max()), 1.5 / 255)


class Direction(unittest.TestCase):
    def test_light_comes_from_the_azimuth_for_every_kind(self):
        scene = truth.scene(truth.SPHERE, -1.5, SIZE)
        known = relight2.prepare(answer(scene), scene.subject)
        middle, off = SIZE // 2, round(.15 * SIZE)
        for kind in STUDIO_LIGHT_KINDS[1:]:
            for azimuth, near in ((180., (0, -1)), (0., (0, 1)), (270., (-1, 0)), (90., (1, 0))):
                away = -near[0], -near[1]
                a = np.radians(azimuth)
                # a lamp stands on the side its light comes from; light from one direction has no place
                lamp = StudioLight(kind=kind, x=.5 + .55 * np.cos(a), y=.5 + .55 * np.sin(a), azimuth=azimuth, tilt=60.,
                                   distance=.2, cone=60., strength=1.)
                plane = light(known, lamp)[0]
                lit, dark = (float(plane[middle + dy * off, middle + dx * off]) for dy, dx in (near, away))
                with self.subTest(kind=kind, azimuth=azimuth):
                    self.assertGreater(lit, 2. * dark + .05)
                if kind == 'directional':
                    continue
                # turned round, the lamp looks away from the scene
                backwards = light(known, replace(lamp, azimuth=(azimuth + 180.) % 360.))[0]
                self.assertLess(float(backwards[middle, middle]), .5 * float(plane[middle, middle]))

    def test_mirror_and_quarter_turn(self):
        scene = truth.scene(truth.HEAD + truth.ARM, -.12, 168)
        rng = np.random.default_rng(11)
        relative = answer(scene)[:, 16:-16] + rng.normal(0., .0005, (168, 136)).astype(np.float32)
        matte = scene.subject[:, 16:-16]
        photo = (truth.photograph(scene)[:, 16:-16] * 65535).astype(np.uint16)
        for kind in STUDIO_LIGHT_KINDS:
            for scope in ('all', 'subject'):
                lamp = StudioLight(kind=kind, x=.15, y=.1, azimuth=215., tilt=50., distance=.2, strength=1., cone=50.,
                                   softness=.4, scope=scope)
                plain = light(relight2.prepare(relative, matte, photo), lamp)[0]
                flipped = light(relight2.prepare(*(np.ascontiguousarray(p[:, ::-1]) for p in (relative, matte, photo))),
                                replace(lamp, x=1. - lamp.x, azimuth=(180. - lamp.azimuth) % 360.))[0]
                turned = light(relight2.prepare(*(np.ascontiguousarray(np.rot90(p)) for p in (relative, matte, photo))),
                               replace(lamp, x=lamp.y, y=1. - lamp.x, azimuth=(lamp.azimuth - 90.) % 360.))[0]
                for name, other in (('mirror', flipped[:, ::-1]), ('turn', np.rot90(turned, -1))):
                    with self.subTest(kind=kind, scope=scope, change=name):
                        difference = np.abs(other - plain) / relight2.GAIN
                        self.assertLess(float(difference.mean()), .002)
                        self.assertLess(float(np.percentile(difference, 99.5)), .06)


class Behaviour(unittest.TestCase):
    def test_flat_lamps_need_nothing_of_the_photo(self):
        lamp = StudioLight(use_depth=False, x=.2, y=.4)
        scene = relight2.prepare(None)
        plane = light(scene, lamp, shape=(600, 900))[0]
        self.assertEqual(plane.shape, (512, 768))
        self.assertGreater(float(plane.min()), 0.)
        with self.assertRaises(ValueError):
            relight2.fields(scene, edit(replace(lamp, use_depth=True)), (600, 900))
        with self.assertRaises(ValueError):
            relight2.fields(scene, edit(replace(lamp, scope='subject')), (600, 900))
        depth, matte, photo = two_walls()
        flat = light(relight2.prepare(depth, matte, photo), lamp)[0]
        rows = np.abs(np.diff(flat, axis=1)).max()
        self.assertLess(float(rows), .02)                       # no relief and no shadow at the edge of the subject
        flat = relight2.prepare(None, matte, photo, fine=True)
        only = light(flat, replace(lamp, scope='subject'), shape=(600, 900))[0]
        self.assertEqual(float(only[:, 460:].max()), 0.)
        self.assertGreater(float(only[:, :440].min()), .1)

    def test_near_and_far_select_what_version_1_selected(self):
        depth = np.repeat(np.linspace(.3, 1., 240, dtype=np.float32)[None], 120, 0)
        near, far = np.percentile(depth, [96, 4])
        zone = relight.smoothstep(.44, .76, np.clip((depth - far) / (near - far), 0, 1))
        scene = relight2.prepare(depth)
        self.assertLess(float(np.abs(scene.work.surface(scene).zone - zone).max()), .02)
        lamp = StudioLight(use_depth=False, x=.5, y=.5)
        whole = light(scene, lamp)[0]
        for scope, weight in (('near', zone), ('far', 1. - zone)):
            np.testing.assert_allclose(light(scene, replace(lamp, scope=scope))[0], whole * weight, atol=.03)

    def test_one_lamp_moves_and_the_others_are_kept(self):
        scene = truth.scene(truth.HEAD, -.12, 128)
        known = relight2.prepare(answer(scene), scene.subject)
        lamps = [StudioLight(x=x, y=.2) for x in (.1, .4, .7, .9)]
        light(known, *lamps)
        before = dict(known.work.lamps)
        relief = known.work.relief
        for i in range(1, 31):
            lamps[2] = replace(lamps[2], x=.7 + .005 * i)
            light(known, *lamps, live=True)
        after = dict(known.work.lamps)
        self.assertEqual(sum(after.get(key) is plane for key, plane in before.items()), 3)
        self.assertLessEqual(len(after), known.work.LAMPS)
        self.assertIs(known.work.relief, relief)
        # strength, colour and temperature do not ask for a new light
        light(known, *(replace(lamp, strength=.2, temperature=3000, color=(1., .5, .2)) for lamp in lamps), live=True)
        self.assertTrue(all(known.work.lamps.get(key) is plane for key, plane in after.items()))
        gone = weakref.ref(known.work)
        del known, relief, before, after
        gc.collect()
        self.assertIsNone(gone())

    def test_a_drag_with_four_lamps_shows_all_four(self):
        scene = truth.scene(truth.HEAD, -.12, 128)
        lamps = [StudioLight(x=.1, y=.2), StudioLight(x=.8, temperature=3000), StudioLight(x=.4, y=.9),
                 StudioLight(x=.9, y=.1)]
        dragged = relight2.prepare(answer(scene), scene.subject)
        light(dragged, *lamps)
        for x in (.11, .13, .17):
            lamps[0] = replace(lamps[0], x=x)
            shown = light(dragged, *lamps, live=True)
        lamps[3] = replace(lamps[3], strength=.3)               # another control of a lamp that rested until now
        shown = light(dragged, *lamps, live=True)
        plain = light(relight2.prepare(answer(scene), scene.subject), *lamps)
        self.assertLess(float(np.abs(shown - plain).mean()), .01)

    def test_threads_get_the_same_light(self):
        scene = truth.scene(truth.HEAD, -.12, 160)
        photo = (truth.photograph(scene) * 65535).astype(np.uint16)
        known = relight2.prepare(answer(scene), scene.subject, photo)
        lamps = [StudioLight(x=x, y=.2, softness=.3) for x in (.0, .3, .6, .9)]
        expected = light(relight2.prepare(answer(scene), scene.subject, photo), *lamps)
        found, failed = [], []

        def work(order):
            try:
                for _ in range(3):
                    known.work.lamps.clear()
                    light(known, *(lamps[i] for i in order))
                found.append(light(known, *lamps))
            except Exception as error:
                failed.append(error)
        threads = [Thread(target=work, args=(order,)) for order in ((0, 1, 2, 3), (3, 2, 1, 0), (1, 3, 0, 2))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failed, [])
        for other in found:
            np.testing.assert_array_equal(other, expected)

    def test_any_input_gives_finite_light_and_stays_as_it_was(self):
        rng = np.random.default_rng(31)
        shapes = ((1, 1), (1, 2), (2, 3), (3, 2), (1, 60), (60, 1), (14, 518), (37, 70), (90, 60))
        count = 0
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            for shape in shapes:
                ramp = np.linspace(0, 1, shape[0] * shape[1]).reshape(shape)
                for content in (np.zeros(shape), np.ones(shape), rng.random(shape) * 6., ramp, (ramp % .3 > .15) * 5.):
                    relative = content.astype(np.float32)
                    matte = rng.random((shape[0] * 3, shape[1] * 3)).astype(np.float32) if count % 3 else None
                    photo = rng.integers(0, 65535, (shape[0] * 4, shape[1] * 4, 3), np.uint16) if count % 2 else None
                    given = [p for p in (relative, matte, photo) if p is not None]
                    before = [p.copy() for p in given]
                    for p in given:
                        p.setflags(write=False)
                    scene = relight2.prepare(relative, matte, photo)
                    for _ in range(3):
                        end = lambda: float(rng.choice([0., 1., rng.random()]))
                        pick = lambda *values: float(rng.choice(values))
                        scopes = STUDIO_LIGHT_SCOPES if matte is not None else STUDIO_LIGHT_SCOPES[:3]
                        lamp = StudioLight(
                            kind=str(rng.choice(STUDIO_LIGHT_KINDS)), scope=str(rng.choice(scopes)),
                            x=float(rng.uniform(-1, 2)), y=pick(-1., .5, 2.), distance=end(), strength=end(),
                            size=end(), softness=end(), azimuth=pick(0., 90., 200., 359.), tilt=pick(0., 40., 75.),
                            cone=pick(5., 35., 85.), color=(pick(0., 1.), pick(0., 1.), pick(0., 1.)),
                            temperature=int(pick(2000, 6500, 10000)), use_depth=bool(rng.integers(2)))
                        # one lamp on a point of the surface itself
                        close = StudioLight(x=.5 / shape[1], y=.5 / shape[0], distance=0., size=0., strength=1.)
                        rig = relight2.fields(scene, edit(lamp, close, ambient=end()), (31, 47),
                                              live=bool(rng.integers(2)))
                        out = rig.apply(rng.random((31, 47, 3), np.float32), (31, 47), 0, 31)
                        self.assertTrue(np.isfinite(out).all())
                        self.assertTrue((out >= 0.).all() and (out <= 1. + 1e-5).all())
                        count += 1
                    for p, was in zip(given, before):
                        np.testing.assert_array_equal(p, was)
        self.assertEqual(count, 135)

    def test_the_same_twice_and_a_tile_equals_the_whole(self):
        scene = truth.scene(truth.HEAD, -.12, 160)
        photo = (truth.photograph(scene) * 65535).astype(np.uint16)
        rig = edit(StudioLight(kind='softbox', x=.1, y=.1, azimuth=215., tilt=40.),
                   StudioLight(temperature=3000, x=.9), ambient=.3)
        first, second = (relight2.fields(relight2.prepare(answer(scene), scene.subject, photo), rig, (300, 300))
                         for _ in range(2))
        linear = srgb_to_linear(np.random.default_rng(2).random((300, 300, 3), np.float32))
        whole = first.apply(linear, (300, 300), 0, 300)
        np.testing.assert_array_equal(whole, second.apply(linear, (300, 300), 0, 300))
        part = first.apply(linear[100:140, 60:90], (300, 300), 100, 140, slice(60, 90))
        np.testing.assert_allclose(part, whole[100:140, 60:90], atol=2e-6)


if __name__ == '__main__':
    unittest.main()
