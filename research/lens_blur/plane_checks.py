"""Compare explicit corrections with the same coverage, then shift that matte by a pixel."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import MODNET
from .baseline import digest
from .charts import Chart, Sheet, charts, oracle
from .compare import stats
from .photos import write


def variations():
    original = {c.name: c for c in charts()}
    for key in ('near-rail', 'transparent-frame', 'white-antler', 'backlit-strands', 'overlap'):
        yield original[key], (), (.10, .6, .85)
    # Ground and foreground depths intentionally differ from the corrections.
    floor = original['floor'].sheets[0]
    rail = original['near-rail'].sheets[1]
    pane = original['transparent-frame'].sheets[1]
    for name, front, direction, focus in (
            ('crossing-rail', rail, 1, .47), ('crossing-pane', pane, -1, .93)):
        z = floor.z if direction == 1 else 1-floor.z
        ground = Sheet(floor.rgb, floor.alpha, .04+.76*z)
        line = (.5, 0, .5, 1) if direction == 1 else (.5, 1, .5, 0)
        yield Chart(name, focus, [ground, front]), line, (.1, .8, .95)


def check(depth, output):
    cv2.setNumThreads(1)
    output.mkdir(exist_ok=False, parents=True)
    rows = []
    for scene, line, planes in variations():
        rgb, z, coverage, _ = scene.observed()
        image = to_u16(linear_to_srgb(rgb))
        target = oracle(scene)[0]
        write(output, scene.name+'-input', image)
        write(output, scene.name+'-reference', to_u16(linear_to_srgb(target)))
        s = LensBlur(enabled=True, renderer=2, mode='manual', amount=1., low=scene.focus,
                     high=scene.focus, boost=0, alpha_model=MODNET.version, gradient=line)
        shifted = cv2.copyMakeBorder(coverage[:, :-1], 0, 0, 1, 0, cv2.BORDER_REPLICATE)
        if line:
            # The previous single-plane override ignores the inference.
            raw = np.zeros_like(z)
            runs = [('whole', (), coverage)]
        else:
            with np.load(depth/f'fp32-{scene.name}.npz') as f:
                raw = f['raw']
            # The older optical-only chart tests use a different split.
            runs = [('inferred', (), coverage)]
        runs += [('guided', planes, coverage), ('shift', planes, shifted)]
        for tag, controls, alpha in runs:
            settings = replace(s, planes=controls)
            maps = LensMaps(raw, alpha, alpha, (), ())
            start = perf_counter()
            prepared = prepare_lab(image, maps, settings)
            middle = perf_counter()
            pixels = prepared.render(image, settings)
            end = perf_counter()
            write(output, scene.name+'-'+tag, pixels)
            row = dict(scene=scene.name, tag=tag, direction=line, planes=controls,
                       focus=scene.focus, input=digest(image), output=digest(pixels),
                       coverage=digest(alpha), prepare_ms=1000*(middle-start),
                       render_inclusive_ms=1000*(end-middle),
                       **stats(srgb_to_linear(pixels.astype('f')/65535), target,
                               srgb_to_linear(image.astype('f')/65535), z, scene, coverage))
            print(scene.name, tag, *(None if row[k] is None else round(row[k], 6)
                                      for k in ('mae', 'edge', 'spill', 'partial')), flush=True)
            rows.append(row)
    (output/'planes.json').write_text(json.dumps(rows, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('depth', type=Path)
    parser.add_argument('output', type=Path)
    check(**vars(parser.parse_args()))
