"""Studio 2.8: found by the stability round of 2026-12-25 (hangs, lost edits, shutdown). Each class names its case."""
from dataclasses import replace
import os
from contextlib import closing
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import threading
from time import monotonic, sleep, time, time_ns
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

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
        self.store = EditStore(Path(folder.name).resolve() / 'c.sqlite3')
        self.path = photo(Path(folder.name).resolve() / 'a.jpg')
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


class StallWatchAtTheStart(unittest.TestCase):
    """The stall watch counted from its creation: building the window was the first stall of every session."""

    def test_the_time_before_the_first_turn_of_the_event_loop_is_no_stall(self):
        from tone_relay.ui_watch import StallWatch
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
                open(Path(folder) / 'session.log', 'w', encoding='utf-8', buffering=1) as record, \
                patch.multiple(StallWatch, DUMP=.4, REPORT=.3):
            watch = StallWatch(lambda: 'building', record=record)
            self.addCleanup(watch.stop)
            sleep(1.)                                       # the window is built
            app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)     # (while it is shown)
            sleep(.6)

            def pump():
                until = monotonic() + .2
                while monotonic() < until:
                    app.processEvents()
                    sleep(.005)
            for held in (0., .8):
                sleep(held)
                pump()
                text = (Path(folder) / 'session.log').read_text(encoding='utf-8')
                self.assertEqual((len(watch.stalls), text.count('Timeout')), (int(held > 0), int(held > 0)), text)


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


class CatalogThatCannotBeWritten(Window):
    """A save that failed dropped its edits: on screen, and gone in the next session."""

    def quick(self):
        """Give a locked catalog up at once."""
        connect = EditStore.connect
        self.enterContext(patch.object(EditStore, 'connect', lambda store, wait=0.: sqlite3.connect(store.location, timeout=.05)))
        return connect

    def test_a_failed_save_is_tried_again(self):
        w = self.w
        self.open('a.jpg')
        self.quick()
        other = self.lock()
        self.expose(1.25)
        w._set_photo_mark(rating=4)
        self.wait(lambda: w.save_failures, 'a save that fails')
        self.assertEqual(w.status.text(), '無法儲存本機照片設定，稍後會再試')
        self.expose(1.5)                                    # a later change of the same photo wins
        other.execute('ROLLBACK')
        self.wait(lambda: not w.pending_saves and not w.pending_marks and not w.save_jobs, 'saved in the end')
        self.assertEqual((self.stored('a.jpg')[0], self.stored('a.jpg')[1].rating, w.save_failures), (1.5, 4, 0))

    def test_a_save_that_fails_while_the_window_closes_is_tried_again(self):
        w = self.w
        self.open('a.jpg')
        self.quick()
        other = self.lock()
        self.expose(.75)
        w.close()
        self.wait(lambda: w.save_failures, 'a save that fails')
        self.assertFalse(w.closed)
        other.execute('ROLLBACK')
        self.wait(lambda: w.closed, 'closed')
        self.assertEqual(self.stored('a.jpg')[0], .75)

    def test_a_record_that_cannot_be_stored_does_not_hold_up_the_others(self):
        w = self.w
        self.open('a.jpg', 'b.jpg')
        shown = w.current
        other, = (shot for shot in w.photos if shot is not shown)       # (its sliders are not on screen)
        other.grade, shown.grade = replace(other.grade, exposure=float('nan')), replace(shown.grade, exposure=.5)
        w._mark_saved((other, shown))
        self.saved()
        self.assertEqual((w.pending_saves, w.save_failures), ({}, 0))
        self.assertEqual((self.stored(other.path.name)[0], self.stored(shown.path.name)[0]), (None, .5))

    def test_edits_in_quick_succession_do_not_put_the_save_off(self):
        w = self.w
        self.open('a.jpg')
        save, saves = EditStore.save_many, []
        with patch.object(EditStore, 'save_many', lambda *k, **v: (saves.append(monotonic()), save(*k, **v))):
            until, step = monotonic() + 2.5, 0
            while monotonic() < until:
                step += 1
                self.expose(step / 100)
                pause = monotonic() + .1
                while monotonic() < pause:
                    self.app.processEvents()
                    sleep(.004)
            self.assertGreaterEqual(len(saves), 2)
            self.saved()
        self.assertAlmostEqual(self.stored('a.jpg')[0], step / 100)

    def test_a_save_does_not_wait_behind_long_jobs(self):
        w = self.w
        self.open('a.jpg')
        until = monotonic() + 3.
        done = []
        for _ in range(w.pool.maxThreadCount()):
            w._job(lambda _: sleep(max(0., until - monotonic())), lambda *_: done.append(1), busy=False)
        self.expose(.5)
        self.saved()
        self.assertLess(monotonic(), until)
        self.assertEqual((done, self.stored('a.jpg')[0]), ([], .5))
        self.wait(lambda: len(done) == w.pool.maxThreadCount(), 'the long jobs')


