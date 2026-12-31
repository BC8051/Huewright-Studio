"""Build standalone desktop archives using hash-locked ToneRelay 1.8.1 runtimes."""
import argparse
import csv
from hashlib import file_digest, sha1
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import posixpath
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.request import Request, urlopen
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED

from build_native_f import stage_native
from materialize_assets import LOCK as ASSET_LOCK, assert_assets
from stage_models import embed
from verify_macos import verify_app


ROOT = Path(__file__).resolve().parents[1]
RELEASE = runpy.run_path(str(ROOT / 'tone_relay/__init__.py'))
VERSION, BUILD = RELEASE['__version__'], RELEASE['__build__']
RELEASE_ID = RELEASE.get('__release__', VERSION)
LOCK = json.loads((ROOT / 'scripts/runtime-lock.json').read_text(encoding='utf-8'))


def checksum(path):
    with path.open('rb') as handle:
        return file_digest(handle, 'sha256').hexdigest()


def verify_seed(path, lock):
    if path.stat().st_size != lock['size'] or checksum(path) != lock['sha256']:
        raise ValueError(f'Unexpected runtime seed: {path.name}')


def extract_seed(path, lock, stage):
    verify_seed(path, lock)
    extract_archive(path, stage)


def extract_archive(path, stage):
    with ZipFile(path) as archive:
        for member in archive.infolist():
            name = PurePosixPath(member.filename)
            if name.is_absolute() or '\\' in member.filename or '..' in name.parts:
                raise ValueError(f'Invalid archive path: {member.filename}')
            out = stage.joinpath(*name.parts)
            mode = member.external_attr >> 16
            if member.is_dir():
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                target = archive.read(member).decode('utf-8')
                joined = posixpath.normpath(posixpath.join(str(name.parent), target))
                if target.startswith('/') or joined == '..' or joined.startswith('../'):
                    raise ValueError(f'Invalid archive link: {name}')
                out.symlink_to(target)
                continue
            with archive.open(member) as source, out.open('wb') as destination:
                shutil.copyfileobj(source, destination)
            if mode & 0o777:
                out.chmod(mode & 0o777)


def ensure_common_assets(resources, seeds):
    """Restore shared assets missing from an architecture-specific archive."""
    try:
        assert_assets(resources)
        return
    except ValueError:
        lock = LOCK['Mac_AppleSilicon']
        shared = seeds / lock['archive']
        verify_seed(shared, lock)

    prefix = 'ToneRelay.app/Contents/Resources/'
    with ZipFile(shared) as archive:
        for name, record in ASSET_LOCK['files'].items():
            path = resources / name
            if path.is_file() and path.stat().st_size == record['size'] and checksum(path) == record['sha256']:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(prefix + name) as source, path.open('wb') as output:
                shutil.copyfileobj(source, output)
            path.chmod(record['mode'] or 0o644)
    assert_assets(resources)


def locked_file(lock, directory):
    path = directory / lock['filename']
    if not path.is_file():
        request = Request(lock['url'], headers={'Accept-Encoding': 'identity'})
        with urlopen(request, timeout=60) as response:
            payload = response.read(lock['size'] + 1)
        temporary = path.with_suffix(path.suffix + '.part')
        try:
            temporary.write_bytes(payload)
            verify_seed(temporary, lock)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    verify_seed(path, lock)
    return path


