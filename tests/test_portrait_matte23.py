"""Shape, precision, activation and corruption checks for optional portrait matting."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import portrait_matte as matte
from tone_relay import model_store


class PortraitMatteTests(unittest.TestCase):
    def test_rgb_planes_and_precision(self):
        for dtype, high in ((np.uint8, 255), (np.uint16, 65535), (np.float32, 1)):
            rgb = np.zeros((64, 96, 3), dtype)
            rgb[..., 0] = high
            rgb[..., 1] = high / 2
            before = rgb.copy()
            x = matte._tensor(rgb)
            self.assertEqual(x.shape, (1, 3, 512, 768))
            self.assertEqual(x.dtype, np.float32)
            self.assertTrue(x.flags.c_contiguous)
            np.testing.assert_allclose(x[0, :, 0, 0], (1, 0, -1), atol=.004)
            np.testing.assert_array_equal(rgb, before)

    def test_bounds_and_bad_input(self):
        self.assertEqual(matte._tensor(np.zeros((1024, 128, 3), np.uint8)).shape, (1, 3, 1024, 128))
        for rgb in [np.empty((12, 80, 3)), np.empty((512, 32, 3)), np.empty((100, 120)),
                    np.empty((96, 96, 4)), np.full((96, 96, 3), np.nan)]:
            with self.assertRaises(ValueError):
                matte._tensor(rgb)

    def test_preserve_partial_transparency(self):
        x = np.zeros((1, 3, 128, 256), np.float32)
        out = np.full((1, 1, 128, 256), .375, np.float32)
        result = matte._restore(out, x, (43, 151, 3))
        self.assertEqual(result.shape, (43, 151))
        np.testing.assert_allclose(result, .375, atol=1e-6)
        for bad in [out[0], out * np.nan, out + 1, out.astype(np.float64)]:
            with self.assertRaises(ValueError):
                matte._restore(bad, x, (43, 151))

    def test_no_automatic_download_or_fallback(self):
        with TemporaryDirectory() as root, patch.object(model_store, '_STORE', model_store.ModelStore(root)):
            self.assertFalse(matte.available())
            with self.assertRaises(RuntimeError):
                matte.portrait_alpha(np.zeros((80, 80, 3), np.uint8))
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_corrupt_weights_blocked_before_session(self):
        with TemporaryDirectory() as root, patch.object(matte, 'inference_session') as session:
            weight = Path(root) / 'bad.onnx'
            with weight.open('wb') as file:
                file.truncate(matte.SIZE)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                matte.portrait_alpha(np.zeros((80, 80, 3), np.uint8), weight=weight)
            session.assert_not_called()
