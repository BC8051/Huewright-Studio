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
