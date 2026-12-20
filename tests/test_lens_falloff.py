import unittest
from pathlib import Path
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


class SubjectProtect(unittest.TestCase):
    def test_bled_edge_depth_stays_sharp_only_with_select_2(self):
        rgb, depth, subject = scene()
        depth = depth.copy()
        ring = (subject > .5) & ~(np.pad(subject[2:-2, 2:-2] > .5, 2))     # subject edge pixels
        ring |= (subject > .5) & (np.arange(96)[None, :] < 40)               # plus a strip of the subject
        depth[ring] = .3                                                     # depth bled to the background
        a = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject'), subject=subject)
        b = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject', subject_select=2),
                        subject=subject)
        inside = ring & (np.arange(96)[:, None] > 30) & (np.arange(96)[:, None] < 66)
        err = lambda out: float(np.abs(out[inside].astype(int) - rgb[inside].astype(int)).mean())  # noqa: E731
        self.assertGreater(err(a), 1000)
        self.assertLess(err(b), err(a) / 3)

    def test_select_2_without_subject_is_plain(self):
        rgb, depth, _ = scene()
        a = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject'))
        b = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject', subject_select=2))
        np.testing.assert_array_equal(a, b)


class NewEditDefault(unittest.TestCase):
    class Manager:
        def __init__(self, ready=True, fits=True):
            self.ready, self.fits = ready, fits

        def active(self, family):
            from tone_relay.model_store import DEPTH_FP32, SUBJECT
            return {'depth': DEPTH_FP32, 'subject': SUBJECT}.get(family)

        def location(self, model):
            return Path('/models') if self.ready else None

        def model_fits(self, model):
            return self.fits

    def test_first_activation_uses_select_2_when_birefnet_ready(self):
        from tone_relay.lens_analysis import pin_models
        s = pin_models(LensBlur(enabled=True), self.Manager(), previous=LensBlur())
        self.assertEqual(s.subject_select, 2)
        self.assertTrue(s.subject_model)

    def test_first_activation_turns_grain_on_existing_edits_keep_theirs(self):
        from tone_relay.lens_analysis import pin_models
        self.assertEqual(pin_models(LensBlur(enabled=True), self.Manager(), previous=LensBlur()).grain, 2)
        self.assertEqual(pin_models(LensBlur(enabled=True), self.Manager(ready=False), previous=LensBlur()).grain, 2)
        old = decode_lens({'enabled': True, 'subject_model': 'u2netp-x', 'depth_model': 'd'})
        self.assertEqual(pin_models(old, self.Manager(), previous=old).grain, 1)
        on = pin_models(LensBlur(enabled=True), self.Manager(), previous=LensBlur())
        off = replace(on, grain=1)
        self.assertEqual(pin_models(off, self.Manager(), previous=on).grain, 1)

    def test_no_models_installed_user_can_still_turn_options_off(self):
        from tone_relay.lens_analysis import pin_models

        class Empty(self.Manager):
            def active(self, family):
                return None
        on = pin_models(LensBlur(enabled=True), Empty(ready=False), previous=LensBlur())
        self.assertEqual((on.grain, on.subject_model), (2, ''))
        off = pin_models(replace(on, grain=1), Empty(ready=False), previous=on)
        self.assertEqual(off.grain, 1)

    def test_sync_without_previous_keeps_source_values(self):
        from tone_relay.lens_analysis import pin_models
        copied = LensBlur(enabled=True)
        self.assertEqual(pin_models(copied, self.Manager()).grain, 1)
        self.assertEqual(pin_models(copied, self.Manager()).subject_select, 1)

    def test_first_activation_without_birefnet_keeps_2_4_1(self):
        from tone_relay.lens_analysis import pin_models
        self.assertEqual(pin_models(LensBlur(enabled=True), self.Manager(ready=False), previous=LensBlur()).subject_select, 1)
        self.assertEqual(pin_models(LensBlur(enabled=True), self.Manager(fits=False), previous=LensBlur()).subject_select, 1)

    def test_existing_edits_and_user_choice_are_kept(self):
        from tone_relay.lens_analysis import pin_models
        old = decode_lens({'enabled': True, 'subject_model': 'u2netp-x', 'depth_model': 'd'})
        self.assertEqual(pin_models(old, self.Manager(), previous=old).subject_select, 1)
        chosen = pin_models(LensBlur(enabled=True), self.Manager(), previous=LensBlur())
        unchecked = replace(chosen, subject_select=1)
        self.assertEqual(pin_models(unchecked, self.Manager(), previous=chosen).subject_select, 1)


