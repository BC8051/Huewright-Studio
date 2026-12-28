"""3.1, the three features together: what is stored, copied and handed on (integration test, area A).

A photo names the retouching steps it was made with (`Retouch.method`), the version of its lamps (`Optics.light_model`) and
whether its lens stays uncorrected for the sake of older edits (`EditSettings.lens_kept`). No way of copying may change a part
of a photo that was not copied.
"""
from dataclasses import fields, replace
import os
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import test_lens_records31 as lens
import test_shortcuts25 as keys
from test_relight2_wiring31 import Models

from tone_relay import copy_settings, desktop, look_thumbnail
from tone_relay.color import Color
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, MovedRecord, encode_state
from tone_relay.imaging import Optics
from tone_relay.relight import StudioLight
from tone_relay.reshape import Reshape
from tone_relay.retouch import METHOD, Analysis, Retouch, Stroke

HEAL = Stroke('heal', ((.5, .5),), .02, 1.)
OLD_SPOTS = EditSettings(portrait=Retouch(method=1), strokes=(HEAL,))      # a photo of 3.0.1 with its dust healed, as it is read
NEW_SPOTS = EditSettings(strokes=(HEAL,))
LAMPS = (StudioLight(kind='spot', x=.2, y=.3, tilt=40., azimuth=200., strength=.8), StudioLight(x=.8, y=.4, use_depth=False))
OLD = EditSettings(grade=Color(exposure=.3), portrait=Retouch(smooth=.5, method=1), strokes=(HEAL,), optics=Optics(studio_lights=LAMPS))
TODAY = replace(OLD, portrait=Retouch(smooth=.5), optics=Optics(studio_lights=LAMPS, light_model=2, light_ambient=.3))


def paste(source, target, groups=copy_settings.DEFAULT):
    return replace(target, **copy_settings.chosen(source, target, groups))


class Method(unittest.TestCase):
    """The strokes are not among what is copied unless the user asks for them: they keep the steps they were drawn with."""

    def test_a_source_without_retouching_leaves_the_healed_spots_as_they_are(self):
        for portrait in (Retouch(), Retouch(shape=Reshape(waist=.2))):
            source = EditSettings(grade=Color(exposure=.5), portrait=portrait)
            made = paste(source, OLD_SPOTS)
            self.assertEqual((made.portrait, made.strokes, made.grade.exposure), (replace(portrait, method=1), (HEAL,), .5))

    def test_healed_spots_that_were_not_copied_hand_no_method_on(self):
        source = replace(OLD_SPOTS, grade=Color(exposure=.5))
        self.assertEqual(paste(source, EditSettings()).portrait, Retouch())         # (its next retouch has the steps of today)
        self.assertEqual(paste(source, NEW_SPOTS).portrait.method, METHOD)

    def test_a_retouch_and_copied_spots_take_their_method_along(self):
        source = EditSettings(portrait=Retouch(acne=.5, method=1))
        self.assertEqual(paste(source, EditSettings()).portrait, source.portrait)
        for source, target in ((OLD_SPOTS, EditSettings()), (OLD_SPOTS, NEW_SPOTS), (NEW_SPOTS, OLD_SPOTS)):
            made = paste(source, target, copy_settings.IDS)
            self.assertEqual((made.portrait, made.strokes), (source.portrait, source.strokes))
        idle = EditSettings(portrait=Retouch(method=1))                             # (its sliders were set back to 0)
        self.assertEqual(paste(idle, OLD_SPOTS, copy_settings.IDS).portrait, Retouch())


