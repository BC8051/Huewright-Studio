"""Local LaMa inference with pinned model contracts and bounded recovery."""
from concurrent.futures import CancelledError
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from threading import Lock, Timer
from types import SimpleNamespace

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
_WORKER = Path(__file__).resolve().with_name('lama_worker.py')
_worker_broken = False          # the helper interpreter could not start here: sessions stay in this process
# Seconds the helper may take before it is given up (a stopped or stuck process: nothing else ends the wait). Hosted
# runners needed up to 17.7 s to open the model and 8 s for a region; a slow disk or a virus scanner may multiply that.
OPEN_LIMIT, RUN_LIMIT = 180., 120.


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
    with _lock:
        _drop_session()


def _drop_session():
    global _session, _session_key
    session, _session, _session_key = _session, None, None
    close = getattr(session, 'close', None)
    if close is not None:
        try:
            close()
        except Exception:     # noqa: BLE001 - a session being discarded
            pass


class _WorkerUnavailable(Exception):
    """The helper interpreter did not start (not a model problem)."""


class _WorkerSilent(RuntimeError):
    """The helper interpreter did not answer in time and was ended."""


_REMOTE_ERRORS = {}
_HELPERS = set()                # the processes that run


def end_helpers():
    """The program ends without waiting for its threads: no helper may stay behind."""
    for process in tuple(_HELPERS):
        process.kill()


def _remote_error(name, message):
    """Raise what the worker reported under the same class name: the retry policy below reads type(error).__name__."""
    if name == 'MemoryError':
        return MemoryError(message)
    if name not in _REMOTE_ERRORS:
        _REMOTE_ERRORS[name] = type(name, (RuntimeError,), {})
    return _REMOTE_ERRORS[name](message)


class _WorkerSession:
    """An ONNX Runtime session of LaMa held by tone_relay/lama_worker.py in its own interpreter.

    ONNX Runtime's Python binding keeps the interpreter lock while it creates a session (2.4-15.7 s for LaMa on the
    hosted runners); in this process the editor's window could not respond meanwhile. Waiting on the worker's pipe
    does not hold the lock. Inputs and outputs are the same float32 arrays, and the worker uses the same options."""

    NAME, OPEN = 'LaMa worker', None        # (OPEN: seconds to open the model, OPEN_LIMIT where None)

    def __init__(self, path, threads=4, **options):
        self.errors = tempfile.TemporaryFile()
        command = [sys.executable, '-I', '-B', '-X', 'utf8', '-X', 'faulthandler', str(_WORKER)]
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.errors, bufsize=0, close_fds=True,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as error:
            self.errors.close()
            raise _WorkerUnavailable(str(error)) from error
        _HELPERS.add(self.process)
        with self._within(OPEN_LIMIT if self.OPEN is None else self.OPEN):
            reply = self._request({'op': 'open', 'path': str(Path(path).absolute()), 'threads': int(threads), **options})
        self.providers = list(reply['providers'])
        self.inputs = [SimpleNamespace(**port) for port in reply['inputs']]
        self.outputs = [SimpleNamespace(**port) for port in reply['outputs']]

    def get_providers(self):
        return self.providers

    def get_inputs(self):
        return self.inputs

    def get_outputs(self):
        return self.outputs

    def run(self, names, feeds):
        if list(names) != ['output'] or set(feeds) != {'image', 'mask'}:
            raise ValueError('LaMa worker runs image + mask -> output')
        image, mask = (np.ascontiguousarray(feeds[key], dtype=np.float32) for key in ('image', 'mask'))
        return self._answer({'op': 'run', 'image': list(image.shape), 'mask': list(mask.shape)},
                            image.tobytes() + mask.tobytes())

    def _answer(self, fields, payload):
        with self._within(RUN_LIMIT):
            reply = self._request(fields, payload)
            shape = tuple(reply['shape'])
            if reply['dtype'] != 'float32' or len(shape) != 4 or np.prod(shape) > 3 * SIDE * SIDE:
                raise ValueError(f'{self.NAME} returned an unexpected array')
            data = self._read(4 * int(np.prod(shape)))
        return [np.frombuffer(data, np.float32).reshape(shape).copy()]

    @contextmanager
    def _within(self, seconds):
        """End the helper when the requests inside take longer than this: the pipe then reports its end and the
        wait is over. A read of a pipe has no time limit of its own that works on Windows too."""
        process, late = self.process, []

        def give_up():
            late.append(True)
            process.kill()

        timer = Timer(seconds, give_up)
        timer.daemon = True
        timer.start()
        try:
            yield
        except Exception as error:
            if late:
                raise _WorkerSilent(f'{self.NAME} did not answer within {seconds:.0f} s') from error
            raise
        finally:
            timer.cancel()

    def _read(self, size):
        data = bytearray(size)
        view = memoryview(data)
        while len(view):
            n = self.process.stdout.readinto(view)      # blocks without the interpreter lock
            if not n:
                raise EOFError
            view = view[n:]
        return data

    def _request(self, fields, payload=b''):
        packet = json.dumps(fields, ensure_ascii=True, separators=(',', ':')).encode('ascii')
        try:
            self.process.stdin.write(b'TRL1' + struct.pack('!I', len(packet)) + packet + payload)
            self.process.stdin.flush()
            head = self._read(8)
            if bytes(head[:4]) != b'TRL1':
                raise EOFError
            size, = struct.unpack('!I', bytes(head[4:]))
            if not 0 < size <= 1 << 16:
                raise EOFError
            reply = json.loads(bytes(self._read(size)).decode('ascii'))
        except (OSError, EOFError, ValueError) as error:
            try:
                code = self.process.wait(timeout=1.)       # Windows reports the broken pipe before the exit
            except subprocess.TimeoutExpired:
                code = None
            self.errors.seek(0)
            detail = self.errors.read(2000).decode('utf-8', errors='replace').strip().splitlines()[-1:] or ['']
            self.close()
            raise RuntimeError(f'{self.NAME} stopped (exit {code}): {detail[0][:300]}') from error
        if not reply.get('ok'):
            raise _remote_error(str(reply.get('type', 'RuntimeError')), str(reply.get('message', '')))
        return reply

    def close(self):
        process = getattr(self, 'process', None)
        if process is None:
            return
        self.process = None
        try:
            if process.poll() is None:
                try:
                    process.stdin.write(b'TRL1' + struct.pack('!I', 13) + b'{"op":"exit"}')
                    process.stdin.flush()
                except OSError:
                    pass
                try:
                    process.wait(timeout=2.)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        finally:
            _HELPERS.discard(process)
            for stream in (process.stdin, process.stdout, self.errors):
                try:
                    stream.close()
                except OSError:
                    pass

    def __del__(self):
        self.close()


