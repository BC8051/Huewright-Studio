"""Colour noise of the camera-RAW develop with its noise steps off and on (tone_relay/raw_clean.py).

    python benchmarks/raw_noise/before_after.py OUT.json RAW [RAW ...] [--reference DIR]

For each RAW the full-size frame is developed twice (TONERELAY_RAW_CLEAN=0, then the default) and compared in flat
64 px blocks, grouped by lightness: colour noise finer than about 1.5 px and in blotches of 1.5 to 8 px (CIELAB a/b,
8 bit), luminance noise, and the blocks' mean colour. With --reference, a JPEG of the same name in DIR (another
converter's export of the same RAW, same size or centred in ours) is measured in the same blocks.
Also: seconds for each develop and for the steps, how many photosites were repaired, and how much of the colour
gradient at strong colour edges is kept.

The photos stay where they are; only numbers are written.
"""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2
import numpy as np

from tone_relay import raw_clean
from tone_relay.imaging import load_photo

BLOCK = 64
RANGES = ((0, 4), (4, 15), (15, 30), (30, 50), (50, 75), (75, 95))


def lab(rgb8):
    return cv2.cvtColor(rgb8.astype(np.float32) / 255., cv2.COLOR_RGB2LAB)


def blocks(plane):
    h, w = plane.shape[0] // BLOCK * BLOCK, plane.shape[1] // BLOCK * BLOCK
    return plane[:h, :w].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK).swapaxes(1, 2).reshape(-1, BLOCK * BLOCK)


def bands(plane):
    """RMS of a detrended plane finer than about 1.5 px, and from there to 8 px."""
    rest = plane - cv2.GaussianBlur(plane, (0, 0), 8)
    low = cv2.GaussianBlur(rest, (0, 0), 1.5)
    return float(np.sqrt(((rest - low) ** 2).mean())), float(np.sqrt((low ** 2).mean()))


def colour_gradient(frame):
    smooth = cv2.GaussianBlur(frame[..., 1:], (0, 0), .8)
    dx, dy = (cv2.Sobel(smooth, cv2.CV_32F, *order, ksize=3) / 8 for order in ((1, 0), (0, 1)))
    return np.sqrt((dx ** 2 + dy ** 2).sum(2))


def measure(path, reference):
    clock = {}
    originals = {name: getattr(raw_clean, name) for name in ('repair_outliers', 'lift_darks', 'finish')}

    def timed(name):
        def call(*args, **more):
            start = time.monotonic()
            result = originals[name](*args, **more)
            clock[name] = round(time.monotonic() - start, 2)
            if name == 'repair_outliers':
                clock['repaired'] = result
            if name == 'lift_darks':
                clock['margin'] = None if result is None else result.margin
            return result
        return call

    frames, seconds = {}, {}
    try:
        for name in originals:
            setattr(raw_clean, name, timed(name))
        for label, flag in (('off', '0'), ('on', '1')):
            os.environ['TONERELAY_RAW_CLEAN'] = flag
            start = time.monotonic()
            frames[label] = (load_photo(path).image >> 8).astype(np.uint8)
            seconds[label] = round(time.monotonic() - start, 1)
    finally:
        for name, function in originals.items():
            setattr(raw_clean, name, function)
        os.environ.pop('TONERELAY_RAW_CLEAN', None)
    other = None
    if reference is not None and (reference / (Path(path).stem + '.jpg')).is_file():
        other = cv2.imread(str(reference / (Path(path).stem + '.jpg')))[..., ::-1]
        top, left = ((frames['off'].shape[i] - other.shape[i]) // 2 for i in (0, 1))
        frames = {k: np.ascontiguousarray(v[top:top + other.shape[0], left:left + other.shape[1]]) for k, v in frames.items()}
    labs = {k: lab(v) for k, v in frames.items()}
    if other is not None:
        labs['reference'] = lab(np.ascontiguousarray(other))
    light = labs.get('reference', labs['off'])[..., 0]
    structure = blocks(cv2.GaussianBlur(light, (0, 0), 4)).std(1)
    level = blocks(light).mean(1)
    columns = light.shape[1] // BLOCK
    result = {'seconds': {**seconds, **clock}, 'frame': list(frames['off'].shape[:2])}
    for low, high in RANGES:
        inside = np.flatnonzero((level >= low) & (level < high))
        chosen = inside[np.argsort(structure[inside])][:50]
        if len(chosen) < 15:
            continue
        row = {}
        for name, frame in labs.items():
            values = []
            for index in chosen:
                y, x = index // columns * BLOCK, index % columns * BLOCK
                tile = frame[y:y + BLOCK, x:x + BLOCK]
                (fine_a, blotch_a), (fine_b, blotch_b), (fine_l, _) = (bands(tile[..., c]) for c in (1, 2, 0))
                values.append((np.hypot(fine_a, fine_b), np.hypot(blotch_a, blotch_b), fine_l,
                               tile[..., 1].mean(), tile[..., 2].mean()))
            row[name] = dict(zip(('colour_fine', 'colour_blotch', 'luminance_fine', 'mean_a', 'mean_b'),
                                 (round(float(v), 2) for v in np.median(np.array(values), 0))))
        result[f'L {low}-{high}'] = row
    before, after = colour_gradient(labs['off']), colour_gradient(labs['on'])
    result['colour_edges_kept'] = {f'{low}-{high} Lab/px': round(float(np.median(after[m] / before[m])), 3)
                                   for low, high in ((8, 16), (16, 999)) for m in [(before >= low) & (before < high)]
                                   if m.sum() > 500}
    return result


def main():
    arguments = sys.argv[1:]
    reference = None
    if '--reference' in arguments:
        at = arguments.index('--reference')
        reference = Path(arguments[at + 1])
        del arguments[at:at + 2]
    if len(arguments) < 2:
        raise SystemExit(__doc__)
    results = {}
    for path in arguments[1:]:
        results[Path(path).name] = measure(path, reference)
        print(Path(path).name, json.dumps(results[Path(path).name]), flush=True)
        Path(arguments[0]).write_text(json.dumps(results, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
