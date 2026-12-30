"""How a photo was taken (3.2): `capture_info`, and the two places that show or carry it on: the information of a photo
(key I) and the metadata of an export. The files are built here, box by box, with the numbers the cameras write; the
samples named in TR_RAW_NEW and TR_RAW_QA are read as well where they are at hand, against what ExifTool 13.71 says."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from unittest.mock import patch

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tone_relay import capture_info  # noqa: E402
from tone_relay.export_metadata import embed_export_metadata, read_metadata  # noqa: E402
from tone_relay.adobe import rendered_packet  # noqa: E402
from tone_relay.shortcuts import photo_info  # noqa: E402

ASCII, SHORT, LONG, RATIO, UNDEFINED, SIGNED, LONG_SIGNED, SIGNED_RATIO = 2, 3, 4, 5, 7, 8, 9, 10
SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 8: 2, 9: 4, 10: 8}


def packed(order, kind, values):
    if kind in (ASCII, UNDEFINED, 1):
        return values.encode('latin-1') + b'\0' if isinstance(values, str) else bytes(values)
    values = values if isinstance(values, (tuple, list)) else (values,)
    letter = {SHORT: 'H', LONG: 'I', RATIO: 'I', SIGNED: 'h', LONG_SIGNED: 'i', SIGNED_RATIO: 'i'}[kind]
    return struct.pack(f'{order}{len(values)}{letter}', *values)


def directory(entries, at, order='<', below=()):
    """The bytes of a directory that begins at `at` of its TIFF: `entries` {tag: (kind, values)}; `below` {tag: a
    function that gives the bytes of what the tag points to, from the place it is given}."""
    below = dict(below)
    count = len(entries) + len(below)
    end = at + 2 + 12 * count + 4
    lines, extra = [], b''
    for tag in sorted([*entries, *below]):
        if tag in below:
            place = end + len(extra)
            extra += below[tag](place)
            lines.append(struct.pack(order + 'HHII', tag, LONG, 1, place))
            continue
        kind, values = entries[tag]
        data = packed(order, kind, values)
        line = struct.pack(order + 'HHI', tag, kind, len(data) // SIZES[kind])
        if len(data) <= 4:
            lines.append(line + data.ljust(4, b'\0'))
        else:
            lines.append(line + struct.pack(order + 'I', end + len(extra)))
            extra += data + b'\0' * (len(data) % 2)
    return struct.pack(order + 'H', count) + b''.join(lines) + b'\0' * 4 + extra


SHOT = {33434: (RATIO, (1, 250)), 33437: (RATIO, (28, 10)), 34855: (SHORT, 400), 36867: (ASCII, '2026:12:15 21:17:56'),
        36868: (ASCII, '2026:12:15 21:17:56'), 37380: (SIGNED_RATIO, (-1, 3)), 37386: (RATIO, (35, 1))}


def tiff(make, model, exif=None, first=None, note=None, magic=b'II*\0'):
    """A TIFF with the camera's name, an EXIF directory and a maker's note (a function of its place), as a RAW has it."""
    order = '<' if magic[:2] == b'II' else '>'
    exif = SHOT if exif is None else exif

    def detail(at):
        if note is None:
            return directory(exif, at, order)
        size = len(directory({**exif, 37500: (UNDEFINED, b'\0' * 8)}, at, order)) - 8
        # (the note comes last, so that its place is known before it is made)
        body = note(at + size)
        data = directory({**exif, 37500: (UNDEFINED, body)}, at, order)
        return data
    entries = {271: (ASCII, make), 272: (ASCII, model), **(first or {})}
    return magic + struct.pack(order + 'I', 8) + directory(entries, 8, order, {34665: detail})


def _smallest():
    data = BytesIO()
    Image.new('RGB', (8, 8), (90, 120, 60)).save(data, 'JPEG')
    return data.getvalue()


PICTURE = _smallest()


def jpeg_of(block):
    return b'\xff\xd8\xff\xe1' + struct.pack('>H', len(block) + 8) + b'Exif\0\0' + block + PICTURE[2:]


def raf_of(jpeg, model='X-T5'):
    return b'FUJIFILMCCD-RAW 0201FF159501'.ljust(28, b'\0') + model.encode().ljust(56, b'\0') + struct.pack('>2I', 160, len(jpeg)).ljust(76, b'\0') + jpeg


def box(kind, *parts):
    return struct.pack('>I4s', 8 + sum(map(len, parts)), kind) + b''.join(parts)


def cr3(model='Canon EOS R6 Mark III', exif=None, note=None):
    parts = [box(b'CMT1', b'II*\0\x08\0\0\0' + directory({271: (ASCII, 'Canon'), 272: (ASCII, model)}, 8)),
             box(b'CMT2', b'II*\0\x08\0\0\0' + directory(SHOT if exif is None else exif, 8)),
             box(b'CMT3', b'II*\0\x08\0\0\0' + directory(note or {1: (SHORT, 0)}, 8))]
    return box(b'ftyp', b'crx \0\0\0\1crx isom') + box(b'moov', box(b'uuid', b'\0' * 16, *parts))


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def read(self, name, data):
        return capture_info.read(self.file(name, data))


class Formats(Folder):
    def whole(self, info, make='Canon', model='Canon EOS R6 Mark III', lens='RF50mm F1.4 L VCM'):
        self.assertEqual((info.make, info.model, info.lens), (make, model, lens))
        self.assertEqual((info.iso, info.focal, info.aperture, info.shutter), (400, 35., 2.8, .004))
        self.assertAlmostEqual(info.bias, -1 / 3)
        self.assertEqual(info.taken, datetime(2026, 12, 15, 21, 17, 56))
        self.assertTrue(info.known)

    def test_a_canon_cr3(self):
        """Nothing was read from any of them: Pillow, tifffile and LibRaw's preview all came without the EXIF."""
        named = {**SHOT, 42036: (ASCII, 'RF50mm F1.4 L VCM')}
        self.whole(self.read('a.CR3', cr3(exif=named)))
        self.whole(self.read('b.CR3', cr3(note={0x0095: (ASCII, 'RF50mm F1.4 L VCM')})))     # by the maker's note alone
        info = photo_info(self.file('c.CR3', cr3(exif=named)))
        self.assertEqual(info, {'camera': 'Canon EOS R6 Mark III', 'lens': 'RF50mm F1.4 L VCM', 'date': '2026:12:15 21:17:56',
                                'focal': '35 mm', 'aperture': 'f/2.8', 'shutter': '1/250 s', 'iso': 'ISO 400'})
        root, capture, _ = read_metadata(self.folder / 'c.CR3')
        self.assertEqual((root[272], capture[34855], capture[36867], capture[42036]),
                         ('Canon EOS R6 Mark III', 400, '2026:12:15 21:17:56', 'RF50mm F1.4 L VCM'))

    def test_a_panasonic_rw2(self):
        """The ISO stands in the RW2's own directory, the lens in the JPEG inside; either was missing."""
        note = lambda at: b'Panasonic\0\0\0' + directory({0x51: (ASCII, 'LUMIX S 24-60/F2.8      ')}, at + 12)
        plain = {tag: value for tag, value in SHOT.items() if tag != 34855}
        for name, first, iso in (('a.rw2', {0x17: (SHORT, 400)}, 400), ('b.rw2', {0x17: (SHORT, 65535), 0x37: (LONG, 204800)}, 204800)):
            jpeg = jpeg_of(tiff('Panasonic', 'DC-S1M2', plain, note=note))
            path = self.file(name, tiff('Panasonic', 'DC-S1M2', plain, {**first, 0x2E: (UNDEFINED, jpeg)}, magic=b'IIU\0'))
            info = capture_info.read(path)
            self.assertEqual((info.iso, info.lens, info.fixed_lens), (iso, 'LUMIX S 24-60/F2.8', False))
            self.assertEqual((photo_info(path)['iso'], photo_info(path)['lens']), (f'ISO {iso}', 'LUMIX S 24-60/F2.8'))
            self.assertEqual(read_metadata(path)[1][42036], 'LUMIX S 24-60/F2.8')

    def test_jpeg_raf_heif_png_webp_mrw_x3f(self):
        block = tiff('FUJIFILM', 'X-T5', {**SHOT, 42036: (ASCII, 'XF33mmF1.4')})
        fuji = {'make': 'FUJIFILM', 'model': 'X-T5', 'lens': 'XF33mmF1.4'}
        self.whole(self.read('a.jpg', jpeg_of(block)), **fuji)
        self.whole(self.read('a.RAF', raf_of(jpeg_of(block))), **fuji)
        picture = Image.new('RGB', (64, 48), (90, 120, 60))
        for name, options in (('a.png', {}), ('a.webp', {'quality': 50})):
            picture.save(self.folder / name, exif=b'Exif\0\0' + block, **options)
            self.whole(capture_info.read(self.folder / name), **fuji)
        import pillow_heif
        pillow_heif.from_pillow(picture).save(self.folder / 'a.hif', exif=b'Exif\0\0' + block)
        self.whole(capture_info.read(self.folder / 'a.hif'), **fuji)
        self.whole(self.read('a.mrw', b'\0MRM' + b'\0' * 4 + b'\0PRD\0\0\0\2ab\0TTW' + struct.pack('>I', len(block)) + block), **fuji)
        body = b'FOVb'.ljust(64, b'\0') + b'SECi'.ljust(28, b'\0') + jpeg_of(block)
        listed = b'SECd\0\0\2\0' + struct.pack('<III4s', 1, 64, len(body) - 64, b'IMA2')
        self.whole(self.read('a.x3f', body + listed + struct.pack('<I', len(body))), **fuji)

    def test_an_old_png_with_the_profile_as_text(self):
        from PIL.PngImagePlugin import PngInfo
        block = b'Exif\0\0' + tiff('FUJIFILM', 'X-T5', {**SHOT, 42036: (ASCII, 'XF33mmF1.4')})
        text = PngInfo()
        text.add_text('Raw profile type exif', f'\nexif\n{len(block):8}\n{block.hex()}\n', zip=True)
        Image.new('RGB', (8, 8)).save(self.folder / 'a.png', pnginfo=text)
        self.whole(capture_info.read(self.folder / 'a.png'), 'FUJIFILM', 'X-T5', 'XF33mmF1.4')

    def test_a_raf_without_its_jpeg_still_names_the_camera(self):
        info = self.read('a.RAF', raf_of(b'nothing'))
        self.assertEqual((info.camera, info.fixed_lens, info.iso, info.known), ('FUJIFILM X-T5', False, None, True))

    def test_the_date(self):
        part = {**SHOT, 37521: (ASCII, '25')}
        self.assertEqual(self.read('a.jpg', jpeg_of(tiff('SONY', 'ILCE-1', part))).taken, datetime(2026, 12, 15, 21, 17, 56, 250000))
        only = {tag: value for tag, value in SHOT.items() if tag not in (36867, 36868)}
        self.assertEqual(self.read('b.jpg', jpeg_of(tiff('SONY', 'ILCE-1', only, {306: (ASCII, '2020:01:02 03:04:05')}))).taken,
                         datetime(2020, 1, 2, 3, 4, 5))
        for never in ('0000:00:00 00:00:00', '    :  :     :  :  ', '2026:13:40 99:00:00', ''):
            self.assertIsNone(self.read('c.jpg', jpeg_of(tiff('SONY', 'ILCE-1', {**only, 36867: (ASCII, never)}))).taken, never)


