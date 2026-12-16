"""Offscreen Qt smoke of the F5 controls with real model planes from photo_eval.

Real MainWindow, real preview/render path, real undo/redo; the analysis step
returns the recorded planes (DA V2 FP32, U2-Net-P, MODNet) for the same input
so the run needs no inference. Saves window grabs for the review.
"""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

import numpy as np
import tifffile


def main(folder, out):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from tone_relay.desktop import MainWindow
    from tone_relay.lens_analysis import LensMaps, prepare_lab
    app = QApplication.instance() or QApplication([])
    a = np.load(folder / 'analysis.npz')
    raw = LensMaps(a['fp32'], a['subject'], a['modnet'], ('CPU', 'CPU', 'MODNet FP32 · CPU'), ())

    def analyze(image, settings, **_):
        return prepare_lab(image, raw, settings)

    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, patch('tone_relay.lens_analysis.analyze', side_effect=analyze):
        root = Path(tmp)
        photo = root / 'input.tif'
        tifffile.imwrite(photo, tifffile.imread(folder / 'input.tif'), photometric='rgb')
        w = MainWindow(settings=QSettings(str(root / 'p.ini'), QSettings.Format.IniFormat), data_dir=tmp)
        w.resize(1500, 950)
        w.show()

        def wait(pred, limit=120):
            end = monotonic() + limit
            while not pred() and monotonic() < end:
                app.processEvents()
                sleep(.01)
            if not pred():
                raise TimeoutError(w.status.text())

        def settle():
            wait(lambda: w.preview_revision == w.last_preview)
            if w.preview_failed:
                raise RuntimeError(w.status.text())

        w.add_files([str(photo)])
        wait(lambda: w.current and w.preview_pixels is not None)
        w._open_tool('lens')
        p = w.lens_panel
        p.apply.click()
        settle()
        r1 = w.preview_pixels.copy()
        p.lab.click()
        settle()
        p.matte.click() if not w.current.optics.lens.alpha_model else None
        settle()
        assert p.layers.isVisible()
        p.layers.click()
        settle()
        lens = w.current.optics.lens
        assert lens.layers and lens.renderer == 2, lens
        f5 = w.preview_pixels.copy()
        assert not np.array_equal(f5, r1)
        w.grab().save(str(out / 'f5-panel.png'))
        w._undo()
        settle()
        assert not w.current.optics.lens.layers
        w._redo()
        settle()
        assert w.current.optics.lens.layers
        np.testing.assert_array_equal(w.preview_pixels, f5)
        p.viz.click()
        settle()
        w.grab().save(str(out / 'f5-depth-view.png'))
        w._save_catalog()
        print('gui smoke ok', lens.alpha_model, p.maps.evidence.mode if p.maps is not None and p.maps.evidence else None)
        w.close()


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('folder', type=Path)
    p.add_argument('out', type=Path)
    main(**vars(p.parse_args()))
