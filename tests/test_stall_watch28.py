"""Studio 2.8: the stall watch can never hold the interface thread itself.

Owner hang report, 2026-12-24: back in the editor after a while in other applications, the beach ball for good. The
interface thread was inside `faulthandler.dump_traceback_later`, waiting for faulthandler's watchdog thread, which
was faulting on one instruction without end (tone_relay/ui_watch.py has the whole account). The watch no longer
uses that; its own `Watchdog` thread writes the stacks, is never waited for, and leaves a sleeping application
alone."""
import ctypes
import faulthandler
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import ui_watch  # noqa: E402
from tone_relay.ui_watch import StallWatch, Watchdog  # noqa: E402


def keep_the_lock(seconds):
    """Block inside one native call without releasing Python's lock (what an ONNX Runtime session start does)."""
    if os.name == 'nt':
        ctypes.PyDLL('kernel32').Sleep(int(seconds * 1000))
    else:
        ctypes.PyDLL(None).usleep(int(seconds * 1_000_000))


def keep_the_lock_soon(seconds):
    """The same from a worker, once the interface thread is back in its event loop."""
    sleep(.25)
    keep_the_lock(seconds)


def refuse(*_, **__):
    raise AssertionError('the stall watch must not use faulthandler: its watchdog can hang the caller')


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'session.log'
        self.record = self.path.open('w', encoding='utf-8', buffering=1)
        self.addCleanup(self.record.close)

    def pump(self, seconds):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.005)

    def text(self):
        return self.path.read_text(encoding='utf-8')


class Watch(Base):
    def watch(self):
        fast = patch.multiple(StallWatch, DUMP=.5, REPORT=.3)
        fast.start()
        self.addCleanup(fast.stop)
        watch = StallWatch(lambda: 'working', record=self.record)
        self.addCleanup(watch.stop)
        return watch

    def test_nothing_of_faulthandlers_watchdog_is_used(self):
        self.assertNotIn('faulthandler', vars(ui_watch))
        with patch.object(faulthandler, 'dump_traceback_later', refuse), \
                patch.object(faulthandler, 'cancel_dump_traceback_later', refuse):
            watch = self.watch()
            self.pump(.2)
            sleep(.9)                                           # a stall with its stack dump
            self.pump(.2)
            watch.stop()
        self.assertEqual(len(watch.stalls), 1)
        self.assertEqual(self.text().count('Timeout'), 1)

    def test_a_worker_that_keeps_the_lock_cannot_hang_the_watch(self):
        watch = self.watch()
        self.pump(.2)
        for _ in range(3):                                      # (the old watchdog was re-armed, and joined, each time)
            # The worker takes the lock while the interface thread is in its event loop, and the loop runs on
            # until a tick has followed the stall: started back to back, two of them are one stall to the watch
            # (windows-2022, 2026-12-24: 2 stalls, the first of 1.78 s).
            worker = threading.Thread(target=keep_the_lock_soon, args=(.9,))
            worker.start()
            began = monotonic()
            self.pump(1.6)
            worker.join()
            self.assertLess(monotonic() - began, 3.)
        self.pump(.2)
        self.assertEqual(len(watch.stalls), 3, watch.stalls)
        began = monotonic()
        watch.stop()
        self.assertLess(monotonic() - began, .2)                # stopping waits for nothing

    def test_a_stall_the_watchdog_could_not_see_gets_its_stacks_as_it_ends(self):
        """A worker keeps Python's lock: no Python thread runs, the watchdog neither. The interface thread writes
        the stacks at its first tick after."""
        watch = self.watch()
        with patch.object(Watchdog, 'IDLE', 0.):                # (usleep stands in for a native call that computes)
            worker = threading.Thread(target=keep_the_lock_soon, args=(1.2,))
            worker.start()
            self.pump(1.9)
            worker.join()
        self.assertEqual(len(watch.stalls), 1, watch.stalls)
        self.assertEqual(self.text().count('Timeout'), 1, self.text())
        watch.stop()
        quiet = self.watch()                                    # the same with a process that did nothing: asleep
        worker = threading.Thread(target=keep_the_lock_soon, args=(1.2,))
        worker.start()
        self.pump(1.9)
        worker.join()
        self.assertEqual(len(quiet.stalls), 1)
        self.assertEqual(self.text().count('Timeout'), 1, self.text())

    def test_the_background_is_no_stall_and_gets_no_stacks(self):
        watch = self.watch()
        self.pump(.2)
        self.app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)     # another application in front
        for _ in range(3):
            sleep(.9)                                           # App Nap: the timer comes seconds late
            self.pump(.06)
        sleep(.9)                                               # the late ticks arrive as it comes back ...
        self.pump(.06)
        self.app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)       # ... and it is in front
        self.pump(.3)
        self.assertEqual((watch.stalls, self.text()), ([], ''))
        sleep(.9)                                               # in front again: a stall is a stall
        self.pump(.2)
        self.assertEqual(len(watch.stalls), 1)
        self.assertEqual(self.text().count('Timeout'), 1)

    def test_the_environment_switches_the_stacks_off(self):
        with patch.dict(os.environ, TONERELAY_STALL_STACKS='0'):
            watch = self.watch()
        self.pump(.2)
        sleep(.9)
        self.pump(.2)
        self.assertEqual(len(watch.stalls), 1)
        self.assertNotIn('Timeout', self.text())
        self.assertIn('interface thread held for', self.text())


