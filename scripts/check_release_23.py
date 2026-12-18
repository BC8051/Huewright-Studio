"""Gate public RC notifications on re-extracted desktop tests and byte-verified assets."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

REPO = 'BC8051/ToneRelay-Studio'
TARGETS = ('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64')
RELEASE = '2.3.0-rc.1'
TAG = f'v{RELEASE}'
BUILD = 20300
STEM = 'ToneRelay_2.3.0'
SUPPLEMENTS = ('MODEL_REGISTRY.json', 'LICENSES.md', 'UPDATE_MANIFEST.json',
               'SHA256SUMS.txt', 'RELEASE_TEST_REPORT.md', f'{STEM}_Benchmarks.zip')
TEST_MARKERS = (
    b'Native application launcher opened and closed the final ZIP editor',
    b'Catalog saved and application closed cleanly',
    b'14 embedded variants visible',
    b'cat.hif: 10-bit decode with Pillow-HEIF 1.9.0',
    b'RGB_12__128x128.heif: 12-bit decode with Pillow-HEIF 1.9.0',
    b'X-T5.RAF: native FP32 preview',
    b'a7RV-lossless-large.ARW: native FP32 preview',
    b'70D-full.CR2: native FP32 preview',
    b'Real LaMa FP32 CPU inpainting',
    b'Real BiRefNet Lite CPU inference',
    b'2.3 interaction checks passed',
)


def match(asset, size, digest):
    if (asset['state'] != 'uploaded' or asset['size'] != size or size <= 0
            or not re.fullmatch('[a-f0-9]{64}', digest) or asset['digest'] != 'sha256:' + digest):
        raise ValueError(f"Uploaded asset does not match build output: {asset['name']}")


def verify(release, evidence, commit, *, final=False):
    if (not re.fullmatch('[a-f0-9]{40}', commit) or release['tag_name'] != TAG
            or not release['draft'] or not release['prerelease'] or release['target_commitish'] != commit
            or f'Build {BUILD}' not in release['name'] or not release['body'].strip()):
        raise ValueError('Expected the RC draft and notes for the exact tested commit')
    assets = {item['name']: item for item in release['assets']}
    if len(assets) != len(release['assets']):
        raise ValueError('Duplicate release asset')
    expected = {f'{STEM}_{target}.zip' for target in (*TARGETS, 'Source')}
    downloads = []
    tested = []
    for target in TARGETS:
        name = f'{target}.json'
        log_name = f'{target}-test.txt'
        expected.update((name, log_name))
        manifest = (evidence / name).read_bytes()
        match(assets[name], len(manifest), sha256(manifest).hexdigest())
        files = json.loads(manifest)['files']
        target_zip = f'{STEM}_{target}.zip'
        packages = {target_zip: target}
        if target == 'Mac_AppleSilicon':
            packages[f'{STEM}_Source.zip'] = 'Source'
        if len(files) != len(packages) or {f['file'] for f in files} != packages.keys():
            raise ValueError(f'Unexpected archive list in {name}')

        # The Windows builder and embedded Python can emit two encodings in one log.
        log = (evidence / log_name).read_bytes()
        match(assets[log_name], len(log), sha256(log).hexdigest())
        markers = (*TEST_MARKERS,
                   f'Release input {target} {RELEASE} Build {BUILD} {commit}'.encode(),
                   f'Testing re-extracted final ZIP {target_zip}'.encode())
        decoder = any(b'RawPy 0.28.0' in line and b'LibRaw 0.22.2' in line for line in log.splitlines())
        if not decoder or not all(marker in log for marker in markers):
            raise ValueError(f'Missing verified final-runtime evidence: {target}')
        for record in files:
            filename, size, digest = record['file'], record['size_bytes'], record['sha256']
            match(assets[filename], size, digest)
            if not any(filename.encode() in line and digest.encode() in line for line in log.splitlines()):
                raise ValueError(f'Archive digest missing from runner log: {filename}')
            downloads.append({'name': filename, 'platform': packages[filename], 'size': size,
                              'sha256': digest, 'url': f'https://github.com/{REPO}/releases/download/{TAG}/{filename}'})
        tested.append(f'| {target} | Pass | {log_name} |')
    if set(assets) - expected - set(SUPPLEMENTS):
        raise ValueError('Unexpected release asset')
    if final:
        for name in SUPPLEMENTS:
            data = (evidence / name).read_bytes()
            match(assets[name], len(data), sha256(data).hexdigest())
        return

    info = {'schema': 1, 'version': RELEASE, 'build': BUILD, 'tag': TAG, 'channel': 'rc',
            'commit': commit, 'release_notes': release['body'], 'assets': downloads}
    (evidence / 'UPDATE_MANIFEST.json').write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    sums = sorted(f"{x['sha256']}  {x['name']}" for x in downloads)
    (evidence / 'SHA256SUMS.txt').write_text('\n'.join(sums) + '\n', encoding='ascii')
    (evidence / 'RELEASE_TEST_REPORT.md').write_text(
        '# ToneRelay Studio 2.3 RC 1 · Release checks\n\n'
        f'Build {BUILD} at [{commit}](https://github.com/{REPO}/commit/{commit}).\n\n'
        '| Target | Re-extracted archive | Native test log |\n| --- | --- | --- |\n'
        + '\n'.join(tested) + '\n\n'
        'Each launcher opened and closed the editor. The packaged Qt and ONNX runtimes ran the interaction '
        'checks, Depth Anything, BiRefNet and LaMa. The tests decoded 10/12-bit HEIF and exported 16-bit '
        'TIFFs from the X-T5, a7R V and 70D fixtures. The upload digests matched the runner receipts.\n\n'
        'The hosted Qt checks run offscreen. M4 and RTX 3080 hardware, long stress runs, camera-specific '
        'color accuracy, difficult portrait quality and notarization remain separate acceptance checks. '
        'See the bundled validation guide and release notes.\n', encoding='utf-8')


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('draft', type=Path)
    args.add_argument('evidence', type=Path)
    args.add_argument('commit')
    args.add_argument('--final', action='store_true')
    options = args.parse_args()
    verify(json.loads(options.draft.read_text(encoding='utf-8')), options.evidence,
           options.commit, final=options.final)
