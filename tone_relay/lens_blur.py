"""Lens Blur v1. Coordinates are normalized in the edited frame, with 1 nearest."""
from dataclasses import dataclass, replace
import math
import os
import threading

import cv2
import numpy as np

from .color import as_float, linear_to_srgb, srgb_to_linear, to_u16

SHAPES = ('circle', 'bubble', 'five', 'ring', 'anamorphic')
STYLES = {
    'natural': (.32, 'circle', .10, .12),
    'soft': (.43, 'circle', 0., .04),
    'portrait': (.78, 'circle', .24, .18),
    'night': (.64, 'circle', .12, .72),
    'bubble': (.64, 'bubble', 0., .44),
    'five': (.60, 'five', 0., .35),
    'ring': (.62, 'ring', 0., .32),
    'anamorphic': (.70, 'anamorphic', .08, .38),
    'cat_eye': (.73, 'circle', .94, .38),
}


@dataclass(frozen=True)
class Correction:
    mode: str
    points: tuple
    size: float = .06  # diameter as a fraction of shorter side
    feather: float = .6
    flow: float = 1.
    amount: float = 1.
    auto_mask: bool = True


@dataclass(frozen=True)
class LensBlur:
    enabled: bool = False
    amount: float = .5
    shape: str = 'circle'
    cat_eye: float = 0.
    boost: float = .2
    mode: str = 'subject'
    low: float = .55
    high: float = .8
    region: tuple = (.5, .5, .5, .5)
    strokes: tuple[Correction, ...] = ()
    depth_model: str = ''
    subject_model: str = ''
    alpha_model: str = ''
    renderer: int = 1
    # Studio 2.4 (from the F8 product review): independent near / far blur and an optional
    # focus-transition shoulder. Defaults leave the R1 output unchanged bit for bit.
    foreground: float = 1.
    background: float = 1.
    transition: float = 0.
    # 2.4.1 task A: 1 = 2.4.0 subject focus (nearest dominant peak); 2 = whole confident subject plus
    # head and inner-face depth (docs/studio/LENS-AUTOFOCUS-A.md). Old edits keep 1.
    auto_focus: int = 1
    # 2.4.1 edge/transition round: 1 = 2.4.0 (sharp plateau over the whole focus range); 2 = blur measured
    # from the focal plane (face, else subject core) with the subject protected by its guided soft matte,
    # so the background starts to blur right behind the subject and edges get a soft, not hard, shoulder.
    falloff: int = 1
    # 2.4.1 subject-selection round: 1 = the pinned subject model as is; 2 = BiRefNet Lite when installed,
    # with mask components lying clearly behind the main subject dropped (docs/studio/LENS-SELECT-241.md);
    # 3 = 2 plus thin-structure pruning and an interval from the mask core (docs/studio/LENS-SELECT2-241.md):
    # failed its gates (hair recall, edge regression), not offered in the UI; kept for the next round.
    # 4 = 2 with the thin-structure pruning used only to estimate the focus interval (LENS-SELECT3-241.md).
    subject_select: int = 1
    # Hair round (docs/studio/LENS-HAIR-241.md): 2 = tighter edge-protection window, so hair ends that sit in the
    # soft part of the protection are held fully sharp. Only with subject_select 2/3/4.
    hair: int = 1
    # Grain round (docs/studio/LENS-GRAIN-241.md): 2 = put the original's luminance grain back into blurred areas,
    # as a real lens blur happens before the sensor adds its noise.
    grain: int = 1

    @property
    def active(self):
        return self.enabled and self.amount > 0

    def preset(self, key):
        amount, shape, eye, boost = STYLES[key]
        return replace(self, enabled=True, amount=amount, shape=shape, cat_eye=eye, boost=boost)