class Lens(Folder):
    def lens(self, make, model, note, exif=None, **more):
        return self.read('a.jpg', jpeg_of(tiff(make, model, exif, note=note, **more))).lens

    def test_from_the_makers_notes(self):
        nikon = lambda entries: lambda at: b'Nikon\0\2\x10\0\0' + b'II*\0\x08\0\0\0' + directory(entries, 8)
        self.assertEqual(self.lens('NIKON CORPORATION', 'NIKON D70', nikon({0x84: (RATIO, (180, 10, 700, 10, 35, 10, 45, 10))})),
                         '18-70mm f/3.5-4.5')
        self.assertEqual(self.lens('NIKON CORPORATION', 'NIKON D2Hs', nikon({0x84: (RATIO, (50, 1, 50, 1, 18, 10, 18, 10))})), '50mm f/1.8')
        self.assertIsNone(self.lens('NIKON CORPORATION', 'NIKON D70', nikon({0x84: (RATIO, (0, 1, 0, 1, 0, 1, 0, 0))})))
        sony = lambda data: lambda at: b'SONY DSC \0\0\0' + directory({0xB02A: (UNDEFINED, data)}, at + 12)
        self.assertEqual(self.lens('SONY', 'NEX-5', sony(bytes.fromhex('0300180055355600'))), '18-55mm f/3.5-5.6')
        self.assertEqual(self.lens('SONY', 'ILCE-7S', sony(bytes.fromhex('0200500000120000'))), '50mm f/1.2')
        self.assertEqual(self.lens('SONY', 'DSLR-A900', sony(bytes.fromhex('00050000008000a2'))), '500mm f/8')
        self.assertIsNone(self.lens('SONY', 'ILCE-7S', sony(b'\0' * 8)))
        fuji = lambda at: b'FUJIFILM\x0c\0\0\0' + directory({0x1404: (RATIO, (28, 1)), 0x1405: (RATIO, (70, 1)), 0x1406: (RATIO, (28, 10)),
                                                            0x1407: (RATIO, (28, 10))}, 12)
        self.assertEqual(self.lens('FUJIFILM', 'FinePix S5Pro', fuji), '28-70mm f/2.8')
        settings = [0] * 46
        settings[23:26] = 55, 18, 1
        self.assertEqual(self.lens('Canon', 'Canon EOS 350D DIGITAL', lambda at: directory({1: (SHORT, settings)}, at)), '18-55mm')
        kit = lambda at: directory({0x203: (ASCII, 'OLYMPUS M.17mm F1.2'), 0x207: (SHORT, 17), 0x208: (SHORT, 17)}, at)
        olympus = lambda at: b'OLYMPUS\0II\3\0' + directory({}, 12, below={0x2010: kit})
        self.assertEqual(self.lens('OLYMPUS CORPORATION', 'E-M1', olympus), 'OLYMPUS M.17mm F1.2')
        first = lambda at: b'OLYMP\0\1\0' + directory({}, at + 8, below={0x2010: lambda place: directory(
            {0x205: (SHORT, 760), 0x206: (SHORT, 925), 0x207: (SHORT, 14), 0x208: (SHORT, 54)}, place)})
        self.assertEqual(self.lens('OLYMPUS CORPORATION', 'E-1', first), '14-54mm f/2.8-3.5')
        small = b'\0' * 12 + b'smc PENTAX 8.5mm F1.9 AL [IF]'.ljust(30, b'\0') + b'8.5mmF1.9'.ljust(20, b'\0')
        self.assertEqual(self.lens('PENTAX', 'PENTAX Q', lambda at: b'PENTAX \0II' + directory({0x239: (UNDEFINED, small)}, 10)),
                         'smc PENTAX 8.5mm F1.9 AL [IF]')

    def test_from_the_range_and_from_a_converter(self):
        self.assertEqual(self.lens('Canon', 'Canon EOS M50', None, {**SHOT, 42034: (RATIO, (15, 1, 45, 1, 0, 0, 0, 0))}), '15-45mm')
        self.assertEqual(self.lens('NIKON CORPORATION', 'NIKON Z 8', None, {**SHOT, 42034: (RATIO, (24, 1, 120, 1, 4, 1, 4, 1))}), '24-120mm f/4')
        packet = b'<x:xmpmeta aux:LensInfo="180/10 550/10 0/0 0/0" aux:Lens="24.0-70.0 mm f/2.8"/>'
        head = {700: (1, packet + b' ' * 60000), 50706: (1, b'\1\4\0\0')}
        self.assertEqual(self.read('a.dng', tiff('NIKON CORPORATION', 'NIKON D700', None, head)).lens, '24.0-70.0 mm f/2.8')

    def test_no_lens_is_no_name(self):
        for nothing in ('----', '0.0 mm f/0.0', '0mm f/0', 'NO-LENS', 'N/A', '   ', 'None'):
            info = self.read('a.jpg', jpeg_of(tiff('SONY', 'ILCE-7M4', {**SHOT, 42036: (ASCII, nothing)})))
            self.assertEqual((info.lens, info.fixed_lens), (None, False), nothing)

    def test_whether_it_comes_off(self):
        fixed = (('FUJIFILM', 'X100VI'), ('FUJIFILM', 'X70'), ('FUJIFILM', 'X30'), ('FUJIFILM', 'X-S1'), ('FUJIFILM', 'GFX100RF'),
                 ('SONY', 'DSC-RX100M7'), ('SONY', 'ZV-1M2'), ('RICOH IMAGING COMPANY, LTD.', 'RICOH GR III'), ('RICOH', 'GR DIGITAL 4'),
                 ('Panasonic', 'DMC-LX100'), ('Panasonic', 'DC-TZ200'), ('Canon', 'Canon PowerShot V1'), ('LEICA CAMERA AG', 'LEICA Q3'),
                 ('Leica Camera AG', 'LEICA Q (Typ 116)'), ('LEICA', 'D-LUX 5'), ('NIKON', 'COOLPIX P1000'), ('OLYMPUS IMAGING CORP.', 'XZ-1'),
                 ('OM Digital Solutions', 'TG-7'), ('SIGMA', 'SIGMA DP2 Merrill'), ('Apple', 'iPhone 16 Pro'), ('FUJIFILM', 'FinePix F200EXR'))
        changes = (('FUJIFILM', 'X-T5'), ('FUJIFILM', 'X-S10'), ('FUJIFILM', 'X-S20'), ('FUJIFILM', 'X-E1'), ('FUJIFILM', 'GFX100S'),
                   ('FUJIFILM', 'FinePix S5Pro'), ('SONY', 'ILCE-7M5'), ('SONY', 'ZV-E10'), ('SONY', 'SLT-A99V'), ('Panasonic', 'DC-S9'),
                   ('Panasonic', 'DMC-GM1'), ('Panasonic', 'DC-GH7'), ('Canon', 'Canon EOS R5'), ('LEICA CAMERA AG', 'LEICA SL3'),
                   ('Leica Camera AG', 'LEICA M11'), ('NIKON CORPORATION', 'NIKON Z f'), ('NIKON CORPORATION', 'NIKON Df'),
                   ('OLYMPUS CORPORATION', 'E-M1MarkIII'), ('OLYMPUS IMAGING CORP.', 'E-P1'), ('OM Digital Solutions', 'OM-1'),
                   ('RICOH IMAGING COMPANY, LTD.', 'PENTAX K-3 Mark III'), ('PENTAX', 'PENTAX Q'), ('PENTAX', 'PENTAX 645D'),
                   ('SIGMA', 'SIGMA fp L'), ('Hasselblad', 'X2D 100C'), ('SAMSUNG', 'NX1'))
        for expected, cameras in ((True, fixed), (False, changes), (None, (('ACME', 'One'), ('', ''), ('RICOH', 'GXR')))):
            for make, model in cameras:
                self.assertIs(capture_info._is_fixed(make, model), expected, (make, model))

    def test_a_fixed_lens_without_a_name_stays_without(self):
        info = self.read('a.jpg', jpeg_of(tiff('Canon', 'Canon PowerShot V1', {**SHOT, 42034: (RATIO, (82, 10, 256, 10, 0, 0, 0, 0))})))
        self.assertEqual((info.lens, info.fixed_lens), (None, True))


