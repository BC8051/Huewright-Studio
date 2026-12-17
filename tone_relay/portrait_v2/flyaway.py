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
SPARSE = .34          # hair cover below which a strand is "stray" rather than part of the fringe
FRINGE = .56          # a stray strand is followed back into the fringe up to this cover
MIN_SEPARATION = 10.  # Lab distance hair <-> local background below which a strand is not visible
SCALES = (1.0, 1.6, 2.6)  # strand half-widths, detail px
WIDEST = 5            # detail px: anything that survives an opening of this radius is too wide to be a strand
CONTRAST = (.09, .34) # how far a strand must stand out from both flanks (share of the hair-background distance): amount 1 .. 0
SPECK = .07           # x unit: hair-like pieces smaller than this left beside a removed strand are debris
MIN_LENGTH = .09      # x unit
FOREIGN = 28.         # Lab distance from the local background above which a non-hair pixel belongs to some object
SHARP = 2.5           # Lab L per px (after a 2 px blur): slope that counts as a sharp edge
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
    solid: np.ndarray | None = None     # bool: hair mass and solid objects that removal must never paint over
    cover: np.ndarray | None = None     # float32 0..1: how much hair there is around each pixel (for the soft removal)
    colours: np.ndarray | None = None   # k x 3 Lab (OpenCV 8-bit scale): the hair colours found on the mass
    amount: float = 1.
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


