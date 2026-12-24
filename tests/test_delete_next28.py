"""Studio 2.8: a photo that leaves the list hands over to its neighbour (owner 2026-12-24 19:28: after Delete the editor
went back to the first photo; it should be the one after or before). The rule is the list's own (`_display_photos`), so
it also holds for removing photos from the list and for a photo that a filter takes away."""
import unittest

from PySide6.QtCore import QItemSelectionModel

import test_shortcuts25 as keys


class Neighbour(unittest.TestCase):
    COUNT = 7
    # The window with three photos of the shortcut tests (their helpers, not their tests).
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        keys.Window.setUp(self)
        self.w.settings.setValue('delete/confirm', False)
        self.w.add_files([str(keys.photo(self.folder / f'photo{n}.jpg', level=40 + 20 * n)) for n in range(3, self.COUNT)])
        self.wait(lambda: len(self.w.photos) == self.COUNT, 'all photos listed')
        self.settled()

    def names(self):
        return [shot.path.stem[-1] for shot in self.w.photos]

    def shown(self):
        """The photo on screen, which must be the one marked in the list, alone."""
        w = self.w
        self.assertIs(w.photos[w.list.currentRow()], w.current)
        self.assertEqual(w._selected_photos(), [w.current])
        return w.current.path.stem[-1]

    def choose(self, *rows):
        """Select these rows as Ctrl-clicks do; the last one is the photo on screen."""
        w = self.w
        w.list.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.ClearAndSelect)
        for row in rows[1:]:
            w.list.setCurrentRow(row, QItemSelectionModel.SelectionFlag.Select)
        self.wait(lambda: w.current is w.photos[rows[-1]], 'photo shown')
        self.settled()

    def test_the_next_photo_follows_and_the_one_before_at_the_end(self):
        self.show(3)
        self.key('delete')
        self.assertEqual((self.shown(), self.names()), ('4', list('012456')))
        self.settled()                                  # and it is really loaded and developed
        self.key('delete')
        self.assertEqual(self.shown(), '5')
        self.show(len(self.w.photos) - 1)
        self.key('delete')
        self.assertEqual((self.shown(), self.names()), ('5', list('0125')))
        self.show(0)
        self.key('delete')
        self.assertEqual(self.shown(), '1')

    def test_several_photos_at_once(self):
        self.choose(1, 2, 4)
        self.key('delete')
        self.assertEqual((self.shown(), self.names()), ('5', list('0356')))
        self.choose(2, 3)
        self.key('delete')
        self.assertEqual((self.shown(), self.names()), ('3', list('03')))

    def test_down_to_the_last_photo_and_none(self):
        self.choose(*range(self.COUNT - 1))
        self.key('delete')
        self.assertEqual(self.shown(), '6')
        self.key('delete')
        self.assertEqual((self.w.photos, self.w.current), ([], None))

    def test_in_the_grid(self):
        self.show(4)
        self.w._set_gallery(True)
        self.key('delete')
        self.assertEqual(self.shown(), '5')
        self.w._set_gallery(False)
        self.settled()
        self.assertEqual(self.shown(), '5')

    def test_removed_from_the_list_or_taken_away_by_a_filter(self):
        w = self.w
        self.show(2)
        w._remove_selected()
        self.assertEqual(self.shown(), '3')
        for row in range(len(w.photos)):
            self.show(row)
            self.key('pick')
        w.flag_filter.setCurrentIndex(w.flag_filter.findData(1))
        self.assertEqual(len(w.photos), self.COUNT - 1)
        self.show(3)
        gone = w.current
        self.key('reject')                              # no longer picked: the filter takes it away
        self.assertNotIn(gone, w.photos)
        self.assertEqual(self.shown(), '5')

    def test_the_strip_shows_the_photo_that_follows(self):
        w = self.w
        w.add_files([str(keys.photo(self.folder / f'more{n:02}.jpg', level=90)) for n in range(40)])
        self.wait(lambda: len(w.photos) == self.COUNT + 40, 'all photos listed')
        self.show(30)
        after = w.photos[31]
        self.key('delete')
        self.assertIs(w.current, after)
        for _ in range(20):
            self.app.processEvents()
        self.assertTrue(w.list.viewport().rect().intersects(w.list.visualItemRect(w.list.currentItem())))


if __name__ == '__main__':
    unittest.main()