class CatalogThatCannotBeRead(Window):
    """A catalog that was locked while photos were opened was taken for "no edits": the photos opened without them
    and the next change overwrote them. The interface thread waited for the lock, five seconds a time."""

    def edited(self):
        self.open('a.jpg')
        self.expose(1.)
        self.w._set_photo_mark(rating=5)
        self.saved()
        self.w.close()
        self.wait(lambda: self.w.closed, 'closed')
        return self.window()

    def test_photos_opened_while_the_catalog_is_locked_wait_for_it(self):
        w = self.edited()
        other = self.lock()
        began = monotonic()
        w.add_files([str(self.folder / 'a.jpg')])
        self.assertLess(monotonic() - began, 1.)            # (.15 s of it waiting)
        self.assertEqual(w.photos, [])
        other.execute('ROLLBACK')
        self.settled(w)
        self.assertEqual((w.current.grade.exposure, w.current.catalog_mark.rating), (1., 5))

    def test_a_catalog_that_stays_locked_opens_nothing_and_overwrites_nothing(self):
        w = self.edited()
        other = self.lock()
        with patch.object(EditStore, 'connect', lambda store, wait=0.: sqlite3.connect(store.location, timeout=.05)):
            w.add_files([str(self.folder / 'a.jpg')])
            self.wait(lambda: self.alerts, 'said so')
            w.browse_folder(self.folder)
            self.wait(lambda: len(self.alerts) == 2, 'said so for a folder')
            self.assertEqual(w.photos, [])
        self.assertTrue(all('照片沒有開啟' in text for _, text in self.alerts), self.alerts)
        other.execute('ROLLBACK')
        self.assertEqual((self.stored('a.jpg')[0], self.stored('a.jpg')[1].rating), (1., 5))

    def test_a_damaged_catalog_is_not_passed_over_in_silence(self):
        """The photos opened as if they had never been edited, and nothing said that their edits could not be read."""
        self.edited().close()
        store = self.folder / 'photo-edits.sqlite3'
        content = bytearray(store.read_bytes())
        with closing(sqlite3.connect(store)) as catalog:    # (closed: Windows moves no file that is still open)
            size, = catalog.execute('PRAGMA page_size').fetchone()
            root, = catalog.execute("SELECT rootpage FROM sqlite_master WHERE name = 'edits'").fetchone()
        content[size * (root - 1):size * root] = b'\xff' * size
        store.write_bytes(content)
        w = self.window()
        w.add_files([str(self.folder / 'a.jpg')])
        self.settled(w)
        w.browse_folder(self.folder)
        self.wait(lambda: w.folder == self.folder and not w.jobs, 'the folder')
        (title, text), = self.alerts                        # (once)
        self.assertIn(title, ('照片設定資料庫已修復', '無法使用照片設定資料庫', '無法讀取照片設定'))    # (the repair of the catalog says it)
        self.assertIn(store.stem, text)                     # (the damaged file is kept and named)

    def test_a_session_that_starts_while_the_catalog_is_locked_still_stores_edits(self):
        self.edited().close()
        other = self.lock()
        with patch.object(EditStore, 'connect', lambda store, wait=0.: sqlite3.connect(store.location, timeout=.05)):
            w = self.window()
        self.assertIsNotNone(w.catalog)
        other.execute('ROLLBACK')
        self.open('a.jpg', w=w)
        self.assertEqual(w.current.grade.exposure, 1.)
        self.expose(.3, w)
        self.saved(w)
        self.assertEqual(self.stored('a.jpg')[0], .3)

    def test_a_deletion_that_cannot_be_stored_is_not_shown_as_done(self):
        w = self.w
        self.open('a.jpg', 'b.jpg')
        w.settings.setValue('delete/confirm', False)
        self.lock()
        w._delete_photos()
        self.assertEqual(([title for title, _ in self.alerts], len(w.photos)), (['無法儲存本機照片設定'], 2))
        self.assertEqual(self.raised, [])


HELPER = '''
import json, struct, sys, time
def reply(fields):
    packet = json.dumps(fields).encode()
    sys.stdout.buffer.write(b'TRL1' + struct.pack('!I', len(packet)) + packet)
    sys.stdout.buffer.flush()
size, = struct.unpack('!I', sys.stdin.buffer.read(8)[4:])
sys.stdin.buffer.read(size)
if MODE == 'run':
    port = lambda name, channels: {'name': name, 'type': 'tensor(float)', 'shape': [1, channels, 512, 512]}
    reply({'ok': True, 'providers': ['CPUExecutionProvider'], 'inputs': [port('image', 3), port('mask', 1)],
           'outputs': [port('output', 3)]})
time.sleep(600)         # stuck: it neither answers nor reads what is sent to it
'''


class HelperThatDoesNotAnswer(unittest.TestCase):
    """A stuck LaMa helper held the repair, the previews (they share its thread) and the closing window for ever."""

    def repair(self, mode):
        from tone_relay import lama
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        script, model = Path(folder.name).resolve() / 'helper.py', Path(folder.name) / 'model.onnx'
        script.write_text(HELPER.replace('MODE', repr(mode)), encoding='utf-8')
        model.write_bytes(b'weights')
        self.addCleanup(lama.clear_session)
        lama.clear_session()
        image, mask = np.full((512, 512, 3), 30000, np.uint16), np.zeros((512, 512), np.uint8)
        mask[200:300, 200:300] = 255
        processes = []
        popen = lama.subprocess.Popen

        def start(*args, **options):
            processes.append(popen(*args, **options))
            return processes[-1]

        began = monotonic()
        with patch.object(lama, '_WORKER', script), patch.object(lama, '_worker_broken', False), \
                patch.object(lama, 'OPEN_LIMIT', 3. if mode == 'open' else 60.), patch.object(lama, 'RUN_LIMIT', 1.5), \
                patch.object(lama.subprocess, 'Popen', start), self.assertLogs(lama.__name__, level='WARNING'), \
                self.assertRaisesRegex(lama.RepairError, 'LaMa 沒有回應'):
            lama.inpaint_patch(image, mask, required_model=model)
        self.assertLess(monotonic() - began, 30.)
        self.assertEqual(len(processes), 1)                 # (a second try would be the same wait again)
        self.assertIsNotNone(processes[0].poll())           # it was ended, not left behind
        self.assertIsNone(lama._session)

    def test_while_it_opens_the_model(self):
        self.repair('open')

    def test_while_it_repairs(self):
        self.repair('run')


SMALL_MODEL = Path(__file__).resolve().parents[1] / 'tone_relay/assets/u2netp.onnx'