def _smooth(a, b, x):
    t = np.clip((x - a) / max(b - a, 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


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
    foreign = cv2.morphologyEx(foreign.astype(np.uint8), cv2.MORPH_OPEN, _disc(.012 * u))
    # ... and has a sharp outline. An out-of-focus change of background colour also leaves the (wide) background
    # estimate, but nowhere along it is there an edge; a thing in the plane of focus has one.
    soft_l = cv2.GaussianBlur(lab[..., 0], (0, 0), 2.)
    slope = np.hypot(cv2.Sobel(soft_l, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(soft_l, cv2.CV_32F, 0, 1, ksize=3)) / 8.
    hairy = cv2.dilate((opacity > .30).astype(np.uint8), _disc(max(4., .03 * u))).astype(bool)
    crisp = (slope > SHARP) & ~hairy
    count, labels, stats, _ = cv2.connectedComponentsWithStats(foreign, 8)
    if count > 1:
        rim = (foreign > 0) & (cv2.erode(foreign, _disc(3)) == 0)
        outline = np.bincount(labels[rim], minlength=count)
        edged = np.bincount(labels[rim & cv2.dilate(crisp.astype(np.uint8), _disc(3)).astype(bool)], minlength=count)
        real = edged >= .35 * np.maximum(outline, 1)
        real[0] = False
        foreign = (real[labels] & (foreign > 0)).astype(np.uint8)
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
    raw_contrast = contrast
    # Opacity of the brighter flank: inside the fringe a line may only go when both its sides are (nearly) background,
    # otherwise taking it out bites a notch into the hair.
    clear_sides = (cv2.GaussianBlur(opacity, (0, 0), .8) - contrast) < .35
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
    # What removal may never touch: hair that is locally solid (a tight measure - the wide `cover` reaches past the
    # visible edge of the hair, and cutting strands there leaves a row of stubs), and solid objects.
    dense = _blur_wide([solid], max(1.5, .022 * u))[0] >= .62
    untouchable = dense | (foreign > 0)
    empty = Strands((A0, B0), d, np.zeros(hair.shape, np.uint8), np.zeros(hair.shape + (2,), np.float32), mass, zone, opacity, solid=untouchable, cover=cover, colours=np.asarray(colours, np.float32), amount=float(amount), notes=notes)
    if not strong.any():
        return empty
    # A strand must lead back to the hair: follow weak line pixels (bridging small gaps) to the mass.
    linked = cv2.dilate(weak.astype(np.uint8), _disc(1.5))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(linked, 8)
    # ... or to any locally solid hair-like body the parsing missed (a dyed tuft, a clip-in piece, fur).
    # It has to be joined to the hair itself, though: a separate hair-coloured thing (a dark horn beside dark hair)
    # is not hair, and its thin tip is not a strand.
    bodies, body = cv2.connectedComponents(dense.astype(np.uint8), connectivity=8)
    joined = np.bincount(body[cv2.dilate(mass.astype(np.uint8), _disc(max(2., .02 * u))).astype(bool)], minlength=bodies) > 0
    joined[0] = False
    near_mass = cv2.dilate((mass | joined[body]).astype(np.uint8), _disc(max(3., .04 * u))).astype(bool)
    touching = np.bincount(labels[near_mass & (linked > 0)], minlength=count) > 0
    span = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    votes = np.bincount(labels[strong], minlength=count)
    keep = touching & (span >= MIN_LENGTH * u) & (votes >= 4)
    keep[0] = False
    # Only where hair is sparse: the fringe itself stays. A selected strand is followed a little way into denser
    # hair (cover < FRINGE) so no stub is left standing between the cut and the fringe.
    candidate = keep[labels] & weak & ((cover < SPARSE) | ((cover < FRINGE) & clear_sides))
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
    rest = weak & ~chosen & ((cover < SPARSE) | ((cover < FRINGE) & clear_sides))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8), 8)
    short = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) < MIN_LENGTH * u
    beside = np.bincount(labels[rest & cv2.dilate(chosen.astype(np.uint8), _disc(.03 * u)).astype(bool)], minlength=count) > 0
    take = short & beside
    take[0] = False
    chosen |= take[labels] & rest
    # Nothing may be left floating. After the chosen strands are gone, any remaining line piece in sparse hair that no
    # longer reaches the hair mass through other remaining pieces would hang in mid-air: take it as well. This uses a
    # fainter threshold than selection does, because the tail of a strand fades before it ends.
    faint = (raw_contrast > .45 * cutoff) & zone & ((cover < SPARSE) | ((cover < FRINGE) & clear_sides))
    for _ in range(3):
        # Only pieces beside a strand that is being removed: elsewhere a faint unattached line is more likely part of
        # the background (a carved edge, a blurred light) than a hair.
        beside = cv2.dilate(chosen.astype(np.uint8), _disc(.07 * u)).astype(bool)
        left = faint & ~chosen & beside
        if not left.any():
            break
        bridged = cv2.dilate(left.astype(np.uint8), _disc(2))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(bridged, 8)
        stays = cv2.dilate((faint & ~chosen & ~beside).astype(np.uint8), _disc(2)).astype(bool)      # lines that remain
        anchored = np.bincount(labels[(near_mass | stays) & (bridged > 0)], minlength=count) > 0
        anchored[0] = True
        floating = ~anchored[labels] & left
        if not floating.any():
            break
        chosen |= floating
    # Specks: with the strands gone, look at what hair-like material is left in the now-sparse area. Anything smaller
    # than a short stub (the end of a cut strand, a crossing fragment) is debris and goes too.
    gone = cv2.dilate(chosen.astype(np.uint8), _disc(SCALES[1] + .6)).astype(bool)
    left_solid = np.where(gone, 0., solid)
    left_cover = _blur_wide([left_solid.astype(np.float32)], max(2., COVER * u))[0]
    debris = (opacity > .22) & (raw_contrast > .3 * cutoff) & ~gone & zone & (left_cover < SPARSE) & cv2.dilate(gone.astype(np.uint8), _disc(.10 * u)).astype(bool)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(debris.astype(np.uint8), 8)
    small = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) < SPECK * u
    small[0] = False
    chosen |= small[labels] & debris
    mask = cv2.dilate(chosen.astype(np.uint8) * 255, _disc(SCALES[1] + .6))
    mask[~zone] = 0
    return Strands((A0, B0), d, mask, direction * (mask > 0)[..., None], mass, zone, opacity, solid=untouchable, cover=cover, colours=np.asarray(colours, np.float32), amount=float(amount), notes=notes)


SOFT_DEPTH = (.16, .26, .20)     # hair cover up to which the soft removal reaches: base, + this x amount, width of its fade
SOFT_OPACITY = (.06, .26)        # hair-opacity stand-in a pixel needs before the area is looked at at all
SOFT_DETAIL = (.012, .05)        # amount of thin hair-coloured structure around a pixel: none .. a wisp
HUE = (14., 26.)                 # Lab a,b distance from the nearest hair colour: same hue .. another thing
BUSY = (2.2, 4.5)                # background detail (x the photo's grain) over which the soft removal backs off


