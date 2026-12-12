"""Detect narrow stray hairs around the subject and keep the repair mask local."""
from dataclasses import dataclass

import cv2
import numpy as np

from .color import as_float, smoothstep
from .imaging import LUMA, resize_photo


@dataclass(frozen=True, eq=False)
class FlyawayPlan:
    bounds: tuple[int, int, int, int]
    mask: np.ndarray
    normal: np.ndarray
    foreground: np.ndarray
    dense: np.ndarray | None = None
    reconstruction_guard: np.ndarray | None = None

    def preview_mask(self, shape):
        mask = np.zeros(shape, np.uint8)
        left, top, right, bottom = self.bounds
        mask[top:bottom, left:right] = _scaled_mask(self.mask, (right - left, bottom - top))
        return mask


def _scaled_mask(mask, size):
    if mask.shape[::-1] == size:
        return mask
    weight = cv2.resize(mask.astype(np.float32), size)
    return (weight >= .39).astype(np.uint8)


def _kernel(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _sample(image, x, y):
    return cv2.remap(image, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


def _distance_to(mask):
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)


def _main_hair(probability):
    strong = cv2.morphologyEx((probability >= .43).astype(np.uint8), cv2.MORPH_OPEN, _kernel(2))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(strong, 8)
    if count <= 1:
        return strong.astype(bool)
    area = stats[:, cv2.CC_STAT_AREA]
    keep = area >= max(22, .075 * area[1:].max())
    keep[0] = False
    return keep[labels]


def _hair_crop(image, segments, person, search):
    """Give the fringe most of the analysis resolution, including a long wig's sides."""
    core = _main_hair(segments.hair)
    if not core.any():
        return None
    mh, mw = core.shape
    hx, hy, hw, hh = cv2.boundingRect(core.astype(np.uint8))
    # The upper head anchors a generous lane for wisps below the shoulders.
    # Body/garment protection is still computed separately in this lane.
    width = max(hw, int(.65 * hh), 15)
    reach = int(max(18, min(.118 * min(mh, mw), .80 * width)) * (1 + .55 * search))
    extra = int(1.99 * reach + .20 * width)
    ys, ye = max(0, hy - extra), min(mh, hy + max(hh + extra, int(5.1 * width)))
    xs, xe = max(0, hx - extra), min(mw, hx + hw + extra)
    h, w = image.shape[:2]
    box = (round(xs * w / mw), round(ys * h / mh), round(xe * w / mw), round(ye * h / mh))
    left, top, right, bottom = box
    if min(right - left, bottom - top) < 12:
        return None
    patch = resize_photo(image[top:bottom, left:right], 1700)
    size = patch.shape[:2][::-1]
    to_patch = lambda p: cv2.resize(p[ys:ye, xs:xe], size, interpolation=cv2.INTER_LINEAR)
    scale = size[0] / (xe - xs)
    person_at_shape = cv2.resize(person, (mw, mh)) if person is not None else 1 - segments.background
    hair = to_patch(segments.hair)
    matte = to_patch(person_at_shape)
    skin = to_patch(segments.skin)
    background = to_patch(segments.background)
    protected = to_patch(segments.protected)
    head = ((hx - xs) * scale, (hy - ys) * size[1] / (ye - ys), hw * scale, hh * scale)
    return (box, patch, to_patch(core.astype(np.float32)) > .50, hair, skin, background, protected,
            matte, head, reach * scale)


def _strand_ridges(light, x, y):
    """Multiscale Hessian ridge direction with contrast checked on both banks."""
    strengths = np.zeros_like(light)
    normal_x = np.ones_like(light)
    normal_y = np.zeros_like(light)
    radius = np.ones_like(light)
    signal = cv2.GaussianBlur(light, (0, 0), .43)
    for sigma in (.63, 1.06, 1.68, 2.46):
        smooth = cv2.GaussianBlur(light, (0, 0), sigma)
        a = cv2.Sobel(smooth, cv2.CV_32F, 2, 0, ksize=3, scale=.25)
        c = cv2.Sobel(smooth, cv2.CV_32F, 0, 2, ksize=3, scale=.25)
        b = cv2.Sobel(smooth, cv2.CV_32F, 1, 1, ksize=3, scale=.25)
        trace = (a + c) * .5
        split = np.hypot((a - c) * .5, b)
        primary = trace + np.copysign(split, trace)
        secondary = trace - np.copysign(split, trace)
        angle = .5 * np.arctan2(2 * b, a - c) + (trace < 0) * np.float32(np.pi / 2)
        nx = np.cos(angle)
        ny = np.sin(angle)
        d = 1.03 + 1.44 * sigma
        one = _sample(signal, x + nx * d, y + ny * d)
        other = _sample(signal, x - nx * d, y - ny * d)
        sign = np.sign(primary)
        paired = np.maximum(0., np.minimum((one - signal) * sign, (other - signal) * sign))
        linearity = 1 - np.abs(secondary) / np.maximum(np.abs(primary), 1e-5)
        balanced = np.minimum(1., (paired + .012) / (np.abs(one - other) + .012))
        far_one = _sample(signal, x + nx * (d + 2.3), y + ny * (d + 2.3))
        far_other = _sample(signal, x - nx * (d + 2.3), y - ny * (d + 2.3))
        same_bank = 1 - smoothstep(.045, .185, np.abs(far_one - far_other))
        response = paired * smoothstep(.35, .82, linearity) * balanced * same_bank
        # A local maximum along the normal gives a thin centerline instead of a patch.
        ridge = ((response >= _sample(response, x + nx * .87, y + ny * .87) - 1e-5)
                 & (response >= _sample(response, x - nx * .87, y - ny * .87) - 1e-5))
        better = ridge & (response > strengths)
        strengths[better] = response[better]
        normal_x[better] = nx[better]
        normal_y[better] = ny[better]
        radius[better] = max(1., .66 * d)
    return strengths, normal_x, normal_y, radius


def _background_edges(light, score, foreground, distance, reach):
    """Protect straight edges and fine lines continuing into open background."""
    smooth = cv2.GaussianBlur(light, (0, 0), 1.35)
    mono = np.rint(smooth * 255).astype(np.uint8)
    ridges = ((score >= .009) & ~foreground).astype(np.uint8)
    minimum = max(47, round(reach * .48))
    lines = cv2.HoughLinesP(ridges, 1, np.pi/360, max(25, minimum // 2),
                           minLineLength=minimum, maxLineGap=max(5, round(reach * .053)))
    detected = cv2.createLineSegmentDetector().detect(mono)[0]
    options = [] if lines is None else [(line, minimum) for line in lines[:, 0]]
    if detected is not None:
        options.extend((line, max(50., .78 * reach)) for line in np.rint(detected[:, 0]).astype(np.int32))
    guard = np.zeros(light.shape, dtype=np.uint8)
    step = np.linspace(0., 1., 26, dtype=np.float32)
    for (x0, y0, x1, y1), minimum_length in options:
        vx, vy = x1 - x0, y1 - y0
        length = np.hypot(vx, vy)
        if length < minimum_length:
            continue
        xs = np.rint(x0 + step * vx).astype(np.int32).clip(0, light.shape[1]-1)
        ys = np.rint(y0 + step * vy).astype(np.int32).clip(0, light.shape[0]-1)
        dist = distance[ys, xs]
        extended = np.count_nonzero(dist > .25 * reach) >= 9 and dist.max() >= .55 * reach
        long_edge = length >= 1.45 * reach and np.count_nonzero(dist >= 3.) >= 19
        if not (extended or long_edge):
            continue
        extension = min(.19 * reach / length, .32)
        start = (round(x0 - vx * extension), round(y0 - vy * extension))
        stop = (round(x1 + vx * extension), round(y1 + vy * extension))
        cv2.line(guard, start, stop, 1, max(5, min(11, round(reach * .054))))
    return guard.astype(bool)


def _grow_strands(seeds, radius, foreground, structure):
    count, labels = cv2.distanceTransformWithLabels(
        (~seeds).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    nearest_radius = np.zeros(int(labels.max()) + 1, np.float32)
    density = cv2.boxFilter(seeds.astype(np.float32), cv2.CV_32F, (11, 11))
    width = np.maximum(.85, radius * (1 - .47 * smoothstep(.075, .23, density)))
    nearest_radius[labels[seeds]] = width[seeds]
    mask = (count <= nearest_radius[labels] + .20) & ~foreground & ~structure
    return mask.astype(np.uint8), labels


def _bokeh_guard(light, background, edge_distance):
    smooth = cv2.GaussianBlur(light, (0, 0), 1.15)
    candidate = (background > .37) & (edge_distance >= 2)
    guard = np.zeros(light.shape, np.uint8)
    # Test more than one brightness so touching droplets can still have
    # separate centers, including highlights cut by the subject matte.
    for threshold, radius in ((.62, 3), (.75, 3), (.87, 2)):
        bright = ((smooth > threshold) & candidate).astype(np.uint8)
        broad = cv2.morphologyEx(bright, cv2.MORPH_OPEN, _kernel(radius))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(broad, 8)
        width, height, area = stats[:, 2:].T
        outside = np.bincount(labels[candidate & (background > .52) & (edge_distance >= 5)], minlength=count)
        round_highlights = ((area >= 24) & (area < 2100) & (width <= 2.15 * height)
                            & (height <= 2.15 * width) & (area >= .46 * width * height)
                            & (outside >= .48 * area))
        round_highlights[0] = False
        guard[round_highlights[labels]] = 1
    return cv2.dilate(guard, _kernel(4)).astype(bool)


def detect_flyaways(image, segments, amount, person=None, *, search=0., protect=0., exclusions=()):
    """Return a narrow mask with a strand direction for each damaged pixel."""
    if not amount > 0 or segments is None:
        return None
    amount = min(1., amount)
    cropped = _hair_crop(image, segments, person, search)
    if cropped is None:
        return None
    box, patch, core, hair, skin, bg, protected, matte, head, reach = cropped
    hx, hy, hw, hh = head
    x, y = np.meshgrid(np.arange(patch.shape[1], dtype=np.float32),
                       np.arange(patch.shape[0], dtype=np.float32))
    rgb = as_float(patch)
    light = (rgb @ LUMA) * .84 + rgb.max(axis=2) * .16
    # Keep the main hair, costume and accessories as known foreground.
    solid_matte = cv2.erode(((matte >= .80) & (bg < .54)).astype(np.uint8), _kernel(3)).astype(bool)
    garment = cv2.dilate(((protected >= .58) & (hair < .25)).astype(np.uint8), _kernel(2)).astype(bool)
    # At the crown, protect solid saturated headpieces even when their tips
    # extend outside the segmentation model's subject outline.
    chroma = rgb.max(axis=2) - rgb.min(axis=2)
    crown = (y <= hy + .34 * hh) & (x >= hx - .24 * hw) & (x <= hx + 1.20 * hw)
    headpiece = crown & ((chroma >= .29) | ((chroma > .09) & (light < .30)))
    headpiece = cv2.dilate(cv2.morphologyEx(headpiece.astype(np.uint8), cv2.MORPH_OPEN, _kernel(2)),
                          _kernel(5)).astype(bool)
    foreground = core | (skin >= .24) | garment | solid_matte | headpiece
    foreground |= (hair >= .54) & (bg < .48)
    if protect > 0:
        radius = max(1, round(3 * protect * max(patch.shape[:2]) / 650))
        foreground |= cv2.dilate(core.astype(np.uint8), _kernel(radius)).astype(bool)
    distance = _distance_to(core)
    edge_distance = _distance_to(foreground)
    # For a backlit wig, the semantic hair class can stop at the highlight.
    # Follow narrow ridges close to the connected silhouette beside and below the head.
    along_wig = ((x >= hx - (.24 + .18 * search) * hw) & (x <= hx + (2.28 + .35 * search) * hw)
                 & (y > hy + .04 * hh) & (y <= hy + max(3.25 * hh, 4.45 * hw))
                 & (edge_distance < .62 * reach))
    search_zone = (distance < reach) | along_wig
    if not search_zone.any():
        return None
    score, nx, ny, radius = _strand_ridges(light, x, y)
    edges = _background_edges(light, score, foreground, edge_distance, reach)
    # Dense highlights remain part of the wig. Permit only thin, isolated
    # highlights within the soft boundary where the person matte is coarse.
    flank_a = _sample(light, x + nx * (radius + 3), y + ny * (radius + 3))
    flank_b = _sample(light, x - nx * (radius + 3), y - ny * (radius + 3))
    bright_bank = np.maximum(flank_a, flank_b)
    strand_contrast = light - bright_bank
    lower_envelope = cv2.morphologyEx(light, cv2.MORPH_OPEN, _kernel(6))
    bright_detail = (light > .61) & (light - lower_envelope > .14) & (lower_envelope < .64)
    ridge_density = cv2.boxFilter(((score > .010) & bright_detail).astype(np.float32), cv2.CV_32F, (19, 19))
    grouped_fringe = along_wig & (y > hy + .30 * hh) & (ridge_density > .085)
    inner_edge = _distance_to(~foreground)
    translucent = (grouped_fringe & bright_detail & (inner_edge < .22 * reach)
                   & (light - np.minimum(flank_a, flank_b) > .10))
    backlit = (along_wig & (light > .61) & ~core & ~headpiece & (skin < .22)
               & (((strand_contrast > .049) & (bright_bank < .72)) | translucent))
    if protect:
        backlit &= (hair < 1 - .54 * protect) & (distance > max(1., .07 * protect * reach))
    backlit &= ~garment | ((strand_contrast > .115) & (bright_bank < .64) & (bg > .20))
    # Do not mistake several overlapping backlit hairs for a single rail.
    structure = edges & ~grouped_fringe
    broad_a = _sample(light, x + nx * (radius + 8.), y + ny * (radius + 8.))
    broad_b = _sample(light, x - nx * (radius + 8.), y - ny * (radius + 8.))
    structure |= (np.abs(broad_a - broad_b) > .064 + 1.75 * score) & ~backlit
    # A defocused highlight has a broad center. Protect that center and its
    # rim while leaving the surrounding sharp strands eligible for repair.
    bokeh = _bokeh_guard(light, bg, edge_distance)
    structure |= bokeh
    allowed = (search_zone & ~foreground & ((bg >= .25) | (matte < .56))) | backlit
    cutoff = .012 + .030 * (1 - amount)**1.3
    seeds = (score > cutoff * np.where(backlit, .72, 1.)) & allowed & ~structure
    seeds[[0, -1]] = False
    seeds[:, [0, -1]] = False
    if not seeds.any():
        return None

    groups = cv2.dilate(seeds.astype(np.uint8), _kernel(2))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(groups, 8)
    group = labels[seeds]
    dots = np.bincount(group, minlength=count)
    strength = np.bincount(group, weights=score[seeds], minlength=count) / np.maximum(dots, 1)
    close = seeds & ((distance < max(7., .17 * reach)) | (hair > .11))
    attached = np.bincount(labels[close], minlength=count) >= 1
    pale_roots = seeds & backlit & (edge_distance < max(7., .36 * reach))
    backlight = np.bincount(labels[pale_roots], minlength=count) >= 2
    span = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = (dots >= 5) & (span >= 9) & (attached | (backlight & (dots >= 8) & (strength > .017)))
    keep[0] = False
    seeds &= keep[labels]
    if not seeds.any():
        return None
    protected_core = foreground & ~backlit
    # Continue interrupted ridges near confirmed backlit strands.
    nearby = cv2.dilate((seeds & backlit).astype(np.uint8), _kernel(4)).astype(bool)
    follow = (score > .55 * cutoff) & backlit & nearby & ~structure & (light - lower_envelope > .078)
    seeds |= follow
    mask, nearest = _grow_strands(seeds, radius, protected_core, structure)
    dense = None
    reconstruction_guard = None
    if amount > .46:
        # Treat a group of backlit fibers as a continuous translucent region.
        # Keep the opaque bright mass, clothing, and round highlights protected.
        opaque = cv2.blur((light > .91).astype(np.float32), (11, 11)) > .83
        garment_core = garment & (bg < .46)
        # Small breaks in the silhouette near a clipping highlight can be
        # classified as individual hairs. Keep that edge connected before inpainting.
        hard_surface = core | (opaque & solid_matte) | garment_core | headpiece | (skin >= .22)
        hard_surface = cv2.morphologyEx(hard_surface.astype(np.uint8), cv2.MORPH_CLOSE, _kernel(7)).astype(bool)
        ambient = cv2.morphologyEx(light, cv2.MORPH_OPEN, _kernel(12))
        fringe_support = cv2.dilate(grouped_fringe.astype(np.uint8), _kernel(8)).astype(bool)
        # Broad light transitions caused by the veil must enter the hole, too.
        # Hold architecture outside the cluster, solid subject and water highlights fixed.
        reconstruction_guard = hard_surface | opaque | bokeh | (edges & ~fringe_support)
        eligible = along_wig & ~reconstruction_guard
        eligible &= (inner_edge < .32 * reach) & (ambient < .72)
        anchors = (mask != 0) & backlit & grouped_fringe & eligible & (light > .67) & (chroma < .23)
        if np.count_nonzero(anchors) >= 24:
            radius_join = 3 + round(4 * smoothstep(.46, 1., amount))
            joined = cv2.morphologyEx(anchors.astype(np.uint8), cv2.MORPH_CLOSE, _kernel(radius_join))
            reached = cv2.dilate(joined, _kernel(radius_join + 3)).astype(bool)
            packed = cv2.blur(anchors.astype(np.float32), (23, 23)) > .145
            veil = (light - ambient) > (.096 - .065 * amount)
            dense = eligible & reached & ((joined > 0) | veil | packed)
            # Several overlapping pale fibers can look like solid hair to a
            # low-resolution segmentation. Trace the translucent outer band
            # from the confirmed cluster and retain the opaque silhouette.
            extension = float(smoothstep(.54, .97, amount))
            if extension > 0:
                light_ridges = ((score > .007) & (light > .51) & (chroma < .24)
                                & ((light - lower_envelope) > .045) & ~bokeh)
                texture = cv2.boxFilter(light_ridges.astype(np.float32), cv2.CV_32F, (19, 19))
                trace = cv2.dilate((dense | anchors).astype(np.uint8), _kernel(14 + round(8 * search))).astype(bool)
                preserve = hard_surface | opaque | bokeh
                preserve |= edges & (texture < .035)
                exposed = (search_zone & ~preserve & (hair < .70 - .22 * protect) & (chroma < .27)
                           & (inner_edge < .39 * reach) & (light > .46))
                longitudinal = (y > hy - .16 * hh) & (y < hy + max(4.1 * hh, 5.0 * hw))
                exposed &= longitudinal & ((ambient < .68) | (light - lower_envelope > .051))
                ridge_band = (texture > .026 + .025 * (1 - extension)) & trace
                ridge_band |= (texture > .084) & (edge_distance < .36 * reach)
                ridge_band &= exposed & ((light - ambient > .032) | (light - lower_envelope > .045))
                cover = cv2.morphologyEx(ridge_band.astype(np.uint8), cv2.MORPH_CLOSE, _kernel(5))
                cover = cv2.dilate(cover, _kernel(2)).astype(bool)
                dense |= exposed & cover & (trace | (texture > .048))
                reconstruction_guard = preserve
            mask |= dense.astype(np.uint8)
        mask[hard_surface | bokeh] = 0
    if exclusions:
        height, width = image.shape[:2]
        left, top, right, bottom = box
        sx, sy = patch.shape[1] / (right - left), patch.shape[0] / (bottom - top)
        keep = np.zeros(mask.shape, np.uint8)
        for stroke in exclusions:
            if not stroke.points:
                continue
            points = np.rint((np.asarray(stroke.points) * [width - 1, height - 1] - [left, top]) * [sx, sy])
            points = points.astype(np.int32)
            radius = max(1, round(stroke.radius * min(height, width) * min(sx, sy)))
            cv2.polylines(keep, [points], False, 1, 2 * radius)
            cv2.circle(keep, tuple(points[0]), radius, 1, -1)
            cv2.circle(keep, tuple(points[-1]), radius, 1, -1)
        mask[keep != 0] = 0
        if dense is not None:
            dense &= keep == 0
        if reconstruction_guard is None:
            reconstruction_guard = foreground.copy()
        reconstruction_guard |= keep != 0
        foreground |= keep != 0
    vector = np.zeros((int(nearest.max()) + 1, 2), np.float32)
    vector[nearest[seeds]] = np.stack((nx[seeds]**2 - ny[seeds]**2, 2 * nx[seeds] * ny[seeds]), axis=-1)
    return FlyawayPlan(box, mask, vector[nearest], foreground, dense, reconstruction_guard)
