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
# 2.8.1: the quantiles of the tone curve. The seven above stay for the agreement of several references; these
# reach to both ends, where a faded look shows (a black that is no longer black, a white that is no longer white).
TONE_RANGE = np.array([.005, .02, .06, .15, .30, .50, .70, .85, .94, .98, .995])
HUE_TONES = (.15, .5, .85)  # sample_scene: where the lightness of each hue is noted, for _tone_evidence
TONE_LIMIT = .16            # the largest move of a lightness at full strength (approached, never passed)
TONE_SLOPES = (.45, 1.9)    # the slopes the curve is built with
TONE_FLOOR = .40            # the slope it never falls below, also after an end was drawn into the range
TONE_TRUST = (.06, .125)    # mean distance of the tone quantiles: a look up to the first, another scene from the second
# The largest overall change of saturation, as a logarithm: less (to x 0.54) and more (to x 1.25). Taking colour
# away is what strong looks do; adding it is what a more colourful scene looks like, and it shows first on skin.
SATURATION_LIMIT = (.62, .22)
SKIN_MARGIN = .24           # a change of saturation up to this (x 0.79 to x 1.27) is not carried to skin hues
SATURATION_PLAIN = 1.2      # for a reference without colours (to x 0.30)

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
    # 2.8.1 (None in a sample made by hand in a test: the match then leaves tone range and saturation alone).
    tone_range: np.ndarray | None = None     # lightness at TONE_RANGE
    saturation: np.ndarray | None = None     # per hue: colourfulness, lightness, support (see sample_scene)
    hue_tones: np.ndarray | None = None      # per hue: the lightness of its darker, middle and lighter colours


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
    tone_range = saturation = hue_tones = None
    if all(sample.tone_range is not None and sample.saturation is not None and sample.hue_tones is not None
           for sample in samples):
        tones_each = np.stack([sample.hue_tones for sample in samples])
        hue_tones = np.zeros_like(tones_each[0])
        tone_range = np.average(np.stack([sample.tone_range for sample in samples]), axis=0, weights=exposure_weights)
        each = np.stack([sample.saturation for sample in samples])
        saturation = np.zeros_like(each[0])
        for band in range(len(HUE_CENTERS)):
            # The colourfulness of a hue is compared as a ratio, so its logarithm is what references agree on.
            values = np.column_stack((np.log(np.maximum(each[:, band, 0], .012)), each[:, band, 1]))
            support = _consensus_weights(values, each[:, band, 2] * weights, (.22, .16))
            if support.sum() > 0:
                saturation[band, :2] = np.average(values, axis=0, weights=support)
                saturation[band, 0] = np.exp(saturation[band, 0])
                saturation[band, 2] = support.sum()
                hue_tones[band] = np.average(tones_each[:, band], axis=0, weights=support)
    return SceneSample(neutral_center, trust.sum(axis=0), hues, histogram, tone, reliability, tone_range, saturation,
                       hue_tones)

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
    # 2.8.1: how colourful each hue is, measured so that a look which takes saturation away is seen. `groups`
    # above counts only colours of chroma .060 and more: after a low-saturation look the colours that remain
    # above that line are as colourful as before, and the look measured as no change at all. Here every colour
    # above the noise floor counts, weighted by its own chroma (so the pale ones cannot dilute the figure).
    saturation = np.zeros((len(HUE_CENTERS), 3), np.float32)
    hue_tones = np.zeros((len(HUE_CENTERS), len(HUE_TONES)), np.float32)
    coloured = (chroma >= .02) & (light > .16) & (light < .94)
    for index, center in enumerate(HUE_CENTERS):
        keep = coloured & (np.abs(angle_dist(hue, center)) < 22)
        count = int(keep.sum())
        if count >= 32:
            weights = chroma[keep] / np.sqrt(np.bincount(tile[keep], minlength=36)[tile[keep]])
            spread = (np.bincount(tile[keep], minlength=36) > 3).sum()
            support = min(1., count / (len(pixels)*.022)) * (.42 + .58*smoothstep(1, 12, spread))
            saturation[index] = (np.average(chroma[keep], weights=weights),
                                 np.average(light[keep], weights=weights), support)
            hue_tones[index] = np.quantile(light[keep], HUE_TONES)
    counts = np.histogram(light.clip(0, 1), HIST_EDGES)[0]
    return SceneSample(neutral, trust, groups, counts / max(1, counts.sum()),
                       np.quantile(light, TONE_QUANTILES), 1., np.quantile(light, TONE_RANGE), saturation,
                       hue_tones)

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

