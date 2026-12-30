"""How long the list of the steps and the snapshots hold the window in a folder of 2500 photos (docs/studio/STEPS-SNAPSHOTS-3.2.md).
From the root of the tree:

    python benchmarks/catalog32/measure_steps.py [photos]"""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import desktop, snapshots  # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore, _key, encode_state, file_signature  # noqa: E402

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
        return not (window.jobs or window.pending_saves or window.pending_marks or window.save_timer.isActive()
                    or window.steps_timer.isActive() or window.preview_running or window.preview_timer.isActive())

    def timed(what, work, times=1):
        began = perf_counter()
        for _ in range(times):
            work()
        held = 1000 * (perf_counter() - began) / times
        print(f'{what:74} {held:8.2f} ms')

    with TemporaryDirectory() as folder:
        top = Path(folder).resolve()
        photos = top / 'photos'
        photos.mkdir()
        for index in range(COUNT):
            Image.fromarray(np.full((240, 360, 3), index % 250, np.uint8)).save(photos / f'{index:05d}.jpg')
        paths = sorted(photos.iterdir())
        for session in ('without a snapshot', 'a snapshot of each photo'):
            if session != 'without a snapshot':
                store = EditStore(top / 'data' / 'photo-edits.sqlite3')
                state = encode_state(EditSettings(grade=replace(EditSettings().grade, exposure=.5)))
                with closing(sqlite3.connect(store.location)) as db, db:
                    for index, path in enumerate(paths):
                        snapshots.add(db, _key(path), 0, index + 1, 'one', file_signature(path), state)
                names = {_key(path): path for path in paths}
                with closing(sqlite3.connect(store.location)) as db:
                    timed('which of them have a snapshot (not on the interface thread)', lambda: snapshots.among(db, names), 5)
            window = desktop.MainWindow(settings=QSettings(str(top / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(top / 'data'))
            window.show()
            window._set_gallery(True)
            began = perf_counter()
            window.browse_folder(photos)
            held = wait(lambda: len(window.photos) >= COUNT)
            print(f'the folder opens, {session}: {1000 * (perf_counter() - began):.0f} ms, the window held {held:.0f} ms at most')
            wait(quiet)
            if session == 'without a snapshot':
                window._set_gallery(False)
                window.list.setCurrentRow(3)
                shot = window.photos[3]
                wait(lambda: shot.photo is not None and quiet())
                for index in range(100):
                    one = shot if index % 3 else window.photos[index]
                    window._record_edit('曝光度', [desktop.PhotoChange.apply(one, grade=replace(one.grade, exposure=(index + 1) / 100))])
                wait(quiet)
                timed('a move of a slider with the folders shown: what the list costs', window._steps_changed, 1000)
                window._show_side_steps()
                wait(quiet)

                def fill():
                    window.steps_shown = None
                    window._show_steps()
                timed('the list of 100 steps is made', fill, 20)
                wait(quiet)
                timed('a move of a slider with the list shown', window._steps_changed, 1000)
                wait(quiet)
                timed('a look at the list when nothing has changed', window._show_steps, 1000)
                first = window.undo_history[0]
                timed('99 steps back, one by one (Ctrl+Z 99 times)', lambda: [window._undo() for _ in range(99)])
                print(f'  and then the window held {wait(quiet):.0f} ms at most')
                window._go_to_step(window.redo_history[0])
                wait(quiet)
                timed('99 steps back with one click', lambda: window._go_to_step(first))
                print(f'  and then the window held {wait(quiet):.0f} ms at most')
                window._ask_name = lambda title, name: name
                timed('建立快照, until the window is free again', window._make_snapshot)
                print(f'  and then the window held {wait(quiet):.0f} ms at most')
            window.close()
            wait(lambda: not window.isVisible())


if __name__ == '__main__':
    main()