class KeptLens(lens.Window):
    def test_a_match_of_the_photos_own_holds_after_a_paste(self):
        """A same-scene match is refused when the develop settings are others than those it was made with: the correction every
        photo starts with, taken over from a photo of today, would cost an older photo its match."""
        self.open(old__ARW=lens.aged(replace(EditSettings(grade=Color(exposure=.5)), **lens.paired())),
                  new__ARW=encode_state(replace(EditSettings(grade=Color(exposure=.2)), **lens.paired())), plain__ARW=None)
        with patch.object(self.w, '_file_digest_soon', return_value=None):
            for source, groups, exposure in (('new', None, .2), ('new', copy_settings.DEFAULT, .2), ('plain', {'tone', 'detail'}, 0.)):
                self.show(source)
                self.w._copy_photo_settings(groups)
                self.show('old')
                shot = self.w.current
                own = shot.match_p1
                self.w._paste_photo_settings()
                self.assertEqual((shot.grade.exposure, shot.raw.lens_correction, shot.lens_kept), (exposure, 'off', True))
                self.assertIs(shot.match_p1, own)
                self.assertIsNone(self.w._same_scene_problem(shot))
                self.w._undo()
                self.settled()

    def test_a_match_that_is_replaced_does_not_hold_the_lens(self):
        old = replace(EditSettings(), **lens.paired(), lens_kept=True, raw=replace(EditSettings().raw, lens_correction='off'))
        for groups in (copy_settings.IDS, copy_settings.DEFAULT):
            made = paste(EditSettings(grade=Color(exposure=.2)), old, groups)
            self.assertEqual((made.match_p1, made.raw.lens_correction, made.lens_kept), (None, 'embedded', False))


