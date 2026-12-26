"""Single-stroke object selection. The explicit check_lama_* case requires bundled LaMa."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import tifffile

from tone_relay.color import build_cube
from tone_relay.desktop import MainWindow
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.model_store import LAMA_COMPACT
from tone_relay.removal import Selection, close_along_edge, paint_selection_brush
from tone_relay.retouch import Stroke


class BrushMaskTests(TestCase):
    def test_open_strokes_fill_nothing(self):
        for points in ([(25, 20)], [(3, 7), (65, 70)], [(20, 10), (90, 40), (40, 73), (10, 68)],
                       [(20, 45), (90, 45)], [(80, 12), (15, 12), (15, 45), (15, 75), (80, 75)],
                       [(0, 15), (80, 15), (80, 72), (0, 72)]):
            q = np.asarray(points, np.int32)
            for value in (1, -1):
                with self.subTest(points=points, value=value):
                    expected = np.zeros((90, 110), np.int8)
                    expected[45, 33] = -value
                    actual = expected.copy()
                    cv2.polylines(expected, [q], False, value, 14)
                    for end in (q[0], q[-1]):
                        cv2.circle(expected, tuple(end), 7, value, -1)
                    paint_selection_brush(actual, q, 7, value, fill_loops=True)
                    np.testing.assert_array_equal(actual, expected)

    @staticmethod
    def ring(start, end, centre=(200, 150), size=(90, 70)):
        angle = np.radians(np.linspace(start, end, 80))
        wobble = 1 + .05 * np.sin(3 * angle)
        return np.rint(np.column_stack((centre[0] + size[0] * np.cos(angle) * wobble,
                                        centre[1] + size[1] * np.sin(angle) * wobble))).astype(np.int32)

    def test_a_ring_drawn_by_hand_is_filled(self):
        # Owner, 2026-12-26: a ring that looks closed stayed hollow. The pointer's thin track had not crossed itself.
        inward = np.vstack((self.ring(0, 340), [(275, 145), (268, 150)]))      # the end comes to lie inside the ring
        for name, points, radius in (('ends touch', self.ring(0, 354), 6), ('end inside', inward, 9),
                                     ('ends past each other', self.ring(-20, 372) + np.int32([0, 0]), 4),
                                     ('small gap', self.ring(0, 330), 4), ('thin brush', self.ring(5, 340), 1)):
            for value in (1, -1):
                with self.subTest(name, value=value):
                    mask = np.zeros((300, 400), np.int8)
                    paint_selection_brush(mask, points, radius, value, fill_loops=True)
                    self.assertTrue(np.all(mask[110:190, 150:250] == value))
                    self.assertFalse(mask[:60].any() or mask[250:].any() or mask[:, :90].any() or mask[:, 320:].any())
        for end in (180, 270, 300):
            with self.subTest('open', end=end):
                mask = np.zeros((300, 400), np.int8)
                paint_selection_brush(mask, self.ring(0, end), 4, 1, fill_loops=True)
                self.assertEqual(mask[150, 200], 0)

    def test_a_wedge_and_a_bent_line_stay_lines(self):
        # Audit of 2026-12-26: a V (two branches, two wires that meet) had the half towards its point filled: the
        # middles of its arms are as near to each other as the ends of a ring. Only an END that comes back counts.
        shapes = {'V 30': [(-1, -.27), (1, 0), (-1, .27)], 'V 45': [(-1, -.41), (1, 0), (-1, .41)],
                  'tick': [(-1, -.2), (-.4, .5), (1, -.6)], 'W': [(-1, -.5), (-.5, .5), (0, -.5), (.5, .5), (1, -.5)]}
        for name, shape in shapes.items():
            for scale in (60, 200, 500):
                q = np.rint(np.array(shape) * scale + (900, 600)).astype(np.int32)
                for radius in (1, 2, 4):            # (a tip as wide as the gap between the ends closes it)
                    with self.subTest(name, scale=scale, radius=radius):
                        line, filled = np.zeros((1200, 1800), np.int8), np.zeros((1200, 1800), np.int8)
                        paint_selection_brush(line, q, radius, 1)
                        paint_selection_brush(filled, q, radius, 1, fill_loops=True)
                        np.testing.assert_array_equal(filled, line)
        # A narrow loop whose ends do come back to each other is a ring, as before.
        q = np.rint(np.array([(-1, -.05), (1, -.05), (1, .05), (-1, .05)]) * 200 + (900, 600)).astype(np.int32)
        mask = np.zeros((1200, 1800), np.int8)
        paint_selection_brush(mask, q, 2, 1, fill_loops=True)
        self.assertTrue(np.all(mask[592:609, 710:1090] == 1))

    def test_the_edge_of_the_photo_closes_a_ring_that_bulges_into_it(self):
        # Owner, 2026-12-26: what stands against the edge can only be half encircled; the edge is the other half.
        box, reach = (0., 0., 400., 300.), 8.
        half = [(400 - 90 * np.sin(a), 150 - 90 * np.cos(a)) for a in np.linspace(0, np.pi, 40)]       # at the right side
        quarter = [(80 * np.cos(a), 80 * np.sin(a)) for a in np.linspace(0, np.pi / 2, 30)]             # round a corner
        square = [(0, 200), (120, 200), (120, 300)]                                                      # the same, angular
        for name, stroke, corners in (('half', half, 2), ('quarter', quarter, 3), ('square', square, 3),
                                      ('half, drawn the other way', half[::-1], 2)):
            with self.subTest(name):
                way = close_along_edge(stroke, box, reach)
                self.assertEqual(len(way), corners)
                self.assertLess(np.hypot(*np.subtract(way[-1], stroke[0])), reach + 1)      # back at the start
        wire = [(0, 150 + 4 * np.sin(x / 40)) for x in range(0, 1)] + [(x, 150 + 6 * np.sin(x / 60)) for x in range(0, 401, 20)]
        sag = [(x, 30 * np.sin(np.pi * x / 400)) for x in range(0, 401, 20)]                 # a cable under the top edge
        cut = [(0, 200), (50, 250), (100, 300)]                                              # a line across a corner
        inside = [(100, 100), (200, 60), (300, 100)]
        one_end = half[:-8]
        for name, stroke in (('wire from side to side', wire), ('sagging cable', sag), ('across a corner', cut),
                             ('no end at the edge', inside), ('one end at the edge', one_end), ('two points', cut[:2])):
            with self.subTest(name):
                self.assertEqual(close_along_edge(stroke, box, reach), [])

    def test_circle_at_the_selection_limit(self):
        theta = np.linspace(0., 2 * np.pi, 257)
        q = np.rint(np.column_stack((900 + 450*np.cos(theta), 600 + 450*np.sin(theta)))).astype(np.int32)
        mask = np.zeros((1200, 1800), np.int8)
        paint_selection_brush(mask, q, 5, 1, fill_loops=True)
        y, x = np.ogrid[-600:600, -900:900]
        distance2 = x*x + y*y
        self.assertTrue(np.all(mask[distance2 < 450**2] == 1))
        self.assertFalse(mask[distance2 > 458**2].any())

    def test_concave_loop_at_edge_add_and_subtract(self):
        q = np.int32([(0, 0), (85, 0), (85, 75), (55, 75), (55, 25), (0, 25), (0, 0)])
        mask = np.zeros((90, 110), np.int8)
        for value in (1, -1):
            paint_selection_brush(mask, q, 3, value, fill_loops=True)
            self.assertTrue(np.all(mask[:25, :85] == value))
            self.assertEqual(mask[57, 72], value)
            self.assertEqual(mask[57, 28], 0)  # concavity, not a convex hull
            self.assertEqual(mask[85, 100], 0)

    def test_diagonal_loop_with_overshoot_does_not_bridge_the_tail(self):
        q = np.int32([(40, 10), (75, 45), (40, 80), (5, 45), (47, 3), (80, 3)])
        mask = np.zeros((90, 110), np.int8)
        paint_selection_brush(mask, q, 2, 1, fill_loops=True)
        self.assertEqual(mask[45, 40], 1)
        self.assertEqual(mask[14, 70], 0)

    def test_old_saved_hollow_region_stays_hollow(self):
        mask = np.zeros((90, 110), np.uint8)
        cv2.circle(mask, (52, 45), 30, 255, 6)
        stroke = Stroke('region', ((.2, .5),), .03, 1., selection=Selection.make(mask, 'heal'))
        saved = decode_state(encode_state(EditSettings(strokes=(stroke,))))
        np.testing.assert_array_equal(saved.strokes[0].selection.mask(), mask)
        self.assertEqual(saved.strokes[0].selection.mask()[45, 52], 0)

    def test_separate_strokes_cannot_complete_a_loop(self):
        mask = np.zeros((90, 110), np.int8)
        for path in ([(15, 20), (30, 20), (75, 20), (75, 65)],
                     [(75, 65), (30, 65), (15, 65), (15, 20)]):
            paint_selection_brush(mask, np.int32(path), 3, 1, fill_loops=True)
        self.assertEqual(mask[45, 45], 0)


class BrushWindowTests(TestCase):
    loop = ((.4, .4), (.6, .4), (.6, .6), (.4, .6), (.4, .4))

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / 'loop.png'
        rgb = np.full((240, 360, 3), 135, np.uint8)
        rgb[112:127, 172:187] = 20
        Image.fromarray(rgb).save(self.path)
        self.original = sha256(self.path.read_bytes()).digest()
        self.w = MainWindow(settings=QSettings(str(self.root / 'prefs.ini'), QSettings.Format.IniFormat),
                            data_dir=self.root)
        self.addCleanup(self.close_window)
        self.p = self.w.removal
        self.w.show()
        self.w.add_files([str(self.path)])
        self.settle()
        self.w._change_page(5)
        self.p.choose('brush')
        self.app.processEvents()

    def wait(self, ready):
        deadline = monotonic() + 90
        while not ready() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(ready(), self.p.message.text())
        self.app.processEvents()

    def settle(self):
        w = self.w
        self.wait(lambda: w.current and w.preview_pixels is not None and self.p.cancel is None
                  and w.last_preview == w.preview_revision and not w.preview_running)
        self.assertFalse(w.preview_failed, w.status.text())

    def close_window(self):
        self.w.close()
        self.wait(lambda: not self.w.jobs and not self.w.isVisible())
        self.w.deleteLater()

    def draw(self, path):
        c = self.w.canvas
        pts = [c._view_point(xy, c.photo_rect()).toPoint() for xy in path]
        QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=pts[0])
        for pt in pts[1:-1]:
            QTest.mouseMove(c, pt)
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=pts[-1])

    def test_the_ring_is_filled_without_choosing_anything(self):
        self.assertEqual((self.p.overlay.shape, self.p.method.currentData()), ('brush', 'lama'))
        for zoom in (1., 2.):
            self.w.canvas.zoom_to(zoom)
            self.draw(self.loop[:-1] + ((.4, .42),))                # (the ends do not meet)
            self.assertEqual(self.p.mask[120, 180], 255)
            self.p.clear.click()

    def test_a_ring_past_the_edge_of_the_photo(self):
        self.w.canvas.fit()
        self.draw(((.85, .3), (.95, .3), (1.02, .3), (1.02, .1), (1.02, -.02), (.9, -.02), (.85, -.02), (.85, .05),
                   (.85, .28)))
        self.assertTrue(np.all(self.p.mask[2:70, 310:358] == 255))      # the corner too
        self.assertFalse(self.p.mask[90:].any() or self.p.mask[:, :290].any())
        self.p.clear.click()
        self.draw(((.8, .5), (.9, .5), (1.02, .5), (1.02, .7), (1.02, .9)))         # a line out of the photo
        self.assertFalse(self.p.mask[140:].any(), 'the way outside is not painted')

    def test_half_a_ring_at_the_edge_and_strokes_from_and_to_outside(self):
        self.w.canvas.fit()
        half = ((.995, .3), (.85, .3), (.75, .4), (.75, .6), (.85, .7), (.995, .7))
        for name, path in (('ends at the edge', half), ('begun and let go beside the photo', ((1.04, .3),) + half[1:-1] + ((1.04, .7),)),
                           ('let go beside the photo', half[:-1] + ((1.04, .7),))):
            with self.subTest(name):
                self.draw(path)
                self.assertIsNotNone(self.p.mask, name)
                self.assertEqual(self.p.mask[120, 320], 255)            # between the stroke and the edge
                self.assertEqual(self.p.mask[120, 200], 0)
                self.assertEqual(self.p.mask[30, 340], 0)
                self.p.clear.click()
        self.draw(((.005, .5), (.3, .52), (.7, .48), (.995, .5)))       # a wire from side to side is a line
        self.assertEqual((self.p.mask[60, 180], self.p.mask[200, 180], self.p.mask[120, 180] > 0), (0, 0, True))
        self.p.clear.click()
        QTest.mousePress(self.w.canvas, Qt.MouseButton.LeftButton, pos=self.w.canvas.rect().topLeft() + QPoint(2, 2))
        QTest.mouseRelease(self.w.canvas, Qt.MouseButton.LeftButton, pos=self.w.canvas.rect().topLeft() + QPoint(2, 2))
        self.assertIsNone(self.p.mask)                                  # pressed and let go beside the photo
        self.draw(self.loop)                                            # and the next stroke is an ordinary one
        self.assertEqual(self.p.mask[120, 180], 255)

    def test_the_edge_is_the_edge_of_what_is_shown(self):
        from tone_relay.geometry import Geometry
        w, p, c = self.w, self.p, self.w.canvas
        for name, values in (('cropped', {'crop': (.2, .1, .9, .9)}), ('turned', {'geometry': replace(Geometry(), turns=1)})):
            with self.subTest(name):
                self.assertTrue(w._change_photo(name, **values))
                w._sync()
                w._queue_preview()
                self.settle()
                p.sync()
                self.app.processEvents()
                shown = c.crop_rect()
                right, middle = int(shown.right()), int(shown.center().y())
                tall, deep = int(shown.height() * .2), int(shown.width() * .25)
                points = [QPoint(right - 1, middle - tall), QPoint(right - deep // 2, middle - tall),
                          QPoint(right - deep, middle - tall // 2), QPoint(right - deep, middle + tall // 2),
                          QPoint(right - deep // 2, middle + tall), QPoint(right - 1, middle + tall)]
                QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=points[0])
                for point in points[1:-1]:
                    QTest.mouseMove(c, point)
                QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=points[-1])
                height, width = p.mask.shape
                at = lambda x: w._input_point(c.image_point(QPoint(x, middle)))
                value = lambda xy: p.mask[min(height - 1, int(xy[1] * (height - 1))), min(width - 1, int(xy[0] * (width - 1)))]
                self.assertEqual((value(at(right - deep // 3)), value(at(int(shown.left() + shown.width() * .3)))), (255, 0))
                p.clear.click()
                w._undo()
                self.settle()
                p.sync()

    def test_delete_is_for_the_chosen_repair_and_the_clone_source_stays(self):
        w, p = self.w, self.p
        p.choose('heal')
        for corner in (.2, .6):
            self.draw(((corner, .2), (corner + .1, .2), (corner + .1, .3), (corner, .3), (corner, .2)))
            p.apply.click()
            self.settle()
        self.assertEqual(len(w.current.strokes), 2)
        first = w.current.strokes[0]
        asked = []
        with patch.object(type(w), '_delete_photos', lambda window: asked.append(1)):
            w._delete_pressed()                     # nothing chosen by the user: the key is the photo's, as before
            self.assertEqual((asked, len(w.current.strokes)), ([1], 2))
            p.history.setCurrentIndex(1)
            p.history.activated.emit(1)             # (as a choice in the list)
            w._delete_pressed()
            self.settle()
            self.assertEqual((asked, w.current.strokes), ([1], (first,)))
            w._undo()
            self.settle()
            self.assertEqual(len(w.current.strokes), 2)
            w.list.setFocus()                       # the strip of photos was touched last: the photo
            self.app.processEvents()
            if w.list.hasFocus():
                w._delete_pressed()
                self.assertEqual((asked, len(w.current.strokes)), ([1, 1], 2))
        p.choose('clone')
        c = w.canvas
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                         c._view_point((.3, .7), c.photo_rect()).toPoint())
        source = p.clone
        self.assertIsNotNone(source)
        self.draw(((.5, .7), (.55, .7)))
        p.clear.click()
        self.assertEqual((p.clone, p.overlay.sample is not None), (source, True))      # until another is chosen
        self.draw(((.5, .8), (.55, .8)))
        p.apply.click()
        self.settle()
        self.assertEqual(p.clone, source)

    def test_zoom_near_misses_and_leaving_photo(self):
        for zoom in (1., 2.):
            self.w.canvas.zoom_to(zoom)
            self.draw(self.loop[:3] + ((.45, .6),))
            self.assertEqual(self.p.mask[120, 180], 0)
            self.p.clear.click()
            self.draw(self.loop)
            self.assertEqual(self.p.mask[120, 180], 255)
            self.assertGreater(self.p.overlay.image.pixelColor(180, 120).alpha(), 0)
            self.p.clear.click()
            self.assertIsNone(self.p.mask)
            self.assertFalse(self.p.apply.isEnabled())
        self.w.canvas.fit()
        self.assertFalse(self.w.current.strokes)

    def test_scope_and_localized_hint(self):
        for lang, phrase in (('zh-Hant', '圈內全部選取'), ('zh-Hans', '圈内全部选取'), ('en', 'release to fill')):
            self.w._select_language(lang)
            self.assertIn(phrase, self.p.hint.text())
        for tool in ('clone', 'background'):
            self.p.choose(tool)
            self.draw(self.loop)
            self.assertEqual(self.p.mask[120, 180], 0, tool)
            self.assertTrue(self.p.mask.any(), tool)
        self.assertFalse(self.w.current.strokes)

    def test_a_ring_on_the_tab_the_page_opens_on(self):
        # Audit of 2026-12-26: the page opens on 路人移除 (brush, LaMa), and there a ring stayed hollow.
        self.w._change_page(1)
        self.p.tabs.setCurrentIndex(0)
        self.w.nav.button(5).click()
        self.app.processEvents()
        self.assertEqual((self.p.tabs.currentIndex(), self.p.overlay.shape), (0, 'brush'))
        self.draw(self.loop[:-1] + ((.4, .42),))
        self.assertEqual(self.p.mask[120, 180], 255)
        self.p.subtract.click()
        self.draw(((.47, .47), (.53, .47), (.53, .53), (.47, .53), (.47, .47)))
        self.assertEqual((self.p.mask[120, 180], self.p.mask[120, 150]), (0, 255))
        self.assertFalse(self.w.current.strokes)

    def test_confirm_undo_redo_and_export(self):
        self.p.choose('heal')
        self.check_repair('heal')

    def check_lama_undo_redo_and_export(self):
        self.w.models.activate(LAMA_COMPACT)
        self.check_repair('lama')
        self.assertEqual(self.w.current.strokes[-1].selection.model, LAMA_COMPACT.version)

    def check_repair(self, method):
        w, p = self.w, self.p
        before, count = w.preview_pixels.copy(), len(w.undo_history)
        w.canvas.zoom_to(1.5)
        self.draw(self.loop)
        self.assertEqual(p.mask[120, 180], 255)
        self.assertEqual(p.mask[120, 199], 255)
        p.subtract.click()
        self.draw(((.535, .465), (.57, .465), (.57, .535), (.535, .535), (.535, .465)))
        approved = p.mask.copy()
        self.assertEqual(approved[120, 180], 255)
        self.assertEqual(approved[120, 199], 0)
        self.assertFalse(w.current.strokes)
        self.assertEqual(len(w.undo_history), count)
        np.testing.assert_array_equal(before, w.preview_pixels)
        p.apply.click()
        self.settle()
        self.assertEqual(len(w.undo_history), count + 1, p.message.text())
        stroke, = w.current.strokes
        self.assertEqual(stroke.selection.method, method)
        np.testing.assert_array_equal(stroke.selection.mask(), approved)
        after = w.preview_pixels.copy()
        self.assertTrue(np.any(after[120, 180] != before[120, 180]))
        np.testing.assert_array_equal(after[approved == 0], before[approved == 0])
        w._undo()
        self.settle()
        self.assertFalse(w.current.strokes)
        np.testing.assert_array_equal(w.preview_pixels, before)
        w._redo()
        self.settle()
        np.testing.assert_array_equal(w.preview_pixels, after)
        w._save_catalog()
        self.wait(lambda: not w.jobs)
        state = decode_state(encode_state(EditSettings.from_edit(w.current)))
        self.assertEqual(w.catalog.read_many([self.path])[self.path].strokes, (stroke,))
        self.assertEqual(state.strokes, (stroke,))
        cube = build_cube(state.match, state.tone / 100, state.chroma / 100, state.skin / 100,
                          state.grade, film=state.film)
        output = export_photo(self.path, self.root, 'Repaired', Formats(tiff=True), cube, optics=state.optics,
                              retouch=state.portrait, strokes=state.strokes, state=state)
        with tifffile.TiffFile(output[0]) as tif:
            self.assertIn(34675, tif.pages[0].tags)  # embedded ICC profile
            exported = tif.pages[0].asarray()
        self.assertEqual(exported.dtype, np.uint16)
        np.testing.assert_array_equal(exported, after)
        self.assertEqual(sha256(self.path.read_bytes()).digest(), self.original)
