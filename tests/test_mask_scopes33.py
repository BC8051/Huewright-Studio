"""3.3: what the edit page has of scopes and brushes works on the mask page too (the graph and the capture line stand on
top of that page while it is open): the zone of 明暗分區 under the pointer is marked on the photo, the triangles of the
histogram switch the clipping warning, R G B under the pointer are shown in the capture line; the wheel over the photo is
the size of the mask brush and Shift+wheel its feather, `[` `]` too. Real windows, mouse, wheel and keys."""
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

import test_edit_panel33 as panel33
import test_edit_qa28 as qa
import test_scopes33 as scopes33
from tone_relay import brush_wheel, zone_scope
from tone_relay.imaging import LightMask

SHIFT = Qt.KeyboardModifier.ShiftModifier


class ScopesOnTheMaskPage(scopes33.WindowCase):
    def open(self):
        w = self.w
        at = w.tool_rail.buttons['mask'].mapTo(w, w.tool_rail.buttons['mask'].rect().center())
        QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        self.spin(.05)
        self.assertIs(w.pages.currentWidget(), w.mask_page)
        self.assertTrue(w.mask_page.isAncestorOf(w.scopes) and w.scopes.isVisibleTo(w))

    def hover(self, zone):
        w = self.w
        at = self.point(zone)
        inside = w.scopes.mapTo(w, at)
        self.assertIs(w.childAt(inside), w.scopes)
        QTest.mouseMove(w.windowHandle(), inside)
        self.app.sendEvent(w.scopes, QMouseEvent(QEvent.Type.MouseMove, QPointF(at), QPointF(w.scopes.mapToGlobal(at)),
                                                 Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.spin(.05)

    def test_the_zone_under_the_pointer_is_marked_on_the_photo(self):
        w = self.w
        self.open()
        self.zones()
        self.assertTrue(w.mask_page.isAncestorOf(w.scopes) and w.scopes.isVisibleTo(w))
        self.assertIsNone(self.overlay())
        height, width = w.current.photo.image.shape[:2]
        for zone, strip in ((1, 1), (4, 3), (0, 0)):
            self.hover(zone)
            self.assertEqual(w.scopes.marked(), zone)
            mark = self.overlay()
            self.assertEqual(mark.shape, (height, width))
            for other in range(4):
                inside = mark[:, other * width // 4 + 20:(other + 1) * width // 4 - 20]
                self.assertTrue((inside > 100).all() if other == strip else not inside.any(), (zone, other))
        self.app.sendEvent(w.scopes, QEvent(QEvent.Type.Leave))
        self.spin(.05)
        self.assertIsNone(self.overlay())
        # With a mask: the zone is marked while 顯示遮罩 is off; the mask's own tint stays while it is on.
        w._change_photo('mask', optics=w.current.optics.__class__(masks=(LightMask('linear', (.1, .5), (.9, .5), exposure=0.),)))
        w._sync_light_masks(0)
        w.show_light_range.setChecked(False)
        self.settled()
        self.spin()
        self.assertTrue(w.mask_page.adjust_view.isVisibleTo(w) and w.scopes.isVisibleTo(w))
        self.assertIsNone(self.overlay())
        self.hover(1)
        mark = self.overlay()
        self.assertTrue((mark[:, width // 4 + 20:width // 2 - 20] > 100).all() and not mark[:, 20:width // 4 - 20].any())
        w.show_light_range.setChecked(True)
        self.spin(.05)
        self.hover(1)
        tint = self.overlay()
        self.assertTrue(tint[:, 20:width // 4 - 20].any())            # (the gradient, not the zone)
        # The zones are still those of the photo as it is shown, with what the mask does.
        before = w.scopes.zone_data().shares
        w.light_knobs['exposure'].slider.setValue(300)
        self.settled()
        self.spin()
        self.assertNotEqual(w.scopes.zone_data().shares, before)

    def test_a_triangle_of_the_histogram_switches_the_clipping_warning(self):
        w = self.w
        self.open()
        self.assertEqual(w.scopes.mode, 'histogram')
        self.assertFalse(w.clipping_toggle.isChecked() or w.scopes.clip_shown)
        black, white = (w.scopes.mapTo(w, square.center().toPoint()) for square in w.scopes.corners())
        QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, white)
        self.spin(.05)
        self.assertTrue(w.clipping_toggle.isChecked() and w.scopes.clip_shown)
        width = w.current.photo.image.shape[1]
        warned = self.overlay()                                     # the black and the white strip are marked
        self.assertTrue(warned[:, 20:width // 4 - 20].all() and warned[:, -width // 4 + 20:-20].all())
        self.assertFalse(warned[:, width // 4 + 20:3 * width // 4 - 20].any())
        QTest.mouseClick(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, black)
        self.spin(.05)
        self.assertFalse(w.clipping_toggle.isChecked() or w.scopes.clip_shown)
        self.assertIsNone(self.overlay())
        self.assertIs(w.pages.currentWidget(), w.mask_page)

    def test_r_g_b_under_the_pointer(self):
        w = self.w
        self.show(2)
        self.open()
        readout = w.pointer_rgb.readouts[0]
        self.assertIs(readout.parentWidget(), w.capture_line)
        self.assertTrue(w.mask_page.isAncestorOf(w.capture_line) and w.capture_line.isVisibleTo(w))
        self.assertFalse(readout.isVisible())
        values = []
        for x in (.3, .7):
            at = QPoint(round(x * w.canvas.width()), round(.5 * w.canvas.height()))
            QTest.mouseMove(w.windowHandle(), w.canvas.mapTo(w, at))
            self.spin(.03)
            value = w.pointer_rgb.value
            self.assertIsNotNone(value)
            self.assertTrue(readout.isVisibleTo(w))
            self.assertEqual(readout.text(), 'R {}    G {}    B {}'.format(*value))
            w.canvas.update()
            self.spin(.03)
            self.assertLessEqual(np.abs(np.array(value) - scopes33.pixels_of(w.canvas)[at.y(), at.x()]).max(), 3)
            values.append(value)
        self.assertGreater(values[1][0], values[0][0] + 60)          # red grows to the right
        QTest.mouseMove(w.windowHandle(), w.scope_picker.mapTo(w, QPoint(5, 5)))
        self.app.sendEvent(w.canvas, QEvent(QEvent.Type.Leave))
        self.spin(.03)
        self.assertFalse(readout.isVisible())


class BrushOnTheMaskPage(panel33.Brushes):
    def brush(self):
        """The mask brush, taken up on the mask page with the mouse: its row 筆刷."""
        w = self.w
        page = w.mask_page
        self.click(self.place(w.tool_rail.buttons['mask']))
        self.assertIs(w.pages.currentWidget(), page)
        self.click(self.place(page.kind_buttons['brush']))
        self.settled()
        self.assertEqual(self.canvas.brush, 'light')
        self.assertTrue(w.light_brush_size.isVisibleTo(w) and w.light_feather.isVisibleTo(w))
        self.assertTrue(page.isAncestorOf(w.light_brush_size))
        return w.light_brush_size, w.light_feather, lambda: round(self.canvas.radius * 1000)

    def test_the_wheel_is_its_size_and_shift_wheel_its_feather(self):
        w = self.w
        size, feather, outline = self.brush()
        self.assertEqual(brush_wheel.held(w)[:3], ('mask', size, feather))
        steps = len(w.undo_history)
        self.move(self.on_photo(.5, .5))
        view, start = self.view(), size.value
        self.turn(2)
        self.assertGreater(size.value, start)
        self.assertEqual(outline(), size.value)
        self.assertEqual(self.view(), view)                         # (not a zoom)
        self.turn(-1)
        self.assertEqual(len(w.undo_history), steps)                # the size is the tool's: no step of the history
        soft = w.current.optics.masks[0].feather
        for _ in range(3):
            self.turn(-1, SHIFT)
        self.assertAlmostEqual(w.current.optics.masks[0].feather, soft - .15)
        self.assertEqual(feather.value, round(soft * 100) - 15)
        self.wait(lambda: len(w.undo_history) == steps + 1, 'the turn of the wheel is one step')
        self.assertIs(w.pages.currentWidget(), w.mask_page)
        self.check(size, feather, outline, 5)                       # the wheel, `[` `]`, Shift, Ctrl+wheel, the touchpad

    def test_the_keys_and_a_brush_that_is_a_component(self):
        w = self.w
        page = w.mask_page
        self.click(self.place(w.tool_rail.buttons['mask']))
        self.gradient()
        row = page.list_panel.items[0]
        next(action for action in row.subtract.menu().actions() if action.text() == '筆刷').trigger()
        self.settled()
        self.assertEqual((self.canvas.brush, w.light_parts.currentIndex()), ('light', 1))
        size, feather = w.light_brush_size, w.light_feather
        self.move(self.on_photo(.5, .5))
        start = size.value
        self.type(Qt.Key.Key_BracketRight)
        self.assertGreater(size.value, start)
        self.type(Qt.Key.Key_BracketLeft)
        self.type(Qt.Key.Key_BracketLeft)
        self.assertLess(size.value, start)
        soft = w.current.optics.masks[0].parts[0].feather           # the feather of the brush component
        self.type(Qt.Key.Key_BracketRight, SHIFT)
        self.assertAlmostEqual(w.current.optics.masks[0].parts[0].feather, soft + .05)
        self.turn(-2, SHIFT)
        self.assertAlmostEqual(w.current.optics.masks[0].parts[0].feather, soft - .05)
        self.assertEqual(w.current.optics.masks[0].feather, .7)     # (the gradient keeps its own)
        # Put down, the wheel zooms again.
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(self.canvas.brush)
        zoom, kept = self.canvas.zoom, size.value
        self.turn(1)
        self.assertAlmostEqual(self.canvas.zoom, zoom * 1.19, places=6)
        self.assertEqual(size.value, kept)


for _name in dir(panel33.Brushes):          # (the tests of the edit page's brushes are run by their own module)
    if _name.startswith('test_'):
        setattr(BrushOnTheMaskPage, _name, None)


if __name__ == '__main__':
    import unittest
    unittest.main()
