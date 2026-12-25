"""2.8.1 (2026-12-25): colours on the surface of the display's range went through the colour cube changed.

Every edit is rendered through a cube whose points go to OKLab and back (`color.lab_to_rgb`). A colour with a
channel at 0 or 1 comes back a few millionths outside the range in 32-bit arithmetic; the margin for "outside"
was one millionth, so such a colour was treated as out of range and its chroma searched for in nine halvings,
which ends 0.2 % short. The channel that was 0 came out at up to 4/255: 38 of the 35 937 points of a cube were off
by more than 1/1000, and a colour match with the photo itself as reference changed a photo of parrots by up to
3/255. Found while checking that an identical reference changes nothing.
"""
import unittest

import numpy as np

from tone_relay.color import Color, build_cube, fit_match, lab_to_rgb, rgb_to_lab


class Gamut(unittest.TestCase):
    def test_colours_on_the_surface_of_the_range_come_back_as_they_went(self):
        axis = np.linspace(0, 1, 33, dtype=np.float32)
        lattice = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1).reshape(-1, 3)
        self.assertLess(float(np.abs(lab_to_rgb(rgb_to_lab(lattice)) - lattice).max()), 2e-3)   # 2.8.0: .0171

    def test_an_edit_that_changes_nothing_leaves_saturated_colours_alone(self):
        rng = np.random.default_rng(25)
        source = rng.integers(0, 65535, (120, 160, 3)).astype(np.uint16)
        cube = build_cube(fit_match(source, source, 'scene'), 1., 1., 0.)
        axis = np.linspace(0, 1, len(cube), dtype=np.float32)
        lattice = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
        self.assertLess(float(np.abs(cube - lattice).max()), 2e-3)

    def test_colours_out_of_range_are_still_brought_in_by_their_chroma(self):
        lab = np.array([[.6, .5, 0.], [.3, -.4, .2], [.9, 0., -.4]], np.float32)
        rgb = lab_to_rgb(lab)
        self.assertTrue(((rgb >= 0) & (rgb <= 1)).all())
        back = rgb_to_lab(rgb)
        np.testing.assert_allclose(back[:, 0], lab[:, 0], atol=.01)                     # lightness kept
        hue = lambda value: np.degrees(np.arctan2(value[:, 2], value[:, 1]))
        np.testing.assert_allclose(hue(back), hue(lab), atol=2.)                        # hue kept

    def test_an_ordinary_adjustment_leaves_the_cube_in_range(self):
        cube = build_cube(None, fine=Color(saturation=.6, contrast=.4))
        self.assertTrue(np.isfinite(cube).all())
        self.assertGreaterEqual(float(cube.min()), 0.)
        self.assertLessEqual(float(cube.max()), 1.)


if __name__ == '__main__':
    unittest.main()
