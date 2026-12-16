"""Numeric reproduction of P0 prototype B (guard.json) on a different CPU.

P0's guard.py stops when a Scene 2.2 output hash differs from paired.json. On this host
(Intel Xeon, numpy SIMD dispatch differs from P0's AMD EPYC 9V74) the inputs are bit
identical (COCO 872, fixed.tif at 640/960/full) but float rounding in the fit flips some
u16 codes. This script reruns the identical computation, records every hash mismatch,
and compares each ROI median/p95 to P0's guard.json with a stated tolerance instead.
P0 code and P0 results are not modified.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.imaging import load_photo
from scripts.fetch_raw_qa import FIXTURES, PEOPLE_FIXTURE
from research.raw_color_v3.evaluate import COCO, independent_grade, score, validate_inputs
from research.raw_color_v3.guard import ablation, stats, weights
from research.raw_color_v3.repeat import digest

ROOT = Path(__file__).resolve().parents[2]
TOL = .05   # dE00 on ROI medians / p95


def run(directory):
    validate_inputs(directory)
    t = load_photo(directory / PEOPLE_FIXTURE[0]).image
    fields = weights(t)
    originals = [load_photo(directory / 'fixed.tif', 640).image] + [
        load_photo(directory / f[0], 640).image for f in FIXTURES[1:]]
    previous = json.loads((ROOT / 'benchmarks/results/raw-color-v3/paired.json').read_text())
    p0_guard = json.loads((ROOT / 'benchmarks/results/raw-color-v3/guard.json').read_text())
    cases, mismatched_hashes, deltas = [], 0, []
    for i, prev in enumerate(previous['cases']):
        style, label = prev['style'], prev['refs']
        target = independent_grade(t, style)
        refs = [independent_grade(x, style) for x in originals]
        opposite = independent_grade(originals[2], 'cool' if style == 'warm' else 'warm')
        images = dict(fuji=refs[:1], sony=refs[1:2], canon=refs[2:], consensus=refs,
                      outlier=[refs[0], refs[1], opposite])[label]
        versions = ablation(t, images, fields)
        mismatched_hashes += digest(versions['scene22']) != prev['metrics']['scene22']['output_pixel_sha']
        metrics = {name: score(t, img, COCO, target) for name, img in versions.items()}
        cases.append(dict(style=style, refs=label, metrics=metrics))
        for name, m in metrics.items():
            for roi, v in m['roi'].items():
                old = p0_guard['cases'][i]['metrics'][name]['roi'][roi]
                deltas.append(max(abs(v['median'] - old['median']), abs(v['p95'] - old['p95'])))
    validate_inputs(directory)
    summary = stats(cases)
    return dict(summary=summary, p0_summary=p0_guard['summary'], hash_mismatches=int(mismatched_hashes),
                cases=len(cases), max_roi_abs_diff=float(max(deltas)), tolerance=TOL,
                numeric_match=bool(max(deltas) <= TOL))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('fixtures', type=Path)
    p.add_argument('report', type=Path)
    a = p.parse_args()
    cv2.setNumThreads(2)
    r = run(a.fixtures)
    with a.report.open('x') as f:
        json.dump(r, f, indent=1, allow_nan=False)
        f.write('\n')
    print(json.dumps({k: v for k, v in r.items() if k not in ('summary', 'p0_summary')}, indent=1))
    for sec in ('positive', 'identity'):
        for ver in r['summary'][sec]:
            a_, b_ = r['summary'][sec][ver], r['p0_summary'][sec][ver]
            print(sec, ver, {k: (round(a_[k]['mean_of_medians'], 4), round(b_[k]['mean_of_medians'], 4)) for k in a_})
