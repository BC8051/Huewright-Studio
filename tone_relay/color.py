"""Reference fitting and reusable 3D color transforms."""
from concurrent.futures import ThreadPoolExecutor
import os
from dataclasses import dataclass, field, replace
from colorsys import hsv_to_rgb
from typing import NamedTuple, TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image

from .curves import Curves, IDENTITY, Levels, evaluate_curve, evaluate_levels

if TYPE_CHECKING:
    from .scene_match import SceneStyle
    from .lut_input import CubeLook

LMS = np.array([
    [0.4122214708, 0.5363325363, 0.0514459929],
    [0.2119034982, 0.6806995451, 0.1073969566],
    [0.0883024619, 0.2817188376, 0.6299787005],
], dtype=np.float32)
LAB = np.array([
    [0.2104542553, 0.7936177850, -0.0040720468],
    [1.9779984951, -2.4285922050, 0.4505937099],
    [0.0259040371, 0.7827717662, -0.8086757660],
], dtype=np.float32)
LMS_INV = np.array([
    [4.076742, -3.307712, 0.23096998],
    [-1.2684381, 2.6097577, -0.3413194],
    [-0.0041960552, -0.7034187, 1.7076147],
], dtype=np.float32)
LAB_INV = np.array([
    [1., 0.39633778, 0.21580376],
    [1., -0.105561346, -0.06385417],
    [1., -0.089484185, -1.2914855],
], dtype=np.float32)
QUANTILES = np.array([0.02, 0.06, 0.15, 0.25, 0.38, 0.52, 0.67, 0.79, 0.89, 0.96, 0.99])
HUE_CENTERS = (29, 53, 100, 142, 199, 263, 303, 340)
# The largest lightness move a cross-scene match may ask for (scene_match.TONE_LIMIT, with room for its smoothing).
# It was .082 while the tone curve was held to a fraction of that; a fit beyond the bound is refused as a fault.
SCENE_TONE_BOUND = .30
SCENE_CHROMA_BOUND = .40      # .24 until a reference without colours could take the colour away (x 0.30 of .32)

def channel_min(rgb):
    """rgb.min(axis=-1) for three channels: the same values, about ten times faster (NumPy reduces a length-3
    axis one pixel at a time)."""
    return np.minimum(np.minimum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])


def channel_max(rgb):
    """rgb.max(axis=-1) for three channels (see channel_min)."""
    return np.maximum(np.maximum(rgb[..., 0], rgb[..., 1]), rgb[..., 2])


def srgb_to_linear(rgb):
    rgb = np.asarray(rgb, dtype=np.float32)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((np.maximum(rgb, 0) + 0.055) / 1.055) ** 2.4)

def linear_to_srgb(rgb):
    rgb = np.asarray(rgb, dtype=np.float32)
    return np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * np.maximum(rgb, 0) ** (1 / 2.4) - 0.055)

def transform_channels(values, matrix):
    return np.einsum('...j,ij->...i', values, matrix)

def linear_to_lab(linear):
    return transform_channels(np.cbrt(transform_channels(linear, LMS)), LAB)

def rgb_to_lab(rgb):
    return linear_to_lab(srgb_to_linear(rgb))

def lab_to_linear(lab):
    return transform_channels(transform_channels(lab, LAB_INV) ** 3, LMS_INV)

GAMUT_MARGIN = 1e-4     # linear light; 1e-4 is a third of an 8-bit step at black and less everywhere else
# How far outside a colour that is brought into the range may stay: a millionth, as up to 2.8.0. With the margin
# above (2.8.1 used one number for both) the channel that is cut was off by a third of a level, but the other
# channels of a dark colour by several levels, and a curve after this step multiplied that (tests/test_gamut30.py).
GAMUT_INSIDE = 1e-6