def _tone_curve(source, target, trust=1.):
    """The lightness ramp that takes the quantiles of the photo to those of the reference.

    2.8.1. Until then the ramp was held at black and white, each move was cut at .062 and multiplied by .56 and
    by a trust that fell to nothing when the two histograms differed, which a look with a tone of its own makes
    them do: of a contrast curve, a brighter rendering or a faded film look 2 % to 15 % arrived, even from the
    same photograph. Now a move is taken whole up to about a third of TONE_LIMIT and bent toward that limit
    after it, the ends may move inward (faded blacks, dimmed whites), and what protects the picture is the shape:
    the slope stays within TONE_SLOPES, so tones keep their order and none are pressed flat.
    Equal quantiles give exactly the identity."""
    grid = np.linspace(0., 1., 65)
    source, target = np.clip(source, 0, 1), np.clip(target, 0, 1)
    shift = TONE_LIMIT * np.tanh((target - source) / TONE_LIMIT) * trust
    if not np.any(shift):
        return grid, grid.copy()
    knots, inverse = np.unique(source, return_inverse=True)
    shift = np.bincount(inverse, shift) / np.bincount(inverse)       # tones that share a quantile share a move
    delta = np.interp(grid, knots, shift)
    # Outside the measured range the move of the last quantile continues when it leads inward. One that leads
    # out of range (a black to be made blacker than black) runs out toward the end instead.
    if shift[0] < 0 and knots[0] > 0:
        below = grid < knots[0]
        delta[below] = shift[0] * grid[below] / knots[0]
    if shift[-1] > 0 and knots[-1] < 1:
        above = grid > knots[-1]
        delta[above] = shift[-1] * (1 - grid[above]) / (1 - knots[-1])
    for _ in range(2):
        delta = np.convolve(np.pad(delta, 2, mode='edge'), [.0625, .25, .375, .25, .0625], mode='valid')
    step = grid[1] - grid[0]
    rise = np.clip(np.diff(grid + delta), TONE_SLOPES[0] * step, TONE_SLOPES[1] * step)
    middle = int(np.clip(np.searchsorted(grid, np.median(source)), 1, len(grid) - 2))
    curve = np.empty_like(grid)
    curve[middle] = grid[middle] + delta[middle]
    curve[middle + 1:] = curve[middle] + np.cumsum(rise[middle:])
    curve[:middle] = curve[middle] - np.cumsum(rise[:middle][::-1])[::-1]
    # A ramp that would leave the range is drawn in from the middle, so no tone is cut off at black or white.
    pivot = float(np.clip(curve[middle], .02, .98))
    curve += pivot - curve[middle]
    if curve[-1] > 1:
        curve[middle:] = pivot + (curve[middle:] - pivot) * ((1 - pivot) / (curve[-1] - pivot))
    if curve[0] < 0:
        curve[:middle + 1] = pivot - (pivot - curve[:middle + 1]) * (pivot / (pivot - curve[0]))
    curve = np.clip(curve, 0., 1.)
    # Drawing an end in can press it below the first bound. TONE_FLOOR is what holds without exception: a curve
    # flatter than that anywhere is mixed with the straight line until it is not.
    flattest = float(np.min(np.diff(curve))) / step
    if flattest < TONE_FLOOR:
        curve = grid + (curve - grid) * ((1 - TONE_FLOOR) / (1 - flattest))
    return grid, curve


