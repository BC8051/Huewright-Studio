"""Which photo a record of the catalog belongs to, where size and time do not say it (3.2).

A photo that was renamed outside of the application is found again by the size and the time of its file
(edit_state.EditStore.find_moved). The uncompressed RAW files of a burst have one size, and on a memory card one time:
renamed, none of them got its edits back; and where two of them changed names, each showed the edits of the other.

So the catalog keeps a short fingerprint of the content beside a record (table `photo_prints`), and it is asked only
where size and time fit several photos or records.

Where the frames of a burst differ: a camera's header has the time to a hundredth of a second and a frame counter, but
not in every file; the picture itself always differs, by its noise. The end of a file is no good place: in a RAF of the
X-T5 and in a lossless ARW of the a7R V half of the last 64 KB is one filling byte, and the a7R V has such a place in
the middle as well (measured on the samples of the tests). So: the first 64 KB, and 64 KB at 40 % and at 69 % of the file.
Three small reads: a network drive is not asked for a whole RAW.

The three are kept one by one: a program that corrects the camera's clock in the header (and leaves size and time as they
are) has not made another picture of it.

No photo is read again to see that nothing has happened. Beside the fingerprint is the number the file system knows the
file by (`node`, edit_state.Signature): a file with the number it had is the file that was read then. More is not concluded
from it: whose edits a photo gets is decided by its content alone.

This module knows files and tables; moved_search.py decides, moved_photos.py is the part of the window."""
from dataclasses import dataclass
from hashlib import blake2b

from . import albums, open_rules, snapshots

PIECE = 64 * 1024
PLACES = 0., .4, .6875
FORM = '1'                  # of the text: another way of reading gets another number, and fits none of this one

TABLES = (
    # `revision`: of the newest record of the photo when the fingerprint was put beside it. An earlier version stores edits
    # and knows nothing of this table: a record that is newer than its fingerprint may have been made for another file.
    ('photo_prints', """path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER, print TEXT, node TEXT"""),
    # Records that gave way to the one of another photo under the same name (two photos have changed names, and one of
    # them was not there to get its own): by their fingerprint, until their photo is found. `became`: it was, there.
    # `number`: 0 for the photo, 1, 2 ... for its copies (photo_copies.py).
    ('left_records', """print TEXT, path TEXT, number INTEGER, size INTEGER, modified INTEGER, revision INTEGER, state BLOB,
                        rating INTEGER, tag TEXT, flag INTEGER, became TEXT, PRIMARY KEY (print, path, number)"""),
)


def _read(file, count):
    parts = []
    while count and (part := file.read(count)):
        parts.append(part)
        count -= len(part)
    return b''.join(parts)


def fingerprint(path, size):
    """The fingerprint of a file of `size` bytes. Raises OSError, also when the file is shorter by now."""
    pieces, got = [], 0
    with open(path, 'rb', buffering=0) as file:
        if size <= len(PLACES) * PIECE:
            pieces.append(_read(file, size))
            wanted = size
        else:
            for place in PLACES:
                file.seek(int((size - PIECE) * place))
                pieces.append(_read(file, PIECE))
            wanted = len(PLACES) * PIECE
        got = sum(map(len, pieces))
    if got != wanted:
        raise OSError(f'The file has changed while it was read: {path.name}')
    return '.'.join((FORM, *(blake2b(piece, digest_size=12, key=str(size).encode('ascii')).hexdigest() for piece in pieces)))


def picture(text):
    """A fingerprint without the beginning of the file, its header. (Of a small file, read as a whole, all there is.)"""
    parts = text.split('.')
    return '.'.join((parts[0], *parts[2:])) if len(parts) == 1 + len(PLACES) else text


LOOKS = str, picture        # what two fingerprints are compared by: all there is, then without the header


def same_picture(first, second):
    """Whether two fingerprints are of the same picture: also when only the header is another."""
    return first == second or picture(first) == picture(second)