def lab_to_rgb(lab):
    lab = np.array(lab, dtype=np.float32, copy=True)
    lab[..., 0] = np.clip(lab[..., 0], 0, 1)
    rgb = lab_to_linear(lab)
    # A colour on the surface of the display's range (a channel at 0 or 1) comes back from OKLab a few millionths
    # outside it in 32-bit arithmetic. With a margin of one millionth such a colour was taken for one out of range
    # and its chroma was searched for in nine halvings, which ends 0.2 % short: the channel that was 0 came out
    # at up to 4/255 (2.8.1: an edit that changes nothing changed the most saturated colours of a photo). The
    # margin is now wider than the arithmetic; what lies inside it is cut to the range at the end.
    outside = np.any((rgb < -GAMUT_MARGIN) | (rgb > 1 + GAMUT_MARGIN), axis=-1)
    if outside.any():
        work = lab[outside]
        chroma = work[:, 1:].copy()
        lo = np.zeros(len(work), dtype=np.float32)
        hi = np.ones(len(work), dtype=np.float32)
        for _ in range(9):
            mid = (hi + lo) * 0.5
            work[:, 1:] = chroma * mid[:, None]
            sample = lab_to_linear(work)
            valid = np.all((sample >= -GAMUT_INSIDE) & (sample <= 1 + GAMUT_INSIDE), axis=-1)
            lo = np.where(valid, mid, lo)
            hi = np.where(valid, hi, mid)
        work[:, 1:] = chroma * lo[:, None]
        rgb[outside] = lab_to_linear(work)
    return np.clip(linear_to_srgb(rgb), 0, 1)

def smoothstep(start, stop, value):
    t = np.clip((value - start) / (stop - start), 0, 1)
    return t * t * (3 - 2 * t)

def as_float(image):
    if image.dtype.kind == 'u':
        return image.astype(np.float32) / np.iinfo(image.dtype).max
    return np.asarray(image, dtype=np.float32)

def to_u16(image):
    return np.rint(np.clip(image, 0, 1) * 65535).astype(np.uint16)

def sample_pixels(image, chosen=None):
    if chosen is not None:
        places = np.flatnonzero(chosen)
        return rgb_to_lab(as_float(image.reshape(-1, 3)[places[::max(1, int(np.ceil(len(places) / 23000)))]]))
    stride = max(1, int(np.ceil(np.sqrt(image.shape[0] * image.shape[1] / 23000))))
    return rgb_to_lab(as_float(image[::stride, ::stride, :]).reshape(-1, 3))

