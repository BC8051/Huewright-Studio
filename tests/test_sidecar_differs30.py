"""3.0 (owner, 2026-12-26): the .xmp beside a RAW that was stored after the catalog's settings and says something
else (edited and saved on another computer) is said, with the choice of which to keep. The catalog's settings were
shown without a word; Lightroom marks such a photo as changed outside."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import adobe, i18n  # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore, file_signature  # noqa: E402


def edited(**grade):
    plain = EditSettings()
    return replace(plain, tone=40, grade=replace(plain.grade, **(grade or {'exposure': .4, 'contrast': .2})))


class Sidecar(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.raw = self.folder / 'DSCF0001.RAF'
        self.raw.write_bytes(b'not read here')

    def test_a_later_one_of_ours_is_read_and_an_earlier_one_is_not(self):
        state = edited()
        adobe.save_raw_sidecar(self.raw, state)
        written = (self.folder / 'DSCF0001.xmp').stat().st_mtime_ns
        self.assertTrue(state.says_the_same(adobe.later_sidecar_settings(self.raw, written - 10 * 10**9)))   # whole
        self.assertFalse(state.says_the_same(edited(exposure=.5)) or state.says_the_same(None))
        self.assertIsNone(adobe.later_sidecar_settings(self.raw, written + 10**9))                   # the catalog is later
        self.assertIsNone(adobe.later_sidecar_settings(self.raw, written - 10**9))                   # (within two seconds)
        self.assertIsNone(adobe.later_sidecar_settings(self.raw, None))                              # no record here
        self.assertIsNone(adobe.later_sidecar_settings(self.folder / 'none.RAF', 0))
        self.assertIsNone(adobe.later_sidecar_settings(self.folder / 'a.jpg', 0))

    def test_an_xmp_of_another_program_is_not_taken_for_ours(self):
        (self.folder / 'DSCF0001.xmp').write_text(
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:Exposure2012="+1.00"/>'
            '</rdf:RDF></x:xmpmeta>', encoding='utf-8')
        self.assertIsNone(adobe.later_sidecar_settings(self.raw, 0))
        (self.folder / 'DSCF0001.xmp').write_bytes(b'<broken')
        self.assertIsNone(adobe.later_sidecar_settings(self.raw, 0))

    def test_the_catalog_says_when_it_stored_a_photo(self):
        photo = self.folder / 'a.jpg'
        photo.write_bytes(b'x' * 50)
        store = EditStore(self.folder / 'catalog.sqlite3')
        before = time_ns()
        store.save_many([(photo, file_signature(photo), before, edited())])
        store.read_many([photo])
        self.assertEqual(store.saved_at[photo], before)


class Window(unittest.TestCase):
    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and not w.preview_running
                           and w.last_preview == w.preview_revision and w.preview_pixels is not None), 'settled preview')

    def setUp(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        import tone_relay.desktop as desktop
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.asked = []
        self.answer = True
        self.enterContext(patch.object(type(self.w), '_ask_sidecar',
                                       lambda window, shot: (self.asked.append(shot.path.name), self.answer)[1]))
        self.w.show()
        self.addCleanup(self.close_window)
        rng = np.random.default_rng(3)
        Image.fromarray(rng.integers(40, 215, (300, 400, 3), dtype=np.uint8)).save(self.folder / 'a.jpg')
        self.w.add_files([str(self.folder / 'a.jpg')])
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def test_the_settings_of_the_xmp_are_taken_and_can_be_taken_back(self):
        w, shot = self.w, self.w.current
        here = EditSettings.from_edit(shot)
        outside = edited(exposure=.7)
        w.sidecar_differs[shot] = outside
        count = len(w.undo_history)
        w._tell_sidecar(shot)
        self.settled()
        self.assertEqual((self.asked, len(w.undo_history)), (['a.jpg'], count + 1))
        self.assertTrue(outside.says_the_same(EditSettings.from_edit(shot)))
        w._undo()
        self.settled()
        self.assertTrue(here.says_the_same(EditSettings.from_edit(shot)))
        w._tell_sidecar(shot)                                       # once: nothing is asked a second time
        self.assertEqual(self.asked, ['a.jpg'])

    def test_kept_as_it_is_here_the_photo_is_stored_again(self):
        w, shot = self.w, self.w.current
        here = EditSettings.from_edit(shot)
        self.answer = False
        w.sidecar_differs[shot] = edited(exposure=.7)
        w.pending_saves.clear()
        w._tell_sidecar(shot)
        self.assertEqual(self.asked, ['a.jpg'])
        self.assertTrue(here.says_the_same(EditSettings.from_edit(shot)))
        self.assertIn(shot.path, w.pending_saves)                   # (later than the .xmp: not asked at the next start)

    def test_nothing_is_asked_when_both_say_the_same_or_the_photo_is_not_shown(self):
        w, shot = self.w, self.w.current
        w.sidecar_differs[shot] = EditSettings.from_edit(shot)
        w._tell_sidecar(shot)
        w.sidecar_differs[shot] = edited()
        w._set_gallery(True)
        w._tell_sidecar(shot)
        self.assertEqual(self.asked, [])
        self.assertIn(shot, w.sidecar_differs)                      # said when it is shown
        w._set_gallery(False)
        self.wait(lambda: self.asked, 'asked when the photo is shown again', 30)

    def test_the_words_have_their_languages(self):
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in ('照片的 XMP 和這裡的編輯不同', '「a.RAF」旁邊的 XMP 是在這裡的編輯之後儲存的，內容不同。',
                         '可能是在另一台電腦上修改後存的。目前顯示的是這台電腦上的編輯。', '改用 XMP 的設定', '保留這裡的編輯',
                         '已改用 XMP 的設定，可復原。'):
                self.assertNotEqual(i18n.tr(text), text, (language, text))


if __name__ == '__main__':
    unittest.main()
