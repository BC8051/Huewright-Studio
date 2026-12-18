"""Studio 2.4 beta.2: on-disk thumbnail cache, so a folder opened before shows its thumbnails at once.

Entries are small JPEGs keyed by the photo's absolute path, size, modification time and thumbnail side,
so an edited or replaced file is never shown with a stale picture. The cache lives in the app's local
data folder (never next to the photos) and is trimmed to `limit` files, oldest first."""
from __future__ import annotations

from hashlib import sha1
import os
from pathlib import Path
import threading

import numpy as np
from PIL import Image

VERSION = 1


class ThumbnailCache:
    def __init__(self, folder, limit=6000):
        self.folder = Path(folder)
        self.limit = limit
        self._lock = threading.Lock()
        self._writes = 0

    def _file(self, path, signature, side):
        size, mtime = signature
        key = f'{VERSION}|{Path(path).resolve()}|{size}|{mtime}|{side}'.encode('utf-8', 'surrogatepass')
        digest = sha1(key).hexdigest()
        return self.folder / digest[:2] / f'{digest}.jpg'

    def get(self, path, signature, side):
        """uint16 RGB (as the thumbnail decoder returns) or None."""
        if signature is None:
            return None
        file = self._file(path, signature, side)
        try:
            with Image.open(file) as image:
                return np.asarray(image.convert('RGB')).astype(np.uint16) * 257
        except (OSError, ValueError):
            return None

    def put(self, path, signature, side, image):
        if signature is None or image is None:
            return
        file = self._file(path, signature, side)
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            pixels = (np.asarray(image) >> 8).astype(np.uint8) if image.dtype == np.uint16 else np.asarray(image)
            temporary = file.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
            Image.fromarray(np.ascontiguousarray(pixels[..., :3])).save(temporary, 'JPEG', quality=88)
            os.replace(temporary, file)
        except (OSError, ValueError):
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