class Candidate3(unittest.TestCase):
    def figure(self):
        prob = np.zeros((200, 200), np.float32)
        yy, xx = np.mgrid[:200, :200]
        prob[(yy - 130) ** 2 / 50 ** 2 + (xx - 100) ** 2 / 30 ** 2 < 1] = 1.   # body
        prob[(yy - 70) ** 2 + (xx - 100) ** 2 < 18 ** 2] = 1.                   # head
        return prob

    def test_decode_3(self):
        self.assertEqual(decode_lens({'subject_select': 3}).subject_select, 3)

    def test_long_cable_pruned_short_strand_kept(self):
        from tone_relay.lens_blur import prune_thin
        prob = self.figure()
        prob[0:53, 99:101] = 1.        # cable from the head to the top edge
        prob[60:66, 118:124] = 1.      # short strand touching the head
        out = prune_thin(prob)
        self.assertEqual(float(out[0:30, 99:101].max()), 0.)
        np.testing.assert_array_equal(out[60:66, 118:124], prob[60:66, 118:124])
        np.testing.assert_array_equal(out[100:160, 80:120], prob[100:160, 80:120])

    def test_interval_ignores_cable_with_3(self):
        from tone_relay.lens_blur import prune_thin, subject_focus_v2
        prob = self.figure()
        depth = np.full((200, 200), .2, np.float32)
        depth[prob > .5] = .8
        prob[0:53, 99:101] = 1.
        depth[0:53, 99:101] = np.linspace(.05, .8, 53)[:, None]
        two = subject_focus_v2(depth, LensBlur(enabled=True, mode='subject', auto_focus=2, subject_select=2), prob)[0]
        three = subject_focus_v2(depth, LensBlur(enabled=True, mode='subject', auto_focus=2, subject_select=3),
                                 prune_thin(prob))[0]
        self.assertLess(two[0], .7)
        self.assertGreater(three[0], .7)


class Candidate4(unittest.TestCase):
    def test_decode_4(self):
        self.assertEqual(decode_lens({'subject_select': 4}).subject_select, 4)

    def test_interval_ignores_cable_but_mask_is_kept(self):
        from tone_relay.lens_blur import subject_focus_v2
        prob = Candidate3.figure(self)
        depth = np.full((200, 200), .2, np.float32)
        depth[prob > .5] = .8
        prob[0:53, 99:101] = 1.
        depth[0:53, 99:101] = np.linspace(.05, .8, 53)[:, None]
        before = prob.copy()
        four = subject_focus_v2(depth, LensBlur(enabled=True, mode='subject', auto_focus=2, subject_select=4), prob)[0]
        self.assertGreater(four[0], .7)
        np.testing.assert_array_equal(prob, before)

    def test_render_protects_like_2(self):
        rgb, depth, subject = scene()
        a = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject', subject_select=2), subject=subject)
        b = render_lens(rgb, depth, LensBlur(enabled=True, amount=.6, mode='subject', subject_select=4), subject=subject)
        np.testing.assert_array_equal(a, b)


class GrainMatch(unittest.TestCase):
    def noisy(self, sigma, size=384):
        rng = np.random.default_rng(3)
        ramp = np.linspace(.25, .75, size, dtype=np.float32)[None, :].repeat(size, 0)
        img = np.clip(ramp[..., None] + rng.normal(0, sigma, (size, size, 1)), 0, 1).repeat(3, 2)
        return np.rint(img * 65535).astype(np.uint16)

    def test_estimate_within_20_percent(self):          # N3
        from tone_relay.lens_blur import grain_curve
        for sigma in (1 / 255, 3 / 255, 6 / 255):
            centres, est = grain_curve(self.noisy(sigma))
            mid = est[(centres > .3) & (centres < .7)]
            self.assertTrue(np.all(np.abs(mid / sigma - 1) < .2), (sigma, mid))

    def test_added_grain_matches_estimate(self):         # N3
        from tone_relay.lens_blur import _grain_gain, _grain_level, add_grain, grain_curve
        curve = grain_curve(self.noisy(3 / 255))
        flat = np.full((256, 256, 3), 32768, np.uint16)
        out = add_grain(flat, np.full((256, 256), 5., np.float32), curve, 7)
        y = out.astype(np.float32).mean(2) / 65535
        measured = float(np.median(_grain_level(y))) / _grain_gain()
        expected = float(np.interp(.5, *curve))
        self.assertLess(abs(measured / expected - 1), .2)
        np.testing.assert_array_equal(out, add_grain(flat, np.full((256, 256), 5., np.float32), curve, 7))

    def test_sharp_pixels_untouched(self):               # N2
        _, depth, subject = scene(384)
        rgb = self.noisy(4 / 255, 384)
        base = LensBlur(enabled=True, amount=.6, mode='subject', subject_select=2)
        a = render_lens(rgb, depth, base, subject=subject)
        b = render_lens(rgb, depth, replace(base, grain=2), subject=subject)
        import cv2
        core = cv2.erode((subject > .5).astype(np.uint8), np.ones((25, 25), np.uint8)) > 0   # protected: zero CoC
        self.assertTrue(core.any())
        np.testing.assert_array_equal(a[core], b[core])
        np.testing.assert_array_equal(b[core], rgb[core])
        self.assertFalse(np.array_equal(a, b))

    def test_decode(self):
        self.assertEqual(decode_lens({'grain': 2}).grain, 2)
        self.assertEqual(decode_lens({'grain': 9}).grain, 1)
