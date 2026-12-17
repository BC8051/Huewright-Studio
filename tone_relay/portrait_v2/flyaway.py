"""Stray-hair detection for Portrait V2 (P9b): single strands that leave the hair mass, for any hair colour.

The 2.3.3 detector decides with fixed brightness and saturation thresholds; on pale wigs it marks props, background
ornament and clothing instead of hair. Here nothing depends on absolute brightness or on a colour being "hair-like":
  * the hair mass is this person's parsed hair with thin parts removed;
  * the hair's own colours are learned from that mass (a few clusters in Lab);
  * the photo is examined at a detail scale where a strand is a few pixels wide (the 2560 px analysis frame is too
    coarse for a 40 MP file, and a 512 px photo has no visible strands at all);
  * every pixel is described by how far it moves from its local background TOWARDS a hair colour - a stand-in for
    hair opacity that works whether hair is lighter or darker than what is behind it;
  * a stray strand is a thin line of that quantity (higher than both flanks, gone after a small opening), lying where
    hair is sparse (low local hair cover), connected back to the mass, and not one of the scene's long straight lines.
The dense fringe of a wig is hair mass and is kept. Where hair and background have the same colour a strand cannot
be seen and is not reported. Output is a mask at detail scale; removing the strands (inpainting) is a separate step.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

from .parsing import INDEX, RIGID, SKIN

DETAIL_UNIT = 300.    # px: the detail scale makes the reference length (inter-ocular) about this long
CORE = .07            # x unit: structures thinner than this are not hair mass
REACH = 1.3           # x unit: how far from the parsed hair strands are looked for
BACKGROUND = .30      # x unit: scale of the local background estimate
COVER = .16           # x unit: neighbourhood in which hair cover is measured
SPARSE = .30          # hair cover below which a strand is "stray" rather than part of the fringe
FRINGE = .36          # a stray strand is followed back into the fringe up to this cover
MIN_SEPARATION = 10.  # Lab distance hair <-> local background below which a strand is not visible
SCALES = (1.0, 1.6, 2.6)  # strand half-widths, detail px
WIDEST = 5            # detail px: anything that survives an opening of this radius is too wide to be a strand
CONTRAST = (.14, .34) # how far a strand must stand out from both flanks (share of the hair-background distance): amount 1 .. 0
MIN_LENGTH = .14      # x unit
FOREIGN = 28.         # Lab distance from the local background above which a non-hair pixel belongs to some object
FLANKS = 26.          # Lab distance between the two sides of a line above which it is the edge of an object


@dataclass(eq=False)
class Strands:
    origin: tuple                       # (x0, y0) of the rasters in analysis px
    scale: float                        # detail px per analysis px
    mask: np.ndarray                    # uint8 0/255: stray hair, detail scale
    direction: np.ndarray               # H x W x 2 unit vectors along the strand (zero where mask is 0)
    mass: np.ndarray                    # bool: hair mass and dense fringe (kept)
    zone: np.ndarray                    # bool: where strands were looked for
    opacity: np.ndarray                 # float32 0..1: the hair-opacity stand-in (for review)
    notes: list = field(default_factory=list)

    @property
    def pixels(self):
        return int((self.mask > 0).sum())

    def full_mask(self, photo):
        """(x0, y0, uint8 mask) in oriented full-resolution px."""
        k = photo.scale / self.scale
        size = (max(1, round(self.mask.shape[1] * k)), max(1, round(self.mask.shape[0] * k)))
        mask = cv2.resize(self.mask, size, interpolation=cv2.INTER_LINEAR if k > 1 else cv2.INTER_AREA)
        return int(round(self.origin[0] * photo.scale)), int(round(self.origin[1] * photo.scale)), (mask >= 100).astype(np.uint8) * 255


def _disc(r):
    r = max(1, int(round(r)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _blur_wide(planes, sigma):
    h, w = planes[0].shape[:2]
    k = min(1., 4. / sigma)
    if k >= 1:
        return [cv2.GaussianBlur(p, (0, 0), sigma) for p in planes]
    size = (max(8, round(w * k)), max(8, round(h * k)))
    return [cv2.resize(cv2.GaussianBlur(cv2.resize(p, size, interpolation=cv2.INTER_AREA), (0, 0), sigma * k), (w, h),
                       interpolation=cv2.INTER_LINEAR) for p in planes]


def _hair_colours(lab, core, k=3):
    """A few representative hair colours (Lab) of the mass: highlights, mid-tones, shadows or dyed sections."""
    samples = lab[core]
    if len(samples) > 8000:
        samples = samples[np.random.default_rng(0).choice(len(samples), 8000, replace=False)]
    k = min(k, max(1, len(samples) // 50))
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, .5)
    _, labels, centres = cv2.kmeans(samples.astype(np.float32), k, None, criteria, 2, cv2.KMEANS_PP_CENTERS)
    share = np.bincount(labels.ravel(), minlength=k) / len(samples)
    return centres[share > .08]


def _lines_of(plane):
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
        nx, ny = -np.sin(angle), np.cos(angle)               # across a bright line (axis of the most negative curvature)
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


def detect(person, photo, rgb, amount=1., lines=None):
    """Stray hair of one person. `rgb` is the oriented uint8 photo; `lines` optional K x 2 x 2 scene lines (analysis px).

    Returns Strands, or None when the person has no parsed hair.
    """
    if person.parsing is None or person.mask is None:
        return None
    from .skin import unit_px
    x0, y0, x1, y1 = person.window
    hair_small = (person.parsing == INDEX['hair']) & (person.mask >= .35)
    if hair_small.sum() < 150:
        return None
    unit = unit_px(person)                                   # analysis px
    notes = ['strands lying over skin or clothing are not searched']
    d = float(np.clip(DETAIL_UNIT / unit, min(1., photo.scale), photo.scale))    # detail px per analysis px
    if DETAIL_UNIT / unit > photo.scale * 1.5:
        notes.append('the photo is too small for single strands to be resolved; results are unreliable')
    u = unit * d                                             # reference length in detail px
    ys, xs = np.nonzero(hair_small)
    pad = int(np.ceil(REACH * unit)) + 4
    fw, fh = (photo.work_size if photo.work_size else (int(rgb.shape[1] / photo.scale), int(rgb.shape[0] / photo.scale)))
    A0, B0 = max(0, x0 + xs.min() - pad), max(0, y0 + ys.min() - pad)
    A1, B1 = min(fw, x0 + xs.max() + pad + 1), min(fh, y0 + ys.max() + pad + 1)
    k = photo.scale
    crop = rgb[int(B0 * k):int(np.ceil(B1 * k)), int(A0 * k):int(np.ceil(A1 * k))]
    size = (max(8, round((A1 - A0) * d)), max(8, round((B1 - B0) * d)))
    img = cv2.resize(crop, size, interpolation=cv2.INTER_AREA if d < k else cv2.INTER_LINEAR)

    def lift(raster, nearest=False):
        """A window raster of the person at detail scale on this crop."""
        full = np.zeros((B1 - B0, A1 - A0), np.float32)
        sx0, sy0, sx1, sy1 = max(x0, A0), max(y0, B0), min(x1, A1), min(y1, B1)
        full[sy0 - B0:sy1 - B0, sx0 - A0:sx1 - A0] = raster[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0]
        return cv2.resize(full, size, interpolation=cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR)
    hair = lift(hair_small.astype(np.float32)) > .5
    inside = lift((person.mask >= .5).astype(np.float32)) > .5
    parsing = lift(person.parsing.astype(np.float32), nearest=True).astype(np.uint8)
    others = lift(person.others.astype(np.float32)) > .5 if person.others is not None else np.zeros(hair.shape, bool)
    core = cv2.morphologyEx(hair.astype(np.uint8), cv2.MORPH_OPEN, _disc(CORE * u)).astype(bool)
    if core.sum() < 200:
        return None
    lab = cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)
    colours = _hair_colours(lab, cv2.erode(core.astype(np.uint8), _disc(.03 * u)).astype(bool) if core.sum() > 4000 else core)

    def opacity_from(exclude):
        """Hair-opacity stand-in given the pixels left out of the background estimate."""
        weight = (~exclude).astype(np.float32)
        sigma = max(3., BACKGROUND * u)
        norm, l, a, b = _blur_wide([weight, lab[..., 0] * weight, lab[..., 1] * weight, lab[..., 2] * weight], sigma)
        known = norm > .04
        bg = np.stack((l, a, b), -1) / np.maximum(norm, 1e-3)[..., None]
        best = np.zeros(hair.shape, np.float32)
        visible = np.zeros(hair.shape, bool)
        for colour in colours:
            axis = colour[None, None] - bg
            length = np.linalg.norm(axis, axis=2)
            seen = (length > MIN_SEPARATION) & known
            towards = ((lab - bg) * axis).sum(2) / np.maximum(length * length, 1e-3)
            off_axis = np.linalg.norm((lab - bg) - towards[..., None] * axis, axis=2)
            # A pixel that leaves the background in another direction (an orange ornament, a blue shirt) is not hair.
            value = np.clip(towards, 0, 1) * np.clip(1 - off_axis / np.maximum(.55 * length, 1e-3), 0, 1) * seen
            best = np.maximum(best, value.astype(np.float32))
            visible |= seen
        return best, visible, bg
    grown = cv2.dilate(hair.astype(np.uint8), _disc(.05 * u)).astype(bool)
    opacity, visible, _ = opacity_from(grown)
    opacity, visible, bg = opacity_from(grown | (opacity > .30))        # strands themselves no longer tint the background
    # Solid things that are neither background nor hair - a horn, an ear, a carved ornament, a prop. The person
    # detector does not include them, so they are found here: clearly off the background, not hair-like, and still
    # there after an opening. Lines hugging them are their rims and highlights, not strands.
    foreign = (np.linalg.norm(lab - bg, axis=2) > FOREIGN) & (opacity < .30) & ~hair
    foreign = cv2.morphologyEx(foreign.astype(np.uint8), cv2.MORPH_OPEN, _disc(.03 * u))
    objects = cv2.dilate(foreign, _disc(.05 * u)).astype(bool)
    # Hair cover: parsed hair counts fully, elsewhere the opacity stand-in.
    solid = np.maximum(opacity, hair.astype(np.float32))
    cover = _blur_wide([solid], max(2., COVER * u))[0]
    mass = hair | (cover >= .5)
    distance = cv2.distanceTransform((~hair).astype(np.uint8), cv2.DIST_L2, 3)
    skin = np.isin(parsing, [INDEX[n] for n in SKIN]) & inside
    rigid = np.isin(parsing, [INDEX[n] for n in RIGID]) & inside
    zone = ~hair & (distance < REACH * u) & ~others & ~objects
    zone &= ~cv2.dilate((skin | rigid).astype(np.uint8), _disc(.03 * u)).astype(bool)      # not across the face or accessories
    # Not over this person's own clothing either: a glint on leather or a seam is a thin pale line too, and nothing
    # here can tell it from a hair. Strands lying on clothes are left alone (a limitation, stated in the notes).
    # The same goes for anything else that is part of the person but not parsed as hair: horns, ears, headpieces.
    worn = inside & (parsing != INDEX['hair'])
    zone &= ~cv2.dilate(worn.astype(np.uint8), _disc(.035 * u)).astype(bool)
    if (visible & zone).sum() < .5 * zone.sum():
        notes.append('hair and background have nearly the same colour around much of the hair: strands there cannot be seen')
    contrast, direction = _lines_of(opacity)
    plane = cv2.GaussianBlur(opacity, (0, 0), .8)
    contrast = np.minimum(contrast, plane - cv2.morphologyEx(plane, cv2.MORPH_OPEN, _disc(WIDEST)))
    # A strand has the same background on both sides. The bright rim of a horn, an ear or a carved ornament has the
    # object on one side and the background on the other: those are edges of things, not hair.
    hh, ww = hair.shape
    gx, gy = np.meshgrid(np.arange(ww, dtype=np.float32), np.arange(hh, dtype=np.float32))
    nx, ny = -direction[..., 1], direction[..., 0]
    soft_lab = cv2.GaussianBlur(lab, (0, 0), 1.5)
    reach = 2.2 * SCALES[-1] + 3.
    side_a = cv2.remap(soft_lab, gx + nx * reach, gy + ny * reach, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    side_b = cv2.remap(soft_lab, gx - nx * reach, gy - ny * reach, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    same_sides = np.linalg.norm(side_a - side_b, axis=2) < FLANKS
    # Judged along a stretch of the line, not per pixel: where two strands cross, each briefly has the other on one side.
    on_line = (contrast > .5 * CONTRAST[0]).astype(np.float32)
    window = 2 * int(round(.06 * u)) + 1
    share = cv2.boxFilter(on_line * same_sides, cv2.CV_32F, (window, window)) / np.maximum(cv2.boxFilter(on_line, cv2.CV_32F, (window, window)), 1e-3)
    contrast = np.where(share >= .30, contrast, 0.)
    cutoff = CONTRAST[0] + (CONTRAST[1] - CONTRAST[0]) * (1 - min(1., max(0., amount)))
    strong = (contrast > cutoff) & zone
    weak = (contrast > .6 * cutoff) & zone
    if lines is not None and len(lines):
        rail = np.zeros(hair.shape, np.uint8)
        for a, b in lines:
            pa, pb = (np.asarray(a) - (A0, B0)) * d, (np.asarray(b) - (A0, B0)) * d
            cv2.line(rail, (int(round(pa[0])), int(round(pa[1]))), (int(round(pb[0])), int(round(pb[1]))), 255, max(3, int(.03 * u)))
        strong &= rail == 0
        weak &= rail == 0
    empty = Strands((A0, B0), d, np.zeros(hair.shape, np.uint8), np.zeros(hair.shape + (2,), np.float32), mass, zone, opacity, notes)
    if not strong.any():
        return empty
    # A strand must lead back to the hair: follow weak line pixels (bridging small gaps) to the mass.
    linked = cv2.dilate(weak.astype(np.uint8), _disc(1.5))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(linked, 8)
    near_mass = cv2.dilate(mass.astype(np.uint8), _disc(max(3., .04 * u))).astype(bool)
    touching = np.bincount(labels[near_mass & (linked > 0)], minlength=count) > 0
    span = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    votes = np.bincount(labels[strong], minlength=count)
    keep = touching & (span >= MIN_LENGTH * u) & (votes >= 6)
    keep[0] = False
    # Only where hair is sparse: the fringe itself stays. A selected strand is followed a little way into denser
    # hair (cover < FRINGE) so no stub is left standing between the cut and the fringe.
    candidate = keep[labels] & weak & (cover < FRINGE)
    count, labels, _, _ = cv2.connectedComponentsWithStats(cv2.dilate(candidate.astype(np.uint8), _disc(1.5)), 8)
    total = np.bincount(labels[candidate], minlength=count)
    sparse = np.bincount(labels[candidate & (cover < SPARSE)], minlength=count)
    stray = sparse >= .35 * np.maximum(total, 1)
    stray[0] = False
    chosen = candidate & stray[labels]
    # Drop leftovers shorter than a strand.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(chosen.astype(np.uint8), _disc(1.5)), 8)
    long_enough = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) >= .5 * MIN_LENGTH * u
    long_enough[0] = False
    chosen &= long_enough[labels]
    # Removing a strand leaves the short pieces that were attached to it (a crossing hair, the last bit before the
    # fringe) standing alone, which looks worse than the strand did. Take the short leftovers next to a chosen strand.
    rest = weak & ~chosen & (cover < FRINGE)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), 8)
    short = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) < MIN_LENGTH * u
    beside = np.bincount(labels[rest & cv2.dilate(chosen.astype(np.uint8), _disc(.03 * u)).astype(bool)], minlength=count) > 0
    take = short & beside
    take[0] = False
    chosen |= take[labels] & rest
    mask = cv2.dilate(chosen.astype(np.uint8) * 255, _disc(SCALES[1]))
    mask[~zone] = 0
    return Strands((A0, B0), d, mask, direction * (mask > 0)[..., None], mass, zone, opacity, notes)


def remove(image, photo, strands, *, grow=.012):
    """Paint the selected strands out of `image` (oriented photo, uint8 or uint16): (x0, y0, patch) or None.

    Each strand is a few pixels wide, so its pixels are rebuilt from what lies just beside it (fast-marching inpainting
    per channel), the photo's own grain is put back, and the result is blended in with a soft edge. This suits smooth
    or softly textured backgrounds; on fine regular texture a faint trace can remain.
    """
    if strands is None or strands.pixels == 0:
        return None
    x0, y0, mask = strands.full_mask(photo)
    h, w = image.shape[:2]
    mask = mask[:max(0, h - y0), :max(0, w - x0)]
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return None
    unit = DETAIL_UNIT / strands.scale * photo.scale                     # reference length in full-resolution px
    r = max(1, int(round(grow * unit)))
    pad = 6 * r + 8
    a0, b0 = max(0, x0 + xs.min() - pad), max(0, y0 + ys.min() - pad)
    a1, b1 = min(w, x0 + xs.max() + pad + 1), min(h, y0 + ys.max() + pad + 1)
    crop = image[b0:b1, a0:a1]
    local = np.zeros(crop.shape[:2], np.uint8)
    sub = mask[max(0, b0 - y0):b1 - y0, max(0, a0 - x0):a1 - x0]
    local[max(0, y0 - b0):max(0, y0 - b0) + sub.shape[0], max(0, x0 - a0):max(0, x0 - a0) + sub.shape[1]] = sub
    hole = cv2.dilate(local, _disc(r))                                    # the strand and its soft edge
    filled = np.stack([cv2.inpaint(np.ascontiguousarray(crop[..., c]), hole, max(3, 2 * r), cv2.INPAINT_TELEA)
                       for c in range(3)], -1).astype(np.float32)
    source = crop.astype(np.float32)
    # Grain: the inpainted pixels are smoother than their surroundings; add back noise of the local strength.
    fine = source - cv2.GaussianBlur(source, (0, 0), 1.2)
    clean = (cv2.dilate(hole, _disc(3 * r)) > 0) & (hole == 0)
    if clean.sum() > 200:
        from .skin import dither
        sigma = fine[clean].std(0)
        shape = hole.shape
        noise = np.stack([dither(shape, (a0 + 7919 * c, b0 + 104729 * c)) for c in range(3)], -1) / .408     # unit variance
        filled += noise * sigma[None, None] * .9
    soft = cv2.GaussianBlur((hole > 0).astype(np.float32), (0, 0), max(.8, .5 * r))
    soft = np.clip(soft * 1.6, 0, 1)[..., None]
    out = source * (1 - soft) + filled * soft
    top = 255 if image.dtype == np.uint8 else 65535
    return a0, b0, np.clip(np.rint(out), 0, top).astype(image.dtype)