@dataclass(frozen=True)
class Print:
    signature: tuple            # size and time of the file that was read
    revision: int
    text: str
    node: str                   # '' where the file system gives none


RECORDS = 'edits', 'photo_marks', 'photo_flags', 'photo_copies', 'photo_snapshots', 'album_photos', 'opened_photos'
FOLLOWING = snapshots.ROWS, albums.ROWS, open_rules.ROWS
# (The others there are not of the photo at that path.)
WHERE = {rows.table: f' AND {rows.here}' for rows in FOLLOWING}
_NEWEST = 'max(' + ', '.join(f'ifnull((SELECT max({what}) FROM {table} WHERE {table}.path = {{0}}{WHERE.get(table, "")}), 0)'
                             for table in RECORDS for what in {'photo_copies': ('revision', 'marked'), 'album_photos': ('1',), 'opened_photos': ('1',)}.get(
                                 table, ('revision',))) + ')'     # (an earlier version writes none of these two: that there is one is enough)


def _in_groups(names):
    names = tuple(names)
    for start in range(0, len(names), 400):
        group = names[start:start + 400]
        yield ','.join('?' * len(group)), group


def kept(db, names):
    """{name: Print} of the photos that have a record with its fingerprint. One that an earlier version of the program has
    stored edits over since is left out."""
    found = {}
    for places, group in _in_groups(names):
        for name, size, modified, revision, text, node, newest in db.execute(
                f"""SELECT path, size, modified, revision, print, node, {_NEWEST.format('photo_prints.path')}
                    FROM photo_prints WHERE path IN ({places})""", group):
            if 0 < newest <= revision and text:
                found[name] = Print((size, modified), revision, text, node or '')
    return found


def of_sizes(db, sizes):
    """{name: (size, time)} of every fingerprint of a file of one of these sizes, for the question whether there is one of
    another photo at all."""
    found = {}
    for places, group in _in_groups(sizes):
        found.update((name, (size, modified)) for name, size, modified in db.execute(
            f'SELECT path, size, modified FROM photo_prints WHERE size IN ({places})', group))
    return found


def recorded(db, names):
    """The names that have any record."""
    found = set()
    for places, group in _in_groups(names):
        for table in RECORDS:
            found.update(name for name, in db.execute(
                f'SELECT path FROM {table} WHERE path IN ({places}){WHERE.get(table, "")}', group))
    return found


def put(db, name, signature, text, node):
    """The fingerprint of the file a record is for, beside the record as it is now."""
    db.execute(f"""INSERT OR REPLACE INTO photo_prints
                   SELECT ?, ?, ?, {_NEWEST.format('?')}, ?, ?""", (name, *signature, *[name] * _NEWEST.count('{0}'), text, node))


def went_on(db, names, table=''):
    """Those of these names that a photo has left (`moved_photos`) and that stand for nobody else since. A photo that came later under such a
    name and has no edits, but copies, snapshots or a place in an album, was not found any more after it was renamed itself: what
    is there was taken for that of the one that has gone. `table`: whether the rows of this one went along (an earlier version takes the edits
    to the new name, and knows of nothing else)."""
    became = dict(db.execute('SELECT path, became FROM moved_photos')) if names else {}
    gone = names & became.keys()
    held, found = kept(db, gone), set()
    for name in gone:
        way, at = [], became[name]
        while at not in way and at != name:
            way.append(at)
            at = became.get(at, at)
        there = [at for at in way if not table or db.execute(f'SELECT 1 FROM {table} WHERE path = ?', (at,)).fetchone()]
        text, known = held[name].text if name in held else None, {row.text for row in kept(db, there).values()}
        if (there and (text is None or not known or text in known)
                or any(db.execute(f"SELECT 1 FROM {aside} WHERE print = ? AND became != ? AND path IN ({', '.join('?' * len(way))})", (text, name, *way)).fetchone()
                       for aside in ('left_records', *(rows.table for rows in FOLLOWING)))):
            found.add(name)
    return found


