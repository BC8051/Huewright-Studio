"""Build the pinned RawPy 0.28.0 wheel for macOS (Apple silicon or Intel) from source.

Studio 2.5 (owner decision 2026-12-21, "option A"): PyPI's macOS RawPy wheels build LibRaw without OpenMP, so every
Fuji X-Trans photo is demosaiced on one core (the M4 has ten). This build adds

- OpenMP from LLVM's own OpenMP runtime source (pinned), so LibRaw's demosaic runs on all cores, and
- ToneRelay's deterministic parallel X-Trans schedule (`scripts/patches/libraw-0.22.2-xtrans-wavefront.patch`,
  from RAW Lab checkpoint K1). Unpatched, LibRaw 0.22's parallel X-Trans loop races and gives different pixels on
  every run; the wavefront order gives exactly the serial result. The patch also exports
  `tonerelay_xtrans_wavefront()`, which `tone_relay.libraw_threads` checks before it lets LibRaw use more than one
  thread for an X-Trans file.
- RawPy's `open_file` releasing Python's lock on macOS too (`scripts/patches/rawpy-0.28.0-open-file-nogil.patch`,
  2026-12-22). Upstream releases it on Windows only, so while LibRaw opened a file on a slow disk the interface
  thread could not run; browsing a folder of RAF froze the window once per photo. The patch marks the module with
  `TONERELAY_OPEN_FILE_NOGIL`, which `tone_relay.imaging.open_file_releases_gil` reads.

Everything else is as before: the codecs are built from the same pinned sources as the Intel build of 2.3, GPL
demosaic packs stay off, and the wheel is checked for its version, codecs, OpenMP and the marker before it is kept.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import venv

from build_desktop import LOCK, checksum, locked_file


ROOT = Path(__file__).resolve().parents[1]
TARGETS = {'arm64': ('Mac_AppleSilicon', '13.0'), 'x86_64': ('Mac_Intel', '14.0')}
PARALLEL_JOBS = '4'
PATCH = ROOT / 'scripts/patches/libraw-0.22.2-xtrans-wavefront.patch'
OPEN_PATCH = ROOT / 'scripts/patches/rawpy-0.28.0-open-file-nogil.patch'
RECEIPT = 'rawpy-wheel.json'
NOTICES = 'RawPy_Licenses'


def sources_for(target):
    return LOCK[target]['rawpy_source']


def run(command, *, env, cwd=None):
    print('+', ' '.join(map(str, command)), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def build_cmake(source, prefix, options, env):
    obj = source.parent / (source.name + '-build')
    run(['cmake', '-S', source, '-B', obj, '-DCMAKE_BUILD_TYPE=Release',
         f'-DCMAKE_INSTALL_PREFIX={prefix}', '-DCMAKE_INSTALL_LIBDIR=lib',
         '-DCMAKE_POSITION_INDEPENDENT_CODE=ON', *options], env=env)
    run(['cmake', '--build', obj, '--target', 'install', '--parallel', PARALLEL_JOBS], env=env)


def unpack(lock, cache, work):
    archive = locked_file(lock, cache)
    with tarfile.open(archive) as source:
        source.extractall(work, filter='data')
    return work / lock['directory']


def keep_notice(directory, name, notices):
    path = next((directory / candidate for candidate in ('LICENSE', 'LICENSE.txt', 'LICENSE.TXT', 'LICENSE.md',
                                                         'COPYING') if (directory / candidate).is_file()), None)
    if path is None:
        raise ValueError(f'Missing source license notice for {name}')
    shutil.copy2(path, notices / f'{name}-{path.name}')


def build_codecs(sources, cache, work, notices, env):
    prefix = work / 'codecs'
    for name, lock in sources['codecs'].items():
        directory = unpack(lock, cache, work)
        keep_notice(directory, name, notices)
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


def build_openmp(sources, cache, work, notices, env):
    """LLVM's OpenMP runtime (libomp), standalone. Shared: delocate then bundles it next to LibRaw in the wheel."""
    runtime = unpack(sources['openmp'], cache, work)
    modules = unpack(sources['llvm_cmake'], cache, work)
    modules.rename(work / 'cmake')                 # the standalone build looks for ../cmake
    keep_notice(runtime, 'llvm-openmp', notices)
    prefix = work / 'openmp'
    build_cmake(runtime, prefix, ['-DOPENMP_STANDALONE_BUILD=ON', '-DLIBOMP_INSTALL_ALIASES=OFF',
                                  '-DOPENMP_ENABLE_LIBOMPTARGET=OFF', '-DLIBOMP_OMPT_SUPPORT=OFF',
                                  '-DOPENMP_ENABLE_OMPT_TOOLS=OFF', f'-DCMAKE_INSTALL_NAME_DIR={prefix}/lib'], env)
    library = prefix / 'lib/libomp.dylib'
    if not library.is_file():
        raise ValueError('The OpenMP runtime build did not produce libomp.dylib')
    return prefix


