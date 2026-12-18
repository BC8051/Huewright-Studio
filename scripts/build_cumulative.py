"""Create the macOS and Windows cumulative updates using verified seed contracts."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import plistlib
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from build_desktop import BUILD, ROOT, VERSION, write_archive

BASE = ROOT / 'release/build20009'
BASE_VERSION = '2.0.0-beta.1+hif.wb.7'
TARGETS = {'Mac_AppleSilicon': 'Mac', 'Windows_x64': 'Windows'}
ARCHIVE_NAME = 'ToneRelay_payload.zip'


def digest(data):
    return sha256(data).hexdigest()


def patch_source(target):
    mac = target == 'Mac_AppleSilicon'
    prefix = 'ToneRelay.app/Contents/Resources/' if mac else 'resources/'
    sources = {}
    for path in sorted((ROOT / 'tone_relay').glob('*')):
        if path.is_file() and path.suffix in {'.py', '.json', '.wgsl'}:
            if path.suffix == '.py':
                compile(path.read_bytes(), path.name, 'exec')
            sources[prefix + f'tone_relay/{path.name}'] = path.read_bytes()
    for path in ('ToneRelay.py', 'requirements.txt'):
        sources[prefix + path] = (ROOT / path).read_bytes()
    for path in ('CHANGELOG.md', '快速使用.txt', '第三方來源.txt'):
        sources[path] = (ROOT / path).read_bytes()
    for path in ('INSTALL.md', 'KNOWN_ISSUES.md', 'THIRD_PARTY.md'):
        sources[path] = (ROOT / 'docs' / path).read_bytes()
    return sources


def _checksums(files):
    return ''.join(f'{value}  {name}\n' for name, value in files.items())


def _write_windows(stage, files, payload_sha):
    template = (BASE / 'windows/install.py').read_text(encoding='utf-8')
    # The previous updater identifies the exact native runtime and stages on
    # the same volume. Reuse those checks and add the new accepted version.
    template = template.replace('Build 20009', f'Build {BUILD}').replace('Build20009', f'Build{BUILD}')
    template = template.replace(f'VERSION = "{BASE_VERSION}"', f'VERSION = "{VERSION}"')
    template = template.replace('"2.0.0-beta.1+hif.wb.6", VERSION',
                                f'"2.0.0-beta.1+hif.wb.6", "{BASE_VERSION}", VERSION')
    template = re.sub(r'^PAYLOAD_SHA = .+$', f'PAYLOAD_SHA = {payload_sha!r}', template, flags=re.MULTILINE)
    template = re.sub(r'^FILES = .+$', lambda _: f'FILES = {files!r}', template, flags=re.MULTILINE)
    compile(template, 'install.py', 'exec')
    (stage / 'install.py').write_text(template, encoding='utf-8')
    launcher = (BASE / 'windows/Install_ToneRelay_All.cmd').read_bytes().replace(b'\\r\\n', b'\r\n')
    (stage / 'Install_ToneRelay_All.cmd').write_bytes(launcher)
    (stage / 'payload.sha256').write_text(_checksums({ARCHIVE_NAME: payload_sha}), encoding='utf-8')


def _write_mac(stage, files, payload_sha):
    signing_path = 'ToneRelay.app/Contents/MacOS/ToneRelay'
    pre = _checksums(files).encode('utf-8')
    post = _checksums({k: v for k, v in files.items() if k != signing_path}).encode('utf-8')
    (stage / 'payload.sha256').write_bytes(pre)
    (stage / 'installed.sha256').write_bytes(post)
    script = (BASE / 'macos/Install_ToneRelay_All.command').read_text(encoding='utf-8')
    script = script.replace('20009', str(BUILD)).replace(f'|20008|{BUILD})', f'|20008|20009|{BUILD})')
    script = script.replace(BASE_VERSION, VERSION).replace('2.0.0-beta.1_Build', f'{VERSION}_Build')
    script = script.replace('一次套用全部 2.0、HIF、As Shot、RAW Kelvin、即時預覽、原圖比較與閃退防護',
                            '套用累積更新與 Studio 測試功能')
    for variable, checksum in (('payload', payload_sha), ('pre', digest(pre)), ('post', digest(post))):
        pattern = r'(hash "\$' + variable + r'"\)" == \x27)[0-9a-f]{64}(\x27)'
        script, replacements = re.subn(pattern, lambda m: m[1] + checksum + m[2], script)
        if replacements != 1:
            raise ValueError(f'Could not patch the {variable} verification digest')
    launch = stage / 'Install_ToneRelay_All.command'
    launch.write_text(script, encoding='utf-8')
    launch.chmod(0o755)


def build(target, out):
    files = patch_source(target)
    mac = target == 'Mac_AppleSilicon'
    if mac:
        launcher = BASE / 'macos/ToneRelay'
        files['ToneRelay.app/Contents/MacOS/ToneRelay'] = launcher.read_bytes()
        info = plistlib.loads((BASE / 'macos/Info.plist').read_bytes())
        info.update(CFBundleShortVersionString=VERSION.split('-', 1)[0], CFBundleVersion=str(BUILD))
        files['ToneRelay.app/Contents/Info.plist'] = plistlib.dumps(info)
    with TemporaryDirectory(dir=out) as folder:
        stage = Path(folder) / f'ToneRelay_Build{BUILD}'
        stage.mkdir()
        payload = stage / ARCHIVE_NAME
        with ZipFile(payload, 'w', ZIP_DEFLATED, compresslevel=5) as archive:
            for name, data in files.items():
                path = Path(folder) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                if name.endswith('/MacOS/ToneRelay'):
                    path.chmod(0o755)
                archive.write(path, name)
        payload_sha = digest(payload.read_bytes())
        checks = {name: digest(data) for name, data in files.items()}
        (_write_mac if mac else _write_windows)(stage, checks, payload_sha)
        steps = ('雙擊 Install_ToneRelay_All.command，選取相容的現有 App 或原始 1.8.1 Apple Silicon ZIP。'
                 if mac else '雙擊 Install_ToneRelay_All.cmd，選取已解壓的同版 Windows 執行環境資料夾。')
        (stage / 'README.txt').write_text(
            f'ToneRelay Studio {VERSION} / Build {BUILD} / {target}\n'
            f'開發測試版。請先備份照片編輯資料及設定，並關閉舊版。\n{steps}\n'
            '安裝將建立新副本，原 App 與照片保留。Mac 包使用 ad-hoc 簽章，尚未公證。\n'
            '已使用 Linux 驗證包裝與測試，仍需目標平台安裝及實機 GPU 驗收。\n',
            encoding='utf-8')
        output = out / f'ToneRelay_Build{BUILD}_{target}_Cumulative.zip'
        with ZipFile(output, 'w', ZIP_DEFLATED, compresslevel=5) as result:
            for file in sorted(stage.iterdir()):
                result.write(file, file.relative_to(stage.parent).as_posix())
        with ZipFile(output) as product:
            if product.testzip() is not None:
                raise RuntimeError(f'Invalid update ZIP: {output.name}')
    print(output.name, output.stat().st_size, digest(output.read_bytes()))
    return output


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--target', action='append', choices=tuple(TARGETS))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for target in args.target or TARGETS:
        build(target, args.out)
