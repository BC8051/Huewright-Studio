"""Hair-fringe round: how much of the GT hair the render's edge protection actually covers, at 1024 px.

For each image (long side 1024): GT alpha from the P3M mask file, BiRefNet / U2Net-P probabilities from the stored
planes, MODNet alpha computed once and cached (PLANES_DIR/<name>.modnet.npy).
The protection is the product's: guided filter of the selected probability on the gray image, then the smoothstep
over MATTE_PROTECT, keep >= .5 counts as protected (held sharp whatever its depth).

Metrics per candidate:
  hair_thin  share of GT thin structures (GT > .5 minus its opening, disk 1.2 % of the short side) protected
  hair_soft  share of GT semi-transparent pixels (.25 < GT < .95) protected
  bg_prot    share of GT background (GT < .02) within 3 % of the short side outside the subject that is protected
             (background held sharp next to the subject: the "毛邊" failure)
  iou        IoU of protected vs GT > .5

usage: hair_eval.py REPO P3M_DIR PLANES_DIR LIST OUT.json CANDIDATES(comma)
"""
import os
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

repo, p3m, planes_dir = (Path(p) for p in sys.argv[1:4])
listing, out_path, wanted = sys.argv[4], Path(sys.argv[5]), sys.argv[6].split(',')
sys.path.insert(0, str(repo))
from tone_relay.depth_refinement import guided  # noqa: E402
from tone_relay.lens_blur import MATTE_PROTECT, SELECT_BODY  # noqa: E402

LONG = 1024


def disk(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2)


def modnet(name, rgb8):
    cache = planes_dir / f'{name}.modnet.npy'
    if cache.is_file():
        return np.load(cache).astype(np.float32)
    from tone_relay.lens_analysis import _registered
    from tone_relay.model_store import MODNET, configure_store
    from tone_relay.portrait_matte import portrait_alpha
    # Model store of the machine that runs this tool (scripts/audit_sources.py rejects a home path here).
    configure_store(Path(os.environ.get('TONERELAY_TOOLS_MODELS', 'models')))
    alpha, _ = portrait_alpha(rgb8.astype(np.uint16) * 257, weight=_registered('portrait_alpha', MODNET.version)[1])
    np.save(cache, alpha.astype(np.float16))
    return alpha.astype(np.float32)


def protect(gray, prob, radius, window=None):
    matte = guided(gray, prob.astype(np.float32), radius)
    lo, hi = window or MATTE_PROTECT
    keep = np.clip((matte - lo) / (hi - lo), 0., 1.)
    return keep * keep * (3. - 2. * keep)


def band_of(mask, frac, short):
    return cv2.dilate(mask.astype(np.uint8), disk(max(1, round(frac * short)))) > 0


def candidates(b, u, m, short):
    """Fusions, all on the BiRefNet grid resized to the image."""
    body = b > .5
    near2 = band_of(body, .02, short)
    near4 = band_of(body, .04, short)
    return {
        'birefnet': b,
        'max_u2_b2': np.maximum(b, u * near2),
        'max_u2_b4': np.maximum(b, u * near4),
        'max_mod_b2': np.maximum(b, m * near2),
        'max_mod_b4': np.maximum(b, m * near4),
        'mod_hair_b2': np.maximum(b, np.where(near2 & (m > b), m, 0.)),
        'avg_mod_b2': np.where(near2, np.maximum(b, .5 * (b + m)), b),
        'agree_u2mod_b4': np.maximum(b, np.minimum(u, m) * near4),
        'u2': u,
        'modnet': m,
    }


rows = []
for name in (planes_dir / listing).read_text().split():
    f = planes_dir / f'{name}.npz'
    if not f.is_file():
        continue
    z = np.load(f)
    with Image.open(p3m / 'image' / f'{name}.jpg') as im:
        rgb = np.asarray(im.convert('RGB'))
    with Image.open(p3m / 'mask' / f'{name}.png') as im:
        gt = np.asarray(im.convert('L'), np.float32) / 255
    s = LONG / max(rgb.shape[:2])
    size = (round(rgb.shape[1] * s), round(rgb.shape[0] * s))
    rgb = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
    gt = cv2.resize(gt, size, interpolation=cv2.INTER_AREA)
    h, w = gt.shape
    short = min(h, w)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    rs = lambda a: cv2.resize(a.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)  # noqa: E731
    b, u = rs(z['birefnet']), rs(z['u2'])
    need_mod = any(k in wanted for k in ('max_mod_b2', 'max_mod_b4', 'mod_hair_b2', 'avg_mod_b2', 'agree_u2mod_b4', 'modnet'))
    m = rs(modnet(name, rgb)) if need_mod else np.zeros_like(b)
    gtm = (gt > .5).astype(np.uint8)
    thin = (gtm > 0) & (cv2.morphologyEx(gtm, cv2.MORPH_OPEN, disk(max(1, round(SELECT_BODY * short)))) == 0)
    soft = (gt > .25) & (gt < .95)
    outside = band_of(gtm, .03, short) & (gt < .02)
    radius = max(1, round(max(h, w) / 520))
    row = dict(id=name, thin_px=int(thin.sum()), soft_px=int(soft.sum()))
    cands = candidates(b, u, m, short)
    for key in wanted:
        if key.startswith('win_'):          # win_LO_HI in hundredths, e.g. win_05_20 = (.05, .20)
            lo, hi = key.split('_')[1:]
            cands[key] = (b, (int(lo) / 100, int(hi) / 100))
    for key, prob in cands.items():
        if key not in wanted:
            continue
        prob, window = prob if isinstance(prob, tuple) else (prob, None)
        keep = protect(gray, prob, radius, window)
        k = keep >= .5
        full = keep >= .95
        row[key] = dict(
            hair_full=float(full[thin | soft].mean()) if (thin | soft).sum() >= 30 else None,
            bg_full=float(full[outside].mean()) if outside.any() else None,
            hair_thin=float(k[thin].mean()) if thin.sum() >= 30 else None,
            hair_soft=float(k[soft].mean()) if soft.sum() >= 30 else None,
            bg_prot=float(k[outside].mean()) if outside.any() else None,
            iou=float((k & (gtm > 0)).sum() / max(1, (k | (gtm > 0)).sum())))
    rows.append(row)
out_path.write_text(json.dumps(rows, indent=1))
print('n', len(rows))
for key in wanted:
    vals = {m: [r[key][m] for r in rows if key in r and r[key][m] is not None] for m in ('hair_thin', 'hair_soft', 'hair_full', 'bg_prot', 'bg_full', 'iou')}
    print(f'{key:16}', '  '.join(f'{m} {np.median(v):.4f}/{np.mean(v):.4f}' for m, v in vals.items() if v))