class AGpuModelIsNotCompiledInTheEditor(unittest.TestCase):
    """The AI RAW noise reduction made its session with the GPU provider in the editor's process: Core ML compiles the
    model meanwhile, with Python's lock held, and the window hangs (the owner's report of 2026-12-20 was the same
    with another model: more than 31 s on the M4)."""

    def test_the_session_is_made_in_the_helper(self):
        from tone_relay import compute, lama, raw_denoise
        opened = []

        class Process:
            def __init__(self, path, threads, **options):
                opened.append(options)

            def get_providers(self):
                return [compute.COREML]

            def run(self, _names, feeds):
                return [feeds['input'] * 2]

        def in_the_editor(*_, **__):
            raise AssertionError('the session is made in the editor')
        runtime = SimpleNamespace(
            SessionOptions=type('Options', (), {'add_session_config_entry': lambda *_: None}),
            ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL=0), InferenceSession=in_the_editor, __spec__=None)
        self.enterContext(patch.object(raw_denoise, '_SESSION', {}))
        self.enterContext(patch.object(raw_denoise, '_REFUSED', set()))
        with patch.object(lama, 'ModelProcess', Process), patch.dict(sys.modules, onnxruntime=runtime), \
                patch.object(raw_denoise, 'inference_providers', lambda ort, gpu: (compute.COREML, compute.CPU)):
            answer, provider = raw_denoise._infer(np.ones((1, 3, 8, 8), np.float32), Path('m.onnx'), True)
        self.assertEqual((provider, answer.shape, float(answer.max())), (compute.COREML, (3, 8, 8), 2.))
        self.assertEqual(opened, [{'provider': compute.COREML, 'cpu_nodes': True, 'configuration': {
            'ModelFormat': 'MLProgram', 'MLComputeUnits': 'CPUAndGPU', 'RequireStaticInputShapes': '1'}}])

    @unittest.skipUnless(SMALL_MODEL.is_file(), 'the bundled models are not staged')
    def test_the_helper_gives_the_same_numbers(self):
        import onnxruntime as ort
        from tone_relay import compute, lama
        array = np.random.default_rng(5).random((1, 3, 320, 320), dtype=np.float32)
        here = ort.InferenceSession(str(SMALL_MODEL), providers=[compute.CPU])
        name = here.get_inputs()[0].name
        there = lama.ModelProcess(SMALL_MODEL, 2, provider=compute.CPU, configuration={}, cpu_nodes=True)
        self.addCleanup(there.close)
        process = there.process
        self.assertEqual(there.get_providers(), [compute.CPU])
        for _ in range(2):
            np.testing.assert_allclose(there.run(None, {name: array})[0], here.run(None, {name: array})[0], atol=1e-5)
        if os.name != 'nt':
            os.kill(process.pid, signal.SIGSTOP)                # a stuck driver
            with patch.object(lama, 'RUN_LIMIT', .5), self.assertRaises(lama._WorkerSilent):
                there.run(None, {name: array})
            self.assertIsNotNone(process.poll())
            self.assertNotIn(process, lama._HELPERS)
        with self.assertRaisesRegex(RuntimeError, 'NoSuchFile|doesn|exist'):
            lama.ModelProcess(SMALL_MODEL.with_name('none.onnx'), 2, provider=compute.CPU, configuration={}, cpu_nodes=True)


class FilesAppearWhole(unittest.TestCase):
    """Killed at the end of an export, the program left empty files under the names of its output."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.stage, self.out = self.folder / 'stage', self.folder / 'out'
        self.stage.mkdir(), self.out.mkdir()
        self.files = []
        for name in ('a.tif', 'a.jpg', 'a.cube'):
            (self.stage / name).write_bytes(name.encode())
            self.files.append(self.stage / name)

    def listing(self):
        return {path.name: path.read_bytes() for path in self.out.iterdir()}

    def test_no_file_is_ever_seen_unfinished(self):
        from tone_relay import adobe, exports
        seen = []

        def watched(function):
            def call(*args, **options):
                seen.append(self.listing())                 # (what a program that ends here leaves)
                result = function(*args, **options)
                seen.append(self.listing())
                return result
            return call
        names = 'link', 'unlink', 'replace', 'rename'
        with patch.multiple(adobe.os, **{name: watched(getattr(os, name)) for name in names}):
            self.assertEqual(exports._publish(self.files, self.out), [self.out / file.name for file in self.files])
        self.assertGreaterEqual(len(seen), 6)
        for state in (*seen, self.listing()):
            for name, content in state.items():
                self.assertEqual(content, name.encode())
        self.assertEqual((len(self.listing()), list(self.stage.iterdir())), (3, []))

    def test_on_windows_a_plain_rename_which_refuses_a_taken_name(self):
        """Windows' rename stood in for: NOT run on Windows."""
        from tone_relay import adobe
        rename, (first, second, _), target = os.rename, self.files, self.out / 'a.tif'

        def windows(source, place):
            if os.path.exists(place):
                raise FileExistsError(17, '當檔案已存在時，無法建立該檔案。', str(source), 183, str(place))
            rename(source, place)
        with patch.object(adobe.os, 'rename', windows), patch.object(adobe.os, 'name', 'nt'):
            adobe.move_new(first, target)
            with self.assertRaisesRegex(FileExistsError, 'File exists'):
                adobe.move_new(second, target)
        self.assertEqual((target.read_bytes(), second.read_bytes()), (b'a.tif', b'a.jpg'))

    def test_a_name_that_is_taken_keeps_its_file_and_none_of_the_others_stays(self):
        from tone_relay import exports
        for links in (True, False):                         # (without: exFAT and some network drives)
            (self.out / 'a.cube').write_bytes(b'the user')
            for file in self.files:
                file.write_bytes(file.name.encode())
            with self.subTest(links=links), \
                    patch.object(os, 'link', os.link if links else lambda *_: (_ for _ in ()).throw(OSError(1, 'no links'))):
                with self.assertRaisesRegex(FileExistsError, 'File exists'):     # (the window looks for the text)
                    exports._publish(self.files, self.out)
                self.assertEqual(self.listing(), {'a.cube': b'the user'})
                (self.out / 'a.cube').unlink()
                for file in self.files:
                    file.write_bytes(file.name.encode())
                exports._publish(self.files, self.out)
                self.assertEqual(self.listing(), {name: name.encode() for name in ('a.tif', 'a.jpg', 'a.cube')})
            for file in self.out.iterdir():
                file.unlink()