def prepare_source(sources, cache, work, openmp):
    """Unpack RawPy, apply the X-Trans patch to its LibRaw and the open_file patch to RawPy, and let its build use
    OpenMP on macOS."""
    archive = locked_file(sources['source'], cache)
    with tarfile.open(archive) as source:
        source.extractall(work, filter='data')
    tree = work / sources['source']['filename'].removesuffix('.tar.gz')
    if checksum(PATCH) != sources['patch']['sha256']:
        raise ValueError('The LibRaw X-Trans patch does not match the source lock')
    subprocess.run(['patch', '-p1', '--forward', '-i', PATCH], cwd=tree / 'external/LibRaw', check=True)
    if checksum(OPEN_PATCH) != sources['open_patch']['sha256']:
        raise ValueError('The RawPy open_file patch does not match the source lock')
    subprocess.run(['patch', '-p1', '--forward', '-i', OPEN_PATCH], cwd=tree, check=True)
    setup = tree / 'setup.py'
    text = setup.read_text(encoding='utf-8')
    old_flag = '    enable_openmp = "ON" if isLinux else "OFF"\n'
    old_args = '        "-DCMAKE_INSTALL_NAME_DIR=" + install_name_dir,\n    ]\n'
    if text.count(old_flag) != 1 or text.count(old_args) != 1:
        raise ValueError('RawPy setup.py is not the reviewed 0.28.0 file')
    include, library = openmp / 'include', openmp / 'lib/libomp.dylib'
    flags = f'-Xpreprocessor -fopenmp -I{include}'
    extra = [f'-DOpenMP_C_FLAGS={flags}', f'-DOpenMP_CXX_FLAGS={flags}', '-DOpenMP_C_LIB_NAMES=omp',
             '-DOpenMP_CXX_LIB_NAMES=omp', f'-DOpenMP_omp_LIBRARY={library}']
    text = text.replace(old_flag, '    enable_openmp = "ON"   # ToneRelay: LLVM OpenMP runtime on macOS too\n')
    # setup.py joins the arguments into one shell command (os.system): each must be one shell word.
    text = text.replace(old_args, old_args[:-6] + ''.join(f'        {json.dumps(shlex.quote(arg))},\n'
                                                          for arg in extra) + '    ]\n')
    setup.write_text(text, encoding='utf-8')
    return tree


