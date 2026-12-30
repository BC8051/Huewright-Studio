"""Opt-in RAW Lab CPU bridge. The editor never loads the C++ extension into Qt."""
from __future__ import annotations
from concurrent.futures import CancelledError
from dataclasses import replace
import importlib.machinery
import importlib.util
import json
import math
import os
from pathlib import Path
import platform
import selectors
import signal
import struct
import subprocess
import sys
import tempfile
from threading import Lock
from time import monotonic, sleep

import numpy as np
from PIL import Image

from . import camera_updates, raw_container
from .raw_engine import RawDiagnostics, sensor_info

_SLOT = Lock()  # Never allow several 61 MP native scenes to accumulate.
_WORKER = Path(__file__).resolve().with_name('native_f_worker.py')
NAME = 'RAW Lab · Native C++ CPU'
_PHASES = {'boot': '啟動', 'decode': '解碼 RAW', 'develop': 'C++ 顯影',
           'render': 'sRGB 16-bit', 'diagnostics': '高光診斷', 'pixels': '傳送影像'}


class NativeUnavailable(Exception):
    """Recover only an explicitly labeled preview, never an implicit export."""


def supported_os():
    version = platform.mac_ver()[0].split('.')[0] if sys.platform == 'darwin' else None
    return version is None or (version.isdigit() and int(version) >= 14)


def _extension():
    if not supported_os():
        raise NativeUnavailable('RAW Lab 需要 macOS 14 或更新版本')
    resources = _WORKER.parents[1]
    local = resources / 'native_f_runtime'
    if not _WORKER.is_file():
        raise NativeUnavailable('未找到內附的 F 工作程序')
    if local.exists() or (resources / 'BUILD_INFO.json').is_file():
        # Do not search arbitrary sys.path entries in a distributed app.
        paths = [local / ('_tonerelay_raw' + suffix)
                 for suffix in importlib.machinery.EXTENSION_SUFFIXES]
        found = [p for p in paths if p.is_file() and not p.is_symlink()]
        if (len(found) != 1 or local.is_symlink()
                or not found[0].resolve().is_relative_to(resources.resolve())):
            raise NativeUnavailable('未找到內附的 F 核心')
        return found[0].resolve()
    # Unpackaged source development only.
    spec = importlib.util.find_spec('_tonerelay_raw')
    if spec is None or not isinstance(spec.loader, importlib.machinery.ExtensionFileLoader):
        raise NativeUnavailable('找不到 Native C++ 模組')
    path = Path(spec.origin).resolve()
    if not path.is_file():
        raise NativeUnavailable('找不到 Native C++ 模組')
    return path


def available():
    try:
        _extension()
        return True
    except (NativeUnavailable, ImportError, OSError, ValueError):
        return False


def _trace(text):
    if os.environ.get('TONERELAY_F_TRACE') == '1' and sys.stderr is not None:
        print('[Native-CPU]', text, file=sys.stderr, flush=True)


def _cancel(token):
    if token is not None and (token.is_set() if hasattr(token, 'is_set') else token.cancelled):
        raise CancelledError('已取消試算')


def _resample(pixels, side):
    """Use the same second BOX reduction as F. scene.render already encoded RGB16."""
    if not side or max(pixels.shape[:2]) <= side:
        return pixels
    size = tuple(max(1, round(n * side / max(pixels.shape[:2]))) for n in pixels.shape[:2][::-1])
    planes = [np.asarray(Image.fromarray(pixels[..., c].astype(np.float32)).resize(
        size, Image.Resampling.BOX)) for c in range(3)]
    return np.rint(np.clip(np.stack(planes, -1), 0, 65535)).astype(np.uint16)


def _grid(size, side):
    scale = side / max(size) if side and side < max(size) else 1.
    return [max(1, int(n * scale + .5)) for n in size[::-1]]  # F Grid uses std::lround.


