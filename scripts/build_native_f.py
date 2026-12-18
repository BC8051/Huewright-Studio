"""Build a fresh, same-architecture CPU worker for the Studio desktop packages."""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import sleep

SRC = Path(__file__).resolve().parents[1] / 'native_f'
TARGETS = {
    'Mac_AppleSilicon': ('Darwin', 'arm64', 'arm64-studio-osx', 'arm64-osx'),
    'Mac_Intel': ('Darwin', 'x86_64', 'x64-studio-osx', 'x64-osx'),
    'Windows_x64': ('Windows', 'amd64', 'x64-studio-windows', 'x64-windows'),
}
BASE = 'd07e37a8b507a250a09696253b41e1a82df0240e'
PORT_TREE = '99dc7c52a7e6011ad729b4e46dacbe6032f46c86'
SOURCES = {
    'LibRaw-0.22.2.tar.gz':
        '24313fbdc0f91432cf1de9fd1a7af56cc01c314760194a32fed8e7f5b991ff35'
        'e34fe04606e40ed86b3982f88e141c54b528d33631b420b71525abb06c95f5f4',
    'LibRaw-cmake-eb98e432.tar.gz':
        '63e68a4d30286ec3aa97168d46b7a1199268099ae27b61abcc92e93ec30e48d3'
        '64086227983a1d724415e5f4da44d905422f30192453b95f31040e5f8469c3f9',
}


def run(*command, cwd=None):
    subprocess.run(command, cwd=cwd, check=True)


def output(*command):
    return subprocess.check_output(command, text=True, errors='replace').strip()


def digest(path, algorithm='sha256'):
    with path.open('rb') as reader:
        return hashlib.file_digest(reader, algorithm).hexdigest()


def inventory(root):
    files = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'Unexpected symlink in native staging: {path}')
        if path.is_file():
            files[path.relative_to(root).as_posix()] = digest(path)
    return files


def check_host(target):
    system, arch, *_ = TARGETS[target]
    if ((platform.system(), platform.machine().lower()) != (system, arch)
            or sys.version_info[:2] != (3, 12) or struct.calcsize('P') != 8):
        raise RuntimeError(f'{target} requires native 64-bit Python 3.12 on {system} {arch}')
    if system == 'Darwin':
        if output('uname', '-m') != arch or not shutil.which('pkg-config'):
            raise RuntimeError('Expected native Darwin and pkg-config')
        translated = subprocess.run(['sysctl', '-in', 'sysctl.proc_translated'], capture_output=True)
        if translated.stdout.strip() == b'1':
            raise RuntimeError('Rosetta is not a native build')
        run('sw_vers')
        run('clang', '--version')
    print('Native F host:', platform.system(), arch, platform.python_version(), flush=True)


