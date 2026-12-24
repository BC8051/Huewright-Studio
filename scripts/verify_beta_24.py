"""Test the exact Studio 2.4 Beta ZIPs downloaded back from GitHub Actions on their native runner.

Not a release check: the Beta only goes to Actions artifacts. Steps: hashes against the build manifest,
re-extraction, signature (Mac), BUILD_INFO identity + native core records, native launch/close, the
packaged regression smoke, Native RAW, Lens Blur, Studio 2.4 Creative Rays + Lens Blur on a 40 MP RAW,
and seed → upgrade → rollback against the published v2.3.3 package.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
from tempfile import TemporaryDirectory
from time import monotonic

from build_desktop import (
    PRODUCT, ROOT, BUILD, RELEASE_ID, VERSION, embedded_runtime,
    embedded_test, extract_archive, verify_downloaded_runtime, verify_seed,
)
from tone_relay.updates import platform_id
from verify_release_231 import source_download

PREVIOUS_RELEASE = ('2.3.3', 20303, '548f3a01f5847440db6e342fce4bae31ca76a16e')


def verify_native(target, downloads, manifest, previous, previous_digest, commit):
    if platform_id() != target:
        raise ValueError(f'{platform.system()} {platform.machine()} cannot validate {target}')
    if (VERSION, RELEASE_ID, BUILD) != ('2.5.0-dev.2', '2.5.0-dev.2', 20491):
        raise ValueError('Expected Huewright 2.5.0-dev.2 Build 20491 (2.5 development build)')
    names = [f'{PRODUCT}_{VERSION}_{target}.zip']
    if target == 'Mac_AppleSilicon':
        names.append(f'{PRODUCT}_{VERSION}_Source.zip')
    if sorted(name.name for name in downloads.iterdir()) != sorted(names):
        raise ValueError('Unexpected contents in the Actions download directory')
    files = manifest['files']
    if sorted(names) != sorted(item['file'] for item in files):
        raise ValueError('Unexpected inputs in the build manifest')
    for item in files:
        verify_seed(downloads / item['file'], {'size': item['size_bytes'], 'sha256': item['sha256']})
        print(f'Downloaded {item["file"]} {item["size_bytes"]} bytes SHA-256 {item["sha256"]}', flush=True)
    begin = monotonic()
    verify_seed(previous, {'size': previous.stat().st_size, 'sha256': previous_digest})
    with TemporaryDirectory(prefix='tonerelay-download-', dir=downloads) as directory:
        stage = Path(directory)
        if len(names) == 2:
            with TemporaryDirectory(dir=stage) as source:
                source_download(downloads / names[1], commit, Path(source))
        new, old, profile = (stage / name for name in ('final', 'previous', 'migration'))
        profile.mkdir()
        extract_archive(downloads / names[0], new)
        print('Testing re-extracted Beta ZIP', names[0], flush=True)
        verify_downloaded_runtime(new, target, commit)
        fixtures = Path(os.environ['TR_RAW_QA']).resolve()
        new_platform, new_resources = embedded_runtime(new, target)
        build_info = json.loads((new_resources / 'BUILD_INFO.json').read_text(encoding='utf-8'))
        is_mac = target.startswith('Mac')
        # Every editor window in the checks below records how long its interface thread could not run
        # (tone_relay.ui_watch): the hang of 2026-12-20 was a worker keeping the global lock for a Core ML compile.
        stall_log = stage / 'ui-stalls.jsonl'
        os.environ['TONERELAY_UI_STALLS'] = str(stall_log)
        embedded_test(new_platform, new_resources, is_mac, ROOT / 'tests/native_f_package_smoke.py', fixtures)
        lens_result, studio_result = stage / 'lens-result.json', stage / 'studio24-result.json'
        first_use_result, probe_result = stage / 'lens-first-use.json', stage / 'model-sessions.json'
        embedded_test(new_platform, new_resources, is_mac,
                      ROOT / 'tests/lens_first_use_package_smoke.py', fixtures / 'X-T5.RAF', first_use_result)
        embedded_test(new_platform, new_resources, is_mac, ROOT / 'tests/model_session_probe.py', probe_result)
        embedded_test(new_platform, new_resources, is_mac,
                      ROOT / 'tests/lens_blur_package_smoke.py', fixtures / 'X-T5.RAF', lens_result)
        embedded_test(new_platform, new_resources, is_mac,
                      ROOT / 'tests/studio24_package_smoke.py', fixtures / 'X-T5.RAF', studio_result)
        extract_archive(previous, old)
        old_platform, old_resources = embedded_runtime(old, target)
        old_info = json.loads((old_resources / 'BUILD_INFO.json').read_text(encoding='utf-8'))
        if (old_info.get('release'), old_info.get('build'), old_info.get('commit')) != PREVIOUS_RELEASE:
            raise ValueError(f'Unexpected upgrade baseline metadata: {old_info}')
        test = ROOT / 'tests/upgrade24_smoke.py'
        embedded_test(old_platform, old_resources, is_mac, test, 'seed', profile)
        embedded_test(new_platform, new_resources, is_mac, test, 'upgrade', profile)
        embedded_test(old_platform, old_resources, is_mac, test, 'rollback', profile)
        lens = json.loads(lens_result.read_text(encoding='utf-8'))
        studio = json.loads(studio_result.read_text(encoding='utf-8'))
        first_use = json.loads(first_use_result.read_text(encoding='utf-8'))
        sessions = json.loads(probe_result.read_text(encoding='utf-8'))
        stalls = ([json.loads(line) for line in stall_log.read_text(encoding='utf-8').splitlines() if line.strip()]
                  if stall_log.exists() else [])
        stalls.sort(key=lambda item: -item['seconds'])
        print(f'Interface stalls over {0.75} s in the packaged checks: {len(stalls)}', flush=True)
        for item in stalls[:40]:
            print(json.dumps(item, ensure_ascii=False), flush=True)
    return {'target': target, 'commit': commit, 'release': RELEASE_ID, 'build': BUILD,
            'native_cores': {k: build_info.get(k) for k in ('lens_native', 'rays_native', 'color_native')},
            'lens_blur': lens, 'studio24': studio, 'lens_first_use': first_use, 'model_sessions': sessions,
            'interface_stalls': stalls, 'files': files,
            'previous': {'release': PREVIOUS_RELEASE[0], 'sha256': previous_digest},
            'run_attempt': int(os.environ.get('GITHUB_RUN_ATTEMPT', '0')),
            'os': platform.platform(), 'arch': platform.machine(), 'seconds': round(monotonic() - begin, 3),
            'scope': 'GitHub-hosted runner; not physical M4 / RTX 3080 acceptance'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=('Mac_AppleSilicon', 'Mac_Intel', 'Windows_x64'))
    parser.add_argument('downloads', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('previous', type=Path)
    parser.add_argument('previous_digest')
    parser.add_argument('commit')
    parser.add_argument('receipt', type=Path)
    args = parser.parse_args()
    if not re.fullmatch('[a-f0-9]{40}', args.commit) or not re.fullmatch('[a-f0-9]{64}', args.previous_digest):
        parser.error('Expected the exact source commit and the previous package SHA-256')
    result = verify_native(args.target, args.downloads.resolve(),
                           json.loads(args.manifest.read_text(encoding='utf-8')),
                           args.previous.resolve(), args.previous_digest, args.commit)
    args.receipt.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: result[k] for k in ('target', 'release', 'build', 'seconds')}), flush=True)
