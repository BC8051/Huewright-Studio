from types import SimpleNamespace
from unittest import TestCase, mock

import cv2
import numpy as np

from tone_relay.raw_engine import (
    RawOptions, Sensor, UnsupportedSensor, _XTRANS, _classes, _fp32_scene, _levels,
    _reduced_counts, classify_cfa, demosaic, recover_highlights,
)


LAYOUT = np.asarray([['RGB'.index(color) for color in row] for row in _XTRANS], np.intp)


class RawEngine22Tests(TestCase):
    def test_xtrans_recognizes_crop_phase_but_rejects_arbitrary_color_counts(self):
        rotated = np.rot90(LAYOUT)[:, ::-1]
        phase = np.roll(rotated, (3, 5), axis=(0, 1))
        swapped = 2 - phase
        self.assertEqual(classify_cfa(phase, 'RGB'), 'X-Trans')
        self.assertEqual(classify_cfa(swapped, 'RGB'), 'X-Trans')
        corrupt = LAYOUT.copy()
        corrupt[0, 0], corrupt[0, 2] = corrupt[0, 2], corrupt[0, 0]
        self.assertEqual(classify_cfa(corrupt, 'RGB'), 'Other CFA')
        stripes = np.array([[0, 1], [2, 1]]).repeat(2, 0).repeat(2, 1)
        self.assertEqual(classify_cfa(stripes, 'RGB'), 'Other CFA')
        self.assertEqual(classify_cfa(np.array([[3, 0], [2, 1]]), 'RGBE'), 'RGBE')
        self.assertEqual(classify_cfa(LAYOUT.astype(float), 'RGB'), 'Invalid CFA')
        self.assertEqual(classify_cfa(LAYOUT.ravel(), 'RGB'), 'Invalid CFA')

    def test_white_metadata_fallback_and_sensor_plane_clipping(self):
        decoded = SimpleNamespace(black_level_per_channel=[512, 500, 480],
                                  camera_white_level_per_channel=np.array([15000., np.nan]), white_level=16383)
        black, white, native = _levels(decoded)
        self.assertEqual(white, (15000., 16383., 16383.))
        self.assertEqual(native, (True, False, False))
        layout = np.array([[0, 1], [1, 2]])
        sensor = Sensor('DNG', 'Bayer', (2, 2), layout, 'RGB', black, white,
                        (2., 1., 1.5), native, 100., 0)
        mosaic = np.array([[15000, 496], [16383, 600]], np.uint16)
        result, clipped, fraction = _reduced_counts(mosaic, sensor, (2, 2))
        np.testing.assert_array_equal(clipped, [[True, False], [True, False]])
        self.assertEqual(fraction, .5)
        self.assertEqual(float(result[0, 1]), 0.)
        self.assertGreater(float(result[0, 0]), 1.)
        invalid = Sensor('DNG', 'Bayer', (2, 2), layout, 'RGB', black, (510., *white[1:]),
                         (2., 1., 1.5), native, 100., 0)
        with self.assertRaises(UnsupportedSensor):
            _reduced_counts(mosaic, invalid, (2, 2))

    def test_xtrans_preserves_captured_samples_and_damps_false_chroma(self):
        y, x = np.indices((235, 271), dtype=np.float32)
        layout = np.roll(LAYOUT, (4, 2), axis=(0, 1))
        classes = _classes(layout, x.shape)
        direction = .41 + .34 * np.sin(x * (2 * np.pi / 4.9))
        chirp = .49 + .37 * np.sin((x + y)**2 * (np.pi / 500))
        for scene, maximum in ((direction, .16), (chirp, 1.01)):
            baseline = demosaic(scene, classes, pattern_side=6)
            adapted = demosaic(scene, classes, pattern_side=6, xtrans=True)
            np.testing.assert_array_equal(np.take_along_axis(adapted, classes[..., None], -1)[..., 0], scene)
            chroma = np.mean(np.ptp(adapted[9:-9, 9:-9], axis=2))
            expected = np.mean(np.ptp(baseline[9:-9, 9:-9], axis=2))
            self.assertLess(chroma, expected * maximum)

    def test_xtrans_preview_reduces_developed_native_grid(self):
        height, width = 519, 731
        y, x = np.indices((height, width), dtype=np.float32)
        base = 700. + 10300. * (.5 + .49 * np.sin((x + .65*y) * .24))
        classes = _classes(LAYOUT, base.shape)
        raw_data = np.rint(base * np.array([1.26, .95, .74])[classes] + 300).clip(0, 12000).astype(np.uint16)
        raw = SimpleNamespace(raw_image_visible=raw_data, sizes=SimpleNamespace(pixel_aspect=1.))
        options = RawOptions('fp32', 'edge', .85, .1, .23)
        sensor = Sensor('RAF', 'X-Trans', (width, height), LAYOUT, 'RGB',
                        (300., 300., 300.), (12000., 12000., 12000.),
                        (1., 1., 1.), (True, True, True), 125., 6)
        original = raw_data.copy()
        with mock.patch('tone_relay.raw_engine.camera_matrix', return_value=np.eye(3, dtype=np.float32)):
            at_native = _fp32_scene(raw, sensor, options, None, None)
            proxy = _fp32_scene(raw, sensor, options, 177, None)
        wanted = cv2.resize(at_native.rgb, proxy.rgb.shape[:2][::-1], interpolation=cv2.INTER_AREA)
        np.testing.assert_allclose(proxy.rgb, wanted, rtol=0, atol=4e-7)
        np.testing.assert_array_equal(proxy.diagnostics.mask, at_native.diagnostics.mask)
        np.testing.assert_array_equal(raw_data, original)

    @staticmethod
    def _bayer(layout, width, height, linear, flip=0):
        classes = np.asarray(layout)[np.arange(height)[:, None] % 2, np.arange(width)[None, :] % 2]
        color = np.where(classes == 3, 1, classes)
        gains = np.array([2.1, 1., 1.6, 1.], np.float32)
        counts = np.take_along_axis(linear, color[..., None], -1)[..., 0] / gains[classes]
        data = np.rint(512 + counts * 15871).clip(0, 16383).astype(np.uint16)
        raw = SimpleNamespace(raw_image_visible=data, sizes=SimpleNamespace(pixel_aspect=1.))
        sensor = Sensor('ARW', 'Bayer', (width, height), np.asarray(layout, np.intp), 'RGBG',
                        (512.,) * 4, (16383.,) * 4, tuple(gains), (True,) * 4, 100., flip)
        return raw, sensor

    def test_bayer_preview_keeps_channels_registered_with_reduced_full_frame(self):
        height, width = 403, 601
        y, x = np.indices((height, width), dtype=np.float32)
        blob = np.exp(-((x - 300.7)**2 + (y - 201.3)**2) / (2 * 9.**2))
        stripes = .5 + .45 * np.sin((x + .4 * y) * .07)
        linear = np.stack([.04 + .55 * blob, .05 + .3 * stripes * (1 - blob), .03 + .5 * blob], -1).astype(np.float32)
        options = RawOptions('fp32', 'edge', .85, .1, .23)
        for layout in ([[0, 1], [3, 2]], [[2, 1], [3, 0]], [[1, 0], [2, 3]], [[3, 2], [0, 1]]):
            for flip in (0, 5):
                raw, sensor = self._bayer(layout, width, height, linear, flip)
                original = raw.raw_image_visible.copy()
                with mock.patch('tone_relay.raw_engine.camera_matrix', return_value=np.eye(3, dtype=np.float32)):
                    full = _fp32_scene(raw, sensor, options, None, None)
                    proxy = _fp32_scene(raw, sensor, options, 120, None)
                np.testing.assert_array_equal(raw.raw_image_visible, original)
                wanted = cv2.resize(full.rgb, proxy.rgb.shape[:2][::-1], interpolation=cv2.INTER_AREA)
                for channel in (0, 2):
                    shifts = []
                    for image in (proxy.rgb, wanted):
                        weight = np.clip(image[..., channel] - np.median(image[..., channel]), 0, None)
                        yy, xx = np.indices(weight.shape)
                        shifts.append(((weight * yy).sum() / weight.sum(), (weight * xx).sum() / weight.sum()))
                    np.testing.assert_allclose(shifts[0], shifts[1], atol=.02)
                rmse = float(np.sqrt(np.mean((proxy.rgb - wanted)**2)))
                self.assertLess(rmse, .004, (layout, flip))

    def test_bayer_preview_reduced_less_than_twice_uses_native_development(self):
        height, width = 141, 197
        y, x = np.indices((height, width), dtype=np.float32)
        linear = np.stack([.3 + .2 * np.sin(x * .3), .4 + .2 * np.cos(y * .2), .2 + .1 * np.sin((x + y) * .1)], -1)
        raw, sensor = self._bayer([[0, 1], [3, 2]], width, height, linear.astype(np.float32))
        options = RawOptions('fp32', 'edge', .85, .1, 0.)
        with mock.patch('tone_relay.raw_engine.camera_matrix', return_value=np.eye(3, dtype=np.float32)):
            full = _fp32_scene(raw, sensor, options, None, None)
            proxy = _fp32_scene(raw, sensor, options, 150, None)
        wanted = cv2.resize(full.rgb, proxy.rgb.shape[:2][::-1], interpolation=cv2.INTER_AREA)
        np.testing.assert_allclose(proxy.rgb, wanted, rtol=0, atol=4e-7)

    def test_bayer_preview_marks_clipped_samples_and_recovers_at_preview_scale(self):
        height, width = 480, 640
        y, x = np.indices((height, width), dtype=np.float32)
        spot = np.exp(-((x - 320)**2 + (y - 240)**2) / (2 * 60.**2))
        linear = np.stack([.2 + 2.6 * spot, .25 + .7 * spot, .15 + .5 * spot], -1).astype(np.float32)
        raw, sensor = self._bayer([[0, 1], [3, 2]], width, height, linear)
        options = RawOptions('fp32', 'edge', .85, .1, 0.)
        with mock.patch('tone_relay.raw_engine.camera_matrix', return_value=np.eye(3, dtype=np.float32)):
            full = _fp32_scene(raw, sensor, options, None, None)
            proxy = _fp32_scene(raw, sensor, options, 160, None)
        self.assertEqual(proxy.diagnostics.sensor_saturated, full.diagnostics.sensor_saturated)
        self.assertGreater(full.diagnostics.sensor_saturated, 0)
        fraction = lambda mask, bit: np.count_nonzero(mask & bit) / mask.size
        for bit in (1, 4):
            self.assertGreater(fraction(proxy.diagnostics.mask, bit), 0)
            self.assertAlmostEqual(fraction(proxy.diagnostics.mask, bit), fraction(full.diagnostics.mask, bit), delta=.01)

    def test_bayer_preview_reports_strips_and_can_be_cancelled(self):
        height, width = 1500, 1100
        y, x = np.indices((height, width), dtype=np.float32)
        linear = np.stack([.2 + .1 * np.sin(x * .01), .3 + .1 * np.cos(y * .01), .25 + 0 * x], -1).astype(np.float32)
        raw, sensor = self._bayer([[0, 1], [3, 2]], width, height, linear)
        options = RawOptions('fp32', 'edge', .85, .1, 0.)
        events = []
        with mock.patch('tone_relay.raw_engine.camera_matrix', return_value=np.eye(3, dtype=np.float32)):
            _fp32_scene(raw, sensor, options, 300, lambda *event: events.append(event))
            self.assertGreaterEqual(len(events), 4)
            self.assertEqual(events[-1][1], events[-1][2])
            self.assertTrue(all(e[0] == 'FP32 線性顯影' for e in events))
            self.assertEqual([e[1] for e in events], sorted(e[1] for e in events))

            class Stop(Exception):
                pass
            calls = []

            def cancel(*event):
                calls.append(event)
                if len(calls) == 2:
                    raise Stop()
            with self.assertRaises(Stop):
                _fp32_scene(raw, sensor, options, 300, cancel)
            self.assertEqual(len(calls), 2)

    def test_highlight_recovery_rejects_mixed_color_evidence(self):
        rgb = np.full((125, 129, 3), [.5, .84, .64], np.float32)
        rgb[:, 64:] = [.95, .4, .31]
        clipped = np.zeros(rgb.shape, bool)
        clipped[51:72, 61:68, 0] = True
        rgb[51:72, 61:68] = [1., .82, .63]
        rgb[59:62, 63:65] = 1
        clipped[59:62, 63:65] = True
        original = rgb.copy()
        info = recover_highlights(rgb, clipped, 1.)
        np.testing.assert_array_equal(rgb[~clipped], original[~clipped])
        np.testing.assert_array_equal(rgb[(info & 2) != 0], original[(info & 2) != 0])
        np.testing.assert_array_equal(rgb, original)
        self.assertFalse(np.any(info & 4))
