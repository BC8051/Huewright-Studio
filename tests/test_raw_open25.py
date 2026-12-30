"""Studio 2.5, owner report of 2026-12-21 (MacBook Pro M4, RAW on an external SSD):

1. opening a RAW "decodes" for 10 to 15 seconds;
2. zooming in decodes it again;
3. while it decodes the whole application stops, then comes back.

Measured causes and what changed: docs/studio/RAW-OPEN-SPEED-2.5.md.
"""
import ctypes
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import threading
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import imaging, memory_budget, raw_develop  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.ui_watch import StallWatch  # noqa: E402

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
BAYER, XTRANS = QA / '70D-full.CR2', QA / 'X-T5.RAF'
NEEDS = 'needs TR_RAW_QA with 70D-full.CR2 and X-T5.RAF (scripts/fetch_raw_qa.py)'
READY = BAYER.is_file() and XTRANS.is_file()


@unittest.skipUnless(READY, NEEDS)
class Frames(unittest.TestCase):
    def test_the_preview_decode_keeps_its_half_size_frame(self):
        for path, half in ((XTRANS, (2589, 3876)), (BAYER, (1835, 2748))):
            plain = load_photo(path, 1560)
            kept = load_photo(path, 1560, keep_wide=True)
            self.assertIsNone(plain.wide)
            self.assertTrue(np.array_equal(plain.image, kept.image))            # the preview itself is unchanged
            self.assertEqual(kept.wide.shape, (*half, 3))
            self.assertEqual(kept.wide_shape, half)
            self.assertTrue(kept.wide.flags.owndata and kept.wide.dtype == np.uint16)
            # The preview is that frame reduced: nothing was developed twice.
            self.assertTrue(np.array_equal(imaging.resize_photo(kept.wide, 1560), kept.image))
        self.assertIsNone(load_photo(BAYER, keep_wide=True).wide)               # a full-size load has nothing beside it

    def test_what_the_two_develops_cost_on_this_machine(self):
        """Informational: the preview decode (which now also gives the sharp HiDPI fit view) against the full-size
        develop a HiDPI view used to start with every opened photo."""
        began = monotonic()
        load_photo(XTRANS, 1560, keep_wide=True)
        preview = monotonic() - began
        began = monotonic()
        full = load_photo(XTRANS).image
        print(f'raw open timing: 40 MP X-Trans preview with its half-size frame {preview:.1f} s, '
              f'full size {monotonic() - began:.1f} s ({os.cpu_count()} cores)', flush=True)
        self.assertEqual(full.shape, (5178, 7752, 3))

    def test_other_engines_and_ordinary_photos_have_none(self):
        from tone_relay.raw_engine import RawOptions
        self.assertIsNone(load_photo(BAYER, 1560, raw_options=RawOptions(engine='fp32'), keep_wide=True).wide)
        demo = Path(__file__).resolve().parents[1] / 'tone_relay' / 'assets' / 'demo_source.jpg'
        self.assertIsNone(load_photo(demo, 400, keep_wide=True).wide)

    def test_toning_on_threads_gives_the_same_pixels(self):
        def develop(cores):
            with imaging.open_raw(BAYER) as raw, patch.object(raw_develop.os, 'cpu_count', return_value=cores):
                raw.unpack()
                return raw_develop.develop_camera_raw(raw, False)
        one, four = develop(1), develop(4)
        self.assertGreater(one.shape[0] * one.shape[1], 4_000_000)              # large enough to use the threads
        self.assertTrue(np.array_equal(one, four))


