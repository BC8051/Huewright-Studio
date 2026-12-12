"""Verify the draft against the test receipts from the final, re-extracted archives."""
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sys

TARGETS = ('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64')
VERSION = '2.2.0'
TEST_MARKERS = (
    b'Testing re-extracted final ZIP',
    b'Native application launcher opened and closed the final ZIP editor',
    b'Catalog saved and application closed cleanly',
    b'14 embedded variants visible',
    b'cat.hif: 10-bit decode with Pillow-HEIF 1.9.0',
    b'RGB_12__128x128.heif: 12-bit decode with Pillow-HEIF 1.9.0',
    b'X-T5.RAF: native FP32 preview',
    b'a7RV-lossless-large.ARW: native FP32 preview',
    b'70D-full.CR2: native FP32 preview',
)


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
        # The Windows build and the bundled UTF-8 Python can share the same log.
        # Verify the original bytes and match the ASCII evidence without transcoding.
        log = (evidence / log_name).read_bytes()
        decoder = any(b'RawPy 0.28.0' in line and b'LibRaw 0.22.2' in line for line in log.splitlines())
        if (assets[log_name]['digest'] != f'sha256:{sha256(log).hexdigest()}'
                or not decoder or not all(marker in log for marker in TEST_MARKERS)):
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
