"""ctypes binding for crays8.c with portable row-band threading.

Library lookup order:
  1. a prebuilt library shipped next to this file (`native/libcrays8-<platform>.<ext>`), used by the
     packaged test builds (built in CI with the same flags);
  2. a private build in TONERELAY_P8_CACHE (default ~/.cache/tonerelay-p8), compiled on first use
     with `cc` (gcc/clang) — no fast-math, no FMA contraction, no OpenMP.

Threads: the C kernels take a row range; bands run on a thread pool (ctypes releases the GIL), so
macOS / Windows get multi-core speed without OpenMP. Output does not depend on the thread count.
"""
from __future__ import annotations

import ctypes as C
import hashlib
import os
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).with_name('native')
SOURCE = HERE / 'crays8.c'
FLAGS = ['-O3', '-std=c99', '-fPIC', '-shared', '-ffp-contract=off', '-fno-fast-math', '-fno-math-errno',
         '-fvisibility=hidden']
_LIB = None
_POOL = None
_INFO = {}


def _ext():
    return {'darwin': '.dylib', 'win32': '.dll'}.get(sys.platform, '.so')


def prebuilt_name():
    return f'libcrays8-{sys.platform}-{platform.machine().lower()}{_ext()}'


def threads():
    n = os.environ.get('TONERELAY_P8_THREADS') or os.environ.get('OMP_NUM_THREADS')
    try:
        return max(1, int(n)) if n else max(1, min(16, os.cpu_count() or 1))
    except ValueError:
        return max(1, os.cpu_count() or 1)


def _cache_dir():
    root = Path(os.environ.get('TONERELAY_P8_CACHE', Path.home() / '.cache' / 'tonerelay-p8'))
    root.mkdir(parents=True, exist_ok=True)
    return root


def build(force=False, out=None):
    digest = hashlib.sha256(SOURCE.read_bytes() + ' '.join(FLAGS).encode()).hexdigest()[:16]
    lib = Path(out) if out else _cache_dir() / f'libcrays8-{digest}{_ext()}'
    if force or not lib.exists():
        tmp = lib.with_name(lib.name + f'.{os.getpid()}.tmp')
        subprocess.run([os.environ.get('CC', 'cc'), *FLAGS, str(SOURCE), '-o', str(tmp), '-lm'], check=True)
        tmp.replace(lib)
    return lib


def lib():
    global _LIB
    if _LIB is None:
        pre = HERE / prebuilt_name()
        path = pre if pre.exists() else build()
        L = C.CDLL(str(path))
        fp = np.ctypeslib.ndpointer(np.float32, flags='C_CONTIGUOUS')
        L.cr_version.restype = C.c_int
        L.cr_scatter_rows.argtypes = [fp, fp, C.c_int, C.c_int, C.c_int, C.c_float, C.c_float, C.c_int,
                                      C.c_float, C.c_int, C.c_float, C.c_uint32, C.c_float, C.c_void_p,
                                      C.c_void_p, C.c_int, C.c_int, C.c_int]
        L.cr_scatter_rows.restype = None
        L.cr_ray_coord_rows.argtypes = [fp, C.c_void_p, C.c_int, C.c_int, C.c_float, C.c_float, C.c_int,
                                        C.c_int, C.c_int]
        L.cr_ray_coord_rows.restype = None
        L.cr_composite_rows.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_void_p, fp, C.c_int, C.c_int,
                                        C.c_float, C.c_float, fp, C.c_float, C.c_int, C.c_float, C.c_int,
                                        C.c_void_p, C.c_int, C.c_int]
        L.cr_composite_rows.restype = None
        L.cr_composite8_rows.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_void_p, fp, C.c_int, C.c_int,
                                         C.c_void_p, C.c_int, C.c_int, C.c_float, C.c_float, C.c_int, C.c_float,
                                         C.c_int, C.c_void_p, C.c_int, C.c_int]
        L.cr_composite8_rows.restype = None
        L.cr_init.restype = None
        L.cr_init()
        _INFO.update(path=str(path), prebuilt=pre.exists(), version=int(L.cr_version()))
        _LIB = L
    return _LIB


def info():
    lib()
    return dict(_INFO, threads=threads())


def _bands(H, k):
    k = max(1, min(k, H))
    edges = [round(H * i / k) for i in range(k + 1)]
    return [(edges[i], edges[i + 1]) for i in range(k) if edges[i + 1] > edges[i]]


def _run(fn, H):
    global _POOL
    k = threads()
    if k == 1 or H < 64:
        fn(0, H)
        return
    if _POOL is None or _POOL._max_workers != k:
        _POOL = ThreadPoolExecutor(k)
    list(_POOL.map(lambda b: fn(*b), _bands(H, 4 * k)))


