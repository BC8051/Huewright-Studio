"""Studio 2.4 Beta: exercise a clean extracted native app with Creative Rays + Lens Blur on a pinned 40 MP RAW.

Run inside the packaged runtime (scripts/verify_beta_24.py): bundled models, prebuilt native cores,
the real editor window (offscreen), per-light Kelvin and custom colour, Undo/Redo, catalog persistence
and a full-size RGB16 TIFF export with both tools on. Writes a JSON receipt.
"""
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
from tone_relay import creative_rays as R
from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.creative_rays.core import native as rays_native
from tone_relay.desktop import MainWindow
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay import color_native, lens_native


def wait(app, predicate, window, seconds=300):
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
    info = rays_native.info()
    assert info['prebuilt'], f'Creative Rays core was not the packaged library: {info}'
    lens = lens_native.status()
    colour = color_native.status()
    assert colour['active'] and colour['self_test'], f'colour core is not active in the package: {colour}'
    accelerator.set_enabled(False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    timings = {}
    with TemporaryDirectory(prefix='tonerelay-24-qa-') as folder:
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

        w._open_tool('rays')
        p = w.rays_panel
        assert p.native_ok, p.backend.text()
        begin = monotonic()
        p.apply.click()
        wait(app, settled, w)
        timings['rays_first_preview_s'] = round(monotonic() - begin, 2)
        assert not w.preview_failed, w.status.text()
        assert np.any(source != w.preview_pixels), 'Creative Rays did not alter the preview'
        begin = monotonic()
        p.kelvin.box.setValue(3200)
        wait(app, settled, w)
        timings['rays_kelvin_preview_s'] = round(monotonic() - begin, 2)
        p.add_button.click()
        p.colour_mode.button(1).click()
        p.hex.setText('#4d7cff')
        p.hex.editingFinished.emit()
        wait(app, settled, w)
        rays = w.current.optics.rays
        a, b = rays.parsed().lights
        assert (a.temperature, a.kelvin_model) == (3200., 'cie') and b.color_mode == 'custom'

        w._open_tool('lens')
        w.lens_panel.apply.click()
        w.lens_panel.params['amount'].box.setValue(60)
        w.lens_panel.params['background'].box.setValue(80)
        wait(app, settled, w)
        assert not w.preview_failed, w.status.text()
        state = EditSettings.from_edit(w.current)
        assert state.optics.rays == rays and state.optics.lens.enabled and state.optics.lens.background == .8

        w._undo()
        wait(app, settled, w)
        assert w.current.optics.lens.background != .8
        w._redo()
        wait(app, settled, w)
        assert w.current.optics == state.optics
        w._save_catalog()
        saved = w.catalog.read_many([raw])[raw].optics
        assert saved.rays == rays and saved.lens == state.optics.lens

        begin = monotonic()
        out, = export_photo(raw, root, 'rays-lens-raw', Formats(tiff=True), build_cube(), state.optics, state=state)
        timings['export_40mp_rays_lens_s'] = round(monotonic() - begin, 1)
        with tifffile.TiffFile(out) as tiff:
            page = tiff.pages[0]
            assert page.shape == (5178, 7752, 3) and page.dtype == np.uint16 and 34675 in page.tags
        assert digest(raw) == before
        w.close()
        wait(app, lambda: not w.isVisible(), w)
        data = {
            'platform': platform.platform(), 'architecture': platform.machine(), 'release': __release__,
            'build': __build__, 'source_raw': before, 'tiff_sha256': digest(out), 'timings': timings,
            'rays_native': info, 'lens_native': lens, 'color_native': colour,
            'checks': ['RAW open', 'Creative Rays visible change', 'per-light CIE Kelvin', 'second light custom HEX colour',
                       'Lens Blur with background control on the same photo', 'undo/redo',
                       'catalog persistence of both tools', 'full-size RGB16 ICC TIFF with both tools',
                       'original RAW unchanged'],
            'physical_m4_rtx3080': 'not tested', 'hosted_runner_timings_are_not_device_performance': True,
        }
        receipt.write_text(json.dumps(data, indent=2) + '\n')
        print(json.dumps(data), flush=True)
        print('Packaged Studio 2.4 Creative Rays + Lens Blur RAW edit and export passed', flush=True)


if __name__ == '__main__':
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
