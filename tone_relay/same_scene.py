"""Same-photo precise colour match (research toggle, off by default).

Product port of the AI Color Matching P1 route-3 (research/color-matching-v3-p1 a6ce454 and
research/color-matching-v3-p2 5799bd2: ``research/color_match_p1/pairing.py`` and ``match.py``).

When a reference shows the same photograph as the original (a re-crop, a re-size, an earlier
edit or a re-grade of the same exposure), the reference is registered to the original and a
global 33³/64³ cube is fitted from real pixel correspondences. A reference that shows the same
pixels without a grade is reported as ``identity`` and leaves the photo unchanged. Anything
else is ``cross-scene`` and the caller keeps the existing Scene 2.2 path, bit for bit.

Every analysis starts from the immutable decoded original and the immutable reference. Nothing
from an earlier render or an earlier fit is read, so repeating an analysis cannot drift or
invert colours. Thresholds are versioned with ``ROUTE_VERSION``; changing one means a new
version, never a silent retune.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
import math

import cv2
import numpy as np

from .color import apply_cube, as_float, lab_to_rgb, rgb_to_lab
from .lut_input import CubeLook

SCHEMA = 'tonerelay.colormatch.p1/1'
ROUTE_VERSION = 'p1-route-3'
PAIRING_RULE = 'v3'
CUBE_SIZES = (33, 64)
STATUSES = ('same-scene-paired', 'identity', 'cross-scene')
LUT_NAME = 'Same-scene precise match'

# Frozen with P1 round 2 (7f5c07a) and route-3 (P2 041a59b). Do not edit without a new version.
SIDE = 256
COARSE_SIDE = 96
COARSE_MIN = .45
ECC_MIN = .80
COVERAGE_MIN = .35
TEXTURE_MIN = .40
NOISE_MIN = .15
NOISE_FLAT_PCT = 40
NOISE_MAX_PX = 1_200_000
IDENTITY_DELTA = .006
IDENTITY_SHIFT = .01
RESIDUAL_MAX = .035
FIT_SAMPLES = 400_000
FIT_BINS = 17
MAX_REFERENCES = 8


@dataclass(frozen=True)
class Pairing:
    same_scene: bool
    score: float
    texture: float = 0.
    identity: bool = False
    median_delta: float = math.inf
    coverage: float = 0.
    warp: np.ndarray | None = None
    noise: float | None = None
    reason: str = ''


@dataclass(frozen=True)
class Route:
    status: str
    cube: np.ndarray | None
    references: tuple
    reasons: tuple

    @property
    def changes_photo(self):
        return self.status == 'same-scene-paired'


def pixels_sha(image):
    array = np.ascontiguousarray(image)
    digest = sha256(f'{array.shape}|{array.dtype.str}|'.encode())
    digest.update(array.tobytes())
    return digest.hexdigest()


def file_sha256(path, chunk=4 << 20):
    digest = sha256()
    with open(path, 'rb') as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def cube_sha(table):
    return sha256(np.ascontiguousarray(table, dtype='<f4').tobytes()).hexdigest()


def _checked(image):
    if (not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[-1] != 3
            or image.dtype not in (np.uint8, np.uint16, np.float32) or min(image.shape[:2]) < 16):
        raise ValueError('同場景追色需要 RGB 影像。')
    return image


def _corr(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / max(np.sqrt((a * a).sum() * (b * b).sum()), 1e-12))


def _grey(image, side):
    x = as_float(image)
    h, w = x.shape[:2]
    s = side / max(h, w)
    x = cv2.resize(x, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    return rgb_to_lab(np.clip(x, 0, 1))[..., 0].astype(np.float32), s


def _edges(g):
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.GaussianBlur(np.hypot(gx, gy), (0, 0), 1.)


def _band(g):
    return cv2.GaussianBlur(g, (0, 0), .8) - cv2.GaussianBlur(g, (0, 0), 3.)


def _ecc(es, er, inits, iterations):
    best = None
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iterations, 1e-5)
    for init in inits:
        try:
            score, warp = cv2.findTransformECC(es, er, init.copy(), cv2.MOTION_AFFINE, criteria, None, 5)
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
    return [cv2.invertAffineTransform(m) for m in out]


def _warp(image, warp, shape):
    return cv2.warpAffine(as_float(image), warp, (shape[1], shape[0]),
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_CONSTANT)


def _warp_valid(image, warp, shape):
    one = np.ones(image.shape[:2], np.float32)
    v = cv2.warpAffine(one, warp, (shape[1], shape[0]), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
    return cv2.erode((v > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0


def noise_fingerprint(source, reference, warp):
    """Flat-area pixel-noise correlation after a sub-pixel ECC refinement (route-3).

    A re-crop, re-size or re-grade keeps the photograph's sensor and compression noise; another
    exposure of the same subject (burst, other camera, same costume) does not. Returns
    ``(correlation or None, refined warp)``; ``None`` means too little flat area and callers
    fail closed (not the same photo)."""
    s = float(np.sqrt(abs(np.linalg.det(warp[:, :2]))))
    h, w = source.shape[:2]
    k = min(1., s, float(np.sqrt(NOISE_MAX_PX / (h * w))))
    hs, ws = max(8, round(h * k)), max(8, round(w * k))
    g_s = rgb_to_lab(as_float(cv2.resize(source, (ws, hs), interpolation=cv2.INTER_AREA)))[..., 0].astype(np.float32)
    W = warp.copy()
    W[:, :2] = warp[:, :2] / k
    ref_l = rgb_to_lab(as_float(reference))[..., 0].astype(np.float32)
    try:
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 40, 1e-6)
        bs = cv2.GaussianBlur(g_s, (0, 0), .7) - cv2.GaussianBlur(g_s, (0, 0), 2.5)
        br = (cv2.GaussianBlur(ref_l, (0, 0), .7 * s / k if s / k > 0 else .7)
              - cv2.GaussianBlur(ref_l, (0, 0), 2.5 * s / k))
        _, refined = cv2.findTransformECC(bs, br, W.astype(np.float32), cv2.MOTION_AFFINE, criteria, None, 1)
        if np.abs(refined - W).max() < 6:
            W = refined
    except cv2.error:
        pass
    g_r = cv2.warpAffine(ref_l, W, (ws, hs), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    valid = cv2.warpAffine(np.ones_like(ref_l), W, (ws, hs), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
    valid = cv2.erode(valid.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    full = W.copy()
    full[:, :2] = W[:, :2] * k
    if valid.sum() < 2000:
        return None, full
    smooth = cv2.GaussianBlur(g_s, (0, 0), 2.)
    grad = np.hypot(cv2.Sobel(smooth, cv2.CV_32F, 1, 0), cv2.Sobel(smooth, cv2.CV_32F, 0, 1))
    flat = valid & (grad < np.percentile(grad[valid], NOISE_FLAT_PCT))
    if flat.sum() < 2000:
        return None, full
    high = lambda g: g - cv2.GaussianBlur(g, (0, 0), 1.)
    return _corr(high(g_s)[flat], high(g_r)[flat]), full


def register(source, reference):
    gs, ss = _grey(source, SIDE)
    gr, sr = _grey(reference, SIDE)
    cs, cr = _grey(source, COARSE_SIDE)[0], _grey(reference, COARSE_SIDE)[0]
    coarse = _ecc(_edges(cs), _edges(cr), _inits(cs.shape, cr.shape), 25)
    if coarse is None or coarse[0] < COARSE_MIN:
        return Pairing(False, 0. if coarse is None else coarse[0], reason='coarse-registration')
    init = coarse[1].copy()
    init[:, :2] = coarse[1][:, :2] * (gr.shape[1] / cr.shape[1]) / (gs.shape[1] / cs.shape[1])
    init[:, 2] = coarse[1][:, 2] * (gr.shape[1] / cr.shape[1])
    es, er = _edges(gs), _edges(gr)
    hs, ws = gs.shape
    best = _ecc(es, er, [init] + _inits(gs.shape, gr.shape)[:1], 80)
    if best is None:
        return Pairing(False, coarse[0], reason='registration-failed')
    score, warp = best
    valid = cv2.warpAffine(np.ones_like(gr), warp, (ws, hs), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
    coverage = float(valid.mean())
    if score < ECC_MIN or coverage < COVERAGE_MIN:
        return Pairing(False, score, coverage=coverage, reason='overlap')
    warped_g = cv2.warpAffine(gr, warp, (ws, hs), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    vg = cv2.erode(valid.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    texture = _corr(_band(gs)[vg], _band(warped_g)[vg])
    full = warp.copy()
    full[:, :2] = warp[:, :2] * ss / sr
    full[:, 2] = warp[:, 2] / sr
    if texture < TEXTURE_MIN:
        return Pairing(False, score, texture, coverage=coverage, reason='texture')
    noise, full = noise_fingerprint(source, reference, full)
    if noise is None:
        return Pairing(False, score, texture, coverage=coverage, reason='noise-unavailable')
    if noise < NOISE_MIN:
        return Pairing(False, score, texture, coverage=coverage, noise=noise, reason='noise-different-exposure')
    lab_s = rgb_to_lab(as_float(source)[::2, ::2])
    lab_r = rgb_to_lab(as_float(_warp(reference, full, source.shape))[::2, ::2])
    vmask = _warp_valid(reference, full, source.shape)[::2, ::2]
    d = np.linalg.norm(lab_s - lab_r, axis=-1)[vmask]
    median = float(np.median(d)) if d.size else math.inf
    return Pairing(True, score, texture, median < IDENTITY_DELTA, median, coverage, full, noise)


def _blur3(v, sigma):
    r = int(np.ceil(3 * sigma))
    k = np.exp(-.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for axis in range(3):
        v = np.apply_along_axis(lambda m: np.convolve(np.pad(m, r, mode='edge'), k, 'valid'), axis, v)
    return v


def _grid(n):
    axis = np.linspace(0, 1, n, dtype=np.float32)
    return np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)


def _resample(cube, n):
    grid = _grid(n)
    return apply_cube(grid.reshape(-1, 3), cube).reshape(grid.shape).astype(np.float32)


def paired_cube(source, reference, pairing, n=33, bins=FIT_BINS):
    """Lattice regression of reference colour on source colour from registered pixels, filled
    toward the data by multi-scale normalized convolution (identity far from any data)."""
    warped = _warp(reference, pairing.warp, source.shape)
    valid = _warp_valid(reference, pairing.warp, source.shape)
    g = _edges(rgb_to_lab(as_float(source))[..., 0].astype(np.float32))
    valid &= g < np.quantile(g, .8)
    src = as_float(source)[valid]
    dst = np.clip(warped[valid], 0, 1)
    if len(src) > FIT_SAMPLES:
        pick = np.random.default_rng(0).choice(len(src), FIT_SAMPLES, replace=False)
        src, dst = src[pick], dst[pick]
    ls, ld = rgb_to_lab(src), rgb_to_lab(dst)
    idx = np.clip(np.rint(src * (bins - 1)).astype(int), 0, bins - 1)
    flat = (idx[:, 0] * bins + idx[:, 1]) * bins + idx[:, 2]
    count = np.bincount(flat, minlength=bins ** 3).astype(np.float64).reshape(bins, bins, bins)
    disp = np.stack([np.bincount(flat, ld[:, c] - ls[:, c], bins ** 3) for c in range(3)], -1)
    disp = disp.reshape(bins, bins, bins, 3)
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
    grid = _grid(bins)
    target = lab_to_rgb(rgb_to_lab(grid.reshape(-1, 3)) + lightly.reshape(-1, 3)).reshape(grid.shape)
    return target.astype(np.float32) if n == bins else _resample(target, n)


def verify_fit(source, reference, pairing, cube):
    warped = _warp(reference, pairing.warp, source.shape)[::2, ::2]
    valid = _warp_valid(reference, pairing.warp, source.shape)[::2, ::2]
    predicted = apply_cube(as_float(source)[::2, ::2], cube)
    d = np.linalg.norm(rgb_to_lab(np.clip(predicted, 0, 1)) - rgb_to_lab(np.clip(warped, 0, 1)), axis=-1)[valid]
    return float(np.median(d)) if d.size else math.inf


def _disp(cube):
    grid = _grid(len(cube)).reshape(-1, 3)
    return rgb_to_lab(cube.reshape(-1, 3)) - rgb_to_lab(grid)


def _occupancy(source, n):
    x = as_float(source[::4, ::4]).reshape(-1, 3)
    idx = np.clip(np.rint(x * (n - 1)).astype(int), 0, n - 1)
    w = np.bincount((idx[:, 0] * n + idx[:, 1]) * n + idx[:, 2], minlength=n ** 3).astype(np.float64)
    return w / w.sum()


def analyse(source, references, weights=None, cube_size=33, *, files=(), cancelled=lambda: False):
    """Route each reference and return a :class:`Route`.

    ``references`` are decoded RGB arrays; ``files`` optional per-reference file SHA-256 strings
    for the evidence record. Same-scene references win over cross-scene ones; cross-scene ones
    are then ignored and reported. Raises ``ValueError`` for invalid input."""
    _checked(source)
    if cube_size not in CUBE_SIZES:
        raise ValueError('色表大小只能是 33 或 64。')
    if not 1 <= len(references) <= MAX_REFERENCES:
        raise ValueError('同場景追色可用一至八張參考照片。')
    weights = np.ones(len(references)) if weights is None else np.asarray(weights, np.float64)
    if (weights.shape != (len(references),) or not np.isfinite(weights).all()
            or (weights < 0).any() or weights.max() <= 0):
        raise ValueError('參考照片權重無效。')
    occupancy = _occupancy(source, cube_size)
    entries, cubes = [], {}
    for index, (reference, weight) in enumerate(zip(references, weights)):
        if cancelled():
            raise InterruptedError
        _checked(reference)
        entry = dict(index=index, weight=float(weight), file_sha256=files[index] if index < len(files) else None,
                     pixels_sha256=pixels_sha(reference))
        if weight <= 0:
            entries.append(dict(entry, kind='inactive'))
            continue
        pairing = register(source, reference)
        kind, residual, shift = ('same-scene' if pairing.same_scene else 'cross-scene'), None, None
        if pairing.same_scene and pairing.identity:
            kind = 'identity'
        elif pairing.same_scene:
            cube = paired_cube(source, reference, pairing, cube_size)
            residual = verify_fit(source, reference, pairing, cube)
            if residual > RESIDUAL_MAX:
                kind, pairing = 'cross-scene', replace(pairing, reason='paired-residual')
            else:
                shift = float((occupancy * np.linalg.norm(_disp(cube), axis=1)).sum())
                if shift < IDENTITY_SHIFT:
                    kind, pairing = 'identity', replace(pairing, reason='paired-shift')
                else:
                    cubes[index] = cube
        entries.append(dict(entry, kind=kind, ecc=round(pairing.score, 4), texture=round(pairing.texture, 4),
                            noise=None if pairing.noise is None else round(pairing.noise, 4),
                            coverage=round(pairing.coverage, 4),
                            paired_residual=None if residual is None else round(residual, 5),
                            paired_shift=None if shift is None else round(shift, 5), note=pairing.reason))
    active = [e for e in entries if e['kind'] != 'inactive']
    same = [e for e in active if e['kind'] == 'same-scene']
    identical = [e for e in active if e['kind'] == 'identity']
    cross = [e for e in active if e['kind'] == 'cross-scene']
    reasons, cube = [], None
    if same:
        w = np.array([e['weight'] for e in same])
        d = np.tensordot(w / w.sum(), np.stack([_disp(cubes[e['index']]) for e in same]), 1)
        grid = _grid(cube_size)
        cube = lab_to_rgb(rgb_to_lab(grid.reshape(-1, 3)) + d).reshape(grid.shape).astype(np.float32)
        cube = np.clip(cube, 0, 1)
        status = 'same-scene-paired'
        if cross:
            reasons.append('cross-scene-ignored')
        if identical:
            reasons.append('identity-ignored')
    elif identical and not cross:
        status = 'identity'
    else:
        status = 'cross-scene'
        if identical:
            reasons.append('identity-ignored')
    return Route(status, cube, tuple(entries), tuple(reasons))


def make_match(route):
    """The global layer for ``Match(lut=...)``. Only a same-scene route has one."""
    from .color import Match
    if route.cube is None:
        return None
    zeros, ones = np.zeros(3, np.float32), np.ones(3, np.float32)
    return Match(lut=CubeLook(LUT_NAME, route.cube.astype(np.float32), zeros, ones))


def decode_digest(raw, negative):
    """Digest of the decode settings that produced the original (RAW options, negative)."""
    from dataclasses import asdict, fields
    import json
    from .film_negative import Negative
    from .raw_engine import COLOUR_FIELDS, DETAIL_FIELDS, FORMER_SETTINGS, FRAME_FIELDS, LEGACY, LENS_FIELDS, LOOK_FIELDS, SHADE_FIELDS
    # (Settings that were stored and read have a 0 where new ones have a 0.0, which is another text below: the plain
    # ones have one digest all the same. For the others see `edit_state.digest_as_read`.)
    raw, negative = LEGACY if raw == LEGACY else raw, Negative() if negative == Negative() else negative
    settings = asdict(raw)
    # A setting added after 2.4 is left out while it has its default, so the records made before it existed keep
    # their digest (a different digest switches the stored match off as 'decode-changed'). The look is left out
    # while it is the one those records were made with: the default look of 2.5 changes tone and colour, and a
    # match fitted to the former one says so and asks for a new analysis; back on the former look it holds again.
    # The lens correction likewise: it changes the frame the match was fitted to (vignetting, geometry).
    del settings['lens_settled']
    for field in fields(raw):
        same = FORMER_SETTINGS.get(field.name, field.default)
        if field.name in (*DETAIL_FIELDS, *FRAME_FIELDS, *LOOK_FIELDS, *LENS_FIELDS, *SHADE_FIELDS, *COLOUR_FIELDS) and settings.get(field.name) == same:
            del settings[field.name]
    text = json.dumps({'raw': settings, 'negative': asdict(negative)}, sort_keys=True, default=str)
    return sha256(text.encode()).hexdigest()


def record(route, source, decode, source_file):
    """JSON-able evidence for ``EditSettings.match_p1``. The cube itself lives only in
    ``match.lut``; ``cube.sha256`` lets a reader check that both still agree.

    ``source_file`` is the SHA-256 of the original file and ``decode`` the digest of its decode
    settings; together they bind the record to the original. ``source_sha`` (decoded pixels) is
    evidence only: P0 measured run-to-run differences in multi-threaded Legacy X-Trans decoding,
    so a pixel hash cannot be required to match after the catalog is reopened."""
    cube = None
    if route.cube is not None:
        cube = {'size': len(route.cube), 'sha256': cube_sha(route.cube), 'storage': 'match.lut'}
    return {'schema': SCHEMA, 'route_version': ROUTE_VERSION, 'pairing_rule': PAIRING_RULE,
            'source_sha': pixels_sha(source), 'source_file': source_file, 'decode': decode,
            'status': route.status,
            'references': [dict(e) for e in route.references], 'cube': cube, 'reasons': list(route.reasons)}


_REFERENCE_KEYS = {'index', 'weight', 'file_sha256', 'pixels_sha256', 'kind', 'ecc', 'texture', 'noise',
                   'coverage', 'paired_residual', 'paired_shift', 'note'}


def load_record(data):
    """Validate a stored record. Returns the record, ``None`` for absent, or raises ValueError."""
    if data is None:
        return None
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise ValueError('不支援的同場景追色記錄。')
    hexes = lambda v: isinstance(v, str) and len(v) == 64 and all(c in '0123456789abcdef' for c in v)
    if (data.get('status') not in STATUSES or not hexes(data.get('source_sha'))
            or not hexes(data.get('source_file')) or not isinstance(data.get('route_version'), str)
            or not hexes(data.get('decode'))):
        raise ValueError('無效的同場景追色記錄。')
    refs = data.get('references')
    if not isinstance(refs, list) or not 1 <= len(refs) <= MAX_REFERENCES:
        raise ValueError('無效的同場景參考記錄。')
    clean = []
    for item in refs:
        if not isinstance(item, dict) or not set(item) <= _REFERENCE_KEYS:
            raise ValueError('無效的同場景參考記錄。')
        clean.append({k: item[k] for k in sorted(item)
                      if isinstance(item[k], (int, float, str, type(None))) and not isinstance(item[k], bool)})
    cube = data.get('cube')
    if cube is not None and (not isinstance(cube, dict) or cube.get('size') not in CUBE_SIZES
                             or not hexes(cube.get('sha256')) or cube.get('storage') != 'match.lut'):
        raise ValueError('無效的同場景色表記錄。')
    if (data['status'] == 'same-scene-paired') != (cube is not None):
        raise ValueError('無效的同場景色表記錄。')
    reasons = [r for r in data.get('reasons', []) if isinstance(r, str)][:16]
    return {'schema': SCHEMA, 'route_version': data['route_version'][:32],
            'pairing_rule': str(data.get('pairing_rule', ''))[:8], 'source_sha': data['source_sha'],
            'source_file': data['source_file'], 'decode': data['decode'], 'status': data['status'], 'references': clean,
            'cube': None if cube is None else {k: cube[k] for k in ('size', 'sha256', 'storage')},
            'reasons': reasons}


def problem(record_data, match, *, file_sha=None, decode=None):
    """Why a stored same-scene record can no longer be applied, or ``None`` if it still holds.

    ``file_sha`` is the SHA-256 of the current original file and ``decode`` the digest of the
    current decode settings. Identity and cross-scene records carry no cube of their own."""
    if record_data is None or record_data['status'] != 'same-scene-paired':
        return None
    if record_data['route_version'] != ROUTE_VERSION:
        return 'route-version'
    lut = match.lut if match is not None else None
    if lut is None or cube_sha(lut.table) != record_data['cube']['sha256']:
        return 'cube-mismatch'
    if decode is not None and decode != record_data['decode']:
        return 'decode-changed'
    if file_sha is not None and file_sha != record_data['source_file']:
        return 'source-changed'
    return None


PROBLEM_TEXT = {
    'route-version': '同場景記錄的版本不受支援，已停用這組追色。請重新分析。',
    'cube-mismatch': '同場景記錄無法驗證，已停用這組追色。請重新分析。',
    'decode-changed': 'RAW 或負片設定已改變，同場景追色已停用。請重新分析。',
    'source-changed': '原始檔案已改變，同場景追色已停用。請重新分析。',
}
