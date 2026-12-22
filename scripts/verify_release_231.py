"""Test the exact release ZIPs downloaded from GitHub on their native runner."""
import argparse
import json
from pathlib import Path
import platform
import re
from tempfile import TemporaryDirectory
from time import monotonic

from build_desktop import (
    FORMER, PRODUCT, ROOT, BUILD, RELEASE_ID, VERSION, assert_assets, checksum, embedded_runtime,
    embedded_test, extract_archive, source_path, stage_commit, verify_downloaded_runtime, verify_seed,
)
from tone_relay.updates import platform_id


PREVIOUS = {
    'Mac_AppleSilicon': (963042252, '86166aa678cc929400252bb3b3b69174de02affe1b7da0871f4ef81183827873'),
    'Mac_Intel': (951763167, '36ae474ca7e47dee52fcb871229f0f7ce89d5c3f83ed65705d5b163a9c3ba030'),
    'Windows_x64': (959393724, 'e13582a00edb093673d1e98f02f14b4efa226848067a07a99ba65f73a2abb659'),
}
PRIOR_COMMIT = '3207ad4fba3358561beeba64c0365b20d090f32f'


def source_download(archive, commit, stage):
    extract_archive(archive, stage)
    source = next((stage / name for name in (PRODUCT, FORMER) if (stage / name).is_dir()), stage / PRODUCT)
    info = json.loads((source / 'BUILD_INFO.json').read_text(encoding='utf-8'))
    if (info.get('version'), info.get('release'), info.get('build'), info.get('commit')) != (
            VERSION, RELEASE_ID, BUILD, commit):
        raise ValueError('Source archive version or commit mismatch')
    with TemporaryDirectory(prefix='tonerelay-source-reference-') as reference:
        expected = stage_commit(ROOT, Path(reference) / 'ToneRelay', commit)
    if info['source_files'] != expected:
        raise ValueError('Archived source manifest differs from the release commit')
    for name, digest in expected.items():
        if checksum(source_path(source, name)) != digest:
            raise ValueError(f'Unexpected source file digest: {name}')
    assert_assets(source)
    print(f'Downloaded source verified: {len(expected)} tracked files, BUILD_INFO, locked assets', flush=True)


def verify_native(target, downloads, manifest, previous, commit):
    if platform_id() != target:
        raise ValueError(f'{platform.system()} {platform.machine()} cannot validate {target}')
    names = [f'ToneRelay_{VERSION}_{target}.zip']
    if target == 'Mac_AppleSilicon':
        names.append(f'ToneRelay_{VERSION}_Source.zip')
    files = manifest['files']
    if sorted(names) != sorted(item['file'] for item in files):
        raise ValueError('Unexpected inputs in the build manifest')
    for item in files:
        verify_seed(downloads / item['file'], {'size': item['size_bytes'], 'sha256': item['sha256']})
        print(f'Downloaded {item["file"]} {item["size_bytes"]} bytes SHA-256 {item["sha256"]}', flush=True)
    begin = monotonic()
    size, digest = PREVIOUS[target]
    verify_seed(previous, {'size': size, 'sha256': digest})
    with TemporaryDirectory(prefix='tonerelay-download-', dir=downloads) as directory:
        stage = Path(directory)
        if len(names) == 2:
            with TemporaryDirectory(dir=stage) as source:
                source_download(downloads / names[1], commit, Path(source))
        new, old, profile = (stage / name for name in ('final', 'previous', 'migration'))
        profile.mkdir()
        extract_archive(downloads / names[0], new)
        print('Testing re-extracted final ZIP', names[0], flush=True)
        verify_downloaded_runtime(new, target, commit)
        import os
        fixtures = Path(os.environ['TR_RAW_QA']).resolve()
        new_platform, new_resources = embedded_runtime(new, target)
        lens_result = stage / 'lens-result.json'
        embedded_test(new_platform, new_resources, target.startswith('Mac'),
                      ROOT / 'tests/lens_blur_package_smoke.py', fixtures / 'X-T5.RAF', lens_result)
        lens = json.loads(lens_result.read_text(encoding='utf-8'))
        extract_archive(previous, old)
        old_platform, old_resources = embedded_runtime(old, target)
        old_info = json.loads((old_resources / 'BUILD_INFO.json').read_text(encoding='utf-8'))
        if old_info != dict(version='2.3.0', release='2.3.0-rc.1', build=20300, commit=PRIOR_COMMIT):
            raise ValueError('Unexpected upgrade baseline metadata')
        test = ROOT / 'tests/upgrade231_smoke.py'
        is_mac = target.startswith('Mac')
        embedded_test(old_platform, old_resources, is_mac, test, 'seed', profile)
        new_platform, new_resources = embedded_runtime(new, target)
        embedded_test(new_platform, new_resources, is_mac, test, 'upgrade', profile)
        embedded_test(old_platform, old_resources, is_mac, test, 'rollback', profile)
    return {'target': target, 'commit': commit, 'release': RELEASE_ID,
            'build': BUILD, 'lens_blur': lens, 'files': files, 'previous_sha256': digest,
            'os': platform.platform(), 'arch': platform.machine(), 'seconds': round(monotonic()-begin, 3)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=tuple(PREVIOUS))
    parser.add_argument('downloads', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('previous', type=Path)
    parser.add_argument('commit')
    parser.add_argument('receipt', type=Path)
    args = parser.parse_args()
    if not re.fullmatch('[a-f0-9]{40}', args.commit):
        parser.error('Expected the exact source commit')
    result = verify_native(args.target, args.downloads.resolve(),
                           json.loads(args.manifest.read_text(encoding='utf-8')),
                           args.previous.resolve(), args.commit)
    args.receipt.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
