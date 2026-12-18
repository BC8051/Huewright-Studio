"""Exercise the editor's grouped reference workflow on an isolated Qt profile."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from qt_smoke import wait_for
from test_color22 import scene_fixture
from tone_relay.desktop import MainWindow


def save(path, cast):
    Image.fromarray(np.rint(scene_fixture(cast) * 255).astype(np.uint8)).save(path)


def main():
    with TemporaryDirectory() as folder:
        os.environ['XDG_DATA_HOME'] = folder
        os.environ['XDG_CONFIG_HOME'] = folder
        root = Path(folder)
        source = root / 'original.png'
        references = tuple(root / f'reference-{index}.png' for index in range(3))
        save(source, 0.)
        for path, cast in zip(references, (.026, .024, -.035)):
            save(path, cast)
        original_bytes = source.read_bytes()

        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        settings = QSettings(str(root / 'profile.ini'), QSettings.Format.IniFormat)
        win = MainWindow(settings=settings, data_dir=folder)
        errors = []
        win._alert = lambda title, error: errors.append((title, error))
        win.show()
        win.add_files([str(source)])
        wait_for(app, lambda: win.current is not None and win.preview_pixels is not None, 'Source preview')
        original = win.preview_pixels.copy()

        def load_group():
            win._load_reference(references[0], paths=references, weights=(100, 100, 100))
            wait_for(app, lambda: win.reference is not None and not win.reference_loading, 'Reference group')

        def settled():
            return win.last_preview == win.preview_revision and win.preview_pixels is not None

        load_group()
        win.match_button.click()
        wait_for(app, lambda: win.current.match is not None and settled(), 'First fit')
        matched = win.preview_pixels.copy()
        assert not np.array_equal(matched, original)
        history = len(win.undo_history)
        win.match_button.click()
        app.processEvents()
        assert len(win.undo_history) == history
        np.testing.assert_array_equal(win.preview_pixels, matched)

        win._undo()
        wait_for(app, lambda: win.current.match is None and settled(), 'Undo fit')
        np.testing.assert_array_equal(win.preview_pixels, original)
        win._redo()
        wait_for(app, lambda: win.current.match is not None and settled(), 'Redo fit')
        np.testing.assert_array_equal(win.preview_pixels, matched)

        load_group()
        win.match_button.click()
        wait_for(app, lambda: win.current.reference_epoch == win.reference_epoch and settled(), 'Fresh fit')
        np.testing.assert_array_equal(win.preview_pixels, matched)
        assert source.read_bytes() == original_bytes
        assert not errors, errors
        win.close()
        wait_for(app, lambda: not win.isVisible(), 'Window closed')
        print('Grouped reference import, visible image change, no repeat stacking, undo, redo and clean shutdown passed.')


if __name__ == '__main__':
    main()
