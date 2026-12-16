"""Replaceable aperture convolution backend for Lens Blur (F7 research).

Every backend computes exactly what the renderer has always used:

    cv2.filter2D(data, -1, kernel, borderType=cv2.BORDER_REPLICATE)

(correlation, centred anchor, replicated border) on float32 H x W x C data.
The default backend stays ``opencv``, so nothing changes unless a caller or the
``TONERELAY_LENS_CONV`` environment variable selects another one.  A native
backend that cannot be loaded falls back to OpenCV and records why.

Backends
    opencv  reference (cv2.filter2D)
    fft     overlap-save FFT tiles (NumPy pocketfft, float32)
    direct  native C, every tap, OpenMP rows, float32 accumulation
    direct64 native C, every tap, float64 accumulation
    span    native C, exact constant-run decomposition (float64 row prefix sums)
    exact   per kernel: OpenCV's own direct path below 11 x 11 (it is the reference),
            otherwise span or direct64, whichever the calibrated cost model says is
            cheaper (F7 kernel calibration: span ~ 1.3 runs + 0.65 taps,
            direct64 ~ 0.255 nonzero taps, same units)
    auto    OpenCV's own direct path below 11 x 11 taps, FFT above (no native code)
    webgpu  lens_conv.wgsl through wgpu (Metal / D3D12 / Vulkan); start-up self test
            against OpenCV; TONERELAY_LENS_GPU_ALLOW_CPU=1 admits software adapters
            for correctness tests only
"""
from functools import lru_cache
import ctypes
import math
import os
from pathlib import Path
import sys

import cv2
import numpy as np

BACKENDS = ('opencv', 'fft', 'direct', 'direct64', 'span', 'exact', 'auto', 'webgpu')
_state = {'name': os.environ.get('TONERELAY_LENS_CONV', 'opencv'), 'threads': 0, 'fallback': None}
_LIB_NAME = {'darwin': 'liblens_conv.dylib', 'win32': 'lens_conv.dll'}.get(sys.platform, 'liblens_conv.so')


def set_backend(name, threads=0):
    if name not in BACKENDS:
        raise ValueError(f'Unknown convolution backend: {name}')
    _state.update(name=name, threads=int(threads), fallback=None)


def active():
    return _state['name'] if _state['name'] in BACKENDS else 'opencv'


def status():
    return dict(backend=active(), threads=_state['threads'], fallback=_state['fallback'],
                native=str(library_path()) if library_path() else None)


# ---------------------------------------------------------------- native library

def library_path():
    explicit = os.environ.get('TONERELAY_LENS_NATIVE')
    if explicit:
        return Path(explicit)
    candidate = Path(__file__).with_name('native') / _LIB_NAME
    return candidate if candidate.exists() else None


def build(destination=None, flags=('-O3',), compiler=None):
    """Compile the C reference with OpenMP. Returns the library path."""
    import subprocess
    source = Path(__file__).with_name('native') / 'lens_conv.c'
    destination = Path(destination) if destination else source.with_name(_LIB_NAME)
    cc = compiler or os.environ.get('CC', 'cc')
    shared = ['-dynamiclib'] if sys.platform == 'darwin' else ['-shared', '-fPIC']
    openmp = ['-Xpreprocessor', '-fopenmp', '-lomp'] if sys.platform == 'darwin' else ['-fopenmp']
    subprocess.run([cc, *flags, *shared, *openmp, str(source), '-o', str(destination)], check=True)
    _library.cache_clear()
    return destination


@lru_cache(maxsize=1)
def _library():
    path = library_path()
    if path is None:
        raise OSError('Native lens convolution library is not built')
    lib = ctypes.CDLL(str(path))
    f32 = np.ctypeslib.ndpointer(np.float32, flags='C_CONTIGUOUS')
    f64 = np.ctypeslib.ndpointer(np.float64, flags='C_CONTIGUOUS')
    i32 = np.ctypeslib.ndpointer(np.int32, flags='C_CONTIGUOUS')
    c_int = ctypes.c_int
    lib.lc_version.restype = c_int
    lib.lc_direct.argtypes = [f32, c_int, c_int, c_int, f32, c_int, c_int, f32, c_int]
    lib.lc_direct.restype = None
    lib.lc_direct64.argtypes = lib.lc_direct.argtypes
    lib.lc_direct64.restype = None
    lib.lc_span.argtypes = [f32, c_int, c_int, c_int, c_int, c_int, i32, f64, c_int, i32, f32, c_int, f32, c_int]
    lib.lc_span.restype = c_int
    vp, c_long, c_float = ctypes.c_void_p, ctypes.c_long, ctypes.c_float
    lib.lc_node_prepare.argtypes = [vp, c_long, vp, c_long, c_int, c_int, c_float, c_float, c_float, c_float, c_float, vp]
    lib.lc_node_prepare.restype = None
    lib.lc_node_resolve.argtypes = [vp, c_int, c_int, vp, c_long, vp, vp]
    lib.lc_node_resolve.restype = c_long
    lib.lc_node_blend.argtypes = [vp, c_long, vp, c_long, vp, vp, c_int, c_int]
    lib.lc_node_blend.restype = None
    if lib.lc_version() != 5:
        raise OSError('Native lens convolution library version mismatch')
    return lib


