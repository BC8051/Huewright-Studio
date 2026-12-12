"""Run the Apache-licensed LaMa inpainting checkpoint on a local CPU."""
from pathlib import Path
from threading import Lock
import logging

import cv2
import numpy as np

from .color import as_float

SIDE = 512
MODEL = Path(__file__).with_name('assets') / 'lama.onnx'
_LOG = logging.getLogger(__name__)
_lock = Lock()
_session = None
_unavailable = False


def inpaint_region(image, mask):
    """Fit a local RGB crop to the fixed model input and return its repaired pixels."""
    height, width = mask.shape
    scale = min(1., SIDE / max(height, width))
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    if scale < 1.:
        image = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_AREA)
    top, left = (SIDE - h) // 2, (SIDE - w) // 2
    pad = (top, SIDE - h - top, left, SIDE - w - left, cv2.BORDER_REFLECT_101)
    filled = inpaint_patch(cv2.copyMakeBorder(image, *pad), cv2.copyMakeBorder(mask, *pad))
    if filled is None:
        return None
    filled = filled[top:top+h, left:left+w]
    return cv2.resize(filled, (width, height), interpolation=cv2.INTER_LINEAR) if scale < 1. else filled


def inpaint_patch(image, mask):
    """The Carve ONNX export takes normalized RGB plus a binary mask and returns RGB in 0…255."""
    if image.shape != (SIDE, SIDE, 3) or mask.shape != (SIDE, SIDE):
        raise ValueError('LaMa expects a 512 × 512 RGB patch and mask')
    global _session, _unavailable
    with _lock:
        if _unavailable:
            return None
        try:
            if _session is None:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = 4
                options.inter_op_num_threads = 1
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
                _session = ort.InferenceSession(str(MODEL), sess_options=options, providers=['CPUExecutionProvider'])
            rgb = np.ascontiguousarray(as_float(image).transpose(2, 0, 1)[None])
            gap = np.ascontiguousarray((mask > 0)[None, None], dtype=np.float32)
            # As in IOPaint, masked pixels are defined by the binary inpaint mask.
            result = _session.run(['output'], {'image': rgb, 'mask': gap})[0][0].transpose(1, 2, 0)
            return np.clip(result * (1. / 255.), 0., 1.)
        except Exception as error:
            _LOG.warning('Local LaMa repair unavailable, using local image repair: %s', error)
            _unavailable = True
            return None
