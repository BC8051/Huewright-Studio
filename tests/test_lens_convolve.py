"""F7 convolution backends against the cv2.filter2D reference (GATES.md, part 1)."""
import os
import unittest

import cv2
import numpy as np

from tone_relay import lens_convolve as L
from tone_relay.bokeh_renderer import aperture
from tone_relay.lens_pupil import circle


def kernels():
    yield 'circle-1.5', aperture('circle', 1.5)
    yield 'circle-6', aperture('circle', 6.)
    yield 'circle-15.9', aperture('circle', 15.9)
    yield 'five-9', aperture('five', 9.)
    yield 'ring-9', aperture('ring', 9.)
    yield 'bubble-9', aperture('bubble', 9.)
    yield 'anamorphic-9', aperture('anamorphic', 9.)
    yield 'cat-eye-9', aperture('circle', 9., .6, -.4)
    yield 'pupil-12.3', circle(12.3)


def native_available():
    try:
        L._library()
        return True
    except OSError:
        return False


class ConvolveBackendTest(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(7)
        self.data = rng.random((97, 131, 5), np.float32) * np.float32(4.)
        self.data[40, 60, :3] = 64.
        self.backends = [b for b in L.BACKENDS if b != 'opencv' and (b not in ('direct', 'direct64', 'span', 'exact') or native_available()) and b != 'webgpu']

    def reference(self, data, kernel):
        return cv2.filter2D(data, -1, kernel, borderType=cv2.BORDER_REPLICATE)

    def test_matches_reference(self):
        for name, k in kernels():
            ref = self.reference(self.data, k)
            for b in self.backends:
                with self.subTest(kernel=name, backend=b):
                    out = L.correlate(self.data, k, b)
                    self.assertEqual(out.shape, ref.shape)
                    self.assertLessEqual(float(np.abs(out - ref).max()), 1e-5 * 64)

    def test_impulse_is_flipped_kernel_with_unit_energy(self):
        for name, k in kernels():
            side = k.shape[0]
            data = np.zeros((side * 3, side * 3), np.float32)
            data[side + side // 2, side + side // 2] = 1.
            for b in self.backends:
                with self.subTest(kernel=name, backend=b):
                    out = L.correlate(data, k, b)
                    psf = out[side:2 * side, side:2 * side]
                    self.assertLessEqual(float(np.abs(psf - k[::-1, ::-1]).max()), 1e-6)
                    self.assertLessEqual(abs(float(out.sum(dtype=np.float64)) - 1.), 1e-5)

    def test_constant_field_and_border(self):
        k = aperture('circle', 15.9)
        flat = np.full((40, 50, 5), 3.25, np.float32)
        ramp = np.dstack([np.tile(np.linspace(0, 8, 50, dtype=np.float32), (40, 1))] * 5)
        for b in self.backends:
            with self.subTest(backend=b):
                self.assertLessEqual(float(np.abs(L.correlate(flat, k, b) - 3.25).max()), 1e-5 * 3.25)
                self.assertLessEqual(float(np.abs(L.correlate(ramp, k, b) - self.reference(ramp, k)).max()), 1e-5 * 8)

    def test_fft_tiles_have_no_seams(self):
        k = aperture('circle', 12.)
        data = np.random.default_rng(3).random((450, 410, 5), np.float32)
        ref = self.reference(data, k)
        for block in (64, 100, 192):
            with self.subTest(block=block):
                self.assertLessEqual(float(np.abs(L._fft(data, k, block=block) - ref).max()), 1e-5)

    def test_decomposition_is_exact(self):
        for name, k in kernels():
            runs, values, taps, weights = L.decompose(k)
            rebuilt = np.zeros_like(k)
            for (j, a, e), v in zip(runs, values):
                rebuilt[j, a:e] = v
            for (j, i), v in zip(taps, weights):
                rebuilt[j, i] = v
            with self.subTest(kernel=name):
                np.testing.assert_array_equal(rebuilt, k)

    def test_default_backend_is_opencv(self):
        if 'TONERELAY_LENS_CONV' not in os.environ:
            self.assertEqual(L.active(), 'opencv')

    @unittest.skipIf(native_available(), 'native library present')
    def test_missing_native_falls_back(self):
        k = aperture('circle', 6.)
        np.testing.assert_array_equal(L.correlate(self.data, k, 'span'), self.reference(self.data, k))


if __name__ == '__main__':
    unittest.main()


class NativeCompositeTest(unittest.TestCase):
    """The fused native per-node passes must reproduce the NumPy composite exactly."""

    @unittest.skipUnless(native_available(), 'native library not built')
    def test_render_is_bit_identical(self):
        from dataclasses import replace
        from tone_relay import bokeh_renderer as B
        from tone_relay.lens_blur import LensBlur, render_lens
        rng = np.random.default_rng(11)
        h, w = 150, 210
        image = (rng.random((h, w, 3)) * 50000).astype(np.uint16)
        image[60:64, 100:104] = 65535                    # highlight emitters
        yy, xx = np.mgrid[0:h, 0:w]
        depth = np.clip(.15 + .7 * xx / w + .1 * np.sin(yy / 9.), 0, 1).astype(np.float32)
        depth[40:110, 80:130] = .5                       # sharp foreground slab
        base = LensBlur(enabled=True, amount=.8, mode='manual', low=.45, high=.55, renderer=2)
        previous = L.active()
        try:
            for kw in (dict(), dict(shape='five'), dict(boost=.7), dict(cat_eye=.8), dict(shape='ring')):
                s = replace(base, **kw)
                for live in (False, True):
                    L.set_backend('direct', 1)
                    original = B.native_nodes
                    B.native_nodes = lambda: False
                    try:
                        expected = render_lens(image, depth, s, live=live)
                    finally:
                        B.native_nodes = original
                    with self.subTest(settings=kw, live=live):
                        self.assertGreater(float(np.abs(expected.astype(int) - image.astype(int)).mean()), 500)
                        np.testing.assert_array_equal(render_lens(image, depth, s, live=live), expected)
                        L.set_backend('opencv')
                        reference = render_lens(image, depth, s, live=live)
                        self.assertLessEqual(int(np.abs(expected.astype(int) - reference.astype(int)).max()), 2)
        finally:
            L.set_backend(previous)


class NativeLayoutTest(unittest.TestCase):
    @unittest.skipUnless(native_available(), 'native library not built')
    def test_non_contiguous_views_fall_back(self):
        from tone_relay.bokeh_renderer import composite
        from tone_relay.lens_blur import LensBlur
        rng = np.random.default_rng(5)
        rgb = rng.random((90, 120, 3), np.float32)
        radii = ((rng.random((90, 120)) - .5) * 12).astype(np.float32)
        s = LensBlur(enabled=True, amount=.8, mode='manual', low=.45, high=.55, renderer=2)
        previous = L.active()
        try:
            L.set_backend('opencv')
            expected = composite(np.ascontiguousarray(rgb[:, ::-1]), np.ascontiguousarray(radii[:, ::-1]),
                                 s, (90, 120), (0, 0))
            L.set_backend('exact', 1)
            out = composite(rgb[:, ::-1], radii[:, ::-1], s, (90, 120), (0, 0))
        finally:
            L.set_backend(previous)
        np.testing.assert_allclose(out, expected, atol=3e-5)
