"""Studio 2.4.0-beta.2 UI round (owner trial feedback): hideable side panels, the reference/LUT block
only on the 參考追色 page, Lightroom-ordered 細部調色 groups, profile/LUT picker and the Lens Blur
experimental notice (offscreen Qt)."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLabel

from tone_relay.desktop import MainWindow


class Beta2InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, seconds=60):
        deadline = monotonic() + seconds
        while not predicate() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(predicate(), self.w.status.text())

    def settle(self):
        self.wait(lambda: self.w.preview_revision == self.w.last_preview and not self.w.preview_running)

    def open_window(self):
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        if not settings.contains('workspace/simple/folders'):
            settings.setValue('workspace/simple/folders', True)     # the folder panel open, as these tests of 2.4 expect
        self.w = MainWindow(settings=settings, data_dir=str(self.root))
        self.w.resize(1400, 900)
        self.w.show()
        self.app.processEvents()
        return self.w

    def close_window(self):
        self.w.close()
        self.wait(lambda: not self.w.isVisible())
        self.w.deleteLater()
        self.app.processEvents()

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.open_window()
        path = self.root / 'a.png'
        Image.fromarray(np.random.default_rng(1).integers(30, 220, (160, 240, 3), np.uint8)).save(path)
        self.w.add_files([str(path)])
        self.wait(lambda: self.w.current and self.w.preview_pixels is not None)
        self.settle()

    def test_folder_panel_hides_and_returns(self):
        w = self.w
        self.assertTrue(w.folder_panel.isVisible())
        self.assertEqual(w.folder_action.shortcut().toString(), 'F7')
        w.left_rail.buttons['folders'].click()
        self.app.processEvents()
        self.assertFalse(w.folder_panel.isVisible())
        self.assertFalse(w.folder_action.isChecked())
        w.left_rail.buttons['folders'].click()
        self.app.processEvents()
        self.assertTrue(w.folder_panel.isVisible())
        # Dragged closed, then brought back at a usable width.
        sizes = w.workspace_splitter.sizes()
        w.workspace_splitter.setSizes([0, sizes[0] + sizes[1], sizes[2]])
        w._splitter_moved()
        self.app.processEvents()
        self.assertFalse(w.folder_action.isChecked())
        w.folder_action.trigger()
        self.app.processEvents()
        self.assertTrue(w.folder_panel.isVisible())
        self.assertGreaterEqual(w.workspace_splitter.sizes()[0], 120)
        w.editor_action.trigger()
        self.app.processEvents()
        self.assertFalse(w.editor_panel.isVisible())
        # The choice is remembered.
        self.close_window()
        w = self.open_window()
        self.assertFalse(w.editor_action.isChecked())
        self.assertFalse(w.editor_panel.isVisible())
        w.editor_action.trigger()
        self.app.processEvents()
        self.assertTrue(w.editor_panel.isVisible())

    def test_reference_block_lives_on_match_page(self):
        w = self.w
        self.assertFalse(w.folder_panel.isAncestorOf(w.ref_image))
        self.assertTrue(w.pages.widget(0).isAncestorOf(w.ref_image))
        w._change_page(1)
        self.app.processEvents()
        self.assertFalse(w.ref_image.isVisible())
        w._change_page(0)
        self.app.processEvents()
        self.assertTrue(w.ref_image.isVisible())

    def test_fine_panel_follows_lightroom_order(self):
        w = self.w
        # 2.5: the categories of Lightroom's cloud edit panel; curve, mixer and grading sit inside 亮度 and 顏色.
        # (3.3: 遮罩 is a page of its own, no longer the last fold here.)
        self.assertEqual(list(w.fine_folds), ['profile', 'light', 'curve', 'color', 'mixer', 'grading', 'effects', 'detail'])
        self.assertEqual(len(w.mixer_knobs), 24)
        w._change_page(1)
        w.fine_folds['light'].set_expanded(False)
        self.app.processEvents()
        self.assertFalse(w.fine_folds['light'].expanded)
        w.fine_folds['light'].set_expanded(True)
        # Profile / LUT applied from 細部調色 is one undoable step.
        self.assertGreater(w.profile_picker.count(), 1)
        w.profile_picker.setCurrentIndex(1)
        w.profile_picker.activated.emit(1)          # a user pick, as from the drop-down
        self.settle()
        self.assertIsNotNone(w.current.film.preset)
        self.assertEqual(w.current.film.preset.key, w.profile_picker.itemData(1))
        w.undo_action.trigger()
        self.settle()
        self.assertIsNone(w.current.film.preset)
        self.assertEqual(w.profile_picker.currentIndex(), 0)

    def test_filmstrip_and_edge_arrows(self):
        w = self.w
        self.assertEqual(w.filmstrip_action.shortcut().toString(), 'F6')
        self.assertTrue(w.list.isVisible())
        w.edge_bottom.click()
        self.app.processEvents()
        self.assertFalse(w.list.isVisible())
        self.assertFalse(w.catalog_bar.isVisible())
        w.edge_bottom.click()
        self.app.processEvents()
        self.assertTrue(w.list.isVisible())
        w.edge_right.click()
        self.app.processEvents()
        self.assertFalse(w.editor_panel.isVisible())
        self.assertEqual(w.edge_right.text(), '‹')
        w.edge_right.click()
        w.edge_left.click()
        self.app.processEvents()
        self.assertTrue(w.editor_panel.isVisible())
        self.assertFalse(w.folder_panel.isVisible())
        # Grid view keeps its filter bar even with the film strip put away.
        w._set_panel_preference('filmstrip', False)
        w._set_gallery(True)
        self.app.processEvents()
        self.assertTrue(w.catalog_bar.isVisible())
        w._set_gallery(False)

    def test_quick_look_cache_and_prefetch(self):
        w = self.w
        paths = []
        for i in range(3):
            path = self.root / f'p{i}.jpg'
            Image.fromarray(np.full((900, 1400, 3), 40 + 60 * i, np.uint8)).save(path, quality=90)
            paths.append(str(path))
        w.add_files(paths)
        self.wait(lambda: w.current is not None and w.current.path.name == 'p0.jpg' and w.current.photo is not None)
        self.settle()
        # The neighbour is decoded in the background once the current photo is ready.
        neighbour = w.photos[w.photos.index(w.current) + 1]
        self.wait(lambda: neighbour.photo is not None)
        w.list.setCurrentRow(w.photos.index(neighbour))
        self.app.processEvents()
        self.assertIs(w.stage_stack.currentWidget(), w.canvas)
        # Thumbnails are cached on disk and served again for an unchanged file.
        self.wait(lambda: all(not s.entry.icon().isNull() for s in w.photos))
        cached = w.thumb_cache.get(neighbour.path, neighbour.signature, 168)
        self.assertIsNotNone(cached)
        self.assertEqual(cached.dtype, np.uint16)
        self.assertIsNone(w.thumb_cache.get(neighbour.path, (neighbour.signature[0] + 1, neighbour.signature[1]), 168))

    def test_quick_look_shows_embedded_preview_before_decode(self):
        from tone_relay.imaging import quick_preview
        path = self.root / 'big.jpg'
        Image.fromarray(np.full((2400, 3600, 3), 90, np.uint8)).save(path, quality=90)
        look = quick_preview(path, 1600)
        self.assertEqual(look.dtype, np.uint8)
        self.assertLessEqual(max(look.shape[:2]), 1600)
        self.assertIsNone(quick_preview(self.root / 'a.png'))

    def test_lens_blur_marked_experimental(self):
        texts = [label.text() for label in self.w.pages.widget(6).findChildren(QLabel)]
        self.assertTrue(any('實驗性' in text and 'Lightroom' in text for text in texts), texts)


if __name__ == '__main__':
    unittest.main()
