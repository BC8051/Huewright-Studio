"""Build tone_relay/native/raw_unpack, the helper that unpacks Sony Compressed HQ and Nikon HE / HE* files (3.0.1).

    python scripts/build_raw_unpack.py [--out tone_relay/native] [--cache FOLDER] [--check]

One script for the three systems: clang on macOS (Apple silicon and Intel), MSVC on Windows, g++ (or $CXX) on Linux.
It compiles LibRaw's development version at one commit, fetched as a source archive with a pinned SHA-256, without any
change and without its demosaic, colour and writing parts, into one program of about 1 MB that needs no other library.
RawPy and its LibRaw 0.22.2 are not touched: they stay what opens every other photo (docs/studio/DECODER-3.0.1.md).

Next to the program: raw_unpack.json (hashes, compiler, flags) and raw_unpack-licenses/ (LibRaw's licence texts).
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import sleep

from build_desktop import checksum, locked_file
from build_lens_native import compiler_version, machine, msvc_environment

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tone_relay/native/raw_unpack.cpp'
PROGRAM = 'raw_unpack.exe' if os.name == 'nt' else 'raw_unpack'
MAC_MIN = {'arm64': '13.0', 'x86_64': '14.0'}       # as RawPy's build
COMMIT = 'a8f6488f4403ea3bd8d7ec6b16e904b2e82b89b3'
LIBRAW = {'filename': f'LibRaw-{COMMIT}.tar.gz', 'size': 667477,
          'sha256': '7e01918f571d3a8275015825eeb01fa6c6db4b948475f165d6e8de35ace60c85',
          'url': f'https://codeload.github.com/LibRaw/LibRaw/tar.gz/{COMMIT}'}
# What a mosaic does not need; LibRaw brings empty functions for these parts (its own Makefile.devel.noppr2i).
WITHOUT = ('demosaic', 'postprocessing', 'preprocessing', 'write')
EMPTY = ('postprocessing/postprocessing_ph.cpp', 'preprocessing/preprocessing_ph.cpp', 'write/write_ph.cpp')
NOTICES = ('COPYRIGHT', 'LICENSE.LGPL', 'LICENSE.CDDL')


def sources(tree):
    base = tree / 'src'
    found = [path for path in sorted(base.rglob('*.cpp')) if path.relative_to(base).parts[0] not in WITHOUT
             and path.name != 'libraw_c_api.cpp']
    return found + [base / name for name in EMPTY]


def compiler():
    """(command, flags for every file, flags for the program, environment)."""
    defines = {'LIBRAW_NODLL': None, 'LIBRAW_COMMIT': f'"{COMMIT}"'}
    if sys.platform == 'win32':
        env = msvc_environment()
        cc = shutil.which('cl', path=env.get('PATH') or env.get('Path'))
        if not cc:
            raise RuntimeError('MSVC cl.exe not found (install Visual Studio Build Tools with the C++ workload)')
        flags = ['/nologo', '/O2', '/EHsc', '/MT', '/W0', '/GS', '/std:c++14', '/DWIN32', '/D_CRT_SECURE_NO_WARNINGS']
        link = ['/link', '/SUBSYSTEM:CONSOLE', '/DYNAMICBASE', '/NXCOMPAT', 'ws2_32.lib']
        return cc, flags + [f'/D{name}' + (f'={text}' if text else '') for name, text in defines.items()], link, env
    mac = sys.platform == 'darwin'
    cc = os.environ.get('CXX') or ('clang++' if mac else 'g++')
    flags = ['-std=c++11', '-O2', '-w', '-fPIE', '-fstack-protector-strong', '-fvisibility=hidden']
    link = ['-lm']
    if mac:
        flags += ['-arch', machine(), f'-mmacosx-version-min={MAC_MIN[machine()]}']
    else:
        # The C++ library goes inside: a package must not depend on the version of the system it is unpacked on.
        link += ['-pie', '-static-libstdc++', '-static-libgcc', '-pthread']
    return cc, flags + [f'-D{name}' + (f'={text}' if text else '') for name, text in defines.items()], link, None


def fetched(cache):
    cache.mkdir(parents=True, exist_ok=True)
    for wait in (5, 20, 60, None):
        try:
            return locked_file(LIBRAW, cache)
        except OSError as error:            # (a hosted runner's connection times out now and then)
            if wait is None:
                raise
            print(LIBRAW['filename'], error, flush=True)
            sleep(wait)


def build(out, cache):
    archive = fetched(cache)
    cc, flags, link, env = compiler()
    msvc = sys.platform == 'win32'
    with TemporaryDirectory(prefix='hw-raw-unpack-') as folder:
        work = Path(folder)
        with tarfile.open(archive) as source:
            source.extractall(work, filter='data')
        tree = work / f'LibRaw-{COMMIT}'
        objects = work / 'objects'
        objects.mkdir()

        shutil.copy2(SOURCE, tree)

        def compile_one(path):
            # By its name inside the source tree: what a source calls itself is written into the program, and that
            # must not be a folder of the machine it was built on.
            name = objects / (path.stem + '.obj')
            subprocess.run([cc, *flags, '/I.' if msvc else '-I.', '/c' if msvc else '-c', path.relative_to(tree).as_posix(),
                            *([f'/Fo{name}'] if msvc else ['-o', str(name)])], check=True, env=env, cwd=tree)
            return str(name)

        files = [*sources(tree), tree / SOURCE.name]
        if len({path.stem for path in files}) != len(files):
            raise ValueError('two sources of one name')
        with ThreadPoolExecutor(int(os.environ.get('CMAKE_BUILD_PARALLEL_LEVEL') or os.cpu_count() or 1)) as pool:
            built = list(pool.map(compile_one, files))
        program = work / PROGRAM
        if msvc:
            subprocess.run([cc, '/nologo', '/MT', *built, f'/Fe{program}', *link], check=True, env=env)
        else:
            arch = flags[flags.index('-arch'):][:3] if '-arch' in flags else []
            subprocess.run([cc, *arch, *built, '-o', str(program), *link], check=True)
            subprocess.run(['strip', *(['-x'] if sys.platform == 'darwin' else []), str(program)], check=True)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(program, out / PROGRAM)
        notices = out / 'raw_unpack-licenses'
        notices.mkdir(exist_ok=True)
        for name in NOTICES:
            shutil.copy2(tree / name, notices / name)
    manifest = dict(file=PROGRAM, sha256=checksum(out / PROGRAM), bytes=(out / PROGRAM).stat().st_size,
                    source_sha256=checksum(SOURCE), libraw={'commit': COMMIT, 'sha256': LIBRAW['sha256'], 'url': LIBRAW['url']},
                    compiler=compiler_version(cc), flags=flags, system=platform.system(), machine=machine())
    (out / 'raw_unpack.json').write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    print('built', PROGRAM, f'{manifest["bytes"]:,} bytes, SHA-256', manifest['sha256'], flush=True)
    return out / PROGRAM


def check(program):
    """It runs, it is this LibRaw's, and it answers a file that is none with an exit code and not with a crash."""
    said = json.loads(subprocess.run([program, '--version'], capture_output=True, check=True, timeout=60).stdout)
    if said['commit'] != COMMIT:
        raise SystemExit(f'{program.name} was built from {said["commit"]}')
    for data in (b'', b'II*\0' + bytes(4096)):
        ran = subprocess.run([program], input=data, capture_output=True, timeout=60)
        if ran.returncode != 2 or ran.stdout:
            raise SystemExit(f'{program.name} took {len(data)} bytes of nothing for a RAW file: {ran.returncode}')
    print(json.dumps(said), flush=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=SOURCE.parent)
    parser.add_argument('--cache', type=Path, default=ROOT / 'build/raw-unpack')
    parser.add_argument('--check', action='store_true')
    given = parser.parse_args()
    made = build(given.out.resolve(), given.cache.resolve())
    if given.check:
        check(made)