def decode_lens(data):
    """Bound catalog data. Never reinterpret an unknown renderer as v1."""
    if not data:
        return LensBlur()
    if data.get('renderer', 1) != 1:
        raise ValueError('Unknown Lens Blur renderer')

    def unit(value):
        x = float(value)
        if not math.isfinite(x):
            raise ValueError('Invalid Lens Blur value')
        return max(0., min(1., x))

    default = LensBlur()
    strokes = []
    for item in data.get('strokes', ()):
        if item.get('mode') not in ('focus', 'blur', 'erase'):
            continue
        points = tuple((unit(x), unit(y)) for x, y in item['points'])
        if points:
            strokes.append(Correction(item['mode'], points, max(.001, unit(item['size'])),
                                      unit(item['feather']), unit(item['flow']),
                                      unit(item['amount']), bool(item['auto_mask'])))
    region = tuple(map(unit, data.get('region', default.region)))
    low, high = sorted((unit(data.get('low', default.low)), unit(data.get('high', default.high))))
    return LensBlur(enabled=data.get('enabled') is True, amount=unit(data.get('amount', .5)),
                    shape=data['shape'] if data.get('shape') in SHAPES else 'circle',
                    cat_eye=unit(data.get('cat_eye', 0)), boost=unit(data.get('boost', .2)),
                    mode=data['mode'] if data.get('mode') in ('subject', 'manual', 'area') else 'subject',
                    low=low, high=high, region=region if len(region) == 4 else default.region,
                    foreground=unit(data.get('foreground', 1.)), background=unit(data.get('background', 1.)),
                    transition=unit(data.get('transition', 0.)),
                    auto_focus=2 if data.get('auto_focus') == 2 else 1,
                    falloff=2 if data.get('falloff') == 2 else 1,
                    subject_select=data.get('subject_select') if data.get('subject_select') in (2, 3, 4) else 1,
                    hair=2 if data.get('hair') == 2 else 1,
                    grain=2 if data.get('grain') == 2 else 1,
                    strokes=tuple(strokes), **{key: str(data.get(key, ''))[:80] for key in
                                               ('depth_model', 'subject_model', 'alpha_model')})


def relative_map(values, semantics):
    """Adapt *registered* device planes. Reject holes and ambiguous units."""
    data = np.asarray(values, np.float32)
    if data.ndim != 2 or not data.size or not np.isfinite(data).all():
        raise ValueError('Invalid depth plane')
    if semantics == 'metric':
        if data.min() <= 0:
            raise ValueError('Expected positive metric depth')
        data = 1. / data
    elif semantics not in ('disparity', 'inverse'):
        raise ValueError('Unknown depth convention')
    lo, hi = np.percentile(data, (.5, 99.5))
    if hi <= lo:
        raise ValueError('No usable depth variation')
    return np.clip((data - float(lo)) / float(hi - lo), 0., 1.).astype(np.float32)


def _weighted_quantile(values, weights, q):
    order = np.argsort(values)
    total = np.cumsum(weights[order], dtype=np.float64)
    return float(values[order][min(len(values) - 1, np.searchsorted(total, q * total[-1]))])


