"""F5-A3/A4. Automatic depth candidates vs the F4 path, with evidence flags.

Candidates are automatic (no truth input): 'auto' (F4), 'fit_surface' (F3
opt-in path), 'f5' (evidence-gated plane projection) and 'f5_local' (same,
judged on the surface outside the U2-Net-P subject). Selection uses the dev
scenes. The F4 charts are reported as regressions. 'manual_*' rows are the
user-correction path and are reported separately, never as model success.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from tone_relay.ai_masks import subject_probability
from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_confidence import assess, automatic_depth, fused_depth
from tone_relay.lens_surface import fit_surface
from tone_relay.model_store import DEPTH_FP32, DEPTH_Q4, SUBJECT, configure_store, store
from ..baseline import digest
from ..charts import charts, oracle
from ..compare import order, stats
from ..perspective import planes
from .devscenes import scenes as dev_scenes


def run(models, output):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    subject = (SUBJECT, store().location(SUBJECT) / SUBJECT.files[0].name)
    rows, flags = [], []
    groups = [('dev', s) for s in dev_scenes()] + [('regression', s) for s in (*charts(), *planes())]
    for group, scene in groups:
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(rgb))
        base = srgb_to_linear(im.astype('f') / 65535)
        s = LensBlur(enabled=True, mode='manual', renderer=2, low=scene.focus, high=scene.focus,
                     amount=1., boost=0.)
        target = oracle(scene)[0]
        sal = subject_probability(im, gpu=False, strict=True, selection=subject)[0]
        for name, model in (('fp32', DEPTH_FP32), ('q4', DEPTH_Q4)):
            raw = depth_map(im, gpu=False, model=model)[0]
            t = perf_counter()
            ev = assess(im, raw)
            ev_local = assess(im, raw, exclude=sal)
            assess_ms = (perf_counter() - t) * 500
            flags.append(dict(group=group, scene=scene.name, model=name, mode=ev.mode,
                              local_mode=ev_local.mode, confidence=ev.confidence,
                              planarity=ev.model_planarity, local_planarity=ev_local.model_planarity,
                              texture_range=ev.texture_range, texture_fit=ev.texture_fit,
                              angle=ev.angle_deg, suggestion=ev.suggestion(), assess_ms=assess_ms))
            cands = [('auto', raw), ('fit_surface', fit_surface(raw)[0]),
                     ('f5', fused_depth(raw, ev)), ('f5_local', fused_depth(raw, ev_local, sal)),
                     ('f5_auto', automatic_depth(im, raw, sal)[0])]
            if name == 'fp32' and ev.suggestion():
                # One click on the suggested direction: still a user action.
                manual = replace(s, gradient=ev.suggestion(), full_plane=True)
                cands.append(('manual_suggested', prepare_lab(im, LensMaps(raw, raw * 0, None, (), ()), manual).depth))
            for tag, depth in cands:
                d = cv2.resize(np.asarray(depth, 'f'), z.shape[::-1])
                out = render_lens(im, d, s)
                m = stats(srgb_to_linear(out.astype('f') / 65535), target, base, z, scene, a)
                rows.append(dict(group=group, scene=scene.name, model=name, tag=tag,
                                 depth=digest(d), output=digest(out), order=order(d, z),
                                 mae=m['mae'], edge=m['edge'], p99=m['p99']))
                print(group, scene.name, name, tag, round(m['mae'], 6), ev.mode, flush=True)
    (output / 'fusion.json').write_text(json.dumps(dict(rows=rows, evidence=flags), indent=1,
                                                   allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    run(**vars(p.parse_args()))
