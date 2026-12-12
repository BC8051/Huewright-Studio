"""Local inference with the pinned, memory-reduced BiRefNet Lite ONNX export."""

import cv2
import numpy as np

from .color import as_float


SIDE = 1024
_INPUT = 'input_image'
_OUTPUT = 'output_image'
_MEAN = np.array([.485, .456, .406], dtype=np.float32)
_STD = np.array([.229, .224, .225], dtype=np.float32)


def input_tensor(image):
    """BiRefNet uses RGB, ImageNet normalization and a static square input."""
    sample = as_float(cv2.resize(image, (SIDE, SIDE), interpolation=cv2.INTER_LINEAR))
    return np.ascontiguousarray(((sample - _MEAN) / _STD).transpose(2, 0, 1)[None])


def output_probability(logits):
    if logits.shape != (1, 1, SIDE, SIDE) or not np.isfinite(logits).all():
        raise ValueError('BiRefNet 遮罩格式無效')
    return 1. / (1. + np.exp(-np.clip(logits[0, 0].astype(np.float32, copy=False), -32., 32.)))


def predict(session, tensor):
    return output_probability(session.run([_OUTPUT], {_INPUT: tensor})[0])
