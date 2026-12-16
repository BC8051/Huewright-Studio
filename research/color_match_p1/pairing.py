"""Same-scene detection, identity detection and paired (correspondence) look fitting.

Cross-scene references only offer distribution statistics, which cannot separate
grade from content. When the reference shows the same scene (the same photo, an
earlier edit of it, a re-crop or a re-size), pixels can be registered and the look
is fitted from real correspondences, and a reference identical to the source is
detected exactly. ECC (enhanced correlation coefficient) is invariant to affine
photometric change, which makes registration tolerant to the grade itself.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from tone_relay.color import as_float, lab_to_rgb, rgb_to_lab

SIDE = 256


@dataclass(frozen=True)
class Pairing:
    same_scene: bool
    score: float               # ECC correlation on gradient images, 0..1
    texture: float = 0.        # correlation of fine (band-pass) lightness texture after registration
    identity: bool = False     # registered pixels agree (no grade)
    median_delta: float = np.inf  # median OKLab distance after registration (x100 ~ dE)
    coverage: float = 0.       # fraction of source covered by the registered reference
    warp: np.ndarray | None = None
    residual: float | None = None  # median OKLab error of the paired global fit (same scene only)
    reason: str = ''
    tiles_ok: float | None = None   # fraction of informative tiles whose texture agrees (v2)
    tile_median: float | None = None
    tiles_n: int = 0
    noise: float | None = None     # v3 sensor-noise fingerprint correlation


def _grey(image, side=SIDE):
    x = as_float(image)
    h, w = x.shape[:2]
    s = side / max(h, w)
    x = cv2.resize(x, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    g = rgb_to_lab(np.clip(x, 0, 1))[..., 0].astype(np.float32)
    return g, s


def _edges(g):
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.GaussianBlur(np.hypot(gx, gy), (0, 0), 1.)


def _ecc(es, er, inits, iterations):
    best = None
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iterations, 1e-5)
    for init in inits:
        try:
            score, warp = cv2.findTransformECC(es, er, init.copy(), cv2.MOTION_AFFINE, crit, None, 5)
        except cv2.error:
            continue
        if best is None or score > best[0]:
            best = (float(score), warp)
    return best


def _inits(shape_s, shape_r):
    hs, ws = shape_s
    hr, wr = shape_r
    out = [np.array([[ws / wr, 0, 0], [0, hs / hr, 0]], np.float32)]
    for scale in (1., .85, 1.2):
        k = scale * min(ws / wr, hs / hr)
        out.append(np.array([[k, 0, (ws - wr * k) / 2], [0, k, (hs - hr * k) / 2]], np.float32))
    # ECC warps map template (source) coordinates into the input (reference)
    return [cv2.invertAffineTransform(m) for m in out]


RULE = 'v3'          # 'v1' = P1 M3 rule (global texture only); 'v2' adds tile-wise texture agreement;
                     # 'v3' (round 2 default) requires the same sensor-noise fingerprint (same photograph)
TILE_GRID = 4
TILE_CORR = .3       # a tile 'agrees' above this band-pass correlation
TILES_MIN = .70      # v2: fraction of informative tiles that must agree
TEXTURE_MIN_V2 = .40 # v2/v3: global texture floor (loose screen)
NOISE_MIN = .15      # v3: flat-area pixel-noise correlation. pairdev: negatives <= .008, positives >= .359
NOISE_FLAT_PCT = 40  # flat = lowest 40 % gradient after a 2 px blur
NOISE_MAX_PX = 1_200_000


def noise_fingerprint(source, reference, warp, refine=True):
    """Correlation of pixel-level noise in flat areas after registration.

    A re-crop, re-size or re-grade of the same photograph keeps its sensor/compression noise;
    a different exposure (burst shot, other camera, same costume elsewhere) has independent
    noise. Compared at the coarser of the two samplings so resized references stay comparable.
    p1-route-3: the warp from the 256 px registration is first refined by ECC at the comparison
    resolution (sub-pixel error at 1600 px decorrelated noise of true same-photo pairs).
    Returns (correlation or None, refined full-resolution warp). None = too little flat area
    (callers fail closed)."""
    s = float(np.sqrt(abs(np.linalg.det(warp[:, :2]))))
    h, w = source.shape[:2]
    k = min(1., s, float(np.sqrt(NOISE_MAX_PX / (h * w))))
    hs, ws = max(8, round(h * k)), max(8, round(w * k))
    g_s = rgb_to_lab(as_float(cv2.resize(source, (ws, hs), interpolation=cv2.INTER_AREA)))[..., 0].astype(np.float32)
    W = warp.copy()
    W[:, :2] = warp[:, :2] / k
    ref_l = rgb_to_lab(as_float(reference))[..., 0].astype(np.float32)
    if refine and REFINE_WARP:
        try:
            crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-6)
            # band-pass images: invariant to the grade's tone curve, sharp enough for sub-pixel fit
            bs = cv2.GaussianBlur(g_s, (0, 0), .7) - cv2.GaussianBlur(g_s, (0, 0), 2.5)
            br = cv2.GaussianBlur(ref_l, (0, 0), .7 * s / k if s / k > 0 else .7) - cv2.GaussianBlur(ref_l, (0, 0), 2.5 * s / k)
            _, W2 = cv2.findTransformECC(bs, br, W.astype(np.float32), cv2.MOTION_AFFINE, crit, None, 1)
            if np.abs(W2 - W).max() < 6:           # accept only a small correction
                W = W2
        except cv2.error:
            pass
    g_r = cv2.warpAffine(ref_l, W, (ws, hs), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    valid = cv2.warpAffine(np.ones_like(ref_l), W, (ws, hs), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
    valid = cv2.erode(valid.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    full = W.copy()
    full[:, :2] = W[:, :2] * k
    if valid.sum() < 2000:
        return None, full
    sm = cv2.GaussianBlur(g_s, (0, 0), 2.)
    grad = np.hypot(cv2.Sobel(sm, cv2.CV_32F, 1, 0), cv2.Sobel(sm, cv2.CV_32F, 0, 1))
    flat = valid & (grad < np.percentile(grad[valid], NOISE_FLAT_PCT))
    if flat.sum() < 2000:
        return None, full
    hp = lambda g: g - cv2.GaussianBlur(g, (0, 0), 1.)
    return _corr(hp(g_s)[flat], hp(g_r)[flat]), full


REFINE_WARP = True   # p1-route-3


def tile_stats(gs, gw, valid, grid=TILE_GRID):
    """Band-pass correlation per tile over the registered overlap. Tiles without texture are
    ignored (a flat wall or sky carries no evidence either way)."""
    bs, bw = _band(gs), _band(gw)
    h, w = gs.shape
    energy = np.abs(bs)[valid]
    floor = max(float(np.percentile(energy, 50)) * .5, 1e-4) if energy.size else 1e-4
    corrs = []
    for i in range(grid):
        for j in range(grid):
            sl = (slice(i * h // grid, (i + 1) * h // grid), slice(j * w // grid, (j + 1) * w // grid))
            v = valid[sl]
            if v.sum() < 150:
                continue
            a, b = bs[sl][v], bw[sl][v]
            if np.mean(np.abs(a)) < floor:
                continue
            corrs.append(_corr(a, b))
    corrs = np.array(corrs)
    if not corrs.size:
        return 0., 0., 0
    return float((corrs >= TILE_CORR).mean()), float(np.median(corrs)), int(corrs.size)


def register(source, reference, *, threshold=.80, rule=None):
    rule = rule or RULE
    gs, ss = _grey(source)
    gr, sr = _grey(reference)
    # coarse screen at 96 px: unrelated scenes stop here
    cs, cr = _grey(source, 96)[0], _grey(reference, 96)[0]
    coarse = _ecc(_edges(cs), _edges(cr), _inits(cs.shape, cr.shape), 25)
    if coarse is None or coarse[0] < .45:
        return Pairing(False, 0. if coarse is None else coarse[0], reason='coarse ECC below .45')
    # rescale the coarse warp (96 px grids) to the 256 px grids
    init = coarse[1].copy()
    init[:, :2] = coarse[1][:, :2] * (gr.shape[1] / cr.shape[1]) / (gs.shape[1] / cs.shape[1])
    init[:, 2] = coarse[1][:, 2] * (gr.shape[1] / cr.shape[1])
    es, er = _edges(gs), _edges(gr)
    hs, ws = gs.shape
    best = _ecc(es, er, [init] + _inits(gs.shape, gr.shape)[:1], 80)
    if best is None:
        return Pairing(False, coarse[0], reason='ECC failed')
    score, warp = best
    valid = cv2.warpAffine(np.ones_like(gr), warp, (ws, hs), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
    coverage = float(valid.mean())
    if score < threshold or coverage < .35:
        return Pairing(False, score, coverage=coverage, reason='ECC or overlap below threshold')
    # fine texture must agree too: similar layouts (two centred portraits) share coarse edges,
    # not pixel-level texture. A monotone grade preserves band-pass lightness correlation.
    warped_g = cv2.warpAffine(gr, warp, (ws, hs), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    vg = cv2.erode(valid.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    texture = _corr(_band(gs)[vg], _band(warped_g)[vg])
    ok, tmed, tn = tile_stats(gs, warped_g, vg)
    stats = dict(texture=texture, coverage=coverage, tiles_ok=ok, tile_median=tmed, tiles_n=tn)
    # full-resolution warp: rescale the low-res affine
    full = warp.copy()
    # low-res: x_r*sr = A (x_s*ss) + t  =>  x_r = (A ss/sr) x_s + t/sr
    full[:, :2] = warp[:, :2] * ss / sr
    full[:, 2] = warp[:, 2] / sr
    if rule == 'v1':
        if texture < TEXTURE_MIN:
            return Pairing(False, score, reason=f'fine texture correlation {texture:.2f}', **stats)
    elif rule == 'v2':
        if texture < TEXTURE_MIN_V2:
            return Pairing(False, score, reason=f'fine texture correlation {texture:.2f}', **stats)
        if ok < TILES_MIN:
            # e.g. same costume in a different place: only the person's tiles agree
            return Pairing(False, score, reason=f'texture agrees in {ok:.0%} of tiles (< {TILES_MIN:.0%})', **stats)
    else:
        if texture < TEXTURE_MIN_V2:
            return Pairing(False, score, reason=f'fine texture correlation {texture:.2f}', **stats)
        nz, refined = noise_fingerprint(source, reference, full)
        stats['noise'] = nz
        full = refined
        if nz is None:
            return Pairing(False, score, reason='too little flat area for a noise fingerprint: not treated as the same photo', **stats)
        if nz < NOISE_MIN:
            return Pairing(False, score, reason=f'noise fingerprint {nz:.3f} < {NOISE_MIN}: a different exposure, not the same photo', **stats)
    lab_s = rgb_to_lab(as_float(source)[::2, ::2])
    warped = _warp(reference, full, source.shape)
    lab_r = rgb_to_lab(as_float(warped)[::2, ::2])
    vmask = _warp_valid(reference, full, source.shape)[::2, ::2]
    d = np.linalg.norm(lab_s - lab_r, axis=-1)[vmask]
    med = float(np.median(d)) if d.size else np.inf
    return Pairing(True, score, identity=med < .006, median_delta=med, warp=full, **stats)


TEXTURE_MIN = .5
RESIDUAL_MAX = .035


def _band(g):
    return cv2.GaussianBlur(g, (0, 0), .8) - cv2.GaussianBlur(g, (0, 0), 3.)


def _corr(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / max(np.sqrt((a * a).sum() * (b * b).sum()), 1e-12))


def verify_fit(source, reference, pairing, cube):
    """Residual of the paired global fit; a same-scene pair must be explained by one global map."""
    from tone_relay.color import apply_cube
    warped = _warp(reference, pairing.warp, source.shape)[::2, ::2]
    valid = _warp_valid(reference, pairing.warp, source.shape)[::2, ::2]
    pred = apply_cube(as_float(source)[::2, ::2], cube)
    d = np.linalg.norm(rgb_to_lab(np.clip(pred, 0, 1)) - rgb_to_lab(np.clip(warped, 0, 1)), axis=-1)[valid]
    return float(np.median(d)) if d.size else np.inf


def _warp(image, warp, shape):
    return cv2.warpAffine(as_float(image), warp, (shape[1], shape[0]), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_CONSTANT)


def _warp_valid(image, warp, shape):
    one = np.ones(image.shape[:2], np.float32)
    v = cv2.warpAffine(one, warp, (shape[1], shape[0]), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
    return cv2.erode((v > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0


def paired_cube(source, reference, pairing: Pairing, n=33, bins=17):
    """Lattice regression of reference colour on source colour, filled toward the data by
    multi-scale normalized convolution in the displacement domain (identity where unseen)."""
    warped = _warp(reference, pairing.warp, source.shape)
    valid = _warp_valid(reference, pairing.warp, source.shape)
    # avoid edge pixels where small misregistration mixes colours
    g = _edges(rgb_to_lab(as_float(source))[..., 0].astype(np.float32))
    valid &= g < np.quantile(g, .8)
    src = as_float(source)[valid]
    dst = np.clip(warped[valid], 0, 1)
    if len(src) > 400000:
        pick = np.random.default_rng(0).choice(len(src), 400000, replace=False)
        src, dst = src[pick], dst[pick]
    ls, ld = rgb_to_lab(src), rgb_to_lab(dst)
    idx = np.clip(np.rint(src * (bins - 1)).astype(int), 0, bins - 1)
    flat = (idx[:, 0] * bins + idx[:, 1]) * bins + idx[:, 2]
    count = np.bincount(flat, minlength=bins ** 3).astype(np.float64)
    disp = np.stack([np.bincount(flat, ld[:, c] - ls[:, c], bins ** 3) for c in range(3)], -1)
    disp = disp.reshape(bins, bins, bins, 3)
    count = count.reshape(bins, bins, bins)
    # smooth in 3D with increasing radius, prefer data, decay to identity far from data
    out = np.zeros_like(disp)
    known = count > 0
    out[known] = disp[known] / count[known][:, None]
    weight = np.minimum(count, 25.) / 25.
    filled = known.copy()
    for sigma in (1., 2., 4.):
        num = np.stack([_blur3(out[..., c] * weight, sigma) for c in range(3)], -1)
        den = _blur3(weight, sigma)
        new = (~filled) & (den > 1e-3)
        out[new] = num[new] / den[new][:, None] * np.exp(-sigma / 4)
        filled |= new
    lightly = np.stack([_blur3(out[..., c], .7) for c in range(3)], -1)
    axis = np.linspace(0, 1, bins, dtype=np.float32)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
    target = lab_to_rgb(rgb_to_lab(grid.reshape(-1, 3)) + lightly.reshape(-1, 3)).reshape(grid.shape)
    if n == bins:
        return target.astype(np.float32)
    return _resample(target, n)


def _blur3(v, sigma):
    r = int(np.ceil(3 * sigma))
    k = np.exp(-.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in range(3):
        v = np.apply_along_axis(lambda m: np.convolve(np.pad(m, r, mode='edge'), k, 'valid'), axis, v)
    return v


def _resample(cube, n):
    from tone_relay.color import apply_cube
    axis = np.linspace(0, 1, n, dtype=np.float32)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
    return apply_cube(grid.reshape(-1, 3), cube).reshape(grid.shape).astype(np.float32)
