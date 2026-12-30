"""Named snapshots (快照, 3.2) of the edits of a photo: the table in the catalog (no Qt).

A snapshot is what `edits` would have of the photo at that moment (edit_state.encode_state), under a name: settings only, not the
rating, the flag or the label. It belongs to one version of a photo, `number` as in photo_copies.py. Nothing deletes one but the
user.

What it is of is found like the copies: `path`, and for a photo that is not at its path any more its size and time or its
fingerprint. When the photos of two names were exchanged, those of the photo that gives way wait under its fingerprint (`print`),
as in photo_prints.left_records; `became` is the path they were brought to.

`made` is the time it was made, in nanoseconds, and its name for the program: it stays when the snapshot follows its photo."""
from dataclasses import dataclass

TABLES = (('photo_snapshots', """path TEXT, number INTEGER, made INTEGER, name TEXT, size INTEGER, modified INTEGER, revision INTEGER,
                                 state BLOB, deleted INTEGER, print TEXT, became TEXT,
                                 PRIMARY KEY (path, number, made, print)"""),)
HERE = "deleted = 0 AND print = ''"         # those that are at the path they stand under
_COLUMNS = 'number, made, name, size, modified, revision, state'


@dataclass(frozen=True)
class Snapshot:
    """One of the list: `made` says which."""
    made: int
    name: str


def _in_groups(values):
    values = tuple(values)
    for start in range(0, len(values), 400):
        group = values[start:start + 400]
        yield ','.join('?' * len(group)), group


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


# ---- with the photo, wherever it goes ----

def among(db, names):
    """Those of these paths that have a snapshot."""
    return {name for places, group in _in_groups(names) for name, in db.execute(
        f'SELECT DISTINCT path FROM photo_snapshots WHERE {HERE} AND path IN ({places})', group)}


def of_path(db, path, text=''):
    """All of a photo and its copies, as stored: at its path, or (`text`) put aside from there under that fingerprint."""
    return tuple(db.execute(f'SELECT {_COLUMNS} FROM photo_snapshots WHERE path = ? AND deleted = 0 AND print = ? ORDER BY number, made',
                            (path, text)))


def bring(db, path, signature, rows):
    """`rows` (`of_path`) are of the photo that is at `path` now. Where they came from they stay: "gone" can be a disk that is
    not connected."""
    db.executemany("INSERT OR REPLACE INTO photo_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, '', '')",
                   [(path, number, made, name, *signature, revision, state) for number, made, name, _, _, revision, state in rows])


def take_back(db, path, rows):
    """They were not brought to `path` after all."""
    db.executemany("DELETE FROM photo_snapshots WHERE path = ? AND number = ? AND made = ? AND print = ''",
                   [(path, number, made) for number, made, *_ in rows])


def put_aside(db, path, text, became):
    """The photo of this fingerprint gives way to another one under its name."""
    db.execute("UPDATE OR REPLACE photo_snapshots SET print = ?, became = ? WHERE path = ? AND print = ''", (text, became, path))


def come_back(db, path, text):
    """The photo of this fingerprint has its name again."""
    db.execute("UPDATE OR REPLACE photo_snapshots SET print = '', became = '' WHERE path = ? AND print = ?", (path, text))


def follow_file(db, signatures):
    """The photo was stored again with another size and time (another program has changed its file): so are its snapshots, or they
    would not be found after a rename."""
    db.executemany(f'UPDATE photo_snapshots SET size = ?, modified = ? WHERE path = ? AND {HERE} AND (size, modified) != (?, ?)',
                   [(*signature, name, *signature) for name, signature in signatures.items()])


def left(db, sizes):
    """[(fingerprint, path, size, time, revision)] of photos of these sizes whose snapshots were put aside and brought to nobody."""
    return [row for places, group in _in_groups(sizes) for row in db.execute(
        f"""SELECT print, path, size, modified, max(revision) FROM photo_snapshots
            WHERE deleted = 0 AND print != '' AND became = '' AND size IN ({places}) GROUP BY print, path""", group)]


def left_behind(db, sizes):
    """{path: ((size, time), revision)} of photos of these sizes that have snapshots, but for those whose snapshots are with the
    photo at its new path already."""
    return {path: ((size, modified), revision) for places, group in _in_groups(sizes) for path, size, modified, revision in db.execute(
        f"""SELECT path, size, modified, max(revision) FROM photo_snapshots AS one
            WHERE {HERE} AND size IN ({places}) AND path NOT IN (SELECT path FROM deleted_photos)
            AND NOT EXISTS (SELECT 1 FROM moved_photos JOIN photo_snapshots AS there ON there.path = moved_photos.became
                            WHERE moved_photos.path = one.path)
            GROUP BY path""", group)}