def _receive(read_into, size, side, report):
    sequence = ['boot', 'decode', 'develop', 'render']
    if side:
        sequence.append('diagnostics')
    for expected in sequence + ['pixels']:
        prefix = bytearray(8)
        read_into(prefix)
        magic, count = struct.unpack('!4sI', prefix)
        if magic != b'TRF2' or not 0 < count <= 4096:
            raise ValueError('frame length')
        packet = bytearray(count)
        read_into(packet)
        header = json.loads(packet)
        if not isinstance(header, dict) or header.get('phase') != expected:
            raise ValueError('phase')
        report(expected, header)
    shape = _grid(size, side) + [3]
    mask_shape = _grid(size, 768) if side else None
    if header.get('shape') != shape or header.get('flags') != mask_shape:
        raise ValueError('geometry')
    levels = (header['black'], header['white'])
    if not all(isinstance(v, list) and len(v) == 4 and all(math.isfinite(x) for x in v)
               for v in levels):
        raise ValueError('levels')
    observed = header['observed']
    if side and (not isinstance(observed, int) or not 0 <= observed <= math.prod(size)):
        raise ValueError('count')
    # Allocate from the known sensor dimensions, not arbitrary sizes in the pipe.
    pixels = np.empty(shape, dtype=np.uint16)
    read_into(pixels)
    mask = fraction = None
    if side:
        mask = np.empty(mask_shape, dtype=np.uint8)
        read_into(mask)
        fraction = observed / math.prod(size)
    return pixels, mask, fraction, tuple(levels[0]), tuple(levels[1])


def _command():
    # -I ignores user-site packages, PYTHONPATH and the current working directory.
    # Keep stdout buffered for write-all semantics on large pipe transfers.
    return [sys.executable, '-I', '-B', '-X', 'utf8', '-X', 'faulthandler', str(_WORKER), str(_extension())]


class _WinPipe:
    """Windows select() accepts sockets only. Poll the anonymous pipe for
    progress or EOF; never buffer a 61 MP render in a second Python object."""
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass  # Popen owns the handle.

    def register(self, stream, _events):
        import ctypes as ct
        from ctypes import wintypes as wt
        import msvcrt
        self.peek = ct.WinDLL('kernel32', use_last_error=True).PeekNamedPipe
        self.peek.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD, wt.LPDWORD, wt.LPDWORD, wt.LPDWORD]
        self.peek.restype = wt.BOOL
        self.handle = msvcrt.get_osfhandle(stream.fileno())

    def select(self, timeout):
        import ctypes as ct
        from ctypes import wintypes as wt
        ready = wt.DWORD()
        limit = monotonic() + timeout
        while True:
            if not self.peek(self.handle, None, 0, None, ct.byref(ready), None):
                error = ct.get_last_error()
                if error in (109, 232, 233):  # broken, closing or disconnected
                    return True
                raise ct.WinError(error)
            if ready.value:
                return True
            if monotonic() >= limit:
                return False
            sleep(.001)


