"""Studio 2.5 (2026-12-23): the lens corrections a RAW file carries (`lens_profile`, `RawOptions.lens_correction`).

Owner, after comparing his X-T5 export of a night photo with Lightroom's: fix the known differences. The file's
own tables (Fujifilm RAF, here for a Sigma 17-40mm F1.8) say that the lens keeps 32 % of the light in the corner
at f/1.8 and draws the corner 9 % nearer to the centre; Lightroom and the camera take both out, the develop did
not. The develop now does (`embedded`), can leave the geometry alone (`vignetting`) or do nothing (`off`, the
pixels of 2.5.0-dev.1). A record made before this that placed something on the photo keeps its geometry.

The files and frames here are made by the test; the last class develops the X-T5 fixture.
"""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import cv2
import numpy as np

from tone_relay import edit_state, lens_profile, raw_engine, same_scene
from tone_relay.film_negative import Negative
from tone_relay.imaging import LightMask, Optics
from tone_relay.raw_engine import LEGACY, RawOptions
from tone_relay.retouch import Stroke

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
KNOTS = [(i / 8) ** .5 for i in range(1, 10)]                       # evenly spaced in the squared radius, to 1.06
BARREL = [-1.2, -2.39, -3.6, -4.79, -5.96, -7.06, -8.11, -9.08, -10.06]     # the Sigma at 17 mm, percent
LIGHT = [96.5, 88.2, 80.8, 73.8, 66.7, 55.7, 43.5, 31.8, 31.8]              # at f/1.8, percent


def raf(folder, distortion=BARREL, light=LIGHT, knots=KNOTS, name='a.RAF', aberration=True):
    """A file with a RAF's header and a raw part that holds only the FujiIFD's lens tables."""
    def rationals(values):
        return b''.join(struct.pack('<ii', round(v * 65536), 65536) for v in values)
    tables = []
    if distortion is not None:
        tables.append((0xF00B, [515.9, *knots, *distortion]))
    if aberration:
        tables.append((0xF00F, [515.9, *knots, *[1e-4] * len(knots), *[2e-4] * len(knots), 515.9]))
    if light is not None:
        tables.append((0xF010, [515.9, *knots, *light]))
    sub = 8 + 2 + 12 + 4                                     # header, IFD0 with one entry, next-IFD offset
    data = sub + 2 + 12 * len(tables) + 4
    entries, blobs = b'', b''
    for tag, values in tables:
        entries += struct.pack('<HHII', tag, 10, len(values), data + len(blobs))
        blobs += rationals(values)
    raw = (b'II' + struct.pack('<HI', 42, 8) + struct.pack('<H', 1) + struct.pack('<HHII', 0xF000, 13, 1, sub)
           + struct.pack('<I', 0) + struct.pack('<H', len(tables)) + entries + struct.pack('<I', 0) + blobs)
    head = b'FUJIFILMCCD-RAW 0201FF159501X-T5'.ljust(84, b'\0') + struct.pack('>6I', 0, 0, 0, 0, 160, len(raw))
    path = Path(folder) / name
    path.write_bytes(head.ljust(160, b'\0') + raw)
    return path


def percent(numbers, radii, at_centre):
    """A table's value at these radii, as the module documents it: straight lines over the squared radius."""
    return np.interp(np.square(radii), np.r_[0., np.square(KNOTS)], np.r_[at_centre, numbers])


def scene(width=1200, height=800):
    """A smooth 16-bit frame with dots on a grid."""
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    base = 9000 + 6000 * np.sin(x / 47.) * np.cos(y / 61.)
    dots = sum(np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / 18.) for cx in range(60, width, 120) for cy in range(50, height, 100))
    plane = base + 30000 * dots
    return np.clip(np.dstack((plane, plane * .8, plane * .6)), 0, 65535).astype(np.uint16)


