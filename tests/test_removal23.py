"""Confirmed regions, alpha export and source-protection regression checks."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import zlib
from base64 import b64encode

import cv2
import numpy as np

from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.removal import Selection, compose_mask, write_cutout
from tone_relay.retouch import Stroke, render_retouch


class RegionTests(unittest.TestCase):
    def setUp(self):
        self.rgb = np.random.default_rng(23).integers(65536, size=(126, 203, 3), dtype=np.uint16)
        self.mask = np.zeros(self.rgb.shape[:2], np.uint8)
        self.mask[28:75, 35:115] = 255

    def test_manual_protection_wins_over_add_growth_and_feather(self):
        changes = np.zeros_like(self.mask, np.int8)
        changes[25:40, 88:135] = 1
        changes[44, 60] = -1
        p = SimpleNamespace(id=2, mask=self.mask / 255.)
        target, keep = compose_mask(self.mask, changes, [p], {2}, 10, 5)
        self.assertFalse(target[keep > 0].any())
        self.assertTrue(target[30, 121] > 0)
        target, keep = compose_mask(self.mask, changes, [p], set(), 10, 5)
        self.assertEqual(target[44, 60], 0)
        self.assertEqual(target[44, 61], 255)

    def test_old_stroke_and_each_selection_roundtrip(self):
        before = self.rgb.copy()
        old = Stroke('dodge', ((.8, .9),), .03, .5)
        for method in ('heal', 'clone', 'solid', 'blur'):
            with self.subTest(method=method):
                region = Selection.make(self.mask, method)
                stroke = Stroke('region', ((.2, .3),), .01, 1., (.5, .4), region)
                saved = decode_state(encode_state(EditSettings(strokes=(old, stroke))))
                self.assertEqual(saved.strokes, (old, stroke))
                out = render_retouch(self.rgb, strokes=saved.strokes[1:])
                self.assertEqual(out.dtype, self.rgb.dtype)
                np.testing.assert_array_equal(out[self.mask == 0], before[self.mask == 0])
                self.assertFalse(np.array_equal(out, before))
                np.testing.assert_array_equal(self.rgb, before)

    def test_candidate_count_bound_and_reopen(self):
        from tone_relay.model_store import LAMA_COMPACT
        region = replace(Selection.make(self.mask, 'heal'), method='lama', model=LAMA_COMPACT.version)
        for i in range(12):
            region = region.regenerate()
        self.assertEqual(len(set(region.candidates)), 8)
        selected = replace(region, seed=region.candidates[2])
        stroke = Stroke('region', ((.2, .3),), .01, .38, selection=selected)
        saved = decode_state(encode_state(EditSettings(strokes=(stroke,))))
        self.assertEqual(saved.strokes[0], stroke)
        with self.assertRaises(ValueError):
            replace(selected, seed=0).mask()

    def test_invalid_regions_rejected_before_render(self):
        region = Selection.make(self.mask, 'solid')
        for bad in [replace(region, width=10000), replace(region, color=(1000, 0, 0)),
                    replace(region, alpha=b64encode(zlib.compress(b'a'*1_000_000)).decode()),
                    replace(region, method='lama', model='unknown')]:
            with self.assertRaises(ValueError):
                bad.mask()

    def test_large_native_heal_unchanged_outside(self):
        rgb = np.zeros((1200, 2421, 3), np.uint16)
        rgb[:] = 35199
        mask = np.zeros((400, 807), np.uint8)
        mask[90:92, 8:797] = 255
        actual = cv2.resize(mask, rgb.shape[1::-1], interpolation=cv2.INTER_NEAREST_EXACT)
        rgb[actual > 0] = 0
        brush = Stroke('region', ((.5, .5),), .01, 1., selection=Selection.make(mask, 'heal'))
        result = render_retouch(rgb, strokes=(brush,))
        self.assertTrue(np.all(result[actual == 0] == 35199))
        self.assertGreater(result[actual > 0].mean(), 29500)

    def test_transparent_and_custom_png_protect_original_files(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.png'
            write_cutout(path, self.rgb, self.mask)
            data = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), -1)
            self.assertEqual(data.dtype, np.uint16)
            np.testing.assert_array_equal(data[..., 3], np.uint16(255-self.mask)*257)
            self.assertFalse(data[self.mask == 255, :3].any())
            np.testing.assert_array_equal(data[self.mask == 0, :3], self.rgb[self.mask == 0, ::-1])
            old = path.read_bytes()
            with self.assertRaises(FileExistsError):
                write_cutout(path, self.rgb, self.mask)
            self.assertEqual(path.read_bytes(), old)
            other = path.with_name('replace.png')
            write_cutout(other, self.rgb, self.mask, backdrop=np.full((20, 80, 3), 51000, np.uint16))
            result = cv2.imdecode(np.frombuffer(other.read_bytes(), np.uint8), -1)
            self.assertTrue(np.all(result[self.mask == 255] == 51000))
            np.testing.assert_array_equal(result[self.mask == 0], self.rgb[self.mask == 0, ::-1])

    def test_the_cutout_has_the_photos_turn_and_crop(self):
        from tone_relay.crop import crop_pixels
        from tone_relay.geometry import Geometry, apply_pixels
        crop = (.25, .1, .75, .9)

        def saved(**options):
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / 'test.png'
                write_cutout(path, self.rgb, self.mask, crop=crop, **options)
                return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), -1)
        turned = Geometry(turns=1, flip=True)
        pixels, alpha = (crop_pixels(apply_pixels(plane, turned), crop) for plane in (self.rgb, self.mask))
        found = saved(geometry=turned)
        np.testing.assert_array_equal(found[..., 3], np.uint16(255 - alpha) * 257)
        np.testing.assert_array_equal(found[alpha == 0, :3], pixels[alpha == 0, ::-1])
        self.assertEqual(saved(geometry=turned, backdrop=np.full((20, 80, 3), 51000, np.uint16)).shape, pixels.shape)
        with TemporaryDirectory() as tmp:               # straightened: the empty corners are transparent
            path = Path(tmp) / 'test.png'
            write_cutout(path, self.rgb, np.zeros_like(self.mask), geometry=replace(Geometry(), rotate=20.))
            corner = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), -1)[0, 0]
        self.assertEqual(corner[3], 0)

    def test_dust_rejects_lines_and_limits_candidates(self):
        from tone_relay.removal import dust_candidates
        rgb = np.full_like(self.rgb, 33000)
        rgb[30:33, 48:51] = 10000
        rgb[60:63, 90:93] = 16000
        rgb[90:92, 20:120] = 1000
        mask, count = dust_candidates(rgb)
        self.assertEqual(count, 2)
        self.assertFalse(mask[90:92].any())
        mask, count = dust_candidates(rgb, limit=1)
        self.assertEqual(count, 1)
        self.assertTrue(mask[31, 49])
