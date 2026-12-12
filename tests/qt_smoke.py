"""Exercise the actual Qt editing flow with a dedicated app profile."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import os

import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication

from tone_relay.desktop import EditSettings, MainWindow, PhotoChange
from tone_relay.develop_dialog import DevelopDialog
from tone_relay.film_negative import Negative
from tone_relay.raw_engine import LEGACY, RawOptions


def wait_for(app, predicate, message):
    end = monotonic() + 30
    while monotonic() < end:
        app.processEvents()
        if predicate():
            return
        sleep(.01)
    raise AssertionError(message)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path)
    options = parser.parse_args()
    with TemporaryDirectory() as folder:
        os.environ['XDG_DATA_HOME'] = folder
        os.environ['XDG_CONFIG_HOME'] = folder
        app = QApplication([])
        app.setOrganizationName('ToneRelayQA')
        app.setApplicationName('ToneRelay-Qt-Smoke')
        app.setQuitOnLastWindowClosed(False)
        win = MainWindow()
        errors = []
        win._alert = lambda title, error: errors.append((title, error))
        win.show()
        file = Path(folder) / 'negative.png'
        gradient = np.broadcast_to(np.linspace(221, 82, 260, dtype=np.uint8), (195, 260))
        Image.fromarray(np.stack((gradient, gradient // 2, gradient // 3), axis=-1)).save(file)
        win.add_files([str(file)])
        wait_for(app, lambda: win.current is not None and win.preview_pixels is not None, 'First preview')
        shot = win.current
        original = shot.photo.image.copy()
        trial = DevelopDialog(win, shot, 1)
        trial.negative_mode.setCurrentIndex(trial.negative_mode.findData('color'))
        trial.show()
        trial.preview()
        wait_for(app, lambda: trial.result is not None, 'Film A/B preview')
        assert not np.array_equal(original, trial.result.image)
        raw, negative = trial.changes()
        assert raw == LEGACY
        assert negative.mode == 'color'
        trial.accept()
        entry = PhotoChange.apply(shot, negative=negative)
        win._record_edit('底片轉正', (entry,))
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Negative applied')
        assert np.array_equal(win.preview_pixels, trial.result.image)
        win._undo()
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Negative undo')
        assert np.array_equal(win.preview_pixels, original)
        win._redo()
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Negative redo')
        assert not np.array_equal(win.preview_pixels, original)
        win._reset_selected_photos()
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Reset original')
        assert shot.negative == Negative()
        assert np.array_equal(win.preview_pixels, original)
        if options.raw:
            win.add_files([str(options.raw.resolve())])
            wait_for(app, lambda: win.current is not shot and win.preview_pixels is not None, 'RAW Legacy')
            camera = win.current
            change = PhotoChange.apply(camera, raw=RawOptions('fp32'))
            win._record_edit('RAW Engine 2.0', (change,))
            wait_for(app, lambda: camera.photo is not None and win.preview_pixels is not None, 'RAW FP32')
            assert camera.photo.diagnostics is not None
            assert camera.photo.diagnostics.method.startswith('FP32')
            win._undo()
            wait_for(app, lambda: camera.photo is not None and win.preview_pixels is not None, 'RAW undo')
            assert EditSettings.from_edit(camera).raw == LEGACY
            assert camera.photo.diagnostics is None
        assert not errors, errors
        win.close()
        wait_for(app, lambda: not win.isVisible(), 'Window closed')
        print('Qt preview, film A/B, undo, redo, reset, RAW engine and clean shutdown passed.')


if __name__ == '__main__':
    main()
