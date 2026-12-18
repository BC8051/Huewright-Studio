"""Synthetic candidate receipts check gating only; they are not platform QA."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_release_232 import (ARCHITECTURES, BUILD, NAMES, NEW_TEST_MARKERS, PREVIOUS, TAG,
                               TARGETS, TEST_MARKERS, verify, write_evidence)


class CandidatePolicy(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.evidence = Path(temp.name)
        self.commit = '1' * 40
        self.sha = '2' * 64
        self.artifacts = dict(artifacts=[])
        for i, (target, name) in enumerate(zip((*TARGETS, 'Source'), NAMES), 1):
            self.artifacts['artifacts'].append(dict(
                name=f'candidate-232-{target}-a1', expired=False, digest='sha256:' + '4' * 64, id=i,
                expires_at='2030-01-01', workflow_run=dict(id=22, head_branch='studio/2.3.2',
                                                          repository_id=1493313790,
                                                          head_repository_id=1493313790,
                                                          head_sha=self.commit)))
        for i, (target, arch, name) in enumerate(zip(TARGETS, ARCHITECTURES, NAMES), 1):
            ids = {name: i}
            log = [*TEST_MARKERS, *NEW_TEST_MARKERS, b'RawPy 0.28.0 LibRaw 0.22.2',
                   f'Release input {target} {TAG[1:]} Build {BUILD} {self.commit}'.encode(),
                   f'Testing re-extracted final ZIP {name}'.encode()]
            if target == 'Mac_AppleSilicon':
                ids[NAMES[-1]] = 4
                log.append(b'Downloaded source verified:')
            if target.startswith('Mac'):
                log.append(b'Signature=adhoc')
            files = [dict(file=n, size_bytes=12345, sha256=self.sha) for n in ids]
            log.extend(f'Downloaded {n} 12345 bytes SHA-256 {self.sha}'.encode() for n in ids)
            lens = dict(architecture=arch, tiff_sha256='7' * 64, release=TAG[1:],
                        source_raw='b2a067e7fda16338f15c2532caa12b238b2415dc1c75a96a6d24d3445cfd0ae3')
            receipt = dict(target=target, release=TAG[1:], commit=self.commit, build=BUILD, files=files,
                           os='macOS-15' if target.startswith('Mac') else 'Windows-2022Server',
                           arch=arch, seconds=9., previous_sha256=PREVIOUS[target][1], lens_blur=lens,
                           artifact_ids=ids, run_attempt=1)
            (self.evidence / f'{target}-native.log').write_bytes(b'\n'.join(log))
            (self.evidence / f'{target}.json').write_text(json.dumps(receipt), encoding='utf-8')
            (self.evidence / f'{target}-build.json').write_text(json.dumps({'files': files}), encoding='utf-8')

    def check(self, artifacts=None):
        return verify(artifacts if artifacts is not None else self.artifacts,
                      self.evidence, self.commit, 11, 22)

    def test_artifacts_are_not_releases(self):
        result = self.check()
        self.assertEqual(result['status'], 'candidate')
        self.assertEqual({a['name'] for a in result['assets']}, set(NAMES))
        self.assertEqual({a['sha256'] for a in result['assets']}, {self.sha})
        self.assertEqual({a['envelope_sha256'] for a in result['assets']}, {'4' * 64})
        self.assertEqual(set(result['physical_validation'].values()), {'pending'})
        write_evidence(result, self.evidence)
        sums = (self.evidence / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()
        self.assertEqual(sorted(sums), sorted(f'{self.sha}  {name}' for name in NAMES))
        self.assertIn('No publication', (self.evidence / 'TEST_VERDICT.md').read_text(encoding='utf-8'))

    def test_wrong_run_arch_or_asset_is_rejected(self):
        for update in (dict(id=23), dict(head_sha='6' * 40), dict(head_branch='main'),
                       dict(head_repository_id=42)):
            changed = deepcopy(self.artifacts)
            changed['artifacts'][0]['workflow_run'].update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.check(changed)
        for update in (dict(id=23), dict(name='candidate-232-Source-a2'), dict(expired=True),
                       dict(digest='sha256:' + 'f' * 63)):
            changed = deepcopy(self.artifacts)
            changed['artifacts'][-1].update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.check(changed)
        with self.assertRaises(ValueError):
            self.check({'artifacts': self.artifacts['artifacts'][:-1]})

    def test_reject_old_build_missing_tests_or_invalid_receipts(self):
        path = self.evidence / 'Windows_x64.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        for update in (dict(build=20301), dict(os='Linux'), dict(arch='arm64'),
                       dict(previous_sha256='0' * 64), dict(artifact_ids={}), dict(files=[]),
                       dict(lens_blur=data['lens_blur'] | {'source_raw': '1' * 64}),
                       dict(files=data['files'] + [{'file': 'extra.zip'}])):
            path.write_text(json.dumps(data | update), encoding='utf-8')
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.check()
        path.write_text(json.dumps(data), encoding='utf-8')
        log = self.evidence / 'Mac_AppleSilicon-native.log'
        original = log.read_bytes()
        for marker in (*NEW_TEST_MARKERS, *TEST_MARKERS, b'Signature=adhoc', b'Downloaded source verified:'):
            log.write_bytes(original.replace(marker, b''))
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                self.check()
        log.write_bytes(original)
        (self.evidence / 'Mac_Intel-build.json').write_text('{"files": []}', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.check()
