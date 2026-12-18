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
        self.w = MainWindow(settings=QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat),
                            data_dir=str(self.root))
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
        w.folder_toggle.click()
        self.app.processEvents()
        self.assertFalse(w.folder_panel.isVisible())
        self.assertFalse(w.folder_action.isChecked())
        w.folder_toggle.click()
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
        w.editor_toggle.click()
        self.app.processEvents()
        self.assertFalse(w.editor_panel.isVisible())
        # The choice is remembered.
        self.close_window()
        w = self.open_window()
        self.assertFalse(w.editor_action.isChecked())
        self.assertFalse(w.editor_panel.isVisible())
        w.editor_toggle.click()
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
        self.assertEqual(list(w.fine_folds), ['basic', 'curve', 'mixer', 'grading', 'detail', 'effects', 'mask'])
        self.assertEqual(len(w.mixer_knobs), 24)
        w._change_page(1)
        w.fine_folds['basic'].set_expanded(False)
        self.app.processEvents()
        self.assertFalse(w.fine_folds['basic'].expanded)
        w.fine_folds['basic'].set_expanded(True)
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

    def test_lens_blur_marked_experimental(self):
        texts = [label.text() for label in self.w.pages.widget(6).findChildren(QLabel)]
        self.assertTrue(any('實驗性' in text and 'Lightroom' in text for text in texts), texts)


if __name__ == '__main__':
    unittest.main()
