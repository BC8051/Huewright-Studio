"""Real export round trips and output sharpening regressions."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np
from PIL import Image, IptcImagePlugin, JpegImagePlugin
from PIL.TiffImagePlugin import IFDRational
import tifffile

from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, as_float, build_cube, linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, LINEAR_RAW, export_photo, raw_page
from tone_relay.imaging import load_photo
from tone_relay.output_finish import EncodingOptions, Sharpening, Watermark, finish_output, sharpen_output


def ramp_image(width=260, height=277):
    y, x = np.mgrid[:height, :width].astype(np.float32)
    wave = .09 * np.sin(x * .30) + .03 * np.cos(y * .46)
    luma = .28 + .20 * x / width + wave
    return to_u16(linear_to_srgb(np.stack((luma, luma * .9, luma * .6), axis=-1)))


def _pixels_png(path):
    return cv2.cvtColor(cv2.imread(str(path), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGR2RGB)


def _webp_codec(path):
    data = path.read_bytes()
    offset = 12
    while offset + 8 < len(data):
        kind, size = struct.unpack_from('<4sI', data, offset)
        if kind in (b'VP8 ', b'VP8L'):
            return kind
        offset += 8 + size + size % 2
    raise AssertionError('No WebP image chunk')


def _add_legacy_iptc(path, keywords):
    fields = b''.join(b'\x1c\x02\x19' + struct.pack('>H', len(value)) + value for value in keywords)
    app13 = b'Photoshop 3.0\0' + b'8BIM' + struct.pack('>H2xI', 1028, len(fields)) + fields
    app13 += bytes(len(fields) % 2)
    jpeg = path.read_bytes()
    path.write_bytes(jpeg[:2] + b'\xff\xed' + struct.pack('>H', len(app13) + 2) + app13 + jpeg[2:])


class SharpeningTests(unittest.TestCase):
    def test_disabled_and_media_presets(self):
        source = ramp_image()
        original = source.copy()
        self.assertIs(sharpen_output(source), source)
        self.assertIs(sharpen_output(source, Sharpening('matte', 0)), source)
        screen = sharpen_output(source, Sharpening('screen', 1))
        matte = sharpen_output(source, Sharpening('matte', 1))
        glossy = sharpen_output(source, Sharpening('glossy', 1))
        self.assertGreater(np.mean(np.abs(matte.astype(int) - source.astype(int))), 100.)
        self.assertFalse(np.array_equal(screen, matte))
        self.assertFalse(np.array_equal(glossy, matte))
        np.testing.assert_array_equal(source, original)
        with self.assertRaises(ValueError):
            Sharpening('undocumented', 1)

    def test_hard_step_stays_within_envelope_and_tiles_match(self):
        source = np.zeros((270, 180, 3), np.uint16)
        source[:, 90:] = 65535
        np.testing.assert_array_equal(sharpen_output(source, Sharpening('matte', 1)), source)
        gradient = ramp_image()
        settings = Sharpening('matte', 1)
        full = sharpen_output(gradient, settings)
        cropped = sharpen_output(gradient[116:141], settings)
        np.testing.assert_array_equal(full[124:133], cropped[8:17])

    def test_logo_is_composited_after_sharpening(self):
        pixels = ramp_image(225, 225)
        logo = np.full((8, 8, 4), 255, np.uint8)
        logo[:, :4, :3] = 0
        mark = Watermark(logo, .5, 1, 0, 'center')
        baseline = finish_output(pixels, 180, mark)
        result = finish_output(pixels, 180, mark, sharpening=Sharpening('matte', 1))
        np.testing.assert_array_equal(baseline[46:134, 46:134], result[46:134, 46:134])
        self.assertFalse(np.array_equal(baseline[:40], result[:40]))

    def test_highlights_do_not_create_new_channel_clipping(self):
        pixels = ramp_image()
        pixels[..., 0] = np.minimum(pixels[..., 0].astype(np.uint32) + 16000, 65534)
        result = sharpen_output(pixels, Sharpening('matte', 1))
        self.assertLess(int(result.max()), 65535)
        self.assertFalse(np.array_equal(result, pixels))

    def test_blurred_reference_measures_local_detail_recovery(self):
        x = np.arange(512, dtype=np.float32)
        signal = .42 + .11 * np.sin(2 * np.pi * .095 * x)
        reference = np.broadcast_to(signal[None, :, None], (144, 512, 3)).copy()
        damaged = cv2.GaussianBlur(reference, (0, 0), 1.15)
        encoded = to_u16(linear_to_srgb(damaged))
        samples = sharpen_output(encoded, Sharpening('matte', .60))
        original = srgb_to_linear(as_float(encoded))[:, 12:-12]
        result = srgb_to_linear(as_float(samples))[:, 12:-12]
        reference = reference[:, 12:-12]
        original_mse = float(np.mean((original - reference)**2))
        result_mse = float(np.mean((result - reference)**2))
        self.assertLess(result_mse, .80 * original_mse)
        self.assertLessEqual(float(np.ptp(result)), float(np.ptp(original)) + 1e-6)


class EncodingTests(unittest.TestCase):
    def setUp(self):
        self.cube = build_cube(None, 0., 0., 0., Color())

    def test_16bit_lossless_encoders_round_trip_and_batch_agrees(self):
        pixels = ramp_image(183, 171)
        state = EditSettings()
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / 'source.tif'
            tifffile.imwrite(source, pixels, photometric='rgb', metadata=None)
            original = sha256(source.read_bytes()).hexdigest()
            settings = Sharpening('screen', .65)
            formats = Formats(tiff=True, png=True, long_edge=151, sharpening=settings,
                              encoding=EncodingOptions(tiff_compression='none', png_compression=9))
            expected = finish_output(pixels, 151, sharpening=settings)
            export_photo(source, folder, 'single', formats, self.cube, state=state)
            with tifffile.TiffFile(folder / 'single_Rendered.tif') as rendered:
                page = rendered.pages[0]
                self.assertEqual(page.bitspersample, 16)
                self.assertEqual(page.compression, 1)
                self.assertIn(34675, page.tags)
                np.testing.assert_array_equal(page.asarray(), expected)
            png = _pixels_png(folder / 'single_Rendered.png')
            self.assertEqual(png.dtype, np.uint16)
            np.testing.assert_array_equal(png, expected)
            with Image.open(folder / 'single_Rendered.png') as rendered:
                self.assertTrue(rendered.info['icc_profile'])
            photo = BatchPhoto(source, None, state.grade, state.optics, state.portrait, (), None, None, 0., 0., 0.)
            reports = process_batch([photo], destination=folder, suffix='_batch', formats=formats)
            self.assertFalse(reports[0].problems)
            np.testing.assert_array_equal(_pixels_png(folder / 'source_batch_Rendered.png'), expected)
            np.testing.assert_array_equal(tifffile.imread(folder / 'source_batch_Rendered.tif'), expected)
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), original)

    def test_jpeg_and_webp_configurations_and_default_compatibility(self):
        frame = np.uint8(ramp_image(161, 129) >> 8)
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / 'source.png'
            Image.fromarray(frame).save(source)
            baseline = Formats(jpeg=True, webp=True, tiff=True)
            export_photo(source, folder, 'default', baseline, self.cube)
            low = replace(baseline, encoding=EncodingOptions(jpeg_quality=40, jpeg_subsampling=2,
                                                             webp_lossless=False, webp_quality=45))
            export_photo(source, folder, 'low', low, self.cube)
            with Image.open(folder / 'default_Rendered.jpg') as original, \
                    Image.open(folder / 'low_Rendered.jpg') as compressed:
                self.assertEqual(JpegImagePlugin.get_sampling(original), 0)
                self.assertEqual(JpegImagePlugin.get_sampling(compressed), 2)
                self.assertGreater(sum(compressed.quantization[0]), sum(original.quantization[0]))
                self.assertEqual(compressed.info['icc_profile'], original.info['icc_profile'])
            self.assertEqual(_webp_codec(folder / 'default_Rendered.webp'), b'VP8L')
            self.assertEqual(_webp_codec(folder / 'low_Rendered.webp'), b'VP8 ')
            with Image.open(folder / 'default_Rendered.webp') as rendered:
                np.testing.assert_array_equal(np.asarray(rendered), frame)
            with tifffile.TiffFile(folder / 'default_Rendered.tif') as rendered:
                self.assertIn(int(rendered.pages[0].compression), (8, 32946))
            with self.assertRaises(ValueError):
                EncodingOptions(png_compression=-1)

    def test_metadata_opt_in_rewrites_orientation_and_keeps_public_fields(self):
        from tone_relay.adobe import read_photo_settings

        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / 'tagged.jpg'
            frame = Image.fromarray(np.uint8(ramp_image(110, 96) >> 8))
            exif = Image.Exif()
            exif[271] = 'ToneRelay QA Camera'
            exif[274] = 6
            exif[315] = 'Test Photographer'
            exif[34853] = {1: 'N', 2: (IFDRational(15, 1), IFDRational(0, 1), IFDRational(0, 1))}
            exif[34665] = {33434: IFDRational(1, 250), 36867: '2000:12:15 01:02:03',
                           34855: 200, 37500: b'Private maker field',
                           42035: 'Test Optics', 42036: 'Test Lens', 42033: 'Serial'}
            frame.save(source, exif=exif.tobytes())
            _add_legacy_iptc(source, (b'Field test', b'Camera'))
            with Image.open(source) as photo:
                self.assertIsNotNone(IptcImagePlugin.getiptcinfo(photo))
            formats = Formats(tiff=True, png=True, jpeg=True, webp=True, psd=True, long_edge=80,
                              encoding=EncodingOptions(preserve_metadata=True))
            export_photo(source, folder, 'attributed', formats, self.cube)
            export_photo(source, folder, 'default', Formats(jpeg=True), self.cube)
            with Image.open(folder / 'default_Rendered.jpg') as image:
                self.assertFalse(image.getexif())
            for suffix in ('jpg', 'webp', 'png'):
                with self.subTest(suffix=suffix):
                    path = folder / f'attributed_Rendered.{suffix}'
                    with Image.open(path) as image:
                        present = image.getexif()
                        capture = present.get_ifd(34665)
                        self.assertEqual(present[274], 1)
                        self.assertEqual(present[271], 'ToneRelay QA Camera')
                        self.assertEqual(capture[34855], 200)
                        self.assertAlmostEqual(float(capture[33434]), 1/250)
                        self.assertEqual(capture[42036], 'Test Lens')
                        self.assertEqual((capture[40962], capture[40963]), image.size)
                        self.assertNotIn(34853, present)
                        self.assertNotIn(37500, capture)
                        self.assertNotIn(42033, capture)
                        self.assertTrue(image.info['icc_profile'])
                        packet = image.info.get('xmp') or image.info['XML:com.adobe.xmp']
                        self.assertIn('Field test', packet.decode() if isinstance(packet, bytes) else packet)
                    self.assertIsNone(read_photo_settings(path))
            with tifffile.TiffFile(folder / 'attributed_Rendered.tif') as out:
                page = out.pages[0]
                self.assertEqual(page.tags[271].value, 'ToneRelay QA Camera')
                self.assertIn(b'Test Photographer', page.tags[700].value)
                self.assertIn(b'Field test', page.tags[700].value)
            psd = (folder / 'attributed_Rendered.psd').read_bytes()
            self.assertEqual(struct.unpack_from('>4sH6xHIIHH', psd), (b'8BPS', 1, 3, 80, 70, 16, 3))
            self.assertIn(b'8BIM\x04\x0f', psd)
            self.assertIn(b'Field test', psd)

    def test_output_finish_leaves_rendered_linear_dng_identical(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / 'source.tif'
            tifffile.imwrite(source, ramp_image(160, 140), photometric='rgb', metadata=None)
            original = Formats(linear_dng=True, tiff=True)
            export_photo(source, folder, 'original', original, self.cube)
            updated = replace(original, long_edge=100, sharpening=Sharpening('matte', 1))
            export_photo(source, folder, 'updated', updated, self.cube)
            first = folder / 'original_Rendered.dng'
            second = folder / 'updated_Rendered.dng'
            self.assertEqual(raw_page(second), (LINEAR_RAW, 1, (160, 140)))
            with tifffile.TiffFile(first) as baseline, tifffile.TiffFile(second) as actual:
                np.testing.assert_array_equal(baseline.pages[0].pages[0].asarray(), actual.pages[0].pages[0].asarray())
            self.assertEqual(tifffile.imread(folder / 'updated_Rendered.tif').shape[:2], (88, 100))
            np.testing.assert_array_equal(tifffile.imread(folder / 'original_Rendered.tif'), load_photo(source).image)


if __name__ == '__main__':
    unittest.main()
