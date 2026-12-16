"""Compare old, continuous and explicitly user-guided depth at fixed aperture."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_surface import fit_surface, ramp
from .baseline import digest
from .charts import charts, oracle
from .compare import order, stats
from .engine import render
from .geometry import refine
from .perspective import planes

DRAGS = {'floor': (.5,0,.5,1), 'incline': (0,.5,1,.5)}


def run(depth, output):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    rows = []
    prior = json.loads(Path(__file__).with_name('continuation').joinpath('paired.json').read_text())
    for scene in (*charts(), *planes()):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(rgb))
        linear = srgb_to_linear(im.astype('f')/65535)
        target = oracle(scene)[0]
        name, f = scene.name, scene.focus
        alpha = a if ((a > 0) & (a < 1)).any() else None
        for key in ('truth', 'fp32', 'q4') + (('drag',) if name in DRAGS else ()):
            fitted = False
            if key == 'truth':
                d = z
            elif key == 'drag':
                d = ramp(z.shape, DRAGS[name])
            else:
                with np.load(depth/f'{key}-{name}.npz') as npz:
                    raw = npz['raw']
                estimated, fitted = fit_surface(raw)
                d = cv2.resize(estimated, z.shape[::-1]) if fitted else refine(raw, z.shape)[0]
            previous = next(x for x in prior if x['scene'] == name and
                            x['model'] == ('fp32' if key == 'drag' else key) and
                            x['path'] == ('fitted' if fitted else 'r2'))
            if key != 'drag' and previous['depth'] != digest(d):
                raise ValueError('Depth mismatch')
            details = {}
            out = render(linear, d, (f, f), amount=1., alpha=alpha, samples=512,
                         continuous=True, debug=details)
            pixels = to_u16(linear_to_srgb(out))
            pred = srgb_to_linear(pixels.astype('f')/65535)
            tifffile.imwrite(output/f'{name}-{key}.tif', pixels)
            row = dict(scene=name, model=key, fitted=fitted, output=digest(pixels),
                       old=previous['mae'], order=order(d,z), unchanged=previous['output']==digest(pixels),
                       visibility_error=float(abs(details['visibility'].sum(0)-1).max()),
                       **stats(pred, target, linear, z, scene, a))
            rows.append(row)
            print(json.dumps(row, allow_nan=False), flush=True)
    (output/'optics.json').write_text(json.dumps(rows, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('depth',type=Path)
    p.add_argument('output',type=Path)
    run(**vars(p.parse_args()))
