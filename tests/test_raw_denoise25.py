"""Studio 2.5 (2026-12-24): AI RAW 降噪, noise reduction with the RawNIND network inside the camera-RAW develop.

Owner: Lightroom's AI noise reduction removes noise and keeps detail, can we have that; and on the model's GPL
licence: download it on demand after showing the terms, never in the package. The network itself is not in the
repository, so what is tested here is everything around it, with stand-ins that have known answers.
"""
from dataclasses import fields, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tone_relay import imaging, model_store, raw_clean, raw_denoise, raw_develop  # noqa: E402
from tone_relay.compute import COREML, CPU  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state  # noqa: E402
from tone_relay.model_store import DownloadPaused, FULL_PACKAGE_MODELS, ModelFile, ModelStore, QUALITY_PROFILES, RAWNIND  # noqa: E402
from tone_relay.raw_develop import PROPHOTO_LUMINANCE  # noqa: E402
from tone_relay.raw_engine import LEGACY, RawOptions  # noqa: E402

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))


def scene(height=700, width=900, seed=3):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[:height, :width] / 90.
    base = 9000 + 4000 * np.sin(x)[..., None] * np.array([1., .8, .6]) + 3000 * np.cos(y)[..., None]
    return np.clip(base + rng.normal(0, 300, (height, width, 3)), 0, 65535).astype(np.uint16)


def same(tile):
    return tile[0]


class Tiles(unittest.TestCase):
    def test_a_network_that_changes_nothing_gives_the_frame_back(self):
        for size in ((700, 900), (384, 768), (385, 383), (90, 70), (1, 5)):
            image = scene(*size)
            before = image.copy()
            result = raw_denoise.run_model(image, same)
            self.assertEqual(result.dtype, np.uint16)
            self.assertLessEqual(int(np.abs(result.astype(int) - image).max()), 2, size)
            np.testing.assert_array_equal(image, before)

    def test_the_networks_own_gain_does_not_matter(self):
        image = scene()
        result = raw_denoise.run_model(image, lambda tile: tile[0] * 7.3)
        self.assertLessEqual(int(np.abs(result.astype(int) - image).max()), 2)

    def test_it_sees_linear_rec2020_in_the_shape_the_export_was_baked_for(self):
        image = np.full((400, 400, 3), 30000, np.uint16)       # a neutral stays neutral in both spaces
        seen = []
        raw_denoise.run_model(image, lambda tile: seen.append(tile.copy()) or tile[0])
        self.assertEqual({tile.shape for tile in seen}, {(1, 3, 512, 512)})
        self.assertEqual(seen[0].dtype, np.float32)
        np.testing.assert_allclose(seen[0], 30000 / 65535, atol=2e-3)

    def test_wide_areas_keep_the_develops_light_and_colour(self):
        image = scene()
        cast = np.array([1.06, .97, 1.02], np.float32).reshape(3, 1, 1)
        result = raw_denoise.run_model(image, lambda tile: tile[0] * cast)
        wide = [a.astype(np.float64)[100:-100, 100:-100].mean((0, 1)) for a in (image, result)]
        np.testing.assert_allclose(wide[0], wide[1], rtol=.004)

    def test_fine_structure_comes_from_the_network(self):
        image = np.full((600, 600, 3), 12000, np.uint16)
        noisy = np.clip(image + np.random.default_rng(1).normal(0, 900, image.shape), 0, 65535).astype(np.uint16)
        flat = raw_denoise.run_model(noisy, lambda tile: np.broadcast_to(tile[0].mean((1, 2), keepdims=True),
                                                                         tile[0].shape).copy())
        self.assertLess(flat[64:-64, 64:-64].std(), 900 * .08)

    def test_every_tile_is_reported_and_stopping_stops(self):
        events = []
        raw_denoise.run_model(scene(), same, lambda done, total: events.append((done, total)))
        self.assertEqual(events[0], (0, 6))
        self.assertEqual(events[-1], (6, 6))
        calls = []

        def stop(done, total):
            if done == 2:
                raise InterruptedError

        with self.assertRaises(InterruptedError):
            raw_denoise.run_model(scene(), lambda tile: calls.append(1) or tile[0], stop)
        self.assertEqual(len(calls), 2)


