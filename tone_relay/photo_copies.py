"""Virtual copies (虛擬副本, 3.2): several versions of one photo file, each with its own edits, rating, flag and label.

A copy has no file. The window knows a photo by its path nearly everywhere, and what is stored, exported and written beside a
photo goes by it. So a copy has a path as well, one that cannot be there:

    /photos/DSCF0001.RAF/<copy 2>/DSCF0001.RAF

DSCF0001.RAF is a file, nothing can lie in it. A place that was forgotten, and takes this for a photo, gets an error from the
system, for reading as for writing; it cannot write a copy's edits into the .xmp of the photo or touch the photo itself. The name and
its ending are the photo's, for whatever only looks at those. (Windows does not allow < and > in a name at all.)

`file_of(path)` is the file to read, for a photo and for a copy; `number_of(path)` is 0 for the photo itself. Whoever stores
something must ask one of them; edit_state.EditStore refuses such a path in the tables of the photos: there an earlier version
would take it for a photo that was renamed. docs/studio/VIRTUAL-COPIES-3.2.md has the list of the places.

The copies are in the catalog only, in a table of their own (this module; no Qt, nothing of the package). virtual_copies.py is the part of
the window."""
from pathlib import Path
import re

_PLACE = re.compile(r'<copy ([1-9][0-9]*)>')

TABLES = (('photo_copies', """path TEXT, number INTEGER, size INTEGER, modified INTEGER, revision INTEGER, state BLOB,
                              marked INTEGER, rating INTEGER, tag TEXT, flag INTEGER, deleted INTEGER,
                              PRIMARY KEY (path, number)"""),)


def path_of(file, number):
    """The path of copy `number` of a photo; 0: the photo itself."""
    file = Path(file)
    return file / f'<copy {int(number)}>' / file.name if number else file


def number_of(path):
    """0 for a photo, 1, 2 ... for its copies."""
    if '<copy ' not in str(path):           # (asked for every photo of a folder: nearly always this)
        return 0
    parts = Path(path).parts
    place = _PLACE.fullmatch(parts[-2]) if len(parts) > 3 and parts[-1] == parts[-3] else None
    return int(place[1]) if place else 0


def file_of(path):
    """The file of a photo or of a copy."""
    return Path(path).parent.parent if number_of(path) else path


# ---- the table ----

def store(db, edits, marks, now):
    """`edits`: (path, number, size, time, revision, state, deleted); `marks`: (path, number, size, time, revision, rating, tag,
    flag). As for the photos themselves, an older save that comes late does not replace a newer one."""
    db.executemany("""INSERT INTO photo_copies VALUES (?, ?, ?, ?, ?, ?, 0, 0, '', 0, ?) ON CONFLICT(path, number) DO UPDATE
                      SET size=excluded.size, modified=excluded.modified, revision=excluded.revision, state=excluded.state,
                          deleted=excluded.deleted
                      WHERE excluded.revision >= photo_copies.revision OR photo_copies.revision > ?""",
                   [(*row, now) for row in edits])
    db.executemany("""INSERT INTO photo_copies (path, number, size, modified, revision, marked, rating, tag, flag, deleted)
                      VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, 0) ON CONFLICT(path, number) DO UPDATE
                      SET size=excluded.size, modified=excluded.modified, marked=excluded.marked, rating=excluded.rating,
                          tag=excluded.tag, flag=excluded.flag
                      WHERE excluded.marked >= photo_copies.marked OR photo_copies.marked > ?""",
                   [(*row, now) for row in marks])


def keep_unread(db, name, path, number):
    """The settings of a copy that nobody could read, or that were made for the file as it was, stay when it is edited again.
    (`unread_edits` is looked at by nobody: the path of a copy may stand there, `name`.)"""
    db.execute('INSERT OR IGNORE INTO unread_edits SELECT ?, size, modified, revision, state FROM photo_copies '
               'WHERE path = ? AND number = ?', (name, path, number))


def known(db, names):
    """Those of these photos that have, or once had, a copy."""
    found, names = set(), tuple(names)
    for start in range(0, len(names), 400):
        group = names[start:start + 400]
        found.update(name for name, in db.execute(
            f"SELECT DISTINCT path FROM photo_copies WHERE path IN ({','.join('?' * len(group))})", group))
    return found


def left_behind(db, sizes):
    """{path: ((size, time), revision)} of the photos of these sizes that have copies, but for those whose copies are with the photo
    at its new path already."""
    found, sizes = {}, tuple(sizes)
    for start in range(0, len(sizes), 400):
        group = sizes[start:start + 400]
        for path, size, modified, revision in db.execute(
                f"""SELECT path, size, modified, max(max(revision, marked)) FROM photo_copies
                    WHERE deleted = 0 AND size IN ({','.join('?' * len(group))}) AND path NOT IN (SELECT path FROM deleted_photos)
                    AND NOT EXISTS (SELECT 1 FROM moved_photos JOIN photo_copies AS there ON there.path = moved_photos.became
                                    WHERE moved_photos.path = photo_copies.path)
                    GROUP BY path""", group):
            found[path] = (size, modified), revision
    return found


def rows(db, names):
    """{path: [(number, (size, time), revision, state, rating, tag, flag, deleted), ...]} by number."""
    found, names = {}, tuple(names)
    for start in range(0, len(names), 400):
        group = names[start:start + 400]
        for path, number, size, modified, revision, state, marked, rating, tag, flag, deleted in db.execute(
                f"""SELECT path, number, size, modified, revision, state, marked, rating, tag, flag, deleted FROM photo_copies
                    WHERE path IN ({','.join('?' * len(group))}) ORDER BY path, number""", group):
            found.setdefault(path, []).append((number, (size, modified), max(revision, marked), state, rating, tag, flag, deleted))
    return found
