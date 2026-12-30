"""Studio 2.4 beta.3: camera HEIF/HIF thumbnails from the embedded JPEG instead of a full HEVC decode."""
import io
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest

import numpy as np
from PIL import Image
import pillow_heif

from tone_relay import heif_thumb
from tone_relay.imaging import load_photo, thumbnail_photo

QA = Path(os.environ.get('TR_RAW_QA', ''))


def exif_with_thumbnail(jpeg):
    """A little-endian TIFF/EXIF block with an empty IFD0 and an IFD1 pointing at `jpeg`."""
    ifd0 = 8
    ifd1 = ifd0 + 2 + 4
    data_at = ifd1 + 2 + 2 * 12 + 4
    tiff = bytearray(b'II*\x00' + struct.pack('<I', ifd0))
    tiff += struct.pack('<H', 0) + struct.pack('<I', ifd1)
    tiff += struct.pack('<H', 2)
    tiff += struct.pack('<HHII', 0x0201, 4, 1, data_at)
    tiff += struct.pack('<HHII', 0x0202, 4, 1, len(jpeg))
    tiff += struct.pack('<I', 0)
    tiff += jpeg
    return struct.pack('>I', 0) + bytes(tiff)


class HeifThumbnailTests(unittest.TestCase):
    def test_exif_ifd1_thumbnail(self):
        buffer = io.BytesIO()
        Image.new('RGB', (160, 120), (200, 30, 30)).save(buffer, 'JPEG')
        jpeg = heif_thumb._exif_thumbnail(exif_with_thumbnail(buffer.getvalue()))
        self.assertEqual(jpeg, buffer.getvalue())
        self.assertIsNone(heif_thumb._exif_thumbnail(b'\x00\x00\x00\x00II*\x00\x08\x00\x00\x00\x00\x00\x00\x00\x00\x00'))

    def test_item_table_of_an_encoded_heif(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'x.heif'
            image = np.zeros((240, 360, 3), np.uint8)
            image[:, :180] = (240, 200, 40)
            heif = pillow_heif.from_bytes('RGB', (360, 240), image.tobytes())
            heif.save(path, quality=80)
            info = heif_thumb.parse(path)
            primary = info['primary']
            self.assertEqual(info['types'][primary], 'hvc1')
            self.assertIn(primary, info['iloc'])
            # No JPEG preview inside: the caller falls back to the verified decoder.
            self.assertIsNone(heif_thumb.jpeg_thumbnail(path, (360, 240)))
            thumb = thumbnail_photo(path, 168)
            self.assertEqual(thumb.dtype, np.uint16)
            self.assertEqual(max(thumb.shape[:2]), 168)
            self.assertGreater(int(thumb[56, 20, 0]), int(thumb[56, 150, 0]) + 20000)   # left half is the bright one

    def test_not_heif(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'x.heif'
            path.write_bytes(b'\x00\x00\x00\x08junk' * 4)
            self.assertIsNone(heif_thumb.parse(path))

    @unittest.skipUnless((QA / 'cat.hif').is_file(), 'needs TR_RAW_QA/cat.hif (scripts/fetch_raw_qa.py)')
    def test_camera_hif_uses_embedded_jpeg(self):
        path = QA / 'cat.hif'
        started = perf_counter()
        thumb = thumbnail_photo(path, 168)
        fast = perf_counter() - started
        started = perf_counter()                              # (the first reading also loads modules and the file from the disk: .13 to
        thumbnail_photo(path, 168)                            # .61 s of nothing that is asked here, against .001 s for the second)
        fast = min(fast, perf_counter() - started)
        self.assertEqual(thumb.shape, (107, 160, 3))          # 160x120 preview, letterbox removed (3:2)
        started = perf_counter()
        full = load_photo(path, 160).image
        decoded = perf_counter() - started
        reference = np.asarray(Image.fromarray((full >> 8).astype(np.uint8)).resize((160, 107), Image.Resampling.BILINEAR))
        error = np.abs(reference.astype(int) - (thumb >> 8).astype(int)).mean()
        self.assertLess(error, 22, error)                     # same picture and orientation as the decoded primary
        # A quarter of a second, or on a slow machine well under the decode it stands in for (macos-15-intel,
        # run 51603162865: 0.29 s).
        self.assertLess(fast, max(.25, decoded * .5), (fast, decoded))


if __name__ == '__main__':
    unittest.main()