def _tone_trust(source, target):
    """How far a difference of tone is taken for a look (1) and how far for another scene (0).

    Two photographs of different scenes differ in their tones by more than a look changes them: between
    eleven test photographs the quantiles from 6 % to 94 % lie .113 apart in the median (a quarter of the pairs
    under .081), and a strong contrast curve, a brightening by half a stop or a faded film look moves them by
    .04 to .09 (tests/test_match_strength281.py). A small difference is therefore carried over whole and a
    large one not at all: the lightness of another scene is not an exposure target (Scene 2.2), and one
    reference cannot say which of the two it shows."""
    distance = float(np.mean(np.abs(np.asarray(target) - np.asarray(source))[2:-2]))
    return 1. - float(smoothstep(*TONE_TRUST, distance))


def _tone_evidence(a, b, tone):
    """Whether the colours of the photo confirm the tone curve its quantiles ask for (0..1).

    Another framing of the same scene has other quantiles (more sky, less shadow) as large as those of a tone
    look: between a photo and a crop of it they lie .035 apart in the median, a look moves them .04 to .09. What
    tells the two apart is that a look makes each thing lighter or darker, and a framing only shows more or less
    of it. So the lightness at which each hue is found in the photo and in the reference is compared with what
    the curve would do to it (its darker, middle and lighter colours apart): the curve counts as far as the hues follow it (the least-squares share, 0 to 1).
    Hues the two do not share say nothing; with none shared, a reference or a photo without colours leaves the
    quantiles to decide alone (a black-and-white look), and two coloured ones without a common hue are two
    scenes."""
    if a.saturation is None or b.saturation is None or a.hue_tones is None or b.hue_tones is None:
        return 1.
    x, y = tone
    own, shown = float(a.saturation[:, 2].sum()), float(b.saturation[:, 2].sum())
    plain = float(max(1 - smoothstep(.05, .30, shown), 1 - smoothstep(.05, .30, own)))
    support = np.minimum(a.saturation[:, 2], b.saturation[:, 2])
    total = float(support.sum())
    support = support[:, None]
    asked = np.interp(a.hue_tones, x, y) - a.hue_tones
    found = b.hue_tones - a.hue_tones
    share = float(np.sum(support * asked * found)
                  / (np.sum(support * asked * asked) + total * len(HUE_TONES) * .012**2 + 1.e-12))
    share = float(np.clip(share, 0., 1.))
    # The hues must follow the curve and do little else: what they do beside it (things that came into the frame
    # or left it) is weighed against what the curve explains.
    explained = float(np.sum(support * np.square(share * asked)))
    beside = float(np.sum(support * np.square(found - share * asked)))
    share *= float(smoothstep(.45, .80, explained / (explained + beside + total * len(HUE_TONES) * .006**2 + 1.e-12)))
    share *= float(smoothstep(.2, .8, total))
    return plain + (1 - plain) * share


