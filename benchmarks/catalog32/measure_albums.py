"""How long albums hold the window (docs/studio/ALBUMS-3.2.md): one of 2500 photos from 25 folders, among 200 others.
From the root of the tree:

    python benchmarks/catalog32/measure_albums.py [photos]"""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep, time_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import desktop  # noqa: E402
from tone_relay.edit_state import _key, file_signature  # noqa: E402

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 2500


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)

    def wait(predicate, seconds=300):
        """The longest time the interface thread did not come back, in ms."""
        end, longest = monotonic() + seconds, 0.
        while not predicate():
            assert monotonic() < end
            began = perf_counter()
            app.processEvents()
            longest = max(longest, perf_counter() - began)
            sleep(.001)
        return 1000 * longest

    def quiet():
        return not (window.jobs or window.pending_saves or window.pending_marks or window.save_timer.isActive())

    def timed(what, work, until=lambda: True):
        began = perf_counter()
        work()
        held = 1000 * (perf_counter() - began)
        after = wait(until)
        print(f'{what:58} {held:7.0f} ms at once, {after:5.0f} ms at most then, {1000 * (perf_counter() - began):7.0f} ms in all')
        wait(quiet)

    with TemporaryDirectory() as folder:
        top = Path(folder).resolve()
        for index in range(COUNT):
            path = top / f'day{index % 25:02d}' / f'{index:05d}.jpg'
            path.parent.mkdir(exist_ok=True)
            Image.fromarray(np.full((24, 36, 3), index % 250, np.uint8)).save(path)
        paths = sorted(top.glob('day*/*.jpg'))
        window = desktop.MainWindow(settings=QSettings(str(top / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(top / 'data'))
        window.show()
        window._show_albums()
        window.add_files(paths)
        wait(lambda: len(window.photos) >= COUNT)
        wait(quiet)
        window.list.selectAll()
        shots = window._selected_photos()
        timed(f'an album is made of {len(shots)} photos', lambda: window._new_album('all', shots))
        now, signatures = time_ns(), [(_key(path), *file_signature(path)) for path in paths]
        with closing(sqlite3.connect(window.catalog.location)) as db, db:
            for album in range(200):
                db.execute('INSERT INTO albums VALUES (?, ?, ?, 0)', (now + album, f'album {album:03d}', now))
                db.executemany("INSERT INTO album_photos VALUES (?, 0, ?, ?, ?, ?, ?, 0, '', '')",
                               [(name, now + album, now + at, size, modified, now)
                                for at, (name, size, modified) in enumerate(signatures[album::2])])
            rows, = db.execute('SELECT count(*) FROM album_photos').fetchone()
        print(f'200 more albums, {rows} places in all, the catalog has {window.catalog.location.stat().st_size / 1e6:.0f} MB')
        timed('the list of the albums is read', window._read_albums, lambda: len(window.album_list) == 201)
        timed('one of the folders opens', lambda: window.browse_folder(top / 'day03'), lambda: window.folder is not None)
        album = window.album_list[-1]
        assert album.name == 'all' and album.count == COUNT
        timed(f'the album of {COUNT} opens', lambda: window._open_album(album), lambda: window.album is not None)
        assert len(window.photos) == COUNT and not window.missing
        window.settings.setValue('delete/confirm', False)
        window.list.setCurrentRow(COUNT // 2)
        timed('one photo is taken out', window._delete_photos)
        timed('Ctrl+Z', window._undo)
        window.list.selectAll()
        timed('all are taken out', window._delete_photos)
        timed('Ctrl+Z', window._undo)
        for index in range(25):
            (top / f'day{index:02d}').rename(top / f'away{index:02d}')
        timed('the album opens, no photo is there', lambda: window._open_album(album, quiet=True), lambda: len(window.missing) == COUNT)
        window.close()
        wait(lambda: not window.isVisible())


if __name__ == '__main__':
    main()
