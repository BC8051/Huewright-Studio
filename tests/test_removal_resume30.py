"""3.0 audit (2026-12-26): an object removal that another photo interrupted is offered again.

Changing the photo while LaMa computes stops that repair (the next photo's preview uses the same single thread and
would wait behind it for up to two minutes). The selection and the request were dropped without a word; back on
the photo, the panel now says so and one button asks for the same repair again."""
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

from tone_relay.desktop import MainWindow  # noqa: E402


class Interrupted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, ready, what):
        deadline = monotonic() + 120
        while not ready() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.005)
        self.assertTrue(ready(), what)
        self.app.processEvents()

    def settle(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and w.last_preview == w.preview_revision and not w.preview_running), 'settled preview')

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        paths = []
        for index in range(2):
            pixels = np.full((240, 360, 3), 120 + 40 * index, np.uint8)
            pixels[100:130, 160:200] = 20
            paths.append(self.root / f'photo{index}.png')
            Image.fromarray(pixels).save(paths[-1])
        self.w = MainWindow(settings=QSettings(str(self.root / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.root)
        self.addCleanup(self.close_window)
        self.p = self.w.removal
        self.requests = []
        # LaMa itself is not needed: the request is taken and never answered, as during a long repair.
        self.w._prepare_repair = lambda *request: self.requests.append(request)
        self.w.show()
        self.w.add_files([str(path) for path in paths])
        self.settle()
        self.w._change_page(5)
        self.app.processEvents()

    def close_window(self):
        self.w.close()
        self.wait(lambda: not self.w.jobs and not self.w.isVisible(), 'closed')
        self.w.deleteLater()

    def show(self, row):
        self.w.list.setCurrentRow(row)
        self.wait(lambda: self.w.current is self.w.photos[row], 'photo shown')
        self.settle()

    def ask(self):
        p = self.p
        p.tabs.setCurrentIndex(0)
        p.changes[100:130, 160:200] = 1
        p._refresh()
        self.assertTrue(p.apply.isEnabled())
        p._commit()
        self.assertTrue(p.repairing)
        return self.requests[-1]

    def test_back_on_the_photo_the_repair_is_offered_again(self):
        p = self.p
        self.assertTrue(p.resume.isHidden())
        title, strokes, stop, _, _ = self.ask()
        self.show(1)
        self.assertTrue(stop.is_set())              # stopped, so that this photo's preview does not wait
        self.assertFalse(p.repairing)
        self.assertTrue(p.resume.isHidden())        # nothing to offer on another photo
        self.assertEqual(self.w.photos[0].strokes, ())
        self.show(0)
        self.assertFalse(p.resume.isHidden())
        self.assertIn('還沒有套用', p.message.text())
        p.resume.click()
        self.assertEqual(len(self.requests), 2)
        again = self.requests[-1]
        self.assertEqual((again[0], again[1]), (title, strokes))
        self.assertFalse(again[2].is_set())
        self.assertTrue(p.resume.isHidden())
        again[3](None)                              # the repair is done: nothing is offered any more
        self.show(1)
        self.show(0)
        self.assertTrue(p.resume.isHidden())

    def test_the_users_own_stop_and_a_changed_photo_offer_nothing(self):
        p = self.p
        self.ask()
        p._stop()
        self.show(1)
        self.show(0)
        self.assertTrue(p.resume.isHidden())
        _, strokes, _, _, _ = self.ask()
        self.show(1)
        self.w.photos[0].strokes = strokes[:-1] + (strokes[-1], strokes[-1])       # edited meanwhile (a paste)
        self.show(0)
        self.assertTrue(p.resume.isHidden())

    def test_the_words_have_their_languages(self):
        import json
        from tone_relay import i18n
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for language in ('en', 'zh-Hans'):
            for text in ('再修復一次', '這張照片的修復在換照片時取消了，還沒有套用。'):
                self.assertIn(text, catalog[language])


if __name__ == '__main__':
    unittest.main()
