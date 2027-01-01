"""Use the packaged Qt runtime and local ONNX weights without downloading any assets."""
import os
import platform
import runpy
import shutil
import subprocess
import sys
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestSuite, TextTestRunner

import numpy as np
import onnxruntime
from PIL import Image
import pillow_heif
import rawpy
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
import tifffile

from tone_relay import __build__, __release__, __version__
from tone_relay.ai_masks import clear_model_sessions, subject_probability
from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.depth import clear_sessions, depth_map
from tone_relay.desktop import ASSETS, MainWindow
from tone_relay.edit_state import CatalogMark, EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.lama import SIDE, clear_session, inpaint_patch
from tone_relay.model_dialog import ModelDialog
from tone_relay.model_store import BIREFNET, DEPTH_FP32, DEPTH_Q4, FULL_PACKAGE_MODELS, LAMA_FP32, SUBJECT
from tone_relay.imaging import load_photo
from tone_relay.raw_engine import RawOptions


def wait_for(app, condition):
    deadline = monotonic() + 60
    while not condition():
        app.processEvents()
        if monotonic() >= deadline:
            raise TimeoutError('The desktop editor did not finish the requested operation')
        sleep(.015)


def file_sha(path):
    with path.open('rb') as handle:
        return file_digest(handle, 'sha256').hexdigest()


def check_heif():
    assert pillow_heif.__version__ == '1.9.0', pillow_heif.__version__
    folder = os.environ.get('TR_RAW_QA')
    if not folder:
        return
    for name, bits, size in (('cat.hif', 10, (4240, 2832)), ('RGB_12__128x128.heif', 12, (128, 128))):
        path = Path(folder) / name
        before = file_sha(path)
        with path.open('rb') as source:
            container = pillow_heif.open_heif(source, convert_hdr_to_8bit=False, hdr_to_16bit=True)
            assert container.info['bit_depth'] == bits
        preview = load_photo(path, 440)
        assert preview.size == size and preview.image.dtype == np.uint16, name
        assert np.count_nonzero(preview.image % 257) > preview.image.size // 2, name
        assert file_sha(path) == before, name
        print(f'{name}: {bits}-bit decode with Pillow-HEIF {pillow_heif.__version__}', flush=True)


def check_xtrans_threads():
    """2.5 (option A): the macOS packages' LibRaw has OpenMP and the deterministic X-Trans schedule. Its X-Trans
    demosaic on every core must give exactly what one core gives, every time; elsewhere the 2.4 one-thread guard
    stays."""
    import hashlib
    from tone_relay import libraw_threads
    from tone_relay.imaging import open_raw
    folder = os.environ.get('TR_RAW_QA')
    if sys.platform != 'darwin':
        assert not libraw_threads.wavefront()
        print('X-Trans: one OpenMP thread (official RawPy build on this platform)', flush=True)
        return
    assert rawpy.flags.get('OPENMP') and libraw_threads.wavefront(), rawpy.flags
    runtime = libraw_threads.omp_runtime()
    assert runtime is not None, 'the bundled OpenMP runtime did not load'
    cores = runtime.omp_get_max_threads()
    if not folder:
        print(f'X-Trans: deterministic parallel LibRaw, {cores} threads (no RAW fixtures here)', flush=True)
        return
    path = Path(folder) / 'X-T5.RAF'

    def develop(threads):
        runtime.omp_set_num_threads(threads)
        try:
            with open_raw(path) as raw:
                raw.unpack()
                with libraw_threads.deterministic(raw) as limited:
                    assert not limited
                    began = monotonic()
                    rgb = raw.postprocess(no_auto_bright=True, use_camera_wb=True, output_bps=16, gamma=(1., 1.),
                                          highlight_mode=rawpy.HighlightMode.Blend,
                                          output_color=rawpy.ColorSpace.ProPhoto)
                    return hashlib.sha256(rgb.tobytes()).hexdigest(), monotonic() - began
        finally:
            runtime.omp_set_num_threads(cores)
    serial, one = develop(1)
    runs = [develop(cores) for _ in range(3)]
    assert all(digest == serial for digest, _ in runs), (serial, runs)
    best = min(seconds for _, seconds in runs)
    print(f'X-Trans: X-T5 full-size LibRaw develop, 1 thread {one:.2f} s, {cores} threads {best:.2f} s '
          f'({one / best:.2f}x), 3 of 3 parallel runs equal to the serial result', flush=True)


