"""Deep test of the 3.1 integration, tester 4: the suite, the speed, the memory, the files (docs/studio/INTEGRATION-3.1.md)."""
from contextlib import redirect_stderr
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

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

    def test_the_workflow_does_not_count_them_as_passed(self):
        workflow = (ROOT / '.github/workflows/qa-28.yml').read_text(encoding='utf-8')
        fetch, tests, last = (workflow.index(text) for text in (
            'python scripts/fetch_new_cameras.py', 'test_new_cameras301.Samples', "steps.newer.outputs.files == 'no-answer'"))
        self.assertLess(fetch, tests)
        self.assertLess(tests, last)
        self.assertIn('if [ "$code" != 75 ]; then exit "$code"; fi', workflow)
        self.assertIn('exit 1', workflow[last:])
        self.assertNotIn('- name:', workflow[last:])        # nothing after it: `failure()` steps would call it a failed test


if __name__ == '__main__':
    unittest.main()