def replace_seed_wheel(site_packages, wheel, distribution, old_version, version):
    """Replace a recorded distribution before code signing the rebuilt runtime."""
    if not site_packages.is_dir():
        raise ValueError(f'Missing embedded site-packages: {site_packages}')
    old_info = site_packages / f'{distribution}-{old_version}.dist-info'
    wheel_info = f'{distribution}-{version}.dist-info'
    with TemporaryDirectory(prefix='tonerelay-wheel-') as temporary:
        temporary = Path(temporary)
        unpacked = temporary / 'wheel'
        extract_archive(wheel, unpacked)
        if not (unpacked / wheel_info / 'METADATA').is_file():
            raise ValueError(f'Unexpected metadata in {wheel.name}')
        for data_directory in unpacked.glob('*.data'):
            folders = list(data_directory.iterdir())
            if len(folders) != 1 or folders[0].name != 'platlib':
                raise ValueError(f'Unsupported metadata relocation in {wheel.name}')
            for library in folders[0].iterdir():
                library.rename(unpacked / library.name)
            wheel_record = unpacked / wheel_info / 'RECORD'
            prefix = folders[0].relative_to(unpacked).as_posix() + '/'
            with wheel_record.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.reader(stream))
            for row in rows:
                row[0] = row[0].removeprefix(prefix)
            with wheel_record.open('w', newline='', encoding='utf-8') as stream:
                csv.writer(stream).writerows(rows)
            shutil.rmtree(data_directory)

        # Windows wheels may install DLLs outside their top-level package.
        with (old_info / 'RECORD').open(newline='', encoding='utf-8') as record:
            entries = [row[0] for row in csv.reader(record) if row]
        for entry in entries:
            name = PurePosixPath(entry)
            if name.is_absolute() or '..' in name.parts or '\\' in entry:
                raise ValueError(f'Unexpected path in the seed {distribution} wheel: {entry}')
            site_packages.joinpath(*name.parts).unlink(missing_ok=True)
        shutil.rmtree(site_packages / distribution, ignore_errors=True)
        shutil.rmtree(old_info)
        shutil.copytree(unpacked, site_packages, dirs_exist_ok=True)


def add_seed_wheel(site_packages, wheel, distribution, version):
    """Add a pure-Python wheel that the seed runtime lacks (2.4.1: Rubicon-ObjC for wgpu on macOS)."""
    if not site_packages.is_dir():
        raise ValueError(f'Missing embedded site-packages: {site_packages}')
    if any(site_packages.glob(f'{distribution}-*.dist-info')):
        raise ValueError(f'{distribution} is already in the seed runtime')
    with TemporaryDirectory(prefix='tonerelay-wheel-') as temporary:
        unpacked = Path(temporary) / 'wheel'
        extract_archive(wheel, unpacked)
        if not (unpacked / f'{distribution}-{version}.dist-info' / 'METADATA').is_file():
            raise ValueError(f'Unexpected metadata in {wheel.name}')
        if any(unpacked.glob('*.data')):
            raise ValueError(f'{wheel.name} is not a pure-Python wheel')
        shutil.copytree(unpacked, site_packages, dirs_exist_ok=True)


def write_archive(tree, out):
    temp = out.with_suffix('.partial')
    try:
        with ZipFile(temp, 'w', ZIP_DEFLATED, compresslevel=3) as archive:
            for member in sorted(tree.rglob('*')):
                name = member.relative_to(tree).as_posix()
                if '__pycache__' in member.parts or member.suffix in ('.pyc', '.pyo'):
                    continue
                if member.is_symlink():
                    entry = ZipInfo(name)
                    entry.create_system = 3
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                    archive.writestr(entry, os.readlink(member), ZIP_STORED)
                elif member.is_file():
                    archive.write(member, name)
        with ZipFile(temp) as archive:
            invalid = archive.testzip()
            if invalid is not None:
                raise RuntimeError(f'ZIP verification failed: {invalid}')
        temp.replace(out)
    finally:
        temp.unlink(missing_ok=True)


def sign_mac(application, target, signer, identity, log):
    if signer:
        command = [signer, 'sign', '--config-file', '/dev/null', application]
    else:
        command = ['codesign', '--force', '--deep', '--sign', identity, '--timestamp=none', application]
    with log.open('w', encoding='utf-8') as stream:
        subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=True)
        if signer:
            # Ad-hoc signatures carry code directories and resource seals without a CMS certificate.
            print(verify_app(application / 'Contents', target), file=stream)
        else:
            subprocess.run(['codesign', '--verify', '--deep', '--strict', application],
                           stdout=stream, stderr=subprocess.STDOUT, check=True)