def palette(image, n=6):
    lab = sample_pixels(image)
    if len(lab) == 0:
        return []
    lab = lab[::max(1, len(lab) // 4000)]
    centers = [np.median(lab, axis=0)]
    for _ in range(n - 1):
        mindist = np.min(((lab[:, None, :] - centers) ** 2).sum(axis=-1), axis=1)
        centers.append(lab[np.argmax(mindist)])
    centers = np.asarray(centers, dtype=np.float32)
    weights = np.array([1.0, 1.35, 1.35], dtype=np.float32)
    for _ in range(7):
        assignment = ((((lab[:, None, :] - centers) * weights) ** 2).sum(axis=-1)).argmin(axis=1)
        for index in range(n):
            cluster = lab[assignment == index]
            if len(cluster):
                centers[index] = np.mean(cluster, axis=0)
    return np.rint(lab_to_rgb(centers[np.argsort(centers[:, 0])]) * 255).astype(np.uint8).tolist()

def _spread(points):
    center = np.median(points, axis=0)
    lo, hi = np.quantile(points, [0.05, 0.95], axis=0)
    centered = np.clip(points, lo, hi) - center
    covariance = np.einsum('ni,nj->ij', centered, centered) / len(centered) + np.eye(2) * 0.00025
    return center, covariance

def _symmetric_eigen(matrix):
    success, values, row_vectors = cv2.eigen(matrix)
    if not success:
        raise ValueError('無法估計這組照片的色彩分佈。')
    return values.ravel(), row_vectors.T

def _root(matrix, power):
    values, vectors = _symmetric_eigen(matrix)
    return np.einsum('ik,jk,k->ij', vectors, vectors, np.maximum(values, 1e-8) ** power)

@dataclass(frozen=True)
class Match:
    luminance: np.ndarray | None = None
    chroma: np.ndarray | None = None
    coefficients: np.ndarray | None = None
    support: tuple[np.ndarray, np.ndarray] | None = None
    scene: "SceneStyle | None" = None
    lut: "CubeLook | None" = None
    # 3.3: the same reference fitted for the parts of the person the photo shows, as match_region.PartFit; None: not
    # fitted for parts. The fields above are always the match of the whole photo.
    parts: tuple | None = None

    def desired(self, lab):
        if self.scene is not None:
            return self.scene.desired(lab)
        if self.coefficients is not None:
            delta = transform_channels(_features(lab), self.coefficients.T)
            low, high = self.support
            distance = np.linalg.norm(np.maximum(0, np.maximum(low - lab, lab - high)), axis=1)
            weight = 0.25 + 0.75 * np.exp(-distance / 0.18)
            return lab + np.clip(delta, [-0.30, -0.15, -0.15], [0.30, 0.15, 0.15]) * weight[:, None]

        light = lab[:, 0]
        x, y = self.luminance
        desired_light = np.interp(light, x, y)
        values = np.stack([np.interp(light, self.chroma[:, 0], channel)
                           for channel in self.chroma[:, 1:].T], axis=1)
        center = values[:, :2]
        shift = values[:, 2:4]
        transform = values[:, 4:].reshape(-1, 2, 2)
        chroma = lab[:, 1:] + shift + np.einsum('nij,nj->ni', transform, lab[:, 1:] - center)
        return np.column_stack((desired_light, chroma))

class Reach(NamedTuple):
    """How far 'distribution' may move the colours of one part of the person (match_region.py)."""
    light: float = 1.               # in the limits for a whole photo
    colour: float = 1.
    slope: float | None = None      # the most the contrast may grow
    drift: float | None = None      # the most the shift of the colour may change from one lightness to another

def _held(places, values, limit):
    """`values` (rows) at `places`, changing by at most `limit` a unit between neighbours: from the middle one outward."""
    held = np.array(values, dtype=np.float64)
    middle = len(held) // 2
    for step in (1, -1):
        for i in range(middle + step, len(held) if step > 0 else -1, step):
            change = held[i] - held[i - step]
            size = float(np.linalg.norm(change))
            held[i] = held[i - step] + change * min(1., limit * abs(places[i] - places[i - step]) / max(size, 1e-9))
    return held

class Colours(NamedTuple):
    """All that 'distribution' takes from a reference: how light its pixels are and which colours the darker and the lighter ones
    have. No pixel and no place of one: a photo cannot be made from it again (colour_template.py)."""
    light: np.ndarray       # the lightness at QUANTILES
    centres: np.ndarray     # (5, 2): the median a, b of the pixels round each of the TONES
    spreads: np.ndarray     # (5, 2, 2): and how far they vary round it

    @classmethod
    def of(cls, lab):
        spreads = [_spread(_near(lab, q)) for q in TONES]
        return cls(np.quantile(lab[:, 0], QUANTILES), *(np.array(item) for item in zip(*spreads)))


TONES = (0.12, 0.32, 0.52, 0.72, 0.90)

def _near(lab, q):
    """The a, b of the pixels about as light as the share `q` of them."""
    lo, hi = np.quantile(lab[:, 0], [max(0, q - 0.18), min(1, q + 0.18)])
    return lab[(lab[:, 0] >= lo) & (lab[:, 0] <= hi), 1:]

def _fit_distribution(source, reference, chosen=(None, None), reach=Reach()):
    """`reference`: an image, or the `Colours` of one."""
    a = sample_pixels(source, chosen[0])
    b = reference if isinstance(reference, Colours) else Colours.of(sample_pixels(reference, chosen[1]))
    qa, qb = np.quantile(a[:, 0], QUANTILES), b.light
    x = np.r_[0., qa, 1.]
    y = np.r_[0., qa + np.clip(qb - qa, -0.31 * reach.light, 0.31 * reach.light) * 0.85, 1.]
    # Keep a continuous monotone ramp through flat or single-color inputs.
    x, indices = np.unique(x, return_index=True)
    y = np.maximum.accumulate(y[indices])
    y = np.clip(y, 0, 1)
    y[-1] = 1.
    if reach.slope is not None and len(x) > 2:
        y[1:-1] = np.clip(_held(x[1:-1], y[1:-1, None], reach.slope)[:, 0], 0, 1)
    rows = []
    for q, mid, bc, cov_b in zip(TONES, np.quantile(a[:, 0], TONES), b.centres, b.spreads):
        ac, cov_a = _spread(_near(a, q))
        ar = _root(cov_a, 0.5)
        ai = _root(cov_a, -0.5)
        mapping = np.einsum('ij,jk,kl->il', ai, _root(np.einsum('ij,jk,kl->il', ar, cov_b, ar), 0.5), ai)
        eig, axes = _symmetric_eigen(mapping)
        transform = np.einsum('ik,jk,k->ij', axes, axes, np.clip(eig, 0.35, 1.8) - 1.) * 0.63
        rows.append(np.r_[mid, ac, np.clip(bc - ac, -0.10 * reach.colour, 0.10 * reach.colour) * 0.83, transform.ravel()])
    rows = np.asarray(rows)
    _, unique = np.unique(rows[:, 0], return_index=True)
    if reach.drift is not None:
        rows[:, 3:5] = _held(rows[:, 0], rows[:, 3:5], reach.drift)
    return Match(luminance=np.vstack((x, y)), chroma=rows[unique])

def _features(lab):
    l, a, b = (lab * [1.0, 3.6, 3.6]).T
    l = l - 0.5
    return np.column_stack((np.ones_like(l), l, a, b, l*l, a*a, b*b, l*a, l*b, a*b))

def _paired_lab(image, size):
    rgb = as_float(image)
    planes = [np.asarray(Image.fromarray(np.ascontiguousarray(rgb[..., i])).resize(size, Image.Resampling.BOX))
              for i in range(3)]
    return rgb_to_lab(np.stack(planes, axis=-1).reshape(-1, 3))

def _fit_aligned(source, reference, chosen=(None, None)):
    h, w = source.shape[:2]
    rh, rw = reference.shape[:2]
    if abs((w / h) / (rw / rh) - 1) > 0.028:
        raise ValueError('同構圖模式需要相同的裁切比例。請對齊照片或改用色彩分佈。')
    size = (min(w, 140), min(h, 140))
    a, b = _paired_lab(source, size), _paired_lab(reference, size)
    a_light, b_light = a[:, 0], b[:, 0]
    a_std, b_std = np.std(a_light), np.std(b_light)
    if a_std > 0.035 and b_std > 0.035:
        correlation = np.mean((a_light - a_light.mean()) * (b_light - b_light.mean())) / (a_std * b_std)
        if correlation < 0.64:
            raise ValueError('兩張圖的構圖未對齊。請使用色彩分佈模式。')
    if chosen[0] is not None:
        # One part only: the places it covers in both (the check above was of the whole photo).
        own = np.minimum(*(cv2.resize(mask.astype(np.float32), size, interpolation=cv2.INTER_AREA).ravel()
                           for mask in chosen)) > .9
        a, b = a[own], b[own]
        if len(a) < 40:
            raise ValueError('無法擬合這組照片的像素對應。')
    return fit_pairs(a, b)

def fit_pairs(a, b):
    """The Match that takes each colour `a` as near as a smooth change can to the colour `b` it is paired with (OKLab)."""
    features = _features(a)
    y = b - a
    weights = np.ones(len(a))
    penalty = np.diag([0.00002, 0.00012, 0.001, 0.001, 0.002, 0.003, 0.003, 0.003, 0.003, 0.003])
    for _ in range(4):
        weighted = features.T * weights
        equation = np.einsum('in,nj->ij', weighted, features) + len(a) * penalty
        right = np.einsum('in,nj->ij', weighted, y)
        success, coeff = cv2.solve(equation, right, flags=cv2.DECOMP_CHOLESKY)
        if not success:
            raise ValueError('無法擬合這組照片的像素對應。')
        residual = np.linalg.norm(transform_channels(features, coeff.T) - y, axis=1)
        weights = np.minimum(1., max(0.025, 1.9 * float(np.median(residual))) / np.maximum(residual, 1e-8))
    return Match(coefficients=coeff, support=tuple(np.quantile(a, [0.005, 0.995], axis=0)))

def fit_match(source, reference, mode='distribution', chosen=(None, None), reach=Reach()):
    """`chosen`: which pixels of the photo and of the reference to fit from (boolean, of their sizes), for one part of
    the person (match_region.py; not in 'scene', which moves a part too little to see). `reach`: the limits
    of 'distribution', the usual ones unless given."""
    if mode == 'scene':
        from .scene_match import match_scene
        return Match(scene=match_scene(source, reference))
    if mode == 'aligned':
        return _fit_aligned(source, reference, chosen)
    return _fit_distribution(source, reference, chosen, reach)

@dataclass(frozen=True)
class GradeWheel:
    hue: float = 0.
    saturation: float = 0.
    luminance: float = 0.

@dataclass(frozen=True)
class PointColor:
    hue: float
    chroma: float
    luminance: float
    swatch: tuple[int, int, int]
    hue_range: float = 35.
    chroma_range: float = .12
    luminance_range: float = .24
    hue_shift: float = 0.
    saturation_shift: float = 0.
    luminance_shift: float = 0.

    @property
    def active(self):
        return bool(self.hue_shift or self.saturation_shift or self.luminance_shift)

    @classmethod
    def sample(cls, rgb):
        rgb = np.asarray(rgb, dtype=np.float32).clip(0, 1)
        luma, a, b = rgb_to_lab(rgb)
        return cls(float(np.degrees(np.arctan2(b, a)) % 360), float(np.hypot(a, b)),
                   float(luma), tuple(np.rint(rgb * 255).astype(int)))

@dataclass(frozen=True)
class Color:
    exposure: float = 0.
    contrast: float = 0.
    highlights: float = 0.
    shadows: float = 0.
    warmth: float = 0.
    tint: float = 0.
    saturation: float = 0.
    vibrance: float = 0.
    hsl: tuple = field(default_factory=lambda: ((0., 0., 0.),) * len(HUE_CENTERS))
    whites: float = 0.
    blacks: float = 0.
    neutral_balance: tuple[float, float, float] = (1., 1., 1.)
    curves: Curves = Curves()
    levels: tuple[Levels, ...] = (Levels(),) * 5
    wheels: tuple[GradeWheel, ...] = (GradeWheel(),) * 4
    blending: float = .5
    balance: float = 0.
    points: tuple[PointColor, ...] = ()

def exposure_luminance(lightness, gain, knee=.62):
    """Roll positive exposure into a monotone shoulder with a fixed white point."""
    boosted = lightness * gain
    shoulder = np.maximum(boosted - knee, 0.)
    compression = (np.maximum(gain, 1.) - 1.) / ((1. - knee) * (np.maximum(gain, 1.) - knee))
    return boosted - shoulder + shoulder / (1. + compression * shoulder)

def neutral_balance(sample):
    # (the floor first: with it only under the division, a dark grey gave three equal factors below 1 and the
    # whole photo went darker, by up to a quarter, for a pick that has no cast to take out)
    linear = np.maximum(srgb_to_linear(sample), .006)
    neutral = linear @ np.array([.2126, .7152, .0722], dtype=np.float32)
    return tuple(float(value) for value in np.clip(neutral / linear, .32, 3.15))

def point_color_mask(lab, point):
    lightness, a, b = np.moveaxis(lab, -1, 0)
    chroma = np.hypot(a, b)
    if point.chroma < .026:
        hue_weight = 1 - smoothstep(.023, .067, chroma)
    else:
        hue = np.degrees(np.arctan2(b, a))
        distance = np.abs((hue - point.hue + 180.) % 360. - 180.)
        hue_weight = (1 - smoothstep(point.hue_range * .45, point.hue_range, distance))
        hue_weight *= smoothstep(.015, .043, chroma)
    saturation_weight = 1 - smoothstep(point.chroma_range * .42, point.chroma_range,
                                        np.abs(chroma - point.chroma))
    lightness_weight = 1 - smoothstep(point.luminance_range * .43, point.luminance_range,
                                       np.abs(lightness - point.luminance))
    return hue_weight * saturation_weight * lightness_weight

def _grade_wheels(lab, fine):
    if not any(wheel.saturation or wheel.luminance for wheel in fine.wheels):
        return
    lightness = lab[:, 0].copy()
    center = lightness - fine.balance * .18
    blend = fine.blending * .17
    shadow = 1 - smoothstep(.47 - blend, .53 + blend, center)
    highlight = smoothstep(.64 - blend, .70 + blend, center)
    middle = (1 - shadow) * (1 - highlight)
    weights = np.stack((shadow, middle, highlight), axis=1)
    weights /= weights.sum(axis=1, keepdims=True)
    weights = (*weights.T, np.ones_like(lightness))
    envelope = np.maximum(0., np.sin(np.pi * lightness))
    for wheel, weight in zip(fine.wheels, weights):
        if wheel.saturation:
            _, a, b = rgb_to_lab(hsv_to_rgb((wheel.hue % 360) / 360, 1., 1.))
            strength = weight * envelope * wheel.saturation * .15 / np.hypot(a, b)
            lab[:, 1] += a * strength
            lab[:, 2] += b * strength
        lab[:, 0] += .21 * weight * wheel.luminance * envelope

def _point_colors(lab, original, points):
    angle = np.arctan2(lab[:, 2], lab[:, 1])
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    color_shift = np.zeros_like(lab[:, 0])
    for point in points:
        weight = point_color_mask(original, point)
        angle += weight * np.deg2rad(point.hue_shift)
        chroma *= np.maximum(0., 1 + weight * point.saturation_shift)
        color_shift += weight * point.luminance_shift
    lab[:, 0] += color_shift * .28 * np.maximum(0., np.sin(np.clip(lab[:, 0], 0, 1) * np.pi))
    lab[:, 1] = np.cos(angle) * chroma
    lab[:, 2] = np.sin(angle) * chroma

def build_cube(match=None, tone=0.65, chroma=0.85, protect=0.4, fine=None, size=None, *, film=None):
    if fine and fine.points:
        fine = replace(fine, points=tuple(point for point in fine.points if point.active))
    lut = match.lut if match is not None else None
    film_active = film is not None and film.active
    fine_active = fine is not None and fine != Color()
    match_active = match is not None and (tone or chroma)
    film_lut = film.look if film_active else None
    if (film_lut is not None and film.unmodified_table and film_lut.unit_range
            and size in (None, len(film_lut.table)) and not match_active and not fine_active):
        return film_lut.table
    if (not film_active and lut is not None and lut.unit_range and size in (None, len(lut.table))
            and tone == chroma == 1 and protect == 0 and not fine_active):
        return lut.table
    high_resolution = fine and (fine.curves != Curves() or any(level != Levels() for level in fine.levels)
                                or fine.points)
    divisions = 64 if high_resolution else 33
    size = size or max(divisions, len(lut.table) if lut is not None else 0,
                       len(film_lut.table) if film_lut is not None else 0)
    axis = np.linspace(0, 1, size, dtype=np.float32)
    rgb = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), axis=-1)
    if not (match_active or fine_active or film_active):
        return rgb
    flat = rgb.reshape(-1, 3)

    def points(chunk):
        return _cube_points(chunk, match, lut, tone, chroma, protect, film, fine,
                            match_active, film_active, fine_active)
    return _map_points(flat, points).reshape(rgb.shape)