def _run(request, size, progress, token, timeout=600):
    """One new interpreter per immutable request. No fork callbacks or image temp files."""
    encoded = json.dumps(request, ensure_ascii=True, allow_nan=False).encode('ascii')
    if len(encoded) > 65536:
        raise NativeUnavailable('RAW 參數過長')
    phase = 'boot'
    deadline = monotonic() + timeout

    def tick():
        _cancel(token)
        if monotonic() >= deadline:
            raise NativeUnavailable(f'F 工作程序逾時：{_PHASES[phase]}')

    def report(name, header):
        nonlocal phase
        phase = name
        extra = f" main_stack={header.get('stack')}" if name == 'boot' else ''
        _trace(f'pid={process.pid} phase={phase}{extra}')
        if progress:
            progress('Native F · ' + _PHASES[phase], 0, 0)

    tick()
    selector = _WinPipe if os.name == 'nt' else selectors.DefaultSelector
    with tempfile.TemporaryFile() as errors, selector() as ready:
        process = subprocess.Popen(_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=errors, bufsize=0, close_fds=True,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        _trace(f'pid={process.pid} phase=spawn')
        try:
            ready.register(process.stdout, selectors.EVENT_READ)

            def read_into(buffer):
                view = memoryview(buffer).cast('B')
                while len(view):
                    tick()
                    if ready.select(.05):
                        n = process.stdout.readinto(view)
                        if not n:
                            raise EOFError('truncated response')
                        view = view[n:]

            try:
                with process.stdin:
                    pending = memoryview(encoded)
                    while len(pending):
                        tick()
                        pending = pending[process.stdin.write(pending):]
                result = _receive(read_into, size, request['side'], report)
                while not ready.select(.05):
                    tick()
                if process.stdout.read(1):
                    raise ValueError('extra data')
                while process.poll() is None:
                    tick()
                    try:
                        process.wait(timeout=.05)
                    except subprocess.TimeoutExpired:
                        continue
                if process.returncode:
                    raise EOFError('unsuccessful worker exit')
                _cancel(token)
                _trace(f'pid={process.pid} phase=complete')
                return result
            except (BrokenPipeError, EOFError, ValueError, KeyError, TypeError, OverflowError) as exc:
                _cancel(token)
                try:
                    code = process.wait(timeout=.3)
                except subprocess.TimeoutExpired:
                    code = None
                reason = '資料不完整' if not code else f'退出碼 {code}'
                if code and code < 0:
                    try:
                        reason = signal.Signals(-code).name
                    except ValueError:
                        pass
                errors.seek(0)
                _trace(f'phase={phase} code={code} stderr=' +
                       errors.read(4096).decode('utf-8', errors='replace'))
                raise NativeUnavailable(f'F 工作程序中斷：{_PHASES[phase]}（{reason}）') from exc
        finally:
            process.stdin.close()
            process.stdout.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1.)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def develop(path, side, options, negative, progress, cancel):
    from .imaging import open_raw, _raw_wb_settings
    if path.suffix.lower() == '.dng' or negative.mode != 'off':
        raise NativeUnavailable('DNG 和底片轉正保留原有的線性顯影流程')
    if options.method not in ('auto', 'edge', 'linear') or options.noise:
        raise NativeUnavailable('此去馬賽克或 CFA 降噪設定須使用 FP32')
    if raw_container.packing(path):         # (3.0.1: its LibRaw cannot unpack them; `raw_unpack` serves the others)
        raise NativeUnavailable('Native F 解不開這種壓縮格式')
    _cancel(cancel)
    while not _SLOT.acquire(timeout=.05):
        _cancel(cancel)
    try:
        _cancel(cancel)
        _trace('phase=studio-metadata')
        if progress:
            progress('Native F · 讀取白平衡', 0, 0)
        with open_raw(path) as probe:
            probe.unpack()
            used = probe.calibrated(path, given=camera_updates.for_photo(path, options)).calibration
            if used.black is not None or used.size is not None or not used.slight and used.matrix is not None:
                # (3.0.1) The core has a LibRaw of its own, without the camera data of `cameras`.
                raise NativeUnavailable('這台相機的色彩、黑位或畫面範圍要另外校正')
            sensor = sensor_info(probe, path)
            wb, gains = _raw_wb_settings(probe, path, options, True)
        if sensor.family not in ('Bayer', 'X-Trans') or not sensor.letters.startswith('RGB'):
            raise NativeUnavailable('此感光元件不適用 Native F')
        if options.wb_kelvin and (wb is None or not wb.adjustable):
            raise NativeUnavailable('無法套用指定色溫，請重設為拍攝白平衡')
        size = sensor.size[::-1] if sensor.orientation & 4 else sensor.size
        if min(size) <= 0 or max(size) > 20000 or math.prod(size) > 120000000:
            raise NativeUnavailable('不支援的尺寸')
        method = 'edge' if options.method == 'auto' else options.method
        request = dict(path=str(path.absolute()), cfa=sensor.family, active=sensor.size,
                       orientation=sensor.orientation, method=method, recovery=float(options.recovery),
                       wb=[float(x) for x in gains] if gains is not None else None,
                       shadows=float(options.shadows), side=min(20000, 2 * int(side)) if side else 0)
        try:
            pixels, mask, fraction, black, white = _run(request, size, progress, cancel)
        except (OSError, ImportError, ValueError, subprocess.SubprocessError) as exc:
            raise NativeUnavailable(f'無法啟動 F 工作程序（{type(exc).__name__}）') from exc
        _cancel(cancel)
        pixels = _resample(pixels, side)
        _cancel(cancel)
        sensor = replace(sensor, black=black, white=white)
        diag = RawDiagnostics(sensor, f'{NAME} · {method}', mask, fraction)
        if progress:
            progress('Native F · 完成', 0, 0)
        return pixels, size, True, diag, wb
    finally:
        _SLOT.release()
