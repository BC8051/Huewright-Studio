"""3.3, the first run of the whole suite on the hosts (docs/studio/SUITE-3.3.md): what a computer whose letters are wider than
this one's must not break. The hosts have other fonts or none (Qt's offscreen platform on Windows draws every letter as a box
as wide as an M); here the letters are made wide with a letter spacing, so that these tests say the same on every host."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QFont, QFontMetricsF, QHelpEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLineEdit, QSplitter, QToolTip, QVBoxLayout, QWidget  # noqa: E402

from tone_relay import i18n, zone_scope  # noqa: E402
from tone_relay.crop import FULL  # noqa: E402
from tone_relay.grade_widgets import ColorScopes, ScopeData  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.narrow_rows import FitTexts  # noqa: E402


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)

    def pump(self, times=5):
        for _ in range(times):
            self.app.processEvents()

    def wide(self, widget, spacing):
        """The widget's letters `spacing` pixels further apart."""
        font = QFont(widget.font())
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
        widget.setFont(font)


def picture(dark=2, topped=7):
    """A grey picture with rows that are black and rows whose green is at the top: the longest of the sentences."""
    pixels = np.full((100, 100, 3), 30000, np.uint16)
    pixels[:dark] = 0
    pixels[dark:dark + topped] = (20000, 65535, 20000)
    return pixels


class ZoneSentence(App):
    """明暗分區: the sentence under the graph is whole at the letters of any computer, or ends in an ellipsis and is in the tip."""

    def widget(self, width=250, spacing=0.):
        widget = ColorScopes()
        self.addCleanup(widget.deleteLater)
        self.wide(widget, spacing)
        widget.set_mode('zones')
        widget.resize(width, widget.minimumHeight())
        pixels = picture()
        widget.set_data(ScopeData.sample(pixels))
        sample = np.ascontiguousarray(pixels[::4, ::4])
        widget.set_shown(sample, Geometry(), FULL, sample, None)
        return widget

    def needed(self, widget, size, below, words):
        font = QFont(widget.font())
        font.setPixelSize(size)
        return QFontMetricsF(font).boundingRect(below, zone_scope.WRAPPED, words).height()

    def test_two_lines_where_the_letters_are_common(self):
        i18n.set_language('zh-Hant')
        widget = self.widget(300)
        data = widget.zone_data()
        with_words, without = zone_scope.layout(widget.rect(), widget.font(), data), zone_scope.layout(widget.rect(), widget.font())
        self.assertEqual(with_words, without)                       # the place of 3.3's first design: nothing moved
        self.assertFalse(zone_scope.cut(widget.rect(), widget.font(), data))
        self.assertEqual(zone_scope.written(widget.rect(), widget.font(), data)[1], zone_scope.sentence(data))

    def test_wider_letters_get_the_lines_they_need_and_the_graph_is_lower(self):
        for language in ('en', 'zh-Hant', 'zh-Hans'):
            i18n.set_language(language)
            plain = self.widget()
            usual = zone_scope.layout(plain.rect(), plain.font())
            for spacing in (1., 2., 3., 5.):
                widget = self.widget(spacing=spacing)
                data = widget.zone_data()
                words = zone_scope.sentence(data)
                box, strip, names, below = zone_scope.layout(widget.rect(), widget.font(), data)
                where = language, spacing
                self.assertGreaterEqual(box.height(), zone_scope.GRAPH - .5, where)
                self.assertLessEqual(below.bottom(), widget.height(), where)            # inside the widget
                self.assertGreaterEqual(below.height(), usual[3].height(), where)       # never less than the two lines
                self.assertAlmostEqual(names.bottom() + 1, below.top(), msg=where)
                size, shown = zone_scope.written(widget.rect(), widget.font(), data)
                self.assertLessEqual(self.needed(widget, size, below, shown), below.height() + 1, where)      # what is painted fits
                if zone_scope.cut(widget.rect(), widget.font(), data):
                    self.assertEqual(size, zone_scope.SIZES[-1], where)                 # only at the smallest size
                    self.assertTrue(shown.endswith('…') and words.startswith(shown[:-1].rstrip()), where)
                    self.assertAlmostEqual(box.height(), zone_scope.GRAPH, delta=1, msg=where)  # and the graph at its least
                else:
                    self.assertEqual(shown, words, where)
                widget.grab()                                       # (and it paints)
        # English with letters 3 px further apart is the hosts' case and more: it is whole, in more than two lines.
        i18n.set_language('en')
        widget = self.widget(spacing=3.)
        data = widget.zone_data()
        self.assertFalse(zone_scope.cut(widget.rect(), widget.font(), data))
        self.assertGreater(zone_scope.layout(widget.rect(), widget.font(), data)[3].height(),
                           zone_scope.layout(widget.rect(), widget.font())[3].height() + 5)

    def test_a_sentence_that_is_cut_is_in_the_tip_and_the_zones_stay_under_the_pointer(self):
        i18n.set_language('en')
        widget = self.widget(spacing=14.)                            # far wider than any font: it cannot be whole
        data = widget.zone_data()
        self.assertTrue(zone_scope.cut(widget.rect(), widget.font(), data))
        box, strip, names, below = zone_scope.layout(widget.rect(), widget.font(), data)

        def move(at):
            place = QPointF(at)
            widget.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, place, widget.mapToGlobal(place), Qt.MouseButton.NoButton,
                                              Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        move(below.center())
        self.assertEqual(widget.toolTip(), zone_scope.sentence(data))
        self.assertIsNone(widget.hover)
        edges = zone_scope.edges(box)
        for zone in range(5):                                       # the lower graph, its strip and its names
            for y in (box.top() + 2, box.bottom() - 2, strip.center().y(), names.center().y()):
                move(QPointF((edges[zone] + edges[zone + 1]) / 2, y))
                self.assertEqual(widget.hover, zone)
                self.assertEqual(widget.toolTip(), zone_scope.zone_tip(data, zone))
        # Where it is whole the place under the names has no tip.
        whole = self.widget()
        i18n.set_language('zh-Hant')
        below = zone_scope.layout(whole.rect(), whole.font(), whole.zone_data())[3]
        place = QPointF(below.center())
        whole.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, place, whole.mapToGlobal(place), Qt.MouseButton.NoButton,
                                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(whole.toolTip(), '')


