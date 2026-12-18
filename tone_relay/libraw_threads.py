"""Deterministic LibRaw decoding of X-Trans files (Studio 2.4, from RAW Lab checkpoint K1).

K1 root cause: LibRaw 0.22's OpenMP Markesteijn (X-Trans) tile loop writes `image[]` in place while the
neighbouring tile reads its 16 px halo, a data race. With more than one OpenMP thread the same RAF gives
different pixels on every run (X-T5: up to thousands of codes). Bayer AHD is not affected.

K1's recommendation for the Legacy path is one OpenMP thread for X-Trans. OMP_NUM_THREADS cannot be
changed once the runtime is initialised, so this sets the calling thread's OpenMP team size through the
OpenMP runtime that rawpy loaded (omp_set_num_threads is per calling thread) and restores it afterwards.
Bayer files and builds without an OpenMP runtime are untouched.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import glob
import logging
import os
import sys

_LOG = logging.getLogger(__name__)
_LIB = False


def _candidates():
    try:
        import rawpy
    except ImportError:
        return []
    base = os.path.dirname(rawpy.__file__)
    parent = os.path.dirname(base)
    found = []
    for folder in (base, os.path.join(parent, 'rawpy.libs'), os.path.join(base, '.dylibs'), parent):
        for pattern in ('*gomp*', '*libomp*', 'vcomp*.dll', 'libiomp*'):
            found += sorted(glob.glob(os.path.join(folder, pattern)))
    if sys.platform.startswith('linux'):
        try:
            with open('/proc/self/maps', encoding='utf-8') as maps:
                for line in maps:
                    path = line.split()[-1] if '/' in line else ''
                    if any(k in os.path.basename(path) for k in ('gomp', 'libomp', 'iomp')):
                        found.append(path)
        except OSError:
            pass
    if sys.platform == 'win32':
        found += ['vcomp140.dll', 'libgomp-1.dll']
    return list(dict.fromkeys(found))


def omp_runtime():
    """The OpenMP runtime rawpy uses, or None."""
    global _LIB
    if _LIB is False:
        _LIB = None
        for path in _candidates():
            try:
                lib = ctypes.CDLL(path)
                lib.omp_set_num_threads.argtypes = [ctypes.c_int]
                lib.omp_get_max_threads.restype = ctypes.c_int
                _LIB = lib
                break
            except (OSError, AttributeError):
                continue
    return _LIB


def is_xtrans(raw):
    try:
        pattern = raw.raw_pattern
        return pattern is not None and tuple(pattern.shape) == (6, 6)
    except Exception:       # noqa: BLE001 - non-CFA sources (linear DNG, Foveon)
        return False


@contextmanager
def deterministic(raw):
    """Run the enclosed LibRaw postprocess on one OpenMP thread when the sensor is X-Trans."""
    lib = omp_runtime() if is_xtrans(raw) else None
    if lib is None:
        yield False
        return
    previous = lib.omp_get_max_threads()
    lib.omp_set_num_threads(1)
    try:
        yield True
    finally:
        lib.omp_set_num_threads(max(1, previous))
