"""3.2 (owner, 2026-12-30): "I want to zoom with the pinch of the touchpad, not with the logic of a wheel." Two fingers that slide
over a touchpad were taken for a wheel and zoomed the photo; a pinch did nothing. The events are those that Qt 6.10.2 sends on
macOS: a slide has a phase, a wheel has none; the position of a pinch is that in the window, not in the widget."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent, QNativeGestureEvent, QPointingDevice, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from tone_relay import touchpad  # noqa: E402
from tone_relay.eye_view import EyeView  # noqa: E402
from tone_relay.widgets import Canvas  # noqa: E402

NONE, CONTROL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
PHASE = Qt.ScrollPhase
GESTURE = Qt.NativeGestureType


def slide(widget, dx, dy, *, phase=PHASE.ScrollUpdate, held=NONE, pixels=True):
    at = QPointF(widget.rect().center())
    event = QWheelEvent(at, QPointF(widget.mapToGlobal(at.toPoint())), QPoint(dx, dy) if pixels else QPoint(), QPoint(2 * dx, 2 * dy),
                        Qt.MouseButton.NoButton, held, phase, False, Qt.MouseEventSource.MouseEventSynthesizedBySystem)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def gesture(widget, kind, value=0., at=None):
    at = QPointF(widget.rect().center()) if at is None else at
    in_window = QPointF(widget.mapTo(widget.window(), at.toPoint()))
    event = QNativeGestureEvent(kind, QPointingDevice.primaryPointingDevice(), 2, in_window, in_window,
                                QPointF(widget.mapToGlobal(at.toPoint())), value, QPointF())
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def spread(widget, *values, at=None):
    gesture(widget, GESTURE.BeginNativeGesture, at=at)
    for value in values:
        gesture(widget, GESTURE.ZoomNativeGesture, value, at)
    gesture(widget, GESTURE.EndNativeGesture, at=at)


class Photo(unittest.TestCase):
    """The photo in the window (widgets.Canvas), which does not lie in the corner of its window."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.window.resize(1100, 800)
        self.canvas = Canvas()
        self.canvas.setParent(self.window)
        self.canvas.setGeometry(QRect(230, 120, 800, 600))
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        frame = QImage(1200, 800, QImage.Format.Format_RGB32)
        frame.fill(Qt.GlobalColor.darkGray)
        self.canvas.set_images(frame, frame)
        self.app.processEvents()
        self.assertEqual(self.canvas.zoom, 1.)

    def test_a_pinch_zooms_and_what_is_under_it_stays_there(self):
        at = QPointF(520, 210)
        under = self.canvas.image_point(at)
        spread(self.canvas, .1, .1, .25, at=at)
        self.assertAlmostEqual(self.canvas.zoom, 1.1 * 1.1 * 1.25, places=6)
        np.testing.assert_allclose(self.canvas.image_point(at), under, atol=1e-6)
        spread(self.canvas, -.2, at=at)
        self.assertAlmostEqual(self.canvas.zoom, 1.1 * 1.1, places=6)
        np.testing.assert_allclose(self.canvas.image_point(at), under, atol=1e-6)
        spread(self.canvas, -.5, -.5, at=at)
        self.assertEqual(self.canvas.zoom, 1.)              # not smaller than the view, and in its middle again
        self.assertEqual(self.canvas.pan, QPointF())

    def test_a_slide_moves_the_photo_and_does_not_zoom(self):
        for phase in (PHASE.ScrollBegin, PHASE.ScrollUpdate, PHASE.ScrollMomentum, PHASE.ScrollEnd):
            self.assertTrue(slide(self.canvas, 0, 40, phase=phase))
            self.assertEqual((self.canvas.zoom, self.canvas.pan), (1., QPointF()))      # all of it is seen: it stays
        self.canvas.zoom_to(3.)
        seen = []
        self.canvas.zoom_changed.connect(seen.append)
        slide(self.canvas, 30, -12, phase=PHASE.ScrollBegin)
        slide(self.canvas, 5, 0, phase=PHASE.ScrollMomentum)
        self.assertEqual((self.canvas.zoom, self.canvas.pan), (3., QPointF(35, -12)))
        slide(self.canvas, 10, 4, pixels=False)             # (a system that says the angle only)
        self.assertEqual(self.canvas.pan, QPointF(45, -8))
        self.assertEqual(seen, [])                          # (nothing is worked out again for a move)

    def test_a_flick_ends_at_the_edge(self):
        self.canvas.zoom_to(3.)
        for _ in range(200):
            slide(self.canvas, 60, 45, phase=PHASE.ScrollMomentum)
        box = self.canvas.crop_rect()
        self.assertAlmostEqual(box.left(), 16, places=6)
        self.assertAlmostEqual(box.top(), 16, places=6)
        for _ in range(200):
            slide(self.canvas, -60, -45, phase=PHASE.ScrollMomentum)
        box = self.canvas.crop_rect()
        self.assertAlmostEqual(box.right(), 800 - 16, places=6)
        self.assertAlmostEqual(box.bottom(), 600 - 16, places=6)

    def test_a_photo_beyond_its_edge_does_not_jump_back(self):
        self.canvas.zoom_to(3.)
        self.canvas.pan = QPointF(2000, 0)                  # (as the mouse can drag it)
        slide(self.canvas, 20, 0)
        self.assertEqual(self.canvas.pan.x(), 2000)
        slide(self.canvas, -20, 0)
        self.assertEqual(self.canvas.pan.x(), 1980)

    def test_the_wheel_of_a_mouse_and_a_slide_with_control_zoom_as_before(self):
        for held, phase in ((NONE, PHASE.NoScrollPhase), (CONTROL, PHASE.NoScrollPhase), (CONTROL, PHASE.ScrollUpdate)):
            self.canvas.fit()
            slide(self.canvas, 0, 60, held=held, phase=phase, pixels=False)
            self.assertAlmostEqual(self.canvas.zoom, 1.19, places=6)

    def test_nothing_moves_under_a_stroke_or_a_drag(self):
        self.canvas.zoom_to(2.)
        at = QPointF(400, 300)
        press = QMouseEvent(QEvent.Type.MouseButtonPress, at, QPointF(self.canvas.mapToGlobal(at.toPoint())), Qt.MouseButton.LeftButton,
                            Qt.MouseButton.LeftButton, NONE)
        self.canvas.brush = 'heal'
        self.app.sendEvent(self.canvas, press)
        self.assertEqual(self.canvas.drag_kind, 'brush')
        slide(self.canvas, 30, 30)
        spread(self.canvas, .5)
        self.assertEqual((self.canvas.zoom, self.canvas.pan), (2., QPointF()))

    def test_without_a_photo(self):
        empty = Canvas()
        self.addCleanup(empty.deleteLater)
        empty.resize(300, 200)
        slide(empty, 5, 5)
        spread(empty, .3)
        self.assertEqual(empty.zoom, 1.)

    def test_a_pinch_is_taken_whole_and_other_gestures_are_left_alone(self):
        for kind in (GESTURE.BeginNativeGesture, GESTURE.ZoomNativeGesture, GESTURE.EndNativeGesture):
            self.assertTrue(gesture(self.canvas, kind))
        self.assertFalse(gesture(self.canvas, GESTURE.RotateNativeGesture, 12.))
        self.assertEqual(self.canvas.zoom, 1.)