def remove(image, photo, strands, *, grow=.022, soft=True):
    """Take stray hair out of `image` (oriented photo, uint8 or uint16): (x0, y0, patch) or None.

    Two things are done together.
    Lines: each selected strand, the glow around it and plain pockets of background shut in between removed strands
    are rebuilt from background only.
    Soft removal (`soft`, the way retouching programs treat a blurred background): outside the solid hair, wherever
    hair is sparse, everything hair-coloured is drawn back to the local background, in proportion to how hair-like
    the pixel is. That takes the wisps, tufts and haze the line finder cannot follow, and it fades out toward the
    hair so the outline ends softly, not in a cut. It needs a background without detail of its own: where the
    background is busy (a carving, foliage in focus) it backs off and only the lines are removed.
    The photo's grain is put back, and pixels that are not touched stay bit-identical.
    """
    if strands is None:
        return None
    want = strands.mask > 0
    reach = SOFT_DEPTH[0] + SOFT_DEPTH[1] * float(np.clip(strands.amount, 0, 1))
    if soft and strands.cover is not None:
        want = want | (strands.zone & (strands.opacity > SOFT_OPACITY[0]) & (strands.cover < reach + SOFT_DEPTH[2]))
    if not want.any():
        return None
    k_up = photo.scale / strands.scale
    x0, y0 = int(round(strands.origin[0] * photo.scale)), int(round(strands.origin[1] * photo.scale))
    size = (max(1, round(strands.mask.shape[1] * k_up)), max(1, round(strands.mask.shape[0] * k_up)))
    mask = (cv2.resize(strands.mask, size, interpolation=cv2.INTER_LINEAR if k_up > 1 else cv2.INTER_AREA) >= 100).astype(np.uint8) * 255
    h, w = image.shape[:2]
    mask = mask[:max(0, h - y0), :max(0, w - x0)]
    ys, xs = np.nonzero(want)
    xs, ys = np.array((xs.min() * k_up, xs.max() * k_up + k_up)).astype(int), np.array((ys.min() * k_up, ys.max() * k_up + k_up)).astype(int)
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
    k = photo.scale / strands.scale

    def place(raster, interpolation):
        """A detail-scale raster of the strands on this crop."""
        size = (max(1, round(raster.shape[1] * k)), max(1, round(raster.shape[0] * k)))
        full = cv2.resize(raster.astype(np.float32), size, interpolation=interpolation)[:max(0, h - y0), :max(0, w - x0)]
        part = full[max(0, b0 - y0):b1 - y0, max(0, a0 - x0):a1 - x0]
        out = np.zeros(hole.shape, np.float32)
        out[max(0, y0 - b0):max(0, y0 - b0) + part.shape[0], max(0, x0 - a0):max(0, x0 - a0) + part.shape[1]] = part
        return out
    # Growing the hole must not reach into solid hair or into a solid object next to the strand.
    guard = (place(strands.solid, cv2.INTER_NEAREST) > 0).astype(np.uint8) if strands.solid is not None else np.zeros(hole.shape, np.uint8)
    hole[guard > 0] = 0
    source = crop.astype(np.float32)
    # Rebuild from background only. Whatever is hair-like around the hole (the next strand, the edge of the mass) is
    # left out of the source, otherwise its brightness bleeds into the hole and leaves pale smears where a strand was.
    # "Hair-like" is judged by thinness, not by the opacity stand-in alone: across a soft change of background colour
    # the stand-in drifts, and leaving a whole band out would make the fill come from far away.
    seen = cv2.GaussianBlur(place(strands.opacity, cv2.INTER_LINEAR), (0, 0), .8)
    thin = seen - cv2.morphologyEx(seen, cv2.MORPH_OPEN, _disc(int(np.ceil(WIDEST * k)) + 1))
    hairlike = cv2.dilate((thin > .04).astype(np.uint8), _disc(r + 1))        # the strand and the glow around it
    body = cv2.dilate(((seen > .5) | (guard > 0)).astype(np.uint8), _disc(r + 2))    # hair of any width, solid things
    # Small pockets of background shut in between removed strands carry the dark outline cameras draw around bright
    # lines; left as they are they show as spots. Where such a pocket is plain (no texture of its own) it is rebuilt
    # with the strands. Textured pockets (a carving seen between two hairs) are kept.
    pockets = (cv2.morphologyEx(hole, cv2.MORPH_CLOSE, _disc(4 * r)) > 0) & (hole == 0) & (hairlike == 0) & (body == 0)
    if pockets.any():
        grey = source.mean(2)
        rough = np.abs(grey - cv2.GaussianBlur(grey, (0, 0), 1.2))
        plain = (cv2.dilate(hole, _disc(6 * r)) > 0) & (hole == 0) & (hairlike == 0) & (body == 0)
        floor = float(np.median(rough[plain])) if plain.sum() > 200 else float(np.median(rough))
        count, labels = cv2.connectedComponents(pockets.astype(np.uint8), connectivity=8)
        size = np.bincount(labels.ravel(), minlength=count)
        level = np.bincount(labels.ravel(), weights=rough.ravel(), minlength=count) / np.maximum(size, 1)
        flat = level < 1.6 * floor + 1e-6
        flat[0] = False
        hole = np.where(flat[labels], 255, hole).astype(np.uint8)
    weight = ((hole == 0) & (hairlike == 0) & (body == 0)).astype(np.float32)
    smear = None
    if soft and strands.cover is not None:
        zone = place(strands.zone, cv2.INTER_NEAREST) > 0
        # Background to draw from: near the hair, not hair-coloured at all (with a margin for the glow), not the
        # person, not an object. This is stricter than for lines: the soft removal covers areas, and one pale tuft
        # left in the source shows up again as a pale patch.
        # What counts as hair here is fine structure, not colour: a pale pillar or a bright window in the blurred
        # background has the hair's colour but no detail, and judging by colour would paint over it. Strands and
        # wisps are thin and close together; `fine` is how much thin, hair-coloured structure there is around a pixel.
        fine = cv2.GaussianBlur(np.clip(thin, 0, 1), (0, 0), max(1., 1.2 * r))
        tangled = _smooth(SOFT_DETAIL[0], SOFT_DETAIL[1], fine)
        around = place(strands.cover, cv2.INTER_LINEAR)
        # Background to draw from: clear of every strand by a margin, and outside the fringe altogether. The gaps
        # between strands inside the fringe carry the strands' dark outlines and would fill the area with dark spots.
        clear = (hairlike == 0) & (cv2.dilate((tangled > .15).astype(np.uint8), _disc(r)) == 0)
        weight = (clear & (cv2.dilate(guard, _disc(r + 2)) == 0) & (hole == 0)).astype(np.float32)
        depth = 1 - _smooth(reach, reach + SOFT_DEPTH[2], around)
        hairy = np.maximum(tangled, _smooth(.03, .10, cv2.GaussianBlur(np.clip(thin, 0, 1), (0, 0), max(.8, .35 * r))))
        # ... and it has to be hair-coloured as well: the thin tip of a horn or a twig is fine structure too.
        coloured = _smooth(.12, .30, cv2.dilate(seen, _disc(max(1, r // 2))))
        if strands.colours is not None and len(strands.colours):
            # The stand-in only says "between background and hair colour". A red horn tip beside pink hair passes
            # that; its hue does not match any hair colour, and hue is what is checked here.
            eight = crop if crop.dtype == np.uint8 else (crop >> 8).astype(np.uint8)
            lab = cv2.cvtColor(np.ascontiguousarray(eight), cv2.COLOR_RGB2LAB).astype(np.float32)
            off = np.min([np.hypot(lab[..., 1] - c[1], lab[..., 2] - c[2]) for c in strands.colours], 0)
            coloured = coloured * (1 - _smooth(HUE[0], HUE[1], cv2.dilate(off, _disc(max(1, r // 2)))))
            # A solid thing of another hue (a horn, a hair clip, an earring) often has a pale rim or highlight that is
            # thin and hair-coloured. It is told apart by what it sits on: pixels of another hue that also stand out
            # from their surroundings. Those, and a margin around them that takes in the rim, are left alone.
            wide = np.stack(_blur_wide([lab[..., 0], lab[..., 1], lab[..., 2]], 6. * r), -1)
            apart = np.linalg.norm(lab - wide, axis=2) > 14.
            # "Another colour" counts lightness too (at half weight): a black horn beside pale hair has almost no hue.
            other = np.min([np.sqrt((.5 * (lab[..., 0] - c[0])) ** 2 + (lab[..., 1] - c[1]) ** 2 + (lab[..., 2] - c[2]) ** 2)
                            for c in strands.colours], 0)
            thing = cv2.morphologyEx((((off > HUE[1]) | (other > 34.)) & apart).astype(np.uint8), cv2.MORPH_OPEN, _disc(max(1, r // 3)))
            keep_off = cv2.dilate(thing, _disc(2 * r + 2)) > 0
        hairy = hairy * coloured
        # Cameras draw a dark outline beside a bright line. Taking the strand and leaving its outline leaves dark
        # specks, so the area treated reaches a little past every strand.
        hairy = np.maximum(hairy, cv2.GaussianBlur(cv2.dilate(hairy, _disc(r)), (0, 0), max(.8, .5 * r)))
        inside = cv2.GaussianBlur(zone.astype(np.float32), (0, 0), max(1., .5 * r)) * zone
        if strands.colours is not None and len(strands.colours):
            inside = inside * (1 - cv2.GaussianBlur(keep_off.astype(np.float32), (0, 0), max(.8, .4 * r))) * ~keep_off
            weight = weight * ~keep_off
        smear = inside * depth * hairy * (guard == 0)
    filled = np.zeros_like(source)
    have = np.zeros(hole.shape, np.float32)
    for sigma in (1.2 * r, 3. * r, 8. * r, 24. * r):
        norm = _blur_wide([weight], sigma)[0]
        planes = _blur_wide([source[..., c] * weight for c in range(3)], sigma)
        value = np.stack(planes, -1) / np.maximum(norm, 1e-4)[..., None]
        share = np.clip((norm - .08) / .25, 0, 1) * (1 - have)
        filled += value * share[..., None]
        have += share
    filled += source * (1 - have)[..., None]                               # nothing known anywhere near: leave as is
    if smear is not None:
        # How much detail of its own the background has here, against the photo's grain.
        grey = source.mean(2)
        rough = np.abs(grey - cv2.GaussianBlur(grey, (0, 0), 1.2))
        known = weight > 0
        if known.sum() > 500:
            sigma_b = 6. * r
            busy = _blur_wide([rough * weight], sigma_b)[0] / np.maximum(_blur_wide([weight], sigma_b)[0], 1e-3)
            floor = max(float(np.median(rough[known])), 1e-6)
            smear = smear * (1 - _smooth(BUSY[0], BUSY[1], busy / floor))
        else:
            smear = None
    # Grain: the inpainted pixels are smoother than their surroundings; add back noise of the local strength.
    fine = source - cv2.GaussianBlur(source, (0, 0), 1.2)
    clean = (cv2.dilate(hole, _disc(4 * r)) > 0) & (weight > 0)          # plain background beside the strands
    if clean.sum() > 200:
        from .skin import dither
        sample = fine[clean]
        sigma = 1.4826 * np.median(np.abs(sample - np.median(sample, 0)), 0)      # robust: a missed strand edge must not count as grain
        shape = hole.shape
        noise = np.stack([dither(shape, (a0 + 7919 * c, b0 + 104729 * c)) for c in range(3)], -1) / .408     # unit variance
        filled += noise * sigma[None, None] * .85
    edge = cv2.GaussianBlur((hole > 0).astype(np.float32), (0, 0), max(.8, .5 * r))
    strength = np.clip((edge - .02) * 1.65, 0, 1)                              # exactly zero a little way off
    if smear is not None:
        strength = np.maximum(strength, smear)
    strength = np.where(strength > .01, strength, 0.)[..., None]               # untouched pixels stay bit-identical
    out = source * (1 - strength) + filled * strength
    top = 255 if image.dtype == np.uint8 else 65535
    return a0, b0, np.clip(np.rint(out), 0, top).astype(image.dtype)
