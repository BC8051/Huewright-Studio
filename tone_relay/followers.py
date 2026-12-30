"""Rows of the catalog that belong to a photo and go where it goes: its named snapshots (snapshots.py) and its places in albums
(albums.py). No Qt.

What such a row is of is found like the edits: `path`, and for a photo that is not at its path any more its size and time or its
fingerprint (moved_search.py). When the photos of two names were exchanged, those of the photo that gives way wait under its
fingerprint (`print`), as in photo_prints.left_records; `became` is the path they were brought to.

Every table has: path, number (photo_copies.py; 0: the photo itself), size, modified, revision, deleted, print, became."""


def _in_groups(values):
    values = tuple(values)
    for start in range(0, len(values), 400):
        group = values[start:start + 400]
        yield ','.join('?' * len(group)), group


class Following:
    def __init__(self, table, which, columns, moves=False):
        """`which`: the column that says with path and number which row it is. `columns`: all but path, deleted, print and
        became, `number` and `which` first. `moves`: a row is in one place only, and leaves the former path when it was brought to
        another; else it stays there too, as the edits do."""
        self.table, self.which, self.moves = table, which, moves
        self.columns = tuple(name.strip() for name in columns.split(','))
        assert self.columns[:2] == ('number', which)
        self.names = ', '.join(self.columns)
        # Those that are at the path they stand under.
        self.here = "deleted = 0 AND print = ''" + (" AND became = ''" if moves else '')

    def among(self, db, names):
        """Those of these paths that have a row."""
        return {name for places, group in _in_groups(names) for name, in db.execute(
            f'SELECT DISTINCT path FROM {self.table} WHERE {self.here} AND path IN ({places})', group)}

    def signatures(self, db, names):
        """{path: {(size, time), ...}} of the files the rows of these paths are for."""
        found = {}
        for places, group in _in_groups(names):
            for path, *signature in db.execute(f'SELECT DISTINCT path, size, modified FROM {self.table} WHERE {self.here} AND path IN ({places})', group):
                found.setdefault(path, set()).add(tuple(signature))
        return found

    def any(self, db):
        return db.execute(f'SELECT 1 FROM {self.table} WHERE {self.here} LIMIT 1').fetchone() is not None

    def of_path(self, db, path, text=''):
        """All of a photo and its copies, as stored: at its path, or (`text`) put aside from there under that fingerprint."""
        there = "deleted = 0 AND print = ?" + (" AND became = ''" if self.moves and not text else '')
        return tuple(db.execute(f'SELECT {self.names} FROM {self.table} WHERE path = ? AND {there} ORDER BY number, {self.which}',
                                (path, text)))

    def _which(self, rows):
        return [(row[0], row[1]) for row in rows]

    def bring(self, db, path, signature, rows):
        """`rows` (`of_path`) are of the photo that is at `path` now."""
        size, modified = map(self.columns.index, ('size', 'modified'))
        db.executemany(f"INSERT OR REPLACE INTO {self.table} (path, {self.names}, deleted, print, became) "
                       f"VALUES (?, {', '.join('?' * len(self.columns))}, 0, '', '')",
                       [(path, *(signature[0] if at == size else signature[1] if at == modified else value
                                 for at, value in enumerate(row))) for row in rows])

    def leave(self, db, source, became, rows, text='', here=True):
        """`rows` were brought from the path `source` to `became`: those that were put aside there under the fingerprint `text` wait
        no more, and what is in one place only has left it (`here`: the rows at that path are still this photo's)."""
        which = f'UPDATE {self.table} SET became = ? WHERE path = ? AND number = ? AND {self.which} = ? AND print = ?'
        if text:
            db.executemany(which, [(became, source, *one, text) for one in self._which(rows)])
        if self.moves and here:
            db.executemany(f'{which} AND deleted = 0', [(became, source, *one, '') for one in self._which(rows)])

    def take_back(self, db, path, rows, source):
        """They were not brought from `source` to `path` after all."""
        db.executemany(f"DELETE FROM {self.table} WHERE path = ? AND number = ? AND {self.which} = ? AND print = ''",
                       [(path, *one) for one in self._which(rows)])
        db.executemany(f"UPDATE {self.table} SET became = '' WHERE path = ? AND number = ? AND {self.which} = ? AND became = ?",
                       [(source, *one, path) for one in self._which(rows)])

    def put_aside(self, db, path, text, became):
        """The photo of this fingerprint gives way to another one under its name."""
        db.execute(f"UPDATE OR REPLACE {self.table} SET print = ?, became = ? WHERE path = ? AND print = ''"
                   + (" AND became = ''" if self.moves else ''), (text, became, path))

    def come_back(self, db, path, text, taken_back=False):
        """The photo of this fingerprint has its name again. What had gone with it to another name meanwhile is brought from there (`bring`), as
        it is by now (else a place in an album that was given up there would be there again); but for a change of names that was `taken_back`."""
        db.execute(f"UPDATE OR REPLACE {self.table} SET print = '', became = '' WHERE path = ? AND print = ?"
                   + ('' if taken_back else " AND became = ''"), (path, text))

    def follow_file(self, db, signatures):
        """The photo was stored again with another size and time (another program has changed its file): so are its rows, or they
        would not be found after a rename."""
        db.executemany(f'UPDATE {self.table} SET size = ?, modified = ? WHERE path = ? AND {self.here} AND (size, modified) != (?, ?)',
                       [(*signature, name, *signature) for name, signature in signatures.items()])

    def left(self, db, sizes):
        """[(fingerprint, path, size, time, revision)] of photos of these sizes whose rows were put aside and brought to nobody."""
        return [row for places, group in _in_groups(sizes) for row in db.execute(
            f"""SELECT print, path, size, modified, max(revision) FROM {self.table}
                WHERE deleted = 0 AND print != '' AND became = '' AND size IN ({places}) GROUP BY print, path""", group)]

    def left_behind(self, db, sizes):
        """{path: ((size, time), revision)} of photos of these sizes that have rows. (Also of those whose rows are with the photo at its new
        path already: photo_prints.went_on.)"""
        return {path: ((size, modified), revision) for places, group in _in_groups(sizes) for path, size, modified, revision in db.execute(
            f"""SELECT path, size, modified, max(revision) FROM {self.table} AS one
                WHERE {self.here} AND size IN ({places}) AND path NOT IN (SELECT path FROM deleted_photos)
                GROUP BY path""", group)}
