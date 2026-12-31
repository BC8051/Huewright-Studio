"""Exercise a clean extracted native app with real bundled models and a pinned RAW."""
from hashlib import file_digest
import json
from pathlib import Path
import platform
from shutil import copy2
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import numpy as np
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
import tifffile

from tone_relay import __build__, __release__
from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.desktop import MainWindow
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay.model_store import BIREFNET, DEPTH_FP32, SUBJECT, store


def wait(app, predicate, window, seconds=150):
    deadline = monotonic() + seconds
    while not predicate():
        app.processEvents()
        if monotonic() > deadline:
            raise TimeoutError(window.status.text())
        sleep(.02)


def digest(path):
    with path.open('rb') as handle:
        return file_digest(handle, 'sha256').hexdigest()


def main(raw, receipt):
    assert (__release__, __build__) == ('3.2.0', 32000)
    before = digest(raw)
    assert before == 'b2a067e7fda16338f15c2532caa12b238b2415dc1c75a96a6d24d3445cfd0ae3'
    accelerator.set_enabled(False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory(prefix='tonerelay-lens-qa-') as folder:
        root = Path(folder).resolve()
        raw = Path(copy2(raw, root))                # (3.1 writes the edits beside the photo: the next check would open them)
        settings = QSettings(str(root / 'preferences.ini'), QSettings.Format.IniFormat)
        w = MainWindow(settings=settings, data_dir=root)
        w.show()
        w.add_files([str(raw)])

        def settled():
            return (w.current and w.preview_pixels is not None and not w.preview_running
                    and w.last_preview == w.preview_revision)
        wait(app, settled, w)
        assert w.current.photo.is_raw and not w.preview_failed
        source = w.preview_pixels.copy()
        # 2.5 new-edit defaults (lens_analysis.pin_models): grain matching, and subject selection v2 when the
        # bundled BiRefNet Lite is present and fits this machine; otherwise the 2.4 U²-Net subject.
        manager = store()
        birefnet_ready = manager.location(BIREFNET) is not None and manager.model_fits(BIREFNET)
        started = monotonic()
        w._open_tool('lens')
        w.lens_panel.apply.click()
        w.lens_panel.params['amount'].box.setValue(73)
        w.lens_panel.pupils.button(3).click()
        wait(app, settled, w)
        analysis_seconds = round(monotonic() - started, 2)
        assert not w.preview_failed, w.status.text()
        assert np.any(source != w.preview_pixels), 'Lens Blur did not alter the preview'
        lens = w.current.optics.lens
        maps = w.display_ai_mattes['_lens']
        assert lens.enabled and lens.amount == .73 and lens.shape == 'ring'
        assert lens.grain == 2, lens
        assert lens.subject_select == (2 if birefnet_ready else 1), (birefnet_ready, lens)
        subject = BIREFNET if birefnet_ready else SUBJECT
        assert maps.versions[:2] == (DEPTH_FP32.version, subject.version), maps.versions
        state = EditSettings.from_edit(w.current)
        w._undo()
        wait(app, settled, w)
        assert w.current.optics.lens != lens
        w._redo()
        wait(app, settled, w)
        assert w.current.optics.lens == lens
        w._save_catalog()
        assert w.catalog.read_many([raw])[raw].optics.lens == lens
        out, = export_photo(raw, root, 'lens-raw', Formats(tiff=True), build_cube(),
                            state.optics, state=state)
        with tifffile.TiffFile(out) as tiff:
            page = tiff.pages[0]
            assert page.shape == (5178, 7752, 3)
            assert page.dtype == np.uint16
            assert 34675 in page.tags
        assert digest(raw) == before
        w.close()
        wait(app, lambda: not w.isVisible(), w)
        data = {
            'platform': platform.platform(), 'architecture': platform.machine(),
            'release': __release__, 'source_raw': before, 'tiff_sha256': digest(out),
            'lens_models': maps.versions, 'inference_backends': maps.backends,
            'birefnet_ready': birefnet_ready, 'first_analysis_seconds': analysis_seconds,
            'checks': ['RAW open', 'visible Lens Blur change', 'Ring and Amount edit',
                       '2.5 new-edit defaults (grain matching, subject selection)',
                       'undo/redo', 'catalog persistence', 'full-size RGB16 ICC TIFF',
                       'original RAW unchanged'],
            'physical_m4_rtx3080': 'not tested', 'lightroom_parity': 'not tested',
        }
        receipt.write_text(json.dumps(data, indent=2) + '\n')
        print(json.dumps(data), flush=True)
        print('Packaged Lens Blur RAW edit and export passed', flush=True)


if __name__ == '__main__':
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
