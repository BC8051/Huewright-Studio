"""Stray-hair detection for Portrait V2 (P9b) - PROTOTYPE, NOT USED BY ANYTHING.

Status 2026-12-17: fails visual review on the two pale-wig test photos. It marks the rim of the hair mass (the parsed
hair is smaller than the visible wig), edges of antlers and props, window bars and shoulder outlines, and misses the
loose strands over clothing. See research/portrait_v2/P9_RETOUCH.md section 5. Kept so the next attempt does not
start from nothing; do not wire it into the Lab as it is.

Intent: thin strands that leave the hair mass, for any hair colour.

The 2.3.3 detector decides with fixed brightness and saturation thresholds and finds nothing on pale wigs.
Here nothing depends on absolute brightness:
  * the hair mass is the parsed hair of this person with thin parts removed (morphological opening);
  * the hair's own colours are learned from that mass (a few clusters in Lab);
  * around the mass, every pixel is described by how far it moves from its local background TOWARDS a hair colour;
    a strand is a thin ridge of that quantity (multi-scale Hessian), whether hair is lighter or darker than what
    is behind it;
  * a ridge counts when it is long and thin, connects back to the hair mass, and is not one of the long straight
    lines of the scene.
Where hair and background have the same colour a strand cannot be seen and is not reported.
Output is a mask and the strand direction per pixel; removing the strands (inpainting) is a separate step.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

from .parsing import INDEX, RIGID, SKIN

CORE = .07            # x unit: structures thinner than this are not hair mass
REACH = 1.1           # x unit: how far from the mass strands are looked for
BACKGROUND = .22      # x unit: scale of the local background estimate
MIN_SEPARATION = 9.   # Lab distance hair <-> local background below which a strand is not visible
SCALES = (.9, 1.4, 2.1)   # ridge half-widths, analysis px
WIDEST = 3                # px: anything that survives an opening of this radius is too wide to be a strand
CONTRAST = (.16, .34)     # how far a strand must stand out from both sides (share of the hair-background distance): amount 1 .. 0


@dataclass(eq=False)
class Strands:
    origin: tuple                       # (x0, y0) of the rasters, analysis px
    mask: np.ndarray                    # uint8 0/255: stray hair
    direction: np.ndarray               # H x W x 2 unit vectors along the strand (zero where mask is 0)
    core: np.ndarray                    # bool: the hair mass the strands belong to
    zone: np.ndarray                    # bool: where strands were looked for
    strength: np.ndarray                # float32 ridge response (for review)
    notes: list = field(default_factory=list)

    @property
    def pixels(self):
        return int((self.mask > 0).sum())


def _disc(r):
    r = max(1, int(round(r)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _hair_colours(lab, core, k=3):
    """A few representative hair colours (Lab) of the mass: highlights, mid-tones, shadows or dyed sections."""
    samples = lab[core]
    if len(samples) > 6000:
        samples = samples[np.random.default_rng(0).choice(len(samples), 6000, replace=False)]
    k = min(k, max(1, len(samples) // 50))
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, .5)
    _, labels, centres = cv2.kmeans(samples.astype(np.float32), k, None, criteria, 2, cv2.KMEANS_PP_CENTERS)
    share = np.bincount(labels.ravel(), minlength=k) / len(samples)
    return centres[share > .08], share[share > .08]


def _ridges(plane):
    """Thin bright lines of `plane`: (two-sided contrast, direction along the line), strongest over the scales.

    The Hessian gives the direction across the line; the evidence is how much the centre exceeds BOTH flanks a little
    more than one line-width away. A region edge is higher than only one flank and scores nothing.
    """
    h, w = plane.shape
    xx, yy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    best = np.zeros(plane.shape, np.float32)
    direction = np.zeros(plane.shape + (2,), np.float32)
    for sigma in SCALES:
        g = cv2.GaussianBlur(plane, (0, 0), sigma)
        dxx = cv2.Sobel(g, cv2.CV_32F, 2, 0, ksize=3)
        dyy = cv2.Sobel(g, cv2.CV_32F, 0, 2, ksize=3)
        dxy = cv2.Sobel(g, cv2.CV_32F, 1, 1, ksize=3)
        angle = .5 * np.arctan2(2 * dxy, dxx - dyy)          # axis of the larger second derivative
        root = np.sqrt(.25 * (dxx - dyy) ** 2 + dxy ** 2)
        mean = .5 * (dxx + dyy)
        # Across a bright line the curvature is strongly negative: that is the smaller eigenvalue, whose axis is
        # perpendicular to `angle`.
        nx, ny = -np.sin(angle), np.cos(angle)
        line = (mean - root < 0) & (np.abs(mean + root) < .6 * np.abs(mean - root))
        reach = 2.2 * sigma + 1.
        centre = cv2.GaussianBlur(plane, (0, 0), .6 * sigma)
        side_a = cv2.remap(g, xx + nx * reach, yy + ny * reach, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        side_b = cv2.remap(g, xx - nx * reach, yy - ny * reach, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        contrast = np.where(line, centre - np.maximum(side_a, side_b), 0.)
        better = contrast > best
        best[better] = contrast[better]
        direction[better, 0] = -ny[better]
        direction[better, 1] = nx[better]
    return best, direction


def detect(person, work_rgb, amount=1., lines=None):
    """Stray hair of one person. `work_rgb` is the uint8 analysis frame; returns Strands or None (with no hair)."""
    if person.parsing is None or person.mask is None:
        return None
    x0, y0, x1, y1 = person.window
    hair = (person.parsing == INDEX['hair']) & (person.mask >= .35)
    if hair.sum() < 150:
        return None
    from .skin import unit_px
    unit = unit_px(person)
    notes = []
    # Work in the window, padded so strands that leave the person window are still seen.
    h_img, w_img = work_rgb.shape[:2]
    pad = int(round(REACH * unit)) + 4
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(w_img, x1 + pad), min(h_img, y1 + pad)

    def place(raster, fill=0):
        out = np.full((Y1 - Y0, X1 - X0), fill, raster.dtype)
        out[y0 - Y0:y1 - Y0, x0 - X0:x1 - X0] = raster
        return out
    hair = place(hair)
    parsing = place(person.parsing)
    inside = place((person.mask >= .5))
    others = place(person.others) if person.others is not None else np.zeros(hair.shape, bool)
    rgb = work_rgb[Y0:Y1, X0:X1]
    core = cv2.morphologyEx(hair.astype(np.uint8), cv2.MORPH_OPEN, _disc(CORE * unit)).astype(bool)
    if core.sum() < 100:
        return None
    # Keep the head's hair, not a detached fragment labelled hair elsewhere.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(core.astype(np.uint8), 8)
    if count > 2:
        core = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    distance = cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 3)
    # Strands are looked for outside everything parsed as hair (its own rim is not a stray strand), within reach of the mass.
    body = cv2.dilate(hair.astype(np.uint8), _disc(max(2., .04 * unit))).astype(bool)
    zone = ~body & (distance < REACH * unit)
    skin = np.isin(parsing, [INDEX[n] for n in SKIN]) & inside
    rigid = np.isin(parsing, [INDEX[n] for n in RIGID]) & inside
    zone &= ~cv2.dilate((skin | rigid).astype(np.uint8), _disc(.03 * unit)).astype(bool)      # not across the face or accessories
    zone &= ~others
    if not zone.any():
        return None
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    colours, share = _hair_colours(lab, core)
    # Local background: what is around, with the hair mass and anything strand-thin left out of the average.
    sigma = max(2., BACKGROUND * unit)
    weight = (~cv2.dilate(core.astype(np.uint8), _disc(2))).astype(np.float32)
    k = min(1., 4. / sigma)
    small = lambda p: cv2.resize(p, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    median = cv2.medianBlur(cv2.resize(rgb, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), 2 * max(1, int(round(sigma * k * .6))) + 1)
    bg_lab = cv2.cvtColor(median, cv2.COLOR_RGB2LAB).astype(np.float32)
    ws = small(weight)
    norm = np.maximum(cv2.GaussianBlur(ws, (0, 0), sigma * k), 1e-3)
    bg = np.stack([cv2.GaussianBlur(bg_lab[..., c] * ws, (0, 0), sigma * k) / norm for c in range(3)], -1)
    bg = cv2.resize(bg, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    # How far each pixel has moved from its background towards a hair colour (0 = background, 1 = that hair colour).
    best = np.zeros(hair.shape, np.float32)
    best_dir = np.zeros(hair.shape + (2,), np.float32)
    visible = np.zeros(hair.shape, bool)
    for colour in colours:
        axis = colour[None, None] - bg
        length = np.linalg.norm(axis, axis=2)
        seen = length > MIN_SEPARATION
        towards = ((lab - bg) * axis).sum(2) / np.maximum(length * length, 1e-3)
        off_axis = np.linalg.norm((lab - bg) - towards[..., None] * axis, axis=2)
        # A pixel that leaves the background in another direction (a red sign, a blue shirt) is not hair.
        towards = np.clip(towards, -.2, 1.2) * np.clip(1 - off_axis / np.maximum(.6 * length, 1e-3), 0, 1) * seen
        strength, direction = _ridges(towards.astype(np.float32))
        # Thin means thin: what survives an opening a few pixels wide (an antler, a prop, a blurred light) is not a strand.
        plane = cv2.GaussianBlur(towards.astype(np.float32), (0, 0), .7)
        strength = np.minimum(strength, plane - cv2.morphologyEx(plane, cv2.MORPH_OPEN, _disc(WIDEST)))
        strength *= np.sqrt(np.clip(length / 40., 0, 1))            # faint separation, faint evidence
        better = strength > best
        best[better] = strength[better]
        best_dir[better] = direction[better]
        visible |= seen
    if (visible & zone).mean() < .5 * zone.mean():
        notes.append('hair and background have nearly the same colour around much of the hair: strands there cannot be seen')
    cutoff = CONTRAST[0] + (CONTRAST[1] - CONTRAST[0]) * (1 - min(1., max(0., amount)))
    seeds = (best > cutoff) & zone
    if lines is not None and len(lines):
        # Long straight scene lines (window bars, railings) are ridges too.
        rail = np.zeros(hair.shape, np.uint8)
        for a, b in lines:
            cv2.line(rail, (int(round(a[0] - X0)), int(round(a[1] - Y0))), (int(round(b[0] - X0)), int(round(b[1] - Y0))), 255, 5)
        seeds &= rail == 0
    if not seeds.any():
        return Strands((X0, Y0), np.zeros(hair.shape, np.uint8), np.zeros(hair.shape + (2,), np.float32), core, zone, best, notes)
    # Strands: long, thin, and reaching back to the hair (directly or through weaker ridge pixels).
    weak = (best > .6 * cutoff) & zone
    count, labels, stats, _ = cv2.connectedComponentsWithStats(weak.astype(np.uint8), 8)
    near = cv2.dilate(body.astype(np.uint8), _disc(max(3., .08 * unit))).astype(bool)
    span = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    touching = np.bincount(labels[near & weak], minlength=count) > 0
    strong = np.bincount(labels[seeds], minlength=count)
    area = stats[:, cv2.CC_STAT_AREA]
    thin = area < 2.2 * (2 * WIDEST + 1) * np.maximum(span, 1) * .5        # a line, not a filled patch
    keep = touching & (span >= .14 * unit) & (strong >= 3) & thin
    keep[0] = False
    chosen = keep[labels] & weak
    mask = cv2.dilate(chosen.astype(np.uint8) * 255, _disc(1)) & (zone.astype(np.uint8) * 255)
    direction = best_dir * (mask > 0)[..., None]
    return Strands((X0, Y0), mask, direction, core, zone, best, notes)
