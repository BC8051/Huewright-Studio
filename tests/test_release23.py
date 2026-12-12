"""Offline negative and round-trip tests for the RC publication gate."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from scripts import check_release_23 as gate


class Candidate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.commit = 'c' * 40
        self.draft = {'name': 'Build 20300', 'body': 'Test draft', 'tag_name': gate.TAG,
                      'draft': True, 'prerelease': True, 'target_commitish': self.commit,
                      'assets': []}
        for target in gate.TARGETS:
            kinds = (target, 'Source') if target == 'Mac_AppleSilicon' else (target,)
            records = []
            # Simulate a Windows cp1252 line and UTF-8 output from packaged Python.
            log = [b'RawPy 0.28.0 \xb7 LibRaw 0.22.2', '測試'.encode(), *gate.TEST_MARKERS,
                   f'Release input {target} {gate.RELEASE} Build 20300 {self.commit}'.encode(),
                   f'Testing re-extracted final ZIP {gate.STEM}_{target}.zip'.encode()]
            for kind in kinds:
                name = f'{gate.STEM}_{kind}.zip'
                data = kind.encode()
                digest = self.receipt(name, data)
                records.append({'file': name, 'size_bytes': len(data), 'sha256': digest})
                log.append(f'{name} · {digest}'.encode())
            self.receipt(target + '.json', json.dumps({'files': records}).encode())
            self.receipt(target + '-test.txt', b'\n'.join(log))

    def receipt(self, name, data):
        digest = sha256(data).hexdigest()
        (self.root / name).write_bytes(data)
        self.draft['assets'].append({'name': name, 'state': 'uploaded', 'size': len(data),
                                     'digest': 'sha256:' + digest})
        return digest

    def test_official_manifest_and_recheck(self):
        gate.verify(self.draft, self.root, self.commit)
        path = self.root / 'UPDATE_MANIFEST.json'
        info = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(info['commit'], self.commit)
        self.assertEqual((info['version'], info['channel'], info['build']), ('2.3.0-rc.1', 'rc', 20300))
        self.assertEqual({entry['platform'] for entry in info['assets']}, {*gate.TARGETS, 'Source'})
        sums = (self.root / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()
        self.assertEqual(len(sums), 4)
        for entry in info['assets']:
            self.assertEqual(entry['url'], 'https://github.com/BC8051/ToneRelay-Studio/releases/download/'
                             + gate.TAG + '/' + entry['name'])
            self.assertIn(entry['sha256'] + '  ' + entry['name'], sums)
        for name in gate.SUPPLEMENTS:
            file = self.root / name
            self.receipt(name, file.read_bytes() if file.exists() else b'test support file')
        gate.verify(self.draft, self.root, self.commit, final=True)
        path.write_bytes(b'{}')
        with self.assertRaises(ValueError):
            gate.verify(self.draft, self.root, self.commit, final=True)

    def test_refuses_published_wrong_version_or_stale_commit(self):
        for change in ({'draft': False}, {'prerelease': False}, {'tag_name': 'v2.3.0'},
                       {'target_commitish': 'main'}, {'name': 'Build 20200'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                gate.verify({**self.draft, **change}, self.root, self.commit)
        self.draft['target_commitish'] = 'a' * 40
        with self.assertRaisesRegex(ValueError, 'evidence'):
            gate.verify(self.draft, self.root, 'a' * 40)

    def test_refuses_mismatched_zip_or_unexpected_uploads(self):
        self.receipt('unreviewed.bin', b'other payload')
        with self.assertRaises(ValueError):
            gate.verify(self.draft, self.root, self.commit)
        self.draft['assets'].pop()
        self.draft['assets'][0]['digest'] = 'sha256:' + '0' * 64
        with self.assertRaisesRegex(ValueError, 'build output'):
            gate.verify(self.draft, self.root, self.commit)

    def test_refuses_missing_interaction_test_even_with_matching_log_hash(self):
        filename = 'Windows_x64-test.txt'
        self.draft['assets'] = [item for item in self.draft['assets'] if item['name'] != filename]
        data = (self.root / filename).read_bytes().replace(b'2.3 interaction checks passed', b'')
        self.receipt(filename, data)
        with self.assertRaisesRegex(ValueError, 'evidence'):
            gate.verify(self.draft, self.root, self.commit)


if __name__ == '__main__':
    unittest.main()
