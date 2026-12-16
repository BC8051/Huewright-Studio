import unittest

import numpy as np

from research.lens_blur.charts import charts, oracle
from research.lens_blur.engine import render


class ContinuousTests(unittest.TestCase):
    def test_continuous_coordinate_on_slope(self):
        s = list(charts(192, 64))[1]
        rgb, z, _, _ = s.observed()
        goal = oracle(s)[0]
        old = render(rgb, z, (s.focus, s.focus), amount=1)
        new = render(rgb, z, (s.focus, s.focus), amount=1, continuous=True)
        self.assertLess(abs(new-goal).mean(), abs(old-goal).mean())
        tiled = render(rgb, z, (s.focus, s.focus), amount=1, continuous=True, tile=60)
        np.testing.assert_array_equal(tiled, new)

    def test_untouched_occlusions(self):
        for s in list(charts(128, 48))[2:8]:
            rgb, z, a, _ = s.observed()
            kw = dict(amount=1., samples=32, alpha=a if np.any((a>0)&(a<1)) else None)
            out = render(rgb, z, (s.focus, s.focus), **kw)
            new = render(rgb, z, (s.focus, s.focus), continuous=True, **kw)
            np.testing.assert_array_equal(out, new)

    def test_boost_is_local_linear_and_optional(self):
        rgb = np.zeros((52, 185, 3), 'f')
        rgb[:, :24] = 1
        rgb[25, 95] = [1, .5, .25]
        z = np.zeros(rgb.shape[:2], 'f')
        orig = rgb.copy()
        old = render(rgb, z, (1, 1), amount=1.)
        new = render(rgb, z, (1, 1), amount=1., boost=.5)
        np.testing.assert_allclose(old[:, :40], new[:, :40])
        energy = new[:, 60:].sum((0, 1))
        np.testing.assert_allclose(energy, [5., 2.5, 1.25], atol=.00005)
        np.testing.assert_array_equal(orig, rgb)
        with self.assertRaises(ValueError):
            render(rgb, z, (1, 1), amount=1., boost=1.2)