def _saturation(a, b, tone):
    """The overall change of saturation the reference shows, as a logarithm, and the evidence for it (0..1).

    A hue both photographs contain, at a lightness that agrees once the tone curve is allowed for, gives one
    ratio of colourfulness. One look changes them all alike; two materials of the same hue differ one by one.
    So the ratios count as a look as far as they agree with each other, and a change beyond what a grade does
    (the same hue four times as colourful) stays what it was taken for before: another material."""
    if a.saturation is None or b.saturation is None:
        return 0., 0.
    x, y = tone
    own, shown = float(a.saturation[:, 2].sum()), float(b.saturation[:, 2].sum())
    # A reference without colours (black and white) shares no hue with anything, and says so by that.
    plain = float((1 - smoothstep(.05, .30, shown)) * smoothstep(.30, 1., own))
    support = np.minimum(a.saturation[:, 2], b.saturation[:, 2])
    support = support * (1 - smoothstep(.07, .20, np.abs(b.saturation[:, 1] - np.interp(a.saturation[:, 1], x, y))))
    total = float(support.sum())
    if total < .05:
        return (-SATURATION_PLAIN, plain) if plain > 0 else (0., 0.)
    ratio = np.log(np.maximum(b.saturation[:, 0], .012) / np.maximum(a.saturation[:, 0], .012))
    order = np.argsort(ratio, kind='stable')
    cumulative = np.cumsum(support[order])
    center = float(ratio[order[np.searchsorted(cumulative, .5 * total)]])
    spread = float(np.sum(support * np.abs(ratio - center)) / total)
    evidence = float(smoothstep(.25, 1.6, total) * (1 - smoothstep(.10, .40, spread))
                     * (1 - smoothstep(.85, 1.25, abs(center))))
    limit = SATURATION_LIMIT[center > 0]
    overall = float(limit * np.tanh(center / limit))
    if plain * SATURATION_PLAIN > evidence * abs(overall):
        return -SATURATION_PLAIN, plain
    return overall, evidence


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

    # The tone curve first: the hues below are compared at the lightness the curve gives them.
    tone_trust = min(a.tone_reliability, b.tone_reliability)
    if a.tone_range is not None and b.tone_range is not None:
        tone_trust *= _tone_trust(a.tone_range, b.tone_range)
        if tone_trust > 0:
            tone_trust *= _tone_evidence(a, b, _tone_curve(a.tone_range, b.tone_range))
        x, y = _tone_curve(a.tone_range, b.tone_range, tone_trust)
    else:
        x = np.linspace(0., 1., 65)
        y = x.copy()

    same_hue = b.hues[:, 0] - a.hues[:, 0]
    same_light = np.abs(b.hues[:, 2] - np.interp(a.hues[:, 2], x, y))
    tone_agreement = 1 - smoothstep(.055, .165, same_light)
    hue_agreement = 1 - smoothstep(9, 27, np.abs(same_hue))
    hue_trust = np.minimum(a.hues[:, 3], b.hues[:, 3]) * tone_agreement * hue_agreement
    chroma_ratio = np.log(np.maximum(.038, b.hues[:, 1]) / np.maximum(.038, a.hues[:, 1]))
    overall, evidence = _saturation(a, b, (x, y))
    # A shared hue alone does not establish a shared material. Keep moderate
    # saturation edits and damp matches whose underlying colors differ greatly.
    # What all shared hues agree on is the look's own saturation (2.8.1) and goes to every hue; what one hue
    # shows beyond that is treated as before.
    # Skin lies in the first two hues (29 and 53 degrees). Two scenes differ in saturation by a quarter without any
    # look (the middle half of pairs within x 0.88 to x 1.14, one in ten beyond x 1.5), and on skin that shows
    # first: there only what exceeds SKIN_MARGIN is taken for a look, elsewhere what exceeds half of it.
    margin = np.where(np.arange(len(HUE_CENTERS)) < 2, SKIN_MARGIN, SKIN_MARGIN / 2)
    overall = np.sign(overall) * np.maximum(np.abs(overall) - margin, 0.)
    local = chroma_ratio - overall * evidence
    hue_trust_local = hue_trust * (1 - .84 * smoothstep(.35, 1.1, np.abs(local)))
    hue_settings = np.column_stack((np.clip(same_hue, -10, 10) * .64 * hue_trust,
                                    overall * evidence + np.clip(local, -.29, .29) * .72 * hue_trust_local))

    moved = float(np.max(np.abs(y - x)))
    confidence = float(np.clip(coverage * .74 + np.mean(hue_trust) * .20 + .06 * tone_trust * (moved > 0), 0, 1))
    return SceneStyle(gains, hue_settings.astype(np.float32), x, y, confidence, chroma_falloff=.47)
