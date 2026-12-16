"""P2 cross-scene candidates, implemented from the published methods (no third-party code).

Layer separation (what each step claims to estimate; all are ESTIMATES from one RGB image):
  camera response  - not inverted here: input is the editor's rendered sRGB16; we only undo the
                     sRGB transfer to get display-linear RGB. Real camera curves are unknown.
  illuminant / WB  - colour-constancy estimate of the scene illuminant in display-linear RGB
                     (gray-world, shades-of-gray, gray-edge, white-patch; median ensemble).
  intrinsic colour - NOT recovered. Region classes (skin, sky, vegetation, neutral, dark,
                     saturated) are protected by masks/guards, not by reflectance estimation.
  creative grade   - what the transfer methods estimate between the two images.
  tone distribution- part of the transfer (L statistics) or of Scene 2.2's bounded tone.

References: Reinhard et al. 2001 (Color Transfer between Images); Pitie & Kokaram 2007
(The linear Monge-Kantorovitch linear colour mapping); Finlayson & Trezzi 2004
(Shades of Gray); van de Weijer, Gevers & Gijsenij 2007 (Edge-based colour constancy);
Luan et al. 2017 (Deep Photo Style Transfer) for semantic correspondence (idea only).
"""
from __future__ import annotations

import cv2
import numpy as np

from tone_relay.color import as_float, lab_to_rgb, linear_to_srgb, rgb_to_lab, srgb_to_linear

LUMA = np.array([.2126, .7152, .0722], np.float32)


