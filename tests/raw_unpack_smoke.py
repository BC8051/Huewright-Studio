"""The RAW helper (tone_relay/native/raw_unpack) on real files of the cameras it is for.

    python tests/raw_unpack_smoke.py FOLDER [--files all] [--damage 60] [--report report.json]

Fetches CC0 photos from raw.pixls.us into FOLDER by their SHA-256, unless they are there, and checks for each:
the sensor's data are, to the byte, what the Linux build of 2026-12-27 gave (so all systems and runs agree); the
photo opens at the size of the camera's other files and shows what the camera's JPEG shows; without the helper it is
an unsupported RAW with its JPEG, as in part 1 of 3.0.1. Then the helper gets damaged copies: cut short and with
flipped bits. It may refuse them or give wrong data, but it ends in time and by itself, also where the decoder crashes: for one
of them (a slice height of 0 in a Nikon header) it is known to.
"""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]

import numpy as np                                                                              # noqa: E402

from fetch_raw_qa import fetch                                                                  # noqa: E402
from tone_relay import cameras, failures, imaging, raw_container, raw_unpack                    # noqa: E402
from tone_relay.raw_engine import RawOptions                                                    # noqa: E402

URL = 'https://raw.pixls.us/getfile.php/{}/nice/{}'
SONY = 'Sony%20-%20ILCE-7M5%20-%2014bit%20%283:2%29.ARW'
# (name, number, the archive's name, bytes, SHA-256, SHA-256 of the unpacked sensor data, fetched by default)
FILES = (
    ('A7V-APSC-HQ.ARW', 8849, SONY, 11481088, 'c16cae99d26a2f8ad183d31a23823310a994aa058d55cfe56e4f82ba56865f57',
     'cf827ab85b037562b10e9fd4bb6fefb85c3a2a4c795afc88875a55918325c287', True),
    ('Z5II-DX-HE.NEF', 7737, 'Nikon%20-%20Z5_2%20-%208bit%20compressed%20%283:2%29.NEF', 6174720,
     '196971ea960cfa6f5c0a19cebe515ac118e079c57ceeef850ab3a4995dc7d20f',
     '090d6e66ca9b65997120b129492f07fd977b2948e6a8d501c79e89c1dd43c0a2', True),
    ('Z6III-HE.NEF', 7810, 'Nikon%20-%20Z6_3%20-%208bit%20compressed%20%283:2%29.NEF', 6520320,
     'a8fa2cacadcf9dc85475ebcf37fcc32614072bc155e39d01491cb9e293c1343d',
     'aed484eb6349cbfad85dfa842713bd7ea4ba5d7c31ce457ba115f0f92dc43a26', True),
    ('A7V-HQ.ARW', 8846, SONY, 23232512, '4e3a99cbcf2a348decaf3ca68c5de22b7a05eaa590f4e9184735c1f9c45213a7',
     '8808a8ee1f63bd9e04dcfaa974c2ecf079648cdc0fbd97970dce37b1bca08bfc', False),
    ('A7V-compressed.ARW', 8847, SONY, 23314432, '46d73475dfd8f96fd7e2f4d4a721a36cbbaba3d6ea95a4851809cd9d252b2a80',
     '3a6d2903c8a442796135eb1482cbc8809e058da5fb889a6e1f341ce592a7221f', False),
    ('Z50II-HE.NEF', 7764, 'Nikon%20-%20Z50_2%20-%208bit%20compressed%20%283:2%29.NEF', 12438016,
     '71c12d398e6f5a01e0e32c2211c40cafdb29e85ba1e17c4f65e7a4e958754c54',
     '046f78f95763f43cb9888a40cf2bb2d50c29b8268ca82f000a30516f5da6d846', False),
)


def peak(process):
    """The most memory a process that has ended had, in MB (Windows)."""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ('peak', 'now', 'a', 'b', 'c', 'd', 'e', 'f')]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    ask = ctypes.WinDLL('psapi').GetProcessMemoryInfo
    ask.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    return round(counters.peak / 1048576) if ask(int(process._handle), ctypes.byref(counters), counters.cb) else None


# (POSIX: a child is charged with what its parent had before it became another program, so a small parent asks.)
SMALL = ('import resource, subprocess, sys; subprocess.run(sys.argv[1:], stdout=subprocess.DEVNULL); '
         'print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)')


