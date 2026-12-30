"""Content-preserving soft style suggestion for reference matching (optional, off by default).

Product port of the AI Color Matching P2 candidate (research/color-matching-v3-p2 5799bd2,
``research/color_match_p2/route.py``, ``research/color_match_p1/engine.py``, ``masks.py``).

P2 found that one reference of another scene cannot be matched precisely: every method,
including the current Scene 2.2, only ties with "no edit" on full-image error. What it can do
is a softer suggestion that keeps the photo's own content colours. This module provides that
as a separate, explicitly named mode:

* global strength: the match is mixed toward the same edit without the match (P2: 75 %);
* region protection: inside protected regions the match's chroma change is withdrawn in OKLab
  while its lightness change is kept (no tonal seams). Regions are spatial (person and skin,
  hair, clothes, sky, vegetation) or per-pixel colour classes (neutral grey, dark, highly
  saturated materials).

Only the match layer is protected: the user's own grade and film look stay everywhere. The
spatial weight is never folded into the exportable global cube.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np

from .color import as_float, lab_to_rgb, rgb_to_lab, smoothstep

SCHEMA = 'tonerelay.colormatch.guard/1'
VERSION = 'p2-cross-1'
ASSETS = Path(__file__).with_name('assets')
MODELS = ('portrait.onnx', 'skyseg.onnx')
GUARD_MAX_PIXELS = 12_000_000
SPATIAL = ('person', 'hair', 'clothes', 'sky', 'vegetation')
COLOUR = ('neutral', 'dark', 'saturated')
# P2 froze face .9 and skin .8 with one "person" control: body skin follows at 8/9 of the face.
BODY_SKIN_RATIO = .8 / .9
# Refinement (P1 p1.1 defaults). Lengths are fractions of the short side.
EDGE_RADIUS, EDGE_EPS, FEATHER, CORE = .012, 1e-3, .004, .002


@dataclass(frozen=True)
class ContentGuard:
    """User settings. Defaults reproduce the frozen P2 candidate (s22_content75)."""
    strength: float = .75        # global match strength (1 = full match)
    protection: float = 1.       # scales every region (0 = no protection)
    person: float = .9           # face; body skin follows at 8/9
    hair: float = .5
    clothes: float = .5
    sky: float = .5
    vegetation: float = .4
    neutral: float = 0.
    dark: float = 0.
    saturated: float = 0.

    def __post_init__(self):
        for item in fields(self):
            value = getattr(self, item.name)
            if not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ValueError(f'無效的內容保護設定：{item.name}')

    @property
    def spatial(self):
        return self.protection > 0 and any(getattr(self, name) > 0 for name in SPATIAL)

    @property
    def colour(self):
        return self.protection > 0 and any(getattr(self, name) > 0 for name in COLOUR)

    def spatial_key(self):
        return tuple(round(getattr(self, name) * self.protection, 6) for name in SPATIAL)


def encode(guard):
    if guard is None:
        return None
    return {'schema': SCHEMA, 'version': VERSION, **asdict(guard)}


def decode(data):
    """Stored dict -> ContentGuard, ``None`` when absent. Raises ValueError for bad records."""
    if data is None:
        return None
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise ValueError('不支援的內容保護記錄。')
    values = {item.name: data.get(item.name, item.default) for item in fields(ContentGuard)}
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values.values()):
        raise ValueError('無效的內容保護記錄。')
    return ContentGuard(**{k: float(v) for k, v in values.items()})


@lru_cache(maxsize=4)
def _model_digest(name, size, mtime):
    return sha256((ASSETS / name).read_bytes()).hexdigest()


def model_status():
    """``{name: sha256 or None}`` for the bundled segmentation models."""
    status = {}
    for name in MODELS:
        path = ASSETS / name
        try:
            stat = path.stat()
            status[name] = _model_digest(name, stat.st_size, stat.st_mtime_ns)
        except OSError:
            status[name] = None
    return status


def missing_models():
    return tuple(name for name, digest in model_status().items() if digest is None)


def _guided(guide, src, radius, eps):
    k = (2 * radius + 1, 2 * radius + 1)
    mean_i = cv2.boxFilter(guide, -1, k)
    mean_p = cv2.boxFilter(src, -1, k)
    var_i = cv2.boxFilter(guide * guide, -1, k) - mean_i * mean_i
    a = (cv2.boxFilter(guide * src, -1, k) - mean_i * mean_p) / (var_i + eps)
    b = mean_p - a * mean_i
    return cv2.boxFilter(a, -1, k) * guide + cv2.boxFilter(b, -1, k)


def refine(mask, guide):
    """Edge snapping, feather and a protected core (P1 refine, grow 0)."""
    m = np.asarray(mask, np.float32)
    if not m.any():
        return m
    short = min(m.shape)
    radius = int(round(EDGE_RADIUS * short))
    out = _guided(guide, m, radius, EDGE_EPS) if radius >= 1 else m
    sigma = FEATHER * short
    if sigma >= .3:
        out = cv2.GaussianBlur(out, (0, 0), sigma)
    core = int(round(CORE * short))
    base = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * core + 1, 2 * core + 1))) if core else m
    return np.clip(np.maximum(out, base), 0, 1).astype(np.float32)


def region_planes(image):
    """Soft spatial region planes at a working size of at most GUARD_MAX_PIXELS.

    Returns ``(planes, working image)``. Missing models leave their planes out."""
    h, w = image.shape[:2]
    k = min(1., float(np.sqrt(GUARD_MAX_PIXELS / (h * w))))
    # (A photo that is not made smaller keeps its own size, also below 8 pixels: 6 x 9 did not fit planes of 8 x 9.)
    shape = (h, w) if k == 1 else (max(8, round(h * k)), max(8, round(w * k)))
    work = image if k == 1 else cv2.resize(image, shape[::-1], interpolation=cv2.INTER_AREA)

    def up(m):
        return cv2.resize(np.asarray(m, np.float32), shape[::-1], interpolation=cv2.INTER_LINEAR).clip(0, 1)

    status = model_status()
    planes = {}
    background = np.ones(shape, np.float32)
    if status['portrait.onnx']:
        from .portrait_segments import segment_portrait
        seg = segment_portrait(work, [])
        planes.update(face=up(seg.face_skin), skin=up(seg.body_skin), hair=up(seg.hair),
                      clothes=up(seg.protected))
        background = up(seg.background)
    if status['skyseg.onnx']:
        from .ai_masks import _u2net
        sky = _u2net(work, 'sky')
        sky = (sky - sky.min()) / max(float(sky.max() - sky.min()), 1e-6)
        planes['sky'] = up(sky) * background
        background = (background - planes['sky']).clip(0, 1)
    lab = rgb_to_lab(as_float(work))
    hue = np.degrees(np.arctan2(lab[..., 2], lab[..., 1]))
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    # No pinned vegetation model: an explicit hue/chroma heuristic outside people (P2).
    vegetation = ((hue > 95) & (hue < 175) & (chroma > .03)).astype(np.float32) * background
    planes['vegetation'] = cv2.GaussianBlur(vegetation, (0, 0), 2.)
    return planes, work


def spatial_weight(image, guard):
    """Protection weight (float32, working size) for the spatial regions, or ``None``."""
    if guard is None or not guard.spatial:
        return None
    planes, work = region_planes(image)
    guide = rgb_to_lab(as_float(work))[..., 0].astype(np.float32)
    p = guard.protection
    strengths = {'face': guard.person, 'skin': guard.person * BODY_SKIN_RATIO, 'hair': guard.hair,
                 'clothes': guard.clothes, 'sky': guard.sky, 'vegetation': guard.vegetation}
    weight = np.zeros(work.shape[:2], np.float32)
    for name, strength in strengths.items():
        if strength * p > 0 and name in planes:
            weight += refine(planes[name], guide) * (strength * p)    # additive union (P1 round 2)
    return np.clip(weight, 0, 1)


def colour_weight(pixels, guard):
    """Per-pixel protection of colour classes, from the source pixels (float RGB)."""
    lab = rgb_to_lab(np.clip(pixels, 0, 1))
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    p = guard.protection
    weight = np.zeros(pixels.shape[:-1], np.float32)
    if guard.neutral:
        weight += (1 - smoothstep(.02, .055, chroma)) * guard.neutral * p
    if guard.dark:
        weight += (1 - smoothstep(.22, .40, lab[..., 0])) * guard.dark * p
    if guard.saturated:
        weight += smoothstep(.10, .17, chroma) * guard.saturated * p
    return weight


@dataclass(frozen=True, eq=False)
class GuardPlan:
    """What render_color needs: the cube without the match and the spatial weight."""
    guard: ContentGuard
    base_cube: np.ndarray
    weight: object | None        # PIL 'F' image at working size, or None

    def mix(self, source, looked, base, weight_rows):
        """source/looked/base: float RGB rows; weight_rows: spatial weight rows or None."""
        s = self.guard.strength
        if s < 1:
            looked = base + (looked - base) * s
        w = np.zeros(looked.shape[:-1], np.float32) if weight_rows is None else weight_rows.astype(np.float32)
        if self.guard.colour:
            w = w + colour_weight(source, self.guard)
        w = np.clip(w, 0, 1)
        selected = w > 0
        if not selected.any():
            return looked
        out = looked.copy()
        la, lb = rgb_to_lab(np.clip(looked[selected], 0, 1)), rgb_to_lab(np.clip(base[selected], 0, 1))
        mix = la.copy()
        mix[:, 1:] += (lb[:, 1:] - la[:, 1:]) * w[selected][:, None]    # chroma back; lightness kept
        out[selected] = lab_to_rgb(mix)
        return out


def plan(image, guard, base_cube):
    from PIL import Image
    weight = spatial_weight(image, guard)
    return GuardPlan(guard, base_cube, None if weight is None else Image.fromarray(weight, 'F'))


TEXT = {
    'mode': '柔和風格建議（保留內容）',
    'explain': '單張不同場景的參考只能做柔和的風格建議，會保留人物、衣物、天空等原有顏色。'
               '要精準追色，請用同一張照片的參考或多張參考。',
    'missing': '缺少分割模型（{names}），只套用整體強度與色彩類保護。',
}
