"""Huewright 3.0.1: edits made on a frame with an empty margin stay on the same things in the picture.

Up to 3.0.0 the lossless files of the Sony A7 V, A1 II and RX1R III and of the Fujifilm X-T30 III and X-M5 were
developed with an empty margin at the right and the bottom (A7 V: 128 columns and 432 rows of black). 3.0.1 cuts it
off, and every fraction of the frame that an earlier version stored then means another place: a mask 8 % too high.
`tone_relay.frame_change` takes such a record to the new frame when it is read. Its first version did so for the simple
cases only: a straightened photo's crop reached into the white corner where the margin had been, a repair was lost when
the first point of its brush lay in the margin, a clone took from another distance, a stroke through the margin was
joined across the picture, a line of the Guided Upright changed its direction.

Each kind of edit is drawn here on both frames, and the drawings are laid on each other.
"""
from base64 import b64encode
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import time_ns
import unittest
from unittest.mock import patch
import zlib

import cv2
import numpy as np

from tone_relay import adobe, edit_state, frame_change, geometry, imaging
from tone_relay.creative_rays import new_edit, set_light, set_scene
from tone_relay.crop import FULL, crop_pixels
from tone_relay.edit_state import EditSettings, EditStore, decode_state, encode_state, file_signature
from tone_relay.film_negative import Negative
from tone_relay.geometry import Geometry
from tone_relay.imaging import LightMask, MaskPart, Optics
from tone_relay.lens_blur import Correction, LensBlur
from tone_relay.relight import LightShafts, StudioLight, _illumination, _shaft_holdouts
from tone_relay.removal import Selection
from tone_relay.retouch import Stroke, _apply_stroke
from synthetic_raw301 import mosaic, scene, turned_copy, write_raw

NEW = Path(os.environ.get('TR_RAW_NEW', '/nonexistent'))
WAS, NOW = (896, 640), (880, 586)               # the A7 V's frames at an eighth
FLIPS = 0, 3, 5, 6                              # as LibRaw numbers them: upright, upside down, on either side


def pack(mask):
    return b64encode(zlib.compress(np.ascontiguousarray(mask), 3)).decode('ascii')


