"""Skin smoothing for Portrait V2 (P9a): remove the blotch band, keep pores and edges, never create contours.

What differs from the 2.3.3 path (`retouch._adjustment_maps`), and why:
  * the correction is computed on the photo's own pixels, not on a <= 1250 px proxy stretched over them;
  * it is an edge-aware band removal: the band between pore scale and blotch scale is reduced, detail finer than
    that is left in place; edges (folds, nostrils, lid lines) neither receive a correction nor vote for the local
    skin tone, and the tone is averaged only over skin of similar brightness, so a shadow edge is not blurred into
    a gradient and there is no overshoot line next to it;
  * no luminance gates and no clamp: the amount falls off only with the measured skin weight, so there is no
    boundary that follows a brightness level across a cheek;
  * chroma is corrected together with luminance, so red or sallow patches do not survive as colour-only stains;
  * 8-bit output is quantised with a fixed dither inside the corrected area, so a smoothed gradient cannot
    collapse into steps.
Sizes are relative to the face (inter-ocular distance), so the same setting looks the same at any resolution.
"""
import cv2
import numpy as np

from . import facemesh
from .parsing import INDEX, SKIN

LUMA = np.array((.2126, .7152, .0722), np.float32)
FINE, MID, BROAD = .028, .20, .55          # x inter-ocular: pore scale, blotch scale, tone-evenness scale
EDGE = .045                                # x inter-ocular: window that decides what is an edge
GUIDE = .50                                # x the band's scale: smoothing of the brightness used to compare pixels
TONE_RATIO = 3.0                           # pixels this many typical skin contrasts apart in brightness do not share a tone
EDGE_RATIO, EDGE_FLOOR = 2.5, .012         # edge = local contrast this many times the person's typical skin contrast
STRENGTH, CHROMA = 1., 1.                   # at amount 1 the whole band goes on even skin; the slider is the dose
SUPPORT = (.08, .30)                       # share of even skin inside the averaging window needed for a full correction
UNIFY = .14                                # x inter-ocular: scale of the colour differences "unify" evens out
UNIFY_WORK = 56.                           # px inter-ocular at which unify is computed (the change is smooth by construction)
UNIFY_LIMIT = (16., 30.)                   # Lab units from the person's skin colour: full effect up to the first, none past the second


def unit_px(person):
    """Reference length in analysis px: the inter-ocular distance, or an estimate from the body when there is no face."""
    if person.face is not None and getattr(person.face, 'interocular', 0) > 2:
        return float(person.face.interocular)
    if person.orientation.get('length'):
        return float(.13 * person.orientation['length'])
    return float(.03 * (person.box[3] - person.box[1]))


def weight(person, work_rgb):
    """Soft skin weight (float32 0..1) on `person.window`, analysis px: parsing skin minus facial features and occluders."""
    x0, y0, x1, y1 = person.window
    notes = []
    if person.parsing is None or person.mask is None:
        return np.zeros((y1 - y0, x1 - x0), np.float32), ['no parsing for this person']
    skin = np.isin(person.parsing, [INDEX[n] for n in SKIN]) & (person.mask >= .5)
    if person.others is not None:
        skin &= ~person.others
    out = skin.astype(np.float32)
    u = unit_px(person)
    face = person.face
    if face is not None and face.source == 'mesh':
        masks, (fx, fy), _ = facemesh.semantic_masks(face, work_rgb, (person.parsing, (x0, y0)))
        keep_out = np.zeros_like(masks['face'])
        for name in ('left_eye', 'right_eye', 'left_brow', 'right_brow', 'lips', 'mouth_inner', 'left_nostril', 'right_nostril',
                     'glasses', 'bangs', 'hand_over_face'):
            if name in masks:
                keep_out = cv2.max(keep_out, masks[name])
        grow = max(1, int(round(.03 * u)))
        keep_out = cv2.dilate(keep_out, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)))
        fh, fw = keep_out.shape
        ax0, ay0, ax1, ay1 = max(x0, fx), max(y0, fy), min(x1, fx + fw), min(y1, fy + fh)
        if ax1 > ax0 and ay1 > ay0:
            sub = out[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
            sub[keep_out[ay0 - fy:ay1 - fy, ax0 - fx:ax1 - fx] > 127] = 0
    else:
        notes.append('no face mesh: eyes, brows and lips are not excluded individually')
    # Pull the edge in a little, then feather: the border of the parsing is only accurate to a few pixels.
    shrink = max(1, int(round(.025 * u)))
    out = cv2.erode(out, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * shrink + 1, 2 * shrink + 1)))
    out = cv2.GaussianBlur(out, (0, 0), max(1., .035 * u))
    return out, notes


