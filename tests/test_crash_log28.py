"""Studio 2.8: the session's log on Windows does not walk every thread's stack for exceptions Windows handles itself.

Owner's log of 2026-12-25 00:08 (Windows, the photo-picking dialog of 追色 open): 910 lines "Windows fatal exception:
code 0x8001010e" from the dialog's own threads, 22 dumps of all 17 Python threads among them, and the session ended
there. faulthandler's handler is called for every structured exception with the error bit, handled or not, and with
all_threads it reads the frames of running threads without the interpreter lock. On Windows it now writes the stack
of the excepting thread alone; all threads are written by a filter for unhandled exceptions, which holds the lock.
"""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tone_relay import desktop  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SESSION = '''
    import ctypes, faulthandler, os, sys, threading, time
    os.environ['LOCALAPPDATA'] = sys.argv[1]
    from tone_relay import desktop
    desktop._enable_crash_log()
    assert desktop._crash_file is not None and desktop._unhandled is not None

    def idle_worker_of_the_session():
        time.sleep(30)
    threading.Thread(target=idle_worker_of_the_session, daemon=True).start()
    time.sleep(.3)
    kernel = ctypes.WinDLL('kernel32')
    kernel.RaiseException.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    kernel.SetErrorMode(0x0003)         # no dialog of the system's for the crash below
    for _ in range(40):                 # an exception Windows code raises and handles (here: ctypes handles it)
        try:
            kernel.RaiseException(0x8001010E, 0, 0, None)
        except OSError:
            pass
    desktop._crash_file.write('still running\\n')
    if sys.argv[2] == 'crash':
        faulthandler._read_null()       # a real one: nothing handles it
    print('alive')
'''


class Setting(unittest.TestCase):
    def enable(self, windows):
        with TemporaryDirectory() as folder, patch.object(desktop, '_crash_file', None), \
                patch.object(desktop, '_WINDOWS', windows), patch.object(desktop.sys, 'platform', 'win32' if windows else 'linux'), \
                patch.dict(os.environ, {'LOCALAPPDATA': folder, 'XDG_STATE_HOME': folder}), \
                patch.object(desktop.faulthandler, 'enable') as enable, patch.object(desktop, '_watch_unhandled') as watch:
            desktop._enable_crash_log()
            stream = desktop._crash_file
            number = stream.fileno()
            stream.close()                              # (Windows deletes no folder with an open file in it)
            logs = list(Path(folder).rglob('crash-*.log'))
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0].parent, Path(folder) / 'Huewright' / 'Logs')
            return enable.call_args.kwargs, watch.call_args, (stream, number)

    def test_windows_writes_the_excepting_thread_alone_and_all_threads_for_a_crash(self):
        asked, watched, (stream, number) = self.enable(True)
        self.assertIs(asked['all_threads'], False)
        self.assertIs(asked['file'], stream)
        self.assertEqual(watched.args, (number,))

    def test_elsewhere_a_fatal_signal_writes_every_thread_as_before(self):
        asked, watched, _ = self.enable(False)
        self.assertIs(asked['all_threads'], True)
        self.assertIsNone(watched)

    def test_the_filter_can_be_switched_off(self):
        with patch.dict(os.environ, {'TONERELAY_CRASH_FILTER': '0'}):
            asked, watched, _ = self.enable(True)
        self.assertIs(asked['all_threads'], False)
        self.assertIsNone(watched)


if os.name == 'nt':     # structured exceptions are Windows; defined where it can run: CI accepts no skipped test
    class Session(unittest.TestCase):
        def run_session(self, how):
            with TemporaryDirectory() as folder:
                done = subprocess.run([sys.executable, '-X', 'utf8', '-c', textwrap.dedent(SESSION), folder, how],
                                      cwd=ROOT, capture_output=True, text=True, timeout=180,
                                      env={**os.environ, 'PYTHONPATH': str(ROOT), 'QT_QPA_PLATFORM': 'offscreen'})
                (log,) = (Path(folder) / 'Huewright' / 'Logs').glob('crash-*.log')
                return done, log.read_text(encoding='utf-8', errors='replace')

        def test_handled_exceptions_do_not_walk_the_other_threads(self):
            done, text = self.run_session('go on')
            self.assertEqual((done.returncode, done.stdout.strip()), (0, 'alive'), done.stderr[-2000:])
            self.assertIn('still running', text)
            self.assertIn('8001010e', text.lower())                     # (faulthandler still names each of them)
            self.assertNotIn('idle_worker_of_the_session', text)        # no other thread's frames were read
            self.assertNotIn('Unhandled Windows exception', text)

        def test_a_real_crash_has_every_threads_stack(self):
            done, text = self.run_session('crash')
            self.assertNotEqual(done.returncode, 0)
            self.assertNotIn('alive', done.stdout)
            self.assertIn('access violation', text)
            tail = text[text.index('Unhandled Windows exception'):]
            self.assertIn('idle_worker_of_the_session', tail)


if __name__ == '__main__':
    unittest.main()
