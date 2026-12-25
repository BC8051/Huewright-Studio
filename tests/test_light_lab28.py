"""Light Lab prototypes (QA study L3): off by default, and what each one promises when switched on."""
import os
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import creative_rays as R, light_lab as LL
from tone_relay.color import Color, build_cube
from tone_relay.imaging import Optics, render_color


def lamp_frame(h=240, w=360, colour=(1., 1., 1.), bg=.02):
    im = np.full((h, w, 3), bg, np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    disc = np.clip(6. - np.hypot(xx - w * .35, yy - h * .4) + .5, 0, 1)[..., None]
    return ((im * (1 - disc) + np.array(colour, np.float32) * disc) * 65535 + .5).astype(np.uint16)


def room(h=160, w=240):
    """Nearness: a far wall, a floor that comes toward the camera, one near pillar in the middle."""
    near = np.full((h, w), .15, np.float32)
    near[h // 2:] = np.linspace(.15, .9, h - h // 2, dtype=np.float32)[:, None]
    near[20:, 110:130] = .8
    return near


def lab(names):
    return patch.dict(os.environ, {LL.ENV: names})


class SwitchTest(unittest.TestCase):
    def test_nothing_is_on_without_the_variable(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(LL.ENV, None)
            self.assertFalse(LL.enabled('rays3d') or LL.enabled('psfglow'))
        with lab('psfglow, rays3d'):
            self.assertTrue(LL.enabled('rays3d') and LL.enabled('psfglow'))
            self.assertFalse(LL.enabled('rays'))

    def test_glow_pixels_change_only_with_the_switch(self):
        im, cube = lamp_frame(), build_cube(None, .65, .85, .4, Color())
        os.environ.pop(LL.ENV, None)
        plain = render_color(im, cube, Optics(glow=1., halation=.5), use_gpu=False, depth=None, ai_mattes={})
        with lab('something-else'):
            other = render_color(im, cube, Optics(glow=1., halation=.5), use_gpu=False, depth=None, ai_mattes={})
        with lab('psfglow'):
            psf = render_color(im, cube, Optics(glow=1., halation=.5), use_gpu=False, depth=None, ai_mattes={})
        self.assertTrue(np.array_equal(plain, other))
        self.assertFalse(np.array_equal(plain, psf))

    def test_rays_of_the_photo_emitters_stay_with_the_p8_engine(self):
        rng = np.random.default_rng(1)
        im = (rng.uniform(.1, .9, (120, 180, 3)) * 65535).astype(np.uint16)
        depth = room(120, 180)
        os.environ.pop(LL.ENV, None)
        for mode in ('forest', 'backlight', 'ambient', 'smoke'):
            edit = R.new_edit(mode)
            R.clear_cache()
            plain = R.render(im, im, edit, depth=depth, quality='drag')
            with lab('rays3d'):
                R.clear_cache()
                self.assertTrue(np.array_equal(plain, R.render(im, im, edit, depth=depth, quality='drag')), mode)
        self.assertIsNone(LL.render_rays3d(im, R.new_edit('stage').parsed(), None))       # no depth: the P8 engine


class PsfGlowTest(unittest.TestCase):
    def test_the_point_spread_moves_light_and_adds_none(self):
        self.assertAlmostEqual(float(LL.psf_weights().sum()), 1., places=6)
        rng = np.random.default_rng(3)
        lin = rng.uniform(0., .5, (96, 128, 3)).astype(np.float32)        # nothing near the clip point: boost is 1
        boost, spread = LL.psf_glow_field(lin, .5)
        self.assertTrue(np.allclose(boost, 1.))
        out = LL.psf_glow_apply(lin, boost, spread, 1.)
        self.assertAlmostEqual(float(out.mean() / lin.mean()), 1., delta=.01)

    def test_a_red_lamp_has_a_red_halo_and_far_blacks_stay_black(self):
        im = lamp_frame(colour=(1., .05, .03))
        lin = LL._to_linear(im)
        boost, spread = LL.psf_glow_field(lin, .45)
        out = LL.psf_glow_apply(lin, boost, spread, 1.)
        h, w = out.shape[:2]
        ring = out[int(h * .4), int(w * .35) + 12]
        self.assertGreater(ring[0], 5 * ring[1])
        self.assertGreater(ring[0], 2 * lin[0, 0, 0])
        corner = out[:10, -10:].mean()
        self.assertLess(corner, lin[:10, -10:].mean() * 1.6)


class VolumeTest(unittest.TestCase):
    def test_a_near_pillar_shadows_the_air_behind_it_and_is_not_veiled_by_a_lamp_behind_it(self):
        near = room()
        h, w = near.shape
        lamp = LL.Lamp3D('point', .15, .25, .2, 0., 0., dust=0.)                 # at the left, far back
        vol = LL.volume_light(near, lamp, work=240)
        air, surf = LL.read_volume(vol, near, (h, w))
        flat = near.copy()
        flat[20:, 110:130] = .15
        flat[h // 2:, 110:130] = near[h // 2:, 100:101]
        air0, _ = LL.read_volume(LL.volume_light(flat, lamp, work=240), flat, (h, w))
        behind = (slice(30, 70), slice(140, 170))            # far wall, on the side away from the lamp
        self.assertLess(air[behind].mean(), .6 * air0[behind].mean())            # the pillar's shadow in the air
        lit = (slice(30, 70), slice(60, 100))
        self.assertGreater(air[lit].mean(), .9 * air0[lit].mean())               # nothing between lamp and this air
        pillar = (slice(30, 70), slice(114, 126))
        self.assertLess(air[pillar].mean(), .5 * air[lit].mean())                # the beam is behind the pillar
        self.assertLess(surf[pillar].mean(), .05)                                # and does not light its front

    def test_a_lamp_in_front_lights_the_pillar(self):
        near = room()
        lamp = LL.Lamp3D('point', .30, .35, .97, 0., 0., dust=0.)
        _, surf = LL.read_volume(LL.volume_light(near, lamp, work=240), near, near.shape)
        self.assertGreater(surf[30:70, 114:126].mean(), .05)

    def test_the_field_is_the_same_picture_at_two_sizes(self):
        near = room()
        big = np.kron(near, np.ones((3, 3), np.float32))
        lamp = LL.Lamp3D('point', .2, .2, .3, 30., 0., cone=80.)
        a, _ = LL.read_volume(LL.volume_light(near, lamp), near, near.shape)
        b, _ = LL.read_volume(LL.volume_light(big, lamp), big, near.shape)
        self.assertLess(float(np.abs(a - b).mean()), .2 * float(a.mean()) + 1e-6)     # jittered steps: noise, no shift

    def test_render_covers_lamps_and_keeps_the_frame_format(self):
        rng = np.random.default_rng(2)
        im = (rng.uniform(.05, .4, (160, 240, 3)) * 65535).astype(np.uint16)
        edit = R.set_light(R.new_edit('stage'), 0, x=.3, y=.0, direction=80.)
        out = LL.render_rays3d(im, edit.parsed(), room(), 'preview')
        self.assertEqual((out.shape, out.dtype), (im.shape, np.uint16))
        self.assertGreater(float(out.mean()), float(im.mean()))
        off = LL.render_rays3d(im, R.set_scene(edit, opacity=0.).parsed(), room(), 'preview')
        self.assertLessEqual(int(np.abs(off.astype(np.int32) - im).max()), 1)


class SourcesTest(unittest.TestCase):
    def test_finds_the_lamp_and_nothing_in_a_flat_frame(self):
        found = LL.suggest_sources(lamp_frame())
        self.assertTrue(found)
        self.assertAlmostEqual(found[0]['x'], .35, delta=.02)
        self.assertAlmostEqual(found[0]['y'], .40, delta=.02)
        self.assertEqual(found[0]['kind'], 'point')
        self.assertEqual(LL.suggest_sources(np.full((60, 90, 3), 30000, np.uint16)), [])


if __name__ == '__main__':
    unittest.main()
