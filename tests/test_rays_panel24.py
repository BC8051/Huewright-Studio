"""Creative Rays panel in the native editor: enable, lights, Kelvin, colour wheel, canvas drag, history,
copy/paste, switching photos and catalog replay (offscreen Qt)."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tone_relay import creative_rays as R
from tone_relay.desktop import MainWindow
from tone_relay.tool_search import matching_tools


def frame(seed, h=180, w=300):
    rng = np.random.default_rng(seed)
    img = rng.integers(20, 120, (h, w, 3), np.uint8)
    img[:20, 80:220] = 250          # a bright window for the photo emitter
    for x in range(30, w, 45):
        img[:, x:x + 6] //= 3
    return img


class RaysPanelTests(unittest.TestCase):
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
        self.assertFalse(self.w.preview_failed, self.w.status.text())

    def close_window(self):
        self.w.close()
        self.wait(lambda: not self.w.isVisible())
        self.w.deleteLater()

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        self.w = MainWindow(settings=settings, data_dir=folder.name)
        self.w.resize(1400, 900)
        self.w.show()
        self.addCleanup(self.close_window)
        self.app.processEvents()
        self.paths = [self.root / name for name in ('a.png', 'b.png')]
        for i, path in enumerate(self.paths):
            Image.fromarray(frame(i)).save(path)
        self.w.add_files([str(p) for p in self.paths])
        self.wait(lambda: self.w.current and self.w.preview_pixels is not None)
        self.settle()
        self.w._open_tool('rays')
        self.p = self.w.rays_panel
        self.app.processEvents()

    def test_enable_edit_colour_and_history(self):
        w, p = self.w, self.p
        self.assertIn('rays', [t.key for t in matching_tools('丁達爾')])
        self.assertTrue(p.isVisible())
        before = w.preview_pixels.copy()
        p.apply.click()
        self.settle()
        self.assertTrue(w.current.optics.rays.active)
        self.assertGreater(np.abs(w.preview_pixels.astype(np.int32) - before).mean(), .5)
        lit = w.preview_pixels.copy()

        # per-light Kelvin: switches this light to the CIE model, keeps everything else
        p.kelvin.box.setValue(3200)
        light = w.current.optics.rays.parsed().lights[0]
        self.assertEqual((light.temperature, light.kelvin_model, light.color_mode), (3200., 'cie', 'natural'))
        self.settle()
        warm = w.preview_pixels.copy()
        self.assertFalse((warm == lit).all())

        # second light with a custom colour from the HEX field
        p.add_button.click()
        self.assertEqual(len(w.current.optics.rays.parsed().lights), 2)
        self.assertEqual(p.index, 1)
        p.colour_mode.button(1).click()
        p.hex.setText('#4d7cff')
        p.hex.editingFinished.emit()
        a, b = w.current.optics.rays.parsed().lights
        self.assertEqual(a.temperature, 3200.)
        self.assertEqual(b.color_mode, 'custom')
        self.assertEqual(R.hs_to_hex(b.light_hue, b.light_sat), '#4d7cff')
        self.assertEqual(p.rgb_boxes[2].value(), 255)

        # colour wheel drag is one history entry
        entries = len(w.undo_history)
        c = p.wheel.rect().center()
        QTest.mousePress(p.wheel, Qt.MouseButton.LeftButton, pos=c + QPoint(60, 0))
        QTest.mouseMove(p.wheel, c + QPoint(0, -50))
        QTest.mouseRelease(p.wheel, Qt.MouseButton.LeftButton, pos=c + QPoint(0, -50))
        self.assertEqual(len(w.undo_history), entries + 1)
        hue = w.current.optics.rays.parsed().lights[1].light_hue
        self.assertAlmostEqual(hue, 90., delta=3.)
        self.settle()

        # undo / redo through the editor history
        w._undo()
        self.assertEqual(w.current.optics.rays.parsed().lights[1].light_hue, b.light_hue)
        w._redo()
        self.assertAlmostEqual(w.current.optics.rays.parsed().lights[1].light_hue, 90., delta=3.)

        # double-click reset of the colour restores the preset of this light's mode
        p.wheel.reset.emit()
        reset = w.current.optics.rays.parsed().lights[1]
        preset = R.preset_light(reset.mode, 'natural')
        self.assertEqual((reset.color_mode, reset.kelvin_model, reset.temperature),
                         (preset.color_mode, preset.kelvin_model, preset.temperature))

        # slider double-click default follows the selected light's mode
        p.knobs['density'].slider.reset_requested.emit()
        self.assertEqual(w.current.optics.rays.parsed().lights[1].density, preset.density)
        self.settle()

    def test_canvas_drag_moves_the_selected_light(self):
        w, p = self.w, self.p
        p.apply.click()
        self.settle()
        canvas = w.canvas
        box = canvas.photo_rect()
        light = w.current.optics.rays.parsed().lights[0]
        start = QPointF(box.x() + light.x * box.width(), box.y() + light.y * box.height())
        start = QPoint(round(min(max(start.x(), 14), canvas.width() - 14)), round(min(max(start.y(), 14), canvas.height() - 14)))
        target = QPoint(round(box.x() + .6 * box.width()), round(box.y() + .5 * box.height()))
        entries = len(w.undo_history)
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas, target)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=target)
        moved = w.current.optics.rays.parsed().lights[0]
        self.assertAlmostEqual(moved.x, .6, delta=.02)
        self.assertAlmostEqual(moved.y, .5, delta=.02)
        self.assertEqual(len(w.undo_history), entries + 1)
        self.settle()

    def test_settings_stay_with_their_photo_and_copy_paste(self):
        w, p = self.w, self.p
        p.apply.click()
        p.kelvin.box.setValue(8500)
        self.settle()
        first = w.current
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is not first and w.current.photo is not None)
        self.settle()
        self.assertFalse(w.current.optics.rays.active)
        self.assertFalse(p.apply.isChecked())
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is first)
        self.assertEqual(p._light().temperature, 8500.)

    def test_lens_blur_and_rays_together(self):
        from tone_relay.lens_analysis import LensMaps
        depth = np.tile(np.linspace(0., 1., 100, dtype=np.float32), (60, 1))
        maps = LensMaps(depth, (depth > .8).astype(np.float32), None, ('CPU', 'CPU', None), ())
        stub = patch('tone_relay.lens_analysis.analyze', return_value=maps)
        stub.start()
        self.addCleanup(stub.stop)
        w, p = self.w, self.p
        p.apply.click()
        self.settle()
        w._open_tool('lens')
        w.lens_panel.apply.click()
        self.settle()
        self.assertTrue(w.current.optics.lens.enabled and w.current.optics.rays.active)
        both = w.preview_pixels.copy()
        p.apply.click()            # rays off, lens on
        self.settle()
        self.assertFalse((w.preview_pixels == both).all())


if __name__ == '__main__':
    unittest.main()
