"""How long the program does not answer while a card of 2500 photos is read, planned and imported (3.2, orders 4-7).

    python benchmarks/card_import32/window.py [folder to work in]"""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from PySide6.QtCore import QSettings                                            # noqa: E402
from test_card_import32 import photo                                            # noqa: E402
from tone_relay import card_import_dialog, desktop                              # noqa: E402
from tone_relay.card_import import Card                                         # noqa: E402


def main(work=None):
    app = desktop.QApplication([])
    with TemporaryDirectory(dir=work, ignore_cleanup_errors=True) as folder:
        base = Path(folder)
        card, target, second = (base / name for name in ('card', 'photos', 'backup'))
        for number in range(2500):
            photo(card / f'DCIM/{number // 999}/DSCF{number % 999 + 1:04}.JPG', number, size=200_000)
        target.mkdir()
        second.mkdir()
        card_import_dialog.cards = lambda: [Card(card, 'CARD', True)]
        w = desktop.MainWindow(settings=QSettings(str(base / 'p.ini'), QSettings.Format.IniFormat), data_dir=base / 'data')
        w.show()
        center = w.card_import

        def until(ready, what):
            begun = last = perf_counter()
            longest = 0.
            while not ready():
                app.processEvents()
                now = perf_counter()
                longest, last = max(longest, now - last), now
                sleep(.001)
            print(f'{what}: {perf_counter() - begun:.1f} s, the longest time without an answer {longest * 1000:.0f} ms')
        for _ in range(100):
            app.processEvents()
        w.settings.setValue('card_import/target', str(target))
        w.settings.setValue('card_import/second', str(second))
        w.settings.setValue('card_import/backup', True)
        w.settings.setValue('card_import/show_folder', False)
        idle = lambda: not center.timer.isActive() and not center.reading and not center.under_way and not w.jobs
        center.open()
        until(lambda: idle() and center.plan is not None, 'read and planned')
        center.dialog.role_text.setText('A')
        until(idle, 'another role typed')
        center.dialog.start_button.click()
        until(idle, 'imported into two places')
        print(center.result.copied, 'files,', dict(center.result.tally))
        center.look()
        until(idle, 'the same card once more')
        w.close()
        while not w.closed:
            app.processEvents()


if __name__ == '__main__':
    main(*sys.argv[1:2])
