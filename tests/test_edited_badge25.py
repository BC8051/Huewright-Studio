"""Studio 2.5 (2026-12-24): the "edited" badge and the thumbnail of an edited photo.

Owner: "如果我編輯過的照片，不管在格狀檢視還是單張檢視，都希望有一個小符號告訴我這是已經編輯過的照片…編輯好的照片
可以即時呈現一個縮圖…不然每次把程式關閉再打開，要去看哪些照片編輯過，有點麻煩。"

An edited photo (settings that differ from the plain ones, by the rule of copy settings' "modified") carries a
badge in the grid and in the film strip. Its thumbnail is the settled preview, at once, and is kept on disk
with a digest of the settings it shows, so the next session shows the photo as edited without opening it.
"""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QRect, QSettings, QSize, Qt  # noqa: E402
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem  # noqa: E402

from tone_relay import photo_grid  # noqa: E402
from tone_relay.edit_state import EditSettings, file_signature, look_digest  # noqa: E402
from tone_relay.thumbnail_cache import ThumbnailCache  # noqa: E402


def colourful(width=600, height=400, turn=0):
    y, x = np.mgrid[0:height, 0:width]
    return np.stack([x / width * 200 + 30, y / height * 180 + 40, (x + y + 60 * turn) % 160 + 60], -1).astype(np.uint8)


def colour(icon):
    """How colourful an item's picture is: the mean spread of its channels (0 for a grey picture)."""
    image = icon.pixmap(168, 168).toImage().convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    pixels = rows[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)
    return float((pixels.max(2) - pixels.min(2)).mean())


class Kept(unittest.TestCase):
    def test_the_picture_of_an_edited_photo_is_returned_only_for_its_settings(self):
        with TemporaryDirectory() as folder:
            cache, path, signature = ThumbnailCache(Path(folder) / 't'), Path(folder) / 'a.jpg', (10, 20)
            plain = np.full((40, 60, 3), 40000, np.uint16)
            edited = np.full((40, 60, 3), 9000, np.uint16)
            cache.put(path, signature, 168, plain)
            self.assertIsNone(cache.get_look(path, signature, 168, 'a' * 40))
            cache.put_look(path, signature, 168, edited, 'a' * 40)
            got = cache.get_look(path, signature, 168, 'a' * 40)
            self.assertEqual(got.shape, (40, 60, 3))
            self.assertLess(abs(int(got.mean()) - 9000), 600)
            self.assertIsNone(cache.get_look(path, signature, 168, 'b' * 40))        # other settings: no picture
            self.assertIsNone(cache.get_look(path, (10, 21), 168, 'a' * 40))         # another file
            self.assertIsNone(cache.get_look(path, signature, 168, ''))
            self.assertLess(abs(int(cache.get(path, signature, 168).mean()) - 40000), 600)   # the plain one stays
            cache.put_look(path, signature, 168, plain, 'b' * 40)                    # one picture per photo
            self.assertIsNone(cache.get_look(path, signature, 168, 'a' * 40))
            self.assertIsNotNone(cache.get_look(path, signature, 168, 'b' * 40))
            self.assertEqual(len(list((Path(folder) / 't').glob('*/*.jpg'))), 2)
            cache.put_look(path, signature, 168, plain, '')                          # nothing kept without a digest
            self.assertEqual(len(list((Path(folder) / 't').glob('*/*.jpg'))), 2)

    def test_the_digest_names_the_settings(self):
        plain = EditSettings()
        self.assertEqual(look_digest(plain), look_digest(EditSettings()))
        self.assertNotEqual(look_digest(plain), look_digest(replace(plain, grade=replace(plain.grade, exposure=.5))))
        self.assertNotEqual(look_digest(plain), look_digest(replace(plain, crop=(.1, .1, .9, .9))))
        self.assertRegex(look_digest(plain), r'^[0-9a-f]{40}$')
        # The same name before and after the catalog: whole numbers, values past a limit.
        from tone_relay.edit_state import decode_state, encode_state
        for state in (replace(plain, grade=replace(plain.grade, exposure=1, saturation=-100.)),
                      replace(plain, tone=40, crop=(.1, .2, .9, .8))):
            self.assertEqual(look_digest(state), look_digest(decode_state(encode_state(state))))


