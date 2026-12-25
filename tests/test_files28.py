"""QA 2026-12-25, import: photo files other programs make that this one refused, read slowly or showed wrongly,
and what the user is told about a file that cannot be read."""
import ast
from concurrent.futures import CancelledError
import errno
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import process_time
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PIL.TiffImagePlugin import IFDRational  # noqa: E402
import tifffile  # noqa: E402

from tone_relay import failures, imaging  # noqa: E402
from tone_relay.exports import _png_chunk  # noqa: E402
from tone_relay.export_metadata import read_metadata  # noqa: E402
from tone_relay.imaging import load_photo, quick_preview, thumbnail_photo  # noqa: E402
from tone_relay.shortcuts import photo_info  # noqa: E402


def profile(space, tags):
    """A minimal ICC profile (version 2.4, D50)."""
    def padded(data):
        return data + b'\0' * (-len(data) % 4)
    white = b'XYZ \0\0\0\0' + struct.pack('>3i', 63190, 65536, 54061)
    entries = [(b'desc', padded(b'desc\0\0\0\0' + struct.pack('>I', 5) + b'test\0' + b'\0' * 78)),
               (b'cprt', b'text\0\0\0\0test\0\0\0\0'), (b'wtpt', white), *tags]
    offset, table, body = 132 + 12 * len(entries), struct.pack('>I', len(entries)), b''
    for name, data in entries:
        table += struct.pack('>4s2I', name, offset + len(body), len(data))
        body += data
    head = (struct.pack('>I4sI4s4s4s', 128 + len(table) + len(body), b'test', 0x02400000, b'mntr', space, b'XYZ ')
            + struct.pack('>6H', 2026, 1, 1, 0, 0, 0) + b'acsp' + b'\0' * 28 + struct.pack('>3i', 63190, 65536, 54061))
    return head.ljust(128, b'\0') + table + body


def gamma(value):
    return b'curv\0\0\0\0' + struct.pack('>IH', 1, round(value * 256)) + b'\0\0'


def xyz(*values):
    return b'XYZ \0\0\0\0' + struct.pack('>3i', *(round(value * 65536) for value in values))


GRAY = profile(b'GRAY', [(b'kTRC', gamma(1.8))])
ADOBE = profile(b'RGB ', [(b'rXYZ', xyz(.60974, .31111, .01947)), (b'gXYZ', xyz(.20528, .62567, .06087)),
                          (b'bXYZ', xyz(.14919, .06322, .74457)), *((name, gamma(563 / 256)) for name in
                                                                    (b'rTRC', b'gTRC', b'bTRC'))])


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()


class HighBitPng(Folder):
    def test_every_kind_keeps_its_samples_and_does_not_take_a_minute(self):
        image = np.random.default_rng(1).integers(0, 65536, (1500, 2000, 3), np.uint16)
        path = self.folder / 'rgb.png'
        cv2.imwrite(str(path), image[..., ::-1])
        began = process_time()
        self.assertTrue(np.array_equal(load_photo(path).image, image))
        self.assertLess(process_time() - began, 1.)             # about 3 s in Python (24 MP on a busy machine: 55 s)
        for name, data, expected in (
                ('gray.png', image[..., 0], image[..., [0, 0, 0]]),
                ('alpha.png', np.dstack([image[..., ::-1], image[..., 0]]), image)):
            cv2.imwrite(str(self.folder / name), data)
            self.assertTrue(np.array_equal(load_photo(self.folder / name).image, expected), name)

    def test_a_damaged_one_is_refused(self):
        path = self.folder / 'a.png'
        cv2.imwrite(str(path), np.random.default_rng(1).integers(0, 65536, (90, 140, 3), np.uint16))
        path.write_bytes(path.read_bytes()[:20000])
        with self.assertRaisesRegex(ValueError, '「a.png」無法讀取'):
            load_photo(path)


