"""Named snapshots (快照, 3.2) of the edits of a photo: the table in the catalog (no Qt).

A snapshot is what `edits` would have of the photo at that moment (edit_state.encode_state), under a name: settings only, not the
rating, the flag or the label. It belongs to one version of a photo, `number` as in photo_copies.py. Nothing deletes one but the
user.

What it is of is found like the copies: `path`, and for a photo that is not at its path any more its size and time or its
fingerprint. When the photos of two names were exchanged, those of the photo that gives way wait under its fingerprint (`print`),
as in photo_prints.left_records; `became` is the path they were brought to.

`made` is the time it was made, in nanoseconds, and its name for the program: it stays when the snapshot follows its photo."""
from dataclasses import dataclass

from .followers import Following

TABLES = (('photo_snapshots', """path TEXT, number INTEGER, made INTEGER, name TEXT, size INTEGER, modified INTEGER, revision INTEGER,
                                 state BLOB, deleted INTEGER, print TEXT, became TEXT,
                                 PRIMARY KEY (path, number, made, print)"""),)
# With the photo, wherever it goes. (They stay where they came from as well: "gone" can be a disk that is not connected.)
ROWS = Following('photo_snapshots', 'made', 'number, made, name, size, modified, revision, state')
HERE = ROWS.here


@dataclass(frozen=True)
class Snapshot:
    """One of the list: `made` says which."""
    made: int
    name: str


def listed(db, path, number):
    """Of one version of a photo, the newest first."""
    return [Snapshot(made, name) for made, name in db.execute(
        f'SELECT made, name FROM photo_snapshots WHERE path = ? AND number = ? AND {HERE} ORDER BY made DESC', (path, number))]


def state_of(db, path, number, made):
    """The settings as stored, or None."""
    row = db.execute(f'SELECT state FROM photo_snapshots WHERE path = ? AND number = ? AND made = ? AND {HERE}',
                     (path, number, made)).fetchone()
    return None if row is None else row[0]


def add(db, path, number, made, name, signature, state):
    """-> `made`, a little later when there is one of that very moment."""
    while db.execute('SELECT 1 FROM photo_snapshots WHERE path = ? AND number = ? AND made = ?', (path, number, made)).fetchone():
        made += 1
    db.execute("INSERT INTO photo_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, '', '')",
               (path, number, made, name, *signature, made, state))
    return made


def rename(db, path, number, made, name, now):
    db.execute(f'UPDATE photo_snapshots SET name = ?, revision = ? WHERE path = ? AND number = ? AND made = ? AND {HERE}',
               (name, now, path, number, made))


def delete(db, path, number, made, now):
    db.execute(f'UPDATE photo_snapshots SET deleted = ?, revision = ? WHERE path = ? AND number = ? AND made = ? AND {HERE}',
               (now, now, path, number, made))
