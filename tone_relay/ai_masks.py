"""Offline subject, person, background and sky selections for local grading."""
from pathlib import Path
from threading import Lock, local

import cv2
import numpy as np

from .color import as_float, smoothstep
from .depth import DEPTH_KINDS, near_matte
from .model_store import store


AI_MASK_LABELS = {
    'subject': 'AI 主體',
    'person': 'AI 人物',
    'background': 'AI 背景',
    'sky': 'AI 天空',
    'depth_near': 'AI 深度 · 近景',
    'depth_far': 'AI 深度 · 遠景',
    'bright_range': '亮度 · 高光',
    'dark_range': '亮度 · 陰影',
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
    manager = store()
    path = manager.model_path('subject') if manager is not None and kind == 'subject' else ASSETS / _MODELS[kind]
    if path is None:
        raise ValueError('主體模型完整性校驗失敗，請到本機 AI 模型中心修復')
    with _load_lock:
        if path not in _sessions:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            options.inter_op_num_threads = 1
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
            session = ort.InferenceSession(str(path), sess_options=options,
                                           providers=['CPUExecutionProvider'])
            _sessions[path] = (session, session.get_inputs()[0].name, session.get_outputs()[0].name)
        session, input_name, output_name = _sessions[path]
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


def clear_model_sessions():
    with _load_lock:
        _sessions.clear()


def resolve_ai_mattes(image, masks, cache=None, *, progress=None, gpu=True, require_active=False):
    """Resolve each requested selection once. The background complements the subject."""
    known = {} if cache is None else cache
    result = {}
    for kind in dict.fromkeys(mask.kind for mask in masks if mask.kind in AI_MASK_LABELS):
        if kind in DEPTH_KINDS:
            manager = store()
            path = manager.model_path('depth') if manager is not None else None
            if path is None:
                if require_active:
                    raise ValueError('匯出此深度遮罩需要先安裝 Depth Anything V2 Small')
                continue
            base = 'depth_near'
            if known.get('_depth_matte_key') != (path, gpu):
                known.pop(base, None)
                known['_depth_matte_key'] = path, gpu
        else:
            base = 'subject' if kind == 'background' else kind
        if base not in known:
            if base in ('bright_range', 'dark_range'):
                h, w = image.shape[:2]
                scale = min(1., 960 / max(h, w))
                sampled = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))),
                                     interpolation=cv2.INTER_AREA)
                light = cv2.cvtColor(as_float(sampled), cv2.COLOR_RGB2GRAY)
                known[base] = smoothstep(.48, .92, light) if base == 'bright_range' else 1 - smoothstep(.08, .50, light)
            else:
                if progress:
                    model = {'subject': 'U²-Net-P', 'person': 'PPHumanSeg', 'sky': 'SkySeg',
                             'depth_near': 'Depth Anything V2 Small'}[base]
                    progress(f'建立遮罩 · {model}')
                if base == 'depth_near':
                    probability = near_matte(image, gpu, known)
                else:
                    probability = person_probability(image) if base == 'person' else _u2net(image, base)
                known[base] = _refine_edges(image, probability)
        result[kind] = 1 - known[base] if kind in ('background', 'depth_far') else known[base]
    return result
