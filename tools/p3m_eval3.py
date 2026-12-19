"""Round 3 gates Q0-Q3 (docs/studio/LENS-SELECT3-241.md): candidate 2 vs candidate 4 on a P3M list.

usage: p3m_eval3.py REPO P3M_DIR PLANES_DIR OUT.json LIST (rest.txt)
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

repo, p3m, planes_dir, out_path = (Path(p) for p in sys.argv[1:5])
listing = sys.argv[5]
sys.path.insert(0, str(repo))
from tone_relay.depth_refinement import guided  # noqa: E402
from tone_relay.lens_blur import (MATTE_PROTECT, SELECT_BODY, LensBlur, focus_range, prune_thin,  # noqa: E402
                                  select_subject, signed_coc)

SHARP = .05


def disk(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2)


def selection(variant, birefnet, u2, depth, faces):
    if variant == 1:
        return u2
    sel = select_subject(birefnet, depth, faces)
    return prune_thin(sel) if variant == 3 else sel   # 4 keeps the mask; its interval prunes inside focus_range


def effective_coc(variant, sel, depth, faces, gray):
    s = LensBlur(enabled=True, amount=.5, mode='subject', auto_focus=2, subject_select=variant)
    interval = focus_range(depth, s, sel, faces)
    coc = signed_coc(depth, interval)
    if variant in (2, 3, 4):
        matte = guided(gray, sel.astype(np.float32), max(1, round(max(depth.shape) / 520)))
        lo, hi = MATTE_PROTECT
        keep = np.clip((matte - lo) / (hi - lo), 0., 1.)
        keep = keep * keep * (3. - 2. * keep)
        coc = (1. - keep) * coc
    return interval, coc


def with_cable(prob, depth, gt):
    """P3: a straight cable from the topmost GT pixel to the top edge, selected, running to the far end."""
    h, w = gt.shape
    ys, xs = np.nonzero(gt > .5)
    if not len(ys):
        return None
    top = ys.min()
    x = int(np.median(xs[ys == top]))
    half = max(1, round(.002 * min(h, w)))
    p, d = prob.copy(), depth.copy()
    if top < 2:
        return None
    head = float(np.median(depth[gt > .98])) if (gt > .98).any() else float(depth[top, x])
    p[:top + 1, max(0, x - half):x + half + 1] = 1.
    d[:top + 1, max(0, x - half):x + half + 1] = np.linspace(float(depth.min()), head, top + 1)[:, None]
    return p, d


rows = []
for name in (planes_dir / listing).read_text().split():
    f = planes_dir / f'{name}.npz'
    if not f.is_file():
        continue
    z = np.load(f)
    depth = z['depth'].astype(np.float32)
    h, w = depth.shape
    rs = lambda a: cv2.resize(a.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)  # noqa: E731
    birefnet, u2, gt = rs(z['birefnet']), rs(z['u2']), rs(z['gt'])
    faces = [tuple(x) for x in z['faces']]
    with Image.open(p3m / 'image' / f'{name}.jpg') as im:
        gray = cv2.cvtColor(cv2.resize(np.asarray(im.convert('RGB')), (w, h), interpolation=cv2.INTER_AREA),
                            cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    r = max(1, round(SELECT_BODY * min(h, w)))
    gtm = (gt > .5).astype(np.uint8)
    gt_thin = (gtm > 0) & (cv2.morphologyEx(gtm, cv2.MORPH_OPEN, disk(r)) == 0)
    core = cv2.erode((gt > .98).astype(np.uint8), disk(r)) > 0
    band = (cv2.dilate(gtm, disk(max(1, round(.10 * min(h, w))))) > 0) & (gt < .02)
    fringe = (gtm > 0) & (cv2.erode(gtm, disk(max(1, round(.03 * min(h, w))))) == 0)
    row = dict(id=name, thin_px=int(gt_thin.sum()))
    for v in (2, 4):
        sel = selection(v, birefnet, u2, depth, faces)
        m = sel > .5
        interval, coc = effective_coc(v, sel, depth, faces, gray)
        item = dict(iou=float((m & (gtm > 0)).sum() / max(1, (m | (gtm > 0)).sum())),
                    recall_thin=float((m & gt_thin).sum() / gt_thin.sum()) if gt_thin.sum() >= 20 else None,
                    subject_sharp=float((np.abs(coc[core]) < SHARP).mean()) if core.any() else None,
                    background_sharp=float((np.abs(coc[band]) < SHARP).mean()) if band.any() else None,
                    fringe_sharp=float((np.abs(coc[fringe]) < SHARP).mean()) if fringe.any() else None,
                    interval=[round(float(interval[0]), 4), round(float(interval[1]), 4)])
        if v in (2, 4):
            cable = with_cable(birefnet, depth, gt)
            if cable is not None:
                cp, cd = cable
                csel = selection(v, cp, u2, cd, faces)
                civ = focus_range(cd, LensBlur(enabled=True, amount=.5, mode='subject', auto_focus=2,
                                              subject_select=v), csel, faces)
                item['cable_shift'] = round(float(interval[0] - civ[0]), 4)
        row[f'v{v}'] = item
    rows.append(row)
out_path.write_text(json.dumps(rows, indent=1))


def stat(v, key, fn):
    vals = [r[f'v{v}'][key] for r in rows if r[f'v{v}'].get(key) is not None]
    return round(float(fn(vals)), 4) if vals else None, len(vals)


print('n', len(rows))
for v in (2, 4):
    print(f'v{v}', {k: stat(v, k, np.median) for k in ('iou', 'recall_thin', 'subject_sharp', 'background_sharp', 'fringe_sharp')},
          'means', {k: stat(v, k, np.mean) for k in ('recall_thin', 'fringe_sharp')})
for v in (2, 4):
    shifts = [r[f'v{v}']['cable_shift'] for r in rows if 'cable_shift' in r[f'v{v}']]
    print(f'v{v} cable shift <= .03:', round(float(np.mean(np.array(shifts) <= .03)), 4), 'n', len(shifts),
          'median', round(float(np.median(shifts)), 4))
same = sum(r['v2']['iou'] == r['v4']['iou'] and r['v2']['recall_thin'] == r['v4']['recall_thin'] for r in rows)
print('Q0 mask identical', same, 'of', len(rows))
