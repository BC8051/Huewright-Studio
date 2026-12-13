"""Pointer gestures in the real Qt window, plus optional local model/export parity."""

import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase

import numpy as np
import tifffile
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from tone_relay.color import build_cube
from tone_relay.desktop import ASSETS, MainWindow
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo


class VisualLightingTests(TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def _wait(self, done):
        deadline = monotonic() + 45
        while not done() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(done(), self.win.status.text())

    def _settle(self):
        self._wait(lambda: self.win.preview_revision == self.win.last_preview)
        self.assertFalse(self.win.preview_failed, self.win.status.text())

    def _close(self):
        self.win.close()
        self._wait(lambda: not self.win.isVisible())
        self.win.deleteLater()

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / 'frame.jpg'
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        self.win = MainWindow(settings=settings, data_dir=folder.name)
        self.win.show()
        self.addCleanup(self._close)
        self.app.processEvents()
        self.canvas = self.win.canvas
        self.gizmo = self.canvas.light_gizmo
        self.panel = self.win.studio_controls

    def _open(self):
        self.win.add_files([str(self.source)])
        self._wait(lambda: self.win.current and self.win.preview_pixels is not None)
        self.win.nav.button(4).click()
        self.win.modes.button(2).click()
        self.shot = self.win.current

    def _send(self, phase, pos):
        button = Qt.MouseButton
        changed = button.NoButton if phase == QEvent.Type.MouseMove else button.LeftButton
        down = button.NoButton if phase == QEvent.Type.MouseButtonRelease else button.LeftButton
        event = QMouseEvent(phase, pos, pos, changed, down, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(self.canvas, event)

    def _drag(self, key, dx, dy, *, cancel=False, live=False):
        point = self.gizmo.handles()[key]
        old = self.shot.optics
        count = len(self.win.undo_history)
        self._send(QEvent.Type.MouseButtonPress, point)
        self.assertIsNotNone(self.gizmo.drag)
        self.assertEqual(self.gizmo.drag.key, key)
        for fraction in (.15, .5, .85, 1.):
            self._send(QEvent.Type.MouseMove, point + QPointF(dx, dy) * fraction)
        self.assertNotEqual(old, self.shot.optics)
        self.assertEqual(count, len(self.win.undo_history))
        if live:
            target = self.win.preview_revision
            self._wait(lambda: self.win.live_revision == target)
        if cancel:
            event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            self.app.sendEvent(self.canvas, event)
            self.assertEqual(old, self.shot.optics)
        self._send(QEvent.Type.MouseButtonRelease, point + QPointF(dx, dy))
        self.assertIsNone(self.gizmo.drag)
        self.assertEqual(count + int(not cancel), len(self.win.undo_history))

    def test_rotated_photo_navigation_and_history(self):
        exif = Image.Exif()
        exif[274] = 6
        Image.new('RGB', (840, 560), 'navy').save(self.source, exif=exif)
        self._open()
        self.assertEqual(self.shot.photo.size, (560, 840))
        self.panel.add_light.click()
        self.canvas.actual_size()
        self.canvas.pan = QPointF(17, -15)
        box = self.canvas.photo_rect()
        self.assertAlmostEqual(self.canvas.native_scale(), 1.)
        lamp = self.shot.optics.studio_lights[0]
        self.assertEqual(self.gizmo.handles()['origin'], self.canvas._view_point((lamp.x, lamp.y), box))
        self._drag('origin', box.width() * .12, box.height() * .08)
        moved = self.shot.optics.studio_lights[0]
        self.assertAlmostEqual(moved.x, lamp.x + .12)
        self.assertAlmostEqual(moved.y, lamp.y + .08)
        self.assertEqual(self.panel.light_knobs['x'][0].value, round(moved.x * 100))
        self.panel.light_knobs['x'][0].slider.setValue(46)
        self.assertEqual(self.gizmo.handles()['origin'], self.canvas._view_point((.46, moved.y), box))
        self._drag('origin', -box.width(), 0, cancel=True)
        self._drag('origin', -box.width(), 0)
        self.assertEqual(self.shot.optics.studio_lights[0].x, -.54)
        self.assertTrue(self.canvas.rect().contains(self.gizmo.handles()['origin'].toPoint()))
        self.win._undo()
        self.assertEqual(self.shot.optics.studio_lights[0].x, .46)
        self.win._redo()
        self.assertEqual(self.shot.optics.studio_lights[0].x, -.54)

    def test_legacy_and_directional_emitters(self):
        Image.new('RGB', (880, 760), 'navy').save(self.source)
        self._open()
        self.panel.set_depth_available(True)
        self.win.optical_knobs['relight'].setEnabled(True)
        self.win.optical_knobs['relight'].slider.setValue(50)
        self._drag('origin', 25, 18)
        self.assertEqual(round(self.shot.optics.relight_x * 100),
                         self.win.optical_knobs['relight_x'].value)
        legacy = self.shot.optics.relight_x
        self.panel.add_light.click()
        for kind in ('spot', 'softbox', 'ring', 'directional'):
            self.panel.light_kind.setCurrentIndex(self.panel.light_kind.findData(kind))
            handles = self.gizmo.handles()
            self.assertIn('azimuth', handles)
            self.assertEqual('cone' in handles, kind == 'spot')
            self.assertEqual('size' in handles, kind != 'directional')
        self._drag('azimuth', 0, 50)
        self.assertEqual(legacy, self.shot.optics.relight_x)
        self.assertGreater(self.shot.optics.studio_lights[0].azimuth, 0.)

    def test_pins_selection_visibility_and_shaft_presets(self):
        Image.new('RGB', (560, 840), 'navy').save(self.source)
        self._open()
        self.panel.set_depth_available(True)
        self.panel.add_light.click()
        first = self.gizmo.handles()['origin']
        self.panel.add_light.click()
        self.assertEqual(self.panel.selected, 1)
        self._send(QEvent.Type.MouseButtonPress, first)
        self._send(QEvent.Type.MouseButtonRelease, first)
        self.assertEqual(self.panel.selected, 0)
        self.panel.show_guides.click()
        self.assertFalse(self.gizmo.handles())
        self.panel.show_guides.click()
        self.win.modes.button(0).click()
        self.assertFalse(self.gizmo.handles())
        self.win.modes.button(1).click()
        self.assertTrue(self.gizmo.handles())
        self.panel.setCurrentIndex(1)
        self.assertFalse(self.gizmo.handles())
        for preset in range(self.panel.shaft_preset.count()):
            self.panel.shaft_preset.setCurrentIndex(preset)
            self.panel.apply_preset.click()
            with self.subTest(preset=preset):
                handles = self.gizmo.handles()
                names = {'origin', 'length', 'spread', 'width', 'density'}
                if self.shot.optics.light_shafts.mask_mode != 'none':
                    names.update(('mask_center', 'mask_size'))
                self.assertEqual(set(handles), names)
                for name, point in handles.items():
                    self.assertEqual(self.gizmo._hit(point)[1], name)
                self.assertFalse(self.canvas.grab().isNull())
        self.panel.shaft_enabled.click()
        self.assertFalse(self.gizmo.handles())

    def test_offline_light_live_drag_and_export(self):
        Image.new('RGB', (720, 580), (106, 106, 106)).save(self.source)
        self.win.models.assets = self.root / 'empty-model-assets'
        self._open()
        self._settle()
        original = self.win.preview_pixels.copy()
        self.assertIsNone(self.win.models.active('depth'))
        self.assertTrue(self.panel.add_light.isEnabled())
        self.panel.add_light.click()
        self._settle()
        self.assertFalse(self.shot.optics.studio_lights[0].use_depth)
        self.assertFalse(self.panel.light_depth.isEnabled())
        lamp_pixels = self.win.preview_pixels.copy()
        self.assertFalse(np.array_equal(lamp_pixels, original))
        self._drag('origin', 65, 32, live=True)
        self._settle()
        self.assertFalse(np.array_equal(lamp_pixels, self.win.preview_pixels))
        self.assertNotIn('_relight_depth', self.win.display_ai_mattes)
        self.assertNotIn('subject', self.win.display_ai_mattes)
        state = EditSettings.from_edit(self.shot)
        self.assertEqual(decode_state(encode_state(state)).optics, state.optics)
        rendered, = export_photo(self.source, self.root, 'offline-light', Formats(tiff=True),
                                 build_cube(), state.optics, state=state)
        np.testing.assert_array_equal(tifffile.imread(rendered), self.win.preview_pixels)

    def test_procedural_rays_live_without_depth_and_manual_holdout_undo(self):
        Image.new('RGB', (720, 580), (106, 106, 106)).save(self.source)
        self.win.models.assets = self.root / 'empty-model-assets'
        self._open()
        self._settle()
        source = self.win.preview_pixels.copy()
        self.assertIsNone(self.win.models.active('depth'))
        self.assertTrue(self.panel.isEnabled())
        self.panel.setCurrentIndex(1)
        self.assertTrue(self.panel.shaft_enabled.isEnabled())
        self.panel.shaft_preset.setCurrentIndex(4)
        self.panel.apply_preset.click()
        self._settle()
        self.assertFalse(np.array_equal(self.win.preview_pixels, source))
        self.assertNotIn('_relight_depth', self.win.display_ai_mattes)
        self.assertNotIn('subject', self.win.display_ai_mattes)
        self.canvas.actual_size()
        self.canvas.pan = QPointF(15, -10)
        self._drag('origin', 27, 17, live=True)
        self._drag('length', -51, 20, cancel=True)
        before = self.shot.optics.light_shafts
        self._drag('mask_center', 79, 22, live=True)
        self.assertNotEqual(self.shot.optics.light_shafts.mask_x, before.mask_x)
        self.win._undo()
        self.assertEqual(self.shot.optics.light_shafts, before)
        self.win._redo()
        self.assertNotEqual(self.shot.optics.light_shafts.mask_x, before.mask_x)
        self._drag('mask_size', 24, 18)
        self.assertGreater(self.shot.optics.light_shafts.mask_rx, before.mask_rx)
        self._settle()
        self.assertTrue(self.gizmo.handles())
        updated = self.shot.optics.light_shafts
        state = EditSettings.from_edit(self.shot)
        rendered, = export_photo(self.source, self.root, 'offline-shafts', Formats(tiff=True),
                                 build_cube(), state.optics, state=state)
        np.testing.assert_array_equal(tifffile.imread(rendered), self.win.preview_pixels)
        self.shot.optics = replace(self.shot.optics, light_shafts=replace(updated, engine='studio23'))
        self.panel.display(self.shot.optics)
        self.assertTrue(self.panel.upgrade_shafts.isVisible())
        self.panel.upgrade_shafts.click()
        self.assertEqual(self.shot.optics.light_shafts, updated)
        self.win._undo()
        self.assertEqual(self.shot.optics.light_shafts.engine, 'studio23')

    def check_installed_depth_model_live_edit_and_clean_export(self):
        # Explicitly selected by the re-extracted package smoke test.
        demo = ASSETS / 'demo_source.jpg'
        self.assertTrue(demo.is_file() and self.win.models.active('depth'),
                        'Local demo and approved depth weights required for inference and export')
        with Image.open(demo) as image:
            image.thumbnail((440, 440))
            image.save(self.source)
        self._open()
        self.assertTrue(self.panel.isEnabled())
        self.panel.add_light.click()
        self.panel.light_depth.click()
        self._settle()
        before = self.win.preview_pixels.copy()
        depth = self.win.display_ai_mattes['_relight_depth']
        self._drag('origin', 65, 45, live=True)
        self._settle()
        after = self.win.preview_pixels.copy()
        self.assertFalse(np.array_equal(before, after))
        self.assertIs(self.win.display_ai_mattes['_relight_depth'], depth)
        self.win._undo()
        self._settle()
        np.testing.assert_array_equal(before, self.win.preview_pixels)
        self.win._redo()
        self._settle()
        np.testing.assert_array_equal(after, self.win.preview_pixels)
        self._drag('size', 35, 20)
        self._drag('distance', -23, 0)
        self.panel.light_kind.setCurrentIndex(self.panel.light_kind.findData('spot'))
        self._drag('azimuth', -50, 73)
        self._drag('cone', 0, -23)
        self.panel.duplicate_light.click()
        self.panel.setCurrentIndex(1)
        self.panel.apply_preset.click()
        for gesture in (('origin', 97, 65), ('length', -31, -119), ('spread', 21, 30),
                        ('width', 13, -28), ('density', 30, 24)):
            self._drag(*gesture)
        self._settle()
        state = EditSettings.from_edit(self.shot)
        self.assertEqual(decode_state(encode_state(state)).optics, state.optics)
        self.assertTrue(self.gizmo.handles())
        out, = export_photo(self.source, self.root, 'out', Formats(tiff=True), build_cube(),
                            state.optics, state=state)
        expected = self.win.preview_pixels.copy()
        np.testing.assert_array_equal(tifffile.imread(out), expected)
        self._close()
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        self.win = MainWindow(settings=settings, data_dir=str(self.root))
        self.win.show()
        self._open()
        self._settle()
        self.assertEqual(self.shot.optics, state.optics)
        np.testing.assert_array_equal(self.win.preview_pixels, expected)
