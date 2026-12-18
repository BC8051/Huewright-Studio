"""Regression checks for new output features and the untouched default render."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image
import tifffile

from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.imaging import Optics, render_color
from tone_relay.output_finish import Watermark, apply_watermark, resize_output


class OutputTests(unittest.TestCase):
    def test_downsample_preserves_mean_linear_light(self):
        rows, columns = np.indices((64, 64))
        pattern = ((rows + columns) % 2 * 65535).astype(np.uint16)
        source = np.repeat(pattern[..., None], 3, axis=2)
        resized = resize_output(source, 32)
        self.assertEqual(resized.shape, (32, 32, 3))
        self.assertTrue((abs(resized.astype(np.int32) - 48192) <= 2).all())
        self.assertIs(resize_output(source, 128), source)

    def test_watermark_composites_over_alpha_without_mutating_source(self):
        raw = np.zeros((100, 160, 3), np.uint16)
        logo = np.full((20, 20, 4), 255, np.uint8)
        mark = Watermark(logo, .20, .5, .03, 'bottom-right')
        result = apply_watermark(raw, mark)
        self.assertEqual(np.count_nonzero(raw), 0)
        self.assertEqual(np.count_nonzero(result[..., 0]), 400)
        self.assertEqual(result[95, 155].tolist(), [48192] * 3)
        self.assertFalse(result[97:].any())
        self.assertFalse(result[:, 157:].any())

    def test_single_and_batch_render_watermark_and_keep_source(self):
        frame = np.zeros((180, 240, 3), np.uint8)
        frame[..., 1] = 72
        logo = np.full((8, 13, 4), 255, np.uint8)
        mark = Watermark(logo, .4, .9, .05, 'center')
        with TemporaryDirectory() as temp:
            target = Path(temp)
            source = target / 'source.png'
            Image.fromarray(frame).save(source)
            source_bytes = source.read_bytes()
            state = EditSettings()
            cube = build_cube(None, 0., 0., 0., Color())
            formats = Formats(tiff=True, jpeg=True, png=True, long_edge=120, watermark=mark)
            outputs = export_photo(source, target, 'single', formats, cube, state=state)
            self.assertEqual(len(outputs), 3)
            with Image.open(target / 'single_Rendered.jpg') as jpeg:
                self.assertEqual(jpeg.size, (120, 90))
                self.assertTrue(jpeg.info['icc_profile'])
            tiff = tifffile.imread(target / 'single_Rendered.tif')
            self.assertEqual(tiff.dtype, np.uint16)
            self.assertGreater(int(tiff[45, 60, 0]), 60000)
            self.assertEqual(int(tiff[0, 0, 0]), 0)
            photo = BatchPhoto(source, None, state.grade, state.optics, state.portrait, (), None, None, 0., 0., 0.)
            batch = list(process_batch([photo], destination=target, suffix='_batch', formats=formats))
            self.assertEqual(len(batch), 1)
            self.assertFalse(batch[0].problems)
            self.assertTrue(np.array_equal(tiff, tifffile.imread(target / 'source_batch_Rendered.tif')))
            self.assertEqual(source.read_bytes(), source_bytes)


class BloomTests(unittest.TestCase):
    def test_hdr_diffusion_preserves_defaults_and_serializes(self):
        pixels = np.zeros((256, 256, 3), np.uint16)
        pixels[115:141, 115:141] = (65535, 53000, 24000)
        cube = build_cube(None, 0., 0., 0., Color())
        self.assertTrue(np.array_equal(pixels, render_color(pixels, cube, use_gpu=False)))
        optics = Optics(bloom=.90)
        actual = render_color(pixels, cube, optics, use_gpu=False)
        self.assertGreater(int(actual[112, 126, 0]), int(actual[112, 126, 2]))
        self.assertEqual(np.count_nonzero(actual[0]), 0)
        self.assertTrue(np.array_equal(pixels[126, 126, :1], actual[126, 126, :1]))
        self.assertEqual(decode_state(encode_state(EditSettings(optics=optics))).optics, optics)


if __name__ == '__main__':
    unittest.main()