class HighIso(Folder):
    def iso(self, make, model, exif, note=None):
        path = self.file('a.jpg', jpeg_of(tiff(make, model, {**SHOT, 34855: (SHORT, 65535), **exif}, note=note)))
        return capture_info.read(path).iso, photo_info(path)['iso'], path

    def test_the_tag_is_too_narrow(self):
        """65535 stands for all that is above; the information showed 'ISO 65535' for ISO 102400 and up."""
        for exif in ({34864: (SHORT, 2), 34866: (LONG, 409600)}, {34864: (SHORT, 1), 34865: (LONG, 409600)},
                     {34864: (SHORT, 3), 34867: (LONG, 409600), 34866: (LONG, 0)}, {34866: (LONG, 409600)}):
            self.assertEqual(self.iso('SONY', 'ILCE-7SM3', exif)[:2], (409600, 'ISO 409600'), exif)

    def test_from_the_makers_notes(self):
        nikon = lambda raw: lambda at: b'Nikon\0\2\x10\0\0' + b'II*\0\x08\0\0\0' + directory({0x25: (UNDEFINED, bytes([raw]) + b'\0' * 13)}, 8)
        self.assertEqual(self.iso('NIKON CORPORATION', 'NIKON D5', {}, nikon(240))[0], 3276800)
        self.assertEqual(self.iso('NIKON CORPORATION', 'NIKON D5', {}, nikon(184))[0], 128000)
        self.assertEqual(self.iso('NIKON CORPORATION', 'NIKON D5', {}, nikon(60))[0], 65535)      # (contradicts: the EXIF stays)
        canon = lambda at: directory({4: (SHORT, (0, 0, 480, 0))}, at)                           # 2^15 x 100 / 32
        self.assertEqual(self.iso('Canon', 'Canon EOS-1D Mark IV', {}, canon)[0], 102400)

    def test_a_missing_iso(self):
        exif = {tag: value for tag, value in SHOT.items() if tag != 34855}
        note = lambda at: b'Nikon\0\2\x10\0\0' + b'II*\0\x08\0\0\0' + directory({2: (SHORT, (0, 200))}, 8)
        self.assertEqual(self.read('a.jpg', jpeg_of(tiff('NIKON CORPORATION', 'NIKON D70', exif, note=note))).iso, 200)
        self.assertIsNone(self.read('b.jpg', jpeg_of(tiff('SONY', 'ILCE-1', exif))).iso)

    def test_an_export_says_it_the_way_exif_asks_for(self):
        path = self.iso('SONY', 'ILCE-7SM3', {34864: (SHORT, 2), 34866: (LONG, 409600)})[2]
        packet, exif, _ = embed_export_metadata(rendered_packet(), read_metadata(path), (30, 40))
        Image.new('RGB', (40, 30)).save(self.folder / 'out.jpg', exif=exif, xmp=packet)
        self.assertEqual(capture_info.read(self.folder / 'out.jpg').iso, 409600)
        self.assertIn(b'RecommendedExposureIndex="409600"', packet)
        with Image.open(self.folder / 'out.jpg') as picture:
            detail = picture.getexif().get_ifd(34665)
        self.assertEqual((detail[34855], detail[34864], detail[34866]), (65535, 2, 409600))


