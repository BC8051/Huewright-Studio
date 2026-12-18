"""Build the pinned native RawPy wheel when PyPI has no macOS Intel wheel."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import venv

from build_desktop import LOCK, checksum, locked_file


ROOT = Path(__file__).resolve().parents[1]
SOURCES = LOCK['Mac_Intel']['rawpy_intel']
MIN_MACOS = '14.0'
PARALLEL_JOBS = '4'


def run(command, *, env, cwd=None):
    subprocess.run(command, cwd=cwd, env=env, check=True)


def build_cmake(source, prefix, options, env):
    obj = source.parent / (source.name + '-build')
    run(['cmake', '-S', source, '-B', obj, '-DCMAKE_BUILD_TYPE=Release',
         f'-DCMAKE_INSTALL_PREFIX={prefix}', '-DCMAKE_INSTALL_LIBDIR=lib',
         '-DCMAKE_POSITION_INDEPENDENT_CODE=ON', *options], env=env)
    run(['cmake', '--build', obj, '--target', 'install', '--parallel', PARALLEL_JOBS], env=env)


def build_codecs(cache, work, env):
    prefix = work / 'codecs'
    notices = work / 'Intel_RAW_Licenses'
    notices.mkdir(exist_ok=True)
    for name, lock in SOURCES['codecs'].items():
        archive = locked_file(lock, cache)
        with tarfile.open(archive) as source:
            source.extractall(work, filter='data')
        directory = work / lock['directory']
        license_path = next((directory / name for name in ('LICENSE', 'LICENSE.txt', 'LICENSE.md', 'COPYING')
                             if (directory / name).is_file()), None)
        if license_path is None:
            raise ValueError(f'Missing source license notice for {name}')
        shutil.copy2(license_path, notices / f'{name}-{license_path.name}')
        if name == 'libjpeg-turbo':
            shutil.copy2(directory / 'README.ijg', notices / 'libjpeg-turbo-README.ijg')
            build_cmake(directory, prefix, ['-DENABLE_SHARED=OFF', '-DWITH_JPEG8=ON',
                                            '-DWITH_TURBOJPEG=OFF', '-DWITH_SIMD=OFF'], env)
        elif name == 'lcms2':
            run(['./configure', f'--prefix={prefix}', '--enable-static', '--disable-shared',
                 '--with-pic', '--without-jpeg', '--without-tiff'], cwd=directory, env=env)
            run(['make', '-j', PARALLEL_JOBS, 'install'], cwd=directory, env=env)
        elif name == 'jasper':
            build_cmake(directory, prefix, ['-DJAS_ENABLE_SHARED=OFF', '-DJAS_ENABLE_LIBJPEG=OFF',
                                            '-DJAS_ENABLE_OPENGL=OFF', '-DJAS_ENABLE_DOC=OFF',
                                            '-DJAS_ENABLE_PROGRAMS=OFF'], env)
    return prefix


def build(dest):
    if platform.system() != 'Darwin' or platform.machine() != 'x86_64' or sys.version_info[:2] != (3, 12):
        raise ValueError('Building the Intel wheel requires native macOS x86-64 with CPython 3.12')
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    cache = dest / 'intel-rawpy-sources'
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='tr-rawpy-intel-') as folder:
        work = Path(folder)
        build_env = work / 'build-env'
        venv.EnvBuilder(with_pip=True).create(build_env)
        bin_dir = build_env / 'bin'
        py = bin_dir / 'python'
        env = os.environ.copy()
        env.update(PATH=f'{bin_dir}{os.pathsep}{env.get("PATH", "")}',
                   MACOSX_DEPLOYMENT_TARGET=MIN_MACOS, ARCHFLAGS='-arch x86_64',
                   RAWPY_USE_SYSTEM_LIBRAW='0', RAWPY_BUILD_GPL_CODE='0',
                   CMAKE_BUILD_PARALLEL_LEVEL=PARALLEL_JOBS)
        run([py, '-m', 'pip', 'install', '--no-deps', '--only-binary=:all:', '-r',
             ROOT / 'scripts/intel-rawpy-build-requirements.txt'], env=env)
        prefix = build_codecs(cache, work, env)
        env.update(CMAKE_PREFIX_PATH=str(prefix), PKG_CONFIG_PATH=str(prefix / 'lib/pkgconfig'))
        source = locked_file(SOURCES['source'], cache)
        wheels = work / 'wheels'
        platform_tag = f'macosx_{MIN_MACOS.replace(".", "_")}_x86_64'
        # The framework Python advertises universal2 even when Clang emits only x86-64.
        run([py, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '--no-index', '--no-cache-dir',
             '--config-settings', f'--build-option=--plat-name={platform_tag}',
             '--wheel-dir', wheels, source], env=env)
        wheel, = wheels.glob(f'rawpy-0.28.0-*-{platform_tag}.whl')
        repaired = work / 'repaired'
        run(['delocate-wheel', '--require-archs', 'x86_64', '--require-target-macos-version', MIN_MACOS,
             '-w', repaired, wheel], env=env)
        output, = repaired.glob('rawpy-0.28.0-*.whl')
        run([py, '-m', 'pip', 'install', '--no-deps', '--no-index', output], env=env)
        run([py, '-c',
             'import rawpy; required=("LCMS", "REDCINECODEC", "DNGDEFLATECODEC", "DNGLOSSYCODEC"); '
             'print(rawpy.__version__, rawpy.libraw_version, rawpy.flags, flush=True); '
             'assert rawpy.__version__ == "0.28.0" and rawpy.libraw_version == (0, 22, 2); '
             'assert all(rawpy.flags.get(name) for name in required)'], env=env)
        for outdated in dest.glob('rawpy-0.28.0-*.whl'):
            outdated.unlink()
        installed = dest / output.name
        shutil.copy2(output, installed)
        shutil.copytree(work / 'Intel_RAW_Licenses', dest / 'Intel_RAW_Licenses', dirs_exist_ok=True)
        receipt = {'filename': installed.name, 'size': installed.stat().st_size,
                   'sha256': checksum(installed), 'sources': SOURCES}
        (dest / 'rawpy-intel-wheel.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
        print(f'Built and loaded {installed.name} · SHA-256 {receipt["sha256"]}', flush=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    build(parser.parse_args().directory)
