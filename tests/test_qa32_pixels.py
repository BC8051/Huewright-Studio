"""3.2 in one tree: places where a photo was not one picture everywhere (benchmarks/integration32/one_picture.py found them)."""
from dataclasses import fields, replace
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from test_compare32 import array  # noqa: E402
from test_match_region33 import MODELS, PERSON, recoloured  # noqa: E402
from test_sky32 import new_sky  # noqa: E402
from tone_relay import (colour_template, compare_view, light_scene, match_region, model_store, one_person, scene_effects, sky, sky_store,  # noqa: E402
                        social_export)
from tone_relay.batch import BatchPhoto, BatchReference, as_edited, process_batch  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.color_gpu import accelerator  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.exports import Formats, Target, export_targets  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.imaging import Optics, load_photo, resize_photo  # noqa: E402
from tone_relay.photo_copies import path_of  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402
from tone_relay import eye_look  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch, analyze, analyze_pose  # noqa: E402


def for_export(path, state):
    values = {field.name: getattr(state, field.name) for field in fields(BatchPhoto) if hasattr(state, field.name)}
    return BatchPhoto(**{**values, 'source': path, 'preview': None, 'analysis': None, 'protect': state.skin / 100,
                         'tone': state.tone / 100, 'chroma': state.chroma / 100})


class Scene(unittest.TestCase):
    """A photo, a sky picture, and in the place of the scene and depth models (not in the source package) a sky at the top."""
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.addCleanup(setattr, model_store, '_STORE', model_store.store())
        model_store.configure_store(self.folder / 'data' / 'models')
        self.addCleanup(accelerator.set_enabled, accelerator.enabled)
        accelerator.set_enabled(False)

        def area(image, known=None, progress=None):
            small = resize_photo(image, sky.WORK)
            share = np.zeros(small.shape[:2], np.float32)
            share[:round(.4 * len(share))] = 1.
            return sky.Area(small, share)

        def near(image):
            h, w = image.shape[:2]
            return scene_effects.Scene((h, w), np.repeat(np.linspace(0, 1, h, dtype=np.float32)[:, None], w, 1), 'depth', .6, ())
        for target, value in ((sky, area), (scene_effects, near)):
            patch = mock.patch.object(target, 'look', value)
            patch.start()
            self.addCleanup(patch.stop)
        cv2.imwrite(str(self.folder / 'sky.png'), new_sky()[..., ::-1])
        self.sky = sky_store.add(self.folder / 'sky.png').edit(across=.5)
        down, across = np.mgrid[:480, :720].astype(np.float32)
        pixels = np.stack((down * 60 + 9000, across * 40 + 12000, (down + across) * 25 + 15000), -1).astype(np.uint16)
        self.photo = self.folder / 'photo.tif'
        tifffile.imwrite(self.photo, pixels, photometric='rgb')

    def file(self, state, **known):
        taken = []
        cube, _ = as_edited(for_export(self.photo, state))
        outcome, = export_targets(self.photo, (Target(None, '', Formats(tiff=True), take=lambda image: taken.append(image.copy())),), cube,
                                  state.optics, state.portrait, state.strokes, None, state=state, **known)
        self.assertIsNone(outcome.error)
        return taken[0]