class Exports(Folder):
    def test_a_file_that_was_read_whole_keeps_its_values_word_for_word(self):
        """The fractions as the camera wrote them, the zero bias left out: what 3.1.0 carried on."""
        exif = {**SHOT, 33434: (RATIO, (10, 2500)), 37380: (SIGNED_RATIO, (0, 100)), 42035: (ASCII, 'SIGMA'), 42036: (ASCII, '----'),
                34864: (SHORT, 2), 34866: (LONG, 400)}
        path = self.file('a.jpg', jpeg_of(tiff('SONY', 'ILCE-7M4', exif, {315: (ASCII, 'Wei Lin')})))
        root, capture, texts = read_metadata(path)
        self.assertEqual(root, {271: 'SONY', 272: 'ILCE-7M4', 315: 'Wei Lin'})
        self.assertEqual({tag: str(value) if not isinstance(value, IFDRational) else (value.numerator, value.denominator)
                          for tag, value in capture.items()},
                         {33434: (10, 2500), 33437: (28, 10), 34855: '400', 36867: '2026:12:15 21:17:56', 36868: '2026:12:15 21:17:56',
                          37386: (35, 1), 42035: 'SIGMA', 42036: '----'})
        self.assertEqual(texts, {'creator': ('Wei Lin',)})

    def test_only_what_is_missing_is_added(self):
        note = lambda at: b'Nikon\0\2\x10\0\0' + b'II*\0\x08\0\0\0' + directory({0x84: (RATIO, (18, 1, 70, 1, 35, 10, 45, 10))}, 8)
        path = self.file('a.jpg', jpeg_of(tiff('NIKON CORPORATION', 'NIKON D70', None, note=note)))
        self.assertEqual(read_metadata(path)[1][42036], '18-70mm f/3.5-4.5')

    def test_the_raw_decoder_is_not_asked_for_a_file_that_says_it_itself(self):
        with patch('tone_relay.export_metadata.open_raw', side_effect=AssertionError('LibRaw')):
            self.assertEqual(read_metadata(self.file('a.CR3', cr3()))[1][34855], 400)
            self.assertEqual(read_metadata(self.file('a.RAF', raf_of(jpeg_of(tiff('FUJIFILM', 'X-T5', None, {315: (ASCII, 'Wei Lin')})))))[2],
                             {'creator': ('Wei Lin',)})


