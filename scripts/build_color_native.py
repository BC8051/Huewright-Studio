"""Build the native colour core (interactive preview 3D LUT) for the host platform.

    python scripts/build_color_native.py [--check]

Output: tone_relay/native/color_core.{so,dylib,dll} and color_core.json (SHA-256, compiler, flags, host).
No third-party dependencies, no OpenMP. Floating-point contraction is disabled on every compiler so the result
equals NumPy's float32 arithmetic bit for bit; `--check` loads the library and runs that comparison.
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
from build_lens_native import EXT, MAC_MIN, compiler_version, machine, msvc_environment  # noqa: E402

SOURCE = ROOT / 'tone_relay' / 'native' / 'color_core.c'


def compile_core(out):
    target = out / ('color_core' + EXT)
    if sys.platform == 'win32':
        env = msvc_environment()
        cc = shutil.which('cl', path=env.get('PATH') or env.get('Path'))
        if not cc:
            raise RuntimeError('MSVC cl.exe not found (install Visual Studio Build Tools with the C++ workload)')
        flags = ['/nologo', '/O2', '/fp:precise', '/W3', '/LD']
        with TemporaryDirectory() as tmp:
            subprocess.run([cc, *flags, str(SOURCE), f'/Fo{tmp}\\', f'/Fe{target}', '/link', '/NOIMPLIB', '/NOEXP'],
                           check=True, env=env)
        return target, cc, flags
    cc = os.environ.get('CC') or ('clang' if sys.platform == 'darwin' else 'cc')
    flags = ['-std=c99', '-O3', '-ffp-contract=off', '-fno-fast-math', '-fvisibility=hidden', '-Wall', '-Wextra']
    if sys.platform == 'darwin':
        flags += ['-dynamiclib', '-arch', 'arm64' if machine() == 'arm64' else 'x86_64',
                  f'-mmacosx-version-min={MAC_MIN}', '-Wl,-headerpad_max_install_names']
    else:
        flags += ['-shared', '-fPIC']
    subprocess.run([cc, *flags, str(SOURCE), '-o', str(target)], check=True)
    return target, cc, flags


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, default=SOURCE.parent)
    p.add_argument('--check', action='store_true', help='load the result and compare it with NumPy')
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    target, cc, flags = compile_core(args.out)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = dict(source=SOURCE.name, source_sha256=hashlib.sha256(SOURCE.read_bytes()).hexdigest(), abi=1,
                    file=target.name, sha256=digest, bytes=target.stat().st_size, flags=flags,
                    compiler=compiler_version(cc), system=platform.system(), machine=machine(),
                    python=platform.python_version())
    (args.out / 'color_core.json').write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    print('built', target.name, digest[:16], flush=True)
    if args.check:
        from tone_relay import color_native
        status = color_native.status()
        print(json.dumps(status))
        if not status['active']:
            raise SystemExit('native colour core failed to load or its NumPy comparison')


if __name__ == '__main__':
    main()
