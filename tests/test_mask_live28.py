"""Studio 2.8: a gradient is seen while it is drawn, and moved where it lies (owner 2026-12-24 23:03).

"When I draw a gradient or a round mask there is no live preview of where the mask is, as Lightroom gives: I draw a
line, tick Show mask, press Redraw and draw again. I want to change it directly, as in Lightroom." Every step of the
drag is the photo's edit under one gesture: the mask exists and is tinted over the picture while the button is held,
the drag is one history entry, and the handles, the line and the outline of the selected gradient can be taken hold of.
"""
import math
import unittest

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

import test_shortcuts25 as keys

LEFT, PLAIN = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


class Gradient(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.show(0)
        self.settled()
        self.canvas = self.w.canvas

    def at(self, x, y):
        """The widget position of a place in the frame (fractions)."""
        box = self.canvas.photo_rect()
        return QPoint(round(box.x() + x * box.width()), round(box.y() + y * box.height()))

    def frame(self, point):
        return self.canvas.image_point(QPointF(point))

    def masks(self):
        return self.w.current.optics.masks

    def draw(self, name, a, b, steps=()):
        """Arm the tool `name`, press at a, pass the steps, stop at b; the button is still down."""
        self.key(name)
        self.assertEqual(self.canvas.draw_light, name)
        QTest.mousePress(self.canvas, LEFT, PLAIN, self.at(*a))
        for step in (*steps, b):
            QTest.mouseMove(self.canvas, self.at(*step))
            self.app.processEvents()

    def drag(self, a, b):
        QTest.mousePress(self.canvas, LEFT, PLAIN, self.at(*a))
        QTest.mouseMove(self.canvas, self.at(*b))
        self.app.processEvents()
        QTest.mouseRelease(self.canvas, LEFT, PLAIN, self.at(*b))
        self.app.processEvents()

    def test_the_gradient_is_there_and_tinted_while_it_is_drawn(self):
        w, canvas = self.w, self.canvas
        history = len(w.undo_history)
        self.assertFalse(w.show_light_range.isChecked())
        self.draw('linear', (.3, .2), (.3, .5), steps=[(.3, .3)])
        self.assertEqual(len(self.masks()), 1)                      # with the button still down
        mask = self.masks()[0]
        self.assertEqual(mask.kind, 'linear')
        self.assertAlmostEqual(mask.end[1], self.frame(self.at(.3, .5))[1], places=3)
        self.assertIs(canvas.light_outline, mask)
        self.assertFalse(canvas.grade_overlay.isNull())             # where it reaches, without 顯示遮罩
        tint = canvas.grade_overlay.toImage()
        self.assertGreater(tint.pixelColor(tint.width() // 2, 2).alpha(), 100)                  # full strength above the start
        self.assertEqual(tint.pixelColor(tint.width() // 2, tint.height() - 3).alpha(), 0)      # none below the end
        self.assertEqual(len(w.undo_history), history)              # one gesture, not yet in the history
        self.assertIsNotNone(w.drag_edit)
        QTest.mouseMove(canvas, self.at(.3, .8))                    # further: the same mask follows
        self.app.processEvents()
        self.assertEqual(len(self.masks()), 1)
        self.assertAlmostEqual(self.masks()[0].end[1], self.frame(self.at(.3, .8))[1], places=3)
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.3, .8))
        self.app.processEvents()
        self.assertEqual(len(w.undo_history), history + 1)          # one entry for the whole drag
        self.assertEqual(w.undo_history[-1].title, '線性漸層')
        self.assertIsNone(w.drag_edit)
        self.assertIsNone(canvas.draw_light)
        self.assertTrue(canvas.grade_overlay.isNull())              # let go: the tint follows 顯示遮罩 again
        self.assertEqual(w.light_picker.count(), 1)
        self.settled()
        w._undo()
        self.app.processEvents()
        self.assertEqual(self.masks(), ())

    def test_a_drag_too_short_or_given_up_leaves_nothing(self):
        w, canvas = self.w, self.canvas
        history, optics = len(w.undo_history), w.current.optics
        self.draw('radial', (.5, .5), (.505, .5))                   # never a gradient
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.505, .5))
        self.app.processEvents()
        self.assertEqual((self.masks(), len(w.undo_history)), ((), history))
        w._cancel_grade_tool()
        self.draw('radial', (.5, .5), (.505, .5), steps=[(.7, .7)])     # one for a while, then back to the start
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.505, .5))
        self.app.processEvents()
        self.assertEqual((self.masks(), len(w.undo_history)), ((), history))
        self.assertIsNone(w.drag_edit)
        self.assertTrue(canvas.grade_overlay.isNull())
        w._cancel_grade_tool()
        self.draw('radial', (.5, .5), (.7, .7))
        self.assertEqual(len(self.masks()), 1)
        QTest.keyClick(canvas, Qt.Key.Key_Escape)                   # Esc with the button down
        self.app.processEvents()
        self.assertEqual((self.masks(), len(w.undo_history)), ((), history))
        self.assertEqual(w.current.optics, optics)
        self.assertIsNone(canvas.draw_light)
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.7, .7))
        self.app.processEvents()
        self.assertEqual((self.masks(), len(w.undo_history)), ((), history))

    def made(self, name, a, b):
        self.draw(name, a, b)
        QTest.mouseRelease(self.canvas, LEFT, PLAIN, self.at(*b))
        self.app.processEvents()
        self.settled()
        (mask,) = self.masks()
        self.assertIs(self.canvas.light_outline, mask)              # selected: its handles are on the photo
        return mask

    def test_the_handles_of_a_linear_gradient_are_moved_where_they_lie(self):
        w, canvas = self.w, self.canvas
        first = self.made('linear', (.3, .2), (.3, .6))
        history = len(w.undo_history)
        self.assertEqual(canvas._light_part(QPointF(self.at(.3, .6))), 'end')
        self.assertEqual(canvas._light_part(QPointF(self.at(.3, .2))), 'start')
        self.assertEqual(canvas._light_part(QPointF(self.at(.3, .4))), 'move')
        self.assertIsNone(canvas._light_part(QPointF(self.at(.7, .9))))
        QTest.mousePress(canvas, LEFT, PLAIN, self.at(.3, .6))      # the end, taken to the right and down
        QTest.mouseMove(canvas, self.at(.5, .8))
        self.app.processEvents()
        held = self.masks()[0]
        self.assertEqual(held.start, first.start)
        self.assertAlmostEqual(held.end[0], self.frame(self.at(.5, .8))[0], places=3)
        self.assertFalse(canvas.grade_overlay.isNull())             # tinted while it is held
        self.assertEqual(len(w.undo_history), history)
        QTest.mouseRelease(canvas, LEFT, PLAIN, self.at(.5, .8))
        self.app.processEvents()
        self.assertEqual(len(w.undo_history), history + 1)
        self.assertEqual(w.undo_history[-1].title, '局部遮罩調整')
        self.assertTrue(canvas.grade_overlay.isNull())
        second = self.masks()[0]
        self.assertEqual((second.exposure, second.feather), (first.exposure, first.feather))    # only its place changed
        self.settled()
        middle = ((second.start[0] + second.end[0]) / 2, (second.start[1] + second.end[1]) / 2)
        self.drag(middle, (middle[0] + .1, middle[1] - .05))        # the middle: the whole gradient
        third = self.masks()[0]
        for was, now in ((second.start, third.start), (second.end, third.end)):
            self.assertAlmostEqual(now[0] - was[0], .1, places=2)
            self.assertAlmostEqual(now[1] - was[1], -.05, places=2)
        self.assertEqual(len(w.undo_history), history + 2)
        self.settled()
        w._undo()
        self.app.processEvents()
        self.assertEqual(self.masks()[0], second)
        QTest.mouseClick(canvas, LEFT, PLAIN, self.at(*second.end))     # a click on a handle changes nothing
        self.app.processEvents()
        self.assertEqual((self.masks()[0], len(w.undo_history)), (second, history + 1))

    def test_a_radial_gradient_is_moved_by_its_centre_and_sized_by_its_handles_and_outline(self):
        w, canvas = self.w, self.canvas
        first = self.made('radial', (.5, .5), (.7, .65))            # radii .2 and .15 about the centre
        self.assertEqual(canvas._light_part(QPointF(self.at(.5, .5))), 'move')
        for place, part in (((.7, .5), 'rx'), ((.3, .5), 'rx'), ((.5, .65), 'ry'), ((.5, .35), 'ry')):
            self.assertEqual(canvas._light_part(QPointF(self.at(*place))), part, place)
        slant = (.5 + .2 * math.cos(.8), .5 + .15 * math.sin(.8))   # on the outline, between two handles
        self.assertEqual(canvas._light_part(QPointF(self.at(*slant))), 'scale')
        self.assertIsNone(canvas._light_part(QPointF(self.at(.58, .5))))            # inside, away from all of them
        self.assertIsNone(canvas._light_part(QPointF(self.at(.7, .65))))            # (the corner the drag ended at)
        self.drag((.5, .5), (.4, .45))
        moved = self.masks()[0]
        for was, now in ((first.start, moved.start), (first.end, moved.end)):
            self.assertAlmostEqual(now[0] - was[0], -.1, places=2)
            self.assertAlmostEqual(now[1] - was[1], -.05, places=2)
        self.settled()
        self.drag((moved.start[0] - .2, moved.start[1]), (moved.start[0] - .3, moved.start[1]))     # the left handle, out
        wider = self.masks()[0]
        self.assertEqual(wider.start, moved.start)
        self.assertAlmostEqual(wider.end[0] - wider.start[0], .3, places=2)
        self.assertEqual(wider.end[1], moved.end[1])                # the other radius is as it was
        self.settled()
        self.drag((wider.start[0], wider.start[1] + .15), (wider.start[0], wider.start[1] + .05))   # the lower handle, in
        flatter = self.masks()[0]
        self.assertAlmostEqual(flatter.end[1] - flatter.start[1], .05, places=2)
        self.assertEqual(flatter.end[0], wider.end[0])
        self.settled()
        rx, ry = flatter.end[0] - flatter.start[0], flatter.end[1] - flatter.start[1]
        slant = flatter.start[0] + rx * math.cos(.8), flatter.start[1] + ry * math.sin(.8)
        self.drag(slant, (flatter.start[0] + rx * 1.5 * math.cos(.8), flatter.start[1] + ry * 1.5 * math.sin(.8)))
        larger = self.masks()[0]
        self.assertEqual(larger.start, flatter.start)
        self.assertAlmostEqual((larger.end[0] - larger.start[0]) / rx, 1.5, delta=.08)
        self.assertAlmostEqual((larger.end[1] - larger.start[1]) / ry, 1.5, delta=.08)
        self.assertEqual(len(w.undo_history), 5)                    # drawn, moved, two radii, sized

    def test_the_tint_stays_with_show_mask_and_the_split_view_keeps_its_divider(self):
        w, canvas = self.w, self.canvas
        mask = self.made('linear', (.3, .2), (.3, .6))
        w.show_light_range.setChecked(True)
        self.app.processEvents()
        self.assertFalse(canvas.grade_overlay.isNull())
        self.drag(mask.end, (.4, .7))
        self.assertFalse(canvas.grade_overlay.isNull())             # still shown after the drag
        self.assertGreater(canvas.grade_overlay.width(), w.LIGHT_OVERLAY_SIDE)      # and at the photo's size again
        w.modes.button(0).click() if hasattr(w.modes.button(0), 'click') else None
        self.app.processEvents()
        if canvas.mode == 'split':
            split = canvas.split
            self.drag((.8, .9), (.6, .9))                           # away from the gradient: the divider, as before
            self.assertNotEqual(canvas.split, split)
            self.assertEqual(len(self.masks()), 1)


if __name__ == '__main__':
    unittest.main()
