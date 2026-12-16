"""Native CPU acceleration for Lens Blur (product candidate from F7 research).

The renderer calls `correlate()` and the three per-node passes. When the
native library is missing, fails its start-up self test, or is switched off,
every call falls back to the original OpenCV / NumPy code, so the output never
depends on whether the library loads (native results stay within the F7 gate
of the original: max 2, observed 1 RGB16 code).

Selection: `TONERELAY_LENS_NATIVE=0` (or `set_enabled(False)`) uses the original
code; the default uses the native core when it loads and passes its self test.

Libraries (built by scripts/build_lens_native.py, shipped in tone_relay/native):
    lens_core.<ext>        baseline for the CPU architecture (x86-64 SSE2, arm64 NEON)
    lens_core_avx2.<ext>   x86-64 only; used when the CPU reports AVX2 and FMA

Threads: the caller's row range is split into bands that run on a small pool;
ctypes releases the GIL during each call. Cancellation is per render: inside
`with cancel_scope(event):` a set event stops queued bands and raises
`LensCancelled` at the next band boundary; no band is left writing into
caller memory when the exception propagates.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
from functools import lru_cache
import os
from pathlib import Path
import platform
import sys
import threading

import cv2
import numpy as np

ABI = 1
_DIR = Path(__file__).resolve().with_name('native')
_EXT = {'darwin': '.dylib', 'win32': '.dll'}.get(sys.platform, '.so')
_X86 = platform.machine().lower() in ('x86_64', 'amd64')
_FEATURES = {1: 'AVX2', 2: 'FMA', 4: 'NEON', 8: 'built-AVX2'}
_lock = threading.Lock()          # library loading
_pool_lock = threading.Lock()     # thread pool life cycle
_state = {'enabled': os.environ.get('TONERELAY_LENS_NATIVE', '1') != '0', 'lib': None, 'error': None,
          'variant': None, 'features': (), 'threads': 0, 'pool': None, 'tested': False}
_token: ContextVar = ContextVar('lens_native_cancel', default=None)
_testing = threading.local()


class LensCancelled(Exception):
    """A render was cancelled between native row bands."""


# ---------------------------------------------------------------- loading

def _candidates():
    names = (['lens_core_avx2' + _EXT] if _X86 else []) + ['lens_core' + _EXT]
    return [_DIR / n for n in names]


def _bind(path):
    if path.is_symlink() or not path.resolve().is_relative_to(_DIR):
        raise OSError(f'Refusing native library outside the package: {path.name}')
    lib = ctypes.CDLL(str(path))
    c_int, c_long, c_float, vp = ctypes.c_int, ctypes.c_long, ctypes.c_float, ctypes.c_void_p
    lib.lc_abi.restype = c_int
    lib.lc_features.restype = c_int
    if lib.lc_abi() != ABI:
        raise OSError(f'{path.name}: ABI {lib.lc_abi()} != {ABI}')
    lib.lc_direct64.argtypes = [vp, c_int, c_int, c_int, vp, c_int, c_int, vp, c_int, c_int]
    lib.lc_direct64.restype = None
    lib.lc_span.argtypes = [vp, c_int, c_int, c_int, c_int, c_int, vp, vp, c_int, vp, vp, c_int, vp, c_int, c_int]
    lib.lc_span.restype = c_int
    lib.lc_node_prepare.argtypes = [vp, c_long, vp, c_long, c_int, c_float, c_float, c_float, c_float, vp, c_int, c_int]
    lib.lc_node_prepare.restype = None
    lib.lc_node_resolve.argtypes = [vp, c_int, vp, c_long, vp, vp, c_int, c_int]
    lib.lc_node_resolve.restype = c_long
    lib.lc_node_blend.argtypes = [vp, c_long, vp, c_long, vp, vp, c_int, c_int, c_int]
    lib.lc_node_blend.restype = None
    return lib


def _load():
    errors = []
    for path in _candidates():
        if not path.is_file():
            continue
        try:
            lib = _bind(path)
        except OSError as error:
            errors.append(str(error))
            continue
        bits = lib.lc_features()
        if bits & 8 and not (bits & 1 and bits & 2):
            errors.append(f'{path.name}: CPU lacks AVX2/FMA')
            continue
        return lib, path.name, tuple(name for bit, name in _FEATURES.items() if bits & bit)
    raise OSError('; '.join(errors) or 'native Lens Blur core is not installed')


def _library():
    testing = getattr(_testing, 'lib', None)
    if testing is not None:
        return testing
    if not _state['enabled']:
        return None
    if _state['lib'] is not None or _state['error'] is not None:
        return _state['lib']
    with _lock:
        if _state['lib'] is None and _state['error'] is None:
            try:
                lib, variant, features = _load()
                _testing.lib = lib                    # only this thread sees an untested library
                try:
                    _self_test()
                finally:
                    _testing.lib = None
                _state.update(lib=lib, variant=variant, features=features, tested=True)
            except Exception as error:            # any failure: original code path
                _state.update(lib=None, error=f'{type(error).__name__}: {error}')
    return _state['lib']


def _reset(enabled=None):
    """Forget the loaded library (tests, or after installing a new build)."""
    with _lock:
        _state.update(lib=None, error=None, variant=None, features=(), tested=False)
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


def status():
    _library()
    return dict(enabled=_state['enabled'], active=_state['lib'] is not None, variant=_state['variant'],
                features=list(_state['features']), threads=_workers(), self_test=_state['tested'],
                error=_state['error'], machine=platform.machine(), system=platform.system())


@contextmanager
def cancel_scope(event):
    """Native work started in this context stops when `event` (threading.Event) is set."""
    reset = _token.set(event)
    try:
        yield
    finally:
        _token.reset(reset)


def _cancelled():
    event = _token.get()
    return event is not None and event.is_set()


def _workers():
    return _state['threads'] or min(8, os.cpu_count() or 1)


def _pool():
    if _state['pool'] is None:
        with _pool_lock:
            if _state['pool'] is None:
                _state['pool'] = ThreadPoolExecutor(_workers(), thread_name_prefix='lens-native')
    return _state['pool']


def _bands(height, job, rows_per_band=None):
    """Run job(y0, y1) over row bands; returns the list of results."""
    if _cancelled():
        raise LensCancelled()
    n = _workers()
    if n <= 1 or height < 32:
        return [job(0, height)]
    step = rows_per_band or max(8, -(-height // (n * 2)))
    futures = [_pool().submit(job, y, min(height, y + step)) for y in range(0, height, step)]
    results = []
    try:
        for f in futures:
            results.append(f.result())
            if _cancelled():
                raise LensCancelled()
    except BaseException:
        for f in futures:
            f.cancel()
        for f in futures:          # never return while a band may still write into caller memory
            if not f.cancelled():
                try:
                    f.result()
                except BaseException:
                    pass
        raise
    return results


# ---------------------------------------------------------------- correlation

def _pad(data, kh, kw):
    return cv2.copyMakeBorder(data, kh // 2, kh - 1 - kh // 2, kw // 2, kw - 1 - kw // 2,
                              cv2.BORDER_REPLICATE).reshape(data.shape[0] + kh - 1, data.shape[1] + kw - 1, -1)


@lru_cache(maxsize=512)
def _plan(key, kh, kw):
    """'span' with its run table, or 'direct64', by the F7 calibrated cost model."""
    kernel = np.frombuffer(key, np.float32).reshape(kh, kw)
    runs, values, taps, weights = [], [], [], []
    for j, row in enumerate(kernel):
        i, n = 0, row.size
        while i < n:
            if row[i] == 0:
                i += 1
                continue
            e = i + 1
            while e < n and row[e] == row[i]:
                e += 1
            if e - i >= 3:
                runs.append((j, i, e))
                values.append(float(row[i]))
            else:
                taps.extend((j, q) for q in range(i, e))
                weights.extend(row[i:e])
            i = e
    span = 1.3 * len(runs) + .65 * len(taps) < .255 * np.count_nonzero(kernel)
    tables = (np.ascontiguousarray(np.asarray(runs, np.int32).reshape(-1, 3)), np.asarray(values, np.float64),
              np.ascontiguousarray(np.asarray(taps, np.int32).reshape(-1, 2)), np.asarray(weights, np.float32))
    return span, tables


def correlate(data, kernel):
    """cv2.filter2D(data, -1, kernel, borderType=BORDER_REPLICATE)."""
    lib = _library()
    kernel = np.ascontiguousarray(kernel, np.float32)
    if lib is None or kernel.size < 121 or data.dtype != np.float32:
        # OpenCV filters kernels under 11 x 11 directly: fast, and it is the reference.
        return cv2.filter2D(data, -1, kernel, borderType=cv2.BORDER_REPLICATE)
    flat = data.ndim == 2
    src3 = data[..., None] if flat else data
    h, w, c = src3.shape
    kh, kw = kernel.shape
    src = np.ascontiguousarray(_pad(np.ascontiguousarray(src3), kh, kw))
    out = np.empty((h, w, c), np.float32)
    span, (runs, values, taps, weights) = _plan(kernel.tobytes(), kh, kw)
    sp, op, kp = src.ctypes.data, out.ctypes.data, kernel.ctypes.data
    if span:
        def job(y0, y1):
            if lib.lc_span(sp, h, w, c, kh, kw, runs.ctypes.data, values.ctypes.data, len(runs),
                           taps.ctypes.data, weights.ctypes.data, len(taps), op, y0, y1):
                raise MemoryError('Lens Blur native core could not allocate a row band')
    else:
        def job(y0, y1):
            lib.lc_direct64(sp, h, w, c, kp, kh, kw, op, y0, y1)
    _bands(h, job)
    return out[..., 0] if flat else out


# ---------------------------------------------------------------- per-node compositing

def _view(a, channels):
    if a.dtype not in (np.float32, np.uint8) or a.strides[-1] != a.itemsize or (
            channels > 1 and a.strides[1] != channels * a.itemsize):
        raise ValueError('Unsupported view layout for the native compositor')
    return a.ctypes.data, a.strides[0] // a.itemsize


def nodes_available(light, radii):
    return (light.dtype == np.float32 and radii.dtype == np.float32 and layout_ok(light, radii)
            and _library() is not None)


def node_prepare(light, radii, left, node, right):
    lib = _library()
    h, w = radii.shape
    data = np.empty((h, w, 5), np.float32)
    lp, ls = _view(light, 3)
    rp, rs = _view(radii, 1)
    rn, nl, dp = float(right - node), float(node - left), data.ctypes.data
    _bands(h, lambda y0, y1: lib.lc_node_prepare(lp, ls, rp, rs, w, left, right, rn, nl, dp, y0, y1))
    return data


def node_resolve(layer, valid):
    lib = _library()
    layer = np.ascontiguousarray(layer, np.float32)
    h, w = layer.shape[:2]
    color = np.empty((h, w, 3), np.float32)
    alpha = np.empty((h, w), np.float32)
    vp, vs = _view(valid.view(np.uint8), 1)
    lp, cp, ap = layer.ctypes.data, color.ctypes.data, alpha.ctypes.data
    missing = sum(_bands(h, lambda y0, y1: lib.lc_node_resolve(lp, w, vp, vs, cp, ap, y0, y1)))
    return color, alpha, missing


def node_blend(result, valid, color, alpha):
    lib = _library()
    h, w = alpha.shape
    qp, qs = _view(result, 3)
    vp, vs = _view(valid.view(np.uint8), 1)
    cp, ap = color.ctypes.data, alpha.ctypes.data
    _bands(h, lambda y0, y1: lib.lc_node_blend(qp, qs, vp, vs, cp, ap, w, y0, y1))


# ---------------------------------------------------------------- self test

def _self_test():
    """Refuse the native core unless it matches OpenCV / NumPy on this machine."""
    rng = np.random.default_rng(20261217)
    data = rng.random((67, 83, 5), np.float32) * np.float32(4)
    data[33, 40, :3] = 64.
    from .bokeh_renderer import aperture
    for k in (aperture('circle', 15.9), aperture('bubble', 9.), aperture('five', 12.), aperture('circle', 9., .6, -.4)):
        ref = cv2.filter2D(data, -1, k, borderType=cv2.BORDER_REPLICATE)
        err = float(np.abs(correlate(data, k) - ref).max())
        if not err <= 64e-5:
            raise RuntimeError(f'correlation self test failed ({err:.2e})')
    radii = (rng.random((40, 50)) * 8 - 2).astype(np.float32)
    light = rng.random((40, 50, 3), np.float32)
    left, node, right = 1., 2., 2.84
    total = np.clip((right - radii) / (right - node), 0., 1.)
    mass = np.minimum(total, np.maximum((radii - left) / (node - left), 0.))
    expected = np.dstack((light * mass[..., None], mass, total))
    if not np.array_equal(node_prepare(light, radii, left, node, right), expected):
        raise RuntimeError('node self test failed')


def layout_ok(light, radii):
    """The native passes need rows with contiguous pixels (any row stride)."""
    return (light.ndim == 3 and light.shape[2] == 3 and radii.ndim == 2 and light.strides[2] == light.itemsize
            and light.strides[1] == 3 * light.itemsize and radii.strides[1] == radii.itemsize)
