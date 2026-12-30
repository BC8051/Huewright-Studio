"""3.2 (1-1): the thumbnail of the selected photo in the strip was dyed blue.

`photo_grid.StripCells` leaves the painting to the system's style, which asks the icon for its picture of the state
"selected"; `widgets.thumbnail_icon` had given it one for the normal state only, and Qt makes the other itself, with the
colour of the selection laid over it: a grey of (128, 128, 128) came out as (103, 131, 148)."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QIcon, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QListView, QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem  # noqa: E402

from tone_relay.photo_grid import PhotoCells, StripCells  # noqa: E402
from tone_relay.widgets import STYLE, thumbnail_icon  # noqa: E402
from tone_relay.workspace import WORKSPACE_MODE_STYLE  # noqa: E402
from tone_relay.workspace_style import WORKSPACE_STYLE  # noqa: E402

COLOURS = (128, 128, 128), (200, 60, 40), (250, 250, 250), (12, 12, 12)


class SelectedThumbnails(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        style, sheet = self.app.style().objectName(), self.app.styleSheet()
        self.app.setStyle('Fusion')                             # (as desktop.main)
        self.app.setStyleSheet(STYLE + WORKSPACE_STYLE + WORKSPACE_MODE_STYLE)
        self.addCleanup(lambda: (self.app.setStyle(style), self.app.setStyleSheet(sheet)))

    def list(self, cells, icon=QSize(120, 80), cell=QSize(150, 118)):
        view = QListWidget()
        view.setObjectName('PhotoStrip')
        view.setViewMode(QListView.ViewMode.IconMode)
        view.setIconSize(icon)
        view.setGridSize(cell)
        view.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        view.setItemDelegate(cells(view))
        for colour in COLOURS:
            values = np.empty((80, 120, 3), np.uint16)
            values[:] = np.array(colour) * 257
            view.addItem(QListWidgetItem(thumbnail_icon(values), 'DSCF0001.RAF'))
        view.resize(4 * cell.width() + 30, cell.height() + 20)
        view.show()
        self.addCleanup(view.deleteLater)
        self.app.processEvents()
        return view

    def seen(self, view):
        """(the colour in the middle of each picture, the colour of the cell beside it)"""
        self.app.processEvents()
        image = view.viewport().grab().toImage()
        ratio = image.devicePixelRatio()
        pictures, cells = [], []
        for row in range(view.count()):
            index = view.model().index(row, 0)
            option = QStyleOptionViewItem()
            view.initViewItemOption(option)
            option.rect = view.visualRect(index)
            delegate = view.itemDelegate()
            picture = (delegate.picture_rect(option, index) if isinstance(delegate, StripCells)
                       else delegate.picture_rect(option.rect, view.item(row).icon()))
            for x, into in ((picture.center().x(), pictures), (picture.left() - 4, cells)):
                into.append(image.pixelColor(int(x * ratio), int(picture.center().y() * ratio)).getRgb()[:3])
        return pictures, cells

    def test_the_strip_shows_the_colours_of_the_photo_selected_or_not(self):
        view = self.list(StripCells)
        plain, around = self.seen(view)
        self.assertEqual(plain, list(COLOURS))
        view.selectAll()
        selected, marked = self.seen(view)
        self.assertEqual(selected, list(COLOURS))
        self.assertNotEqual(around, marked)                     # (it still shows which one is selected)
        for before, after in zip(around, marked):
            self.assertGreater(max(abs(a - b) for a, b in zip(before, after)), 12, (before, after))

    def test_every_state_a_window_can_be_in(self):
        """In front, in the background, and disabled (a window that is closing: grey, as the system draws it, for the
        selected photo as for the others)."""
        view = self.list(StripCells)
        icon, option = view.item(0).icon(), QStyleOptionViewItem()
        view.initViewItemOption(option)
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
            for state in (QIcon.State.Off, QIcon.State.On):
                image = icon.pixmap(QSize(60, 40), 1., mode, state).toImage()
                self.assertEqual(image.pixelColor(30, 20).getRgb()[:3], COLOURS[0], (mode, state))
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
            view.selectAll()
            palette = view.palette()
            palette.setCurrentColorGroup(group)
            view.setPalette(palette)
            self.assertEqual(self.seen(view)[0], list(COLOURS), group)
        view.setEnabled(False)
        disabled = self.seen(view)[0]
        view.clearSelection()
        self.assertEqual(disabled, self.seen(view)[0])
        self.assertEqual({max(colour) - min(colour) for colour in disabled if colour[0] == colour[1]} | {0}, {0})

    def test_the_grid_is_as_it_was(self):
        view = self.list(PhotoCells)
        plain, _ = self.seen(view)
        view.selectAll()
        self.assertEqual((plain, self.seen(view)[0]), (list(COLOURS), list(COLOURS)))

    def test_the_picture_is_kept_once(self):
        """2500 photos: the two states share their pixels."""
        values = np.full((112, 168, 3), 30000, np.uint16)
        icon = thumbnail_icon(values)
        size = icon.availableSizes(QIcon.Mode.Normal)[0]
        self.assertEqual(icon.availableSizes(QIcon.Mode.Selected), [size])
        normal, selected = (icon.pixmap(size, 1., mode).cacheKey() for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected))
        self.assertEqual(normal, selected)


if __name__ == '__main__':
    unittest.main()
