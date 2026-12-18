import unittest
from dataclasses import replace

import numpy as np

from tone_relay import lens_blur
from tone_relay.lens_blur import LensBlur, decode_lens, focus_plane, render_lens


def scene(size=96):
    rng = np.random.default_rng(7)
    rgb = (rng.random((size, size, 3)) * 50000 + 4000).astype(np.uint16)
    yy, xx = np.mgrid[:size, :size]
    subject = (((yy - size / 2) ** 2 + (xx - size / 2) ** 2) < (size / 4) ** 2).astype(np.float32)
    depth = np.clip(.3 + .6 * yy / size, 0, 1).astype(np.float32)
    depth = np.where(subject > .5, .8, depth).astype(np.float32)
    return rgb, depth, subject


class Falloff(unittest.TestCase):
    def test_decode_default_and_v2(self):
        self.assertEqual(decode_lens({}).falloff, 1)
        self.assertEqual(decode_lens({'falloff': 2}).falloff, 2)
        self.assertEqual(decode_lens({'falloff': 9}).falloff, 1)

    def test_edit_state_round_trip(self):
        from tone_relay.edit_state import EditSettings as EditState, decode_state, encode_state
        state = EditState()
        state = replace(state, optics=replace(state.optics, lens=replace(state.optics.lens, falloff=2)))
        self.assertEqual(decode_state(encode_state(state)).optics.lens.falloff, 2)
        self.assertEqual(decode_state(encode_state(EditState())).optics.lens.falloff, 1)

    def test_focus_plane_uses_subject_core(self):
        _, depth, subject = scene()
        self.assertAlmostEqual(float(focus_plane(depth, subject)), .8, places=2)

    def test_falloff_1_unchanged_by_constants(self):
        rgb, depth, subject = scene()
        s = LensBlur(enabled=True, amount=.6, mode='subject')
        before = render_lens(rgb, depth, s, subject=subject)
        old = lens_blur.MATTE_PROTECT, lens_blur.SUBJECT_SOLID
        try:
            lens_blur.MATTE_PROTECT, lens_blur.SUBJECT_SOLID = (.4, .9), False
            after = render_lens(rgb, depth, s, subject=subject)
        finally:
            lens_blur.MATTE_PROTECT, lens_blur.SUBJECT_SOLID = old
        np.testing.assert_array_equal(before, after)

    def test_falloff_2_keeps_subject_sharp(self):
        rgb, depth, subject = scene()
        s = LensBlur(enabled=True, amount=.6, mode='subject', falloff=2)
        out = render_lens(rgb, depth, s, subject=subject)
        core = subject > .5
        inner = np.zeros_like(core)
        inner[36:60, 36:60] = True
        self.assertLess(float(np.abs(out[inner & core].astype(int) - rgb[inner & core].astype(int)).mean()), 300)
        self.assertGreater(float(np.abs(out[~core].astype(int) - rgb[~core].astype(int)).mean()), 1000)

    def test_falloff_2_ignored_without_subject(self):
        rgb, depth, _ = scene()
        a = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject'))
        b = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject', falloff=2))
        np.testing.assert_array_equal(a, b)


if __name__ == '__main__':
    unittest.main()


class SubjectSelect(unittest.TestCase):
    def test_decode(self):
        self.assertEqual(decode_lens({}).subject_select, 1)
        self.assertEqual(decode_lens({'subject_select': 2}).subject_select, 2)
        self.assertEqual(decode_lens({'subject_select': 7}).subject_select, 1)

    def test_drops_component_behind_main(self):
        from tone_relay.lens_blur import select_subject
        prob = np.zeros((100, 100), np.float32)
        depth = np.full((100, 100), .3, np.float32)
        prob[20:80, 40:70] = .95      # main subject, near
        depth[20:80, 40:70] = .8
        prob[10:30, 5:20] = .9        # someone far behind
        depth[10:30, 5:20] = .4
        prob[85:95, 45:60] = .9       # prop in front of the subject, separate component
        depth[85:95, 45:60] = .85
        out = select_subject(prob, depth)
        self.assertEqual(float(out[10:30, 5:20].max()), 0.)
        np.testing.assert_array_equal(out[20:80, 40:70], prob[20:80, 40:70])
        np.testing.assert_array_equal(out[85:95, 45:60], prob[85:95, 45:60])

    def test_single_component_unchanged(self):
        from tone_relay.lens_blur import select_subject
        prob = np.zeros((50, 50), np.float32)
        prob[10:40, 10:40] = 1.
        self.assertIs(select_subject(prob, np.ones((50, 50), np.float32)), prob)
