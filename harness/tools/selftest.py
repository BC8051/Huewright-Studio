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

    def test_unit_run_in_parts_counts_every_module_and_stops_at_a_failed_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = root/'project'
            (project/'tests').mkdir(parents=True)
            (project/'tests/helper.py').write_text('VALUE = 1\n', encoding='utf-8')         # found as under discovery
            for name in 'abcde':
                (project/f'tests/test_{name}.py').write_text(
                    'import os, unittest\nimport helper\nclass Test(unittest.TestCase):\n'
                    '    def test_one(self): self.assertEqual(helper.VALUE, 1)\n'
                    '    def test_two(self): self.assertTrue(os.path.isdir("tests"))\n', encoding='utf-8')
            run = lambda output, *more: subprocess.run([sys.executable, str(HERE/'verify.py'), '--project', str(project),
                                                        '--output', str(root/output), *more], capture_output=True)
            r = run('whole')
            self.assertEqual(r.returncode, 0, r.stderr)
            whole = json.loads((root/'whole/report.json').read_text(encoding='utf-8'))['checks'][0]
            self.assertEqual((whole['status'], whole['tests_reported']), ('PASS', 10))
            self.assertNotIn('parts', whole)
            r = run('three', '--parts', '3')
            self.assertEqual(r.returncode, 0, r.stderr)
            unit = json.loads((root/'three/report.json').read_text(encoding='utf-8'))['checks'][0]
            self.assertEqual((unit['status'], unit['tests_reported'], unit['skipped_reported']), ('PASS', 10, 0))
            self.assertEqual([part['modules'] for part in unit['parts']], [2, 1, 2])
            self.assertEqual([part['tests'] for part in unit['parts']], [4, 2, 4])
            log = (root/'three/unit.log').read_text(encoding='utf-8')
            self.assertEqual(log.count('... ok'), 10)
            self.assertLess(log.index('test_a.Test'), log.index('test_e.Test'))
            r = run('many', '--parts', '40')                    # more parts than modules: one module each
            self.assertEqual(r.returncode, 0, r.stderr)
            many = json.loads((root/'many/report.json').read_text(encoding='utf-8'))['checks'][0]
            self.assertEqual((many['tests_reported'], len(many['parts'])), (10, 5))
            (project/'tests/test_c.py').write_text('import unittest\nclass Test(unittest.TestCase):\n'
                                                   '    def test_one(self): self.fail("no")\n', encoding='utf-8')
            r = run('failed', '--parts', '3')
            self.assertNotEqual(r.returncode, 0)
            failed = json.loads((root/'failed/report.json').read_text(encoding='utf-8'))['checks'][0]
            self.assertEqual((failed['status'], failed['failed_part'], len(failed['parts'])), ('FAIL', 2, 2))
            self.assertNotIn('tests_reported', failed)
            r = run('all', '--parts', '3', '--keep-going')
            self.assertNotEqual(r.returncode, 0)
            every = json.loads((root/'all/report.json').read_text(encoding='utf-8'))['checks'][0]
            self.assertEqual((every['status'], every['failed_part'], len(every['parts'])), ('FAIL', 2, 3))
            self.assertEqual([part['status'] for part in every['parts']], ['PASS', 'FAIL', 'PASS'])
            (project/'tests/test_c.py').write_text('import unittest\nclass Test(unittest.TestCase):\n'
                                                   '    @unittest.skip("x")\n    def test_one(self): pass\n', encoding='utf-8')
            r = run('skipped', '--parts', '3')
            self.assertNotEqual(r.returncode, 0)
            skipped = json.loads((root/'skipped/report.json').read_text(encoding='utf-8'))['checks'][0]
            self.assertEqual((skipped['status'], skipped['skipped_reported']), ('BLOCKED', 1))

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
