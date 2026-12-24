"""Informational (Studio 2.5, owner report 2026-12-21: "the whole application stops while a RAW decodes, then comes
back"). Opens a RAW in a fresh editor window and, whenever the interface thread has not run for 0.4 s, writes every
thread's Python stack. Prints what it found; never fails a job.

The hosted macOS runners show one interface stall of about one second the first time a photo opens after start
(2.5 lens hang record: 0.8-1.2 s, cause not isolated). This names the code that holds the thread."""
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic, sleep

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def main():
    photo = Path(os.environ.get('TR_RAW_QA', '')) / 'X-T5.RAF'
    if not photo.is_file():
        print('diag_first_open: no X-T5.RAF in TR_RAW_QA', flush=True)
        return
    app = QApplication([])
    from tone_relay.desktop import MainWindow
    from tone_relay.ui_watch import Watchdog
    folder = Path(tempfile.mkdtemp(prefix='tr-diag-'))
    dump = (folder / 'stacks.txt').open('w', encoding='utf-8')
    last = [monotonic()]
    gaps = []

    def tick():
        now = monotonic()
        if now - last[0] > .15:
            gaps.append(round(now - last[0], 2))
        last[0] = now
        dog.beat()

    window = MainWindow(settings=QSettings(str(folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder)
    window.resize(1500, 950)
    window.show()
    settle = monotonic() + 1.
    while monotonic() < settle:                 # the window is built and idle before the photo is added
        app.processEvents()
        sleep(.003)
    window.ui_watch.reset()
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(10)
    last[0] = monotonic()
    # (Not faulthandler.dump_traceback_later: its watchdog can hang the thread that re-arms it, see ui_watch.)
    dog = Watchdog(dump.fileno(), .4, limit=60)
    began = monotonic()
    window.add_files([str(photo)])
    while monotonic() - began < 120:
        app.processEvents()
        sleep(.003)
        current = window.current
        if (current is not None and current.photo is not None and not window.preview_running
                and not window.jobs and window.last_preview == window.preview_revision):
            break
    dog.stop()
    timer.stop()
    dump.close()
    print(f'diag_first_open: photo ready after {monotonic() - began:.1f} s; interface gaps over 0.15 s: {gaps}; '
          f'recorded stalls: {window.ui_watch.stalls}', flush=True)
    text = (folder / 'stacks.txt').read_text(encoding='utf-8', errors='replace')
    blocks = [block for block in text.split('Timeout (') if block.strip()]
    print(f'diag_first_open: {len(blocks)} stack dump(s) taken while the interface thread was held', flush=True)
    for block in blocks[:4]:
        lines = [line for line in block.splitlines() if line.strip()]
        print('---', flush=True)
        print('\n'.join(lines[:60]), flush=True)
    window.close()
    app.processEvents()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:          # informational: never fail the job
        print('diag_first_open failed:', type(error).__name__, error, file=sys.stderr, flush=True)
