"""3.2: only the end of the session may close the window without a question, and on macOS every quit looks like it (Qt sends
commitDataRequest for Cmd+Q too). The Apple event that asks for the quit has the reason."""
import ctypes
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tone_relay import quit_reason


class TheReason(unittest.TestCase):
    def test_what_it_means(self):
        # The values of Apple's AERegistry.h.
        self.assertEqual({code: quit_reason.meaning(code) for code in (0x71756961, 0x73687574, 0x72657374, 0x726c676f)},
                         {0x71756961: 'quit all', 0x73687574: 'shut down', 0x72657374: 'restart', 0x726c676f: 'log out'})
        self.assertEqual(quit_reason.WHY, 0x7768793f)
        for other in (None, 0, 1, 0x7768793f, 0xffffffff):
            self.assertIsNone(quit_reason.meaning(other))

    def ordinary(self, code):
        with patch.object(quit_reason, 'sys', SimpleNamespace(platform='darwin')), \
                patch.object(quit_reason, '_current', lambda: None), \
                patch.object(quit_reason, '_code', code):
            return quit_reason.ordinary()

    def test_on_macos_the_event_says_it(self):
        self.assertTrue(self.ordinary(lambda event: None))
        self.assertTrue(self.ordinary(lambda event: 0))
        for code in quit_reason.REASONS:
            self.assertFalse(self.ordinary(lambda event: code))

    def test_one_that_cannot_be_read_is_the_users(self):
        def fails(event):
            raise OSError('no such library')
        with self.assertLogs(quit_reason._LOG, 'WARNING'):
            self.assertTrue(self.ordinary(fails))

    def test_elsewhere_nothing_is_read(self):
        """There Qt sends the signal only when the session ends."""
        for platform in ('win32', 'linux'):
            with patch.object(quit_reason, 'sys', SimpleNamespace(platform=platform)), \
                    patch.object(quit_reason, '_send', lambda *_, **__: self.fail('read')):
                self.assertFalse(quit_reason.ordinary())
                self.assertIsNone(quit_reason.reason())


class OnMacOS(unittest.TestCase):
    """The real calls. In a process of their own: a wrong one would end the run of all tests."""

    def said(self, work):
        ran = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, "tests")\n'
                                                   'import test_quit_reason32 as t\n' + work],
                             cwd=Path(__file__).parents[1], capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr[-2000:])
        return ran.stdout.split()

    def test_no_event_is_an_ordinary_quit(self):
        self.assertEqual(self.said('q = t.quit_reason; print(q._current(), q._code(q._current()), q.reason(), q.ordinary())'),
                         ['None', 'None', 'None', 'True'])

    def test_a_quit_event_with_and_without_a_reason(self):
        self.assertEqual(self.said('q = t.quit_reason\n'
                                   'for why in (None, "rlgo", "shut", "rest", "quia"):\n'
                                   '    print(str(q.meaning(q._code(t.quit_event(why)))).replace(" ", "-"))'),
                         ['None', 'log-out', 'shut-down', 'restart', 'quit-all'])


def quit_event(why):
    """A real 'quit' Apple event as loginwindow sends it, not sent to anybody."""
    send, four = quit_reason._send, lambda letters: ctypes.c_uint32(quit_reason._four(letters))
    event = send('NSAppleEventDescriptor', 'appleEventWithEventClass:eventID:targetDescriptor:returnID:transactionID:',
                 four('aevt'), four('quit'), ctypes.c_void_p(None), ctypes.c_int16(-1), ctypes.c_int32(0))
    if why is not None:
        reason = send('NSAppleEventDescriptor', 'descriptorWithTypeCode:', four(why))
        send(event, 'setAttributeDescriptor:forKeyword:', ctypes.c_void_p(reason), four('why?'), result=None)
    return event


if sys.platform != 'darwin':
    del OnMacOS             # not there, rather than skipped: a skipped test counts as one that did not pass


if __name__ == '__main__':
    unittest.main()