def memory(data):
    if os.name == 'nt':
        process = subprocess.Popen(raw_unpack._command(), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        process.communicate(data)
        return peak(process)
    said = subprocess.run([sys.executable, '-I', '-S', '-c', SMALL, *raw_unpack._command()], input=data, capture_output=True)
    return round(int(said.stdout) / (1048576 if sys.platform == 'darwin' else 1024))


def ask(data):
    """(exit code, what it wrote, seconds) for one run of the helper."""
    began = time.perf_counter()
    process = subprocess.Popen(raw_unpack._command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        process.stdin.write(data)
        process.stdin.close()
    except OSError:
        pass
    said = process.stdout.read()
    return process.wait(), said, time.perf_counter() - began


def damaged(data, count, seed=301):
    """Copies of a photo with something wrong: a third cut short, the others with 1 to 200 bits changed, half of
    those in the first 256 KB of the sensor's data, where its tables are."""
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'photo.nef'
        path.write_bytes(data)
        start, length = (raw_container.sensor_directory(path).number(tag) for tag in (273, 279))
    chance = random.Random(seed)
    for number in range(count):
        if number % 3 == 0:
            yield 'cut', data[:chance.randrange(start // 2, start + length)]
            continue
        copy = bytearray(data)
        reach = min(length, 1 << 18) if number % 2 else length
        for _ in range(chance.choice((1, 3, 20, 200))):
            copy[start + chance.randrange(reach)] ^= 1 << chance.randrange(8)
        yield 'bits', bytes(copy)


def without_slices(data):
    """A Nikon file whose JPEG XS picture header gives its slices no height (found by flipping bits)."""
    at = data.index(b"\xff\x12", data.index(b"\xff\x10\xff\x50"))       # its header: length (2 bytes), length of all (4),
    copy = bytearray(data)              # profile, level, width, height, precinct width, slice height (2 each)
    copy[at + 18:at + 20] = b'\0\0'
    return bytes(copy)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--files', choices=('few', 'all'), default='few')
    parser.add_argument('--damage', type=int, default=60, help='damaged copies of each photo')
    parser.add_argument('--report', type=Path)
    given = parser.parse_args()
    assert raw_unpack.available(), f'{raw_unpack.HELPER} is missing: scripts/build_raw_unpack.py'
    given.folder.mkdir(parents=True, exist_ok=True)
    report = {'system': platform.platform(), 'machine': platform.machine(), 'cores': os.cpu_count(), 'files': {}}
    failed = []

    def expect(good, text):
        if not good:
            failed.append(text)
            print('FAILED', text, flush=True)

    for name, number, original, size, digest, mosaic, few in FILES:
        if not few and given.files != 'all':
            continue
        for wait in (5, 20, 60, None):          # (the archive's server answers 503 at times)
            try:
                path = fetch(given.folder, name, URL.format(number, original), size, digest)
                break
            except OSError as error:
                print(name, error, flush=True)
                if wait is None:
                    raise
                time.sleep(wait)
        data = path.read_bytes()
        runs = [ask(data) for _ in range(3)]
        found = [hashlib.sha256(said.partition(b'\n')[2]).hexdigest() for _code, said, _time in runs]
        expect(all(code == 0 for code, *_ in runs), f'{name}: exit codes {[run[0] for run in runs]}')
        expect(set(found) == {mosaic}, f'{name}: other sensor data: {found}')
        began = time.perf_counter()
        photo = imaging.load_photo(path, 900, raw_options=RawOptions())
        seconds = time.perf_counter() - began
        agreed = cameras.agreement(photo.image, imaging.quick_preview(path, 900))
        expect(agreed is not None and agreed > .9, f'{name}: the camera\'s JPEG shows something else ({agreed})')
        os.environ['TONERELAY_RAW_UNPACK'] = '0'
        try:
            imaging.load_photo(path, 900)
            expect(False, f'{name}: opened without the helper')
        except failures.UnsupportedRaw:
            pass
        finally:
            del os.environ['TONERELAY_RAW_UNPACK']
        codes, longest = {}, 0.
        copies = [*damaged(data, given.damage)]
        if raw_container.packing(path) == 'nikon-he':
            copies.append(('no slice', without_slices(data)))
        for kind, copy in copies:
            code, said, took = ask(copy)
            expect(code in (0, 2, 4, 6), f'{name}: exit code {code} for a damaged copy')
            whole = len(said.partition(b'\n')[2]) == 2 * int(np.prod(photo.size))
            answer = f'{kind}: ' + ({0: 'unpacked', 2: 'refused', 4: 'refused', 6: 'crash, caught'}.get(code, f'crash {code}'))
            codes[answer] = codes.get(answer, 0) + 1
            longest = max(longest, took)
            expect(code or whole, f'{name}: exit code 0 with {len(said)} bytes')
        expect(longest < 60, f'{name}: {longest:.0f} s for a damaged copy')
        report['files'][name] = {'size': photo.size, 'seconds': [round(run[2], 2) for run in runs], 'MB': memory(data),
                                 'preview_seconds': round(seconds, 2), 'agreement': round(agreed, 3),
                                 'preview_sha256': hashlib.sha256(photo.image.tobytes()).hexdigest()[:16],
                                 'damaged': codes, 'damaged_longest': round(longest, 2)}
        print(name, json.dumps(report['files'][name]), flush=True)
    report['failed'] = failed
    if given.report:
        given.report.parent.mkdir(parents=True, exist_ok=True)
        given.report.write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    print('OK' if not failed else f'{len(failed)} failed', flush=True)
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    main()
