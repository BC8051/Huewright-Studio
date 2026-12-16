"""Opt-in Studio test of the native Lens Blur core in the real main window.

    QT_QPA_PLATFORM=offscreen python tests/lens_native_studio.py PHOTO MODELS OUT.json [--skip-export]

For each mode (original code, native core) in a fresh window and settings
file: open PHOTO, apply Lens Blur, wait for the preview, step the Amount
slider through nine values (each change waits for its preview), then export
a full-size 16-bit TIFF with the batch exporter. Reports per-step preview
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


def run_mode(root, photo, models, native, export):
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    lens_native._reset(native)
    work = root / ('native' if native else 'original')
    work.mkdir()
    path = Path(copyfile(photo, work / photo.name))
    digest = sha256(path.read_bytes()).hexdigest()

    def wait(condition, limit=600):
        deadline = monotonic() + limit
        while not condition():
            app.processEvents()
            if monotonic() > deadline:
                raise TimeoutError(w.status.text())
            sleep(.005)

    def settle():
        t = perf_counter()
        wait(lambda: w.last_preview == w.preview_revision and not w.preview_running)
        assert not w.preview_failed, w.status.text()
        return perf_counter() - t

    settings = QSettings(str(work / 'settings.ini'), QSettings.Format.IniFormat)
    w = MainWindow(settings=settings, data_dir=str(work))
    for item in (DEPTH_FP32, SUBJECT):
        try:
            w.models.install(item, source=models / item.family / item.version)
        except Exception:
            pass                                    # bundled or already present
    w.show()
    w.add_files([str(path)])
    rec = dict(native=native, status=lens_native.status())
    try:
        wait(lambda: w.current and w.preview_pixels is not None)
        settle()
        w._open_tool('lens')
        panel = w.lens_panel
        t = perf_counter()
        panel.apply.click()
        settle()
        rec['first_preview_s'] = round(perf_counter() - t, 3)
        rec['preview_shape'] = list(w.preview_pixels.shape)
        steps = []
        for value in (30, 38, 45, 52, 60, 67, 75, 82, 90):
            t = perf_counter()
            panel.params['amount'].box.setValue(value)
            settle()
            steps.append(round(perf_counter() - t, 4))
        rec['amount_steps_s'] = steps
        rec['amount_p50_s'] = round(float(np.percentile(steps, 50)), 4)
        rec['amount_p95_s'] = round(float(np.percentile(steps, 95)), 4)
        preview = w.preview_pixels.copy()
        if export:
            snapshots = tuple(w._snapshot(s) for s in w.photos)
            t = perf_counter()
            results = process_batch(snapshots, destination=work, formats=Formats(tiff=True), workers=1)
            rec['export_s'] = round(perf_counter() - t, 2)
            assert len(results) == 1 and not results[0].problems, results[0].problems
            pixels = tifffile.imread(results[0].outputs[0])
            rec['export_shape'] = list(pixels.shape)
            np.save(work / 'export.npy', pixels)
        np.save(work / 'preview.npy', preview)
        rec['source_unchanged'] = sha256(path.read_bytes()).hexdigest() == digest
    finally:
        w.close()
        wait(lambda: not w.isVisible())
        w.deleteLater()
        app.processEvents()
    return rec, work


def diff(a, b):
    d = np.abs(np.load(a).astype(np.int32) - np.load(b).astype(np.int32))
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
        root = Path(folder)
        orig, wo = run_mode(root, args.photo, args.models, False, not args.skip_export)
        nat, wn = run_mode(root, args.photo, args.models, True, not args.skip_export)
        report = dict(photo=args.photo.name, original=orig, native=nat, preview_diff=diff(wo / 'preview.npy', wn / 'preview.npy'))
        if not args.skip_export:
            report['export_diff'] = diff(wo / 'export.npy', wn / 'export.npy')
    args.out.write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps(report))
    assert nat['status']['active'] and not orig['status']['active']
    assert orig['source_unchanged'] and nat['source_unchanged']
    for key in ('preview_diff', 'export_diff'):
        if key in report:
            assert report[key]['max_code'] <= 2, report[key]


if __name__ == '__main__':
    main()
