"""Studio 2.4 beta.2: on-disk thumbnail cache, so a folder opened before shows its thumbnails at once.

Entries are small JPEGs keyed by the photo's absolute path, size, modification time and thumbnail side,
so an edited or replaced file is never shown with a stale picture. The cache lives in the app's local
data folder (never next to the photos) and is trimmed to `limit` files, oldest first.

Studio 2.5 (2026-12-24): beside that picture of the file, a photo can have one picture of itself as edited
(`get_look`, `put_look`). It is kept with a digest of the settings it shows, written after the JPEG's end
(decoders stop at the end marker), and is only returned for those settings: one file per photo, replaced at
every edit, never a picture of other settings.

3.2: two frames of a burst can have one size and one time (uncompressed files, the clock of a memory card). When their names
are exchanged, path, size and time are the other one's. The window tells which photos it lists (`listed`); the pictures of
those that share size and time with another of their folder are kept under a part of the file's content in place of its path.
For every other photo the name is what it was, and nothing is read."""
from __future__ import annotations

from hashlib import sha1, sha256
import os
from pathlib import Path
import threading

from io import BytesIO

import numpy as np
from PIL import Image

from .photo_copies import file_of, number_of

VERSION = 1
PART = 1 << 15
LOOK_TAG = b'\nHWLOOK:'


def content_of(path):
    """A name for the content of a file by two small parts of it: the beginning, where cameras write what they count and the
    fraction of the second, and the middle, where the picture is. '' for a file that cannot be read. Not on the interface thread."""
    try:
        with open(path, 'rb') as file:
            begin = file.read(PART)
            middle = file.seek(0, os.SEEK_END) // 2
            file.seek(middle)
            return sha256(begin + b'|' + file.read(PART)).hexdigest()[:32]
    except OSError:
        return ''


class ThumbnailCache:
    def __init__(self, folder, limit=6000):
        self.folder = Path(folder)
        self.limit = limit
        self._lock = threading.Lock()
        self._writes = 0
        self._first, self._shared = {}, set()       # (folder, size, time) -> the photo that had it first; those of several

    def listed(self, signatures):
        """`signatures`: path -> (size, time) of photos the window lists."""
        for path, signature in signatures.items():
            where = os.path.dirname(path), *signature
            if self._first.setdefault(where, path) != path:
                self._shared.add(where)

    def shares(self, path, signature):
        """Whether another photo of its folder has this size and time too: then they do not say which photo it is, `content_of` does."""
        return bool(self._shared) and (os.path.dirname(file_of(path)), *signature) in self._shared

    def _file(self, path, signature, side, kind=''):
        size, mtime = signature
        if kind and (number := number_of(path)):        # (3.2: a virtual copy has a look of its own; the photo is the same)
            kind += f'|copy {number}'
        path = file_of(path)
        if self._shared and (os.path.dirname(path), size, mtime) in self._shared:
            what = content_of(path)
            if not what:
                return None
        else:
            what = Path(path).resolve()
        key = f'{VERSION}|{what}|{size}|{mtime}|{side}{kind}'.encode('utf-8', 'surrogatepass')
        digest = sha1(key).hexdigest()
        return self.folder / digest[:2] / f'{digest}.jpg'

    def get(self, path, signature, side):
        """uint16 RGB (as the thumbnail decoder returns) or None."""
        if signature is None:
            return None
        file = self._file(path, signature, side)
        if file is None:
            return None
        try:
            with Image.open(file) as image:
                return np.asarray(image.convert('RGB')).astype(np.uint16) * 257
        except (OSError, ValueError):
            return None

    def get_look(self, path, signature, side, digest):
        """The photo as edited with the settings of `digest`: uint16 RGB, or None when no picture of exactly
        those settings is kept."""
        if signature is None or not digest:
            return None
        file = self._file(path, signature, side, '|look')
        if file is None:
            return None
        try:
            data = file.read_bytes()
            body, tag, kept = data.rpartition(LOOK_TAG)
            if not tag or kept != digest.encode('ascii'):
                return None
            with Image.open(BytesIO(body)) as image:
                return np.asarray(image.convert('RGB')).astype(np.uint16) * 257
        except (OSError, ValueError):
            return None

    def forget(self, path, signature, side=168):
        """Another photo has this name by now, and the same size and time (3.2, moved_photos.py)."""
        if signature is not None:
            for kind in ('', '|look'):
                file = self._file(path, signature, side, kind)
                if file is None:            # (it cannot be read: nothing is kept of it by its content)
                    continue
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    pass

    def put_look(self, path, signature, side, image, digest):
        if digest:
            self.put(path, signature, side, image, look=digest)

    def put(self, path, signature, side, image, look=None):
        if signature is None or image is None:
            return
        file = self._file(path, signature, side, '|look' if look else '')
        if file is None:
            return
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            pixels = (np.asarray(image) >> 8).astype(np.uint8) if image.dtype == np.uint16 else np.asarray(image)
            temporary = file.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
            Image.fromarray(np.ascontiguousarray(pixels[..., :3])).save(temporary, 'JPEG', quality=88)
            if look:
                with open(temporary, 'ab') as stream:
                    stream.write(LOOK_TAG + look.encode('ascii'))
            os.replace(temporary, file)
        except (OSError, ValueError):
            try:
                temporary.unlink(missing_ok=True)       # a full disk left one of these for every thumbnail
            except (OSError, NameError):
                pass
            return
        with self._lock:
            self._writes += 1
            trim = self._writes % 200 == 0
        if trim:
            self.trim()

    def trim(self):
        try:
            files = sorted(self.folder.glob('*/*.jpg'), key=lambda f: f.stat().st_mtime)
        except OSError:
            return
        for file in files[:max(0, len(files) - self.limit)]:
            try:
                file.unlink()
            except OSError:
                pass
