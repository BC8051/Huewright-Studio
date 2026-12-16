"""Cache measured depth grids for all renderers. No learning on the development set."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.color import linear_to_srgb, to_u16
from tone_relay.depth import depth_map
from tone_relay.model_store import DEPTH_FP32, DEPTH_Q4, configure_store

from .baseline import digest
from .charts import charts
from .compare import order
from .da3 import DA3
from .focus_probe import boundary
from .perspective import planes


def inputs(photos):
    for scene in (*charts(), *planes()):
        rgb, z, _, _ = scene.observed()
        yield scene.name, to_u16(linear_to_srgb(rgb)), z
    for rec in json.loads(Path(__file__).with_name('photos.json').read_text()):
        image = tifffile.imread(photos / rec['scene'] / 'input.tif')
        if digest(image) != rec['input']:
            raise ValueError('Photo input differs from LB5')
        yield rec['scene'], image, None


def run(models, da3, photos, output):
    cv2.setNumThreads(1)
    configure_store(models)
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for key, model in [('fp32', DEPTH_FP32), ('q4', DEPTH_Q4), ('small', None), ('base', None)]:
        start = perf_counter()
        infer = DA3(da3, key) if not model else None
        load = (perf_counter() - start) * 1000
        for i, (name, im, z) in enumerate(inputs(photos)):
            t = perf_counter()
            raw, aux = (depth_map(im, gpu=False, model=model) if model else infer(im))
            elapsed = (perf_counter() - t) * 1000
            d = cv2.resize(raw, im.shape[1::-1])
            row = dict(scene=name, model=key, rgb=digest(im), depth=digest(raw),
                       ms=round(elapsed, 3), cold=i == 0, separate_load_ms=round(load, 2) if not i else None)
            if z is not None:
                row.update(order=order(d, z), depth_mae=float(abs(z - d).mean()), edge=boundary(d, z),
                           corr=float(np.corrcoef(z.ravel(), d.ravel())[0, 1]) if np.ptp(z) and np.ptp(d) else None)
            else:
                with np.load(photos / name / 'analysis.npz') as ref:
                    row.update(disagreement_v2=float(abs(raw - ref['fp32']).mean()))
            np.savez_compressed(output / f'{key}-{name}.npz', raw=raw, aux=aux)
            rows.append(row)
            print(json.dumps(row, allow_nan=False), flush=True)
        del infer
    (output / 'depth.json').write_text(json.dumps(rows, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for param in ('models', 'da3', 'photos', 'output'):
        p.add_argument(param, type=Path)
    run(**vars(p.parse_args()))
