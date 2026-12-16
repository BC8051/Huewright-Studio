"""Reject mismatched historical inputs or outputs before a paired run."""
import argparse
import json
from pathlib import Path

import numpy as np
import tifffile

from research.lens_blur.baseline import digest
from research.lens_blur.photos import approved, checked

LAB = Path(__file__).resolve().parents[1] / 'research' / 'lens_blur'


def verify(source, charts, photos):
    def check(array, sha):
        if digest(array) != sha or not np.isfinite(array).all():
            raise ValueError('Unexpected pixel content or invalid values')

    cases = json.loads((LAB / 'cross.json').read_text())
    for case in cases:
        scene = case['case']
        tag = f"{scene}-{case['variant']}-r{case['renderer']}"
        check(tifffile.imread(charts / (scene + '.tif')), case['input'])
        check(tifffile.imread(charts / (tag + '.tif')), case['output'])
        with np.load(charts / (tag + '.npz')) as maps:
            check(maps['raw_depth'], case['depth'])
            check(maps['alpha'], case['alpha'])
        with np.load(charts / (scene + '-truth.npz')) as truth:
            check(truth['truth'], case['truth'])
    refs = json.loads((LAB / 'photos.json').read_text())
    for name, filename, sha, _, _ in approved():
        checked(source / filename, sha)
        case = next(row for row in refs if row['scene'] == name)
        if sha != case['source_sha256']:
            raise ValueError('Unexpected source')
        for key in ('input', 'r1', 'r2'):
            check(tifffile.imread(photos / name / (key + '.tif')), case[key])
        with np.load(photos / name / 'analysis.npz') as maps:
            check(maps['fp32'], case['depth'])
            check(maps['q4'], case['q4'])
    print(f'Verified {len(cases)} chart outputs and {len(refs)} photo triplets')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('source', 'charts', 'photos'):
        parser.add_argument(key, type=Path)
    verify(**vars(parser.parse_args()))