class Dog(Base):
    def dog(self, after=.3, limit=20):
        dog = Watchdog(self.record.fileno(), after, limit)
        self.addCleanup(dog.stop)
        return dog

    def test_one_dump_for_one_silence_and_a_limit_for_the_session(self):
        dog = self.dog(limit=2)
        for _ in range(3):
            dog.beat()
            sleep(1.)
        self.assertEqual((dog.dumps, self.text().count('Timeout')), (2, 2))
        self.assertIn('test_one_dump_for_one_silence_and_a_limit_for_the_session', self.text())
        self.assertNotIn('stall-watch', self.text())            # its own stack is of no interest

    def test_idle_in_the_event_loop_with_nothing_running_is_left_alone(self):
        """A display that sleeps naps the frontmost application too: late ticks, the application "active"."""
        dog = self.dog()
        ended = threading.Lock()                            # (a lock, not a second sleep: a host that holds the process
        ended.acquire()                                     # for a moment makes the timer late, and this thread was
        threading.Timer(1.1, lambda: (dog.stop(), ended.release())).start()    # reading the file below before the watch
        dog.beat(True, sys._getframe())                     # had ended: Python code of its own, and that is a stall)
        ended.acquire()                                         # this frame runs the "loop" and waits in it: one native call
        self.assertEqual((dog.dumps, self.text()), (0, ''))

    def test_idle_in_the_event_loop_while_the_process_works_is_a_stall(self):
        """The interface thread waits for Python's lock while a worker computes inside one native call."""
        dog = self.dog()
        dog.beat(True, sys._getframe())
        end = monotonic() + 1.2
        while monotonic() < end:                                # (this thread's own work stands in for the worker's)
            pass
        self.assertEqual(dog.dumps, 1)

    def test_python_code_on_the_interface_thread_is_a_stall_whatever_the_processor_does(self):
        def read_from_a_slow_disk():
            sleep(1.2)

        dog = self.dog()
        dog.beat(True, sys._getframe())
        read_from_a_slow_disk()
        self.assertEqual(dog.dumps, 1)
        self.assertIn('read_from_a_slow_disk', self.text())

    def test_asleep_or_stopped_it_writes_nothing_and_a_closed_file_ends_it_quietly(self):
        dog = self.dog()
        dog.beat(False)
        sleep(1.)
        self.assertEqual(dog.dumps, 0)
        other = self.dog()
        other.stop()
        sleep(1.)
        self.assertEqual(other.dumps, 0)
        late = Watchdog(os.open(os.devnull, os.O_WRONLY), .3)
        self.addCleanup(late.stop)
        os.close(late.fd)
        sleep(1.)                                               # the write fails: no exception, no retry
        self.assertEqual(late.dumps, late.limit)


if __name__ == '__main__':
    unittest.main()
