"""Studio 2.5 (2026-12-23): the mouse wheel over a slider, a number field or a drop-down list.

Owner: "while I edit, when the pointer passes over a parameter's slider and the wheel moves, the parameter changes
with it. Can that be changed?" Qt gives the wheel to the control under the pointer, so scrolling a panel changed
whatever slider, number field or list the pointer happened to cross. `widgets.WheelGuard` hands the event on
instead: the value stays and the panel scrolls.
"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QDoubleSpinBox, QScrollArea, QSlider, QSpinBox, QVBoxLayout,  # noqa: E402
                               QWidget)

from tone_relay import widgets  # noqa: E402
from tone_relay.widgets import Knob  # noqa: E402


def turn(widget, notches=-1):
    """One turn of the wheel with the pointer in the middle of `widget`; True when something took it."""
    centre = QPointF(widget.rect().center())
    event = QWheelEvent(centre, QPointF(widget.mapToGlobal(centre.toPoint())), QPoint(0, 0), QPoint(0, 120 * notches),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.area = QScrollArea()
        inner = QWidget()
        column = QVBoxLayout(inner)
        self.knob = Knob('曝光', -100, 100, 10)
        self.plain = QSlider(Qt.Orientation.Horizontal)
        self.plain.setRange(0, 100)
        self.plain.setValue(40)
        self.whole = QSpinBox()
        self.whole.setRange(0, 100)
        self.whole.setValue(40)
        self.list = QComboBox()
        self.list.addItems(['一', '二', '三'])
        self.list.setCurrentIndex(1)
        for control in (self.knob, self.plain, self.whole, self.list):
            column.addWidget(control)
        for _ in range(40):
            filler = QWidget()
            filler.setFixedHeight(60)
            column.addWidget(filler)
        self.area.setWidget(inner)
        self.area.resize(420, 300)
        self.area.show()
        self.addCleanup(self.area.deleteLater)
        self.app.processEvents()
        self.bar = self.area.verticalScrollBar()
        self.assertGreater(self.bar.maximum(), 500)
        self.guard = widgets.guard_wheel()
        self.addCleanup(lambda: self.app.installEventFilter(self.guard))        # a test below takes it out

    def values(self):
        return self.knob.value, self.knob.box.value(), self.plain.value(), self.whole.value(), self.list.currentIndex()

    def test_the_guard_is_installed_once(self):
        self.assertIsInstance(self.guard, widgets.WheelGuard)
        self.assertIs(widgets.guard_wheel(), self.guard)

    def test_the_wheel_over_a_control_scrolls_the_panel_and_leaves_the_value(self):
        before = self.values()
        for control in (self.knob.slider, self.knob.box, self.plain, self.whole, self.list):
            at = self.bar.value()
            self.assertTrue(turn(control), control)                 # the scroll area took it
            self.assertGreater(self.bar.value(), at, control)
            self.assertEqual(self.values(), before, control)
        up = self.bar.value()
        turn(self.knob.slider, notches=1)
        self.assertLess(self.bar.value(), up)
        self.assertEqual(self.values(), before)

    def test_the_same_for_a_wheel_event_from_the_window_system(self):
        """As the mouse sends it: to whatever is under the pointer, here also the text part of a number field."""
        from PySide6.QtTest import QTest
        window = self.area.windowHandle()
        before = self.values()
        for control in (self.knob.slider, self.knob.box.lineEdit(), self.whole, self.list):
            at = self.bar.value()
            where = QPointF(control.mapTo(self.area, control.rect().center()))
            QTest.wheelEvent(window, where, QPoint(0, -120))
            self.app.processEvents()
            self.assertEqual(self.values(), before, control)
            self.assertGreater(self.bar.value(), at, control)
            self.bar.setValue(0)                 # the controls back under where the test points
            self.app.processEvents()

    def test_a_control_outside_any_scrolling_panel_keeps_its_value(self):
        loose = QSlider(Qt.Orientation.Horizontal)
        loose.setRange(0, 100)
        loose.setValue(30)
        loose.show()
        self.addCleanup(loose.deleteLater)
        self.assertFalse(turn(loose))
        self.assertEqual(loose.value(), 30)

    def test_a_number_field_that_is_being_typed_in_keeps_its_value_too(self):
        self.knob.box.setFocus()
        self.app.processEvents()
        before = self.values()
        turn(self.knob.box)
        self.assertEqual(self.values(), before)

    def test_without_the_guard_qt_changes_the_value(self):
        """What the owner saw: the reason for the guard, and the proof that the test above can fail."""
        self.app.removeEventFilter(self.guard)
        before = self.values()
        at = self.bar.value()
        turn(self.plain)
        turn(self.list)
        self.assertNotEqual(self.values(), before)
        self.assertEqual(self.bar.value(), at)

    def test_scroll_bars_and_plain_panels_still_scroll(self):
        at = self.bar.value()
        turn(self.bar)
        self.assertGreater(self.bar.value(), at)
        at = self.bar.value()
        turn(self.area.viewport())
        self.assertGreater(self.bar.value(), at)

    def test_keys_and_dragging_still_change_a_slider(self):
        self.plain.setFocus()
        self.plain.triggerAction(QSlider.SliderAction.SliderSingleStepAdd)
        self.assertEqual(self.plain.value(), 41)
        self.knob.slider.setValue(25)
        self.assertEqual(self.knob.box.value(), 25)

    def test_the_main_window_installs_it(self):
        import tone_relay.desktop as desktop
        from inspect import getsource
        self.assertIn('guard_wheel()', getsource(desktop.MainWindow.__init__))


if __name__ == '__main__':
    unittest.main()
