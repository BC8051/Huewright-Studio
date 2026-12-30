"""Borders in an export, collages and before-and-after pictures as files (3.2): `social_export`, `exports` with a frame."""
from concurrent.futures import CancelledError
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tracemalloc
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

import test_export_versions32 as versions32  # noqa: E402
from tone_relay import export_presets, exports, social_export, social_layout  # noqa: E402
from tone_relay.batch import as_edited, process_batch  # noqa: E402
from tone_relay.color import Color, build_cube  # noqa: E402
from tone_relay.edit_state import EditSettings, encode_state  # noqa: E402
from tone_relay.export_presets import BUILT_IN, Preset, VersionNames, ready  # noqa: E402
from tone_relay.exports import Formats, Target, export_photo  # noqa: E402
from tone_relay.film import BUILTINS, Film  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.output_finish import Sharpening, Watermark, sharpen_output  # noqa: E402
from tone_relay.social_layout import Cell, Collage, Frame, Pair  # noqa: E402

TIFF = Formats(tiff=True, plain_names=True)


class Case(versions32.Folder):
    def setUp(self):
        super().setUp()
        self.entries = [replace(self.entry(self.photo(f'in/p{number}.jpg', size, number)), grade=Color(exposure=.1 * number), crop=crop, geometry=geometry, film=film)
                        for number, (size, crop, geometry, film) in enumerate((
                            ((360, 240), (.1, .1, .8, .7), Geometry(), Film()), ((240, 360), (0., 0., 1., 1.), Geometry(turns=1), Film.for_preset(BUILTINS['portra400'])),
                            ((300, 300), (0., 0., 1., 1.), Geometry(angle=3.), Film())))]

    def alone(self, photo, name='alone'):
        """The photo as an export of it alone writes it, at full size."""
        cube, state = as_edited(photo)
        path, = export_photo(photo.source, self.folder, name, TIFF, cube, photo.optics, photo.portrait, photo.strokes, photo.analysis, state=state)
        picture = tifffile.imread(path)
        path.unlink()
        return picture

    def target(self, name='sheet', formats=TIFF):
        return Target(self.out, name, formats)


class Frames(Case):
    def test_a_version_with_a_border(self):
        frame, sharp = Frame(.05, '4:5', '#203040'), Sharpening('screen', .6)
        preset = Preset('k', 'IG', 'tiff', 200, sharpen='screen', amount=60, metadata=False, frame=frame)
        mark = Watermark(versions32.MARK)
        result, = process_batch([self.entries[0]], destination=self.out, names=VersionNames([ready(preset, self.out, 'IG', mark), *self.versions(BUILT_IN[0])]))
        self.assertEqual(result.problems, [])
        whole = tifffile.imread(result.outputs[1])
        np.testing.assert_array_equal(tifffile.imread(result.outputs[0]), social_layout.framed(whole, frame, 200, mark, sharpening=sharp))
        self.assertEqual(tifffile.imread(result.outputs[0]).shape, (200, 160, 3))
        np.testing.assert_array_equal(whole, self.alone(self.entries[0]))           # (the version beside it has none)

    def test_without_a_frame_the_new_code_is_not_reached(self):
        self.assertIsNone(Preset('k', 'n', frame=Frame()).formats().frame)
        with patch.object(social_layout, 'framed', side_effect=AssertionError('reached')):
            for formats in (*versions32.KINDS, Preset('k', 'n', 'jpeg', 100, frame=Frame()).formats()):
                self.assertTrue(export_photo(self.source, self.out, f'{len(self.files())}', formats, self.cube, state=self.state))

    def test_the_frame_is_kept_with_the_preset(self):
        for frame in (None, Frame(.05, '4:5', '#203040'), Frame(.1), Frame(.03, '3:4', more={'corner': 2})):
            preset = Preset('k', 'n', frame=frame)
            self.assertEqual(export_presets.from_json(export_presets.to_json([preset])), (preset,))
        self.assertNotIn('frame', json.loads(export_presets.to_json(BUILT_IN))['presets'][0])


