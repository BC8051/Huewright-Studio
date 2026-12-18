"""Replay an explicitly manual correction on the verified antler fixture."""
import argparse
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import tifffile

from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import Correction, decode_lens
from tone_relay.model_store import configure_store


def replay(proofs, models):
    configure_store(models)
    spec = next(t for t in json.loads((proofs/'photos.json').read_text()) if t['name'] == 'white')
    rgb = tifffile.imread(proofs/'white-input.tif')
    if sha256(rgb.tobytes()).hexdigest() != spec['input_rgb16'] or rgb.shape[:2] != (1200, 901):
        raise ValueError('Run lens_blur_photos.py at default size first')
    settings = decode_lens(spec['settings'])
    maps = analyze(rgb, settings, gpu=False)
    # Points traced by hand on the published 288 px review crop.
    paths = (
        ((132, 84), (116, 72), (102, 68), (97, 50)),
        ((115, 72), (107, 53), (107, 27)),
        ((125, 77), (127, 59)),
        ((138, 92), (138, 68)),
        ((187, 106), (204, 107), (224, 108), (240, 94)),
        ((186, 106), (199, 91)),
        ((207, 105), (217, 99)),
        ((215, 109), (225, 119), (235, 118)),
    )
    strokes = tuple(Correction('focus', tuple(((279+x)/900, (288+y)/1199) for x, y in path),
                               size=.014, feather=.49, auto_mask=True) for path in paths)
    manual = replace(settings, strokes=strokes)
    result = maps.render(rgb, manual)
    old = tifffile.imread(proofs/'white-lens.tif')
    roi = np.s_[310:414, 370:524]
    if not np.any(result[roi] != old[roi]):
        raise AssertionError('Manual correction did not reach the target')
    tifffile.imwrite(proofs/'white-manual.tif', result, photometric='rgb')
    receipt = dict(settings=asdict(manual), sha256=sha256(result.tobytes()).hexdigest(),
                   source=spec['source'], credit=spec['credit'], license=spec['license'])
    (proofs/'white-manual.json').write_text(json.dumps(receipt, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('proofs', type=Path)
    parser.add_argument('models', type=Path)
    args = parser.parse_args()
    replay(args.proofs, args.models)
