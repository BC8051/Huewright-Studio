"""Repeat-matching matrix: every re-application must replay from the immutable original.

Scenarios (each records pass/fail and the output hashes):
  repeat_same_ref   apply the same reference 3x                          -> identical output
  switch_refs       A, then B, then A again                              -> final == first A
  undo_redo         research UI: analyse A, analyse B, undo, redo        -> recipe states restore pixels
  batch_twice       batch the same set twice and in reverse order        -> identical per photo
  save_reopen       recipe JSON written, re-rendered in a NEW process    -> identical hash
  raw_jpeg          same photograph as RAW (decoded) and as JPEG          -> same-scene route; ungraded JPEG = identity
  routing           same-scene vs cross-scene references                 -> expected route
  legacy_feedback   re-fit on previous output (anti-pattern, product fit) -> drift measured, inversion flagged
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
from skimage import data as skdata

from tone_relay.color import apply_cube, build_cube, fit_match, rgb_to_lab, to_u16

from research.color_match_p1 import engine as G
from research.color_match_p1 import match as M
from research.color_match_p1 import synth as S
from research.color_match_p1.masks import model_masks

ROOT = Path(__file__).resolve().parents[2]


def h(a):
    return G.sha(a)[:16]


def jpeg(u16, q=92):
    b = io.BytesIO()
    Image.fromarray((u16 >> 8).astype(np.uint8)).save(b, 'JPEG', quality=q)
    return np.asarray(Image.open(io.BytesIO(b.getvalue())).convert('RGB')).astype(np.uint16) * 257


def run(fixtures):
    res = {}
    nasa = skdata.astronaut().astype(np.uint16) * 257
    masks, _ = model_masks(nasa)
    ref_a = S.grade(skdata.coffee().astype(np.uint16) * 257, 'teal_orange')
    ref_b = S.grade(skdata.rocket().astype(np.uint16) * 257, 'warm_fade')

    def render(refs, mode='person'):
        return G.render(nasa, M.recipe(nasa, refs, mode=mode), masks)
    a1 = render([ref_a])
    outs = [h(render([ref_a])) for _ in range(3)]
    res['repeat_same_ref'] = dict(passed=len(set(outs + [h(a1)])) == 1, hashes=outs)
    b = render([ref_b])
    a2 = render([ref_a])
    res['switch_refs'] = dict(passed=np.array_equal(a1, a2) and not np.array_equal(a1, b), a=h(a1), b=h(b), a_again=h(a2))
    # undo/redo through the research UI (offscreen)
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    from research.color_match_p1.app import Window
    with tempfile.TemporaryDirectory() as d:
        import tifffile
        src = Path(d) / 'nasa.tif'
        tifffile.imwrite(src, nasa, photometric='rgb', metadata=None)
        pa, pb = Path(d) / 'a.tif', Path(d) / 'b.tif'
        tifffile.imwrite(pa, ref_a, photometric='rgb', metadata=None)
        tifffile.imwrite(pb, ref_b, photometric='rgb', metadata=None)
        app = QApplication.instance() or QApplication([])
        w = Window()
        w.load(src)
        w.add_ref(pa)
        w.analyse()
        out_a = w.last_output.copy()
        w.clear_references()
        w.add_ref(pb)
        w.analyse()
        out_b = w.last_output.copy()
        w.undo()
        undo_ok = np.array_equal(w.last_output, out_a)
        w.redo()
        redo_ok = np.array_equal(w.last_output, out_b)
        res['undo_redo'] = dict(passed=undo_ok and redo_ok and not np.array_equal(out_a, out_b), undo=undo_ok, redo=redo_ok)
        # batch twice and reversed
        from research.color_match_p1.batch import run as batch
        imgs = [src]
        for n in ('coffee', 'chelsea'):
            p = Path(d) / f'{n}.tif'
            tifffile.imwrite(p, getattr(skdata, n)().astype(np.uint16) * 257, photometric='rgb', metadata=None)
            imgs.append(p)
        m1 = batch(imgs, [pa], Path(d) / 'b1')
        m2 = batch(imgs, [pa], Path(d) / 'b2')
        m3 = batch(imgs[::-1], [pa], Path(d) / 'b3')
        k = lambda m: {r['source_sha256']: r['output_pixel_sha'] for r in m['rows']}
        res['batch_twice'] = dict(passed=k(m1) == k(m2) == k(m3) and all(r['original_unchanged'] for r in m1['rows'] + m3['rows']))
        # save and reopen in a new process
        rec = M.recipe(nasa, [ref_a], mode='person')
        (Path(d) / 'r.json').write_text(rec.to_json())
        np.save(Path(d) / 'm.npy', np.stack([masks[k] for k in sorted(masks)]))
        code = ("import json,sys,numpy as np;from skimage import data;from research.color_match_p1 import engine as G;"
                "src=data.astronaut().astype(np.uint16)*257;r=G.Recipe.from_json(open(sys.argv[1]).read());"
                "ks=sorted(json.loads(sys.argv[3]));m=dict(zip(ks,np.load(sys.argv[2])));print(G.sha(G.render(src,r,m)))")
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        out = subprocess.run([sys.executable, '-c', code, str(Path(d) / 'r.json'), str(Path(d) / 'm.npy'), json.dumps(sorted(masks))],
                             capture_output=True, text=True, env=env, cwd=ROOT).stdout.strip().splitlines()[-1]
        res['save_reopen'] = dict(passed=out == G.sha(G.render(nasa, rec, masks)), new_process_hash=out[:16])
    # RAW vs JPEG of the same photograph
    from tone_relay.imaging import load_photo
    raw_rows = []
    for name in ('X-T5.RAF', 'a7RV-lossless-large.ARW', '70D-full.CR2'):
        p = Path(fixtures) / name
        if not p.is_file():
            raw_rows.append(dict(file=name, skipped='fixture missing'))
            continue
        raw = load_photo(p, 1600).image
        jp = jpeg(raw)
        ungraded = M.recipe(raw, [jp])
        graded = M.recipe(raw, [S.grade(jpeg(raw[40:-40, 60:-20]), 'warm_fade')])
        reverse = M.recipe(jp, [S.grade(raw, 'teal_orange')])
        raw_rows.append(dict(file=name, ungraded_jpeg=ungraded.fit['status'], graded_jpeg_crop=graded.fit['status'],
                             jpeg_source_raw_ref=reverse.fit['status'],
                             noise=[ungraded.fit['references'][0].get('noise'), graded.fit['references'][0].get('noise')]))
    res['raw_jpeg'] = dict(passed=all(r.get('ungraded_jpeg') == 'identity' and r.get('graded_jpeg_crop') == 'same-scene-paired'
                                      for r in raw_rows if 'skipped' not in r), rows=raw_rows)
    # P2 cross-scene policy: repeat and save/reopen through the stored recipe
    from research.color_match_p2.route import recipe as p2_recipe, replay_masks
    p2 = []
    for _ in range(3):
        r2, m2 = p2_recipe(nasa, [ref_a], masks, cross_policy='p2')
        p2.append(G.render(nasa, r2, m2))
    again = G.Recipe.from_json(r2.to_json())
    reopened = G.render(nasa, again, replay_masks(again, masks, nasa))
    res['p2_policy'] = dict(passed=all(np.array_equal(p2[0], x) for x in p2[1:]) and np.array_equal(reopened, p2[0])
                            and r2.mode == 'p2-content', mode=r2.mode, hash=h(p2[0]))
    # routing
    rt = {'same_crop': M.recipe(nasa, [S.grade(nasa[30:-10, 20:-30], 'vivid')]).fit['status'],
          'cross': M.recipe(nasa, [ref_a]).fit['status'],
          'identical': M.recipe(nasa, [nasa]).fit['status']}
    res['routing'] = dict(passed=rt == {'same_crop': 'same-scene-paired', 'cross': 'cross-scene-scene22', 'identical': 'identity'}, **rt)
    # legacy anti-pattern (product fit on previous output)
    img, chain = nasa.copy(), []
    for k in range(4):
        cube = build_cube(fit_match(img, ref_a, 'distribution'), tone=1., chroma=1., protect=0., size=33)
        chain.append(cube)
        img = to_u16(apply_cube(img, cube))
    axis = np.linspace(0, 1, 65, dtype=np.float32)
    grey = np.repeat(axis[:, None], 3, 1)
    for c in chain:
        grey = apply_cube(grey, c)
    lum = rgb_to_lab(grey)[:, 0]
    res['legacy_feedback'] = dict(note='anti-pattern reproduced for reference; P1/P2 never do this',
                                  neutral_axis_monotone=bool(np.all(np.diff(lum) >= -1e-4)),
                                  min_channel_step=float(np.diff(grey, axis=0).min()))
    res['all_passed'] = all(v.get('passed', True) for k, v in res.items() if isinstance(v, dict) and 'passed' in v)
    return res


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('fixtures', type=Path)
    p.add_argument('out', type=Path)
    a = p.parse_args()
    r = run(a.fixtures)
    with a.out.open('x') as f:
        json.dump(r, f, indent=1)
        f.write('\n')
    print(json.dumps({k: (v.get('passed') if isinstance(v, dict) else v) for k, v in r.items()}, indent=1))
    print(json.dumps(r['raw_jpeg'], indent=1))
