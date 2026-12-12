"""Offline subject, person, background and sky selections for local grading."""
from pathlib import Path
from threading import Lock, local

import cv2
import numpy as np

from .color import as_float, smoothstep


AI_MASK_LABELS = {
    'subject': 'AI 主體',
    'person': 'AI 人物',
    'background': 'AI 背景',
    'sky': 'AI 天空',
}
ASSETS = Path(__file__).with_name('assets')
_MODELS = {'subject': 'u2netp.onnx', 'sky': 'skyseg.onnx'}
_MEAN = np.array([.485, .456, .406], dtype=np.float32)
_STD = np.array([.229, .224, .225], dtype=np.float32)
_person = local()
_sessions = {}
_load_lock = Lock()


def person_probability(image):
    if not hasattr(_person, 'net'):
        data = np.frombuffer((ASSETS / 'person.onnx').read_bytes(), dtype=np.uint8)
        _person.net = cv2.dnn.readNetFromONNX(data)
    height, width = image.shape[:2]
    scale = min(1., 400 / max(height, width))
    small = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                       interpolation=cv2.INTER_AREA)
    _person.net.setInput(cv2.dnn.blobFromImage(as_float(small) * 2 - 1, size=(192, 192)))
    return _person.net.forward()[0, 1].astype(np.float32)


def _u2net(image, kind):
    with _load_lock:
        if kind not in _sessions:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            options.inter_op_num_threads = 1
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
            session = ort.InferenceSession(str(ASSETS / _MODELS[kind]), sess_options=options,
                                           providers=['CPUExecutionProvider'])
            _sessions[kind] = (session, session.get_inputs()[0].name, session.get_outputs()[0].name)
        session, input_name, output_name = _sessions[kind]
    sample = as_float(cv2.resize(image, (320, 320), interpolation=cv2.INTER_AREA))
    sample /= max(float(sample.max()), 1e-6)
    rgb = np.ascontiguousarray(((sample - _MEAN) / _STD).transpose(2, 0, 1)[None])
    return session.run([output_name], {input_name: rgb})[0][0, 0]


def _refine_edges(image, probability):
    h, w = image.shape[:2]
    ratio = min(1., 960 / max(h, w))
    size = (max(1, round(w * ratio)), max(1, round(h * ratio)))
    guide = cv2.cvtColor(as_float(cv2.resize(image, size, interpolation=cv2.INTER_AREA)), cv2.COLOR_RGB2GRAY)
    matte = cv2.resize(probability, size, interpolation=cv2.INTER_LINEAR)
    mean_light = cv2.blur(guide, (9, 9))
    mean_matte = cv2.blur(matte, (9, 9))
    variance = cv2.blur(guide * guide, (9, 9)) - mean_light**2
    covariance = cv2.blur(guide * matte, (9, 9)) - mean_light * mean_matte
    gain = covariance / (np.maximum(variance, 0.) + .001)
    refined = cv2.blur(gain, (9, 9)) * guide + cv2.blur(mean_matte - gain * mean_light, (9, 9))
    return smoothstep(.16, .84, refined).astype(np.float32)


def resolve_ai_mattes(image, masks, cache=None):
    """Resolve each requested selection once. The background complements the subject."""
    known = {} if cache is None else cache
    result = {}
    for kind in dict.fromkeys(mask.kind for mask in masks if mask.kind in AI_MASK_LABELS):
        base = 'subject' if kind == 'background' else kind
        if base not in known:
            probability = person_probability(image) if base == 'person' else _u2net(image, base)
            known[base] = _refine_edges(image, probability)
        result[kind] = 1 - known[base] if kind == 'background' else known[base]
    return result