# ------------------------------------------------------------------ colour constancy
def _analysis(image, side=400):
    x = as_float(image)
    h, w = x.shape[:2]
    s = side / max(h, w)
    if s < 1:
        x = cv2.resize(x, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    return srgb_to_linear(np.clip(x, 0, 1)).astype(np.float32)


def _usable(lin):
    m = lin.max(-1)
    return (m < .98) & (m > .01)          # drop clipped and near-black pixels


def illuminant(image, method='ensemble'):
    """Estimated illuminant colour (display-linear RGB, unit luminance). An estimate, not a
    measurement: a scene dominated by one colour (sunset, red wall) biases every method."""
    lin = _analysis(image)
    ok = _usable(lin)
    px = lin[ok] if ok.sum() > 100 else lin.reshape(-1, 3)

    def norm(e):
        e = np.maximum(np.asarray(e, np.float64), 1e-6)
        return e / float(e @ LUMA)
    est = {}
    est['gray_world'] = norm(px.mean(0))
    est['shades_of_gray'] = norm(np.power(np.power(px, 6).mean(0), 1 / 6))
    est['white_patch'] = norm(np.percentile(px, 99.5, axis=0))
    blur = cv2.GaussianBlur(lin, (0, 0), 2.)
    gx = cv2.Sobel(blur, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(blur, cv2.CV_32F, 0, 1)
    g = np.sqrt(gx * gx + gy * gy)[ok] if ok.sum() > 100 else np.sqrt(gx * gx + gy * gy).reshape(-1, 3)
    est['gray_edge'] = norm(np.power(np.power(g, 6).mean(0), 1 / 6))
    est['ensemble'] = norm(np.median(np.stack([est[k] for k in ('gray_world', 'shades_of_gray', 'gray_edge', 'white_patch')]), 0))
    return est[method] if method != 'all' else est


def angular_error(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    c = a @ b / (np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.degrees(np.arccos(np.clip(c, -1, 1))))


def von_kries(x_display, gains):
    """Apply linear gains in display-linear RGB; returns display sRGB float."""
    lin = srgb_to_linear(np.clip(x_display, 0, 1)) * np.asarray(gains, np.float32)
    return np.clip(linear_to_srgb(lin), 0, 1)


# ------------------------------------------------------------------ statistics transfer (OKLab)
def _lab_pixels(image, mask=None, side=400):
    x = as_float(image)
    h, w = x.shape[:2]
    s = min(1., side / max(h, w))
    xs = cv2.resize(x, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else x
    lab = rgb_to_lab(np.clip(xs, 0, 1)).reshape(-1, 3).astype(np.float64)
    if mask is not None:
        m = cv2.resize(np.asarray(mask, np.float32), xs.shape[1::-1], interpolation=cv2.INTER_AREA).reshape(-1) > .7
        lab = lab[m]
    return lab


def _sqrtm(c):
    w, v = np.linalg.eigh((c + c.T) / 2)
    return (v * np.sqrt(np.maximum(w, 1e-12))) @ v.T


def fit_linear(src_lab, ref_lab, method='mkl'):
    """Affine map x -> A(x - mu_s) + mu_r in OKLab (Reinhard: diagonal; MKL: Pitie 2007)."""
    mu_s, mu_r = src_lab.mean(0), ref_lab.mean(0)
    cs = np.cov(src_lab.T) + np.eye(3) * 1e-6
    cr = np.cov(ref_lab.T) + np.eye(3) * 1e-6
    if method == 'reinhard':
        a = np.diag(np.sqrt(np.diag(cr) / np.diag(cs)))
    else:
        rs = _sqrtm(cs)
        irs = np.linalg.inv(rs)
        a = irs @ _sqrtm(rs @ cr @ rs) @ irs
    return a, mu_s, mu_r


def bounded(a, mu_s, mu_r, strength=1., max_gain=1.6, max_shift=.06):
    """Shrink a fitted map toward identity and bound it (a statistics match of unrelated content
    can demand large gains: that is content, not style)."""
    a = np.eye(3) + strength * (a - np.eye(3))
    w, v = np.linalg.eig(a)
    if np.abs(w).max() > max_gain:
        a = np.eye(3) + (a - np.eye(3)) * (max_gain - 1) / (np.abs(w).max() - 1)
    shift = np.clip(strength * (mu_r - mu_s), -max_shift, max_shift)
    shift[0] = np.clip(shift[0], -max_shift / 2, max_shift / 2)
    return a, mu_s, mu_s + shift


def apply_affine_lab(x_display, a, mu_s, mu_t):
    lab = rgb_to_lab(np.clip(x_display, 0, 1))
    out = (lab - mu_s) @ a.T + mu_t
    out[..., 0] = np.clip(out[..., 0], 0, 1)
    return lab_to_rgb(out)


def affine_cube(a, mu_s, mu_t, n=33):
    axis = np.linspace(0, 1, n, dtype=np.float32)
    g = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
    return apply_affine_lab(g.reshape(-1, 3), a, mu_s, mu_t).reshape(g.shape).astype(np.float32)


# ------------------------------------------------------------------ candidates
CLASSES = ('sky', 'skin', 'vegetation', 'other')


def class_masks(masks, image=None):
    """Semantic classes used for correspondence. Vegetation has no pinned model: an explicit
    hue/chroma heuristic on the source is used and labelled as such."""
    skin = np.clip(masks.get('face', 0) + masks.get('skin', 0), 0, 1)
    sky = np.clip(masks.get('sky', 0), 0, 1)
    if 'vegetation' in masks:
        veg = masks['vegetation']
    elif image is not None:
        lab = rgb_to_lab(as_float(image))
        hue = np.degrees(np.arctan2(lab[..., 2], lab[..., 1]))
        c = np.hypot(lab[..., 1], lab[..., 2])
        veg = ((hue > 95) & (hue < 175) & (c > .03)).astype(np.float32) * np.clip(masks.get('background', 1), 0, 1)
        veg = cv2.GaussianBlur(veg, (0, 0), 2.)
    else:
        veg = np.zeros_like(sky)
    other = np.clip(1 - skin - sky - veg, 0, 1)
    return dict(sky=sky.astype(np.float32), skin=skin.astype(np.float32), vegetation=np.asarray(veg, np.float32),
                other=other.astype(np.float32))


def semantic_transfer(src, ref, masks_s, masks_r, *, strength=1., protect=None, min_px=400):
    """Per-class MKL where the class exists in both images, otherwise the global map.
    Spatial (not representable by a cube). `protect` maps class -> 0..1 extra shrinkage."""
    protect = protect or {}
    x = as_float(src)
    glob = bounded(*fit_linear(_lab_pixels(src), _lab_pixels(ref)), strength=strength)
    cs, cr = class_masks(masks_s, src), class_masks(masks_r, ref)
    out = np.zeros_like(x)
    total = np.zeros(x.shape[:2], np.float32)
    used = {}
    for k in CLASSES:
        ws = cs[k]
        if ws.max() <= 0:
            continue
        ps, pr = _lab_pixels(src, ws), _lab_pixels(ref, cr[k])
        if len(ps) >= min_px and len(pr) >= min_px:
            fit = bounded(*fit_linear(ps, pr), strength=strength * (1 - protect.get(k, 0.)))
            used[k] = 'class'
        else:
            a, ms, mt = glob
            s = 1 - protect.get(k, 0.)
            fit = (np.eye(3) + s * (a - np.eye(3)), ms, ms + s * (mt - ms))
            used[k] = 'global'
        out += apply_affine_lab(x, *fit) * ws[..., None]
        total += ws
    out = out / np.maximum(total, 1e-6)[..., None]
    return np.clip(out, 0, 1), used


def constancy_transfer(src, ref, *, method='mkl', keep_source_wb=True, strength=1.):
    """Normalise both images by their estimated illuminants, transfer in the canonical space,
    then restore the source illuminant (keep WB) or adopt the reference's (match WB)."""
    es, er = illuminant(src), illuminant(ref)
    xs = von_kries(as_float(src), 1 / es)
    xr = von_kries(as_float(ref), 1 / er)
    fit = bounded(*fit_linear(_lab_pixels(to16(xs)), _lab_pixels(to16(xr)), method), strength=strength)
    y = apply_affine_lab(xs, *fit)
    return von_kries(y, es if keep_source_wb else er), dict(source_illuminant=es.tolist(), reference_illuminant=er.tolist())


def to16(x):
    return np.rint(np.clip(x, 0, 1) * 65535).astype(np.uint16)