ICONS = ROOT / 'release/icons'
PRODUCT, FORMER = 'Huewright', 'ToneRelay'       # packages up to 2.4 and the 1.8.1 runtime seeds use the former name


def rename_seed(stage, is_mac):
    """Give the unpacked 1.8.1 runtime the current product name.

    Its compiled launchers open resources/ToneRelay.py, so that entry script keeps its name. The bundle identifier
    also stays: macOS ties folder permissions to it.
    """
    if is_mac:
        platform = (stage / f'{FORMER}.app').rename(stage / f'{PRODUCT}.app') / 'Contents'
        (platform / 'MacOS' / FORMER).rename(platform / 'MacOS' / PRODUCT)
        info = platform / 'Info.plist'
        properties = plistlib.loads(info.read_bytes())
        properties.update(CFBundleExecutable=PRODUCT, CFBundleName=PRODUCT, CFBundleIconFile=f'{PRODUCT}.icns')
        (platform / f'Resources/{FORMER}.icns').unlink(missing_ok=True)
        shutil.copy2(ICONS / f'{PRODUCT}.icns', platform / 'Resources')
        info.write_bytes(plistlib.dumps(properties))
    else:
        platform = (stage / FORMER).rename(stage / PRODUCT)
        (platform / f'{FORMER}.exe').rename(platform / f'{PRODUCT}.exe')
    return platform


def build_windows_launcher(destination, prefix=''):
    """Compile scripts/launcher.c with the product icon and version details (MinGW; `prefix` for a cross compiler)."""
    numbers = ','.join([*VERSION.split('-', 1)[0].split('.'), str(BUILD)])
    with TemporaryDirectory(prefix='tonerelay-launcher-') as folder:
        work = Path(folder)
        shutil.copy2(ICONS / f'{PRODUCT}.ico', work / 'app.ico')
        (work / 'app.rc').write_text(f'''1 ICON "app.ico"
1 VERSIONINFO
FILEVERSION {numbers}
PRODUCTVERSION {numbers}
FILETYPE 1
{{
  BLOCK "StringFileInfo" {{
    BLOCK "040904B0" {{
      VALUE "FileDescription", "{PRODUCT}"
      VALUE "ProductName", "{PRODUCT}"
      VALUE "FileVersion", "{VERSION}"
      VALUE "ProductVersion", "{RELEASE_ID}"
      VALUE "OriginalFilename", "{PRODUCT}.exe"
    }}
  }}
  BLOCK "VarFileInfo" {{ VALUE "Translation", 0x409, 1200 }}
}}
''', encoding='ascii')
        subprocess.run([f'{prefix}windres', 'app.rc', '-O', 'coff', '-o', 'app.o'], cwd=work, check=True)
        subprocess.run([f'{prefix}gcc', '-O2', '-s', '-static', '-municode', '-mwindows',
                        str(ROOT / 'scripts/launcher.c'), 'app.o', '-o', 'app.exe'], cwd=work, check=True)
        shutil.copy2(work / 'app.exe', destination)


def embedded_runtime(stage, target):
    is_mac = target.startswith('Mac')
    names = [f'{name}.app/Contents' if is_mac else name for name in (PRODUCT, FORMER)]
    platform = next((stage / name for name in names if (stage / name).is_dir()), stage / names[0])
    return platform, platform / ('Resources' if is_mac else 'resources')


def embedded_environment():
    environment = os.environ.copy()
    for name in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH'):
        environment.pop(name, None)
    environment.update(QT_QPA_PLATFORM='offscreen', OMP_NUM_THREADS='3', OPENBLAS_NUM_THREADS='2')
    return environment


def embedded_test(platform, resources, is_mac, test, *args):
    python = (resources / 'runtime/python/bin/python3.12' if is_mac
              else platform / 'runtime/python/python.exe')
    command = [str(python), '-B', '-s', '-X', 'utf8', '-c',
               'import runpy, sys; sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name="__main__")',
               str(test), *map(str, args)]
    subprocess.run(command, cwd=resources, env=embedded_environment(), timeout=1050, check=True)


