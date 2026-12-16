"""F5 depth evidence. Analytic dev scenes only; no model weights needed."""
import unittest

import numpy as np

from research.lens_blur.f5.devscenes import scenes
from tone_relay.color import linear_to_srgb, to_u16
from tone_relay.lens_confidence import assess, automatic_depth, fused_depth

SCENES = {s.name: s for s in scenes()}


def observed(name):
    rgb, z, a, _ = SCENES[name].observed()
    return to_u16(linear_to_srgb(np.clip(rgb, 0, 1))), z, a


class EvidenceTest(unittest.TestCase):
    def test_stationary_texture_is_never_confirmed(self):
        for name in ('dev-ortho-noise', 'dev-ortho-tiles'):
            im, z, _ = observed(name)
            for depth in (z, 1 - z):       # either slope sign is equally plausible
                ev = assess(im, depth)
                self.assertEqual(ev.mode, 'stationary', name)
                self.assertTrue(ev.low_confidence)
                self.assertIsNone(ev.suggestion())
                np.testing.assert_array_equal(fused_depth(depth, ev), depth)

    def test_perspective_plane_agrees_with_texture(self):
        for name in ('dev-bricks-floor', 'dev-tilted-tiles', 'dev-wall-right'):
            im, z, _ = observed(name)
            ev = assess(im, z)
            self.assertEqual(ev.mode, 'plane', name)
            self.assertLess(ev.angle_deg, 30)

    def test_reversed_plane_is_a_conflict_and_not_flipped(self):
        im, z, _ = observed('dev-bricks-floor')
        ev = assess(im, 1 - z)
        self.assertEqual(ev.mode, 'conflict')
        out = fused_depth(1 - z, ev)
        np.testing.assert_array_equal(out, 1 - z)   # suggestion only, no silent flip
        x0, y0, x1, y1 = ev.suggestion()
        self.assertGreater(y1, y0)                    # suggests far at top, near at bottom

    def test_local_plane_keeps_subject_order(self):
        im, z, a = observed('dev-floor-person')
        # Compress the floor like percentile-normalized model output.
        model = np.where(a > .5, z, .1 + .6 * z).astype('f')
        out, ev = automatic_depth(im, model, a)
        self.assertEqual(ev.mode, 'plane')
        self.assertTrue(ev.local)
        floor = a == 0
        self.assertLess(abs(out - z)[floor].mean(), abs(model - z)[floor].mean())
        body = a > .5
        # Subject keeps its ordering relative to the near floor it stands on.
        self.assertGreater(out[body].mean(), np.percentile(out[floor], 50))
        self.assertTrue(np.isfinite(out).all() and out.min() >= 0 and out.max() <= 1)


if __name__ == '__main__':
    unittest.main()