class Memory(unittest.TestCase):
    def test_status_text_does_not_wait_for_the_macos_memory_probe(self):
        """macOS reads available memory from a child process. The Lens Blur status line asked ten times while
        one photo opened, each time on the interface thread."""
        calls = []

        def slow():
            calls.append(threading.current_thread())
            sleep(.3)
            return 8 * 2**30

        state = dict(value=None, stamp=0., busy=False)
        with patch.object(memory_budget, 'sys', SimpleNamespace(platform='darwin')), \
                patch.object(memory_budget, 'available_bytes', slow), patch.dict(memory_budget._RECENT, state):
            began = monotonic()
            first = [memory_budget.recent_bytes() for _ in range(10)]
            self.assertLess(monotonic() - began, .15)                           # ten calls of 0.3 s did not happen here
            self.assertEqual(first, [None] * 10)
            end = monotonic() + 5
            while memory_budget._RECENT['busy'] and monotonic() < end:
                sleep(.01)
            self.assertEqual(memory_budget.recent_bytes(), 8 * 2**30)
            self.assertEqual(len(calls), 1)                                     # one probe, kept for a while
            self.assertIsNot(calls[0], threading.current_thread())

    def test_what_ten_probes_cost_on_this_machine(self):
        """Informational: what the interface thread paid per opened photo before (the hosted log shows it)."""
        import sys
        began = monotonic()
        values = [memory_budget.available_bytes() for _ in range(10)]
        print(f'raw open timing: ten memory probes on the calling thread {(monotonic() - began) * 1000:.0f} ms '
              f'({sys.platform}, in a small test process)', flush=True)
        self.assertEqual(len(values), 10)

    def test_other_systems_read_it_directly(self):
        with patch.object(memory_budget, 'sys', SimpleNamespace(platform='linux')), \
                patch.object(memory_budget, 'available_bytes', lambda: 123):
            self.assertEqual(memory_budget.recent_bytes(), 123)


