"""Tiled FFDNet color inference on the rendered RGB image.

2026-12-24 (owner: the AI denoise smears; keep it, with more detail): `detail` gives back part of what the
network took out. The network removes noise and, with it, everything of the noise's own size: the weave of cloth,
fine lace, the grain that makes a surface look like a surface. What it removed is kept as a luminance residual
(colour noise is never given back) and returned in two ways: whole where the cleaned picture shows structure
(edges, lace, hair - the detail is real there and the noise is hidden by it), and elsewhere only its finest
part, as an even grain, at a fraction. Measured on the owner's night photo (ISO 1250, amount 50): fine detail of
lace 72 % of the undenoised picture's without it, 81 % at 50, 95 % at 100; grain of a flat dark area 5 %, 22 %
and 42 % of the undenoised picture's.
"""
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
_LUMA = np.array([.2126, .7152, .0722], np.float32)
# Detail kept (see the module's note): the cleaned picture's local fine contrast from which a place counts as
# structure (start, full), and the share of the finest residual given back everywhere else.
_STRUCTURE = .0012, .010
_GRAIN = .5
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


def keep_detail(source, cleaned, detail):
    """`cleaned` (float RGB, 0 to 1) with `detail` (0 to 1) of what was taken from `source` given back as
    luminance: all of it where the cleaned picture has structure, the finest part of it elsewhere."""
    if detail <= 0.:
        return cleaned
    removed = (source - cleaned) @ _LUMA
    light = cleaned @ _LUMA
    fine = light - cv2.GaussianBlur(light, (0, 0), 2)
    structure = smoothstep(*_STRUCTURE, np.sqrt(cv2.GaussianBlur(fine * fine, (0, 0), 2.5)))
    grain = removed - cv2.GaussianBlur(removed, (0, 0), 1.1)
    back = structure * removed + (1 - structure) * _GRAIN * grain
    return cleaned + (np.float32(min(1., detail)) * back)[..., None]


def denoise_key(optics):
    """What of an Optics decides the denoised frame (for caches): 0 when it is off."""
    return (float(optics.denoise), float(optics.denoise_detail)) if optics.denoise else 0.


def denoise_rgb(image, amount, *, detail=0., gpu=True, progress=None):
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
            before = as_float(patch)
            predicted = _unpack(_infer(_pack(before, sigma), gpu))
            cleaned = keep_detail(before, before + (predicted - before) * blend, detail)
            result[y:y1, x:x1] = to_u16(cleaned[_HALO:_HALO + y1-y, _HALO:_HALO + x1-x])
            completed += 1
            if progress is not None:
                progress(completed, total)
    return result
