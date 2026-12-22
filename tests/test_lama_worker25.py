"""Studio 2.5: LaMa's ONNX Runtime session lives in a helper interpreter (2026-12-22).

ONNX Runtime's Python binding keeps the interpreter lock while it creates a session. For LaMa that was 2.4 s
(Apple silicon), 6.1 s (Intel) and 14.4-17.7 s (Windows) on the hosted runners: the first AI repair after the app
started froze the window that long, and the Windows package check failed on it again and again. The session now
lives in tone_relay/lama_worker.py; the editor waits on a pipe, without the lock. Same runtime, options and arrays.
"""
import os
from pathlib import Path
import sys
import tempfile
import threading
from time import perf_counter, sleep
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import lama


def longest_stall(work):
    """Longest gap between 5 ms ticks of this thread while `work` runs on another one."""
    done, out = threading.Event(), {}

    def run():
        try:
            out['value'] = work()
        except Exception as error:      # noqa: BLE001 - handed back to the test
            out['error'] = error
        done.set()

    thread = threading.Thread(target=run)
    last, longest = perf_counter(), 0.
    thread.start()
    while not done.is_set():
        sleep(.005)
        now = perf_counter()
        longest, last = max(longest, now - last), now
    thread.join()
    if 'error' in out:
        raise out['error']
    return longest, out['value']


class Worker(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lama.clear_session)
        patcher = patch.object(lama, '_worker_broken', False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_model_error_keeps_its_class_name_for_the_retry_policy(self):
        """_infer decides between 'check the model' and 'retry once' by type(error).__name__."""
        import onnxruntime as ort
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / 'broken.onnx'
            bad.write_bytes(b'not an onnx model')
            with self.assertRaises(Exception) as here:
                ort.InferenceSession(str(bad), providers=['CPUExecutionProvider'])
            with self.assertRaises(Exception) as there:
                lama._WorkerSession(bad).close()
        self.assertEqual(type(there.exception).__name__, type(here.exception).__name__)
        self.assertFalse(lama._worker_broken)

    def test_a_worker_that_dies_is_an_ordinary_failure_and_is_cleaned_up(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / 'dies.py'
            script.write_text('import sys\nsys.stderr.write("boom\\n")\nsys.exit(3)\n', encoding='utf-8')
            with patch.object(lama, '_WORKER', script):
                with self.assertRaisesRegex(RuntimeError, r'exit 3.*boom'):
                    lama._WorkerSession(Path(folder) / 'model.onnx')

    def test_no_helper_interpreter_falls_back_to_this_process(self):
        class Local:
            closed = False

            def get_providers(self):
                return ['CPUExecutionProvider']

            def get_inputs(self):
                return [port('image', 3), port('mask', 1)]

            def get_outputs(self):
                return [port('output', 3)]

        def port(name, channels):
            return type('P', (), dict(name=name, type='tensor(float)', shape=[1, channels, 512, 512]))()

        local = Local()
        with patch.object(lama.subprocess, 'Popen', side_effect=OSError('no interpreter')), \
                patch.object(lama, '_local_session', return_value=local) as made:
            with self.assertLogs(lama.__name__, level='WARNING'):
                self.assertIs(lama._open_session(Path('x.onnx')), local)
            self.assertTrue(lama._worker_broken)
            self.assertIs(lama._open_session(Path('x.onnx')), local)    # no second attempt this session
        self.assertEqual(made.call_count, 2)

    def test_the_switch_keeps_the_session_in_this_process(self):
        with patch.dict(os.environ, {'TONERELAY_LAMA_WORKER': '0'}):
            self.assertFalse(lama._use_worker())
        with patch.dict(os.environ, {'TONERELAY_LAMA_WORKER': '1'}):
            self.assertTrue(lama._use_worker())

    def test_the_worker_imports_nothing_of_the_editor(self):
        imports = {line.split()[1].split('.')[0] for line in Path(lama._WORKER).read_text(encoding='utf-8').splitlines()
                   if line.strip().startswith(('import ', 'from '))}
        self.assertEqual(imports, {'json', 'math', 'struct', 'sys', 'numpy', 'onnxruntime'})


@unittest.skipUnless(lama.MODEL.is_file(), 'needs the bundled LaMa weights (tone_relay/assets/lama.onnx)')
class Model(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lama.clear_session)
        patcher = patch.object(lama, '_worker_broken', False)
        patcher.start()
        self.addCleanup(patcher.stop)
        rng = np.random.default_rng(7)
        self.image = (rng.random((512, 512, 3)) * 65535).astype(np.uint16)
        self.mask = np.zeros((512, 512), np.uint8)
        self.mask[180:330, 150:360] = 255

    def repair(self, worker):
        lama.clear_session()
        with patch.dict(os.environ, {'TONERELAY_LAMA_WORKER': '1' if worker else '0'}):
            stall, result = longest_stall(lambda: lama.inpaint_patch(self.image, self.mask,
                                                                     required_model=lama.MODEL))
            kind = type(lama._session).__name__
        return stall, result, kind

    def test_the_window_keeps_running_and_the_pixels_are_the_same(self):
        stall, remote, kind = self.repair(True)
        self.assertEqual(kind, '_WorkerSession')
        self.assertLess(stall, .5, f'the interpreter lock was held {stall:.2f} s while LaMa started')
        _, local, kind = self.repair(False)
        self.assertEqual(kind, 'InferenceSession')
        np.testing.assert_array_equal(remote, local)
        print(f'LaMa first repair: longest interface stall {stall:.3f} s with the worker', file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
