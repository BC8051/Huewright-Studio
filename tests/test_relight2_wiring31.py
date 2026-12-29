"""Relighting version 2 (`Optics.light_model`): what is stored, that version 1 is never touched, one scene for the preview,
the 100 % view and the export, the drag, and the panel with its handles in a real window.

No model runs here: the depth and the small subject network are stand-ins whose answer depends on the pixels they are
given, so that a map made from another frame would show."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QWidget
import tifffile

import test_edit_qa28 as qa
from tone_relay import adobe, ai_masks, copy_settings, depth, light_scene, look_thumbnail, relight2
from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, build_cube, srgb_to_linear
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest
from tone_relay.exports import Formats, export_photo
from tone_relay.geometry import Geometry
from tone_relay.i18n import set_language
from tone_relay.imaging import Optics, load_photo, render_color
from tone_relay.model_store import DEPTH_Q4
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import StudioLight
from tone_relay.retouch import Retouch, Stroke
from tone_relay.tool_search import matching_tools

LAMP = StudioLight(kind='spot', x=.2, y=.3, tilt=40., azimuth=200., strength=.8)
SECOND = StudioLight(kind='softbox', x=.8, y=.4, tilt=30., azimuth=10., temperature=3200)
NEW = Optics(studio_lights=(LAMP, SECOND), light_model=2, light_ambient=.4)
OLD = Optics(studio_lights=(LAMP, SECOND))
PLAIN = (None, .65, .85, .4, Color(), None)
# The keys of `optics` in a record of 3.0.1, in their order.
RELEASED = ('glow halation radius threshold vignette vignette_midpoint vignette_feather texture clarity dehaze grain '
            'grain_size masks denoise bloom bloom_threshold bloom_knee bloom_radius relight relight_x relight_y '
            'relight_radius relight_distance relight_warmth relight_shadows studio_lights light_shafts diffusion_mode '
            'diffusion_amount diffusion_radius diffusion_scope lens rays denoise_detail').split()


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))


def packed(data):
    return zlib.compress(json.dumps(data).encode())


class Models:
    """Stand-ins for the networks. `runs` lists what ran."""

    def __init__(self, test, subject=True, depth_there=True):
        self.runs = []
        light_scene.forget()
        test.addCleanup(light_scene.forget)

        def estimate(image, gpu, cache, model):
            if not depth_there:
                raise ValueError('請先在模型庫安裝 Depth Anything V2 Small')
            if cache is not None and '_depth_result' in cache:
                return cache['_depth_result']
            self.runs.append('depth')
            h, w = image.shape[:2]
            size = tuple(max(14, 14 * round(side * 518 / max(h, w) / 14)) for side in (w, h))
            relative = cv2.resize(image, size, interpolation=cv2.INTER_CUBIC).astype(np.float32).sum(2) / 1e4
            result = np.clip(relative / 20, 0, 1), relative, 'CPU'
            if cache is not None:
                cache.update(_depth_key=None, _depth_result=result)
            return result

        def small(image, kind, path=None):
            if not subject:
                raise OSError('damaged')
            self.runs.append('small ' + kind)
            return cv2.resize(image, (320, 320), interpolation=cv2.INTER_AREA)[..., 0].astype(np.float32) / 65535
        for target, name, value in ((depth, '_estimate', estimate), (ai_masks, '_u2net', small),
                                    (depth, 'ready', lambda: depth_there)):
            patcher = patch.object(target, name, value)
            patcher.start()
            test.addCleanup(patcher.stop)


def never(*_, **__):
    raise AssertionError('version 2 ran for a photo that does not use it')


class Records(unittest.TestCase):
    def test_a_record_without_version_2_is_that_of_3_0_1(self):
        for optics in (Optics(), OLD, Optics(relight=.4)):
            data = record(EditSettings(optics=optics))['settings']
            self.assertEqual(list(data['optics']), RELEASED)
            self.assertNotIn('features', data)
        self.assertEqual(decode_state(encode_state(EditSettings(optics=OLD))).optics, OLD)

    def test_version_2_is_stored_and_says_so(self):
        state = EditSettings(optics=NEW)
        data = record(state)['settings']
        self.assertEqual((data['optics']['light_model'], data['optics']['light_ambient']), (2, .4))
        self.assertEqual(data['features'], {'lighting': 2})
        notes = {}
        self.assertEqual(decode_state(encode_state(state), notes).optics, NEW)
        self.assertEqual(notes, {})
        self.assertNotEqual(look_digest(state), look_digest(replace(state, optics=replace(NEW, light_ambient=.5))))
        self.assertNotEqual(look_digest(state), look_digest(replace(state, optics=OLD)))

    def test_lamps_of_a_later_version_are_drawn_as_the_latest_known_and_reported(self):
        data = record(EditSettings(optics=NEW))
        data['settings']['features'] = {'lighting': 3}
        data['settings']['optics']['light_model'] = 3
        notes = {}
        self.assertEqual(decode_state(packed(data), notes).optics, NEW)
        self.assertEqual(notes, {'lighting': 3})

    def test_a_photo_without_lamps_has_no_version(self):
        data = record(EditSettings(optics=NEW))
        data['settings']['optics']['studio_lights'] = []
        state = decode_state(packed(data))
        self.assertEqual(state.optics, Optics())
        self.assertEqual(look_digest(state), look_digest(EditSettings()))
        for model, ambient in ((None, None), ('2', 'x'), (True, -3), ([], {}), (0, 7.), (1.4, .2)):
            data = record(EditSettings(optics=NEW))
            data['settings']['optics'].update(light_model=model, light_ambient=ambient)
            optics = decode_state(packed(data)).optics
            self.assertIn(optics.light_model, (1, 2))
            self.assertTrue(0. <= optics.light_ambient <= 1.)

    def test_the_editable_dng_and_the_xmp_carry_it(self):
        state = EditSettings(optics=NEW)
        for linear in (False, True):
            packet = adobe.editable_packet(state, adobe.adobe_look(state, 'x'), linear=linear)
            self.assertEqual(adobe.packet_settings(packet).optics, NEW)

    def test_copied_settings_take_the_version_along(self):
        source, target = EditSettings(optics=NEW), EditSettings(optics=replace(OLD, glow=.3))
        self.assertEqual(copy_settings.chosen(source, target, ('lighting',))['optics'], replace(NEW, glow=.3))
        self.assertEqual(copy_settings.chosen(target, source, ('lighting',))['optics'], OLD)
        effects = copy_settings.chosen(target, source, ('effects',))['optics']
        self.assertEqual(effects, replace(NEW, glow=.3))
        self.assertIn('lighting', copy_settings.modified(source))

    def test_thumbnails_in_the_background_leave_out_what_needs_a_model(self):
        flat = replace(LAMP, use_depth=False)
        for lamps, why in (((LAMP,), 'depth'), ((replace(flat, scope='subject'),), 'ai mask'), ((flat,), '')):
            self.assertEqual(look_thumbnail.plan(EditSettings(optics=replace(NEW, studio_lights=lamps)))[1], why)


class Released(unittest.TestCase):
    """A photo with lamps of version 1 never reaches the code of version 2."""

    def test_no_render_of_version_1_calls_version_2(self):
        Models(self)
        rng = np.random.default_rng(3)
        image = cv2.resize(rng.integers(0, 65535, (30, 45, 3), dtype=np.uint16), (900, 600), interpolation=cv2.INTER_CUBIC)
        lamps = OLD.studio_lights + (replace(LAMP, kind='ring', scope='near'), replace(LAMP, kind='point', use_depth=False))
        for optics in (replace(OLD, studio_lights=lamps, glow=.3), Optics(relight=.5), Optics(glow=.4)):
            with TemporaryDirectory() as folder, patch.object(relight2, 'fields', never), \
                    patch.object(relight2, 'prepare', never), patch.object(light_scene, 'resolve', never):
                path = Path(folder) / 'a.png'
                cv2.imwrite(str(path), image[..., ::-1])
                photo = load_photo(path, light_scene.SIDE)
                preview = PreviewRenderer()
                pixels, _, _, _, mattes = preview.render(photo.image, PLAIN, optics, Retouch(), (), None)
                self.assertNotIn('_light_scene', mattes)
                live = PreviewRenderer(live=True).render(photo.image, PLAIN, optics, Retouch(), (), None, cached_ai=mattes,
                                                         base=preview.base)[0]
                self.assertEqual(live.shape, pixels.shape)
                out, = export_photo(path, folder, 'x', Formats(tiff=True), build_cube(), optics,
                                    state=EditSettings(optics=optics))
                np.testing.assert_array_equal(tifffile.imread(out), pixels)

    def test_its_light_is_the_released_arithmetic(self):
        """The lamp's light against the formula written out: the picture times 1 + light, through the released
        shoulder (`relight.apply_studio_light`), nothing else around it."""
        from tone_relay.color import as_float, linear_to_srgb, srgb_to_linear, to_u16
        from tone_relay.imaging import scale_map
        from tone_relay.relight import apply_studio_light, studio_fields
        image = np.random.default_rng(5).integers(0, 65535, (64, 90, 3), dtype=np.uint16)
        optics = Optics(studio_lights=(replace(LAMP, use_depth=False), replace(SECOND, use_depth=False)))
        planes = tuple(scale_map(Image.fromarray(plane), (64, 90), 0, 64)
                       for plane in studio_fields(None, optics, frame_shape=(64, 90)))
        expected = to_u16(linear_to_srgb(apply_studio_light(srgb_to_linear(as_float(image)), planes, optics.light_shafts)))
        np.testing.assert_array_equal(render_color(image, build_cube(), optics, use_gpu=False), expected)


class OneScene(unittest.TestCase):
    """The preview, the 100 % view, the export and a batch take the lamps' maps from the same frame."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        rng = np.random.default_rng(7)
        image = cv2.resize(rng.integers(0, 255, (90, 130, 3), dtype=np.uint8), (2600, 1800), interpolation=cv2.INTER_CUBIC)
        image = np.clip(image.astype(np.int16) + rng.integers(-20, 20, image.shape), 0, 255).astype(np.uint8)
        self.path = self.folder / 'photo.png'
        Image.fromarray(image).save(self.path)
        self.scenes = []
        fields = relight2.fields

        def seen(scene, *args, **options):
            self.scenes.append(scene)
            return fields(scene, *args, **options)
        patcher = patch.object(relight2, 'fields', seen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.models = Models(self)

    def same(self, first, second):
        for name in ('depth', 'subject'):
            a, b = getattr(first, name), getattr(second, name)
            self.assertEqual(a is None, b is None, name)
            if a is not None:
                np.testing.assert_array_equal(a, b)
        self.assertEqual(first.fine, second.fine)

    def export(self, optics, strokes=(), portrait=Retouch(), **options):
        out, = export_photo(self.path, self.folder, 'x', Formats(tiff=True), build_cube(), optics,
                            portrait, strokes, None, state=EditSettings(optics=optics, strokes=strokes, portrait=portrait),
                            **options)
        pixels = tifffile.imread(out)
        out.unlink()
        return pixels

    def test_the_side_is_the_previews(self):
        from tone_relay import desktop
        self.assertEqual(light_scene.SIDE, desktop.PREVIEW)

    def test_preview_detail_and_export(self):
        photo, full = load_photo(self.path, light_scene.SIDE), load_photo(self.path).image
        self.assertGreater(max(full.shape), max(photo.image.shape))
        repair = Stroke('heal', ((.3, .3), (.4, .35)), .02, 1.)
        push = Stroke('liquify', ((.5, .5), (.6, .5)), .1, .9)
        skin = Stroke('dodge', ((.6, .6), (.7, .6)), .05, .8)
        for name, strokes in (('plain', ()), ('repaired', (repair, skin)), ('pushed', (push,))):
            for extra in ({}, dict(denoise=.0, glow=.4, texture=.3)):
                with self.subTest(name, extra=extra):
                    optics = replace(NEW, **extra)
                    self.scenes.clear()
                    frame = photo.image.copy()          # (a new array: nothing is known of it)
                    preview = PreviewRenderer(keep_going=True, defer_v2=True)
                    shown, _, _, _, mattes = preview.render(frame, PLAIN, optics, Retouch(), strokes, None,
                                                            frame_shape=photo.size[::-1])
                    detail = PreviewRenderer(scopes=False, keep_going=True, defer_v2=True).render(
                        full, PLAIN, optics, Retouch(), strokes, None, frame_shape=photo.size[::-1], origin=frame)[0]
                    self.assertIs(self.scenes[1], self.scenes[0])
                    self.assertIs(mattes['_light_scene'], self.scenes[0])
                    warm = self.export(optics, strokes, light_frame=frame, developed=lambda: full)
                    self.assertIs(self.scenes[2], self.scenes[0])
                    self.models.runs.clear()
                    cold = self.export(optics, strokes)
                    self.assertEqual(self.models.runs, ['depth', 'small subject'])
                    self.assertIsNot(self.scenes[3], self.scenes[0])
                    self.same(self.scenes[3], self.scenes[0])
                    np.testing.assert_array_equal(warm, detail)
                    np.testing.assert_array_equal(cold, detail)

    def test_a_photo_with_a_removal_by_the_network_is_exported(self):
        """The network's repair reports its progress step by step, also when it is made for the scene."""
        from tone_relay import background

        def fill(image, mask, required_model=None, check=None):
            if check is not None:
                check()
            return np.where((mask != 0)[..., None], np.float32(.5), image)
        said = []
        strokes = (Stroke('ai_remove', ((.3, .3), (.4, .35)), .04, 1.),)
        frame = load_photo(self.path, light_scene.SIDE).image
        with patch.object(background, 'inpaint_region', fill):
            expected, _ = light_scene.for_photo(frame, NEW, strokes=strokes)
            export_photo(self.path, self.folder, 'x', Formats(tiff=True), build_cube(), NEW, Retouch(), strokes,
                         progress=lambda text: said.append(text))
        self.same(self.scenes[-1], expected)
        self.assertIn('LaMa · 局部修補', said)

    def test_a_raw_is_developed_again_at_the_previews_size(self):
        from synthetic_raw301 import mosaic, scene, write_raw
        from tone_relay.film_negative import Negative
        from tone_relay.raw_engine import LEGACY
        path = write_raw(self.folder / 'photo.ARW', model='ILCE-7M5', sensor=mosaic(scene(3600, 2400)))
        warmer = replace(LEGACY, wb_kelvin=4200)
        for options in (LEGACY, warmer):
            shown = load_photo(path, light_scene.SIDE, raw_options=options, keep_wide=True)
            self.assertEqual(max(shown.image.shape), light_scene.SIDE)
            again = light_scene.frame(path, None, options, Negative())
            np.testing.assert_array_equal(again, shown.image)
            expected, _ = light_scene.for_photo(shown.image, NEW)
            state = EditSettings(optics=NEW, raw=options)
            out, = export_photo(path, self.folder, 'raw', Formats(tiff=True), build_cube(), NEW, state=state)
            out.unlink()
            self.same(self.scenes[-1], expected)

    def test_the_scene_follows_the_content_and_not_the_skin(self):
        frame = load_photo(self.path, light_scene.SIDE).image
        first, _ = light_scene.for_photo(frame, NEW)
        for portrait in (Retouch(smooth=.5), Retouch(flyaway=.4, teeth_white=.3)):
            self.assertIs(light_scene.for_photo(frame, NEW, portrait)[0], first)
        self.assertIs(light_scene.for_photo(frame, NEW, strokes=(Stroke('burn', ((.5, .5),), .05, 1.),))[0], first)
        moved, _ = light_scene.for_photo(frame, NEW, strokes=(Stroke('heal', ((.5, .5),), .05, 1.),))
        self.assertFalse(np.array_equal(moved.depth, first.depth))
        self.assertIs(light_scene.for_photo(frame, replace(NEW, light_ambient=0.))[0], first)

    def test_a_batch_of_a_photo_never_opened_and_one_that_is_open(self):
        frame = load_photo(self.path, light_scene.SIDE).image
        expected, _ = light_scene.for_photo(frame, NEW)
        for held in (None, frame):
            photo = BatchPhoto(self.path, held, Color(), NEW, Retouch(), (), None, None, .65, .85, .4)
            result, = process_batch([photo], destination=self.folder, suffix='_b', formats=Formats(tiff=True))
            self.assertEqual(result.problems, [])
            self.same(self.scenes[-1], expected)
            self.assertEqual(self.scenes[-1] is expected, held is not None)

    def test_the_cut_out_from_the_full_frame(self):
        full, frame = load_photo(self.path).image, load_photo(self.path, light_scene.SIDE).image
        expected, _ = light_scene.for_photo(frame, NEW)
        PreviewRenderer(scopes=False).render(full, PLAIN, NEW, Retouch(), (), None, light_frame=lambda: frame)
        self.assertIs(self.scenes[-1], expected)
        PreviewRenderer(scopes=False).render(full, PLAIN, OLD, Retouch(), (), None, light_frame=never)

    def test_the_light_is_the_same_at_every_size(self):
        frame = load_photo(self.path, light_scene.SIDE).image
        scene, _ = light_scene.for_photo(frame, NEW)
        planes = []
        for size in (frame.shape[:2], (2 * frame.shape[0], 2 * frame.shape[1])):
            grey = np.full((*size, 3), .18, np.float32)
            lit = relight2.fields(scene, NEW, (1800, 2600)).apply(grey, size, 0, size[0])
            planes.append(cv2.resize(lit, frame.shape[1::-1], interpolation=cv2.INTER_AREA))
        apart = np.abs(planes[0] - planes[1])               # (the light on a surface as rough as noise: the worst case)
        self.assertLess(float(apart.mean()), .002)
        self.assertLess(float(np.percentile(apart, 99.9)), .02)

    def test_a_lamp_on_everything_never_starts_the_chosen_subject_model(self):
        frame = load_photo(self.path, light_scene.SIDE).image
        with patch.object(ai_masks, 'resolve_ai_mattes', never):
            scene, _ = light_scene.for_photo(frame, NEW)
        self.assertFalse(scene.fine)
        self.assertEqual(self.models.runs, ['depth', 'small subject'])
        on_subject = replace(NEW, studio_lights=(replace(LAMP, scope='subject'),))
        matte = np.zeros((40, 60), np.float32)
        with patch.object(ai_masks, 'resolve_ai_mattes', lambda *_, **options: {'subject': matte}):
            chosen, _ = light_scene.for_photo(frame, on_subject)
        self.assertIs(chosen.subject, matte)
        self.assertIs(light_scene.for_photo(frame, NEW)[0], scene)

    def test_the_relief_stays_when_another_lamp_is_put_on_the_subject(self):
        Models(self)
        frame = np.random.default_rng(3).integers(3000, 60000, (90, 120, 3), dtype=np.uint16)
        chosen = np.zeros((90, 120), np.float32)
        chosen[20:70, 30:90] = 1.
        with patch.object(light_scene, '_chosen_subject', lambda *a: (chosen, True)):
            whole = light_scene.for_photo(frame, NEW)[0]
            both = light_scene.for_photo(frame, replace(NEW, studio_lights=(LAMP, replace(SECOND, scope='subject'))))[0]
        self.assertIs(both.subject, chosen)
        self.assertTrue(both.fine)
        np.testing.assert_array_equal(both.relief, whole.subject)
        np.testing.assert_array_equal(both.work.surface(both).height, whole.work.surface(whole).height)

    def test_a_lamp_at_strength_0_still_holds_the_ambient_light(self):
        frame = np.full((40, 60, 3), 30000, np.uint16)
        lamp = StudioLight(use_depth=False)
        faint, dark = (render_color(frame, build_cube(), Optics(studio_lights=(replace(lamp, strength=s),), light_model=2,
                                                               light_ambient=.5), use_gpu=False) for s in (.001, 0.))
        self.assertLess(int(np.abs(faint.astype(int) - dark).max()), 400)
        self.assertLess(int(dark.max()), 20000)
        for optics in (Optics(studio_lights=(replace(lamp, strength=0.),), light_model=2),
                       Optics(studio_lights=(replace(lamp, enabled=False),), light_model=2, light_ambient=.5)):
            self.assertIs(render_color(frame, build_cube(), optics, use_gpu=False), frame)

    def test_two_renders_at_once_make_one_scene(self):
        from concurrent.futures import ThreadPoolExecutor
        frame = load_photo(self.path, light_scene.SIDE).image
        with ThreadPoolExecutor(4) as pool:
            scenes = [job.result()[0] for job in [pool.submit(light_scene.for_photo, frame, NEW) for _ in range(8)]]
        self.assertEqual({id(scene) for scene in scenes}, {id(scenes[0])})
        self.assertEqual(self.models.runs, ['depth', 'small subject'])

    def test_a_cancelled_render_leaves_no_scene_and_no_lock(self):
        from concurrent.futures import CancelledError
        frame = load_photo(self.path, light_scene.SIDE).image

        def cancel(*_):
            raise CancelledError('x')
        with self.assertRaises(CancelledError):
            light_scene.for_screen(frame, NEW, progress=cancel)
        self.assertIsNotNone(light_scene.for_photo(frame, NEW)[0].depth)

    def test_scenes_do_not_keep_photos_alive_and_are_few(self):
        from weakref import ref
        frames = [np.random.default_rng(i).integers(0, 65535, (60, 90, 3), dtype=np.uint16) for i in range(7)]
        for frame in frames:
            light_scene.for_photo(frame, NEW)
        self.assertEqual(len(light_scene._known), light_scene.KEEP)
        gone = ref(frames.pop())
        del frame
        self.assertIsNone(gone())
        light_scene.for_photo(frames[0], NEW)
        self.assertTrue(all(item.frame() is not None for item in light_scene._known))


class Missing(unittest.TestCase):
    """A model that is not there costs its lamps on screen, with the reason, and stops an export, as in version 1."""

    def setUp(self):
        self.image = np.full((300, 400, 3), 20000, np.uint16)

    def render(self, optics):
        pixels, _, _, _, mattes = PreviewRenderer(keep_going=True).render(self.image, PLAIN, optics, Retouch(), (), None)
        return pixels, mattes

    def test_without_the_depth_model(self):
        Models(self, depth_there=False)
        flat = replace(SECOND, use_depth=False)
        pixels, mattes = self.render(replace(NEW, studio_lights=(LAMP, flat)))
        self.assertIn('Depth Anything V2 Small', mattes['_skipped']['relight'])
        np.testing.assert_array_equal(pixels, self.render(replace(NEW, studio_lights=(flat,)))[0])
        pixels, mattes = self.render(NEW)                       # no lamp is left: the photo's own light stays too
        np.testing.assert_array_equal(pixels, self.image)
        with TemporaryDirectory() as folder:
            Image.fromarray((self.image >> 8).astype(np.uint8)).save(Path(folder) / 'a.png')
            with self.assertRaisesRegex(ValueError, 'AI 打光需要深度模型'):
                export_photo(Path(folder) / 'a.png', folder, 'x', Formats(tiff=True), build_cube(), NEW)
            self.assertEqual([item.name for item in Path(folder).iterdir()], ['a.png'])

    def test_without_the_small_subject_network_the_lamps_still_work(self):
        Models(self, subject=False)
        with self.assertLogs(light_scene._LOG, 'WARNING'):
            _, mattes = self.render(NEW)
        self.assertEqual(mattes['_skipped'], {})
        self.assertIsNone(mattes['_light_scene'].subject)

    def test_a_subject_that_cannot_be_found_costs_only_its_lamp(self):
        Models(self)
        with patch.object(ai_masks, 'resolve_ai_mattes', lambda *_, **options: {'_failed': {'subject': '記憶體不足'}}):
            scoped = replace(NEW, studio_lights=(replace(LAMP, scope='background'), SECOND))
            edit, scene, _ = light_scene.for_screen(self.image, scoped, skipped=(why := {}))
            self.assertEqual((edit.studio_lights, why), ((SECOND,), {'relight': '記憶體不足'}))
            self.assertIsNotNone(scene.depth)
            with self.assertRaisesRegex(ValueError, '記憶體不足'):
                light_scene.for_photo(self.image, scoped)


class Drag(unittest.TestCase):
    def test_a_drag_uses_the_scene_at_hand_and_never_a_model(self):
        models = Models(self)
        image = np.random.default_rng(2).integers(0, 65535, (300, 400, 3), dtype=np.uint16)
        settled = PreviewRenderer()
        pixels, _, _, _, mattes = settled.render(image, PLAIN, NEW, Retouch(), (), None)
        models.runs.clear()
        scenes = []
        fields = relight2.fields
        with patch.object(relight2, 'fields', lambda scene, *a, **k: scenes.append(scene) or fields(scene, *a, **k)), \
                patch.object(light_scene, 'for_photo', never), patch.object(light_scene, 'resolve', never):
            live = PreviewRenderer(live=True)
            moved = replace(NEW, studio_lights=(replace(LAMP, x=.6), SECOND))
            first = live.render(image, PLAIN, moved, Retouch(), (), None, cached_ai=mattes, base=settled.base)[0]
            live.render(image, PLAIN, moved, Retouch(), (), None, cached_ai={})                 # nothing is known yet
        self.assertEqual(models.runs, [])
        self.assertIs(scenes[0], mattes['_light_scene'])
        self.assertIsNone(scenes[1].depth)
        self.assertEqual(first.shape, pixels.shape)

    def test_a_part_of_the_full_frame_is_that_part_of_the_settled_frame(self):
        """The drag frame of a zoomed-in view."""
        Models(self)
        rng = np.random.default_rng(4)
        full = cv2.resize(rng.integers(0, 65535, (40, 60, 3), dtype=np.uint16), (2100, 1400), interpolation=cv2.INTER_CUBIC)
        frame = cv2.resize(full, (light_scene.SIDE, 1040), interpolation=cv2.INTER_AREA)
        detail = PreviewRenderer(scopes=False)
        pixels, _, _, _, mattes = detail.render(full, PLAIN, NEW, Retouch(), (), None, origin=frame)
        x0, y0, x1, y1 = region = 613, 287, 1405, 901
        part = PreviewRenderer(live=True).render(frame, PLAIN, NEW, Retouch(), (), None, cached_ai=mattes, base=detail.base,
                                                 region=region)[0]
        apart = np.abs(part.astype(np.int64) - pixels[y0:y1, x0:x1])
        self.assertLess(np.percentile(apart, 99), 655)          # (a live rig may be a little simpler than a settled one)

    def test_what_is_not_known_yet_is_drawn_flat_or_left_out(self):
        lamps = (LAMP, replace(LAMP, scope='near'), replace(LAMP, scope='subject'))
        edit, scene = light_scene.in_hand(replace(NEW, studio_lights=lamps), None)
        flat = replace(LAMP, use_depth=False)
        self.assertEqual(edit.studio_lights, (flat, replace(flat, strength=0.), replace(flat, strength=0.)))
        self.assertEqual(edit.light_ambient, NEW.light_ambient)
        self.assertEqual((scene.depth, scene.subject), (None, None))
        self.assertEqual(light_scene.in_hand(OLD, None), (OLD, None))


class Entry(unittest.TestCase):
    """The way to the lamps: closed in 2.3.2, opened again by the owner on 2026-12-29."""

    def test_it_is_open_and_one_word_closes_it(self):
        from tone_relay import studio_controls
        words = ('relight', 'AI 打光', '多光源', 'lamp')
        with patch.dict(os.environ):
            os.environ.pop('HUEWRIGHT_RELIGHT_PANEL', None)
            self.assertTrue(studio_controls.entry_open())
            for value, there in (('0', False), (' 0 ', False), ('1', True), ('', True), ('off', True)):
                os.environ['HUEWRIGHT_RELIGHT_PANEL'] = value
                self.assertEqual(studio_controls.entry_open(), there, value)
                for word in words:
                    self.assertEqual([tool.key for tool in matching_tools(word)], ['lamps'] if there else [], (value, word))
                self.assertEqual('lamps' in [tool.key for tool in matching_tools('')], there)
            with patch.object(studio_controls, 'ENTRY', False):
                os.environ.pop('HUEWRIGHT_RELIGHT_PANEL')
                self.assertFalse(studio_controls.entry_open())
                os.environ['HUEWRIGHT_RELIGHT_PANEL'] = '1'
                self.assertTrue(studio_controls.entry_open())


class Closed(qa.Driven):
    """HUEWRIGHT_RELIGHT_PANEL=0, the quick way back: the window is that of 3.0.1."""

    def setUp(self):
        change = patch.dict(os.environ, HUEWRIGHT_RELIGHT_PANEL='0')
        change.start()
        self.addCleanup(change.stop)
        self.models = Models(self)
        super().setUp()

    def test_the_window_has_no_way_to_the_lamps(self):
        self.assertFalse(hasattr(self.w, 'studio_controls'))
        self.assertIsNone(self.canvas.light_gizmo)
        self.w._open_tool('lamps')                          # (a key no table has: nothing happens)
        self.assertNotEqual(self.w.pages.currentIndex(), 4)

    def test_a_photo_with_lamps_is_drawn_with_them_either_way(self):
        plain = self.w.preview_pixels.copy()
        for optics in (OLD, NEW):
            self.assertTrue(self.w._change_photo('x', optics=optics))
            self.w._queue_preview()
            self.settled()
            self.assertFalse(np.array_equal(self.w.preview_pixels, plain))


class Panel(qa.Driven):
    """多光源 and its handles in the real window."""

    def setUp(self):
        self.models = Models(self)
        super().setUp()
        # (no model file is in this window's folder; the stand-ins answer in its place)
        active = self.w.models.active
        self.w.models.active = lambda family: DEPTH_Q4 if family == 'depth' else active(family)
        self.w.models_checked = True
        self.w._open_tool('lamps')
        self.w._sync()
        self.pump()
        self.panel, self.gizmo = self.w.studio_controls, self.canvas.light_gizmo

    @property
    def optics(self):
        return self.w.current.optics

    def set(self, optics):
        self.w._change_photo('set', optics=optics)
        self.w._sync()
        self.w._queue_preview()
        self.settled()

    def grey(self, relief=50):
        """A plain grey photo with a brighter ball in the middle, which the stand-in for the depth takes for near."""
        y, x = np.mgrid[:600, :800].astype(np.float32)
        ball = np.sqrt(np.clip(1 - ((x - 400) ** 2 + (y - 300) ** 2) / 200 ** 2, 0, 1))
        Image.fromarray(np.repeat((90 + relief * ball)[..., None], 3, 2).astype(np.uint8)).save(self.folder / 'ball.png')
        self.w.add_files([str(self.folder / 'ball.png')])
        self.wait(lambda: len(self.w.photos) == 4, 'the photo in the list')
        self.show(3)

    def at(self, key):
        """Where a handle is drawn, in the window."""
        place, warp = self.gizmo.handles()[key], self.canvas._warp()
        return self.canvas.mapTo(self.w, (place if warp is None else warp.map(place)).toPoint())

    def drag(self, key, dx, dy):
        self.press(self.at(key))
        self.assertIsNotNone(self.gizmo.drag, key)
        start = self.pointer
        for part in (.3, .7, 1.):
            self.move(start + QPoint(round(dx * part), round(dy * part)))
        self.release()
        self.settled()

    def test_the_first_lamp_is_version_2_and_the_last_one_leaves_nothing(self):
        plain = self.optics
        steps = len(self.w.undo_history)
        self.click(self.place(self.panel.add_light))
        self.settled()
        lamp, = self.optics.studio_lights
        self.assertEqual((self.optics.light_model, lamp.use_depth), (2, True))
        self.assertEqual(self.models.runs[-2:], ['depth', 'small subject'])
        self.assertTrue(self.panel.ambient.isVisible() and self.panel.ambient.isEnabled())
        self.assertFalse(self.panel.upgrade_lights.isVisible())
        self.press(self.handle(self.panel.ambient.slider))
        self.move(self.pointer + QPoint(30, 0))
        self.move(self.pointer + QPoint(20, 0))
        self.release()
        self.settled()
        dimmed = self.optics.light_ambient
        self.assertGreater(dimmed, .1)
        self.assertEqual(len(self.w.undo_history), steps + 2)       # the lamp, and one step for the whole drag
        self.assertTrue(self.w.current.edited)
        self.w._undo()
        self.assertEqual((self.optics.light_ambient, self.panel.ambient.value), (0., 0))
        self.w._redo()
        self.assertEqual((self.optics.light_ambient, self.panel.ambient.value), (dimmed, round(dimmed * 100)))
        self.click(self.place(self.panel.light_enabled))            # no lamp is on: the ambient light has no effect
        self.assertFalse(self.panel.ambient.isEnabled())
        self.click(self.place(self.panel.remove_light))
        self.settled()
        self.assertEqual(self.optics, plain)
        self.assertFalse(self.w.current.edited)

    def test_the_ambient_slider_resets_and_ignores_the_wheel(self):
        self.set(NEW)
        slider = self.panel.ambient.slider
        at = self.place(slider)
        wheel = QWheelEvent(QPointF(slider.rect().center()), QPointF(slider.mapToGlobal(slider.rect().center())), QPoint(),
                            QPoint(0, 120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        self.app.sendEvent(slider, wheel)
        self.assertEqual(self.optics.light_ambient, .4)
        QTest.mouseDClick(self.w.windowHandle(), qa.LEFT, qa.PLAIN, at)
        self.pump()
        self.assertEqual(self.optics.light_ambient, 0.)
        self.settled()
        self.panel.ambient.box.setValue(25)
        self.assertEqual(self.optics.light_ambient, .25)

    def test_a_photo_of_version_1_stays_with_it_until_the_button(self):
        self.set(OLD)
        self.assertTrue(self.panel.upgrade_lights.isVisible())
        self.assertFalse(self.panel.ambient.isVisible())
        for control in (self.panel.add_light, self.panel.duplicate_light, self.panel.remove_light):
            self.click(self.place(control))
            self.assertEqual((self.optics.light_model, self.optics.light_ambient), (1, 0.))
        self.panel.light_knobs['strength'][0].slider.setValue(30)
        self.assertEqual(self.optics.light_model, 1)
        self.settled()
        kinds = tuple(replace(LAMP, kind=kind, azimuth=azimuth) for kind, azimuth in
                      (('point', 10.), ('directional', 20.), ('softbox', 200.), ('ring', 0.)))
        self.set(replace(OLD, studio_lights=kinds, glow=.2))
        before, handles, steps = self.optics, self.gizmo.handles(), len(self.w.undo_history)
        self.click(self.place(self.panel.upgrade_lights))
        self.settled()
        self.assertEqual([lamp.azimuth for lamp in self.optics.studio_lights], [10., 20., 20., 180.])
        self.assertEqual(self.optics, replace(before, light_model=2, studio_lights=self.optics.studio_lights))
        self.assertEqual(self.gizmo.handles(), handles)
        self.assertEqual((len(self.w.undo_history), self.w.undo_history[-1].title), (steps + 1, '改用新版打光'))
        self.w._undo()
        self.assertEqual(self.optics, before)
        self.assertEqual(self.gizmo.handles(), handles)

    def test_the_handle_points_where_the_light_goes_for_every_kind(self):
        """The arrow of a spot, a softbox and a ring points to the side that is lit; that of a directional light to
        where it comes from, the lit side of the ball. The number is where the light comes from, for every kind."""
        self.grey()
        flat = self.w.preview_pixels.astype(np.float32)
        middle = StudioLight(x=.5, y=.5, tilt=50., size=.2, distance=.1, strength=.8, softness=.2)
        y, x = np.mgrid[:600, :800].astype(np.float32)
        inside = (x - 400) ** 2 + (y - 300) ** 2 < 185 ** 2
        for model in (1, 2):
            for kind in ('spot', 'softbox', 'ring', 'directional'):
                for towards in ((90, 0), (-50, 70), (0, -90)):
                    self.set(Optics(studio_lights=(replace(middle, kind=kind),), light_model=model))
                    start = self.gizmo.handles()['azimuth'] - self.gizmo.handles()['origin']
                    self.drag('azimuth', towards[0] - start.x(), towards[1] - start.y())
                    arrow = self.gizmo.handles()['azimuth'] - self.gizmo.handles()['origin']
                    bearing = np.degrees(np.arctan2(arrow.y(), arrow.x())) % 360
                    came_from = bearing if kind == 'directional' else (bearing + 180) % 360
                    stored = self.optics.studio_lights[0].azimuth
                    with self.subTest(model=model, kind=kind, towards=towards):
                        self.assertLess(abs((bearing - np.degrees(np.arctan2(towards[1], towards[0])) + 180) % 360 - 180), 3)
                        wanted = came_from if model == 2 else bearing
                        self.assertLess(abs((stored - wanted + 180) % 360 - 180), 2)
                        light = ((self.w.preview_pixels + 1.) / (flat + 1.)).mean(2) - 1
                        light = np.where(inside, light - light[inside].min(), 0.)
                        lit = np.array([(light * (x - 400)).sum(), (light * (y - 300)).sum()]) / light.sum()
                        self.assertGreater(lit @ towards / np.linalg.norm(towards), 5.)

    def test_turned_mirrored_and_cropped_the_handle_lies_on_the_light(self):
        self.grey(relief=0)
        lamp = StudioLight(x=.34, y=.4, size=0., distance=0., strength=.3, use_depth=False)

        def behind(shown):                      # the light before the highlight curve, which takes more from bright areas
            return shown / np.sqrt(1. - np.minimum(shown, .9999) ** 2)
        for geometry, crop in ((Geometry(), (.1, .2, .7, .9)), (Geometry(turns=1), (0., 0., 1., 1.)),
                               (Geometry(turns=3, flip=True), (.2, .1, .9, .8)), (Geometry(angle=7.), (.1, .1, .9, .9)),
                               (Geometry(flip=True), (0., 0., 1., 1.))):
            with self.subTest(geometry=geometry, crop=crop):
                self.w._change_photo('turn', optics=Optics(), geometry=geometry, crop=crop)
                self.set(Optics())
                dark = behind(srgb_to_linear(self.w.preview_pixels / 65535))
                self.set(replace(NEW, studio_lights=(lamp,), light_ambient=0.))
                gain = behind(srgb_to_linear(self.w.preview_pixels / 65535)) / dark
                shown = look_thumbnail.shown((gain * 9000).clip(0, 65000).astype(np.uint16), geometry, crop)[..., 1]
                shown = np.where(shown == 65535, 0, shown)      # (what a straightened picture leaves empty)
                lowest = shown[shown > 0].min()
                rows, columns = np.nonzero(shown > lowest + .95 * (shown.max() - lowest))
                row, column = rows.mean(), columns.mean()
                box = self.canvas.crop_rect()
                place = self.canvas.mapFrom(self.w, self.at('origin'))
                self.assertLess(abs(box.x() + (column + .5) / shown.shape[1] * box.width() - place.x()), 12)
                self.assertLess(abs(box.y() + (row + .5) / shown.shape[0] * box.height() - place.y()), 12)
                # and it is taken hold of where it is drawn: the lamp follows the pointer on the picture
                target = self.at('origin') + QPoint(30, -20)
                self.drag('origin', 30, -20)
                self.assertLess((self.at('origin') - target).manhattanLength(), 8)

    def test_a_handle_held_while_the_photo_changes(self):
        self.show(1)
        self.set(replace(NEW, light_ambient=.1))
        second = self.optics
        self.show(0)
        self.set(NEW)
        self.press(self.at('origin'))
        self.move(self.pointer + QPoint(40, 10))
        moved = self.optics
        self.assertNotEqual(moved, NEW)
        self.type(Qt.Key.Key_Right)
        self.assertIs(self.w.current, self.w.photos[1])
        self.move(self.pointer + QPoint(40, 40))
        self.release()
        self.settled()
        self.assertEqual((self.w.photos[0].optics, self.w.photos[1].optics), (moved, second))
        self.assertIsNone(self.gizmo.drag)

    def test_a_drag_keeps_the_scene_and_asks_no_model(self):
        self.set(NEW)
        scene = self.w.display_ai_mattes['_light_scene']
        self.models.runs.clear()
        self.press(self.at('origin'))
        before = self.w.live_revision
        for _ in range(4):
            self.move(self.pointer + QPoint(9, 5))
            self.wait(lambda: self.w.live_revision == self.w.preview_revision, 'a drag frame')
        self.assertGreater(self.w.live_revision, before)
        self.release()
        self.settled()
        self.assertEqual(self.models.runs, [])
        self.assertIs(self.w.display_ai_mattes['_light_scene'], scene)

    def test_kept_by_the_catalog_and_pasted_onto_another_photo(self):
        self.set(NEW)
        w = self.w
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs, 'saved')
        path = w.current.path
        self.assertEqual(w.catalog.read_many([path])[path].optics, NEW)

    def test_no_chinese_is_left_in_the_panel(self):
        self.addCleanup(set_language, 'zh-Hant')
        for optics in (Optics(), OLD, NEW):
            self.set(optics)
            for language, foreign in (('en', '[\u3400-\u9fff]'), ('zh-Hans', '[壓環燈單從這點擴線盞軟邊]')):
                self.w._select_language(language)
                self.pump()
                for item in self.w.lamp_fold.findChildren(QWidget):
                    texts = [item.toolTip(), item.accessibleName(), item.text() if hasattr(item, 'text') else '']
                    if isinstance(item, QComboBox):
                        texts += [item.itemText(i) for i in range(item.count())]
                    self.assertEqual([text for text in texts if re.search(foreign, text)], [], (language, optics.light_model))
            self.w._select_language('zh-Hant')


if __name__ == '__main__':
    unittest.main()
