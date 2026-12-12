"""Opt-in, trimap-free portrait alpha. The primary subject selector is independent."""
from hashlib import file_digest
from pathlib import Path
from threading import Lock

import cv2
import numpy as np

from . import model_store
from .color import as_float
from .compute import CPU, inference_session

FAMILY = 'portrait_alpha'
VERSION = 'modnet-fp32-fa2fa546'
SHA256 = '07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9'
SIZE = 25_888_640
_WORK = Lock()


def _path():
    active = model_store.store()
    if active is None:
        return None
    model = next((m for m in model_store.REGISTRY if m.family == FAMILY and m.version == VERSION), None)
    if model is None or model.files[0].sha256 != SHA256 or active.active(FAMILY) != model:
        return None
    directory = active.location(model)
    return directory / model.files[0].name if directory is not None else None


def available():
    """Never download anything or activate a model as a side effect of checking."""
    return _path() is not None


def _tensor(rgb):
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype.kind not in 'uf':
        raise ValueError('MODNet requires RGB')
    h, w = rgb.shape[:2]
    if min(h, w) < 32 or max(h, w) > 8 * min(h, w):
        raise ValueError('MODNet requires a portrait image with a supported aspect ratio')
    scale = min(512 / min(h, w), 1024 / max(h, w))
    size = (int(w * scale) // 32 * 32, int(h * scale) // 32 * 32)
    # Resize before float conversion to avoid a full-resolution RGB float copy.
    if rgb.dtype not in (np.uint8, np.uint16, np.float32, np.float64):
        raise ValueError('Unsupported RGB bit depth')
    x = as_float(cv2.resize(rgb, size, interpolation=cv2.INTER_LINEAR))
    if not np.isfinite(x).all():
        raise ValueError('Invalid RGB values')
    x = np.clip(x, 0, 1) * 2 - 1
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None])


def _restore(out, tensor, shape):
    if out.shape != (1, 1, *tensor.shape[-2:]) or out.dtype != np.float32:
        raise ValueError('Unexpected MODNet output')
    alpha = out[0, 0]
    if not np.isfinite(alpha).all() or alpha.min() < -0.001 or alpha.max() > 1.001:
        raise ValueError('Invalid MODNet alpha')
    return cv2.resize(np.clip(alpha, 0, 1), shape[:2][::-1], interpolation=cv2.INTER_LINEAR)


def portrait_alpha(rgb, *, weight=None):
    """Return (H×W FP32 alpha, backend) on a worker. A QA override must match the exact pin."""

    # Keep memory bounded for concurrent preview/export and release sessions between photos.
    with _WORK:
        path = _path() if weight is None else Path(weight)
        if path is None:
            raise RuntimeError('MODNet FP32 is not installed and active')
        with path.open('rb') as file:
            if path.stat().st_size != SIZE or file_digest(file, 'sha256').hexdigest() != SHA256:
                raise ValueError('Invalid MODNet SHA-256')
        x = _tensor(rgb)
        import onnxruntime as ort
        session = inference_session(ort, path, CPU, threads=2)
        out = session.run(['output'], {'input': x})[0]
        return _restore(out, x, rgb.shape), 'MODNet FP32 · CPU'