class LeftOverExports(unittest.TestCase):
    """An export whose program was killed left its folder of unfinished files in the user's folder for good."""

    def test_the_next_export_removes_old_ones_and_nothing_else(self):
        from tone_relay import exports
        with TemporaryDirectory() as name:
            folder = Path(name).resolve()
            for entry, age in (('.tonerelay-ab12cd_9', 90000), ('.tonerelay-ab12cd_8', 60), ('.tonerelay-notes', 90000),
                               ('holiday', 90000)):
                (folder / entry).mkdir()
                (folder / entry / 'x.tif').write_bytes(b'x')
                os.utime(folder / entry, (time() - age,) * 2)
            (folder / '.tonerelay-qwertyui').write_bytes(b'x')         # an unfinished XMP
            os.utime(folder / '.tonerelay-qwertyui', (1, 1))
            with exports._stage(folder) as stage:
                self.assertTrue(stage.is_dir())
                left = {entry.name for entry in folder.iterdir()} - {stage.name}
                self.assertEqual(exports._UNFINISHED, {str(stage)})
            self.assertEqual(left, {'.tonerelay-ab12cd_8', '.tonerelay-notes', 'holiday'})
            self.assertEqual(exports._UNFINISHED, set())
            with exports._stage(folder) as stage:
                exports.discard_unfinished()                    # the program ends while it writes
                self.assertFalse(stage.exists())
                stage.mkdir()


class AnIdleWindowIsIdle(Window):
    """Fitting the header asked for the next layout, which fitted the header again: 500 rounds a second, a third to
    half of a processor core from the start to the end of every session (2.5 to 2.8)."""

    def test_nothing_is_laid_out_while_nothing_happens(self):
        w = self.w
        self.open('a.jpg')
        w.models_checked = True
        rounds = []
        fit = w._fit_header
        self.enterContext(patch.object(w, '_fit_header', lambda **how: (rounds.append(1), fit(**how))))
        for change in (lambda: None, lambda: w._select_language('en'), lambda: w.resize(1040, 700),
                       lambda: w._select_language('zh-Hant'), lambda: w._set_gallery(True)):
            change()
            self.wait(lambda: not w.jobs, 'the work')
            until = monotonic() + .5
            self.wait(lambda: monotonic() > until, 'settled')
            rounds.clear()
            until = monotonic() + 1.
            self.wait(lambda: monotonic() > until, 'a second')
            self.assertLess(len(rounds), 5)
            room = w.header.layout().minimumSize().width()
            self.assertLessEqual(room, max(w.width(), w.minimumWidth()))        # (and it still fits)


class AFolderOnASlowDrive(Window):
    """The size and time of every photo of a folder were asked for on the interface thread, one after another: with
    3000 photos on a drive that takes a millisecond for each the window stood still for five seconds."""

    def test_the_files_are_asked_on_a_worker(self):
        for index in range(80):
            photo(self.folder / f'p{index:02}.jpg', 60, size=(32, 24))
        asked, real = [], self.desktop.file_signature

        def signature(path):
            asked.append(threading.current_thread() is threading.main_thread())
            return real(path)
        with patch.object(self.desktop, 'file_signature', signature):
            self.w.browse_folder(self.folder)
            self.wait(lambda: len(self.w.photos) == 80, 'the folder')
            self.assertEqual((len(asked), any(asked)), (80, False))
            asked.clear()
            self.w.add_files([str(path) for path in self.folder.glob('*.jpg')])
            self.wait(lambda: self.w.folder is None, 'the photos')
            self.assertEqual(len(asked), 80)
        self.assertEqual({shot.signature for shot in self.w.photos}, {real(shot.path) for shot in self.w.photos})


class TheFolderPanelComesBack(Window):
    """Left open in the simple workspace, the folder panel was closed again at the next start."""

    def test_after_a_restart(self):
        for stored in (None, 'classic'):        # (a choice of the classic workspace, stored by 2.5 to 2.8, is ignored)
            for shown in (True, False):
                with self.subTest(stored=stored, shown=shown):
                    if stored:
                        self.w.settings.setValue('workspace/mode', stored)
                    if self.w.folder_action.isChecked() != shown:
                        self.w.folder_action.trigger()
                    self.w.close()
                    self.wait(lambda: self.w.closed, 'closed')
                    self.w = self.window()
                    self.assertEqual((self.w.tool_rail.isVisibleTo(self.w), self.w.workspace_tabs.isVisibleTo(self.w),
                                      self.w.folder_action.isChecked(), self.w.folder_panel.isVisibleTo(self.w)),
                                     (True, False, shown, shown))


class CutoutOfAProgramThatWasEnded(unittest.TestCase):
    def test_its_unfinished_file_is_one_the_next_export_removes(self):
        """The cutout was written in a folder "tmp..." beside the user's pictures, which nothing recognised later."""
        from tone_relay import exports, removal
        publish, seen = exports._publish, []

        def watched(files, folder):
            seen.extend(entry.name for entry in Path(folder).iterdir())
            self.assertEqual(exports._UNFINISHED, {str(files[0].parent)})
            return publish(files, folder)
        with TemporaryDirectory() as name, patch.object(exports, '_publish', watched):
            path = Path(name) / 'a.png'
            removal.write_cutout(path, np.full((40, 50, 3), 9000, np.uint16), np.zeros((40, 50), np.uint8))
            self.assertEqual([entry.name for entry in Path(name).iterdir()], ['a.png'])
        self.assertEqual(len(seen), 1)
        self.assertRegex(seen[0], r'^\.tonerelay-[a-z0-9_]{8}$')


class AScreenOfAnotherScale(Window):
    """The window was moved to a screen of another scale: 100 % was 50 % or 200 % from then on, and the photo stayed
    as coarse as the first screen needed. (Qt sends DevicePixelRatioChange and no resize. The offscreen platform has
    one scale for all its screens, so the event and the ratio are stood in for.)"""

    def test_the_view_follows_the_scale(self):
        w = self.w
        photo(self.folder / 'large.jpg', size=(3000, 2000))
        w.add_files([str(self.folder / 'large.jpg')])
        self.settled()
        canvas = w.canvas

        def move(ratio):
            canvas.devicePixelRatioF = lambda: ratio
            self.app.sendEvent(canvas, QEvent(QEvent.Type.DevicePixelRatioChange))
        canvas.actual_size()
        self.assertAlmostEqual(canvas.native_scale(), 1.)
        move(2.)
        self.assertAlmostEqual(canvas.native_scale(), 1.)
        move(1.)
        self.assertAlmostEqual(canvas.native_scale(), 1.)
        canvas.fit()
        self.wait(lambda: w.detail_target is None and not w.jobs and not w.detail_timer.isActive(), 'the sharp view')
        asked = []
        with patch.object(w, '_queue_detail', lambda *_: asked.append(canvas.needs_detail())):
            move(4.)
        self.assertEqual(asked, [True])


