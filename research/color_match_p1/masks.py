"""Semantic region masks, refinement and manual correction for the P1 guard.

Masks are kept as independent float32 planes in [0, 1] at image resolution.
They are never folded into the global 3D LUT: a cube has no location.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from hashlib import sha256
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import as_float, rgb_to_lab

REGIONS = ('face', 'skin', 'hair', 'clothes', 'background', 'sky', 'custom')
ROOT = Path(__file__).resolve().parents[2]


def _pinned(name):
    pins = json.loads((ROOT / 'SOURCE_ASSETS.json').read_text())['files']
    path = ROOT / 'tone_relay/assets' / name
    expected = pins[f'tone_relay/assets/{name}']['sha256']
    if not path.is_file() or sha256(path.read_bytes()).hexdigest() != expected:
        raise FileNotFoundError(f'{name} missing or not the pinned asset; stage it from the v2.3.0 source package')
    return expected


def model_masks(image, *, sky=True, max_pixels=12_000_000):
    """Model-derived soft masks for a real photograph (encoded sRGB16).

    The models run at 256/320 px; planes are returned at the image size, or at a working
    size of at most max_pixels for very large images (the guard resizes as needed).

    Uses the pinned MediaPipe portrait segmenter (6 classes) shipped in v2.3.0 and,
    optionally, the pinned sky segmenter. Returns (masks, provenance).
    """
    from tone_relay.portrait_segments import segment_portrait
    provenance = {'portrait.onnx': _pinned('portrait.onnx')}
    seg = segment_portrait(image, [])
    h, w = image.shape[:2]
    k = min(1., float(np.sqrt(max_pixels / (h * w))))
    shape = (max(8, round(h * k)), max(8, round(w * k)))

    def up(m):
        return cv2.resize(np.asarray(m, np.float32), shape[::-1], interpolation=cv2.INTER_LINEAR).clip(0, 1)

    out = {
        'face': up(seg.face_skin),
        'skin': up(seg.body_skin),
        'hair': up(seg.hair),
        'clothes': up(seg.protected),          # clothes + accessories (class 5)
        'background': up(seg.background),
    }
    if sky:
        from tone_relay.ai_masks import _u2net
        provenance['skyseg.onnx'] = _pinned('skyseg.onnx')
        s = _u2net(image if k == 1 else cv2.resize(image, shape[::-1], interpolation=cv2.INTER_AREA), 'sky')
        s = (s - s.min()) / max(float(s.max() - s.min()), 1e-6)
        out['sky'] = up(s) * out['background']
        out['background'] = (out['background'] - out['sky']).clip(0, 1)
    else:
        out['sky'] = np.zeros(shape, np.float32)
    out['custom'] = np.zeros(shape, np.float32)
    return out, provenance


def oracle_masks(scene):
    """Generator ground-truth coverage, renamed to guard regions."""
    c = scene.coverage
    return {'face': c['face'], 'skin': c['body_skin'], 'hair': c['hair'], 'clothes': c['clothes'],
            'background': c['background'], 'sky': c['sky'],
            'custom': np.zeros_like(c['face'])}


def degrade(masks, seed, *, shift=3, threshold=.5, blobs=3):
    """Simulate a segmentation model: hard threshold, misregistration and missed/false blobs."""
    rng = np.random.default_rng(seed)
    out = {}
    for k, m in masks.items():
        if not m.any():
            out[k] = m.copy()
            continue
        hard = (m > threshold).astype(np.float32)
        dx, dy = rng.integers(-shift, shift + 1, 2)
        hard = np.roll(np.roll(hard, int(dy), 0), int(dx), 1)
        h, w = hard.shape
        for _ in range(blobs):
            cx, cy = rng.integers(0, w), rng.integers(0, h)
            r = int(rng.integers(3, 9))
            cv2.circle(hard, (int(cx), int(cy)), r, float(rng.integers(0, 2)), -1)
        out[k] = hard
    return out


# ---------------------------------------------------------------- refinement
def guided_filter(guide, src, radius, eps):
    """He et al. guided filter (grey guide), O(N) box filters."""
    if radius < 1:
        return src
    k = (2 * radius + 1, 2 * radius + 1)
    mean_i = cv2.boxFilter(guide, -1, k)
    mean_p = cv2.boxFilter(src, -1, k)
    corr_ip = cv2.boxFilter(guide * src, -1, k)
    var_i = cv2.boxFilter(guide * guide, -1, k) - mean_i * mean_i
    a = (corr_ip - mean_i * mean_p) / (var_i + eps)
    b = mean_p - a * mean_i
    return cv2.boxFilter(a, -1, k) * guide + cv2.boxFilter(b, -1, k)


@dataclass(frozen=True)
class Refine:
    """All lengths are fractions of the image's short side so a recipe replays at any size."""
    edge_radius: float = .012     # guided-filter radius (edge-aware snapping to image edges)
    edge_eps: float = 1e-3
    feather: float = .004         # Gaussian softening after snapping
    grow: float = 0.              # >0 dilates, <0 erodes the protected area
    core: float | None = .002     # None: P1 M3 behaviour (recipes without this key replay as None). 0: refinement may only add protection
                                  # (max with the input). >0: the input eroded by this length is kept
                                  # as a protected core, so the look can enter at most this far inside.

    def px(self, shape, value):
        return value * min(shape[:2])