def build(work, target):
    system, arch, triplet, host = TARGETS[target]
    vcpkg, installed, build_dir = work / 'v', work / 'i', work / 'b'
    if json.loads((SRC / 'vcpkg.json').read_text())['builtin-baseline'] != BASE:
        raise ValueError('vcpkg baseline mismatch')
    run(sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
        '--no-deps', '--require-hashes', '--only-binary=:all:', '--force-reinstall',
        '-r', SRC / 'pybind11.lock')
    # vcpkg's bootstrap resolves this override before creating its own directories.
    (work / 'downloads').mkdir()
    os.environ.update(VCPKG_ROOT=str(vcpkg), VCPKG_DISABLE_METRICS='1',
                      VCPKG_DOWNLOADS=str(work / 'downloads'), VCPKG_BINARY_SOURCES='clear',
                      VCPKG_MAX_CONCURRENCY='2', CMAKE_BUILD_PARALLEL_LEVEL='2')
    run('git', 'init', '-q', vcpkg)
    run('git', '-C', vcpkg, 'remote', 'add', 'origin', 'https://github.com/microsoft/vcpkg.git')
    run('git', '-C', vcpkg, 'fetch', '--quiet', '--filter=blob:none', 'origin', BASE)
    run('git', '-C', vcpkg, 'checkout', '--quiet', '--detach', 'FETCH_HEAD')
    if output('git', '-C', vcpkg, 'rev-parse', 'HEAD') != BASE:
        raise ValueError('vcpkg checkout mismatch')
    # libraw 0.22.2#1 predates the registry HEAD. A filtered clone does not
    # yet have its blobs. Resolve them here, while Git has the runner's network
    # environment; vcpkg clears this environment for checkout-index on Windows.
    # Keep the exact port and build-system patches as distribution evidence.
    port_zip = work / 'LibRaw-vcpkg-port.zip'
    for attempt in range(3):
        try:
            run('git', '-C', vcpkg, 'archive', '--format=zip', f'--output={port_zip}', PORT_TREE)
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            sleep(5 * (attempt + 1))
    if system == 'Windows':
        run('cmd.exe', '/d', '/c', 'bootstrap-vcpkg.bat', '-disableMetrics', cwd=vcpkg)
        exe = vcpkg / 'vcpkg.exe'
        generator = ['-G', 'Visual Studio 17 2022', '-A', 'x64']
    else:
        run('bash', 'bootstrap-vcpkg.sh', '-disableMetrics', cwd=vcpkg)
        exe = vcpkg / 'vcpkg'
        generator = ['-G', 'Ninja', f'-DCMAKE_OSX_ARCHITECTURES={arch}',
                     '-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0']
    overlay = SRC / 'triplets'
    run(exe, 'install', '--triplet', triplet, '--host-triplet', host,
        f'--overlay-triplets={overlay}', f'--x-manifest-root={SRC}', f'--x-install-root={installed}',
        '--clean-buildtrees-after-build', '--clean-packages-after-build')
    prefix = installed / triplet
    os.environ.update(PKG_CONFIG_PATH='', PKG_CONFIG_LIBDIR=os.pathsep.join(
        [str(prefix / 'lib/pkgconfig'), str(prefix / 'share/pkgconfig')]))
    toolchain = vcpkg / 'scripts/buildsystems/vcpkg.cmake'
    pybind_dir = output(sys.executable, '-m', 'pybind11', '--cmakedir')
    run('cmake', '-S', SRC, '-B', build_dir, *generator, '-DCMAKE_BUILD_TYPE=Release',
        f'-DCMAKE_TOOLCHAIN_FILE={toolchain}', '-DVCPKG_MANIFEST_MODE=OFF',
        f'-DVCPKG_OVERLAY_TRIPLETS={overlay}', f'-DVCPKG_TARGET_TRIPLET={triplet}',
        f'-DVCPKG_HOST_TRIPLET={host}', f'-DVCPKG_INSTALLED_DIR={installed}',
        f'-DCMAKE_PREFIX_PATH={prefix}', f'-DPython_EXECUTABLE={sys.executable}',
        f'-Dpybind11_DIR={pybind_dir}')
    run('cmake', '--build', build_dir, '--config', 'Release', '--parallel', '2')
    extension, = build_dir.rglob('_tonerelay_raw*.pyd' if system == 'Windows' else '_tonerelay_raw*.so')
    return extension, prefix