class DialogsGoAway(Window):
    """A dialog of the main window stayed, hidden, for the whole session after it was closed, and with it the
    pictures it showed (a RAW develop dialog: two developed photos)."""

    def answer(self, act=None):
        box = QApplication.activeModalWidget()
        if box is None:
            QTimer.singleShot(10, lambda: self.answer(act))
            return
        if act is not None:
            act(box)
        box.reject()

    def test_closed_dialogs_are_deleted(self):
        from tone_relay.i18n import exec_localized
        w = self.w
        self.open('a.jpg')
        before = len(w.findChildren(QDialog))
        with patch.object(self.desktop, 'exec_localized', exec_localized), \
                patch.object(self.desktop.shortcuts, 'exec_localized', exec_localized):
            for show in (w._develop_options, w._show_shortcuts, w._preferences, w._model_center, w._search_tools,
                         lambda: self.desktop.MainWindow._alert(w, 'title', 'text')):
                w.models_checked = True
                QTimer.singleShot(10, self.answer)
                show()
                self.app.processEvents()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(len(w.findChildren(QDialog)), before)

    def test_a_trial_that_ends_after_its_dialog(self):
        from tone_relay.i18n import exec_localized
        from tone_relay import develop_dialog
        w = self.w
        self.open('a.jpg')
        load, started = develop_dialog.load_photo, []

        def slow(*args, **options):
            started.append(1)
            sleep(.4)
            return load(*args, **options)

        def try_it(dialog):
            dialog.preview()
            self.wait(lambda: started, 'the trial')
        with patch.object(self.desktop, 'exec_localized', exec_localized), \
                patch.object(develop_dialog, 'load_photo', slow):
            QTimer.singleShot(10, lambda: self.answer(try_it))
            w._develop_options()
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.wait(lambda: not w.jobs, 'the trial')
        self.assertEqual(self.raised, [])


class ModelsAreCheckedOnAWorker(Window):
    """The model library read every installed model's file for its SHA-256 on the interface thread: 12 s from a cold
    disk here, for 540 MB."""

    def test_the_library_opens_after_the_files_were_read_elsewhere(self):
        from tone_relay import model_store
        readers, shown = [], []

        class Library:
            def __init__(self, parent, models, image):
                shown.append(parent)

        def digest(path, *stamp):
            readers.append(threading.current_thread() is threading.main_thread())
            return ''
        kept = model_store._digest
        with patch.object(model_store, '_digest', model_store.lru_cache(digest)), \
                patch.object(self.desktop, 'ModelDialog', Library), patch.object(model_store, '_verify', self.verify):
            self.w._model_center()
            self.wait(lambda: shown, 'the library')
        self.assertIs(model_store._digest, kept)
        self.assertEqual((shown, self.w.models_checked), ([self.w], True))
        self.assertTrue(readers)
        self.assertNotIn(True, readers)

    def test_the_library_asked_for_twice_opens_once(self):
        """Pressed again while the files are read, two libraries opened, one on top of the other."""
        shown = []

        class Library:
            def __init__(self, parent, models, image):
                shown.append(parent)
        with patch.object(self.desktop, 'ModelDialog', Library), \
                patch.object(type(self.w.models), 'location', lambda *_: sleep(.02)):
            self.w._model_center()
            self.w._model_center()
            self.wait(lambda: shown and not self.w.jobs, 'the library')
            self.assertEqual(len(shown), 1)
            self.w._model_center()                      # (later it opens at once)
            self.assertEqual(len(shown), 2)

    @staticmethod
    def verify(path, part):
        from tone_relay import model_store
        return model_store._digest(path, 1) == part.sha256


class OriginalsAreCheckedByTheBatch(Window):
    """A photo with a match of its own scene is checked against the SHA-256 of its original. A batch read every
    original for that on the interface thread before it began: a hundred RAW files, one after another."""

    def test_the_interface_thread_does_not_read_the_originals(self):
        from tone_relay import same_scene
        from tone_relay.exports import Formats
        w = self.w
        self.open('a.jpg', 'b.jpg', 'c.jpg')
        for shot in w.photos:
            shot.match_p1 = {'status': 'same-scene-paired', 'route_version': same_scene.ROUTE_VERSION,
                             'cube': {'sha256': ''}, 'source_file': '', 'decode': ''}
            shot.match = SimpleNamespace(lut=None, parts=())
        readers, given = [], []

        def batch(photos, *_, **__):
            given.extend(photos)
            return []
        with patch.object(same_scene, 'file_sha256', lambda path: readers.append(
                threading.current_thread() is threading.main_thread()) or 'x'), \
                patch.object(self.desktop, 'process_batch', batch):
            w._run_batch(w.photos, None, self.folder, '_x', Formats(jpeg=True), None)
            self.wait(lambda: w.batch_job is None, 'the batch')
        self.assertEqual(readers, [False] * 3)
        self.assertEqual([(photo.match, photo.match_p1) for photo in given], [(None, None)] * 3)     # (refused, as before)


