"""Studio 2.8: found by the stability round of 2026-12-25 (hangs, lost edits, shutdown). Each class names its case."""
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import edit_state  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature  # noqa: E402


def photo(path, level=120, size=(480, 320)):
    noise = np.random.default_rng(level).integers(level - 40, level + 40, (size[1], size[0], 3), dtype=np.uint8)
    Image.fromarray(noise).save(path)
    return path


def exposed(value):
    return EditSettings(grade=replace(Color(), exposure=value))


class ClockSetBack(unittest.TestCase):
    """The catalog dropped every change made after the clock had been set back, until it passed its former time."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = EditStore(Path(folder.name) / 'c.sqlite3')
        self.path = photo(Path(folder.name) / 'a.jpg')
        self.signature = file_signature(self.path)

    def save(self, revision, value):
        mark = CatalogMark(rating=round(value), flag=1)
        self.store.save_many([(self.path, self.signature, revision, exposed(value))],
                             marks=[(self.path, self.signature, revision, mark)])

    def stored(self):
        return (self.store.read_many([self.path])[self.path].grade.exposure,
                self.store.read_marks([self.path])[self.path].rating)

    def test_a_change_after_the_clock_was_set_back_is_kept(self):
        now = time_ns()
        self.save(now, 1.)
        with patch.object(edit_state, 'time_ns', lambda: now - 3600 * 10**9, create=True):
            self.save(now - 3600 * 10**9, 2.)
        self.assertEqual(self.stored(), (2., 2))

    def test_an_older_save_that_comes_late_still_loses(self):
        now = time_ns()
        self.save(now - 1000, 1.)
        self.save(now - 2000, 2.)
        self.assertEqual(self.stored(), (1., 1))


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
        self.folder = Path(folder.name)
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=folder.name, XDG_CONFIG_HOME=folder.name))
        self.alerts, self.raised = [], []
        self.enterContext(patch.object(sys, 'excepthook', lambda kind, error, trace: self.raised.append(error)))
        self.addCleanup(lambda: self.assertEqual(self.raised, []))
        self.w = self.window()

    def window(self):
        w = self.desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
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
        self.fail(message)

    def close_window(self, w):
        if not w.closed:
            w.warm_timer.stop()
            w.close()
            self.wait(lambda: w.closed, 'closed')
        w.deleteLater()

    def settled(self, w=None):
        w = w or self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def open(self, *names, w=None):
        w = w or self.w
        paths = [photo(self.folder / name, 60 + 40 * index) for index, name in enumerate(names)
                 if not (self.folder / name).exists()]
        w.add_files([str(self.folder / name) for name in names])
        self.settled(w)
        return paths

    def expose(self, value, w=None):
        w = w or self.w
        self.assertTrue(w._change_photo('曝光', grade=replace(w.current.grade, exposure=value)))
        w._queue_preview()

    def saved(self, w=None):
        w = w or self.w
        self.wait(lambda: not w.save_timer.isActive() and not w.save_jobs, 'catalog save')

    def lock(self):
        """Another program holds the catalog's lock."""
        other = sqlite3.connect(self.folder / 'photo-edits.sqlite3', isolation_level=None)
        other.execute('BEGIN EXCLUSIVE')
        self.addCleanup(other.close)
        return other

    def stored(self, name):
        path = self.folder / name
        store = EditStore(self.folder / 'photo-edits.sqlite3')
        edits = store.read_many([path])
        return edits[path].grade.exposure if path in edits else None, store.read_marks([path]).get(path, CatalogMark())


class LiveFrameAfterTheDrag(Window):
    """A drag whose frame had no plan (nothing prepared to draw it from) and that ended before the frame came:
    `complete` read a variable that did not exist."""

    def test_a_frame_that_comes_after_its_drag(self):
        w = self.w
        self.open('a.jpg')
        with patch.object(w, '_live_plan', lambda shot: None):
            knob = w.grade_knobs['exposure']
            knob.slider.setSliderDown(True)
            knob.slider.setValue(40)
            w.live_timer.stop()
            w._start_live_preview()
            self.assertTrue(w.live_running)
            knob.slider.setSliderDown(False)
            self.wait(lambda: not w.live_running, 'live frame')
        self.settled()
        self.assertEqual(self.raised, [])


if __name__ == '__main__':
    unittest.main()
