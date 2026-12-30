"""Albums (相簿, 3.2): photos of any folders together under a name. The tables in the catalog, and the store's part (no Qt).

An album has a name and a list; no file is moved, copied or written to. What is in it is one version of a photo, `number` as in
photo_copies.py: a virtual copy is there for itself. A photo can be in any number of albums.

`album_photos` follows its photos like the snapshots (followers.py), but a place in an album is one place: what was brought to the
new path of a photo is no longer at the former one (`became`), or the album would have the photo twice, once as missing. A photo that
is not where it was stays in its albums; nothing here takes one out but the user.

`id`: the time the album was made, in nanoseconds. Deleted rows stay with the time, for undo, and so that an older copy of the catalog
does not bring them back when a damaged one is repaired."""
from dataclasses import dataclass
from pathlib import Path
from time import time_ns

from .followers import Following, _in_groups
from .photo_copies import path_of

TABLES = (('albums', 'id INTEGER PRIMARY KEY, name TEXT, revision INTEGER, deleted INTEGER'),
          ('album_photos', """path TEXT, number INTEGER, album INTEGER, added INTEGER, size INTEGER, modified INTEGER,
                              revision INTEGER, deleted INTEGER, print TEXT, became TEXT,
                              PRIMARY KEY (path, number, album, print)"""))
INDEX = 'CREATE INDEX IF NOT EXISTS album_photos_album ON album_photos (album, deleted, print, became)'
ROWS = Following('album_photos', 'album', 'number, album, added, size, modified, revision', moves=True)
LONGEST = 80                # characters of a name
# Not in the list: photos the user has deleted from the program, and virtual copies that were deleted. They come back with them.
_SEEN = f"""{ROWS.here} AND path NOT IN (SELECT path FROM deleted_photos)
            AND NOT EXISTS (SELECT 1 FROM photo_copies AS copy WHERE one.number > 0 AND copy.path = one.path
                            AND copy.number = one.number AND copy.deleted > 0)"""


@dataclass(frozen=True)
class Album:
    id: int
    name: str
    count: int = 0


@dataclass(frozen=True)
class Place:
    """One photo of an album: where it was last, and the size and time its file had."""
    path: Path                  # (of a copy: photo_copies.path_of)
    signature: tuple


class AlbumStore:
    """Part of edit_state.EditStore."""

    def albums(self, wait=5.):
        """[Album], by name."""
        def read(db):
            counts = dict(db.execute(f'SELECT album, count(*) FROM album_photos AS one WHERE {_SEEN} GROUP BY album'))
            return [Album(key, name, counts.get(key, 0)) for key, name in db.execute('SELECT id, name FROM albums WHERE deleted = 0')]
        found = self._run(read, wait) if self.has_prints else []
        return sorted(found, key=lambda album: (album.name.casefold(), album.id))

    def album_photos(self, album, wait=5.):
        """([Place], how many are waiting for their photo): the photos of an album in the order they came. Of those that wait it is
        known what they look like, and that another photo has their name."""
        def read(db):
            rows = db.execute(f'SELECT path, number, size, modified FROM album_photos AS one WHERE album = ? AND {_SEEN} '
                              'ORDER BY added', (album,)).fetchall()
            lost, = db.execute("SELECT count(*) FROM album_photos WHERE album = ? AND deleted = 0 AND print != '' AND became = ''",
                               (album,)).fetchone()
            return rows, lost
        rows, lost = self._run(read, wait)
        return [Place(path_of(Path(path), number) if number else Path(path), (size, modified))
                for path, number, size, modified in rows], lost

    def add_album(self, name, wait=1.):
        def add(db):
            key = time_ns()
            while db.execute('SELECT 1 FROM albums WHERE id = ?', (key,)).fetchone():
                key += 1
            db.execute('INSERT INTO albums VALUES (?, ?, ?, 0)', (key, name, key))
            return Album(key, name)
        return self._run(add, wait)

    def change_album(self, album, name=None, there=None, wait=1.):
        """Another name; deleted (`there` False), or there again."""
        def change(db):
            now = time_ns()
            if name is not None:
                db.execute('UPDATE albums SET name = ?, revision = ? WHERE id = ?', (name, now, album))
            if there is not None:
                db.execute('UPDATE albums SET deleted = ?, revision = ? WHERE id = ?', (0 if there else now, now, album))
        self._run(change, wait)

    def put_in_album(self, album, photos, wait=1.):
        """`photos`: [(path, signature)], in their order. -> the paths that were not in it yet."""
        from . import photo_prints          # (that module is built on this one)

        def put(db):
            now, new = time_ns(), []
            names = {self._version(path)[0] for path, _ in photos}
            for name in names - photo_prints.kept(db, names).keys():
                photo_prints.drop(db, name)             # (of a photo that had this name, or of an earlier record: void as it is)
            for at, (path, signature) in enumerate(photos):
                version = self._version(path)
                row = db.execute(f'SELECT 1 FROM album_photos WHERE path = ? AND number = ? AND album = ? AND {ROWS.here}',
                                 (*version, album)).fetchone()
                if row is None:
                    new.append(path)
                    db.execute("INSERT OR REPLACE INTO album_photos VALUES (?, ?, ?, ?, ?, ?, ?, 0, '', '')",
                               (*version, album, now + at, *signature, now))
            return new
        new = self._run(put, wait)
        self.with_albums.update(self.names_of(new))
        return new

    def set_in_album(self, album, paths, there, wait=1.):
        """These photos, which were in it, are taken out, or are at their places in it again."""
        def put(db):
            now = time_ns()
            db.executemany('UPDATE album_photos SET deleted = ?, revision = ? '
                           "WHERE path = ? AND number = ? AND album = ? AND print = '' AND became = ''",
                           [(0 if there else now, now, *self._version(path), album) for path in paths])
        self._run(put, wait)

    def albums_of(self, paths, wait=1.):
        """{album: how many of these photos are in it}."""
        versions = [self._version(path) for path in paths]

        def read(db):
            counts, wanted = {}, set(versions)
            for places, group in _in_groups({name for name, _ in versions}):
                for path, number, album in db.execute(
                        f'SELECT path, number, album FROM album_photos WHERE {ROWS.here} AND path IN ({places})', group):
                    if (path, number) in wanted:
                        counts[album] = counts.get(album, 0) + 1
            return counts
        return self._run(read, wait) if self.has_prints and versions else {}
