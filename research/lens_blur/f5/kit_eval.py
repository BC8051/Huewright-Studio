"""F5 on the verified F3 RGB16 kit (9 real development scenes).

Uses the kit's input.tif exactly (pixel SHA from manifest.json) and the
kit's own F4-host outputs (r1, studio=F3 U2-Net-P, f1=BiRefNet detail,
f2=manual two planes) as frozen comparisons. F5 runs this host's model
inference; R1 is re-rendered here only to measure host drift.
"""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.ai_masks import subject_probability
from tone_relay.depth import depth_map
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur
from tone_relay.lens_multilayer import render_auto
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT, configure_store, store
from tone_relay.portrait_matte import portrait_alpha
from .photo_eval import write_tiff

# White wig windows in 1200 px pixel space (x0, y0, x1, y1), from the F1
# report (left tip) and LR kit (main, staff, antler).
WHITE = {'main': (355, 308, 641, 576), 'staff': (582, 455, 615, 520), 'antler': (465, 370, 516, 408),
         'left_tip': None}


def windows(w, h):
    out = dict(WHITE)
    out['left_tip'] = tuple(round(v) for v in (.41 * w, .27 * h, .444 * w, .31 * h))
    return out


def run(kit, models, output):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    m = store()
    subject = (SUBJECT, m.location(SUBJECT) / SUBJECT.files[0].name)
    lite = (BIREFNET, m.location(BIREFNET) / BIREFNET.files[0].name)
    matte = m.location(MODNET) / MODNET.files[0].name
    rows = []
    for e in json.loads((kit / 'manifest.json').read_text()):
        if e['kind'] != 'photo':
            continue
        name = e['id']
        im = tifffile.imread(kit / name / 'input.tif')
        if hashlib.sha256(im.tobytes()).hexdigest() != e['files'][f'{name}/input.tif']['rgb16']:
            raise ValueError('Kit input changed: ' + name)
        person = f'{name}/f1.tif' in e['files']
        t = perf_counter()
        depth = depth_map(im, gpu=False, model=DEPTH_FP32)[0]
        sal = subject_probability(im, gpu=False, strict=True, selection=subject)[0]
        alpha = portrait_alpha(im, weight=matte)[0] if person else np.zeros_like(sal)
        analysis = perf_counter() - t
        lo, hi = e['focus']
        s = LensBlur(enabled=True, mode='manual', low=lo, high=hi, amount=e['amount'], boost=0.,
                     depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                     alpha_model=MODNET.version if person else '')
        folder = output / name
        folder.mkdir()
        r1 = prepare_lab(im, LensMaps(depth, sal, alpha if person else None, (), ()), s).render(im, s)
        t = perf_counter()
        s5 = replace(s, renderer=2, layers=True)
        if person:
            # Same as the Studio path with BiRefNet Lite selected: F1 depth-
            # supported detail first, then the F5 layers on its planes.
            fine = subject_probability(im, gpu=False, strict=True, selection=lite)[0]
            s5 = replace(s5, subject_model=BIREFNET.version)
            maps = prepare_lab(im, LensMaps(depth, fine, alpha, (), ()), s5)
        else:
            maps = prepare_lab(im, LensMaps(depth, sal, None, (), ()), s5)
        f5 = maps.render(im, s5)
        info = dict(evidence=maps.evidence.mode if maps.evidence else None, detail=maps.protect_interior)
        ms = (perf_counter() - t) * 1000
        write_tiff(folder / 'f5.tif', f5)
        write_tiff(folder / 'r1-host.tif', r1)
        kit_r1 = tifffile.imread(kit / name / 'r1.tif')
        row = dict(scene=name, person=person, analysis_ms=round(analysis * 1000, 1), f5_ms=round(ms, 1),
                   f5=hashlib.sha256(f5.tobytes()).hexdigest(),
                   r1_host_matches_kit=bool(np.array_equal(r1, kit_r1)),
                   r1_host_vs_kit_mae=float(abs(r1.astype('i') - kit_r1).mean()),
                   info={k: (list(v) if isinstance(v, tuple) else v) for k, v in info.items()}, changes={})
        versions = {k: tifffile.imread(kit / name / f'{k}.tif') for k in ('r1', 'studio', 'f1', 'f2')
                    if f'{name}/{k}.tif' in e['files']}
        versions['f5'] = f5
        h, w = im.shape[:2]
        for k, out in versions.items():
            d = abs(out.astype('i') - im)
            entry = dict(whole=float(d.mean()))
            if name == 'white-1200':
                for key, (x0, y0, x1, y1) in windows(w, h).items():
                    entry[key] = float(d[y0:y1, x0:x1].mean())
            row['changes'][k] = entry
        np.savez_compressed(folder / 'analysis.npz', fp32=depth, subject=sal, modnet=alpha)
        rows.append(row)
        print(name, row['r1_host_matches_kit'], round(row['r1_host_vs_kit_mae'], 2), round(ms), info, flush=True)
    (output / 'kit.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('kit', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    run(**vars(p.parse_args()))