class After(unittest.TestCase):
    """The colour and luminance steps after the network go by the noise of its input."""

    def test_measuring_leaves_the_frame_alone_and_finish_is_the_same_as_before(self):
        image = scene()
        before = image.copy()
        curves = raw_clean.noise_curves(image, luma=PROPHOTO_LUMINANCE)
        np.testing.assert_array_equal(image, before)
        self.assertGreaterEqual(len(curves), 4)
        self.assertTrue(all(len(level) == 3 for level in curves))
        own = raw_clean.finish(image.copy(), None, .25, luma=PROPHOTO_LUMINANCE, luminance=.4)
        given = raw_clean.finish(image.copy(), None, .25, luma=PROPHOTO_LUMINANCE, luminance=.4, curves=curves)
        np.testing.assert_array_equal(own, given)               # its own noise, measured first or on the way

    def test_mottling_on_a_small_part_goes_although_most_of_the_frame_is_clean(self):
        rng = np.random.default_rng(5)
        clean = np.full((900, 900, 3), 9000, np.uint16)
        noise = np.clip(clean + rng.normal(0, 700, clean.shape), 0, 65535).astype(np.uint16)
        left = clean.copy()
        part = np.s_[300:500, 300:500]
        left[part] = np.clip(clean[part] + rng.normal(0, 200, clean[part].shape), 0, 65535)
        colour = lambda a: float((a[part].astype(float)[..., 0] - a[part].astype(float)[..., 1]).std())  # noqa: E731
        blind = raw_clean.finish(left.copy(), None, .25, luma=PROPHOTO_LUMINANCE)
        told = raw_denoise.settle(left.copy(), noise, luma=PROPHOTO_LUMINANCE, coarse=4)
        self.assertGreater(colour(blind), .8 * colour(left))    # measured on itself, the clean area hides it
        self.assertLess(colour(told), .3 * colour(left))

    def test_small_frames_are_left_alone(self):
        image = scene(40, 50)
        np.testing.assert_array_equal(raw_denoise.settle(image.copy(), image, luma=PROPHOTO_LUMINANCE, coarse=4), image)


