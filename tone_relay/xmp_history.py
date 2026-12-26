"""The earlier versions of the .xmp files this program has replaced, in one file, and a window to go back to one.

3.0 (owner, 2026-12-26: 「可以把全部的bak整合成一個，可以去回溯不同版本的」). Until now every save over an
existing .xmp left a file of its own beside the photo (`DSCF0001.xmp.<eight letters>.bak`), which nothing in the
program could read again, and a folder filled with them. The versions are kept in the program's data folder now
(xmp-history.sqlite3): a database, because a save that is interrupted must not cost the versions kept before, and
on the local disk, because photo folders are often on network drives where a database is not safe. The .bak files
of a photo are taken in, and removed, the next time its .xmp is saved or its versions are looked at.

The ten newest versions of a photo are kept."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from time import time_ns
import zlib

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout

from .widgets import label

KEEP = 10


@dataclass(frozen=True)
class Version:
    saved: int          # when it was replaced (ns since the epoch): its key
    written: int        # when that .xmp had been written (ns), as the file system said
    size: int           # bytes of the packet


def _key(path):
    return str(path).encode('utf-8', 'backslashreplace').decode('utf-8')


class XmpHistory:
    def __init__(self, location):
        self.location = Path(location)

    def _run(self, work):
        self.location.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.location, timeout=5.)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS versions (path TEXT, saved INTEGER, written INTEGER, size INTEGER, '
                       'packet BLOB, PRIMARY KEY (path, saved))')
            return work(db)

    def add(self, sidecar, packet, written=None, moment=None):
        """Keep `packet`, the content of `sidecar` that is about to be replaced. The same content as the newest kept
        version is not kept twice. Raises sqlite3.Error or OSError when it cannot be kept: the caller must then keep
        it in another way before it replaces the file."""
        name, moment = _key(sidecar), moment or time_ns()
        written = moment if written is None else written
        packed = zlib.compress(bytes(packet), 6)

        def work(db):
            nonlocal moment
            newest = db.execute('SELECT packet FROM versions WHERE path = ? ORDER BY saved DESC LIMIT 1', (name,)).fetchone()
            if newest is not None and bytes(newest[0]) == packed:
                return False
            # Two versions can have one time: a file system gives two files written one after the other the same time
            # (the clock of Windows moves in steps of milliseconds, FAT keeps two seconds). The later one took the
            # place of the earlier one (found by the test on the Windows runner, 2026-12-26).
            while db.execute('SELECT 1 FROM versions WHERE path = ? AND saved = ?', (name, moment)).fetchone():
                moment += 1
            db.execute('INSERT INTO versions VALUES (?, ?, ?, ?, ?)', (name, moment, written, len(packet), packed))
            db.execute('DELETE FROM versions WHERE path = ? AND saved NOT IN '
                       '(SELECT saved FROM versions WHERE path = ? ORDER BY saved DESC LIMIT ?)', (name, name, KEEP))
            return True
        return self._run(work)

    def versions(self, sidecar):
        """Newest first."""
        if not self.location.is_file():
            return []
        return [Version(*row) for row in self._run(lambda db: db.execute(
            'SELECT saved, written, size FROM versions WHERE path = ? ORDER BY saved DESC', (_key(sidecar),)).fetchall())]

    def packet(self, sidecar, saved):
        row = self._run(lambda db: db.execute('SELECT packet FROM versions WHERE path = ? AND saved = ?',
                                              (_key(sidecar), saved)).fetchone())
        return None if row is None else zlib.decompress(row[0])

    def take_in(self, sidecar):
        """The .bak files earlier versions of the program left beside `sidecar` (its name, eight characters of
        Python's temporary names, .bak, and nothing else) become versions, by the time each was written, and are
        removed once they are kept. The number taken in."""
        sidecar = Path(sidecar)
        pattern = re.compile(re.escape(sidecar.name) + r'\.[A-Za-z0-9_]{8}\.bak\Z')
        try:
            found = sorted((path for path in sidecar.parent.iterdir() if pattern.fullmatch(path.name) and path.is_file()),
                           key=lambda path: path.stat().st_mtime_ns)
        except OSError:
            return 0
        taken = 0
        for path in found:
            try:
                written = path.stat().st_mtime_ns
                self.add(sidecar, path.read_bytes(), written, moment=written)
                path.unlink()
                taken += 1
            except (OSError, sqlite3.Error):
                continue
        return taken


class VersionsDialog(QDialog):
    """The kept versions of one photo's .xmp, newest first. `chosen` is the Version to go back to, `export` whether
    it is to be written to a file instead."""

    def __init__(self, parent, name, versions):
        super().__init__(parent)
        self.setWindowTitle('較早的 XMP 版本')
        self.export = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(label(name, 'Meta'))
        layout.addWidget(label('這些是儲存 XMP 時被取代的版本，最新的在最上面。套用後可以用復原取消。', 'Meta', True))
        self.list = QListWidget()
        for version in versions:
            when = datetime.fromtimestamp(version.written / 1e9).strftime('%Y-%m-%d %H:%M:%S')
            item = QListWidgetItem(f'{when}   ·   {max(1, round(version.size / 1024))} KB')
            item.setData(256, version)                  # (Qt.ItemDataRole.UserRole)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Close)
        self.apply_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.apply_button.setText('套用這個版本的設定')
        self.buttons.button(QDialogButtonBox.StandardButton.Close).setText('關閉')
        self.save_button = self.buttons.addButton('另存為 XMP 檔…', QDialogButtonBox.ButtonRole.ActionRole)
        self.save_button.clicked.connect(self._export)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.resize(460, 360)

    @property
    def chosen(self):
        item = self.list.currentItem()
        return None if item is None else item.data(256)

    def _export(self):
        self.export = True
        self.accept()
