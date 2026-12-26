"""3.0: colours that an edit pushes out of the display's range are brought in as 2.8.0 brought them in.

2.8.1 widened the margin for "out of range" from a millionth to 1e-4 of linear light, so that a colour on the
surface of the range (a channel at 0 or 1) is no longer taken for one outside it (tests/test_gamut281.py). The same
number was also the margin a colour may stay outside once its chroma has been reduced: such a colour was left up to
a hundred times further out and then cut. For the channel that is cut that is a third of a level at black, but
the other channels of a dark colour stay several levels away from where they belong (up to 6.5 levels in 240
ordinary strong edits of six photos), and a curve or levels after it (they come after this step) multiply it: 26
levels with a steep toe, whole pictures with extreme curves (audit of 2026-12-26: 23 of 100 random edits of 2.8.0
rendered more than a level differently, up to 95 levels; all of it this one margin). Photos edited with 2.4.0 or
2.8.0 would have changed for nothing: the two margins are two numbers now.

The reference below is `lab_to_rgb` as 2.4.0 to 2.8.0 had it, in the same operations: what it gives for a colour
that is out of range is what the application gives.
"""
import unittest

import numpy as np

from tone_relay import color
from tone_relay.color import Color, build_cube, lab_to_linear, lab_to_rgb, linear_to_srgb, rgb_to_lab
from tone_relay.curves import Curves


def lab_to_rgb_280(lab):
    lab = np.array(lab, dtype=np.float32, copy=True)
    lab[..., 0] = np.clip(lab[..., 0], 0, 1)
    rgb = lab_to_linear(lab)
    outside = np.any((rgb < -1e-6) | (rgb > 1 + 1e-6), axis=-1)
    if outside.any():
        work = lab[outside]
        chroma = work[:, 1:].copy()
        lo = np.zeros(len(work), dtype=np.float32)
        hi = np.ones(len(work), dtype=np.float32)
        for _ in range(9):
            mid = (hi + lo) * 0.5
            work[:, 1:] = chroma * mid[:, None]
            sample = lab_to_linear(work)
            valid = np.all((sample >= -1e-6) & (sample <= 1 + 1e-6), axis=-1)
            lo = np.where(valid, mid, lo)
            hi = np.where(valid, hi, mid)
        work[:, 1:] = chroma * lo[:, None]
        rgb[outside] = lab_to_linear(work)
    return np.clip(linear_to_srgb(rgb), 0, 1)


def lattice(size=17):
    axis = np.linspace(0, 1, size, dtype=np.float32)
    return np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1).reshape(-1, 3)


def pushed_out():
    """Colours of a small synthetic picture after a strong edit: more chroma, lighter and darker."""
    lab = rgb_to_lab(lattice())
    return np.concatenate([lab * (1, scale, scale) + (shift, 0, 0)
                           for scale, shift in ((1.4, 0.), (2.2, .05), (3.5, -.1), (1.8, .2))]).astype(np.float32)


class OutOfRange(unittest.TestCase):
    def test_a_colour_out_of_range_comes_out_as_in_2_8_0(self):
        lab = pushed_out()
        linear = lab_to_linear(np.clip(lab, (0, -9, -9), (1, 9, 9)).astype(np.float32))
        excess = np.maximum(-linear, linear - 1).max(axis=-1)
        outside = excess > color.GAMUT_MARGIN
        self.assertGreater(int(outside.sum()), 5000)                    # (most of them are, by a wide margin)
        apart = np.abs(lab_to_rgb(lab)[outside] - lab_to_rgb_280(lab)[outside]).max(axis=-1)
        # (the same operations: equal here; a system whose arithmetic rounds one of 20 000 colours the other way at
        # a halving is allowed that colour)
        self.assertLess(float((apart > 2e-6).mean()), .001)             # before this: 16 % of them, by up to 32 levels

    def test_what_stays_different_is_the_surface_and_less_than_a_level(self):
        """Inside the margin a colour is cut to the range (2.8.1: not searched for, which ended 0.2 % short)."""
        lab = pushed_out()
        linear = lab_to_linear(np.clip(lab, (0, -9, -9), (1, 9, 9)).astype(np.float32))
        near = np.maximum(-linear, linear - 1).max(axis=-1) <= color.GAMUT_MARGIN
        cut = np.clip(linear_to_srgb(np.clip(linear[near], 0, 1)), 0, 1)
        self.assertLess(float(np.abs(lab_to_rgb(lab)[near] - cut).max()), 1e-6)
        self.assertLess(float(np.abs(cut - np.clip(linear_to_srgb(linear[near]), 0, 1)).max()), .5 / 255)

    def test_a_strong_edit_with_a_steep_curve_renders_as_in_2_8_0(self):
        """The cube of an edit that pushes colours out and has a steep curve after it: the 2.8.0 cube, but for the
        points on the surface of the range (those 2.8.0 moved by up to 4/255 before the curve)."""
        steep = ((0., 0.), (.08, .30), (.5, .5), (.92, .70), (1., 1.))          # slopes of 3.75 at both ends
        edit = Color(saturation=.9, exposure=.8, contrast=.4, curves=Curves(rgb=steep))
        now = build_cube(None, fine=edit)
        real = color.lab_to_rgb
        try:
            color.lab_to_rgb = lab_to_rgb_280
            then = build_cube(None, fine=edit)
        finally:
            color.lab_to_rgb = real
        difference = np.abs(now - then).max(axis=-1) * 255
        self.assertLess(float((difference > .5).mean()), .004)          # before this: 8 % of the points
        self.assertLess(float(np.percentile(difference, 99.9)), 1.)     # before this: 26 levels (95 at most)


if __name__ == '__main__':
    unittest.main()
