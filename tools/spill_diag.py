"""Round 2 spill diagnosis (no gate): bright subject over a dark plate with an exact reference.
Composite = alpha * min(1, 1.6 * P3M image) + (1 - alpha) * 0.35 * other P3M image, at 1024 px long side.
Depth = .8 subject / .2 plate, softened at the edge (σ .6 % of the size) like a monocular map.
Reference = the plate alone rendered with the same interval. Spill = mean |out - ref| in the band 2-8 % outside the
subject, divided by mean |foreground - plate| inside the subject. Uses the GT alpha as the subject mask for every
variant, so only the renderer's handling differs (1 = current default, 2/3 = guided-matte protection).
usage: spill_diag.py REPO P3M_DIR PLANES_DIR N
"""
import sys
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

repo, p3m, planes_dir = (Path(p) for p in sys.argv[1:4])
n = int(sys.argv[4])
sys.path.insert(0, str(repo))
from tone_relay.lens_blur import LensBlur, focus_range, render_lens  # noqa: E402

names = (planes_dir / 'subset.txt').read_text().split()[:n + 1]


def load(name, size=None):
    with Image.open(p3m / 'image' / f'{name}.jpg') as im:
        a = np.asarray(im.convert('RGB'), np.float32) / 255
    if size is None:
        s = 1024 / max(a.shape[:2])
        size = (round(a.shape[1] * s), round(a.shape[0] * s))
    return cv2.resize(a, size, interpolation=cv2.INTER_AREA), size


def disk(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2)


res = {1: [], 2: []}
for i in range(n):
    fg, size = load(names[i])
    plate, _ = load(names[i + 1], size)
    with Image.open(p3m / 'mask' / f'{names[i]}.png') as im:
        alpha = cv2.resize(np.asarray(im.convert('L'), np.float32) / 255, size, interpolation=cv2.INTER_AREA)
    h, w = alpha.shape
    fg, plate = np.minimum(1., fg * 1.6), plate * .35
    comp = alpha[..., None] * fg + (1 - alpha[..., None]) * plate
    depth = cv2.GaussianBlur(.2 + .6 * alpha, (0, 0), .006 * max(h, w)).astype(np.float32)
    m = (alpha > .5).astype(np.uint8)
    ring = (cv2.dilate(m, disk(round(.08 * min(h, w)))) > 0) & (cv2.dilate(m, disk(round(.02 * min(h, w)))) == 0)
    contrast = float(np.abs(fg - plate)[m > 0].mean())
    to16 = lambda a: np.clip(np.rint(a * 65535), 0, 65535).astype(np.uint16)  # noqa: E731
    for v in (1, 2):
        s = LensBlur(enabled=True, amount=.5, mode='subject', auto_focus=2, subject_select=v)
        interval = focus_range(depth, s, alpha)
        out = render_lens(to16(comp), depth, s, subject=alpha).astype(np.float32) / 65535
        ref_settings = replace(s, mode='manual', low=float(interval[0]), high=float(interval[1]))
        ref = render_lens(to16(plate), np.full_like(depth, .2), ref_settings).astype(np.float32) / 65535
        res[v].append(float(np.abs(out - ref)[ring].mean()) / contrast)
    print(names[i], {v: round(res[v][-1], 4) for v in res}, flush=True)
for v in res:
    print(f'v{v} spill median {np.median(res[v]):.4f} mean {np.mean(res[v]):.4f}')
