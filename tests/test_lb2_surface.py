import unittest

import numpy as np

from tone_relay.lens_surface import fit_surface, ramp
from research.lens_blur.perspective import planes


class SurfaceTests(unittest.TestCase):
    def test_recover_clipped_plane_both_directions(self):
        for s in planes(191, 111):
            truth = s.sheets[0].z
            for data in (truth, 1-truth):
                lo, hi = np.percentile(data, [4, 96])
                clipped = np.clip((data-lo)/(hi-lo), 0, 1).astype('f')
                d, fitted = fit_surface(clipped)
                self.assertTrue(fitted)
                self.assertLess(abs(np.diff(d, n=2, axis=0)).max(), .000002)
                self.assertGreater(np.corrcoef(data.ravel(), d.ravel())[0, 1], .9999)
                self.assertLess(abs(d-data).mean(), abs(data-clipped).mean())

    def test_never_flatten_weak_or_multilayer_evidence(self):
        line = ramp((100, 200), (0, .10, 0, .90))
        step = line.copy()
        step[60:78, 80:83] = .05
        for z in [line**2, step, line*.7, np.zeros((64, 64), 'f')]:
            out, used = fit_surface(z)
            self.assertFalse(used)
            np.testing.assert_array_equal(out, z)

    def test_manual_endpoints_in_pixel_space(self):
        z = ramp((101, 201), (.25, 0, .75, 1))
        self.assertEqual(float(z[0, 50]), 0.)
        self.assertEqual(float(z[-1, 150]), 1.)
        self.assertEqual(float(z[0, 150]), .5)
        self.assertEqual(float(z[100, 50]), .5)
        np.testing.assert_allclose(z, 1 - ramp(z.shape, (.75, 1, .25, 0)), atol=1e-7)

    def test_invalid_inputs(self):
        for coords in ((0, 0, 0, 0), (0, 1, 1, -1), (1, 1, np.nan, 1), (1,)):
            with self.assertRaises(ValueError):
                ramp((64, 64), coords)
        for z in [np.zeros((1, 2, 3)), np.array([[np.nan]]), np.array([[-1]])]:
            with self.assertRaises(ValueError):
                fit_surface(z)
