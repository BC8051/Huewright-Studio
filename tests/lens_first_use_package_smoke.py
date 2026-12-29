"""The owner's hang of 2026-12-20, as a check on the packaged app with its real models.

Sequence of the report: open a RAW and, while its first preview is still rendering, switch Lens Blur on. In build
2.5.0-dev.1 @ 938e7b7 a worker then created the BiRefNet Lite session with the Core ML provider; ONNX Runtime kept
Python's global lock while Core ML compiled the model and the window did not respond for more than 31 s on an M4
(the hosted runners needed 67 s and 205 s for the same compile).

This runs in a fresh process, so the sessions are created here for the first time, and measures how long the
interface thread could not run (tone_relay.ui_watch).

usage: lens_first_use_package_smoke.py RAW RECEIPT.json
"""
import json
from pathlib import Path
import platform
from shutil import copy2
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from tone_relay import __release__
from tone_relay.desktop import MainWindow

# A stall the owner would call a freeze. The compile this guards against took 31 s and more; session creation on
# the CPU also keeps the lock, for as long as the model takes to load (reported in the receipt).
LIMIT = 15.


def wait(app, predicate, window, seconds=400):
    deadline = monotonic() + seconds
    while not predicate():
        app.processEvents()
        if monotonic() > deadline:
            raise TimeoutError(window.status.text())
        sleep(.01)


def main(raw, receipt):
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory(prefix='tonerelay-lens-first-') as folder:
        root = Path(folder).resolve()
        raw = Path(copy2(raw, root))                # (3.1 writes the edits beside the photo: the next check would open them)
        w = MainWindow(settings=QSettings(str(root / 'preferences.ini'), QSettings.Format.IniFormat), data_dir=root)
        w.show()
        w.add_files([str(raw)])
        wait(app, lambda: w.current is not None and w.lens_panel.apply.isEnabled(), w)
        rendering = bool(w.preview_running or w.preview_pixels is None or w.last_preview != w.preview_revision)
        w.ui_watch.reset()
        started = monotonic()
        w._open_tool('lens')
        w.lens_panel.apply.click()                                   # the click of the report

        def settled():
            return (w.preview_pixels is not None and not w.preview_running
                    and w.last_preview == w.preview_revision and '_lens' in (w.display_ai_mattes or {}))
        wait(app, lambda: settled() or w.preview_failed, w)
        seconds = round(monotonic() - started, 2)
        stalls = list(w.ui_watch.stalls)
        longest = round(w.ui_watch.longest, 2)
        assert not w.preview_failed, w.status.text()
        lens = w.current.optics.lens
        maps = w.display_ai_mattes['_lens']
        assert lens.enabled, lens
        data = {'platform': platform.platform(), 'architecture': platform.machine(), 'release': __release__,
                'lens_switched_on_while_first_preview_rendered': rendering,
                'seconds_to_lens_preview': seconds, 'longest_interface_stall_seconds': longest,
                'stalls': stalls, 'limit_seconds': LIMIT,
                'lens_models': maps.versions, 'inference_backends': maps.backends}
        receipt.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(data, ensure_ascii=False), flush=True)
        if not rendering:       # recorded, not fatal: the session creation is the same either way
            print('note: the first preview had already finished when Lens Blur was switched on', flush=True)
        assert longest < LIMIT, f'interface thread held for {longest} s while Lens Blur started: {stalls}'
        w.close()
        wait(app, lambda: not w.isVisible(), w)
    print('Lens Blur first use during the first preview render: interface stayed responsive', flush=True)


if __name__ == '__main__':
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
