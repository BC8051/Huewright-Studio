"""Buttons that become signs where a row is too narrow (3.2)."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QPoint                                       # noqa: E402
from PySide6.QtGui import QHelpEvent, QImage, QPainter                          # noqa: E402
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QToolTip, QWidget      # noqa: E402
from unittest.mock import patch                                                 # noqa: E402

from tone_relay import narrow_rows                                              # noqa: E402
from tone_relay.narrow_rows import NarrowRow, SignButton                        # noqa: E402

SIGNS = [value for name, value in vars(narrow_rows).items() if callable(value) and not name.startswith('_')
         and getattr(value, '__module__', '') == narrow_rows.__name__ and not isinstance(value, type)]


class NarrowRows32Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def row(self):
        holder = QWidget()
        bar = QWidget(holder)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(5, 0, 5, 0)
        layout.setSpacing(8)
        first, second = SignButton('the first long words', narrow_rows.swap), SignButton('the second long words', narrow_rows.eye)
        last = QPushButton('last')
        for item in (first, second, last):
            layout.addWidget(item)
        self.addCleanup(holder.deleteLater)
        holder.fit = NarrowRow(bar, layout, (second, first))
        holder.show()
        return holder, bar, first, second, last

    def wide(self, bar, width):
        bar.setFixedWidth(width)
        for _ in range(5):
            self.app.processEvents()

    def test_the_words_go_in_the_agreed_order_and_come_back(self):
        holder, bar, first, second, last = self.row()
        whole = first.sizeHint().width() + second.sizeHint().width() + last.sizeHint().width() + 26
        self.wide(bar, whole)
        self.assertEqual((first.short, second.short), (False, False))
        self.wide(bar, whole - 1)
        self.assertEqual((first.short, second.short), (False, True))
        self.wide(bar, whole - second.saving() - 1)
        self.assertEqual((first.short, second.short), (True, True))
        self.assertEqual((first.text(), second.text()), ('the first long words', 'the second long words'))
        for item in (first, second, last):
            self.assertGreaterEqual(item.width(), item.sizeHint().width())
        self.wide(bar, whole)
        self.assertEqual((first.short, second.short), (False, False))

    def test_other_words_and_a_hidden_button_are_measured_anew_but_nothing_is_laid_out_for_ever(self):
        holder, bar, first, second, last = self.row()
        whole = first.sizeHint().width() + second.sizeHint().width() + last.sizeHint().width() + 26
        self.wide(bar, whole)
        first.setText('the first words, which are much longer now')
        self.wide(bar, whole)
        self.assertTrue(second.short)
        last.hide()
        first.setText('short')
        self.wide(bar, whole)
        self.assertFalse(second.short)
        count, former = [], NarrowRow.fit
        with patch.object(NarrowRow, 'fit', lambda row: (count.append(1), former(row))[1]):
            for _ in range(50):
                self.app.processEvents()
        self.assertEqual(count, [])

    def test_the_tip_says_what_the_sign_is(self):
        button = SignButton('兩張並排', narrow_rows.side_by_side)
        self.addCleanup(button.deleteLater)
        button.setToolTip('two photos')
        shown = []
        with patch.object(QToolTip, 'showText', lambda _place, text, *_: shown.append(text)):
            button.event(QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(1, 1)))
            button.set_short(True)
            button.event(QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(1, 1)))
        self.assertEqual(shown[-1], '兩張並排\ntwo photos')

    def test_every_sign_is_drawn_in_its_place(self):
        self.assertEqual(len(SIGNS), 10)
        for sign in SIGNS:
            image = QImage(24, 24, QImage.Format.Format_RGB32)
            image.fill(0)
            painter = QPainter(image)
            painter.setPen(0xffffff)
            painter.translate(4, 4)
            sign(painter)
            painter.end()
            lit = [(x, y) for x in range(24) for y in range(24) if image.pixel(x, y) & 0xffffff]
            self.assertGreater(len(lit), 20, sign.__name__)
            self.assertTrue(all(4 <= x <= 20 and 4 <= y <= 20 for x, y in lit), sign.__name__)

    def test_a_label_that_gives_way_by_itself_is_not_counted(self):
        holder, bar, first, second, last = self.row()
        label = QLabel('a long line that is elided to nothing')
        bar.layout().insertWidget(0, label)
        holder.fit.without = (label,)
        label.setMinimumWidth(0)
        whole = first.sizeHint().width() + second.sizeHint().width() + last.sizeHint().width() + 34
        self.wide(bar, whole)
        self.assertFalse(second.short)


if __name__ == '__main__':
    unittest.main()
