"""Lens Blur native CPU core: equivalence with the original code, fallback, cancellation."""
from dataclasses import replace
import threading
import unittest
from unittest import mock

import cv2
import numpy as np

from tone_relay import lens_native as N
from tone_relay.bokeh_renderer import aperture
from tone_relay.lens_blur import LensBlur, render_lens


def scene(h=150, w=210, seed=11):
    rng = np.random.default_rng(seed)
    image = (rng.random((h, w, 3)) * 50000).astype(np.uint16)
    image[60:64, 100:104] = 65535
    yy, xx = np.mgrid[0:h, 0:w]
    depth = np.clip(.15 + .7 * xx / w + .1 * np.sin(yy / 9.), 0, 1).astype(np.float32)
    depth[40:110, 80:130] = .5
    return image, depth


BASE = LensBlur(enabled=True, amount=.8, mode='manual', low=.45, high=.55)
VARIANTS = (dict(), dict(shape='five'), dict(boost=.7), dict(cat_eye=.8), dict(shape='ring'), dict(shape='bubble'))


def original(image, depth, s, live=False):
    N._reset(False)
    try:
        return render_lens(image, depth, s, live=live)
    finally:
        N._reset(True)


@unittest.skipUnless(N.available(), 'native Lens Blur core not built (scripts/build_lens_native.py)')
class NativeEquivalenceTest(unittest.TestCase):
    def setUp(self):
        N._reset(True)
        self.data = np.random.default_rng(7).random((97, 131, 5), np.float32) * np.float32(4.)
        self.data[40, 60, :3] = 64.

    def test_correlation_matches_opencv(self):
        for name, k in (('circle', aperture('circle', 15.9)), ('five', aperture('five', 9.)),
                        ('ring', aperture('ring', 12.)), ('bubble', aperture('bubble', 12.)),
                        ('anamorphic', aperture('anamorphic', 9.)), ('cat-eye', aperture('circle', 9., .6, -.4))):
            ref = cv2.filter2D(self.data, -1, k, borderType=cv2.BORDER_REPLICATE)
            with self.subTest(kernel=name):
                self.assertLessEqual(float(np.abs(N.correlate(self.data, k) - ref).max()), 64e-5)

    def test_impulse_energy_and_border(self):
        k = aperture('circle', 12.)
        side = k.shape[0]
        imp = np.zeros((side * 3, side * 3), np.float32)
        imp[side + side // 2, side + side // 2] = 1.
        out = N.correlate(imp, k)
        self.assertLessEqual(float(np.abs(out[side:2 * side, side:2 * side] - k[::-1, ::-1]).max()), 1e-6)
        self.assertLessEqual(abs(float(out.sum(dtype=np.float64)) - 1.), 1e-5)
        ramp = np.dstack([np.tile(np.linspace(0, 8, 50, dtype=np.float32), (40, 1))] * 5)
        ref = cv2.filter2D(ramp, -1, k, borderType=cv2.BORDER_REPLICATE)
        self.assertLessEqual(float(np.abs(N.correlate(ramp, k) - ref).max()), 8e-5)

    def test_node_passes_are_bit_identical_on_strided_views(self):
        rng = np.random.default_rng(3)
        full_r = (rng.random((60, 90)) * 10 - 3).astype(np.float32)
        full_l = rng.random((60, 90, 3), np.float32)
        roi = np.s_[7:51, 11:77]
        radii, light = full_r[roi], full_l[roi]
        left, node, right = 1.42, 2.0164, 2.863288
        total = np.clip((right - radii) / (right - node), 0., 1.)
        mass = np.minimum(total, np.maximum((radii - left) / (node - left), 0.))
        np.testing.assert_array_equal(N.node_prepare(light, radii, left, node, right),
                                      np.dstack((light * mass[..., None], mass, total)))
        layer = rng.random((44, 66, 5), np.float32)
        layer[::5, ::3, 3] = 0.
        layer[1::7, ::2, 3] = -1e-7
        cover = rng.random((60, 90)) > .5
        valid = cover[roi]
        density = np.maximum(layer[..., 3], 0.)
        alpha = np.clip(density / np.maximum(layer[..., 4], 1e-6), 0., 1.)
        color = layer[..., :3] / np.maximum(density[..., None], 1e-6)
        color[density < 1e-6] = 0.
        alpha[density < 1e-6] = 0.
        c, a, missing = N.node_resolve(layer, valid)
        np.testing.assert_array_equal(c, color)
        np.testing.assert_array_equal(a, alpha)
        self.assertEqual(missing, int((~valid & (alpha > 0) & (alpha < .9999)).sum()))
        result_np = rng.random((60, 90, 3), np.float32)
        result_c, cover_c = result_np.copy(), cover.copy()
        r, v = result_np[roi], cover[roi]
        a2 = alpha.copy()
        a2[~v & (a2 > 0)] = 1.
        r += (color - r) * a2[..., None]
        v |= a2 > 0
        N.node_blend(result_c[roi], cover_c[roi], c, a)
        np.testing.assert_array_equal(result_c, result_np)
        np.testing.assert_array_equal(cover_c, cover)

    def test_render_within_gate_of_original(self):
        image, depth = scene()
        for kw in VARIANTS:
            s = replace(BASE, **kw)
            for live in (False, True):
                ref = original(image, depth, s, live)
                out = render_lens(image, depth, s, live=live)
                with self.subTest(settings=kw, live=live):
                    self.assertGreater(float(np.abs(ref.astype(int) - image.astype(int)).mean()), 500)
                    self.assertLessEqual(int(np.abs(out.astype(int) - ref.astype(int)).max()), 2)

    def test_thread_count_does_not_change_output(self):
        image, depth = scene(320, 400)
        results = []
        for threads in (1, 2, 5):
            N.set_threads(threads)
            results.append(render_lens(image, depth, BASE))
        N.set_threads(0)
        np.testing.assert_array_equal(results[0], results[1])
        np.testing.assert_array_equal(results[0], results[2])

    def test_cancel_stops_render_and_next_render_works(self):
        image, depth = scene(400, 500)
        event = threading.Event()
        calls = []

        def progress(i, n):
            calls.append(i)
            if i == 1:
                event.set()
        N.set_threads(2)
        with N.cancel_scope(event):
            with self.assertRaises(N.LensCancelled):
                render_lens(image, depth, BASE, tile=128, progress=progress)
        np.testing.assert_array_equal(render_lens(image, depth, BASE, tile=128), render_lens(image, depth, BASE))
        N.set_threads(0)


class NativeFallbackTest(unittest.TestCase):
    def tearDown(self):
        N._reset(True)

    def test_missing_library_uses_original_code(self):
        image, depth = scene()
        with mock.patch.object(N, '_candidates', lambda: []):
            N._reset(True)
            self.assertFalse(N.available())
            self.assertIn('not installed', N.status()['error'])
            out = render_lens(image, depth, BASE)
        np.testing.assert_array_equal(out, original(image, depth, BASE))

    def test_failed_self_test_disables_native(self):
        with mock.patch.object(N, '_self_test', side_effect=RuntimeError('mismatch')):
            N._reset(True)
            self.assertFalse(N.available())
            self.assertIn('mismatch', N.status()['error'])

    def test_switch_off(self):
        N._reset(False)
        self.assertFalse(N.status()['active'])
        data = np.random.default_rng(1).random((40, 40, 5), np.float32)
        k = aperture('circle', 12.)
        np.testing.assert_array_equal(N.correlate(data, k), cv2.filter2D(data, -1, k, borderType=cv2.BORDER_REPLICATE))


if __name__ == '__main__':
    unittest.main()


class NativeLayoutTest(unittest.TestCase):
    @unittest.skipUnless(N.available(), 'native Lens Blur core not built')
    def test_non_contiguous_views_fall_back_to_original(self):
        from tone_relay.bokeh_renderer import composite
        rng = np.random.default_rng(5)
        rgb = rng.random((90, 120, 3), np.float32)
        radii = ((rng.random((90, 120)) - .5) * 12).astype(np.float32)
        s = replace(BASE, amount=.8)
        views = (np.ascontiguousarray(rgb[:, ::-1]), np.ascontiguousarray(radii[:, ::-1]))
        strided = (rgb[:, ::-1], radii[:, ::-1])              # negative pixel stride
        N._reset(False)
        expected = composite(*views, s, (90, 120), (0, 0))
        N._reset(True)
        np.testing.assert_allclose(composite(*strided, s, (90, 120), (0, 0)), expected, atol=3e-5)
        self.assertFalse(N.layout_ok(*strided))
