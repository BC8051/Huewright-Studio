"""F6 hybrid renderer and arena kernels. No model weights needed."""
from dataclasses import replace
import shutil
import unittest

import cv2
import numpy as np

from tone_relay.lens_blur import LensBlur, focus_range, render_lens
from tone_relay.lens_multilayer import render_hybrid


def scene():
    rng = np.random.default_rng(7)
    im = (rng.random((96, 128, 3)) * 65535).astype(np.uint16)
    y = np.linspace(0, 1, 96, dtype='f')[:, None].repeat(128, 1)
    subject = np.zeros((96, 128), 'f')
    subject[30:80, 50:80] = 1
    depth = np.where(subject > 0, .9, .1 + .5 * y).astype('f')
    return im, depth, subject


class HybridTest(unittest.TestCase):
    def test_no_matte_edge_is_exactly_r2(self):
        im, depth, subject = scene()
        s = LensBlur(enabled=True, mode='manual', low=.85, high=.95, amount=.6, boost=0., renderer=2)
        out = render_hybrid(im, depth, np.zeros_like(subject), subject, s)
        lo, hi = focus_range(depth, s, subject)
        ref = render_lens(im, depth, replace(s, mode='manual', low=lo, high=hi), subject=subject)
        np.testing.assert_array_equal(out, ref)

    def test_matte_band_changes_only_near_the_edge(self):
        im, depth, subject = scene()
        alpha = cv2.GaussianBlur(subject, (5, 5), 1)
        s = LensBlur(enabled=True, mode='manual', low=.85, high=.95, amount=.6, boost=0., renderer=2)
        out = render_hybrid(im, depth, alpha, subject, s)
        base = render_hybrid(im, depth, np.zeros_like(alpha), subject, s)
        self.assertEqual(out.dtype, np.uint16)
        changed = (out != base).any(-1)
        self.assertTrue(changed.any())
        # Pixels far from the matte edge (top rows) keep the R2 result.
        self.assertFalse(changed[:4].any())


@unittest.skipIf(shutil.which('gcc') is None, 'gcc not available for the arena C kernels')
class KernelTest(unittest.TestCase):
    def test_bokehme_port_keeps_a_flat_field(self):
        from research.lens_blur.f6.renderers import bokehme_classical
        img = np.full((40, 50, 3), .3, np.float32)
        d = np.linspace(-6, 6, 50, dtype=np.float32)[None].repeat(40, 0)
        out, dil = bokehme_classical(img, d)
        np.testing.assert_allclose(out, .3, atol=1e-5)
        self.assertEqual(dil.shape, d.shape)

    def test_layered_single_opaque_in_focus_layer_is_identity(self):
        from research.lens_blur.f6.renderers import layered
        rgb = np.random.default_rng(3).random((30, 40, 3)).astype(np.float32)
        out = layered([(rgb, np.ones((30, 40), np.float32), np.zeros((30, 40), np.float32))], 10.)
        # The BokehMe-style soft disk leaks tanh(-4) of the 8 neighbours even
        # at zero CoC (~0.07% each): a known kernel property, bounded here.
        self.assertLess(float(abs(out - rgb).max()), .02)
        self.assertLess(float(abs(out - rgb).mean()), .004)


if __name__ == '__main__':
    unittest.main()
