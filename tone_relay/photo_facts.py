"""What the files say about how photos were taken, read once and kept (3.2): for filtering and sorting
(photo_filter.py, docs/studio/FILTER-SORT-3.2.md).

`capture_info` reads one file in about a millisecond. A folder has thousands, and one on a network drive takes its time for
each: so what was read is kept in a small database of its own beside the thumbnails, by path, size and time. It is worth
nothing that the photos do not give again, and never part of the catalog of the edits. No Qt here.
"""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from threading import Lock
from time import time
from typing import NamedTuple

from . import capture_info
from .edit_state import same_file

# Raise it when `Facts` or what is taken from a reading changes; what was kept is then read again. A reader that counts its
# own versions is followed by itself.
READER = 1000 + getattr(capture_info, 'VERSION', 0)


class Facts(NamedTuple):
    """Of one photo; None is what the file does not say. `taken`: 'YYYY-MM-DDTHH:MM:SS.ffffff' of the camera's clock, which sorts
    as text."""
    camera: str | None = None
    lens: str | None = None
    iso: int | None = None
    focal: float | None = None
    taken: str | None = None

    @property
    def day(self):
        return self.taken[:10] if self.taken else None


FIXED = '(fixed)'                       # `Facts.lens` of a camera whose lens does not come off and has no name in the file

try:                                    # 3.2: several versions of one photo (photo_copies.py)
    from .photo_copies import file_of, number_of
except ImportError:
    def file_of(path):
        """The file a photo of the list is a version of."""
        return path

    def number_of(path):
        """Which version of its file a photo of the list is: 0 is the photo itself."""
        return 0


def read(path):
    """`Facts` of a file. Never raises; reads the file, so not on the interface thread."""
    info = capture_info.read(path)
    return Facts(info.camera, info.lens or (FIXED if info.fixed_lens else None), info.iso, info.focal,
                 info.taken.isoformat(timespec='microseconds') if info.taken is not None else None)


def _key(path):
    # (a name with bytes that are no UTF-8, or half a character from Windows, as `sidecar._key` writes it)
    return str(path).encode('utf-8', 'backslashreplace').decode('utf-8')


class FactStore:
    """The database. A file that is damaged is put aside and begun anew, one that is held by another program or cannot be
    written is passed over: the photos are then read again. Nothing here raises, and any thread may ask."""
    LIMIT = 200_000                     # photos that are kept; those read longest ago go first
    WAIT = .3                           # seconds for another program that writes at this moment
    NAME = 'facts.sqlite3'
    FIELDS = 'camera, lens, iso, focal, taken'

    def __init__(self, folder):
        self.file = Path(folder) / self.NAME
        self._lock, self._ready, self._writes = Lock(), False, 0

    def _connect(self):
        db = sqlite3.connect(self.file, timeout=self.WAIT, isolation_level=None)
        try:
            db.execute('PRAGMA synchronous=OFF')
            if not self._ready:
                db.execute('CREATE TABLE IF NOT EXISTS facts (path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER,'
                           ' reader INTEGER, camera TEXT, lens TEXT, iso INTEGER, focal REAL, taken TEXT, used REAL)'
                           ' WITHOUT ROWID')
                self._ready = True
            return db
        except BaseException:
            db.close()
            raise

    def _do(self, what, default):
        """`what(db)`, or the default when the database cannot be used now."""
        with self._lock:
            for again in (False, True):
                try:
                    self.file.parent.mkdir(parents=True, exist_ok=True)
                    with closing(self._connect()) as db:
                        return what(db)
                except (sqlite3.OperationalError, sqlite3.InterfaceError, sqlite3.ProgrammingError) as error:
                    if again or 'no such' not in str(error) and 'column' not in str(error):
                        return default          # locked, a full disk, a folder that cannot be written
                except sqlite3.DatabaseError:
                    if again:
                        return default
                except (OSError, ValueError, TypeError, OverflowError):
                    return default
                self._ready = False             # damaged, or another table under that name: put aside, once
                try:
                    os.replace(self.file, self.file.with_suffix('.damaged'))
                except OSError:
                    return default
        return default

    def recall(self, signatures):
        """{path: `Facts`} of those of `signatures` (path -> `edit_state.file_signature`) that are kept and still hold."""
        paths = {_key(path): path for path in signatures}
        names = list(paths)

        def ask(db):
            found = {}
            for start in range(0, len(names), 500):
                part = names[start:start + 500]
                for key, size, mtime, *values in db.execute(
                        f'SELECT path, size, mtime, {self.FIELDS} FROM facts WHERE reader = ? AND path IN '
                        f'({",".join("?" * len(part))})', (READER, *part)):
                    if same_file((size, mtime), signatures[paths[key]]):
                        found[paths[key]] = Facts(*values)
            return found
        return self._do(ask, {}) if names else {}

    def keep(self, facts, signatures):
        """Keep what was read: {path: `Facts`}."""
        now = time()
        rows = [(_key(path), *signatures[path], READER, *found, now) for path, found in facts.items()
                if signatures.get(path) is not None]
        if not rows:
            return

        def write(db):
            db.execute('BEGIN IMMEDIATE')
            db.executemany('INSERT OR REPLACE INTO facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', rows)
            db.execute('COMMIT')
            self._writes += len(rows)
            if self._writes >= 5000:
                self._writes = 0
                db.execute('DELETE FROM facts WHERE used < (SELECT used FROM facts ORDER BY used DESC LIMIT 1 OFFSET ?)',
                           (self.LIMIT,))
        self._do(write, None)
