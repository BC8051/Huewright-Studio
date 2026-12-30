"""3.2 (1-4): the number beside a slider was cut: 「-4.00 EV」 of 創意光束 lacked a pixel or two on each side.

Every slider's value column has one width (owner, 2026-12-21: the tracks start and end at the same place). It was 58 px,
whatever the font: enough for Segoe UI on Windows, too narrow for the wider letters of other systems. It is as wide now as
the longest value there is needs in the font that is used, and never narrower than it was. No font is named here: the
hosts have different ones, some very wide."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionFrame, QVBoxLayout, QWidget  # noqa: E402

from tone_relay import i18n  # noqa: E402
from tone_relay.widgets import Knob, STYLE  # noqa: E402
from tone_relay.workspace import WORKSPACE_MODE_STYLE  # noqa: E402
from tone_relay.workspace_style import WORKSPACE_STYLE  # noqa: E402

MARGIN = 2          # QLineEdit keeps this free on each side of its text (qlineedit_p.h, horizontalMargin)


def missing(knob):
    """{text: how many pixels it is too wide} for the least, the greatest and the first value of a slider."""
    box, cut = knob.box, {}
    editor = box.lineEdit()
    option = QStyleOptionFrame()
    editor.initStyleOption(option)
    room = editor.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, editor).width() - 2 * MARGIN
    for value in {knob.slider.minimum(), knob.slider.maximum(), knob.default}:
        text = box.prefix() + box.textFromValue(value / knob.divisor) + box.suffix()
        wide = editor.fontMetrics().horizontalAdvance(text)
        if wide > room:
            cut[text] = wide - room
    return cut


class ValueColumn(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        was = self.app.font(), self.app.style().objectName(), self.app.styleSheet()
        self.app.setStyle('Fusion')
        self.app.setStyleSheet(STYLE + WORKSPACE_STYLE + WORKSPACE_MODE_STYLE)
        self.addCleanup(lambda: (self.app.setFont(was[0]), self.app.setStyle(was[1]), self.app.setStyleSheet(was[2])))
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)

    def test_every_slider_of_the_window_shows_its_longest_value(self):
        from tone_relay import desktop
        made, build = [], Knob.__init__
        self.enterContext(patch.object(Knob, '__init__', lambda knob, *a, **k: (build(knob, *a, **k), made.append(knob))[0]))
        for language, _ in i18n.LANGUAGES:
            with self.subTest(language), TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                made.clear()
                settings = QSettings(str(Path(folder) / 'p.ini'), QSettings.Format.IniFormat)
                settings.setValue('ui_language', language)
                window = desktop.MainWindow(settings=settings, data_dir=folder)
                window.resize(1030, 670)
                window.show()
                self.app.processEvents()
                self.assertGreater(len(made), 200)
                cut = {(knob.name, text): pixels for knob in made for text, pixels in missing(knob).items()}
                self.assertEqual(cut, {})
                self.assertEqual(len({knob.box.width() for knob in made}), 1)       # one column
                self.assertGreaterEqual(min(knob.slider.minimumSizeHint().width() for knob in made), 1)
                window.close()
                while not window.closed:
                    self.app.processEvents()
                window.deleteLater()

    def test_other_fonts(self):
        """Wider letters: a wider column, still one, and the longest values are whole. Narrow ones: as before."""
        plain = self.app.font()
        for stretch in (20, 62, 100, 125, 160):
            with self.subTest(stretch):
                font = QFont(plain)
                font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, stretch)
                self.app.setFont(font)
                panel = QWidget()
                layout = QVBoxLayout(panel)
                knobs = [Knob('照射強度', -400, 400, 0, 100, ' EV'), Knob('色溫', 2000, 15000, 5600, suffix=' K'),
                         Knob('對比', -100, 100, 0, suffix='%'), Knob('暖度偏移', -10000, 10000, 0, 100)]
                for knob in knobs:
                    layout.addWidget(knob)
                panel.resize(300, 200)
                panel.show()
                self.app.processEvents()
                self.assertEqual([missing(knob) for knob in knobs], [{}] * 4)
                widths = {knob.box.width() for knob in knobs}
                self.assertEqual(len(widths), 1)
                self.assertGreaterEqual(min(widths), 58)
                if stretch == 20:               # (narrow in every font: without fonts Qt draws boxes, 74 px at 62 %)
                    self.assertEqual(widths, {58})
                panel.close()
                panel.deleteLater()


if __name__ == '__main__':
    unittest.main()
