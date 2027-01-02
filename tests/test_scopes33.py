"""Studio 3.3, scopes (PLAN B).

1. The RGB histogram is filled as Lightroom's: a tint under each channel, grey where the three overlap, the mix
   where two do, the line on top — on the edit page (grade_widgets.ColorScopes) and the match page
   (widgets.Histogram).
2. The scope 明暗分區 (zone_scope): one lightness curve over five zones named as the tone sliders, whose limits are
   what those sliders act on; one sentence that describes; the zone under the pointer is marked on the photo; a tick
   a known face. It follows the picture as the canvas shows it.

All pictures are generated here.
"""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeySequence, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import i18n  # noqa: E402
from tone_relay.color import Color, apply_cube, build_cube, rgb_to_lab  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402
from tone_relay.grade_widgets import ColorScopes, ScopeData  # noqa: E402
from tone_relay.widgets import Histogram  # noqa: E402

FULL = (0., 0., 1., 1.)
BLACK, SHADOW, MIDDLE, WHITE = 0, 60, 118, 255          # 8-bit greys of the four strips of the test picture


def ramp(top=65535, width=512, height=64, channels=(1, 1, 1)):
    """A picture whose chosen channels run evenly from 0 to `top` from left to right; the others are 0."""
    row = np.linspace(0, top, width).round().astype(np.uint16)
    return np.ascontiguousarray(np.stack([np.tile(row * on, (height, 1)) for on in channels], axis=2).astype(np.uint16))


def two_tone(whole, width=512, height=64):
    """The channels chosen by `whole` run evenly over the whole range, the others over the dark half only."""
    full, half = ramp(width=width, height=height), ramp(top=32767, width=width, height=height)
    return np.ascontiguousarray(np.stack([(full if on else half)[..., 0] for on in whole], axis=2))


def flat(value, width=80, height=60):
    return np.full((height, width, 3), value * 257, np.uint16)


def strips(width=600, height=400):
    """Four upright strips: pure black, a shadow, a middle grey, pure white (8-bit)."""
    picture = np.empty((height, width, 3), np.uint8)
    for index, grey in enumerate((BLACK, SHADOW, MIDDLE, WHITE)):
        picture[:, index * width // 4:(index + 1) * width // 4] = grey
    return picture


def pixels_of(widget):
    """The widget as it paints itself: (height, width, 3) of 8-bit RGB."""
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(np.int32)


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)


# ---- 1: the filled histogram -------------------------------------------------------------------------------------------

class FilledHistogram(App):
    BACK = (0x11, 0x13, 0x15)

    def scopes(self, picture, mode='histogram'):
        widget = ColorScopes()
        self.addCleanup(widget.deleteLater)
        widget.resize(300, 160)
        widget.set_data(ScopeData.sample(picture))
        widget.set_mode(mode)
        return widget

    def at(self, widget, x, y):
        """The pixel at the fractions (x from the left, y from the bottom) of the edit page's graph."""
        left, top, right, bottom = 24, 8, widget.width() - 10, widget.height() - 10
        return pixels_of(widget)[round(bottom - y * (bottom - top)), round(left + x * (right - left))]

    def test_grey_where_the_three_channels_overlap_and_nothing_where_there_are_no_pixels(self):
        widget = self.scopes(ramp(top=32767))                   # all three channels alike, in the dark half only
        red, green, blue = self.at(widget, .3, .5)
        self.assertLess(max(red, green, blue) - min(red, green, blue), 8)           # grey
        self.assertGreater(red, self.BACK[0] + 60)                                  # and well above the background
        self.assertEqual(tuple(self.at(widget, .65, .4)), self.BACK)                # no pixels that light: not filled

    def test_the_mix_where_two_overlap_and_the_channel_alone(self):
        widget = self.scopes(two_tone((1, 1, 0)))           # red and green everywhere, blue in the dark half only
        red, green, blue = self.at(widget, .7, .4)          # the light half: red and green: yellow
        self.assertLess(abs(red - green), 8)
        self.assertGreater(red - blue, 30)
        red, green, blue = self.at(widget, .3, .4)          # the dark half: all three: grey
        self.assertLess(max(red, green, blue) - min(red, green, blue), 8)
        red, green, blue = self.at(widget, .3, .85)         # over red and green there: blue alone
        self.assertGreater(blue - red, 30)
        self.assertLess(abs(red - green), 8)
        red, green, blue = self.at(self.scopes(two_tone((1, 0, 0))), .7, .4)        # red alone
        self.assertGreater(red - green, 30)
        self.assertLess(abs(green - blue), 8)
        self.assertGreater(red, self.BACK[0] + 40)

    def test_the_line_is_on_top_of_the_fill(self):
        widget = self.scopes(ramp(top=65534))
        column = pixels_of(widget)[:, round(24 + .4 * (widget.width() - 34))]
        rows = np.flatnonzero(column.max(axis=1) > 170)                             # the light line (three lines on each other)
        self.assertTrue(len(rows) and len(rows) <= 4, rows)
        below = column[rows[-1] + 3]
        self.assertLess(below.max(), 140)                                           # the fill is darker than its line
        self.assertGreater(below.min(), self.BACK[0] + 60)
        self.assertEqual(tuple(column[rows[0] - 3]), self.BACK)                     # nothing over the line

    def test_the_match_page_histogram_is_filled_too(self):
        widget = Histogram()
        self.addCleanup(widget.deleteLater)
        widget.resize(300, 76)
        back = (0x14, 0x16, 0x17)
        widget.set_values(ramp(top=32767))
        picture = pixels_of(widget)
        red, green, blue = picture[60, 60]
        self.assertLess(max(red, green, blue) - min(red, green, blue), 8)
        self.assertGreater(red, back[0] + 60)
        self.assertEqual(tuple(picture[40, 200]), back)
        widget.set_values(two_tone((0, 1, 1)))                                      # green and blue: cyan
        red, green, blue = pixels_of(widget)[60, 220]
        self.assertLess(abs(green - blue), 8)
        self.assertGreater(green - red, 30)
        widget.set_values(None)
        self.assertEqual(tuple(pixels_of(widget)[60, 120]), back)

    def test_the_fill_adds_no_colour_of_its_own(self):
        """Three channels alike give the same grey under the curve wherever it is looked at."""
        picture = pixels_of(self.scopes(ramp()))
        patch_ = picture[100:140, 40:280]
        inside = patch_[(np.abs(patch_ - patch_[20, 0]).max(axis=2) < 8)]
        self.assertGreater(len(inside), patch_.shape[0] * patch_.shape[1] * .85)    # all but the grid lines


if __name__ == '__main__':
    unittest.main()
