"""Run the Apache-licensed LaMa inpainting checkpoint on a local CPU."""
from pathlib import Path
from threading import Lock
import logging

import cv2
import numpy as np

from .color import as_float
from .model_store import store

SIDE = 512
MODEL = Path(__file__).with_name('assets') / 'lama.onnx'
_LOG = logging.getLogger(__name__)
_lock = Lock()
_session = None
_session_path = None
_failed = set()


def inpaint_region(image, mask, *, required_model=None):
    """Fit a local RGB crop to the fixed model input and return its repaired pixels."""
    height, width = mask.shape
    scale = min(1., SIDE / max(height, width))
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    if scale < 1.:
        image = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_AREA)
    top, left = (SIDE - h) // 2, (SIDE - w) // 2
    pad = (top, SIDE - h - top, left, SIDE - w - left, cv2.BORDER_REFLECT_101)
    filled = inpaint_patch(cv2.copyMakeBorder(image, *pad), cv2.copyMakeBorder(mask, *pad), required_model=required_model)
    if filled is None:
        return None
    filled = filled[top:top+h, left:left+w]
    return cv2.resize(filled, (width, height), interpolation=cv2.INTER_LINEAR) if scale < 1. else filled


def clear_session():
    global _session, _session_path
    with _lock:
        _session = _session_path = None
        _failed.clear()


def _open_session(path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    return ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])


def inpaint_patch(image, mask, *, required_model=None):
    """Run the selected local model, or the bundled model when it is unavailable."""
    if image.shape != (SIDE, SIDE, 3) or mask.shape != (SIDE, SIDE):
        raise ValueError('LaMa expects a 512 × 512 RGB patch and mask')
    manager = store()
    selected = manager.model_path('inpaint') if manager is not None else None
    candidates = (required_model,) if required_model else (selected, MODEL) if selected else (MODEL,)
    rgb = np.ascontiguousarray(as_float(image).transpose(2, 0, 1)[None])
    gap = np.ascontiguousarray((mask > 0)[None, None], dtype=np.float32)
    global _session, _session_path
    with _lock:
        for path in candidates:
            if path in _failed:
                continue
            try:
                if _session_path != path:
                    _session = _session_path = None
                    _session = _open_session(path)
                    _session_path = path
                result = _session.run(['output'], {'image': rgb, 'mask': gap})[0]
                if result.shape != rgb.shape or not np.isfinite(result).all():
                    raise ValueError('LaMa returned an invalid RGB patch')
                return np.clip(result[0].transpose(1, 2, 0) * (1. / 255.), 0., 1.)
            except Exception as error:
                _LOG.warning('Local LaMa model %s unavailable: %s', path.name, error)
                _failed.add(path)
                _session = _session_path = None
    return None
