"""RAW files in a packing LibRaw 0.22.2 does not know: Sony Compressed and Compressed HQ, Nikon HE and HE* (3.0.1).

LibRaw's development version unpacks them, but it cannot take the place of the released one: it gives other pixels for
photos that are right today (0.88 % of an X-T5's) and other picture areas (docs/studio/DECODER-3.0.1.md). So RawPy
and its LibRaw 0.22.2 open every photo as before, and only for a file they refuse, in one of the packings
`raw_container.packing` names, a helper built from the development version (native/raw_unpack.cpp) unpacks the sensor's
data. It does nothing else: the camera's values, the interpolation and the colours stay LibRaw 0.22.2's and ours.

The data go back to LibRaw 0.22.2 in the file itself: `uncompressed` is the photo's own bytes with the unpacked data
behind them, and with three entries of the sensor's directory changed to say so (the packing: none; where the data
are; how long). That is a file as the camera writes it uncompressed, so black level, white balance, picture area,
exposure and preview are read from where they are read in every other file of that camera. It exists in memory only.

The helper is a program of its own. A damaged file can crash it and not the editor, and there is one LibRaw in this
process. Where it is missing, was built for another system, fails or takes too long, `uncompressed` returns None, and
the photo is what it was without it: a file this version cannot unpack, shown by its camera JPEG.

TONERELAY_RAW_UNPACK=0 turns it off.
"""
import json
import logging
import os
from pathlib import Path
import struct
import subprocess
import threading

import numpy as np

from . import raw_container

_LOG = logging.getLogger(__name__)
HELPER = Path(__file__).with_name('native') / ('raw_unpack.exe' if os.name == 'nt' else 'raw_unpack')
LIMIT = 120.                        # seconds: 45 MP take two on a slow processor
SITES = 200_000_000                 # of a sensor: more is a damaged file
OFFSETS, LENGTHS, BITS, BLACK = 273, 279, 258, 0x7310          # (the last: Sony's)
LONG, WHITE = 4, (1 << 14) - 1      # a TIFF's 32-bit number; the largest 14-bit value
_one = threading.Lock()             # one at a time: it needs up to 25 bytes a site while it works


class _Failed(Exception):
    """The helper did not give the sensor's data; its text is for the log."""


def available():
    return os.environ.get('TONERELAY_RAW_UNPACK', '1') != '0' and HELPER.is_file()


def _command():
    return [str(HELPER)]


def _run(file, data):
    """Give the helper the file and take what it answers: what the data are, with the data in `data`."""
    process = subprocess.Popen(_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               close_fds=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    clock = threading.Timer(LIMIT, process.kill)
    clock.daemon = True
    clock.start()
    try:
        with process.stdin as sink:         # it reads all of the file before it writes the first byte
            sink.write(file)
        line = process.stdout.readline(1024)
        got = 0
        while line and got < len(data):
            read = process.stdout.readinto(data[got:])
            if not read:
                break
            got += read
        more = process.stdout.read(1)
        code = process.wait()
    except OSError as error:                # it ended before it had read the file
        raise _Failed(f'{error} (exit code {process.poll()})') from error
    finally:
        clock.cancel()
        process.kill()
        process.stdout.close()
        process.wait()
    if code or got != len(data) or more:
        raise _Failed(f'exit code {code}, {got} of {len(data)} bytes{" and more" if more else ""}')
    return json.loads(line)


def _sony(values, told, directory):
    """Sony's data in the units of the camera's other files. The packing holds them at twice those: its black level is
    1024 where the file says 512, and one scene's data lie 1.95 to 1.98 times as high (docs/studio/DECODER-3.0.1.md).
    Halves are rounded to the even number, so that the shadows get neither lighter nor darker."""
    if told['black'] != 2 * directory.number(BLACK, 0):
        raise _Failed(f'a black level of {told["black"]} where the file says {directory.number(BLACK)}')
    for row in values:                      # (row by row: no second copy of the frame)
        row += (row >> 1) & 1
        row >>= 1
    np.minimum(values, WHITE, out=values)   # and as far as they reach there


def _point(file, at, changes):
    """Write other numbers into the directory at `at`, for tags that hold one number."""
    order = '<' if file[:2] == b'II' else '>'
    count, = struct.unpack_from(order + 'H', file, at)
    for place in range(at + 2, at + 2 + 12 * count, 12):
        tag, _kind, number, _value = struct.unpack_from(order + 'HHII', file, place)
        if tag in changes and number == 1:
            struct.pack_into(order + 'HHII', file, place, tag, LONG, 1, changes.pop(tag))
    if changes:
        raise _Failed(f'no single number under {sorted(changes)}')


def uncompressed(path):
    """The photo as a file with uncompressed sensor data (a bytearray), or None where that cannot be had."""
    packing = raw_container.packing(path)
    if not packing or not available():
        return None
    directory = raw_container.sensor_directory(path)
    width, height = directory.number(256), directory.number(257)
    if directory.number(BITS) != 14 or not 0 < width * height <= SITES:
        return None
    try:
        size = os.path.getsize(path)
        start = size + -size % 16
        file = bytearray(start + 2 * width * height)
        with open(path, 'rb') as source, _one:
            if source.readinto(memoryview(file)[:size]) != size:
                raise _Failed('the file became shorter')
            told = _run(memoryview(file)[:size], memoryview(file)[start:])
        if (told['width'], told['height']) != (width, height):
            raise _Failed(f'{told["width"]} x {told["height"]} where the file says {width} x {height}')
        values = np.frombuffer(file, '<u2', width * height, start).reshape(height, width)
        if packing == 'sony-hq':
            _sony(values, told, directory)
        if file[:2] == b'MM':
            values.byteswap(inplace=True)
        _point(file, directory.at, {raw_container.COMPRESSION: 1, OFFSETS: start, LENGTHS: 2 * width * height})
    except (_Failed, OSError, ValueError, KeyError, TypeError, struct.error) as error:
        _LOG.warning('%s (%s) stays packed: %s: %s', Path(path).name, packing, type(error).__name__, error)
        return None
    return file
