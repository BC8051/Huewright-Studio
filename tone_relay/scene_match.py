"""Conservative reference matching from shared neutral and hue neighborhoods."""
from dataclasses import dataclass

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


@dataclass(frozen=True)
class ReferenceGroup:
    sample: SceneSample
    image: np.ndarray


def combine_scenes(samples, weights):
    weights = np.asarray(weights, np.float32)
    if (not samples or len(samples) != len(weights) or not np.isfinite(weights).all()
            or weights.min() < 0 or weights.sum() <= 0):
        raise ValueError('請提供有效的參考照片權重')
    weights = weights / weights.sum()
    neutral = np.stack([sample.neutral_log for sample in samples])
    trust = np.stack([sample.neutral_trust for sample in samples]) * weights[:, None]
    center = (neutral * trust[..., None]).sum(axis=0) / np.maximum(trust.sum(axis=0)[..., None], 1.e-5)
    distance = np.linalg.norm(neutral - center, axis=2)
    trust *= np.minimum(1., .067 / np.maximum(distance, .001))
    neutral_center = (neutral * trust[..., None]).sum(axis=0) / np.maximum(trust.sum(axis=0)[..., None], 1.e-5)
    hue = np.stack([sample.hues for sample in samples])
    support = hue[..., 3] * weights[:, None]
    hues = np.column_stack(((hue[..., :3] * support[..., None]).sum(axis=0)
                            / np.maximum(support.sum(axis=0)[..., None], 1.e-5), support.sum(axis=0)))
    histogram = np.average(np.stack([sample.histogram for sample in samples]), axis=0, weights=weights)
    tone = np.average(np.stack([sample.tone for sample in samples]), axis=0, weights=weights)
    return SceneSample(neutral_center, trust.sum(axis=0), hues, histogram, tone)

def sample_scene(image):
    height, width = image.shape[:2]
    stride = max(1, int(np.ceil(np.sqrt(height * width / 28000))))
    pixels = rgb_to_lab(as_float(image[::stride, ::stride])).reshape(-1, 3)
    tiles_y = np.minimum(5, (np.arange(0, height, stride) * 6) // height)
    tiles_x = np.minimum(5, (np.arange(0, width, stride) * 6) // width)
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
    counts = np.histogram(light, HIST_EDGES)[0]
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
    hue_settings = np.column_stack((np.clip(same_hue, -10, 10) * .64,
                                    np.clip(chroma_ratio, -.29, .29) * .72)) * hue_trust[:, None]

    # Tone matching is restrained even for close histograms. The luminance
    # histogram of an unrelated scene is not an exposure target.
    overlap = np.minimum(a.histogram, b.histogram).sum()
    tone_trust = smoothstep(.60, .88, overlap) * (1 - smoothstep(.054, .148, abs(b.tone[3] - a.tone[3])))
    tone_trust *= .26 + .74*smoothstep(.03, .27, coverage + np.mean(hue_trust))
    x = np.r_[0, a.tone, 1.]
    y = np.r_[0, a.tone + np.clip(b.tone - a.tone, -.062, .062) * tone_trust * .56, 1.]
    x, indices = np.unique(x, return_index=True)
    y = np.maximum.accumulate(y[indices]).clip(0, 1)
    y[-1] = 1.
    confidence = float(np.clip(coverage * .74 + np.mean(hue_trust) * .20 + tone_trust * .06, 0, 1))
    return SceneStyle(gains, hue_settings, x, y, confidence, chroma_falloff=.47)
