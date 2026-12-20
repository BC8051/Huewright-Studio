"""Native CPU 3D LUT for the interactive preview (2.4.1).

`lut()` is `color.apply_cube()` (tetrahedral) on an RGB16 image, bit for bit, optionally followed by
`color.to_u16()`, at roughly ten times NumPy's speed on one core and split over row bands on a small thread
pool (ctypes releases the GIL). The start-up self test compares all output modes with the NumPy code; when the
library is missing, fails that test or is switched off (`TONERELAY_COLOR_NATIVE=0`), `lut()` returns None and
callers keep the original NumPy path, so output never depends on whether the library loads.

Library: tone_relay/native/color_core.<ext>, built by scripts/build_color_native.py.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ctypes
from functools import lru_cache
import os
from pathlib import Path
import platform
import sys
import threading

import numpy as np

ABI = 1
MODES = {'float': 0, 'u16': 1, 'rgbx': 2}
_DIR = Path(__file__).resolve().with_name('native')
_EXT = {'darwin': '.dylib', 'win32': '.dll'}.get(sys.platform, '.so')
_lock = threading.Lock()
_pool_lock = threading.Lock()
_state = {'enabled': os.environ.get('TONERELAY_COLOR_NATIVE', '1') != '0', 'lib': None, 'error': None,
          'threads': 0, 'pool': None, 'tested': False}


def library_path():
    return _DIR / ('color_core' + _EXT)


def _bind(path):
    if path.is_symlink() or not path.resolve().is_relative_to(_DIR):
        raise OSError(f'Refusing native library outside the package: {path.name}')
    lib = ctypes.CDLL(str(path))
    c_int, vp, size = ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t
    lib.cc_abi.restype = c_int
    if lib.cc_abi() != ABI:
        raise OSError(f'{path.name}: ABI {lib.cc_abi()} != {ABI}')
    lib.cc_lut_rows.argtypes = [vp, size, c_int, c_int, c_int, vp, c_int, vp, vp, vp, size, c_int]
    lib.cc_lut_rows.restype = None
    lib.cc_pack_rows.argtypes = [vp, size, c_int, c_int, c_int, vp, size]
    lib.cc_pack_rows.restype = None
    lib.cc_matrix_rows.argtypes = [vp, size, c_int, c_int, c_int, vp, vp, vp, vp, size]
    lib.cc_matrix_rows.restype = None
    return lib


def _library():
    if not _state['enabled']:
        return None
    if _state['lib'] is not None or _state['error'] is not None:
        return _state['lib']
    with _lock:
        if _state['lib'] is None and _state['error'] is None:
            try:
                path = library_path()
                if not path.is_file():
                    raise OSError('native colour core is not installed')
                lib = _bind(path)
                _self_test(lib)
                _state.update(lib=lib, tested=True)
            except Exception as error:              # noqa: BLE001 - any failure: NumPy path
                _state.update(lib=None, error=f'{type(error).__name__}: {error}')
    return _state['lib']


def _reset(enabled=None):
    """Forget the loaded library (tests, or after installing a new build)."""
    with _lock:
        _state.update(lib=None, error=None, tested=False)
        if enabled is not None:
            _state['enabled'] = bool(enabled)


def available():
    return _library() is not None


def set_enabled(enabled):
    _state['enabled'] = bool(enabled)


def set_threads(threads):
    """0 = one per logical CPU, capped at 8."""
    with _pool_lock:
        _state['threads'] = int(threads)
        if _state['pool'] is not None:
            _state['pool'].shutdown(wait=True)
            _state['pool'] = None


def workers():
    return _state['threads'] or min(8, os.cpu_count() or 1)


def status():
    _library()
    return dict(enabled=_state['enabled'], active=_state['lib'] is not None, threads=workers(),
                self_test=_state['tested'], error=_state['error'], machine=platform.machine(),
                system=platform.system())


def _pool():
    if _state['pool'] is None:
        with _pool_lock:
            if _state['pool'] is None:
                _state['pool'] = ThreadPoolExecutor(workers(), thread_name_prefix='color-native')
    return _state['pool']


def run_bands(height, job, *, minimum=24):
    """Run job(y0, y1) over row bands on the pool (also used by the cube builder's callers)."""
    count = workers()
    if count <= 1 or height < minimum * 2:
        job(0, height)
        return
    step = max(minimum, -(-height // count))
    futures = [_pool().submit(job, y, min(height, y + step)) for y in range(0, height, step)]
    for future in futures:
        future.result()


def _as_float(image):
    if image.dtype.kind == 'u':
        return image.astype(np.float32) / np.iinfo(image.dtype).max
    return np.asarray(image, dtype=np.float32)


def _to_u16(image):
    return np.rint(np.clip(image, 0, 1) * 65535).astype(np.uint16)


def reference_lookup(image, cube):
    """The NumPy tetrahedral lookup (color.apply_cube without the native core): what every native mode must
    equal. Kept in this module so the self test needs NumPy only (the packaging host has no Pillow)."""
    shape = image.shape
    n = len(cube)
    table = cube.reshape(-1, 3)
    values = _as_float(image).reshape(-1, 3).clip(0, 1) * (n - 1)
    idx = np.minimum(values.astype(np.int32), n - 2)
    fractions = values - idx.astype(np.float32)
    r, g, b = fractions.T
    origin = (idx[:, 0] * n + idx[:, 1]) * n + idx[:, 2]
    nr = n * n
    largest = np.where((r >= g) & (r >= b), nr, np.where(g >= b, n, 1))
    smallest = np.where((b <= g) & (b <= r), 1, np.where(g <= r, n, nr))
    # Tie-breaking uses opposite channel order for the minimum and maximum.
    mid = nr + n + 1 - largest - smallest
    hi = np.maximum(np.maximum(r, g), b)
    low = np.minimum(np.minimum(r, g), b)
    middle = r + g + b - hi - low
    mapped = table[origin] * (1 - hi[:, None])
    mapped += table[origin + largest] * (hi - middle)[:, None]
    mapped += table[origin + largest + mid] * (middle - low)[:, None]
    mapped += table[origin + nr + n + 1] * low[:, None]
    return mapped.reshape(shape)


@lru_cache(maxsize=8)
def _tables(n):
    """Lattice cell and fraction for every 16-bit code, computed exactly as color.apply_cube does."""
    values = (np.arange(65536, dtype=np.uint32).astype(np.uint16).astype(np.float32) / 65535).clip(0, 1) * (n - 1)
    cell = np.minimum(values.astype(np.int32), n - 2)
    frac = values - cell.astype(np.float32)
    return np.ascontiguousarray(cell, np.int32), np.ascontiguousarray(frac, np.float32)


def _rows(array):
    return ctypes.c_void_p(array.ctypes.data), ctypes.c_ssize_t(array.strides[0])


def _usable(image, cube):
    return (isinstance(image, np.ndarray) and image.dtype == np.uint16 and image.ndim == 3 and image.shape[2] == 3
            and min(image.shape[:2]) >= 1 and isinstance(cube, np.ndarray) and cube.dtype == np.float32
            and cube.ndim == 4 and cube.shape[3] == 3 and cube.shape[0] == cube.shape[1] == cube.shape[2]
            and 2 <= cube.shape[0] <= 256)


def _run(lib, image, cube, out, mode, threaded=True):
    if image.strides[1] != 6 or image.strides[2] != 2 or image.strides[0] <= 0 or not image.flags.aligned:
        image = np.ascontiguousarray(image)
    cube = np.ascontiguousarray(cube)
    n = cube.shape[0]
    cell, frac = _tables(n)
    h, w = image.shape[:2]
    src, src_stride = _rows(image)
    dst, dst_stride = _rows(out)
    args = (cube.ctypes.data_as(ctypes.c_void_p), n, cell.ctypes.data_as(ctypes.c_void_p),
            frac.ctypes.data_as(ctypes.c_void_p), dst, dst_stride, MODES[mode])

    def band(y0, y1):
        lib.cc_lut_rows(src, src_stride, w, y0, y1, *args)
    if threaded:
        run_bands(h, band)
    else:
        band(0, h)
    return out


def lut(image, cube, mode='u16', out=None):
    """apply_cube(image, cube) on RGB16 `image`: float32 RGB ('float'), to_u16 of it ('u16') or RGBX16 with
    opaque alpha ('rgbx'). `out` may be a preallocated C-contiguous array of the right shape and dtype (rows may
    be padded, e.g. a QImage buffer). Returns None when the native core is unavailable or the inputs do not fit
    the fast path (the caller then uses NumPy)."""
    lib = _library()
    if lib is None or not _usable(image, cube):
        return None
    h, w = image.shape[:2]
    if out is None:
        out = np.empty((h, w, 4 if mode == 'rgbx' else 3), np.float32 if mode == 'float' else np.uint16)
    return _run(lib, image, cube, out, mode)


def pack_rgbx(image, out):
    """RGB16 -> RGBX16 rows of `out` (alpha 65535). Returns None when unavailable."""
    lib = _library()
    if lib is None or image.dtype != np.uint16 or image.ndim != 3 or image.shape[2] != 3:
        return None
    if image.strides[1] != 6 or image.strides[2] != 2 or image.strides[0] <= 0:
        image = np.ascontiguousarray(image)
    h, w = image.shape[:2]
    src, src_stride = _rows(image)
    dst, dst_stride = _rows(out)
    run_bands(h, lambda y0, y1: lib.cc_pack_rows(src, src_stride, w, y0, y1, dst, dst_stride))
    return out


@lru_cache(maxsize=1)
def _transfer_tables():
    from .color import linear_to_srgb, srgb_to_linear, to_u16
    codes = np.arange(65536, dtype=np.float32) / 65535
    return (np.ascontiguousarray(srgb_to_linear(codes), np.float32),
            np.ascontiguousarray(to_u16(linear_to_srgb(codes)), np.uint16))


def linear_matrix(image, matrix):
    """sRGB RGB16 `image` with a 3x3 `matrix` applied in linear light, clipped, as RGB16: the provisional RAW
    white-balance preview at full size. Decoding is exact per code; encoding goes through a 16-bit linear
    table (at most about 13 codes coarse in the deepest shadows). Works without the native core (NumPy)."""
    to_linear, to_code = _transfer_tables()
    matrix = np.ascontiguousarray(matrix, np.float32).reshape(3, 3)
    lib = _library()
    if lib is not None and image.dtype == np.uint16 and image.ndim == 3 and image.shape[2] == 3:
        if image.strides[1] != 6 or image.strides[2] != 2 or image.strides[0] <= 0:
            image = np.ascontiguousarray(image)
        out = np.empty(image.shape, np.uint16)
        h, w = image.shape[:2]
        src, src_stride = _rows(image)
        dst, dst_stride = _rows(out)
        tables = (to_linear.ctypes.data_as(ctypes.c_void_p), matrix.ctypes.data_as(ctypes.c_void_p),
                  to_code.ctypes.data_as(ctypes.c_void_p))
        run_bands(h, lambda y0, y1: lib.cc_matrix_rows(src, src_stride, w, y0, y1, *tables, dst, dst_stride))
        return out
    linear = to_linear[image] @ matrix.T
    return to_code[(np.clip(linear, 0, 1) * 65535 + .5).astype(np.int32)]


def _self_test(lib):
    apply_cube, to_u16 = reference_lookup, _to_u16
    rng = np.random.default_rng(20241)
    image = rng.integers(0, 65536, (37, 53, 3), dtype=np.uint16)
    image[0, :4] = ((0, 0, 0), (65535, 65535, 65535), (65535, 0, 30000), (1, 65534, 65535))
    image[1, :3] = ((500, 500, 500), (40000, 40000, 100), (100, 40000, 40000))      # ties between channels
    for n in (2, 17, 33, 64):
        cube = (rng.random((n, n, n, 3), dtype=np.float32) * 1.4 - .2).astype(np.float32)
        expected = apply_cube(image, cube)
        got = _run(lib, image, cube, np.empty(image.shape, np.float32), 'float', threaded=False)
        if not np.array_equal(got, expected):
            raise OSError(f'self test: float output differs from NumPy (n={n})')
        codes = to_u16(expected)
        got = _run(lib, image, cube, np.empty(image.shape, np.uint16), 'u16', threaded=False)
        if not np.array_equal(got, codes):
            raise OSError(f'self test: RGB16 output differs from NumPy (n={n})')
        got = _run(lib, image, cube, np.empty((*image.shape[:2], 4), np.uint16), 'rgbx', threaded=False)
        if not (np.array_equal(got[..., :3], codes) and (got[..., 3] == 65535).all()):
            raise OSError(f'self test: RGBX16 output differs from NumPy (n={n})')
    # Any pair of tables exercises the kernel; these need no other module (the editor's come from color.py).
    ramp = np.arange(65536, dtype=np.float64) / 65535
    to_linear = (ramp ** 2.2).astype(np.float32)
    to_code = np.rint(ramp ** (1 / 2.2) * 65535).astype(np.uint16)
    matrix = np.array(((1.2, -.1, 0.), (.05, .9, .02), (-.03, .1, 1.4)), np.float32)
    out = np.empty(image.shape, np.uint16)
    lib.cc_matrix_rows(image.ctypes.data_as(ctypes.c_void_p), image.strides[0], image.shape[1], 0, image.shape[0],
                       to_linear.ctypes.data_as(ctypes.c_void_p), matrix.ctypes.data_as(ctypes.c_void_p),
                       to_code.ctypes.data_as(ctypes.c_void_p), out.ctypes.data_as(ctypes.c_void_p), out.strides[0])
    expected = to_code[(np.clip(to_linear[image] @ matrix.T, 0, 1) * 65535 + .5).astype(np.int32)]
    if np.abs(out.astype(np.int32) - expected).max() > 16:      # same tables; only the sum order may differ
        raise OSError('self test: linear matrix output differs from NumPy')