class Damage(Folder):
    def check(self, name, data, seconds=.5):
        path = self.file(name, data)
        began = perf_counter()
        info = capture_info.read(path)
        capture_info.tags(path)
        self.assertLess(perf_counter() - began, seconds, name)
        self.assertIsInstance(info, capture_info.CaptureInfo)
        return info

    def test_cut_short_anywhere(self):
        note = lambda at: b'Nikon\0\2\x10\0\0' + b'II*\0\x08\0\0\0' + directory({0x84: (RATIO, (18, 1, 70, 1, 35, 10, 45, 10))}, 8)
        for name, data in (('a.jpg', jpeg_of(tiff('NIKON', 'NIKON D70', note=note))), ('a.CR3', cr3()), ('a.nef', tiff('NIKON', 'NIKON D70', note=note)),
                           ('a.RAF', raf_of(jpeg_of(tiff('FUJIFILM', 'X-T5')))), ('a.rw2', tiff('Panasonic', 'DC-S5', magic=b'IIU\0'))):
            for length in range(0, len(data), 7):
                self.check(name, data[:length])

    def test_numbers_that_mean_nothing(self):
        zero = {33434: (RATIO, (1, 0)), 33437: (RATIO, (0, 0)), 34855: (SHORT, 0), 37380: (SIGNED_RATIO, (5, 0)), 37386: (RATIO, (0, 5)),
                42034: (RATIO, (0, 0) * 4)}
        info = self.check('a.jpg', jpeg_of(tiff('SONY', 'ILCE-1', zero)))
        self.assertEqual((info.iso, info.focal, info.aperture, info.shutter, info.bias, info.lens), (None,) * 6)
        self.assertEqual(photo_info(self.folder / 'a.jpg'), {'camera': 'SONY ILCE-1'})
        wild = {33434: (RATIO, (4294967295, 1)), 33437: (RATIO, (4294967295, 1)), 37380: (SIGNED_RATIO, (-2147483648, 1)),
                37386: (RATIO, (4294967295, 1)), 34855: (LONG, 4294967295)}
        info = self.check('b.jpg', jpeg_of(tiff('SONY', 'ILCE-1', wild)))
        self.assertEqual((info.iso, info.focal, info.aperture, info.shutter, info.bias), (None,) * 5)

    def test_directories_that_point_at_themselves_and_lengths_beyond_the_file(self):
        loop = directory({271: (ASCII, 'SONY'), 272: (ASCII, 'ILCE-1')}, 8, below={34665: lambda at: b''})
        data = bytearray(b'II*\0\x08\0\0\0' + loop)
        at = data.index(struct.pack('<HHI', 34665, LONG, 1)) + 8
        data[at:at + 4] = struct.pack('<I', 8)                      # EXIF is the first directory again
        self.assertEqual(self.check('a.arw', bytes(data)).camera, 'SONY ILCE-1')
        for kind in (ASCII, SHORT, RATIO, UNDEFINED):
            for count in (0xffffffff, 0x7fffffff, 1 << 20):
                broken = bytearray(tiff('SONY', 'ILCE-1', {**SHOT, 42036: (ASCII, 'A lens with a name')}))
                for tag in (42036, 33434, 37386):
                    for place in [i for i in range(8, len(broken) - 12) if broken[i:i + 2] == struct.pack('<H', tag)]:
                        broken[place + 2:place + 8] = struct.pack('<HI', kind, count)
                self.check('b.arw', bytes(broken))

    def test_boxes_and_segments_without_an_end(self):
        self.check('a.CR3', box(b'ftyp', b'crx \0\0\0\1crx isom') + struct.pack('>I4s', 0, b'moov') + box(b'free') * 200000)
        self.check('b.hif', box(b'ftyp', b'heic\0\0\0\0') + box(b'meta', b'\0' * 4, box(
            b'iinf', b'\1\0\0\0\xff\xff\xff\xff' + box(b'infe', b'\2\0\0\0\0\1\0\0mime') * 60000), box(
            b'iloc', b'\0\0\0\0\0\0\xff\xff' + b'\0\1\0\0\xff\xff' * 30000)))
        self.check('c.jpg', b'\xff\xd8' + b'\xff\xe2\0\2' * 300000)
        self.check('d.png', b'\x89PNG\r\n\x1a\n' + (struct.pack('>I4s', 0, b'tEXt') + b'\0' * 4) * 200000)
        import zlib
        bomb = b'Raw profile type exif\0\0' + zlib.compress(b'\nexif\n 9\n' + b'0' * (64 << 20))
        self.check('e.png', b'\x89PNG\r\n\x1a\n' + struct.pack('>I4s', len(bomb), b'zTXt') + bomb + b'\0' * 4)
        self.check('f.webp', b'RIFF\0\0\0\0WEBP' + b'JUNK\0\0\0\0' * 300000)

    def test_what_is_not_a_photo(self):
        (self.folder / 'folder.jpg').mkdir()
        for path in (self.folder / 'missing.jpg', self.folder / 'folder.jpg', self.file('empty.CR3', b''), self.file('text.jpg', b'hello ' * 99)):
            self.assertEqual(capture_info.read(path), capture_info.EMPTY)
            self.assertEqual(capture_info.cached(path), capture_info.EMPTY)
            self.assertEqual(photo_info(path), {})
        self.assertFalse(capture_info.EMPTY.known)

    if hasattr(os, 'mkfifo'):           # (Windows has no pipes in a folder)
        def test_a_pipe_is_not_waited_for(self):
            os.mkfifo(self.folder / 'pipe.jpg')
            self.assertEqual(capture_info.read(self.folder / 'pipe.jpg'), capture_info.EMPTY)


