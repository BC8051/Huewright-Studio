"""Verify relight compatibility, scoped changes and depth-occluded scattering."""
from dataclasses import asdict, replace
from types import SimpleNamespace
import unittest

import numpy as np

from tone_relay.relight import (LightShafts, StudioLight, STUDIO_LIGHT_KINDS, MAX_STUDIO_LIGHTS,
                                apply_light, apply_studio_light, decode_studio_lighting, light_field,
                                studio_active, studio_fields, studio_needs_subject)


def rig(*lights, shafts=LightShafts()):
    return SimpleNamespace(studio_lights=lights, light_shafts=shafts)


class StudioLightingTests(unittest.TestCase):
    def test_v21_point_light_sample_values(self):
        depth = np.linspace(0., 1., 120, dtype=np.float32).reshape(10, 12)
        old = SimpleNamespace(relight=.55, relight_x=.44, relight_y=.18, relight_radius=.50,
                              relight_distance=.31, relight_warmth=-.22, relight_shadows=.15)
        rgb = np.full((10, 12, 3), .30, np.float32)
        result = apply_light(rgb, light_field(depth, old), old)
        expected = [[.44648352, .45725152, .46827920], [.48550835, .49944758, .51378703],
                    [.53966220, .55830030, .57758220], [.40839700, .41625956, .42427350],
                    [.40030804, .40757920, .41498240]]
        np.testing.assert_allclose(result[[0, 1, 4, 6, 9], [0, 8, 7, 11, 5]], expected, atol=1.e-6)

    def test_inactive_settings_and_unlit_pixels_are_identity(self):
        source = np.random.default_rng(22).uniform(0, 1, (37, 50, 3)).astype(np.float32)
        settings = rig(StudioLight(strength=0.), shafts=LightShafts(amount=1., density=0.))
        self.assertFalse(studio_active(settings))
        fields = studio_fields(np.full(source.shape[:2], .5), settings)
        np.testing.assert_array_equal(apply_studio_light(source, fields, settings.light_shafts), source)

    def test_state_encoding_defaults_clamps_and_limits(self):
        light = StudioLight(kind='spot', strength=.77, x=.7, tilt=15., temperature=4200,
                            color=(.71, .86, .54), scope='subject')
        shafts = LightShafts(amount=.41, spread=.33, azimuth=75., scope='background')
        self.assertEqual(decode_studio_lighting({}), ((), LightShafts()))
        saved = {'studio_lights': [asdict(light)], 'light_shafts': asdict(shafts)}
        self.assertEqual(decode_studio_lighting(saved), ((light,), shafts))
        malformed = {
            'studio_lights': [{'kind': 'point', 'x': -10, 'cone': 400, 'temperature': 10**400,
                               'strength': float('nan'), 'color': [0, 2, 'bad'], 'scope': []}]
                             * (MAX_STUDIO_LIGHTS + 1),
            'light_shafts': {'density': None, 'scope': 'subject', 'azimuth': float('inf')},
        }
        lights, shafts = decode_studio_lighting(malformed)
        self.assertEqual(len(lights), MAX_STUDIO_LIGHTS)
        self.assertEqual(lights[0], StudioLight(x=0., cone=85., temperature=10000, color=(0., 1., 1.)))
        self.assertEqual(shafts, LightShafts())

    def test_point_positions_and_multiple_emitters_add_light(self):
        depth = np.zeros((64, 100), np.float32)
        left = StudioLight(x=.20, y=.5)
        right = replace(left, x=.80)
        a = studio_fields(depth, rig(left))[0]
        b = studio_fields(depth, rig(right))[0]
        together = studio_fields(depth, rig(left, right))[0]
        self.assertGreater(a[32, 20], a[32, 80])
        self.assertGreater(b[32, 80], b[32, 20])
        np.testing.assert_allclose(together, a + b - 1., atol=4.e-7)

    def test_spot_cone_and_surface_direction_change_falloff(self):
        plane = np.zeros((100, 100), np.float32)
        spot = StudioLight(kind='spot', x=.5, y=.5, cone=15.)
        narrow = studio_fields(plane, rig(spot))[0]
        broad = studio_fields(plane, rig(replace(spot, cone=55.)))[0]
        self.assertAlmostEqual(float(narrow[50, 50]), float(broad[50, 50]), places=5)
        self.assertGreater(broad[50, 15], narrow[50, 15] + .15)
        gradient = np.broadcast_to(np.linspace(0., 1., 100, dtype=np.float32), plane.shape).copy()
        directed = StudioLight(kind='directional', azimuth=0., tilt=60.)
        from_right = studio_fields(gradient, rig(directed))[0]
        from_left = studio_fields(gradient, rig(replace(directed, azimuth=180.)))[0]
        self.assertGreater(from_left[50, 50], from_right[50, 50] + .5)

    def test_area_emitters_and_extreme_settings_are_finite(self):
        depth = np.linspace(0., 1., 79, dtype=np.float32).reshape(1, -1)
        rgb = np.full((1, 79, 3), .97, np.float32)
        maxima = []
        for kind in STUDIO_LIGHT_KINDS:
            lights = rig(StudioLight(kind=kind, x=0., y=1., tilt=75., distance=0., strength=1.,
                                     softness=1., size=1., temperature=2000, color=(1., .6, .3)))
            maps = studio_fields(depth, lights)
            result = apply_studio_light(rgb, maps, lights.light_shafts)
            self.assertEqual(result.dtype, np.float32)
            self.assertTrue(np.isfinite(result).all())
            self.assertGreaterEqual(result.min(), 0.)
            self.assertLessEqual(result.max(), 1.)
            maxima.append(float(maps[0].max()))
        self.assertNotAlmostEqual(maxima[-2], maxima[-1], places=3)
        with self.assertRaisesRegex(ValueError, 'finite'):
            studio_fields(np.array([[np.nan]]), rig(StudioLight()))

    def test_subject_and_background_scope_protect_unselected_pixels(self):
        plane = np.zeros((30, 46), dtype=np.float32)
        matte = plane.copy()
        matte[:, :21] = 1.
        rgb = np.full((30, 46, 3), .63, dtype=np.float32)
        subject = rig(StudioLight(kind='directional', scope='subject'))
        background = rig(StudioLight(kind='directional', scope='background'))
        self.assertTrue(studio_needs_subject(subject))
        with self.assertRaisesRegex(ValueError, 'subject matte'):
            studio_fields(plane, subject)
        a = apply_studio_light(rgb, studio_fields(plane, subject, subject=matte), subject.light_shafts)
        b = apply_studio_light(rgb, studio_fields(plane, background, subject=matte), background.light_shafts)
        np.testing.assert_array_equal(a[:, 21:], rgb[:, 21:])
        np.testing.assert_array_equal(b[:, :21], rgb[:, :21])
        self.assertGreater(float(a[15, 10, 1]), .63)
        self.assertGreater(float(b[15, 30, 1]), .63)
        np.testing.assert_array_equal(rgb, np.full_like(rgb, .63))

    def test_foreground_blocks_projected_beam(self):
        plane = np.zeros((96, 96), np.float32)
        blocker = plane.copy()
        blocker[35:51, 42:54] = 1.
        settings = rig(shafts=LightShafts(amount=.8, x=.5, y=.12, spread=.95, density=.75, scope='all'))
        unobstructed = studio_fields(plane, settings)[3]
        self.assertGreater(unobstructed[62, 48], .18)
        for occluded in (studio_fields(blocker, settings)[3],
                         studio_fields(plane, settings, subject=blocker)[3]):
            self.assertLess(occluded[62, 48], unobstructed[62, 48] * .12)
            self.assertEqual(occluded[42, 48], 0.)
            self.assertGreater(occluded[62, 32], unobstructed[62, 32] * .92)
        default_scope = rig(shafts=LightShafts(amount=.8, x=.5, y=.12, spread=.95, density=.75,
                                              scope='background', engine='studio23'))
        self.assertTrue(studio_needs_subject(default_scope))
        guarded = studio_fields(plane, default_scope, subject=blocker)[3]
        self.assertEqual(guarded[42, 48], 0.)

    def test_temperature_shifts_midtone_tint_and_protects_white(self):
        plane = np.zeros((32, 32), np.float32)
        rgb = np.full((32, 32, 3), .25, dtype=np.float32)
        rgb[0] = 1.
        warm = rig(StudioLight(kind='directional', temperature=3000))
        cold = rig(StudioLight(kind='directional', temperature=9500))
        a = apply_studio_light(rgb, studio_fields(plane, warm), warm.light_shafts)
        b = apply_studio_light(rgb, studio_fields(plane, cold), cold.light_shafts)
        self.assertGreater(a[16, 16, 0], a[16, 16, 2] + .10)
        self.assertGreater(b[16, 16, 2], b[16, 16, 0] + .04)
        np.testing.assert_array_equal(a[0], rgb[0])
        np.testing.assert_array_equal(b[0], rgb[0])


if __name__ == '__main__':
    unittest.main()
