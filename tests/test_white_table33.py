"""3.3: a colour selection keeps what it selects when the white balance of the RAW is changed afterwards (owner 2027-01-02
18:44): `colour_range.on_frame`, `white_table.py`, and every place that renders a photo with its settings."""
from concurrent.futures import CancelledError
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import cv2
import numpy as np

from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw
import test_edit_qa28 as qa
from tone_relay import colour_range as C, white_table
from tone_relay.color import as_float, build_cube
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.film_negative import Negative
from tone_relay.imaging import LightMask, MaskPart, Optics, as_shot_kelvin, load_photo
from tone_relay.raw_engine import RawOptions
from tone_relay.retouch import Retouch

COLOUR = (.6, .5, .3)


def alike(a, b):
    """How much of two selections is in both."""
    return float(np.minimum(a, b).sum() / max(np.maximum(a, b).sum(), 1e-6))


def raw_file(folder, name='a.ARW', seed=1):
    picture = scene(960, 640, seed)
    return write_raw(Path(folder) / name, sensor=mosaic(picture), jpeg=jpeg_of(picture))


class Kind(unittest.TestCase):
    def test_the_kind_says_the_white_balance_only_where_it_is_not_the_cameras(self):
        plain = C.kind_of(COLOUR)
        self.assertEqual(plain, 'colour@0.6000,0.5000,0.3000/0.35')
        picked = C.kind_of(COLOUR, .2, 5000)
        self.assertEqual(picked, 'colour@0.6000,0.5000,0.3000/0.20/5000')
        self.assertEqual(C.parse(picked), (COLOUR, .2))
        self.assertEqual(C.clean(picked), picked)
        self.assertEqual(C.with_range(picked, .5), C.kind_of(COLOUR, .5, 5000))
        for wrong in ('/', '/0', '/900', '/30000', '/5e3', '/nan', '/5000/5000', '|5000', '|5000>', '|1>2', '|5000>x#a'):
            self.assertIsNone(C.parse(plain + wrong), wrong)

    def test_what_a_frame_is_told_is_in_no_record(self):
        masks = (LightMask(C.kind_of(COLOUR), (.5, .5), (.7, .5), exposure=.5, operation='union', operand=C.kind_of(COLOUR, .1),
                           parts=(MaskPart(C.kind_of(COLOUR, .6, 4000), 'add'), MaskPart('linear', 'subtract'))),
                 LightMask('sky', (.5, .5), (.7, .5), exposure=.5))
        optics = Optics(masks=masks)
        told = C.on_frame(optics, RawOptions(wb_kelvin=3000), Negative(), 5200, 'a.ARW')
        mask = told.masks[0]
        self.assertTrue(mask.kind.startswith(C.kind_of(COLOUR) + '|5200>3000#'), mask.kind)
        self.assertIn('|5200>3000#', mask.operand)
        self.assertIn('/4000|4000>3000#', mask.parts[0].kind)
        self.assertEqual((mask.parts[1], told.masks[1]), (masks[0].parts[1], masks[1]))
        self.assertTrue(all(C.is_kind(kind) for kind in mask.ai_kinds))
        self.assertEqual(C.as_stored(told), optics)
        self.assertEqual(C.clean(mask.kind), masks[0].kind)
        self.assertEqual(decode_state(encode_state(EditSettings(optics=told))).optics.masks, masks)

    def test_nothing_is_told_where_nothing_changed(self):
        optics = Optics(masks=(C.mask_for(COLOUR),))
        never = mock.Mock(side_effect=AssertionError('asked'))
        self.assertIs(C.on_frame(optics, RawOptions(), Negative(), never, 'a.ARW'), optics)
        self.assertIs(C.on_frame(optics, RawOptions(wb_kelvin=3000), Negative(), None, 'a.jpg'), optics)           # (no RAW)
        self.assertIs(C.on_frame(optics, RawOptions(wb_kelvin=3000), Negative(), 3000, 'a.ARW'), optics)           # (the camera's own)
        self.assertIs(C.on_frame(optics, RawOptions(wb_kelvin=3000), replace(Negative(), mode='color'), 5200, 'a.ARW'), optics)
        picked = Optics(masks=(C.mask_for(COLOUR, kelvin=3000),))
        self.assertIs(C.on_frame(picked, RawOptions(wb_kelvin=3000), Negative(), never, 'a.ARW'), picked)
        other = Optics(masks=(LightMask('sky', (.5, .5), (.7, .5)),))
        self.assertIs(C.on_frame(other, RawOptions(wb_kelvin=3000), Negative(), never, 'a.ARW'), other)


