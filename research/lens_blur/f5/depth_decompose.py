"""F5-A1/A2. Reproduce the F4 slope gap and split it into error sources.

Every oracle variant below uses the analytical truth and is a *diagnostic*.
None of them is an automatic candidate. The point is to tell which part of
the auto-depth error is order, scale, plane direction, lattice resampling or
occlusion boundaries, so that new candidates are aimed at the right part.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.model_store import DEPTH_FP32, DEPTH_Q4, configure_store
from ..baseline import digest
from ..charts import charts, oracle
from ..compare import order, stats
from ..perspective import planes

DOC = Path(__file__).resolve().parents[1] / 'continuation'
F4_SLOPES = ('incline', 'floor')


def isotonic(x, y, bins=256):
    """Best non-decreasing map x -> y (pool adjacent violators on quantile bins)."""
    edges = np.unique(np.quantile(x, np.linspace(0, 1, bins + 1)))
    idx = np.clip(np.searchsorted(edges, x, 'right') - 1, 0, len(edges) - 2)
    n = np.bincount(idx.ravel(), minlength=len(edges) - 1).astype('d')
    s = np.bincount(idx.ravel(), y.ravel().astype('d'), minlength=len(edges) - 1)
    blocks = []  # [sum, count, first_bin, last_bin]
    for i in np.flatnonzero(n):
        blocks.append([s[i], n[i], i, i])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            b = blocks.pop()
            blocks[-1][0] += b[0]
            blocks[-1][1] += b[1]
            blocks[-1][3] = b[3]
    value = np.zeros(len(edges) - 1)
    for total, count, lo, hi in blocks:
        value[lo:hi + 1] = total / count
    return value[idx].astype('f')


def affine(x, y):
    design = np.column_stack([x.ravel(), np.ones(x.size)])
    (a, b), *_ = np.linalg.lstsq(design, y.ravel(), rcond=None)
    return np.clip(a * x + b, 0, 1).astype('f'), float(a)


def plane_fit(d):
    h, w = d.shape
    y, x = np.mgrid[:h, :w]
    u, v = x / (w - 1), y / (h - 1)
    design = np.column_stack([u.ravel(), v.ravel(), np.ones(d.size)])
    coeff, *_ = np.linalg.lstsq(design, d.ravel().astype('d'), rcond=None)
    fitted = (design @ coeff).reshape(h, w)
    resid = d - fitted
    explained = 1 - float(resid.var() / max(d.var(), 1e-12))
    return fitted.astype('f'), coeff, explained


def angle(c1, c2, shape):
    """Angle between image-space depth gradients, in pixel units (degrees)."""
    h, w = shape
    g1 = np.array([c1[0] / (w - 1), c1[1] / (h - 1)])
    g2 = np.array([c2[0] / (w - 1), c2[1] / (h - 1)])
    cos = g1 @ g2 / max(np.linalg.norm(g1) * np.linalg.norm(g2), 1e-12)
    return float(np.degrees(np.arccos(np.clip(cos, -1, 1))))


def boundary_band(z, width=7):
    k = np.ones((2 * width + 1,) * 2, 'B')
    return (cv2.dilate(z, k) - cv2.erode(z, k)) > .12


def variants(z, d, lattice):
    """Yield (tag, depth, description). Diagnostic oracles marked by name."""
    yield 'auto', d, 'model output, bilinear to frame (F4 path)'
    down = cv2.resize(z, lattice[::-1], interpolation=cv2.INTER_AREA)
    yield 'oracle_resampled_truth', cv2.resize(down, z.shape[::-1]), \
        'truth through the model lattice and back: resampling component'
    yield 'oracle_affine', affine(d, z)[0], 'least-squares scale+offset to truth: removes scale error'
    yield 'oracle_isotonic', isotonic(d, z), 'best monotone remap to truth: only ranking error remains'
    pf, coeff, _ = plane_fit(d)
    yield 'oracle_plane_affine', affine(pf, z)[0], 'auto plane, then scale/offset to truth: direction error'
    _, tc, _ = plane_fit(z)
    g = np.array([coeff[0], coeff[1]])
    h, w = z.shape
    yy, xx = np.mgrid[:h, :w]
    proj = (xx / (w - 1)) * g[0] + (yy / (h - 1)) * g[1]
    yield 'oracle_direction_only', affine(proj.astype('f'), z)[0], \
        'ramp along auto direction, truth range: same as above without bow/curvature'
    band = boundary_band(z)
    if band.any():
        fitted = affine(d, z)[0]
        yield 'oracle_truth_outside_band', np.where(band, fitted, z), \
            'truth except a 7px occlusion band (auto, affine fitted): boundary component'
        yield 'oracle_auto_outside_band', np.where(band, z, fitted), \
            'auto (affine fitted) except the band: interior component'
    yield 'oracle_reversed_truth', 1 - z, 'reverse of truth: worst-case direction reference'


def run(models, output, scenes=None):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    prior = json.loads((DOC / 'depth.json').read_text())
    rows = []
    for scene in (*charts(), *planes()):
        if scenes and scene.name not in scenes:
            continue
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(rgb))
        s = LensBlur(enabled=True, mode='manual', renderer=2, low=scene.focus, high=scene.focus,
                     amount=1., boost=0.)
        target = oracle(scene)[0]
        base = srgb_to_linear(im.astype('f') / 65535)
        for name, model in (('fp32', DEPTH_FP32), ('q4', DEPTH_Q4)):
            raw = depth_map(im, gpu=False, model=model)[0]
            control = next((v for v in prior if v['scene'] == scene.name and v['model'] == name), None)
            locked = control is not None and digest(raw) == control['depth'] and digest(im) == control['rgb']
            if control is not None and digest(im) != control['rgb']:
                raise ValueError('Changed chart input: ' + scene.name)
            d = cv2.resize(raw, z.shape[::-1])
            # A depth digest can differ across CPU kernels. Record and compare
            # the stored ordering and MAE instead of silently accepting it.
            drift = None if locked or control is None else dict(
                prior_order=control['order'], order=order(d, z),
                prior_depth_mae=control['depth_mae'], depth_mae=float(abs(z - d).mean()))
            pf, coeff, explained = plane_fit(d)
            _, tc, _ = plane_fit(z)
            info = dict(scene=scene.name, model=name, locked=locked, drift=drift, lattice=list(raw.shape),
                        plane_angle_deg=angle(coeff, tc, z.shape), plane_explained=explained,
                        affine_gain=affine(d, z)[1], order=order(d, z),
                        corr=float(np.corrcoef(d.ravel(), z.ravel())[0, 1]) if z.std() > 0 else None)
            for tag, depth, note in [('truth', z, 'analytical depth: renderer floor'),
                                     *variants(z, d, raw.shape)]:
                if name == 'q4' and tag in ('truth', 'oracle_resampled_truth', 'oracle_reversed_truth'):
                    continue
                out = render_lens(im, np.clip(depth, 0, 1).astype('f'), s)
                m = stats(srgb_to_linear(out.astype('f') / 65535), target, base, z, scene, a)
                rows.append(dict(info, tag=tag, note=note, depth=digest(np.asarray(depth, 'f')),
                                 output=digest(out), mae=m['mae'], edge=m['edge'], p99=m['p99']))
                print(scene.name, name, tag, round(m['mae'], 6), flush=True)
    summary = {}
    for name in ('fp32', 'q4'):
        for tag in sorted({r['tag'] for r in rows if r['model'] == name}):
            v = [r['mae'] for r in rows if r['model'] == name and r['tag'] == tag and r['scene'] in F4_SLOPES]
            if len(v) == 2:
                summary[f'{name}:{tag}'] = sum(v) / 2
    report = dict(rows=rows, f4_slopes_mean=summary,
                  note='oracle_* rows use the analytical truth and are diagnostics, never candidates')
    (output / 'decompose.json').write_text(json.dumps(report, indent=1, allow_nan=False) + '\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--scenes', nargs='*')
    run(**vars(p.parse_args()))