def _blur(x, sigma):
    return cv2.GaussianBlur(x, (0, 0), sigma)


def _wide(planes, sigma):
    """Gaussian blur of several planes with a large sigma, done at reduced size (the result is smooth by construction)."""
    h, w = planes[0].shape
    k = min(1., 4. / sigma)
    if k >= 1:
        return [_blur(p, sigma) for p in planes]
    size = (max(8, round(w * k)), max(8, round(h * k)))
    return [cv2.resize(_blur(cv2.resize(p, size, interpolation=cv2.INTER_AREA), sigma * k), (w, h), interpolation=cv2.INTER_CUBIC)
            for p in planes]


def edge_share(y, w, unit):
    """0 on even skin, towards 1 on folds, lid lines, nostril rims and the skin border: places that get no correction.

    `y` is luma with pore-scale detail already averaged out. Local contrast is taken in a small window (EDGE x
    inter-ocular; a wide one would read ordinary shading as an edge) and judged against this person's own typical
    skin contrast: real skin measured between 0.03 and 0.10 depending on lighting, stubble and resolution, so a
    fixed threshold either smooths nothing or flattens folds.
    """
    sigma = max(1., EDGE * unit)
    norm, m1, m2 = _wide([w, y * w, y * y * w], sigma)
    norm = np.maximum(norm, 1e-3)
    mean = m1 / norm
    std = np.sqrt(np.maximum(m2 / norm - mean * mean, 0))
    solid = w > .9
    typical = float(np.median(std[solid])) if solid.sum() > 64 else .03
    limit = max(EDGE_FLOOR, EDGE_RATIO * typical)
    a = std * std / (std * std + limit * limit)
    return np.clip(_wide([a], .6 * sigma)[0], 0, 1), typical


def _tone(planes, guide, votes, sigma, tone_sigma):
    """Local skin tone: for every pixel the mean of `planes` over nearby pixels OF SIMILAR BRIGHTNESS (a bilateral
    mean, computed at reduced size on a few brightness levels). Pixels across a step - the shadow under a jaw, the dark
    side of a nose - are too different to vote, so a step between two even areas is not blurred into a gradient.

    Returns (means at full size, support at full size: how much even skin of similar brightness was in reach, 0..1).
    """
    h, w = guide.shape
    k = min(1., 4. / sigma)
    size = (max(8, round(w * k)), max(8, round(h * k)))
    small = (lambda p: cv2.resize(p, size, interpolation=cv2.INTER_AREA)) if k < 1 else (lambda p: p)
    g, v = small(guide), small(votes)
    ps = [small(p) for p in planes]
    s = max(1., sigma * k)
    lo, hi = float(g.min()), float(g.max())
    count = int(np.clip(np.ceil((hi - lo) / tone_sigma) + 1, 2, 24))
    levels = np.linspace(lo, hi, count)
    step = max(1e-6, (hi - lo) / (count - 1))
    sums = [np.zeros(g.shape, np.float32) for _ in ps]
    total = np.zeros(g.shape, np.float32)
    position = (g - lo) / step
    reach = _blur(v, s)                                    # even skin of any brightness in the window
    for j, level in enumerate(levels):
        near = np.clip(1 - np.abs(position - j), 0, 1)      # linear interpolation between neighbouring levels
        if not near.any():
            continue
        r = np.exp(-.5 * ((g - level) / tone_sigma) ** 2) * v
        den = _blur(r, s)
        total += near * den
        for acc, p in zip(sums, ps):
            acc += near * _blur(r * p, s)
    up = (lambda p: cv2.resize(p, (w, h), interpolation=cv2.INTER_CUBIC)) if k < 1 else (lambda p: p)
    safe = np.maximum(total, 1e-4)
    return [up(acc / safe) for acc in sums], np.clip(up(total), 0, 1)


