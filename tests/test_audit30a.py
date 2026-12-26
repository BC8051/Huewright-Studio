"""Audit of 2026-12-26 before 3.0 (worker A): the window as one workspace, and the seams of what was merged in the
two days before. Each class names its case."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def photo(path, level=120, seed=3, size=(300, 400)):
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(max(0, level - 40), level + 40, (*size, 3), dtype=np.uint8)).save(path)
    return path


class Window(unittest.TestCase):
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
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=folder.name, XDG_CONFIG_HOME=folder.name))
        self.alerts, self.raised = [], []
        self.enterContext(patch.object(sys, 'excepthook', lambda kind, error, trace: self.raised.append(error)))
        self.addCleanup(lambda: self.assertEqual(self.raised, []))
        self.enterContext(patch.object(desktop, 'exec_localized', lambda box, *_: None))    # (no box may wait here)
        self.w = self.window()

    def window(self, name='p.ini'):
        w = self.desktop.MainWindow(settings=QSettings(str(self.folder / name), QSettings.Format.IniFormat),
                                    data_dir=self.folder)
        w._alert = lambda title, error: self.alerts.append((title, error))
        w.show()
        self.addCleanup(self.close_window, w)
        return w

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(f'{message}; said meanwhile: {self.alerts}')

    def close_window(self, w):
        if not w.closed:
            w.warm_timer.stop()
            if w.batch_cancel is not None:
                w.batch_cancel.set()
            self.wait(lambda: w.batch_job is None or w.closing, 'the export')
            w.close()
            self.wait(lambda: w.closed, 'closed')
        w.deleteLater()

    def settled(self, w=None):
        w = w or self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def open(self, *names, w=None):
        w = w or self.w
        for index, name in enumerate(names):
            if not (self.folder / name).exists():
                photo(self.folder / name, 60 + 40 * index, seed=index)
        w.add_files([str(self.folder / name) for name in names])
        self.settled(w)


class APanelAskedForInFocusView(Window):
    """Focus view hides the three panels whatever their own settings say. The tab row's buttons, which went with the
    classic workspace, knew that; F6 / F7 / F8, the arrows at the photo's edges and the open tool of the rail went
    by the setting: the first press switched the setting off behind the hidden panel and nothing was seen."""

    def cases(self):
        w = self.w
        return (('F8', w.editor_action.trigger, w.editor_panel), ('right arrow', w.edge_right.click, w.editor_panel),
                ('open rail tool', lambda: w.tool_rail.buttons[w.rail_tool].click(), w.editor_panel),
                ('F7', w.folder_action.trigger, w.folder_panel), ('left arrow', w.edge_left.click, w.folder_panel),
                ('P', w.key_actions['photos_panel'].trigger, w.folder_panel),
                ('F6', w.filmstrip_action.trigger, w.list), ('bottom arrow', w.edge_bottom.click, w.list),
                ('/', w.key_actions['filmstrip'].trigger, w.list))

    def test_the_first_press_brings_the_panel_back(self):
        w = self.w
        self.open('a.png', 'b.png')
        for name, press, panel in self.cases():
            for key in ('folders', 'editor', 'filmstrip'):
                w._set_panel_preference(key, True)
            self.app.processEvents()
            self.assertTrue(panel.isVisible(), name)
            w.focus_action.trigger()
            self.app.processEvents()
            self.assertTrue(w.focus_mode and not panel.isVisible(), name)
            press()
            self.app.processEvents()
            self.assertTrue(panel.isVisible(), name)
            self.assertFalse(w.focus_mode or w.focus_action.isChecked(), name)
            for action in (w.folder_action, w.editor_action, w.filmstrip_action):
                self.assertTrue(action.isChecked(), name)           # (no setting was switched off on the way)

    def test_outside_focus_view_they_still_put_the_panel_away(self):
        w = self.w
        self.open('a.png', 'b.png')
        for name, press, panel in self.cases():
            for key in ('folders', 'editor', 'filmstrip'):
                w._set_panel_preference(key, True)
            self.app.processEvents()
            press()
            self.app.processEvents()
            self.assertFalse(panel.isVisible(), name)
            press()
            self.app.processEvents()
            self.assertTrue(panel.isVisible(), name)


if __name__ == '__main__':
    unittest.main()
