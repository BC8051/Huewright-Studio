"""3.0 (owner, 2026-12-26): the .xmp files a save replaces are kept in one file, and there is a way back to one.
Every save over an existing .xmp left a `<name>.xmp.<eight letters>.bak` beside the photo, which nothing could read
again; a folder filled with them."""
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import adobe, file_dialogs, i18n  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.xmp_history import KEEP, VersionsDialog, XmpHistory  # noqa: E402


def edited(exposure):
    plain = EditSettings()
    return replace(plain, grade=replace(plain.grade, exposure=exposure))


class Kept(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.photos = self.folder / 'photos'
        self.photos.mkdir()
        self.raw = self.photos / 'DSCF0001.RAF'
        self.raw.write_bytes(b'not read here')
        self.xmp = self.photos / 'DSCF0001.xmp'
        self.history = XmpHistory(self.folder / 'data' / 'xmp-history.sqlite3')

    def beside(self):
        return sorted(path.name for path in self.photos.iterdir())

    def test_a_save_keeps_what_it_replaces_and_leaves_no_file_beside_the_photo(self):
        adobe.save_raw_sidecar(self.raw, edited(.1), self.history)
        self.assertEqual((self.history.versions(self.xmp), self.beside()), ([], ['DSCF0001.RAF', 'DSCF0001.xmp']))
        first = self.xmp.read_bytes()
        adobe.save_raw_sidecar(self.raw, edited(.2), self.history)
        second = self.xmp.read_bytes()
        adobe.save_raw_sidecar(self.raw, edited(.3), self.history)
        adobe.save_raw_sidecar(self.raw, edited(.3), self.history)       # nothing new: nothing replaced, nothing kept
        self.assertEqual(self.beside(), ['DSCF0001.RAF', 'DSCF0001.xmp'])
        versions = self.history.versions(self.xmp)
        self.assertEqual([self.history.packet(self.xmp, version.saved) for version in versions], [second, first])
        self.assertEqual([version.size for version in versions], [len(second), len(first)])
        back = adobe.packet_settings(self.history.packet(self.xmp, versions[1].saved))
        self.assertTrue(back.says_the_same(edited(.1)))
        self.assertEqual(self.history.versions(self.photos / 'other.xmp'), [])

    def test_the_ten_newest_of_a_photo_stay_and_the_same_content_is_kept_once(self):
        for index in range(KEEP + 4):
            self.assertTrue(self.history.add(self.xmp, b'<x>%d</x>' % index, moment=1000 + index))
        self.assertFalse(self.history.add(self.xmp, b'<x>%d</x>' % (KEEP + 3), moment=5000))
        self.history.add(self.photos / 'b.xmp', b'<b/>', moment=1)
        versions = self.history.versions(self.xmp)
        self.assertEqual((KEEP, len(versions), versions[0].saved, versions[-1].saved), (10, 10, 1013, 1004))
        self.assertEqual(len(self.history.versions(self.photos / 'b.xmp')), 1)       # each photo has its own ten

    def test_the_bak_files_of_earlier_versions_are_taken_in_and_others_are_left(self):
        adobe.save_raw_sidecar(self.raw, edited(.1))                     # as up to 3.0: no history
        adobe.save_raw_sidecar(self.raw, edited(.2))
        adobe.save_raw_sidecar(self.raw, edited(.3))
        left = [name for name in self.beside() if name.endswith('.bak')]
        self.assertEqual(len(left), 2)
        (self.photos / 'DSCF0001.xmp.bak').write_bytes(b'someone else made this')
        (self.photos / 'DSCF0002.xmp.abcdefgh.bak').write_bytes(b'of another photo')
        self.assertEqual(self.history.take_in(self.xmp), 2)
        self.assertEqual(self.beside(), ['DSCF0001.RAF', 'DSCF0001.xmp', 'DSCF0001.xmp.bak', 'DSCF0002.xmp.abcdefgh.bak'])
        states = [adobe.packet_settings(self.history.packet(self.xmp, version.saved)) for version in self.history.versions(self.xmp)]
        self.assertEqual(sorted(round(state.grade.exposure, 2) for state in states), [.1, .2])
        self.assertEqual(self.history.take_in(self.xmp), 0)

    def test_two_versions_with_one_time_are_two_versions(self):
        # (Windows gave the two .bak files of the test above one time, and the second took the place of the first.)
        for name, content in (('DSCF0001.xmp.aaaaaaaa.bak', b'<first/>'), ('DSCF0001.xmp.bbbbbbbb.bak', b'<second/>')):
            (self.photos / name).write_bytes(content)
            os.utime(self.photos / name, ns=(10**18, 10**18))
        self.xmp.write_bytes(b'<now/>')
        self.assertEqual(self.history.take_in(self.xmp), 2)
        versions = self.history.versions(self.xmp)
        self.assertEqual(sorted(self.history.packet(self.xmp, version.saved) for version in versions), [b'<first/>', b'<second/>'])
        self.assertEqual([version.written for version in versions], [10**18, 10**18])
        self.assertTrue(self.history.add(self.xmp, b'<third/>', moment=versions[0].saved))    # the same moment once more
        self.assertEqual(len(self.history.versions(self.xmp)), 3)

    def test_a_history_that_cannot_keep_the_file_leaves_a_bak_as_before(self):
        adobe.save_raw_sidecar(self.raw, edited(.1), self.history)
        first = self.xmp.read_bytes()
        with patch.object(XmpHistory, 'add', side_effect=sqlite3.OperationalError('database or disk is full')):
            adobe.save_raw_sidecar(self.raw, edited(.2), self.history)
        kept, = [path for path in self.photos.iterdir() if path.name.endswith('.bak')]
        self.assertEqual(kept.read_bytes(), first)                       # never replaced without a copy
        self.assertTrue(adobe.packet_settings(self.xmp.read_bytes()).says_the_same(edited(.2)))


class Window(unittest.TestCase):
    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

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
        Image.fromarray(np.random.default_rng(3).integers(40, 215, (300, 400, 3), dtype=np.uint8)).save(self.folder / 'a.jpg')
        # A JPEG stands for the RAW (no camera file in the repository): the window is told that .jpg has sidecars.
        self.enterContext(patch.object(desktop, 'RAW_EXTS', desktop.RAW_EXTS | {'.jpg'}))
        self.enterContext(patch.object(adobe, 'RAW_EXTS', adobe.RAW_EXTS | {'.jpg'}))
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=str(self.folder / 'data'))
        self.alerts = []
        self.w._alert = lambda title, text: self.alerts.append((title, text))
        self.w.show()
        self.addCleanup(self.close_window)
        self.w.add_files([str(self.folder / 'a.jpg')])
        self.settled()
        self.shown = []

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and not w.preview_running
                           and w.last_preview == w.preview_revision and w.preview_pixels is not None), 'settled preview')

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def expose(self, value):
        self.w._change_photo('曝光', grade=replace(self.w.current.grade, exposure=value))
        self.settled()

    def save_xmp(self):
        self.w._save_selected_sidecars()
        self.wait(lambda: self.w.export_job is None, 'xmp saved')

    def answer(self, row, export=False, accept=True):
        """What the user does in the window of versions."""
        def run(dialog):
            self.shown.append([dialog.list.item(index).text() for index in range(dialog.list.count())])
            dialog.list.setCurrentRow(row)
            dialog.export = export
            return VersionsDialog.DialogCode.Accepted if accept else VersionsDialog.DialogCode.Rejected
        return patch.object(VersionsDialog, 'exec', run)

    def test_the_way_back_to_an_earlier_version_can_be_undone(self):
        w = self.w
        w._xmp_versions()
        self.assertIn('沒有較早的 XMP 版本', w.status.text())             # nothing kept yet: said, no window
        for value in (.1, .2, .3):
            self.expose(value)
            self.save_xmp()
        self.assertEqual(sorted(path.name for path in self.folder.iterdir() if path.is_file()), ['a.jpg', 'a.xmp', 'p.ini'])
        count = len(w.undo_history)
        with self.answer(1):                                            # the older of the two kept (.1)
            w._xmp_versions()
        self.settled()
        self.assertEqual(len(self.shown[0]), 2)
        self.assertRegex(self.shown[0][0], r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d   ·   \d+ KB$')
        self.assertEqual((round(w.current.grade.exposure, 2), len(w.undo_history), w.undo_history[-1].title),
                         (.1, count + 1, '套用較早的 XMP 版本'))
        w._undo()
        self.settled()
        self.assertEqual(round(w.current.grade.exposure, 2), .3)
        with self.answer(0, accept=False):                              # closed: nothing happens
            w._xmp_versions()
        self.assertEqual((round(w.current.grade.exposure, 2), len(w.undo_history)), (.3, count))
        self.assertEqual(self.alerts, [])

    def test_a_version_can_be_written_to_a_file_of_its_own(self):
        w = self.w
        for value in (.1, .2):
            self.expose(value)
            self.save_xmp()
        target = self.folder / 'out' / 'earlier.xmp'
        target.parent.mkdir()
        with self.answer(0, export=True), patch.object(file_dialogs, 'getSaveFileName', return_value=(str(target), '')) as asked:
            w._xmp_versions()
        self.assertRegex(Path(asked.call_args.args[2]).name, r'^a_\d{8}-\d{6}\.xmp$')
        self.assertTrue(adobe.packet_settings(target.read_bytes()).says_the_same(
            replace(EditSettings.from_edit(w.current), grade=replace(w.current.grade, exposure=.1))))
        self.assertEqual(round(w.current.grade.exposure, 2), .2)        # the photo is as it was

    def test_the_words_have_their_languages(self):
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for text in ('較早的 XMP 版本…', '較早的 XMP 版本', '套用這個版本的設定', '另存為 XMP 檔…', '這張照片沒有較早的 XMP 版本',
                         '已套用較早的 XMP 版本，可復原。', '已另存「a.xmp」', '這個版本和現在的設定相同',
                         '這些是儲存 XMP 時被取代的版本，最新的在最上面。套用後可以用復原取消。',
                         '這個版本裡沒有可以套用的設定。可以用「另存為 XMP 檔…」取回檔案本身。'):
                self.assertNotEqual(i18n.tr(text), text, (language, text))


if __name__ == '__main__':
    unittest.main()
