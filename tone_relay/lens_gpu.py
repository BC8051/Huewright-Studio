"""Optional GPU aperture correlation for Lens Blur (2.4.1 candidate, off by default).

`correlate(data, kernel)` returns the cv2.filter2D(BORDER_REPLICATE) correlation computed on the GPU
through wgpu (Metal on macOS, D3D12/Vulkan on Windows), or None when the GPU is off, unavailable,
not worth it for this call, or failed; the caller then uses the CPU path (`lens_native.correlate`),
which stays the reference. Nothing here changes which pixels a render produces beyond the
pre-registered G1 gate (docs/studio/LENS-GPU-241.md).

Selection:
    TONERELAY_LENS_GPU=1 / 0     force on / off (overrides the app setting)
    set_enabled(True)            app setting 「鏡頭模糊 GPU 加速（實驗）」, default off
    TONERELAY_LENS_GPU_ALLOW_CPU=1   accept software adapters (llvmpipe, WARP): correctness tests only
    TONERELAY_LENS_GPU_BUDGET_MB     upper bound for one input/output buffer (default 256)

Safety: a start-up self test against OpenCV must pass (max relative error 1e-5). Large inputs are
split into row bands with a kh-1 row halo, which gives the same values as one dispatch. An
allocation failure halves the band budget and retries down to 16 MB; any other failure (validation,
device loss, non-finite output) disables the GPU for the rest of the session with the reason kept
in `status()`. Calls are serialized by a lock; cancellation is checked before every dispatch.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import time

import cv2
import numpy as np

MIN_TAPS = 121            # same cut as the native core: smaller kernels stay on OpenCV
MIN_VALUES = 1 << 16      # below ~64k values per call the transfer costs more than the work
MAX_STAGED = 33           # correlate_tiled stages kernels up to 33 x 33
_MB = 1 << 20
_lock = threading.RLock()
_state = {'setting': False, 'device': None, 'error': None, 'adapter': None, 'tested': False,
          'self_test_error': None, 'budget': None, 'allocated': 0, 'peak_allocated': 0,
          'calls': 0, 'bands': 0, 'skipped_small': 0, 'fallbacks': 0, 'last_fallback': None,
          'gpu_seconds': 0., 'phase_seconds': {'pad': 0., 'upload': 0., 'run_readback': 0., 'check': 0.}}


class _OutOfMemory(Exception):
    pass


def _env_choice():
    value = os.environ.get('TONERELAY_LENS_GPU', '').strip().lower()
    return {'1': True, 'on': True, 'true': True, '0': False, 'off': False, 'false': False}.get(value)


def enabled():
    forced = _env_choice()
    return _state['setting'] if forced is None else forced


def set_enabled(value):
    _state['setting'] = bool(value)


def _adapters(wgpu):
    allow_cpu = os.environ.get('TONERELAY_LENS_GPU_ALLOW_CPU') == '1'
    allowed = {'darwin': ('Metal',), 'win32': ('D3D12', 'Vulkan')}.get(sys.platform, ('Vulkan', 'OpenGL'))
    found = [a for a in wgpu.gpu.enumerate_adapters_sync() if a.info['backend_type'] in allowed
             and (allow_cpu or a.info['adapter_type'] not in ('CPU', 'Unknown'))]
    return sorted(found, key=lambda a: (a.info['adapter_type'] != 'DiscreteGPU',
                                        allowed.index(a.info['backend_type'])))


class Correlator:
    def __init__(self, adapter, wgpu):
        self.wgpu = wgpu
        self.info = {k: adapter.info.get(k) for k in ('backend_type', 'adapter_type', 'device', 'vendor',
                                                     'description', 'architecture')}
        limits = adapter.limits
        self.binding_limit = int(limits['max-storage-buffer-binding-size'])
        self.device = adapter.request_device_sync(required_limits={
            'max-storage-buffer-binding-size': self.binding_limit,
            'max-buffer-size': int(limits['max-buffer-size'])})
        code = Path(__file__).with_name('native').joinpath('lens_conv.wgsl').read_text(encoding='utf-8')
        module = self.device.create_shader_module(code=code)
        self.pipelines = {name: self.device.create_compute_pipeline(
            layout='auto', compute={'module': module, 'entry_point': name})
            for name in ('correlate', 'correlate_tiled')}
        usage = wgpu.BufferUsage
        self.params = self.device.create_buffer(size=32, usage=usage.UNIFORM | usage.COPY_DST)
        self.buffers = {}        # name -> (buffer, size)
        budget_mb = float(os.environ.get('TONERELAY_LENS_GPU_BUDGET_MB', 256))
        self.budget = int(min(self.binding_limit, max(16, budget_mb) * _MB)) // 16 * 16

    # ------------------------------------------------------------ buffers
    def _buffer(self, name, size, usage):
        size = max(16, -(-size // 16) * 16)
        held = self.buffers.get(name)
        if held is not None and held[1] >= size:
            return held[0]
        if held is not None:
            held[0].destroy()
            _state['allocated'] -= held[1]
            del self.buffers[name]
        try:
            buffer = self.device.create_buffer(size=size, usage=usage)
        except Exception as error:          # wgpu reports allocation failure as an exception
            raise _OutOfMemory(str(error)) from error
        self.buffers[name] = buffer, size
        _state['allocated'] += size
        _state['peak_allocated'] = max(_state['peak_allocated'], _state['allocated'])
        return buffer

    def release(self):
        for buffer, size in self.buffers.values():
            buffer.destroy()
            _state['allocated'] -= size
        self.buffers.clear()

    # ------------------------------------------------------------ work
    def correlate(self, data, kernel, cancelled=lambda: False):
        flat = data.ndim == 2
        src3 = data[..., None] if flat else data
        h, w, c = src3.shape
        if c > 8:
            raise ValueError('At most eight channels')
        k = np.ascontiguousarray(kernel, np.float32)
        kh, kw = k.shape
        rows, cols = np.nonzero(k)
        taps = np.zeros((max(1, rows.size), 4), np.float32)
        taps[:rows.size, 0], taps[:rows.size, 1], taps[:rows.size, 2] = rows, cols, k[rows, cols]
        phase = _state['phase_seconds']
        t0 = time.perf_counter()
        padded = cv2.copyMakeBorder(np.ascontiguousarray(src3, np.float32), kh // 2, kh - 1 - kh // 2,
                                    kw // 2, kw - 1 - kw // 2, cv2.BORDER_REPLICATE)
        padded = np.ascontiguousarray(padded.reshape(h + kh - 1, w + kw - 1, c))
        pw = w + kw - 1
        row_in, row_out = pw * c * 4, w * c * 4
        band = max(1, min(h, (self.budget // row_in) - (kh - 1), self.budget // row_out))
        if (band + kh - 1) * row_in > self.budget:
            raise _OutOfMemory('one padded row band does not fit the buffer budget')
        out = np.empty((h, w, c), np.float32)
        phase['pad'] += time.perf_counter() - t0
        usage = self.wgpu.BufferUsage
        tiled = kh <= MAX_STAGED and kw <= MAX_STAGED
        pipeline = self.pipelines['correlate_tiled' if tiled else 'correlate']
        group_side = 16 if tiled else 8
        tap_buffer = self._buffer('taps', taps.nbytes, usage.STORAGE | usage.COPY_DST)
        src_buffer = self._buffer('src', (min(h, band) + kh - 1) * row_in, usage.STORAGE | usage.COPY_DST)
        dst_buffer = self._buffer('dst', min(h, band) * row_out, usage.STORAGE | usage.COPY_SRC)
        queue = self.device.queue
        queue.write_buffer(tap_buffer, 0, taps)
        bind = self.device.create_bind_group(
            layout=pipeline.get_bind_group_layout(0),
            entries=[
                {'binding': 0, 'resource': {'buffer': self.params, 'offset': 0, 'size': 32}},
                {'binding': 1, 'resource': {'buffer': src_buffer, 'offset': 0, 'size': src_buffer.size}},
                {'binding': 2, 'resource': {'buffer': tap_buffer, 'offset': 0, 'size': tap_buffer.size}},
                {'binding': 3, 'resource': {'buffer': dst_buffer, 'offset': 0, 'size': dst_buffer.size}}])
        for y0 in range(0, h, band):
            if cancelled():
                from .lens_native import LensCancelled
                raise LensCancelled()
            y1 = min(h, y0 + band)
            n = y1 - y0
            t0 = time.perf_counter()
            queue.write_buffer(src_buffer, 0, padded[y0:y1 + kh - 1])
            queue.write_buffer(self.params, 0, np.array([n, w, c, pw, rows.size, kh, kw, 0], np.uint32))
            phase['upload'] += time.perf_counter() - t0
            t0 = time.perf_counter()
            encoder = self.device.create_command_encoder()
            compute = encoder.begin_compute_pass()
            compute.set_pipeline(pipeline)
            compute.set_bind_group(0, bind)
            compute.dispatch_workgroups(-(-w // group_side), -(-n // group_side))
            compute.end()
            queue.submit([encoder.finish()])
            out[y0:y1] = np.frombuffer(queue.read_buffer(dst_buffer, 0, n * row_out), np.float32).reshape(n, w, c)
            phase['run_readback'] += time.perf_counter() - t0
            _state['bands'] += 1
        t0 = time.perf_counter()
        finite = np.isfinite(float(out.sum(dtype=np.float64)))
        phase['check'] += time.perf_counter() - t0
        if not finite:
            raise RuntimeError('GPU lens correlation returned non-finite values')
        return out[..., 0] if flat else out


def self_test(correlator):
    """F7 GATES part 1 against cv2.filter2D. Returns the max relative error or raises."""
    from .bokeh_renderer import aperture
    rng = np.random.default_rng(5)
    data = rng.random((61, 73, 5), np.float32) * 4
    data[30, 30, :3] = 64.
    worst = 0.
    for k in (aperture('circle', 6.), aperture('circle', 15.9), aperture('five', 9.),
              aperture('circle', 9., .6, -.4), aperture('circle', 17.5)):      # last one: untiled entry
        ref = cv2.filter2D(data, -1, k, borderType=cv2.BORDER_REPLICATE)
        worst = max(worst, float(np.abs(correlator.correlate(data, k) - ref).max()) / 64.)
    if worst > 1e-5:
        raise RuntimeError(f'GPU lens correlation failed its start-up check ({worst:.2e})')
    return worst


def _device():
    """The tested correlator, or None. Caller holds _lock."""
    if _state['device'] is not None or _state['error'] is not None:
        return _state['device']
    try:
        import wgpu
        found = _adapters(wgpu)
        if not found:
            raise RuntimeError('沒有可用的 GPU 介面卡')
        errors = []
        for adapter in found:
            try:
                correlator = Correlator(adapter, wgpu)
                _state['self_test_error'] = self_test(correlator)
                _state.update(device=correlator, adapter=correlator.info, tested=True, budget=correlator.budget)
                return correlator
            except Exception as error:      # noqa: BLE001 - try the next adapter, then CPU
                errors.append(f"{adapter.info.get('device')}: {error}")
        raise RuntimeError('; '.join(errors))
    except Exception as error:              # noqa: BLE001
        _state['error'] = str(error)[:500]
        return None


def _fallback(reason, disable=False):
    _state['fallbacks'] += 1
    _state['last_fallback'] = reason[:500]
    if disable:
        device = _state['device']
        if device is not None:
            try:
                device.release()
            except Exception:               # noqa: BLE001
                pass
        _state['device'] = None
        _state['error'] = reason[:500]


def correlate(data, kernel):
    """GPU correlation, or None to tell the caller to use the CPU path."""
    if not enabled():
        return None
    kernel = np.asarray(kernel)
    if kernel.size < MIN_TAPS or data.dtype != np.float32 or data.size < MIN_VALUES:
        _state['skipped_small'] += 1
        return None
    from .lens_native import LensCancelled, _cancelled
    with _lock:
        device = _device()
        if device is None:
            return None
        while True:
            t = time.perf_counter()
            try:
                result = device.correlate(data, kernel, _cancelled)
                _state['calls'] += 1
                _state['gpu_seconds'] += time.perf_counter() - t
                return result
            except LensCancelled:
                raise
            except _OutOfMemory as error:
                if device.budget <= 16 * _MB:
                    _fallback(f'GPU 記憶體不足，改用 CPU · {error}')
                    return None
                device.release()
                device.budget = max(16 * _MB, device.budget // 2) // 16 * 16
                _state['budget'] = device.budget
            except Exception as error:      # noqa: BLE001 - device lost, validation, driver: CPU from now on
                _fallback(f'GPU 運算失敗，本次執行改用 CPU · {error}', disable=True)
                return None


def reset(enabled_setting=None):
    """Forget the device (tests, settings change, or after a failure the user wants to retry)."""
    with _lock:
        if _state['device'] is not None:
            _state['device'].release()
        _state.update(device=None, error=None, adapter=None, tested=False, self_test_error=None,
                      budget=None, calls=0, bands=0, skipped_small=0, fallbacks=0, last_fallback=None,
                      gpu_seconds=0., peak_allocated=_state['allocated'],
                      phase_seconds={'pad': 0., 'upload': 0., 'run_readback': 0., 'check': 0.})
        if enabled_setting is not None:
            _state['setting'] = bool(enabled_setting)


def status(probe=False):
    """probe=True starts the device if enabled (it compiles shaders and runs the self test)."""
    if probe and enabled():
        with _lock:
            _device()
    adapter = _state['adapter'] or {}
    return dict(enabled=enabled(), forced=_env_choice(), active=_state['device'] is not None,
                backend=adapter.get('backend_type'), adapter=adapter.get('device') or adapter.get('description'),
                adapter_type=adapter.get('adapter_type'), self_test=_state['tested'],
                self_test_error=_state['self_test_error'], error=_state['error'],
                last_fallback=_state['last_fallback'], calls=_state['calls'], bands=_state['bands'],
                skipped_small=_state['skipped_small'], fallbacks=_state['fallbacks'],
                gpu_seconds=round(_state['gpu_seconds'], 4),
                phase_seconds={k: round(v, 4) for k, v in _state['phase_seconds'].items()},
                buffer_budget_mib=round((_state['budget'] or 0) / _MB, 1),
                buffers_mib=round(_state['allocated'] / _MB, 1),
                peak_buffers_mib=round(_state['peak_allocated'] / _MB, 1))
