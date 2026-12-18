"""Verify diffusion presets, radius controls, and exact scoped identity."""
import unittest

import numpy as np

from tone_relay.optical_diffusion import DIFFUSION_MODES, apply_diffusion, diffusion_field


class OpticalDiffusionTests(unittest.TestCase):
    def test_three_modes_have_distinct_midtone_response(self):
        rgb = np.full((72, 96, 3), .25, dtype=np.float32)
        orton, mist, glimmer = (
            apply_diffusion(rgb, diffusion_field(rgb, mode, .35), mode, 1.)
            for mode in DIFFUSION_MODES
        )
        self.assertLess(orton[36, 48, 0], .24)
        np.testing.assert_array_equal(mist, rgb)
        self.assertGreater(glimmer[36, 48, 0], .26)

    def test_mist_radius_extends_halo_and_keeps_white_point(self):
        rgb = np.zeros((144, 144, 3), dtype=np.float32)
        rgb[66:79, 66:79] = 1.
        small = diffusion_field(rgb, 'black_mist', 0.)
        wide = diffusion_field(rgb, 'black_mist', 1.)
        self.assertGreater(wide[72, 92, 0], small[72, 92, 0] + 1.e-4)
        result = apply_diffusion(rgb, wide, 'black_mist', 1.)
        np.testing.assert_array_equal(result[72, 72], rgb[72, 72])
        self.assertGreater(result[72, 92, 0], 0.)

    def test_amount_and_matte_control_pixels_without_mutating_input(self):
        seed = np.random.default_rng(4).uniform(0., 1., (25, 38, 3)).astype(np.float32)
        source = seed.copy()
        field = diffusion_field(source, 'glimmer', .35)
        self.assertIs(apply_diffusion(source, field, 'glimmer', 0.), source)
        matte = np.zeros(source.shape[:2], dtype=np.float32)
        matte[:, :19] = 1.
        result = apply_diffusion(source, field, 'glimmer', .6, mask=matte)
        np.testing.assert_array_equal(result[:, 19:], seed[:, 19:])
        np.testing.assert_array_equal(source, seed)
        self.assertGreater(float(np.abs(result[:, :19] - seed[:, :19]).mean()), .01)
        self.assertEqual(result.dtype, np.float32)
        self.assertTrue(np.isfinite(result).all())


if __name__ == '__main__':
    unittest.main()
