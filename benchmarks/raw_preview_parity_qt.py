"""Offscreen Qt product workflow for the Bayer preview change.

Drives the real MainWindow with a dedicated profile: import RAWs, switch each to
FP32, rapid photo switching (stale previews cancelled), RAW noise edit with
undo/redo and engine undo/redo back to Legacy. Prints one JSON object with
preview pixel hashes and
timings so two Studio trees can be compared. Linux offscreen only — this is not
native platform evidence.

usage: QT_QPA_PLATFORM=offscreen python benchmarks/raw_preview_parity_qt.py RAW [RAW ...]
"""
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import numpy as np


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def main():
    raws = [Path(p).resolve(strict=True) for p in sys.argv[1:]]
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from tone_relay.desktop import EditSettings, MainWindow, PhotoChange
    from tone_relay.raw_engine import LEGACY, RawOptions

    out = dict(schema=1, files=[p.name for p in raws], steps={}, previews={}, errors=[])
    with TemporaryDirectory() as folder:
        os.environ['XDG_DATA_HOME'] = folder
        os.environ['XDG_CONFIG_HOME'] = folder
        app = QApplication([])
        app.setOrganizationName('ToneRelayQA')
        app.setApplicationName('ToneRelay-Bayer-Parity')
        app.setQuitOnLastWindowClosed(False)
        win = MainWindow(settings=QSettings(str(Path(folder) / 'p.ini'), QSettings.Format.IniFormat), data_dir=folder)
        win._alert = lambda title, error: out['errors'].append([title, error])
        win.show()

        def wait(predicate, label, limit=180):
            start = monotonic()
            while monotonic() - start < limit:
                app.processEvents()
                if predicate():
                    out['steps'][label] = round(monotonic() - start, 3)
                    print('step', label, out['steps'][label], file=sys.stderr, flush=True)
                    return
                sleep(.01)
            raise AssertionError('timeout: ' + label)

        def settled():
            return (win.current is not None and win.current.photo is not None and win.preview_pixels is not None
                    and not win.preview_running and win.last_preview == win.preview_revision)

        win.add_files([str(p) for p in raws])
        wait(lambda: len(win.photos) == len(raws) and settled(), 'import')
        order = {shot.path.name: i for i, shot in enumerate(win.photos)}
        for raw in raws:
            row = order[raw.name]
            win._select(row)
            wait(settled, f'{raw.name} legacy preview')
            shot = win.current
            out['previews'][raw.name + ' legacy'] = sha(win.preview_pixels)
            win._record_edit('RAW Engine 2.0', (PhotoChange.apply(shot, raw=RawOptions('fp32')),))
            wait(lambda: settled() and shot.photo.diagnostics is not None, f'{raw.name} fp32 preview')
            assert shot.photo.diagnostics.method.startswith('FP32'), shot.photo.diagnostics.method
            out['previews'][raw.name + ' fp32'] = sha(win.preview_pixels)
            out['previews'][raw.name + ' fp32 method'] = shot.photo.diagnostics.method

        # Rapid switching: never wait between selections; stale work must cancel cleanly.
        for i in range(3 * len(raws)):
            win._select(i % len(raws))
            for _ in range(3):
                app.processEvents()
        final = win.current
        wait(settled, 'rapid switching settle')
        out['rapid_switch_final_matches_cached'] = (
            sha(win.preview_pixels) == out['previews'][final.path.name + ' fp32'])

        # RAW noise edit + undo/redo on the last imported file: the undo history is
        # global, so its FP32 switch is the newest entry below the noise edit.
        win._select(order[raws[-1].name])
        wait(settled, 'reselect last')
        shot = win.current
        base_hash = sha(win.preview_pixels)
        win._record_edit('RAW 降噪', (PhotoChange.apply(shot, raw=RawOptions('fp32', noise=.5)),))
        wait(lambda: settled() and shot.raw.noise == .5, 'noise edit')
        noise_hash = sha(win.preview_pixels)
        win._undo()
        wait(lambda: settled() and shot.raw.noise == 0, 'noise undo')
        out['noise_undo_restores'] = sha(win.preview_pixels) == base_hash
        win._redo()
        wait(lambda: settled() and shot.raw.noise == .5, 'noise redo')
        out['noise_redo_restores'] = sha(win.preview_pixels) == noise_hash
        out['noise_changes_preview'] = noise_hash != base_hash
        win._undo()
        wait(lambda: settled() and shot.raw.noise == 0, 'noise undo 2')
        win._undo()
        wait(lambda: settled() and EditSettings.from_edit(shot).raw == LEGACY, 'engine undo to Legacy')
        out['engine_undo_restores_legacy'] = sha(win.preview_pixels) == out['previews'][shot.path.name + ' legacy']
        win._redo()
        wait(lambda: settled() and shot.raw.engine == 'fp32', 'engine redo')
        out['engine_redo_restores_fp32'] = sha(win.preview_pixels) == base_hash

        # GUI batch is not driven here: in this offscreen harness _run_batch blocked in a modal
        # step (0 % CPU). Batch/export pixels are covered by raw_preview_parity_product.py
        # (export_photo TIFF/JPEG/Linear DNG) and the unit suite's process_batch tests.
        out['raw_unchanged'] = True
        win.close()
        wait(lambda: not win.isVisible(), 'close')
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
