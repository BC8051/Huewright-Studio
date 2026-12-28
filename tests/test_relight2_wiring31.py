"""Relighting version 2 (`Optics.light_model`): what is stored, that version 1 is never touched, one scene for the preview,
the 100 % view and the export, the drag, and the panel with its handles in a real window.

No model runs here: the depth and the small subject network are stand-ins whose answer depends on the pixels they are
given, so that a map made from another frame would show."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2
import numpy as np
from PIL import Image
import tifffile

from tone_relay import adobe, ai_masks, copy_settings, depth, light_scene, look_thumbnail, relight2
from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest
from tone_relay.exports import Formats, export_photo
from tone_relay.imaging import Optics, load_photo, render_color, resize_photo
from tone_relay.light_scene import turned_about
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import StudioLight
from tone_relay.retouch import Retouch, Stroke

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

    def test_what_is_not_known_yet_is_drawn_flat_or_left_out(self):
        lamps = (LAMP, replace(LAMP, scope='near'), replace(LAMP, scope='subject'))
        edit, scene = light_scene.in_hand(replace(NEW, studio_lights=lamps), None)
        flat = replace(LAMP, use_depth=False)
        self.assertEqual(edit.studio_lights, (flat, flat))
        self.assertEqual((scene.depth, scene.subject), (None, None))
        self.assertEqual(light_scene.in_hand(OLD, None), (OLD, None))


if __name__ == '__main__':
    unittest.main()
