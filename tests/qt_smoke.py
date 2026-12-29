"""Exercise the actual Qt editing flow with a dedicated app profile."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import os

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from tone_relay.desktop import EditSettings, ExportDialog, MainWindow, PhotoChange
from tone_relay.develop_dialog import DevelopDialog
from tone_relay.film_negative import Negative
from tone_relay.raw_engine import LEGACY, RawOptions


def wait_for(app, predicate, message):
    end = monotonic() + 30
    while monotonic() < end:
        app.processEvents()
        if predicate():
            return
        sleep(.01)
    raise AssertionError(message)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path)
    options = parser.parse_args()
    with TemporaryDirectory() as folder:
        os.environ['XDG_DATA_HOME'] = folder
        os.environ['XDG_CONFIG_HOME'] = folder
        app = QApplication([])
        app.setOrganizationName('ToneRelayQA')
        app.setApplicationName('ToneRelay-Qt-Smoke')
        app.setQuitOnLastWindowClosed(False)
        prefs = Path(folder) / 'preferences.ini'
        win = MainWindow(settings=QSettings(str(prefs), QSettings.Format.IniFormat), data_dir=folder)
        errors = []
        win._alert = lambda title, error: errors.append((title, error))
        win.show()
        file = Path(folder) / 'negative.png'
        gradient = np.broadcast_to(np.linspace(221, 82, 260, dtype=np.uint8), (195, 260))
        Image.fromarray(np.stack((gradient, gradient // 2, gradient // 3), axis=-1)).save(file)
        win.add_files([str(file)])
        wait_for(app, lambda: win.current is not None and win.preview_pixels is not None, 'First preview')
        shot = win.current
        from tone_relay.tool_search import TOOLS
        assert not any(tool.key in ('light', 'shafts') for tool in TOOLS)
        assert win.canvas.light_gizmo is not None and not win.studio_controls.isTabVisible(1)   # 3.1: the lamps are back
        assert not any(key.startswith('relight') for key in win.optical_knobs)
        win._open_tool('optical')
        assert win.pages.currentIndex() == 4 and 'diffusion_amount' in win.optical_knobs
        win._open_tool('light')
        assert not shot.optics.studio_lights and not shot.optics.light_shafts.active
        original = shot.photo.image.copy()
        edit_before = EditSettings.from_edit(shot)
        preview_before = win.preview_pixels
        mode = win.mode_combo.currentData()
        for action, expected, studio in zip(win.language_group.actions(),
                                          ('參考追色', '参考追色', 'Color Match'),
                                          ('光學效果', '光学效果', 'Optical Effects')):
            action.trigger()
            app.processEvents()
            assert win.nav.button(0).text() == expected
            assert win.nav.button(4).text() == studio
            assert win.current is shot and win.preview_pixels is preview_before
            assert win.mode_combo.currentData() == mode
            assert EditSettings.from_edit(shot).changes() == edit_before.changes()
        win.settings.sync()
        assert QSettings(str(prefs), QSettings.Format.IniFormat).value('ui_language') == 'en'
        win.language_group.actions()[0].trigger()

        trial = DevelopDialog(win, shot, 1)
        trial.negative_mode.setCurrentIndex(trial.negative_mode.findData('color'))
        trial.show()
        trial.preview()
        wait_for(app, lambda: trial.result is not None, 'Film A/B preview')
        assert not np.array_equal(original, trial.result.image)
        raw, negative = trial.changes()
        assert raw == LEGACY
        assert negative.mode == 'color'
        trial.accept()
        entry = PhotoChange.apply(shot, negative=negative)
        win._record_edit('底片轉正', (entry,))
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Negative applied')
        assert np.array_equal(win.preview_pixels, trial.result.image)
        win._undo()
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Negative undo')
        assert np.array_equal(win.preview_pixels, original)
        win._redo()
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Negative redo')
        assert not np.array_equal(win.preview_pixels, original)
        win._reset_selected_photos()
        wait_for(app, lambda: shot.photo is not None and win.preview_pixels is not None, 'Reset original')
        assert shot.negative == Negative()
        assert np.array_equal(win.preview_pixels, original)
        # The Light Studio uses the same edit state and settled renderer as export.
        win.nav.button(4).click()
        assert win.pages.currentIndex() == 4
        bloom = win.optical_knobs['bloom']
        bloom.slider.setValue(66)
        wait_for(app, lambda: win.last_preview == win.preview_revision, 'Light Studio preview')
        assert shot.optics.bloom == .66
        win._undo()
        wait_for(app, lambda: win.last_preview == win.preview_revision, 'Light Studio undo')
        assert shot.optics.bloom == 0.
        exporting = ExportDialog(win, shot, folder, None)
        exporting.png.setChecked(True)
        exporting.finish.mark.setChecked(True)
        exporting.finish.text.setText('© ToneRelay 拾色')
        exporting.finish.edge.setValue(180)
        exporting.show()
        wait_for(app, lambda: exporting.finish.preview.pixmap() is not None
                 and not exporting.finish.preview.pixmap().isNull(), 'Watermark preview')
        exporting.check()
        assert exporting.formats.long_edge == 180 and exporting.formats.watermark is not None
        assert exporting.formats.watermark.rgba[..., 3].max() > 0
        assert win.settings.value('watermark_text') == '© ToneRelay 拾色'
        if options.raw:
            win.add_files([str(options.raw.resolve())])
            wait_for(app, lambda: win.current is not shot and win.preview_pixels is not None, 'RAW Legacy')
            camera = win.current
            change = PhotoChange.apply(camera, raw=RawOptions('fp32'))
            win._record_edit('RAW Engine 2.0', (change,))
            wait_for(app, lambda: camera.photo is not None and win.preview_pixels is not None, 'RAW FP32')
            assert camera.photo.diagnostics is not None
            assert camera.photo.diagnostics.method.startswith('FP32')
            win._undo()
            wait_for(app, lambda: camera.photo is not None and win.preview_pixels is not None, 'RAW undo')
            assert EditSettings.from_edit(camera).raw == LEGACY
            assert camera.photo.diagnostics is None
        assert not errors, errors
        win.close()
        wait_for(app, lambda: not win.isVisible(), 'Window closed')
        coverage = ' including real RAW engine switch' if options.raw else ''
        print(f'Offscreen Qt: three languages, preview, film A/B, bloom edit, watermark preview, undo, redo, reset and clean shutdown passed{coverage}.')


if __name__ == '__main__':
    main()