def check_raw_open():
    """2.5 (owner's log of 2026-12-22): a worker opening a RAW must not hold Python's lock, or the window freezes
    while LibRaw reads the file. Upstream RawPy releases it on Windows; the macOS build carries the open_file
    patch and marks itself."""
    from tone_relay.imaging import open_file_releases_gil
    marked = bool(getattr(rawpy._rawpy, 'TONERELAY_OPEN_FILE_NOGIL', False))
    if sys.platform == 'darwin':
        assert marked, 'the packaged RawPy still holds the GIL in open_file'
    if sys.platform in ('darwin', 'win32'):
        assert open_file_releases_gil(), (sys.platform, marked)
        print(f'RAW open: LibRaw parses files without holding the GIL ({"patched" if marked else "upstream"} RawPy)',
              flush=True)
    else:
        print(f'RAW open: {"by path" if open_file_releases_gil() else "from memory"} on this platform', flush=True)


def check_raw_helper():
    """3.0.1: the program that unpacks Sony Compressed HQ and Nikon HE is in the package and runs there."""
    from tone_relay import cameras, raw_container, raw_unpack
    from tone_relay.imaging import quick_preview
    assert raw_unpack.available(), f'{raw_unpack.HELPER} is not in the package'
    said = subprocess.run([str(raw_unpack.HELPER), '--version'], capture_output=True, text=True, check=True, timeout=60).stdout
    print('RAW helper:', said.strip(), flush=True)
    folder = os.environ.get('TR_RAW_QA')
    for name in ('A7V-APSC-HQ.ARW', 'Z6III-HE.NEF') if folder else ():
        path = Path(folder) / name
        assert raw_container.packing(path), name
        photo = load_photo(path, 900)
        agreed = cameras.agreement(photo.image, quick_preview(path, 900))
        assert agreed > .9, (name, agreed)
        print(f'{name}: {photo.size}, as the camera shows it ({agreed:.3f})', flush=True)


def check_new_in_3(root):
    """3.0: what the one window and the program's own file window need of the packaged Qt, which is older than both:
    a local server that a second start reaches, and Qt's words for its file window in the two Chinese languages."""
    from PySide6.QtCore import QCoreApplication, QLibraryInfo
    from tone_relay import file_dialogs, one_window
    folder = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    for name in file_dialogs._QT_WORDS.values():
        words = file_dialogs._Words()
        assert words.load(name, str(folder)), (name, folder)
        assert words.translate('QFileDialog', '&New Folder') and not words.translate('Elsewhere', '&New Folder'), name
    first = one_window.OneWindow(root / 'one-window')
    assert first.first()
    asked = []
    first.receive(asked.append)
    code = ('import sys; from PySide6.QtCore import QCoreApplication; from tone_relay.one_window import OneWindow; '
            'app = QCoreApplication([]); one = OneWindow(sys.argv[1]); print(one.first(), one.tell(["photo.RAF"]))')
    try:                                # (a program of its own, as the second click is one)
        second = subprocess.Popen([sys.executable, '-B', '-s', '-X', 'utf8', '-c', code, str(root / 'one-window')],
                                  stdout=subprocess.PIPE, text=True)
        end = monotonic() + 60
        while second.poll() is None and monotonic() < end:
            QCoreApplication.processEvents()
            sleep(.01)
        if second.poll() is None:
            second.kill()
        answer = second.communicate()[0].strip()
        assert answer == 'False True' and asked == [['photo.RAF']], (answer, asked)
    finally:
        first.release()
    print('A second start reaches the first window; Qt has its file window in both Chinese languages', flush=True)


def raw_roundtrip(out):
    folder = os.environ.get('TR_RAW_QA')
    if not folder:
        print('RAW fixtures were not supplied to this developer smoke test', flush=True)
        return
    samples = (
        ('X-T5.RAF', 'b2a067e7fda16338f15c2532caa12b238b2415dc1c75a96a6d24d3445cfd0ae3', (5178, 7752)),
        ('a7RV-lossless-large.ARW', 'c294c388ad9bccbee169f87b9ceb661001515fb039d63f587dcabba76df5636d', (6374, 9566)),
        ('70D-full.CR2', '00e42517013bd043b7145001399bbc320a8ff235a6dcd16033580d8a130bee1e', (3670, 5496)),
    )
    settings = EditSettings(raw=RawOptions('fp32'))
    for name, sha, dimensions in samples:
        path = Path(folder) / name
        before = file_sha(path)
        assert before == sha
        begin = monotonic()
        preview = load_photo(path, 1320, raw_options=settings.raw)
        assert preview.is_raw and preview.diagnostics is not None
        assert preview.diagnostics.method.startswith('FP32'), (name, preview.diagnostics.fallback)
        assert max(preview.image.shape[:2]) == 1320
        target, = export_photo(path, out, path.stem, Formats(tiff=True), build_cube(), state=settings)
        with tifffile.TiffFile(target) as tiff:
            page = tiff.pages[0]
            assert page.dtype == np.uint16 and page.shape == (*dimensions, 3), (name, page.shape, page.dtype)
            assert 34675 in page.tags, name
        assert file_sha(path) == before
        target.unlink()
        print(f'{name}: native FP32 preview and full {dimensions[1]} × {dimensions[0]} 16-bit ICC TIFF '
              f'with original SHA-256 preserved ({monotonic()-begin:.2f}s)', flush=True)


