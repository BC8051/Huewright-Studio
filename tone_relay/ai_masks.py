"""Offline subject, person, background and sky selections for local grading."""
import logging
from pathlib import Path
from threading import Lock, local

import cv2
import numpy as np

from . import birefnet
from .color import as_float, smoothstep
from .compute import COREML, CPU, DIRECTML, LABELS, inference_providers, inference_session, note_fallback
from .depth import DEPTH_KINDS, near_matte
from .model_store import BIREFNET, SUBJECT, store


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
_subject_lock = Lock()
_subject_session = None
_subject_session_key = None
_subject_failed = set()
_LOG = logging.getLogger(__name__)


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


PERSON_WORK_SIDE = 1560
PERSON_TILE_GRIDS = (3, 6)


def person_matte(image):
    """'AI 人物' selection: the whole-frame PP-HumanSeg pass plus overlapping tiles for small, distant people.

    2.4.0 ran one 192 x 192 pass over the whole frame, so a person shorter than about a tenth of the frame was
    lost (owner report: distant people missed). Measured on people pasted into the three RAW fixtures
    (docs/studio/KNOWN-ISSUES-2.4.1.md): recall at 110 px tall 0.15 -> 0.92, at 60 px 0 -> 0.65. Tile-only
    regions are kept only when they are upright, person-like blobs, which removes the puddle and road-mark
    false positives that plain tiling adds. Same model file, no new weights."""
    h, w = image.shape[:2]
    scale = min(1., PERSON_WORK_SIDE / max(h, w))
    work = (cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
            if scale < 1 else image)
    height, width = work.shape[:2]
    base = cv2.resize(person_probability(work), (width, height), interpolation=cv2.INTER_LINEAR)
    extra = np.zeros_like(base)
    for grid in PERSON_TILE_GRIDS:
        th, tw = min(height, int(np.ceil(height / grid * 1.3))), min(width, int(np.ceil(width / grid * 1.3)))
        if min(th, tw) < 48:
            continue
        for row in range(grid):
            for column in range(grid):
                y0 = min(max(0, int(row * height / grid - (th - height / grid) / 2)), height - th)
                x0 = min(max(0, int(column * width / grid - (tw - width / grid) / 2)), width - tw)
                tile = work[y0:y0 + th, x0:x0 + tw]
                found = cv2.resize(person_probability(tile), (tw, th), interpolation=cv2.INTER_LINEAR)
                np.maximum(extra[y0:y0 + th, x0:x0 + tw], found, out=extra[y0:y0 + th, x0:x0 + tw])
    added = ((extra > .5) & (base < .5)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(added)
    keep = np.zeros(count, bool)
    for index in range(1, count):
        _, _, bw, bh, area = stats[index]
        keep[index] = bh >= 1.15 * bw and area >= 24 and area >= .30 * bw * bh
    allowed = keep[labels] | (base >= .5)
    allowed = cv2.dilate(allowed.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    return np.where(allowed, np.maximum(base, extra), base).astype(np.float32)


def _u2net(image, kind, path=None):
    if path is None:
        path = ASSETS / _MODELS[kind]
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


def _selected_subject():
    manager = store()
    if manager is None:
        return SUBJECT, ASSETS / _MODELS['subject']
    model = manager.active('subject')
    folder = manager.location(model) if model is not None else None
    return model, folder / model.files[0].name if folder is not None else None


def _subject_onnx_session(ort, path, provider, relaxed=False):
    if provider != CPU:
        return inference_session(ort, path, provider, static_input=True, allow_cpu_nodes=relaxed)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    return ort.InferenceSession(str(path), sess_options=options, providers=[CPU])


def _birefnet(image, path, gpu):
    import onnxruntime as ort

    global _subject_session, _subject_session_key
    from . import lens_gpu
    # Same switch as depth.py. Under the strict rule (every node on the GPU provider) Core ML and DirectML
    # always refuse BiRefNet Lite with ONNX Runtime 1.23/1.24: Core ML takes 5254 of 6109 nodes, DirectML
    # leaves nodes on the CPU. DirectML refuses in ~2 s, but Core ML first compiles 48 partitions, which cost
    # 67 s on the hosted Apple Silicon runner and 205 s on Mac Intel (Actions run 50586018330) before the
    # same CPU session ran. Skip that attempt unless the experimental Lens Blur GPU switch is on; the output
    # is unchanged because the CPU session was always the one that ran. CUDA is still tried strictly.
    relaxed = bool(gpu) and lens_gpu.enabled()
    tensor = birefnet.input_tensor(image)
    with _subject_lock:
        for provider in inference_providers(ort, gpu):
            if provider in (COREML, DIRECTML) and not relaxed:
                continue
            key = path, provider, relaxed and provider != CPU
            if key in _subject_failed:
                continue
            try:
                if _subject_session_key != key:
                    _subject_session = _subject_session_key = None
                    _subject_session = _subject_onnx_session(ort, path, provider, key[2])
                    _subject_session_key = key
                return birefnet.predict(_subject_session, tensor), LABELS[provider]
            except Exception as error:
                _LOG.warning('BiRefNet Lite %s unavailable: %s', provider, error)
                note_fallback('subject', provider, error)
                _subject_session = _subject_session_key = None
                _subject_failed.add(key)
    raise RuntimeError('BiRefNet 遮罩推論失敗')


def subject_probability(image, *, gpu=True, strict=False, selection=None):
    """Return foreground probabilities, the completed inference provider and model."""
    model, path = _selected_subject() if selection is None else selection
    if model is BIREFNET and path is not None:
        manager = store()
        if manager is not None and not manager.model_fits(model):
            if strict:
                raise ValueError('可供 BiRefNet 使用的記憶體不足')
        else:
            try:
                probability, provider = _birefnet(image, path, gpu)
                return probability, provider, model
            except RuntimeError:
                if strict:
                    raise
        folder = manager.location(SUBJECT) if manager is not None else ASSETS
        path = folder / SUBJECT.files[0].name if folder is not None else None
    if path is None:
        raise ValueError('主體模型完整性校驗失敗，請到本機 AI 模型中心修復')
    return _u2net(image, 'subject', path), LABELS[CPU], SUBJECT


def _refine_edges(image, probability, *, soft_edge=False):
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
    if soft_edge:
        return np.clip(refined, 0., 1.).astype(np.float32, copy=False)
    return smoothstep(.16, .84, refined).astype(np.float32)


def clear_model_sessions():
    global _subject_session, _subject_session_key
    with _load_lock:
        _sessions.clear()
    with _subject_lock:
        _subject_session = _subject_session_key = None
        _subject_failed.clear()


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
        if base == 'subject':
            selection = _selected_subject()
            key = selection, gpu
            if known.get('_subject_matte_key') != key:
                known.pop('subject', None)
                known['_subject_matte_key'] = key
        if base not in known:
            if base in ('bright_range', 'dark_range'):
                h, w = image.shape[:2]
                scale = min(1., 960 / max(h, w))
                sampled = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))),
                                     interpolation=cv2.INTER_AREA)
                light = cv2.cvtColor(as_float(sampled), cv2.COLOR_RGB2GRAY)
                known[base] = smoothstep(.48, .92, light) if base == 'bright_range' else 1 - smoothstep(.08, .50, light)
            elif base == 'subject':
                model, _ = selection
                if progress:
                    progress(f'建立遮罩 · {"BiRefNet Lite" if model is BIREFNET else "U²-Net-P"}')
                probability, provider, used = subject_probability(image, gpu=gpu, selection=selection)
                known[base] = _refine_edges(image, probability, soft_edge=used is BIREFNET)
                if progress:
                    progress(f'遮罩推論 · {"BiRefNet Lite" if used is BIREFNET else "U²-Net-P"} · {provider}')
            else:
                if progress:
                    model = {'person': 'PPHumanSeg', 'sky': 'SkySeg',
                             'depth_near': 'Depth Anything V2 Small'}[base]
                    progress(f'建立遮罩 · {model}')
                if base == 'depth_near':
                    probability = near_matte(image, gpu, known)
                else:
                    probability = person_matte(image) if base == 'person' else _u2net(image, base)
                known[base] = _refine_edges(image, probability)
        result[kind] = 1 - known[base] if kind in ('background', 'depth_far') else known[base]
    return result
