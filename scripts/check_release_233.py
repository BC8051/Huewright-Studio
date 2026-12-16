"""Validate downloaded candidate packages without writing a tag, release or draft."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from check_release_23 import TEST_MARKERS


REPO = 'BC8051/ToneRelay-Studio'
BASE = f'https://github.com/{REPO}'
TARGETS = ('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64')
TAG = 'v2.3.3'
BUILD = 20303
NAMES = tuple(f'ToneRelay_2.3.3_{target}.zip' for target in (*TARGETS, 'Source'))
ARCHITECTURES = ('arm64', 'x86_64', 'amd64')
TITLE = 'ToneRelay Studio 2.3.3 · Build 20303'
NEW_TEST_MARKERS = (
    b'Build 20302 seed: settings, catalog, film favorite, model selection and TIFF replay passed',
    b'Build 20303 upgrade: settings, catalog, film favorite, model selection and TIFF replay passed',
    b'Build 20302 rollback: settings, catalog, film favorite, model selection and TIFF replay passed',
    b'2.3.3 optical effects and repair checks passed',
    b'Native F CPU RAW package checks passed',
    b'Packaged Lens Blur RAW edit and export passed',
)


PRIOR_COMMIT = 'f05168e82cf0f208415b1396915064cb8e2d7af5'
# The published v2.3.2 assets (GitHub release digests read 2026-12-16).
PREVIOUS = {
    'Mac_AppleSilicon': (967589681, '1b3feb682d46a8c5d3df41fd21d76d9e837fc4629fd0c34d3c97c04e22978cda'),
    'Mac_Intel': (958120149, 'a74cbd70e28feaf46cef2624c5f5eb5a7b002aadbe3803f0e2db5e83155c8b91'),
    'Windows_x64': (964569107, 'd16c4ce85b74e6300e22015cf445f0babb52de6806bf4ca8a45d910f733362b3'),
}


def check_file(artifacts, receipt, record, commit, run):
    name, size, digest = record['file'], record['size_bytes'], record['sha256']
    target = name.removeprefix('ToneRelay_2.3.3_').removesuffix('.zip')
    attempt = receipt['run_attempt']
    artifact_id = receipt['artifact_ids'][name]
    rows = [a for a in artifacts if a['id'] == artifact_id]
    if len(rows) != 1 or type(attempt) is not int or attempt < 1:
        raise ValueError(f'Unexpected or missing GitHub artifact for {name}')
    asset = rows[0]
    source = asset['workflow_run']
    if (type(size) is not int or not 0 < size < 2**31 or not re.fullmatch('[a-f0-9]{64}', digest)
            or type(artifact_id) is not int or artifact_id <= 0 or asset['expired'] is not False
            or asset['name'] != f'candidate-233-{target}-a{attempt}'
            or not re.fullmatch('sha256:[a-f0-9]{64}', str(asset.get('digest')))
            or source['id'] != run or source['head_branch'] != 'studio/2.3.3'
            or source['head_sha'] != commit or source['repository_id'] != 1493313790
            or source['head_repository_id'] != source['repository_id']):
        raise ValueError(f'Artifact provenance mismatch: {name}')
    return {'name': name, 'size': size, 'sha256': digest, 'artifact_id': artifact_id,
            'envelope_sha256': asset['digest'][7:], 'expires_at': asset['expires_at'],
            'artifact_url': f'{BASE}/actions/runs/{run}/artifacts/{artifact_id}'}


def verify(artifacts, evidence, commit, source_run, native_run):
    if not re.fullmatch('[a-f0-9]{40}', commit) or min(source_run, native_run) < 1 or source_run == native_run:
        raise ValueError('Invalid source SHA or run IDs')
    downloads, checks = [], []
    for target, arch, package in zip(TARGETS, ARCHITECTURES, NAMES):
        receipt = json.loads((evidence / f'{target}.json').read_text(encoding='utf-8'))
        log = (evidence / f'{target}-native.log').read_bytes()
        os_name = 'macos-' if target.startswith('Mac') else 'windows-'
        if (receipt.get('target') != target or receipt.get('commit') != commit
                or receipt.get('arch', '').lower() != arch or receipt.get('release') != TAG[1:]
                or receipt.get('build') != BUILD or not receipt.get('os', '').lower().startswith(os_name)
                or not math.isfinite(receipt['seconds']) or receipt['seconds'] <= 0
                or receipt['previous_sha256'] != PREVIOUS[target][1]):
            raise ValueError(f'Invalid native evidence: {target}')
        lens = receipt['lens_blur']
        if (lens.get('release') != TAG[1:] or lens.get('architecture', '').lower() != arch
                or lens.get('source_raw') != 'b2a067e7fda16338f15c2532caa12b238b2415dc1c75a96a6d24d3445cfd0ae3'
                or not re.fullmatch('[a-f0-9]{64}', str(lens.get('tiff_sha256')))):
            raise ValueError(f'Invalid native evidence: {target}')
        names = [package]
        if target == 'Mac_AppleSilicon':
            names.append(NAMES[-1])
        build = json.loads((evidence / f'{target}-build.json').read_text(encoding='utf-8'))
        if (sorted(names) != sorted(record['file'] for record in receipt['files'])
                or sorted(names) != sorted(receipt['artifact_ids']) or build['files'] != receipt['files']):
            raise ValueError(f'Unexpected download receipt files: {target}')
        markers = [*TEST_MARKERS, *NEW_TEST_MARKERS,
                   f'Release input {target} 2.3.3 Build {BUILD} {commit}'.encode(),
                   f'Testing re-extracted final ZIP {package}'.encode()]
        if target == 'Mac_AppleSilicon':
            markers.append(b'Downloaded source verified:')
        if target.startswith('Mac'):
            markers.append(b'Signature=adhoc')
        decoder = any(b'RawPy 0.28.0' in line and b'LibRaw 0.22.2' in line for line in log.splitlines())
        if not decoder or not all(marker in log for marker in markers):
            raise ValueError(f'Missing final-archive test evidence: {target}')
        for record in receipt['files']:
            file = check_file(artifacts['artifacts'], receipt, record, commit, native_run)
            if f'Downloaded {file["name"]} {file["size"]} bytes SHA-256 {file["sha256"]}'.encode() not in log:
                raise ValueError(f'Missing download verification: {file["name"]}')
            downloads.append(file)
        checks.append({**receipt, 'log_sha256': sha256(log).hexdigest()})
    return {'schema': 1, 'tag': TAG, 'build': BUILD, 'source_sha': commit, 'status': 'candidate',
            'source_run': source_run, 'native_run': native_run, 'base_sha': PRIOR_COMMIT,
            'assets': downloads,
            'native': checks, 'physical_validation': {'M4': 'pending', 'RTX 3080': 'pending'}}


def write_evidence(index, out):
    out.mkdir(parents=True, exist_ok=True)
    (out / 'RELEASE_INDEX.json').write_text(json.dumps(index, indent=2) + '\n', encoding='utf-8')
    (out / 'SHA256SUMS.txt').write_text(''.join(
        f'{asset["sha256"]}  {asset["name"]}\n' for asset in sorted(index['assets'], key=lambda x: x['name'])),
        encoding='ascii')
    rows = [f'| {item["target"]} | {item["os"]} | {item["arch"]} | {item["seconds"]:.1f} s |'
            for item in index['native']]
    checksums = ''.join(f'- [{a["name"]}]({a["artifact_url"]}): `{a["sha256"]}`\n' for a in index['assets'])
    (out / 'TEST_VERDICT.md').write_text(
        '# ToneRelay Studio 2.3.3 candidate archive checks\n\n'
        f'Tested source commit `{index["source_sha"]}`. Build {BUILD}.\n\n'
        f'[Source regression]({BASE}/actions/runs/{index["source_run"]}) · '
        f'[Native download tests and logs]({BASE}/actions/runs/{index["native_run"]})\n\n'
        '| Archive | Hosted native OS | Architecture | Validation duration |\n'
        '| --- | --- | --- | --- |\n' + '\n'.join(rows) + '\n\n'
        'SHA-256 of the inner ZIP files (not their outer Actions envelopes):\n\n' + checksums + '\n'
        'The candidate ZIPs were downloaded, hashed, extracted and tested on their target OS. '
        'The packaged app opened and closed, loaded the embedded weights, developed RAW and HEIF, '
        'rendered and exported edits, and replayed a catalog profile saved by Build 20302. '
        'Build 20302 also replayed the saved backup. The source ZIP was checked against the source file list.\n\n'
        'Apple M4 and RTX 3080 device acceptance remains open. Mac ZIPs use ad-hoc signatures '
        'and are not notarized. No publication has been performed. Candidate ZIPs request 3 days of '
        'retention; receipts and evidence request 30 days. See the index for actual ZIP expiry and hashes.\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifacts', type=Path)
    parser.add_argument('evidence', type=Path)
    parser.add_argument('commit')
    parser.add_argument('source_run', type=int)
    parser.add_argument('native_run', type=int)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    index = verify(json.loads(args.artifacts.read_text(encoding='utf-8')), args.evidence, args.commit,
                   args.source_run, args.native_run)
    write_evidence(index, args.output)