class ClosingWithWorkUnderWay(Window):
    """A closing window waited for every job without a limit, disabled and without a word: 20 s for a full-size RAF on
    a two-core machine, for ever with a stuck one. An export could not be left at all."""

    def job(self, seconds, **options):
        ended = []

        def work(report):
            until = monotonic() + seconds
            while monotonic() < until:
                sleep(.02)
                if options.get('steps'):
                    report('step')
            ended.append(True)
        self.w._job(work, lambda *_: None, busy=False, writes_file=options.get('writes_file', False))
        return ended

    def close(self):
        began = monotonic()
        self.w.close()
        self.wait(lambda: self.w.closed, 'closed', 40)
        return monotonic() - began

    def test_work_with_steps_ends_at_the_next_one(self):
        ended = self.job(30., steps=True)
        self.wait(lambda: self.w.jobs, 'under way')
        self.assertLess(self.close(), 1.5)
        self.assertEqual((ended, self.w.jobs), ([], {}))

    def test_work_that_cannot_be_stopped_is_left_after_a_while(self):
        ended = self.job(4.)
        with patch.object(self.desktop, 'CLOSE_WAIT', .8):
            spent = self.close()
        self.assertTrue(.7 < spent < 3., spent)
        self.assertEqual(len(self.w.jobs), 1)
        self.wait(lambda: ended, 'the job (its thread belongs to this test process)')
        self.app.processEvents()

    def test_a_file_the_user_asked_for_has_more_time(self):
        ended = self.job(2., writes_file=True)
        with patch.object(self.desktop, 'CLOSE_WAIT', .3):
            self.close()
        self.assertEqual((ended, self.w.jobs), ([True], {}))

    def test_edits_are_saved_before_the_window_goes(self):
        self.open('a.jpg')
        for _ in range(self.w.pool.maxThreadCount()):
            self.job(3.)
        self.expose(.6)
        with patch.object(self.desktop, 'CLOSE_WAIT', .5):
            self.close()
        self.assertEqual(self.stored('a.jpg')[0], .6)
        self.wait(lambda: self.w.pool.activeThreadCount() == 0, 'the jobs')

    def answer(self, text):
        """Answer the next question of the window with its button `text`."""
        asked = []

        def respond(box):
            asked.append(box.text())
            next(button for button in box.buttons() if button.text() == text).click()
        self.enterContext(patch.object(self.desktop, 'exec_localized', respond))
        return asked

    def export(self, workers=1):
        from tone_relay.exports import Formats
        self.open('a.jpg', 'b.jpg', 'c.jpg')
        out = self.folder / 'out'
        out.mkdir()
        real, began = self.desktop.process_batch, []

        def slow(photos, *args, progress, **options):
            def told(event):
                progress(event)
                if '寫入' in event.text:
                    began.append(event)
                    sleep(.8)
                    progress(event)
            return real(photos, *args, progress=told, **options)
        self.enterContext(patch.object(self.desktop, 'process_batch', slow))
        self.w._run_batch(self.w.photos, None, out, '_x', Formats(jpeg=True), None, workers=workers)
        self.wait(lambda: len(began) >= 2, 'the second photo')
        return out

    def test_an_export_goes_on_unless_the_user_says_otherwise(self):
        out = self.export()
        asked = self.answer('繼續匯出')
        self.w.close()
        self.assertEqual((len(asked), self.w.closing, self.w.closed), (1, False, False))
        with patch.object(self.desktop, 'exec_localized', lambda box: None):
            self.wait(lambda: self.w.batch_job is None, 'the export')
        self.assertEqual(sorted(path.name for path in out.iterdir()), [f'{n}_x_Rendered.jpg' for n in 'abc'])

    def test_an_export_that_is_stopped_leaves_whole_files_only(self):
        out = self.export()
        self.answer('停止並關閉')
        self.assertLess(self.close(), 3.)
        self.assertEqual([path.name for path in out.iterdir()], ['a_x_Rendered.jpg'])
        with Image.open(out / 'a_x_Rendered.jpg') as image:
            image.load()

    def test_the_user_is_asked_before_edits_are_given_up(self):
        self.open('a.jpg')
        other = self.lock()
        self.enterContext(patch.object(EditStore, 'connect',
                                       lambda store, wait=0.: sqlite3.connect(store.location, timeout=.05)))
        self.expose(.4)
        asked = []

        def respond(box):
            asked.append(box.text())
            if len(asked) == 2:
                other.execute('ROLLBACK')
            next(button for button in box.buttons() if button.text() == '再試一次').click()
        with patch.object(self.desktop, 'exec_localized', respond):
            self.close()
        self.assertEqual(len(asked), 2)
        self.assertIn('1 張照片的編輯還沒有儲存', asked[0])
        self.assertEqual(self.stored('a.jpg')[0], .4)


SESSION = '''
import sys, time
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import QSettings, QTimer
from tone_relay import desktop
folder = Path(sys.argv[1])
build = desktop.MainWindow.__init__
desktop.MainWindow.__init__ = lambda self, **_: build(
    self, settings=QSettings(str(folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder)

def go():
    w, = (w for w in desktop.QApplication.topLevelWidgets() if isinstance(w, desktop.MainWindow))
    if w.current is None:
        w.add_files([str(folder / 'a.jpg')])
    if w.current.photo is None:
        QTimer.singleShot(50, go)
        return
    w._change_photo('x', grade=replace(w.current.grade, exposure=.7))
    w._job(lambda _: time.sleep(600), lambda *_: None)
    w.close()
show = desktop.MainWindow.show
desktop.MainWindow.show = lambda self: (show(self), QTimer.singleShot(0, go))
desktop.main()
'''


QUIT = '''
import sys, time
from pathlib import Path
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QMessageBox
from tone_relay import desktop
from tone_relay.exports import Formats
folder = Path(sys.argv[1])
(folder / 'out').mkdir()
build, show, real = desktop.MainWindow.__init__, desktop.MainWindow.show, desktop.process_batch
desktop.MainWindow.__init__ = lambda self, **_: build(
    self, settings=QSettings(str(folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder)
desktop.process_batch = lambda *k, progress, **v: real(
    *k, progress=lambda event: (progress(event), '寫入' in event.text and time.sleep(.4)), **v)

def answer(text):
    box = desktop.QApplication.activeModalWidget()
    if not isinstance(box, QMessageBox):
        QTimer.singleShot(20, lambda: answer(text))
        return
    print(box.windowTitle(), [button.text() for button in box.buttons()], flush=True)
    if text is None:
        desktop.QApplication.quit()                 # (at the notice that the export is finished)
    else:
        next(button for button in box.buttons() if button.text() == text).click()

def go(w):
    if w.current is None:
        w.add_files([str(folder / f'{name}.jpg') for name in 'abc'])
    if w.current.photo is None:
        QTimer.singleShot(50, lambda: go(w))
        return
    w._run_batch(w.photos, None, folder / 'out', '_x', Formats(jpeg=True), None)
    def leave():
        QTimer.singleShot(50, lambda: answer(sys.argv[2]))
        desktop.QApplication.quit()
        print('cancelled', w.batch_cancel is not None and w.batch_cancel.is_set() and not w.closing, flush=True)
        if not w.closing:
            answer(None)
    QTimer.singleShot(300, leave)
desktop.MainWindow.show = lambda self: (show(self), QTimer.singleShot(0, lambda: go(self)))
desktop.main()
'''


