"""Shared, branch-independent parts of the colour-match benchmark (no product code is imported here)."""
import json
import os
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('MBMATCH_SET', HERE))       # the folder with set.json, photos/ and looks/
SET = json.loads((ROOT / 'set.json').read_text()) if (ROOT / 'set.json').exists() else None

# ---------------------------------------------------------------- colour science (independent of the product)
_M = np.array([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750], [.0193339, .1191920, .9503041]])
_WHITE = np.array([.95047, 1., 1.08883])


def srgb_to_linear(v):
    v = np.asarray(v, np.float64)
    return np.where(v <= .04045, v / 12.92, ((np.maximum(v, 0) + .055) / 1.055) ** 2.4)


def linear_to_srgb(v):
    v = np.asarray(v, np.float64)
    return np.where(v <= .0031308, 12.92 * v, 1.055 * np.maximum(v, 0) ** (1 / 2.4) - .055)


def lab(rgb):
    """sRGB (0..1, any shape (...,3)) -> CIELAB D65, float64."""
    xyz = srgb_to_linear(np.clip(rgb, 0, 1)) @ _M.T / _WHITE
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack((116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])), -1).astype(np.float32)


def de00(a, b):
    """CIEDE2000 between two (...,3) CIELAB arrays."""
    L1, a1, b1 = np.moveaxis(a, -1, 0)
    L2, a2, b2 = np.moveaxis(b, -1, 0)
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cm7 = ((C1 + C2) / 2) ** 7
    G = .5 * (1 - np.sqrt(Cm7 / (Cm7 + 25. ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1 = np.degrees(np.arctan2(b1, a1p)) % 360
    h2 = np.degrees(np.arctan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p
    dh = h2 - h1
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(C1p * C2p == 0, 0, dh)
    dH = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh) / 2)
    Lm, Cm = (L1 + L2) / 2, (C1p + C2p) / 2
    hs = h1 + h2
    hm = np.where(np.abs(h1 - h2) > 180, np.where(hs < 360, hs + 360, hs - 360), hs) / 2
    hm = np.where(C1p * C2p == 0, hs, hm)
    T = (1 - .17 * np.cos(np.radians(hm - 30)) + .24 * np.cos(np.radians(2 * hm))
         + .32 * np.cos(np.radians(3 * hm + 6)) - .20 * np.cos(np.radians(4 * hm - 63)))
    SL = 1 + .015 * (Lm - 50) ** 2 / np.sqrt(20 + (Lm - 50) ** 2)
    SC, SH = 1 + .045 * Cm, 1 + .015 * Cm * T
    RT = (-2 * np.sqrt(Cm ** 7 / (Cm ** 7 + 25. ** 7))
          * np.sin(np.radians(60 * np.exp(-((hm - 275) / 25) ** 2))))
    return np.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH))


def apply_lut(rgb, cube):
    """Trilinear lookup of an (N,N,N,3) cube indexed [r,g,b]; rgb float (...,3) in 0..1. Own code, not the product's."""
    n = cube.shape[0]
    shape = rgb.shape
    p = np.clip(np.asarray(rgb, np.float32).reshape(-1, 3), 0, 1) * (n - 1)
    i = np.minimum(p.astype(np.int32), n - 2)
    f = p - i
    out = np.zeros((len(p), 3), np.float32)
    for dr in (0, 1):
        wr = f[:, 0] if dr else 1 - f[:, 0]
        for dg in (0, 1):
            wg = f[:, 1] if dg else 1 - f[:, 1]
            for db in (0, 1):
                wb = f[:, 2] if db else 1 - f[:, 2]
                out += cube[i[:, 0] + dr, i[:, 1] + dg, i[:, 2] + db] * (wr * wg * wb)[:, None]
    return out.reshape(shape)


def to_u16(v):
    return np.rint(np.clip(v, 0, 1) * 65535).astype(np.uint16)


def read16(path):
    import cv2
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    return np.ascontiguousarray(image[..., ::-1])


def look_cube(name):
    return np.load(ROOT / 'looks' / f'{name}.npy')


def crop_of(image):
    """Case (b): another crop of the same photo (42 % of the area, off centre, enlarged 1.25x, same aspect)."""
    import cv2
    h, w = image.shape[:2]
    y0, x0 = int(h * .15), int(w * .20)
    part = image[y0:y0 + int(h * .65), x0:x0 + int(w * .65)]
    return cv2.resize(part, (int(part.shape[1] * 1.25), int(part.shape[0] * 1.25)), interpolation=cv2.INTER_CUBIC)


# ---------------------------------------------------------------- regions and scores
HUES = (('red', 345, 45), ('yellow', 45, 105), ('green', 105, 195), ('cyan', 195, 255), ('blue', 255, 300),
        ('magenta', 300, 345))


def regions(source_lab, skin=None):
    """Boolean masks over the SOURCE pixels (CIELAB)."""
    L = source_lab[..., 0]
    C = np.hypot(source_lab[..., 1], source_lab[..., 2])
    H = np.degrees(np.arctan2(source_lab[..., 2], source_lab[..., 1])) % 360
    out = {'all': np.ones(L.shape, bool), 'shadows': L < 33, 'midtones': (L >= 33) & (L < 66), 'highlights': L >= 66,
           'neutrals': C < 8, 'saturated': C > 30}
    for name, lo, hi in HUES:
        out['sat_' + name] = (C > 30) & (((H >= lo) & (H < hi)) if lo < hi else ((H >= lo) | (H < hi)))
    if skin is not None:
        out['skin'] = skin
    return out


def scores(s, t, o, masks):
    """s = source, t = ideal, o = program output, all CIELAB (N,3).

    share  : 100 * <o-s, t-s> / <t-s, t-s>  – how much of the known move arrived (0 = nothing, 100 = all,
             above 100 = overshoot, below 0 = moved the wrong way); None where the look hardly moves that region.
    closed : 100 * (1 - mean dE00(o,t) / mean dE00(s,t)) – how much of the visible distance was removed.
    de     : mean dE00(o,t) (to the ideal), need = mean dE00(s,t), moved = mean dE00(o,s)."""
    d_ideal, d_out = t - s, o - s
    e_need, e_left, e_moved = de00(s, t), de00(o, t), de00(o, s)
    result = {}
    for name, m in masks.items():
        if m.sum() < max(50, .005 * m.size):
            continue
        need = float(e_need[m].mean())
        entry = dict(n=int(m.sum()), need=need, de=float(e_left[m].mean()), moved=float(e_moved[m].mean()),
                     de_p95=float(np.percentile(e_left[m], 95)))
        if need >= 1.5:
            entry['share'] = float(100 * (d_out[m] * d_ideal[m]).sum() / (d_ideal[m] ** 2).sum())
            entry['closed'] = float(100 * (1 - entry['de'] / need))
        result[name] = entry
    return result


def skin_mask(rgb, alpha):
    """Skin-coloured pixels inside the person matte (CIELAB hue 20..80 deg, chroma 10..50, L 25..92)."""
    v = lab(rgb)
    C = np.hypot(v[..., 1], v[..., 2])
    H = np.degrees(np.arctan2(v[..., 2], v[..., 1])) % 360
    return (alpha > .9) & (H > 20) & (H < 80) & (C > 10) & (C < 50) & (v[..., 0] > 25) & (v[..., 0] < 92)
