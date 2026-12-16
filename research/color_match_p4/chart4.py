"""P4 colour-chart check of camera metadata (CC0 Pentax K10D frame with a ColorChecker Passport).

    python -m research.color_match_p4.chart4 CACHE_DIR OUT.json

What this measures: how far the camera's own metadata (as-shot neutral + LibRaw/Adobe matrix)
lands from the published chart values, and how much of that is white balance vs matrix. One chart
under one unknown outdoor light: a plausibility check of the metadata path, not a camera profile
and not a spectral measurement.

Reference: X-Rite ColorChecker Classic (formulation after Nov 2014), CIE L*a*b* D50, as published
by X-Rite. Patches are sampled at fixed centres in the 640 px frame (10 x 10 px boxes).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from skimage.color import deltaE_ciede2000, xyz2lab

from . import raw4 as R

FILE = 'pixls-2239.pef'
CENTRES_X = (247, 280, 313, 346, 379, 413)
CENTRES_Y = (264, 296, 329, 361)
HALF = 5
REFERENCE_LAB_D50 = np.array([
    [37.54, 14.37, 14.92], [64.66, 19.27, 17.50], [49.32, -3.82, -22.54], [43.46, -12.74, 22.72],
    [54.94, 9.61, -24.79], [70.48, -32.26, -0.37], [62.73, 35.83, 56.50], [39.43, 10.75, -45.17],
    [50.57, 48.64, 16.67], [30.10, 22.54, -20.87], [71.77, -24.13, 58.19], [71.51, 18.24, 67.37],
    [28.37, 15.42, -49.80], [54.38, -39.72, 32.27], [42.43, 51.05, 28.62], [81.80, 2.67, 80.41],
    [50.63, 51.28, -14.12], [49.57, -29.71, -28.32], [95.19, -1.03, 2.93], [81.29, -0.57, 0.44],
    [66.89, -0.75, -0.06], [50.76, -0.13, 0.14], [35.63, -0.46, -0.48], [20.64, 0.07, -0.46]])
GREYS = slice(18, 24)
D50 = np.array([0.96422, 1., 0.82521])


def patches(cam):
    out = []
    for y in CENTRES_Y:
        for x in CENTRES_X:
            out.append(cam[y - HALF:y + HALF, x - HALF:x + HALF].reshape(-1, 3).mean(0))
    return np.array(out)


def to_lab(xyz_d65, scale):
    xyz_d50 = (xyz_d65 * scale) @ R.cat_matrix(R.D65, D50).T
    return xyz2lab(np.clip(xyz_d50 / D50 * D50, 0, None)[None], illuminant='D50', observer='2')[0]


def exposure_scale(xyz_d65):
    """Exposure is its own layer: scale Y so the grey patches match their reference L* on average."""
    from skimage.color import lab2xyz
    ref_y = lab2xyz(REFERENCE_LAB_D50[GREYS][None], illuminant='D50')[0][:, 1]
    return float(np.median(ref_y / np.maximum(xyz_d65[GREYS, 1], 1e-6)))


def evaluate(xyz_d65):
    lab = to_lab(xyz_d65, exposure_scale(xyz_d65))
    d = deltaE_ciede2000(lab, REFERENCE_LAB_D50)
    return dict(mean=round(float(d.mean()), 2), max=round(float(d.max()), 2), greys=round(float(d[GREYS].mean()), 2),
                chromatic=round(float(d[:18].mean()), 2), per_patch=np.round(d, 2).tolist())


def main(cache, out):
    frames = {r['file']: r for r in json.loads((Path(cache) / 'frames.json').read_text()) if 'frame' in r}
    frame = frames[FILE]['frame']
    cam = np.load(Path(cache) / f'{Path(FILE).stem}.npz')['cam']
    p = patches(cam)
    m = np.asarray(frame['camera_to_xyz'])
    asn = np.asarray(frame['as_shot_neutral'])
    chart_neutral = p[GREYS][1:5].mean(0)            # light and mid greys (white may be near clipping)
    chart_neutral = chart_neutral / chart_neutral[1]
    result = dict(file=FILE, as_shot_neutral=asn.tolist(), chart_neutral=np.round(chart_neutral, 5).tolist(),
                  wb_angle_deg=round(R_angle(asn, chart_neutral), 2), clipped_patches=int((p.max(1) > .95).sum()))
    result['A_metadata'] = evaluate((p / asn) @ m.T)
    result['B_chart_wb_metadata_matrix'] = evaluate((p / chart_neutral) @ m.T)
    # C: 3x3 fitted to the chart (white-balanced by the chart), leave-one-out
    from skimage.color import lab2xyz
    ref_xyz = lab2xyz(REFERENCE_LAB_D50[None], illuminant='D50')[0] @ R.cat_matrix(D50, R.D65).T
    wb = p / chart_neutral
    loo = []
    for i in range(24):
        keep = np.arange(24) != i
        mm, *_ = np.linalg.lstsq(wb[keep], ref_xyz[keep], rcond=None)
        loo.append(wb[i] @ mm)
    result['C_chart_fitted_3x3_loo'] = evaluate(np.array(loo))
    Path(out).write_text(json.dumps(result, indent=1) + '\n')
    print(json.dumps({k: (v if not isinstance(v, dict) else {kk: vv for kk, vv in v.items() if kk != 'per_patch'})
                      for k, v in result.items()}, indent=1))


def R_angle(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(np.degrees(np.arccos(np.clip(a @ b / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
