"""Release policy tests. Synthetic receipts exercise rejection and never attest a release."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_release_231 import (ARCHITECTURES, BASE, BUILD, NAMES, NEW_TEST_MARKERS, TAG, TARGETS,
                               TEST_MARKERS, TITLE, verify, write_evidence)


class CompactReleaseTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.evidence = Path(tmp.name)
        self.commit = '1' * 40
        self.sha = '2' * 64
        self.draft_tag = 'untagged-7a9012994100bf98aa02'
        self.draft = dict(tag_name=TAG, draft=True, prerelease=False, target_commitish=self.commit,
                          html_url=f'{BASE}/releases/tag/{self.draft_tag}', name=TITLE,
                          body='Release notes', assets=[])
        for name in NAMES:
            self.draft['assets'].append(dict(name=name, state='uploaded', size=2000,
                                            digest='sha256:' + self.sha,
                                            browser_download_url=f'{BASE}/releases/download/{self.draft_tag}/{name}'))
        for target, arch, zipname in zip(TARGETS, ARCHITECTURES, NAMES):
            os = 'macOS-15' if target.startswith('Mac') else 'Windows-2022Server'
            names = [zipname]
            lines = [*TEST_MARKERS, *NEW_TEST_MARKERS, b'RawPy 0.28.0 LibRaw 0.22.2',
                     f'Release input {target} 2.3.0 Build {BUILD} {self.commit}'.encode(),
                     f'Testing re-extracted final ZIP {zipname}'.encode()]
            if target == 'Mac_AppleSilicon':
                names.append(NAMES[-1])
                lines.append(b'Downloaded source verified:')
            if target.startswith('Mac'):
                lines.append(b'Signature=adhoc')
            files = [dict(file=name, size_bytes=2000, sha256=self.sha) for name in names]
            lines.extend(f'Downloaded {name} 2000 bytes SHA-256 {self.sha}'.encode() for name in names)
            receipt = dict(target=target, release='2.3.0', commit=self.commit, build=BUILD,
                           files=files, os=os, arch=arch, seconds=42., previous_sha256=self.sha)
            (self.evidence / f'{target}-native.log').write_bytes(b'\n'.join(lines))
            (self.evidence / f'{target}.json').write_text(json.dumps(receipt), encoding='utf-8')

    def check(self, draft=None):
        return verify(draft or self.draft, self.evidence, self.commit, 11, 22)

    def test_four_packages_and_evidence_in_repository(self):
        index = self.check()
        self.assertEqual({record['name'] for record in index['assets']}, set(NAMES))
        self.assertTrue(all(f'/download/{self.draft_tag}/' in asset['url'] for asset in index['assets']))
        self.assertEqual(index['source_sha'], self.commit)
        self.assertEqual(index['status'], 'draft')
        self.assertEqual(set(index['physical_validation'].values()), {'pending'})
        out = self.evidence / 'index'
        write_evidence(index, out)
        self.assertEqual(len((out / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()), 4)
        self.assertIn('remains open', (out / 'TEST_VERDICT.md').read_text(encoding='utf-8'))

    def test_reject_missing_extra_unsigned_draft_or_wrong_uploaded_bytes(self):
        scenarios = (
            dict(assets=self.draft['assets'][:-1]),
            dict(assets=[*self.draft['assets'], {'name': 'UPDATE_MANIFEST.json'}]),
            dict(prerelease=True), dict(draft=False), dict(target_commitish='c' * 40),
            dict(html_url=f'{BASE}/releases/tag/{self.draft_tag}/other'),
        )
        for change in scenarios:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(self.draft | change)
        for change in (dict(digest='sha256:' + '5' * 64), dict(size=1999), dict(state='new'),
                       dict(browser_download_url='https://example.invalid/file.zip'),
                       dict(browser_download_url=f'{BASE}/releases/download/{TAG}/{NAMES[0]}')):
            draft = deepcopy(self.draft)
            draft['assets'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(draft)

    def test_reject_wrong_host_or_incomplete_migration_test(self):
        path = self.evidence / 'Windows_x64.json'
        original = path.read_text(encoding='utf-8')
        path.write_text(json.dumps(json.loads(original) | {'os': 'Linux', 'arch': 'arm64'}), encoding='utf-8')
        with self.assertRaises(ValueError):
            self.check()
        path.write_text(original, encoding='utf-8')
        log = self.evidence / 'Windows_x64-native.log'
        log.write_bytes(log.read_bytes().replace(NEW_TEST_MARKERS[1], b''))
        with self.assertRaises(ValueError):
            self.check()
