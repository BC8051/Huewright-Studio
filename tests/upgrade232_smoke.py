"""Replay and roll back a catalog saved by the published 2.3 desktop runtime."""
import argparse
from hashlib import sha256
from pathlib import Path
from shutil import copytree
from time import monotonic, sleep

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
import tifffile

from tone_relay import __build__, __release__
from tone_relay.color import build_cube
from tone_relay.color_gpu import accelerator
from tone_relay.desktop import ASSETS, MainWindow
from tone_relay.edit_state import CatalogMark, EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay.model_store import DEPTH_Q4


def wait(app, condition):
    deadline = monotonic() + 120
    while not condition():
        app.processEvents()
        if monotonic() >= deadline:
            raise TimeoutError('Timed out during desktop upgrade replay')
        sleep(.02)
    app.processEvents()


def run(mode, root):
    expected = ('2.3.2', 20302) if mode == 'upgrade' else ('2.3.0', 20301)
    assert (__release__, __build__) == expected
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    profile = root / ('pre-upgrade-backup' if mode == 'rollback' else 'profile')
    source = root / 'photo.png'
    hashfile = root / 'original.sha256'
    if mode == 'seed':
        profile.mkdir()
        with Image.open(ASSETS / 'demo_source.jpg') as picture:
            picture.thumbnail((384, 384))
            picture.convert('RGB').save(source)
        hashfile.write_text(sha256(source.read_bytes()).hexdigest(), encoding='ascii')
    prefs = QSettings(str(profile / 'settings.ini'), QSettings.Format.IniFormat)
    window = MainWindow(settings=prefs, data_dir=profile)
    accelerator.set_enabled(False)
    window.show()
    window.add_files([str(source)])
    try:
        ready = lambda: (window.current is not None and window.preview_pixels is not None
                         and window.last_preview == window.preview_revision and not window.preview_running)
        wait(app, ready)
        if mode == 'seed':
            window._select_language('en')
            window.models.activate(DEPTH_Q4)
            window.nav.button(4).click()
            # Only 2.3.0 authors these edits. 2.3.2 must read them without offering the tools.
            window.optical_knobs['relight'].slider.setValue(19)
            window.studio_controls.add_light.click()
            window.studio_controls.shaft_knobs['amount'][0].slider.setValue(34)
            wait(app, ready)
            window._set_photo_mark(rating=4, tag='Release test')
            window.settings.setValue('film_favorites', ['release-test-favorite'])
            window.updates.show_center()
            window.updates.channel.setCurrentIndex(1)
            window.updates.center.close()
        else:
            assert window.language == 'en'
            assert window.models.active('depth') is DEPTH_Q4
            assert window.current.catalog_mark == CatalogMark(4, 'Release test')
            assert window.film_favorites == {'release-test-favorite'}
            assert window.updates._get('beta', False)
            np.testing.assert_array_equal(window.preview_pixels, np.load(root / 'legacy.npy'))
        assert not window.preview_failed, window.status.text()
        state = EditSettings.from_edit(window.current)
        assert state.optics.light_shafts.amount == .34
        assert len(state.optics.studio_lights) == 1
        assert state.optics.relight == .19
        # 20301 creates an offline lamp by default, unlike the prior RC.
        assert not state.optics.studio_lights[0].use_depth
        if mode == 'upgrade':
            from tone_relay.tool_search import TOOLS
            assert not {'light', 'shafts'} & {tool.key for tool in TOOLS}
            assert not any(key.startswith('relight') for key in window.optical_knobs)
            # (`upgrade` runs the published 2.3.2, which has no lamps; their panel came back in 3.1)
            assert not hasattr(window, 'studio_controls') and window.canvas.light_gizmo is None
        result, = export_photo(source, root, mode, Formats(tiff=True), build_cube(), state.optics,
                               state.portrait, state.strokes, state=state)
        np.testing.assert_array_equal(tifffile.imread(result), window.preview_pixels)
        if mode == 'seed':
            np.save(root / 'legacy.npy', window.preview_pixels)
        assert sha256(source.read_bytes()).hexdigest() == hashfile.read_text(encoding='ascii')
    finally:
        window.close()
        wait(app, lambda: not window.jobs and not window.isVisible())
        prefs.sync()
    if mode == 'seed':
        assert source in window.catalog.read_many([source])
        copytree(profile, root / 'pre-upgrade-backup')
    print(f'Build {__build__} {mode}: settings, catalog, film favorite, model selection and legacy TIFF replay passed',
          flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('seed', 'upgrade', 'rollback'))
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    run(args.mode, args.root)
