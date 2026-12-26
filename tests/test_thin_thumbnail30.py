"""3.0 audit (2026-12-26): a very flat or very narrow photo has a thumbnail.

A 5000 x 3 photo's thumbnail was 168 x 1; the strip scaled that to 102 x 0, drew nothing and Qt complained
(`QPainter::begin: Paint device returned engine == 0`). Its icon now keeps a strip that survives the smallest
icon size of the window (the strip under the photo: 102 x 62)."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QSize, qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay.widgets import photo_pixmap, thumbnail_icon  # noqa: E402

STRIP, GRID = QSize(102, 62), QSize(154, 118)


class Thumbnails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.said = []
        before = qInstallMessageHandler(lambda mode, context, text: self.said.append(text))
        self.addCleanup(qInstallMessageHandler, before)

    def frame(self, width, height):
        return np.random.default_rng(1).integers(0, 65535, (height, width, 3), dtype=np.uint16)

    def test_flat_and_narrow_photos_keep_a_strip(self):
        for width, height in ((5000, 3), (3, 5000), (1800, 40), (40, 1800), (168, 1), (1, 168), (4000, 1)):
            for side in (168, None):
                with self.subTest(size=(width, height), side=side):
                    icon = thumbnail_icon(self.frame(width, height), side)
                    for box in (STRIP, GRID):
                        shown = icon.pixmap(box)
                        self.assertGreaterEqual(min(shown.width(), shown.height()), 1)
                        self.assertFalse(shown.isNull())
        self.assertEqual(self.said, [])

    def test_other_photos_are_as_they_were(self):
        for width, height, size in ((800, 600, (168, 126)), (600, 800, (126, 168)), (8, 8, (8, 8)), (1680, 56, (168, 6)),
                                    (100, 3, (100, 3))):
            with self.subTest(size=(width, height)):
                made = thumbnail_icon(self.frame(width, height), 168).availableSizes()[0]
                self.assertEqual((made.width(), made.height()), size)

    def test_a_reduced_picture_is_never_empty(self):
        made = photo_pixmap(self.frame(5000, 3), 168)
        self.assertEqual((made.width(), made.height()), (168, 1))


if __name__ == '__main__':
    unittest.main()
