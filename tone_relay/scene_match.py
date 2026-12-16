"""Conservative reference matching from shared neutral and hue neighborhoods."""
from dataclasses import dataclass

import cv2
import numpy as np

from .color import (HUE_CENTERS, as_float, lab_to_linear, linear_to_lab, rgb_to_lab,
                    smoothstep, transform_channels)

# Linear sRGB → XYZ → Bradford cone responses. This is chromatic
# adaptation of RGB tristimulus values, not a reconstruction of spectra.
XYZ = np.array([
    [.4124564, .3575761, .1804375],
    [.2126729, .7151522, .0721750],
    [.0193339, .1191920, .9503041],
], dtype=np.float32)
# Fixed product of the Bradford and sRGB-to-XYZ matrices and its inverse.
TO_CONES = np.array([
    [0.4227253, 0.49134535, 0.027357934],
    [0.05569979, 0.961534, 0.023183824],
    [0.021382645, 0.08764187, 0.98050815],
], dtype=np.float32)
FROM_CONES = np.array([
    [2.5380447, -1.2932771, -0.04023684],
    [-0.14600411, 1.1166483, -0.022329044],
    [-0.04229851, -0.071607225, 1.0227526],
], dtype=np.float32)
LEVELS = np.array([.23, .36, .49, .62, .75, .88], dtype=np.float32)
HIST_EDGES = np.linspace(0, 1, 25)
TONE_QUANTILES = [.04, .14, .30, .50, .70, .86, .96]

def angle_dist(hue, center):
    return (hue - center + 180) % 360 - 180

def _polar(lab):
    a, b = lab[:, 1:].T
    return np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360

def _log_cones(lab):
    response = np.maximum(transform_channels(lab_to_linear(lab), TO_CONES), 1.e-6)
    chroma = np.log(response)
    return chroma - chroma.mean(axis=1, keepdims=True)

@dataclass(frozen=True)
class SceneSample:
    neutral_log: np.ndarray
    neutral_trust: np.ndarray
    hues: np.ndarray
    histogram: np.ndarray
    tone: np.ndarray
    tone_reliability: float = 1.


@dataclass(frozen=True)
class ReferenceGroup:
    sample: SceneSample
    image: np.ndarray
    # Source files and weights, kept for the same-scene route (which needs full frames).
    paths: tuple = ()
    weights: tuple = ()


def _consensus_weights(values, weights, radius):
    """Use a weighted median start and a bounded influence per reference."""
    valid = weights > 0
    if np.count_nonzero(valid) < 2:
        return weights
    selected = values[valid]
    mass = weights[valid]
    center = []
    for coordinate in selected.T:
        order = np.argsort(coordinate, kind='stable')
        cumulative = np.cumsum(mass[order])
        half = .5 * cumulative[-1]
        middle = np.searchsorted(cumulative, half)
        value = coordinate[order[middle]]
        if middle + 1 < len(order) and np.isclose(cumulative[middle], half, rtol=1.e-12, atol=0):
            value = .5 * (value + coordinate[order[middle + 1]])
        center.append(value)
    separation = np.linalg.norm((values - center) / np.asarray(radius), axis=1)
    # Keep some influence for a low-weight competing edit. Retained mass also
    # measures agreement, so a split reference set supplies weaker evidence.
    return weights / np.maximum(1., separation)**2


def combine_scenes(samples, weights):
    weights = np.asarray(weights, dtype=np.float64)
    if (weights.shape != (len(samples),) or not len(samples) or not np.isfinite(weights).all()
            or weights.min() < 0 or weights.max() <= 0):
        raise ValueError('請提供有效的參考照片權重')
    positive = weights > 0
    samples = tuple(sample for sample, include in zip(samples, positive) if include)
    if len(samples) == 1:
        return samples[0]
    weights = weights[positive] / weights.max()
    weights /= weights.sum()

    neutral = np.stack([sample.neutral_log for sample in samples])
    trust = np.stack([sample.neutral_trust for sample in samples]) * weights[:, None]
    neutral_center = np.zeros_like(neutral[0])
    for band in range(len(LEVELS)):
        trust[:, band] = _consensus_weights(neutral[:, band], trust[:, band], .065)
        if trust[:, band].sum() > 0:
            neutral_center[band] = np.average(neutral[:, band], axis=0, weights=trust[:, band])

    hue = np.stack([sample.hues for sample in samples])
    hues = np.zeros_like(hue[0])
    for band in range(len(HUE_CENTERS)):
        colors = hue[:, band, :3]
        support = _consensus_weights(colors, hue[:, band, 3] * weights, (12., .065, .16))
        if support.sum() > 0:
            hues[band, :3] = np.average(colors, axis=0, weights=support)
            hues[band, 3] = support.sum()

    tones = np.stack([sample.tone for sample in samples])
    exposure_weights = _consensus_weights(tones, weights, .29)
    histogram = np.average(np.stack([sample.histogram for sample in samples]), axis=0,
                           weights=exposure_weights)
    tone = np.average(tones, axis=0, weights=exposure_weights)
    reliability = float(np.dot(exposure_weights, [sample.tone_reliability for sample in samples]))
    return SceneSample(neutral_center, trust.sum(axis=0), hues, histogram, tone, reliability)