def main():
    assert (__version__, __release__, __build__) == ('3.2.0', '3.2.0', 32000)
    print(platform.platform(), platform.machine(), 'ONNX Runtime', onnxruntime.__version__, flush=True)
    assert rawpy.__version__ == '0.28.0', rawpy.__version__
    print(f'RawPy {rawpy.__version__} · LibRaw {".".join(map(str, rawpy.libraw_version))}', flush=True)
    check_heif()
    check_xtrans_threads()
    check_raw_open()
    check_raw_helper()
    with TemporaryDirectory(prefix='tonerelay-qa-') as directory:
        root = Path(directory)
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        test_dir = Path(__file__).resolve().parent
        runpy.run_path(str(test_dir / 'test_updates23.py'))['simulate_update_check']()
        check_new_in_3(root)
        window = MainWindow(settings=QSettings(str(root / 'prefs.ini'), QSettings.Format.IniFormat),
                            data_dir=root)
        # wgpu's native backend must import (2.4.1: the Mac runtime lacked Rubicon-ObjC, so every wgpu path —
        # colour LUT and Lens Blur GPU — silently fell back to the CPU). A device is not required here.
        import wgpu.backends.wgpu_native  # noqa: F401
        # A hosted runner may have no usable hardware device.
        accelerator.set_enabled(False)
        for model in FULL_PACKAGE_MODELS:
            assert window.models.bundled_directory(model) is not None, model.label
        assert window.models.active('depth') is DEPTH_FP32
        assert window.models.active('inpaint') is LAMA_FP32
        window.show()
        app.processEvents()

        dialog_rows = []
        def read_library():
            dialog = app.activeModalWidget()
            if isinstance(dialog, ModelDialog):
                dialog_rows.extend(dialog.choice.topLevelItem(i).text(2)
                                   for i in range(dialog.choice.topLevelItemCount()))
                dialog.reject()
            elif not dialog_rows:           # (2.8: the library opens once a worker has read the models' files)
                QTimer.singleShot(50, read_library)
        QTimer.singleShot(50, read_library)
        window.left_rail.buttons['models'].click()
        wait_for(app, lambda: dialog_rows)
        # 16 since 2.5's RAW noise reduction model (RawNIND): fetched on request, never in a package, so the
        # embedded count below does not have it, and it is the second row that is not installed.
        # 17 and 15 since 2.8's scene model (EoMT Small), which is in every package.
        assert len(dialog_rows) == 17, dialog_rows
        assert sum('內附版' in row for row in dialog_rows) == 15, dialog_rows
        print('Opened Model Library from the main window; 15 embedded variants visible', flush=True)

        source = root / 'source.png'
        with Image.open(ASSETS / 'demo_source.jpg') as picture:
            picture.thumbnail((440, 440))
            picture.convert('RGB').save(source)
        original_file = source.read_bytes()
        window.add_files([str(source)])
        wait_for(app, lambda: window.current is not None and window.preview_pixels is not None)
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        runpy.run_path(str(test_dir / 'workspace23_smoke.py'))['exercise_workspace'](app, window)
        photo = window.current
        original_preview = window.preview_pixels.copy()
        window.nav.button(4).click()
        from tone_relay.tool_search import TOOLS
        assert not any(tool.key in ('light', 'shafts') for tool in TOOLS)
        assert window.canvas.light_gizmo is not None        # 3.1: the lamps are back, the old light shafts are not
        assert not window.studio_controls.isTabVisible(1)
        assert not any(key.startswith('relight') for key in window.optical_knobs)
        window.optical_knobs['diffusion_amount'].slider.setValue(28)
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        assert not window.preview_failed, window.status.text()
        state = EditSettings.from_edit(photo)
        assert not state.optics.studio_lights and not state.optics.light_shafts.active
        assert state.optics.diffusion_amount == .28
        assert decode_state(encode_state(state)).optics == state.optics
        path, = export_photo(source, root, 'diffused', Formats(tiff=True), build_cube(),
                             state.optics, state=state)
        np.testing.assert_array_equal(tifffile.imread(path), window.preview_pixels)
        assert source.read_bytes() == original_file
        window._undo()
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        np.testing.assert_array_equal(window.preview_pixels, original_preview)
        window._redo()
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        np.testing.assert_array_equal(tifffile.imread(path), window.preview_pixels)
        window.list.setCurrentRow(0)
        window.rating_menu.actions()[4].trigger()
        window._set_photo_mark(tag='test collection')
        assert photo.catalog_mark == CatalogMark(4, 'test collection')
        window.rating_filter.setCurrentIndex(5)
        assert not window.photos
        window.rating_filter.setCurrentIndex(4)
        assert window.photos == [photo]
        wait_for(app, lambda: window.current is photo and window.last_preview == window.preview_revision)
        print('No new lighting authoring; diffusion matched 16-bit export; album filter operated', flush=True)

        window.models.activate(DEPTH_Q4)
        quantized, provider = depth_map(original_preview, gpu=False)
        assert provider == 'CPU' and np.ptp(quantized) > .25
        window.models.rollback('depth')
        assert window.models.active('depth') is DEPTH_FP32
        print('Preview, non-destructive state, undo/redo, 16-bit TIFF and Q4 rollback verified', flush=True)

        with Image.open(ASSETS / 'demo_source.jpg') as picture:
            image = np.asarray(picture.convert('RGB').resize((SIDE, SIDE)))
        mask = np.zeros((SIDE, SIDE), np.uint8)
        mask[250:274, 312:332] = 1
        begin = monotonic()
        fp32 = window.models.model_path('inpaint')
        repaired = inpaint_patch(image, mask, required_model=fp32)
        assert repaired is not None
        assert np.mean(np.abs(repaired[mask > 0] - image[mask > 0] / 255.)) > .002
        print(f'Real LaMa FP32 CPU inpainting: {monotonic()-begin:.2f}s', flush=True)
        window.close()
        wait_for(app, lambda: not window.isVisible())
        assert window.catalog.read_many([photo.path])[photo.path].optics == state.optics
        assert window.catalog.read_marks([photo.path])[photo.path] == CatalogMark(4, 'test collection')
        print('Catalog saved and application closed cleanly', flush=True)
        clear_session()
        clear_sessions()
        clear_model_sessions()
        window.models.activate(BIREFNET)
        begin = monotonic()
        probability, provider, used = subject_probability(original_preview, gpu=False, strict=True)
        assert used is BIREFNET and provider == 'CPU'
        assert probability.ndim == 2 and np.isfinite(probability).all() and np.ptp(probability) > .3
        window.models.activate(SUBJECT)                 # (2.8: BiRefNet Lite is what is used by itself)
        assert window.models.active('subject') is SUBJECT
        window.models.rollback('subject')
        assert window.models.active('subject') is BIREFNET
        print(f'Real BiRefNet Lite CPU inference and subject rollback: {monotonic()-begin:.2f}s', flush=True)
        clear_model_sessions()
        raw_roundtrip(root)

        brush = runpy.run_path(str(test_dir / 'test_removal_brush.py'))['BrushWindowTests']
        outcome = TextTestRunner(verbosity=2).run(TestSuite([
            brush('test_confirm_undo_redo_and_export'),
            brush('check_lama_undo_redo_and_export'),
        ]))
        assert outcome.wasSuccessful() and outcome.testsRun == 2 and not outcome.skipped
        qa_dir = os.environ.get('TR_RAW_QA')
        if qa_dir:
            sample = Path(qa_dir) / '000000000872.jpg'
            pin = 'c2aa138ee3a59b057a7ba6fc5a6a18e62af531aa7dab78a7bfd33c1cd7e55eb6'
            sample = Path(shutil.copy2(sample, Path(root).resolve()))      # (3.1 writes the edits beside the photo)
            assert file_sha(sample) == pin
            # Open a new window and catalog for the removal workflow.
            prefs = QSettings(str(root / 'removal.ini'), QSettings.Format.IniFormat)
            removal_window = MainWindow(settings=prefs, data_dir=root / 'removal')
            removal_window.show()
            try:
                removal_checks = runpy.run_path(str(test_dir / 'removal23_smoke.py'))
                removal_checks['run'](app, removal_window, sample)
                removal_checks['verify_repair_recovery'](app, removal_window, sample)
                assert file_sha(sample) == pin
            finally:
                removal_window.close()
                wait_for(app, lambda: not removal_window.jobs and not removal_window.isVisible())
            print('2.3 interaction checks passed', flush=True)
            print('2.3.3 optical effects and repair checks passed', flush=True)


if __name__ == '__main__':
    main()
