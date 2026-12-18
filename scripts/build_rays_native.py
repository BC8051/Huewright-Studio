"""Build the Creative Rays (P8) native CPU core for the host platform.

    python scripts/build_rays_native.py [--check]

Output: tone_relay/creative_rays/core/native/libcrays8-<sys.platform>-<machine>.<ext>, the prebuilt
name crays8/native.py loads first, plus crays8.json (SHA-256, compiler, flags). Flags follow the P8
research builds: -O3 -std=c99, no fast-math, no FMA contraction, no OpenMP (threads come from the
Python band pool). Windows uses MinGW gcc like the P8 Windows test build (-static-libgcc); MSVC
(/fp:precise) is the fallback when gcc is absent. macOS builds for the host architecture with the
same minimum OS as the Lens Blur core.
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
from build_lens_native import MAC_MIN, compiler_version, machine, msvc_environment  # noqa: E402
from tone_relay.creative_rays.core import native  # noqa: E402

SOURCE = native.SOURCE
OUT = SOURCE.parent


def compile_core():
    target = OUT / native.prebuilt_name()
    if sys.platform == 'win32':
        gcc = os.environ.get('CC') or shutil.which('gcc')
        if gcc:
            flags = ['-O3', '-std=c99', '-shared', '-ffp-contract=off', '-fno-fast-math', '-fno-math-errno',
                     '-static-libgcc']
            subprocess.run([gcc, *flags, str(SOURCE), '-o', str(target)], check=True)
            return target, gcc, flags
        env = msvc_environment()
        cl = shutil.which('cl', path=env.get('PATH') or env.get('Path'))
        if not cl:
            raise RuntimeError('Neither MinGW gcc nor MSVC cl.exe found')
        flags = ['/nologo', '/O2', '/fp:precise', '/W3', '/LD']
        tmp = OUT / '_obj'
        tmp.mkdir(exist_ok=True)
        subprocess.run([cl, *flags, str(SOURCE), f'/Fo{tmp}\\', f'/Fe{target}', '/link', '/NOIMPLIB', '/NOEXP'],
                       check=True, env=env)
        shutil.rmtree(tmp, ignore_errors=True)
        return target, cl, flags
    cc = os.environ.get('CC') or ('clang' if sys.platform == 'darwin' else 'cc')
    flags = list(native.FLAGS)
    if sys.platform == 'darwin':
        flags = [f for f in flags if f not in ('-shared',)] + [
            '-dynamiclib', '-arch', 'arm64' if machine() == 'arm64' else 'x86_64',
            f'-mmacosx-version-min={MAC_MIN}', '-Wl,-headerpad_max_install_names']
    subprocess.run([cc, *flags, str(SOURCE), '-o', str(target), '-lm'], check=True)
    return target, cc, flags


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--check', action='store_true', help='load the library and render a small frame')
    args = p.parse_args()
    target, cc, flags = compile_core()
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = dict(source=SOURCE.name, source_sha256=hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
                    file=target.name, sha256=digest, bytes=target.stat().st_size, flags=flags,
                    compiler=compiler_version(cc), system=platform.system(), machine=machine(),
                    python=platform.python_version())
    (OUT / 'crays8.json').write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    print('built', target.name, digest[:16], flush=True)
    if args.check:
        import numpy as np
        from tone_relay import creative_rays as R
        info = native.info()
        if not info.get('prebuilt'):
            raise SystemExit(f'prebuilt Creative Rays core not used: {info}')
        img = (np.random.default_rng(1).random((96, 144, 3)) * 65535).astype(np.uint16)
        img[:12, 40:90] = 65535
        out = R.render(img, img, R.new_edit('window'), quality='preview', keep=False)
        if out.shape != img.shape or out.dtype != np.uint16 or (out == img).all():
            raise SystemExit('Creative Rays core self test produced no light')
        print(json.dumps(dict(info, self_test='ok')))


if __name__ == '__main__':
    main()