def smoke_test(platform, resources, is_mac):
    launcher = (platform / 'MacOS' / platform.parent.stem if is_mac else platform / f'{platform.name}.exe')
    with TemporaryDirectory(prefix='tonerelay-launch-') as directory:
        probe = Path(directory).resolve()
        subprocess.run([str(launcher)], cwd=resources, timeout=60, check=True,
                       env={**embedded_environment(), 'TONERELAY_STARTUP_CHECK': str(probe)})
        # The Windows launcher starts its bundled Python process and returns immediately.
        receipt = probe / 'startup-ok.txt'
        deadline = monotonic() + 40
        while not receipt.is_file() and monotonic() < deadline:
            sleep(.2)
        if not receipt.is_file() or receipt.read_text(encoding='ascii').strip() != f'{VERSION} {BUILD}':
            raise RuntimeError(f'The final archive launcher did not start and close {PRODUCT}: {launcher.name}')
        print('Native application launcher opened and closed the final ZIP editor', flush=True)
    embedded_test(platform, resources, is_mac, ROOT / 'tests/packaged_smoke.py')


def verify_downloaded_runtime(stage, target, commit):
    is_mac = target.startswith('Mac')
    platform, resources = embedded_runtime(stage, target)
    if is_mac:
        subprocess.run(['codesign', '--verify', '--deep', '--strict', platform.parent], check=True)
        subprocess.run(['codesign', '-dv', platform.parent], check=True)
    build_info = json.loads((resources / 'BUILD_INFO.json').read_text(encoding='utf-8'))
    identity = {k: build_info.get(k) for k in ('version', 'release', 'build', 'commit')}
    if identity != {'version': VERSION, 'release': RELEASE_ID, 'build': BUILD, 'commit': commit}:
        raise ValueError('Unexpected build metadata in final archive')
    if BUILD >= 20400 and not (build_info.get('lens_native') and build_info.get('rays_native')):
        raise ValueError('The final archive does not record its native Lens Blur and Creative Rays cores')
    assert_assets(resources)
    print(f'Release input {target} {RELEASE_ID} Build {BUILD} {commit}', flush=True)
    smoke_test(platform, resources, is_mac)


