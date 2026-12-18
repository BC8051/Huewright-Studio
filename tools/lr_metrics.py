"""Task B step 2: Lightroom vs ToneRelay metrics on the owner's 10 photos (private; outputs stay in WORK).

All images are compared at 2048 px on the long side, luminance after a gain/offset fit to the original
inside the subject core (removes develop differences between Lightroom and ToneRelay).
Regions come from ToneRelay's own analysis (U²-Net-P mask, YuNet faces, DA V2 depth); this is stated
in the report because it favours neither output's rendering but is ToneRelay's notion of "subject".

  detail retention R = Σ DoG(out)² / Σ DoG(original)² in a region (1 = untouched, 0 = flat)
  equivalent sigma   Gaussian σ (px at 2048) whose R on the background equals the output's
  leakage            per-pixel least-squares weight of the subject-only blur in the outer edge band
  transition         R per depth bin, relative to the subject's median depth
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms
import io

root, work = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lr_render import PHOTOS  # noqa: E402

SIDE = 2048
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))


def load(path):
    with Image.open(path) as im:
        icc = im.info.get('icc_profile')
        im = im.convert('RGB')
        if icc and b'sRGB' not in icc[:200]:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), SRGB)
        a = np.asarray(im, np.float32) / 255.
    h, w = a.shape[:2]
    f = SIDE / max(h, w)
    return cv2.resize(a, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)


def luma(rgb):
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def dog(y):
    return cv2.GaussianBlur(y, (0, 0), .8) - cv2.GaussianBlur(y, (0, 0), 2.4)


def retention(out, ref, region):
    a, b = dog(out)[region], dog(ref)[region]
    return float((a * a).sum() / max(1e-9, (b * b).sum()))


def fit_tone(out, ref, region):
    """Gain/offset that maps out's luminance onto ref's inside region."""
    x, y = out[region], ref[region]
    A = np.stack([x, np.ones_like(x)], 1)
    (g, o), *_ = np.linalg.lstsq(A, y, rcond=None)
    return np.clip(out * g + o, 0, 1).astype(np.float32)


def masked_blur(rgb, mask, sigma):
    m = mask.astype(np.float32)
    num = cv2.GaussianBlur(rgb * m[..., None], (0, 0), sigma)
    den = cv2.GaussianBlur(m, (0, 0), sigma)[..., None]
    return num / np.maximum(den, 1e-4), den[..., 0]


def analyse(pid, prefix='tr'):
    folder = work / pid
    orig = load(folder / ('original.jpg' if prefix == 'tr' else f'{prefix}-original.jpg'))
    h, w = orig.shape[:2]
    planes = np.load(folder / ('planes.npz' if prefix == 'tr' else f'{prefix}-planes.npz'))
    depth = cv2.resize(planes['depth'], (w, h), interpolation=cv2.INTER_LINEAR)
    sub = cv2.resize(planes['subject'], (w, h), interpolation=cv2.INTER_LINEAR)
    mask = (sub > .5).astype(np.uint8)
    k = lambda r: np.ones((2 * r + 1,) * 2, np.uint8)        # noqa: E731
    core = cv2.erode(mask, k(round(.02 * min(h, w)))) > 0
    inner = (mask > 0) & ~(cv2.erode(mask, k(10)) > 0)
    outer = (cv2.dilate(mask, k(12)) > 0) & ~(cv2.dilate(mask, k(2)) > 0)
    background = (sub < .1) & ~(cv2.dilate(mask, k(24)) > 0)
    face = np.zeros((h, w), bool)
    for x, y, bw, bh in planes['faces']:
        face[int((y + bh * .25) * h):int((y + bh * .75) * h) + 1, int((x + bw * .25) * w):int((x + bw * .75) * w) + 1] = True
    y0 = luma(orig)
    # Gaussian reference curve for the equivalent sigma on the background.
    sigmas = np.array([0, .5, 1, 1.5, 2, 3, 4, 6, 8, 11, 15, 20, 28, 40], np.float32)
    curve = np.array([retention(cv2.GaussianBlur(y0, (0, 0), s) if s else y0, y0, background) for s in sigmas])
    focus = float(np.median(depth[core])) if core.any() else .5
    bins = np.linspace(-.5, .2, 15)
    outputs = {'lightroom': root / 'Lightroom' / PHOTOS[pid][1]} if pid in PHOTOS else {}
    outputs.update({p.stem[len(prefix) + 1:]: p for p in sorted(folder.glob(f'{prefix}-*.jpg')) if p.stem != f'{prefix}-original'})
    rows = {}
    for name, path in outputs.items():
        rgb = load(path)
        if rgb.shape != orig.shape:
            rgb = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)
        y1 = fit_tone(luma(rgb), y0, core if core.any() else mask > 0)
        r_bg = retention(y1, y0, background) if background.any() else None
        sigma = float(np.interp(-r_bg, -curve, sigmas)) if r_bg is not None else None
        row = dict(subject=round(retention(y1, y0, core), 3) if core.any() else None,
                   face=round(retention(y1, y0, face), 3) if face.any() else None,
                   edge_inner=round(retention(y1, y0, inner), 3),
                   background=round(r_bg, 4) if r_bg is not None else None,
                   sigma=round(sigma, 2) if sigma is not None else None)
        # Leakage: how much of the subject-only blur explains the outer band.
        if sigma and sigma > .5 and outer.any():
            s_blur, s_den = masked_blur(orig, mask > 0, sigma)
            b_blur, b_den = masked_blur(orig, sub < .5, sigma)
            gain = np.mean(y1[core]) / max(1e-6, np.mean(luma(rgb)[core]))
            diff = s_blur - b_blur
            num = ((rgb * gain - b_blur) * diff).sum(2)
            den = (diff * diff).sum(2)
            ok = outer & (den > .01) & (s_den > .05) & (b_den > .05)
            row['leakage'] = round(float(np.clip(num[ok] / den[ok], 0, 1).mean()), 3) if ok.any() else None
        # Transition curve: detail retention per depth bin relative to the subject's depth.
        curve_r = []
        rel = depth - focus
        for a, b in zip(bins[:-1], bins[1:]):
            region = (rel >= a) & (rel < b) & (sub < .5)
            curve_r.append(round(retention(y1, y0, region), 3) if region.sum() > 2000 else None)
        row['transition'] = curve_r
        rows[name] = row
    return dict(id=pid, focus_depth=round(focus, 3), transition_bins=[round(float(x), 3) for x in bins], outputs=rows)


if __name__ == '__main__':
    only = sys.argv[3].split(',') if len(sys.argv) > 3 and sys.argv[3] else None
    prefix = sys.argv[4] if len(sys.argv) > 4 else 'tr'
    target = sys.argv[5] if len(sys.argv) > 5 else 'metrics.json'
    results = []
    ids = list(PHOTOS) + sorted(p.name for p in work.iterdir() if p.is_dir() and p.name not in PHOTOS)
    for pid in ids:
        if only and pid not in only:
            continue
        if not (work / pid / f'{prefix}-eq.jpg').is_file() and not (work / pid / 'tr-v1.jpg').is_file():
            continue
        if prefix != 'tr' and not (work / pid / f'{prefix}-original.jpg').is_file():
            continue
        r = analyse(pid, prefix)
        results.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    (work / target).write_text(json.dumps(results, indent=1, ensure_ascii=False))
