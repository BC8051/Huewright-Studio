"""Deep test of the 3.1 integration, tester 4: the suite, the speed, the memory, the files (docs/studio/INTEGRATION-3.1.md)."""
from contextlib import redirect_stderr
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread, current_thread, main_thread
from time import time_ns
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import test_beside31 as files  # noqa: E402
import test_eye_view31 as views  # noqa: E402
import numpy as np  # noqa: E402
from tone_relay import beside, compute, depth, desktop, eye_view, eyes, light_scene, sidecar  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.relight import StudioLight  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class SampleServer(unittest.TestCase):
    """scripts/fetch_raw_qa.py and fetch_new_cameras.py: a server that does not answer is no fault of the program (exit code
    75, qa-28.yml then says that the tests did not run); a file that is another one than the list says is one."""
    FILE = b'photo' * 40_000

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import fetch_raw_qa
        cls.scripts = fetch_raw_qa
        good = cls.FILE

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                kind = self.path.strip('/')
                if kind in ('503', '429', '404', '403'):
                    self.send_error(int(kind))
                    return
                self.send_response(200)
                data = {'other': b'other' * 40_000, 'page': b'<html>maintenance</html>'}.get(kind, good)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data[:len(data) // 2] if kind == 'cut' else data)

            def log_message(self, *_):
                pass

        cls.server = HTTPServer(('127.0.0.1', 0), Answer)
        Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        sys.path.remove(str(ROOT / 'scripts'))

    def record(self, kind, port=None):
        return (kind + '.raf', f'http://127.0.0.1:{port or self.server.server_port}/{kind}', len(self.FILE),
                sha256(self.FILE).hexdigest())

    def code(self, folder, *kinds):
        """The exit code of the script for these answers: 0, `NO_ANSWER`, or 1 for an error it does not swallow."""
        records = [self.record(kind) if kind != 'nobody' else self.record(kind, 1) for kind in kinds]
        try:
            with redirect_stderr(StringIO()) as said:
                self.scripts.or_no_answer(lambda: self.scripts.fetch_all(folder, records))
            return 0
        except SystemExit as end:
            self.assertIn('nothing about the program', said.getvalue())
            return end.code
        except Exception:           # noqa: BLE001 - Python ends with 1 and the trace
            return 1

    def test_what_is_the_servers_fault_and_what_is_not(self):
        for kinds, expected in ((('good',), 0), (('503',), 75), (('429',), 75), (('nobody',), 75), (('cut',), 75),
                                (('404',), 1), (('403',), 1), (('other',), 1), (('page',), 1),
                                (('good', '503', 'nobody'), 75),
                                (('503', 'other'), 1), (('nobody', 'good', '404'), 1)):    # (the real one is not hidden)
            with self.subTest(kinds), TemporaryDirectory() as folder:
                self.assertEqual(self.code(Path(folder), *kinds), expected)
                self.assertEqual([path.name for path in Path(folder).iterdir()], ['good.raf'] if 'good' in kinds else [])

    def test_a_silent_server_has_a_stand_in_with_the_same_files(self):
        base = f'http://127.0.0.1:{self.server.server_port}/'
        for origin, name, expected in (
                ('503', 'photo.raf', 0), ('404', 'photo.raf', 1), ('other', 'photo.raf', 1),      # (asked only for silence)
                ('503', 'other', 1), ('503', '404', 75), ('503', '503', 75)):
            with (self.subTest(origin=origin, name=name), TemporaryDirectory() as folder,
                    patch.object(self.scripts, 'ORIGIN', base), patch.object(self.scripts, 'MIRROR', base)):
                record = (name, base + origin, len(self.FILE), sha256(self.FILE).hexdigest())
                with patch.object(self, 'record', lambda kind: record):
                    self.assertEqual(self.code(Path(folder), name), expected)
                self.assertEqual(len(list(Path(folder).iterdir())), int(expected == 0))

    def test_the_workflow_does_not_count_them_as_passed(self):
        workflow = (ROOT / '.github/workflows/qa-28.yml').read_text(encoding='utf-8')
        fetch, tests, last = (workflow.index(text) for text in (
            'python scripts/fetch_new_cameras.py', 'test_new_cameras301.Samples', "steps.newer.outputs.files == 'no-answer'"))
        self.assertLess(fetch, tests)
        self.assertLess(tests, last)
        self.assertIn('if [ "$code" != 75 ]; then exit "$code"; fi', workflow)
        self.assertIn('exit 1', workflow[last:])
        self.assertNotIn('- name:', workflow[last:])        # nothing after it: `failure()` steps would call it a failed test


class LargeFolder(unittest.TestCase):
    def test_the_rest_of_a_large_folder_is_not_gone_through_for_every_photo(self):
        """What there was no time for was made into a set anew for each photo, on the interface thread: 0.3 s for 2500
        photos, 1.6 s for 6000, and once more after every part of the folder that was looked at."""
        asked = [0]

        class Name(str):
            def __hash__(self):
                asked[0] += 1
                return super().__hash__()

        class Window(beside.SettingsBeside):
            closing = closed = False
            sidecar_pool = None
            _job = staticmethod(lambda work, complete, **_: complete(work(None), None))
            _sidecars_found = staticmethod(lambda found: None)

            def _look_beside(self, paths, seconds, names=None):
                return (), paths[50:]

            def _look_for_moved(self, paths):
                moved.append(len(paths))

        moved, count = [], 500
        Window()._look_later(tuple(Name(number) for number in range(count)))
        self.assertEqual(moved, [50] * (count // 50))
        self.assertLess(asked[0], 20 * count)


class FolderThatWasChangedElsewhere(files.Window):
    """A folder that comes back with other settings beside every photo. The comparison with the edits here (2 to 3 ms a photo)
    was made on the interface thread: 1.9 s for 600 photos."""
    COUNT = beside.FEW + 8

    def setUp(self):
        super().setUp()
        for number in range(self.COUNT):
            self.photo(f'p{number:02d}.jpg', number, (30, 40))
        w = self.window()
        self.change(w, w.photos, .5)
        self.close(w)
        for number in range(self.COUNT):
            path = self.folder / f'p{number:02d}.jpg'
            file = sidecar.find(path).file
            # (every fourth says the same as the catalog, in a file that is a later one)
            state = EditSettings(grade=files.replace(Color(), exposure=.5 if number % 4 == 0 else 1.5))
            file.write_bytes(sidecar.packet_for(path, state, CatalogMark(rating=3), adobe=False))
            os.utime(file, ns=(time_ns() + 10**10,) * 2)
        self.compared, self.gate, same = [], Event(), EditSettings.says_the_same

        def held(one, other):
            by_window = current_thread() is main_thread()
            self.compared.append(by_window)
            by_window or self.gate.wait(30)
            return same(one, other)
        self.enterContext(patch.object(EditSettings, 'says_the_same', held))

    def change(self, w, shots, value):
        w._record_edit('曝光', [desktop.PhotoChange.apply(shot, grade=files.replace(shot.grade, exposure=value)) for shot in shots])
        self.quiet(w)

    def open_again(self):
        w = self.window(folder=False)
        w.browse_folder(self.folder, root=True)
        self.wait(lambda: len(w.photos) == self.COUNT and self.compared, 'the folder is open')
        return w

    def done(self, w):
        self.gate.set()
        self.wait(lambda: not w.jobs, 'compared')
        self.quiet(w)

    def test_the_window_does_not_compare_and_the_files_count(self):
        w = self.open_again()                           # (shown at once, with what is known here)
        self.assertEqual({files.exposure(shot) for shot in w.photos}, {.5})
        self.done(w)
        self.assertNotIn(True, self.compared)
        self.assertEqual([files.exposure(shot) for shot in w.photos], [.5 if n % 4 == 0 else 1.5 for n in range(self.COUNT)])
        self.assertEqual({shot.catalog_mark.rating for shot in w.photos}, {3})
        self.assertEqual((self.asked, self.said), ([], []))
        self.close(w)
        w = self.window()                               # (and it is remembered)
        self.assertEqual([files.exposure(shot) for shot in w.photos], [.5 if n % 4 == 0 else 1.5 for n in range(self.COUNT)])

    def test_a_photo_that_is_edited_meanwhile_keeps_that_edit(self):
        w = self.open_again()
        shot = w.photos[1]
        self.answer = False
        w._record_edit('曝光', [desktop.PhotoChange.apply(shot, grade=files.replace(shot.grade, exposure=.9))])
        self.done(w)
        self.assertEqual(files.exposure(shot), .9)
        self.assertEqual(files.exposure(w.photos[2]), 1.5)
        self.assertEqual(w.sidecar_differs[shot].grade.exposure, 1.5)       # (asked about when it is shown)


class EyesThatWereChosen(unittest.TestCase):
    """The places the user chose are the one thing in the store the photos do not give again. Only a damaged database is put
    aside: not a whole one, because of what it was asked."""

    def test_a_question_that_cannot_be_asked_does_not_throw_them_away(self):
        with TemporaryDirectory() as folder:
            eyes.EyeStore(folder).choose('/photos/a.jpg', (10, 20), (.3, .4))
            odd = '/photos/caf\udce9.jpg'               # (a name with a byte that is no UTF-8; on Windows half a character)
            self.assertIsNone(eyes.EyeStore(folder).get(odd, (10, 20)))
            eyes.EyeStore(folder).choose(odd, (10, 20), (.5, .6))
            eyes.EyeStore(folder).put('/photos/b.jpg', (10, 20), eyes.Found('faces', (.5, .5), object()))    # no such number
            eyes.EyeStore(folder).put('/photos/b.jpg', ('?', object()), eyes.Found('faces', (.5, .5), .2))
            self.assertEqual(eyes.EyeStore(folder).get('/photos/a.jpg', (10, 20)).point, (.3, .4))
            self.assertEqual(eyes.EyeStore(folder).get(odd, (10, 20)).point, (.5, .6))
            self.assertEqual([path.name for path in Path(folder).iterdir()], [eyes.EyeStore.NAME])


class MemoryOfTheEyes(views.Window):
    """Measured on 200 photos of 24 MP: 187 MB of decoded pieces and 38 MB of cells stayed until the program ended, however long
    ago the eyes had been looked at; up to 288 MB are allowed."""

    def held(self):
        own = self.w.eyes
        return own.cells.bytes, len(own.shown_cell), eyes._pieces.bytes

    def test_they_are_given_back_some_time_after_the_last_look(self):
        w, own = self.w, self.w.eyes
        self.addCleanup(own.unused.setInterval, own.unused.interval())
        self.assertEqual(own.unused.interval(), eye_view.UNUSED)
        photo = eyes._Photo('one', (1, 1), 600, 400)

        def look():
            eyes._pieces.put(photo, 0, 0, frame, None)
            w._set_gallery(True)
            own.set_only(True)
            self.wait(lambda: own.cells.bytes and not own.running and own.shown_cell, 'the cells')
        frame = views.frame((600, 400))
        for leave in (lambda: own.set_only(False), lambda: w._set_gallery(False), lambda: (w._set_gallery(False), own.enter(), own.leave())):
            own.unused.setInterval(eye_view.UNUSED)
            look()
            own._give_back()                            # (while they are looked at: nothing)
            self.assertTrue(all(self.held()))
            own.unused.setInterval(150)
            leave()
            self.assertTrue(all(self.held()))           # (not at once: the key goes to and fro)
            self.wait(lambda: self.held() == (0, 0, 0), 'the memory was not given back')
        look()                                          # ... and they come again
        self.assertTrue(all(self.held()))


class MemoryOfTheLamps(unittest.TestCase):
    def test_the_maps_of_a_photo_go_with_the_photo(self):
        """Not only with the next photo that has lamps: after the last one the scenes of up to four photos stayed for good."""
        light_scene.forget()
        self.addCleanup(light_scene.forget)
        optics = Optics(light_model=2, studio_lights=(StudioLight(use_depth=False),))
        frame = np.full((300, 400, 3), 20000, np.uint16)
        scene, _ = light_scene.for_photo(frame, optics, gpu=False)
        light_scene.found(frame, 'parts', lambda image: image.copy())
        item = light_scene._known[0]
        self.assertIs(light_scene.for_photo(frame, optics, gpu=False)[0], scene)
        self.assertTrue(item.scenes and 'parts' in item.maps)
        del frame
        self.assertEqual((item.frame(), item.scenes, item.maps, item.analysis), (None, {}, {}, None))


class MemoryOfTheDepthModel(unittest.TestCase):
    def test_its_session_does_not_keep_what_a_run_needed(self):
        """220 MB stayed for as long as the program ran after the first photo with a lamp, rays or a lens blur."""
        made = []

        class Session:
            def __init__(self, path, sess_options, providers):
                made.append(sess_options)

            def disable_fallback(self):
                pass

            def get_providers(self):
                return [compute.CPU]

            def run(self, _names, inputs):
                return [np.linspace(0, 1, inputs['pixel_values'][0, 0].size, dtype=np.float32).reshape(1, *inputs['pixel_values'].shape[2:])]

        with TemporaryDirectory() as folder, patch('onnxruntime.InferenceSession', Session), patch.dict(depth._SESSIONS, clear=True), \
                patch.object(depth, 'store', lambda: SimpleNamespace(model_path=lambda _: Path(folder) / 'model.onnx')):
            (Path(folder) / 'model.onnx').write_bytes(b'x')
            depth.relative_depth(np.zeros((60, 90, 3), np.uint16), gpu=False)
        self.assertEqual([(options.enable_cpu_mem_arena, options.enable_mem_pattern) for options in made], [(False, False)])


if __name__ == '__main__':
    unittest.main()
