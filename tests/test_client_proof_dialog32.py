"""Selection by the client in the window (3.2, orders 4-11): the page is made of the photos with their edits, and what comes back is flagged in one step."""
from base64 import b64decode
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np                                                              # noqa: E402
from PIL import Image                                                           # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QSettings                       # noqa: E402
from PySide6.QtGui import QGuiApplication                                       # noqa: E402

from tone_relay import client_proof, client_proof_dialog                        # noqa: E402
from tone_relay.client_proof_dialog import ProofDialog, ReturnDialog            # noqa: E402
from tone_relay.i18n import localize                                            # noqa: E402
from tone_relay.photo_copies import number_of                                   # noqa: E402
from test_client_proof32 import DATA, photo                                     # noqa: E402


class ClientProofWindow(unittest.TestCase):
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
        self.photos, self.out = self.base / 'SECRET-FOLDER', self.base / 'out'
        self.photos.mkdir()
        self.out.mkdir()
        for number in range(1, 6):
            photo(self.photos / f'DSCF{number:04}.JPG', number)
        self.boxes = []
        self.start()
        self.addCleanup(self.close)
        self.browse(self.photos, 5)

    def start(self):
        settings = QSettings(str(self.base / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('delete/confirm', False)
        settings.setValue('beside/on', False)
        settings.setValue('copies/told', True)
        self.w = self.desktop.MainWindow(settings=settings, data_dir=self.base / 'data')
        self.w.background_looks = False
        self.w.resize(1100, 760)
        self.w.show()

    def close(self):
        self.w.close()
        self.wait(lambda: self.w.closed, 'closed')
        self.w.deleteLater()

    def wait(self, ready, what='', seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if ready():
                return
            sleep(.002)
        self.fail(f'waited for {what}')

    def browse(self, folder, count):
        self.w.browse_folder(folder)
        self.wait(lambda: self.w.folder == folder and len(self.w.photos) == count and not self.w.jobs and not self.w.thumbnail_running, 'the folder')

    def choose(self, *numbers):
        for at, number in enumerate(numbers):
            if at == 0:
                self.w.list.setCurrentRow(number - 1, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            else:
                self.w.list.item(number - 1).setSelected(True)
        self.assertEqual(len(self.w._selected_photos()), len(numbers))

    def shot(self, number):
        return self.w.photo_index[self.photos / f'DSCF{number:04}.JPG']

    def flags(self):
        return [self.shot(number).catalog_mark.flag for number in range(1, 6)]

    def answered(self, answer):
        """`exec_localized` with somebody who answers: `answer(dialog)` gives the result. Boxes are kept and closed."""
        def run(dialog, *_):
            localize(dialog)
            if isinstance(dialog, self.desktop.QMessageBox):
                self.boxes.append(dialog.text())
                return 0
            return dialog.DialogCode.Accepted if answer(dialog) else dialog.DialogCode.Rejected
        return patch.object(client_proof_dialog, 'exec_localized', run)

    def make(self, answer=lambda dialog: None):
        """The page, as the user makes it."""
        def fill(dialog):
            dialog.folder.setText(str(self.out))
            dialog.sync()
            answer(dialog)
            self.assertTrue(dialog.start.isEnabled())
            return True
        with self.answered(fill):
            self.w.client_proof.make()
            self.wait(lambda: self.w.batch_job is None, 'the page')
        return self.w.client_proof.store.all()[0] if self.w.client_proof.store.all() else None

    def page(self, selection):
        folder = max((path for path in self.out.iterdir() if path.is_dir()), key=lambda path: path.stat().st_mtime_ns)
        text = next(folder.glob('*.html')).read_text(encoding='utf-8')
        self.assertIn(selection.code, text)
        return folder, text

    def back(self, text, look=lambda dialog: None, accept=True):
        """The window for the answer, with this text pasted into it."""
        seen = []

        def paste(dialog):
            dialog.text.setPlainText(text)
            self.wait(lambda: not dialog.timer.isActive() and dialog.places is not None, 'the photos')
            seen.append((dialog.summary.text(), dialog.odd.text(), [dialog.list.item(row).text() for row in range(dialog.list.count())],
                         dialog.flag_button.isEnabled()))
            look(dialog)
            return accept and dialog.flag_button.isEnabled()
        with self.answered(paste):
            self.w.client_proof.take()
        return seen[0]

    # ---- to the client ----
    def test_the_pictures_are_the_photos_with_their_edits(self):
        """The same as the export makes of them, at the size of the page, and the photos stay as they are."""
        from tone_relay.batch import process_batch
        from tone_relay.exports import Formats
        from tone_relay.output_finish import EncodingOptions
        before = {path: path.read_bytes() for path in self.photos.iterdir()}
        plain = self.make(lambda dialog: (dialog.stamp.setChecked(False), dialog.edge.setCurrentIndex(0)))
        first, _ = self.page(plain)
        shot = self.shot(2)
        self.assertTrue(self.w._change_photo('曝光度', grade=replace(shot.grade, exposure=1.)) if self.w.current is shot else True)
        self.w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=1.))])
        second, _ = self.page(self.make())
        self.assertIn(b'SECRET', next(self.photos.iterdir()).read_bytes())
        exported = self.base / 'exported'
        exported.mkdir()
        process_batch((self.w._snapshot(shot, checked=True),), None, destination=exported, suffix='', preview_side=self.desktop.PREVIEW,
                      formats=Formats(jpeg=True, long_edge=1000, plain_names=True, encoding=EncodingOptions(jpeg_quality=client_proof.QUALITY_FROM)))
        read = lambda path: np.asarray(Image.open(path).convert('RGB')).astype(int)
        encoded = BytesIO()
        Image.open(next(exported.iterdir())).convert('RGB').save(encoded, 'JPEG', quality=client_proof.QUALITY)
        one, two, truth = read(first / 'photos' / '002.jpg'), read(second / 'photos' / '002.jpg'), read(encoded)
        self.assertGreater(two.mean() - one.mean(), 15)
        self.assertEqual(two.shape, truth.shape)
        self.assertLess(np.abs(two - truth).mean(), .1)
        self.assertLess(np.abs(read(first / 'photos' / '001.jpg') - read(second / 'photos' / '001.jpg')).mean(), .01)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_only_what_is_selected_and_nothing_about_it(self):
        self.choose(2, 4, 5)
        selection = self.make(lambda dialog: dialog.title.setText('春日 "棚拍" <b>'))
        folder, text = self.page(selection)
        self.assertEqual((selection.count, re.findall(r'data-n="(\d+)"', text)), (3, ['1', '2', '3']))
        self.assertEqual([item.file.name for item in self.w.client_proof.store.items(selection.code)], ['DSCF0002.JPG', 'DSCF0004.JPG', 'DSCF0005.JPG'])
        everything = b''.join(path.read_bytes() for path in folder.rglob('*') if path.is_file()) + str(sorted(folder.rglob('*'))).encode()
        self.assertNotIn(b'DSCF', everything)
        self.assertNotIn(b'SECRET', everything)
        self.assertNotIn('棚拍" <b>', text)
        self.assertIn('春日 &quot;棚拍&quot; &lt;b&gt;', text)
        self.assertIn('不需要網路', self.boxes[-1])
        self.assertIsNone(self.w.batch_progress)

    def test_without_a_selection_the_list_as_it_is_filtered(self):
        self.shot(1).catalog_mark = replace(self.shot(1).catalog_mark, rating=3)
        self.shot(3).catalog_mark = replace(self.shot(3).catalog_mark, rating=4)
        self.w.rating_filter.setCurrentIndex(self.w.rating_filter.findData(3))
        self.wait(lambda: len(self.w.photos) == 2, 'the filter')
        selection = self.make()
        self.assertEqual([item.file.name for item in self.w.client_proof.store.items(selection.code)], ['DSCF0001.JPG', 'DSCF0003.JPG'])

    def test_the_number_and_the_watermark_are_in_the_pictures(self):
        def marked(dialog):
            dialog.mark.setChecked(True)
            self.assertFalse(dialog.start.isEnabled())                  # (a watermark without a text is none)
            dialog.mark_text.setText('© 測試 <i>')
            dialog.mark_place.setCurrentIndex(dialog.mark_place.findData('bottom-right'))
            dialog.mark_strength.setValue(100)
        bare = self.page(self.make(lambda dialog: dialog.stamp.setChecked(False)))[0]
        marks = self.page(self.make(lambda dialog: (dialog.stamp.setChecked(True), marked(dialog))))[0]
        one, two = (np.asarray(Image.open(folder / 'photos' / '001.jpg').convert('RGB')).astype(int) for folder in (bare, marks))
        changed = np.abs(one - two).max(axis=2) > 60
        self.assertGreater(changed[:60, :60].mean(), .1)               # the number
        self.assertGreater(changed[-120:, -420:].sum(), 50)             # the watermark
        self.assertEqual(changed[200:380, 300:500].sum(), 0)
        with Image.open(marks / 'photos' / '001.jpg') as image:
            self.assertEqual(dict(image.getexif()), {})

    def test_cancelled_nothing_is_left(self):
        real = client_proof.make

        def slow(entries, options, destination, store, render, *, cancelled):
            return real(entries, options, destination, store, lambda photos, folder: (self.w.batch_cancel.set(), render(photos, folder))[1], cancelled=cancelled)
        with patch.object(client_proof, 'make', slow):
            self.assertIsNone(self.make())
        self.assertEqual((list(self.out.iterdir()), self.boxes), ([], []))
        self.assertIn('沒有留下任何檔案', self.w.status.text())
        self.assertIsNotNone(self.make())                               # (and it can be made after that)

    def test_closed_in_the_middle_nothing_is_left(self):
        real, begun = client_proof.make, []

        def slow(entries, options, destination, store, render, *, cancelled):
            def held(photos, folder):
                begun.append(folder)
                self.assertTrue(cancelled.wait_for_it(20))
                return render(photos, folder)
            return real(entries, options, destination, store, held, cancelled=cancelled)

        class Cancel:
            def __init__(self, asked):
                self.asked = asked

            def __call__(self):
                return self.asked()

            def wait_for_it(self, seconds):
                end = monotonic() + seconds
                while monotonic() < end and not self.asked():
                    sleep(.005)
                return self.asked()
        with patch.object(client_proof, 'make', lambda *args, cancelled: slow(*args, cancelled=Cancel(cancelled))), \
                self.answered(lambda dialog: (dialog.folder.setText(str(self.out)), True)[1]), \
                patch.object(self.w, '_stop_export_to_close', lambda: (self.w._stop_exports(), True)[1]):
            self.w.client_proof.make()
            self.wait(lambda: begun, 'the first photo')
            self.assertEqual(len(list(self.out.iterdir())), 1)
            self.w.close()
            self.wait(lambda: self.w.closed, 'closed')
        self.assertEqual((list(self.out.iterdir()), self.w.client_proof.store.all(), self.boxes), ([], [], []))

    def test_an_error_is_told_and_nothing_is_left(self):
        with patch.object(client_proof.os, 'rename', side_effect=OSError(28, 'No space left on device')), \
                patch.object(self.w, '_alert') as alert:
            self.assertIsNone(self.make())
        self.assertEqual((alert.call_args[0][0], list(self.out.iterdir())), ('選片沒有做成', []))

    def test_a_photo_that_cannot_be_read_is_told(self):
        (self.photos / 'DSCF0003.JPG').write_bytes(b'\xff\xd8 no picture')
        folder, text = self.page(self.make())
        self.assertEqual(re.findall(r'data-n="(\d+)"', text), ['1', '2', '4', '5'])
        self.assertIn('1 張沒有做出圖片', self.boxes[-1])

    def test_what_was_chosen_is_there_the_next_time_and_the_dialog_says_what_goes_out(self):
        def look(dialog):
            self.assertIn('不含檔名', dialog.note.text())
            dialog.names.setChecked(True)
            self.assertNotIn('檔名', dialog.note.text())
            dialog.language.setCurrentIndex(dialog.language.findData('en'))
        folder, text = self.page(self.make(look))
        self.assertIn('<html lang="en">', text)
        self.assertIn('DSCF0004', text)
        self.assertNotIn('DSCF0004.JPG', text)
        dialog = ProofDialog(self.w, 5, 'x')
        self.assertEqual((dialog.names.isChecked(), dialog.language.currentData(), dialog.folder.text()), (True, 'en', str(self.out)))
        dialog.title.setText('  ')
        self.assertFalse(dialog.start.isEnabled())
        dialog.deleteLater()

    def test_a_version_of_a_photo_has_its_own_number(self):
        self.choose(2)
        self.w._make_copies()
        self.wait(lambda: len(self.w.photos) == 6 and not self.w.jobs, 'the copy')
        copy = next(shot for shot in self.w.photos if number_of(shot.path))
        selection = self.make()
        items = self.w.client_proof.store.items(selection.code)
        self.assertEqual([(item.number, item.file.name, bool(item.version)) for item in items][1:3], [(2, 'DSCF0002.JPG', False), (3, 'DSCF0002.JPG', True)])
        self.back(f'{selection.code}: 3 (1)')
        self.assertEqual((copy.catalog_mark.flag, self.shot(2).catalog_mark.flag), (1, 0))

    # ---- back ----
    def test_there_and_back(self):
        """What the page copies flags its photos, those alone, in one step that can be undone."""
        self.choose(1, 2, 3, 5)
        selection = self.make()
        self.w.photo_index[self.photos / 'DSCF0002.JPG'].catalog_mark = replace(self.shot(2).catalog_mark, flag=-1, rating=2)
        steps = len(self.w.undo_history)
        summary, odd, listed, ready = self.back(f'您好\n{selection.code}: 2, 4 (2)\n謝謝')
        self.assertEqual((listed, ready, odd), (['2 · DSCF0002.JPG', '4 · DSCF0005.JPG'], True, ''))
        self.assertIn('會把 2 張照片標為留用，其他照片不變', summary)
        self.assertIn('其中 1 張現在標為排除', summary)
        self.assertEqual((self.flags(), self.shot(2).catalog_mark.rating, len(self.w.undo_history)), ([0, 1, 0, 0, 1], 2, steps + 1))
        self.w._undo()
        self.assertEqual(self.flags(), [0, -1, 0, 0, 0])
        self.w._redo()
        self.assertEqual(self.flags(), [0, 1, 0, 0, 1])
        self.back(f'{selection.code}: 2, 4 (2)')
        self.assertEqual(len(self.w.undo_history), steps + 1)           # (nothing to change: no empty step)

    def test_closed_without_flagging_nothing_changes(self):
        selection = self.make()
        self.back(f'{selection.code}: 2, 4 (2)', accept=False)
        self.assertEqual((self.flags(), len(self.w.undo_history)), ([0] * 5, 0))

    def test_what_is_not_understood_is_said(self):
        selection = self.make()
        summary, odd, listed, _ = self.back(f'{selection.code}: 2, 2, 9 (4)\n12/30 見，另外 4 也要', accept=False)
        self.assertEqual(listed, ['2 · DSCF0002.JPG'])
        for part in ('沒有這些編號：9', '重複的編號只算一次：2', '選了 4 張，但文字裡只有 2 個編號', '沒有當成編號的部分：12/30'):
            self.assertIn(part, odd)

        def both(dialog):
            self.assertIn('4', dialog.extra.text())
            self.assertFalse(dialog.extra.isChecked())                  # (outside of what the page copied: asked)
            dialog.extra.setChecked(True)
        self.back(f'{selection.code}: 2 (1)\n另外 4 也要', both)
        self.assertEqual(self.flags(), [0, 1, 0, 1, 0])

    def test_numbers_by_hand_ask_which_selection(self):
        self.choose(1, 2)
        first = self.make(lambda dialog: dialog.title.setText('第一組'))
        self.choose(4, 5)
        second = self.make(lambda dialog: dialog.title.setText('第二組'))

        def look(dialog):
            self.assertEqual(dialog.which.currentData(), second.code)   # (the last one made)
            self.assertEqual([dialog.which.itemData(row) for row in range(2)], [second.code, first.code])
            dialog.which.setCurrentIndex(1)
            dialog.which.activated.emit(1)
            self.wait(lambda: dialog.places is not None, 'the photos')
        summary, _, listed, _ = self.back('２、', look)
        self.assertIn('沒有選片代碼', summary)
        self.assertEqual(listed, ['2 · DSCF0005.JPG'])
        self.assertEqual(self.flags(), [0, 1, 0, 0, 0])

    def test_two_selections_in_one_text(self):
        self.choose(1, 2)
        first = self.make()
        self.choose(4, 5)
        second = self.make()
        text = f'{first.code}: 1 (1)\n{second.code}: 2 (1)'
        _, odd, listed, _ = self.back(text)
        self.assertEqual((listed, self.flags()), (['1 · DSCF0001.JPG'], [1, 0, 0, 0, 0]))
        self.assertIn(second.code, odd)

    def test_after_a_rename_the_photos_are_found(self):
        selection = self.make()
        self.browse(self.out, 0)
        (self.photos / 'DSCF0002.JPG').rename(self.photos / 'chosen.JPG')
        (self.photos / 'DSCF0003.JPG').rename(self.photos / 'DSCF0002.JPG')
        self.browse(self.photos, 5)
        *_, listed, _ = self.back(f'{selection.code}: 2 (1)')
        self.assertEqual(listed, ['2 · chosen.JPG'])
        self.assertEqual([shot.title for shot in self.w.photos if shot.catalog_mark.flag > 0], ['chosen.JPG'])

    def test_a_photo_with_the_name_and_another_content_is_told(self):
        selection = self.make()
        photo(self.photos / 'DSCF0002.JPG', 77)
        self.browse(self.out, 0)
        self.browse(self.photos, 5)
        _, odd, listed, _ = self.back(f'{selection.code}: 2 (1)', accept=False)
        self.assertEqual(listed, ['2 · DSCF0002.JPG'])
        self.assertIn('只有檔名相同，檔案內容和製作時不一樣，請看清楚縮圖：2', odd)

    def test_photos_of_another_folder_are_opened_first(self):
        selection = self.make()
        self.close()                                                    # (the next day)
        self.start()
        self.browse(self.out, 0)

        def look(dialog):
            self.assertIn('找不到這些編號的照片：2', dialog.odd.text())
            self.assertFalse(dialog.open_button.isHidden())
            dialog.open_button.click()
            self.wait(lambda: dialog.list.count() == 1, 'the folder of the photos')
            self.assertTrue(dialog.open_button.isHidden())
        _, _, listed, ready = self.back(f'{selection.code}: 2 (1)', look)
        self.assertEqual((listed, ready, self.flags()), ([], False, [0, 1, 0, 0, 0]))

    def test_the_clipboard_is_taken_only_with_a_code_in_it(self):
        selection = self.make()
        seen = []
        for held, wanted in ((f'{selection.code}: 2 (1)', f'{selection.code}: 2 (1)'), ('my own words 3', '')):
            QGuiApplication.clipboard().setText(held)
            with self.answered(lambda dialog: seen.append(dialog.text.toPlainText())):
                self.w.client_proof.take()
            self.assertEqual(seen[-1], wanted)

    def test_before_there_is_any_selection(self):
        summary, _, _, ready = self.back('3, 4')
        self.assertIn('還沒有做過選片', summary)
        self.assertFalse(ready)
        self.assertFalse((self.base / 'data' / 'client-selections.sqlite3').exists())

    def test_closed_while_the_photos_are_looked_for(self):
        selection = self.make()
        kept = []
        with self.answered(lambda dialog: kept.append(dialog)):
            self.w.client_proof.take(f'{selection.code}: 2 (1)')
        self.assertTrue(kept[0].over)
        with patch.object(kept[0], '_show', side_effect=AssertionError('shown')):
            self.wait(lambda: not self.w.jobs, 'the worker')
        self.assertEqual(self.flags(), [0] * 5)

    # ---- the window ----
    def test_the_menu_and_the_tool_search_lead_here(self):
        titles = {action.text() for menu in self.w.menuBar().actions() for action in (menu.menu().actions() if menu.menu() else ())}
        self.assertTrue({'客戶選片…', '貼上客戶的選片…'} <= titles, titles)
        from tone_relay.tool_search import TOOLS
        self.assertTrue({'client_proof', 'client_return'} <= {tool.key for tool in TOOLS})

    def test_three_languages_and_the_smallest_window(self):
        """Every word of both windows has a translation, nothing is cut off, and they fit over the smallest window."""
        selection = self.make()
        self.w.resize(1030, 670)
        try:
            for language in ('en', 'zh-Hans', 'zh-Hant'):
                self.w._select_language(language)
                made = ProofDialog(self.w, 200, 'Spring')
                made.mark.setChecked(True)
                back = ReturnDialog(self.w.client_proof, f'{selection.code}: 2, 2, 9 (4)\n12/30, 4\nQQ: 3')
                self.wait(lambda: back.places is not None, 'the photos')
                for dialog in (made, back):
                    localize(dialog)
                    dialog.show()
                    self.app.processEvents()
                    dialog.adjustSize()
                    self.app.processEvents()
                    self.assertLessEqual(dialog.width(), 1000, language)
                    self.assertLessEqual(dialog.height(), 640, language)
                    for control in (*dialog.findChildren(self.desktop.QPushButton), *dialog.findChildren(self.desktop.QCheckBox)):
                        if control.isVisible():
                            self.assertGreaterEqual(control.width(), control.minimumSizeHint().width(), (language, control.text()))
                    if language == 'en':
                        words = [each.text() for kind in (self.desktop.QLabel, self.desktop.QPushButton, self.desktop.QCheckBox) for each in dialog.findChildren(kind)]
                        words += [dialog.windowTitle()] + [each.placeholderText() for each in dialog.findChildren(self.desktop.QLineEdit)]
                        self.assertNotRegex('\n'.join(words), '[\u3400-\u9fff]')
                    dialog.over = True
                    dialog.close()
                    dialog.deleteLater()
        finally:
            self.w._select_language('zh-Hant')


if __name__ == '__main__':
    unittest.main()
