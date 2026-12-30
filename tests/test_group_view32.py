"""Similar photos in the window (3.2, orders 4-10): folding, and that what is folded away is never touched unasked."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta
from time import monotonic, sleep
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image                                                           # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QPoint, QRect, QSettings, Qt                                # noqa: E402
from PySide6.QtGui import QImage, QPainter                                      # noqa: E402
from PySide6.QtTest import QTest                                                # noqa: E402

from tone_relay import eyelids, group_view, photo_grid                          # noqa: E402
from tone_relay.eyelids import Lids                                             # noqa: E402
from test_photo_groups32 import scene, taken                                    # noqa: E402

BEGUN = datetime(2026, 12, 15, 10, 0, 0)


class GroupView32Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tone_relay.desktop as desktop
        cls.desktop = desktop
        cls.app = desktop.QApplication.instance() or desktop.QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.photos = self.base / 'photos'
        self.photos.mkdir()
        self.w = self.window()
        self.addCleanup(self.close, self.w)

    def window(self):
        settings = QSettings(str(self.base / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('delete/confirm', False)
        settings.setValue('xmp/auto', False)
        settings.setValue('copies/told', True)
        w = self.desktop.MainWindow(settings=settings, data_dir=self.base / 'data')
        w.background_looks = False
        w.resize(1100, 760)
        w.show()
        return w

    def close(self, w):
        w.close()
        self.wait(lambda: w.closed, 'closed')
        w.deleteLater()

    def wait(self, ready, what='', seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if ready():
                return
            sleep(.002)
        self.fail(f'waited for {what}')

    @property
    def g(self):
        return self.w.groups

    def settled(self):
        self.wait(lambda: not self.g.timer.isActive() and self.g.job is None and not self.w.jobs and not self.w.thumbnail_running
                  and not self.w.thumbnail_timer.isActive(), 'the window')

    def save(self, name, image, seconds):
        exif = Image.Exif()
        exif.get_ifd(0x8769)[36867] = (BEGUN + timedelta(seconds=seconds)).strftime('%Y:%m:%d %H:%M:%S')
        Image.fromarray(image).save(self.photos / name, quality=92, exif=exif)

    def open(self, on=True):
        """a1 to a4 are a burst, b is alone, c1 and c2 belong together."""
        a, b, c = scene(1), scene(2), scene(3)
        for at in range(4):
            self.save(f'a{at + 1}.jpg', taken(a, dx=4 * at, seed=at), at)
        self.save('b.jpg', taken(b), 20)
        for at in range(2):
            self.save(f'c{at + 1}.jpg', taken(c, dy=4 * at, seed=at), 40 + at)
        self.w.browse_folder(self.photos)
        self.wait(lambda: len(self.w.photos) == 7, 'the folder')
        if on:
            self.g.set_on(True)
        self.settled()

    def names(self):
        return [shot.title for shot in self.w.photos]

    def badge(self, name):
        shot = next(shot for shot in self.w.photo_index.values() if shot.title == name)
        return shot.entry.data(photo_grid.GROUP_ROLE)

    def choose(self, *names):
        rows = [self.names().index(name) for name in names]
        self.w.list.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.ClearAndSelect)
        for row in rows[1:]:
            self.w.list.item(row).setSelected(True)
        self.assertEqual({shot.title for shot in self.w._selected_photos()}, set(names))

    def selected(self):
        return [shot.title for shot in self.w._selected_photos()]

    def mark(self, name):
        return next(shot.catalog_mark for shot in self.w.photo_index.values() if shot.title == name)

    # ----
    def test_groups_come_up_open_and_only_when_asked_for(self):
        self.open(on=False)
        self.assertIsNone(self.badge('a1.jpg'))
        self.assertEqual((self.g.found, self.g.on, self.g.lids_on), ((), False, False))
        self.g.on_action.trigger()
        self.settled()
        self.assertEqual([[file.name for file in group] for group in self.g.found], [['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg'], ['c1.jpg', 'c2.jpg']])
        self.assertEqual((len(self.w.photos), self.badge('a2.jpg'), self.badge('b.jpg'), self.badge('c2.jpg')), (7, (2, 4, False), None, (2, 2, False)))
        self.g.on_action.trigger()
        self.assertIsNone(self.badge('a1.jpg'))

    def test_folded_and_opened(self):
        self.open()
        self.g.fold_action.trigger()
        self.assertEqual(self.names(), ['a1.jpg', 'b.jpg', 'c1.jpg'])
        self.assertEqual((self.badge('a1.jpg'), self.g.away()), ((1, 4, True), 4))
        self.assertIn('3 張 · 已選 1 · 收合 4 張', self.w.strip_status.text())
        self.assertIn('4 張照片收合在相似組裡', self.w.status.text())
        self.choose('a1.jpg')
        self.w.key_actions['fold_similar'].trigger()
        self.assertEqual(self.names(), ['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'b.jpg', 'c1.jpg'])
        self.assertEqual(self.badge('c1.jpg'), (1, 2, True))
        self.g.open_action.trigger()
        self.assertEqual(len(self.names()), 7)

    def test_a_photo_on_screen_that_is_folded_away_gives_way_to_the_one_that_stands_for_it(self):
        self.open()
        self.choose('a3.jpg', 'a4.jpg', 'b.jpg')
        self.w.key_actions['fold_similar'].trigger()
        self.assertEqual((self.names(), self.selected(), self.w.current.title), (['a1.jpg', 'b.jpg', 'c1.jpg', 'c2.jpg'], ['a1.jpg', 'b.jpg'], 'a1.jpg'))
        self.g.select_whole()
        self.assertEqual((len(self.names()), self.selected()), (7, ['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg']))

    def test_the_photo_that_is_seen_is_the_one_the_user_has_marked_and_stays(self):
        self.open()
        self.choose('a3.jpg')
        self.w.key_actions['rate4'].trigger()
        self.g.fold_all(True)
        self.assertEqual(self.names(), ['a3.jpg', 'b.jpg', 'c1.jpg'])
        self.choose('a3.jpg')
        self.w.key_actions['reject'].trigger()                      # (the photo under the hand does not change)
        self.assertEqual(self.names(), ['a3.jpg', 'b.jpg', 'c1.jpg'])
        self.g.fold_all(False)
        self.g.fold_all(True)
        self.assertEqual(self.names()[0], 'a1.jpg')

    def test_a_mark_and_a_paste_go_to_the_photo_that_is_seen(self):
        self.open()
        self.g.fold_all(True)
        self.choose('a1.jpg', 'b.jpg')
        self.w.key_actions['rate5'].trigger()
        self.assertEqual([self.mark(name).rating for name in ('a1.jpg', 'a2.jpg', 'a3.jpg', 'b.jpg', 'c1.jpg')], [5, 0, 0, 5, 0])
        self.assertIn('3 張沒有變更', self.w.status.text())
        self.w.key_actions['pick'].trigger()
        self.assertEqual([self.mark(name).flag for name in ('a1.jpg', 'a2.jpg')], [1, 0])
        self.choose('b.jpg')
        self.w.current.settings_ready = True
        self.desktop.PhotoChange.apply(self.w.current, grade=self.desktop.replace(self.w.current.grade, exposure=1.))
        self.w._copy_photo_settings()
        self.choose('a1.jpg')
        self.w._paste_photo_settings()
        self.assertEqual([shot.grade.exposure for shot in sorted(self.w.photo_index.values(), key=lambda shot: shot.title)][:5], [1., 0., 0., 0., 1.])
        self.assertIn('3 張沒有變更', self.w.status.text())

    def test_delete_takes_only_the_photo_that_is_seen(self):
        self.open()
        self.g.fold_all(True)
        self.w.settings.setValue('delete/confirm', True)
        self.choose('a1.jpg')
        said = []

        def answer(box):
            said.append(box.informativeText())
            next(button for button in box.buttons() if button.text() == '刪除照片').click()
        with patch('tone_relay.shortcuts.QMessageBox.exec', answer):
            self.w.key_actions['delete'].trigger()
        self.assertIn('收合在相似組裡的 3 張不會刪除', said[0])
        self.settled()
        self.assertEqual(self.names(), ['a2.jpg', 'b.jpg', 'c1.jpg'])           # (the next one of the group is seen now)
        self.assertEqual(self.w._deleted_paths(), {self.photos / 'a1.jpg'})
        self.w.select_all_action.trigger()                                  # (all: what is seen)
        self.assertEqual(self.selected(), ['a2.jpg', 'b.jpg', 'c1.jpg'])
        with patch('tone_relay.shortcuts.QMessageBox.exec', answer):
            self.w.key_actions['delete'].trigger()
        self.settled()
        self.assertEqual({path.name for path in self.w._deleted_paths()}, {'a1.jpg', 'a2.jpg', 'b.jpg', 'c1.jpg'})
        self.assertEqual(self.names(), ['a3.jpg', 'c2.jpg'])
        self.assertEqual(len(list(self.photos.iterdir())), 7)

    def exported(self, press, *, selected=None, title='批次匯出'):
        """What a batch export would write when the user presses this button (None: nothing is asked)."""
        if selected is not None:
            self.choose(*selected)
        asked, came = [], []

        def answer(box):
            # (The order of the buttons is the system's; on a Mac such a box has no title.)
            asked.append((box.text(), {button.text() for button in box.buttons()}))
            next(button for button in box.buttons() if button.text().startswith(press)).click()
        with patch.object(group_view, 'exec_localized', answer), \
                patch.object(self.w, '_ask_export', lambda *_, batch=(), **__: came.append([shot.title for shot in batch])), \
                patch.object(self.w, '_run_batch', lambda shots, *_, **__: came.append([shot.title for shot in shots])):
            self.w._export_batch() if title == '批次匯出' else self.w._match_batch()
        return asked, came

    def test_an_export_of_the_list_asks(self):
        self.open()
        self.g.fold_all(True)
        asked, came = self.exported('只處理看得到的')
        self.assertEqual(asked, [('有 4 張照片收合在相似組裡，現在看不到。要包含它們嗎？', {'只處理看得到的 3 張', '全部 7 張', '取消'})])
        self.assertEqual(came, [['a1.jpg', 'b.jpg', 'c1.jpg']])
        self.assertEqual(self.exported('全部')[1], [['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'b.jpg', 'c1.jpg', 'c2.jpg']])
        self.assertEqual(self.exported('取消')[1], [])
        asked, came = self.exported('全部', selected=('a1.jpg', 'b.jpg'))
        self.assertEqual((asked[0][1], came), ({'只處理看得到的 2 張', '全部 5 張', '取消'}, [['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'b.jpg']]))
        self.g.fold_all(False)
        self.choose('b.jpg')
        self.assertEqual(self.exported('-'), ([], [['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'b.jpg', 'c1.jpg', 'c2.jpg']]))

    def test_a_question_that_is_closed_exports_nothing(self):
        self.open()
        self.g.fold_all(True)
        with patch.object(group_view, 'exec_localized', lambda box: None):
            self.assertIsNone(self.g.asked(self.w.photos, '批次匯出'))

    def test_filter_and_order_go_on_working(self):
        self.open()
        for name in ('a2.jpg', 'a4.jpg', 'c2.jpg'):
            self.choose(name)
            self.w.key_actions['pick'].trigger()
        self.g.fold_all(True)
        self.assertEqual(self.names(), ['a2.jpg', 'b.jpg', 'c2.jpg'])
        self.w.flag_filter.setCurrentIndex(self.w.flag_filter.findData(1))
        self.assertEqual((self.names(), self.g.away()), (['a2.jpg', 'c2.jpg'], 1))      # (only what passes counts as folded away)
        self.assertEqual(self.exported('全部')[1], [['a2.jpg', 'a4.jpg', 'c2.jpg']])
        self.w.flag_filter.setCurrentIndex(self.w.flag_filter.findData(0))
        self.assertEqual(self.names(), ['a1.jpg', 'b.jpg', 'c1.jpg'])                   # (the one that stood for it does not pass)
        self.w.flag_filter.setCurrentIndex(0)
        self.w._sort_chosen('name', True)
        self.assertEqual([name[0] for name in self.names()], ['c', 'b', 'a'])

    def test_a_photo_that_comes_later_does_not_vanish_into_a_folded_group(self):
        self.open()
        self.g.fold_all(True)
        self.save('a5.jpg', taken(scene(1), dx=2, seed=9), 5)
        self.w.browse_folder(self.photos)
        self.wait(lambda: self.g.of.get(self.photos / 'a5.jpg'), 'the new photo in its group')
        self.settled()
        self.assertEqual(self.names(), ['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg', 'b.jpg', 'c1.jpg'])

    def test_virtual_copies_stay_with_their_photo(self):
        self.open()
        self.choose('b.jpg')
        self.w._make_copies()
        self.settled()
        self.assertIsNone(self.badge('b.jpg'))                      # (a photo and its copy are no group)
        self.choose('a2.jpg')
        self.w._make_copies()
        self.settled()
        copy = self.w.current.title
        self.w.key_actions['rate3'].trigger()
        self.g.fold_all(True)
        self.assertEqual(self.names()[:2], ['a2.jpg', copy])        # (its copy has the stars: the photo stands there, and the copy)
        self.assertEqual((self.badge('a2.jpg'), self.badge(copy), self.g.away()), ((2, 4, True), (2, 4, True), 4))

    def test_a_click_on_the_number_folds_and_selects_nothing(self):
        self.open()
        self.w._set_gallery(True)
        self.settled()
        gallery = self.w.gallery
        self.choose('b.jpg')

        def press(name):
            index = gallery.model().index(self.names().index(name), 0)
            picture = gallery.itemDelegate().picture_rect(gallery.visualRect(index), index.data(Qt.ItemDataRole.DecorationRole))
            QTest.mouseClick(gallery.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, picture.topRight() + QPoint(-10, 9))
            self.app.processEvents()
        press('a2.jpg')
        self.assertEqual((self.names(), self.selected()), (['a1.jpg', 'b.jpg', 'c1.jpg', 'c2.jpg'], ['b.jpg']))
        press('a1.jpg')
        self.assertEqual((len(self.names()), self.selected()), (7, ['b.jpg']))
        press('b.jpg')                                              # (no number there: an ordinary click)
        self.assertEqual(self.selected(), ['b.jpg'])

    def test_the_two_signs_do_not_lie_on_each_other(self):
        painter = QPainter(image := QImage(400, 300, QImage.Format.Format_RGB32))
        for width in (48, 92, 150, 300):
            for text in ('可能閉眼', 'Eyes shut? 2/3'):
                picture = QRect(20, 20, width, 90)
                group = photo_grid.draw_group_badge(painter, picture, (12, 25, False))
                shut = photo_grid.draw_shut_badge(painter, picture, text, group)
                self.assertFalse(group.intersects(shut), (width, text))
                self.assertTrue(picture.adjusted(-8, -1, 8, 1).contains(shut), (width, text))
        painter.end()
        self.assertFalse(image.isNull())

    def test_the_commands_in_the_menu_of_a_photo(self):
        self.open()
        menu = self.desktop.QMenu()
        self.choose('b.jpg')
        self.g.add_to(menu)
        self.assertEqual(menu.actions(), [])
        self.choose('a2.jpg')
        self.g.add_to(menu)
        self.assertEqual([action.text() for action in menu.actions()][:2], ['收合這一組', '選取整組'])
        menu.actions()[0].trigger()
        self.assertEqual(self.names()[:2], ['a1.jpg', 'b.jpg'])

    # ---- eyes ----
    def test_the_mark_is_off_and_comes_when_it_is_asked_for(self):
        lids = {f'a{n}.jpg': (Lids((.4, .2, .6, .5), (gap, gap), True),) for n, gap in enumerate((.28, .12, .29, .30), 1)}
        lids['c1.jpg'] = (Lids((.1, .2, .2, .3), (.02, .03), True), Lids((.5, .2, .6, .3), (.3, .3), True), Lids((.8, .2, .9, .3), (.3, .3), False))
        looked = []

        def look(path, found, cancelled=None):
            looked.append(path.name)
            return lids.get(path.name, ())
        with patch.object(eyelids, 'look', look), patch.object(group_view.eyes, 'find', lambda path, cancelled=None: None):
            self.open()
            self.assertEqual(looked, [])
            before = [(shot.catalog_mark, shot.title) for shot in self.w.photos]
            self.g.lids_action.trigger()
            self.wait(lambda: len(self.g.lids) == 7 and self.g.search is None, 'the search')
            said = {shot.title: shot.entry.data(photo_grid.SHUT_ROLE) for shot in self.w.photos}
            self.assertEqual({name: text for name, text in said.items() if text}, {'a2.jpg': '可能閉眼', 'c1.jpg': '可能閉眼 1/3'})
            self.assertEqual(before, [(shot.catalog_mark, shot.title) for shot in self.w.photos])       # (nothing rated, flagged, left out)
            self.assertIn('2 張標示可能閉眼', self.w.status.text())
            self.assertEqual(sorted(looked), sorted(set(looked)))
            self.g.lids_action.trigger()
            self.assertEqual([shot.entry.data(photo_grid.SHUT_ROLE) for shot in self.w.photos], [None] * 7)
            # What was seen is kept: nothing is searched again, neither now nor in the next session.
            looked.clear()
            self.g.lids_action.trigger()
            self.assertEqual(self.g.window.photos[1].entry.data(photo_grid.SHUT_ROLE), '可能閉眼')
            self.close(self.w)
            self.w = self.window()
            self.w.browse_folder(self.photos)
            self.wait(lambda: len(self.g.lids) == 7 and self.g.search is None and not self.w.jobs, 'what was kept')
            self.assertEqual((looked, self.w.photos[1].entry.data(photo_grid.SHUT_ROLE)), ([], '可能閉眼'))

    def test_the_words(self):
        """No judgement about focus or quality, in no language."""
        import json
        source = ''.join(Path(module.__file__).read_text(encoding='utf-8') for module in (group_view, photo_grid))
        catalog = json.loads(Path(group_view.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        seen = 0
        for text, english in catalog['en'].items():
            if f"'{text}'" in source:
                seen += 1
                self.assertNotRegex(text + english.lower(), '清晰|銳利|對焦|最佳|最好|好照片|壞|sharp|focus|best|worst|good|bad')
        self.assertGreater(seen, 8)

    def test_three_languages(self):
        self.open()
        self.g.fold_all(True)
        self.g.said[self.photos / 'a1.jpg'] = (1, 2, 2)
        self.g.lids_on = True
        self.w.resize(1030, 670)
        self.w._set_gallery(True)
        try:
            for language in ('en', 'zh-Hans', 'zh-Hant'):
                self.w._select_language(language)
                self.app.processEvents()
                self.assertEqual(self.w.width(), 1030)
                button = self.g.button
                self.assertGreaterEqual(button.width(), button.sizeHint().width() - 1, language)
                self.w.eyes.set_only(True)                  # (the fullest the row gets: 只看眼睛, and the number of the groups)
                for _ in range(4):
                    self.app.processEvents()
                for item in (button, self.w.sort_button, self.w.facts_button, self.w.eyes.only_button):
                    self.assertGreaterEqual(item.width(), item.sizeHint().width() - 1, (language, item.text()))
                self.assertEqual(self.w.width(), 1030)
                self.w.eyes.set_only(False)
                self.assertEqual(self.w.photos[0].entry.data(photo_grid.SHUT_ROLE), {'en': 'Eyes shut? 1/2', 'zh-Hans': '可能闭眼 1/2',
                                                                                    'zh-Hant': '可能閉眼 1/2'}[language])
                if language == 'en':
                    for text in (button.text(), self.w.strip_status.text().replace('photos', ''), *(action.text() for action in self.g.menu.actions())):
                        self.assertNotRegex(text, '[\u3400-\u9fff]')
        finally:
            self.w._select_language('zh-Hant')


if __name__ == '__main__':
    unittest.main()
