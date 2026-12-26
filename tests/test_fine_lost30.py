"""3.0 (owner, 2026-12-26): when the fine subject model's file is damaged or gone, the AI masks are made by the
coarser network; that is said with a warning sign, on the mask, under it and in the status of the preview.
It was silent, and the selection differed plainly (2.6 % of a test photo against 6.0 %)."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import ai_masks, i18n, model_store  # noqa: E402
from tone_relay.imaging import LightMask, Optics  # noqa: E402
from tone_relay.model_store import BIREFNET, SUBJECT, ModelStore  # noqa: E402


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = ModelStore(self.root / 'models', assets=self.root / 'assets')
        before = model_store.store()
        self.addCleanup(lambda: setattr(model_store, '_STORE', before))
        model_store._STORE = self.store
        self.enterContext(patch.object(ModelStore, 'model_fits', lambda *_: True))

    def damaged(self, bundled=False):
        folder = (self.store.assets / 'models' / BIREFNET.family / BIREFNET.version if bundled
                  else self.store.directory(BIREFNET))
        folder.mkdir(parents=True)
        (folder / BIREFNET.files[0].name).write_bytes(b'cut off')
        return folder

    def test_a_model_that_was_never_here_is_not_lost(self):
        self.assertFalse(self.store.lost(BIREFNET))
        self.assertFalse(ai_masks.fine_subject_lost())

    def test_a_damaged_file_and_a_deleted_file(self):
        for bundled in (False, True):
            with self.subTest(bundled=bundled):
                folder = self.damaged(bundled)
                self.assertTrue(self.store.lost(BIREFNET) and ai_masks.fine_subject_lost())
                (folder / BIREFNET.files[0].name).unlink()          # the folder of the package is still there
                self.assertTrue(self.store.lost(BIREFNET) and ai_masks.fine_subject_lost())
                folder.rmdir()
                self.assertFalse(self.store.lost(BIREFNET))

    def test_the_chosen_model_whose_folder_is_gone(self):
        self.store._write_state('subject', BIREFNET.version, None)
        self.assertTrue(ai_masks.fine_subject_lost())

    def test_a_whole_file_is_not_lost(self):
        self.damaged()
        with patch.object(model_store, '_verify', lambda path, part: part is BIREFNET.files[0]):
            self.assertFalse(self.store.lost(BIREFNET) or ai_masks.fine_subject_lost())

    def test_not_said_where_the_coarse_network_is_the_choice(self):
        self.damaged()
        self.store.set_quality_profile('lite')                      # the quality for computers short of memory
        self.assertFalse(ai_masks.fine_subject_lost())
        self.store.set_quality_profile('balanced')
        self.store._write_state('subject', SUBJECT.version, None)   # U²-Net-P chosen in the model library
        self.assertFalse(ai_masks.fine_subject_lost())
        self.store._write_state('subject', None, None)
        with patch.object(ModelStore, 'model_fits', lambda *_: False):     # too little memory for the fine one
            self.assertFalse(ai_masks.fine_subject_lost())

    def test_the_kinds_made_without_it_are_named(self):
        image = np.zeros((40, 60, 3), np.uint16)
        matte = np.full((40, 60), .5, np.float32)
        masks = [LightMask(kind, (.5, .5), (.5, .5)) for kind in ('subject', 'background', 'sky')]
        with patch.object(ai_masks, '_resolve_one', lambda *_: matte), \
                patch.object(ai_masks.scene, 'model_file', lambda: None):
            self.assertNotIn('_lost', ai_masks.resolve_ai_mattes(image, masks))
            self.damaged()
            self.assertEqual(ai_masks.resolve_ai_mattes(image, masks)['_lost'], {'subject', 'background'})


class Window(unittest.TestCase):
    def wait(self, predicate, message, seconds=120):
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
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.enterContext(patch.object(ModelStore, 'model_fits', lambda *_: True))
        self.matte = None
        self.enterContext(patch.object(ai_masks, '_resolve_one', lambda image, *_: self.made(image)))
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.store = self.w.models = model_store._STORE = ModelStore(self.folder / 'models',
                                                                     assets=self.folder / 'none')
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        rng = np.random.default_rng(3)
        Image.fromarray(rng.integers(40, 215, (300, 400, 3), dtype=np.uint8)).save(self.folder / 'a.jpg')
        self.w.add_files([str(self.folder / 'a.jpg')])
        self.settled()

    def made(self, image):              # (the networks' files are not in the repository)
        matte = np.zeros(image.shape[:2], np.float32)
        matte[:, :image.shape[1] // 2] = 1.
        return matte

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def mask(self, kind):
        w = self.w
        w._change_photo('遮罩', optics=replace(Optics(), masks=(LightMask(kind, (.5, .5), (.5, .5), exposure=.4),)))
        w._sync_light_masks(0)
        w._queue_preview()
        self.wait(lambda: w.last_preview != w.preview_revision or w.preview_running, 'a preview starts', 20)
        self.settled()
        w._change_page(1)
        w.fine_folds['mask'].set_expanded(True)
        w._refresh_grade_overlay()
        self.app.processEvents()

    def test_said_on_the_mask_under_it_and_in_the_status(self):
        w = self.w
        folder = self.store.directory(BIREFNET)
        folder.mkdir(parents=True)
        (folder / BIREFNET.files[0].name).write_bytes(b'cut off')
        for language in ('zh-Hant', 'en', 'zh-Hans'):
            w._select_language(language)
            for kind in ('subject', 'background', 'person'):
                with self.subTest(language=language, kind=kind):
                    self.mask(kind)
                    self.assertFalse(w.preview_failed)
                    self.assertIn('⚠️', w.light_picker.item(0).text())
                    for text in (w.light_status.text(), w.preview_caption.text(), w.light_picker.item(0).toolTip()):
                        self.assertIn('⚠️' if text != w.light_picker.item(0).toolTip() else 'BiRefNet', text)
                        if language == 'en':
                            self.assertNotRegex(text, '[\u3400-\u9fff]')
                    self.assertIn('BiRefNet Lite', w.light_status.text())

    def test_not_said_for_other_masks_or_a_model_that_is_whole(self):
        w = self.w
        self.mask('subject')                                    # nothing was ever here: the Lite computer, a source tree
        self.assertNotIn('⚠️', w.light_picker.item(0).text() + w.light_status.text() + w.preview_caption.text())
        folder = self.store.directory(BIREFNET)
        folder.mkdir(parents=True)
        (folder / BIREFNET.files[0].name).write_bytes(b'cut off')
        self.mask('sky')
        self.assertNotIn('⚠️', w.light_picker.item(0).text() + w.light_status.text() + w.preview_caption.text())
        self.mask('subject')
        self.assertIn('⚠️', w.light_picker.item(0).text())
        with patch.object(model_store, '_verify', lambda path, part: True):     # repaired in the model library
            w.ai_cache.clear() if hasattr(w, 'ai_cache') else None
            self.mask('background')
            self.assertNotIn('⚠️', w.light_picker.item(0).text() + w.light_status.text() + w.preview_caption.text())


if __name__ == '__main__':
    unittest.main()