class Thumbnails(unittest.TestCase):
    def test_the_spots_are_drawn_with_the_method_of_the_photo(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tone_relay import preview
        drawn = []

        def render(self, source, color, optics, portrait, *_, **__):
            drawn.append(portrait)
            return (np.zeros((40, 60, 3), np.uint16),)
        with TemporaryDirectory() as folder, patch.object(preview.PreviewRenderer, 'render', render):
            path = keys.photo(Path(folder) / 'a.jpg')
            for state in (OLD_SPOTS, NEW_SPOTS):
                look_thumbnail.render(path, state)
        self.assertEqual([portrait.method for portrait in drawn], [1, METHOD])


class Window(keys.Window):
    def setUp(self):
        super().setUp()
        self.detections = []
        self.w._request_detection = lambda *_, **__: self.detections.append(self.w.current.path.name)

    def give(self, row, state):
        for name, value in state.changes().items():
            setattr(self.w.photos[row], name, value)

    def test_a_photo_with_healed_spots_alone_is_not_searched_for_faces(self):
        """(3.0.1 did not; a photo of that version names method 1, which is no retouch by itself.)"""
        self.give(1, OLD_SPOTS)
        self.show(1)
        self.w._show_photo(self.w.current)
        self.settled()
        self.assertEqual(self.detections, [])
        self.give(1, replace(OLD_SPOTS, portrait=Retouch(smooth=.3, method=1)))
        self.w._show_photo(self.w.current)
        self.settled()
        self.assertEqual(set(self.detections), {'photo1.jpg'})

    def test_nor_when_its_edits_are_brought_over_to_a_new_name(self):
        self.show(1)
        for state, searched in ((OLD_SPOTS, []), (replace(OLD_SPOTS, portrait=Retouch(smooth=.3, method=1)), ['photo1.jpg'])):
            self.detections.clear()
            self.w._apply_moved({self.w.current.path: MovedRecord(str(self.folder / 'old name.jpg'), state, CatalogMark())})
            self.settled()
            self.assertEqual(sorted(set(self.detections)), searched)

    def test_the_spots_on_screen_are_those_of_the_file(self):
        """Healed spots need no analysis and are drawn without waiting for one, with the photo's method."""
        from tone_relay.color import build_cube
        from tone_relay.exports import Formats, export_photo
        import tifffile
        Image.fromarray(np.random.default_rng(1).integers(40, 210, (600, 800, 3), dtype=np.uint8)).save(self.folder / 'noise.png')
        self.w.add_files([str(self.folder / 'noise.png')])
        self.wait(lambda: len(self.w.photos) == 4, 'the photo in the list')
        self.show(3)
        seen = []
        for number, state in enumerate((OLD_SPOTS, NEW_SPOTS)):
            self.give(3, state)
            self.w._queue_preview()
            self.settled()
            self.assertIsNone(self.w.current.analysis)
            seen.append(self.w.preview_pixels.copy())
            made = export_photo(self.folder / 'noise.png', self.folder, f'out{number}', Formats(raw_dng=False, tiff=True),
                                build_cube(None, .65, .85, .4, Color()), state.optics, state.portrait, state.strokes, state=state)
            self.assertTrue((tifffile.imread(made[0]) == seen[-1]).all(), number)
        self.assertFalse((seen[0] == seen[1]).all())

    def test_the_batch_offers_no_retouch_where_there_is_none(self):
        self.give(0, OLD_SPOTS)
        self.show(0)
        asked = []
        with patch.object(self.w, '_ask_export', side_effect=lambda *_, **values: asked.append(values['stylize_portraits'])):
            self.w._export_batch()
            self.give(0, replace(OLD_SPOTS, portrait=Retouch(smooth=.3, method=1)))
            self.w._export_batch()
        self.assertEqual(asked, [False, True])

    def test_a_batch_with_the_retouch_of_this_photo_and_the_spots_of_the_others(self):
        self.give(1, OLD_SPOTS)
        shape = Retouch(shape=Reshape(waist=.2))
        shot = self.w.photos[1]
        self.assertEqual(self.w._snapshot(shot, shape).portrait, replace(shape, method=1))
        self.assertEqual(self.w._snapshot(self.w.photos[2], shape).portrait, shape)

    def test_a_batch_says_that_the_lens_was_kept(self):
        """(It is written into the DNG with the RAW data; settings copied from that file would switch off the correction
        of other photos.)"""
        from tone_relay import batch
        for shot, kept in zip(self.w.photos, (True, False)):
            shot.raw, shot.lens_kept = replace(shot.raw, lens_correction='off'), kept
        states = []
        with patch.object(batch, 'export_groups', side_effect=lambda *args, **_: states.append(args[8])):
            from tone_relay.exports import Formats
            batch.process_batch([self.w._snapshot(shot) for shot in self.w.photos[:2]], destination=self.folder,
                                formats=Formats(tiff=True))
        self.assertEqual([(state.raw.lens_correction, state.lens_kept) for state in states], [('off', True), ('off', False)])




class AllThree(lens.Window):
    """A Sony photo of 3.0.1 with a retouch, a healed spot and lamps: its lens, its retouch and its lamps each stay as they were
    until the user asks for the new one, one by one, and each can be undone by itself."""

    def setUp(self):
        change = patch.dict(os.environ, HUEWRIGHT_RELIGHT_PANEL='1')
        change.start()
        self.addCleanup(change.stop)
        Models(self)                # (before the window: it is closed before they are taken away)
        super().setUp()

    def open(self, **records):
        change = patch.object(desktop.MainWindow, '_request_detection', lambda *_, **__: None)      # (no face model runs here)
        change.start()
        self.addCleanup(change.stop)
        super().open(**records)

    def now(self):
        shot = self.w.current
        return shot.raw.lens_correction, shot.lens_kept, shot.portrait.method, shot.optics.light_model

    def do(self, work):
        work()
        self.settled()
        return self.now()

    def test_each_upgrade_by_itself_and_back(self):
        self.open(old__ARW=lens.aged(OLD), new__ARW=None)
        self.show('old')
        w, first = self.w, ('off', True, 1, 1)
        self.assertEqual(self.now(), first)
        self.assertFalse(w.method_renew.isHidden() or w.studio_controls.upgrade_lights.isHidden() or w.lens_note.isHidden())
        # (undone, it is written as this version writes it)
        seen = [(first, lens.settings_in(encode_state(EditSettings.from_edit(w.current))), w.preview_pixels.copy())]
        for step, expected in ((w.method_renew.click, ('off', True, METHOD, 1)),
                               (w.studio_controls.upgrade_lights.click, ('off', True, METHOD, 2)),
                               (lambda: self.choose('embedded'), ('embedded', False, METHOD, 2)),
                               (lambda: self.choose('off'), ('off', False, METHOD, 2))):
            self.assertEqual(self.do(step), expected)
            seen.append((expected, self.stored('old'), w.preview_pixels.copy()))
        self.assertTrue(w.method_renew.isHidden() and w.studio_controls.upgrade_lights.isHidden())
        self.assertEqual(seen[2][1]['features'], {'portrait': METHOD, 'lighting': 2})
        self.assertIs(seen[0][1]['lens_kept'], True)
        self.assertNotIn('features', seen[0][1])
        for step, order in ((w._undo, seen[-2::-1]), (w._redo, seen[1:])):
            for expected, stored, picture in order:
                self.assertEqual((self.do(step), self.stored('old')), (expected, stored))
                self.assertTrue((w.preview_pixels == picture).all(), expected)

    def test_the_other_way_round_and_after_a_restart(self):
        self.open(old__ARW=lens.aged(OLD))
        self.show('old')
        self.assertEqual(self.do(self.w.studio_controls.upgrade_lights.click), ('off', True, 1, 2))
        self.assertEqual(self.do(lambda: self.choose('always')), ('always', False, 1, 2))
        self.assertEqual(self.do(self.w.method_renew.click), ('always', False, METHOD, 2))
        self.assertEqual(self.do(self.w._undo), ('always', False, 1, 2))
        state = EditSettings.from_edit(self.w.current)
        self.stored('old')
        path = self.w.current.path
        self.assertTrue(EditStore(self.root / 'catalog.sqlite3').read_many([path])[path].says_the_same(state))

    def test_pasted_onto_a_new_photo_and_reset(self):
        self.open(old__ARW=lens.aged(OLD), new__ARW=None, other__JPG=None)
        self.show('old')
        self.w._copy_photo_settings()
        for name, corrected in (('new', 'embedded'), ('other', 'embedded')):
            self.show(name)
            self.assertEqual(self.do(self.w._paste_photo_settings), (corrected, False, 1, 1))
            self.assertTrue(self.w.current.edited)
            self.do(self.w._reset_selected_photos)
            self.assertFalse(self.w.current.edited)
            stored = self.stored(name)
            self.assertEqual((stored, 'features' in stored), (lens.settings_in(encode_state(EditSettings())), False))
        self.show('old')
        self.do(self.w._reset_selected_photos)
        self.assertEqual(self.stored('old'), lens.settings_in(encode_state(EditSettings())))
        self.do(self.w._undo)
        self.assertEqual(self.now(), ('off', True, 1, 1))

    def test_a_batch_of_photos_never_opened_is_that_of_the_open_ones(self):
        records = dict(old__ARW=lens.aged(OLD), plain__ARW=lens.aged(EditSettings()), spots__NEF=lens.aged(OLD_SPOTS),
                       lamps__JPG=lens.aged(replace(OLD, portrait=Retouch(), strokes=())), today__ARW=encode_state(TODAY))
        self.open(**records)
        closed = {shot.path.stem: self.w._snapshot(shot) for shot in self.w.photos}
        for name in closed:
            self.show(name)
        opened = {shot.path.stem: self.w._snapshot(shot) for shot in self.w.photos}
        same = [item.name for item in fields(closed['old']) if item.name not in ('preview', 'analysis')]
        for name, photo in closed.items():
            self.assertIsNone(photo.preview)
            self.assertIsNotNone(opened[name].preview)
            for field in same:
                self.assertEqual(getattr(photo, field), getattr(opened[name], field), (name, field))
        from tone_relay.exports import Formats
        from tone_relay.batch import process_batch
        import tifffile
        made = []
        for number, photos in enumerate((closed, opened)):
            folder = self.root / f'out{number}'
            folder.mkdir()
            analysed = [replace(photo, analysis=Analysis(np.zeros((0, 15), np.float32), None, pose_checked=True)) for photo in photos.values()]
            results = process_batch(analysed, destination=folder, formats=Formats(raw_dng=False, tiff=True))
            self.assertEqual([result.problems for result in results], [[]] * len(photos))
            made.append([tifffile.imread(result.outputs[0]) for result in results])
        for name, first, second in zip(closed, *made):
            self.assertTrue(first.shape == second.shape and (first == second).all(), name)
