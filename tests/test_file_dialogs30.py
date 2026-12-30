"""3.0 (owner, 2026-12-26): the program's own file window in place of the system's, as a setting (shown on Windows).
The system's window runs the extensions other software has put into the file explorer inside the program; a
tester's program ended while it was open. With the setting on the window is Qt's, its icons and those of the folder
list are drawn by the program, and its words are in the language of the interface."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QAbstractEventDispatcher, QFileInfo, QSettings, QThread, QTimer, Qt  # noqa: E402
from PySide6.QtGui import QAbstractFileIconProvider  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QLineEdit, QMessageBox, QPushButton  # noqa: E402

from tone_relay import file_dialogs, i18n  # noqa: E402


class Dialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for name in ('a.png', 'b.png'):
            (self.folder / name).write_bytes(b'x')
        (self.folder / 'inner').mkdir()
        self.addCleanup(file_dialogs.set_own, False)
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.seen = []
        # A timer that is started again while the window is being shown is now and then forgotten by the loop (glib) until something else
        # wakes it: a hand on the mouse, or nobody, for ever (once in 1500 times here, with eight processes beside each other).
        stop, loop = Event(), QAbstractEventDispatcher.instance()

        def wake():
            while not stop.wait(.1):
                loop.wakeUp()
        waker = Thread(target=wake, daemon=True)
        waker.start()
        self.addCleanup(waker.join)
        self.addCleanup(stop.set)

    def answer(self, act):
        """`act(dialog)` once the own window is open; it must end it."""
        def look():
            dialog = QApplication.activeModalWidget()
            if not isinstance(dialog, QFileDialog) or not QThread.currentThread().loopLevel():     # (before `exec` waits, an answer is lost)
                self.timer.start(5)
                return
            self.seen.append(dict(native=not dialog.testOption(QFileDialog.Option.DontUseNativeDialog),
                                  icons=type(dialog.iconProvider()).__name__,
                                  labels=[label.text() for label in dialog.findChildren(QLabel)],
                                  buttons=[button.text() for button in dialog.findChildren(QPushButton)],
                                  title=dialog.windowTitle(), mode=dialog.fileMode(), accept=dialog.acceptMode()))
            act(dialog)
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(look)
        self.timer.start(5)

    def test_off_the_systems_window_is_asked_as_before(self):
        self.assertFalse(file_dialogs.own())
        with patch.object(QFileDialog, 'getOpenFileNames', return_value=(['x'], 'f')) as several, \
                patch.object(QFileDialog, 'getOpenFileName', return_value=('y', 'f')) as one, \
                patch.object(QFileDialog, 'getSaveFileName', return_value=('z', 'f')) as save, \
                patch.object(QFileDialog, 'getExistingDirectory', return_value='d') as folder:
            self.assertEqual(file_dialogs.getOpenFileNames(None, 't', 's', 'f'), (['x'], 'f'))
            self.assertEqual(file_dialogs.getOpenFileName(None, 't'), ('y', 'f'))
            self.assertEqual(file_dialogs.getSaveFileName(None, 't', 'n.png', 'PNG (*.png)'), ('z', 'f'))
            self.assertEqual(file_dialogs.getExistingDirectory(None, 't', 's'), 'd')
        several.assert_called_once_with(None, 't', 's', 'f')
        one.assert_called_once_with(None, 't', '', '')
        save.assert_called_once_with(None, 't', 'n.png', 'PNG (*.png)')
        folder.assert_called_once_with(None, 't', 's')

    def test_on_the_window_is_qts_with_drawn_icons_and_the_same_answers(self):
        file_dialogs.set_own(True)
        self.assertTrue(self.app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs))   # (the colour window)
        with patch.object(QFileDialog, 'getOpenFileNames', side_effect=AssertionError('the system was asked')), \
                patch.object(QFileDialog, 'getExistingDirectory', side_effect=AssertionError('the system was asked')):
            def both(dialog):
                # (Typed, not `selectFile`: that leaves the field as it is once it has the focus, and the window then waits for a name
                # for ever. On the hosts it had, runs 52738331987 and 52766819549.)
                dialog.findChild(QLineEdit).setText('a.png')
                dialog.accept()
            self.answer(both)
            names, chosen = file_dialogs.getOpenFileNames(None, '選擇來源照片', str(self.folder), 'PNG (*.png)')
            self.assertEqual(([Path(name).name for name in names], chosen), (['a.png'], 'PNG (*.png)'))
            self.answer(lambda dialog: dialog.reject())
            self.assertEqual(file_dialogs.getOpenFileName(None, 't', str(self.folder)), ('', ''))
            self.answer(lambda dialog: dialog.accept())
            self.assertEqual(Path(file_dialogs.getExistingDirectory(None, 't', str(self.folder / 'inner'))).name, 'inner')
            self.answer(lambda dialog: dialog.accept())
            name, _ = file_dialogs.getSaveFileName(None, 't', str(self.folder / 'new_cutout.png'), 'PNG (*.png)')
            self.assertEqual(Path(name).name, 'new_cutout.png')
        self.assertEqual(len(self.seen), 4)
        for seen in self.seen:
            self.assertEqual((seen['native'], seen['icons']), (False, 'DrawnIcons'))
        self.assertEqual(self.seen[0]['title'], '選擇來源照片')
        self.assertEqual([seen['mode'] for seen in self.seen],
                         [QFileDialog.FileMode.ExistingFiles, QFileDialog.FileMode.ExistingFile,
                          QFileDialog.FileMode.Directory, QFileDialog.FileMode.AnyFile])
        self.assertEqual(self.seen[3]['accept'], QFileDialog.AcceptMode.AcceptSave)
        file_dialogs.set_own(False)
        self.assertFalse(self.app.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs))

    def test_a_name_typed_without_its_ending_gets_it_and_a_file_there_is_asked_about(self):
        file_dialogs.set_own(True)

        def typed(name):
            def answer(dialog):
                dialog.findChild(QLineEdit).setText(name)
                dialog.accept()
            return answer
        self.answer(typed('typed'))
        name, _ = file_dialogs.getSaveFileName(None, 't', str(self.folder / 'x.xmp'), 'XMP (*.xmp)')
        self.assertEqual(Path(name).name, 'typed.xmp')
        asked = []

        def over(dialog):                                   # a.png is there: Qt asks, and hears no
            def no():
                box = QApplication.activeModalWidget()
                if not isinstance(box, QMessageBox):
                    self.timer.singleShot(5, no)
                    return
                asked.append(box.text())
                box.button(QMessageBox.StandardButton.No).click()
            self.timer.singleShot(5, no)
            typed('a')(dialog)
            dialog.reject()
        self.answer(over)
        self.assertEqual(file_dialogs.getSaveFileName(None, 't', str(self.folder / 'x.png'), 'PNG (*.png)'), ('', ''))
        self.assertEqual(len(asked), 1)
        self.assertIn('a.png', asked[0])

    def test_its_words_are_in_the_language_of_the_interface_and_only_its_own(self):
        from PySide6.QtCore import QCoreApplication
        file_dialogs.set_own(True)
        said = {}
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            i18n.set_language(language)
            self.answer(lambda dialog: dialog.reject())
            file_dialogs.getOpenFileName(None, 't', str(self.folder))
            said[language] = self.seen[-1]['labels'][0], tuple(sorted(self.seen[-1]['buttons']))
            # (and afterwards Qt's words are what they were: nothing else of the program is translated by them)
            self.assertEqual(QCoreApplication.translate('QFileDialog', 'Look in:'), 'Look in:')
        self.assertEqual(said['en'][0], 'Look in:')
        self.assertIn('Cancel', said['en'][1])
        self.assertIn('取消', said['zh-Hant'][1])
        self.assertEqual(len({words for words in said.values()}), 3, said)

    def test_the_icons_are_drawn_here(self):
        icons = file_dialogs.DrawnIcons()
        kinds = QAbstractFileIconProvider.IconType
        folder, sheet = icons.icon(QFileInfo(str(self.folder))), icons.icon(QFileInfo(str(self.folder / 'a.png')))
        self.assertFalse(folder.isNull() or sheet.isNull())
        self.assertEqual(folder.cacheKey(), icons.icon(kinds.Folder).cacheKey())     # one drawing each, kept
        self.assertEqual(sheet.cacheKey(), icons.icon(kinds.File).cacheKey())
        self.assertNotEqual(folder.cacheKey(), sheet.cacheKey())
        self.assertFalse(icons.icon(kinds.Computer).isNull())
        self.assertEqual(sorted(size.width() for size in folder.availableSizes()), [16, 32])


class Window(unittest.TestCase):
    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.addCleanup(file_dialogs.set_own, False)
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)

    def open(self):
        window = self.desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                         data_dir=str(self.folder))
        window.show()
        return window

    def close(self, window):
        window.warm_timer.stop()
        end = monotonic() + 60
        window.close()
        while window.isVisible() and monotonic() < end:
            self.app.processEvents()
            sleep(.004)
        window.deleteLater()

    def test_the_setting_is_kept_and_the_folder_list_draws_its_own_icons(self):
        window = self.open()
        action = window.own_dialogs_action
        self.assertEqual(action.isVisible(), os.name == 'nt')                # shown where the reports come from
        self.assertFalse(action.isChecked() or file_dialogs.own())
        system = window.folder_model.iconProvider()
        self.assertNotIsInstance(system, file_dialogs.DrawnIcons)
        action.trigger()
        self.assertTrue(action.isChecked() and file_dialogs.own())
        self.assertIsInstance(window.folder_model.iconProvider(), file_dialogs.DrawnIcons)
        with patch.object(file_dialogs, '_ask', return_value=([], '')) as asked, \
                patch.object(QFileDialog, 'getOpenFileNames', side_effect=AssertionError('the system was asked')):
            window.open_photos()
            window.open_folder()
            window.open_reference()
        self.assertEqual(asked.call_count, 3)
        self.close(window)
        file_dialogs.set_own(False)
        window = self.open()                                                 # the next start
        self.assertTrue(window.own_dialogs_action.isChecked() and file_dialogs.own())
        self.assertIsInstance(window.folder_model.iconProvider(), file_dialogs.DrawnIcons)
        window.own_dialogs_action.trigger()
        self.assertFalse(file_dialogs.own())
        self.assertNotIsInstance(window.folder_model.iconProvider(), file_dialogs.DrawnIcons)
        self.close(window)
        window = self.open()
        self.assertFalse(window.own_dialogs_action.isChecked() or file_dialogs.own())
        self.close(window)

    def test_the_words_have_their_languages(self):
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in ('使用 Huewright 自己的檔案視窗', '已改用 Huewright 自己的檔案視窗', '已改回系統的檔案視窗'):
                self.assertNotEqual(i18n.tr(text), text, (language, text))


if __name__ == '__main__':
    unittest.main()