def correction(rgb, w, unit, amount, even=0.):
    """Change to add to gamma-encoded float RGB (H x W x 3, 0..1) for skin weight `w` and reference length `unit` px."""
    if amount <= 0 and even <= 0:
        return np.zeros_like(rgb)
    y = rgb @ LUMA
    cb, cr = rgb[..., 2] - y, rgb[..., 0] - y
    fine = max(.8, FINE * unit)
    norm_f = np.maximum(_blur(w, fine), 1e-3)
    yf, cbf, crf = (_blur(p * w, fine) / norm_f for p in (y, cb, cr))
    edge, typical = edge_share(yf, w, unit)
    flat = 1 - edge
    votes = w * flat                                      # only even skin votes for the local skin tone
    tone_sigma = max(.03, TONE_RATIO * typical)
    delta = [np.zeros_like(y) for _ in range(3)]
    for strength, scale in ((amount, MID), (even, BROAD)):
        if strength <= 0:
            continue
        # Brightness is compared on a version smoothed to a fraction of this scale: a shadow edge survives that
        # smoothing, the unevenness to be removed does not, so blotches cannot hide by voting only for themselves.
        gs = GUIDE * scale * unit
        guide = _wide([yf * w], gs)[0] / np.maximum(_wide([w], gs)[0], 1e-3) if gs > fine else yf
        (my, mcb, mcr), support = _tone([y, cb, cr], guide, votes, max(1.5 * fine, scale * unit), tone_sigma)
        # Where little even skin of similar brightness is in reach (a temple behind a spectacle arm, a strip between
        # hair strands) the local tone is a guess from a handful of pixels; the correction fades out there.
        ok = np.clip((support - SUPPORT[0]) / (SUPPORT[1] - SUPPORT[0]), 0, 1)
        # The band between pore scale and this scale, on even skin only.
        for i, (mean, fine_plane) in enumerate(((my, yf), (mcb, cbf), (mcr, crf))):
            delta[i] += strength * CHROMA ** (i > 0) * flat * ok * (mean - fine_plane)
    k = STRENGTH * np.where(w > .02, w, 0.)              # below this the pixel is not skin: exactly unchanged
    out = np.empty_like(rgb)
    y2 = delta[0] * k
    out[..., 0] = y2 + delta[2] * k
    out[..., 2] = y2 + delta[1] * k
    # Green follows from luma and the two chroma changes.
    out[..., 1] = (y2 - LUMA[0] * out[..., 0] - LUMA[2] * out[..., 2]) / LUMA[1]
    return out


def skin_line(lab, votes):
    """This person's skin colour as a function of lightness: (L0, a0, b0, da/dL, db/dL), or None with too little skin.

    Skin in shade is not just darker, it is also more saturated, so one fixed colour would grey the shadows. The
    reference is therefore a line through Lab: the typical a and b at each lightness, from the pixels that vote.
    """
    pick = votes > .6
    if int(pick.sum()) < 400:
        return None
    l, a, b = (lab[..., i][pick] for i in range(3))
    edges = np.quantile(l, np.linspace(.1, .9, 9))
    which = np.digitize(l, edges)
    rows = [(np.median(l[which == i]), np.median(a[which == i]), np.median(b[which == i]), int((which == i).sum()))
            for i in range(10) if (which == i).sum() >= 30]
    if len(rows) < 3:
        return float(np.median(l)), float(np.median(a)), float(np.median(b)), 0., 0.
    ls, as_, bs, n = (np.asarray(v, np.float64) for v in zip(*rows))
    l0 = float(np.average(ls, weights=n))
    spread = float(np.average((ls - l0) ** 2, weights=n))
    slope = lambda v: float(np.clip(np.average((ls - l0) * (v - np.average(v, weights=n)), weights=n) / max(spread, 4.), -.6, .6))
    return l0, float(np.average(as_, weights=n)), float(np.average(bs, weights=n)), slope(as_), slope(bs)


def unify(rgb, w, unit, amount, reference=None):
    """Per-channel gain (H x W x 3) that pulls the colour of skin toward this person's own skin colour, or None.

    Only colour (Lab a, b) at a scale of about UNIFY x inter-ocular and larger is moved: a red neck under a pale face,
    yellowish hands, a flushed patch. Lightness is left alone, so the shape of the face and the light on it stay, and
    so does texture (the gain is smooth). `reference` is the weight of the skin that defines the colour (the face);
    without it, or with too little of it, all of the person's skin does.
    """
    if amount <= 0:
        return None
    h, w_ = w.shape
    k = min(1., UNIFY_WORK / unit)
    size = (max(8, round(w_ * k)), max(8, round(h * k)))
    shrink = lambda plane: cv2.resize(plane, size, interpolation=cv2.INTER_AREA) if k < 1 else plane
    small, ws = np.clip(shrink(rgb), 0, 1), shrink(w)
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2Lab)
    line = skin_line(lab, shrink(reference)) if reference is not None else None
    if line is None:
        line = skin_line(lab, ws)
    if line is None:
        return None
    l0, a0, b0, sa, sb = line
    off_a = lab[..., 1] - (a0 + sa * (lab[..., 0] - l0))
    off_b = lab[..., 2] - (b0 + sb * (lab[..., 0] - l0))
    sigma = max(1., UNIFY * unit * k)
    norm = np.maximum(_blur(ws, sigma), 1e-3)
    off_a, off_b = _blur(off_a * ws, sigma) / norm, _blur(off_b * ws, sigma) / norm
    # Far from the skin colour it is probably not skin colour at all (a tattoo, body paint, a coloured light): leave it.
    trust = np.clip((UNIFY_LIMIT[1] - np.hypot(off_a, off_b)) / (UNIFY_LIMIT[1] - UNIFY_LIMIT[0]), 0, 1)
    move = float(min(1., amount)) * trust * np.clip(ws, 0, 1)
    lab[..., 1] -= move * off_a
    lab[..., 2] -= move * off_b
    gain = (np.clip(cv2.cvtColor(lab, cv2.COLOR_Lab2RGB), 0, 1) + .02) / (small + .02)
    if k < 1:
        gain = cv2.resize(gain, (w_, h), interpolation=cv2.INTER_LINEAR)
    return gain