class Selection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.path = raw_file(cls.folder.name)
        cls.photos = {kelvin: load_photo(cls.path, 1560, raw_options=RawOptions(wb_kelvin=kelvin)) for kelvin in (0, 3200, 4500, 9000)}
        cls.as_shot = C.as_shot_of(cls.photos[0])

    def selected(self, picked, frame, place):
        photo = self.photos[frame]
        kind = C.kind_of(C.sample(self.photos[picked].image, place), kelvin=picked)
        told = C.on_frame(Optics(masks=(C.mask_for(COLOUR),)), RawOptions(), Negative(), None, self.path)
        told = C.on_frame(replace(told, masks=(replace(told.masks[0], kind=kind),)), RawOptions(wb_kelvin=frame), Negative(),
                          C.as_shot_of(photo), self.path)
        return C.matte(photo.image, told.masks[0].kind), C.matte(photo.image, kind)

    def test_the_same_is_selected_whatever_the_white_balance(self):
        self.assertIsNotNone(self.as_shot)
        self.assertEqual(as_shot_kelvin(self.path, RawOptions()), self.as_shot)
        before = []
        for picked in (0, 9000):
            for place in ((.2, .3), (.5, .5), (.8, .7)):
                whole, _ = self.selected(picked, picked, place)
                for frame in self.photos:
                    now, was = self.selected(picked, frame, place)
                    with self.subTest(picked=picked, frame=frame, place=place):
                        self.assertGreater(alike(whole, now), .9 if frame in (picked, 4500) else .6)
                    if frame != picked:
                        before.append(alike(whole, was) < alike(whole, now))
        self.assertTrue(all(before))

    def test_a_photo_that_cannot_be_developed_again_has_the_matrix(self):
        image = as_float(self.photos[9000].image)
        white_table._tables.clear()
        near = white_table.back(image, 'nobody', 5000, 9000)
        np.testing.assert_array_equal(near, white_table._matrix(image, 9000, 5000))
        name = white_table.token(self.path, RawOptions())
        np.testing.assert_array_equal(white_table.back(image, name, 5000, 9000, make=False), near)
        self.assertEqual(len(white_table._tables), 0)
        self.assertFalse(np.array_equal(white_table.back(image, name, 5000, 9000), near))
        with mock.patch.object(white_table, '_made', side_effect=AssertionError):       # (made once)
            white_table.back(image, name, 5000, 9000)

    def test_a_cancelled_preview_leaves_nothing(self):
        white_table._tables.clear()

        def stop(*_):
            raise CancelledError('x')
        name = white_table.token(self.path, RawOptions())
        with self.assertRaises(CancelledError):
            white_table.back(as_float(self.photos[0].image), name, 9000, 5000, progress=stop)
        self.assertEqual(len(white_table._tables), 0)

    def test_the_name_is_the_photo_and_its_options_but_for_the_white_balance(self):
        name = white_table.token(self.path, RawOptions())
        self.assertEqual(name, white_table.token(self.path, RawOptions(wb_kelvin=3000, ai_denoise=.5)))
        self.assertNotEqual(name, white_table.token(self.path, RawOptions(look='scene')))
        self.assertLess(len(C.kind_of(COLOUR, .35, 25000) + f'|25000>25000#{name}'), 80)


class Window(qa.Driven):
    def setUp(self):
        super().setUp()
        self.raw = raw_file(self.folder)
        self.w.add_files([str(self.raw)])
        self.wait(lambda: any(shot.path == self.raw for shot in self.w.photos), 'the RAW in the list')

    def show_raw(self):
        self.show(next(index for index, shot in enumerate(self.w.photos) if shot.path == self.raw))
        self.settled()

    def test_in_the_window_and_in_the_file(self):
        w = self.w
        self.show_raw()
        shot = w.current
        as_shot = C.as_shot_of(shot.photo)
        kind = C.kind_of(C.sample(w.preview_renderer.adjusted, (.4, .4)))
        w._change_photo('t', optics=replace(shot.optics, masks=(LightMask(kind, (.5, .5), (.7, .5), exposure=1.5, feather=0.),)))
        w._queue_preview(1)
        self.settled()
        chosen = w.display_ai_mattes[kind].copy()
        w._change_photo('t', raw=replace(shot.raw, wb_kelvin=as_shot + 700))
        w._queue_preview(1)
        self.settled()
        self.wait(lambda: shot.decoded_options[0].wb_kelvin == as_shot + 700, 'developed again')
        self.settled()
        self.assertEqual(shot.optics.masks[0].kind, kind)               # the record is as it was
        self.assertGreater(alike(chosen, w.display_ai_mattes[kind]), .95)
        # The file has the selection of the preview.
        found = []
        true = C.matte

        def seen(image, asked, **options):
            found.append((asked, true(image, asked, **options)))
            return found[-1][1]
        state = EditSettings.from_edit(shot)
        with mock.patch.object(C, 'matte', side_effect=seen):
            made = export_photo(shot.file, self.folder, 'file', Formats(tiff=True), build_cube(None, 0, 0, 0, shot.grade), shot.optics, Retouch(),
                                state=state)
        self.assertTrue(made)
        (asked, matte), = found
        self.assertIn(f'|{as_shot}>{as_shot + 700}#', asked)
        here = w.display_ai_mattes[kind]
        self.assertGreater(alike(here, cv2.resize(matte, here.shape[::-1], interpolation=cv2.INTER_AREA)), .95)
        self.assertEqual(decode_state(encode_state(state)).optics.masks, shot.optics.masks)
        # A colour picked now says the white balance it was picked at.
        w.mask_page.colour_for = None, 'add'
        w.mask_page.colour_picked((.6, .6))
        self.assertTrue(shot.optics.masks[-1].kind.endswith(f'/{as_shot + 700}'), shot.optics.masks[-1].kind)
        self.settled()
        self.assertIn(shot.optics.masks[-1].kind, w.display_ai_mattes)


if __name__ == '__main__':
    unittest.main()
