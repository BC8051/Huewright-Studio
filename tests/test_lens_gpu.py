"""Lens Blur GPU correlation (2.4.1 candidate).

With a WebGPU adapter (software adapters accepted here: TONERELAY_LENS_GPU_ALLOW_CPU=1) the numeric
tests check the kernel against OpenCV and a full render against the CPU path (G1 gate). Without an
adapter they check that the module reports it and the render stays on the CPU. The fallback tests
use an injected fake device and always run. Software adapters are correctness evidence only.
"""
import os
import threading
import unittest
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault('TONERELAY_LENS_GPU_ALLOW_CPU', '1')

from tone_relay import lens_gpu, lens_native  # noqa: E402
from tone_relay.bokeh_renderer import aperture  # noqa: E402
from tone_relay.lens_blur import LensBlur, render_lens  # noqa: E402


def gate(a, b):
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    return int(d.max()), float(d.mean()), float((d <= 1).mean())


class GpuOn:
    def __enter__(self):
        self.env = mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': '1'})
        self.env.start()
        lens_gpu.reset()
        return lens_gpu

    def __exit__(self, *exc):
        lens_gpu.reset()
        self.env.stop()


def scene(h=600, w=900):
    rng = np.random.default_rng(11)
    image = (rng.random((h, w, 3)) * 0.6 * 65535).astype(np.uint16)
    image[::37, ::41] = 65535                                    # point highlights for boost
    yy, xx = np.mgrid[0:h, 0:w]
    depth = np.clip(xx / w * .9 + .05 * np.sin(yy / 17.), 0, 1).astype(np.float32)
    subject = ((abs(xx - w * .5) < w * .12) & (abs(yy - h * .55) < h * .3)).astype(np.float32)
    return image, depth, subject


class Availability(unittest.TestCase):
    def test_off_by_default_and_no_device_started(self):
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': ''}):
            lens_gpu.reset(enabled_setting=False)
            data = np.ones((300, 300, 5), np.float32)
            self.assertIsNone(lens_gpu.correlate(data, aperture('circle', 9.)))
            s = lens_gpu.status()
            self.assertFalse(s['enabled'])
            self.assertFalse(s['active'])

    def test_small_calls_stay_on_cpu(self):
        with GpuOn():
            self.assertIsNone(lens_gpu.correlate(np.ones((40, 40, 5), np.float32), aperture('circle', 9.)))
            self.assertIsNone(lens_gpu.correlate(np.ones((400, 400, 5), np.float32), aperture('circle', 3.)))
            self.assertGreaterEqual(lens_gpu.status()['skipped_small'], 2)


class Kernel(unittest.TestCase):
    def setUp(self):
        self.gpu = GpuOn()
        self.gpu.__enter__()
        self.active = lens_gpu.status(probe=True)['active']

    def tearDown(self):
        self.gpu.__exit__()

    def test_unavailable_is_reported(self):
        if self.active:
            self.assertTrue(lens_gpu.status()['self_test'])
        else:
            self.assertTrue(lens_gpu.status()['error'])
            self.assertIsNone(lens_gpu.correlate(np.ones((300, 300, 5), np.float32), aperture('circle', 9.)))

    def test_matches_opencv_tiled_untiled_and_banded(self):
        if not self.active:
            return
        rng = np.random.default_rng(3)
        data = rng.random((157, 203, 5), np.float32) * 3
        data[80, 90, :3] = 64.
        device = lens_gpu._state['device']
        for k in (aperture('circle', 8.), aperture('five', 12.), aperture('circle', 9., .5, .3),
                  aperture('ring', 15.5), aperture('circle', 19.)):          # 39 x 39: untiled entry
            ref = cv2.filter2D(data, -1, k, borderType=cv2.BORDER_REPLICATE)
            whole = device.correlate(data, k)
            self.assertLess(float(np.abs(whole - ref).max()) / 64., 1e-5)
            budget = device.budget
            try:
                device.budget = (data.shape[1] + k.shape[1]) * 5 * 4 * (k.shape[0] + 7)   # ~8-row bands
                banded = device.correlate(data, k)
            finally:
                device.budget = budget
            np.testing.assert_array_equal(banded, whole)
        k = aperture('circle', 12.)
        tiled = device.correlate(data, k)
        with mock.patch.object(lens_gpu, 'MAX_STAGED', 0):
            untiled = device.correlate(data, k)
        np.testing.assert_array_equal(tiled, untiled)

    def test_render_gate_g1(self):
        """Full Lens Blur render, GPU vs CPU path, RGB16: max 2, mean .02, 99.99 % within 1 code."""
        image, depth, subject = scene()
        for kw in (dict(), dict(shape='five', boost=.8), dict(cat_eye=.6), dict(amount=.9, boost=0.)):
            s = LensBlur(enabled=True, amount=kw.pop('amount', .65), mode='subject', **kw)
            with mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': '0'}):
                cpu = render_lens(image, depth, s, subject=subject)
            before = lens_gpu.status()['calls']
            gpu = render_lens(image, depth, s, subject=subject)
            if self.active:
                self.assertGreater(lens_gpu.status()['calls'], before, 'GPU path was not exercised')
            worst, mean, within = gate(gpu, cpu)
            self.assertLessEqual(worst, 2, kw)
            self.assertLessEqual(mean, .02, kw)
            self.assertGreaterEqual(within, .9999, kw)

    def test_cancel(self):
        if not self.active:
            return
        event = threading.Event()
        event.set()
        with lens_native.cancel_scope(event), self.assertRaises(lens_native.LensCancelled):
            lens_gpu.correlate(np.ones((300, 300, 5), np.float32), aperture('circle', 9.))


class FakeDevice:
    budget = 256 << 20

    def __init__(self, fail):
        self.fail, self.released = fail, 0

    def correlate(self, data, kernel, cancelled):
        raise self.fail

    def release(self):
        self.released += 1


class Fallback(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': '1'})
        self.env.start()
        lens_gpu.reset()

    def tearDown(self):
        lens_gpu.reset()
        self.env.stop()

    def inject(self, fail):
        device = FakeDevice(fail)
        lens_gpu._state.update(device=device, adapter={'backend_type': 'Fake'}, tested=True)
        return device

    def test_device_loss_disables_gpu_and_render_still_completes(self):
        device = self.inject(RuntimeError('Device lost'))
        image, depth, subject = scene(400, 600)
        s = LensBlur(enabled=True, amount=1., mode='subject')
        out = render_lens(image, depth, s, subject=subject)
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_GPU': '0'}):
            cpu = render_lens(image, depth, s, subject=subject)
        np.testing.assert_array_equal(out, cpu)
        st = lens_gpu.status()
        self.assertFalse(st['active'])
        self.assertIn('Device lost', st['error'])
        self.assertIn('改用 CPU', st['last_fallback'])
        self.assertEqual(device.released, 1)

    def test_out_of_memory_shrinks_then_falls_back(self):
        device = self.inject(lens_gpu._OutOfMemory('no memory'))
        self.assertIsNone(lens_gpu.correlate(np.ones((300, 300, 5), np.float32), aperture('circle', 9.)))
        self.assertEqual(device.budget, 16 << 20)                # halved down to the floor
        self.assertIn('記憶體不足', lens_gpu.status()['last_fallback'])

    def test_no_adapter(self):
        with mock.patch.object(lens_gpu, '_adapters', return_value=[]):
            lens_gpu.reset()
            self.assertIsNone(lens_gpu.correlate(np.ones((300, 300, 5), np.float32), aperture('circle', 9.)))
            self.assertIn('GPU', lens_gpu.status()['error'])


if __name__ == '__main__':
    unittest.main()