def sample_scene(image):
    image = np.asarray(image)
    if image.ndim != 3 or image.shape[-1] != 3 or not image.size:
        raise ValueError('無法估計這組照片的色彩分佈。')
    height, width = image.shape[:2]
    limit = 28000
    if height * width > limit:
        # Anti-alias the analysis image before pooling tile statistics. A
        # periodic textile should not depend on the origin of a stride grid.
        scale = np.sqrt(limit / (height * width))
        width = max(1, min(limit, int(width * scale)))
        height = max(1, min(limit // width, int(height * scale)))
        if image.dtype not in (np.uint8, np.uint16, np.float32, np.float64):
            image = as_float(image)
        if image.dtype.kind == 'f' and not np.isfinite(image).all():
            raise ValueError('追色計算產生無效色彩。')
        image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    rgb = as_float(image)
    if not np.isfinite(rgb).all():
        raise ValueError('追色計算產生無效色彩。')
    pixels = rgb_to_lab(np.clip(rgb, 0, 1)).reshape(-1, 3)
    tiles_y = (np.arange(height) * 6) // height
    tiles_x = (np.arange(width) * 6) // width
    tile = (tiles_y[:, None] * 6 + tiles_x[None, :]).ravel()
    light = pixels[:, 0]
    chroma, hue = _polar(pixels)
    neutral = np.zeros((len(LEVELS), 3), dtype=np.float32)
    trust = np.zeros(len(LEVELS), dtype=np.float32)
    for index, level in enumerate(LEVELS):
        in_band = (np.abs(light - level) < .100) & (chroma < .072)
        counts = np.bincount(tile[in_band], minlength=36)
        regions = np.flatnonzero(counts >= 6)
        if len(regions) < 2 or counts.sum() < 28:
            continue
        samples = []
        for region in regions:
            candidates = np.flatnonzero(in_band & (tile == region))
            chosen = candidates[chroma[candidates] <= np.quantile(chroma[candidates], .58)]
            samples.append(np.median(pixels[chosen], axis=0))
        samples = np.asarray(samples)
        strength = .08 + .92*(1-smoothstep(.012, .064, np.linalg.norm(samples[:, 1:], axis=1)))
        center = np.average(samples, axis=0, weights=strength)
        for _ in range(3):
            residual = np.linalg.norm(samples[:, 1:] - center[None, 1:], axis=1)
            weights = strength * np.minimum(1., .019 / np.maximum(residual, .001))
            center = np.average(samples, axis=0, weights=weights)
        spread = np.average(residual, weights=weights)
        neutral[index] = _log_cones(center[None, :])[0]
        support = float(smoothstep(.002, .016, counts.sum() / len(pixels)))
        support *= float(.30 + .70 * smoothstep(1, 9, len(regions)))
        consistency = 1 - float(smoothstep(.010, .040, spread))
        near_neutral = 1 - float(smoothstep(.030, .063, np.hypot(*center[1:])))
        trust[index] = support * consistency * near_neutral

    groups = np.zeros((len(HUE_CENTERS), 4), np.float32)
    for index, center in enumerate(HUE_CENTERS):
        delta = angle_dist(hue, center)
        keep = (np.abs(delta) < 22) & (chroma >= .060) & (light > .22) & (light < .90)
        count = int(keep.sum())
        if count >= 32:
            density = np.bincount(tile[keep], minlength=36)
            weights = 1 / np.sqrt(density[tile[keep]])
            order = np.argsort(delta[keep])
            cumulative = np.cumsum(weights[order])
            center_delta = delta[keep][order[np.searchsorted(cumulative, cumulative[-1]*.5)]]
            spread = (density > 3).sum()
            support = min(1., count / (len(pixels)*.022)) * (.42 + .58*smoothstep(1, 12, spread))
            groups[index] = (center_delta, np.average(chroma[keep], weights=weights),
                             np.average(light[keep], weights=weights), support)
    counts = np.histogram(light.clip(0, 1), HIST_EDGES)[0]
    return SceneSample(neutral, trust, groups, counts / max(1, counts.sum()),
                       np.quantile(light, TONE_QUANTILES))

@dataclass(frozen=True)
class SceneStyle:
    gains: np.ndarray
    hue_adjustments: np.ndarray
    light_x: np.ndarray
    light_y: np.ndarray
    confidence: float
    chroma_falloff: float = .68

    def desired(self, lab):
        light = lab[:, 0]
        chroma, hue = _polar(lab)
        low = smoothstep(.10, .35, light)
        high = 1 - .65 * smoothstep(.87, 1., light)
        chroma_weight = 1 - self.chroma_falloff * smoothstep(.055, .23, chroma)
        cone_gain = np.column_stack([
            np.interp(light, LEVELS, values) for values in self.gains.T
        ]).astype(np.float32)
        scale = np.exp(cone_gain * (low * high * chroma_weight)[:, None])
        linear = lab_to_linear(lab)
        adapted = transform_channels(transform_channels(linear, TO_CONES) * scale, FROM_CONES)
        luminance = np.sum(linear * XYZ[1], axis=1)
        luminance_after = np.sum(adapted * XYZ[1], axis=1)
        adapted *= (luminance / np.maximum(luminance_after, 1.e-7))[:, None]
        result = linear_to_lab(adapted)

        distance = angle_dist(hue[:, None], np.array(HUE_CENTERS))
        weights = np.exp(-np.square(distance / 25.0))
        weights /= weights.sum(axis=1, keepdims=True)
        adjustment = transform_channels(weights, self.hue_adjustments.T) * smoothstep(.025, .08, chroma)[:, None]
        delta_angle = np.radians(adjustment[:, 0])
        cosine, sine = np.cos(delta_angle), np.sin(delta_angle)
        a, b = result[:, 1], result[:, 2]
        scale = np.exp(adjustment[:, 1])
        out_a = (a * cosine - b * sine) * scale
        out_b = (b * cosine + a * sine) * scale
        tone = np.interp(light, self.light_x, self.light_y)
        return np.column_stack((tone, out_a, out_b))

def _bounded_tone(source, target, trust):
    """Fit a smooth positive-slope ramp with black and white anchored."""
    knots = np.r_[0., np.clip(source, 0, 1), 1.]
    shift = np.r_[0., np.clip(target - source, -.062, .062) * trust * .56, 0.]
    knots, indices = np.unique(knots, return_index=True)
    shift = shift[indices]
    shift[-1] = 0.
    grid = np.linspace(0., 1., 65)
    delta = np.interp(grid, knots, shift)
    delta = np.convolve(np.pad(delta, 2, mode='edge'), [.0625, .25, .375, .25, .0625], mode='valid')
    delta -= (1 - grid) * delta[0] + grid * delta[-1]
    gradient = float(np.max(np.abs(np.diff(delta)))) / (grid[1] - grid[0])
    delta /= max(1., gradient / .28)
    return grid, grid + delta


def match_scene(source, reference):
    a = sample_scene(source)
    b = reference if isinstance(reference, SceneSample) else sample_scene(reference)
    # Only tones for which both photographs contain plausible neutral colors
    # contribute a white-point shift. Isolated matches have limited influence.
    trust = np.minimum(a.neutral_trust, b.neutral_trust)
    coverage = float(np.mean(trust))
    raw_gains = np.clip(b.neutral_log - a.neutral_log, -.29, .29)
    gain_scale = .61 + .39 * smoothstep(.07, .42, coverage)
    proximity = np.exp(-np.square((LEVELS[:, None] - LEVELS) / .17))
    support = np.sum(proximity * trust, axis=1)
    gains = transform_channels(proximity, (raw_gains * trust[:, None]).T) / np.maximum(support[:, None], .42)
    gains = (gains * gain_scale).astype(np.float32)

    same_hue = b.hues[:, 0] - a.hues[:, 0]
    same_light = np.abs(b.hues[:, 2] - a.hues[:, 2])
    tone_agreement = 1 - smoothstep(.055, .165, same_light)
    hue_agreement = 1 - smoothstep(9, 27, np.abs(same_hue))
    hue_trust = np.minimum(a.hues[:, 3], b.hues[:, 3]) * tone_agreement * hue_agreement
    chroma_ratio = np.log(np.maximum(.038, b.hues[:, 1]) / np.maximum(.038, a.hues[:, 1]))
    # A shared hue alone does not establish a shared material. Keep moderate
    # saturation edits and damp matches whose underlying colors differ greatly.
    hue_trust *= 1 - .84 * smoothstep(.35, 1.1, np.abs(chroma_ratio))
    hue_settings = np.column_stack((np.clip(same_hue, -10, 10) * .64,
                                    np.clip(chroma_ratio, -.29, .29) * .72)) * hue_trust[:, None]

    # Tone matching is restrained even for close histograms. The luminance
    # histogram of an unrelated scene is not an exposure target.
    overlap = np.minimum(a.histogram, b.histogram).sum()
    tone_trust = smoothstep(.60, .88, overlap) * (1 - smoothstep(.054, .148, abs(b.tone[3] - a.tone[3])))
    tone_trust *= .26 + .74*smoothstep(.03, .27, coverage + np.mean(hue_trust))
    tone_trust *= min(a.tone_reliability, b.tone_reliability)
    x, y = _bounded_tone(a.tone, b.tone, tone_trust)
    confidence = float(np.clip(coverage * .74 + np.mean(hue_trust) * .20 + tone_trust * .06, 0, 1))
    return SceneStyle(gains, hue_settings, x, y, confidence, chroma_falloff=.47)
