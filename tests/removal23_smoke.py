"""Qt acceptance checks. Optional --people needs a real two-person fixture and bundled ONNX weights."""
from argparse import ArgumentParser
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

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
    rendered = lambda: panel.cancel is None and w.last_preview == w.preview_revision and not w.preview_running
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


def verify_repair_recovery(app, window, fixture):
    """Run the Qt repair entry points with installed, verified weights."""
    import tifffile

    from tone_relay import lama
    from tone_relay.color import build_cube
    from tone_relay.exports import Formats, export_photo
    from tone_relay.model_store import LAMA_COMPACT, LAMA_FP32

    def source_sha():
        with fixture.open('rb') as stream:
            return file_digest(stream, 'sha256').hexdigest()

    checksum = source_sha()
    panel, canvas = window.removal, window.canvas
    before = window.preview_pixels.copy()
    history = len(window.undo_history)
    assert window.current.strokes == ()
    window._select_language('zh-Hant')
    window._change_page(5)
    panel.choose('box')

    def point(xy):
        return canvas._view_point(xy, canvas.photo_rect()).toPoint()

    def rendered():
        return (panel.cancel is None and window.spot_abort is None
                and window.last_preview == window.preview_revision and not window.preview_running)

    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=point((.25, .20)))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=point((.72, .67)))
    approved = panel.mask.copy()
    assert 50_000 < np.count_nonzero(approved) < approved.size
    window.models.activate(LAMA_COMPACT)
    lama.clear_session()
    with patch.object(lama, '_open_session', side_effect=RuntimeError('Injected allocation failure')) as setup:
        panel.apply.click()
        assert panel.repairing and not window.current.strokes
        wait(app, lambda: panel.cancel is None)
        assert '已重建一次' in panel.message.text()
        assert setup.call_count == 2
    np.testing.assert_array_equal(panel.mask, approved)
    np.testing.assert_array_equal(window.preview_pixels, before)
    assert len(window.undo_history) == history and panel.apply.isEnabled()

    open_real = lama._open_session
    entered, release = Event(), Event()

    def pause_at_model(path):
        entered.set()
        if not release.wait(30):
            raise TimeoutError('The Qt cancellation probe was not released')
        return open_real(path)

    with patch.object(lama, '_open_session', side_effect=pause_at_model):
        panel.apply.click()
        try:
            wait(app, entered.is_set, timeout=25)
            panel.stop.click()
            assert '已取消修復' in panel.message.text()
        finally:
            release.set()
        wait(app, lambda: not window.jobs)
    np.testing.assert_array_equal(panel.mask, approved)
    assert not window.current.strokes and panel.apply.isEnabled()

    lama.clear_session()
    attempts = []

    def recover(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise RuntimeError('Injected one-time session allocation failure')
        return open_real(path)

    start = monotonic()
    with patch.object(lama, '_open_session', side_effect=recover):
        panel.apply.click()
        wait(app, rendered)
        assert len(attempts) == 2 and attempts[0] == attempts[1]
    print(f'Qt large object repair, compact LaMa CPU, including failed session retry: {monotonic()-start:.2f}s', flush=True)
    assert not window.preview_failed
    after = window.preview_pixels.copy()
    committed = window.current.strokes
    assert len(committed) == 1 and committed[0].selection.model == LAMA_COMPACT.version
    assert len(window.undo_history) == history + 1
    assert np.any(before[approved > 0] != after[approved > 0])
    np.testing.assert_array_equal(before[approved == 0], after[approved == 0])
    window._undo()
    wait(app, rendered)
    np.testing.assert_array_equal(window.preview_pixels, before)
    window._redo()
    wait(app, rendered)
    np.testing.assert_array_equal(window.preview_pixels, after)
    assert window.current.strokes == committed

    root = window.models.root.parent
    window._save_catalog()
    reopened = MainWindow(settings=QSettings(str(root / 'reopened.ini'), QSettings.Format.IniFormat), data_dir=root)
    reopened.show()
    try:
        reopened.add_files([str(fixture)])
        wait(app, lambda: reopened.current and reopened.preview_pixels is not None
             and reopened.last_preview == reopened.preview_revision and not reopened.preview_running)
        assert reopened.current.strokes == committed and not reopened.preview_failed
        np.testing.assert_array_equal(reopened.preview_pixels, after)
        state = EditSettings.from_edit(reopened.current)
        with TemporaryDirectory() as output:
            outputs = export_photo(fixture, output, 'Repair', Formats(tiff=True),
                                   build_cube(state.match, state.tone / 100, state.chroma / 100,
                                              state.skin / 100, state.grade, film=state.film),
                                   optics=state.optics, retouch=state.portrait, strokes=state.strokes, state=state)
            native = tifffile.imread(outputs[0])
            np.testing.assert_array_equal(native, after)
        reopened.canvas.actual_size()
        assert abs(reopened.canvas.native_scale() - 1.) < 1.e-6
        if reopened.canvas.needs_detail():
            wait(app, lambda: reopened.canvas.detail_after is not None)
            np.testing.assert_array_equal(reopened.canvas.detail_after.pixels, native)
        else:
            np.testing.assert_array_equal(reopened.preview_pixels, native)
    finally:
        reopened.close()
        wait(app, lambda: not reopened.jobs and not reopened.isVisible())

    # A newly painted quick spot uses the model selected at the time of editing.
    window._undo()
    wait(app, rendered)
    window._change_page(2)
    window.portrait_tabs.button(3).click()
    window.brush_picker.setCurrentIndex(window.brush_picker.findData('ai_remove'))
    window.models.activate(LAMA_FP32)
    lama.clear_session()
    click = lambda: QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point((.72, .12)))
    with patch.object(lama, '_open_session', side_effect=RuntimeError('Injected quick brush failure')):
        click()
        wait(app, lambda: window.spot_abort is None)
        assert window.pending_spot is not None and window.retry_spot.isVisible()
    assert not window.current.strokes
    start = monotonic()
    window.retry_spot.click()
    wait(app, rendered)
    assert not window.preview_failed and window.pending_spot is None
    quick = window.current.strokes[-1]
    assert quick.kind == 'region' and quick.selection.model == LAMA_FP32.version
    target = quick.selection.mask() > 0
    assert np.any(window.preview_pixels[target] != before[target])
    np.testing.assert_array_equal(window.preview_pixels[~target], before[~target])
    assert source_sha() == checksum
    print(f'Qt portrait spot repair, FP32 LaMa CPU, with retained stroke: {monotonic()-start:.2f}s', flush=True)
    print('Repair failure, cancellation, pinned retry, undo/redo, real catalog reopen, 100% and TIFF passed.', flush=True)


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--people', type=Path)
    parser.add_argument('--modnet', type=Path, help='Directory containing the offline MODNet FP32 model.onnx')
    parser.add_argument('--recovery', action='store_true', help='Run additional compact and FP32 LaMa recovery tests')
    args = parser.parse_args()
    if args.modnet and not args.people:
        parser.error('--modnet requires --people with a real photograph')
    if args.recovery and not args.people:
        parser.error('--recovery requires the verified 621 × 640 COCO 872 photograph')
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
            if args.recovery:
                verify_repair_recovery(app, window, fixture)
            assert not errors, errors
        finally:
            window.close()
            wait(app, lambda: not window.jobs and not window.isVisible())
