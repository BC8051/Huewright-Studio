"""Studio 2.8, QA round of 2026-12-25: editing in the interface, driven with the mouse and the keys of a real window.

The events go to the window, not to a widget, so that Qt decides who gets them (a widget hidden under a held button
is never told that the button was let go). An exception in a slot does not stop Qt: every test fails on one.
"""
from dataclasses import replace
import sys
import unittest

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QStyle, QStyleOptionSlider

import test_shortcuts25 as keys
from tone_relay.geometry import Geometry

LEFT, RIGHT, PLAIN = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier


class Driven(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        self.raised = []
        hook, sys.excepthook = sys.excepthook, lambda kind, value, trace: self.raised.append(f'{kind.__name__}: {value}')
        self.addCleanup(setattr, sys, 'excepthook', hook)
        self.addCleanup(lambda: self.assertEqual(self.raised, []))
        keys.Window.setUp(self)
        self.w.activateWindow()
        self.show(0)
        self.canvas = self.w.canvas
        self.pointer = QPoint()

    # --- the mouse and the keys, on the window ---
    def pump(self, times=3):
        for _ in range(times):
            self.app.processEvents()

    def press(self, at, button=LEFT, modifiers=PLAIN):
        self.pointer = at
        QTest.mousePress(self.w.windowHandle(), button, modifiers, at)
        self.pump()

    def move(self, at):
        self.pointer = at
        QTest.mouseMove(self.w.windowHandle(), at)
        self.pump()

    def release(self, button=LEFT, modifiers=PLAIN):
        QTest.mouseRelease(self.w.windowHandle(), button, modifiers, self.pointer)
        self.pump()

    def click(self, at, modifiers=PLAIN):
        self.press(at, LEFT, modifiers)
        self.release(LEFT, modifiers)

    def type(self, key, modifiers=PLAIN):
        QTest.keyClick(self.w.windowHandle(), key, modifiers)
        self.pump()

    def place(self, widget, pos=None):
        """A position of a widget in the window, scrolled into view."""
        self.pump()
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                parent.ensureWidgetVisible(widget, 4, 4)
            parent = parent.parentWidget()
        self.pump()
        at = widget.mapTo(self.w, widget.rect().center() if pos is None else pos)
        self.assertIs(self.w.childAt(at), widget)
        return at

    def on_photo(self, x, y):
        """The window position of a place in the frame (fractions)."""
        box = self.canvas.photo_rect()
        return self.canvas.mapTo(self.w, QPoint(round(box.x() + x * box.width()), round(box.y() + y * box.height())))

    def handle(self, slider):
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        return self.place(slider, slider.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                                               QStyle.SubControl.SC_SliderHandle, slider).center())

    def gradient(self, start=(.3, .3), end=(.6, .6)):
        self.key('linear')
        self.press(self.on_photo(*start))
        self.move(self.on_photo(*end))
        self.release()
        self.settled()

    def lines(self, row):
        return [(mask.start, mask.end) for mask in self.w.photos[row].optics.masks]


class SecondButton(Driven):
    def test_another_button_neither_ends_nor_replaces_a_drag(self):
        w = self.w
        w._open_fine('mask')
        w.light_kind.setCurrentIndex(w.light_kind.findData('brush'))
        w.add_light_button.click()
        self.canvas.zoom_to(1.5)                            # (with the photo enlarged the right button moves the view)
        self.pump()
        self.press(self.on_photo(.45, .45))
        self.move(self.on_photo(.5, .5))
        pan = QPointF(self.canvas.pan)
        self.press(self.pointer, RIGHT)
        self.release(RIGHT)
        self.move(self.on_photo(.55, .5))
        self.release()
        self.assertEqual(self.canvas.pan, pan)
        self.assertIsNone(w.light_drag)
        self.assertIsNone(w.drag_edit)
        (stroke,) = w.current.optics.masks[0].strokes
        self.assertAlmostEqual(stroke[2][-1][0], .55, places=2)
        self.press(self.on_photo(.4, .6))                   # (the next stroke replaced the one that was broken off)
        self.release()
        self.assertEqual(len(w.current.optics.masks[0].strokes), 2)


if __name__ == '__main__':
    unittest.main()
