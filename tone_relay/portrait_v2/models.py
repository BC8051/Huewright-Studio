"""Pinned research models for Portrait V2. Weights live outside Git; every file is SHA-256 checked before use."""
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path
from threading import Lock

ASSETS = Path(__file__).resolve().parents[1] / 'assets'


@dataclass(frozen=True)
class Model:
    key: str
    file: str
    sha256: str
    size: int
    url: str
    license: str
    note: str = ''


HF = 'https://huggingface.co/'
REGISTRY = {m.key: m for m in (
    Model('person_ins_s', 'rtmdet-ins_s_640x640.onnx',
          '9cd1787fbf3eb2bd64cc2d8154f41c036f5484b85599e1cbe0227a2dc5a4a08b', 43236976,
          HF + 'tori29umai/rtmdet-ins-onnx-person-masks/resolve/e5218e8d47d7c50077f27f9893a28e0ef2ad5656/models/s/rtmdet-ins_s_640x640.onnx',
          'Apache-2.0 (MMDetection RTMDet-Ins, COCO)'),
    Model('wholebody_m', 'rtmw-m-256.onnx',
          '936fca9632e6f9fa295bdc9090b4b936a1454470f0b09ef802d4790b9bbb563c', 62376212,
          HF + 'bukuroo/RTMW-ONNX/resolve/75637d7f68fe333239f0e9e4a582e4b24ed13b33/rtmw-m-256.onnx',
          'Apache-2.0 (MMPose RTMW); training mix includes COCO-WholeBody (CC BY-NC annotations) - review before public release'),
    Model('wholebody_l', 'rtmw-l-384.onnx',
          'bd033156e5104c4f5d2edfe0453e02661e30a2f3da453ec93c8764d561b83054', 229320930,
          HF + 'bukuroo/RTMW-ONNX/resolve/75637d7f68fe333239f0e9e4a582e4b24ed13b33/rtmw-l-384.onnx',
          'Apache-2.0 (MMPose RTMW); same training-data caveat as wholebody_m'),
    Model('parsing_b2', 'segformer_b2_clothes.onnx',
          '12aee5578c95cd43706062d9a37e7359b320c147c92c437681c730a580716ef4', 110039291,
          HF + 'Xenova/segformer_b2_clothes/resolve/cb6ac44e641faa309f29561c1afe08d87ef52631/onnx/model.onnx',
          'Hugging Face lists licence "other" and points to the NVIDIA Source Code License of SegFormer, which is described as limiting use to non-commercial research or evaluation; fine-tuned on the ATR dataset (no formal terms). Not cleared for a public release'),
    # The same pinned file Huewright's model library offers as "BiRefNet Lite" (tone_relay/model_store.py).
    Model('matte_birefnet', 'birefnet-lite-1024.onnx',
          '50a57872cc739192446da2a934159f957c81af8b5a161dfda8e3daa51660ca67', 199681624,
          HF + 'CoderViking/birefnet-lite-onnx/resolve/dc06453148f01ef4131f17e9b791345e32e8ee78/birefnet-lite-1024.onnx',
          'MIT (BiRefNet; ONNX export by CoderViking)'),
)}
# Bundled 2.3.3 assets reused by V2 (already shipped, Apache-2.0 / MIT).
BUNDLED = {'face_mesh': 'face_mesh_v2.onnx', 'yunet': 'face.onnx'}

_SESSIONS = {}
_LOCK = Lock()
_VERIFIED = set()


def model_dir():
    return Path(os.environ.get('TONERELAY_PORTRAIT_V2_MODELS') or Path(__file__).resolve().parents[2] / 'models' / 'portrait_v2')


def path(key):
    if key in BUNDLED:
        return ASSETS / BUNDLED[key]
    return model_dir() / REGISTRY[key].file


def available(key):
    return path(key).is_file()


def verify(key):
    target = path(key)
    if key in BUNDLED:
        from ..builtin_models import FILES
        expected, size = FILES[target.name]['sha256'], FILES[target.name]['size']
    else:
        expected, size = REGISTRY[key].sha256, REGISTRY[key].size
    stamp = (str(target), target.stat().st_size, target.stat().st_mtime_ns)
    if stamp in _VERIFIED:
        return target
    with target.open('rb') as stream:
        if target.stat().st_size != size or file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError(f'Invalid SHA-256 for {target.name}')
    _VERIFIED.add(stamp)
    return target


def providers():
    """Report what this machine offers. CPU is always last so a failed accelerator falls back visibly."""
    import onnxruntime as ort
    wanted = os.environ.get('TONERELAY_PORTRAIT_V2_PROVIDER', 'cpu').lower()
    table = {'coreml': 'CoreMLExecutionProvider', 'cuda': 'CUDAExecutionProvider', 'dml': 'DmlExecutionProvider'}
    chosen = [table[wanted]] if wanted in table and table[wanted] in ort.get_available_providers() else []
    return chosen + ['CPUExecutionProvider']


def session(key, threads=0):
    """One reused ONNX Runtime session per model; sliders never create sessions."""
    with _LOCK:
        if key not in _SESSIONS:
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.log_severity_level = 3
            if threads:
                options.intra_op_num_threads = threads
            _SESSIONS[key] = ort.InferenceSession(str(verify(key)), options, providers=providers())
        return _SESSIONS[key]


def release():
    with _LOCK:
        _SESSIONS.clear()


def backend(key):
    return session(key).get_providers()[0]
