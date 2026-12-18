"""Lens Blur CPU 2.4.1: rewrites keep values identical; parallel tiles keep pixels, progress and cancel."""
import os
import threading
import unittest
from unittest import mock

import cv2
import numpy as np

from tone_relay import lens_native
from tone_relay.bokeh_renderer import _radiance
from tone_relay.color import as_float, srgb_to_linear
from tone_relay.depth_refinement import edge_refiner, guided, guided_many
from tone_relay.lens_blur import LensBlur, _linear16, _tile_workers, render_lens


def scene(h=1100, w=1700):
    rng = np.random.default_rng(4)
    image = (rng.random((h, w, 3)) * .7 * 65535).astype(np.uint16)
    image[::29, ::31] = 65535
    yy, xx = np.mgrid[0:h, 0:w]
    depth = np.clip(xx / w * .95, 0, 1).astype(np.float32)
    subject = ((abs(xx - w * .45) < w * .15) & (abs(yy - h * .5) < h * .35)).astype(np.float32)
    return image, depth, subject


def reference_guided(guide, plane, radius):
    def mean(x):
        return cv2.blur(x, (2 * radius + 1,) * 2)
    luma = mean(guide)
    base = mean(plane)
    variance = np.maximum(0., mean(guide * guide) - luma * luma)
    slope = (mean(guide * plane) - luma * base) / (variance + .001)
    return np.clip(mean(slope) * guide + mean(base - slope * luma), 0., 1.)


class Identical(unittest.TestCase):
    def test_linear_table_equals_formula(self):
        values = np.arange(65536, dtype=np.uint16)
        np.testing.assert_array_equal(_linear16(), srgb_to_linear(as_float(values)))

    def test_radiance_peak_equals_axis_max(self):
        rgb = np.random.default_rng(1).random((300, 400, 3), np.float32) * 1.3
        radii = np.random.default_rng(2).random((300, 400), np.float32) * 9 - 4
        peak = rgb.max(axis=2)
        surround = cv2.boxFilter(peak, -1, (13, 13), borderType=cv2.BORDER_REPLICATE)
        weight = (np.clip((peak - surround - .48) * 3.2, 0., 1.) * np.clip((peak - .68) * 4., 0., 1.)
                  * np.minimum(1., abs(radii) / 3))
        np.testing.assert_array_equal(_radiance(rgb, radii, .4), rgb * (1. + .4 * 8. * weight[..., None]))

    def test_guided_many_equals_guided(self):
        rng = np.random.default_rng(3)
        guide, a, b = (rng.random((250, 330), np.float32) for _ in range(3))
        for radius in (1, 3, 6):
            many = guided_many(guide, (a, b), radius)
            np.testing.assert_array_equal(many[0], reference_guided(guide, a, radius))
            np.testing.assert_array_equal(many[1], reference_guided(guide, b, radius))
            np.testing.assert_array_equal(guided(guide, a, radius), reference_guided(guide, a, radius))


class ParallelTiles(unittest.TestCase):
    def render(self, workers, **kw):
        image, depth, subject = scene()
        s = LensBlur(enabled=True, amount=.6, mode='subject', boost=.5)
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_TILES': str(workers), 'TONERELAY_LENS_GPU': '0'}):
            return render_lens(image, depth, s, subject=subject, refine=edge_refiner(subject), tile=384, **kw)

    def test_same_pixels_any_worker_count(self):
        one = self.render(1)
        for workers in (2, 3, 4):
            np.testing.assert_array_equal(self.render(workers), one)

    def test_progress_reaches_total_and_never_goes_back(self):
        seen = []
        self.render(3, progress=lambda done, total: seen.append((done, total)))
        total = seen[-1][1]
        self.assertEqual(seen[-1], (total, total))
        counts = [d for d, _ in seen]
        self.assertEqual(counts, sorted(counts))

    def test_cancel_reaches_worker_threads(self):
        event = threading.Event()
        calls = []

        def progress(done, total):
            calls.append(done)
            if done >= 1:
                event.set()
        with lens_native.cancel_scope(event), self.assertRaises(lens_native.LensCancelled):
            self.render(3, progress=progress)

    def test_workers_follow_cpus_setting_and_free_memory(self):
        from tone_relay import lens_blur
        tile_px = 1200 * 1200                     # ~320 MB per extra tile at 224 B/px
        gib = 1 << 30
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_TILES': ''}):
            for cpus, cap in ((1, 1), (2, 1), (8, 4), (10, 4), (24, 4)):
                with mock.patch('os.cpu_count', return_value=cpus):
                    self.assertEqual(_tile_workers(), cap)
                    self.assertEqual(_tile_workers(tile_px, budget=64 * gib), cap)
                    with mock.patch('tone_relay.memory_budget.available_bytes', return_value=None):
                        self.assertEqual(_tile_workers(tile_px), 1)                 # unknown: sequential
                    self.assertEqual(_tile_workers(tile_px, budget=256 << 20), 1)   # little free memory
                    self.assertEqual(_tile_workers(tile_px, budget=gib), min(cap, 2))
                    with mock.patch.object(lens_blur, 'PARALLEL_TILES', [False]):
                        self.assertEqual(_tile_workers(tile_px, budget=64 * gib), 1)

    def test_out_of_memory_tile_is_rendered_again_alone(self):
        from tone_relay import lens_blur
        one = self.render(1)
        image, depth, subject = scene()
        real = edge_refiner(subject)
        failed = []

        def flaky(rgb, z, frame, box):
            if not failed and box[0] > 0 and box[1] > 0:
                failed.append(box)
                raise MemoryError('simulated')
            return real(rgb, z, frame, box)
        s = LensBlur(enabled=True, amount=.6, mode='subject', boost=.5)
        with mock.patch.dict(os.environ, {'TONERELAY_LENS_TILES': '3', 'TONERELAY_LENS_GPU': '0'}):
            out = render_lens(image, depth, s, subject=subject, refine=flaky, tile=384)
        np.testing.assert_array_equal(out, one)
        self.assertEqual(lens_blur.LAST_TILES['retried'], 1)

    def test_memory_probe(self):
        from tone_relay.memory_budget import available_bytes, is_memory_error
        value = available_bytes()
        self.assertTrue(value is None or value > 0)
        self.assertTrue(is_memory_error(MemoryError()))
        self.assertFalse(is_memory_error(ValueError('x')))


if __name__ == '__main__':
    unittest.main()