def drop(db, name):
    db.execute('DELETE FROM photo_prints WHERE path = ?', (name,))


def drop_others(db, signatures):
    """{name: signature} of photos that get a row which does not make a fingerprint void by itself (`_NEWEST`): one that is there and is of
    another photo that had this name, or of an earlier record, is not theirs."""
    held = kept(db, signatures)
    for name, signature in signatures.items():
        if name not in held or tuple(held[name].signature) != tuple(signature):
            drop(db, name)


def renode(db, nodes):
    """{name: node}: these files were read again and are what they were; they have another number (a folder that was put back
    from a backup)."""
    db.executemany('UPDATE photo_prints SET node = ? WHERE path = ?', ((node, name) for name, node in nodes.items()))


def put_aside(db, name, held, became='', all_of_it=True):
    """The records of `name`, and its copies, are about to give way to those of another photo: they stay under their
    fingerprint (`held`). What says nothing is not kept. `all_of_it` False: its edits and marks alone."""
    # (Each of its own file only: the photo may have been rated and never edited, and the edits there be of one that had the name before.)
    size, modified = held.signature
    state, mark, flag = (db.execute(f'SELECT {what} FROM {table} WHERE path = ? AND size = ? AND (modified - ?) % 900000000000 = 0',
                                    (name, size, modified)).fetchone()
                         for what, table in (('state', 'edits'), ('rating, tag', 'photo_marks'), ('flag', 'photo_flags')))
    copies = db.execute('SELECT number, max(revision, marked), state, rating, tag, flag FROM photo_copies '
                        'WHERE path = ? AND deleted = 0', (name,)).fetchall() if all_of_it else ()
    if not became:              # (it had been brought over to its photo already: `moved_photos`)
        before = db.execute('SELECT became FROM moved_photos WHERE path = ?', (name,)).fetchone()
        became = before[0] if before else ''
    kept = [(0, held.revision, *(state or (None,)), *(mark or (0, '')), *(flag or (0,)))]
    if state is None and not (mark and any(mark)) and not (flag and flag[0]):
        kept = []
    db.execute('DELETE FROM left_records WHERE print = ? AND path = ?', (held.text, name))
    db.executemany('INSERT INTO left_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                   [(held.text, name, number, *held.signature, *row, became) for number, *row in (*kept, *copies)])
    if not all_of_it:
        return
    for table in FOLLOWING:     # (what a deleted copy had is deleted with it: nothing says so any more afterwards)
        db.execute(f'''UPDATE {table.table} SET deleted = 1 WHERE path = ? AND {table.here} AND number IN
                       (SELECT number FROM photo_copies WHERE path = ? AND deleted > 0)''', (name, name))
    db.execute('DELETE FROM photo_copies WHERE path = ?', (name,))
    for table in FOLLOWING:
        table.put_aside(db, name, held.text, became)


@dataclass(frozen=True)
class Left:
    """A record without a place (`left_records`)."""
    path: str
    signature: tuple
    revision: int
    text: str


def left(db, sizes):
    """The records without a place of files of these sizes that were brought over to nobody."""
    rows = [row for places, group in _in_groups(sizes) for row in db.execute(
                f"""SELECT print, path, size, modified, max(revision) FROM left_records WHERE size IN ({places}) AND became = ''
                    GROUP BY print, path""", group)]
    for table in FOLLOWING:         # (a photo can have had nothing else)
        known = {row[:2] for row in rows}
        rows += [row for row in table.left(db, sizes) if row[:2] not in known]
    return [Left(path, (size, modified), revision, text) for text, path, size, modified, revision in rows]


def left_record(db, text, path):
    """[(number, state, rating, tag, flag), ...] as stored."""
    return db.execute('SELECT number, state, rating, tag, flag FROM left_records WHERE print = ? AND path = ? ORDER BY number',
                      (text, path)).fetchall()