class ModelProcess(_WorkerSession):
    """Another model on a GPU provider in the same helper interpreter, with the options of compute.inference_session.
    Core ML compiles a model while its session is created (31 s and more for one on the M4, 205 s on an Intel Mac),
    with the interpreter lock held: in the editor's own process the window hangs for that long."""
    NAME, OPEN = 'GPU model worker', 420.

    def run(self, _names, feeds):
        (name, array), = feeds.items()
        array = np.ascontiguousarray(array, dtype=np.float32)
        return self._answer({'op': 'infer', 'name': name, 'shape': list(array.shape)}, array.tobytes())


def _use_worker():
    return not _worker_broken and os.environ.get('TONERELAY_LAMA_WORKER', '1') != '0'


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
    global _worker_broken
    session = None
    if _use_worker():
        try:
            session = _WorkerSession(path)
        except (_WorkerUnavailable, ImportError) as error:
            # The helper interpreter cannot start or import ONNX Runtime here: keep the verified in-process path.
            _worker_broken = True
            _LOG.warning('LaMa worker unavailable (%s); using this process', type(error).__name__)
    if session is None:
        session = _local_session(path)
    try:
        if session.get_providers()[0] != 'CPUExecutionProvider':
            raise RepairError('ONNX Runtime 無法使用 CPU 執行 LaMa。')
        _check_contract(session)
    except Exception:
        close = getattr(session, 'close', None)
        if close is not None:
            close()
        raise
    return session


def _local_session(path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    return ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])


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
                _drop_session()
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
            _drop_session()
            raise
        except ImportError as error:
            _drop_session()
            raise RepairError('缺少可執行 LaMa 的 ONNX Runtime。請檢查 Huewright 安裝。') from error
        except Exception as error:
            _drop_session()
            reason = type(error).__name__
            _LOG.warning('Local LaMa %s failed during %s (%s), attempt %d/2', path.name, stage, reason, attempt + 1)
            detail = str(error).lower()
            if isinstance(error, _WorkerSilent):        # (not tried a second time: that is the same wait again)
                raise RepairError('LaMa 沒有回應，已停止這次修復。請再試一次；記憶體不足時請先關閉其他工作。') from error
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
