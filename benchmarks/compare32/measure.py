"""How soon two photos are there side by side, how long the interface thread is held, and the memory (tone_relay/compare_view.py).

    python benchmarks/compare32/measure.py FOLDER [STEPS]

Goes through the photos of the folder in the real window, offscreen: the whole photos first, then at 100 % on the eyes. Nothing is
written to the photos or beside them.
"""
import os
from pathlib import Path
import resource
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from PySide6.QtCore import QSettings, QTimer                    # noqa: E402


def main():
    import tone_relay.desktop as desktop
    folder, steps = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 4
    data = TemporaryDirectory(ignore_cleanup_errors=True)
    app = desktop.Application(sys.argv[:1])
    app.setStyle('Fusion')
    app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
    settings = QSettings(str(Path(data.name) / 'p.ini'), QSettings.Format.IniFormat)
    settings.setValue('beside/on', False)
    window = desktop.MainWindow(settings=settings, data_dir=data.name)
    window.resize(1920, 1080)
    window.show()
    turns, last = [0.], [perf_counter()]

    def turn():
        now = perf_counter()
        turns.append(now - last[0])
        last[0] = now
    clock = QTimer()
    clock.setInterval(0)
    clock.timeout.connect(turn)
    clock.start()

    def wait(done, seconds=300):
        end = monotonic() + seconds
        while not done():
            app.processEvents()
            if monotonic() > end:
                sys.exit('not done in time')
    window.browse_folder(folder)
    wait(lambda: len(window.photos) > 1 and not window.thumbnail_running and not window.jobs)
    compare = window.compare

    def held(kind):
        """'seen': something of both photos is on the screen; the others: that work is done for both, where there is any."""
        for side, pane in enumerate(compare.panes):
            entry = compare.entries.get(pane.shot.path) if pane.shot is not None else None
            if pane.shot is None or entry is not None and kind in entry.failed:
                continue
            if (entry is None or kind == 'seen' and entry.best() is None or kind in ('wide', 'full')
                    and kind in compare._lacks(side) and 'full' not in entry.failed
                    or kind in ('small', 'eyes') and getattr(entry, kind) is None and 'small' not in entry.failed):
                return False
        return True

    def step(name, do, kinds):
        turns[:] = [0.]
        began = last[0] = perf_counter()
        do()
        first, times = perf_counter() - began, []
        for kind in kinds:
            wait(lambda: held(kind))
            times.append(f'{kind} {perf_counter() - began:5.2f} s')
        app.processEvents()
        names = ' | '.join(pane.shot.path.name for pane in compare.panes if pane.shot is not None)
        print(f'  {name:16}{"  ".join(times)}   call {first * 1e3:3.0f} ms, held {max(turns) * 1e3:3.0f} ms   {names}')
    print(f'{len(window.photos)} photos, {os.cpu_count()} processors')
    window.list.setCurrentRow(0)
    step('open', compare.enter, ('seen', 'small'))
    for _ in range(steps):
        step('next', lambda: compare.step(1), ('seen', 'small'))
    step('eyes, 100 %', lambda: compare.set_to_eyes(True), ('eyes', 'wide', 'full'))
    for _ in range(steps):
        step('last', lambda: compare.step(-1), ('seen', 'small', 'eyes', 'wide', 'full'))
    wait(lambda: compare.heavy is None and compare.light is None and not compare.timer.isActive())
    pictures = sum(image.sizeInBytes() for entry in compare.entries.values() for image in (entry.quick, entry.small, entry.wide, entry.full) if image)
    frames = sum(entry.developed.photo.image.nbytes for entry in compare.entries.values() if entry.developed)
    print(f'  held at the end: {len(compare.entries)} photos, {sum(e.full is not None for e in compare.entries.values())} at full size, '
          f'{(pictures + frames) >> 20} MB; the process at most {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 10} MB')
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
