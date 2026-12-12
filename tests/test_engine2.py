"""Algorithm and workflow regression checks without private photo fixtures."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import json
import zlib

import cv2
import numpy as np
from PIL import Image

from tone_relay.ai_masks import resolve_ai_mattes
from tone_relay.background import restore_region
from tone_relay.batch import BatchPhoto, process_batch
from tone_relay.color import Color, as_float, build_cube, linear_to_srgb, to_u16
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.film_negative import Negative, invert_negative
from tone_relay.imaging import LightMask, Optics, load_photo, render_color
from tone_relay.model_store import DEPTH_FP32, DownloadPaused, ModelStore, SUBJECT
from tone_relay.raw_engine import LEGACY, RawOptions, classify_cfa, demosaic, orient, recover_highlights
from tone_relay.retouch import Analysis, Retouch, Stroke, _under_eye, render_retouch
from tone_relay.scene_match import combine_scenes, sample_scene


class RawTests(TestCase):
    def test_supported_pattern_shapes(self):
        pattern = np.array([[0, 1], [3, 2]])
        self.assertEqual(classify_cfa(pattern, 'RGBG'), 'Bayer')
        shifted = np.roll(pattern.repeat(2, 0).repeat(2, 1), (1, 1), axis=(0, 1))
        self.assertEqual(classify_cfa(shifted, 'RGBG'), 'Quad Bayer')
        self.assertEqual(classify_cfa(pattern.repeat(3, 0).repeat(3, 1), 'RGBG'), 'Nona Bayer')
        self.assertEqual(classify_cfa(pattern, 'RYBY'), 'RYYB')
        self.assertEqual(classify_cfa(pattern, 'RGBW'), 'RGBW')
        self.assertEqual(classify_cfa(np.ones((2, 2), int), 'RGBG'), 'Monochrome')
        self.assertEqual(classify_cfa(None, 'RGBG', linear_dng=True), 'Linear DNG')
        self.assertEqual(classify_cfa(None, 'RGBG', stacked=True), 'Layered/linear RGB')
        self.assertEqual(classify_cfa(np.array([[1, 9], [0, 2]]), 'RGBG'), 'Invalid CFA')

    def test_demosaic_retains_camera_samples_in_fp32(self):
        y, x = np.indices((96, 145))
        rgb = np.stack((.15 + .002 * x, .25 + .003 * y, .35 + .002 * x), -1).astype(np.float32)
        cfa = np.array([[0, 1], [1, 2]])[y % 2, x % 2]
        measured = np.take_along_axis(rgb, cfa[..., None], axis=-1)[..., 0]
        for method in ('linear', 'edge'):
            output = demosaic(measured, cfa, method=method)
            self.assertEqual(output.dtype, np.float32)
            np.testing.assert_array_equal(np.take_along_axis(output, cfa[..., None], -1)[..., 0], measured)
            self.assertLess(np.mean(np.abs(rgb - output)), .0017)

    def test_partial_recovery_leaves_all_clipped_values_untouched(self):
        y, x = np.indices((94, 160))
        source = (.3 + x * .006 + y * .0004).astype(np.float32)
        ground_truth = source[..., None] * np.array([1.17, .82, .70], np.float32)
        clipped = ground_truth >= 1.
        clipped[20:27, 55:66] = True
        limited = np.where(clipped, np.minimum(ground_truth, 1.), ground_truth)
        result = limited.copy()
        mask = recover_highlights(result, clipped, 1.)
        recovered = (mask & 4) != 0
        self.assertGreater(np.count_nonzero(recovered), 30)
        self.assertGreater(np.count_nonzero(mask & 2), 0)
        np.testing.assert_array_equal(result[(mask & 2) != 0], limited[(mask & 2) != 0])
        np.testing.assert_array_equal(result[~clipped], limited[~clipped])
        changed = result != limited
        self.assertLess(np.mean((result[changed] - ground_truth[changed])**2),
                        .15 * np.mean((limited[changed] - ground_truth[changed])**2))
        partial = (mask & 1) != 0
        self.assertLess(np.mean((result[partial] - ground_truth[partial])**2),
                        .93 * np.mean((limited[partial] - ground_truth[partial])**2))

    def test_orientation(self):
        data = np.arange(24).reshape(4, 6)
        np.testing.assert_array_equal(orient(data, 6), np.rot90(data, -1))
        np.testing.assert_array_equal(orient(data, 5), np.rot90(data, 1))


class WorkflowTests(TestCase):
    @staticmethod
    def negative_input():
        target = np.tile(np.linspace(.02, .95, 174, dtype=np.float32), (98, 1))
        target = np.stack([target, target * .88, target * .73], axis=-1)
        base = np.array([.85, .43, .21], np.float32)
        negative = np.ones((114, 190, 3), np.float32) * base
        negative[8:-8, 8:-8] = base * np.exp2(-2.6 * target)
        return to_u16(linear_to_srgb(negative))

    def test_film_inversion_and_custom_sample(self):
        negative = self.negative_input()
        color = as_float(invert_negative(negative, Negative('color', (.015, .4))))
        mono = invert_negative(negative, Negative('mono', (.015, .4)))
        self.assertGreater(color[50, 169].mean(), color[50, 30].mean() + .45)
        self.assertGreater(color[50, 120, 0], color[50, 120, 2])
        np.testing.assert_array_equal(mono[..., 0], mono[..., 2])
        different = invert_negative(negative, Negative('color', (.72, .72)))
        self.assertGreater(np.mean(np.abs(as_float(different) - color)), .03)

    def test_old_state_and_new_state(self):
        starting = EditSettings()
        decoded = decode_state(encode_state(starting))
        self.assertEqual(decoded.raw, LEGACY)
        state = EditSettings(raw=RawOptions('fp32', 'linear', .74, .2, .12),
                             negative=Negative('color', (.09, .08), .34, 1.23),
                             portrait=Retouch(flyaway=.8, hair_search=.5),
                             strokes=(Stroke('hair_keep', ((.11, .12),), .03, 1),))
        result = decode_state(encode_state(state))
        self.assertEqual(result.raw, state.raw)
        self.assertEqual(result.negative, state.negative)
        self.assertEqual(result.portrait, state.portrait)
        self.assertEqual(result.strokes, state.strokes)
        old = json.loads(zlib.decompress(encode_state(starting)))
        for key in ('raw', 'negative'):
            old['settings'].pop(key)
        restored = decode_state(zlib.compress(json.dumps(old).encode()))
        self.assertEqual(restored.raw, LEGACY)
        self.assertEqual(restored.negative, Negative())

    def test_render_and_batch_use_same_non_destructive_development(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'negative.png'
            Image.fromarray((self.negative_input() // 257).astype(np.uint8)).save(source)
            original = sha256(source.read_bytes()).digest()
            negative = Negative('color', (.015, .4), .2)
            state = EditSettings(negative=negative)
            adjusted = load_photo(source, negative=negative).image
            outputs = export_photo(source, root, 'A', Formats(tiff=True), build_cube(), state=state)
            restored = load_photo(outputs[0]).image
            np.testing.assert_array_equal(restored, adjusted)
            entry = BatchPhoto(source, None, Color(), Optics(), Retouch(), (), None, None, .65, .85, .4,
                               negative=negative)
            results = process_batch((entry,), destination=root, formats=Formats(tiff=True))
            self.assertEqual(results[0].problems, [])
            np.testing.assert_array_equal(load_photo(results[0].outputs[0]).image, adjusted)
            self.assertEqual(sha256(source.read_bytes()).digest(), original)

    def test_weighted_references_and_luminance_matte(self):
        image = self.negative_input()
        a, b = sample_scene(image), sample_scene(image[..., ::-1])
        mixed = combine_scenes([a, b], [100, 0])
        np.testing.assert_allclose(mixed.tone, a.tone, atol=1e-6)
        mask = LightMask('bright_range', (.5, .5), (.7, .5), exposure=.35)
        matte = resolve_ai_mattes(image, (mask,))[mask.kind]
        self.assertGreater(matte.max(), matte.min())
        output = render_color(image, build_cube(), Optics(masks=(mask,)), use_gpu=False)
        self.assertGreater(np.max(np.abs(output.astype(int) - image)), 0)


class RestoreTests(TestCase):
    def test_under_eye_controls_are_skin_local(self):
        rgb = np.full((200, 200, 3), .57, np.float32)
        rgb[70:90, 56:94] *= .74
        light = rgb.mean(axis=2)
        skin = np.zeros_like(light)
        skin[65:150, 48:152] = 1
        eyes = np.zeros_like(light)
        eyes[55:73, 56:94] = 1
        faces = np.array([[.2, .15, .60, .65, .37, .31, .63, .31] + [0.] * 7], np.float32)
        result = _under_eye(rgb, light, skin, eyes, Analysis(faces, None), .8, .5)
        self.assertGreater(float(result[75:87, 63:84].max()), .02)
        self.assertEqual(float(np.abs(result[skin == 0]).max()), 0)
        self.assertEqual(float(np.abs(result[eyes == 1]).max()), 0)

    def test_thin_and_classical_selection_preserve_unmasked_pixels(self):
        source = np.full((115, 147, 3), [.29, .50, .67], np.float32)
        corrupt = source.copy()
        corrupt[35:82, 72:75] = .95
        mask = np.zeros(source.shape[:2], np.uint8)
        mask[35:82, 72:75] = 1
        with mock.patch('tone_relay.background.inpaint_region', side_effect=AssertionError('thin mask router')):
            solved = restore_region(corrupt, mask)
        np.testing.assert_allclose(solved[mask != 0], source[mask != 0], atol=.005)
        pixels = to_u16(corrupt)
        stroke = Stroke('heal', ((.50, .4), (.50, .68)), .055, 1.)
        output = render_retouch(pixels, strokes=(stroke,))
        np.testing.assert_array_equal(output[:, :55], pixels[:, :55])
        self.assertGreater(np.count_nonzero(output != pixels), 10)


class ModelTests(TestCase):
    def test_corrupt_import_is_rejected_and_pause_is_explicit(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            manager = ModelStore(root / 'models')
            previous = manager.active('depth')
            with self.assertRaises(DownloadPaused):
                manager.install(DEPTH_FP32, cancelled=lambda: True)
            self.assertIs(manager.active('depth'), previous)
            (root / 'model.onnx').write_bytes(b'incorrect')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                manager.install(DEPTH_FP32, source=root)
            self.assertIs(manager.active('depth'), previous)
            self.assertTrue(manager.model_path(SUBJECT.family).is_file())