class QuitDuringABatch(unittest.TestCase):
    """Cmd+Q while photos were exported: Qt closes the batch's own window first, which means "stop after this photo".
    The export ended early without a question, and the program stayed open."""

    def quit(self, answer):
        with TemporaryDirectory(ignore_cleanup_errors=True) as name:
            folder = Path(name).resolve()
            for index, letter in enumerate('abc'):
                photo(folder / f'{letter}.jpg', 60 + 40 * index)
            root = Path(__file__).resolve().parents[1]
            homes = {key: name for key in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME',
                                           'XDG_STATE_HOME', 'XDG_CACHE_HOME')}
            done = subprocess.run([sys.executable, '-X', 'utf8', '-c', QUIT, name, answer], cwd=root, timeout=120,
                                  capture_output=True, text=True,
                                  env={**os.environ, **homes, 'PYTHONPATH': str(root), 'QT_QPA_PLATFORM': 'offscreen'})
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            log, = folder.rglob('crash-*.log')
            self.assertIn('session ended', log.read_text(encoding='utf-8'))
            return done.stdout.splitlines(), sorted(path.name for path in (folder / 'out').iterdir())

    def test_the_export_goes_on_when_the_user_says_so(self):
        lines, files = self.quit('繼續匯出')
        self.assertEqual(files, ['a_x_Rendered.jpg', 'b_x_Rendered.jpg', 'c_x_Rendered.jpg'])
        self.assertEqual(lines[1], 'cancelled False')
        self.assertIn("['繼續匯出', '停止並關閉']", lines[0])          # (by the buttons: macOS keeps no title of a message box)
        # ... and Quit at the notice that it is finished works (a box with two buttons and no way out ignored it)
        self.assertIn("'完成'", lines[2])

    def test_the_program_ends_when_the_user_says_so(self):
        lines, files = self.quit('停止並關閉')
        self.assertLess(len(files), 3)
        self.assertEqual((len(lines), lines[1]), (2, 'cancelled False'))


class TheProgramEnds(unittest.TestCase):
    def test_on_windows_the_process_is_terminated(self):
        """ExitProcess (os._exit) runs the libraries' detach code after ending the other threads and can wait for a
        lock one of them held. Run here with a kernel that only records; NOT run on Windows."""
        import ctypes
        from tone_relay import desktop
        calls = []

        class Kernel:
            class Call:
                def __init__(self, *name):
                    self.name = name

                def __call__(self, *arguments):
                    calls.append((*self.name, *arguments))
                    return 77
            GetCurrentProcess, TerminateProcess = Call('current'), Call('terminate')
        with patch.object(ctypes, 'WinDLL', lambda name: Kernel, create=True), patch.object(desktop, '_WINDOWS', True), \
                patch.object(desktop.os, '_exit', lambda code: calls.append(('exit', code))):
            desktop._end_process(3)
        self.assertEqual(calls, [('current',), ('terminate', 77, 3), ('exit', 3)])

    def test_with_a_job_that_never_does(self):
        """From start to exit in a process of its own: a regular exit would wait for the job's thread."""
        with TemporaryDirectory(ignore_cleanup_errors=True) as name:
            folder = Path(name).resolve()
            photo(folder / 'a.jpg')
            root = Path(__file__).resolve().parents[1]
            homes = {key: name for key in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME',
                                           'XDG_STATE_HOME', 'XDG_CACHE_HOME')}
            began = monotonic()
            done = subprocess.run([sys.executable, '-X', 'utf8', '-c', SESSION, name], cwd=root, timeout=120,
                                  capture_output=True, text=True,
                                  env={**os.environ, **homes, 'PYTHONPATH': str(root), 'QT_QPA_PLATFORM': 'offscreen'})
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            self.assertLess(monotonic() - began, 90.)
            store = EditStore(folder / 'photo-edits.sqlite3')
            self.assertEqual(store.read_many([folder / 'a.jpg'])[folder / 'a.jpg'].grade.exposure, .7)
            log, = folder.rglob('crash-*.log')
            self.assertIn('closed with work still running', log.read_text(encoding='utf-8'))