def build(target, seeds, out, signer, identity, models=None, verify_runtime=False, *,
          commit=None, include_source=False):
    release = out / f'{PRODUCT}_{VERSION}_{target}.zip'
    is_mac = target.startswith('Mac')
    with TemporaryDirectory(prefix='tonerelay-build-', dir=out) as folder:
        stage = Path(folder)
        lock = LOCK[target]
        extract_seed(seeds / lock['archive'], lock, stage)
        platform = rename_seed(stage, is_mac)
        application = stage / f'{PRODUCT}.app'
        resources = platform / ('Resources' if is_mac else 'resources')
        site_packages = (resources / 'runtime/python/lib/python3.12/site-packages' if is_mac
                         else platform / 'runtime/python/Lib/site-packages')
        if 'heif_wheel' in lock:
            heif_wheel = locked_file(lock['heif_wheel'], seeds)
            replace_seed_wheel(site_packages, heif_wheel, 'pillow_heif', '1.2.0', '1.9.0')
        if 'rubicon_wheel' in lock:
            rubicon = locked_file(lock['rubicon_wheel'], seeds)
            print(f"Adding {rubicon.name}, SHA-256 {lock['rubicon_wheel']['sha256']}", flush=True)
            add_seed_wheel(site_packages, rubicon, 'rubicon_objc', '0.6.0')
        if 'rawpy_source' in lock:
            # 2.5: RawPy built from source on this Mac (OpenMP, deterministic X-Trans schedule; build_rawpy_mac.py).
            rawpy_build = json.loads((seeds / 'rawpy-wheel.json').read_text(encoding='utf-8'))
            if rawpy_build['sources'] != lock['rawpy_source'] or rawpy_build['target'] != target:
                raise ValueError('The RawPy wheel does not match the upstream source lock or this target')
            name = rawpy_build['filename']
            arch = 'arm64' if target == 'Mac_AppleSilicon' else 'x86_64'
            if not re.fullmatch(rf'rawpy-0\.28\.0-cp312-cp312-macosx_[0-9]+_[0-9]+_{arch}\.whl', name):
                raise ValueError('The built RawPy wheel has an unexpected ABI')
            rawpy_wheel = seeds / name
            verify_seed(rawpy_wheel, rawpy_build)
            print(f'Installing RawPy wheel {name}, SHA-256 {rawpy_build["sha256"]}', flush=True)
            seeded = next(site_packages.glob('rawpy-*.dist-info')).name.removeprefix('rawpy-').removesuffix('.dist-info')
            replace_seed_wheel(site_packages, rawpy_wheel, 'rawpy', seeded, '0.28.0')
        lens_native = build_lens_native()
        rays_native = build_rays_native()
        color_native = build_color_native()
        raw_unpack = build_raw_unpack(seeds)
        shutil.copytree(ROOT / 'tone_relay', resources / 'tone_relay', dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'dnglab.exe', 'models'))
        ensure_common_assets(resources, seeds)
        stage_native(target, seeds, resources)
        if models is not None:
            embed(models, resources / 'tone_relay/assets')
        for name in ('ToneRelay.py', 'requirements.txt'):
            shutil.copy2(ROOT / name, resources)
        (resources / 'BUILD_INFO.json').write_text(json.dumps(
            {'version': VERSION, 'release': RELEASE_ID, 'build': BUILD, 'commit': commit,
             'lens_native': lens_native, 'rays_native': rays_native, 'color_native': color_native, 'raw_unpack': raw_unpack},
            indent=2) + '\n', encoding='utf-8')
        docs = stage if is_mac else platform
        if BUILD >= 20200:
            validations = resources / 'scripts'
            validations.mkdir(exist_ok=True)
            shutil.copy2(ROOT / 'scripts/validate_hardware.py', validations)
            launcher = 'Run_Full_Validation_Mac.command' if is_mac else 'Run_Full_Validation_Windows.cmd'
            shutil.copy2(ROOT / launcher, docs)
            if (ROOT / 'scripts/lens_gpu_acceptance.py').is_file():
                # Lens Blur GPU acceptance kit (2.4.1 round): run beside the app, returns results-lensgpu-*.zip.
                for name in ('lens_gpu_acceptance.py', 'fetch_raw_qa.py'):
                    shutil.copy2(ROOT / 'scripts' / name, validations)
                shutil.copy2(ROOT / ('Run_LensGPU_Acceptance_Mac.command' if is_mac
                                     else 'Run_LensGPU_Acceptance_Windows.cmd'), docs)
            shutil.copy2(ROOT / 'MODEL_REGISTRY.json', docs)
            if BUILD >= 20800:
                # The release notes and the quick start in the three languages of the interface.
                # (The features and the tutorial of 3.0 are in 3.0.0's, what 3.0.1 corrected in its own.)
                for version in ('3.2.0', '3.1.0', '3.0.1', '3.0.0'):
                    for language in ('', '.zh-CN', '.en'):
                        shutil.copy2(ROOT / f'docs/studio/RELEASE-{version}{language}.md', docs)
                for name in ('快速使用.zh-CN.txt', 'Quick_Start.txt'):
                    shutil.copy2(ROOT / name, docs)
                shutil.copy2(ROOT / 'docs/studio/LENS-GPU-241.md', docs)
            elif BUILD >= 20400:
                shutil.copy2(ROOT / ('docs/studio/RELEASE-2.4.0.md' if BUILD >= 20410 else 'docs/studio/BETA-2.4.md'), docs)
                if (ROOT / 'docs/studio/LENS-GPU-241.md').is_file():
                    shutil.copy2(ROOT / 'docs/studio/LENS-GPU-241.md', docs)
            elif BUILD >= 20303:
                shutil.copy2(ROOT / 'docs/studio/RELEASE-2.3.3.md', docs)
            elif BUILD >= 20302:
                shutil.copy2(ROOT / 'docs/studio/RELEASE-2.3.2.md', docs)
            elif BUILD >= 20301:
                shutil.copy2(ROOT / 'docs/studio/RELEASE-2.3-FINAL.md', docs)
            elif BUILD >= 20300:
                shutil.copy2(ROOT / 'docs/studio/RELEASE-2.3.md', docs)
            for log in ('CHANGELOG.zh-TW.md', 'CHANGELOG.zh-CN.md'):
                shutil.copy2(ROOT / log, docs)
            for guide in ('VALIDATION-2.2.md', 'INSTALL.zh-TW.md', 'INSTALL.zh-CN.md', 'INSTALL.en.md'):
                shutil.copy2(ROOT / 'docs/studio' / guide, docs)
        for name in ('快速使用.txt', '第三方來源.txt', 'CHANGELOG.md'):
            shutil.copy2(ROOT / name, docs)
        for name in ('INSTALL.md', 'THIRD_PARTY.md', 'KNOWN_ISSUES.md'):
            shutil.copy2(ROOT / 'docs' / name, docs)
        if 'rawpy_source' in lock:
            shutil.copy2(seeds / 'rawpy-wheel.json', docs)
            shutil.copytree(seeds / 'RawPy_Licenses', docs / 'RawPy_Licenses', dirs_exist_ok=True)
        if models is not None:
            for name in ('MODELS.zh-TW.md', 'MODELS.zh-CN.md', 'MODELS.en.md'):
                shutil.copy2(ROOT / 'docs/studio' / name, docs)
            shutil.copy2(ROOT / 'LICENSES.md', docs)
        if is_mac:
            info = platform / 'Info.plist'
            properties = plistlib.loads(info.read_bytes())
            properties['CFBundleShortVersionString'] = VERSION.split('-', 1)[0]
            properties['CFBundleVersion'] = str(BUILD)
            info.write_bytes(plistlib.dumps(properties))
            launcher = ROOT / 'release/build20009/macos/ToneRelay'
            if target == 'Mac_AppleSilicon':
                shutil.copy2(launcher, platform / 'MacOS' / PRODUCT)
        else:
            build_windows_launcher(platform / f'{PRODUCT}.exe')
            (platform / 'BUILD.txt').write_text(f'{PRODUCT} {RELEASE_ID} / Build {BUILD} / Windows x64\n', encoding='utf-8')
        if is_mac:
            sign_mac(application, target, signer, identity, out / f'{target}.sign.log')
        write_archive(stage, release)
        if include_source:
            source(out, assets_from=resources, commit=commit)
    if verify_runtime:
        with TemporaryDirectory(prefix='tonerelay-final-', dir=out) as folder:
            stage = Path(folder)
            extract_archive(release, stage)
            print(f'Testing re-extracted final ZIP {release.name}', flush=True)
            verify_downloaded_runtime(stage, target, commit)
    print(f'{release.name} {release.stat().st_size:,} bytes · {checksum(release)}', flush=True)