def mac_runtime(extension, prefix, runtime, arch):
    """Flatten the pinned Mach-O dependency closure, not every vcpkg binary."""
    pending = [extension]
    while pending:
        original = pending.pop()
        dest = runtime / original.name
        if dest.exists():
            continue
        shutil.copyfile(original, dest)
        if output('lipo', '-archs', dest) != arch:
            raise ValueError(f'Wrong architecture: {dest.name}')
        edits = []
        if dest.suffix == '.dylib':
            edits.extend(['-id', '@loader_path/' + dest.name])
        for line in output('otool', '-L', dest).splitlines()[1:]:
            link = line.strip().split(' (compatibility version')[0]
            name = Path(link).name
            if link.startswith(('/usr/lib/', '/System/Library/')) or name == dest.name:
                continue
            if link.startswith('/') and not Path(link).resolve().is_relative_to(prefix):
                raise ValueError(f'Unpinned native linkage: {link}')
            lib = next((p for p in (prefix / 'lib' / name, prefix / 'lib/manual-link' / name)
                        if p.is_file() and p.resolve().is_relative_to(prefix)), None)
            if not lib:
                raise ValueError(f'Unresolved native library: {link}')
            if link != '@loader_path/' + name:
                edits.extend(['-change', link, '@loader_path/' + name])
            pending.append(lib)
        for path in set(re.findall(r'cmd LC_RPATH\s+cmdsize \d+\s+path (.*?) \(offset',
                                   output('otool', '-l', dest))):
            edits.extend(['-delete_rpath', path])
        if edits:
            run('install_name_tool', *edits, dest)
        run('codesign', '--force', '--sign', '-', '--timestamp=none', dest)
        run('codesign', '--verify', '--strict', dest)
        run('otool', '-L', dest)


def windows_runtime(extension, prefix, runtime):
    """Only ship x64 vcpkg DLLs required by the isolated extension."""
    where = Path(os.environ['ProgramFiles(x86)']) / 'Microsoft Visual Studio/Installer/vswhere.exe'
    vs = Path(output(where, '-latest', '-products', '*', '-requires',
                     'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'))
    dumpbin = sorted(vs.glob('VC/Tools/MSVC/*/bin/Hostx64/x64/dumpbin.exe'))[-1]
    libs = {p.name.lower(): p for p in (prefix / 'bin').rglob('*.dll')}
    seed_dlls = set()
    pending = [extension]
    while pending:
        original = pending.pop()
        dest = runtime / original.name
        if dest.exists():
            continue
        data = original.read_bytes()
        pe, = struct.unpack_from('<I', data, 60)
        if data[:2] != b'MZ' or data[pe:pe+6] != b'PE\0\0\x64\x86':
            raise ValueError(f'Not an x64 PE image: {original.name}')
        shutil.copyfile(original, dest)
        dependencies = output(dumpbin, '/nologo', '/dependents', dest)
        for name in re.findall(r'(?im)^\s*([\w.\-]+\.dll)\s*$', dependencies.lower()):
            if name in libs:
                pending.append(libs[name])
            elif name.startswith(('msvcp140', 'vcruntime140', 'concrt140', 'python312.', 'python3.')):
                seed_dlls.add(name)
            elif not (name.startswith(('api-ms-', 'ext-ms-'))
                      or (Path(os.environ['SystemRoot']) / 'System32' / name).is_file()):
                raise ValueError(f'Unresolved DLL: {name}')
    return sorted(seed_dlls)