def subject_focus_v2(depth, settings, subject, faces=()):
    """Task A candidate C5 (tuned on the 6 tuning photos only): the 2.4.0 interval widened to the whole
    confident subject (subject³-weighted depth 3–99.5 %), the head of the main subject component
    (top 20 %, depth 5–95 %) and the central half of each detected face (depth 10–90 %), each ±.04.
    Returns (interval, note); note says why the result is uncertain, or ''."""
    if getattr(settings, 'subject_select', 1) == 3:
        subject = subject_core(subject)
    elif getattr(settings, 'subject_select', 1) == 4 and subject is not None:
        subject = prune_thin(subject)
    base = focus_range(depth, replace(settings, auto_focus=1), subject)
    h, w = depth.shape
    weights = cv2.resize(subject, (w, h))
    mask = weights > .5
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if count <= 1:
        return base, '偵測不到明確主體，沿用 2.4.0 對焦'
    areas = stats[1:, cv2.CC_STAT_AREA]
    main = 1 + int(np.argmax(areas))
    keep = np.isin(labels, 1 + np.flatnonzero(areas >= .1 * areas.max()))
    values, strength = depth[keep], weights[keep] ** 3
    lo = _weighted_quantile(values, strength, .03) - .04
    hi = _weighted_quantile(values, strength, .995) + .04
    top, height = stats[main, cv2.CC_STAT_TOP], stats[main, cv2.CC_STAT_HEIGHT]
    head = (labels == main) & (np.arange(h)[:, None] < top + .2 * height)
    a, b = np.percentile(depth[head], (5, 95))
    lo, hi = min(lo, base[0], float(a) - .04), max(hi, base[1], float(b) + .04)
    for x, y, bw, bh in faces:
        inner = depth[max(0, int((y + bh * .25) * h)):int((y + bh * .75) * h) + 1,
                      max(0, int((x + bw * .25) * w)):int((x + bw * .75) * w) + 1]
        if inner.size:
            a, b = np.percentile(inner, (10, 90))
            lo, hi = min(lo, float(a) - .04), max(hi, float(b) + .04)
    lo, hi = max(0., lo), min(1., hi)
    note = ''
    if hi - lo > .6:
        note = '主體深度跨度很大，請確認焦點範圍'
    elif not len(faces):
        note = '沒有偵測到臉部'
    return (lo, hi), note


FOCAL_DEPTH_OF_FIELD = .02      # half-width in relative inverse depth that stays sharp around the focal plane
MATTE_PROTECT = (.02, .35)      # guided subject matte: below the first value no protection, above the second full
HAIR_PROTECT = (.02, .25)       # hair = 2; chosen on 200 P3M tuning images by the rule in LENS-HAIR-241.md
SUBJECT_SOLID = True            # protected pixels stay sharp whatever their (edge-refined) depth says
# Chosen on the 10 tuning photos by the pre-registered rule in docs/studio/LENS-EDGE-241.md (variant f2s35).


def focus_plane(depth, subject, faces=()):
    """Relative inverse depth to focus on: the central half of the largest face, else the eroded subject core."""
    h, w = depth.shape
    if len(faces):
        x, y, bw, bh = max(faces, key=lambda f: f[2] * f[3])
        inner = depth[max(0, int((y + bh * .25) * h)):int((y + bh * .75) * h) + 1,
                      max(0, int((x + bw * .25) * w)):int((x + bw * .75) * w) + 1]
        if inner.size:
            return float(np.median(inner))
    if subject is None:
        return None
    mask = (cv2.resize(subject, (w, h)) > .5).astype(np.uint8)
    r = max(1, round(.02 * min(h, w)))
    core = cv2.erode(mask, np.ones((2 * r + 1,) * 2, np.uint8)) > 0
    core = core if core.sum() >= 50 else mask > 0
    return float(np.median(depth[core])) if core.any() else None


SELECT_BEHIND = .10      # fixed a priori, see docs/studio/LENS-SELECT-241.md
SELECT_BODY = .012       # candidate 3 (LENS-SELECT2-241.md, a priori): body opening / core erosion radius
SELECT_REACH = .04       # candidate 3: thin parts survive only within this geodesic reach of the body


def _disk(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)


def subject_core(subject):
    """The selected mask eroded by SELECT_BODY of the short side: its outer band carries bled depth."""
    radius = max(1, round(SELECT_BODY * min(subject.shape)))
    core = cv2.erode((subject > .5).astype(np.uint8), _disk(radius))
    return np.where(core > 0, subject, 0.).astype(np.float32) if core.any() else subject


