"""Subject-selection round metric (private; outputs stay in WORK).

Selection agreement with Lightroom on the 10 tuning photos, at 2048 px:
  local detail retention r(x) = blur(DoG(out)^2) / blur(DoG(original)^2), luminance after a gain/offset fit
  sharp(x) = r(x) > .5, only where the original has texture (E0 above the 40th percentile inside the ROI)
  ROI = boundary band: union of the U2Net-P and BiRefNet masks (> .5) dilated by 6 % of the short side,
        minus their intersection eroded by 3 % (the deep subject interior is sharp in every output)
  IoU = |sharp_TR & sharp_LR| / |sharp_TR | sharp_LR| inside ROI & textured
  missed = LR sharp but TR blurred, extra = TR sharp but LR blurred (fractions of the ROI)
Lightroom is a proxy for "what a good selection keeps sharp", not ground truth; the owner noted some
Lightroom selection errors too, so the owner blind test stays the final check.

usage: select_metrics.py WORK variants(comma) out.json [ids]
"""
import os
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

work = Path(sys.argv[1])
variants = sys.argv[2].split(',')
out_path = work / sys.argv[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lr_render import PHOTOS  # noqa: E402

ids = sys.argv[4].split(',') if len(sys.argv) > 4 else list(PHOTOS)
# Owner comparison data of the machine that runs this tool (scripts/audit_sources.py rejects a home path here).
LR_ROOT = Path(os.environ.get('TONERELAY_LR_DATA', 'lrdata'))


def load(path, size=None):
    with Image.open(path) as im:
        a = np.asarray(im.convert('RGB'), np.float32) / 255
    if size is not None and a.shape[:2] != size:
        a = cv2.resize(a, (size[1], size[0]), interpolation=cv2.INTER_AREA)
    return a


def luma(rgb):
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def energy(y, s):
    d = cv2.GaussianBlur(y, (0, 0), .8) - cv2.GaussianBlur(y, (0, 0), 2.4)
    return cv2.GaussianBlur(d * d, (0, 0), s)


def fit(y1, y0, region):
    A = np.stack([y1[region], np.ones(region.sum(), np.float32)], 1)
    (g, o), *_ = np.linalg.lstsq(A, y0[region], rcond=None)
    return np.clip(y1 * g + o, 0, 1).astype(np.float32)


results = []
for pid in ids:
    f = work / pid
    orig = load(f / 's2k-original.jpg')
    h, w = orig.shape[:2]
    planes = np.load(f / 's2k-planes.npz')
    u2 = cv2.resize(planes['subject'].astype(np.float32), (w, h))
    br = cv2.resize(np.load(f / 's2k-birefnet.npy').astype(np.float32), (w, h))
    r = max(3, round(.06 * min(h, w)))
    roi = cv2.dilate(((u2 > .5) | (br > .5)).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2)) > 0
    r2 = max(2, round(.03 * min(h, w)))
    deep = cv2.erode(((u2 > .5) & (br > .5)).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r2 + 1,) * 2)) > 0
    roi &= ~deep
    core = cv2.erode(((u2 > .5) & (br > .5)).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    y0 = luma(orig)
    s = max(2., .006 * min(h, w))
    e0 = energy(y0, s)
    valid = roi & (e0 > np.percentile(e0[roi], 40))
    maps = {}
    sources = {'lightroom': LR_ROOT / 'Lightroom' / PHOTOS[pid][1]} if pid in PHOTOS else {}
    sources.update({v: f / f's2k-{v}.jpg' for v in variants})
    for name, path in sources.items():
        if not path.is_file():
            continue
        y1 = fit(luma(load(path, (h, w))), y0, core if core.any() else roi)
        maps[name] = (energy(y1, s) / np.maximum(e0, 1e-7)) > .5
    row = dict(id=pid, roi=round(float(valid.mean()), 4), outputs={})
    lr = maps.get('lightroom')
    for name, m in maps.items():
        item = dict(sharp=round(float(m[valid].mean()), 3))
        if lr is not None:
            inter = (m & lr & valid).sum()
            union = ((m | lr) & valid).sum()
            item.update(iou=round(float(inter / max(1, union)), 3),
                        missed=round(float((lr & ~m & valid).sum() / valid.sum()), 3),
                        extra=round(float((m & ~lr & valid).sum() / valid.sum()), 3))
        row['outputs'][name] = item
    results.append(row)
    print(pid, {k: v.get('iou', v['sharp']) for k, v in row['outputs'].items()}, flush=True)
out_path.write_text(json.dumps(results, indent=1))
for name in variants:
    v = [r['outputs'][name]['iou'] for r in results if name in r['outputs'] and 'iou' in r['outputs'][name]]
    if v:
        print(f'{name:12} IoU median {np.median(v):.3f} min {min(v):.3f}')
