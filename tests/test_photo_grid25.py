"""Studio 2.5 (2026-12-22): the photo grid's cells.

Owner report with a screenshot: portrait photos sat left of centre in their cells, captions were at two heights, and a
double-click on a RAW sometimes did nothing. Every stock icon-mode item was only as large as its own picture and
caption, so a cell without a thumbnail yet answered the pointer on its 15 px of text only, and a narrow picture left
most of its cell dead. `tone_relay.photo_grid` makes the item the whole cell.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

import numpy as np
from PIL import Image

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSettings, QSize, Qt  # noqa: E402
from PySide6.QtGui import QIcon, QMouseEvent, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import photo_grid  # noqa: E402

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
PRESS, RELEASE, DOUBLE = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                          QEvent.Type.MouseButtonDblClick)
SHAPES = ((240, 360), (360, 240), (240, 360), (300, 300), (360, 240), (240, 360), (360, 240), (240, 360))


class Geometry(unittest.TestCase):
    cell = QRect(176, 320, 176, 160)

    def test_the_picture_box_and_the_caption_share_the_cell_without_overlap(self):
        picture, caption = photo_grid.picture_box(self.cell), photo_grid.caption_box(self.cell)
        self.assertTrue(self.cell.contains(picture) and self.cell.contains(caption))
        self.assertEqual(picture.bottom() + 1, caption.top())
        self.assertEqual((picture.left(), picture.right()), (caption.left(), caption.right()))

    def test_a_picture_is_centred_whatever_its_shape(self):
        box = photo_grid.picture_box(self.cell)
        for size in (QSize(360, 240), QSize(240, 360), QSize(300, 300), QSize(900, 100), QSize(100, 900)):
            rect = photo_grid.fitted(box, size)
            self.assertTrue(box.contains(rect), size)
            self.assertLessEqual(abs((rect.left() - box.left()) - (box.right() - rect.right())), 1, size)
            self.assertLessEqual(abs((rect.top() - box.top()) - (box.bottom() - rect.bottom())), 1, size)
            self.assertTrue(rect.width() == box.width() or rect.height() == box.height(), size)

    def test_a_small_picture_is_not_enlarged(self):
        box = photo_grid.picture_box(self.cell)
        self.assertEqual(photo_grid.fitted(box, QSize(40, 30)).size(), QSize(40, 30))
        self.assertTrue(photo_grid.fitted(box, QSize()).isEmpty())


def mouse(widget, kind, spot):
    spot = QPointF(spot)
    held = Qt.MouseButton.NoButton if kind == RELEASE else LEFT
    QApplication.sendEvent(widget, QMouseEvent(kind, spot, QPointF(widget.mapToGlobal(spot.toPoint())), LEFT, held,
                                               NONE))


class Grid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def pump(self, ms=120):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.003)

    def wait(self, predicate, message='timeout', seconds=90):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        from tone_relay.desktop import MainWindow
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        self.w = w = MainWindow(settings=settings, data_dir=folder.name)
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.resize(1500, 950)
        w.show()
        self.addCleanup(self.close_window)
        photos = self.root / 'photos'
        photos.mkdir()
        rng = np.random.default_rng(5)
        for number, (height, width) in enumerate(SHAPES):
            picture = np.empty((height, width, 3), np.uint8)
            picture[:] = rng.integers(90, 250, 3)
            Image.fromarray(picture).save(photos / f'p{number:02d}.png')
        w.browse_folder(photos)
        self.wait(lambda: len(w.photos) == len(SHAPES) and w.gallery_open, 'folder')
        self.wait(lambda: all(not shot.entry.icon().isNull() for shot in w.photos), 'thumbnails')
        self.pump(150)

    def close_window(self):
        w = self.w
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'saves and thumbnails')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def cell(self, row):
        return self.w.gallery.visualRect(self.w.gallery.model().index(row, 0))

    def double_click(self, spot):
        view = self.w.gallery.viewport()
        mouse(view, PRESS, spot)
        self.pump(15)
        mouse(view, RELEASE, spot)
        self.pump(60)
        mouse(view, DOUBLE, spot)
        self.pump(10)
        mouse(view, RELEASE, spot)
        self.pump(250)

    def test_every_item_is_a_whole_grid_cell(self):
        w = self.w
        grid = w.gallery.gridSize()
        cells = [self.cell(row) for row in range(len(SHAPES))]
        for cell in cells:
            self.assertEqual(cell.size(), grid)
            self.assertEqual((cell.left() % grid.width(), cell.top() % grid.height()),
                             (cells[0].left() % grid.width(), cells[0].top() % grid.height()))
        self.assertTrue(w.gallery.uniformItemSizes())

    def test_pictures_are_centred_and_captions_are_level(self):
        w = self.w
        for row, (height, width) in enumerate(SHAPES):
            cell = self.cell(row)
            picture = w.gallery_cells.picture_rect(cell, w.photos[row].entry.icon())
            self.assertFalse(picture.isEmpty(), row)
            self.assertLessEqual(abs((picture.left() - cell.left()) - (cell.right() - picture.right())), 1, row)
            self.assertEqual(picture.height() > picture.width(), height > width, row)
            self.assertEqual(photo_grid.caption_box(cell).top() - cell.top(),
                             photo_grid.caption_box(self.cell(0)).top() - self.cell(0).top())

    def test_what_is_painted_is_centred(self):
        """The viewport as drawn: in a portrait photo's cell the picture's columns are symmetric about the centre."""
        w = self.w
        w.gallery.clearSelection()
        self.pump(60)
        shot = w.gallery.viewport().grab().toImage()
        ratio = shot.devicePixelRatio()
        for row in (1, 4, 0):
            cell = self.cell(row)
            y = photo_grid.picture_box(cell).center().y()
            corner = shot.pixelColor(int((cell.left() + 2) * ratio), int((cell.top() + 2) * ratio))
            painted = [x for x in range(cell.left(), cell.right() + 1)
                       if shot.pixelColor(int(x * ratio), int(y * ratio)) != corner]
            self.assertTrue(painted, row)
            self.assertLessEqual(abs((painted[0] - cell.left()) - (cell.right() - painted[-1])), 2, row)

    def test_the_whole_cell_answers_the_pointer(self):
        w = self.w
        for row in (1, 4):                                   # portrait: the picture is half the cell's width
            cell = self.cell(row)
            for spot in (cell.center(), QPoint(cell.right() - 14, cell.center().y()),
                         QPoint(cell.left() + 14, cell.top() + 14)):
                self.assertEqual(w.gallery.indexAt(spot).row(), row, (row, spot))

    def test_a_double_click_beside_a_portrait_picture_opens_it(self):
        w = self.w
        cell = self.cell(4)
        self.double_click(QPoint(cell.right() - 16, cell.center().y()))
        self.assertFalse(w.gallery_open)
        self.assertEqual(w.list.currentRow(), 4)

    def test_a_double_click_on_a_cell_whose_thumbnail_has_not_arrived_opens_it(self):
        """Reproduced 2026-12-22 with a folder of RAF: until its thumbnail arrived an item was its caption only."""
        w = self.w
        w.photos[6].entry.setIcon(QIcon())
        self.pump(60)
        cell = self.cell(6)
        self.assertEqual(cell.size(), w.gallery.gridSize())
        self.assertTrue(w.gallery_cells.picture_rect(cell, w.photos[6].entry.icon()).isEmpty())
        self.double_click(photo_grid.picture_box(cell).center())
        self.assertFalse(w.gallery_open)
        self.assertEqual(w.list.currentRow(), 6)
        self.assertIsNot(w.stage_stack.currentWidget(), w.gallery)

    def test_a_double_click_past_the_last_photo_does_not_open(self):
        w = self.w
        last = self.cell(len(SHAPES) - 1)
        self.double_click(QPoint(last.left() + 20, last.bottom() + w.gallery.gridSize().height()))
        self.assertTrue(w.gallery_open)

    def test_a_wide_thumbnail_is_scaled_into_its_box(self):
        w = self.w
        wide = QPixmap(900, 300)
        wide.fill(Qt.GlobalColor.red)
        cell = self.cell(0)
        rect = w.gallery_cells.picture_rect(cell, QIcon(wide))
        self.assertTrue(photo_grid.picture_box(cell).contains(rect))


if __name__ == '__main__':
    unittest.main()
