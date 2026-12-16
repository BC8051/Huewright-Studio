"""Null calibration: how much do style descriptors differ between UNGRADED images?

Uses only development data: the dev synthetic scenes, their (ungraded) reference
scenes, and three public real photographs bundled with scikit-image 0.26.0
(coffee CC0, chelsea CC0, rocket NASA public domain). The NASA astronaut photo is
kept out because it is the real-photo evaluation subject; holdout scenes are never
read here. Writes null_calibration.json (committed, small).
"""
from __future__ import annotations

import argparse
import itertools
import json

import numpy as np
from skimage import data as skdata

from .engine import CALIBRATION, DIMS, describe
from .synth import reference_specs, render, spec_grid


def real_dev_images():
    return {n: getattr(skdata, n)().astype(np.uint16) * 257 for n in ('coffee', 'chelsea', 'rocket')}


def ungraded_dev_images():
    images = {}
    rng = np.random.default_rng(11)
    for spec in spec_grid('dev'):
        images[spec.name] = render(spec).image
        for r in reference_specs(spec, 3, rng):
            images[r.name] = render(r).image
    images.update(real_dev_images())
    return images


def run():
    images = ungraded_dev_images()
    names = sorted(images)
    d = np.array([describe(images[n])['d'] for n in names])
    diffs = []
    for i, j in itertools.combinations(range(len(names)), 2):
        diffs.append(d[i] - d[j])
    diffs = np.array(diffs)
    sigma = []
    for k in range(diffs.shape[1]):
        v = diffs[:, k]
        v = v[np.isfinite(v)]
        mad = 1.4826 * np.median(np.abs(v - np.median(v)))
        sigma.append(float(max(mad, 1e-4)))
    return dict(sigma_delta=sigma, dims=DIMS, images=names, pairs=int(len(diffs)),
                note='robust (MAD) spread of descriptor differences between ungraded dev images')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--write', action='store_true', help='overwrite null_calibration.json')
    a = p.parse_args()
    result = run()
    print(json.dumps(dict(zip(result['dims'], np.round(result['sigma_delta'], 4).tolist())), indent=1))
    if a.write:
        CALIBRATION.write_text(json.dumps(result, indent=1) + '\n')
        print('wrote', CALIBRATION)