class Remembered(Folder):
    def setUp(self):
        super().setUp()
        self.addCleanup(capture_info._kept.clear)
        capture_info._kept.clear()

    def test_read_once_until_the_file_is_another(self):
        path = self.file('a.CR3', cr3())
        with patch.object(capture_info, 'read', wraps=capture_info.read) as read:
            self.assertIs(capture_info.cached(path), capture_info.cached(str(path)))
            self.assertEqual(read.call_count, 1)
            path.write_bytes(cr3('Canon EOS R1'))
            self.assertEqual(capture_info.cached(path).model, 'Canon EOS R1')
            os.utime(path, ns=(1, 1))
            capture_info.cached(path)
            self.assertEqual(read.call_count, 3)

    def test_from_many_threads_and_within_its_limit(self):
        paths = [self.file(f'{index}.jpg', jpeg_of(tiff('SONY', f'ILCE-{index}'))) for index in range(60)]
        with patch.object(capture_info, 'KEPT', 25), ThreadPoolExecutor(8) as pool:
            for _ in range(5):
                self.assertEqual([info.model for info in pool.map(capture_info.cached, paths)], [f'ILCE-{index}' for index in range(60)])
            self.assertEqual(len(capture_info._kept), 25)

    def test_only_a_little_of_the_file_is_read(self):
        path = self.file('a.arw', tiff('SONY', 'ILCE-1'))
        with open(path, 'r+b') as file:
            file.truncate(200 << 20)
        taken = []
        whole = capture_info._Reader.bytes

        def counted(reader, *arguments):
            data = whole(reader, *arguments)
            taken.append(sum(len(piece) for _, piece in reader.pieces))
            return data
        with patch.object(capture_info._Reader, 'bytes', counted):
            self.assertEqual(capture_info.read(path).iso, 400)
        self.assertLess(max(taken), 300000)


