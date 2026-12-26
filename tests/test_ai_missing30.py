"""3.0 audit (2026-12-26): an effect whose model is missing or cannot run costs that effect, never the photo.

Without the depth model, a photo that carries AI Relight or Lens Blur (pasted settings, a catalog from another
computer, a model removed since) had no preview at all: 預覽失敗. The settled preview now leaves the effect out,
says which and why, and shows the effect again once the model is there. An export still stops and says why.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import depth as depth_module, i18n, model_store, preview  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.imaging import Optics, without_depth_light  # noqa: E402
from tone_relay.lens_blur import LensBlur  # noqa: E402
from tone_relay.relight import LightShafts, StudioLight  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402


def scene(seed=5, size=(240, 320)):
    rng = np.random.default_rng(seed)
    h, w = size
    y, x = np.mgrid[0:h, 0:w]
    frame = np.stack([x / w, y / h, (x + y) / (w + h)], -1) * 40000 + rng.integers(0, 9000, (h, w, 3))
    return frame.astype(np.uint16)


COLOR = (None, .65, .85, .4, Color(), None)


class EmptyStore(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        before = model_store.store()
        self.addCleanup(lambda: setattr(model_store, '_STORE', before))
        # No downloaded model and no bundled one: a package without the depth model.
        model_store._STORE = model_store.ModelStore(self.folder / 'models', assets=self.folder / 'none')
        depth_module.clear_sessions()

    def render(self, optics, renderer=None):
        renderer = renderer or preview.PreviewRenderer(scopes=False)
        pixels, _, _, _, mattes = renderer.render(self.source, COLOR, optics, Retouch(), (), None)
        return pixels, mattes


class Renderer(EmptyStore):
    def setUp(self):
        super().setUp()
        self.source = scene()
        self.plain, mattes = self.render(Optics())
        self.assertEqual(mattes['_skipped'], {})

    def test_relight_without_the_depth_model_is_left_out(self):
        pixels, mattes = self.render(Optics(relight=.6))
        self.assertIn('Depth Anything', mattes['_skipped']['relight'])
        np.testing.assert_array_equal(pixels, self.plain)

    def test_a_lamp_that_needs_depth_is_left_out_and_the_other_lamp_stays(self):
        flat = StudioLight(strength=.5, use_depth=False)
        deep = StudioLight(strength=.5, x=.2, use_depth=True)
        kept, _ = self.render(Optics(studio_lights=(flat,)))
        self.assertFalse(np.array_equal(kept, self.plain))
        pixels, mattes = self.render(Optics(studio_lights=(flat, deep)))
        self.assertIn('relight', mattes['_skipped'])
        np.testing.assert_array_equal(pixels, kept)

    def test_lens_blur_without_its_models_is_left_out(self):
        pixels, mattes = self.render(Optics(lens=LensBlur(enabled=True, amount=.8)))
        self.assertIn('模型庫', mattes['_skipped']['lens'])
        self.assertTrue(mattes['_skipped']['lens'].startswith('鏡頭模糊需要深度模型'))
        self.assertNotIn('_lens', mattes)
        np.testing.assert_array_equal(pixels, self.plain)

    def test_a_depth_model_that_cannot_run_is_treated_the_same(self):
        with patch.object(preview, 'resolve_render_depth', side_effect=RuntimeError('Depth Anything V2 Small 無法推論 · 記憶體')):
            pixels, mattes = self.render(Optics(relight=.6))
        self.assertIn('無法推論', mattes['_skipped']['relight'])
        np.testing.assert_array_equal(pixels, self.plain)

    def test_the_effect_is_back_once_depth_is_there(self):
        renderer = preview.PreviewRenderer(scopes=False)
        _, mattes = self.render(Optics(relight=.6), renderer)
        self.assertIn('relight', mattes['_skipped'])
        ramp = np.tile(np.linspace(0, 1, self.source.shape[1], dtype=np.float32), (self.source.shape[0], 1))
        with patch.object(preview, 'resolve_render_depth', return_value=(ramp, 'CPU')):
            pixels, mattes = self.render(Optics(relight=.6), renderer)
        self.assertEqual(mattes['_skipped'], {})
        self.assertFalse(np.array_equal(pixels, self.plain))

    def test_a_stopped_preview_is_not_a_missing_model(self):
        from concurrent.futures import CancelledError
        with patch.object(preview, 'resolve_render_depth', side_effect=CancelledError('已取消預覽')):
            with self.assertRaises(CancelledError):
                self.render(Optics(relight=.6))

    def test_what_is_left_out(self):
        shafts = LightShafts(amount=.5)
        optics = Optics(relight=.4, glow=.3, light_shafts=shafts,
                        studio_lights=(StudioLight(strength=.5, use_depth=False), StudioLight(strength=.5)))
        left = without_depth_light(optics)
        self.assertEqual((left.relight, left.glow, len(left.studio_lights)), (0., .3, 1))
        self.assertFalse(left.studio_lights[0].needs_depth)
        self.assertEqual(left.light_shafts, shafts if shafts.procedural else LightShafts())


def lama_stroke(shape):
    """A removed region as it is stored: made with LaMa FP32 on a computer that has that model."""
    from dataclasses import replace as changed
    from tone_relay.model_store import LAMA_FP32
    from tone_relay.removal import Selection
    from tone_relay.retouch import Stroke
    mask = np.zeros(shape, np.uint8)
    mask[60:100, 80:140] = 255
    selection = changed(Selection.make(mask, 'heal'), method='lama', model=LAMA_FP32.version)
    return Stroke('region', ((.3, .3),), .03, 1., selection=selection)


class StoredRepair(EmptyStore):
    """A photo with a LaMa repair, on a computer without that LaMa version and without the kept answer."""

    def setUp(self):
        super().setUp()
        self.source = scene()
        self.stroke = lama_stroke(self.source.shape[:2])

    def test_on_screen_the_repair_is_left_out_and_named(self):
        plain, _ = self.render(Optics())
        renderer = preview.PreviewRenderer(scopes=False, keep_going=True)
        pixels, _, _, _, mattes = renderer.render(self.source, COLOR, Optics(), Retouch(), (self.stroke,), None)
        self.assertIn('LaMa', mattes['_skipped']['repair'])
        self.assertIn('模型庫', mattes['_skipped']['repair'])
        np.testing.assert_array_equal(pixels, plain)
        pixels, _, _, _, mattes = renderer.render(self.source, COLOR, Optics(glow=.2), Retouch(), (self.stroke,), None)
        self.assertIn('repair', mattes['_skipped'])         # still said for a frame that reuses the retouched one

    def test_the_check_of_a_new_repair_and_the_export_still_stop(self):
        from tone_relay.color import build_cube
        from tone_relay.exports import Formats, export_photo
        from tone_relay.removal import RepairError
        with self.assertRaises(RepairError):                # (`MainWindow._prepare_repair` stores nothing then)
            preview.PreviewRenderer(scopes=False).render(self.source, COLOR, Optics(), Retouch(), (self.stroke,), None)
        Image.fromarray((self.source >> 8).astype(np.uint8)).save(self.folder / 'a.png')
        out = self.folder / 'out'
        out.mkdir()
        with self.assertRaises(RepairError) as raised:
            export_photo(self.folder / 'a.png', out, 'a', Formats(jpeg=True), build_cube(None, .65, .85, .4, Color()),
                         Optics(), Retouch(), (self.stroke,))
        self.assertIn('模型庫', str(raised.exception))
        self.assertEqual([item.name for item in out.iterdir() if not item.name.startswith('.')], [])


class Export(EmptyStore):
    def test_the_export_stops_and_names_the_effect(self):
        from tone_relay.color import build_cube
        from tone_relay.exports import Formats, export_photo
        Image.fromarray((scene() >> 8).astype(np.uint8)).save(self.folder / 'a.png')
        out = self.folder / 'out'
        out.mkdir()
        cube = build_cube(None, .65, .85, .4, Color())
        for optics, words in ((Optics(relight=.6), ('AI 打光', '模型庫')),
                              (Optics(lens=LensBlur(enabled=True, amount=.8)), ('鏡頭模糊', '模型庫'))):
            with self.assertRaises(ValueError) as raised:
                export_photo(self.folder / "a.png", out, "a", Formats(jpeg=True), cube, optics)
            for word in words:
                self.assertIn(word, str(raised.exception))
            self.assertEqual([item.name for item in out.iterdir() if not item.name.startswith('.')], [])


class Words(unittest.TestCase):
    def test_every_sentence_has_its_languages(self):
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        for language in ('en', 'zh-Hans'):
            for text in ('鏡頭模糊需要深度模型，請在模型庫安裝或修復', '鏡頭模糊需要主體模型，請在模型庫安裝或修復',
                         '鏡頭模糊需要人像透明度模型，請在模型庫安裝或修復',
                         '這張照片的 AI 打光需要深度模型。請先在模型庫安裝 Depth Anything V2 Small，或關閉打光後再匯出。'):
                self.assertIn(text, catalog[language])
        i18n.set_language('en')
        for text in ('預覽處理完成 · 未套用 · AI 打光：請先在模型庫安裝 Depth Anything V2 Small',
                     '原尺寸預覽完成 · 未套用 · 鏡頭模糊需要深度模型，請在模型庫安裝或修復',
                     '未套用 · 鏡頭模糊：修飾後請使用 AI 深度'):
            self.assertNotRegex(i18n.tr(text), '[\u3400-\u9fff]')


class Window(unittest.TestCase):
    def wait(self, predicate, message, seconds=240):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and not w.preview_running
                           and w.last_preview == w.preview_revision
                           and (w.preview_pixels is not None or w.preview_failed)), 'settled preview')

    def setUp(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        import tone_relay.desktop as desktop
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        before = model_store.store()
        self.addCleanup(lambda: setattr(model_store, '_STORE', before))
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w.models = model_store._STORE = model_store.ModelStore(self.folder / 'models', assets=self.folder / 'none')
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        Image.fromarray((scene(size=(600, 800)) >> 8).astype(np.uint8)).save(self.folder / 'a.jpg')
        self.w.add_files([str(self.folder / 'a.jpg')])
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def test_the_photo_is_shown_and_the_window_says_what_is_missing(self):
        w = self.w
        plain = w.preview_pixels.copy()
        for change, words in ((lambda: w.lens_panel.change(enabled=True), ('未套用', '鏡頭模糊', '模型庫')),
                              (lambda: w._change_photo('打光', optics=replace(Optics(), relight=.6)) and w._queue_preview(),
                               ('未套用', 'AI 打光', '模型庫'))):
            change()
            self.wait(lambda: w.last_preview != w.preview_revision or w.preview_running, 'a preview starts', 20)
            self.settled()
            self.assertFalse(w.preview_failed)
            np.testing.assert_array_equal(w.preview_pixels, plain)
            for word in words:
                self.assertIn(word, w.preview_caption.text())
        self.assertFalse(w.retry_preview.isVisible())

    def test_a_stored_repair_without_its_model_is_named(self):
        w = self.w
        plain = w.preview_pixels.copy()
        self.assertTrue(w.preview_renderer.keep_going)
        w._change_photo('AI 移除與修復', strokes=(lama_stroke(w.current.photo.image.shape[:2]),))
        w._queue_preview()
        self.wait(lambda: w.last_preview != w.preview_revision or w.preview_running, 'a preview starts', 20)
        self.settled()
        self.assertFalse(w.preview_failed)
        np.testing.assert_array_equal(w.preview_pixels, plain)
        for word in ('未套用', 'AI 移除', 'LaMa', '模型庫'):
            self.assertIn(word, w.preview_caption.text())
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        i18n.set_language('en')
        self.assertNotRegex(i18n.tr(w.preview_caption.property('_tonerelay_source_text')[0]), '[\u3400-\u9fff]')

    def test_an_ai_mask_without_its_model_is_named(self):
        from tone_relay import scene
        from tone_relay.imaging import LightMask
        w = self.w
        plain = w.preview_pixels.copy()
        masks = tuple(LightMask(kind, (0., 0.), (1., 1.), exposure=.8) for kind in ('depth_near', 'water'))
        with patch.object(scene, 'model_file', return_value=None):
            w._change_photo('遮罩', optics=replace(Optics(), masks=masks))
            w._queue_preview()
            self.wait(lambda: w.last_preview != w.preview_revision or w.preview_running, 'a preview starts', 20)
            self.settled()
            self.assertFalse(w.preview_failed)
            np.testing.assert_array_equal(w.preview_pixels, plain)
            for words in ('AI 深度 · 近景遮罩：需要下載 Depth Anything V2 Small', 'AI 水面遮罩：需要下載 EoMT Small'):
                self.assertIn(words, w.preview_caption.text())
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        i18n.set_language('en')
        self.assertNotRegex(i18n.tr('預覽處理完成 · 未套用 · AI 水面遮罩：需要下載 EoMT Small'), '[\u3400-\u9fff]')


if __name__ == '__main__':
    unittest.main()