def prune_thin(probability):
    """Candidate 3: drop thin structures (cables, poles) that run away from the subject's body, keep
    flyaway hair and thin parts close to it."""
    h, w = probability.shape
    mask = (probability > .5).astype(np.uint8)
    radius = max(1, round(SELECT_BODY * min(h, w)))
    body = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _disk(radius))
    if not body.any():
        return probability
    reached = body.copy()
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    for _ in range(max(1, round(SELECT_REACH * min(h, w)))):
        grown = cv2.dilate(reached, cross) & mask
        if np.array_equal(grown, reached):
            break
        reached = grown
    drop = (mask > 0) & (reached == 0)
    if not drop.any():
        return probability
    r = max(1, round(.004 * max(h, w)))
    fringe = (cv2.dilate(drop.astype(np.uint8), _disk(r)) > 0) & (reached == 0)
    out = probability.copy()
    out[fringe] = 0.
    return out
SELECT_MIN_AREA = .0005  # components below this fraction of the frame are noise


def select_subject(probability, depth, faces=()):
    """Subject selection v2: keep the main mask component (the largest face's, else the largest) and any other
    component that is not clearly behind its focal plane; drop the rest with their soft fringe."""
    h, w = probability.shape
    d = depth if depth.shape == (h, w) else cv2.resize(depth, (w, h), interpolation=cv2.INTER_LINEAR)
    n, labels, stats, _ = cv2.connectedComponentsWithStats((probability > .5).astype(np.uint8), connectivity=8)
    if n <= 2:
        return probability
    areas = stats[:, cv2.CC_STAT_AREA]
    main = 0
    if len(faces):
        x, y, bw, bh = max(faces, key=lambda f: f[2] * f[3])
        cx, cy = int((x + bw / 2) * w), int((y + bh / 2) * h)
        if 0 <= cx < w and 0 <= cy < h:
            main = int(labels[cy, cx])
    if main == 0:
        main = 1 + int(np.argmax(areas[1:]))
    plane = focus_plane(d, (labels == main).astype(np.float32), faces)
    keep = np.zeros(n, bool)
    keep[main] = True
    for i in range(1, n):
        if i != main and areas[i] >= SELECT_MIN_AREA * h * w and plane is not None:
            keep[i] = float(np.median(d[labels == i])) >= plane - SELECT_BEHIND
    drop = ((labels > 0) & ~keep[labels]).astype(np.uint8)
    if not drop.any():
        return probability
    r = max(1, round(.004 * max(h, w)))
    fringe = cv2.dilate(drop, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2)) > 0
    fringe &= ~((labels > 0) & keep[labels])
    out = probability.copy()
    out[fringe] = 0.
    return out


def focus_range(depth, settings, subject=None, faces=()):
    if settings.mode == 'subject' and settings.auto_focus == 2 and subject is not None:
        return subject_focus_v2(depth, settings, subject, faces)[0]
    if settings.mode == 'manual':
        return settings.low, settings.high
    h, w = depth.shape
    if settings.mode == 'area':
        x, y, u, v = settings.region
        # Include a small neighbourhood for a single click. Keep the click at
        # the centre of the sample even at the last pixel of the frame.
        a, b = sorted((round(x * (w - 1)), round(u * (w - 1))))
        c, d = sorted((round(y * (h - 1)), round(v * (h - 1))))
        rx, ry = max(0, 2 - (b - a) // 2), max(0, 2 - (d - c) // 2)
        values = depth[max(0, c-ry):d+ry+1, max(0, a-rx):b+rx+1]
        weights = np.ones_like(values)
        if x == u and y == v:
            weights = np.exp(-((values - depth[c, a]) / .065)**2)
    else:
        values = depth
        weights = np.ones_like(depth) if subject is None else cv2.resize(subject, (w, h))**3
        if weights.max() < .05:
            weights = .1 + depth**2
        else:
            count, labels, stats, _ = cv2.connectedComponentsWithStats((weights > .18).astype(np.uint8))
            if count > 1:
                main = 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])
                weights = weights * (labels == main)
    # Fit the dominant depth cluster, excluding outliers and bystanders.
    hist = np.histogram(values, 128, (0, 1), weights=weights)[0]
    peak = (np.convolve(hist, np.hanning(19), 'same').argmax() + .5) / 128
    # Retain contiguous shoulder depth. Exclude isolated depth clusters.
    reach = .14
    if settings.mode == 'subject':
        smooth = np.convolve(hist, np.ones(5), 'same')
        occupied = np.flatnonzero(smooth > .008*smooth.max())
        for group in np.split(occupied, np.flatnonzero(np.diff(occupied) > 3) + 1):
            if group.size and group[0] <= int(peak*128) <= group[-1]:
                hist[:group[0]] = 0
                hist[group[-1]+1:] = 0
                reach = .32
                break
    hist[np.abs((np.arange(128) + .5) / 128 - peak) > reach] = 0
    cdf = np.cumsum(hist)
    low, high = (np.searchsorted(cdf, cdf[-1] * np.array([.08, .92])) + .5) / 128
    return max(0., float(low) - .04), min(1., float(high) + .04)


