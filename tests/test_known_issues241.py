"""2.4.1 known-issue regressions (owner list, 2026-12-20): repeated colour match, cross-photo isolation.

Model-free and asset-free: procedural images only, so the hosted runners exercise every case.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np
from PIL import Image

from tone_relay.color import Color, apply_cube, build_cube, fit_match, rgb_to_lab
from tone_relay.portrait_v2 import studio as pv2


def scene(seed, shape=(300, 450), tint=(1., 1., 1.)):
    rng = np.random.default_rng(seed)
    h, w = shape
    img = np.zeros((h, w, 3), np.float32)
    img[:] = np.linspace(.08, .92, w, dtype=np.float32)[None, :, None]
    for _ in range(18):
        colour = rng.uniform(.1, .9, 3).tolist()
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(15, 90)),
                   colour, -1, cv2.LINE_AA)
    img = np.clip(img * np.asarray(tint, np.float32), 0, 1)
    return (np.clip(img + rng.normal(0, .01, img.shape), 0, 1) * 65535).astype(np.uint16)


def neutral_lightness(cube):
    n = len(cube)
    return rgb_to_lab(np.array([cube[i, i, i] for i in range(n)]).reshape(-1, 3))[:, 0]


class RepeatedColourMatch(unittest.TestCase):
    """Owner report: 'the first match is fine, the second one turns the photo into a negative'.

    Not reproduced on 2.4.0 (CPU and GPU LUT paths, 23 editor steps, see docs/studio/KNOWN-ISSUES-2.4.1.md).
    These cases pin the properties that would break if it came back: a refit always starts from the
    unmodified original, repeats are identical, and no fitted look reverses the neutral tone axis.
    """

    def test_repeated_fits_are_identical_and_never_invert(self):
        source = scene(1)
        references = [scene(2, tint=(1.1, .95, .8)), scene(3, tint=(.8, .95, 1.15)), scene(4, shape=(360, 360))]
        for reference in references:
            for mode in ('scene', 'distribution'):
                first = build_cube(fit_match(source, reference, mode), .65, .85, .4)
                second = build_cube(fit_match(source, reference, mode), .65, .85, .4)
                np.testing.assert_array_equal(first, second)
                lightness = neutral_lightness(first)
                self.assertTrue(np.all(np.diff(lightness) > -1e-4), (mode, np.diff(lightness).min()))
                out = apply_cube(source, first)
                luma = as_luma(source)
                self.assertGreater(np.corrcoef(luma.ravel(), as_luma(out).ravel())[0, 1], .95)

    def test_matching_the_matched_output_does_not_compound(self):
        """Refitting from a rendered (already matched) frame was the old suspect. A second fit from the original
        must equal the first; feeding the output back in would differ, which is why the editor never does it."""
        source, reference = scene(5), scene(6, tint=(1.15, 1., .8))
        cube = build_cube(fit_match(source, reference, 'distribution'), 1., 1., 0.)
        once = apply_cube(source, cube)
        again = apply_cube(source, build_cube(fit_match(source, reference, 'distribution'), 1., 1., 0.))
        np.testing.assert_array_equal(once, again)
        rendered = (np.clip(once, 0, 1) * 65535).astype(np.uint16)
        compounded = apply_cube(source, build_cube(fit_match(rendered, reference, 'distribution'), 1., 1., 0.))
        self.assertGreater(np.abs(compounded - once).mean(), 1e-4)


def as_luma(rgb):
    rgb = rgb.astype(np.float32)
    if rgb.max() > 1.5:
        rgb = rgb / 65535
    return rgb @ np.array([.2126, .7152, .0722], np.float32)


class PortraitV2LiveIsolation(unittest.TestCase):
    """2.4.0 found the live (drag) analysis by aspect ratio alone, so photo B from the same camera was warped with
    photo A's people until B's own settled analysis existed."""

    def setUp(self):
        pv2.clear()
        self.addCleanup(pv2.clear)

    def test_live_lookup_never_returns_another_photos_analysis(self):
        a = np.zeros((400, 600, 3), np.uint16)
        b = np.ones((400, 600, 3), np.uint16)
        marker = object()
        with pv2._LOCK:
            pv2._ANALYSES.insert(0, (a, marker))
        small_b = cv2.resize(b, (300, 200))
        small_a = cv2.resize(a, (300, 200))
        self.assertIsNone(pv2.cached_for(small_b, b))
        self.assertIsNone(pv2.cached_for(small_b, None))
        self.assertIs(pv2.cached_for(small_a, a), marker)
        self.assertIsNone(pv2.cached_for(cv2.resize(a, (200, 200)), a))     # a different crop shape

    def test_live_renderer_uses_the_origin_frame(self):
        from tone_relay.preview import PreviewRenderer
        from tone_relay.retouch import Retouch
        renderer = PreviewRenderer(live=True)
        source = scene(7)
        derived = source.copy()            # e.g. the live Kelvin preview
        renderer.render(derived, (None, .65, .85, .4, Color()), _optics(), Retouch(), (), None, origin=source)
        self.assertIs(renderer.origin, source)
        renderer.render(source, (None, .65, .85, .4, Color()), _optics(), Retouch(), (), None)
        self.assertIs(renderer.origin, source)


def _optics():
    from tone_relay.imaging import Optics
    return Optics()


class GuardPlanIdentity(unittest.TestCase):
    def test_plan_is_rebuilt_for_a_different_frame_object(self):
        from tone_relay import content_guard, preview
        from tone_relay.content_guard import ContentGuard
        from tone_relay.color import Match
        from tone_relay.retouch import Retouch
        calls = []
        real = content_guard.plan

        def counting(image, guard, base):
            calls.append(image)
            return real(image, guard, base)
        content_guard.plan = counting
        self.addCleanup(setattr, content_guard, 'plan', real)
        source, reference = scene(8), scene(9, tint=(1.1, 1., .85))
        match = fit_match(source, reference, 'distribution')
        guard = ContentGuard()
        renderer = preview.PreviewRenderer()
        color = (match, .65, .85, .4, Color(), guard)
        renderer.render(source, color, _optics(), Retouch(), (), None)
        renderer.render(source, color, _optics(), Retouch(), (), None)
        self.assertEqual(len(calls), 1)
        other = scene(10)
        renderer.render(other, color, _optics(), Retouch(), (), None)
        self.assertEqual(len(calls), 2)
        self.assertIs(calls[-1], renderer.adjusted)


if __name__ == '__main__':
    unittest.main()


class PortraitV2CacheSeparation(unittest.TestCase):
    def test_live_and_settled_renders_keep_separate_contexts(self):
        frame = np.zeros((300, 400, 3), np.uint16)
        analysis = object()
        settled = pv2._context(analysis, frame)
        live = pv2._context(analysis, frame, live=True)
        self.assertIsNot(settled, live)
        self.assertIs(pv2._context(analysis, frame), settled)
        self.assertIs(pv2._context(analysis, frame, live=True), live)