class Sheets(Case):
    def test_a_collage_has_the_photos_as_they_are_exported(self):
        layout = Collage((1, 2), (Cell(), Cell(True, .2, .9), Cell(False)), '4:5', .02, .03, '#102030')
        path, = social_export.collage(self.entries, layout, 200, self.target())
        sheet = tifffile.imread(path)
        self.assertEqual(sheet.shape, (200, 160, 3))
        expected = social_layout.blank(160, 200, '#102030')
        for photo, box, cell in zip(self.entries, social_layout.boxes(layout, 160, 200), layout.cells):
            social_layout.put(expected, box, self.alone(photo), cell, sharpening=social_export.SCREEN)
        np.testing.assert_array_equal(sheet, expected)
        self.no_pieces()

    def test_before_and_after(self):
        photo, pair = self.entries[1], Pair(True, gap=.02, margin=.05)
        marks = Watermark(versions32.MARK, anchor='top-left'), None
        path, = social_export.before_after(photo, pair, 300, self.target(), marks=marks)
        sheet, after = tifffile.imread(path), self.alone(photo)
        plain = replace(photo, grade=Color(), film=Film())
        before = self.alone(plain)
        self.assertFalse(np.array_equal(before, after))
        (wide, high), places = social_layout.pair_plan(after.shape[1], after.shape[0], pair, 300)
        self.assertEqual(sheet.shape, (high, wide, 3))
        for image, (left, top, width, height), mark in zip((before, after), places, marks):
            expected = social_layout.apply_watermark(sharpen_output(social_layout.resized(image, width, height), social_export.SCREEN), mark)
            np.testing.assert_array_equal(sheet[top:top + height, left:left + width], expected)

    def test_before_is_the_photo_without_any_edit_but_as_it_is_cut(self):
        neutral = social_export.without_edit(self.entries[0])
        cube, state = as_edited(neutral)
        own = EditSettings(crop=self.entries[0].crop, geometry=self.entries[0].geometry)
        self.assertEqual((state.grade, state.optics, state.portrait, state.strokes, state.match, state.film, state.crop, state.geometry),
                         (own.grade, Optics(), own.portrait, (), None, Film(), own.crop, own.geometry))
        np.testing.assert_array_equal(cube, build_cube())

    def test_the_settings_of_a_photo_are_those_of_its_batch_export(self):
        seen = []
        with patch('tone_relay.batch.export_groups', side_effect=lambda *arguments, **_: seen.append((arguments[5], arguments[8]))):
            process_batch(self.entries, destination=self.out, formats=TIFF)
        for photo, (cube, state) in zip(self.entries, seen):
            np.testing.assert_array_equal(as_edited(photo)[0], cube)
            self.assertEqual(encode_state(as_edited(photo)[1]), encode_state(state))

    def test_one_photo_in_memory_at_a_time(self):
        photos = [replace(self.entry(self.photo(f'large{number}.jpg', (1500, 1000), number)), crop=(0., 0., 1., 1.)) for number in range(2)]

        held = {}

        def look(text):
            held.setdefault(text.split(' · ')[0], tracemalloc.get_traced_memory()[0])
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        social_export.collage((photos * 5)[:9], Collage((3, 3, 3), (Cell(),) * 9), 600, self.target(), look)
        begun = [held[f'拼圖 {number}/9'] for number in range(1, 10)]
        self.assertLess(max(begun) - min(begun), 1e6)               # (a photo that was kept would be 9 MB more, each)

    def test_what_is_said_and_what_goes_wrong(self):
        said = []
        layout = Collage((1, 2), (Cell(),) * 3)
        social_export.collage(self.entries, layout, 100, self.target(), said.append)
        self.assertIn('拼圖 2/3 · p1.jpg · 正在套用局部修飾和顏色…', said)
        broken = replace(self.entries[1], source=self.folder / 'gone.jpg')
        with self.assertRaisesRegex(ValueError, '「gone.jpg」無法處理'):
            social_export.collage([self.entries[0], broken, self.entries[2]], layout, 100, self.target('b'))

        def stop(text):
            if text.startswith('拼圖 3/3'):
                raise CancelledError('stop')
        with self.assertRaises(CancelledError):
            social_export.collage(self.entries, layout, 100, self.target('c'), stop)
        with self.assertRaises(FileExistsError):                                    # never over a file
            social_export.collage(self.entries, layout, 100, self.target())
        self.assertEqual(self.files(), ['sheet.tif'])
        self.no_pieces()

    def test_the_preview_shows_the_edit(self):
        for photo in self.entries:
            shown, whole = social_export.shown(photo, 200)
            self.assertTrue(whole)
            exported = self.alone(photo)
            self.assertEqual(max(shown.shape[:2]), 200)
            self.assertLess(abs(shown.shape[1] / shown.shape[0] - exported.shape[1] / exported.shape[0]), .02)
            small = social_layout.resized(exported, shown.shape[1], shown.shape[0])
            self.assertLess(np.abs(shown.astype(float) - small).mean() / 65535, .02)
        with patch('tone_relay.preview.PreviewRenderer.render', side_effect=ValueError('no model')):
            self.assertFalse(social_export.shown(self.entries[0], 100)[1])


if __name__ == '__main__':
    unittest.main()
