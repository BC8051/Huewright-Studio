"""Separate direction evidence from a user-supplied plane. No held-out photographs."""
import argparse
from dataclasses import replace
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.model_store import DEPTH_FP32, DEPTH_Q4, configure_store
from .baseline import digest
from .charts import charts, oracle
from .compare import order, stats
from .perspective import planes
from .photos import approved, checked, write

DOC = Path(__file__).with_name('continuation')
LINES = {'incline': (.35,.2,.65,.8), 'floor': (.5,.15,.5,.85)}


def run(models, sources, output):
    output.mkdir(exist_ok=False, parents=True)
    cv2.setNumThreads(1)
    configure_store(models)
    prior = json.loads((DOC/'depth.json').read_text())
    rows, alerts, photos = [], [], []
    for scene in (*charts(), *planes()):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(rgb))
        s = LensBlur(enabled=True, mode='manual', renderer=2, low=scene.focus, high=scene.focus,
                     amount=1., boost=0.)
        if scene.name in LINES:
            target = oracle(scene)[0]
        for name, model in [('fp32', DEPTH_FP32), ('q4', DEPTH_Q4)]:
            raw = depth_map(im, gpu=False, model=model)[0]
            control = next(v for v in prior if v['scene']==scene.name and v['model']==name)
            if digest(raw)!=control['depth'] or digest(im)!=control['rgb']:
                raise ValueError('Changed chart or depth model')
            maps = LensMaps(raw, raw*0, None, (), ())
            m = prepare_lab(im, maps, s)
            alerts.append(dict(scene=scene.name, model=name, alert=m.ambiguous))
            if scene.name not in LINES:
                continue
            rot = depth_map(im[::-1,::-1].copy(), gpu=False, model=model)[0][::-1,::-1]
            runs = [('original', raw), ('rotated', rot), ('mean', (raw+rot)*.5)]
            if name=='fp32':
                for full in (False, True):
                    manual = replace(s, gradient=LINES[scene.name], full_plane=full)
                    runs.append(('extended' if full else 'short', prepare_lab(im, maps, manual).depth))
                runs.append(('reversed', 1-runs[-1][1]))
            for key, depth in runs:
                # Match the original optical-only controls, without portrait guidance.
                plane = cv2.resize(depth, z.shape[::-1])
                pixels = render_lens(im, plane, s)
                write(output, f'{scene.name}-{name}-{key}', pixels)
                rows.append(dict(scene=scene.name, model=name, tag=key, depth=digest(plane),
                                 input=digest(im), output=digest(pixels), order=order(plane,z),
                                 line=LINES[scene.name] if key in ('short','extended','reversed') else None,
                                 **stats(srgb_to_linear(pixels.astype('f')/65535), target,
                                         srgb_to_linear(im.astype('f')/65535), z, scene, a)))
                print(scene.name, name, key, round(rows[-1]['mae'], 6), flush=True)

    files = {name:(file, sha) for name, file, sha, *_ in approved()}
    for v in json.loads((DOC/'additional.json').read_text()):
        files[v['scene']] = v['file'], v['sha256']
    for v in json.loads((DOC/'followup/studio-photos.json').read_text()):
        file, sha = files[v['scene']]
        checked(sources/file, sha)
        im = load_photo(sources/file, max(v['size'])).image
        if digest(im)!=v['input']:
            raise ValueError('Source mismatch')
        raw = depth_map(im, gpu=False, model=DEPTH_FP32)[0]
        m = prepare_lab(im, LensMaps(raw, raw*0, None, (), ()), LensBlur(renderer=2))
        photos.append(dict(scene=v['scene'], input=v['input'], depth=digest(raw), alert=m.ambiguous))
    report = dict(results=rows, charts=alerts, photos_fp32=photos)
    (output/'direction.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')


if __name__=='__main__':
    p = argparse.ArgumentParser()
    for key in ('models', 'sources', 'output'):
        p.add_argument(key,type=Path)
    run(**vars(p.parse_args()))
