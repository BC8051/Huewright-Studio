"""The window for the import from a memory card (3.2, orders 4-7)."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Event, current_thread, main_thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings, Qt                                        # noqa: E402

from tone_relay import card_import, card_import_dialog, closing                 # noqa: E402
from tone_relay.card_import import MAIN, SECOND, Card                           # noqa: E402
from tone_relay.card_import_dialog import ALL, NOT_COPIED                       # noqa: E402
from test_card_import32 import content, photo, raw, write                       # noqa: E402

HAN = re.compile('[\u3400-\u9fff]')


class CardImportDialog32Tests(unittest.TestCase):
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
        self.card, self.target, self.second = (self.base / name for name in ('card', 'photos', 'backup'))
        for each in (self.card / 'DCIM', self.target, self.second):
            each.mkdir(parents=True)
        self.found = [Card(self.card, 'FUJI', True)]
        self.enterContext(patch.object(card_import_dialog, 'cards', lambda: list(self.found)))
        self.w = self.window()
        self.addCleanup(self.close, self.w)

    def window(self):
        w = self.desktop.MainWindow(settings=QSettings(str(self.base / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.base / 'data')
        w.resize(1030, 670)
        w.show()
        return w

    def close(self, w):
        with patch.object(closing.WorkAtClose, '_ask_import', lambda _: 'stop'):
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
    def d(self):
        return self.w.card_import.dialog

    def settled(self):
        center = self.w.card_import
        self.wait(lambda: not center.timer.isActive() and not center.under_way and not center.reading and not self.w.jobs, 'the import window')
        self.app.processEvents()

    def shots(self, count=3, folder='100_FUJI', first=1):
        for number in range(first, first + count):
            photo(self.card / f'DCIM/{folder}/DSCF{number:04}.JPG', number)

    def open(self, second=False):
        self.w.card_import.open()
        self.d.target.setText(str(self.target))
        if second:
            self.d.second.setText(str(self.second))
            self.d.backup.setChecked(True)
        self.d.role_text.setText('初音')
        self.d.show_folder.setChecked(False)
        self.w.card_import.changed()
        self.settled()

    def said(self):
        d = self.d
        return '\n'.join(each.text() for each in (d.summary, d.not_copied) if each.isVisible())

    def column(self, column):
        rows = self.d.rows
        return [rows.data(rows.index(at, column)) for at in range(rows.rowCount())]

    def import_all(self):
        self.d.start_button.click()
        self.assertTrue(self.w.card_import.under_way)
        self.settled()

    # ----
    def test_the_card_its_photos_and_the_names_to_come(self):
        self.shots()
        raw(self.card / 'DCIM/100_FUJI/DSCF0002.RAF', 2)
        action = next(action for action in self.w.menuBar().actions()[0].menu().actions() if action.text() == '從記憶卡匯入…')
        action.trigger()
        self.settled()
        self.assertEqual((self.d.source.currentText(), self.d.found.text()[:12]), ('FUJI', '3 張照片，4 個檔案，'))
        self.assertIn('請選擇目的地資料夾', self.said())
        self.assertFalse(self.d.start_button.isEnabled())
        self.open()
        self.assertEqual(self.column(1), ['20261215_初音_001.JPG', '20261215_初音_002.JPG', '20261215_初音_002.RAF', '20261215_初音_003.JPG'])
        self.assertEqual(set(self.column(2)), {'匯入'})
        self.assertTrue(self.d.start_button.isEnabled())
        self.d.role.setChecked(False)
        self.d.number.setChecked(False)
        self.d.original.setChecked(True)
        self.d.folders.setCurrentIndex(1)
        self.settled()
        self.assertEqual(self.column(1)[0], '2026-12-15/20261215_DSCF0001.JPG')
        self.assertEqual(list(self.target.iterdir()), [])
        self.import_all()
        self.assertEqual(len(content(self.target / '2026-12-15')), 4)
        self.assertEqual(set(self.column(2)), {'已匯入，讀回比對相同'})
        self.assertFalse(self.d.start_button.isEnabled())

    def test_what_does_not_come_along_is_said_before_and_after(self):
        """Videos, a folder that cannot be read, settings that stay: and no sentence that says all is done, or that the card may be erased."""
        self.shots(2)
        for name in ('DSCF0005.MOV', 'DSCF0006.MOV', 'DSCF0007.WAV'):
            write(self.card / 'DCIM/100_FUJI' / name, b'x')
        former = card_import.os.scandir
        (self.card / 'DCIM/101_FUJI').mkdir()

        def scandir(path='.'):
            if str(path).endswith('101_FUJI'):
                raise PermissionError(13, 'Permission denied', str(path))
            return former(path)
        with patch.object(card_import.os, 'scandir', scandir):
            self.open(second=True)
            for moment in ('before', 'after'):
                with self.subTest(moment=moment):
                    self.assertIn('MOV × 2、WAV × 1', self.d.not_copied.text())
                    self.assertIn('101_FUJI', self.d.not_copied.text())
                if moment == 'before':
                    self.import_all()
        self.assertIn('卡上的照片和設定檔共 2 個：兩個位置都有的 2 個，只在目的地的 0 個，只在備份的 0 個。', self.said())
        for word in ('完成', '全部', '安全'):
            self.assertNotIn(word, self.said())

    def test_no_text_of_the_import_speaks_of_erasing_the_card(self):
        import json
        source = Path(card_import_dialog.__file__).read_text(encoding='utf-8')
        catalog = json.loads(Path(card_import_dialog.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for text, english in catalog['en'].items():
            if f"'{text}'" in source or f'「{text}」' in source:
                self.assertNotRegex(text + english.lower(), '格式化|清除|清空|安全|format|erase|safe|wipe')

    def test_a_photo_that_is_not_found_any_more_stands_out_and_comes_along(self):
        self.shots()
        self.open()
        self.assertFalse(self.d.missing.isVisible())
        self.import_all()
        (self.target / '20261215_初音_002.JPG').unlink()
        self.w.card_import.look()
        self.settled()
        self.assertTrue(self.d.missing.isVisible() and self.d.missing.isChecked())
        self.assertIn('再匯入 1 個', self.d.missing.text())
        self.assertRegex(self.column(2)[1], r'^再匯入 · 找不到先前那一份$')
        rows = self.d.rows
        self.assertEqual(rows.data(rows.index(1, 2), Qt.ItemDataRole.ForegroundRole).name(), card_import_dialog.ACCENT)
        self.assertIn('匯入過但找不到的（1）', [self.d.which.itemText(at) for at in range(self.d.which.count())])
        self.d.missing.click()
        self.settled()
        self.assertTrue(self.column(2)[1].startswith('不匯入'))
        self.assertIn('1 個先前匯入過、現在找不到的檔案不會匯入。', self.d.not_copied.text())
        self.assertFalse(self.d.start_button.isEnabled())
        self.d.missing.click()                                          # (one click, and it is only this one)
        self.settled()
        self.import_all()
        self.assertEqual(self.w.card_import.result.copied, 1)
        self.assertEqual(len(content(self.target)), 3)

    def test_the_window_can_be_used_while_it_runs_and_nothing_runs_on_its_thread(self):
        self.shots(4)
        self.w.browse_folder(self.card / 'DCIM/100_FUJI')
        self.wait(lambda: len(self.w.photos) == 4 and not self.w.jobs, 'folder')
        self.open(second=True)
        go, threads, former = Event(), set(), card_import._Run._poured

        def slow(run, *args):
            threads.add(current_thread() is main_thread())
            go.wait(30)
            return former(run, *args)
        with patch.object(card_import._Run, '_poured', slow):
            self.d.start_button.click()
            self.wait(lambda: threads, 'copying')
            self.assertEqual((self.d.isModal(), self.w.isEnabled(), self.d.choices.isEnabled()), (False, True, False))
            self.w.list.setCurrentRow(2)
            self.w._set_photo_mark(rating=4)
            self.assertEqual(self.w.photos[2].catalog_mark.rating, 4)
            self.assertEqual((self.d.close_button.text(), self.d.cancel_button.isVisible()), ('在背景繼續', True))
            self.d.close_button.click()
            self.assertFalse(self.d.isVisible())
            go.set()
            self.settled()
        self.assertEqual(threads, {False})
        self.assertTrue(self.d.isVisible())                             # (what it has to say is not missed)
        self.assertEqual(content(self.target), content(self.second))
        self.assertEqual(len(content(self.target)), 4)

    def test_progress_in_files_and_bytes_and_cancel(self):
        self.shots(3)
        self.open()
        told, hold, former = [], Event(), card_import._Run._poured

        def heard(run, *args):
            if list(self.target.glob('*.JPG')) and not hold.is_set():
                hold.set()
                while not run.stopped():
                    sleep(.005)
            return former(run, *args)
        with patch.object(card_import._Run, '_poured', heard), patch.object(card_import, 'TELL', 0.):
            tell = self.w.card_import._running
            with patch.object(self.w.card_import, '_running', lambda: (told.append(tell()), told[-1])[1]):
                self.d.start_button.click()
                self.wait(hold.is_set, 'the second photo')
                self.wait(lambda: self.w.card_import.at is not None and self.w.card_import.at.files == 1, 'progress')
                self.d.cancel_button.click()
                self.assertFalse(self.d.cancel_button.isEnabled())
                self.settled()
        self.assertTrue(any(re.match(r'匯入中：1 / 3 個檔案，.+ / .+', line[0]) for line in told), told)
        result = self.w.card_import.result
        self.assertEqual((result.cancelled, result.copied), (True, 1))
        self.assertIn('已取消', self.said())
        self.assertIn('2 個照片或設定檔沒有複製', self.said())
        self.assertEqual((self.d.rows.wanted, set(self.column(2))), (NOT_COPIED, {'沒有匯入'}))
        self.assertEqual(self.d.start_button.text(), '接著匯入')
        self.import_all()
        self.assertEqual(sorted(content(self.target)), [f'20261215_初音_00{n}.JPG' for n in (1, 2, 3)])

    def test_an_import_that_was_not_carried_through_is_offered_with_its_settings(self):
        self.shots(3)
        self.open(second=True)
        with patch.object(card_import._Run, '_poured', side_effect=card_import.Stopped):
            self.import_all()
        self.assertFalse(self.d.left_over.isVisible())                  # (nothing was imported: there is nothing to go on with)
        former, count = card_import._Run._shot, []

        def two(run, number, check):
            count.append(number)
            if len(count) > 2:
                raise card_import.Stopped
            return former(run, number, check)
        with patch.object(card_import._Run, '_shot', two):
            self.import_all()
        self.assertEqual(len(content(self.target)), 2)
        self.d.role_text.setText('綾波')
        self.d.backup.setChecked(False)
        self.settled()
        self.assertTrue(self.d.left_over.isVisible() and self.d.go_on_button.isVisible())
        self.assertIn(str(self.target), self.d.left_over_text.text())
        self.d.go_on_button.click()
        self.settled()
        self.assertEqual((self.d.role_text.text(), self.d.backup.isChecked(), self.d.go_on_button.isVisible()), ('初音', True, False))
        self.assertEqual([name for name in self.column(1) if name], ['20261215_初音_003.JPG'])
        self.import_all()
        self.assertEqual(content(self.target), content(self.second))
        self.w.card_import.look()
        self.settled()
        self.assertFalse(self.d.left_over.isVisible())

    def test_a_place_that_is_given_up_is_counted(self):
        self.shots(3)
        self.open(second=True)
        former, used = card_import._Out.write, []

        def full(out, view):
            if out.place == SECOND:
                used.append(1)
                if len(used) > 1:
                    return out.fail(OSError(28, 'No space left on device'))
            former(out, view)
        with patch.object(card_import._Out, 'write', full):
            self.import_all()
        self.assertIn('兩個位置都有的 1 個，只在目的地的 2 個，只在備份的 0 個', self.said())
        self.assertIn('備份的磁碟已滿', self.d.not_copied.text())
        self.assertEqual(set(self.column(2)), {'備份: 磁碟空間不足 · 目的地: 已匯入'})

    def test_too_little_room_and_a_place_on_the_card(self):
        self.shots(1)
        self.open()
        with patch.object(card_import_dialog, 'rooms', lambda *_: [card_import.Room((MAIN,), 5 * 10 ** 9, 10 ** 9)]):
            self.w.card_import.changed()
            self.settled()
        self.assertIn('目的地需要 5.0 GB，可用 1.0 GB。空間不足，無法開始。', self.said())
        self.assertFalse(self.d.start_button.isEnabled())
        self.d.target.setText(str(self.card / 'DCIM'))
        self.w.card_import.changed()
        self.settled()
        self.assertIn('目的地或備份在來源資料夾裡', self.said())
        self.assertFalse(self.d.start_button.isEnabled())

    def test_the_folder_is_opened_afterwards_on_wish(self):
        self.shots(2)
        self.open()
        self.d.folders.setCurrentIndex(1)
        self.d.show_folder.setChecked(True)
        self.settled()
        self.import_all()
        self.wait(lambda: len(self.w.photos) == 2 and not self.w.jobs, 'the folder in the grid')
        self.assertEqual(self.w.folder, self.target / '2026-12-15')

    def test_the_settings_are_remembered_the_card_and_the_missing_ones_are_asked_anew(self):
        self.shots(1)
        self.open(second=True)
        self.d.folders.setCurrentIndex(1)
        self.d.start.setValue(7)
        self.settled()
        self.import_all()
        self.close(self.w)
        self.w = self.window()
        self.w.card_import.open()
        self.settled()
        d = self.d
        self.assertEqual((d.role_text.text(), d.start.value(), d.folders.currentData(), d.backup.isChecked(), d.missing.isChecked()),
                         ('初音', 7, 'YYYY-MM-DD', True, True))
        self.close(self.w)
        self.w = self.window()

    # ---- the program closes ----
    def held(self):
        """An import that is copying, until `go` is set or it is cancelled."""
        self.shots(3)
        self.open()
        go, copying, former = Event(), Event(), card_import._Run._poured

        def slow(run, *args):
            copying.set()
            while not go.wait(.005) and not run.stopped():
                pass
            return former(run, *args)
        self.enterContext(patch.object(card_import._Run, '_poured', slow))
        self.d.start_button.click()
        self.wait(copying.is_set, 'copying')
        return go

    def test_closing_asks_and_stays(self):
        go = self.held()
        with patch.object(closing.WorkAtClose, '_ask_import', lambda _: 'stay'):
            self.w.close()
        self.assertTrue(self.w.isVisible() and self.w.card_import.under_way)
        go.set()
        self.settled()
        self.assertEqual(len(content(self.target)), 3)

    def test_closing_stops_it_and_leaves_nothing_half(self):
        go = self.held()
        with patch.object(closing.WorkAtClose, '_ask_import', lambda _: 'stop'):
            self.w.close()
            self.wait(lambda: self.w.closed, 'closed')
        self.assertFalse(self.d.isVisible())
        self.assertEqual(content(self.target), {})
        go.set()
        self.w = self.window()                                          # (and the next program goes on)
        self.w.card_import.open()
        self.settled()
        self.d.start_button.click()
        self.settled()
        self.assertEqual(len(content(self.target)), 3)

    def test_closing_waits_for_it(self):
        go = self.held()
        w = self.w
        with patch.object(closing.WorkAtClose, '_ask_import', lambda _: 'wait'):
            w.close()
        self.assertIn('記憶卡匯入仍在進行', w.close_waits.text())
        go.set()
        self.wait(lambda: w.closed, 'closed')
        self.assertEqual(len(content(self.target)), 3)
        self.w = self.window()

    def test_the_program_stays_open_when_something_did_not_come_along(self):
        go = self.held()
        with patch.object(closing.WorkAtClose, '_ask_import', lambda _: 'wait'):
            self.w.close()
        former = card_import._Out.write
        with patch.object(card_import._Out, 'write', lambda out, view: out.fail(OSError(28, 'full')) if content(self.target) else former(out, view)):
            go.set()
            self.settled()
        self.assertTrue(self.w.isVisible() and not self.w.closed and self.w.close_waits is None and self.d.isVisible())
        self.assertIn('目的地的磁碟已滿', self.said())

    def test_the_question_when_the_program_closes(self):
        self.held()
        asked = []

        def answer(box):
            asked.append((box.windowTitle(), box.text(), [button.text() for button in box.buttons()]))
        with patch.object(closing, 'exec_localized', answer):
            self.assertEqual(self.w._ask_import(), 'stay')              # (closed with Esc: nothing is stopped)
        self.assertIn('可以從中斷的地方接著', asked[0][1])
        self.assertEqual(set(asked[0][2]), {'等完成後關閉', '停止並關閉', '取消'})
        self.w.card_import.give_up()
        self.settled()

    # ---- looks ----
    def test_three_languages_and_the_smallest_window(self):
        self.shots(3)
        write(self.card / 'DCIM/100_FUJI/DSCF0005.MOV', b'x')
        self.open(second=True)
        self.import_all()
        (self.target / '20261215_初音_002.JPG').unlink()
        (self.second / '20261215_初音_002.JPG').unlink()
        self.w.card_import.look()
        self.settled()
        try:
            for language in ('en', 'zh-Hans', 'zh-Hant'):
                self.w._select_language(language)
                self.d.resize(self.d.minimumSize())
                self.app.processEvents()
                self.assertLessEqual(self.d.width(), 1030)
                self.assertLessEqual(self.d.height(), 640)
                self.assertGreater(self.d.table.height(), 90)
                for button in self.d.findChildren(self.desktop.QPushButton):
                    if button.isVisible():
                        self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(), (language, button.text()))
                if language == 'en':
                    names = ('初音',)
                    for widget in self.d.findChildren(self.desktop.QLabel):
                        if widget.isVisible():
                            self.assertIsNone(HAN.search(widget.text()), widget.text())
                    for text in (*self.column(2), *(self.d.which.itemText(at) for at in range(self.d.which.count())), self.d.missing.text(),
                                 *(button.text() for button in self.d.findChildren(self.desktop.QPushButton))):
                        self.assertIsNone(HAN.search(text), text)
                    self.assertIn(names[0], self.column(1)[1])
        finally:
            self.w._select_language('zh-Hant')

    def test_a_full_card_does_not_hold_the_window(self):
        for number in range(1200):
            write(self.card / f'DCIM/{number // 600}/DSCF{number:04}.JPG', b'x%d' % number)
        self.w.card_import.open()
        self.d.target.setText(str(self.target))
        longest, last = 0., monotonic()
        while not (self.d.rows.rowCount() == 1200 and not self.w.jobs):
            self.app.processEvents()
            longest, last = max(longest, monotonic() - last), monotonic()
            sleep(.001)
        self.assertLess(longest, .5)
        self.assertEqual(self.d.rows.wanted, ALL)


if __name__ == '__main__':
    unittest.main()