# ---------------------------------------------------------------- helpers

def _as_hwc(data):
    data = np.ascontiguousarray(data, np.float32)
    return (data[..., None], True) if data.ndim == 2 else (data, False)


def _pad(data, kh, kw):
    return cv2.copyMakeBorder(data, kh // 2, kh - 1 - kh // 2, kw // 2, kw - 1 - kw // 2,
                              cv2.BORDER_REPLICATE).reshape(data.shape[0] + kh - 1, data.shape[1] + kw - 1, -1)


@lru_cache(maxsize=512)
def _decompose_cached(key, kh, kw):
    kernel = np.frombuffer(key, np.float32).reshape(kh, kw)
    return decompose(kernel)


def decompose(kernel, min_run=3):
    """Split each kernel row into bit-identical constant runs and residual taps.

    Exact: every nonzero tap is represented once, either inside a run of
    identical float32 values or as its own tap.
    """
    runs, values, taps, weights = [], [], [], []
    for j, row in enumerate(np.asarray(kernel, np.float32)):
        i, n = 0, row.size
        while i < n:
            if row[i] == 0:
                i += 1
                continue
            e = i + 1
            while e < n and row[e] == row[i]:
                e += 1
            if e - i >= min_run:
                runs.append((j, i, e))
                values.append(float(row[i]))
            else:
                for q in range(i, e):
                    taps.append((j, q))
                    weights.append(row[q])
            i = e
    return (np.asarray(runs, np.int32).reshape(-1, 3), np.asarray(values, np.float64),
            np.asarray(taps, np.int32).reshape(-1, 2), np.asarray(weights, np.float32))


def cost(kernel):
    """Inner-loop passes per output row: direct taps against span runs + taps."""
    runs, _, taps, _ = decompose(kernel)
    return dict(direct=int(np.count_nonzero(kernel)), span=int(len(runs) + len(taps)),
                runs=int(len(runs)), taps=int(len(taps)))


# ---------------------------------------------------------------- backends

def _opencv(data, kernel):
    return cv2.filter2D(data, -1, kernel, borderType=cv2.BORDER_REPLICATE)


@lru_cache(maxsize=256)
def _spectrum(key, kh, kw, fy, fx):
    kernel = np.frombuffer(key, np.float32).reshape(kh, kw)
    result = np.fft.rfft2(np.ascontiguousarray(kernel[::-1, ::-1]), (fy, fx))[..., None]
    result.setflags(write=False)
    return result


def _fft(data, kernel, block=192):
    data, flat = _as_hwc(data)
    h, w, c = data.shape
    kh, kw = kernel.shape
    src = _pad(data, kh, kw)
    # Correlation = convolution with the flipped kernel. Overlap-save tiles.
    by, bx = min(block, h), min(block, w)
    fy, fx = cv2.getOptimalDFTSize(by + kh - 1), cv2.getOptimalDFTSize(bx + kw - 1)
    spectrum = _spectrum(np.ascontiguousarray(kernel, np.float32).tobytes(), kh, kw, fy, fx)
    out = np.empty((h, w, c), np.float32)
    for y in range(0, h, by):
        for x in range(0, w, bx):
            oh, ow = min(by, h - y), min(bx, w - x)
            tile = src[y:y + oh + kh - 1, x:x + ow + kw - 1]
            full = np.fft.irfft2(np.fft.rfft2(tile, (fy, fx), axes=(0, 1)) * spectrum, (fy, fx), axes=(0, 1))
            out[y:y + oh, x:x + ow] = full[kh - 1:kh - 1 + oh, kw - 1:kw - 1 + ow]
    return out[..., 0] if flat else out


def _direct(data, kernel, wide=False):
    data, flat = _as_hwc(data)
    h, w, c = data.shape
    k = np.ascontiguousarray(kernel, np.float32)
    src = np.ascontiguousarray(_pad(data, *k.shape))
    out = np.empty((h, w, c), np.float32)
    lib = _library()
    (lib.lc_direct64 if wide else lib.lc_direct)(src, h, w, c, k, k.shape[0], k.shape[1], out, _state['threads'])
    return out[..., 0] if flat else out