class Profiles(Folder):
    def test_a_gray_photo_in_a_gray_space_opens_with_its_tones(self):
        ramp = np.linspace(0, 65535, 256).astype(np.uint16)[None].repeat(20, 0)
        linear = (ramp[0] / 65535) ** 1.8
        wanted = np.where(linear <= .0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - .055) * 65535
        tifffile.imwrite(self.folder / 'g16.tif', ramp, photometric='minisblack', iccprofile=GRAY)
        tifffile.imwrite(self.folder / 'g8.tif', (ramp >> 8).astype(np.uint8), photometric='minisblack', iccprofile=GRAY)
        cv2.imwrite(str(self.folder / 'g.png'), ramp)
        data = (self.folder / 'g.png').read_bytes()
        (self.folder / 'g.png').write_bytes(data[:33] + _png_chunk(b'iCCP', b'g\0\0' + zlib.compress(GRAY)) + data[33:])
        for name, room in (('g16.tif', 40), ('g.png', 40), ('g8.tif', 400)):
            image = load_photo(self.folder / name).image
            self.assertLess(np.abs(image[0, :, 1].astype(float) - wanted).max(), room, name)
            self.assertTrue((image[..., 0] == image[..., 2]).all())

    def test_junk_in_place_of_a_profile_does_not_close_the_photo(self):
        image = Image.new('RGB', (60, 40), (200, 90, 40))
        for junk in (b'not a profile at all', b'\0' * 500, ADOBE[:200]):
            image.save(self.folder / 'a.jpg', quality=100, subsampling=0, icc_profile=junk)
            self.assertLess(np.abs(load_photo(self.folder / 'a.jpg').image[20, 20] / 257 - (200, 90, 40)).max(), 2)


class Thumbnails(Folder):
    def close(self, small, photo, room=3.):
        whole = photo.astype(float)
        self.assertLess(np.abs(small.reshape(-1, 3).astype(float).mean(axis=0) / (257 if small.dtype == np.uint16 else 1)
                               - whole.reshape(-1, 3).mean(axis=0) / 257).max(), room)

    def test_16_bit_gray_is_not_white(self):
        ramp = np.linspace(0, 65535, 300).astype(np.uint16)[None].repeat(200, 0)
        tifffile.imwrite(self.folder / 'a.tif', ramp, photometric='minisblack')
        cv2.imwrite(str(self.folder / 'a.png'), ramp)
        for name in ('a.tif', 'a.png'):
            self.close(thumbnail_photo(self.folder / name, 168), load_photo(self.folder / name).image)

    def test_planar_tiff(self):
        image = np.random.default_rng(1).integers(0, 65536, (200, 300, 3), np.uint16) // np.uint16([1, 4, 16])
        tifffile.imwrite(self.folder / 'a.tif', np.moveaxis(image, -1, 0), photometric='rgb', planarconfig='separate')
        self.close(thumbnail_photo(self.folder / 'a.tif', 168), image)

    def test_a_wide_colour_space_is_followed(self):
        Image.new('RGB', (600, 400), (60, 200, 60)).save(self.folder / 'a.jpg', quality=95, icc_profile=ADOBE)
        photo = load_photo(self.folder / 'a.jpg').image
        self.assertLess(photo[0, 0, 0] / 257, 5)                # Adobe RGB's green is outside sRGB
        self.close(thumbnail_photo(self.folder / 'a.jpg', 168), photo)
        self.close(quick_preview(self.folder / 'a.jpg', 300), photo)