def dither(shape, origin=(0, 0)):
    """Fixed triangular noise in (-1, 1) LSB keyed to absolute pixel position: preview tiles and exports agree."""
    y0, x0 = origin[1], origin[0]
    ys = (np.arange(y0, y0 + shape[0], dtype=np.uint32)[:, None] * np.uint32(0x9E3779B1))
    xs = (np.arange(x0, x0 + shape[1], dtype=np.uint32)[None] * np.uint32(0x85EBCA77))
    out = []
    for salt in (0x27D4EB2F, 0x165667B1):
        v = ys ^ xs ^ np.uint32(salt)
        v ^= v >> np.uint32(15)
        v *= np.uint32(0x2C1B3C6D)
        v ^= v >> np.uint32(12)
        v *= np.uint32(0x297A2D39)
        v ^= v >> np.uint32(15)
        out.append((v >> np.uint32(8)).astype(np.float32) / float(1 << 24))
    return out[0] - out[1]


def to_dtype(values, dtype, touched=None, origin=(0, 0)):
    """Float 0..1 -> dtype. 8-bit gets the fixed dither where `touched` (H x W bool) says the pixels were smoothed."""
    if dtype == np.uint16:
        return np.rint(np.clip(values, 0, 1) * 65535).astype(np.uint16)
    if dtype == np.uint8:
        v = values * 255
        if touched is not None and touched.any():
            v = v + (dither(values.shape[:2], origin) * touched)[..., None]
        return np.clip(np.rint(v), 0, 255).astype(np.uint8)
    return values.astype(dtype)


def smooth(image, photo, person, work_rgb, amount, even=0., unify_amount=0.):
    """Smoothed full-resolution region of one person: (x0, y0, patch in the image's dtype) or None.

    `image` is the oriented photo (uint8, uint16 or float), `work_rgb` the uint8 analysis frame the person was found in.
    """
    if (amount <= 0 and even <= 0 and unify_amount <= 0) or person.parsing is None:
        return None
    w_small, _ = weight(person, work_rgb)
    if not np.any(w_small > .05):
        return None
    k = photo.scale
    wx0, wy0, wx1, wy1 = person.window
    ys, xs = np.nonzero(w_small > .02)
    unit = unit_px(person)
    pad = int(np.ceil(1.2 * BROAD * unit)) + 2
    ax0, ay0 = max(wx0, wx0 + xs.min() - pad), max(wy0, wy0 + ys.min() - pad)
    ax1, ay1 = min(wx1, wx0 + xs.max() + pad + 1), min(wy1, wy0 + ys.max() + pad + 1)
    h, w = image.shape[:2]
    x0, y0 = int(np.floor(ax0 * k)), int(np.floor(ay0 * k))
    x1, y1 = min(w, int(np.ceil(ax1 * k))), min(h, int(np.ceil(ay1 * k)))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    crop = image[y0:y1, x0:x1]
    scale = 255. if crop.dtype == np.uint8 else 65535. if crop.dtype == np.uint16 else 1.
    rgb = crop.astype(np.float32) / scale
    wf = cv2.resize(w_small[ay0 - wy0:ay1 - wy0, ax0 - wx0:ax1 - wx0], (x1 - x0, y1 - y0),
                    interpolation=cv2.INTER_LINEAR if k >= 1 else cv2.INTER_AREA)
    if unify_amount > 0:
        face = (person.parsing == INDEX['face']).astype(np.float32) * w_small
        ff = cv2.resize(face[ay0 - wy0:ay1 - wy0, ax0 - wx0:ax1 - wx0], (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
        gain = unify(rgb, wf, unit * k, float(unify_amount), ff)
        if gain is not None:
            rgb = np.where((wf > .02)[..., None], rgb * gain, rgb)      # not skin: exactly unchanged
    delta = correction(rgb, wf, unit * k, float(amount), float(even))
    patch = to_dtype(rgb + delta, crop.dtype, wf > .02, (x0, y0))
    return x0, y0, patch
