"""What the rules for photos that are opened first cost in a folder of 2500 (docs/studio/OPEN-RULES-3.2.md). From the root of the tree:

    python benchmarks/catalog32/measure_rules.py [photos]"""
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
from tone_relay.open_rules import Rule  # noqa: E402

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

    with TemporaryDirectory() as folder:
        top = Path(folder).resolve()
        photos = top / 'photos'
        photos.mkdir()
        for index in range(COUNT):
            Image.fromarray(np.full((24, 36, 3), index % 250, np.uint8)).save(photos / f'{index:05d}.jpg')

        def window():
            made = desktop.MainWindow(settings=QSettings(str(top / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(top / 'data'))
            made.show()
            made._set_gallery(True)
            began = perf_counter()
            made.browse_folder(photos)
            held = wait(lambda: len(made.photos) >= COUNT)
            print(f'  the folder opens in {1000 * (perf_counter() - began):.0f} ms, the window held {held:.0f} ms at most')
            wait(lambda: not made.jobs)
            made._facts_go()
            wait(lambda: not made._facts_missing())
            return made

        def close(made):
            made.close()
            wait(lambda: not made.isVisible())

        def opened(made, what):
            began = perf_counter()
            for shot in made.photos:
                made._read_external_settings(shot)
            print(f'  {what}: {1000 * (perf_counter() - began) / COUNT:.3f} ms a photo')
            held = wait(lambda: not made.jobs and not made.opened_due)
            print(f'    then the window held {held:.0f} ms at most')
        print('without a rule')
        made = window()
        opened(made, 'the settings of all photos are asked for, as by a batch')
        close(made)
        print('with two rules')
        made = window()
        made._set_rules([(None, Rule('a', kind='other', denoise=40)), (None, Rule('b', kind='other', preset=next(iter(desktop.BUILTINS))))])
        opened(made, 'the settings of all photos are asked for, as by a batch')
        assert sum(shot.given_look for shot in made.photos) == COUNT
        close(made)
        print('the next day: all photos were opened before')
        made = window()
        assert sum(shot.given_look for shot in made.photos) == COUNT
        began = perf_counter()
        made._set_rules([(key, rule) for key, rule in made.rule_rows][:1], again=True)
        print(f'  all are to be asked about anew: {1000 * (perf_counter() - began):.0f} ms')
        size = made.catalog.location.stat().st_size
        print(f'  the catalog has {size / COUNT:.0f} bytes a photo')
        close(made)


if __name__ == '__main__':
    main()
