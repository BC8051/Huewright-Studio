"""Tiled FFDNet color inference on the rendered RGB image."""
from pathlib import Path
from threading import Lock
import logging
import sys

import cv2
import numpy as np

from .color import as_float, smoothstep, to_u16

_MODEL = Path(__file__).with_name('assets') / 'ffdnet_color.onnx'
# Two image pixels per convolution step. Twelve 3×3 layers need a 24-pixel halo.
_SIDE, _HALO = 384, 28
_CPU = 'CPUExecutionProvider'
_COREML = 'CoreMLExecutionProvider'
_DML = 'DmlExecutionProvider'
_NAMES = {_CPU: 'CPU', _COREML: 'Core ML · CPU/GPU', _DML: 'DirectML · GPU'}
_LOCK = Lock()
_SESSIONS = {}
_PREFERRED = {}
_LOG = logging.getLogger(__name__)


def _new_session(ort, provider):
    options = ort.SessionOptions()
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = 3
    settings = {}
    if provider == _COREML:
        settings = {'ModelFormat': 'MLProgram', 'MLComputeUnits': 'CPUAndGPU',
                    'RequireStaticInputShapes': '1'}
    if provider == _DML:
        options.enable_mem_pattern = False
        settings = {'device_id': 0}
    if provider != _CPU:
        # Report the GPU provider only if it accepts the complete model graph.
        options.add_session_config_entry('session.disable_cpu_ep_fallback', '1')
    session = ort.InferenceSession(str(_MODEL), sess_options=options, providers=[(provider, settings)])
    session.disable_fallback()
    if session.get_providers()[0] != provider:
        raise RuntimeError(f'ONNX Runtime did not load {provider}')
    return session


def backend_label(gpu):
    if not gpu:
        return _NAMES[_CPU]
    return _NAMES.get(_PREFERRED.get(True), '等待運算')


def _infer(packed, gpu):
    import onnxruntime as ort

    with _LOCK:
        provider = _PREFERRED.get(gpu)
        if provider is None:
            native = {'darwin': _COREML, 'win32': _DML}.get(sys.platform) if gpu else None
            provider = native if native in ort.get_available_providers() else _CPU
        while True:
            try:
                if provider not in _SESSIONS:
                    _SESSIONS[provider] = _new_session(ort, provider)
                predicted = _SESSIONS[provider].run(['output'], {'input': packed})[0][0]
            except Exception as error:
                if provider == _CPU:
                    raise RuntimeError('無法執行 FFDNet 降噪。') from error
                _LOG.warning('FFDNet %s unavailable, using CPU: %s', provider, error)
                _SESSIONS.pop(provider, None)
                provider = _CPU
            else:
                _PREFERRED[gpu] = provider
                return predicted


def _pack(rgb, sigma):
    half = _SIDE // 2
    packed = np.empty((1, 16, half, half), np.float32)
    packed[0, :12] = (rgb.transpose(2, 0, 1).reshape(3, half, 2, half, 2)
                     .transpose(0, 2, 4, 1, 3).reshape(12, half, half))
    packed[0, 12:] = sigma
    return packed


def _unpack(predicted):
    half = _SIDE // 2
    return (predicted.reshape(3, 2, 2, half, half).transpose(3, 1, 4, 2, 0)
            .reshape(_SIDE, _SIDE, 3))


def denoise_rgb(image, amount, *, gpu=True, progress=None):
    if amount <= 0.:
        return image
    strength = min(1., amount)
    sigma = np.float32(.005 + (.115 * strength))
    blend = float(smoothstep(0., .25, strength))
    result = np.empty_like(image)
    h, w = image.shape[:2]
    step = _SIDE - 2 * _HALO
    total = len(range(0, h, step)) * len(range(0, w, step))
    completed = 0
    if progress is not None:
        progress(completed, total)
    for y in range(0, h, step):
        for x in range(0, w, step):
            y1, x1 = min(y + step, h), min(x + step, w)
            top, left = max(0, y - _HALO), max(0, x - _HALO)
            bottom, right = min(h, y1 + _HALO), min(w, x1 + _HALO)
            pad_top, pad_left = _HALO - (y - top), _HALO - (x - left)
            patch = cv2.copyMakeBorder(image[top:bottom, left:right],
                                       pad_top, _SIDE - pad_top - (bottom - top),
                                       pad_left, _SIDE - pad_left - (right - left),
                                       cv2.BORDER_REFLECT_101)
            predicted = _unpack(_infer(_pack(as_float(patch), sigma), gpu))
            crop = predicted[_HALO:_HALO + y1-y, _HALO:_HALO + x1-x]
            source = as_float(image[y:y1, x:x1])
            result[y:y1, x:x1] = to_u16(source + (crop - source) * blend)
            completed += 1
            if progress is not None:
                progress(completed, total)
    return result
