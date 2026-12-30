"""3.2 (2-2): the preview of 創意光束 was up to 2.4 of 255 from the file on average: its light was solved on a smaller frame.

The window draws its own quality first and puts the file's in its place when that is worked out behind it; the file is not
changed. With AI 降噪 the window also took the light from the cleaned frame, the file from the one before it.
Numbers and times: benchmarks/rays32/quality.py."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tifffile  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import creative_rays, desktop, removal_panel  # noqa: E402
from tone_relay.batch import process_batch  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402


def picture(seed):
    """Trunks before a bright sky, fine enough that the size of the light's frame matters."""
    y, x = np.mgrid[:900, :1400].astype(np.float32)
    rng = np.random.default_rng(seed)
    light = .15 + .75 * np.exp(-((x - 500 - 300 * seed) ** 2 + (y - 200) ** 2) / 90000)
    for centre in rng.uniform(0, 1400, 40):
        light[:, max(0, int(centre)):int(centre + rng.uniform(4, 26))] *= .25
    colour = np.stack([light, light * .95, light * .8], -1) + rng.normal(0, .02, (900, 1400, 3))
    return np.rint(np.clip(colour, 0, 1) * 65535).astype(np.uint16)


class Window(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for index in range(2):
            tifffile.imwrite(self.folder / f'{index}.tif', picture(index), photometric='rgb')
        self.enterContext(patch.object(creative_rays, 'analysis_inputs', lambda image, *_, **__: (None, None)))
        creative_rays.clear_cache()
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=self.folder / 'data')
        self.w._alert = lambda *said: self.fail(said)
        self.addCleanup(self.close)
        self.w.show()
        self.w.add_files([str(self.folder / '0.tif'), str(self.folder / '1.tif')])
        self.settle()

    def close(self):
        self.w.close()
        self.wait(lambda: self.w.closed, 'closed')
        self.w.deleteLater()

    def wait(self, ready, what):
        end = monotonic() + 120
        while not ready():
            self.assertLess(monotonic(), end, what)
            self.app.processEvents()
            sleep(.003)

    def settled(self):
        w = self.w
        return (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                and not w.preview_running and w.last_preview == w.preview_revision)

    def settle(self):
        self.wait(self.settled, 'preview')

    def finished(self):
        """The settled preview has the light the file has."""
        self.wait(lambda: (self.settled() and '_rays_waiting' not in self.w.display_ai_mattes
                           and self.w.rays_stop is None), 'final light')

    def shine(self, mode='forest', **optics):
        w = self.w
        w._change_photo('rays', optics=replace(w.current.optics, rays=creative_rays.new_edit(mode, 'dramatic'), **optics))
        w._queue_preview(1)

    def file(self):
        w = self.w
        done, = process_batch([w._snapshot(w.current)], None, destination=self.folder, suffix='_x', formats=Formats(tiff=True))
        self.assertEqual(done.problems, [])
        image = load_photo(done.outputs[0]).image
        done.outputs[0].unlink()
        return image

    def test_the_preview_becomes_the_file(self):
        for mode, more in (('forest', {}), ('smoke', dict(denoise=.6))):
            with self.subTest(mode):
                self.shine(mode, **more)
                self.wait(lambda: self.settled(), 'first')
                first = self.w.preview_pixels
                self.assertIn('_rays_waiting', self.w.display_ai_mattes)        # shown at once, at its own quality
                self.finished()
                file = self.file()
                np.testing.assert_array_equal(self.w.preview_pixels, file)
                self.assertGreater(np.abs(first.astype(np.float32) - file).mean() / 257, .05)

    def test_what_needs_no_new_light_has_it_at_once(self):
        w = self.w
        self.shine()
        self.finished()
        made, prepare = [], creative_rays.prepare
        with patch.object(creative_rays, 'prepare', lambda *given: (made.append(1), prepare(*given))):
            for change in (dict(grade=replace(w.current.grade, exposure=.4)),
                           dict(optics=replace(w.current.optics, denoise=.5)),
                           dict(optics=replace(w.current.optics, rays=w.current.optics.rays.with_scene(
                               w.current.optics.rays.parsed().with_light(0, intensity_ev=.7))))):
                w._change_photo('x', **change)
                w._queue_preview(1)
                self.settle()
                self.assertNotIn('_rays_waiting', w.display_ai_mattes, change)
            self.assertEqual(made, [])
            np.testing.assert_array_equal(w.preview_pixels, self.file())

    def test_the_view_at_100_percent_has_it_from_the_start(self):
        w = self.w
        self.shine()
        self.finished()
        renderer = desktop.PreviewRenderer(scopes=False, defer_v2=True, keep_going=True, rays_final=True)
        frame = load_photo(self.folder / '0.tif').image
        pixels, *_, mattes = renderer.render(frame, *w._render_snapshot(w.current)[1:], origin=w.current.photo.image)
        self.assertNotIn('_rays_waiting', mattes)
        np.testing.assert_array_equal(pixels, self.file())
        import inspect
        self.assertIn('rays_final=True', inspect.getsource(desktop.MainWindow._start_detail))

    def test_the_png_without_background_has_it(self):
        """It is a file, not a view: 移除 › 去背 had the light of the preview until 3.2."""
        w, target = self.w, self.folder / 'cut.png'
        self.shine(denoise=.6)
        self.finished()
        panel = w.removal
        panel.mask = np.zeros(w.current.photo.image.shape[:2], np.uint8)
        panel.mask[:200, :300] = 255
        with patch.object(removal_panel.file_dialogs, 'getSaveFileName', lambda *_: (str(target), '')):
            panel._export(False)
        self.wait(lambda: target.exists() and not w.jobs, 'the PNG')
        cut = cv2.imread(str(target), cv2.IMREAD_UNCHANGED)
        there = cut[..., 3] == 65535
        self.assertGreater(there.mean(), .9)
        np.testing.assert_array_equal(cut[..., 2::-1][there], self.file()[there])

    def held(self):
        """The background work waits for the test before its first step."""
        gate, began, stopped = Event(), Event(), []
        self.addCleanup(gate.set)
        prepare = creative_rays.prepare

        def slow(frame, edit, depth, subject, asked_to_stop):
            slot = creative_rays._slot(frame, True, final=True)
            with slot.lock:                             # (as while it works)
                began.set()
                while not gate.wait(.01):
                    if asked_to_stop():
                        stopped.append(frame)
                        raise creative_rays.CancelledError('stopped')
            prepare(frame, edit, depth, subject, asked_to_stop)
        self.enterContext(patch.object(creative_rays, 'prepare', slow))
        return gate, began, stopped

    def test_a_change_gives_it_up_and_the_preview_does_not_wait_for_it(self):
        w = self.w
        gate, began, stopped = self.held()
        self.shine()
        self.wait(began.is_set, 'began')
        began.clear()
        shown = w.preview_pixels
        w._change_photo('exposure', grade=replace(w.current.grade, exposure=.5))
        w._queue_preview(1)
        self.assertTrue(w.rays_stop.is_set())
        self.settle()
        self.assertGreater(np.abs(w.preview_pixels.astype(int) - shown).max(), 1000)
        self.wait(began.is_set, 'and is begun again for what is there now')
        self.assertEqual(len(stopped), 1)
        gate.set()
        self.finished()
        np.testing.assert_array_equal(w.preview_pixels, self.file())

    def test_another_photo_gets_nothing_of_it(self):
        w = self.w
        gate, began, stopped = self.held()
        self.shine()
        self.wait(began.is_set, 'began')
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1], 'the other photo')
        self.settle()
        plain = w.preview_pixels.copy()
        self.wait(lambda: stopped and w.rays_stop is None, 'given up')
        gate.set()
        end = monotonic() + 1.
        while monotonic() < end:
            self.app.processEvents()
            sleep(.01)
        np.testing.assert_array_equal(w.preview_pixels, plain)
        np.testing.assert_array_equal(plain, w.current.photo.image)
        self.assertNotIn('_rays_waiting', w.display_ai_mattes)

    def test_a_held_slider_and_a_closing_window_end_it(self):
        w = self.w
        _, began, stopped = self.held()
        self.shine()
        self.wait(began.is_set, 'began')
        w._change_photo('drag', gesture='test', grade=replace(w.current.grade, exposure=.2))
        w._queue_preview()
        self.wait(lambda: w.rays_stop is None, 'given up')
        self.assertEqual(len(stopped), 1)
        began.clear()
        w._finish_drag_edit()
        w._queue_preview(1)
        self.wait(began.is_set, 'begun again')
        w.close()
        self.wait(lambda: w.closed, 'closed')
        self.assertEqual(len(stopped), 2)


    def test_where_it_cannot_be_worked_out_nothing_is_tried_for_ever(self):
        tried = []

        def fails(*_):
            tried.append(1)
            raise MemoryError('no room')
        with patch.object(creative_rays, 'prepare', fails):
            self.shine()
            self.wait(lambda: tried and self.w.rays_stop is None, 'tried')
            self.assertNotIn('_rays_waiting', self.w.display_ai_mattes)
            shown = self.w.preview_pixels
            end = monotonic() + 1.
            while monotonic() < end:
                self.app.processEvents()
                sleep(.01)
        self.assertEqual((tried, self.w.preview_pixels is shown, self.settled()), ([1], True, True))