class Record(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_long_stall_writes_every_threads_stack_while_it_lasts(self):
        def decode_on_the_interface_thread(seconds):
            """Work that keeps the interface thread (a decode in a native call that lets go of Python's lock)."""
            sleep(seconds)

        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = Path(folder) / 'session.log'
            with path.open('w', encoding='utf-8', buffering=1) as record, \
                    patch.object(StallWatch, 'DUMP', .8), patch.object(StallWatch, 'REPORT', .4):
                watch = StallWatch(lambda: 'decoding', record=record)
                self.addCleanup(watch.stop)

                def pump(seconds):
                    end = monotonic() + seconds
                    while monotonic() < end:
                        self.app.processEvents()
                        sleep(.005)
                pump(.3)
                decode_on_the_interface_thread(1.8)
                during = path.read_text(encoding='utf-8')                       # written while the stall lasted
                pump(.3)
                watch.stop()
                pump(1.2)                                                       # stopped: no dump for the idle time after
            text = path.read_text(encoding='utf-8')
        self.assertEqual(during.count('Timeout'), 1, during)
        self.assertEqual(text.count('Timeout'), 1, text)
        self.assertIn('decode_on_the_interface_thread', text)                   # what kept the thread is named
        self.assertIn('[interface thread]', text)
        self.assertIn('interface thread held for', text)
        self.assertIn('decoding', text)
        self.assertGreaterEqual(watch.longest, 1.)


@unittest.skipUnless(READY, NEEDS)
class Window(unittest.TestCase):
    """The real window with a 20 MP RAW (half-size frame 2748 x 1835) in a view larger than the 1560 px preview,
    as a HiDPI display gives at "fit"."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=180):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def pump(self, ms=100):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def sharp(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision
                           and w.detail_target is None and not w.detail_timer.isActive()
                           and (not w.canvas.needs_detail() or (w.detail_revision == w.preview_revision
                                                                and not w._detail_short()))), 'sharp frame')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.paths = []
        for index in range(4):
            target = Path(folder.name) / f'IMG_{index + 1:04d}.CR2'
            shutil.copyfile(BAYER, target)
            self.paths.append(target)
        self.loads = []                         # (file name, preview side or 'full', thread is the interface thread)
        real = desktop.load_photo

        def counted(path, preview_side=None, **options):
            self.loads.append((Path(path).name, preview_side or 'full',
                               threading.current_thread() is threading.main_thread()))
            return real(path, preview_side, **options)
        patcher = patch.object(desktop, 'load_photo', counted)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = desktop.MainWindow(settings=QSettings(str(Path(folder.name) / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.resize(2600, 1700)
        self.w.show()
        self.addCleanup(self.close_window)

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def open(self, count=1):
        self.w.add_files([str(path) for path in self.paths[:count]])
        self.sharp()

    def full(self, name=None):
        return [load for load in self.loads if load[1] == 'full' and (name is None or load[0] == name)]

    def test_a_large_fit_view_is_sharp_without_developing_at_full_size_and_a_zoom_develops_once(self):
        w = self.w
        self.assertFalse(w.warm_full)                                           # headless: nothing is developed ahead
        self.open()
        photo = w.current.photo
        self.assertTrue(w.canvas.needs_detail())                                # more device pixels than the preview
        self.assertEqual(photo.wide_shape, (1835, 2748))
        self.assertEqual(w.detail_level, 'wide')
        self.assertIs(w.detail_source, photo.wide)
        self.assertEqual(w.canvas.detail_before.shape, (1835, 2748))            # the view is drawn from that frame
        self.assertTrue(w.canvas.detail_before.ready_for(*w.canvas.view()))
        self.assertEqual(self.full(), [])                                       # 2.5.0-dev.1: one here, at once
        self.assertEqual(w.preview_caption.text(), '預覽處理完成')
        self.assertFalse(any(on_interface for _, _, on_interface in self.loads))
        # An edit at this size settles on the same frame.
        from tone_relay.widgets import Knob
        knob = next(k for k in w.findChildren(Knob) if k.name == '曝光度' and k.isEnabled())
        revision = w.preview_revision
        knob.slider.setValue(knob.slider.value() + 12)
        self.wait(lambda: w.preview_revision > revision, 'edit')
        self.sharp()
        self.assertEqual((w.detail_level, self.full()), ('wide', []))
        self.assertEqual(w.canvas.detail_after.shape, (1835, 2748))

        w.canvas.actual_size()                                                  # 100 %: more than the half-size frame holds
        self.sharp()
        self.assertEqual(w.detail_level, 'full')
        self.assertEqual(w.detail_source.shape[:2], photo.size[::-1])
        self.assertEqual(w.canvas.detail_after.shape, photo.size[::-1])
        self.assertEqual(len(self.full()), 1)
        self.assertEqual(w.preview_caption.text(), '原尺寸預覽完成')
        for step in (w.canvas.fit, w.canvas.actual_size, lambda: w.canvas.zoom_to(3.)):
            step()
            self.sharp()
        self.assertEqual((w.detail_level, len(self.full())), ('full', 1))       # never developed again
        # (Not zero: the hosted macOS runner shows one stall of about 1 s at the first photo after start, known
        # since the 2.5 lens hang work and examined by tests/diag_first_open.py. None of seconds.)
        self.assertFalse([stall for stall in w.ui_watch.stalls if stall[0] >= 2.], w.ui_watch.stalls)

    def test_the_resting_photo_is_developed_ahead_and_shared_with_the_zoom(self):
        w = self.w
        w.warm_full = True
        with patch.object(self.desktop, 'WARM_DELAY', 40), patch.object(self.desktop, 'recent_bytes', lambda: None):
            self.open()
            self.assertEqual(w.detail_level, 'wide')
            self.wait(lambda: w.warming, 'warm-up start', 20)
            # Zoom while the frame is still being developed: the view waits for that frame, no second develop.
            w.canvas.actual_size()
            self.sharp()
            self.assertEqual((w.detail_level, len(self.full())), ('full', 1))
            self.wait(lambda: not w.warming, 'warm-up end')
            frames = list(w.full_frames.values())
            self.assertEqual(len(frames), 1)
            self.assertIs(frames[0].pixels, w.detail_source)
        self.assertEqual(len(self.full()), 1)

    def test_a_finished_warm_up_makes_the_zoom_immediate(self):
        w = self.w
        w.warm_full = True
        with patch.object(self.desktop, 'WARM_DELAY', 40), patch.object(self.desktop, 'recent_bytes', lambda: None):
            self.open()
            self.wait(lambda: any(frame.pixels is not None for frame in w.full_frames.values()), 'warm-up')
            self.wait(lambda: not w.warming, 'warm-up end')
            self.assertEqual((w.detail_level, len(self.full())), ('wide', 1))   # ready, the fit view keeps its frame
            began = monotonic()
            w.canvas.actual_size()
            self.sharp()
            self.assertLess(monotonic() - began, 3.)
            self.assertEqual((w.detail_level, len(self.full())), ('full', 1))

    def test_the_warm_up_waits_while_the_editor_is_busy_and_for_memory(self):
        w = self.w
        w.warm_full = True
        with patch.object(self.desktop, 'WARM_DELAY', 40), \
                patch.object(self.desktop, 'recent_bytes', lambda: 2**28):          # 256 MB free: not now
            self.open()
            self.pump(400)
            self.assertFalse(w.warming)
            self.assertTrue(w.warm_timer.isActive())                            # it looks again later
            self.assertEqual(self.full(), [])
        w.warm_timer.stop()
        w.preview_running = True                                                # busy: try again, do not give up
        with patch.object(self.desktop, 'WARM_DELAY', 40), patch.object(self.desktop, 'recent_bytes', lambda: None):
            w._warm_full()
            self.assertFalse(w.warming)
            self.assertTrue(w.warm_timer.isActive())
            w.preview_running = False
            self.wait(lambda: w.warming or self.full(), 'warm-up after the busy moment', 20)
            self.wait(lambda: not w.warming, 'warm-up end')
        self.assertEqual(len(self.full()), 1)

    def test_only_the_newest_photos_keep_the_half_size_frame_and_an_older_one_gets_it_back(self):
        w = self.w
        self.open(4)
        shots = list(w.photos)
        for row in (1, 2, 3):
            w.list.setCurrentRow(row)
            self.sharp()
            self.wait(lambda: not w.loading, 'read-ahead')
        self.pump(400)
        self.wait(lambda: not w.loading, 'read-ahead')
        held = [shot.photo is not None and shot.photo.wide is not None for shot in shots]
        self.assertEqual(sum(held), 3, held)
        self.assertTrue(held[3])                                                # the photo on screen always
        self.assertIsNotNone(shots[0].photo)                                    # the preview of the first one stays
        self.assertIsNone(shots[0].photo.wide)
        self.assertEqual(shots[0].photo.wide_shape, (1835, 2748))
        before = len(self.loads)
        w.list.setCurrentRow(0)
        self.sharp()
        self.assertEqual(w.detail_level, 'wide')
        self.assertIsNotNone(shots[0].photo.wide)
        again = [load for load in self.loads[before:] if load[0] == shots[0].path.name]
        self.assertEqual([side for _, side, _ in again], [1560])                # one preview decode, not a full-size one
        self.assertEqual(self.full(), [])

    def test_opening_a_photo_starts_no_memory_probe_on_the_interface_thread(self):
        from tone_relay import lens_backends
        calls = []

        def probe():
            calls.append(threading.current_thread() is threading.main_thread())
            return 8 * 2**30
        # On a Mac making the window has begun a probe (about 30 ms). It ended just after the reset below, now and then: what is
        # known was fresh then, and no other probe came. Reproduced in 3.2 with one that ends at that moment.
        self.wait(lambda: not memory_budget._RECENT['busy'], 'the probe of the new window')
        state = dict(value=None, stamp=-10 ** 6, busy=False)
        with patch.object(memory_budget, 'sys', SimpleNamespace(platform='darwin')), \
                patch.object(memory_budget, 'available_bytes', probe), patch.dict(memory_budget._RECENT, state):
            self.open()
            lens_backends.text()                                                # the status line, on this thread
            self.wait(lambda: calls and not memory_budget._RECENT['busy'], 'probe on a helper thread', 10)
        self.assertFalse(any(calls))                                            # never from the interface thread


if __name__ == '__main__':
    unittest.main()
