"""Opt-in Studio test of the native Lens Blur core in the real main window.

    QT_QPA_PLATFORM=offscreen python tests/lens_native_studio.py PHOTO MODELS OUT.json [--skip-export]

One window, one settings file, one export snapshot; the Lens Blur core is
switched between original, native and original again (noise floor). Steps:
five Amount values (each previewed in all three modes), then three full-size
16-bit TIFF exports. Reports per-step preview
latency, preview and TIFF differences between the modes, and checks that the
original file is unchanged. These are end-to-end UI timings of this machine,
not a statement about other hardware.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep

import numpy as np
import tifffile
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from tone_relay import lens_native
from tone_relay.batch import process_batch
from tone_relay.desktop import MainWindow
from tone_relay.exports import Formats
from tone_relay.model_store import DEPTH_FP32, SUBJECT


def run(root, photo, models, export):
    """One window and one export snapshot; only the Lens Blur core is switched.

    The RAW preview path is not repeatable between windows (two original-code
    windows differ by mean ~79 codes on the X-T5 RAW), so every comparison is
    made inside one window: original, native, then original again, which
    measures the noise floor of the comparison itself.
    """
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    work = root / 'studio'
    work.mkdir()
    path = Path(copyfile(photo, work / photo.name))
    digest = sha256(path.read_bytes()).hexdigest()

    def wait(condition, limit=900):
        deadline = monotonic() + limit
        while not condition():
            app.processEvents()
            if monotonic() > deadline:
                raise TimeoutError(w.status.text())
            sleep(.005)

    def settle():
        wait(lambda: w.last_preview == w.preview_revision and not w.preview_running)
        assert not w.preview_failed, w.status.text()

    def mode(native):
        lens_native._reset(native)
        assert lens_native.status()['active'] == native, lens_native.status()

    settings = QSettings(str(work / 'settings.ini'), QSettings.Format.IniFormat)
    w = MainWindow(settings=settings, data_dir=str(work))
    for item in (DEPTH_FP32, SUBJECT):
        try:
            w.models.install(item, source=models / item.family / item.version)
        except Exception:
            pass                                    # bundled or already present
    w.show()
    w.add_files([str(path)])
    rec = dict(photo=photo.name, steps=[])
    try:
        wait(lambda: w.current and w.preview_pixels is not None)
        settle()
        w._open_tool('lens')
        panel = w.lens_panel
        mode(False)
        panel.apply.click()
        settle()
        rec['preview_shape'] = list(w.preview_pixels.shape)
        for value in (30, 45, 60, 75, 90):
            step = dict(amount=value)
            mode(False)
            t = perf_counter()
            panel.params['amount'].box.setValue(value)
            settle()
            step['original_s'] = round(perf_counter() - t, 4)
            first = w.preview_pixels.copy()
            mode(True)
            t = perf_counter()
            w._queue_preview(1)
            settle()
            step['native_s'] = round(perf_counter() - t, 4)
            native = w.preview_pixels.copy()
            mode(False)
            w._queue_preview(1)
            settle()
            again = w.preview_pixels.copy()
            step['native_vs_original'] = diff(native, first)
            step['original_vs_original'] = diff(again, first)
            rec['steps'].append(step)
            print(json.dumps(step), flush=True)
        rec['status'] = (mode(True), lens_native.status())[1]
        if export:
            snapshot = tuple(w._snapshot(s) for s in w.photos)
            outputs = {}
            # The 2.3.3 export re-runs the Lens analysis models each time and is not
            # bit-repeatable (measured here: original vs original up to 4913 codes on
            # 0.33 % of the X-T5 pixels). Reuse the first export's analysis so the
            # comparison isolates the renderer; the unpinned case is recorded first.
            from tone_relay import lens_analysis
            real, kept = lens_analysis.analyze, {}

            def pinned(image, settings, **kw):
                key = (kw.get('path'), image.shape)
                if key not in kept:
                    kept[key] = real(image, settings, **kw)
                return kept[key]
            runs = (('unpinned_a', False, False), ('unpinned_b', False, False),
                    ('original', False, True), ('native', True, True), ('original_again', False, True))
            for label, native, pin in runs:
                mode(native)
                out = work / label
                out.mkdir()
                lens_analysis.analyze = pinned if pin else real
                t = perf_counter()
                try:
                    results = process_batch(snapshot, destination=out, formats=Formats(tiff=True), workers=1)
                finally:
                    lens_analysis.analyze = real
                rec[f'export_{label}_s'] = round(perf_counter() - t, 2)
                assert len(results) == 1 and not results[0].problems, results[0].problems
                outputs[label] = tifffile.imread(results[0].outputs[0])
                print(label, rec[f'export_{label}_s'], flush=True)
            rec['export_shape'] = list(outputs['native'].shape)
            rec['export_unpinned_repeat'] = diff(outputs['unpinned_b'], outputs['unpinned_a'])
            rec['export_native_vs_original'] = diff(outputs['native'], outputs['original'])
            rec['export_original_vs_original'] = diff(outputs['original_again'], outputs['original'])
        rec['source_unchanged'] = sha256(path.read_bytes()).hexdigest() == digest
    finally:
        lens_native._reset(True)
        w.close()
        wait(lambda: not w.isVisible())
        w.deleteLater()
        app.processEvents()
    return rec


def diff(a, b):
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    return dict(max_code=int(d.max()), mean_code=round(float(d.mean()), 5), within_1=round(float((d <= 1).mean()), 7))


def main():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    p = argparse.ArgumentParser()
    p.add_argument('photo', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--skip-export', action='store_true')
    args = p.parse_args()
    with TemporaryDirectory() as folder:
        report = run(Path(folder), args.photo, args.models, not args.skip_export)
    args.out.write_text(json.dumps(report, indent=1) + '\n')
    assert report['status']['active'] and report['source_unchanged']
    for step in report['steps']:
        assert step['original_vs_original']['max_code'] == 0, ('comparison not repeatable', step)
        assert step['native_vs_original']['max_code'] <= 2, step
    if 'export_native_vs_original' in report:
        assert report['export_original_vs_original']['max_code'] == 0, report['export_original_vs_original']
        assert report['export_native_vs_original']['max_code'] <= 2, report['export_native_vs_original']
    print('PASS')


if __name__ == '__main__':
    main()
