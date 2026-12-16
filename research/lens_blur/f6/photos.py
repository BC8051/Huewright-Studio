"""F6 renderers on the verified F3 RGB16 kit photos (no pixel truth).

Inputs per photo are the planes saved by f5/kit_eval.py (DA V2 FP32, U2-Net-P,
MODNet) for exactly the kit input.tif; every renderer gets the same planes,
the same manifest focus band and the same Amount. Output is for visual and
blind review only; no quality score is claimed.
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

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur, render_lens, signed_coc
from tone_relay.ai_masks import subject_probability
from tone_relay.lens_multilayer import render_auto, render_hybrid
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT, configure_store, store
from ..f5.photo_eval import write_tiff
from .arena import BOKEHME
from .arena2 import layers_for
from .renderers import BokehMe, layered


def run(kit, planes, output, only=None, models=None, extra=False):
    output.mkdir(parents=True, exist_ok=bool(extra))
    if models:
        configure_store(models)
    cv2.setNumThreads(1)
    bm = BokehMe(BOKEHME)
    rows = []
    for e in json.loads((kit / 'manifest.json').read_text()):
        if e['kind'] != 'photo' or (only and e['id'] not in only):
            continue
        name = e['id']
        im = tifffile.imread(kit / name / 'input.tif')
        if hashlib.sha256(im.tobytes()).hexdigest() != e['files'][f'{name}/input.tif']['rgb16']:
            raise ValueError('Kit input changed')
        a = np.load(planes / name / 'analysis.npz')
        person = f'{name}/f1.tif' in e['files']
        depth, subject = a['fp32'], a['subject']
        alpha = a['modnet'] if person else np.zeros_like(subject)
        lo, hi = e['focus']
        h, w = im.shape[:2]
        s = LensBlur(enabled=True, mode='manual', low=lo, high=hi, amount=e['amount'], boost=0.,
                     depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                     alpha_model=MODNET.version if person else '')
        s2 = replace(s, renderer=2)
        d = cv2.resize(depth, (w, h))
        coc = signed_coc(d, (lo, hi))
        scale = .023 * max(h, w) * e['amount']
        lin = srgb_to_linear(im.astype('f') / 65535)
        srgb = im.astype('f') / 65535
        maps = LensMaps(depth, subject, alpha if person else None, (), ())
        methods = {
            'r1': lambda: prepare_lab(im, maps, s).render(im, s),
            'r2': lambda: render_lens(im, d, s2, subject=subject),
            'f3': lambda: prepare_lab(im, maps, s2).render(im, s2),
            'f5': lambda: prepare_lab(im, maps, replace(s2, layers=True)).render(im, replace(s2, layers=True)),
            'bokehme': lambda: to_u16(bm.render(srgb, coc, 0., scale)['pred']),
            'drbokeh_style': lambda: to_u16(linear_to_srgb(np.maximum(
                layered(layers_for(im, lin, depth, alpha, subject, s2), scale), 0))),
        }
        if extra:
            cache = planes / name / 'birefnet.npy'
            if cache.exists():
                fine = np.load(cache)
            else:
                m = store()
                fine = subject_probability(im, gpu=False, strict=True,
                                           selection=(BIREFNET, m.location(BIREFNET) / BIREFNET.files[0].name))[0]
                np.save(cache, fine)
            fa = fine if person else np.zeros_like(fine)
            methods = {
                'f6_hybrid': lambda: render_hybrid(im, depth, alpha, subject, s2),
                'f5_birefnet': lambda: render_auto(im, depth, fa, subject, s2)[0],
                'f6_hybrid_birefnet': lambda: render_hybrid(im, depth, fa, subject, s2),
            }
        folder = output / name
        folder.mkdir(exist_ok=bool(extra))
        write_tiff(folder / 'input.tif', im)
        write_tiff(folder / 'depth.tif', to_u16(np.repeat(d[..., None], 3, 2)))
        write_tiff(folder / 'alpha.tif', to_u16(np.repeat(cv2.resize(alpha, (w, h))[..., None], 3, 2)))
        m = np.clip(coc / max(1e-6, float(np.abs(coc).max())), -1, 1)
        write_tiff(folder / 'coc.tif', to_u16(np.dstack([np.clip(m, 0, 1), 1 - np.abs(m), np.clip(-m, 0, 1)])))
        row = dict(scene=name, person=person, focus=[lo, hi], amount=e['amount'], versions={})
        for tag, fn in methods.items():
            t = perf_counter()
            out = fn()
            row['versions'][tag] = dict(ms=round((perf_counter() - t) * 1000, 1),
                                        output=hashlib.sha256(out.tobytes()).hexdigest(),
                                        change=float(abs(out.astype('i') - im).mean()))
            write_tiff(folder / f'{tag}.tif', out)
            print(name, tag, round(row['versions'][tag]['ms']), flush=True)
        rows.append(row)
    target = output / ('photos-extra.json' if extra else 'photos.json')
    target.write_text(json.dumps(rows, indent=1) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('kit', type=Path)
    p.add_argument('planes', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--only', nargs='*')
    p.add_argument('--models', type=Path)
    p.add_argument('--extra', action='store_true')
    run(**vars(p.parse_args()))
