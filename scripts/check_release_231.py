"""Verify a compact release against native downloads and CI receipts."""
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
TAG = 'v2.3.0'
BUILD = 20301
NAMES = tuple(f'ToneRelay_2.3.0_{target}.zip' for target in (*TARGETS, 'Source'))
ARCHITECTURES = ('arm64', 'x86_64', 'amd64')
TITLE = 'ToneRelay Studio 2.3 · Build 20301'
NEW_TEST_MARKERS = (
    b'Build 20300 seed: settings, catalog, film favorite, model selection and legacy TIFF replay passed',
    b'Build 20301 upgrade: settings, catalog, film favorite, model selection and legacy TIFF replay passed',
    b'Build 20300 rollback: settings, catalog, film favorite, model selection and legacy TIFF replay passed',
    b'2.3.0 offline lighting and repair checks passed',
    b'Packaged Lens Blur RAW edit and export passed',
)


def check_draft(draft, commit):
    if (not re.fullmatch('[a-f0-9]{40}', commit) or draft.get('tag_name') != TAG
            or draft.get('draft') is not True or draft.get('prerelease') is not False
            or draft.get('target_commitish') != commit or draft.get('name') != TITLE
            or not str(draft.get('body', '')).strip()):
        raise ValueError('Expected the 2.3.0 draft for the exact tested commit')
    prefix = f'{BASE}/releases/tag/'
    page = draft.get('html_url')
    if not isinstance(page, str) or not page.startswith(prefix):
        raise ValueError('Expected the draft page from this GitHub repository')
    draft_tag = page[len(prefix):]
    if draft_tag != TAG and not re.fullmatch(r'untagged-[0-9a-f]+', draft_tag):
        raise ValueError('Unexpected GitHub draft download path')
    assets = draft['assets']
    if sorted(asset['name'] for asset in assets) != sorted(NAMES):
        raise ValueError('Draft must have exactly the four permitted uploaded ZIPs')
    return {asset['name']: asset for asset in assets}, draft_tag


def check_file(asset, record, draft_tag):
    size, digest = record['size_bytes'], record['sha256']
    url = f'{BASE}/releases/download/{draft_tag}/{asset["name"]}'
    if (asset['state'] != 'uploaded' or type(size) is not int or not 0 < size < 2**31
            or asset['size'] != size or not re.fullmatch('[a-f0-9]{64}', digest)
            or asset['digest'] != f'sha256:{digest}' or asset['browser_download_url'] != url):
        raise ValueError(f'Asset metadata differs from the tested download: {asset["name"]}')
    return {'name': asset['name'], 'size': size, 'sha256': digest, 'url': url}


def verify(draft, evidence, commit, source_run, native_run):
    assets, draft_tag = check_draft(draft, commit)
    downloads, checks = [], []
    for target, arch, package in zip(TARGETS, ARCHITECTURES, NAMES):
        receipt = json.loads((evidence / f'{target}.json').read_text(encoding='utf-8'))
        log = (evidence / f'{target}-native.log').read_bytes()
        os_name = 'macos-' if target.startswith('Mac') else 'windows-'
        if (receipt.get('target') != target or receipt.get('commit') != commit
                or receipt.get('arch', '').lower() != arch or receipt.get('release') != TAG[1:]
                or receipt.get('build') != BUILD or not receipt.get('os', '').lower().startswith(os_name)
                or not math.isfinite(receipt['seconds']) or receipt['seconds'] <= 0
                or not re.fullmatch('[a-f0-9]{64}', receipt['previous_sha256'])):
            raise ValueError(f'Invalid native evidence: {target}')
        names = [package]
        if target == 'Mac_AppleSilicon':
            names.append(NAMES[-1])
        if sorted(names) != sorted(record['file'] for record in receipt['files']):
            raise ValueError(f'Unexpected download receipt files: {target}')
        markers = [*TEST_MARKERS, *NEW_TEST_MARKERS,
                   f'Release input {target} 2.3.0 Build {BUILD} {commit}'.encode(),
                   f'Testing re-extracted final ZIP {package}'.encode()]
        if target == 'Mac_AppleSilicon':
            markers.append(b'Downloaded source verified:')
        if target.startswith('Mac'):
            markers.append(b'Signature=adhoc')
        decoder = any(b'RawPy 0.28.0' in line and b'LibRaw 0.22.2' in line for line in log.splitlines())
        if not decoder or not all(marker in log for marker in markers):
            raise ValueError(f'Missing final-archive test evidence: {target}')
        for record in receipt['files']:
            file = check_file(assets[record['file']], record, draft_tag)
            if f'Downloaded {file["name"]} {file["size"]} bytes SHA-256 {file["sha256"]}'.encode() not in log:
                raise ValueError(f'Missing download verification: {file["name"]}')
            downloads.append(file)
        checks.append({**receipt, 'log_sha256': sha256(log).hexdigest()})
    return {'schema': 1, 'tag': TAG, 'build': BUILD, 'source_sha': commit, 'status': 'draft',
            'source_run': source_run, 'native_run': native_run, 'draft_url': draft['html_url'],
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
    (out / 'TEST_VERDICT.md').write_text(
        '# ToneRelay Studio 2.3.0 final archive checks\n\n'
        f'Tested source commit `{index["source_sha"]}`. Build {BUILD}.\n\n'
        f'[Source regression]({BASE}/actions/runs/{index["source_run"]}) · '
        f'[Native download tests and logs]({BASE}/actions/runs/{index["native_run"]})\n\n'
        '| Archive | Hosted native OS | Architecture | Validation duration |\n'
        '| --- | --- | --- | --- |\n' + '\n'.join(rows) + '\n\n'
        'The final ZIPs were downloaded, hashed, extracted and tested on their target OS. '
        'The packaged app opened and closed, loaded the embedded weights, developed RAW and HEIF, '
        'rendered and exported edits, and replayed a catalog profile saved by Build 20300. '
        'Build 20300 also replayed the saved backup. The source ZIP was checked against the source file list.\n\n'
        'Apple M4 and RTX 3080 device acceptance remains open. Mac ZIPs use ad-hoc signatures '
        'and await Developer ID notarization. The release remains a draft. The detailed CI '
        'artifacts are retained for 30 days. The versioned index records source, verdict and hashes.\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft', type=Path)
    parser.add_argument('evidence', type=Path)
    parser.add_argument('commit')
    parser.add_argument('source_run', type=int)
    parser.add_argument('native_run', type=int)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    index = verify(json.loads(args.draft.read_text(encoding='utf-8')), args.evidence, args.commit,
                   args.source_run, args.native_run)
    write_evidence(index, args.output)
