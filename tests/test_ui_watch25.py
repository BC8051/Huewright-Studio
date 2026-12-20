"""tone_relay.ui_watch: the measurement behind the hang check of 2026-12-20.

The hang: a worker kept Python's global lock inside one native call (ONNX Runtime session creation with a Core ML
compile) and the interface thread could not run. `ctypes.PyDLL` reproduces that mechanism on any platform: a
function called through it runs with the lock held.
"""
import ctypes
import os
import threading
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay.ui_watch import StallWatch  # noqa: E402


def keep_the_lock(seconds):
    """Block for `seconds` inside one native call without releasing the global lock."""
    if os.name == 'nt':
        ctypes.PyDLL('kernel32').Sleep(int(seconds * 1000))
    else:
        ctypes.PyDLL(None).usleep(int(seconds * 1_000_000))


class Watch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, seconds):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.01)

    def test_quiet_loop_records_nothing(self):
        watch = StallWatch(lambda: 'quiet')
        self.addCleanup(watch.stop)
        self.pump(.5)
        self.assertEqual(watch.stalls, [])
        self.assertEqual(watch.longest, 0.)

    def test_work_on_the_interface_thread_is_a_stall(self):
        watch = StallWatch(lambda: 'own work')
        self.addCleanup(watch.stop)
        self.pump(.2)
        sleep(1.2)
        self.pump(.2)
        self.assertEqual(len(watch.stalls), 1)
        self.assertGreater(watch.stalls[0][0], 1.)
        self.assertEqual(watch.stalls[0][1:], ('own work', 'own work'))

    def test_worker_keeping_the_global_lock_is_a_stall(self):
        """The mechanism of the report: the loop itself is idle, a worker holds the lock in a native call."""
        state = {'now': 'before'}
        watch = StallWatch(lambda: state['now'])
        self.addCleanup(watch.stop)
        self.pump(.2)
        worker = threading.Thread(target=keep_the_lock, args=(1.5,))
        worker.start()
        state['now'] = 'after'
        self.pump(2.2)
        worker.join()
        self.assertEqual(len(watch.stalls), 1, watch.stalls)
        self.assertGreater(watch.longest, 1.)
        self.assertLess(watch.longest, 2.2)
        watch.reset()
        self.assertEqual((watch.stalls, watch.longest), ([], 0.))

    def test_describe_failure_does_not_reach_the_editor(self):
        watch = StallWatch(lambda: 1 / 0)
        self.addCleanup(watch.stop)
        self.pump(.2)                                           # no exception out of the timer
        sleep(1.)
        self.pump(.2)
        self.assertEqual(watch.stalls[0][2], '?')

    def test_stalls_are_written_when_asked(self):
        from tempfile import TemporaryDirectory
        import json
        with TemporaryDirectory() as folder:
            target = os.path.join(folder, 'stalls.jsonl')
            before = os.environ.get('TONERELAY_UI_STALLS')          # CI collects the whole run's stalls there
            os.environ['TONERELAY_UI_STALLS'] = target
            self.addCleanup(lambda: os.environ.pop('TONERELAY_UI_STALLS', None) if before is None
                            else os.environ.__setitem__('TONERELAY_UI_STALLS', before))
            watch = StallWatch(lambda: 'logged')
            self.addCleanup(watch.stop)
            self.pump(.2)
            sleep(1.)
            self.pump(.2)
            # Editor windows left over from earlier tests of the same process have their own watch and write too.
            with open(target, encoding='utf-8') as handle:
                rows = [json.loads(line) for line in handle]
            row, = (row for row in rows if row['before'] == 'logged')
            self.assertGreater(row['seconds'], .8)


if __name__ == '__main__':
    unittest.main()
