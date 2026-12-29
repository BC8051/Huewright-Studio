"""3.0 audit (2026-12-26): renamed photos that cannot be told apart are said.

Two frames of a burst have one size and, on a memory card, one time (uncompressed RAW). Renamed, neither can be
matched to its earlier edits with certainty, so nothing is applied; until now nothing was said either (the count
was only part of the question that is asked when another photo was recognised)."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from test_moved28 import photo  # noqa: E402


class Burst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.photos = self.folder / 'photos'
        self.said = []

    def wait(self, predicate, message, seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def window(self, choice=None):
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        if choice:
            settings.setValue('catalog/moved', choice)
        w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder))
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()

        def reply():
            box = self.app.activeModalWidget()
            if isinstance(box, QMessageBox) and box.parent() is w:
                self.said.append((box.text(), box.informativeText(), [button.text() for button in box.buttons()]))
                box.buttons()[0].click()
        timer = QTimer(w)
        timer.timeout.connect(reply)
        timer.start(30)
        self.addCleanup(self.close, w)
        return w

    def close(self, w):
        if w.isVisible():
            w.close()
            self.wait(lambda: not w.isVisible(), 'closed')

    def settled(self, w):
        self.wait(lambda: not w.jobs and not w.preview_running, 'settled')
        end = monotonic() + .3
        while monotonic() < end:
            self.app.processEvents()

    def edit_one_of_a_burst(self):
        first = photo(self.photos / '1.jpg', 1, 10**18)
        shutil.copy2(first, self.photos / '2.jpg')               # one size and one time
        photo(self.photos / 'other.jpg', 5, 10**18 + 7 * 10**9)
        w = self.window()
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 3, 'folder')
        w.list.setCurrentRow([shot.path.name for shot in w.photos].index('1.jpg'))
        w._set_gallery(False)
        self.wait(lambda: w.current is not None and w.current.photo is not None, 'the photo')
        self.settled(w)
        w._change_photo('曝光度', grade=replace(w.current.grade, exposure=.6))
        self.settled(w)
        self.close(w)
        self.assertEqual(self.said, [])
        (self.photos / '1.jpg').rename(self.photos / 'A.jpg')
        (self.photos / '2.jpg').rename(self.photos / 'B.jpg')

    def test_said_once_and_nothing_is_applied(self):
        for choice in ('ask', 'always'):
            with self.subTest(choice=choice):
                self.said.clear()
                shutil.rmtree(self.photos, ignore_errors=True)
                (self.folder / 'p.ini').unlink(missing_ok=True)
                (self.folder / 'xmp-written.sqlite3').unlink(missing_ok=True)       # (3.1; the files went with the folder)
                self.edit_one_of_a_burst()
                w = self.window(choice)
                w.browse_folder(self.photos)
                self.wait(lambda: self.said, 'the notice')
                self.settled(w)
                (text, more, buttons), = self.said
                self.assertIn('有 2 張照片無法確定', text)
                self.assertIn('改回原來的名稱', more)
                self.assertEqual(buttons, ['知道了'])
                self.assertEqual({shot.path.name: shot.grade.exposure for shot in w.photos},
                                 {'A.jpg': 0., 'B.jpg': 0., 'other.jpg': 0.})
                w.browse_folder(self.photos)                    # the same folder again in this session: not again
                self.settled(w)
                self.assertEqual(len(self.said), 1)
                self.close(w)
                (self.photos / 'A.jpg').rename(self.photos / '1.jpg')      # the former name: the edit is back
                w = self.window(choice)
                w.browse_folder(self.photos)
                self.wait(lambda: len(w.photos) == 3, 'folder')
                self.settled(w)
                self.assertEqual({shot.path.name: shot.grade.exposure for shot in w.photos}['1.jpg'], .6)
                self.close(w)

    def test_the_words_have_their_languages(self):
        import json
        from tone_relay import i18n
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        i18n.set_language('en')
        self.assertNotRegex(i18n.tr('有 2 張照片無法確定是之前編輯過的哪一張，之前的編輯沒有套用。'), '[\u3400-\u9fff]')
        for language in ('en', 'zh-Hans'):
            self.assertIn('知道了', catalog[language])
            self.assertTrue(any(key.startswith('這些照片的檔案大小和時間與另一張完全相同') for key in catalog[language]))


if __name__ == '__main__':
    unittest.main()