def scatter(src, lx, ly, parallel, ext, n, tau, seed, jitter=1., lvl=None, tau_scales=None):
    src = np.ascontiguousarray(src, np.float32)
    if src.ndim == 2:
        src = src[..., None]
    H, W, Cn = src.shape
    if Cn > 16:
        raise ValueError('at most 16 channels')
    dst = np.empty_like(src)
    L = lib()
    if lvl is not None:
        lvl = np.ascontiguousarray(lvl, np.uint8)
        assert lvl.shape == (H, W)
        ts = np.ascontiguousarray(tau_scales, np.float32)
        lp, tp, nlv = lvl.ctypes.data, ts.ctypes.data, len(ts)
    else:
        lp, tp, nlv = None, None, 1
    args = (float(lx), float(ly), int(bool(parallel)), float(ext), int(n), float(tau),
            int(seed) & 0xFFFFFFFF, float(jitter), lp, tp, nlv)
    _run(lambda y0, y1: L.cr_scatter_rows(src, dst, W, H, Cn, *args, y0, y1), H)
    return dst


def ray_coord(H, W, lx, ly, parallel, want_v=False):
    u = np.empty((H, W), np.float32)
    v = np.empty((H, W), np.float32) if want_v else None
    L = lib()
    vp = v.ctypes.data if v is not None else None
    _run(lambda y0, y1: L.cr_ray_coord_rows(u, vp, W, H, float(lx), float(ly), int(bool(parallel)), y0, y1), H)
    return (u, v) if want_v else u


_DTYPES = {0: np.float32, 1: np.uint16, 2: np.uint8, 3: np.float32}


def composite(img, lut, AB, gain, mp, screen, strength, out_type, rows=None):
    """Fused composite (see crays8.c). img: HxWx3 uint8/uint16 (sRGB, decoded with `lut`) or float32
    linear. AB: work-res (fh, fw, 6) coefficients. out_type: 0 linear f32, 1 u16 sRGB, 2 u8 sRGB,
    3 added light f32. rows=(y0, y1) renders a band only (returns that band)."""
    img = np.ascontiguousarray(img)
    H, W = img.shape[:2]
    it = {np.dtype(np.uint8): 0, np.dtype(np.uint16): 1}.get(img.dtype, 2)
    if it == 2:
        img = np.ascontiguousarray(img, np.float32)
    lut = np.ascontiguousarray(lut if lut is not None else np.zeros(1), np.float32)
    AB = np.ascontiguousarray(AB, np.float32)
    fh, fw = AB.shape[:2]
    g = np.ascontiguousarray(gain, np.float32)
    y0, y1 = rows or (0, H)
    out = np.empty((H, W, 3), _DTYPES[out_type])
    L = lib()
    sx, sy = fw / W, fh / H
    _run(lambda a, b: L.cr_composite_rows(img.ctypes.data, it, W, H, lut.ctypes.data, AB, fw, fh, sx, sy, g,
                                          float(mp), int(bool(screen)), float(strength), int(out_type),
                                          out.ctypes.data, y0 + a, y0 + b), y1 - y0)
    return out if rows is None else out[y0:y1]


def composite8(img, lut, K, matte, opacity, mp, screen, strength, out_type):
    """P8 fused composite (crays8.c cr_composite8_rows). K: (fh, fw, 14); matte: optional (mh, mw) float32."""
    img = np.ascontiguousarray(img)
    H, W = img.shape[:2]
    it = {np.dtype(np.uint8): 0, np.dtype(np.uint16): 1}.get(img.dtype, 2)
    if it == 2:
        img = np.ascontiguousarray(img, np.float32)
    lut = np.ascontiguousarray(lut if lut is not None else np.zeros(1), np.float32)
    K = np.ascontiguousarray(K, np.float32)
    assert K.ndim == 3 and K.shape[2] == 14
    fh, fw = K.shape[:2]
    if matte is not None:
        matte = np.ascontiguousarray(matte, np.float32)
        mh, mw = matte.shape
        mp_ = matte.ctypes.data
    else:
        mh = mw = 0
        mp_ = None
    out = np.empty((H, W, 3), _DTYPES[out_type])
    L = lib()
    _run(lambda a, b: L.cr_composite8_rows(img.ctypes.data, it, W, H, lut.ctypes.data, K, fw, fh, mp_, mw, mh,
                                           float(opacity), float(mp), int(bool(screen)), float(strength),
                                           int(out_type), out.ctypes.data, a, b), H)
    return out
