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
        self.backends = [b for b in L.BACKENDS if b != 'opencv' and (b not in ('direct', 'span') or native_available())]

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
