"""Offscreen UI smoke test: load, add references, analyse, change modes, brush, undo/redo,
all view modes, export and batch. Saves screenshots. Linux offscreen does NOT satisfy the
native desktop gate (quality-gates Gate D)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import tifffile
from PySide6.QtWidgets import QApplication
from skimage import data as skdata

from tone_relay.widgets import STYLE
from tone_relay.workspace_style import WORKSPACE_STYLE

from . import engine as G
from . import synth as S
from .app import Window


def write(path, u16):
    tifffile.imwrite(path, u16, photometric='rgb', metadata=None)
    return path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('work', type=Path)
    p.add_argument('--shots', type=Path)
    a = p.parse_args()
    a.work.mkdir(parents=True, exist_ok=False)
    nasa = skdata.astronaut().astype(np.uint16) * 257
    src = write(a.work / 'nasa.tif', nasa)
    refs = [write(a.work / 'ref_coffee_teal.tif', S.grade(skdata.coffee().astype(np.uint16) * 257, 'teal_orange')),
            write(a.work / 'ref_rocket_teal.tif', S.grade(skdata.rocket().astype(np.uint16) * 257, 'teal_orange'))]
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE + WORKSPACE_STYLE)
    w = Window()
    w.resize(1440, 900)
    w.show()
    w.load(src)
    for r in refs:
        w.add_ref(r)
    log = {}
    w.analyse()
    app.processEvents()
    log['route'] = w.recipe.fit['status']
    shots = {}

    def shot(name):
        app.processEvents()
        if a.shots:
            a.shots.mkdir(parents=True, exist_ok=True)
            path = a.shots / f'{name}.png'
            w.grab().save(str(path))
            shots[name] = str(path)

    shot('01_person_result')
    first = w.last_output.copy()
    for i, (key, _) in enumerate([('result', ''), ('original', ''), ('split', ''), ('masks', ''), ('heat', ''), ('weight', '')]):
        w.view_group.button(i).click()
        shot(f'02_view_{key}')
    w.view_group.button(0).click()
    # modes
    outs = {}
    for idx, key in enumerate(['person', 'scene', 'full']):
        w.mode.setCurrentIndex(idx)
        app.processEvents()
        outs[key] = w.last_output.copy()
    log['modes_differ'] = bool(not np.array_equal(outs['person'], outs['full']) and not np.array_equal(outs['scene'], outs['full']))
    # region slider departs from preset -> custom mix
    w.mode.setCurrentIndex(0)
    w.region_knobs['hair'].slider.setValue(30)
    app.processEvents()
    log['custom_after_slider'] = w.mode.currentData() == 'custom'
    # brush: remove protection on the hair band, then undo/redo
    before = w.last_output.copy()
    w.brush_region.setCurrentIndex(list(G.REGIONS).index('face'))
    w.brush_mode.setCurrentIndex(1)
    w.add_stroke([(.40, .22), (.55, .22)])
    after = w.last_output.copy()
    log['brush_changes_output'] = bool(not np.array_equal(before, after))
    w.undo()
    log['undo_restores'] = bool(np.array_equal(w.last_output, before))
    w.redo()
    log['redo_restores'] = bool(np.array_equal(w.last_output, after))
    w.view_group.button(5).click()
    shot('03_brush_weight')
    w.view_group.button(2).click()
    shot('04_split')
    # re-analyse repeatedly: identical result (no accumulated LUT)
    w.mode.setCurrentIndex(0)
    w.region_knobs['hair'].set_value(85)
    w.clear_strokes()
    w.analyse()
    again = w.last_output.copy()
    w.analyse()
    log['reanalyse_identical'] = bool(np.array_equal(again, w.last_output))
    # export from the immutable original (full resolution)
    res = w.export(a.work / 'export')
    rec = G.Recipe.from_json(Path(a.work / 'export' / 'nasa.p1.recipe.json').read_text())
    from .masks import model_masks
    m, _ = model_masks(nasa)
    from research.color_match_p2.route import replay_masks
    log['export_replay_exact'] = bool(np.array_equal(G.render(nasa, rec, replay_masks(rec, m, nasa)), tifffile.imread(res['tiff'])))
    log['p2_cross_policy'] = bool((rec.fit or {}).get('p2'))
    log['original_untouched'] = bool(np.array_equal(tifffile.imread(src), nasa))
    # batch: the same three photos in two orders -> identical per-photo outputs
    from .batch import run
    imgs = [src, write(a.work / 'coffee.tif', skdata.coffee().astype(np.uint16) * 257),
            write(a.work / 'chelsea.tif', skdata.chelsea().astype(np.uint16) * 257)]
    m1 = run(imgs, refs, a.work / 'batch1')
    m2 = run(imgs[::-1], refs, a.work / 'batch2')
    h1 = {r['source_sha256']: r['output_pixel_sha'] for r in m1['rows']}
    h2 = {r['source_sha256']: r['output_pixel_sha'] for r in m2['rows']}
    log['batch_order_independent'] = h1 == h2
    log['batch_originals_unchanged'] = all(r['original_unchanged'] for r in m1['rows'] + m2['rows'])
    log['shots'] = shots
    log['first_output_sha'] = G.sha(first)
    print(json.dumps(log, indent=1))
    failed = [k for k, v in log.items() if v is False]
    if failed:
        raise SystemExit(f'UI smoke failed: {failed}')


if __name__ == '__main__':
    main()
