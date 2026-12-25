"""Studio 2.8 (2026-12-24): a filter for edited / not edited photos.

The filter bar had flag, rating and tag; the 2.5 "edited" badge had no filter (ledger edited_badge_25: "No
filter for 'edited' was added"). The new combo lists every photo, the edited ones or the unedited ones, by the
badge's rule (Edit.edited).

The list follows edits as they happen, with one exception that is the point of these tests: a photo does not
leave the list because of an edit while it is the photo on screen or selected. It stays, with its badge, and
leaves when the list is next put together and it is no longer the one being worked on (the next photo whose
edit state changes, a filter or folder change, or the same filter entry chosen again). Nothing moves during a
slider drag.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import i18n, photo_grid  # noqa: E402


def colourful(width=300, height=200, turn=0):
    y, x = np.mgrid[0:height, 0:width]
    return np.stack([x / width * 200 + 30, y / height * 180 + 40, (x + y + 60 * turn) % 160 + 60], -1).astype(np.uint8)


class Words(unittest.TestCase):
    def test_the_new_words_are_in_both_other_languages(self):
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        import tone_relay.desktop as desktop
        source = Path(desktop.__file__).read_text(encoding='utf-8')
        for text in ('已編輯與未編輯', '已編輯', '未編輯', '編輯狀態篩選'):
            self.assertIn(f"'{text}'", source)
            for language in ('en', 'zh-Hans'):
                self.assertTrue(catalog[language].get(text), (language, text))
        self.assertEqual(catalog['en']['未編輯'], 'Unedited')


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

    def spin(self, seconds=.25):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        names = []
        for index in range(5):
            Image.fromarray(colourful(turn=index)).save(self.folder / f'p{index}.jpg', quality=90)
            names.append(str(self.folder / f'p{index}.jpg'))
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w.background_looks = False              # (thumbnails are not this module's subject)
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()
        self.addCleanup(self.close_window)
        w.add_files(names)
        self.wait(lambda: len(w.photos) == 5, 'photos listed')
        self.all = list(w.photos)
        self.show(0)

    def close_window(self):
        w = self.w
        if not w.isVisible() and w.closed:
            return
        w._finish_drag_edit()
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def show(self, row):
        w = self.w
        w.list.setCurrentRow(row)
        self.wait(lambda: w.current is w.photos[row], 'photo chosen')
        self.settled()

    def edit(self, **values):
        """One edit of the photo on screen (a click on a control, not a drag)."""
        w = self.w
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, **(values or {'saturation': -1.}))))
        w._queue_preview(1)
        self.spin(.05)

    def choose(self, wanted):
        w = self.w
        w.edit_filter.setCurrentIndex(w.edit_filter.findData(wanted))
        self.spin(.05)

    def names(self):
        return [shot.path.name for shot in self.w.photos]

    def test_it_lists_the_edited_or_the_unedited_photos(self):
        w = self.w
        self.assertEqual([w.edit_filter.itemData(index) for index in range(w.edit_filter.count())], [None, True, False])
        self.assertIsNone(w.edit_filter.currentData())              # every photo, as before
        self.show(1)
        self.edit()
        self.show(3)
        self.edit(exposure=.4)
        self.assertEqual([shot.edited for shot in self.all], [False, True, False, True, False])
        self.show(0)
        self.choose(True)
        self.assertEqual(self.names(), ['p1.jpg', 'p3.jpg'])
        self.assertIs(w.current, self.all[1])                       # the photo on screen was not among them
        self.assertEqual([w.list.item(row).text() for row in range(w.list.count())], ['p1.jpg', 'p3.jpg'])
        self.choose(False)
        self.assertEqual(self.names(), ['p0.jpg', 'p2.jpg', 'p4.jpg'])
        self.choose(None)
        self.assertEqual(len(w.photos), 5)
        # With the other filters: both must hold.
        self.all[2].catalog_mark = replace(self.all[2].catalog_mark, flag=1)
        self.all[3].catalog_mark = replace(self.all[3].catalog_mark, flag=1)
        w.flag_filter.setCurrentIndex(w.flag_filter.findData(1))
        self.choose(False)
        self.assertEqual(self.names(), ['p2.jpg'])
        self.choose(True)
        self.assertEqual(self.names(), ['p3.jpg'])
        w.flag_filter.setCurrentIndex(0)
        self.spin(.05)
        self.assertEqual(self.names(), ['p1.jpg', 'p3.jpg'])

    def test_the_photo_being_edited_stays_and_leaves_when_the_next_one_is_edited(self):
        w = self.w
        self.choose(False)
        self.assertEqual(len(w.photos), 5)
        first = w.current
        self.edit()
        self.spin()
        self.assertTrue(first.edited)
        self.assertIs(first.entry.data(photo_grid.EDITED_ROLE), True)
        self.assertIs(w.current, first)                             # it did not vanish from under the edit
        self.assertEqual(len(w.photos), 5)
        self.edit(exposure=.3)                                      # nor at a second edit
        self.spin()
        self.assertEqual(len(w.photos), 5)
        self.show(1)                                                # moving on: it can still be gone back to
        self.spin()
        self.assertEqual(self.names()[0], 'p0.jpg')
        second = w.current
        self.edit()                                                 # the next photo is edited: the first one leaves
        self.spin()
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])
        self.assertIs(w.current, second)
        self.assertEqual(w.list.currentRow(), 0)
        self.settled()
        w.undo_action.trigger()                                     # not edited after all: it simply fits again
        self.spin()
        self.assertFalse(second.edited)
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])

    def test_choosing_the_entry_again_tidies_the_list(self):
        w = self.w
        self.choose(False)
        first = w.current
        self.edit()
        self.spin()
        self.assertIn(first, w.photos)
        w.edit_filter.activated.emit(w.edit_filter.currentIndex())  # the user picks "unedited" once more
        self.spin()
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])
        self.assertIs(w.current, self.all[1])
        calls = []
        display = w._display_photos
        w._display_photos = lambda *args, **kwargs: (calls.append(1), display(*args, **kwargs))[1]
        w.edit_filter.activated.emit(w.edit_filter.currentIndex())  # nothing to tidy: the list is left alone
        self.assertEqual(calls, [])

    def test_a_reset_photo_stays_among_the_edited_ones_until_the_list_is_put_together_again(self):
        w = self.w
        self.edit()
        self.show(1)
        self.edit()
        self.choose(True)
        self.assertEqual(self.names(), ['p0.jpg', 'p1.jpg'])
        self.assertIs(w.current, self.all[1])
        w._reset_selected_photos()                                  # the photo on screen is reset
        self.spin()
        self.assertFalse(self.all[1].edited)
        self.assertEqual(self.names(), ['p0.jpg', 'p1.jpg'])
        self.show(0)
        w.rating_filter.setCurrentIndex(0)
        w.flag_filter.setCurrentIndex(w.flag_filter.findData(0))    # another filter is changed
        self.spin()
        self.assertEqual(self.names(), ['p0.jpg'])

    def test_a_paste_onto_a_selection_keeps_the_selection(self):
        w = self.w
        self.edit()
        w._copy_photo_settings()
        self.choose(False)                                          # (the photo on screen is edited: it goes)
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])
        self.settled()
        for row in (1, 2):
            w.list.item(row).setSelected(True)
        chosen = w._selected_photos()
        self.assertEqual(len(chosen), 3)
        w._paste_photo_settings()
        self.spin()
        self.assertTrue(all(shot.edited for shot in chosen))
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])    # still there to be looked at
        self.assertEqual(w._selected_photos(), chosen)
        # Another photo is edited: the pasted ones that are no longer selected leave, the selection stays.
        w.list.clearSelection()
        w.list.setCurrentRow(3)
        self.wait(lambda: w.current is self.all[4], 'last photo')
        self.settled()
        w.list.item(0).setSelected(True)
        self.edit()
        self.spin()
        self.assertEqual(self.names(), ['p1.jpg', 'p4.jpg'])
        self.assertEqual([shot.path.name for shot in w._selected_photos()], ['p1.jpg', 'p4.jpg'])
        self.assertIs(w.current, self.all[4])

    def test_rating_the_photo_being_edited_does_not_take_it_out_of_the_list(self):
        # With a rating, tag or flag filter beside the edit filter a new rating puts the list together again:
        # the photo that stays although it has just been edited must not leave because it is rated.
        w = self.w
        w.list.selectAll()
        w._set_photo_mark(rating=3)
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is self.all[0] and len(w._selected_photos()) == 1, 'first photo alone')
        self.settled()
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(3))
        self.choose(False)
        self.assertEqual(len(w.photos), 5)
        first = w.current
        self.edit()
        self.spin()
        self.assertIn(first, w.photos)
        w._set_photo_mark(rating=5)                                 # edited, then rated: still on screen and listed
        self.spin()
        self.assertEqual(self.names(), ['p0.jpg', 'p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])
        self.assertIs(w.current, first)
        self.assertEqual(w._selected_photos(), [first])
        w._set_photo_mark(rating=1)                                 # below the rating filter: that filter decides
        self.spin()
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])

    def test_nothing_moves_during_a_slider_drag(self):
        w = self.w
        self.choose(False)
        self.edit()                                                 # p0: edited, kept while on screen
        self.show(1)
        calls = []
        display = w._display_photos
        w._display_photos = lambda *args, **kwargs: (calls.append(1), display(*args, **kwargs))[1]
        gesture = object()
        self.assertTrue(w._change_photo('drag', gesture=gesture, grade=replace(w.current.grade, exposure=.2)))
        self.assertIsNotNone(w.drag_edit)
        self.spin(.3)
        self.assertEqual(calls, [])                                 # the film strip is not rebuilt under the drag
        other = self.all[3]                                         # another photo's state changes meanwhile
        other.settings_ready = True                                 # (as when the read-ahead finds its sidecar)
        other.grade = replace(other.grade, saturation=-1.)
        w._mark_edited(other)
        self.assertTrue(other.edited)
        self.spin(.5)
        self.assertEqual(calls, [])
        self.assertEqual(len(w.photos), 5)
        self.assertTrue(w.edit_filter_timer.isActive())             # it waits for the end of the drag
        self.assertTrue(w._change_photo('drag', gesture=gesture, grade=replace(w.current.grade, exposure=.5)))
        w._finish_drag_edit()
        self.spin(.5)
        self.assertEqual(self.names(), ['p1.jpg', 'p2.jpg', 'p4.jpg'])
        self.assertEqual(calls, [1])
        self.assertFalse(w.edit_filter_timer.isActive())            # and nothing keeps looking

    def test_without_the_filter_an_edit_rebuilds_nothing(self):
        w = self.w
        calls = []
        display = w._display_photos
        w._display_photos = lambda *args, **kwargs: (calls.append(1), display(*args, **kwargs))[1]
        self.edit()
        self.show(1)
        self.edit()
        self.spin()
        self.assertEqual(calls, [])
        self.assertFalse(w.edit_filter_timer.isActive())
        self.assertEqual(len(w.photos), 5)

    def test_a_closed_window_does_not_follow(self):
        w = self.w
        self.choose(False)
        self.edit()
        self.settled()
        self.close_window()
        self.assertTrue(w.closed)
        self.assertFalse(w.edit_filter_timer.isActive())
        shot = self.all[2]
        from tone_relay.desktop import PhotoChange
        PhotoChange.apply(shot, grade=replace(shot.grade, saturation=-1.))
        shot.settings_ready = True
        w._mark_edited(shot)                                        # whatever still calls in
        self.assertTrue(shot.edited)
        self.assertFalse(w.edit_filter_timer.isActive())
        w._follow_edit_filter()
        self.assertIn(shot, w.photos)


if __name__ == '__main__':
    unittest.main()
