"""Local LaMa inference with pinned model contracts and bounded recovery."""
from concurrent.futures import CancelledError
import logging
from pathlib import Path
from threading import Lock

import cv2
import numpy as np

from .color import as_float
from .model_store import store

SIDE = 512
MODEL = Path(__file__).with_name('assets') / 'lama.onnx'
_LOG = logging.getLogger(__name__)
_lock = Lock()
_session = None
_session_key = None


class RepairError(ValueError):
    """An actionable repair failure without host paths or model substitution."""


def inpaint_region(image, mask, *, required_model=None, check=None):
    """Fit a local RGB crop to the fixed model input and return its repaired pixels."""
    height, width = mask.shape
    scale = min(1., SIDE / max(height, width))
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    if scale < 1.:
        image = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_AREA)
    top, left = (SIDE - h) // 2, (SIDE - w) // 2
    pad = (top, SIDE - h - top, left, SIDE - w - left, cv2.BORDER_REFLECT_101)
    filled = inpaint_patch(cv2.copyMakeBorder(image, *pad), cv2.copyMakeBorder(mask, *pad),
                           required_model=required_model, check=check)
    if filled is None:
        return None
    filled = filled[top:top+h, left:left+w]
    return cv2.resize(filled, (width, height), interpolation=cv2.INTER_LINEAR) if scale < 1. else filled


def clear_session():
    global _session, _session_key
    with _lock:
        _session = _session_key = None


def _check_contract(session):
    inputs = {port.name: port for port in session.get_inputs()}
    outputs = {port.name: port for port in session.get_outputs()}
    if inputs.keys() != {'image', 'mask'} or 'output' not in outputs:
        raise RepairError('LaMa 模型的輸入或輸出名稱不相容。')
    for port, channels in ((inputs['image'], 3), (inputs['mask'], 1), (outputs['output'], 3)):
        shape = port.shape
        if (port.type != 'tensor(float)' or len(shape) != 4 or tuple(shape[1:]) != (channels, SIDE, SIDE)
                or (isinstance(shape[0], int) and shape[0] != 1)):
            raise RepairError('LaMa 模型的尺寸或數值格式不相容。')


def _open_session(path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])
    if session.get_providers()[0] != 'CPUExecutionProvider':
        raise RepairError('ONNX Runtime 無法使用 CPU 執行 LaMa。')
    _check_contract(session)
    return session


def _infer(path, rgb, gap, check):
    global _session, _session_key
    try:
        stamp = path.stat()
    except FileNotFoundError as error:
        raise RepairError(f'找不到 LaMa 權重 {path.name}。請在模型庫檢查安裝。') from error
    except OSError as error:
        raise RepairError(f'無法讀取 LaMa 權重 {path.name}。請檢查檔案權限。') from error
    key = path, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns
    for attempt in range(2):
        if check:
            check()
        stage = '載入模型'
        try:
            if _session_key != key:
                _session = _session_key = None
                _session = _open_session(path)
                _session_key = key
                if check:
                    check()
            stage = '執行推論'
            result = _session.run(['output'], {'image': rgb, 'mask': gap})[0]
            if result.shape != rgb.shape or result.dtype != np.float32 or not np.isfinite(result).all():
                raise RepairError('LaMa 回傳不相容或無效的影像資料。')
        except CancelledError:
            raise
        except RepairError:
            _session = _session_key = None
            raise
        except ImportError as error:
            _session = _session_key = None
            raise RepairError('缺少可執行 LaMa 的 ONNX Runtime。請檢查 ToneRelay 安裝。') from error
        except Exception as error:
            _session = _session_key = None
            reason = type(error).__name__
            _LOG.warning('Local LaMa %s failed during %s (%s), attempt %d/2', path.name, stage, reason, attempt + 1)
            detail = str(error).lower()
            if isinstance(error, MemoryError) or any(message in detail for message in
                                                    ('out of memory', 'failed to allocate', 'bad_alloc')):
                raise RepairError('LaMa 記憶體不足。請關閉其他工作後重試。') from error
            if reason in ('InvalidArgument', 'InvalidGraph', 'InvalidProtobuf', 'NotImplemented', 'NoSuchFile'):
                raise RepairError(f'LaMa 無法{stage}（{reason}）。請在模型庫檢查權重與相容性。') from error
            if attempt:
                raise RepairError(f'LaMa 無法{stage}（{reason}）。已重建一次，請重試或縮小選區。') from error
        else:
            if check:
                check()
            return np.clip(result[0].transpose(1, 2, 0) * (1. / 255.), 0., 1.)


def inpaint_patch(image, mask, *, required_model=None, check=None):
    """Run a pinned model or retain the bundled fallback for legacy and hair paths."""
    if image.shape != (SIDE, SIDE, 3) or mask.shape != (SIDE, SIDE):
        raise RepairError('LaMa 需要 512 × 512 的 RGB 影像與遮罩。')
    rgb = np.ascontiguousarray(as_float(image).transpose(2, 0, 1)[None])
    if not np.isfinite(rgb).all() or float(rgb.min()) < 0. or float(rgb.max()) > 1.:
        raise RepairError('LaMa 的 RGB 輸入必須是 0 至 1 的有限數值。')
    gap = np.ascontiguousarray((mask > 0)[None, None], dtype=np.float32)
    if not gap.any():
        return rgb[0].transpose(1, 2, 0).copy()
    if gap.all():
        if required_model is not None:
            raise RepairError('請在選區周圍留一些背景。')
        return None
    manager = store()
    selected = manager.model_path('inpaint') if manager is not None and required_model is None else None
    candidates = (Path(required_model),) if required_model is not None else tuple(dict.fromkeys(
        path for path in (selected, MODEL) if path is not None))
    with _lock:
        for path in candidates:
            try:
                return _infer(path, rgb, gap, check)
            except RepairError:
                if required_model is not None:
                    raise
    return None
