"""Huewright 3.0.1: cameras newer than the decoder.

LibRaw 0.22.2 knows the cameras up to about the end of 2024. 3.0.0 opened the files of later ones without a word: in
the sensor's own colours (X-E5, GFX100RF, Z50 II, Z5 II), in an earlier camera's (S1R II as an S1R), all magenta (R6 Mark
III: a black level read from the wrong place) or with a black margin (A7 V, A1 II, X-T30 III); and what LibRaw cannot
unpack (A7 V Compressed HQ, Nikon High Efficiency) was called damaged. `tone_relay.cameras` has the colours, black
level and picture area of such a camera, says so when they are borrowed, and refuses a picture that is plainly not what
the camera's own JPEG shows.

The first classes need no file: they write small RAW files (synthetic_raw301.py) or numbers. `Samples` runs over the
public-domain files of scripts/fetch_new_cameras.py when TR_RAW_NEW names their folder.
"""
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image, ImageOps
import rawpy

from tone_relay import cameras, imaging, raw_container, raw_unpack
from tone_relay.failures import UnreadablePhoto, UnsupportedRaw
from tone_relay.i18n import set_language, tr
from tone_relay.raw_engine import RawOptions
from synthetic_raw301 import jpeg_of, mosaic, renamed_copy, scene, turned_copy, write_raw

NEW = Path(os.environ.get('TR_RAW_NEW', '/nonexistent'))
WIDTH, HEIGHT = 960, 640
SCENE = scene(WIDTH, HEIGHT)
SENSOR = mosaic(SCENE)
JPEG = jpeg_of(SCENE)


def with_margin(sensor, right=64, below=80):
    framed = np.zeros((sensor.shape[0] + below, sensor.shape[1] + right), np.uint16)
    framed[:sensor.shape[0], :sensor.shape[1]] = sensor
    return framed


def small(image, size=(96, 64)):
    return cv2.resize(image.astype(np.float32) / 65535, size, interpolation=cv2.INTER_AREA)


def colour_distance(image, jpeg):
    """The mean distance of the two colour coordinates (Lab a, b) at 96 x 64, the developed frame cut to the JPEG's
    shape."""
    image = cameras._middle(image, jpeg.shape[1] / jpeg.shape[0])
    ours, camera = small(image), small(jpeg.astype(np.uint16) * 257)
    apart = cv2.cvtColor(ours, cv2.COLOR_RGB2LAB) - cv2.cvtColor(camera, cv2.COLOR_RGB2LAB)
    return float(np.hypot(apart[..., 1], apart[..., 2]).mean())


class Written(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name='a.ARW', **settings):
        return write_raw(self.root / name, **settings)

    def calibration(self, path):
        with imaging.open_raw(path) as raw:
            raw.unpack()
            return raw.calibrated(path).calibration