class Cache(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.photo = self.folder / 'a.RAF'
        self.photo.write_bytes(b'raw')
        self.addCleanup(raw_denoise.configure_cache, raw_denoise._CACHE)
        raw_denoise.configure_cache(self.folder / 'cache')
        spare = patch.object(raw_denoise, 'SPARE_BYTES', 0)
        spare.start()
        self.addCleanup(spare.stop)
        self.runs = []
        for name, stand_in in (('model_path', lambda: self.folder / 'm.onnx'), ('_gpu', lambda: False),
                               ('_infer', lambda tile, path, gpu: (self.runs.append(1) or tile[0], CPU))):
            patcher = patch.object(raw_denoise, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def clean(self, image, key, **options):
        return raw_denoise.clean(image, luma=PROPHOTO_LUMINANCE, key=key, **options)

    def test_the_network_runs_once_for_a_photo(self):
        image, key = scene(), raw_denoise.cache_key(self.photo, half=False)
        first = self.clean(image, key)
        count = len(self.runs)
        self.assertGreater(count, 0)
        second = self.clean(image, key)
        self.assertEqual(len(self.runs), count)
        np.testing.assert_array_equal(first, second)

    def test_the_key_follows_the_file_and_the_settings(self):
        key = raw_denoise.cache_key(self.photo, half=False, hot_pixels=.25)
        self.assertEqual(key, raw_denoise.cache_key(self.photo, hot_pixels=.25, half=False))
        self.assertNotEqual(key, raw_denoise.cache_key(self.photo, half=True, hot_pixels=.25))
        self.photo.write_bytes(b'another raw')
        self.assertNotEqual(key, raw_denoise.cache_key(self.photo, half=False, hot_pixels=.25))
        self.assertIsNone(raw_denoise.cache_key(self.folder / 'missing.RAF'))

    def test_a_damaged_file_is_computed_again(self):
        image, key = scene(), raw_denoise.cache_key(self.photo)
        self.clean(image, key)
        path = self.folder / 'cache' / f'{key}.npy'
        path.write_bytes(path.read_bytes()[:2000])
        count = len(self.runs)
        self.clean(image, key)
        self.assertGreater(len(self.runs), count)

    def test_the_least_recently_used_goes_first_and_the_newest_stays(self):
        image = scene(200, 200)
        keys = [raw_denoise.cache_key(self.photo, half=n) for n in range(3)]
        for age, key in enumerate(keys):
            self.clean(image, key)
            os.utime(self.folder / 'cache' / f'{key}.npy', (1000 + age, 1000 + age))
        self.clean(image, keys[0])                              # used again
        raw_denoise._trim(2 * image.nbytes + 1000)
        left = {path.stem for path in (self.folder / 'cache').glob('*.npy')}
        self.assertEqual(left, {keys[0], keys[2]})
        raw_denoise._trim(1)
        self.assertEqual(len(list((self.folder / 'cache').glob('*.npy'))), 1)

    def test_stopping_keeps_nothing(self):
        def stop(message, done, total):
            self.assertEqual(message, 'AI RAW 降噪')
            if done:
                raise InterruptedError
        key = raw_denoise.cache_key(self.photo)
        with self.assertRaises(InterruptedError):
            self.clean(scene(), key, progress=stop)
        self.assertEqual(list((self.folder / 'cache').glob('*')) if (self.folder / 'cache').exists() else [], [])

    def test_closing_the_window_ends_a_pass(self):
        from concurrent.futures import CancelledError
        raw_denoise.stop()
        with self.assertRaises(CancelledError):
            self.clean(scene(), None)
        raw_denoise.configure_cache(self.folder / 'cache')      # a new window works again
        self.clean(scene(200, 200), None)

    def test_a_full_disk_only_costs_the_cache(self):
        with patch.object(raw_denoise, 'SPARE_BYTES', 2**62):
            self.clean(scene(200, 200), raw_denoise.cache_key(self.photo))
        self.assertEqual(list((self.folder / 'cache').glob('*.npy')), [])


class Providers(unittest.TestCase):
    def setUp(self):
        raw_denoise.clear_sessions()
        self.addCleanup(raw_denoise.clear_sessions)

    def run_with(self, sessions):
        class Session:
            def __init__(self, answer):
                self.answer = answer

            def run(self, _, feed):
                if isinstance(self.answer, Exception):
                    raise self.answer
                return [feed['input'] * self.answer]
        opened = []

        def open_session(ort, path, provider, **options):
            opened.append(provider)
            self.assertTrue(options['static_input'])
            return Session(sessions[provider])
        tile = np.ones((1, 3, 512, 512), np.float32)
        with patch.object(raw_denoise, 'inference_providers', lambda ort, gpu: (COREML, CPU) if gpu else (CPU,)), \
                patch.object(raw_denoise, 'inference_session', open_session):
            answers = [raw_denoise._infer(tile, Path('m.onnx'), True) for _ in range(2)]
        return [provider for _, provider in answers], opened, answers

    def test_a_gpu_that_answers_is_used(self):
        used, opened, _ = self.run_with({COREML: 2., CPU: 1.})
        self.assertEqual((used, opened), ([COREML, COREML], [COREML]))

    def test_a_gpu_that_fails_or_overflows_is_left_for_the_cpu_and_not_tried_again(self):
        for bad in (RuntimeError('no'), float('nan'), float('inf')):
            raw_denoise.clear_sessions()
            with self.assertLogs(raw_denoise._LOG, 'WARNING'):
                used, opened, answers = self.run_with({COREML: bad, CPU: 1.})
            self.assertEqual((used, opened), ([CPU, CPU], [COREML, CPU]))
            self.assertTrue(np.isfinite(answers[0][0]).all())

    def test_a_cpu_failure_is_an_error(self):
        with self.assertRaises(RuntimeError):
            self.run_with({COREML: 1., CPU: 1.} | {COREML: RuntimeError('a'), CPU: RuntimeError('b')})


class Develop(unittest.TestCase):
    """The step's place in `develop_camera_raw`, on a frame LibRaw would have returned."""

    def develop(self, frame, **options):
        class Raw:
            raw_pattern = None

            def postprocess(self, **_):
                return frame.copy()
        from contextlib import nullcontext
        with patch.object(raw_develop, 'deterministic', lambda *a, **k: nullcontext()), \
                patch.object(raw_develop, 'demosaic_options', lambda *a, **k: {}), \
                patch.object(raw_develop, '_embedded_preview', lambda raw: None), \
                patch.object(raw_clean, 'repair_outliers', lambda *a: None), \
                patch.object(raw_clean, 'lift_darks', lambda *a: None):
            return raw_develop.develop_camera_raw(Raw(), False, 0., **options)

    def test_off_it_is_not_called_and_changes_nothing(self):
        frame = scene(300, 400)
        with patch.object(raw_denoise, 'clean', side_effect=AssertionError):
            np.testing.assert_array_equal(self.develop(frame), self.develop(frame, ai_denoise=0.))

    def test_the_network_sees_the_frame_before_any_other_noise_step(self):
        frame, seen = scene(300, 400), []

        def stand_in(image, **options):
            seen.append((image.copy(), options))
            return image
        with patch.object(raw_denoise, 'clean', stand_in):
            self.develop(frame, ai_denoise=.5, ai_key='k', colour_noise=.8, luma_noise=.5)
        np.testing.assert_array_equal(seen[0][0], frame)
        self.assertEqual(seen[0][1]['key'], 'k')
        self.assertFalse(seen[0][1]['half_size'])

    def test_the_amount_mixes(self):
        image, cleaned = np.full((300, 4, 3), 1000, np.uint16), np.full((300, 4, 3), 3000, np.uint16)
        self.assertEqual(int(raw_denoise.mix(image.copy(), cleaned, .25)[0, 0, 0]), 1500)
        np.testing.assert_array_equal(raw_denoise.mix(image.copy(), cleaned, 1.), cleaned)
        np.testing.assert_array_equal(raw_denoise.mix(image.copy(), cleaned, 0.), image)

    @unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
    def test_without_the_model_a_preview_opens_and_a_full_size_frame_is_refused(self):
        options = replace(LEGACY, ai_denoise=.8)
        with patch.object(raw_denoise, 'model_path', lambda: None):
            plain = imaging.load_photo(QA / 'X-T5.RAF', 900).image
            np.testing.assert_array_equal(imaging.load_photo(QA / 'X-T5.RAF', 900, raw_options=options).image, plain)
            with self.assertRaises(raw_denoise.ModelMissing):
                imaging.load_photo(QA / 'X-T5.RAF', raw_options=options)


class Settings(unittest.TestCase):
    def test_off_by_default_and_kept_in_a_record(self):
        self.assertEqual(LEGACY.ai_denoise, 0.)
        from tone_relay import raw_engine
        self.assertEqual(raw_engine.DETAIL_FIELDS[-1], 'ai_denoise')               # the last setting of the develop itself
        later = (*raw_engine.LENS_FIELDS, *raw_engine.SHADE_FIELDS, *raw_engine.COLOUR_FIELDS)        # (3.2)
        self.assertEqual([field.name for field in fields(RawOptions)][-3 - len(later):], ['ai_denoise', 'distortion', 'adaptive', *later])
        state = replace(EditSettings(), raw=replace(LEGACY, ai_denoise=.85))
        self.assertEqual(decode_state(encode_state(state)).raw.ai_denoise, .85)
        from dataclasses import asdict

        def before(options):                                    # a record from before the setting existed
            return {name: value for name, value in asdict(options).items() if name != 'ai_denoise'}
        with patch('tone_relay.edit_state.asdict', lambda item: before(item) if isinstance(item, RawOptions) else asdict(item)):
            old = encode_state(state)
        self.assertEqual(decode_state(old).raw.ai_denoise, 0.)
        for bad in (-.1, 1.1, float('nan')):
            with self.assertRaises(ValueError):
                RawOptions(ai_denoise=bad)

    def test_it_is_copied_with_the_detail_group(self):
        from tone_relay.copy_settings import RAW
        self.assertIn('ai_denoise', RAW['detail'])


class Download(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.weights = b'weights' * 5000
        self.archive = self.folder / 'model.zip'
        with ZipFile(self.archive, 'w') as out:
            out.writestr('pack/other.onnx', b'x')
            out.writestr('pack/model_linear.onnx', self.weights)
        packed = self.archive.read_bytes()
        self.part = ModelFile('model_linear.onnx', len(self.weights), sha256(self.weights).hexdigest(),
                              'https://example.org/a/releases/download/1/model.zip', 'pack/model_linear.onnx',
                              len(packed), sha256(packed).hexdigest())
        self.model = replace(RAWNIND, files=(self.part,))
        registry = patch.dict(model_store._REGISTRY, {(RAWNIND.family, RAWNIND.version): self.model})
        registry.start()
        self.addCleanup(registry.stop)
        self.store = ModelStore(self.folder / 'models', assets=self.folder / 'assets')

    def install(self, contents, **options):
        def fetch(part, temporary, progress, cancelled):
            self.assertEqual((part.size, part.sha256), (self.part.archive_size, self.part.archive_sha256))
            temporary.write_bytes(contents)
            progress(len(contents))
            if cancelled():
                raise DownloadPaused
        with patch.object(ModelStore, '_download', staticmethod(fetch)):
            self.store.install(self.model, **options)

    def test_the_file_comes_out_of_the_publishers_archive(self):
        events = []
        self.install(self.archive.read_bytes(), progress=lambda *event: events.append(event))
        folder = self.store.directory(self.model)
        self.assertEqual((folder / 'model_linear.onnx').read_bytes(), self.weights)
        self.assertEqual([path.name for path in folder.iterdir()], ['model_linear.onnx'])   # the archive is gone
        self.assertEqual(events[-1], (self.model.size, self.model.size))
        self.assertTrue(self.store.installed(self.model))

    def test_an_archive_that_is_not_the_pinned_one_is_not_opened(self):
        with patch.object(model_store, 'ZipFile', side_effect=AssertionError):
            with self.assertRaises(ValueError):
                self.install(self.archive.read_bytes()[:-1] + b'?')
        self.assertFalse(self.store.installed(self.model))

    def test_the_real_entry(self):
        self.assertEqual(RAWNIND.license, 'GPL-3.0')
        self.assertTrue(RAWNIND.consent)
        self.assertNotIn(RAWNIND, FULL_PACKAGE_MODELS)          # never in a package
        self.assertFalse(any(RAWNIND in profile for profile in QUALITY_PROFILES.values()))
        self.assertIsNone(RAWNIND.bundled)
        self.assertTrue(all(part.member and part.url.startswith('https://') for part in RAWNIND.files))
        self.assertIsNone(ModelStore(self.folder / 'none', assets=self.folder / 'assets').active('raw_denoise'))


class Window(unittest.TestCase):
    """The slider without the model: it asks first, and nothing is downloaded or changed on a no."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        previous = model_store._STORE, raw_denoise._CACHE
        self.addCleanup(lambda: (setattr(model_store, '_STORE', previous[0]), raw_denoise.configure_cache(previous[1])))
        self.w = desktop.MainWindow(settings=QSettings(str(Path(folder.name) / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.addCleanup(self.close_window)

    def close_window(self):
        self.w.warm_timer.stop()
        self.w.close()
        self.wait(lambda: not self.w.isVisible() and not self.w.jobs, 'close')
        self.w.deleteLater()

    def pretend_raw(self):
        """A photo on screen, as far as the slider is concerned."""
        from types import SimpleNamespace
        shot = SimpleNamespace(raw=LEGACY, photo=SimpleNamespace(is_raw=True), portrait=None)
        self.changes = []
        for name, value in (('_change_photo', lambda title, **new: self.changes.append((title, new)) or
                             (setattr(shot, 'raw', new['raw']) or True)), ('_queue_preview', lambda *a: None),
                            ('_sync', lambda *a: None)):
            patcher = patch.object(self.w, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.w.current = shot
        self.addCleanup(setattr, self.w, 'current', None)
        return shot

    def test_the_cache_and_the_button_follow_the_windows_folder(self):
        self.assertEqual(raw_denoise._CACHE.name, 'raw-denoise')
        self.assertFalse(raw_denoise.available())
        self.assertFalse(self.w.raw_denoise_row.button.isHidden())

    def test_no_means_no(self):
        shot = self.pretend_raw()
        knob = self.w.noise_knobs['ai_denoise']
        shown = []
        with patch.object(QMessageBox, 'exec', lambda box: shown.append(box.text()) or QMessageBox.StandardButton.No), \
                patch.object(ModelStore, 'install', side_effect=AssertionError):
            knob.slider.setValue(80)
        self.assertEqual(len(shown), 1)
        self.assertIn('GPL-3.0', shown[0])
        self.assertIn('darktable-ai', shown[0])
        self.assertEqual((knob.value, shot.raw.ai_denoise, self.changes), (0, 0., []))

    def test_yes_downloads_and_then_applies_what_was_asked_for(self):
        shot = self.pretend_raw()
        knob = self.w.noise_knobs['ai_denoise']
        asked = []
        with patch.object(QMessageBox, 'exec', lambda box: QMessageBox.StandardButton.Yes), \
                patch.object(ModelStore, 'install', lambda store, model, **options: asked.append(model)):
            knob.slider.setValue(80)
            self.wait(lambda: asked and self.w.raw_denoise_row.cancel is None, 'download')
        self.assertEqual(asked, [RAWNIND])
        self.assertEqual(shot.raw.ai_denoise, .8)


if __name__ == '__main__':
    unittest.main()
