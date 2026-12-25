"""A model download that is answered by the login page of a network leaves nothing to go on from."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tone_relay import model_store
from tone_relay.model_store import ModelStore

DATA = bytes(range(256)) * 40


class Answer(BytesIO):
    def __init__(self, body, status=200, **headers):
        super().__init__(body)
        self.status, self.headers = status, {name.replace('_', '-'): value for name, value in headers.items()}


class LoginPage(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'model.part'
        self.part = SimpleNamespace(url='https://example.org/model.onnx', size=len(DATA), name='model.onnx')

    def fetch(self, answer):
        opener = SimpleNamespace(open=lambda *_args, **_options: answer)
        with patch.object(model_store, 'build_opener', lambda *_: opener):
            ModelStore._download(self.part, self.file, lambda _done: None, lambda: False)

    def test_a_page_is_refused_and_not_kept(self):
        page = b'<html>login</html>'
        for headers in (dict(Content_Length=str(len(page))), dict(Content_Type='text/html; charset=utf-8')):
            with self.subTest(headers), self.assertRaisesRegex(OSError, '瀏覽器登入'):
                self.fetch(Answer(page, **headers))
            self.assertFalse(self.file.exists())

    def test_a_page_does_not_cost_the_part_that_is_there(self):
        self.file.write_bytes(DATA[:300])
        with self.assertRaises(OSError):
            self.fetch(Answer(b'<html></html>', Content_Length='13'))
        self.assertEqual(self.file.read_bytes(), DATA[:300])
        self.fetch(Answer(DATA[300:], 206, Content_Range=f'bytes 300-{len(DATA) - 1}/{len(DATA)}'))
        self.assertEqual(self.file.read_bytes(), DATA)

    def test_the_file_with_and_without_its_length(self):
        for headers in ({}, dict(Content_Length=str(len(DATA)), Content_Type='application/octet-stream')):
            self.fetch(Answer(DATA, **headers))
            self.assertEqual(self.file.read_bytes(), DATA)
            self.file.unlink()


if __name__ == '__main__':
    unittest.main()