class Colours(Written):
    def test_a_camera_nobody_knows_gets_the_mean_of_its_maker_and_says_so(self):
        path = self.write(sensor=SENSOR, jpeg=JPEG)
        photo = imaging.load_photo(path, 800)
        self.assertEqual(photo.camera_note, '這台相機還沒有專用色彩，暫用 Sony 各機型的平均。')
        self.assertEqual(self.calibration(path).matrix, cameras._rows(cameras.data()['averages']['Sony']))
        self.assertTrue(photo.as_shot_wb.adjustable)                # (the temperature control needs a matrix)

    def test_a_maker_nobody_knows_gets_the_mean_of_all(self):
        """Its file was shown in the sensor's own colours, without a word: the maker is not in the list of makers."""
        path = self.write(make='ACME', model='ONE', sensor=SENSOR, jpeg=JPEG)
        self.assertEqual(imaging.load_photo(path, 800).camera_note, '這台相機還沒有專用色彩，暫用各廠牌的平均。')
        self.assertTrue(cameras.renewed(path))
        slanted = np.stack([np.roll(row, 37 * y % WIDTH) for y, row in enumerate(SENSOR)])
        with self.assertRaises(UnsupportedRaw):                     # (checked as any camera nothing is known about)
            imaging.load_photo(self.write(make='ACME', model='ONE', sensor=slanted, jpeg=JPEG), 800)

    def test_a_camera_libraw_knows_is_left_alone(self):
        path = self.write(model='ILCE-7M4', sensor=with_margin(SENSOR), jpeg=JPEG)
        self.assertFalse(self.calibration(path).replaces)
        self.assertEqual(imaging.load_photo(path, 800).camera_note, '')
        with imaging.open_raw(path) as raw, rawpy.imread(str(path)) as plain:
            raw.unpack()
            raw.calibrated(path)
            settings = dict(output_bps=16, gamma=(1., 1.), use_camera_wb=True, no_auto_bright=True, half_size=True)
            np.testing.assert_array_equal(raw.postprocess(**settings), plain.postprocess(**settings))
        self.assertEqual(cameras.renewed(path), '')

    def test_a_dng_is_left_alone(self):
        path = self.write('a.dng', sensor=with_margin(SENSOR), jpeg=JPEG, matrix=cameras.data()['averages']['Sony'])
        self.assertFalse(self.calibration(path).replaces)
        self.assertEqual((imaging.load_photo(path, 800).camera_note, cameras.renewed(path)), ('', ''))

    def test_preview_and_export_have_the_same_colours(self):
        for model in ('ILCE-7M9', 'ILCE-7M5'):
            path = self.write(model=model, sensor=with_margin(SENSOR), jpeg=JPEG)
            preview, full = imaging.load_photo(path, 800), imaging.load_photo(path)
            self.assertEqual((preview.size, full.size, full.image.shape), ((WIDTH, HEIGHT), (WIDTH, HEIGHT), (HEIGHT, WIDTH, 3)))
            self.assertLess(float(np.abs(small(preview.image) - small(full.image)).mean()), .006, model)
            self.assertEqual(preview.camera_note, full.camera_note)

    def test_the_develop_with_a_matrix_is_that_of_libraw(self):
        """`CameraRaw.postprocess` takes the camera's colours and applies the matrix itself: for a camera LibRaw knows,
        with LibRaw's own matrix, it is LibRaw's picture (to 2 of 65535 where nothing is clipped)."""
        path = self.write(model='ILCE-7M4', sensor=(SENSOR // 3 + 342).astype(np.uint16), jpeg=JPEG)
        settings = dict(output_bps=16, gamma=(1., 1.), use_camera_wb=True, no_auto_bright=True, half_size=True)
        with imaging.open_raw(path) as raw, rawpy.imread(str(path)) as plain:
            raw.unpack()
            matrix = tuple(tuple(float(v) for v in row) for row in raw.rgb_xyz_matrix[:3])
            raw.calibration = cameras.Calibration(matrix=matrix, kind='own')
            for space in (rawpy.ColorSpace.sRGB, rawpy.ColorSpace.ProPhoto):
                ours = raw.postprocess(output_color=space, **settings).astype(int)
                given = plain.postprocess(output_color=space, **settings).astype(int)
                self.assertLessEqual(np.percentile(np.abs(ours - given), 99.9), 2)

    def test_a_preview_rawpy_has_no_name_for_is_one_that_cannot_be_read(self):
        """RawPy answers an HEVC preview with NotImplementedError, which nothing expected: the photo did not open."""
        path = self.write(model='ILCE-7M4', sensor=SENSOR, jpeg=JPEG)
        rawpys = SimpleNamespace(extract_thumb=Mock(side_effect=NotImplementedError('thumb type: 4')))
        with imaging.open_raw(path) as raw, patch.object(cameras, 'super', Mock(return_value=rawpys), create=True):
            with self.assertRaises(rawpy.LibRawUnsupportedThumbnailError):
                raw.extract_thumb()

    def test_names(self):
        self.assertEqual(cameras.key('Canon EOS R6 Mark III', 'Canon'), 'EOSR6MARKIII')
        self.assertEqual(cameras.key('NIKON Z50_2', 'NIKON CORPORATION'), 'Z502')
        self.assertEqual(cameras.maker_of('OM Digital Solutions'), 'Olympus')
        own, older = cameras.entry_of('Panasonic', 'DC-S1RM2')['matrix'], (9743, -3730, -813)       # (the S1R's begins so)
        self.assertNotEqual(tuple(own[:3]), older)
        matrix, lender, kind = cameras.colours('Panasonic', 'DC-S1RM2')
        self.assertEqual((matrix, lender, kind), (cameras._rows(own), '', 'own'))

    def test_a_name_that_begins_as_another_never_lends_that_ones_colours(self):
        """The S1R II was developed as an S1R: LibRaw's table is searched by the beginning of the name."""
        for make, model in (('Panasonic', 'DC-S1RM3'), ('SONY', 'ILCE-7M9'), ('Canon', 'Canon EOS R6 Mark IV'),
                            ('NIKON CORPORATION', 'NIKON Z 5_3')):
            self.assertFalse(cameras.known(make, model), model)
            self.assertTrue(cameras._guessed(cameras.maker_of(make), cameras.key(model, make)), model)
            self.assertEqual(cameras.colours(make, model)[1:], (cameras.maker_of(make), 'maker'))
        for make, model in (('Panasonic', 'DC-S1R'), ('SONY', 'ILCE-7RM5'), ('FUJIFILM', 'X-T5'), ('Canon', 'Canon EOS 70D')):
            self.assertTrue(cameras.known(make, model), model)

    def test_every_entry_of_the_data_file_can_be_used(self):
        for maker, listed in cameras.data()['cameras'].items():
            for name, entry in listed.items():
                self.assertIn(entry['level'], ('verified', 'usable', 'borrowed'), name)
                matrix, _lender, kind = cameras.colours(maker, entry['name'])
                self.assertEqual(matrix is None, entry.get('matrix') == 'libraw', name)
                if matrix is not None:
                    self.assertLess(np.linalg.cond(cameras._normalised(matrix)[0]), 20, name)
                    self.assertIn(kind, ('own', 'unseen', 'borrowed'), name)
                for frame, size in entry.get('area', {}).items():
                    if size:
                        self.assertTrue(all(0 < now <= int(was) for now, was in zip(size, frame.split('x'))), name)

    def test_without_the_data_file_everything_is_that_of_libraw(self):
        path = self.write(sensor=with_margin(SENSOR), jpeg=JPEG)
        texts = {'gone': None, 'damaged': '{"format": 1, "cameras": {', 'newer': '{"format": 2, "cameras": {}, "known": {}}',
                 'odd': '[1, 2]'}
        for why, text in texts.items():
            file = self.root / f'{why}.json'
            if text is not None:
                file.write_text(text)
            cameras.data.cache_clear()
            try:
                with patch.object(cameras, 'DATA', file), self.assertLogs(cameras._LOG, 'WARNING'):
                    self.assertTrue(cameras.known('SONY', 'ILCE-7M9'), why)
                    self.assertEqual(cameras.colours('SONY', 'ILCE-7M5'), (None, '', ''))
                    self.assertFalse(self.calibration(path).replaces, why)
                    self.assertEqual(imaging.load_photo(path, 800).camera_note, '')
            finally:
                cameras.data.cache_clear()


class Area(Written):
    def test_the_empty_margin_is_cut_off_however_the_photo_is_turned(self):
        for model in ('ILCE-7M9', 'ILCE-7M5'):
            for orientation in (1, 3, 6, 8):
                whole = imaging.load_photo(self.write(model=model, sensor=SENSOR, jpeg=JPEG, orientation=orientation), 800)
                cut = imaging.load_photo(self.write(model=model, sensor=with_margin(SENSOR), jpeg=JPEG, orientation=orientation), 800)
                self.assertEqual((cut.size, cut.image.shape), (whole.size, whole.image.shape))
                self.assertLess(float(np.abs(small(cut.image) - small(whole.image)).mean()), .004, (model, orientation))
                edges = [cut.image[0], cut.image[-1], cut.image[:, 0], cut.image[:, -1]]
                self.assertGreater(min(edge.mean() for edge in edges), 5000)

    def test_dark_photos_keep_every_line(self):
        random = np.random.default_rng(3)
        frames = {'night': mosaic(SCENE * .002), 'cap on': (512 + random.normal(0, 2, SENSOR.shape)).astype(np.uint16),
                  'one level': np.full_like(SENSOR, 512)}
        for name, frame in frames.items():
            self.assertIsNone(self.calibration(self.write(sensor=frame)).size, name)
            framed = with_margin(frame)                             # (and one of them with a real margin loses that)
            self.assertEqual(self.calibration(self.write(sensor=framed)).size, (WIDTH, HEIGHT), name)
        alive = with_margin(SENSOR)
        alive[-1, 17] = alive[31, -1] = 3                           # one value in the last row, one in the last column
        self.assertIsNone(self.calibration(self.write(sensor=alive)).size)

    def test_a_black_level_of_zero_says_nothing(self):
        """There a line of zeros can be the picture: the night sky under the frame's edge."""
        self.assertIsNone(self.calibration(self.write(sensor=with_margin(SENSOR), black=0)).size)

    def test_lines_missing_inside_the_picture_are_not_a_margin(self):
        """A file that was not copied whole has zeros where its last lines were. The maker's own crop says so."""
        crop = (8, 8, WIDTH, HEIGHT)
        self.assertIsNone(self.calibration(self.write(sensor=with_margin(SENSOR), crop=crop)).size)
        sensor = SENSOR.copy()
        sensor[-HEIGHT // 3:] = 0                                   # a third of the frame: no camera leaves that
        self.assertIsNone(self.calibration(self.write(sensor=sensor)).size)

    def test_a_listed_frame_is_what_the_list_says(self):
        entry = dict(cameras.entry_of('SONY', 'ILCE-7M5'), area={'1024x720': [900, 600]})
        with patch.object(cameras, 'entry_of', return_value=entry):
            self.assertEqual(self.calibration(self.write(model='ILCE-7M5', sensor=with_margin(SENSOR))).size, (900, 600))
        self.assertIsNone(cameras.listed_area({'area': {'100x100': [120, 90]}}, 100, 100))      # (larger than the frame)


class Black(unittest.TestCase):
    """The R6 Mark III: LibRaw says 0, 58, 145 and 113, the sensor's border 512, the darkest of the picture 525."""

    def raw(self, picture, reported, border=512, left=48, white=16383):
        random = np.random.default_rng(4)
        frame = np.rint(border + random.normal(0, 2, (picture.shape[0], picture.shape[1] + left))).astype(np.uint16)
        frame[:, left:] = picture
        sizes = SimpleNamespace(left_margin=left, top_margin=0, width=picture.shape[1], height=picture.shape[0])
        values = dict(raw_image=frame, raw_image_visible=picture, sizes=sizes, black_level_per_channel=reported,
                      white_level=white)
        return SimpleNamespace(libraw=values.__getitem__)

    def test_a_level_far_below_the_picture_is_replaced(self):
        entry = {'black': 512}
        self.assertEqual(cameras._black(self.raw(SENSOR, [0, 58, 145, 113]), entry, 'Canon'), 512)
        self.assertEqual(cameras._black(self.raw(SENSOR, [0, 58, 145, 113], left=0), entry, 'Canon'), 512)      # no border
        self.assertEqual(cameras._black(self.raw(SENSOR, [0, 58, 145, 113], left=0), None, 'Canon'), 512)       # its maker's

    def test_a_level_that_can_be_right_is_kept(self):
        dark = mosaic(SCENE * .002)
        self.assertIsNone(cameras._black(self.raw(SENSOR, [512] * 4), {'black': 512}, 'Canon'))
        self.assertIsNone(cameras._black(self.raw(dark, [512] * 4), {'black': 512}, 'Canon'))
        bright = (SENSOR + 3000).astype(np.uint16)                  # fog: nothing near the black level, and it is right
        self.assertIsNone(cameras._black(self.raw(bright, [512] * 4, border=512), {'black': 512}, 'Canon'))
        self.assertIsNone(cameras._black(self.raw(dark - 300, [200, 206, 201, 203], border=212), {'black': 512}, 'Canon'))


class Unpacked(unittest.TestCase):
    def test_a_picture_unpacked_wrongly_is_told_from_a_right_one(self):
        grey = SCENE.mean(-1)
        right = (cv2.resize(SCENE, (480, 320)) ** .8 * 65535).astype(np.uint16)
        camera = np.asarray(Image.open(BytesIO(JPEG)))
        self.assertGreater(cameras.agreement(right, camera), .95)
        self.assertGreater(cameras.agreement(right[:, ::-1][::-1], camera), .95)                # held upside down
        self.assertGreater(cameras.agreement(np.ascontiguousarray(np.rot90(right)), camera), .95)
        self.assertGreater(cameras.agreement(right, camera[80:560, 120:840]), .9)               # the camera's digital zoom
        flat = (grey.reshape(-1)[:(WIDTH - 37) * HEIGHT].reshape(HEIGHT, WIDTH - 37) * 60000).astype(np.uint16)
        self.assertLess(cameras.agreement(np.repeat(flat[..., None], 3, 2), camera), cameras.AGREE)     # a wrong row length
        noise = np.random.default_rng(5).integers(0, 65535, (320, 480, 3), np.uint16)
        self.assertLess(cameras.agreement(noise, camera), cameras.AGREE)

    def test_what_cannot_be_told_passes(self):
        right = (cv2.resize(SCENE, (480, 320)) * 65535).astype(np.uint16)
        self.assertIsNone(cameras.agreement(right, None))
        self.assertIsNone(cameras.agreement(right, np.full((640, 960, 3), 2, np.uint8)))        # a black frame, a blank wall
        self.assertIsNone(cameras.agreement(right, np.zeros((30, 40, 3), np.uint8)))


class Unsupported(Written):
    def reason(self, **settings):
        with self.assertRaises(UnreadablePhoto) as caught:
            imaging.load_photo(self.write(**settings), 800)
        return type(caught.exception), str(caught.exception)

    def test_a_packing_nobody_knows_is_not_a_damaged_file(self):
        with patch.dict(os.environ, TONERELAY_RAW_UNPACK='0'):      # (without the helper of `raw_unpack`)
            kind, text = self.reason(model='ILCE-7M5', jpeg=JPEG)
        self.assertIs(kind, UnsupportedRaw)
        self.assertEqual(text, '「a.ARW」是完整的，但這一版還不能解開它的壓縮格式（Sony Compressed / Compressed HQ）。'
                               '可以先用 Adobe DNG Converter 轉成 DNG 再開啟，或在相機改用無失真壓縮。')
        with patch.object(raw_unpack, 'available', return_value=True), patch.object(raw_unpack, 'uncompressed', return_value=None):
            kind, text = self.reason(model='ILCE-7M5', jpeg=JPEG)   # the helper could not: it is not said to be whole
        self.assertIs(kind, UnsupportedRaw)
        self.assertEqual(text, '解不開「a.ARW」的壓縮格式（Sony Compressed / Compressed HQ）：檔案可能已損壞，或這台相機比這一版新。'
                               '可以先用 Adobe DNG Converter 轉成 DNG 再開啟，或在相機改用無失真壓縮。')
        for language in ('en', 'zh-Hans'):
            self.addCleanup(set_language, 'zh-Hant')
            set_language(language)
            self.assertNotIn('解不開', tr(text), language)
        kind, text = self.reason(model='ILCE-9M9', jpeg=JPEG, packing=7777)
        self.assertIs(kind, UnsupportedRaw)
        self.assertIn('還不認得這台相機（ILCE-9M9）', text)

    def test_a_file_that_was_cut_short_is_still_called_damaged(self):
        for settings in (dict(model='ILCE-7M5', cut=.95), dict(model='ILCE-9M9', packing=7777, cut=.95),
                         dict(model='ILCE-7M4', sensor=SENSOR, cut=.9), dict(model='ILCE-7M9', sensor=SENSOR, cut=.9)):
            kind, text = self.reason(jpeg=JPEG, **settings)
            self.assertIs(kind, UnreadablePhoto, settings)
            self.assertIn('檔案不完整', text)

    def test_the_cameras_picture_is_there_the_right_way_up(self):
        """LibRaw adds to a JPEG it extracts how the photo is turned; where it does not open the file at all, the
        portrait photo lay on its side in the grid and on the stage."""
        for orientation, shape in ((1, (640, 960)), (3, (640, 960)), (6, (960, 640)), (8, (960, 640))):
            path = self.write(model='ILCE-7M5', jpeg=JPEG, orientation=orientation)
            expected = np.asarray(Image.open(BytesIO(JPEG)))
            expected = np.rot90(expected, {1: 0, 3: 2, 6: 3, 8: 1}[orientation])
            shown = imaging.quick_preview(path, 1600)
            self.assertEqual(shown.shape[:2], shape)
            self.assertLess(np.abs(shown.astype(int) - expected).mean(), 1)
            small_one = imaging.thumbnail_photo(path, 168)
            self.assertEqual(small_one.shape[0] > small_one.shape[1], shape[0] > shape[1])
        path = self.write(model='ILCE-7M5')
        self.assertIsNone(imaging.quick_preview(path, 1600))        # a file without any


# (width, height) of the picture, the black level, whose colours ('': LibRaw's), and the most the a and b of the preview
# may lie from the camera's JPEG on average (measured with 3.0.1, and a little: a wrong matrix or black level adds 1 to 20)
SAMPLES = {
    '70D-full.CR2': ((5496, 3670), 2048, '', 4.4), 'A1II-lossless.ARW': ((8660, 5784), 512, 'own', 1.5),
    'A1II-lossy.ARW': ((8660, 5784), 512, 'own', 1.5), 'A7V-lossless.ARW': ((7028, 4688), 512, 'own', 3.7),
    'GFX100RF.RAF': ((11662, 8746), 64, 'own', 4.6), 'OM-3.ORF': ((5220, 3912), 255, 'own', 6.8),
    'R50V.CR3': ((6000, 4000), 511, 'own', 6.8), 'R6III-CRAW.CR3': ((6959, 4639), 512, 'own', 4.6),
    'R6III-RAW.CR3': ((6959, 4639), 512, 'own', 4.6), 'S1II.RW2': ((6008, 4008), 512, 'own', 6.5),
    'S1RII.RW2': ((8152, 5432), 512, 'own', 4.4), 'X-E5-lossless.RAF': ((7752, 5178), 1023, 'own', 3.3),
    'X-E5-lossy.RAF': ((7752, 5178), 1023, 'own', 3.3), 'X-T30III.RAF': ((6252, 4175), 1022, 'own', 4.1),
    'X-T5.RAF': ((7752, 5178), 1020, '', 3.9), 'X-T50.RAF': ((7752, 5178), 1020, '', 7.), 'Z50.NEF': ((5600, 3728), 252, '', 6.8),
    'Z50II-lossless.NEF': ((5600, 3728), 1008, 'own', 3.4), 'Z5II-DX-lossless.NEF': ((4000, 2672), 1008, 'own', 8.8),
    'Z5II-lossless.NEF': ((6064, 4040), 1008, 'own', 12.3), 'a7RV-lossless-large.ARW': ((9566, 6374), 512, '', 7.6),
    'new_A1II-APSC-M.ARW': ((5636, 3768), 512, 'own', 1.5), 'new_A1II-APSC-S.ARW': ((4336, 2896), 1024, 'own', 1.4),
    'new_A1II-M.ARW': ((5628, 3756), 1024, 'own', 1.4), 'new_A1II-S.ARW': ((4332, 2892), 1024, 'own', 1.5),
    'new_A7V-APSC-lossless.ARW': ((4628, 3088), 512, 'own', 4.2), 'new_FZ83.RW2': ((4912, 3688), 144, 'own', 5.3),
    'new_OM-1II.ORF': ((5220, 3912), 255, 'own', 4.6), 'new_OM-5II.ORF': ((5240, 3912), 254, 'own', 8.5),
    'new_P1100.NRW': ((4624, 3470), 200, 'maker', 2.6), 'new_R6III-crop.CR3': ((4319, 2879), 512, 'own', 4.4),
    'new_RX1RIII-L.ARW': ((9566, 6374), 512, 'own', 4.4), 'new_S1IIE.RW2': ((6016, 4016), 512, 'own', 4.7),
    'new_S1RII-1x1.RW2': ((8152, 5432), 512, 'own', 5.7), 'new_V1-CRAW.CR3': ((5759, 3839), 512, 'own', 6.8),
    'new_X-T30III-lossy.RAF': ((6252, 4176), 1022, 'own', 4.1), 'x_7747.RAF': ((6252, 4175), 1023, '', 4.6),
    'x_7748.RAF': ((6252, 4175), 1023, '', 4.6), 'x_7749.RAF': ((6252, 4176), 1023, '', 4.8), 'x_7750.RAF': ((4998, 3348), 1019, '', 4.9),
}
# What LibRaw 0.22.2 does not unpack. With the helper of `raw_unpack` they open (tests/test_raw_unpack301.py); here they
# are asked without it. (A later LibRaw may unpack them: `test_each_file` then asks for a line above.)
CLOSED = {'A7V-HQ.ARW': 'Sony', 'A7V-compressed.ARW': 'Sony', 'new_A7V-APSC-HQ.ARW': 'Sony', 'Z50II-HE.NEF': 'Nikon',
          'Z5II-DX-HE.NEF': 'Nikon', 'new_Z6III-HE.NEF': 'Nikon'}
LISTED = json.loads((Path(__file__).parent / 'fixtures' / 'new_cameras301.json').read_text(encoding='utf-8'))


class Listed(unittest.TestCase):
    def test_every_sample_has_an_expectation(self):
        self.assertEqual({entry['file'] for entry in LISTED}, {*SAMPLES, *CLOSED, 'dark_V-Lux5.RWL', 'R8-HDR-PQ.CR3'})


class Samples(unittest.TestCase):
    def camera_picture(self, path):
        with imaging._raw_preview_image(path, jpeg_only=True) as jpeg:
            jpeg.draft('RGB', (1600, 1600))
            return np.asarray(ImageOps.exif_transpose(jpeg).convert('RGB'))

    def test_each_file(self):
        missing = [name for name in SAMPLES if not (NEW / name).is_file()]
        for name, (size, black, kind, most) in SAMPLES.items():
            if name in missing:
                continue
            with self.subTest(name):
                path = NEW / name
                with imaging.open_raw(path) as raw:
                    raw.unpack()
                    raw.calibrated(path)
                    used, visible = raw.calibration, raw.raw_image_visible
                    self.assertEqual((used.size or (raw.sizes.width, raw.sizes.height)), size)
                    self.assertEqual(int(raw.black_level_per_channel[0]), black)
                    self.assertEqual(used.kind, kind)
                    self.assertTrue(np.any(raw.rgb_xyz_matrix))
                    self.assertTrue(visible[-1].any() and visible[:, -1].any(), 'an empty margin')
                    self.assertGreaterEqual(np.percentile(visible[::7, ::7], .1) if visible.ndim == 2 else black, black * .9)
                photo = imaging.load_photo(path, 900)
                jpeg = self.camera_picture(path)
                self.assertEqual(photo.size, size)
                self.assertGreater(cameras.agreement(photo.image, jpeg), .93)
                self.assertLess(colour_distance(photo.image, jpeg), most)
                self.assertEqual(bool(photo.camera_note), kind not in ('', 'own'))
        if missing:
            self.skipTest(f'{len(missing)} of {len(SAMPLES)} files are not there: {", ".join(missing[:8])}')

    def test_what_does_not_open_is_named(self):
        there = [name for name in CLOSED if (NEW / name).is_file()]
        for name in there:
            with self.subTest(name), patch.dict(os.environ, TONERELAY_RAW_UNPACK='0'):
                with self.assertRaises(UnsupportedRaw) as caught:
                    imaging.load_photo(NEW / name, 900)
                self.assertIn(CLOSED[name], str(caught.exception))
                self.assertGreaterEqual(max(imaging.quick_preview(NEW / name, 1600).shape), 1500)
                self.assertEqual(max(imaging.thumbnail_photo(NEW / name, 168).shape), 168)
        if not there:
            self.skipTest('none of these files is there')

    def test_another_name_in_the_file(self):
        """A sample as the file of a camera that does not exist yet: the mean of its maker, and it says so."""
        for name, old, new, maker, most in (('X-E5-lossy.RAF', 'X-E5', 'X-E9', 'Fujifilm', 3.6),
                                            ('A7V-lossless.ARW', 'ILCE-7M5', 'ILCE-7M9', 'Sony', 4.6),
                                            ('R6III-CRAW.CR3', 'EOS R6 Mark III', 'EOS R9 Mark III', 'Canon', 5.),
                                            ('S1RII.RW2', 'DC-S1RM2', 'DC-S1RM9', 'Panasonic', 5.)):
            if not (NEW / name).is_file():
                continue
            with self.subTest(name), TemporaryDirectory() as folder:
                path = renamed_copy(NEW / name, Path(folder) / name, old, new)
                photo = imaging.load_photo(path, 900)
                self.assertEqual(photo.camera_note, f'這台相機還沒有專用色彩，暫用 {maker} 各機型的平均。')
                self.assertLess(colour_distance(photo.image, self.camera_picture(path)), most)

    @unittest.skipUnless((NEW / 'R6III-CRAW.CR3').is_file() and (NEW / 'A7V-lossless.ARW').is_file(), 'needs both files')
    def test_the_export_has_the_colours_of_the_preview(self):
        for name in ('R6III-CRAW.CR3', 'A7V-lossless.ARW'):
            preview, full = imaging.load_photo(NEW / name, 900), imaging.load_photo(NEW / name)
            self.assertEqual(full.image.shape[1::-1], full.size)
            self.assertLess(float(np.abs(small(preview.image) - small(full.image)).mean()), .006, name)

    @unittest.skipUnless((NEW / 'dark_V-Lux5.RWL').is_file(), 'needs dark_V-Lux5.RWL')
    def test_a_real_photo_as_dark_as_the_black_level_keeps_every_line(self):
        with imaging.open_raw(NEW / 'dark_V-Lux5.RWL') as raw:
            raw.unpack()
            self.assertEqual(int(np.median(raw.raw_image_visible)), min(raw.black_level_per_channel[:3]))
            self.assertIsNone(cameras._area(raw))                   # (as it would be cut for a camera nobody knows)

    @unittest.skipUnless((NEW / 'A7V-HQ.ARW').is_file(), 'needs A7V-HQ.ARW')
    def test_a_portrait_photo_that_does_not_open(self):
        with TemporaryDirectory() as folder:
            path = turned_copy(NEW / 'A7V-HQ.ARW', Path(folder) / 'a.ARW', 8)
            self.assertEqual(imaging.quick_preview(path, 1600).shape[:2], (1600, 1067))

    @unittest.skipUnless((NEW / 'R8-HDR-PQ.CR3').is_file(), 'needs R8-HDR-PQ.CR3')
    def test_a_photo_whose_previews_are_no_jpeg(self):
        """A Canon taken with HDR PQ on holds HEVC previews: 3.0.0 did not open it, nor show it in the grid."""
        path = NEW / 'R8-HDR-PQ.CR3'
        photo = imaging.load_photo(path, 900)
        self.assertEqual((photo.size, photo.camera_note), ((6022, 4024), ''))
        self.assertIsNone(imaging.quick_preview(path, 1600))
        self.assertEqual(max(imaging.thumbnail_photo(path, 168).shape), 168)


if not NEW.is_dir():
    del Samples         # not there, rather than skipped: the run of the whole suite takes a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
