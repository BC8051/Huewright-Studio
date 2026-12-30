"""How long the program does not answer while 2500 photos are grouped, folded and opened (3.2, orders 4-10).

    python benchmarks/groups32/window.py [folder to work in]"""
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
import numpy as np                                                              # noqa: E402
from PIL import Image                                                           # noqa: E402
from PySide6.QtCore import QSettings                                            # noqa: E402
from test_photo_groups32 import scene                                           # noqa: E402
from tone_relay import desktop                                                  # noqa: E402


def main(work=None):
    app = desktop.QApplication([])
    with TemporaryDirectory(dir=work, ignore_cleanup_errors=True) as folder:
        photos, moment = Path(folder) / 'photos', datetime(2026, 12, 15, 9)
        photos.mkdir()
        for number in range(500):
            image = scene(number)
            for at in range(5):
                exif = Image.Exif()
                exif.get_ifd(0x8769)[36867] = moment.strftime('%Y:%m:%d %H:%M:%S')
                Image.fromarray(np.roll(image, 3 * at, 1).astype(np.uint8)).save(photos / f'{number:03}_{at}.jpg', quality=85, exif=exif)
                moment += timedelta(seconds=1)
            moment += timedelta(seconds=20)
        w = desktop.MainWindow(settings=QSettings(str(Path(folder) / 'p.ini'), QSettings.Format.IniFormat), data_dir=Path(folder) / 'data')
        w.show()
        w._set_gallery(True)

        def until(ready, what, do=lambda: None):
            begun = last = perf_counter()
            do()
            longest = 0.
            while True:
                app.processEvents()
                now = perf_counter()
                longest, last = max(longest, now - last), now
                if ready():
                    break
                sleep(.001)
            print(f'{what}: {perf_counter() - begun:.2f} s, the longest time without an answer {longest * 1000:.0f} ms')
        idle = lambda: not w.jobs and not w.thumbnail_running and not w.thumbnail_timer.isActive() and not w.groups.timer.isActive() and w.groups.job is None
        until(lambda: len(w.photos) == 2500 and idle(), 'the folder opened, its thumbnails made', lambda: w.browse_folder(photos))
        until(idle, 'grouped', lambda: w.groups.set_on(True))
        print(len(w.groups.found), 'groups of', sorted({len(group) for group in w.groups.found}))
        until(idle, 'all folded', lambda: w.groups.fold_all(True))
        print(len(w.photos), 'photos in the list')
        until(idle, 'one opened', w.groups.toggle)
        until(idle, 'all opened', lambda: w.groups.fold_all(False))
        until(idle, 'the folder without any change opened again', lambda: w.browse_folder(photos))
        w.close()
        while not w.closed:
            app.processEvents()


if __name__ == '__main__':
    main(*sys.argv[1:2])