def source_path(root, name):
    path = root / name
    if (not name or '\\' in name or ':' in name or '..' in PurePosixPath(name).parts
            or PurePosixPath(name).is_absolute() or path.is_symlink()
            or not path.resolve().is_relative_to(root.resolve())):
        raise ValueError(f'Invalid source member: {name}')
    return path


def stage_commit(root, project, commit):
    """Export tracked files only, including newly added root documents and new modules."""
    git = ['git', '-C', str(root)]
    head = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
    if commit != head or subprocess.run([*git, 'diff', '--quiet', '--no-ext-diff', head, '--']).returncode:
        raise ValueError('The release source must be a clean checkout of the requested commit')
    records = subprocess.check_output([*git, 'ls-tree', '-rz', head])
    expected = {}
    for entry in filter(None, records.split(b'\0')):
        info, name = entry.split(b'\t', 1)
        mode, kind, blob = info.decode('ascii').split()
        if mode not in ('100644', '100755') or kind != 'blob':
            raise ValueError(f'Unsupported source entry: {name!r}')
        expected[name.decode('utf-8')] = (mode, blob)
    bundle = project.parent / 'source.tar'
    subprocess.run([*git, 'archive', '--format=tar', f'--output={bundle}', head], check=True)
    files = {}
    with tarfile.open(bundle, 'r:') as archive:
        for member in archive:
            if member.isdir():
                continue
            if not member.isfile() or member.name not in expected:
                raise ValueError(f'Unexpected source member: {member.name}')
            path = source_path(project, member.name)
            mode, blob = expected.pop(member.name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as original, path.open('xb') as out:
                shutil.copyfileobj(original, out)
            # Git SHA-1 identifies the tracked blob. Use SHA-256 for the release manifest.
            data = path.read_bytes()
            identity = sha1(f'blob {len(data)}\0'.encode() + data, usedforsecurity=False).hexdigest()
            if identity != blob:
                raise ValueError(f'Changed source member: {member.name}')
            path.chmod(int(mode[-3:], 8))
            files[member.name] = checksum(path)
    bundle.unlink()
    if expected:
        raise ValueError(f'Incomplete source archive staging: {next(iter(expected))}')
    return files


def stage_unpacked(root, project, commit):
    info = json.loads((root / 'BUILD_INFO.json').read_text(encoding='utf-8'))
    if info.get('commit') != commit or not info.get('source_files'):
        raise ValueError('Rebuild the pinned source from its clean Git checkout')
    for name, digest in info['source_files'].items():
        path = source_path(project, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path(root, name), path)
        if checksum(path) != digest:
            raise ValueError(f'Changed unpacked source member: {name}')
    return info['source_files']


def build_lens_native():
    """Compile the Lens Blur native core for this host and prove it loads (see lens_native.py)."""
    subprocess.run([sys.executable, str(ROOT / 'scripts/build_lens_native.py'), '--check'], check=True, cwd=ROOT)
    manifest = json.loads((ROOT / 'tone_relay/native/lens_core.json').read_text(encoding='utf-8'))
    return {k: manifest[k] for k in ('source_sha256', 'abi', 'system', 'machine', 'libraries')}


def build_rays_native():
    """Compile the Creative Rays (P8) core for this host and prove it renders (see build_rays_native.py)."""
    subprocess.run([sys.executable, str(ROOT / 'scripts/build_rays_native.py'), '--check'], check=True, cwd=ROOT)
    manifest = json.loads((ROOT / 'tone_relay/creative_rays/core/native/crays8.json').read_text(encoding='utf-8'))
    return {k: manifest[k] for k in ('file', 'sha256', 'source_sha256', 'compiler', 'system', 'machine')}


def build_color_native():
    """Compile the colour core (interactive preview LUT) for this host and prove it equals NumPy."""
    subprocess.run([sys.executable, str(ROOT / 'scripts/build_color_native.py'), '--check'], check=True, cwd=ROOT)
    manifest = json.loads((ROOT / 'tone_relay/native/color_core.json').read_text(encoding='utf-8'))
    return {k: manifest[k] for k in ('file', 'sha256', 'source_sha256', 'abi', 'compiler', 'system', 'machine')}


def build_raw_unpack(seeds):
    """Compile the helper for Sony Compressed HQ and Nikon HE files for this host and prove it runs (3.0.1)."""
    subprocess.run([sys.executable, str(ROOT / 'scripts/build_raw_unpack.py'), '--cache', str(seeds), '--check'], check=True, cwd=ROOT)
    manifest = json.loads((ROOT / 'tone_relay/native/raw_unpack.json').read_text(encoding='utf-8'))
    return {k: manifest[k] for k in ('file', 'sha256', 'source_sha256', 'libraw', 'compiler', 'system', 'machine')}


def source(out, *, assets_from=ROOT, commit=None):
    release = out / f'{PRODUCT}_{VERSION}_Source.zip'
    assert_assets(assets_from)
    with TemporaryDirectory(prefix='tonerelay-source-', dir=out) as folder:
        stage = Path(folder)
        project = stage / PRODUCT
        project.mkdir()
        info = {'version': VERSION, 'release': RELEASE_ID, 'build': BUILD, 'commit': commit}
        if commit:
            stage_files = stage_commit if (ROOT / '.git').exists() else stage_unpacked
            info['source_files'] = stage_files(ROOT, project, commit)
        else:
            # Unversioned local builds can retain edits without including arbitrary root files.
            for name in ('tone_relay', 'native_f', 'tests', 'scripts', 'docs', 'release', 'harness', 'benchmarks', '.github', '.codex'):
                shutil.copytree(ROOT / name, project / name,
                                ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'dnglab.exe', 'models',
                                                              'lens_core*.so', 'lens_core*.dylib', 'lens_core*.dll',
                                                              'lens_core.json', 'color_core.so', 'color_core.dylib',
                                                              'color_core.dll', 'color_core.json',
                                                              'raw_unpack', 'raw_unpack.exe', 'raw_unpack.json',
                                                              'raw_unpack-licenses'))
            for name in ('ToneRelay.py', 'requirements.txt', 'CHANGELOG.md', '快速使用.txt', '快速使用.zh-CN.txt',
                         'Quick_Start.txt', '第三方來源.txt',
                         'README.md', 'README.zh-CN.md', 'README.en.md', 'AGENTS.md', 'ROADMAP.md', 'ARCHITECTURE.md', 'DEVELOPMENT_STATUS.md',
                         'MODEL_REGISTRY.json', 'TEST_REPORT.md', 'LICENSES.md', 'BASELINE.json',
                         'CHANGELOG.zh-TW.md', 'CHANGELOG.zh-CN.md',
                         'SOURCE_ASSETS.json', '.gitignore'):
                shutil.copy2(ROOT / name, project)
            for name in ('Run_Full_Validation_Mac.command', 'Run_Full_Validation_Windows.cmd',
                         'Run_LensGPU_Acceptance_Mac.command', 'Run_LensGPU_Acceptance_Windows.cmd',
                         'DEVELOPMENT_PROGRESS.md', 'TASK_STATUS.json', 'HANDOFF.md'):
                if (ROOT / name).is_file():
                    shutil.copy2(ROOT / name, project)
        for name in ASSET_LOCK['files']:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_file():
                shutil.copy2(assets_from / name, target)
        assert_assets(project)
        (project / 'BUILD_INFO.json').write_text(json.dumps(info, indent=2) + '\n', encoding='utf-8')
        write_archive(stage, release)
    print(f'{release.name} {release.stat().st_size:,} bytes · {checksum(release)}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--target', choices=tuple(LOCK) + ('source',), action='append', required=True)
    parser.add_argument('--mac-signer', type=Path, help='Path to rcodesign. On macOS, defaults to codesign.')
    parser.add_argument('--sign-identity', default='-', help='macOS codesign identity')
    parser.add_argument('--full-models', type=Path, help='Directory prepared by scripts/stage_models.py')
    parser.add_argument('--verify-runtime', action='store_true', help='Test the embedded executable on its native OS')
    parser.add_argument('--commit', help='Commit to record in the package')
    parser.add_argument('--include-source', action='store_true', help='Also build a source ZIP from the recovered assets')
    args = parser.parse_args()
    if args.commit and not re.fullmatch('[a-f0-9]{40}', args.commit):
        parser.error('--commit must be a full Git commit SHA')
    if args.include_source and args.target != ['Mac_AppleSilicon']:
        parser.error('--include-source requires a single Mac_AppleSilicon target')
    if any(target != 'source' for target in args.target) and args.seeds is None:
        parser.error('--seeds is required for desktop builds')
    if args.verify_runtime and args.full_models is None:
        parser.error('--verify-runtime requires --full-models')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for target in args.target:
        if target == 'source':
            assert_assets()
            source(out, commit=args.commit)
        else:
            build(target, args.seeds, out, args.mac_signer, args.sign_identity, args.full_models,
                  args.verify_runtime, commit=args.commit, include_source=args.include_source)


if __name__ == '__main__':
    main()
