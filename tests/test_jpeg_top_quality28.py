"""Studio 2.8 (2026-12-24): what the JPEG qualities 99 and 100 write.

Owner report (2026-12-23): the same 40 MP photo exported at 100 from both programs is 38.9 MB from Huewright and
19.5 MB from Lightroom. The encoder's own 100 divides every coefficient by 1; Lightroom's highest setting does not.
The owner accepted the change on 2026-12-24: 100 and 99 use the standard tables at 3 % and 3.5 % of their size,
between the encoder's 98 and 99. Everything below 99 is written exactly as before.
"""
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image, JpegImagePlugin

from tone_relay import exports
from tone_relay.exports import Formats, export_photo, jpeg_arguments, jpeg_tables
from tone_relay.output_finish import EncodingOptions


def encoder_tables(quality):
    data = io.BytesIO()
    Image.new('RGB', (8, 8)).save(data, 'JPEG', quality=quality)
    with Image.open(io.BytesIO(data.getvalue())) as image:
        return [list(image.quantization[0]), list(image.quantization[1])]


def photo(height=480, width=720):
    """A picture with edges, gradients and fine grain: what an export of a photograph contains."""
    rng = np.random.default_rng(28)
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    base = np.stack([120 + 90 * np.sin(x / 37.) * np.cos(y / 53.), 110 + 80 * np.cos(x / 91. + y / 23.),
                     128 + 100 * np.sin((x + y) / 67.)], axis=-1)
    base[height // 3: height // 2, width // 4: width // 2] += 60.
    return np.clip(base + rng.normal(0., 6., base.shape), 0, 255).astype(np.uint8)


class Tables(unittest.TestCase):
    def test_everything_below_99_keeps_the_encoders_own_scale(self):
        for quality in (1, 40, 90, 96, 98):
            self.assertIsNone(jpeg_tables(quality), quality)
            self.assertEqual(jpeg_arguments(EncodingOptions(jpeg_quality=quality, jpeg_subsampling=2)),
                             {'quality': quality, 'subsampling': 2})

    def test_99_and_100_lie_between_the_encoders_98_and_99(self):
        coarse, fine = encoder_tables(98), encoder_tables(99)
        hundred, ninety_nine = jpeg_tables(100), jpeg_tables(99)
        for table in range(2):
            for index in range(64):
                self.assertLessEqual(fine[table][index], hundred[table][index])
                self.assertLessEqual(hundred[table][index], ninety_nine[table][index])
                self.assertLessEqual(ninety_nine[table][index], coarse[table][index])
        self.assertGreater(sum(map(sum, hundred)), sum(map(sum, fine)))
        self.assertGreater(sum(map(sum, ninety_nine)), sum(map(sum, hundred)))
        self.assertGreater(sum(map(sum, coarse)), sum(map(sum, ninety_nine)))
        self.assertLessEqual(max(map(max, hundred)), 4)

    def test_the_scaling_is_the_encoders(self):
        """The same formula with the encoder's scale for 98 and for 90 gives the encoder's tables."""
        saved = dict(exports._JPEG_TOP)
        try:
            exports._JPEG_TOP.update({99: 4., 100: 20.})
            self.assertEqual(jpeg_tables(99), encoder_tables(98))
            self.assertEqual(jpeg_tables(100), encoder_tables(90))
        finally:
            exports._JPEG_TOP.clear()
            exports._JPEG_TOP.update(saved)

    def test_the_arguments_carry_tables_instead_of_a_quality(self):
        arguments = jpeg_arguments(EncodingOptions(jpeg_quality=100, jpeg_subsampling=0))
        self.assertEqual(set(arguments), {'qtables', 'subsampling'})
        self.assertEqual(arguments['qtables'], jpeg_tables(100))


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = photo()

    def size_and_error(self, **arguments):
        data = io.BytesIO()
        Image.fromarray(self.frame).save(data, 'JPEG', **arguments)
        with Image.open(io.BytesIO(data.getvalue())) as image:
            back = np.asarray(image.convert('RGB'), np.float32)
        error = float(np.mean((back - self.frame.astype(np.float32)) ** 2))
        return data.tell(), 10 * np.log10(255. ** 2 / error)

    def test_sizes_rise_with_the_quality_and_100_is_well_below_the_encoders_100(self):
        sizes, errors = {}, {}
        for quality in (95, 98, 99, 100):
            sizes[quality], errors[quality] = self.size_and_error(
                **jpeg_arguments(EncodingOptions(jpeg_quality=quality, jpeg_subsampling=0)))
        self.assertLess(sizes[95], sizes[98])
        self.assertLess(sizes[98], sizes[99])
        self.assertLess(sizes[99], sizes[100])
        self.assertLess(errors[98], errors[99])
        self.assertLess(errors[99], errors[100])
        full, full_error = self.size_and_error(quality=100, subsampling=0)
        self.assertLess(sizes[100], .8 * full)
        self.assertGreater(errors[100], 44.)
        self.assertGreater(full_error, errors[100])

    def test_an_export_at_100_is_written_with_those_tables_at_full_colour_resolution(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            folder = Path(temp)
            source = folder / 'source.png'
            Image.fromarray(self.frame).save(source)
            cube = np.stack(np.meshgrid(*[np.linspace(0, 1, 9, dtype=np.float32)] * 3, indexing='ij'), axis=-1)
            for name, quality in (('top', 100), ('next', 99), ('plain', 96)):
                formats = Formats(jpeg=True, encoding=EncodingOptions(jpeg_quality=quality, jpeg_subsampling=0))
                export_photo(source, folder, name, formats, cube)
            with Image.open(folder / 'top_Rendered.jpg') as top, Image.open(folder / 'next_Rendered.jpg') as following, \
                    Image.open(folder / 'plain_Rendered.jpg') as plain:
                self.assertEqual([list(top.quantization[0]), list(top.quantization[1])], jpeg_tables(100))
                self.assertEqual([list(following.quantization[0]), list(following.quantization[1])], jpeg_tables(99))
                self.assertEqual([list(plain.quantization[0]), list(plain.quantization[1])], encoder_tables(96))
                self.assertEqual(JpegImagePlugin.get_sampling(top), 0)
                self.assertTrue(top.info.get('icc_profile'))
                self.assertEqual(top.size, (self.frame.shape[1], self.frame.shape[0]))
            self.assertGreater(os.path.getsize(folder / 'top_Rendered.jpg'),
                               os.path.getsize(folder / 'next_Rendered.jpg'))
            self.assertGreater(os.path.getsize(folder / 'next_Rendered.jpg'),
                               os.path.getsize(folder / 'plain_Rendered.jpg'))


if __name__ == '__main__':
    unittest.main()
