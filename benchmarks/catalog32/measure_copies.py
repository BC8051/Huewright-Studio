"""How long virtual copies hold the window in a folder of 2500 photos (docs/studio/VIRTUAL-COPIES-3.2.md). From the root of the tree:

    python benchmarks/catalog32/measure_copies.py [photos]"""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import desktop  # noqa: E402

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 2500


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    desktop.MainWindow._tell_copies = lambda window: None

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

    def timed(what, work):
        began = perf_counter()
        work()
        held = 1000 * (perf_counter() - began)
        after = wait(lambda: not (window.pending_saves or window.save_jobs or window.save_timer.isActive()))
        print(f'{what:62} {held:7.0f} ms at once, then {after:5.0f} ms at most')

    with TemporaryDirectory() as folder:
        top = Path(folder).resolve()
        photos = top / 'photos'
        photos.mkdir()
        for index in range(COUNT):
            Image.fromarray(np.full((24, 36, 3), index % 250, np.uint8)).save(photos / f'{index:05d}.jpg')
        for session in ('without a copy', 'with the copies'):
            window = desktop.MainWindow(settings=QSettings(str(top / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(top / 'data'))
            window.show()
            window._set_gallery(True)
            began = perf_counter()
            window.browse_folder(photos)
            held = wait(lambda: len(window.photos) >= COUNT)
            print(f'the folder opens {session}: {1000 * (perf_counter() - began):.0f} ms, {len(window.photos)} in the list, '
                  f'the window held {held:.0f} ms at most')
            wait(lambda: not window.jobs)
            if session == 'without a copy':
                window.list.setCurrentRow(COUNT // 2)
                timed('Shift+M on one photo', window._make_copies)
                timed('Ctrl+Z', window._undo)
                for row in range(100):
                    window.photos[row].entry.setSelected(True)
                timed('Shift+M on a hundred', window._make_copies)
                timed('they are deleted', lambda: window._drop_copies(window._selected_apart()[1]))
                timed('Ctrl+Z', window._undo)
                window.settings.setValue('delete/confirm', False)
                window.list.setCurrentRow(COUNT // 2)
                timed('for comparison: Delete on one photo, as in 3.1', window._delete_photos)
            window.close()
            wait(lambda: not window.isVisible())


if __name__ == '__main__':
    main()
