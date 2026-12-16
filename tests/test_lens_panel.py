"""Native controls, history and selection tests with deterministic cached planes."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tone_relay.desktop import MainWindow
from tone_relay.lens_analysis import LensMaps
from tone_relay.lens_blur import LensBlur, Correction
from tone_relay.lens_blur_panel import transfer
from tone_relay.tool_search import matching_tools


class LensPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate):
        deadline = monotonic()+30
        while not predicate() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(predicate(), self.w.status.text())

    def settle(self):
        self.wait(lambda: self.w.preview_revision == self.w.last_preview)
        self.assertFalse(self.w.preview_failed, self.w.status.text())

    def close_window(self):
        self.w.close()
        self.wait(lambda: not self.w.isVisible())
        self.w.deleteLater()

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        depth = np.tile(np.linspace(0., 1., 100, dtype=np.float32), (60, 1))
        maps = LensMaps(depth, (depth > .8).astype(np.float32), None, ('CPU', 'CPU', None), ())
        stub = patch('tone_relay.lens_analysis.analyze', return_value=maps)
        stub.start()
        self.addCleanup(stub.stop)
        settings = QSettings(str(self.root/'preferences.ini'), QSettings.Format.IniFormat)
        self.w = MainWindow(settings=settings, data_dir=folder.name)
        self.w.show()
        self.addCleanup(self.close_window)
        self.app.processEvents()
        paths = [self.root/name for name in ('frame.png', 'other.png')]
        for i, path in enumerate(paths):
            Image.fromarray(np.random.default_rng(i).integers(0, 256, (180, 300, 3), np.uint8)).save(path)
        self.w.add_files([str(p) for p in paths])
        self.wait(lambda: self.w.current and self.w.preview_pixels is not None)
        self.w._open_tool('lens')
        self.p = self.w.lens_panel
        self.app.processEvents()
        self.p.apply.click()
        self.settle()

    def test_controls_and_history(self):
        w, p = self.w, self.p
        self.assertIn('lens', [item.key for item in matching_tools('bokeh')])
        self.assertTrue(p.isVisible())
        self.assertTrue(w.current.optics.lens.enabled)
        self.assertGreater(p.band.hist.max(), 0.)
        p.pupils.button(3).click()
        self.assertEqual(w.current.optics.lens.shape, 'ring')
        p.params['amount'].box.setValue(82)
        self.assertEqual(w.current.optics.lens.amount, .82)
        p.params['amount'].slider.reset_requested.emit()
        self.assertEqual(w.current.optics.lens.amount, .5)
        p.ends[0].setValue(98.)
        p.ends[1].setValue(64.)
        self.assertEqual(p.band.bounds, (.64, .98))
        count = len(w.undo_history)
        point = QPoint(round(8+.19*(p.band.width()-16)), 32)
        QTest.mousePress(p.band, Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(p.band, point+QPoint(24, 0))
        QTest.mouseRelease(p.band, Qt.MouseButton.LeftButton, pos=point+QPoint(24, 0))
        self.assertEqual(len(w.undo_history), count+1)
        self.assertLess(p.band.bounds[0], .64)
        self.assertAlmostEqual(p.band.bounds[1]-p.band.bounds[0], .34)
        w._undo()
        self.assertEqual(p.band.bounds, (.64, .98))
        w._redo()
        self.assertLess(p.band.bounds[0], .64)
        self.settle()
        before = w.preview_pixels.copy()
        p.viz.click()
        self.settle()
        self.assertFalse(np.array_equal(w.preview_pixels, before))
        w._change_page(4)
        self.settle()
        np.testing.assert_array_equal(w.preview_pixels, before)

    def test_canvas_and_batch(self):
        w, p = self.w, self.p
        canvas = w.canvas
        a = canvas.photo_rect().center().toPoint()
        b = a + QPoint(38, 26)
        for key in ('area', 'focus', 'blur', 'erase'):
            p.tools[key].click()
            QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=a)
            QTest.mouseMove(canvas, b)
            QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=b)
        lens = w.current.optics.lens
        self.assertEqual(lens.mode, 'area')
        self.assertGreater(lens.region[2], lens.region[0])
        self.assertEqual([s.mode for s in lens.strokes], ['focus', 'blur', 'erase'])
        w._undo()
        self.assertEqual(len(w.current.optics.lens.strokes), 2)
        w._redo()
        self.settle()
        other = next(shot for shot in w.photos if shot is not w.current)
        other.entry.setSelected(True)
        w._sync_lens()
        self.assertTrue(other.optics.lens.enabled)
        self.assertEqual(other.optics.lens.strokes, ())
        self.assertEqual(other.optics.lens.mode, 'subject')
        self.settle()
        w._save_catalog()
        self.assertEqual(w.current.optics.lens, lens)
        w._reset_selected_photos()
        self.assertFalse(w.current.optics.lens.enabled)

    def test_translation_and_transfer(self):
        for code, wording in (('en', 'Apply Lens Blur'), ('zh-Hans', '启用镜头模糊'), ('zh-Hant', '啟用鏡頭模糊')):
            self.w._select_language(code)
            self.assertEqual(self.p.apply.text(), wording)
        target = LensBlur(strokes=(Correction('focus', ((.1, .3),)),))
        result = transfer(self.p.settings.preset('ring'), target, interval=(.2, .8))
        self.assertEqual(result, replace(target, enabled=True, amount=.62, boost=.32, shape='ring',
                                         mode='manual', low=.2, high=.8))

    def test_single_lens_export_cancel(self):
        from PySide6.QtWidgets import QDialog
        from tone_relay.exports import Formats
        w = self.w
        with patch('tone_relay.desktop.ExportDialog') as dialog, \
                patch('tone_relay.desktop.exec_localized', return_value=QDialog.DialogCode.Accepted), \
                patch.object(w, '_alert') as alert:
            d = dialog.return_value
            d.folder.text.return_value = str(self.root)
            d.filename.text.return_value = 'cancel'
            d.formats, d.converter, d.workers = Formats(tiff=True), None, 1
            w._export()
            self.assertTrue(w.lens_export_stop.isVisible())
            w.lens_export_stop.click()
            self.wait(lambda: w.export_job is None)
            self.assertFalse(w.lens_export_stop.isVisible())
            self.assertFalse((self.root/'cancel_Rendered.tif').exists())
            alert.assert_not_called()

    def test_lab_scaling_visualization_and_plane(self):
        panel, w = self.p, self.w
        self.assertFalse(panel.params['foreground'].isVisible())
        panel.lab.click()
        self.assertEqual(w.current.optics.lens.renderer, 2)
        panel.params['foreground'].box.setValue(29)
        panel.params['background'].box.setValue(88)
        self.assertEqual(w.current.optics.lens.foreground, .29)
        self.assertEqual(w.current.optics.lens.background, .88)
        self.settle()
        base = w.preview_pixels.copy()
        for key in ('foreground', 'focus', 'subject', 'depth'):
            i = panel.views.findData(key)
            panel.views.setCurrentIndex(i)
            panel.views.activated.emit(i)
            self.settle()
            self.assertEqual(panel.preview_mode(), key)
            self.assertFalse(np.array_equal(base, w.preview_pixels))
        panel.viz.click()
        self.settle()
        np.testing.assert_array_equal(base, w.preview_pixels)
        panel.gradient.click()
        canvas = w.canvas
        a = canvas.photo_rect().center().toPoint()
        b = a + QPoint(57, 28)
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(canvas, b)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=b)
        s = w.current.optics.lens
        self.assertEqual(len(s.gradient), 4)
        self.assertEqual(s.mode, 'manual')
        self.assertEqual(transfer(s, LensBlur()).gradient, ())
        panel.clear_gradient.click()
        self.assertEqual(w.current.optics.lens.gradient, ())
        w._undo()
        self.assertEqual(w.current.optics.lens, s)
        panel.lab.click()
        self.assertEqual(w.current.optics.lens.renderer, 1)
        self.assertFalse(w.current.optics.lens.gradient)
        self.settle()

    def test_plane_scope_history_and_copy(self):
        panel, w = self.p, self.w
        panel.lab.click()
        self.assertFalse(panel.separate.isEnabled())
        panel.matte.click()
        panel.separate.click()
        self.assertEqual(w.current.optics.lens.planes, (.1, .6, .8))
        self.assertFalse(panel.sheets[1][1].isEnabled())
        panel.sheets[0][1].setValue(13.)
        panel.sheets[2][1].setValue(90.)
        panel.change(gradient=(0., 0., 0., 1.))
        self.assertTrue(panel.sheets[1][1].isEnabled())
        panel.full.click()
        self.assertTrue(w.current.optics.lens.full_plane)
        panel.sheets[1][1].setValue(78.)
        saved = w.current.optics.lens
        self.assertEqual(saved.planes, (.13,.78,.9))
        self.assertFalse(transfer(saved, LensBlur()).planes)
        self.assertFalse(transfer(LensBlur(), saved).planes)
        panel.clear_gradient.click()
        self.assertFalse(w.current.optics.lens.planes)
        self.assertFalse(w.current.optics.lens.full_plane)
        w._undo()
        self.assertEqual(w.current.optics.lens, saved)
        panel.matte.click()
        self.assertFalse(w.current.optics.lens.planes)
        self.assertFalse(w.current.optics.lens.gradient)
        panel.lab.click()
        self.settle()