class Edge(unittest.TestCase):
    def test_a_photo_that_fits_stays_and_an_off_centre_one_may_come_back(self):
        self.assertEqual(touchpad.held_back(0., 25., 700., 800.), 0.)
        self.assertEqual(touchpad.held_back(40., -25., 700., 800.), 15.)
        self.assertEqual(touchpad.held_back(40., 25., 700., 800.), 40.)
        self.assertEqual(touchpad.held_back(0., 500., 1000., 800.), 116.)


class EyeOf(EyeView):
    """The view of the eyes with a photo of 6000 x 4000, without the window that looks for the eyes."""
    size_seen = (6000, 4000)

    def _describe(self):
        pass


class Eye(unittest.TestCase):
    """The view of the eyes has three sizes."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        class Owner:
            asked = set()

            def __getattr__(self, name):
                return lambda *args: None
        self.view = EyeOf(Owner())
        self.view.resize(600, 400)
        self.addCleanup(self.view.deleteLater)
        self.view.centre = 3000., 2000.
        self.view.zoom = 1.

    def test_fingers(self):
        view = self.view
        slide(view, 30, -10)
        ratio = view.devicePixelRatioF()
        self.assertEqual((view.zoom, view.centre), (1., (3000 - 30 * ratio, 2000 + 10 * ratio)))
        spread(view, .1, .1)
        self.assertEqual(view.zoom, 1.)                     # (1.21: not far enough)
        spread(view, .1, .1, .1)
        self.assertEqual(view.zoom, 2.)
        spread(view, -.15, -.15)
        self.assertEqual(view.zoom, 1.)


if __name__ == '__main__':
    unittest.main()