def drawn_by_the_lens(true, tables, light=False):
    """What a lens with these tables puts on the sensor of a scene that a distortion-free lens would draw as
    `true`: the point at sensor radius r shows the scene's point at r / (1 + d(r) / 100), with v(r) of its light."""
    height, width = true.shape[:2]
    unit = np.hypot(width, height) / 2 * lens_profile.CAMERA_FRAME
    cx, cy = (width - 1) / 2, (height - 1) / 2
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    radius = np.hypot(x - cx, y - cy) / unit
    shrink = (1 / (1 + percent(BARREL, radius, 0.) / 100)).astype(np.float32) if tables.distortion is not None else 1.
    out = cv2.remap(true, (x - cx) * shrink + cx, (y - cy) * shrink + cy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if light:
        out = np.clip(out * (percent(LIGHT, radius, 100.) / 100)[..., None], 0, 65535).astype(np.uint16)
    return out


class Reading(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_the_tables_of_a_raf_are_read(self):
        tables = lens_profile.read(raf(self.folder))
        np.testing.assert_allclose(tables.knots, KNOTS, atol=1e-4)
        np.testing.assert_allclose(tables.distortion, BARREL, atol=1e-4)
        np.testing.assert_allclose(tables.vignetting, LIGHT, atol=1e-4)

    def test_the_modes(self):
        path = raf(self.folder)
        only_light = lens_profile.read(path, 'vignetting')
        self.assertIsNone(only_light.distortion)
        np.testing.assert_allclose(only_light.vignetting, LIGHT, atol=1e-4)
        self.assertIsNone(lens_profile.read(path, 'off'))
        with self.assertRaises(ValueError):
            lens_profile.read(path, 'lensfun')
        with patch.dict(os.environ, {'TONERELAY_LENS_CORR': '0'}):
            self.assertIsNone(lens_profile.read(path))

    def test_a_file_with_one_table_gives_that_one(self):
        self.assertIsNone(lens_profile.read(raf(self.folder, light=None)).vignetting)
        self.assertIsNone(lens_profile.read(raf(self.folder, distortion=None)).distortion)
        self.assertIsNone(lens_profile.read(raf(self.folder, distortion=None, light=None)))
        self.assertIsNone(lens_profile.read(raf(self.folder, distortion=None), 'vignetting').distortion)
        self.assertIsNone(lens_profile.read(raf(self.folder, light=None), 'vignetting'))

    def test_a_lens_that_needs_nothing_gives_nothing(self):
        self.assertIsNone(lens_profile.read(raf(self.folder, distortion=[0.] * 9, light=[100.] * 9)))

    def test_what_is_not_understood_is_left_alone(self):
        self.assertIsNone(lens_profile.read(raf(self.folder, distortion=[v * 5 for v in BARREL])).distortion)   # 50 %
        self.assertIsNone(lens_profile.read(raf(self.folder, light=[0.] * 9)).vignetting)
        self.assertIsNone(lens_profile.read(raf(self.folder, knots=KNOTS[::-1])))                  # not rising
        self.assertIsNone(lens_profile.read(raf(self.folder, knots=KNOTS[:3], distortion=BARREL[:3], light=LIGHT[:3])))

    def test_other_files_and_damaged_files_give_nothing(self):
        folder = Path(self.folder)
        (folder / 'plain.RAF').write_bytes(b'not a raw file at all' * 40)
        self.assertIsNone(lens_profile.read(folder / 'plain.RAF'))
        self.assertIsNone(lens_profile.read(folder / 'missing.RAF'))
        whole = raf(self.folder).read_bytes()
        for cut in (60, 120, 170, 200, len(whole) - 40):
            (folder / 'cut.RAF').write_bytes(whole[:cut])
            read = lens_profile.read(folder / 'cut.RAF')
            self.assertTrue(read is None or read.distortion is None or len(read.distortion) == 9, cut)
        bad = bytearray(whole)
        bad[160 + 8 + 2 + 8:160 + 8 + 2 + 12] = struct.pack('<I', 0x7FFFFFF0)       # the FujiIFD points outside
        (folder / 'bad.RAF').write_bytes(bad)
        self.assertIsNone(lens_profile.read(folder / 'bad.RAF'))


class Geometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as folder:
            path = raf(folder)
            cls.both, cls.light = lens_profile.read(path), lens_profile.read(path, 'vignetting')
        cls.straight = replace(cls.both, vignetting=None)
        cls.true = scene()

    def test_a_barrel_frame_comes_back_straight(self):
        height, width = self.true.shape[:2]
        fixed = lens_profile.apply(drawn_by_the_lens(self.true, self.straight), self.straight)
        smaller = lens_profile.scale(self.straight, width, height)
        cx, cy = (width - 1) / 2, (height - 1) / 2
        y, x = np.mgrid[0:height, 0:width].astype(np.float32)
        wanted = cv2.remap(self.true, (x - cx) / smaller + cx, (y - cy) / smaller + cy, cv2.INTER_CUBIC)
        inner = (slice(40, -40), slice(40, -40))
        difference = np.abs(fixed[inner].astype(np.int32) - wanted[inner])
        # Two bicubic resamplings of sharp dots: within a few hundredths of the dots' height, and no dot out of place
        # (a dot half a pixel off would differ by a tenth of its height, 3000).
        # Measured: 398 and 6.0; uncorrected 17769 and 371; with the table read by the true radius 10749 and 97.
        self.assertLess(np.percentile(difference, 99.9), 700)
        self.assertLess(difference.mean(), 15)
        self.assertLess(smaller, 1.)
        self.assertGreater(smaller, .95)

    def test_the_corrected_frame_has_no_empty_edge(self):
        for width, height in ((1200, 800), (800, 1200), (7752, 5178), (3876, 2589)):
            edge = [(width / 2) ** 2 + (height / 2) ** 2, (min(width, height) / 2) ** 2, (max(width, height) / 2) ** 2]
            corner, short, long = lens_profile.source_factor(self.straight, width, height, edge)
            self.assertAlmostEqual(short, 1., places=4)          # the centre of the short sides stays
            self.assertLess(long, 1.)
            self.assertLess(corner, long)
        self.assertAlmostEqual(lens_profile.scale(self.straight, 7752, 5178), lens_profile.scale(self.straight, 3876, 2589), places=5)
        self.assertAlmostEqual(lens_profile.scale(self.straight, 7752, 5178), lens_profile.scale(self.straight, 5178, 7752), places=6)
        self.assertEqual(lens_profile.scale(self.light, 7752, 5178), 1.)

    def test_a_pincushion_lens_keeps_its_corners(self):
        with TemporaryDirectory() as folder:
            cushion = replace(lens_profile.read(raf(folder, distortion=[-v / 3 for v in BARREL])), vignetting=None)
        corner, short, long = lens_profile.source_factor(cushion, 1200, 800, [600 ** 2 + 400 ** 2, 400 ** 2, 600 ** 2])
        self.assertAlmostEqual(corner, 1., places=4)
        self.assertLess(short, 1.)
        self.assertGreater(lens_profile.scale(cushion, 1200, 800), 1.)

    def test_the_light_lost_towards_the_edge_comes_back(self):
        flat = np.full((800, 1200, 3), 12000, np.uint16)
        for tables in (self.light, self.both):
            dark = drawn_by_the_lens(flat, tables, light=True)
            self.assertLess(dark[4, 4, 0], 12000 * .36)
            fixed = lens_profile.apply(dark.copy(), tables)
            self.assertLess(np.abs(fixed.astype(np.int32) - 12000).max(), 12000 * .012, tables)

    def test_vignetting_alone_works_in_place_and_distortion_gives_a_new_frame(self):
        frame = drawn_by_the_lens(self.true, self.both, light=True)
        kept = frame.copy()
        self.assertIs(lens_profile.apply(frame, self.light), frame)
        self.assertFalse(np.array_equal(frame, kept))
        frame = kept.copy()
        fixed = lens_profile.apply(frame, self.both)
        self.assertIsNot(fixed, frame)
        np.testing.assert_array_equal(frame, kept)
        self.assertEqual(fixed.shape, kept.shape)
        self.assertEqual(fixed.dtype, np.uint16)

    def test_the_gain_stops_at_white_and_at_three_stops(self):
        bright = np.full((400, 600, 3), 60000, np.uint16)
        self.assertEqual(lens_profile.apply(bright.copy(), self.light)[2, 2].tolist(), [65535] * 3)
        with TemporaryDirectory() as folder:
            black_corner = lens_profile.read(raf(folder, light=[90., 70., 50., 30., 20., 10., 5., 2., 1.]), 'vignetting')
        dim = np.full((400, 600, 3), 1000, np.uint16)
        self.assertEqual(lens_profile.apply(dim, black_corner)[0, 0, 0], 8000)        # 100 / 12.5

    def test_threads_give_the_same_pixels(self):
        frame = drawn_by_the_lens(self.true, self.both, light=True)
        np.testing.assert_array_equal(lens_profile.apply(frame.copy(), self.both, 1), lens_profile.apply(frame.copy(), self.both, 4))
        np.testing.assert_array_equal(lens_profile.apply(frame.copy(), self.light, 1), lens_profile.apply(frame.copy(), self.light, 4))

    def test_half_size_is_the_same_correction(self):
        big = drawn_by_the_lens(self.true, self.both, light=True)
        small = cv2.resize(big, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        a = cv2.resize(lens_profile.apply(big, self.both), None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA).astype(np.float64)
        b = lens_profile.apply(small, self.both).astype(np.float64)
        error = np.mean((a[20:-20, 20:-20] - b[20:-20, 20:-20]) ** 2)
        self.assertGreater(10 * np.log10(65535. ** 2 / error), 40.)

    def test_no_tables_changes_nothing(self):
        frame = self.true.copy()
        self.assertIs(lens_profile.apply(frame, None), frame)
        np.testing.assert_array_equal(frame, self.true)


class Settings(unittest.TestCase):
    def test_the_option(self):
        self.assertEqual(LEGACY.lens_correction, 'embedded')
        self.assertEqual(raw_engine.LENS_CORRECTIONS, ('embedded', 'always', 'vignetting', 'off'))
        self.assertEqual(raw_engine.DETAIL_FIELDS, (*raw_engine.CLEAN_FIELDS, 'lens_correction', 'ai_denoise'))
        self.assertEqual(raw_engine.CLEAN_FIELDS, ('colour_noise', 'luma_noise', 'hot_pixels', 'sharpen', 'look', 'false_colour'))
        after = (*raw_engine.FRAME_FIELDS, *raw_engine.LOOK_FIELDS, *raw_engine.LENS_FIELDS, *raw_engine.SHADE_FIELDS,
                 *raw_engine.COLOUR_FIELDS)
        self.assertEqual(tuple(asdict(LEGACY))[-len(raw_engine.DETAIL_FIELDS) - len(after):],
                         (*raw_engine.DETAIL_FIELDS, *after))                                               # field order
        with self.assertRaises(ValueError):
            RawOptions(lens_correction='lensfun')

    @staticmethod
    def as_saved_before(state):
        """The record as 2.5.0-dev.1 wrote it: without the setting."""
        data = json.loads(zlib.decompress(edit_state.encode_state(state)))
        del data['settings']['raw']['lens_correction']
        return zlib.compress(json.dumps(data).encode())

    def test_a_record_keeps_what_it_says(self):
        for mode in raw_engine.LENS_CORRECTIONS:
            state = edit_state.EditSettings(raw=replace(LEGACY, lens_correction=mode))
            self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).raw.lens_correction, mode)

    def test_an_earlier_record_with_nothing_placed_gets_the_correction(self):
        state = edit_state.EditSettings(tone=40, raw=replace(LEGACY, sharpen=.7))
        self.assertEqual(edit_state.decode_state(self.as_saved_before(state)).raw, replace(LEGACY, sharpen=.7))

    def test_an_earlier_record_that_placed_something_keeps_its_geometry(self):
        placed = (dict(strokes=(Stroke('heal', ((.50, .4), (.50, .68)), .055, 1.),)),
                  dict(optics=Optics(masks=(LightMask('radial', (.5, .5), (.8, .5), exposure=.4),))),
                  dict(negative=Negative('color', (.2, .3), 0., 1.)))
        for parts in placed:
            state = edit_state.EditSettings(**parts)
            self.assertEqual(edit_state.decode_state(self.as_saved_before(state)).raw.lens_correction, 'vignetting', parts)
            # Said by the record itself, it is kept.
            self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).raw.lens_correction, 'embedded')

    def test_a_stored_colour_match_holds_only_on_the_frame_it_was_fitted_to(self):
        before = replace(LEGACY, look='camera', lens_correction='off')
        digest = same_scene.decode_digest(before, Negative())
        for changed in (replace(before, lens_correction='vignetting'), replace(before, lens_correction='embedded')):
            self.assertNotEqual(same_scene.decode_digest(changed, Negative()), digest)


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
class Fixture(unittest.TestCase):
    """The X-T5 fixture through `load_photo` at preview size: off, vignetting only and both."""

    @classmethod
    def setUpClass(cls):
        from tone_relay import imaging, raw_develop
        cls.tables = lens_profile.read(QA / 'X-T5.RAF')
        cls.frames, cls.stages = {}, {}
        with patch.dict(os.environ, {'TONERELAY_XTRANS_PASSES': '1'}):
            for mode in ('off', 'vignetting', 'embedded', 'off again'):
                options = replace(LEGACY, lens_correction=mode.split()[0])
                cls.frames[mode] = imaging.load_photo(QA / 'X-T5.RAF', 3800, raw_options=options).image
                cls.stages[mode] = raw_develop.stage_times()

    def test_the_file_carries_tables(self):
        self.assertEqual(len(self.tables.knots), 9)
        self.assertLess(self.tables.distortion[-1], -2.)
        self.assertLess(self.tables.vignetting[-1], 90.)

    def test_off_is_the_develop_without_the_step(self):
        np.testing.assert_array_equal(self.frames['off'], self.frames['off again'])
        self.assertNotIn('lens', self.stages['off'])
        self.assertIn('lens', self.stages['embedded'])
        self.assertIn('lens', self.stages['vignetting'])

    def test_the_size_stays(self):
        self.assertEqual({frame.shape for frame in self.frames.values()}, {self.frames['off'].shape})

    def test_the_corners_get_their_light_back(self):
        grey = {mode: cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY).astype(np.float64) for mode, frame in self.frames.items()}
        height, width = grey['off'].shape
        corners = lambda g: np.mean([g[:height // 10, :width // 10].mean(), g[:height // 10, -width // 10:].mean(),
                                     g[-height // 10:, :width // 10].mean(), g[-height // 10:, -width // 10:].mean()])
        centre = lambda g: g[height * 2 // 5:height * 3 // 5, width * 2 // 5:width * 3 // 5].mean()
        for mode in ('vignetting', 'embedded'):
            lift = (corners(grey[mode]) / centre(grey[mode])) / (corners(grey['off']) / centre(grey['off']))
            self.assertGreater(lift, 1.03, mode)

    def test_the_picture_moves_as_the_table_says(self):
        """A window half way out: the content sits where the distortion table puts it, within a pixel and a half."""
        off, fixed = (cv2.cvtColor(self.frames[mode], cv2.COLOR_RGB2GRAY).astype(np.float32) for mode in ('off', 'embedded'))
        height, width = off.shape
        # A barrel lens: the corrected frame is drawn smaller about the centre, so it reads from farther out there.
        self.assertGreater(float(lens_profile.source_factor(replace(self.tables, vignetting=None), width, height, [1.])[0]), 1.01)
        size, found = 256, []
        window = cv2.createHanningWindow((size, size), cv2.CV_32F)
        band = lambda g: cv2.GaussianBlur(g, (0, 0), 1.5) - cv2.GaussianBlur(g, (0, 0), 8.)
        for fx, fy in ((.3, .5), (.7, .5), (.5, .25), (.5, .75), (.3, .3), (.7, .7)):
            cx, cy = int(fx * width), int(fy * height)
            a, b = (g[cy - size // 2:cy + size // 2, cx - size // 2:cx + size // 2] for g in (off, fixed))
            (sx, sy), response = cv2.phaseCorrelate(band(a), band(b), window)
            if response < .2:
                continue
            px, py = cx - (width - 1) / 2, cy - (height - 1) / 2
            source = float(lens_profile.source_factor(replace(self.tables, vignetting=None), width, height, [px * px + py * py])[0])
            # The corrected frame shows at p what the uncorrected one has at p x source: content at q moved to q / source.
            found.append((sx - (px / source - px), sy - (py / source - py)))
        self.assertGreaterEqual(len(found), 2, 'the fixture has too little texture where the test looks')
        self.assertLess(np.abs(np.array(found)).max(), 1.5)

    def test_the_vignetting_alone_moves_nothing(self):
        off, light = (cv2.cvtColor(self.frames[mode], cv2.COLOR_RGB2GRAY).astype(np.float32) for mode in ('off', 'vignetting'))
        height, width = off.shape
        size = 256
        band = lambda g: cv2.GaussianBlur(g, (0, 0), 1.5) - cv2.GaussianBlur(g, (0, 0), 8.)
        cx, cy = int(.3 * width), int(.3 * height)
        a, b = (g[cy - size // 2:cy + size // 2, cx - size // 2:cx + size // 2] for g in (off, light))
        (sx, sy), _ = cv2.phaseCorrelate(band(a), band(b), cv2.createHanningWindow((size, size), cv2.CV_32F))
        self.assertLess(max(abs(sx), abs(sy)), .2)


if __name__ == '__main__':
    unittest.main()
