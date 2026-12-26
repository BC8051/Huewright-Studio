"""3.0 (owner, 2026-12-26): the earlier edits of a photo whose file another program has changed can be applied all
the same. Since 2.8.1 such a photo opened without them and a box said that the record was kept; nothing in the
program could reach it."""
from dataclasses import replace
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

from tone_relay import i18n  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore, file_signature  # noqa: E402


class Store(unittest.TestCase):
    def test_the_settings_of_a_changed_file_can_be_read_all_the_same(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as name:
            folder = Path(name).resolve()
            paths = [folder / f'{index}.jpg' for index in range(3)]
            for index, path in enumerate(paths):
                path.write_bytes(b'x' * (index + 5))
            store = EditStore(folder / 'photo-edits.sqlite3')
            store.save_many([(path, file_signature(path), 1, EditSettings(grade=Color(exposure=(index + 1) / 10)))
                             for index, path in enumerate(paths)])
            paths[0].write_bytes(b'another file now')
            self.assertEqual(sorted(found.name for found in store.read_many(paths)), ['1.jpg', '2.jpg'])
            self.assertEqual(store.changed, {str(paths[0])})
            found = store.read_changed(paths)
            self.assertEqual({path.name: state.grade.exposure for path, state in found.items()}, {'0.jpg': .1})
            self.assertEqual(store.read_changed(paths[1:]), {})          # only of those that were changed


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

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.alerts, self.asked, self.answer = [], [], True
        self.paths = []
        self.moved = []
        for index in range(3):
            path = self.folder / f'photo{index}.jpg'
            # (Each of its own size: three files of one size written within one step of the clock are, to the
            # search for renamed photos, one photo; its question is not this test's.)
            Image.fromarray(np.full((120 + 8 * index, 160, 3), 60 + 50 * index, np.uint8)).save(path)
            self.paths.append(path)

    def open(self):
        from tone_relay.desktop import MainWindow
        window = MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.folder)
        window._alert = lambda title, error: self.alerts.append((title, error))
        window._ask_changed = lambda text: self.asked.append(text) or self.answer
        window._ask_moved = lambda found, doubt: self.moved.append(('ask', len(found))) or False
        window._tell_unsure = lambda count: self.moved.append(('unsure', count))
        window.show()
        window.add_files([str(path) for path in self.paths])
        self.wait(lambda: window.current is not None and window.current.photo is not None, 'photo')
        return window

    def close(self, window):
        window.warm_timer.stop()
        window._save_catalog()
        self.wait(lambda: not window.pending_saves and not window.jobs, 'saved')
        window.close()
        self.wait(lambda: not window.isVisible(), 'close')
        window.deleteLater()

    def stored(self, index=0):
        store = EditStore(self.folder / 'photo-edits.sqlite3')
        found = store.read_many(self.paths)
        return (found[self.paths[index]].grade.exposure if self.paths[index] in found else None), store.changed

    def edited_and_changed(self, *changed):
        """Photos 0 and 1 are edited; then another program writes the files `changed` again."""
        window = self.open()
        for index, value in ((0, .5), (1, -.25)):
            window.list.setCurrentRow(index)
            self.wait(lambda: window.current is window.photos[index] and window.current.photo is not None, 'shown')
            window._change_photo('曝光', grade=replace(window.current.grade, exposure=value))
        self.close(window)
        for index in changed:
            Image.fromarray(np.full((96 + 8 * index, 160, 3), 200 + index, np.uint8)).save(self.paths[index])

    def test_applied_they_are_the_photos_settings_again_and_can_be_taken_back(self):
        self.edited_and_changed(0, 1)
        window = self.open()
        self.wait(lambda: self.asked, 'asked')
        self.wait(lambda: window.photos[0].grade.exposure == .5, 'applied')
        self.assertEqual(len(self.asked), 1)
        self.assertIn('有 2 張照片的檔案在編輯之後被其他程式改過', self.asked[0])
        self.assertEqual((self.alerts, self.moved), ([], []))
        self.assertEqual([shot.grade.exposure for shot in window.photos], [.5, -.25, 0.])
        self.assertEqual((window.undo_history[-1].title, len(window.undo_history[-1].changes)), ('套用先前的編輯', 2))
        self.assertTrue(all(shot.edited for shot in window.photos[:2]))
        window._undo()
        self.assertEqual([shot.grade.exposure for shot in window.photos], [0., 0., 0.])
        window._redo()
        self.assertEqual([shot.grade.exposure for shot in window.photos], [.5, -.25, 0.])
        window.add_files([str(path) for path in self.paths])
        self.app.processEvents()
        self.assertEqual(len(self.asked), 1)                             # asked once
        self.close(window)
        self.assertEqual(self.stored(0), (.5, set()))                    # stored for the files as they are now
        self.assertEqual(self.stored(1)[0], -.25)
        self.asked.clear()
        window = self.open()                                            # and the next session has nothing to ask
        self.wait(lambda: window.photos[0].grade.exposure == .5, 'read')
        for _ in range(20):
            self.app.processEvents()
        self.assertEqual(self.asked, [])
        self.close(window)

    def test_not_applied_the_record_stays_and_is_asked_about_at_the_next_start(self):
        self.edited_and_changed(0)
        self.answer = False
        window = self.open()
        self.wait(lambda: self.asked, 'asked')
        self.assertIn('有 1 張照片', self.asked[0])
        self.assertEqual([shot.grade.exposure for shot in window.photos], [0., -.25, 0.])
        self.assertEqual(len(window.undo_history), 0)
        self.close(window)
        self.assertEqual(self.stored(0), (None, {str(self.paths[0])}))    # kept as it was
        self.asked.clear()
        window = self.open()
        self.wait(lambda: self.asked, 'asked again')
        self.close(window)

    def test_the_box_and_its_words(self):
        from PySide6.QtWidgets import QMessageBox
        from unittest.mock import patch
        from tone_relay.desktop import MainWindow
        window = MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.folder)
        shown = []

        def choose(box):
            shown.append([button.text() for button in box.buttons()])
            box.chosen = box.buttons()[len(shown) - 1]

        with patch.object(QMessageBox, 'exec', choose), patch.object(QMessageBox, 'clickedButton', lambda box: box.chosen):
            self.assertEqual((window._ask_changed('x'), window._ask_changed('x')), (True, False))
        self.assertEqual(shown[0], ['套用先前的編輯', '不套用'])
        window.close()
        window.deleteLater()
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in ('套用先前的編輯', '不套用', '已套用 2 張照片先前的編輯，可復原。', '先前的編輯和現在的設定相同',
                         '如果只是別的程式改了檔案裡的資訊（例如關鍵字、評分），可以照樣套用。'
                         '照片的內容或尺寸已經不同時，結果可能不對；套用後可以用復原取消。'):
                self.assertNotEqual(i18n.tr(text), text, (language, text))


if __name__ == '__main__':
    unittest.main()
