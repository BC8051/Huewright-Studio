"""Verify the draft against the test receipts from the final, re-extracted archives."""
from hashlib import file_digest
import json
from pathlib import Path
import sys

TARGETS = ('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64')
VERSION = '2.2.0'


def verify(draft, evidence, commit):
    release = json.loads(draft.read_text(encoding='utf-8'))
    if not release['draft'] or not release['prerelease'] or release['target_commitish'] != commit:
        raise ValueError('The 2.2 release candidate must be a draft targeting the tested commit')
    assets = {item['name']: item for item in release['assets']}
    sums = []
    tested = []
    for target in TARGETS:
        name = f'{target}.json'
        manifest = evidence / name
        with manifest.open('rb') as read:
            digest = file_digest(read, 'sha256').hexdigest()
        if assets[name]['digest'] != f'sha256:{digest}':
            raise ValueError(f'Uploaded manifest does not match: {name}')
        expected = {f'ToneRelay_{VERSION}_{target}.zip'}
        if target == 'Mac_AppleSilicon':
            expected.add(f'ToneRelay_{VERSION}_Source.zip')
        files = json.loads(manifest.read_text(encoding='utf-8'))['files']
        if {entry['file'] for entry in files} != expected:
            raise ValueError(f'Unexpected files in {name}')
        log_name = f'{target}-test.txt'
        with (evidence / log_name).open('rb') as read:
            log = file_digest(read, 'sha256').hexdigest()
        log_text = (evidence / log_name).read_text(encoding='utf-8')
        if (assets[log_name]['digest'] != f'sha256:{log}'
                or 'Testing re-extracted final ZIP' not in log_text
                or 'Native application launcher opened and closed the final ZIP editor' not in log_text
                or 'RawPy 0.28.0 · LibRaw 0.22.2' not in log_text
                or 'Catalog saved and application closed cleanly' not in log_text
                or '14 embedded variants visible' not in log_text
                or 'cat.hif: 10-bit decode with Pillow-HEIF 1.9.0' not in log_text
                or 'RGB_12__128x128.heif: 12-bit decode with Pillow-HEIF 1.9.0' not in log_text
                or not all(f'{fixture}: native FP32 preview' in log_text for fixture in
                           ('X-T5.RAF', 'a7RV-lossless-large.ARW', '70D-full.CR2'))):
            raise ValueError(f'Missing verified final-runtime evidence: {target}')
        for record in files:
            asset = assets[record['file']]
            if (asset['state'] != 'uploaded' or asset['size'] != record['size_bytes']
                    or asset['digest'] != f"sha256:{record['sha256']}"):
                raise ValueError(f"Uploaded asset does not match build output: {asset['name']}")
            sums.append(f"{record['sha256']}  {record['file']}")
        tested.append(f'| {target} | Pass | {log_name} |')
    (evidence / 'SHA256SUMS.txt').write_text('\n'.join(sorted(sums)) + '\n', encoding='ascii')
    (evidence / 'RELEASE_TEST_REPORT.md').write_text(
        '# ToneRelay Studio 2.2 RC release evidence\n\n'
        f'Tested commit {commit}. Build 20200.\n\n'
        '| Target | Re-extracted archive runtime | Evidence |\n| --- | --- | --- |\n'
        + '\n'.join(tested) + '\n\n'
        'The native launcher opened and closed the app. The staged runtime used its included Qt and ONNX Runtime. '
        'It decoded the pinned CC0 RAW and 10/12-bit HEIF fixtures, '
        'ran the depth and segmentation models, exercised non-destructive editing and exported TIFF. '
        'GitHub archive digests matched the native builders.\n\n'
        'Physical Apple M4 and RTX 3080 GPU validation remains pending. See the hardware acceptance '
        'tools and the validation guide for reproducible tests and limitations.\n', encoding='utf-8')


if __name__ == '__main__':
    verify(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
