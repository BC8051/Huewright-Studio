"""Versioned local inference assets and read-only packaged model weights."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import file_digest
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from threading import RLock
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str
    url: str


@dataclass(frozen=True)
class ModelVersion:
    family: str
    version: str
    label: str
    files: tuple[ModelFile, ...]
    license: str
    source: str
    memory_mib: int
    bundled: str | None = None

    @property
    def size(self):
        return sum(file.size for file in self.files)


_DEPTH = 'https://huggingface.co/onnx-community/depth-anything-v2-small-ONNX'
_REV = 'c3b67641fd837b2368757101311e5d21e511441e'


def _depth_file(name, size, sha256):
    return ModelFile(name, size, sha256, f'{_DEPTH}/resolve/{_REV}/onnx/{name}')


DEPTH_FP32 = ModelVersion(
    'depth', 'fp32-c3b67641', 'Depth Anything V2 Small · 標準 FP32', (
        _depth_file('model.onnx', 127382, '345f249eda90f33e0548890f2fe1e89662c1dbb5a8b7c10a50492558f65e85a3'),
        _depth_file('model.onnx_data', 98798080, 'c4fba31e921953367d8c5348b92296b2bf41f9cef9745ffaca01e2b1653e6d08'),
    ), 'Apache-2.0', _DEPTH, 768,
)
DEPTH_Q4 = ModelVersion(
    'depth', 'q4-c3b67641', 'Depth Anything V2 Small · 輕量 Q4', (
        _depth_file('model_q4.onnx', 159342, '240aa10a7691795f238550b76ca45388c60f8509a449df83742924fba613a2d6'),
        _depth_file('model_q4.onnx_data', 27466240, 'c85da8524066a1f7e8fdfe33501688d1b7226284b362ce22c00e650a6a51d652'),
    ), 'Apache-2.0', _DEPTH, 576,
)
SUBJECT = ModelVersion(
    'subject', 'u2netp-309c8469', 'U²-Net-P · 主體與背景', (
        ModelFile('u2netp.onnx', 4574861, '309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8',
                  'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx'),
    ), 'Apache-2.0', 'https://github.com/xuebinqin/U-2-Net', 256, 'u2netp.onnx',
)
_LAMA = 'https://huggingface.co/Carve/LaMa-ONNX'
_LAMA_REV = 'c3c0c9e468934d62e79c329e35d82dd09ff8c444'
LAMA_FP32 = ModelVersion(
    'inpaint', 'lama-fp32-c3c0c9e4', 'LaMa FP32 · 高精度補景', (
        ModelFile('lama_fp32.onnx', 208044816, '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6',
                  f'{_LAMA}/resolve/{_LAMA_REV}/lama_fp32.onnx'),
    ), 'Apache-2.0', _LAMA, 3072,
)
LAMA_COMPACT = ModelVersion(
    'inpaint', 'lama-compact-96846d47', 'LaMa · 輕量權重', (
        ModelFile('lama.onnx', 106284165, '96846d47991a2746aba6a0afa61cd3e48fda55dcf55d756ce2f186cdc5902607', ''),
    ), 'Apache-2.0', _LAMA, 3072, 'lama.onnx',
)
REGISTRY = (DEPTH_FP32, DEPTH_Q4, LAMA_FP32, LAMA_COMPACT, SUBJECT)
FULL_PACKAGE_MODELS = (DEPTH_FP32, DEPTH_Q4, LAMA_FP32)
_REGISTRY = {(item.family, item.version): item for item in REGISTRY}
_ASSETS = Path(__file__).with_name('assets')
_LOCK = RLock()
_STORE = None


class DownloadPaused(Exception):
    pass


class _HTTPSOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != 'https':
            raise OSError('模型下載需要 HTTPS')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@lru_cache(maxsize=48)
def _digest(path, size, modified, changed):
    with path.open('rb') as file:
        return file_digest(file, 'sha256').hexdigest()


def _verify(path, part):
    try:
        stamp = path.stat()
        return stamp.st_size == part.size and _digest(path, stamp.st_size, stamp.st_mtime_ns,
                                                     stamp.st_ctime_ns) == part.sha256
    except OSError:
        return False


def configure_store(root):
    global _STORE
    _STORE = ModelStore(root)
    return _STORE


def store():
    return _STORE


class ModelStore:
    def __init__(self, root, *, assets=_ASSETS):
        self.root = Path(root)
        self.assets = Path(assets)

    @contextmanager
    def _mutation(self):
        with _LOCK:
            self.root.mkdir(parents=True, exist_ok=True)
            with (self.root / '.lock').open('a+b') as file:
                if os.name == 'nt':
                    import msvcrt
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                    try:
                        yield
                    finally:
                        file.seek(0)
                        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    try:
                        yield
                    finally:
                        fcntl.flock(file.fileno(), fcntl.LOCK_UN)

    def directory(self, model):
        registered = _REGISTRY.get((model.family, model.version))
        if registered is not model:
            raise ValueError('此模型不在相容性清單內')
        return self.root / model.family / model.version

    def installed(self, model):
        folder = self.directory(model)
        return all(_verify(folder / file.name, file) for file in model.files)

    def _read_state(self, family):
        if not any(item.family == family for item in REGISTRY):
            raise ValueError('未知模型')
        try:
            value = json.loads((self.root / family / 'active.json').read_text(encoding='utf-8'))
            return value if isinstance(value, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    def bundled_directory(self, model):
        folder = self.assets if model.bundled else self.assets / 'models' / model.family / model.version
        return folder if all(_verify(folder / file.name, file) for file in model.files) else None

    def location(self, model):
        return self.directory(model) if self.installed(model) else self.bundled_directory(model)

    def default(self, family):
        return next((item for item in REGISTRY
                     if item.family == family and self.bundled_directory(item) is not None), None)

    def active(self, family):
        model = _REGISTRY.get((family, self._read_state(family).get('current')))
        return model if model is not None and self.location(model) is not None else self.default(family)

    def model_path(self, family):
        model = self.active(family)
        if model is not None:
            folder = self.location(model)
            if folder is not None:
                return folder / model.files[0].name
        return None

    def _write_state(self, family, current, previous):
        folder = self.root / family
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile('w', encoding='utf-8', dir=folder, delete=False) as file:
            temporary = Path(file.name)
            json.dump({'current': current, 'previous': previous}, file)
            file.flush()
            os.fsync(file.fileno())
        try:
            temporary.replace(folder / 'active.json')
        finally:
            temporary.unlink(missing_ok=True)

    def can_rollback(self, family):
        model = _REGISTRY.get((family, self._read_state(family).get('previous')))
        return model is not None and self.location(model) is not None

    def rollback(self, family):
        with self._mutation():
            old = self._read_state(family)
            model = _REGISTRY.get((family, old.get('previous')))
            if model is None or self.location(model) is None:
                raise ValueError('上一個模型版本尚未安裝')
            self._write_state(family, model.version, old.get('current'))

    def _activate(self, model):
        if self.location(model) is None:
            raise ValueError('模型未安裝或完整性校驗失敗')
        old = self._read_state(model.family)
        if old.get('current') != model.version:
            previous = old.get('current')
            if previous is None:
                default = self.default(model.family)
                previous = default.version if default is not None and default is not model else None
            self._write_state(model.family, model.version, previous)

    def activate(self, model):
        with self._mutation():
            self._activate(model)

    def deactivate(self, family):
        """Return to the built-in path without deleting downloaded weights."""
        with self._mutation():
            prior = self._read_state(family)
            if prior.get('current') is not None:
                self._write_state(family, None, prior['current'])

    def remove(self, model):
        with self._mutation():
            current = self._read_state(model.family)
            if current.get('current') == model.version:
                previous = _REGISTRY.get((model.family, current.get('previous')))
                restore = previous.version if previous is not None and self.location(previous) is not None else None
                self._write_state(model.family, restore, None)
            folder = self.directory(model)
            for part in model.files:
                (folder / part.name).unlink(missing_ok=True)
                (folder / (part.name + '.part')).unlink(missing_ok=True)

    def install(self, model, *, source=None, progress=lambda *_: None, cancelled=lambda: False):
        with self._mutation():
            folder = self.directory(model)
            folder.mkdir(parents=True, exist_ok=True)
            complete = 0
            for part in model.files:
                if cancelled():
                    raise DownloadPaused()
                destination = folder / part.name
                if not _verify(destination, part):
                    temporary = destination.with_suffix(destination.suffix + '.part')
                    if source is None:
                        self._download(part, temporary, lambda chunk: progress(complete + chunk, model.size),
                                       cancelled)
                    else:
                        original = Path(source) / part.name
                        if not _verify(original, part):
                            raise ValueError(f'{part.name} 的大小或 SHA-256 校驗不符')
                        if original.resolve() != destination.resolve():
                            shutil.copyfile(original, temporary)
                    if not _verify(temporary, part):
                        temporary.unlink(missing_ok=True)
                        raise ValueError(f'{part.name} 的 SHA-256 校驗不符')
                    temporary.replace(destination)
                complete += part.size
                progress(complete, model.size)
            self._activate(model)

    @staticmethod
    def _download(part, temporary, progress, cancelled):
        if urlsplit(part.url).scheme != 'https':
            raise ValueError('模型來源需要 HTTPS')
        offset = temporary.stat().st_size if temporary.is_file() else 0
        if offset >= part.size:
            if _verify(temporary, part):
                return
            offset = 0
        headers = {'Accept-Encoding': 'identity', 'User-Agent': 'ToneRelay-ModelCenter/2'}
        if offset:
            headers['Range'] = f'bytes={offset}-'
        opener = build_opener(_HTTPSOnly())
        with opener.open(Request(part.url, headers=headers), timeout=18) as response:
            if response.status == 206:
                match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                if not match or tuple(map(int, match.groups())) != (offset, part.size - 1, part.size):
                    raise OSError('模型伺服器回傳的續傳範圍不符')
            elif response.status == 200:
                offset = 0
            else:
                raise OSError(f'模型下載失敗（HTTP {response.status}）')
            with temporary.open('ab' if offset else 'wb') as out:
                progress(offset)
                while True:
                    if cancelled():
                        raise DownloadPaused()
                    block = response.read(256 * 1024)
                    if not block:
                        break
                    offset += len(block)
                    if offset > part.size:
                        raise OSError('模型檔案超出預期大小')
                    out.write(block)
                    progress(offset)
        if offset != part.size:
            raise OSError('模型下載中斷，可繼續下載')
