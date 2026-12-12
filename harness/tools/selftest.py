"""Harness self-tests; not application tests."""
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent


class HarnessTests(unittest.TestCase):
    def test_verification_pass_and_missing_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = root/'project'
            (project/'tests').mkdir(parents=True)
            (project/'tests/test_sample.py').write_text('import unittest\nclass Test(unittest.TestCase):\n    def test_ok(self): self.assertEqual(1, 1)\n', encoding='utf-8')
            output = root/'result'
            r = subprocess.run([sys.executable, str(HERE/'verify.py'), '--project', str(project), '--output', str(output)], capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads((output/'report.json').read_text(encoding='utf-8'))
            self.assertEqual(d['checks'][0]['status'], 'PASS')
            self.assertEqual(d['checks'][1]['status'], 'SKIPPED')
            self.assertEqual(d['gpu'], 'NOT RUN')
            r = subprocess.run([sys.executable, str(HERE/'verify.py'), '--project', str(project), '--output', str(output)], capture_output=True)
            self.assertNotEqual(r.returncode, 0)

    def test_missing_tests_are_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            output = root/'result'
            r = subprocess.run([sys.executable, str(HERE/'verify.py'), '--project', str(root), '--output', str(output)], capture_output=True)
            self.assertNotEqual(r.returncode, 0)
            d = json.loads((output/'report.json').read_text(encoding='utf-8'))
            self.assertEqual(d['checks'][0]['status'], 'BLOCKED')

    def test_digest_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            artifact = root/'test.zip'
            artifact.write_bytes(b'ToneRelay')
            output = root/'manifest.json'
            command = [sys.executable, str(HERE/'release_manifest.py'), '--output', str(output), str(artifact)]
            r = subprocess.run(command, capture_output=True)
            self.assertEqual(r.returncode, 0)
            d = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(d['files'][0]['sha256'], hashlib.sha256(b'ToneRelay').hexdigest())
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