class Turned(Scene):
    """Room 3 turns a new sky and the falling of snow against the turns of the photo (`scene_effects.facing`); what room 2 and room 1
    draw by themselves (two photos side by side, the preview of a collage, even faces) did not, and showed the sky on its side."""
    def test_what_is_drawn_outside_of_the_editor_has_the_sky_and_the_snow_of_the_file(self):
        snow = replace(scene_effects.start('snow'), amount=.6, angle=30.)
        for shape in (Geometry(turns=1), Geometry(flip=True), Geometry(turns=2, angle=4.)):
            state = EditSettings(Color(exposure=.1), Optics(sky=self.sky, scene_effects=snow), geometry=shape)
            file = ((self.file(state).astype(np.uint32) + 128) // 257).astype(np.uint8)
            _, small, left_out = compare_view.develop(self.photo, state, lambda: None)
            self.assertFalse(left_out)
            self.assertLessEqual(np.abs(array(small).astype(int) - file).max(), 1, ('side by side', shape))
            seen, whole = social_export.shown(for_export(self.photo, state), 720)
            self.assertTrue(whole)
            self.assertEqual(seen.shape, file.shape)            # (a straightened photo was 420 px long there, whatever was asked for)
            self.assertLess(np.abs(seen / 257. - file).mean(), .6, ('collage', shape))


class Shaded(Scene):
    """The manual vignetting (room 1) is laid on the frame after it was reduced for the preview. An export of a photo nobody has opened
    reduced the full-size frame that had it already, and looked for persons, sky, distance and light on slightly other pixels."""
    def test_the_frame_everything_is_found_on_is_the_one_of_the_preview(self):
        noisy = np.random.default_rng(3).integers(0, 65535, (1500, 2100, 3), dtype=np.uint16)
        tifffile.imwrite(self.photo, noisy, photometric='rgb')
        raw = replace(LEGACY, vignetting=70., distortion=20.)
        seen, full = load_photo(self.photo, light_scene.SIDE, raw_options=raw).image, load_photo(self.photo, raw_options=raw).image
        np.testing.assert_array_equal(light_scene.frame(self.photo, full, raw, Negative()), seen)
        state = EditSettings(optics=Optics(scene_effects=replace(scene_effects.start('snow'), amount=.7)), raw=raw)
        opened, unseen = self.file(state, light_frame=seen, developed=lambda: full), self.file(state)
        np.testing.assert_array_equal(opened, unseen)


@MODELS
class Looked(Scene):
    """Eyes, spots and the form of a face are looked for once for a photo, by who asks first (`skin_steps._found`): in the window the
    preview. For a photo nobody opened it was the full-size frame made smaller, which is the preview's frame to the last bit only while
    nothing is laid on after the reduction; with the manual vignetting of room 1 the eyes of a batch's file lay elsewhere (seven of eight
    random settings on two persons, up to 62 of 255)."""
    def test_a_shaded_photo_nobody_opened_is_retouched_where_the_window_does_it(self):
        one = cv2.resize(load_photo(PERSON).image, (1100, 1100), interpolation=cv2.INTER_CUBIC)       # (the portrait is 512 px)
        tifffile.imwrite(self.photo, np.hstack((one, recoloured(one)[:, ::-1])), photometric='rgb')
        raw = replace(LEGACY, vignetting=61.4, vignetting_midpoint=27.)
        seen, full = load_photo(self.photo, light_scene.SIDE, raw_options=raw).image, load_photo(self.photo, raw_options=raw).image
        people = one_person.of(analyze(seen), seen).persons
        self.assertEqual(len(people), 2)
        for mine in (dict(acne=.8), dict(face_form=.7), dict(eye_veins=.7, lips=.3)):
            portrait = replace(Retouch(), smooth=.5, **mine)
            place = people[1].place
            portrait = one_person.kept(portrait, place, replace(one_person.seen(portrait, place), smooth=.9, blush=.5,
                                                                **{name: .7 for name in eye_look.AMOUNTS}))
            state = EditSettings(raw=raw, portrait=portrait)
            unseen = self.file(state)
            known = analyze(seen)
            if portrait.needs_pose:
                known = analyze_pose(seen, known)
            PreviewRenderer(keep_going=True, scopes=False).render(seen, (None, 1, 1, 0, state.grade, None, ()), state.optics, portrait, (), known,
                                                                  state.film, frame_shape=seen.shape[:2], lens_path=self.photo, origin=seen)
            taken = []
            cube, _ = as_edited(for_export(self.photo, state))
            outcome, = export_targets(self.photo, (Target(None, '', Formats(tiff=True), take=lambda image: taken.append(image.copy())),), cube,
                                      state.optics, portrait, (), known, state=state, light_frame=seen, developed=lambda: full)
            self.assertIsNone(outcome.error)
            np.testing.assert_array_equal(unseen, taken[0], list(mine))


class Damaged(unittest.TestCase):
    def test_a_packed_tiff_that_was_cut_short_says_so(self):
        """(3.1.0 as well: the text of the unpacking library was shown as it is, 'libdeflate_zlib_decompress returned LIBDEFLATE_BAD_DATA'.)"""
        with TemporaryDirectory() as folder:
            whole = np.random.default_rng(1).integers(0, 65535, (300, 400, 3), dtype=np.uint16)
            for packed in ('deflate', 'lzw', 'zstd'):
                path = Path(folder) / f'{packed}.tif'
                tifffile.imwrite(path, whole, photometric='rgb', compression=packed, rowsperstrip=32)
                np.testing.assert_array_equal(load_photo(path).image, whole)
                data = path.read_bytes()
                path.write_bytes(data[:len(data) * 6 // 10] + bytes(len(data) * 4 // 10))
                with self.assertRaises(ValueError) as said:
                    load_photo(path)
                self.assertIn('檔案不完整、已損壞', str(said.exception), packed)


class Tiny(unittest.TestCase):
    def test_rows_without_numbers_from_the_face_detector_are_left_out_quietly(self):
        """(3.1.0 as well: a photo of 17 x 31 px and one of 20000 x 60 px gave 'invalid value encountered in add' at each look for eyes.)"""
        import warnings
        from tone_relay import eyes
        rows = np.zeros((3, 15), np.float32)
        rows[0, :4] = 2, 3, 10, 8
        rows[1, :4] = np.inf, 1, -np.inf, 4
        rows[2, 5] = np.nan

        class Detector:
            def setInputSize(self, size):
                pass

            def detect(self, image):
                return 1, rows.copy()
        with mock.patch.object(eyes, '_detector', Detector), warnings.catch_warnings():
            warnings.simplefilter('error')
            found = eyes._boxes(np.zeros((17, 31, 3), np.uint8))
        self.assertEqual(len(found), 1)
        np.testing.assert_allclose(found[0, :4], (2 / 31, 3 / 17, 10 / 31, 8 / 17), rtol=1e-6)


@MODELS
class Template(unittest.TestCase):
    """A colour template (room 3) laid on a photo and its virtual copies (room 2) in one batch: they have one source file. What was found
    for each was kept under the file, so all had the parts, and the one person, of the version that came last."""
    def test_a_photo_and_its_copy_keep_their_own_person(self):
        with TemporaryDirectory() as folder:
            one = resize_photo(load_photo(PERSON).image, 420)
            path = Path(folder) / 'two.png'
            pair = np.hstack((one, recoloured(one)[:, ::-1]))
            tifffile.imwrite(path.with_suffix('.tif'), pair, photometric='rgb')
            path = path.with_suffix('.tif')
            template = colour_template.Template('x', colour_template.measure(match_region.on_photo(recoloured(one), Retouch(), (), None), recoloured(one)))
            people = one_person.of(analyze(pair), pair).persons
            self.assertEqual(len(people), 2)
            wanted = [match_region.at(('hair', 'clothes'), person.place) for person in people]
            photos = [replace(for_export(path, EditSettings()), match_regions=regions) for regions in wanted]
            anchor = replace(photos[0], match_regions=('hair', 'clothes'))
            for workers in (1, 2):
                run = colour_template.ForBatch(template, ('hair', 'clothes'), (.8, .9, .3))
                results = process_batch(photos, BatchReference(run, 'scene', anchor, .8, .9, .3), workers=workers)
                self.assertEqual([run.regions_of(result.fit) for result in results], wanted)
                self.assertEqual(sorted(str(name) for name in run.done), sorted(map(str, (path, path_of(path, 1)))))
                self.assertEqual({id(entry[0]) for entry in run.done.values()}, {id(result.fit) for result in results})


if __name__ == '__main__':
    unittest.main()