def signed_coc(depth, interval):
    """Signed normalized radius. Negative behind focus, positive in front."""
    low, high = interval
    return np.minimum(depth - low, 0.) + np.maximum(depth - high, 0.)


def sample_plane(plane, frame, box):
    """Pixel-centred sampling with global coordinates across tile boundaries."""
    y, x, end, right = box
    h, w = frame
    if plane.shape == frame:
        return plane[y:end, x:right]
    yy = (np.arange(y, end, dtype=np.float32) + .5) * (plane.shape[0] / h) - .5
    xx = (np.arange(x, right, dtype=np.float32) + .5) * (plane.shape[1] / w) - .5
    return cv2.remap(plane, *np.meshgrid(xx, yy), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def shape_coc(coc, settings):
    """Studio 2.4. Positive signed CoC is nearer than the focus range (foreground), negative is farther.
    Each side is scaled by its own control; `transition` > 0 eases the radius in over a band of
    .09·transition in inverse depth (the F8 C1 focus shoulder t(2−t), whose F8 width was .045).
    Only ever shrinks |CoC|, so the tile halo computed from `amount` stays sufficient."""
    fg, bg, tr = (float(getattr(settings, k, d)) for k, d in (('foreground', 1.), ('background', 1.), ('transition', 0.)))
    if fg == 1. and bg == 1. and tr == 0.:
        return coc
    out = np.maximum(coc, 0.) * fg + np.minimum(coc, 0.) * bg
    if tr > 0.:
        t = np.minimum(np.abs(coc) / (.09 * tr), 1.)
        out = out * t * (2. - t)
    return out.astype(coc.dtype, copy=False)


def depth_view(depth, coc):
    """Diagnostic display only, never an export input."""
    near = np.array([1., .38, .08], np.float32)
    far = np.array([.15, .34, 1.], np.float32)
    view = far + depth[..., None] * (near - far)
    focused = np.array([.28, .98, .64], np.float32)
    return to_u16(np.where((abs(coc) < 1e-6)[..., None], focused, view * (1 - .45 * abs(coc[..., None]))))


_LINEAR16 = []
PARALLEL_TILES = [True]       # app setting 「鏡頭模糊平行處理（依可用記憶體自動調整）」, owner choice 2026-12-18
TILE_BYTES_PER_PIXEL = 224    # measured ~200 B per padded tile pixel (40 MP, 2 workers: +290 MiB each)
LAST_TILES = {}               # what the last render chose, for 後端狀態


def _tile_workers(tile_pixels=0, budget=None):
    """Tiles rendered at once (2.4.1).

    TONERELAY_LENS_TILES overrides; the app setting can force one. Otherwise one per two logical CPUs,
    at most 4, and only as many extra tiles as fit in half of the currently available memory (one tile
    is always allowed: that is the 2.4.0 path). Unknown free memory means one tile.
    """
    value = os.environ.get('TONERELAY_LENS_TILES', '').strip()
    if value.isdigit() and int(value) > 0:
        return min(16, int(value))
    if not PARALLEL_TILES[0]:
        return 1
    cap = max(1, min(4, (os.cpu_count() or 1) // 2))
    if cap == 1:
        return 1
    if not tile_pixels:
        return cap
    if budget is None:
        from .memory_budget import available_bytes
        budget = available_bytes()
    if budget is None:
        return 1
    extra = int((budget * .5) // (tile_pixels * TILE_BYTES_PER_PIXEL))
    return max(1, min(cap, 1 + extra))


def _linear16():
    """srgb_to_linear(as_float(v)) for every uint16 v: the same float32 values, looked up (2.4.1)."""
    if not _LINEAR16:
        table = srgb_to_linear(as_float(np.arange(65536, dtype=np.uint16)))
        table.setflags(write=False)
        _LINEAR16.append(table)
    return _LINEAR16[0]


GRAIN_CROP = 96
GRAIN_BINS = 8
GRAIN_FULL_RADIUS = 1.5     # blur radius in pixels at which the grain is fully restored


def _grain_level(y):
    """Median |Y - Gaussian σ1(Y)| per pixel, the grain measure used everywhere in the grain round."""
    return np.abs(y - cv2.GaussianBlur(y, (0, 0), 1.))


_GRAIN_GAIN = None


def _grain_gain():
    """Measured level of unit Gaussian noise through _grain_level (fixed calibration, computed once)."""
    global _GRAIN_GAIN
    if _GRAIN_GAIN is None:
        noise = np.random.default_rng(1).standard_normal((512, 512)).astype(np.float32)
        _GRAIN_GAIN = float(np.median(_grain_level(noise)))
    return _GRAIN_GAIN


def grain_curve(image):
    """Estimate the luminance grain σ (in the image's own sRGB-encoded units, 0..1) per brightness bin.
    Returns (bin centres, σ). Flat crops dominate through the 25th percentile."""
    h, w = image.shape[:2]
    scale = 65535. if image.dtype == np.uint16 else 1.
    centres = (np.arange(GRAIN_BINS) + .5) / GRAIN_BINS
    if h < GRAIN_CROP or w < GRAIN_CROP:
        return centres, np.zeros(GRAIN_BINS, np.float32)
    step = max(GRAIN_CROP, int(math.sqrt(h * w / 400)))
    levels = [[] for _ in range(GRAIN_BINS)]
    for y in range(0, h - GRAIN_CROP + 1, step):
        for x in range(0, w - GRAIN_CROP + 1, step):
            crop = image[y:y + GRAIN_CROP, x:x + GRAIN_CROP].astype(np.float32) / scale
            luma = crop @ np.array([.299, .587, .114], np.float32) if crop.ndim == 3 else crop
            mean = float(luma.mean())
            levels[min(GRAIN_BINS - 1, int(mean * GRAIN_BINS))].append(float(np.median(_grain_level(luma))))
    sigma = np.array([np.percentile(v, 25) / _grain_gain() if len(v) >= 3 else np.nan for v in levels], np.float32)
    if np.isnan(sigma).all():
        return centres, np.zeros(GRAIN_BINS, np.float32)
    known = ~np.isnan(sigma)
    sigma = np.interp(centres, centres[known], sigma[known]).astype(np.float32)
    return centres, sigma


def add_grain(output, blur_radius, curve, seed):
    """Add luminance grain to an sRGB tile (uint16 or float) where it is blurred; untouched where radius is 0."""
    weight = np.clip(np.abs(blur_radius) / GRAIN_FULL_RADIUS, 0., 1.).astype(np.float32)
    if not weight.any():
        return output
    scale = 65535. if output.dtype == np.uint16 else 1.
    rgb = output.astype(np.float32) / scale
    luma = rgb @ np.array([.299, .587, .114], np.float32)
    sigma = np.interp(luma, *curve).astype(np.float32)
    noise = np.random.default_rng(seed).standard_normal(luma.shape).astype(np.float32)
    rgb += (noise * sigma * weight)[..., None]
    rgb = np.clip(rgb, 0., 1.)
    return to_u16(rgb) if output.dtype == np.uint16 else rgb.astype(output.dtype)


def render_lens(image, depth, settings, *, subject=None, live=False, tile=768,
                progress=None, visualize=False, refine=None, confidence=None, faces=()):
    """Render RGB16 or float sRGB without changing input. No Qt or model dependency."""
    if not settings.enabled or not (settings.amount or visualize):
        return image
    from .bokeh_renderer import composite
    depth = np.asarray(depth, np.float32)
    if depth.ndim != 2 or not depth.size or not np.isfinite(depth).all() or depth.min() < 0 or depth.max() > 1:
        raise ValueError('Expected finite relative inverse depth in [0,1]')
    interval = focus_range(depth, settings, subject, faces)
    plane = None
    if getattr(settings, 'falloff', 1) == 2 and settings.mode == 'subject' and subject is not None:
        plane = focus_plane(depth, subject, faces)
    # Subject selection v2 (candidate 2): the selected subject is held sharp through the same guided soft
    # matte, so edge pixels whose depth bled toward the background are not blurred (falloff 1 only).
    protect = (plane is None and getattr(settings, 'subject_select', 1) in (2, 3, 4) and settings.mode == 'subject'
               and subject is not None)
    if not visualize and not settings.strokes and interval[0] <= depth.min() and interval[1] >= depth.max():
        return image
    h, w = image.shape[:2]
    radius = max(h, w) * .023 * settings.amount
    # Align reduction grids to the frame origin. Cover the widest pupil,
    # resampling filter, local highlight detector and edge guidance support.
    max_node = 2.
    while max_node < radius:
        max_node *= 1.85 if live else 1.42
    scale = 2 ** max(0, int(math.log2(max(1., max_node / (4 if live else 8)))))
    pad = math.ceil(max_node + 3 * scale + 34)
    out = np.empty_like(image, dtype=np.uint16 if visualize else image.dtype)
    total = math.ceil(h / tile) * math.ceil(w / tile)
    curve = grain_curve(image) if getattr(settings, 'grain', 1) == 2 and not visualize else None

    def one(y, x):
        from .lens_native import LensCancelled, _cancelled
        if _cancelled():
            raise LensCancelled()
        bottom, right = min(h, y + tile), min(w, x + tile)
        top, left = max(0, y-pad)//scale*scale, max(0, x-pad)//scale*scale
        end, edge = min(h, math.ceil((bottom+pad)/scale)*scale), min(w, math.ceil((right+pad)/scale)*scale)
        box = top, left, end, edge
        rgb = as_float(image[top:end, left:edge])
        z = sample_plane(depth, (h, w), box)
        split = None
        if refine is not None:
            z, split = refine(rgb, z, (h, w), box)
        coc = signed_coc(z, interval)
        if protect and split is None:
            from .depth_refinement import guided
            guide = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            matte = guided(guide, sample_plane(subject, (h, w), box), max(1, min(6, round(max(h, w) / 520))))
            lo, hi = HAIR_PROTECT if getattr(settings, 'hair', 1) == 2 else MATTE_PROTECT
            keep = np.clip((matte - lo) / (hi - lo), 0., 1.)
            keep = keep * keep * (3. - 2. * keep)
            coc = ((1. - keep) * coc).astype(np.float32)
        if plane is not None and split is None:
            # Falloff 2: the subject keeps its protected interval through a guided soft matte; everything
            # else is blurred by its distance from the focal plane (no sharp plateau behind the subject).
            from .depth_refinement import guided
            guide = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            matte = guided(guide, sample_plane(subject, (h, w), box), max(1, min(6, round(max(h, w) / 520))))
            lo, hi = MATTE_PROTECT
            keep = np.clip((matte - lo) / (hi - lo), 0., 1.)
            keep = keep * keep * (3. - 2. * keep)
            far = signed_coc(z, (plane - FOCAL_DEPTH_OF_FIELD, plane + FOCAL_DEPTH_OF_FIELD))
            inside = 0. if SUBJECT_SOLID else coc
            coc = (keep * inside + (1. - keep) * far).astype(np.float32)
        if split is not None:
            opacity, fg, bg = split
            front, rear = signed_coc(fg, interval), signed_coc(bg, interval)
            if settings.strokes:
                from .depth_refinement import correct
                front = correct(image, rgb, front, box, settings.strokes)
                rear = correct(image, rgb, rear, box, settings.strokes)
        if settings.strokes:
            from .depth_refinement import correct
            coc = correct(image, rgb, coc, box, settings.strokes)
        coc = shape_coc(coc, settings)
        if split is not None:
            front, rear = shape_coc(front, settings), shape_coc(rear, settings)
        core = np.s_[y-top:bottom-top, x-left:right-left]
        if visualize:
            output = depth_view(z[core], coc[core])
            if split is not None:
                a = opacity[core][..., None]
                output = np.rint(a * depth_view(fg[core], front[core]) +
                                 (1.-a) * depth_view(bg[core], rear[core])).astype(np.uint16)
            if visualize == 'confidence' and confidence is not None:
                low = sample_plane(confidence, (h, w), box)[core] < .5
                stripes = ((np.add.outer(np.arange(y, bottom), np.arange(x, right)) // 6) % 2 == 0)
                output = np.where((low & stripes)[..., None], np.array([65535, 9000, 52000], np.uint16), output)
        elif not np.any(coc) and split is None:
            output = image[y:bottom, x:right]
        else:
            linear = _linear16()[image[top:end, left:edge]] if image.dtype == np.uint16 else srgb_to_linear(rgb)
            if split is not None:
                from .depth_refinement import emitters
                split = emitters(linear, opacity, front * radius, rear * radius)
            linear = composite(linear, coc * radius, settings, (h, w),
                               (top, left), live=live, split=split)
            output = linear_to_srgb(linear[core])
            if image.dtype == np.uint16:
                output = to_u16(output)
            if curve is not None:
                output = add_grain(output, coc[core] * radius, curve, (20261220, y, x))
        out[y:bottom, x:right] = output

    tiles = [(y, x) for y in range(0, h, tile) for x in range(0, w, tile)]
    side = min(h, tile + 2 * pad), min(w, tile + 2 * pad)
    workers = min(_tile_workers(side[0] * side[1]) if len(tiles) > 1 else 1, len(tiles))
    LAST_TILES.update(workers=workers, tiles=len(tiles), retried=0)
    if workers <= 1:
        for count, (y, x) in enumerate(tiles):
            if progress:
                progress(count, total)
            one(y, x)
    else:
        # 2.4.1: tiles are independent and write disjoint regions, so the result is the same in any
        # order. Each task runs in a copy of the caller's context, which carries the cancel token.
        import contextvars
        from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
        done = [0]
        lock = threading.Lock()
        starved = []          # tiles that ran out of memory: rendered again one at a time at the end
        from .memory_budget import is_memory_error

        def job(y, x):
            try:
                one(y, x)
            except Exception as error:
                if not is_memory_error(error):
                    raise
                with lock:
                    starved.append((y, x))
                return
            with lock:
                done[0] += 1
                if progress:
                    progress(done[0], total)
        if progress:
            progress(0, total)
        with ThreadPoolExecutor(workers, thread_name_prefix='lens-tile') as pool:
            futures = [pool.submit(contextvars.copy_context().run, job, y, x) for y, x in tiles]
            finished, pending = wait(futures, return_when=FIRST_EXCEPTION)
            for future in pending:
                future.cancel()
            for future in futures:
                if future.done() and not future.cancelled() and future.exception() is not None:
                    raise future.exception()
        LAST_TILES['retried'] = len(starved)
        for y, x in sorted(starved):       # the other workers have finished: memory is back
            one(y, x)
            done[0] += 1
            if progress:
                progress(done[0], total)
    if progress:
        progress(total, total)
    return out
