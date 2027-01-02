"""Versioned local inference assets and read-only packaged model weights."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import file_digest
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile
from threading import RLock
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str
    url: str
    # The publisher offers the file inside a ZIP archive at `url`: the file's path in it, and the archive's own
    # size and digest (checked before anything is read from it).
    member: str = ''
    archive_size: int = 0
    archive_sha256: str = ''

    @property
    def transfer(self):
        """What `url` delivers, as a file of its own."""
        return self if not self.member else ModelFile(self.name + '.zip', self.archive_size, self.archive_sha256, self.url)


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
    paper: str | None = None
    # Weights under terms the user has to read and accept before Huewright downloads them; never in a package.
    consent: bool = False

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
    ), 'Apache-2.0', _DEPTH, 768, paper='https://arxiv.org/abs/2406.09414',
)
DEPTH_Q4 = ModelVersion(
    'depth', 'q4-c3b67641', 'Depth Anything V2 Small · 輕量 Q4', (
        _depth_file('model_q4.onnx', 159342, '240aa10a7691795f238550b76ca45388c60f8509a449df83742924fba613a2d6'),
        _depth_file('model_q4.onnx_data', 27466240, 'c85da8524066a1f7e8fdfe33501688d1b7226284b362ce22c00e650a6a51d652'),
    ), 'Apache-2.0', _DEPTH, 576, paper='https://arxiv.org/abs/2406.09414',
)
SUBJECT = ModelVersion(
    'subject', 'u2netp-309c8469', 'U²-Net-P · 主體與背景', (
        ModelFile('u2netp.onnx', 4574861, '309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8',
                  'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx'),
    ), 'Apache-2.0', 'https://github.com/xuebinqin/U-2-Net', 256, 'u2netp.onnx', paper='https://arxiv.org/abs/2005.09007',
)
_LAMA = 'https://huggingface.co/Carve/LaMa-ONNX'
_LAMA_REV = 'c3c0c9e468934d62e79c329e35d82dd09ff8c444'
LAMA_FP32 = ModelVersion(
    'inpaint', 'lama-fp32-c3c0c9e4', 'LaMa FP32 · 高精度補景', (
        ModelFile('lama_fp32.onnx', 208044816, '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6',
                  f'{_LAMA}/resolve/{_LAMA_REV}/lama_fp32.onnx'),
    ), 'Apache-2.0', _LAMA, 3072, paper='https://arxiv.org/abs/2109.07161',
)
LAMA_COMPACT = ModelVersion(
    'inpaint', 'lama-compact-96846d47', 'LaMa · 輕量權重', (
        ModelFile('lama.onnx', 106284165, '96846d47991a2746aba6a0afa61cd3e48fda55dcf55d756ce2f186cdc5902607', ''),
    ), 'Apache-2.0', _LAMA, 3072, 'lama.onnx', paper='https://arxiv.org/abs/2109.07161',
)
_BIREFNET = 'https://huggingface.co/CoderViking/birefnet-lite-onnx'
_BIREFNET_REV = 'dc06453148f01ef4131f17e9b791345e32e8ee78'
BIREFNET = ModelVersion(
    'subject', 'birefnet-lite-dc064531', 'BiRefNet Lite · 精細主體', (
        ModelFile('birefnet-lite-1024.onnx', 199681624,
                  '50a57872cc739192446da2a934159f957c81af8b5a161dfda8e3daa51660ca67',
                  f'{_BIREFNET}/resolve/{_BIREFNET_REV}/birefnet-lite-1024.onnx'),
    ), 'MIT', _BIREFNET, 4096, paper='https://arxiv.org/abs/2401.03407',
)
_MODNET = 'https://huggingface.co/Xenova/modnet'
_MODNET_REV = 'fa2fa546052fba4c08921230a26cc69a333fca12'
MODNET = ModelVersion(
    'portrait_alpha', 'modnet-fp32-fa2fa546', 'MODNet · 人像透明度 FP32（實驗性）', (
        ModelFile('model.onnx', 25888640,
                  '07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9',
                  f'{_MODNET}/resolve/{_MODNET_REV}/onnx/model.onnx'),
    ), 'Apache-2.0', _MODNET, 1024, paper='https://arxiv.org/abs/2011.11961',
)
RAWNIND = ModelVersion(
    'raw_denoise', 'rawnind-linear-df957efa', 'RawNIND UtNet2 · RAW 降噪（保留細節）', (
        ModelFile('model_linear.onnx', 31053823,
                  'df957efadcc152c007d5d3b0917bdff9e41c0d4a0efe56584ef30b36393cd181',
                  'https://github.com/darktable-org/darktable-ai/releases/download/release-5.6.0/rawdenoise-nind.dtmodel',
                  'rawdenoise-nind/model_linear.onnx', 57700134, 'd71b5f1e727c85a359e6f74dca9e2016c9d8fc3e2f7ac3e9b347d80ceca969af'),
    ), 'GPL-3.0', 'https://github.com/trougnouf/rawnind_jddc', 1024, paper='https://arxiv.org/abs/2501.08924',
    consent=True,
)
_EOMT = 'https://huggingface.co/tue-mps/coco_panoptic_eomt_small_640_2x'
_EOMT_REV = '10f5326794a8ce7e0e975791033ae1c13aec3767'
# The authors' own weights; the graph that reads them is in the program (scene.py).
SCENE = ModelVersion(
    'scene', 'eomt-small-10f53267', 'EoMT Small · 人物、天空與場景', (
        ModelFile('model.safetensors', 95927796, '516b0b23acace639cc27739593881dda1c0010b3bec06aae138b615717fb8855',
                  f'{_EOMT}/resolve/{_EOMT_REV}/model.safetensors'),
    ), 'MIT', _EOMT, 768, paper='https://arxiv.org/abs/2503.19108',
)
_MOBILESAM = 'https://huggingface.co/Acly/MobileSAM'
_MOBILESAM_REV = '0d3b403339b4674a82493d5e97964dd78089ddc8'
# 3.3: a thing selected with a stroke or a rectangle (object_select.py). Never in a package: the model library offers it.
# The encoder first: `model_path` gives it. Both files agree with an export of our own from the authors' checkpoint
# (docs/studio/OBJECT-3.3.md).
OBJECT = ModelVersion(
    'object', 'mobilesam-0d3b4033', 'MobileSAM · 物件選取', (
        ModelFile('mobile_sam_image_encoder.onnx', 28157093,
                  '580f5fb648ea1062c0aabc26217aed56921985f03f0cbbd852bba81d760cc749',
                  f'{_MOBILESAM}/resolve/{_MOBILESAM_REV}/mobile_sam_image_encoder.onnx'),
        ModelFile('sam_mask_decoder_multi.onnx', 16496559,
                  '8976b90a87ba50a6a72217a5ff994f7d25ce16f2229fcc1ed259e1294c622ffe',
                  f'{_MOBILESAM}/resolve/{_MOBILESAM_REV}/sam_mask_decoder_multi.onnx'),
    ), 'Apache-2.0', _MOBILESAM, 768, paper='https://arxiv.org/abs/2306.14289',
)
REGISTRY = (DEPTH_FP32, DEPTH_Q4, LAMA_FP32, LAMA_COMPACT, SUBJECT, BIREFNET, SCENE, MODNET, RAWNIND, OBJECT)
FULL_PACKAGE_MODELS = (DEPTH_FP32, DEPTH_Q4, LAMA_FP32, BIREFNET, SCENE)
QUALITY_PROFILES = {
    'lite': ('Lite', DEPTH_Q4, SUBJECT, LAMA_COMPACT),
    'balanced': ('Balanced', DEPTH_FP32, SUBJECT, LAMA_FP32),
    'professional': ('Professional', DEPTH_FP32, BIREFNET, LAMA_COMPACT),
    'maximum': ('Maximum Quality', DEPTH_FP32, BIREFNET, LAMA_FP32),
}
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


def _registered_version(family, version):
    return _REGISTRY.get((family, version)) if isinstance(version, str) else None


@lru_cache(maxsize=1)
def physical_memory_mib():
    """Return installed RAM. The selection budget also reserves RAM for editing."""
    try:
        if os.name == 'nt':
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [('length', ctypes.c_uint32), ('load', ctypes.c_uint32),
                            ('physical', ctypes.c_uint64), ('remaining', ctypes.c_uint64),
                            ('pagefile', ctypes.c_uint64), ('free_pagefile', ctypes.c_uint64),
                            ('virtual', ctypes.c_uint64), ('free_virtual', ctypes.c_uint64),
                            ('extended_virtual', ctypes.c_uint64)]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.physical // 2**20
        elif sys.platform == 'darwin':
            return int(subprocess.check_output(
                ('/usr/sbin/sysctl', '-n', 'hw.memsize'), timeout=2,
            )) // 2**20
        else:
            return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // 2**20
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass
    return None


def _read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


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

    def quality_profile(self):
        mode = _read_json(self.root / 'quality.json').get('profile')
        return mode if isinstance(mode, str) and mode in QUALITY_PROFILES else 'balanced'

    def set_quality_profile(self, mode):
        if mode not in QUALITY_PROFILES:
            raise ValueError('未知模型品質')
        with self._mutation():
            _write_json(self.root / 'quality.json', {'profile': mode})

    def model_fits(self, model):
        if model is not BIREFNET:
            return True
        memory = physical_memory_mib()
        return memory is not None and model.memory_mib + 2048 <= memory

    def record_benchmark(self, model, provider, shape, first, repeat):
        if not all(math.isfinite(t) and t >= 0 for t in (first, repeat)):
            raise ValueError('模型效能紀錄無效')
        path = self.root / 'benchmarks.json'
        with self._mutation():
            data = _read_json(path)
            data[f'{model.family}/{model.version}'] = {
                'utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'provider': provider,
                'height': int(shape[0]),
                'width': int(shape[1]),
                'first_seconds': float(first),
                'repeat_seconds': float(repeat),
            }
            _write_json(path, data)

    def last_benchmark(self, model):
        result = _read_json(self.root / 'benchmarks.json').get(f'{model.family}/{model.version}')
        if not isinstance(result, dict):
            return None
        required = {'utc': str, 'provider': str, 'height': int, 'width': int,
                    'first_seconds': float, 'repeat_seconds': float}
        if not all(isinstance(result.get(key), kind) for key, kind in required.items()):
            return None
        return result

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
        return _read_json(self.root / family / 'active.json')

    def bundled_directory(self, model):
        folder = self.assets if model.bundled else self.assets / 'models' / model.family / model.version
        return folder if all(_verify(folder / file.name, file) for file in model.files) else None

    def location(self, model):
        return self.directory(model) if self.installed(model) else self.bundled_directory(model)

    def lost(self, model):
        """Whether a model that this computer had is damaged or gone: it is the one chosen, or its folder is still
        there (every package has the folder of each model it carries), and no whole file is. A model that was never
        here is not lost."""
        if self.location(model) is not None:
            return False
        folders = [self.directory(model)]
        if not model.bundled:
            folders.append(self.assets / 'models' / model.family / model.version)
        return self._read_state(model.family).get('current') == model.version or any(f.is_dir() for f in folders)

    def default(self, family):
        _, *preferred = QUALITY_PROFILES[self.quality_profile()]
        choices = [item for item in preferred if item.family == family]
        if family == 'depth':
            choices.extend(item for item in (DEPTH_Q4, DEPTH_FP32) if item not in choices)
        elif family == 'inpaint':
            choices.extend(item for item in (LAMA_COMPACT, LAMA_FP32) if item not in choices)
        elif family == 'subject':
            # 2.8: the fine network whenever it is there and fits. Until then the default quality profile chose
            # U²-Net-P (320 px) although every package carries BiRefNet Lite.
            if self.quality_profile() != 'lite':
                choices.insert(0, BIREFNET)
            choices.append(SUBJECT)
        elif family == 'scene':
            choices.append(SCENE)
        elif family == 'object':
            choices.append(OBJECT)
        return next((item for item in choices if self.model_fits(item)
                     and (self.bundled_directory(item) or item in (BIREFNET, SCENE, OBJECT) and self.installed(item))), None)

    def active(self, family):
        model = _registered_version(family, self._read_state(family).get('current'))
        return model if model is not None and self.location(model) is not None else self.default(family)

    def model_path(self, family):
        model = self.active(family)
        if model is not None:
            folder = self.location(model)
            if folder is not None:
                return folder / model.files[0].name
        return None

    def _write_state(self, family, current, previous):
        _write_json(self.root / family / 'active.json', {'current': current, 'previous': previous})

    def can_rollback(self, family):
        model = _registered_version(family, self._read_state(family).get('previous'))
        return model is not None and self.location(model) is not None

    def rollback(self, family):
        with self._mutation():
            old = self._read_state(family)
            model = _registered_version(family, old.get('previous'))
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
                previous = _registered_version(model.family, current.get('previous'))
                restore = previous.version if previous is not None and self.location(previous) is not None else None
                self._write_state(model.family, restore, None)
            folder = self.directory(model)
            for part in model.files:
                (folder / part.name).unlink(missing_ok=True)
                (folder / (part.name + '.part')).unlink(missing_ok=True)
                (folder / (part.name + '.zip.part')).unlink(missing_ok=True)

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
                    if source is None and part.member:
                        self._download_member(part, temporary, lambda share: progress(
                            complete + round(share * part.size), model.size), cancelled)
                    elif source is None:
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

    @classmethod
    def _download_member(cls, part, temporary, progress, cancelled):
        """Fetch the publisher's archive, check it, and take the one file out of it."""
        archive = part.transfer
        packed = temporary.with_name(archive.name + '.part')
        cls._download(archive, packed, lambda chunk: progress(chunk / archive.size), cancelled)
        if not _verify(packed, archive):
            packed.unlink(missing_ok=True)
            raise ValueError(f'{part.name} 的 SHA-256 校驗不符')
        try:
            with ZipFile(packed) as source:
                if source.getinfo(part.member).file_size != part.size:
                    raise ValueError(f'{part.name} 的大小或 SHA-256 校驗不符')
                with source.open(part.member) as stream, temporary.open('wb') as out:
                    shutil.copyfileobj(stream, out, 1 << 20)
        except (BadZipFile, KeyError) as error:
            raise ValueError(f'{part.name} 的大小或 SHA-256 校驗不符') from error
        finally:
            packed.unlink(missing_ok=True)

    @staticmethod
    def _download(part, temporary, progress, cancelled):
        if urlsplit(part.url).scheme != 'https':
            raise ValueError('模型來源需要 HTTPS')
        offset = temporary.stat().st_size if temporary.is_file() else 0
        if offset >= part.size:
            if _verify(temporary, part):
                return
            offset = 0
        headers = {'Accept-Encoding': 'identity', 'User-Agent': 'Huewright-ModelCenter/2'}
        if offset:
            headers['Range'] = f'bytes={offset}-'
        opener = build_opener(_HTTPSOnly())
        with opener.open(Request(part.url, headers=headers), timeout=18) as response:
            if response.status == 206:
                match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                if not match or tuple(map(int, match.groups())) != (offset, part.size - 1, part.size):
                    raise OSError('模型伺服器回傳的續傳範圍不符')
            elif response.status == 200:
                # A network that wants a login answers with its own page. Kept as the start of the file, it spoiled the
                # download that later went on after it: found only by the digest, hundreds of megabytes on.
                length = response.headers.get('Content-Length', '')
                kind = response.headers.get('Content-Type', '').lower()
                if (length.isdecimal() and int(length) != part.size) or kind.startswith('text/html'):
                    raise OSError('下載到的不是模型檔案。這個網路可能需要先在瀏覽器登入。')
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