_CUBE_CHUNK = 16384          # lattice points per task; a multiple of 64 keeps SIMD blocks aligned with one pass
_cube_pool = None


def _map_points(flat, evaluate):
    """evaluate() over fixed-size runs of lattice points, on a small thread pool when there are several.

    Every stage of the colour pipeline acts on one colour at a time, so the result equals one pass over the
    whole lattice (tests/test_smooth_drag241.py compares them bit for bit); the fixed run length makes it
    independent of the number of threads. A 64-division cube during a curve drag drops from one core to all."""
    global _cube_pool
    count = len(flat)
    if count <= _CUBE_CHUNK:
        return evaluate(flat)
    spans = [(i, min(count, i + _CUBE_CHUNK)) for i in range(0, count, _CUBE_CHUNK)]
    workers = min(8, os.cpu_count() or 1)
    if workers <= 1:
        parts = [evaluate(flat[a:b]) for a, b in spans]
    else:
        if _cube_pool is None:
            _cube_pool = ThreadPoolExecutor(workers, thread_name_prefix='cube')
        parts = list(_cube_pool.map(lambda span: evaluate(flat[span[0]:span[1]]), spans))
    return np.concatenate(parts, axis=0)


def _cube_points(flat, match, lut, tone, chroma, protect, film, fine, match_active, film_active, fine_active):
    """The colour pipeline of build_cube for an (N, 3) run of sRGB lattice points."""
    lab = rgb_to_lab(flat)
    source_colors = lab.copy() if fine and fine.points else None
    if match_active:
        desired = rgb_to_lab(lut.transform(flat)) if lut is not None else match.desired(lab)
        delta = desired - lab
        if not np.isfinite(delta).all():
            raise ValueError('追色計算產生無效色彩。')
        if match.scene is not None and (abs(delta[:, 0]).max() > SCENE_TONE_BOUND
                                        or abs(delta[:, 1:]).max() > SCENE_CHROMA_BOUND):
            raise ValueError('跨場景追色超出安全色調範圍。')
        l, a, b = lab.T
        hue = np.degrees(np.arctan2(b, a))
        c = np.hypot(a, b)
        skin = np.exp(-((hue - 48) / 27) ** 2) * smoothstep(.025, .075, c)
        skin *= 1 - smoothstep(.15, .24, c)
        skin *= smoothstep(.28, .48, l) * (1 - smoothstep(.86, .97, l))
        lab[:, 0] += delta[:, 0] * tone
        lab[:, 1:] += delta[:, 1:] * (chroma * (1 - protect * skin[:, None]))
    if film_active:
        mapped = film.transform(lab_to_rgb(lab) if match_active else flat)
        if not fine_active:
            return mapped
        lab = rgb_to_lab(mapped)
    if fine is not None:
        if fine.neutral_balance != (1., 1., 1.):
            correction = np.asarray(fine.neutral_balance, dtype=np.float32)
            lab = linear_to_lab(lab_to_linear(lab) * correction)
        l, a, b = lab.T
        if fine.exposure:
            gain = 2 ** (fine.exposure / 3)
            lifted = exposure_luminance(l, gain)
            ratio = np.divide(lifted, l, out=np.full_like(l, gain), where=l > 1e-6)
            lab *= ratio[:, None]
        l[:] += fine.contrast * 0.78 * (l - .5) * (4 * l * (1 - l))
        l[:] += fine.highlights * .24 * smoothstep(.38, .88, l) * (1 - np.clip(l, 0, 1))
        l[:] += fine.shadows * .23 * (1 - smoothstep(.18, .70, l)) * np.clip(l, 0, 1)
        l[:] += fine.whites * .15 * smoothstep(.53, .99, l)
        l[:] += fine.blacks * .14 * (1 - smoothstep(.02, .49, l))
        l[:] = np.clip(l, 0, 1)
        middle = np.sin(l * np.pi)
        a[:] += (fine.warmth * .017 + fine.tint * .063) * middle
        b[:] += (fine.warmth * .073 - fine.tint * .013) * middle
        c = np.hypot(a, b)
        scale = np.maximum(0., 1. + fine.saturation + fine.vibrance * .64 * (1 - smoothstep(.025, .23, c)))
        a[:] *= scale
        b[:] *= scale
        if any(any(group) for group in fine.hsl):
            angle = np.arctan2(b, a)
            hue = np.degrees(angle) % 360
            distance = (hue[:, None] - HUE_CENTERS + 180) % 360 - 180
            weights = np.exp(-(distance / 29) ** 2)
            weights /= weights.sum(axis=1, keepdims=True)
            adjustments = transform_channels(weights, np.asarray(fine.hsl, dtype=np.float32).T)
            c = np.hypot(a, b)
            strength = smoothstep(.016, .080, c)
            angle = angle + adjustments[:, 0] * strength * (np.pi / 3)
            c *= np.maximum(0, 1 + adjustments[:, 1] * strength)
            a[:], b[:] = np.cos(angle) * c, np.sin(angle) * c
            l[:] += adjustments[:, 2] * strength * middle * .29
        _grade_wheels(lab, fine)
        if fine.points:
            _point_colors(lab, source_colors, fine.points)
        l[:] = evaluate_levels(fine.levels[0], l)
        if fine.curves.luma != IDENTITY:
            # OKLab lightness is mapped before conversion to display RGB.
            l[:] = evaluate_curve(fine.curves.luma, l)
    result = lab_to_rgb(lab)
    if fine is not None:
        result = evaluate_levels(fine.levels[1], result)
        result = evaluate_curve(fine.curves.rgb, result)
        for index, (curve, levels) in enumerate(zip(
                (fine.curves.red, fine.curves.green, fine.curves.blue), fine.levels[2:])):
            result[:, index] = evaluate_curve(curve, evaluate_levels(levels, result[:, index]))
    if not np.isfinite(result).all():
        raise ValueError('調色計算產生無效色彩。')
    return result


def apply_cube(image, cube):
    if getattr(image, 'dtype', None) == np.uint16:
        # Same float32 result from the native core (self-tested against the code below when it loads).
        from . import color_native
        mapped = color_native.lut(image, cube, 'float')
        if mapped is not None:
            return mapped
    return _apply_cube(image, cube)


def _apply_cube(image, cube):
    """The NumPy lookup. It lives beside the native core, whose self test must not need this module."""
    from . import color_native
    return color_native.reference_lookup(image, cube)
