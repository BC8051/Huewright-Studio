"""Fixed-sampling R2 depth substitution on the original and perspective charts."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_surface import fit_surface

from .baseline import digest
from .charts import charts, oracle
from .compare import order, stats
from .engine import render
from .geometry import refine
from .perspective import planes


def run(depth, output):
    output.mkdir(exist_ok=False, parents=True)
    records = {(x['scene'], x['model']): x for x in json.loads((depth/'depth.json').read_text())}
    cv2.setNumThreads(1)
    rows = []
    for scene in (*charts(), *planes()):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(rgb))
        linear = srgb_to_linear(im.astype('f')/65535)
        alpha = a if ((a > 0) & (a < 1)).any() else None
        target, _, _ = oracle(scene)
        name, f = scene.name, scene.focus
        tifffile.imwrite(output / (name+'-gt.tif'), to_u16(linear_to_srgb(target)))
        for key in ('truth', 'fp32', 'q4', 'small', 'base'):
            if key == 'truth':
                raw = z
            else:
                with np.load(depth / f'{key}-{name}.npz') as npz:
                    raw = npz['raw']
                rec = records[name, key]
                if rec['rgb'] != digest(im) or rec['depth'] != digest(raw):
                    raise ValueError('Wrong depth or RGB pair')
            d = raw if key == 'truth' else refine(raw, z.shape)[0]
            choices = [('r2', d)]
            if key != 'truth':
                fitted, ok = fit_surface(raw)
                if ok:
                    choices.append(('fitted', cv2.resize(fitted, z.shape[::-1])))
            if name in ('pavement', 'tilted', 'opposite'):
                choices.append(('r1', cv2.resize(raw, z.shape[::-1])))
            for mode, pred in choices:
                start = perf_counter()
                if mode == 'r1':
                    settings = LensBlur(enabled=True, mode='manual', amount=1, low=f, high=f, boost=0)
                    out = render_lens(im, pred, settings)
                else:
                    result = render(linear, pred, (f, f), amount=1, samples=512, alpha=alpha)
                    out = to_u16(linear_to_srgb(result))
                ms = (perf_counter()-start)*1000
                rendered = srgb_to_linear(out.astype('f')/65535)
                tifffile.imwrite(output / f'{name}-{key}-{mode}.tif', out)
                item = dict(scene=name, model=key, path=mode, depth=digest(pred), output=digest(out),
                            signed_coc_mae=float(abs(z-pred).mean()*scene.scale),
                            radius_mae=float(abs(abs(z-f)-abs(pred-f)).mean()*scene.scale),
                            order=order(pred, z), wall_ms=round(ms, 2),
                            **stats(rendered, target, linear, z, scene, a))
                rows.append(item)
                print(json.dumps(item, allow_nan=False), flush=True)
    (output/'paired.json').write_text(json.dumps(rows, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for param in ('depth', 'output'):
        p.add_argument(param, type=Path)
    run(**vars(p.parse_args()))
