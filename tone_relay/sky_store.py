"""The sky pictures the user has added for 換天空 (sky.py): a folder of the program's own, `<data>/skies`.

An edit names its sky by the SHA-256 of the file the user chose. The program keeps a copy of the picture (developed, sRGB,
at most `SIDE` px, JPEG 4:4:4) under that name, so the photo stays finished when the file is moved, renamed or deleted, and a
RAW sky looks the same after the RAW develop has changed. When the copy is gone (another computer, a cleaned folder), adding
the same file again brings back every photo that uses it.

    <sha256>.jpg         the picture
    <sha256>.small.jpg   for the list in the panel
    <sha256>.json        its name, where its sky ends, and the SHA-256 of the kept picture: a damaged one is never used"""
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

import cv2
import numpy as np

from .model_store import store
from .sky import SkyEdit, SkyError

SIDE = 6000             # px of the long side that is kept
SMALL = 144
QUALITY = 96
LEAST = 200             # px of the short side: less is no picture of a sky
_LOCK = Lock()
_HELD = []              # [(name of the file, SHA-256 of its bytes, picture)], newest first


@dataclass(frozen=True)
class Kept:
    photo: str
    name: str
    horizon: float
    small: object = None        # uint8 RGB

    def edit(self, **changes):
        return SkyEdit(self.photo, self.name, horizon=self.horizon, **changes)


def folder():
    manager = store()
    return manager.root.parent / 'skies' if manager is not None else None


def missing(name):
    return f'找不到天空照片「{name}」，照片先以原本的天空顯示。把同一個檔案再加入一次就會恢復。'


def _write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _jpeg(picture, quality):
    ok, data = cv2.imencode('.jpg', picture[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, quality,
                                                         cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
    if not ok:
        raise SkyError('無法儲存這張天空照片。')
    return data.tobytes()


def _about(photo):
    """What is written beside a kept picture, or None when it is not whole."""
    where = folder()
    if where is None:
        return None
    try:
        data = json.loads((where / f'{photo}.json').read_text(encoding='utf-8'))
        horizon = float(data['horizon'])
        if not .05 <= horizon <= 1 or len(data['kept']) != 64 or not (where / f'{photo}.jpg').is_file():
            return None
        return {'name': str(data['name'])[:200], 'horizon': horizon, 'kept': data['kept']}
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return None


def horizon_of(share):
    """Down to where a picture is sky, as a fraction of its height; `share`: its sky, 0..1. What lies below is not used."""
    rows = share.mean(1)
    clear = np.flatnonzero(rows < .93)
    end = (clear[0] if len(clear) else len(rows)) / len(rows)
    if end < .3:                            # (a branch or a roof high up: most of the sky is worth more than none of the branch)
        clear = np.flatnonzero(rows < .6)
        end = (clear[0] if len(clear) else len(rows)) / len(rows)
    return float(np.clip(end if end >= .15 else 1., .05, 1.))


def add(path, progress=None):
    """Keep the picture of a file (anything the program opens) and return it as `Kept`. Not on the interface thread."""
    from .imaging import load_photo, resize_photo
    from . import ai_masks, scene
    path = Path(path)
    where = folder()
    if where is None:
        raise SkyError('無法儲存這張天空照片。')
    if progress:
        progress('正在加入天空照片…')
    with path.open('rb') as file:
        photo = file_digest(file, 'sha256').hexdigest()
    about = _about(photo)
    if about is None or not _whole(photo, about):
        image = load_photo(path, SIDE).image
        if min(image.shape[:2]) < LEAST:
            raise SkyError('這張照片太小，不能當天空。')
        horizon = 1.
        if scene.model_file() is not None:
            small = resize_photo(image, 1024)
            try:
                scores = scene.analyze(small)
                horizon = horizon_of(cv2.GaussianBlur(scene.share(scores, 'sky'), (0, 0), .8))
            except Exception as error:              # noqa: BLE001 - the whole picture is then taken for sky
                ai_masks._LOG.warning('Where the sky of %s ends is not known: %s', path.name, error)
        picture = np.uint8((image.astype(np.uint32) + 128) // 257)
        data = _jpeg(picture, QUALITY)
        _write(where / f'{photo}.jpg', data)
        _write(where / f'{photo}.small.jpg', _jpeg(_reduced(picture, SMALL), 88))
        about = {'name': path.name, 'horizon': round(horizon, 4), 'kept': sha256(data).hexdigest()}
        _write(where / f'{photo}.json', json.dumps(about, ensure_ascii=False).encode('utf-8'))
        with _LOCK:
            _HELD[:] = [item for item in _HELD if item[0] != photo]
    return Kept(photo, about['name'], about['horizon'], _small(photo))


def _reduced(picture, side):
    k = side / max(picture.shape[:2])
    return cv2.resize(picture, (max(1, round(picture.shape[1] * k)), max(1, round(picture.shape[0] * k))), interpolation=cv2.INTER_AREA)


def _whole(photo, about):
    try:
        with (folder() / f'{photo}.jpg').open('rb') as file:
            return file_digest(file, 'sha256').hexdigest() == about['kept']
    except OSError:
        return False


def _picture(path):
    try:
        data = np.fromfile(path, np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except (OSError, cv2.error):
        return None
    return None if image is None else np.ascontiguousarray(image[..., ::-1])


def _small(photo):
    return _picture(folder() / f'{photo}.small.jpg')


def listed():
    """Every kept sky, the one added last first. Not on the interface thread."""
    where = folder()
    if where is None or not where.is_dir():
        return ()
    names = [path for path in where.glob('*.json') if len(path.stem) == 64]
    names.sort(key=lambda path: (-path.stat().st_mtime, path.name))
    found = ((path.stem, _about(path.stem)) for path in names)
    return tuple(Kept(photo, about['name'], about['horizon'], _small(photo)) for photo, about in found if about is not None)


def load(edit):
    """The picture of an edit, uint8 RGB. Raises SkyError when the program does not have it, or not whole."""
    about = _about(edit.photo)
    with _LOCK:
        for index, (photo, kept, picture) in enumerate(_HELD):
            if photo == edit.photo and about is not None and kept == about['kept']:
                _HELD.insert(0, _HELD.pop(index))
                return picture
        picture = None
        if about is not None:
            try:
                data = (folder() / f'{edit.photo}.jpg').read_bytes()
            except OSError:
                data = b''
            if sha256(data).hexdigest() == about['kept']:
                picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if picture is None:
            raise SkyError(missing(edit.name or edit.photo[:8]))
        picture = np.ascontiguousarray(picture[..., ::-1])
        picture.flags.writeable = False
        _HELD.insert(0, (edit.photo, about['kept'], picture))
        del _HELD[1:]                       # (72 MB: what a photo on screen shows is held by its sky.Plan)
        return picture