def picture(size, seed=3):
    """Something with detail everywhere, 0 to 65535."""
    noise = np.random.default_rng(seed).random((size[1] // 8 + 2, size[0] // 8 + 2, 3)).astype(np.float32)
    return (cv2.resize(noise, size, interpolation=cv2.INTER_CUBIC).clip(0, 1) * 60000).astype(np.uint16)


class Both(unittest.TestCase):
    """The old frame (`was`) and the new one (`now`) of one picture, turned in each of the four ways."""

    def changes(self):
        for flip in FLIPS:
            yield frame_change.turned(WAS, NOW, flip)

    def cut(self, drawn, change):
        """The part of something drawn on the old frame that is the new one."""
        return drawn[change.top:change.top + change.now[1], change.left:change.left + change.now[0]]

    def same(self, old, new, change, tolerance=.012):
        self.assertGreater(float(np.ptp(new)), .5)                  # (something is drawn there at all)
        self.assertLess(float(np.abs(self.cut(old, change) - new).mean()), tolerance)

    def moved(self, change, **settings):
        return frame_change.moved(EditSettings(**settings), change)


class Places(Both):
    def test_the_new_frame_is_part_of_the_old_one(self):
        for change in self.changes():
            self.assertEqual(change.point((change.left / change.was[0], change.top / change.was[1])), (0., 0.))
            corner = (change.left + change.now[0]) / change.was[0], (change.top + change.now[1]) / change.was[1]
            np.testing.assert_allclose(change.point(corner), (1., 1.), atol=1e-12)

    def test_gradients_and_brush_masks(self):
        strokes = ((.05, False, ((.2, .3), (.5, .6), (.6, .35))), (.02, True, ((.3, .3), (.4, .5))))
        part = MaskPart('radial', 'subtract', (.45, .5), (.6, .62), .4)
        masks = (LightMask('linear', (.3, .2), (.55, .7)), LightMask('radial', (.5, .45), (.75, .7), feather=.3),
                 LightMask('radial', (.5, .45), (.75, .7), inverted=True),
                 LightMask('brush', (0., 0.), (1., 1.), feather=.4, strokes=strokes),
                 LightMask('linear', (.3, .2), (.55, .7), parts=(part, MaskPart('brush', strokes=strokes[:1]))))
        for change in self.changes():
            state = self.moved(change, optics=Optics(masks=masks))
            for before, after in zip(masks, state.optics.masks):
                self.same(before.coverage(change.was[::-1]), after.coverage(change.now[::-1]), change)

    def painted(self, strokes, size):
        grey = np.full((size[1], size[0], 3), 30000, np.uint16)
        for stroke in strokes:
            _apply_stroke(grey, stroke)
        return np.abs(grey[..., 0].astype(np.float32) - 30000) / 3000

    def test_strokes(self):
        strokes = Stroke('dodge', ((.2, .3), (.6, .5)), .04, 1.), Stroke('burn', ((.7, .7),), .05, .8)
        for change in self.changes():
            state = self.moved(change, strokes=strokes)
            self.assertEqual([stroke.strength for stroke in state.strokes], [1., .8])
            self.same(self.painted(strokes, change.was).clip(0, 1), self.painted(state.strokes, change.now).clip(0, 1),
                      change)

    def test_a_stroke_through_the_margin_is_not_joined_across_the_picture(self):
        change = frame_change.turned(WAS, NOW, 0)
        strokes = Stroke('burn', ((.2, .6), (.25, .995), (.75, .995), (.8, .6)), .015, 1.),
        state = self.moved(change, strokes=strokes)
        self.assertEqual(len(state.strokes), 2)
        old, new = self.cut(self.painted(strokes, WAS), change), self.painted(state.strokes, NOW)
        self.assertLess(float(new[:, 300:580].max()), .01)          # nothing between the two ends
        self.assertLess(float(np.abs(old - new).mean()), .03)

    def test_a_stroke_that_lay_in_the_margin_is_gone(self):
        change = frame_change.turned(WAS, NOW, 0)
        strokes = Stroke('burn', ((.2, .98), (.5, .98)), .01, 1.), Stroke('heal', ((.995, .3),), .003, 1.)
        self.assertEqual(self.moved(change, strokes=strokes).strokes, ())

    def test_a_clone_takes_from_as_far_away_as_before(self):
        for change in self.changes():
            start = (.4, .985) if change.top == 0 else (.4, .015)   # its first point in the margin
            stroke = Stroke('clone', (start, (.42, .6), (.45, .5)), .02, 1., source=(.6, .4))
            for part in self.moved(change, strokes=(stroke,)).strokes:
                np.testing.assert_allclose((np.array(part.source) - part.points[0]) * change.now,
                                           (np.array(stroke.source) - stroke.points[0]) * change.was, atol=1e-6)

    def repair(self, size, box, point, **more):
        mask = np.zeros((size[1] // 2, size[0] // 2), np.uint8)
        x0, y0, x1, y1 = (round(value * side) for value, side in zip(box, mask.shape[::-1] * 2))
        mask[y0:y1, x0:x1] = 255
        return Stroke('region', (point,), .02, 1., selection=Selection(*mask.shape[::-1], pack(mask), 'solid'), **more)

    def test_the_mask_of_a_repair(self):
        for change in self.changes():
            stroke = self.repair(change.was, (.3, .35, .5, .6), (.4, .5))
            after, = self.moved(change, strokes=(stroke,)).strokes
            old, new = stroke.selection.mask(), after.selection.mask()
            self.same(cv2.resize(old, change.was) / 255., cv2.resize(new, change.now) / 255., change)

    def test_a_repair_stays_also_when_its_first_point_lay_in_the_margin(self):
        change = frame_change.turned(WAS, NOW, 0)
        stroke = self.repair(WAS, (.3, .7, .5, .99), (.4, .985))
        self.assertEqual(len(self.moved(change, strokes=(stroke,)).strokes), 1)
        self.assertEqual(self.moved(change, strokes=(self.repair(WAS, (.3, .95, .5, .99), (.4, .97)),)).strokes, ())

    def test_lights_and_shafts(self):
        lamp = StudioLight('point', x=.3, y=.6, size=.05, distance=.0, use_depth=False)
        shafts = LightShafts(amount=.5, x=.7, y=.2, mask_mode='protect', mask_x=.4, mask_y=.6, mask_rx=.2, mask_ry=.15)

        def brightest(light, size):
            rows, cols = np.arange(size[1])[:, None] + .5, np.arange(size[0])[None] + .5
            flat = np.zeros(size[::-1], np.float32), (0., 0., np.ones(size[::-1], np.float32))
            y, x = np.unravel_index(np.argmax(_illumination(light, flat, (cols, rows))), size[::-1])
            return x, y
        for change in self.changes():
            optics = self.moved(change, optics=Optics(studio_lights=(lamp,), light_shafts=shafts, relight=.5, relight_x=.2,
                                                      relight_y=.4)).optics
            (x0, y0), (x1, y1) = brightest(lamp, change.was), brightest(optics.studio_lights[0], change.now)
            self.assertLessEqual(max(abs(x0 - change.left - x1), abs(y0 - change.top - y1)), 1)
            self.same(_shaft_holdouts(shafts, change.was[::-1], None, None)[2],
                      _shaft_holdouts(optics.light_shafts, change.now[::-1], None, None)[2], change)
            self.assertEqual((optics.light_shafts.x, optics.light_shafts.y), change.point((.7, .2)))
            self.assertEqual((optics.relight_x, optics.relight_y), change.point((.2, .4)))

    def test_rays_lens_blur_film_base_and_guides(self):
        new = set_light(new_edit('window'), 0, x=.35, y=.25)
        # (as 3.0.0 wrote it, and as 3.1 does: that one marks its frame and is not carried over, but would be read alike)
        old = set_scene(set_light(new, 0, beam_rule=1), subject_rule=1)
        self.assertEqual((old.scene.count('"more"'), new.scene.count('"more"')), (0, 1))
        lens = LensBlur(enabled=True, mode='area', region=(.2, .3, .5, .6),
                        strokes=(Correction('focus', ((.3, .4), (.5, .5)), .1), Correction('blur', ((.9985, .9),), .001)))
        guides = ((.2, .1), (.25, .8)), ((.1, .5), (.9, .52))
        for change, rays in ((change, rays) for change in self.changes() for rays in (old, new)):
            state = self.moved(change, optics=Optics(rays=rays, lens=lens), negative=Negative('color', (.4, .5)),
                               geometry=Geometry(guides=guides, upright='guided'))
            light = state.optics.rays.parsed().lights[0]
            np.testing.assert_allclose((light.x, light.y), change.point((.35, .25)))
            np.testing.assert_allclose(state.optics.lens.region, (*change.point((.2, .3)), *change.point((.5, .6))))
            first = state.optics.lens.strokes[0]
            np.testing.assert_allclose(first.points, [change.point((.3, .4)), change.point((.5, .5))])
            self.assertAlmostEqual(first.size * min(change.now), .1 * min(change.was))
            np.testing.assert_allclose(state.negative.sample, change.point((.4, .5)))
            for before, after in zip(guides, state.geometry.guides):
                way = [(np.array(line[1]) - line[0]) * size for line, size in ((before, change.was), (after, change.now))]
                turn = way[0][0] * way[1][1] - way[0][1] * way[1][0]
                self.assertLess(abs(turn) / np.prod([np.hypot(*w) for w in way]), 1e-9)     # its direction

    def test_a_guide_that_ran_into_the_margin_keeps_its_direction(self):
        change = frame_change.turned(WAS, NOW, 0)
        line, = self.moved(change, geometry=Geometry(guides=(((.1, .2), (.3, .99)),))).geometry.guides
        way, before = (np.array(line[1]) - line[0]) * NOW, np.array((.2, .79)) * WAS
        self.assertAlmostEqual(way[0] / way[1], before[0] / before[1])


class Crops(Both):
    def frames(self, change):
        new = picture(change.now)
        old = np.zeros((*change.was[::-1], 3), np.uint16)
        self.cut(old, change)[:] = new
        return old, new

    def shown(self, frame, shape, crop):
        return crop_pixels(geometry.apply_pixels(frame, shape), crop)

    def test_the_crop_shows_the_same(self):
        shapes = (Geometry(), Geometry(turns=1), Geometry(turns=3, flip=True), Geometry(angle=4.), Geometry(angle=-7., turns=1))
        for change in self.changes():
            old, new = self.frames(change)
            for shape in shapes:
                crop = (.3, .32, .66, .7)
                state = self.moved(change, geometry=shape, crop=crop)
                before, after = self.shown(old, shape, crop), self.shown(new, shape, state.crop)
                self.assertLessEqual(max(abs(a - b) for a, b in zip(before.shape, after.shape)), 2, shape)
                after = cv2.resize(after, before.shape[1::-1], interpolation=cv2.INTER_AREA)
                self.assertGreater(np.corrcoef(before[..., 1].ravel(), after[..., 1].ravel())[0, 1], .97, shape)

    def test_a_crop_that_reached_into_the_margin_ends_at_the_picture(self):
        change = frame_change.turned(WAS, NOW, 0)
        np.testing.assert_allclose(self.moved(change, crop=(.1, .2, 1., 1.)).crop,
                                   (.1 * WAS[0] / NOW[0], .2 * WAS[1] / NOW[1], 1., 1.))
        self.assertEqual(self.moved(change).crop, FULL)
        self.assertEqual(self.moved(change, crop=(.2, .93, .8, 1.)).crop, FULL)     # nothing of the picture in it

    def test_a_straightened_photo_shows_no_empty_corner(self):
        """The crop tool lays the crop of a straightened photo to the corners of the frame, and those were empty."""
        for change in self.changes():
            _, new = self.frames(change)
            new = np.maximum(new, 1)
            for angle in (2.5, -2.5, 9.):
                for turns in (0, 1):
                    shape = Geometry(angle=angle, turns=turns)
                    crop = geometry.constrained(FULL, shape, *change.was)
                    after = self.moved(change, geometry=shape, crop=crop).crop
                    left = geometry.apply_pixels(new, shape, fill=0)
                    corners = crop_pixels(left, after)[2:-2, 2:-2]
                    self.assertTrue((corners.max(-1) > 0).all(), (angle, turns))
                    best = geometry.constrained(FULL, shape, *change.now)
                    area = lambda box: (box[2] - box[0]) * (box[3] - box[1])
                    self.assertGreater(area(after), .9 * area(best))

    def test_a_crop_over_a_white_corner_stays_over_it(self):
        change = frame_change.turned(WAS, NOW, 0)
        shape = Geometry(angle=10.)
        after = self.moved(change, geometry=shape, crop=(0., 0., .5, .5)).crop
        self.assertLess(after[0], .02)


FULL_EDIT = EditSettings(
    optics=Optics(masks=(LightMask('radial', (.5, .9), (.7, .99), parts=(MaskPart('brush', strokes=((.03, False, ((.4, .97),)),)),)),
                         LightMask('subject', (0., 0.), (1., 1.))),
                  light_shafts=LightShafts(amount=.4, mask_mode='protect', mask_y=.97, mask_rx=1., mask_ry=.9),
                  lens=LensBlur(enabled=True, strokes=(Correction('focus', ((.3, .4),), .95),))),
    strokes=(Stroke('heal', ((.2, .3), (.4, .99)), .24, 1.),), geometry=Geometry(angle=2.), crop=(.05, .05, .95, .95),
    negative=Negative('color', (.4, .98)))


class Records(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.change = frame_change.turned(WAS, NOW, 0)
        asked = patch.object(frame_change, 'change_of', side_effect=lambda path: self.change if 'margin' in Path(path).name else None)
        self.change_of = asked.start()
        self.addCleanup(asked.stop)
        for name in ('margin.ARW', 'other.ARW'):
            (self.root / name).write_bytes(b'photo')
        # 3.1 also takes the lens correction off such records (tests/test_lens_records31.py): here only the frame counts.
        as_is = patch.object(frame_change, 'keep_lens', side_effect=lambda state, path, *made: state)
        as_is.start()
        self.addCleanup(as_is.stop)

    def test_a_second_save_and_read_moves_nothing(self):
        path = self.root / 'margin.ARW'
        old = encode_state(FULL_EDIT, frame=False)
        first = decode_state(old, path=path)
        self.assertFalse(first.says_the_same(FULL_EDIT))
        stored = encode_state(first)
        self.assertEqual(json.loads(zlib.decompress(stored))['settings']['frame'], frame_change.version_for('photo.ARW'))
        second = decode_state(stored, path=path)
        self.assertEqual(encode_state(second), stored)
        self.assertEqual(encode_state(decode_state(old, path=path)), stored)        # (and the old one again, the same)

    def test_records_that_need_nothing_are_left_alone(self):
        plain = encode_state(replace(EditSettings(), grade=replace(EditSettings().grade, exposure=.5)), frame=False)
        self.assertTrue(decode_state(plain, path=self.root / 'margin.ARW').says_the_same(decode_state(plain)))
        self.assertTrue(decode_state(encode_state(FULL_EDIT, frame=False), path=self.root / 'x.JPG').says_the_same(FULL_EDIT))
        self.change_of.assert_not_called()              # (a folder of a thousand photos: their files are not opened)
        old = encode_state(FULL_EDIT, frame=False)
        self.assertEqual(encode_state(decode_state(old, path=self.root / 'other.ARW'), frame=False),
                         encode_state(decode_state(old), frame=False))
        self.assertTrue(decode_state(encode_state(FULL_EDIT), path=self.root / 'margin.ARW').says_the_same(FULL_EDIT))

    def test_an_odd_record_stays_as_it_was(self):
        with patch.object(frame_change, 'moved', side_effect=ZeroDivisionError), self.assertLogs(level='ERROR'):
            state = decode_state(encode_state(FULL_EDIT, frame=False), path=self.root / 'margin.ARW')
        self.assertTrue(state.says_the_same(FULL_EDIT))

    def store(self):
        return EditStore(self.root / 'data' / 'c.sqlite3')

    def old_record(self, store, path):
        path.write_bytes(b'photo ' + path.name.encode())
        with patch.object(edit_state, 'encode_state', lambda state, path=None: encode_state(state, frame=False)):
            store.save_many([(path, file_signature(path), time_ns(), FULL_EDIT)])

    def test_the_catalog_and_a_renamed_file(self):
        store, expected = self.store(), frame_change.carry_over(FULL_EDIT, self.root / 'margin.ARW')
        path, other = self.root / 'margin.ARW', self.root / 'other.ARW'
        self.old_record(store, path)
        self.old_record(store, other)
        read = store.read_many([path, other])
        self.assertTrue(read[path].says_the_same(expected))
        self.assertTrue(read[other].says_the_same(FULL_EDIT))
        (self.root / 'y').mkdir()
        target = Path(shutil.move(path, self.root / 'y' / 'margin-renamed.ARW'))
        found, unsure = store.find_moved({target: file_signature(target)})
        self.assertEqual(unsure, 0)
        self.assertTrue(found[target].state.says_the_same(expected))
        # what is taken over is stored in the new fractions, under the new name
        store.save_many([(target, file_signature(target), time_ns(), found[target].state)])
        self.assertTrue(store.read_many([target])[target].says_the_same(expected))

    def test_the_xmp_beside_the_photo_and_its_earlier_versions(self):
        path = self.root / 'margin.ARW'
        path.write_bytes(b'photo')
        expected = frame_change.carry_over(FULL_EDIT, path)
        with patch.object(adobe, 'encode_state', lambda state, path=None: encode_state(state, frame=False)):
            adobe.save_raw_sidecar(path, FULL_EDIT)
        beside = adobe.sidecar_path(path)
        self.assertTrue(adobe.read_photo_settings(path).says_the_same(expected))
        self.assertTrue(adobe.later_sidecar_settings(path, 1).says_the_same(expected))
        packet = beside.read_bytes()
        self.assertTrue(adobe.packet_settings(packet, path).says_the_same(expected))
        adobe.save_raw_sidecar(path, expected)
        self.assertTrue(adobe.read_photo_settings(path).says_the_same(expected))


class Cameras(unittest.TestCase):
    def test_other_cameras_are_not_opened(self):
        with patch.object(frame_change.raw_container, 'identity', return_value=('SONY', 'ILCE-7RM5')), \
                patch('tone_relay.imaging.open_raw') as opened, TemporaryDirectory() as folder:
            path = Path(folder) / 'a.ARW'
            path.write_bytes(b'x')
            self.assertIsNone(frame_change.change_of(path))
            self.assertIsNone(frame_change.change_of(Path(folder) / 'gone.ARW'))
        opened.assert_not_called()

    def test_a_file_that_cannot_be_read_now_is_asked_again(self):
        """The answer was kept also when a network drive had just failed: the edits then stayed where they were for the
        whole session, and were stored there with the next change."""
        with patch.object(frame_change.raw_container, 'identity', return_value=('SONY', 'ILCE-7M5')), \
                patch('tone_relay.imaging.open_raw', side_effect=OSError('gone')) as opened, TemporaryDirectory() as folder:
            path = Path(folder) / 'a.ARW'
            path.write_bytes(b'x')
            self.assertIsNone(frame_change.change_of(path))
            self.assertIsNone(frame_change.change_of(path))
        self.assertEqual(opened.call_count, 2)


class Warmth(unittest.TestCase):
    """A colour temperature is a number that is worked out from the camera's matrix. The A7 V's daylight file read 6300 K
    as shot with the earlier camera's matrix LibRaw had taken, and reads 8350 K with its own: the stored number would
    have made another, cooler picture. The number is replaced by the one with the same white balance."""

    def gains(self, path, kelvin, calibrated):
        with imaging.open_raw(path) as raw:
            raw.unpack()
            if calibrated:
                raw.calibrated(path)
            return imaging._kelvin_gains(raw, imaging._as_shot_wb(raw, path), kelvin)

    def carried(self, path, kelvin):
        old = EditSettings(raw=replace(EditSettings().raw, wb_kelvin=kelvin))
        state = decode_state(encode_state(old, frame=False), path=path)
        self.assertEqual(decode_state(encode_state(state), path=path).raw, state.raw)       # (and never again)
        return state.raw.wb_kelvin

    def same_picture(self, path, wanted, most):
        moved = 0
        for kelvin, apart in zip(wanted, most):
            now = self.carried(path, kelvin)
            before, after = np.array(self.gains(path, kelvin, False)), np.array(self.gains(path, now, True))
            self.assertLess(float(np.abs(after / before - 1).max()), apart, (path.name, kelvin, now))
            moved += now != kelvin
        return moved

    def test_a_camera_with_another_matrix_keeps_its_white_balance(self):
        with TemporaryDirectory() as folder:
            path = write_raw(Path(folder) / 'a.ARW', model='ILCE-7M5', sensor=mosaic(scene(960, 640)))
            self.assertGreaterEqual(self.same_picture(path, (3800, 4500, 5600, 7500), (.07, .045, .045, .05)), 3)

    def test_every_other_camera_keeps_its_number(self):
        with TemporaryDirectory() as folder:
            sensor = mosaic(scene(960, 640))
            for name, model in (('a.ARW', 'ILCE-7M4'), ('b.dng', 'ILCE-7M5')):
                path = write_raw(Path(folder) / name, model=model, sensor=sensor)
                with patch('tone_relay.imaging.open_raw') as opened:
                    self.assertEqual(self.carried(path, 4500), 4500)
                opened.assert_not_called()
            path = write_raw(Path(folder) / 'c.ARW', model='ILCE-7M5', sensor=sensor)
            with patch('tone_relay.imaging.open_raw') as opened:
                self.assertEqual(self.carried(path, 0), 0)          # as shot: nothing to look up
            opened.assert_not_called()

    if (NEW / 'A7V-lossless.ARW').is_file() and (NEW / 'X-T5.RAF').is_file():       # (else not there: see the end)
        def test_the_files_of_two_cameras(self):
            self.assertEqual(self.same_picture(NEW / 'A7V-lossless.ARW', (4500, 5600, 7500), (.04, .03, .03)), 3)
            self.assertEqual(self.carried(NEW / 'X-T5.RAF', 5600), 5600)


SAMPLES = {'A7V-lossless.ARW': ((7168, 5120), (7028, 4688)), 'A1II-lossless.ARW': ((8704, 6144), (8660, 5784)),
           'A1II-lossy.ARW': ((8672, 5784), (8660, 5784)), 'X-T30III.RAF': ((6264, 4176), (6252, 4175))}


class Files(unittest.TestCase):
    def test_the_frame_of_each_file_and_of_a_portrait_copy(self):
        there = {name: sizes for name, sizes in SAMPLES.items() if (NEW / name).is_file()}
        self.assertTrue(there, 'none of the files is there (scripts/fetch_new_cameras.py)')
        for name, (was, now) in there.items():
            with self.subTest(name), TemporaryDirectory() as folder:
                self.assertEqual(frame_change.change_of(NEW / name), frame_change.turned(was, now, 0))
                if not name.endswith('.ARW'):
                    continue                    # (a RAF says how it is turned elsewhere)
                copy = turned_copy(NEW / name, Path(folder) / name, 8)
                change = frame_change.change_of(copy)
                self.assertEqual((change.was, change.now), (was[::-1], now[::-1]))
                with imaging.open_raw(copy) as raw:
                    raw.unpack()
                    raw.calibrated(copy)
                    image = raw.postprocess(half_size=True, output_bps=16, gamma=(1., 1.), use_camera_wb=True,
                                            no_auto_bright=True, user_flip=None)
                self.assertEqual(image.shape[:2], (now[0] // 2, now[1] // 2))
                self.assertTrue(image[0].any() and image[-1].any() and image[:, 0].any() and image[:, -1].any())


if not NEW.is_dir():
    del Files           # not there, rather than skipped: the run of the whole suite takes a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
