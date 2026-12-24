"""Studio 2.5 (2026-12-22): 運算 › 富士 RAW 快速顯影, the visible switch for the one-pass X-Trans develop.

The owner looked for the switch in the application; until then it was an environment variable only. Since 2.8
(owner decision 2026-12-24) it is on unless switched off, remembered, and takes effect for the next full-size develop
(the 100 % view, export, batch).
"""
import os
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import libraw_threads as L  # noqa: E402

KEY = 'TONERELAY_XTRANS_PASSES'


class Switch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.saved = os.environ.pop(KEY, None)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.addCleanup(self.restore)

    def restore(self):
        os.environ.pop(KEY, None)
        if self.saved is not None:
            os.environ[KEY] = self.saved

    def window(self):
        from tone_relay.desktop import MainWindow
        settings = QSettings(os.path.join(self.folder, 'preferences.ini'), QSettings.Format.IniFormat)
        w = MainWindow(settings=settings, data_dir=self.folder)
        w.show()
        self.addCleanup(self.close, w)
        return w

    def close(self, w):
        w._save_catalog()
        end = monotonic() + 60
        while monotonic() < end and (w.pending_saves or w.jobs or w.thumbnail_running):
            self.app.processEvents()
            sleep(.004)
        w.close()
        w.deleteLater()
        self.app.processEvents()

    def test_it_is_on_until_switched_off(self):
        w = self.window()
        self.assertTrue(w.xtrans_fast_action.isChecked())
        self.assertNotIn(KEY, os.environ)
        self.assertEqual(L.xtrans_passes(), 1)
        self.assertTrue(w.settings.value('raw/xtrans_one_pass', True, type=bool))

    def test_what_a_trial_build_stored_is_not_read(self):
        settings = QSettings(os.path.join(self.folder, 'preferences.ini'), QSettings.Format.IniFormat)
        settings.setValue('raw/xtrans_fast', False)
        settings.sync()
        w = self.window()
        self.assertTrue(w.xtrans_fast_action.isChecked())
        self.assertEqual(L.xtrans_passes(), 1)

    def test_switching_it_changes_the_develop_and_drops_full_size_frames(self):
        w = self.window()
        w.full_frames = {'stale': object()}
        w.xtrans_fast_action.trigger()
        self.assertFalse(w.xtrans_fast_action.isChecked())
        self.assertEqual(os.environ.get(KEY), '3')
        self.assertEqual(L.xtrans_passes(), 3)
        self.assertFalse(w.settings.value('raw/xtrans_one_pass', True, type=bool))
        self.assertEqual(w.full_frames, {})
        w.full_frames = {'stale': object()}
        w.xtrans_fast_action.trigger()
        self.assertTrue(w.xtrans_fast_action.isChecked())
        self.assertNotIn(KEY, os.environ)
        self.assertEqual(L.xtrans_passes(), 1)
        self.assertTrue(w.settings.value('raw/xtrans_one_pass', False, type=bool))
        self.assertEqual(w.full_frames, {})

    def test_an_open_photo_is_shown_again(self):
        import numpy as np
        from PIL import Image
        w = self.window()
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        path = os.path.join(self.folder, 'photo.png')
        Image.fromarray(np.full((240, 360, 3), 120, np.uint8)).save(path)
        w.add_files([path])

        def shown():
            return (w.current is not None and w.preview_pixels is not None and not w.preview_running
                    and w.last_preview == w.preview_revision and w.stage_stack.currentWidget() is w.canvas)

        def wait():
            end = monotonic() + 90
            while monotonic() < end:
                self.app.processEvents()
                if shown():
                    return
                sleep(.004)
            self.fail('the photo did not come back')

        wait()
        w.xtrans_fast_action.trigger()
        wait()
        self.assertFalse(w.preview_failed, w.status.text())
        self.assertIs(w.current, w.photos[0])

    def test_it_is_remembered_by_the_next_window(self):
        first = self.window()
        first.xtrans_fast_action.trigger()
        first.settings.sync()
        os.environ.pop(KEY, None)
        second = self.window()
        self.assertEqual(os.environ.get(KEY), '3')
        self.assertFalse(second.xtrans_fast_action.isChecked())

    def test_a_value_set_outside_the_application_shows_as_off(self):
        os.environ[KEY] = '3'
        w = self.window()
        self.assertFalse(w.xtrans_fast_action.isChecked())


class TimingLines(unittest.TestCase):
    """The session log gets one line for work that can only be timed on the owner's machine."""

    def test_a_line_is_written_to_the_session_log_and_never_fails(self):
        import io
        from tone_relay import desktop
        saved = desktop._crash_file
        try:
            desktop._crash_file = stream = io.StringIO()
            desktop._perf('sharp view: develop 1.00 s')
            self.assertRegex(stream.getvalue(), r'^\d\d:\d\d:\d\d perf sharp view: develop 1\.00 s\n$')
            stream.close()
            desktop._perf('after the file was closed')
            desktop._crash_file = None
            desktop._perf('without a log file')
        finally:
            desktop._crash_file = saved


if __name__ == '__main__':
    unittest.main()