def _span(data, kernel):
    data, flat = _as_hwc(data)
    h, w, c = data.shape
    k = np.ascontiguousarray(kernel, np.float32)
    runs, values, taps, weights = _decompose_cached(k.tobytes(), *k.shape)
    src = np.ascontiguousarray(_pad(data, *k.shape))
    out = np.empty((h, w, c), np.float32)
    code = _library().lc_span(src, h, w, c, k.shape[0], k.shape[1],
                              np.ascontiguousarray(runs.ravel()), values, len(runs),
                              np.ascontiguousarray(taps.ravel()), weights, len(taps), out, _state['threads'])
    if code:
        raise MemoryError('Native span convolution could not allocate its prefix buffer')
    return out[..., 0] if flat else out


@lru_cache(maxsize=512)
def _choice(key, kh, kw):
    runs, _, taps, _ = _decompose_cached(key, kh, kw)
    nonzero = np.count_nonzero(np.frombuffer(key, np.float32))
    return 'span' if 1.3 * len(runs) + .65 * len(taps) < .255 * nonzero else 'direct64'


def _exact(data, kernel):
    if kernel.size < 121:
        return _opencv(data, kernel)
    k = np.ascontiguousarray(kernel, np.float32)
    return _span(data, k) if _choice(k.tobytes(), *k.shape) == 'span' else _direct(data, k, True)


def _auto(data, kernel):
    # OpenCV filters kernels under 11 x 11 directly and fast; from there on it
    # switches to a per-channel float64 DFT that is 5-8x slower than _fft.
    return _opencv(data, kernel) if kernel.size < 121 else _fft(data, kernel)


_gpu = {}


def _webgpu(data, kernel):
    if 'device' not in _gpu:
        from .lens_conv_gpu import GpuCorrelator
        device = GpuCorrelator(allow_cpu=os.environ.get('TONERELAY_LENS_GPU_ALLOW_CPU') == '1')
        device.check()
        _gpu['device'] = device
    return _gpu['device'].correlate(data, kernel)


_IMPL = {'opencv': _opencv, 'fft': _fft, 'direct': _direct, 'direct64': lambda d, k: _direct(d, k, True),
         'span': _span, 'exact': _exact, 'auto': _auto, 'webgpu': _webgpu}


def correlate(data, kernel, backend=None):
    """filter2D(..., BORDER_REPLICATE) through the selected backend."""
    name = backend or active()
    if name in ('direct', 'direct64', 'span', 'exact'):
        try:
            _library()
        except OSError as error:
            _state['fallback'] = str(error)
            name = 'opencv'
    if name == 'webgpu':
        if 'failed' not in _gpu:
            try:
                return _webgpu(data, kernel)
            except Exception as error:      # no adapter, failed self test, binding limit
                _gpu['failed'] = f'webgpu: {error}'
                _state['fallback'] = _gpu['failed']
        return _opencv(data, kernel)
    return _IMPL[name](data, kernel)


# ---------------------------------------------------------------- native per-node compositing

def native_nodes():
    """True when the fused native per-node passes should replace the NumPy ones."""
    if active() not in ('direct', 'direct64', 'span', 'exact', 'webgpu'):
        return False
    try:
        _library()
        return True
    except OSError as error:
        _state['fallback'] = str(error)
        return False


def _view(a, dtype, channels):
    """Address and row stride (elements) of a 2-D ROI view with contiguous rows."""
    if a.dtype != dtype or a.strides[-1] != a.itemsize or (channels > 1 and a.strides[1] != channels * a.itemsize):
        raise ValueError('Unsupported view layout for the native compositor')
    return a.ctypes.data, a.strides[0] // a.itemsize


def node_prepare(light, radii, left, node, right):
    h, w = radii.shape
    data = np.empty((h, w, 5), np.float32)
    lp, ls = _view(light, np.float32, 3)
    rp, rs = _view(radii, np.float32, 1)
    _library().lc_node_prepare(lp, ls, rp, rs, h, w, left, node, right,
                               float(right - node), float(node - left), data.ctypes.data)
    return data


def node_resolve(layer, valid):
    layer = np.ascontiguousarray(layer, np.float32)
    h, w = layer.shape[:2]
    color = np.empty((h, w, 3), np.float32)
    alpha = np.empty((h, w), np.float32)
    vp, vs = _view(valid.view(np.uint8), np.uint8, 1)
    missing = _library().lc_node_resolve(layer.ctypes.data, h, w, vp, vs, color.ctypes.data, alpha.ctypes.data)
    return color, alpha, missing


def node_blend(result, valid, color, alpha):
    h, w = alpha.shape
    qp, qs = _view(result, np.float32, 3)
    vp, vs = _view(valid.view(np.uint8), np.uint8, 1)
    _library().lc_node_blend(qp, qs, vp, vs, color.ctypes.data, alpha.ctypes.data, h, w)


def layout_ok(light, radii):
    """The native passes need rows with contiguous pixels (any row stride)."""
    return (light.ndim == 3 and light.shape[2] == 3 and radii.ndim == 2 and light.strides[2] == light.itemsize
            and light.strides[1] == 3 * light.itemsize and radii.strides[1] == radii.itemsize)
