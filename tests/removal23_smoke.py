"""Qt acceptance checks. Optional --people needs a real two-person fixture and bundled ONNX weights."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tone_relay.desktop import MainWindow
from tone_relay.edit_state import EditSettings, decode_state, encode_state


def wait(app, ready, timeout=120):
    start = monotonic()
    while not ready():
        if monotonic()-start >= timeout:
            raise TimeoutError('Removal workspace operation timed out')
        app.processEvents()
        sleep(.01)
    app.processEvents()
    return monotonic()-start


def run(app, w, fixture, modnet=False):
    w.add_files([str(fixture)])
    wait(app, lambda: w.current and w.preview_pixels is not None)
    w._change_page(5)
    panel, canvas = w.removal, w.canvas
    before = w.preview_pixels.copy()
    point = lambda xy: canvas._view_point(xy, canvas.photo_rect()).toPoint()
    rendered = lambda: w.last_preview == w.preview_revision and not w.preview_running
    click = lambda xy: QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point(xy))

    if fixture.name != 'spot.png':
        panel.choose('people')
        panel.detect.click()
        detection = wait(app, lambda: panel.cancel is None)
        assert len(panel.people) >= 2, panel.message.text()
        print(f'Detected {len(panel.people)} people in {detection:.2f}s', flush=True)
        panel.none.click()
        main = panel.people[0]
        click(main.pin)
        assert main.id not in panel.keep
        click(main.pin)
        panel.all.click()
        assert main.id in panel.keep
        assert not panel.mask[main.mask >= .2].any()
        assert not w.current.strokes
        np.testing.assert_array_equal(w.preview_pixels, before)
        expected = panel.mask.copy()
        panel.apply.click()
        elapsed = wait(app, rendered)
        assert not w.preview_failed
        after = w.preview_pixels.copy()
        assert np.any(after != before)
        np.testing.assert_array_equal(after[expected == 0], before[expected == 0])
        assert w.current.strokes[-1].selection.method == 'lama'
        print(f'Local LaMa removal in {elapsed:.2f}s. No changes outside the approved mask.', flush=True)
        w._undo()
        wait(app, rendered)
        np.testing.assert_array_equal(w.preview_pixels, before)
        w._redo()
        wait(app, rendered)
        np.testing.assert_array_equal(w.preview_pixels, after)
        panel.retry.click()
        wait(app, rendered)
        assert not w.preview_failed and panel.candidates.count() == 2
        panel.candidates.activated.emit(0)
        wait(app, rendered)
        np.testing.assert_array_equal(w.preview_pixels, after)
        panel.strength.set_value(40)
        panel.mix.click()
        wait(app, rendered)
        assert w.current.strokes[-1].strength == .4
        np.testing.assert_array_equal(w.preview_pixels[expected == 0], before[expected == 0])
        panel.delete.click()
        wait(app, rendered)
        np.testing.assert_array_equal(w.preview_pixels, before)
        panel.choose('brush')
        panel.pick.click()
        click(main.pin)
        wait(app, lambda: panel.cancel is None)
        if panel.mask.any():
            print('AI click mask pixels:', np.count_nonzero(panel.mask), flush=True)
        else:
            print('AI click returned no component for this photo.', flush=True)
        assert not w.current.strokes
        panel.choose('background')
        panel.select_bg.click()
        wait(app, lambda: panel.cancel is None)
        assert panel.mask.any()
        if modnet:
            from tone_relay.model_store import MODNET
            original = panel.mask.copy()
            panel.bg_source.setCurrentIndex(panel.bg_source.findData('portrait'))
            panel.select_bg.click()
            wait(app, lambda: panel.cancel is None)
            np.testing.assert_array_equal(panel.mask, original)
            w.models.install(MODNET, source=modnet)
            panel.select_bg.click()
            wait(app, lambda: panel.cancel is None)
            assert 'MODNet FP32' in panel.message.text(), panel.message.text()
            assert panel.mask.shape == original.shape and (panel.mask != original).any()
            assert np.any((panel.mask > 0) & (panel.mask < 255))
            print('Portrait alpha:', panel.message.text(), flush=True)
        panel.bg_method.setCurrentIndex(panel.bg_method.findData('blur'))
        panel.apply.click()
        wait(app, rendered)
        assert not w.preview_failed and np.any(w.preview_pixels != before)
        w._undo()
        wait(app, rendered)

    for language in ('zh-Hant', 'zh-Hans', 'en'):
        w._select_language(language)
        app.processEvents()
        panel.choose('box')
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=point((.43, .44)))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=point((.57, .56)))
        assert panel.mask[panel.mask.shape[0]//2, panel.mask.shape[1]//2]
        panel.clear.click()
        assert not panel.apply.isEnabled()

    panel.choose('heal')
    if fixture.name == 'spot.png':
        panel.auto_dust.click()
        wait(app, lambda: panel.cancel is None)
        assert panel.mask[128, 170] == 255 and not w.current.strokes
        panel.clear.click()
    canvas.zoom_to(1.4)
    click((.5, .5))
    assert not w.current.strokes and panel.apply.isEnabled()
    panel.apply.click()
    wait(app, rendered)
    assert not w.preview_failed
    assert w.current.strokes[-1].selection.method == 'heal'
    assert np.any(w.preview_pixels != before)
    assert decode_state(encode_state(EditSettings.from_edit(w.current))).strokes == w.current.strokes
    panel.compare.click()
    assert canvas.mode == 'split'
    panel.compare.click()
    assert canvas.mode == 'after'
    w._undo()
    wait(app, rendered)
    np.testing.assert_array_equal(w.preview_pixels, before)
    w._change_page(0)
    assert not panel.overlay.isVisible()
    print('Qt removal workspace, brush, rectangle, comparison, persistence and undo passed.', flush=True)


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--people', type=Path)
    parser.add_argument('--modnet', type=Path, help='Directory containing the offline MODNet FP32 model.onnx')
    args = parser.parse_args()
    if args.modnet and not args.people:
        parser.error('--modnet requires --people with a real photograph')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        fixture = args.people
        if not fixture:
            fixture = folder / 'spot.png'
            rgb = np.full((256, 340, 3), 135, np.uint8)
            rgb[126:130, 168:172] = 22
            Image.fromarray(rgb).save(fixture)
        assert fixture.is_file()
        window = MainWindow(settings=QSettings(str(folder / 'settings.ini'), QSettings.Format.IniFormat), data_dir=tmp)
        errors = []
        window._alert = lambda *message: errors.append(message)
        window.show()
        try:
            run(app, window, fixture, args.modnet)
            assert not errors, errors
        finally:
            window.close()
            wait(app, lambda: not window.jobs and not window.isVisible())
