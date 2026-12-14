"""Test the exact release ZIPs downloaded from GitHub on their native runner."""
import argparse
import json
from pathlib import Path
import os
import platform
import re
from tempfile import TemporaryDirectory
from time import monotonic

from build_desktop import (
    ROOT, BUILD, RELEASE_ID, VERSION, embedded_runtime,
    embedded_test, extract_archive, verify_downloaded_runtime, verify_seed,
)
from tone_relay.updates import platform_id


from check_release_232 import PREVIOUS, PRIOR_COMMIT
from verify_release_231 import source_download


def verify_native(target, downloads, manifest, previous, commit):
    if platform_id() != target:
        raise ValueError(f'{platform.system()} {platform.machine()} cannot validate {target}')
    names = [f'ToneRelay_{VERSION}_{target}.zip']
    if target == 'Mac_AppleSilicon':
        names.append(f'ToneRelay_{VERSION}_Source.zip')
    if (VERSION, RELEASE_ID, BUILD) != ('2.3.2', '2.3.2', 20302):
        raise ValueError('Expected ToneRelay 2.3.2 Build 20302')
    if sorted(name.name for name in downloads.iterdir()) != sorted(names):
        raise ValueError('Unexpected contents in the Actions download directory')
    ids = [int(os.environ['TR_DESKTOP_ID'])]
    if target == 'Mac_AppleSilicon':
        ids.append(int(os.environ['TR_SOURCE_ID']))
    artifacts = dict(zip(names, ids, strict=True))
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
        fixtures = Path(os.environ['TR_RAW_QA']).resolve()
        new_platform, new_resources = embedded_runtime(new, target)
        is_mac = target.startswith('Mac')
        embedded_test(new_platform, new_resources, is_mac, ROOT / 'tests/native_f_package_smoke.py', fixtures)
        lens_result = stage / 'lens-result.json'
        embedded_test(new_platform, new_resources, is_mac,
                      ROOT / 'tests/lens_blur_package_smoke.py', fixtures / 'X-T5.RAF', lens_result)
        lens = json.loads(lens_result.read_text(encoding='utf-8'))
        extract_archive(previous, old)
        old_platform, old_resources = embedded_runtime(old, target)
        old_info = json.loads((old_resources / 'BUILD_INFO.json').read_text(encoding='utf-8'))
        if old_info != dict(version='2.3.0', release='2.3.0', build=20301, commit=PRIOR_COMMIT):
            raise ValueError('Unexpected upgrade baseline metadata')
        test = ROOT / 'tests/upgrade232_smoke.py'
        embedded_test(old_platform, old_resources, is_mac, test, 'seed', profile)
        embedded_test(new_platform, new_resources, is_mac, test, 'upgrade', profile)
        embedded_test(old_platform, old_resources, is_mac, test, 'rollback', profile)
    return {'target': target, 'commit': commit, 'release': RELEASE_ID,
            'build': BUILD, 'lens_blur': lens, 'files': files, 'previous_sha256': digest,
            'artifact_ids': artifacts, 'run_attempt': int(os.environ['GITHUB_RUN_ATTEMPT']),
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