def notices(work, prefix, out):
    """Ship the CDDL sources and actual build inputs alongside binary notices."""
    shutil.copyfile(SRC / 'README.md', out / 'README.md')
    ports = out / 'vcpkg'
    ports.mkdir()
    copied = set()
    for path in (prefix / 'share').glob('*/copyright'):
        copied.add(path.parent.name)
        shutil.copyfile(path, ports / (path.parent.name + '.txt'))
    required = {'libraw', 'lcms', 'jasper', 'zlib', 'opencv4', 'libjpeg-turbo'}
    if not required.issubset(copied):
        raise ValueError(f'Missing vcpkg licenses: {required - copied}')
    vcpkg = work / 'v'
    shutil.copyfile(vcpkg / 'LICENSE.txt', ports / 'vcpkg.txt')
    shutil.copyfile(work / 'LibRaw-vcpkg-port.zip', out / 'LibRaw-vcpkg-port.zip')
    dist = metadata.distribution('pybind11')
    license_file, = [p for p in dist.files or [] if p.name == 'LICENSE' and 'licenses' in p.parts]
    shutil.copyfile(dist.locate_file(license_file), out / 'pybind11.txt')
    for path in (work / 'downloads').iterdir():
        if path.is_file() and 'libraw' in path.name.lower():
            sha = digest(path, 'sha512')
            for name, expected in SOURCES.items():
                if sha == expected:
                    shutil.copyfile(path, out / name)
    if any(not (out / name).is_file() for name in SOURCES):
        raise ValueError('Missing or changed LibRaw corresponding source archives')
    with tarfile.open(out / 'LibRaw-0.22.2.tar.gz') as archive:
        for relative in ('src/demosaic/dcb_demosaic.cpp', 'src/x3f/x3f_utils_patched.cpp'):
            with archive.extractfile('LibRaw-0.22.2/' + relative) as stream:
                comment = stream.read().split(b'*/', 1)[0] + b'*/\n'
                if b'Redistribution' not in comment:
                    raise ValueError('Expected upstream BSD notice')
                (out / (Path(relative).stem + '.txt')).write_bytes(comment)
    with tarfile.open(out / 'LibRaw-cmake-eb98e432.tar.gz') as archive:
        license_entry, = [item for item in archive if item.name.endswith('/LICENSE')]
        (out / 'LibRaw-cmake.txt').write_bytes(archive.extractfile(license_entry).read())


def prepare(target, seeds):
    check_host(target)
    stage = seeds / 'native_f' / target
    if stage.exists():
        raise ValueError('Start with a new native staging directory')
    with TemporaryDirectory(prefix='trf-') as temp:
        work = Path(temp).resolve()
        extension, prefix = build(work, target)
        payload = work / 'payload'
        runtime, info = payload / 'runtime', payload / 'notices'
        runtime.mkdir(parents=True)
        info.mkdir()
        seed_dlls = []
        if target.startswith('Mac'):
            mac_runtime(extension, prefix, runtime, TARGETS[target][1])
        else:
            seed_dlls = windows_runtime(extension, prefix, runtime)
        for library in ('raw', 'opencv_core', 'opencv_imgproc', 'jpeg', 'lcms'):
            if not any(library in p.name.lower() and p.suffix in ('.dylib', '.dll') for p in runtime.iterdir()):
                raise ValueError(f'No dynamic {library} dependency')
        notices(work, prefix, info)
        manifest = dict(target=target, seed_dlls=seed_dlls, arch=platform.machine().lower(), vcpkg=BASE,
                        python=platform.python_version(), pybind11=metadata.version('pybind11'),
                        source=inventory(SRC), runtime=inventory(runtime), notices=inventory(info))
        (info / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n',
                                             encoding='utf-8')
        shutil.copytree(payload, stage)
    print('Native CPU dependency build and staging complete:', target, sorted(manifest['runtime']), flush=True)


def stage_native(target, seeds, resources):
    stage = seeds / 'native_f' / target
    runtime, info = stage / 'runtime', stage / 'notices'
    manifest = json.loads((info / 'manifest.json').read_text(encoding='utf-8'))
    notices_inventory = inventory(info)
    notices_inventory.pop('manifest.json')
    if (manifest['target'] != target or manifest['arch'] != TARGETS[target][1]
            or manifest['vcpkg'] != BASE or manifest['source'] != inventory(SRC)
            or manifest['runtime'] != inventory(runtime) or manifest['notices'] != notices_inventory):
        raise ValueError('Native staging input mismatch')
    if target == 'Windows_x64':
        python = resources.parent / 'runtime/python'
        dll_paths = [python, python / 'Lib/site-packages/PySide6']
        for name in manifest['seed_dlls']:
            if not any((folder / name).is_file() for folder in dll_paths):
                raise ValueError(f'Native F requires missing portable DLL: {name}')
    shutil.copytree(runtime, resources / 'native_f_runtime')
    shutil.copytree(info, resources / 'Native-F-Notices')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=TARGETS)
    parser.add_argument('seeds', type=Path)
    args = parser.parse_args()
    prepare(args.target, args.seeds.resolve())