def refine(mask, image, cfg: Refine):
    m = np.asarray(mask, np.float32)
    if not m.any():
        return m
    shape = m.shape
    mask = m
    grow = cfg.px(shape, cfg.grow)
    if abs(grow) >= .5:
        r = int(round(abs(grow)))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        m = (cv2.dilate if grow > 0 else cv2.erode)(m, kernel)
    radius = int(round(cfg.px(shape, cfg.edge_radius)))
    if radius >= 1:
        guide = rgb_to_lab(as_float(image))[..., 0].astype(np.float32)
        m = guided_filter(guide, m, radius, cfg.edge_eps)
    sigma = cfg.px(shape, cfg.feather)
    if sigma >= .3:
        m = cv2.GaussianBlur(m, (0, 0), sigma)
    if cfg.core is not None:
        base = np.asarray(mask, np.float32)
        if abs(grow) >= .5:   # the core follows an explicit grow/shrink
            r = int(round(abs(grow)))
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
            base = (cv2.dilate if grow > 0 else cv2.erode)(base, kernel)
        rc = cfg.px(shape, cfg.core)
        if rc >= .5:
            k = int(round(rc))
            base = cv2.erode(base, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
        m = np.maximum(m, base)
    return np.clip(m, 0, 1).astype(np.float32)


# ---------------------------------------------------------------- manual correction
@dataclass(frozen=True)
class Stroke:
    region: str                   # which region plane it edits
    mode: str                     # 'add' | 'subtract'
    points: tuple                 # ((x, y), ...) normalised to [0, 1]
    radius: float = .02           # fraction of the short side
    hardness: float = .6
    opacity: float = 1.

    def __post_init__(self):
        if self.region not in REGIONS or self.mode not in ('add', 'subtract'):
            raise ValueError('Unknown stroke region or mode')
        if not (0 < self.radius <= .5 and 0 <= self.hardness <= 1 and 0 <= self.opacity <= 1):
            raise ValueError('Stroke parameter out of range')
        if not self.points or not np.isfinite(np.asarray(self.points, float)).all():
            raise ValueError('Stroke needs finite points')


def rasterize(stroke: Stroke, shape):
    h, w = shape[:2]
    r = stroke.radius * min(h, w)
    canvas = np.zeros((h, w), np.float32)
    pts = np.asarray(stroke.points, np.float64) * [w, h]
    if len(pts) == 1:
        pts = np.vstack([pts, pts])
    for p, q in zip(pts[:-1], pts[1:]):
        cv2.line(canvas, tuple(np.rint(p).astype(int)), tuple(np.rint(q).astype(int)), 1., max(1, int(round(2 * r))), cv2.LINE_AA)
    soft = max(.3, r * (1 - stroke.hardness))
    canvas = cv2.GaussianBlur(canvas, (0, 0), soft) if soft >= .3 else canvas
    return np.clip(canvas, 0, 1) * stroke.opacity


def apply_strokes(masks, strokes, shape):
    out = {k: v.copy() for k, v in masks.items()}
    for s in strokes:
        plane = rasterize(s, shape)
        base = out.setdefault(s.region, np.zeros(shape[:2], np.float32))
        out[s.region] = (np.maximum(base, plane) if s.mode == 'add' else base * (1 - plane)).astype(np.float32)
    return out


def combine(*planes, op='union'):
    """Mask algebra for mixed masks: union, intersect, subtract (first minus the rest)."""
    if op == 'union':
        acc = np.zeros_like(planes[0])
        for p in planes:
            acc = 1 - (1 - acc) * (1 - p)
        return acc
    if op == 'intersect':
        acc = np.ones_like(planes[0])
        for p in planes:
            acc = acc * p
        return acc
    if op == 'subtract':
        acc = planes[0].copy()
        for p in planes[1:]:
            acc = acc * (1 - p)
        return acc
    raise ValueError(op)


def masks_digest(masks):
    h = sha256()
    for k in sorted(masks):
        h.update(k.encode())
        h.update(np.ascontiguousarray(masks[k], np.float32).tobytes())
    return h.hexdigest()


def stroke_dict(s: Stroke):
    d = asdict(s)
    d['points'] = [list(map(float, p)) for p in s.points]
    return d
