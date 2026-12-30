"""How long the interface thread is held by filtering and sorting a folder of many photos (tone_relay/photo_filter.py).

    python benchmarks/filter_sort32/measure.py [FOLDER] [COUNT]

Without a folder one of COUNT (2500) small JPEG with the data of three cameras is made in the temporary folder. Nothing is
written beside the photos. "Held" is the longest time between two turns of the event loop while the step ran and .5 s after.
"""
import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np                                              # noqa: E402
from PIL import Image                                           # noqa: E402
from PySide6.QtCore import QSettings, QTimer                    # noqa: E402

LENSES = {('FUJIFILM', 'X-T5'): {'XF35mmF1.4 R': [35], 'XF56mmF1.2 R WR': [56], 'XF16-55mmF2.8 R LM WR': range(16, 56)},
          ('SONY', 'ILCE-7RM5'): {'FE 50mm F1.2 GM': [50], 'FE 70-200mm F2.8 GM OSS II': range(70, 201, 3)},
          ('Canon', 'Canon EOS R5'): {'RF85mm F1.2 L USM': [85]}}


def made(folder, count, bare=.02, seed=1):
    """`count` small JPEG; two in a hundred say nothing about how they were taken."""
    rand = random.Random(seed)
    pictures = [Image.fromarray(np.random.default_rng(n).integers(0, 255, (6, 8, 3), np.uint8)).resize((640, 480)) for n in range(8)]
    for index in range(count):
        exif = Image.Exif()
        if rand.random() >= bare:
            camera = rand.choice(list(LENSES))
            lens = rand.choice(list(LENSES[camera]))
            exif[271], exif[272] = camera
            detail = exif.get_ifd(0x8769)
            detail[36867] = (f'2026:12:{20 + index * 8 // count:02d} {8 + rand.randrange(12):02d}:{rand.randrange(60):02d}:'
                             f'{rand.randrange(60):02d}')
            detail[42036], detail[34855] = lens, rand.choice((100, 160, 400, 800, 1600, 3200, 6400, 12800))
            detail[37386] = float(rand.choice(LENSES[camera][lens]))
        pictures[index % 8].save(folder / f'DSCF{index:05d}.JPG', quality=80, exif=exif)


def main():
    import tone_relay.desktop as desktop
    from tone_relay.photo_filter import Wanted
    again = sys.argv[1:2] == ['--again']            # (the next start is a process of its own)
    work = TemporaryDirectory(ignore_cleanup_errors=True)
    data = Path(sys.argv[3]) if again else Path(work.name) / 'data'
    folder = (Path(sys.argv[2]) if again else
              Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].isdigit() else Path(work.name) / 'photos')
    if not again and (len(sys.argv) < 2 or sys.argv[1].isdigit()):
        folder.mkdir()
        made(folder, int(sys.argv[1]) if len(sys.argv) > 1 else 2500)
    app = desktop.Application(sys.argv[:1])
    app.setStyle('Fusion')
    app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
    turns, last = [], [perf_counter()]

    def turn():
        now = perf_counter()
        turns.append(now - last[0])
        last[0] = now
    clock = QTimer()
    clock.setInterval(0)
    clock.timeout.connect(turn)
    clock.start()

    def wait(done, seconds=180):
        end = monotonic() + seconds
        while not done():
            app.processEvents()
            if monotonic() > end:
                sys.exit('not done in time')

    def step(name, do, done=lambda: True):
        for _ in range(30):
            app.processEvents()
        turns.clear()
        began = last[0] = perf_counter()
        do()
        wait(done)
        spent, after = perf_counter() - began, monotonic() + .5
        wait(lambda: monotonic() > after)
        print(f'  {name:46}{spent * 1e3:8.0f} ms   held {max(turns) * 1e3:5.0f} ms   {len(window.photos)} photos')

    def opened():
        os.makedirs(data, exist_ok=True)
        settings = QSettings(str(data / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('beside/on', False)
        new = desktop.MainWindow(settings=settings, data_dir=str(data))
        new.resize(1380, 865)
        new.show()
        return new

    if again:
        window = opened()
        step('next start: open, kept data, by capture time', lambda: window.browse_folder(folder),
             lambda: len(window.photos) > 0 and window.folder)
        print('  waits for data:', window.sort_waits or 'no', '· kept file:',
              (data / 'facts' / 'facts.sqlite3').stat().st_size // 1024, 'KB')
        sys.stdout.flush()
        os._exit(0)
    count = sum(1 for path in folder.iterdir() if path.is_file())
    print(f'{count} files, {os.cpu_count()} processors')
    window = opened()
    step('open the folder, order by name', lambda: window.browse_folder(folder), lambda: len(window.photos) > 0 and window.folder)
    step('order by capture time: reading, then once', lambda: window._sort_chosen('taken'), lambda: not window.sort_waits)
    step('the other way round', lambda: window._sort_chosen('taken', True))
    step('by focal length', lambda: window._sort_chosen('focal'))
    step('by lens', lambda: window._sort_chosen('lens'))
    step('open the panel', window._facts_open)
    step('one camera, ISO 400 to 3200', lambda: window._facts_want(Wanted(camera='FUJIFILM X-T5', iso=(400, 3200))))
    step('filter off', lambda: window._facts_want(Wanted()))
    window.facts_panel.hide()
    step('select all', window.list.selectAll)
    step('all selected: by name', lambda: window._sort_chosen('name'))
    step('all selected: one camera', lambda: window._facts_want(Wanted(camera='SONY ILCE-7RM5')))
    step('filter off', lambda: window._facts_want(Wanted()))
    window._sort_chosen('taken')
    window.settings.sync()
    sys.stdout.flush()
    subprocess.run([sys.executable, __file__, '--again', str(folder), str(data)], check=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