class Reasons(Folder):
    def reason(self, name, data):
        (self.folder / name).write_bytes(data)
        with self.assertRaises(ValueError) as caught:
            load_photo(self.folder / name)
        return str(caught.exception)

    def test_a_file_that_cannot_be_read_says_why(self):
        jpeg = self.folder / 'x.jpg'
        Image.new('RGB', (80, 60)).save(jpeg)
        whole = jpeg.read_bytes()
        for ending in ('jpg', 'png', 'tif', 'webp', 'heic', 'hif', 'raf', 'dng', 'cr3'):
            self.assertEqual(self.reason(f'空.{ending}', b''), f'「空.{ending}」是空的檔案，可能是複製或下載沒有完成。')
            text = self.reason(f'亂.{ending}', bytes(range(200)) * 50)
            self.assertRegex(text, '^「亂.*」無法讀取：檔案不完整、已損壞，或是不支援的格式。')
            self.assertNotIn(str(self.folder), text)
            self.assertNotIn("b'", text)
        self.assertIn('不完整', self.reason('a.jpg', whole[:len(whole) * 2 // 3]))
        for ending in ('heic', 'tif', 'raf', 'dng'):
            self.assertEqual(self.reason(f'IMG.{ending}', whole),
                             f'「IMG.{ending}」的內容是 JPEG，和副檔名不符。請把副檔名改成 .jpg 再開啟。')
        with self.assertRaisesRegex(ValueError, '找不到「gone.jpg」'):
            load_photo(self.folder / 'gone.jpg')

    def test_a_raw_file_that_was_not_copied_to_its_end_is_not_developed(self):
        # LibRaw made a black or a noisy frame of it, and the repair of its "hot pixels" took 5 GB.
        path = self.folder / 'a.arw'
        tifffile.imwrite(path, np.zeros((400, 600), np.uint16), photometric=32803, tile=(64, 64),
                         extratags=[(33421, 'H', 2, (2, 2), True), (33422, 'B', 4, (0, 1, 1, 2), True)])
        whole = path.read_bytes()
        imaging._check_whole(path)
        with patch.object(imaging, '_read_raw', side_effect=AssertionError('developed')):
            path.write_bytes(whole[:len(whole) // 3])
            with self.assertRaisesRegex(ValueError, '「a.arw」無法讀取：檔案不完整'):
                load_photo(path)

    def test_our_own_words_and_a_cancel_pass_unchanged(self):
        with self.assertRaisesRegex(ValueError, '^暫不支援 .gif。$'):
            load_photo(self.folder / 'a.gif')
        Image.new('RGB', (80, 60)).save(self.folder / 'a.jpg')
        with patch.object(imaging, '_read_pillow', side_effect=CancelledError('stop')), self.assertRaises(CancelledError):
            load_photo(self.folder / 'a.jpg')

    def test_writing(self):
        self.assertIn('磁碟空間不足', failures.describe(OSError(28, 'No space left on device', '/x/a.tif')))
        self.assertIn('磁碟空間不足', failures.describe(OSError('131328 requested and 976 written')))
        self.assertIn('同名檔案已存在', failures.describe(FileExistsError(17, 'File exists', '/x/a.tif')))
        self.assertIn('「a.tif」的權限', failures.describe(PermissionError(13, 'Permission denied', '/x/a.tif')))
        self.assertEqual(failures.describe(ValueError('請輸入匯出檔名。')), '請輸入匯出檔名。')
        self.assertEqual(failures.describe(RuntimeError()), 'RuntimeError')

    def test_a_200_mp_phone_photo_is_not_refused(self):
        with patch.object(Image, 'MAX_IMAGE_PIXELS', Image.MAX_IMAGE_PIXELS):
            self.assertGreaterEqual(2 * Image.MAX_IMAGE_PIXELS, 16320 * 12240 * 2)

    def test_windows_errors(self):
        def windows(number, code):
            error = OSError(code, 'x', 'C:/照片/a.tif')
            error.winerror = number                 # (only Windows sets it)
            return failures.describe(error)
        for number, code, words in ((112, 28, '磁碟空間不足'), (39, 22, '磁碟空間不足'), (206, 2, '路徑太長'),
                                    (1326, 13, '網路連線'), (32, 13, '正被其他程式使用'), (2, 2, '找不到「a.tif」')):
            self.assertIn(words, windows(number, code))

    def test_every_sentence_is_translated(self):
        catalog = json.loads(Path(failures.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        from tone_relay import i18n
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        path = self.folder / 'a.jpg'
        path.write_bytes(b'x')
        texts = [failures.describe(OSError(code, 'x', '/x/a.tif')) for code in (
            errno.ENOSPC, errno.EEXIST, errno.ENOENT, errno.EACCES, errno.EROFS, errno.ENAMETOOLONG, errno.EIO)]
        texts += [failures.unreadable(path, OSError('bad')), failures.describe(MemoryError())]
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in texts:
                for shown in (text, f'顯影匯出 · {text}'):
                    self.assertNotEqual(i18n.tr(shown), shown)
                    if language == 'en':
                        self.assertFalse(failures.HAN.search(i18n.tr(shown)), i18n.tr(shown))
        self.assertTrue(catalog)


class Texts(unittest.TestCase):
    """In English and Simplified Chinese an export, a batch, an XMP or a LUT said everything after its start in
    Traditional Chinese: 95 messages had no translation."""

    def test_every_message_of_import_and_export_is_translated(self):
        from tone_relay import i18n
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        i18n.set_language('en')
        left = []
        for name in ('exports.py', 'batch.py', 'adobe.py', 'lut_input.py', 'lr_profile.py', 'export_simple.py',
                     'output_dialog.py', 'output_finish.py', 'copy_settings.py'):
            tree = ast.parse(Path(failures.__file__).with_name(name).read_text(encoding='utf-8'))
            skip = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}        # docstrings
            skip |= {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
                    text = node.value
                elif isinstance(node, ast.JoinedStr):
                    text = ''.join(part.value if isinstance(part, ast.Constant) else '7' for part in node.values)
                else:
                    continue
                if text.endswith('\n'):         # (its second line comes from another program)
                    text += 'x'
                if failures.HAN.search(i18n.tr(text)):
                    left.append((name, node.lineno, text))
        self.assertEqual(left, [])
        for text in ('3 / 8 張已完成，共匯出 3 個檔案', '2 張有格式或處理錯誤，詳情可展開查看。', '批次匯出完成 · 3 張',
                     '已匯出 3 個檔案', '顯影匯出 · 影像超出 PSD 尺寸限制，可改用 TIFF。', '資料夾共 5 張照片'):
            self.assertFalse(failures.HAN.search(i18n.tr(text)), i18n.tr(text))


class Metadata(Folder):
    """The capture data of HEIF photos and of RAW files Pillow does not open: an export with "keep capture data" lost
    it, and the photo's information showed the name only."""

    def exif(self):
        data = Image.Exif()
        data[0x010F], data[0x0110] = 'SONY', 'ILCE-7RM5'
        detail = data.get_ifd(0x8769)
        detail[0xA434], detail[0x920A], detail[0x829D], detail[0x829A], detail[0x8827] = (
            'FE 50mm F1.2 GM', IFDRational(50), IFDRational(3, 2), IFDRational(1, 125), 400)
        detail[0x9003] = '2026:12:15 21:17:56'
        return data

    def check(self, path):
        root, capture, _ = read_metadata(path)
        self.assertEqual((root[271], root[272], capture[42036], capture[34855], capture[36867]),
                         ('SONY', 'ILCE-7RM5', 'FE 50mm F1.2 GM', 400, '2026:12:15 21:17:56'))
        self.assertAlmostEqual(float(capture[33434]), 1 / 125, 5)
        info = photo_info(path)
        self.assertEqual((info['camera'], info['lens'], info['focal'], info['aperture'], info['shutter'], info['iso'],
                          info['date']), ('SONY ILCE-7RM5', 'FE 50mm F1.2 GM', '50 mm', 'f/1.5', '1/125 s', 'ISO 400',
                                          '2026:12:15 21:17:56'))

    def test_heif(self):
        import pillow_heif
        picture = pillow_heif.from_pillow(Image.new('RGB', (64, 48), (90, 120, 60)))
        picture.save(self.folder / 'a.heic', exif=self.exif().tobytes())
        self.check(self.folder / 'a.heic')
        pillow_heif.from_pillow(Image.new('RGB', (64, 48))).save(self.folder / 'b.heic')
        self.assertEqual((read_metadata(self.folder / 'b.heic'), photo_info(self.folder / 'b.heic')), (({}, {}, {}), {}))
        (self.folder / 'c.heic').write_bytes(b'nothing')
        self.assertEqual((read_metadata(self.folder / 'c.heic'), photo_info(self.folder / 'c.heic')), (({}, {}, {}), {}))

    def test_a_raw_file_pillow_does_not_open(self):
        path = self.folder / 'a.arw'
        path.write_bytes(self.exif().tobytes()[6:])         # an EXIF block is a small TIFF
        with patch.object(Image, 'open', side_effect=Image.UnidentifiedImageError('no')):
            self.check(path)

    def test_the_maker_is_not_named_twice(self):
        for make, model, shown in (('Canon', 'Canon EOS 70D', 'Canon EOS 70D'), ('NIKON CORPORATION', 'NIKON Z 8', 'NIKON Z 8'),
                                   ('FUJIFILM', 'X-T5', 'FUJIFILM X-T5'), ('', 'X100', 'X100')):
            data = Image.Exif()
            if make:
                data[0x010F] = make
            data[0x0110] = model
            Image.new('RGB', (8, 8)).save(self.folder / 'm.jpg', exif=data)
            self.assertEqual(photo_info(self.folder / 'm.jpg')['camera'], shown)


if __name__ == '__main__':
    unittest.main()
