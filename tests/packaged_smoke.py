"""Use the packaged Qt runtime and local ONNX weights without downloading any assets."""
import platform
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import numpy as np
import onnxruntime
from PIL import Image
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
import tifffile

from tone_relay import __version__
from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.depth import depth_map
from tone_relay.desktop import ASSETS, MainWindow
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.lama import SIDE, inpaint_patch
from tone_relay.model_dialog import ModelDialog
from tone_relay.model_store import DEPTH_FP32, DEPTH_Q4, FULL_PACKAGE_MODELS, LAMA_FP32


def wait_for(app, condition):
    deadline = monotonic() + 60
    while not condition():
        app.processEvents()
        if monotonic() >= deadline:
            raise TimeoutError('The desktop editor did not finish the requested operation')
        sleep(.015)


def main():
    assert __version__ == '2.1.0'
    print(platform.platform(), platform.machine(), 'ONNX Runtime', onnxruntime.__version__, flush=True)
    with TemporaryDirectory(prefix='tonerelay-qa-') as directory:
        root = Path(directory)
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        window = MainWindow(settings=QSettings(str(root / 'prefs.ini'), QSettings.Format.IniFormat),
                            data_dir=root)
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
        QTimer.singleShot(50, read_library)
        window.model_library_button.click()
        assert len(dialog_rows) == 13, dialog_rows
        assert all('內附版' in row for row in dialog_rows), dialog_rows
        print('Opened Model Library from the main window; 13 embedded variants visible', flush=True)

        source = root / 'source.png'
        with Image.open(ASSETS / 'demo_source.jpg') as picture:
            picture.thumbnail((440, 440))
            picture.convert('RGB').save(source)
        original_file = source.read_bytes()
        window.add_files([str(source)])
        wait_for(app, lambda: window.current is not None and window.preview_pixels is not None)
        photo = window.current
        original_preview = window.preview_pixels.copy()
        window.nav.button(4).click()
        amount = window.optical_knobs['relight']
        assert amount.isEnabled()
        begin = monotonic()
        amount.slider.setValue(73)
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        assert not window.preview_failed, window.status.text()
        assert photo.optics.relight == .73
        lit = window.preview_pixels.copy()
        assert np.count_nonzero(lit != original_preview) > lit.size // 10
        np.testing.assert_array_equal(photo.photo.image, original_preview)
        print(f'Real FP32 inference and Qt preview on a 440 px photo: {monotonic()-begin:.2f}s', flush=True)

        state = EditSettings.from_edit(photo)
        assert decode_state(encode_state(state)).optics == state.optics
        paths = export_photo(source, root, 'relit', Formats(tiff=True), build_cube(),
                             state.optics, state=state)
        np.testing.assert_array_equal(tifffile.imread(paths[0]), lit)
        assert source.read_bytes() == original_file
        window._undo()
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        np.testing.assert_array_equal(window.preview_pixels, original_preview)
        window._redo()
        wait_for(app, lambda: window.last_preview == window.preview_revision)
        np.testing.assert_array_equal(window.preview_pixels, lit)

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
        print('Catalog saved and application closed cleanly', flush=True)


if __name__ == '__main__':
    main()