class FilterRow(App):
    """`narrow_rows.FitTexts`: lists and a field keep the room of their words while the row can hold them; letters too wide for
    that share the row, which ends where its bar ends."""

    def row(self, spacing, width=700):
        host = QWidget()                    # (as the window, which is as small as it says and not as its parts ask)
        self.addCleanup(host.deleteLater)
        host.resize(3000, 200)
        splitter = QSplitter(host)
        left, stage, side = QWidget(), QWidget(), QWidget()
        left.setMinimumWidth(175)
        side.setMinimumWidth(330)
        bar = QWidget()
        outer = QVBoxLayout(stage)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(bar)
        outer.addStretch(1)
        column = QVBoxLayout(bar)
        column.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        line.setContentsMargins(8, 0, 8, 0)
        line.setSpacing(4)
        lists = [QComboBox() for _ in range(3)]
        for words, combo in zip((('All Flags', 'Picked'), ('Edited and Unedited', 'Edited'), ('All Ratings', '★ 1 and up')), lists):
            combo.addItems(words)
            combo.setToolTip('what it is for' if combo is lists[1] else '')
        field = QLineEdit()
        field.setPlaceholderText('Filter Tags')
        widgets = (*lists, field)
        for widget in widgets:
            self.wide(widget, spacing)
            line.addWidget(widget, 1 if widget is field else 0)
        column.addLayout(line)
        for part in (left, stage, side):
            splitter.addWidget(part)
        fit = FitTexts(bar, widgets, room=lambda: FitTexts.widest(splitter, stage, bar))
        splitter.resize(width + 175 + 330 + 2 * splitter.handleWidth(), 200)
        host.show()
        self.pump()
        return SimpleNamespace(splitter=splitter, stage=stage, bar=bar, widgets=widgets, fit=fit, left=left, side=side)

    def right(self, row):
        return max(widget.geometry().right() for widget in row.widgets)

    def test_common_letters_keep_the_room_of_their_words(self):
        row = self.row(0., width=1500)          # (room for the words also where every letter is a box)
        for widget in row.widgets:
            self.assertFalse(row.fit.cut(widget))
            self.assertGreaterEqual(widget.width(), row.fit.needed(widget))
        self.assertLessEqual(self.right(row), row.bar.width())
        self.assertIsNone(FitTexts.widest(QSplitter(), row.stage, row.bar))      # (not in that splitter: nothing is known, nothing shared)

    def test_letters_too_wide_for_the_row_share_it_and_none_leaves_the_bar(self):
        row = self.row(9., width=363)                               # (the middle of the smallest window)
        self.assertGreater(sum(row.fit.needed(widget) for widget in row.widgets), row.bar.width())
        self.assertEqual((row.left.width(), row.side.width()), (175, 330))      # the row took nothing from its neighbours
        self.assertLessEqual(self.right(row), row.bar.width())
        self.assertGreaterEqual(min(widget.geometry().left() for widget in row.widgets), 0)
        self.assertTrue(all(row.fit.cut(widget) for widget in row.widgets))
        for before, after in zip(row.widgets, row.widgets[1:]):
            self.assertLess(before.geometry().right(), after.geometry().left())         # none over another
        # Each has a share that follows its words: the longest list is the widest.
        self.assertEqual(max(row.widgets[:3], key=lambda widget: widget.width()), row.widgets[1])
        # Another entry: the shares follow, the row still ends in the bar.
        row.widgets[1].setCurrentIndex(1)
        self.pump()
        self.assertLessEqual(self.right(row), row.bar.width())
        row.widgets[1].setCurrentIndex(0)
        self.pump()
        # The tip of one that is cut says its words first, then what it said before.
        for widget, words in ((row.widgets[1], 'Edited and Unedited\nwhat it is for'), (row.widgets[0], 'All Flags'),
                              (row.widgets[3], 'Filter Tags')):
            QToolTip.hideText()
            QApplication.sendEvent(widget, QHelpEvent(QEvent.Type.ToolTip, QPoint(3, 3), widget.mapToGlobal(QPoint(3, 3))))
            self.assertEqual(QToolTip.text(), words)
        QToolTip.hideText()
        # Room again: every word whole, and the tips are the widgets' own.
        row.splitter.resize(2600, 200)
        self.pump()
        for widget in row.widgets:
            self.assertFalse(row.fit.cut(widget))
            self.assertGreaterEqual(widget.width(), row.fit.needed(widget))
        # Narrow again: shared again (the room does not depend on how wide the row happens to be).
        row.splitter.resize(363 + 175 + 330 + 2 * row.splitter.handleWidth(), 200)
        self.pump()
        self.assertTrue(all(row.fit.cut(widget) for widget in row.widgets))
        self.assertLessEqual(self.right(row), row.bar.width())


if __name__ == '__main__':
    unittest.main()