class Texts(unittest.TestCase):
    def test_as_the_window_shows_them(self):
        for write, value, shown in (
                (capture_info.iso_text, 102400, 'ISO 102400'), (capture_info.focal_text, 600., '600 mm'), (capture_info.focal_text, 35.5, '35.5 mm'),
                (capture_info.focal_text, 42.328125, '42.3 mm'), (capture_info.focal_text, 3.99, '3.99 mm'), (capture_info.aperture_text, .95, 'f/0.95'),
                (capture_info.aperture_text, 16., 'f/16'), (capture_info.aperture_text, 1.4, 'f/1.4'), (capture_info.shutter_text, 1 / 32000, '1/32000 s'),
                (capture_info.shutter_text, 30., '30 s'), (capture_info.shutter_text, .3, '1/3 s'), (capture_info.shutter_text, 1 / 1.3, '0.8 s'),
                (capture_info.shutter_text, 1.3, '1.3 s'), (capture_info.shutter_text, 243.6, '244 s'), (capture_info.bias_text, 1 / 3, '+0.33 EV'),
                (capture_info.bias_text, -1., '-1 EV'), (capture_info.bias_text, .3, '+0.3 EV'), (capture_info.bias_text, 0., ''),
                (capture_info.bias_text, .001, ''), (capture_info.iso_text, None, ''), (capture_info.focal_text, None, ''), (capture_info.aperture_text, None, ''),
                (capture_info.shutter_text, None, ''), (capture_info.bias_text, None, ''), (capture_info.taken_text, None, '')):
            self.assertEqual(write(value), shown)

    def test_the_camera_under_one_name(self):
        for make, model, shown in (('Canon', 'Canon EOS 70D', 'Canon EOS 70D'), ('NIKON CORPORATION', 'NIKON Z 8', 'NIKON Z 8'),
                                   ('FUJIFILM', 'X-T5', 'FUJIFILM X-T5'), (None, 'X100', 'X100'), ('Canon', None, 'Canon'), (None, None, None)):
            self.assertEqual(capture_info.CaptureInfo(make, model).camera, shown)