class Painted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_badge_is_inside_the_lower_right_corner_of_the_picture(self):
        picture = QRect(20, 10, 150, 100)
        badge = photo_grid.badge_rect(picture)
        self.assertTrue(picture.contains(badge))
        self.assertEqual((picture.right() - badge.right(), picture.bottom() - badge.bottom()), (2, 2))
        self.assertEqual(badge.size(), QSize(photo_grid.BADGE, photo_grid.BADGE))

    def test_both_views_paint_it_on_an_edited_photo_only(self):
        from PySide6.QtWidgets import QListView, QListWidget, QListWidgetItem
        strip = QListWidget()
        strip.setViewMode(QListView.ViewMode.IconMode)
        strip.setGridSize(QSize(118, 90))
        strip.setIconSize(QSize(102, 62))
        strip.setItemDelegate(photo_grid.StripCells(strip))
        grid = QListView()
        grid.setViewMode(QListView.ViewMode.IconMode)
        grid.setGridSize(QSize(176, 160))
        grid.setIconSize(QSize(154, 118))
        grid.setModel(strip.model())
        cells = photo_grid.install(grid)
        tile = QPixmap(150, 100)
        tile.fill(Qt.GlobalColor.darkGreen)
        item = QListWidgetItem(QIcon(tile), 'a.jpg')
        strip.addItem(item)
        strip.resize(400, 110)
        grid.resize(400, 300)
        for view, delegate in ((strip, strip.itemDelegate()), (grid, cells)):
            index = view.model().index(0, 0)
            option = QStyleOptionViewItem()
            option.initFrom(view)
            option.rect = QRect(0, 0, view.gridSize().width(), view.gridSize().height())
            option.decorationSize = view.iconSize()
            option.decorationPosition = QStyleOptionViewItem.Position.Top
            option.widget = view
            frames = []
            for edited in (None, True, None):
                item.setData(photo_grid.EDITED_ROLE, edited)
                frame = QImage(option.rect.size(), QImage.Format.Format_ARGB32)
                frame.fill(Qt.GlobalColor.black)
                painter = QPainter(frame)
                delegate.paint(painter, option, index)
                painter.end()
                frames.append(frame)
            self.assertEqual(frames[0], frames[2])
            self.assertNotEqual(frames[0], frames[1], type(delegate).__name__)
            picture = (delegate.picture_rect(option, index) if view is strip
                       else delegate.picture_rect(option.rect, item.icon()))
            self.assertFalse(picture.isEmpty())
            badge = photo_grid.badge_rect(picture)
            # Everything that differs is the badge.
            for y in range(frames[0].height()):
                for x in range(frames[0].width()):
                    if frames[0].pixel(x, y) != frames[1].pixel(x, y):
                        self.assertTrue(badge.adjusted(-1, -1, 1, 1).contains(x, y), (x, y, badge))
            self.assertNotEqual(frames[0].pixel(badge.center()), frames[1].pixel(badge.center()))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self, w):
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def idle(self, w):
        self.wait(lambda: not w.jobs and not w.thumbnail_running and not w.thumbnail_timer.isActive()
                  and not w.loading, 'thumbnails and jobs')

    def window(self):
        import tone_relay.desktop as desktop
        w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                               data_dir=str(self.folder))
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()
        self.addCleanup(self.close_window, w)
        w.add_files(self.names)
        self.wait(lambda: len(w.photos) == len(self.names), 'photos listed')
        return w

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.names = []
        for index in range(3):
            Image.fromarray(colourful(turn=index)).save(self.folder / f'p{index}.jpg', quality=92)
            self.names.append(str(self.folder / f'p{index}.jpg'))

    def close_window(self, w):
        if not w.isVisible() and w.closed:
            return
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def show(self, w, row):
        w.list.setCurrentRow(row)
        self.wait(lambda: w.current is w.photos[row], 'photo chosen')
        self.settled(w)
        self.idle(w)

    def grey(self, w):
        """Take all colour out of the photo on screen (one edit)."""
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, saturation=-1.)))
        w._queue_preview(1)
        self.settled(w)
        self.idle(w)

    def badge(self, shot):
        return shot.entry.data(photo_grid.EDITED_ROLE)

    def test_an_edit_puts_the_badge_on_and_the_thumbnail_follows_at_once(self):
        w = self.window()
        self.show(w, 0)
        shot = w.current
        self.assertFalse(shot.edited)
        self.assertIsNone(self.badge(shot))
        self.assertGreater(colour(shot.entry.icon()), 40)
        self.grey(w)
        self.assertTrue(shot.edited)
        self.assertIs(self.badge(shot), True)
        self.assertLess(colour(shot.entry.icon()), 6)               # the thumbnail is the photo as edited
        self.assertEqual(shot.thumb_stamp, shot.edit_stamp)
        self.assertEqual([self.badge(other) for other in w.photos[1:]], [None, None])
        kept = w.thumb_cache.get_look(shot.path, shot.signature, 168, look_digest(EditSettings.from_edit(shot)))
        self.assertIsNotNone(kept)                                  # and it is on disk for the next session
        w.undo_action.trigger()
        self.settled(w)
        self.idle(w)
        self.assertFalse(shot.edited)
        self.assertIsNone(self.badge(shot))
        self.assertGreater(colour(shot.entry.icon()), 40)
        w.redo_action.trigger()
        self.settled(w)
        self.idle(w)
        self.assertIs(self.badge(shot), True)
        self.assertLess(colour(shot.entry.icon()), 6)

    def test_the_next_session_shows_the_badge_and_the_edited_thumbnail_without_opening_the_photo(self):
        w = self.window()
        self.show(w, 1)
        self.grey(w)
        self.show(w, 0)
        self.assertLess(colour(w.photos[1].entry.icon()), 6)        # it stays as edited when another photo is shown
        self.close_window(w)
        again = self.window()
        self.show(again, 0)
        self.idle(again)
        shot = again.photos[1]
        self.wait(lambda: not shot.entry.icon().isNull(), 'thumbnail of the edited photo')
        self.assertTrue(shot.edited)
        self.assertIs(self.badge(shot), True)
        self.assertLess(colour(shot.entry.icon()), 6)
        self.assertEqual([self.badge(again.photos[0]), self.badge(again.photos[2])], [None, None])
        self.assertGreater(colour(again.photos[2].entry.icon()), 40)
        # Reading the neighbour ahead (it is next to the photo on screen) leaves that thumbnail alone.
        self.wait(lambda: shot.photo is not None or shot in again.load_failed, 'the neighbour is read ahead')
        self.idle(again)
        self.assertLess(colour(shot.entry.icon()), 6)

    def test_settings_changed_without_a_preview_show_the_badge_and_never_a_picture_of_other_settings(self):
        from tone_relay.desktop import PhotoChange
        w = self.window()
        # 2.8 draws such a photo's thumbnail in the background a moment later (tests/test_background_thumbs28.py);
        # this test is about the time before that, and about a photo that is not drawn that way.
        w.background_looks = False
        self.show(w, 1)
        self.grey(w)
        self.show(w, 0)
        other = w.photos[1]
        # As pasting settings onto a photo that is not on screen: other settings than the kept picture shows.
        self.assertIsNotNone(PhotoChange.apply(other, grade=replace(other.grade, saturation=-1., exposure=.2)))
        w._mark_saved([other])
        self.wait(lambda: other.thumb_stamp == other.edit_stamp, 'thumbnail made again')
        self.idle(w)
        self.assertIs(self.badge(other), True)
        self.assertGreater(colour(other.entry.icon()), 40)          # the plain picture, not the stale grey one
        requests = []
        start = w._start_thumbnails
        w._start_thumbnails = lambda shots: (requests.append(len(shots)), start(shots))[1]
        w._queue_thumbnails()
        end = monotonic() + .6
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)
        self.assertEqual(requests, [])                              # and it is not asked for again and again
        self.show(w, 1)                                             # opening it makes the real one
        self.assertLess(colour(other.entry.icon()), 6)

    def test_a_crop_changes_the_thumbnail_without_a_new_preview(self):
        w = self.window()
        self.show(w, 0)
        shot = w.current
        before = shot.entry.icon().pixmap(168, 168).size()
        self.assertAlmostEqual(before.width() / before.height(), 1.5, delta=.05)
        w.key_actions['crop'].trigger()
        w.canvas.edit_crop((.25, 0., .75, 1.))
        w._finish_crop(True)
        self.wait(lambda: shot.thumb_stamp == shot.edit_stamp, 'thumbnail of the crop')
        after = shot.entry.icon().pixmap(168, 168).size()
        self.assertAlmostEqual(after.width() / after.height(), .75, delta=.05)
        self.assertIs(self.badge(shot), True)

    def test_a_preset_being_tried_is_not_the_photo(self):
        w = self.window()
        self.show(w, 0)
        shot = w.current
        self.assertTrue(w._own_look(shot))
        hover = w._hover_film
        w._hover_film = lambda _shot: object()
        self.assertFalse(w._own_look(shot))
        w._hover_film = hover
        w._own_look = lambda _shot: False
        stamp = shot.thumb_stamp
        before = colour(shot.entry.icon())
        self.assertTrue(w._change_photo('test', grade=replace(shot.grade, saturation=-1.)))
        w._queue_preview(1)
        self.settled(w)
        self.idle(w)
        self.assertTrue(shot.edited)
        self.assertEqual(shot.thumb_stamp, stamp)                   # no thumbnail from a frame that shows a trial
        self.assertAlmostEqual(colour(shot.entry.icon()), before, delta=1)


if __name__ == '__main__':
    unittest.main()
