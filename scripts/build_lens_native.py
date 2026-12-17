"""Build the Lens Blur native CPU core for the host platform.

    python scripts/build_lens_native.py [--out tone_relay/native] [--check]

Outputs (no third-party dependencies, no OpenMP):
    macOS arm64          lens_core.dylib                   (NEON is baseline)
    macOS x86_64         lens_core.dylib, lens_core_avx2.dylib
    Windows x64 (MSVC)   lens_core.dll,   lens_core_avx2.dll
    Linux x86_64         lens_core.so,    lens_core_avx2.so
    Linux aarch64        lens_core.so

Floating-point contraction is disabled on every compiler so the compositing
passes match NumPy bit for bit. A manifest with SHA-256, compiler, flags and
host is written next to the libraries (lens_core.json).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tone_relay' / 'native' / 'lens_core.c'
EXT = {'darwin': '.dylib', 'win32': '.dll'}.get(sys.platform, '.so')
MAC_MIN = '14.0'


def machine():
    m = platform.machine().lower()
    return {'amd64': 'x86_64', 'x64': 'x86_64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(m, m)


def variants():
    base = [('lens_core', [])]
    if machine() == 'x86_64':
        base.append(('lens_core_avx2', ['/arch:AVX2'] if sys.platform == 'win32' else ['-mavx2', '-mfma']))
    return base


def compiler_version(cc):
    try:
        out = subprocess.run([cc] if sys.platform == 'win32' else [cc, '--version'],
                             capture_output=True, text=True, errors='replace')
        return (out.stdout or out.stderr).strip().splitlines()[0]
    except OSError:
        return None


def msvc_environment():
    """Current environment if cl.exe is on PATH, else the one vcvars64.bat sets up (via vswhere)."""
    if shutil.which('cl'):
        return dict(os.environ)
    vswhere = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
    if not vswhere.is_file():
        return dict(os.environ)
    install = subprocess.run([str(vswhere), '-latest', '-products', '*', '-requires',
                              'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath'],
                             capture_output=True, text=True, check=True).stdout.strip()
    vcvars = Path(install) / 'VC/Auxiliary/Build/vcvars64.bat'
    dump = subprocess.run(f'"{vcvars}" >nul && set', shell=True, capture_output=True, text=True, check=True).stdout
    return dict(line.split('=', 1) for line in dump.splitlines() if '=' in line)


def compile_one(name, extra, out):
    target = out / (name + EXT)
    if sys.platform == 'win32':
        env = msvc_environment()
        cc = shutil.which('cl', path=env.get('PATH') or env.get('Path'))
        if not cc:
            raise RuntimeError('MSVC cl.exe not found (install Visual Studio Build Tools with the C++ workload)')
        flags = ['/nologo', '/O2', '/fp:precise', '/W3', '/LD', *extra]
        with TemporaryDirectory() as tmp:
            cmd = [cc, *flags, str(SOURCE), f'/Fo{tmp}\\', f'/Fe{target}', '/link', '/NOIMPLIB', '/NOEXP']
            subprocess.run(cmd, check=True, env=env)
    else:
        cc = os.environ.get('CC') or ('clang' if sys.platform == 'darwin' else 'cc')
        flags = ['-std=c99', '-O3', '-ffp-contract=off', '-fno-fast-math', '-fvisibility=hidden',
                 '-Wall', '-Wextra', *extra]
        if sys.platform == 'darwin':
            flags += ['-dynamiclib', '-arch', 'arm64' if machine() == 'arm64' else 'x86_64',
                      f'-mmacosx-version-min={MAC_MIN}', '-Wl,-headerpad_max_install_names']
        else:
            flags += ['-shared', '-fPIC']
        cmd = [cc, *flags, str(SOURCE), '-o', str(target)]
        subprocess.run(cmd, check=True)
    return target, cc, flags


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, default=SOURCE.parent)
    p.add_argument('--check', action='store_true', help='load the result and run its self test')
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    built = []
    for name, extra in variants():
        target, cc, flags = compile_one(name, extra, args.out)
        built.append(dict(file=target.name, sha256=sha256(target), bytes=target.stat().st_size,
                          flags=flags, compiler=compiler_version(cc)))
        print('built', target.name, built[-1]['sha256'][:16], flush=True)
    manifest = dict(source=SOURCE.name, source_sha256=sha256(SOURCE), abi=1, system=platform.system(),
                    machine=machine(), python=platform.python_version(), libraries=built)
    (args.out / 'lens_core.json').write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    if args.check:
        sys.path.insert(0, str(ROOT))
        from tone_relay import lens_native
        status = lens_native.status()
        print(json.dumps(status))
        if not status['active']:
            raise SystemExit('native Lens Blur core failed to load or self test')


if __name__ == '__main__':
    main()
