"""Relative depth masks from a locally installed Depth Anything V2 Small."""
import logging
from threading import Lock

import cv2
import numpy as np

from .color import as_float, smoothstep
from .compute import CPU, LABELS, clear_fallback, inference_providers, inference_session, note_fallback
from .model_store import store

DEPTH_KINDS = frozenset(('depth_near', 'depth_far'))
_MEAN = np.array([.485, .456, .406], np.float32)
_STD = np.array([.229, .224, .225], np.float32)
_SIDE = 518
_LOCK = Lock()
_SESSIONS = {}
_FAILED = set()
_LOG = logging.getLogger(__name__)


def ready():
    manager = store()
    return manager is not None and manager.model_path('depth') is not None


def clear_sessions():
    with _LOCK:
        _SESSIONS.clear()
        _FAILED.clear()


def depth_map(image, *, gpu=True, cache=None, model=None):
    result = _estimate(image, gpu, cache, model)
    return result[0], result[2]


def relative_depth(image, *, gpu=True, cache=None):
    """The model's own answer for `image` (near = large, no unit), before `depth_map` clips it to 0..1; read only.
    One inference serves both when they are given the same `cache`."""
    return _estimate(image, gpu, cache, None)[1]


def _estimate(image, gpu, cache, model):
    manager = store()
    if model is not None:
        folder = manager.location(model) if manager is not None and model.family == 'depth' else None
        path = folder / model.files[0].name if folder else None
    else:
        path = manager.model_path('depth') if manager is not None else None
    if path is None:
        raise ValueError('請先在模型庫安裝 Depth Anything V2 Small')
    from . import lens_gpu
    relaxed = bool(gpu) and lens_gpu.enabled()       # experimental: GPU provider may leave some nodes on the CPU
    key = path, gpu, relaxed
    if cache is not None and cache.get('_depth_key') == key:
        return cache['_depth_result']
    import onnxruntime as ort

    h, w = image.shape[:2]
    scale = _SIDE / max(h, w)
    width, height = (max(14, min(_SIDE, 14 * round(size * scale / 14))) for size in (w, h))
    sample = as_float(cv2.resize(image, (width, height), interpolation=cv2.INTER_CUBIC))
    rgb = np.ascontiguousarray(((sample - _MEAN) / _STD).transpose(2, 0, 1)[None])
    choices = inference_providers(ort, gpu)
    with _LOCK:
        for provider in choices:
            session_key = path, provider, relaxed and provider != CPU
            if session_key in _FAILED:
                continue
            try:
                if session_key not in _SESSIONS:
                    # (one run a photo: 220 MB that would only be kept, for 2.5 s that take no longer without them)
                    _SESSIONS[session_key] = inference_session(ort, path, provider, allow_cpu_nodes=session_key[2], arena=False)
                relative = _SESSIONS[session_key].run(['predicted_depth'], {'pixel_values': rgb})[0][0]
                if relative.shape != (height, width) or not np.isfinite(relative).all():
                    raise ValueError('深度模型回傳格式無效')
                if provider != CPU or gpu is False or len(choices) == 1:
                    clear_fallback('depth')
                break
            except Exception as error:
                if provider == CPU:
                    raise RuntimeError(f'Depth Anything V2 Small 無法推論 · {error}') from error
                _LOG.warning('Depth Anything V2 %s unavailable: %s', provider, error)
                note_fallback('depth', provider, error)
                _SESSIONS.pop(session_key, None)
                _FAILED.add(session_key)
    near, far = np.percentile(relative, [96, 4])
    depth = np.clip((relative - far) / max(float(near - far), 1.e-5), 0, 1).astype(np.float32, copy=False)
    depth.setflags(write=False)
    relative.setflags(write=False)
    result = depth, relative, LABELS[provider]
    if cache is not None:
        cache.update(_depth_key=key, _depth_result=result)
    return result


def near_matte(image, gpu, cache=None):
    depth, _ = depth_map(image, gpu=gpu, cache=cache)
    return smoothstep(.32, .72, depth).astype(np.float32)
