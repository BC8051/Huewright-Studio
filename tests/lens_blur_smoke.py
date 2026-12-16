"""Opt-in offline Qt test using real weights and the two cached Unsplash fixtures."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

import numpy as np
import tifffile
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from tone_relay.batch import process_batch
from tone_relay.desktop import MainWindow
from tone_relay.exports import Formats
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import Correction
from tone_relay.model_store import DEPTH_FP32, MODNET


def check(root, photos, models, lab=False, planes=False):
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    files = ('1508214751196-bcfd4ca60f91.jpg', '1441974231531-c6227db76b6e.jpg')
    paths = [copyfile(photos/source, root/f'{i}.jpg') for i, source in enumerate(files)]
    hashes = [sha256(p.read_bytes()).digest() for p in paths]

    def wait(condition):
        deadline = monotonic()+120
        while not condition():
            app.processEvents()
            if monotonic() > deadline:
                raise TimeoutError(w.status.text())
            sleep(.015)

    def settle():
        wait(lambda: w.last_preview == w.preview_revision and not w.preview_running)
        assert not w.preview_failed, w.status.text()

    def window():
        settings = QSettings(str(root/'settings.ini'), QSettings.Format.IniFormat)
        win = MainWindow(settings=settings, data_dir=str(root))
        for item in (DEPTH_FP32, MODNET):
            win.models.install(item, source=models/item.family/item.version)
        win.show()
        win.add_files(list(map(str, paths)))
        return win

    def close():
        w.close()
        wait(lambda: not w.isVisible())
        w.deleteLater()
        app.processEvents()

    w = window()
    try:
        wait(lambda: w.current and w.preview_pixels is not None)
        w._open_tool('lens')
        panel = w.lens_panel
        panel.apply.click()
        if lab:
            panel.lab.click()
            panel.params["foreground"].box.setValue(64)
            panel.params["background"].box.setValue(92)
        panel.matte.click()
        settle()
        maps = w.display_ai_mattes['_lens']
        assert maps.alpha is not None
        if planes:
            panel.separate.click()
            panel.change(gradient=(.5, .1, .5, .9))
            panel.sheets[1][1].setValue(55.)
            panel.full.click()
            assert w.current.optics.lens.full_plane
            settle()
            both = w.display_ai_mattes['_lens']
            assert both.alpha is maps.alpha and both.subject is maps.subject
            assert both.backing is not None
            assert w.current.optics.lens.planes == (.1, .55, .8)
            maps = both
        panel.params['amount'].box.setValue(73)
        panel.pupils.button(3).click()
        panel.change(strokes=(Correction('focus', ((.26, .5), (.3, .6))),))
        w._undo()
        assert not w.current.optics.lens.strokes
        w._redo()
        settle()
        assert maps is w.display_ai_mattes['_lens']
        lens = w.current.optics.lens
        if lab:
            assert (lens.renderer, lens.foreground, lens.background) == (2, .64, .92)
        assert lens.strokes and lens.amount == .73 and lens.shape == 'ring'
        first = w.preview_pixels.copy()
        w._save_catalog()
        wait(lambda: not w.jobs)
        assert w.catalog.read_many(paths)[paths[0]].optics.lens == lens
        print('cache, history, catalog', maps.versions, maps.backends, flush=True)
    finally:
        close()

    w = window()
    try:
        wait(lambda: w.current and w.preview_pixels is not None)
        settle()
        assert w.current.optics.lens == lens
        np.testing.assert_array_equal(first, w.preview_pixels)
        w._copy_photo_settings()
        w.list.setCurrentRow(1)
        wait(lambda: w.current and w.current.path == paths[1] and w.current.photo is not None)
        w._paste_photo_settings()
        settle()
        second = w.current.optics.lens
        assert second.shape == 'ring' and not second.strokes and second.mode == 'subject'
        assert not second.planes and not second.gradient
        assert w.display_ai_mattes['_lens'] is not maps
        w._undo()
        assert not w.current.optics.lens.enabled
        w._sync_lens(previous=True)
        settle()
        assert w.current.optics.lens == second
        expected = [first, w.preview_pixels.copy()]
        snapshots = tuple(w._snapshot(s) for s in w.photos)
        print('reopen, paste, previous', flush=True)
        with patch('tone_relay.lens_analysis.analyze', wraps=analyze) as calls:
            results = process_batch(snapshots, destination=root, formats=Formats(tiff=True), workers=1)
        assert len(results) == 2 and all(not r.problems for r in results), [r.problems for r in results]
        assert [c.kwargs['path'] for c in calls.call_args_list] == paths
        for i, result in enumerate(results):
            pixels = tifffile.imread(result.outputs[0])
            np.testing.assert_array_equal(pixels, expected[i])
            assert sha256(paths[i].read_bytes()).digest() == hashes[i]
            print('TIFF', i, pixels.shape, sha256(pixels.tobytes()).hexdigest(), flush=True)
    finally:
        close()


if __name__ == '__main__':
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    parser = argparse.ArgumentParser()
    parser.add_argument('photos', type=Path)
    parser.add_argument('models', type=Path)
    parser.add_argument('--lab', action='store_true')
    parser.add_argument('--planes', action='store_true')
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        check(Path(folder), args.photos, args.models, lab=args.lab or args.planes, planes=args.planes)
