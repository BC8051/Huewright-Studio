"""What the import from a memory card has done, and what it was doing when it ended (3.2, orders 4-7).

A database of its own in the data folder, `card-import.sqlite3`: the catalog of the edits is not touched by an import, and
an earlier version of the program, which does not know this file, leaves it alone.

    copy    one file in one place (the destination, or the second place as a backup). A row is written before its file is
            made: with `made` empty it says which temporary file is under way and which name it is to get, so that the next
            run can clean up behind one that was ended at any moment. With `made` it says what has been imported, by
            content (size, SHA-256): by that a file is known again on a card with another name.
    run     one import with its settings; `open` until everything of it is in its place.

A `Journal` belongs to the thread that opened it, and is opened for one job:  `with Journal(path) as journal: ...`"""
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import logging
import os
from pathlib import Path
import sqlite3
from time import sleep, strftime, time

_LOG = logging.getLogger(__name__)
WAIT = 10                       # times .2 s the lock is asked for again
_TABLES = """
CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY, begun REAL NOT NULL, ended REAL, source TEXT NOT NULL,
    choice TEXT NOT NULL, open INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS copy(id INTEGER PRIMARY KEY, run INTEGER NOT NULL, place INTEGER NOT NULL, name TEXT NOT NULL,
    size INTEGER NOT NULL, changed INTEGER NOT NULL, ends TEXT NOT NULL, digest TEXT NOT NULL, owner TEXT NOT NULL,
    root TEXT NOT NULL, rel TEXT NOT NULL, stage TEXT NOT NULL, made REAL);
CREATE INDEX IF NOT EXISTS copy_ends ON copy(size, ends);
CREATE INDEX IF NOT EXISTS copy_digest ON copy(digest);
CREATE INDEX IF NOT EXISTS copy_run ON copy(run);
CREATE INDEX IF NOT EXISTS copy_under_way ON copy(id) WHERE made IS NULL;
"""


class Busy(Exception):
    """Another window of the program imports at this moment."""


@dataclass(frozen=True)
class Copy:
    """One file in one place. `name`, `size`, `changed`: as it was on the card. `owner`: of an .xmp, the SHA-256 of its photo."""
    id: int
    run: int
    place: int
    name: str
    size: int
    changed: int
    ends: str
    digest: str
    owner: str
    root: str
    rel: str
    stage: str
    made: float | None

    @property
    def path(self):
        return Path(self.root, self.rel)


def _locked(file):
    """Take the lock. False: there are no locks on this disk (a home folder in the network); the program itself lets only one of
    its windows run (one_window.py)."""
    try:
        if os.name == 'nt':
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK):
            raise Busy from error
        _LOG.warning('The card import runs without a lock: %s', error)
        return False
    return True


