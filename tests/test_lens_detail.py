import unittest

import numpy as np

from tone_relay.lens_detail import portrait_detail


class DetailTests(unittest.TestCase):
    def setUp(self):
        p = np.zeros((80, 112), 'f')
        p[16:72, 15:49] = 1.
        s = p.copy()
        s[28:31, 49:81] = 1
        s[41:45, 49:80] = 1
        s[51:62, 88:100] = 1
        z = .08+.65*s
        z[41:45, 49:80] = .08
        self.p, self.z, self.s = p, z, s
        self.rgb = np.repeat(s[..., None], 3, axis=2)

    def test_connected_and_ordered_only(self):
        z, a, seeds = portrait_detail(self.rgb, self.z, self.p, self.s)
        self.assertEqual(a[29, 68], 1.)
        self.assertTrue(seeds[29, 68])
        self.assertEqual(a[43, 61], 0.)
        self.assertFalse(seeds[:, 88:].any())
        np.testing.assert_array_equal(a[:, 88:], self.p[:, 88:])
        np.testing.assert_allclose(z, self.z, atol=1.e-6)

    def test_glass_and_mixed_edge(self):
        self.p[29, 54:63] = .24
        self.s[27, 55:71] = .52
        self.rgb[27, 55:71] = .39
        z, a, _ = portrait_detail(self.rgb, self.z, self.p, self.s)
        self.assertAlmostEqual(float(a[27, 66]), .39, places=4)
        self.assertAlmostEqual(float(z[27, 66]), .73, places=4)
        np.testing.assert_array_equal(a[29, 54:63], self.p[29, 54:63])

    def test_ambiguous_and_bad_evidence(self):
        _, a, _ = portrait_detail(self.rgb, self.z, self.p, self.s*0)
        np.testing.assert_array_equal(a, self.p)
        for invalid in (self.s+np.nan, self.s*2, self.s[:-1]):
            with self.assertRaises(ValueError):
                portrait_detail(self.rgb, self.z, self.p, invalid)

    def test_supported_tip_and_separate_component(self):
        # A projecting tip extends beyond a model's depth edge. The
        # foreground is measured three pixels away on this analysis grid.
        self.z[28:31, 77:] = .08
        self.s[28:31, 80:] = 0
        self.s[33:35, 77:81] = 1
        self.rgb[33:35, 77:81] = 1
        z, a, seeds = portrait_detail(self.rgb, self.z, self.p, self.s)
        self.assertFalse(seeds[29, 79])
        self.assertAlmostEqual(float(z[29, 79]), .73, places=5)
        self.assertAlmostEqual(float(a[29, 79]), 1., places=5)
        self.assertFalse(a[33:35, 77:81].any())
        # Reject a background-colored tip even if a component continues.
        self.rgb[29, 79] = 0
        self.assertEqual(portrait_detail(self.rgb, self.z, self.p, self.s)[1][29, 79], 0)

    def test_color_line_shadow_and_texture(self):
        self.rgb *= .55
        self.s[27, 60:70] = .85
        self.rgb[27, 60:70] = .77
        self.rgb[27, 62] = [.77, .1, .9]
        _, a, _ = portrait_detail(self.rgb, self.z, self.p, self.s)
        self.assertEqual(a[27, 66], 1.)
        self.assertEqual(a[27, 62], 0.)

    def test_solid_detail_does_not_replace_depth_edges_or_clear_panes(self):
        from tone_relay.depth_refinement import edge_refiner
        p = self.p.copy()
        p[31:34, 41:44] = .36
        z = .08+.65*self.p
        box = (0, 0, *p.shape)
        def split(z, mask):
            return edge_refiner(self.p, mask, protect_interior=True)(
                self.rgb, z, p.shape, box)[1]
        a, f, b = split(z, p)
        self.assertAlmostEqual(float(f[32, 42]), float(b[32, 42]), places=5)
        self.assertEqual(a[32, 42], 1.)
        z[32:, 42:] = .15
        self.assertLess(split(z, p)[0][32, 42], .6)
        # Mixed region without a nearby opaque witness must stay mixed.
        p[23:39, 32:47] = .36
        self.assertLess(split(.08+.65*self.p, p)[0][32, 42], .6)
