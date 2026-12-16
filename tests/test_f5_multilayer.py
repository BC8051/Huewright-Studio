"""F5 multi-layer compositor invariants. Pure NumPy/OpenCV, no weights."""
import unittest

import numpy as np

from tone_relay.lens_blur import LensBlur
from tone_relay.lens_multilayer import decompose, peel, push_pull, render_layers, scatter, split_instances

S = LensBlur(enabled=True, amount=1., renderer=2, boost=0.)


class MultiLayerTest(unittest.TestCase):
    def test_push_pull_keeps_observed_and_fills_hole(self):
        v = np.random.default_rng(1).random((40, 50, 3)).astype('f')
        w = np.ones((40, 50), 'f')
        w[10:30, 10:30] = 0
        out = push_pull(v, w)
        np.testing.assert_array_equal(out[w > 0], v[w > 0])
        self.assertTrue(np.isfinite(out).all())

    def test_scatter_conserves_energy_of_a_point(self):
        p = np.zeros((64, 64, 3), 'f')
        a = np.zeros((64, 64), 'f')
        p[32, 32] = 5.
        a[32, 32] = 1.
        r = np.full((64, 64), 6., 'f')
        rgb, cov = scatter(p, a, r, S, (64, 64), (0, 0))
        self.assertAlmostEqual(float(rgb[..., 0].sum()), 5., delta=.05)
        self.assertAlmostEqual(float(cov.sum()), 1., delta=.02)

    def test_focused_opaque_front_is_untouched(self):
        rng = np.random.default_rng(2)
        rgb = rng.random((48, 48, 3)).astype('f')
        a = np.zeros((48, 48), 'f')
        a[12:36, 12:36] = 1
        out = render_layers(rgb, [np.ones_like(a), a], [np.full_like(a, -5), np.zeros_like(a)], S)
        np.testing.assert_allclose(out[14:34, 14:34], rgb[14:34, 14:34], atol=1e-5)

    def test_peel_reconstructs_observation(self):
        rng = np.random.default_rng(3)
        f = np.full((32, 32, 3), [.9, .8, .7], 'f')
        b = rng.random((32, 32, 3)).astype('f') * .4
        a = np.zeros((32, 32), 'f')
        a[:, 14:18] = .3
        a[:, 16] = 1.
        i = a[..., None] * f + (1 - a[..., None]) * b
        premul, rest = peel(i, a)
        recon = premul + (1 - a[..., None]) * rest
        np.testing.assert_allclose(recon, i, atol=.03)
        cols = decompose(i, [np.ones_like(a), a])
        self.assertEqual(len(cols), 2)

    def test_bystander_component_keeps_its_own_depth(self):
        a = np.zeros((60, 80), 'f')
        a[10:50, 10:30] = 1      # subject
        a[15:45, 50:70] = 1      # bystander, disconnected
        z = np.full_like(a, .9)
        z[:, 40:] = .3
        s, o, od = split_instances(a, z, .9)
        self.assertEqual(float(s[20, 20]), 1.)
        self.assertEqual(float(o[20, 60]), 1.)
        self.assertEqual(float(s[20, 60]), 0.)
        self.assertAlmostEqual(float(od[20, 60]), .3, places=5)


if __name__ == '__main__':
    unittest.main()