def _unlocked(file):
    if os.name == 'nt':
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def _text(value):
    """What SQLite can store: a name that is no valid text (Linux) loses the letters that are none."""
    return str(value).encode('utf-8', 'replace').decode('utf-8')


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.lost = ''                  # where a damaged journal was put: what it knew is not known any more
        self.db = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._open()
        except sqlite3.OperationalError:
            raise                       # (locked, no permission: the file is whole)
        except sqlite3.DatabaseError:
            self._close()
            self._put_aside()
            self._open()
        return self

    def __exit__(self, *_):
        self._close()

    def _close(self):
        db, self.db = self.db, None
        if db is not None:
            db.close()

    def _open(self):
        self.db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        # Every line is on the disk before what it announces is done: without that a power cut could leave a finished
        # file nobody knows of, which would be imported again under a second name.
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.text_factory = lambda text: text.decode('utf-8', 'replace')
        # (Behind a sound first page the damage was met by the import, which then could not be made, at no other time either.)
        found, = self.db.execute('PRAGMA quick_check(1)').fetchone()
        if found != 'ok':
            raise sqlite3.DatabaseError(found)
        self.db.executescript(_TABLES)

    def _put_aside(self):
        aside = self.path.with_name(f'{self.path.stem}.damaged-{strftime("%Y%m%d-%H%M%S")}{self.path.suffix}')
        os.replace(self.path, aside)
        for ending in ('-wal', '-shm'):
            Path(f'{self.path}{ending}').unlink(missing_ok=True)
        self.lost = str(aside)
        _LOG.error('The journal of the card import was damaged; it was put aside as %s', aside)

    @contextmanager
    def alone(self):
        """For as long as an import runs: no other process cleans up behind it, or imports the same files. The system takes the lock
        from a program that has ended, however it ended (Windows not at once: it is asked for more than once). The file stays."""
        with open(f'{self.path}.lock', 'a+b') as file:
            for attempt in range(WAIT + 1):
                try:
                    held = _locked(file)
                    break
                except Busy:
                    if attempt == WAIT:
                        raise
                    sleep(.2)
            try:
                yield
            finally:
                if held:
                    _unlocked(file)

    # ---- runs ----
    def begin(self, source, choice):
        """A new run, open; those that were open before are given up in its favour once it has gone through."""
        return self.db.execute('INSERT INTO run(begun, source, choice, open) VALUES(?, ?, ?, 1)',
                               (time(), _text(source), choice)).lastrowid

    def end(self, run, whole):
        """`whole`: everything is in its place, also what the runs before it had left of this card."""
        self.db.execute('UPDATE run SET ended = ?, open = ? WHERE id = ?', (time(), int(not whole), run))

    def left_open(self, files):
        """(id, choice, when it began) of the last run that did not end and imported one of these files: (name, size,
        changed). None: nothing of this card is left over."""
        files = set(files)
        for run, choice, begun in self.db.execute('SELECT id, choice, begun FROM run WHERE open = 1 ORDER BY id DESC').fetchall():
            for seen in self.db.execute('SELECT name, size, changed FROM copy WHERE run = ? AND made IS NOT NULL', (run,)):
                if tuple(seen) in files:
                    return run, choice, begun
        return None

    def close_run(self, run):
        """The run was carried through by a later one, or the user does not want it any more."""
        self.db.execute('UPDATE run SET open = 0 WHERE id = ?', (run,))

    # ---- files ----
    def under_way(self, run, place, name, size, changed, ends, owner, root, rel, stage):
        return self.db.execute('INSERT INTO copy(run, place, name, size, changed, ends, digest, owner, root, rel, stage) '
                               "VALUES(?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)",
                               (run, place, _text(name), size, changed, ends, owner, _text(root), _text(rel), _text(stage))
                               ).lastrowid

    def verified(self, copy, digest, rel):
        """What was read back is what was read from the card; the next step gives it its name."""
        self.db.execute('UPDATE copy SET digest = ?, rel = ? WHERE id = ?', (digest, _text(rel), copy))

    def done(self, copy):
        self.db.execute("UPDATE copy SET made = ?, stage = '' WHERE id = ?", (time(), copy))

    def dropped(self, copy):
        self.db.execute('DELETE FROM copy WHERE id = ?', (copy,))

    def unfinished(self):
        return self._copies('made IS NULL')

    def sizes(self):
        return {size for size, in self.db.execute('SELECT DISTINCT size FROM copy WHERE made IS NOT NULL')}

    def alike(self, size, ends):
        """The photos imported that have this size and these two ends, the last one first."""
        return self._copies("made IS NOT NULL AND owner = '' AND size = ? AND ends = ?", size, ends)

    def notes_of(self, owner):
        """The .xmp files imported with a photo."""
        return self._copies("made IS NOT NULL AND owner = ? AND owner != ''", owner)

    def have(self, digest, size, place):
        """The photos of this content imported into this place."""
        return self._copies("made IS NOT NULL AND owner = '' AND digest = ? AND size = ? AND place = ?", digest, size, place)

    def _copies(self, where, *values):
        rows = self.db.execute('SELECT id, run, place, name, size, changed, ends, digest, owner, root, rel, stage, made FROM copy '
                               f'WHERE {where} ORDER BY id DESC', values)
        return [Copy(*row) for row in rows]