class CrashLog(unittest.TestCase):
    def test_the_windows_filter_is_taken_out_when_the_interpreter_ends(self):
        """Read against the documentation (SetUnhandledExceptionFilter, ctypes callbacks) and run here with a
        kernel that only records: the callback's code is gone after the interpreter, the filter must be too."""
        import ctypes
        from tone_relay import desktop
        set_filters, at_exit = [], []

        class Kernel:
            class SetUnhandledExceptionFilter:
                argtypes = restype = None

                def __call__(self, function):
                    kind, = self.argtypes
                    assert isinstance(function, kind) and self.restype is ctypes.c_void_p
                    set_filters.append(ctypes.cast(function, ctypes.c_void_p).value)
                    return FORMER

            SetUnhandledExceptionFilter = SetUnhandledExceptionFilter()

        for FORMER, expected in ((0x12340, 0x12340), (None, None)):
            # A file, as the program uses. A pipe holds 4 kB on Windows: with enough threads the stacks do not fit, and
            # the write waited for a reader for ever (15 minutes on the hosted Windows machine, 2026-12-26).
            log = TemporaryFile()
            self.addCleanup(log.close)
            set_filters.clear(), at_exit.clear()
            with patch.object(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE, create=True), \
                    patch.object(ctypes, 'WinDLL', lambda name: Kernel, create=True), \
                    patch.object(desktop.atexit, 'register', lambda *call: at_exit.append(call)), \
                    patch.object(desktop, '_unhandled', None):
                desktop._watch_unhandled(log.fileno())
                self.assertEqual(set_filters, [ctypes.cast(desktop._unhandled, ctypes.c_void_p).value])
                self.assertEqual(desktop._unhandled(None), 0)               # what Windows calls: continue the search
                (function, *arguments), = at_exit
                function(*arguments)
                self.assertEqual(set_filters[1:], [expected])
            log.seek(0)
            text = log.read().decode()
            self.assertIn('Unhandled Windows exception', text)
            self.assertIn('test_the_windows_filter_is_taken_out', text)

    def test_exceptions_of_slots_and_threads_are_in_the_sessions_log(self):
        script = '''
import logging, sys, threading
sys.stderr = sys.stdout = None              # pythonw
from PySide6.QtCore import QCoreApplication, QTimer
from tone_relay import desktop
desktop._enable_crash_log()
app = QCoreApplication([])
def a_slot():
    logging.getLogger('tone_relay.lama').warning('repair %d failed', 7)
    raise ValueError('of a slot')
def a_thread(): raise KeyError('of a thread')
QTimer.singleShot(0, a_slot)
threading.Thread(target=a_thread, name='worker-7').start()
QTimer.singleShot(300, app.quit)
app.exec()
'''
        with TemporaryDirectory(ignore_cleanup_errors=True) as name:
            root = Path(__file__).resolve().parents[1]
            homes = {key: name for key in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'XDG_STATE_HOME')}
            done = subprocess.run([sys.executable, '-X', 'utf8', '-c', script], cwd=root, timeout=120,
                                  capture_output=True, text=True,
                                  env={**os.environ, **homes, 'PYTHONPATH': str(root), 'QT_QPA_PLATFORM': 'offscreen'})
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            log, = Path(name).rglob('crash-*.log')
            text = log.read_text(encoding='utf-8')
        for line in ('warning tone_relay.lama: repair 7 failed', 'in a_slot', 'ValueError: of a slot', 'in thread worker-7', 'in a_thread', "KeyError: 'of a thread'"):
            self.assertIn(line, text)

    def test_a_filter_that_cannot_be_set_leaves_the_log(self):
        from tone_relay import desktop
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder, patch.object(desktop, '_crash_file', None), \
                patch.object(desktop, '_WINDOWS', True), patch.object(desktop.faulthandler, 'enable'), \
                patch.object(desktop, '_log_python_errors'), patch.object(desktop.sys, 'platform', 'win32'), \
                patch.dict(os.environ, {'LOCALAPPDATA': folder}), \
                patch.object(desktop, '_watch_unhandled', side_effect=OSError('no kernel32')):
            desktop._enable_crash_log()
            self.assertIsNotNone(desktop._crash_file)
            desktop._crash_file.close()
            log, = Path(folder).rglob('crash-*.log')
            self.assertIn('no kernel32', log.read_text(encoding='utf-8'))


class GraphicsDriverThatDoesNotAnswer(unittest.TestCase):
    """wgpu waits for the GPU's answer without a limit (GPUPromise._sync_wait: Event.wait()). A driver that hung held
    the accelerator's lock, and with it every later preview and export, for ever."""

    def setUp(self):
        from tone_relay import color_gpu
        self.gpu = color_gpu
        self.accelerator = color_gpu.ColorAccelerator()
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        self.image = np.random.default_rng(3).random((8, 9, 3), dtype=np.float32)
        self.cube = np.random.default_rng(4).random((5, 5, 5, 3), dtype=np.float32)
        self.expected = self.gpu.apply_cube(self.image, self.cube)

    def answer_in_time(self):
        """What a preview and an export at the same time get, in seconds and as pictures."""
        results = []
        began = monotonic()
        threads = [threading.Thread(target=lambda: results.append(self.accelerator.apply(self.image, self.cube)), daemon=True)
                   for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20.)
        self.assertEqual(len(results), 2, 'still waiting for the GPU')
        for result in results:
            np.testing.assert_array_equal(result, self.expected)
        return monotonic() - began

    def test_an_answer_that_never_comes(self):
        class Mapper:
            def apply(_, image, cube):
                self.release.wait(60.)

        self.accelerator.attempted, self.accelerator.mapper = True, Mapper()
        with patch.object(self.gpu, 'ANSWER_LIMIT', .3, create=True):
            self.assertLess(self.answer_in_time(), 5.)
        self.assertIsNone(self.accelerator.mapper)                  # (not asked again: each time is the same wait)
        self.assertEqual(self.accelerator.label(), 'CPU · GPU 運算已切換')
        self.assertIn('did not answer', self.accelerator.detail)

    def test_a_driver_that_does_not_start(self):
        with patch.object(self.gpu, 'native_adapters', lambda _: self.release.wait(60.) and []), \
                patch.object(self.gpu, 'START_LIMIT', .3, create=True), \
                patch.dict(sys.modules, wgpu=type(sys)('wgpu')):
            self.assertLess(self.answer_in_time(), 5.)
        self.assertEqual(self.accelerator.label(), 'CPU · GPU 未啟用')

    def test_errors_and_answers_come_back(self):
        class Mapper:
            info = {'backend_type': 'Metal', 'device': 'M4'}

            def __init__(self, *_):
                pass

            apply = staticmethod(self.gpu.apply_cube)

        with patch.object(self.gpu, 'native_adapters', lambda _: [1]), patch.object(self.gpu, 'GpuLut', Mapper), \
                patch.dict(sys.modules, wgpu=type(sys)('wgpu')):
            self.answer_in_time()
            self.assertEqual((self.accelerator.label(), self.accelerator.detail), ('Metal · M4', ''))
            self.accelerator.mapper.apply = lambda *_: (_ for _ in ()).throw(RuntimeError('device lost'))
            self.answer_in_time()
        self.assertEqual((self.accelerator.mapper, self.accelerator.detail), (None, 'device lost'))


class LeftOverResults(unittest.TestCase):
    """A program that ended while it kept an AI RAW result left the unfinished file (240 MB for 40 MP) for good."""

    def test_old_unfinished_results_are_removed_and_new_ones_left(self):
        from tone_relay import raw_denoise
        with TemporaryDirectory() as folder, patch.object(raw_denoise, '_CACHE', Path(folder)):
            old, new, whole = (Path(folder) / name for name in ('tmpa.part', 'tmpb.part', 'key.npy'))
            for path in (old, new, whole):
                path.write_bytes(b'x')
            os.utime(old, (1, 1))
            os.utime(whole, (1, 1))
            raw_denoise._trim()
            self.assertEqual(sorted(path.name for path in Path(folder).iterdir()), ['key.npy', 'tmpb.part'])


if __name__ == '__main__':
    unittest.main()