# file: camera, lens, ISO, focal length, aperture, shutter, bias, date (ExifTool 13.71)
SAMPLES = {
    'R6III-CRAW.CR3': ('Canon EOS R6 Mark III', 'RF50mm F1.4 L VCM', 100, 50, 7.1, 1 / 20, 0, '2026:01:22 15:41:16'),
    'R8-HDR-PQ.CR3': ('Canon EOS R8', 'EF24-105mm f/4L IS II USM', 200, 42, 16, 1 / 100, 0, '2023:05:20 15:49:35'),
    'new_V1-CRAW.CR3': ('Canon PowerShot V1', None, 100, 25.6, 4.5, 1 / 2000, 0, '2025:08:17 13:38:21'),
    'S1II.RW2': ('Panasonic DC-S1M2', 'LUMIX S 24-60/F2.8', 100, 25, 2.8, 1 / 320, 0, '2025:12:08 19:08:45'),
    'OM-3.ORF': ('OM-3', 'OLYMPUS M.17mm F1.2', 200, 17, 6.3, 1 / 320, 0, '2025:05:04 08:36:50'),
    'X-E5-lossy.RAF': ('FUJIFILM X-E5', 'XF23mmF2.8 R WR', 250, 23, 11, 1 / 240, .33, '2025:08:20 10:20:57'),
    'A7V-lossless.ARW': ('SONY ILCE-7M5', '24-70mm F2.8 DG DN II | Art 024', 100, 24, 2.8, 1 / 8, .3, '2025:12:17 16:06:07'),
    'Z50II-HE.NEF': ('NIKON Z50_2', 'NIKKOR Z DX 16-50mm f/3.5-6.3 VR', 100, 24, 4.2, 1 / 50, 0, '2024:12:08 16:53:27'),
    '70D-full.CR2': ('Canon EOS 70D', 'EF-S18-135mm f/3.5-5.6 IS STM', 100, 24, 5.6, 1 / 640, 0, '2017:01:07 11:00:17'),
    'cat.hif': ('SONY ILCE-7SM3', 'FE 24-70mm F2.8 GM', 80, 48, 3.2, 1 / 200, 0, '2020:09:14 11:09:34'),
}


class Samples(unittest.TestCase):
    def test_the_cameras_own_files(self):
        folders = [Path(place) for place in (os.environ.get('TR_RAW_NEW'), os.environ.get('TR_RAW_QA')) if place]
        found = {name: path for name in SAMPLES for folder in folders if (path := folder / name).is_file()}
        self.assertTrue(found, 'TR_RAW_NEW and TR_RAW_QA name no folder with the samples')
        for name, path in found.items():
            camera, lens, iso, focal, aperture, shutter, bias, taken = SAMPLES[name]
            info = capture_info.read(path)
            with self.subTest(name):
                self.assertEqual((info.camera, info.lens, info.iso, capture_info.taken_text(info.taken)), (camera, lens, iso, taken))
                for mine, theirs in ((info.focal, focal), (info.aperture, aperture), (info.shutter, shutter), (info.bias, bias)):
                    self.assertAlmostEqual(mine, theirs, delta=1e-3 * max(1, theirs))
                self.assertEqual(info.fixed_lens, name == 'new_V1-CRAW.CR3')


if not (os.environ.get('TR_RAW_NEW') or os.environ.get('TR_RAW_QA')):
    del Samples                         # not there, rather than skipped: a skipped test counts as one that did not pass


if __name__ == '__main__':
    unittest.main()
