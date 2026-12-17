"""Studio 2.4 Lens Blur additions: near/far blur, focus transition, confidence hatch, catalog fields."""
from dataclasses import replace
import unittest

import numpy as np

from tone_relay.lens_blur import LensBlur, decode_lens, render_lens, shape_coc


def scene(h=96, w=144):
    rng = np.random.default_rng(3)
    img = (rng.random((h, w, 3)) * 65535).astype(np.uint16)
    depth = np.tile(np.linspace(0., 1., w, dtype=np.float32), (h, 1))   # left far, right near
    return img, depth


class Lens24Test(unittest.TestCase):
    def test_defaults_are_bit_identical_to_r1(self):
        img, depth = scene()
        base = LensBlur(enabled=True, amount=.6, mode='manual', low=.45, high=.55)
        coc = np.linspace(-.5, .5, 11, dtype=np.float32)
        self.assertIs(shape_coc(coc, base), coc)
        a = render_lens(img, depth, base)
        b = render_lens(img, depth, replace(base, foreground=1., background=1., transition=0.))
        self.assertTrue((a == b).all())

    def test_near_and_far_sides_are_independent(self):
        img, depth = scene()
        base = LensBlur(enabled=True, amount=.6, mode='manual', low=.45, high=.55)
        full = render_lens(img, depth, base)
        no_front = render_lens(img, depth, replace(base, foreground=0.))
        no_back = render_lens(img, depth, replace(base, background=0.))
        near, far = np.s_[:, -20:], np.s_[:, :20]
        self.assertTrue((no_front[near] == img[near]).all())       # near side left sharp
        self.assertFalse((no_front[far] == img[far]).all())       # far side still blurred
        self.assertTrue((no_back[far] == img[far]).all())
        self.assertFalse((full[near] == img[near]).all())

    def test_transition_softens_only_near_the_focus_range(self):
        coc = np.array([-.5, -.05, -.01, 0., .01, .05, .5], np.float32)
        out = shape_coc(coc, LensBlur(transition=1.))
        self.assertEqual(out[3], 0.)
        self.assertTrue(np.all(np.abs(out) <= np.abs(coc) + 1e-7))
        self.assertAlmostEqual(float(out[0]), -.5, places=6)       # far from focus: unchanged
        self.assertLess(abs(float(out[2])), .01)                  # close to focus: eased

    def test_catalog_fields(self):
        settings = LensBlur(enabled=True, foreground=.25, background=.8, transition=.4)
        from dataclasses import asdict
        back = decode_lens(asdict(settings))
        self.assertEqual((back.foreground, back.background, back.transition), (.25, .8, .4))
        old = decode_lens({'enabled': True, 'amount': .5})             # 2.3.3 record
        self.assertEqual((old.foreground, old.background, old.transition), (1., 1., 0.))

    def test_confidence_hatch_only_in_the_depth_view(self):
        img, depth = scene()
        base = LensBlur(enabled=True, amount=.6, mode='manual', low=.45, high=.55)
        confidence = np.ones_like(depth)
        confidence[:, :30] = 0.
        plain = render_lens(img, depth, base, visualize=True)
        hatched = render_lens(img, depth, base, visualize='confidence', confidence=confidence)
        self.assertFalse((plain[:, :30] == hatched[:, :30]).all())
        self.assertTrue((plain[:, 40:] == hatched[:, 40:]).all())


if __name__ == '__main__':
    unittest.main()