class TheEngine(unittest.TestCase):
    def test_solved_says_what_is_there(self):
        frame, edit = picture(0)[::2, ::2].copy(), creative_rays.new_edit('window', 'natural')
        creative_rays.clear_cache()
        self.assertFalse(creative_rays.prepared(frame, edit, None, None))
        creative_rays.prepare(frame, edit, None, None, lambda: False)
        self.assertTrue(creative_rays.prepared(frame, edit, None, None))
        scene = edit.parsed()
        self.assertTrue(creative_rays.prepared(frame, edit.with_scene(scene.with_light(0, intensity_ev=1.)), None, None))
        self.assertFalse(creative_rays.prepared(frame, edit.with_scene(scene.with_light(0, x=.9)), None, None))
        self.assertFalse(creative_rays.prepared(frame, edit, None, np.ones(frame.shape[:2], np.float32)))
        self.assertFalse(creative_rays.prepared(frame.copy(), edit, None, None))
        with self.assertRaises(creative_rays.CancelledError):
            creative_rays.prepare(frame, creative_rays.new_edit('smoke'), None, None, lambda: True)

    def test_a_kept_light_is_the_one_the_file_works_out(self):
        frame, edit = picture(1)[::2, ::2].copy(), creative_rays.new_edit('backlight', 'dramatic')
        creative_rays.clear_cache()
        creative_rays.prepare(frame, edit, None, None, lambda: False)
        kept = creative_rays.render(frame, frame, edit, quality='final')
        creative_rays.clear_cache()
        np.testing.assert_array_equal(kept, creative_rays.render(frame, frame, edit, quality='final', keep=False))
        for quality in ('live', 'preview', 'final'):            # (one after the other they do not take each other's place)
            creative_rays.render(frame, frame, edit, quality=quality)
        self.assertEqual({slot.final for slot in creative_rays._SLOTS}, {False, True})


if __name__ == '__main__':
    unittest.main()
