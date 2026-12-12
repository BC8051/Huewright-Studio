"""Tiled FFDNet color inference on the rendered RGB image."""
from pathlib import Path
from threading import Lock
import logging

import cv2
import numpy as np

from .color import as_float, smoothstep, to_u16
from .compute import CPU as _CPU, LABELS as _NAMES, inference_providers, inference_session

_MODEL = Path(__file__).with_name('assets') / 'ffdnet_color.onnx'
# Two image pixels per convolution step. Twelve 3×3 layers need a 24-pixel halo.
_SIDE, _HALO = 384, 28
_LOCK = Lock()
_SESSIONS = {}
_PREFERRED = {}
_LOG = logging.getLogger(__name__)


def _new_session(ort, provider):
    return inference_session(ort, _MODEL, provider, static_input=True)


def backend_label(gpu):
    if not gpu:
        return _NAMES[_CPU]
    return _NAMES.get(_PREFERRED.get(True), '等待運算')


def _infer(packed, gpu):
    import onnxruntime as ort

    with _LOCK:
        provider = _PREFERRED.get(gpu)
        for provider in dict.fromkeys((provider,) + inference_providers(ort, gpu)):
            if provider is None:
                continue
            try:
                if provider not in _SESSIONS:
                    _SESSIONS[provider] = _new_session(ort, provider)
                predicted = _SESSIONS[provider].run(['output'], {'input': packed})[0][0]
            except Exception as error:
                if provider == _CPU:
                    raise RuntimeError('無法執行 FFDNet 降噪。') from error
                _LOG.warning('FFDNet %s unavailable, using CPU: %s', provider, error)
                _SESSIONS.pop(provider, None)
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