def build(dest):
    arch = platform.machine()
    if platform.system() != 'Darwin' or arch not in TARGETS or sys.version_info[:2] != (3, 12):
        raise ValueError('Building the RawPy wheel requires native macOS (arm64 or x86_64) with CPython 3.12')
    target, min_macos = TARGETS[arch]
    sources = sources_for(target)
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    cache = dest / 'rawpy-sources'
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='tr-rawpy-') as folder:
        work = Path(folder)
        notices = work / NOTICES
        notices.mkdir()
        build_env = work / 'build-env'
        venv.EnvBuilder(with_pip=True).create(build_env)
        bin_dir = build_env / 'bin'
        py = bin_dir / 'python'
        env = os.environ.copy()
        env.update(PATH=f'{bin_dir}{os.pathsep}{env.get("PATH", "")}',
                   MACOSX_DEPLOYMENT_TARGET=min_macos, ARCHFLAGS=f'-arch {arch}',
                   CMAKE_OSX_ARCHITECTURES=arch,
                   RAWPY_USE_SYSTEM_LIBRAW='0', RAWPY_BUILD_GPL_CODE='0',
                   CMAKE_BUILD_PARALLEL_LEVEL=PARALLEL_JOBS)
        run([py, '-m', 'pip', 'install', '--no-deps', '--only-binary=:all:', '-r',
             ROOT / 'scripts/intel-rawpy-build-requirements.txt'], env=env)
        prefix = build_codecs(sources, cache, work, notices, env)
        openmp = build_openmp(sources, cache, work, notices, env)
        # LibRaw's public header includes <omp.h> in an OpenMP build, so RawPy's extension needs its folder too.
        env.update(CMAKE_PREFIX_PATH=f'{prefix}{os.pathsep}{openmp}', PKG_CONFIG_PATH=str(prefix / 'lib/pkgconfig'),
                   DYLD_LIBRARY_PATH=str(openmp / 'lib'),
                   CFLAGS=f"{env.get('CFLAGS', '')} -I{openmp / 'include'}".strip(),
                   CPPFLAGS=f"{env.get('CPPFLAGS', '')} -I{openmp / 'include'}".strip())
        tree = prepare_source(sources, cache, work, openmp)
        for name in ('LICENSE', 'LICENSE.LibRaw'):
            shutil.copy2(tree / name, notices / f'rawpy-{name}')
        shutil.copy2(PATCH, notices / PATCH.name)
        shutil.copy2(OPEN_PATCH, notices / OPEN_PATCH.name)
        wheels = work / 'wheels'
        platform_tag = f'macosx_{min_macos.replace(".", "_")}_{arch}'
        # The framework Python advertises universal2 even when Clang emits one architecture.
        run([py, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '--no-index', '--no-cache-dir',
             '--config-settings', f'--build-option=--plat-name={platform_tag}',
             '--wheel-dir', wheels, tree], env=env)
        wheel, = wheels.glob(f'rawpy-0.28.0-*-{platform_tag}.whl')
        repaired = work / 'repaired'
        run(['delocate-wheel', '--require-archs', arch, '--require-target-macos-version', min_macos,
             '-w', repaired, wheel], env=env)
        output, = repaired.glob('rawpy-0.28.0-*.whl')
        check_env = {key: value for key, value in env.items() if key != 'DYLD_LIBRARY_PATH'}
        run([py, '-m', 'pip', 'install', '--no-deps', '--no-index', output], env=check_env)
        # In a fresh process without the build's library path: the bundled libomp must be the one that loads.
        run([py, '-c', CHECK], env=check_env, cwd=work)
        for outdated in dest.glob('rawpy-0.28.0-*.whl'):
            outdated.unlink()
        installed = dest / output.name
        shutil.copy2(output, installed)
        shutil.copytree(notices, dest / NOTICES, dirs_exist_ok=True)
        receipt = {'filename': installed.name, 'size': installed.stat().st_size, 'sha256': checksum(installed),
                   'target': target, 'macos': min_macos, 'sources': sources}
        (dest / RECEIPT).write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
        print(f'Built and loaded {installed.name} · SHA-256 {receipt["sha256"]}', flush=True)


CHECK = '''
import ctypes, glob, os, rawpy
required = ("LCMS", "REDCINECODEC", "DNGDEFLATECODEC", "DNGLOSSYCODEC", "OPENMP")
print(rawpy.__version__, rawpy.libraw_version, rawpy.flags, flush=True)
assert rawpy.__version__ == "0.28.0" and rawpy.libraw_version == (0, 22, 2)
assert all(rawpy.flags.get(name) for name in required), rawpy.flags
base = os.path.dirname(rawpy.__file__)
libraries = sorted(glob.glob(os.path.join(base, "libraw_r*.dylib")))
assert libraries and all(ctypes.CDLL(path).tonerelay_xtrans_wavefront() == 1 for path in libraries), libraries
libraw = libraries[0]
assert glob.glob(os.path.join(base, ".dylibs", "libomp*.dylib")), "libomp is not bundled"
print("OpenMP and the deterministic X-Trans schedule are in", os.path.basename(libraw), flush=True)
assert rawpy._rawpy.TONERELAY_OPEN_FILE_NOGIL is True, "RawPy open_file still holds the GIL"
print("RawPy open_file releases the GIL", flush=True)
'''


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    build(parser.parse_args().directory)
