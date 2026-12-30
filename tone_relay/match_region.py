"""追色 on chosen parts of the person only: skin, hair (a wig), clothes (3.3).

Where the parts are is found once per photo, on the frame the preview, the 100 % view and the export share
(`light_scene.picture`), with the segmentation network that is part of the program (`portrait_segments`). It sees the
photo as a whole and once more the head of each person on its own: on the whole frame it takes most of a wig for
clothes, on the head it knows the wig from the hat, the horns and the ears worn on it.

The outline follows the photo, not the network's cells: a guided filter gives, for each place, the plane in colour that
best tells the part from what is beside it. The planes are kept, not the outline: the full-size frame is then
measured with its own pixels, and a hair is as thin in the file as it is in the photo (`Outline.rows`).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from threading import Lock

import cv2
import numpy as np
from PIL import Image

from .ai_masks import _resized, _u2net
from .color import Reach, apply_cube, as_float, build_cube, fit_match, lab_to_rgb, rgb_to_lab, smoothstep
from .imaging import resize_photo

PARTS = ('skin', 'hair', 'clothes')
TITLES = {'skin': '皮膚', 'hair': '頭髮', 'clothes': '服裝'}
WORK = 900                  # px of the long side on which the network's answers are put together
HEADS = 6                   # people looked at on their own
LEAST = .0015               # of the frame: less than this of a part is no part (a mistake of the network, a passer-by)
ENOUGH = 300                # pixels (at WORK) for a fit
RADIUS, FLATNESS = .012, 4e-4       # of the guided filter: its half width in long sides, its regularisation
LOW, HIGH = .12, .92        # where the outline begins and is full

# How far a part may be taken to the colours of the same part of the reference. The usual limits are for a whole photo,
# where a colour that has to move far is another thing. A wig is one material: with them pink stopped at grey on its way
# to turquoise. Skin and clothes keep the light they stand in (a black coat that became half as light as a white dress
# showed its noise). And a plain white shirt has only folds where the reference has a blue and white costume: without the
# last two limits the folds became blue spots.
REACH = {'skin': Reach(.5, 1., 1.6, .4), 'hair': Reach(1., 3., 1.8, .6), 'clothes': Reach(.5, 1., 1.6, .4)}
WHOLLY = .75                # of the part's colourfulness: from there on a pixel is all of it (`_own_colour`)
SKIN_TURN, SKIN_PALE, SKIN_RICH = 18., .7, 1.7      # skin: degrees of hue, least and most colourfulness (of its own)
SAMPLES = 23000             # pixels of the reference a fit is made from (color.sample_pixels)


def clean(value):
    """The parts a stored or given setting names, in their order; () is the whole photo. With them stands, where the match is
    for one person only, his place in the photo (`at`): '@x,y', which 3.1 leaves out as a part it does not know."""
    if not isinstance(value, (list, tuple)):
        return ()
    parts, place = tuple(part for part in PARTS if part in value), who(value)
    return at(parts, place) if parts else ()


def who(parts):
    """The place (x, y) in fractions of the frame of the one person the parts are of, or None: of everybody."""
    for item in parts or ():
        if isinstance(item, str) and item.startswith('@'):
            try:
                x, y = map(float, item[1:].split(','))
            except ValueError:
                continue
            if 0 <= x <= 1 and 0 <= y <= 1:
                return x, y
    return None


def at(parts, place):
    """The parts, of the person at a place (one_person.py), or of everybody (None)."""
    parts = tuple(part for part in PARTS if part in parts)
    return parts if place is None or not parts else (*parts, '@{:.5f},{:.5f}'.format(*place))


def for_photo(parts, own):
    """The parts a match for many photos is on, for the photo whose parts are `own`: of the person who was chosen on that photo,
    else of everybody (another photo's person stands elsewhere)."""
    return at(parts, who(own))


def moved(parts, point):
    """The parts with the person's place taken to another frame (frame_change.py)."""
    place = who(parts)
    return parts if place is None else at(parts, tuple(min(max(value, 0.), 1.) for value in point(place)))


def listed(parts):
    parts = tuple(parts)
    return '、'.join(TITLES[part] for part in PARTS if part in parts)


def _read(image):
    """The class probabilities of a picture and of its mirror image, averaged (256 x 256 x 6)."""
    from .portrait_segments import _segment_rgb
    mirrored = _segment_rgb(np.ascontiguousarray(image[:, ::-1]))[:, ::-1]
    return (_segment_rgb(image) + mirrored) * .5


def _ramp(length, first, last):
    """1 in the middle of a window, 0 at its ends; no fall where the window ends with the photo."""
    place = np.linspace(-1, 1, length, dtype=np.float32)
    away = np.where((place < 0) & first | (place > 0) & last, 0., np.abs(place))
    return 1 - smoothstep(.70, 1., away)


def _look_closer(image, classes, box):
    """Read a window of the photo on its own and lay the answer over `classes`, faded out along its edge."""
    h, w = image.shape[:2]
    x0, y0, x1, y1 = (max(0, round(box[0])), max(0, round(box[1])), min(w, round(box[2])), min(h, round(box[3])))
    if min(x1 - x0, y1 - y0) < 24 or (x1 - x0) * (y1 - y0) > .8 * w * h:
        return
    found = cv2.resize(_read(image[y0:y1, x0:x1]), (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
    fade = np.minimum(_ramp(y1 - y0, y0 == 0, y1 == h)[:, None], _ramp(x1 - x0, x0 == 0, x1 == w)[None])[..., None]
    window = classes[y0:y1, x0:x1]
    seen = window[..., 1].copy()
    window += (found - window) * fade
    # Hair that either reading saw is hair: what the network does wrong with a wig is to miss it.
    hair = np.maximum(window[..., 1], seen * (1 - window[..., 2] - window[..., 3]))
    window *= ((1 - hair) / np.maximum(1 - window[..., 1], 1e-3))[..., None]
    window[..., 1] = hair


def _classes(image, faces):
    h, w = image.shape[:2]
    classes = cv2.resize(_read(image), (w, h), interpolation=cv2.INTER_LINEAR)
    heads = []
    for face in sorted(faces, key=lambda row: row[2] * row[3], reverse=True)[:HEADS]:
        x, y, fw, fh = face[:4] * [w, h, w, h]
        if max(fw, fh) >= 14:
            heads.append((x + fw / 2, y, max(fw, fh)))
    # A head seen from behind has no face: the larger pieces of hair that belong to none are looked at as well.
    count, _, stats, _ = cv2.connectedComponentsWithStats((classes[..., 1] > .5).astype(np.uint8))
    for index in sorted(range(1, count), key=lambda i: -stats[i, cv2.CC_STAT_AREA])[:3]:
        x, y, bw, bh, area = stats[index]
        middle, high = x + bw / 2, y + .3 * bh
        if area >= LEAST * w * h and not any(abs(middle - c) < 1.3 * s and -s < high - t < 2.1 * s for c, t, s in heads):
            heads.append((middle, y + .1 * bh, max(bw, .8 * bh) * .8))
    for reach, up, down in ((1.3, 1., 2.1), (1., .8, 1.4)):         # the head with the shoulders, then the head
        for centre, top, size in reversed(heads):                   # (the nearest person last: it is on top)
            _look_closer(image, classes, (centre - reach * size, top - up * size, centre + reach * size, top + down * size))
    return classes


def _alike(lab, colours, reach=.06):
    """How far each pixel has the colour of the given ones (0..1): their hue and chroma, and their range of lightness."""
    middle = np.median(colours, axis=0)
    spread = np.maximum(1.4826 * np.median(np.abs(colours[:, 1:] - middle[1:]), axis=0), .012)
    dark, light = np.quantile(colours[:, 0], (.05, .95))
    alike = 1 - smoothstep(2., 3.2, np.sqrt((((lab[..., 1:] - middle[1:]) / spread) ** 2).sum(-1)))
    return (alike * smoothstep(dark - .10 - reach, dark - reach, lab[..., 0])
            * (1 - smoothstep(light + reach, light + .10 + reach, lab[..., 0])))


def _joined(alike, own):
    """What of `alike` hangs together with the pixels `own`."""
    found = cv2.morphologyEx((alike > .4).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    _, pieces = cv2.connectedComponents(found | own.astype(np.uint8), connectivity=4)
    kept = np.unique(pieces[own])
    return np.where(np.isin(pieces, kept[kept > 0]), alike, 0)


def _hidden_wig(lab, classes, face):
    """The pixels round a face that are a wig although the network calls all of it clothes (long white hair): they
    lie above the forehead and beside the cheeks in one colour, and the costume below has others. A hat is not
    beside the cheeks, and a hood has the colour of the coat it belongs to."""
    h, w = lab.shape[:2]
    x, y, fw, fh = face[:4] * [w, h, w, h]
    size, centre = max(fw, fh), x + fw / 2

    def window(x0, y0, x1, y1):
        mask = np.zeros((h, w), bool)
        mask[max(0, round(y + y0 * size)):max(0, round(y + y1 * size)),
             max(0, round(centre + x0 * size)):max(0, round(centre + x1 * size))] = True
        return mask
    worn = classes[..., 4] > .6
    above = window(-.45, -.35, .45, .05)
    person = above & (classes[..., 0] < .5)
    if (person.sum() < .2 * max(1, above.sum()) or (worn & above).sum() < .6 * person.sum()
            or classes[window(-1., -.4, 1., 1.), 1].mean() > .15):
        return None
    alike = _alike(lab, lab[worn & above]) > .5
    beside = [window(-1., .3, -.6, 1.), window(.6, .3, 1., 1.)]
    if not any((worn & side & alike).sum() >= .5 * max(1, side.sum()) for side in beside):
        return None
    costume = worn & window(-20., 1.6, 20., 40.)
    if (costume & ~alike).sum() < .3 * max(1, costume.sum()):
        return None
    return worn & alike & (above | beside[0] | beside[1])


def _hair_taken_for_clothes(image, classes, faces):
    """The hair, with the part of a wig the network calls clothes: what has the wig's own colour and is joined to the
    hair it did find (a ponytail to the knees). For coloured hair only: black hair on a black coat, or a white wig on
    a white dress, cannot be told apart by colour."""
    hair = classes[..., 1]
    lab = cv2.GaussianBlur(rgb_to_lab(as_float(image)), (0, 0), 1.5)
    may_be = classes[..., 1] + classes[..., 4] > .5
    grown, subject = hair.copy(), None
    sure = hair > .6
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        cv2.dilate(sure.astype(np.uint8), np.ones((9, 9), np.uint8)))
    for index in range(1, count):
        own = sure & (labels == index)
        if own.sum() < LEAST * .5 * hair.size:
            continue
        a, b = np.median(lab[own], axis=0)[1:]
        if np.hypot(a, b) < .06:
            continue
        # Brown, blond and red are the colours of leather, wood and wool too: only gaps are filled there.
        natural = 15 < np.degrees(np.arctan2(b, a)) % 360 < 100
        size = np.sqrt(own.sum())
        away = cv2.distanceTransform((~own).astype(np.uint8), cv2.DIST_L2, 5)
        alike = _alike(lab, lab[own])
        grown = np.maximum(grown, np.where(away < size * (.5 if natural else 6.), _joined(alike * may_be, own), 0))
        if natural:
            continue
        # Hair that stands up is taken for the background: near the rest of it, when the subject network counts it in.
        beyond = np.where(away < size, _joined(alike, own), 0) * ~may_be
        if (beyond > .5).sum() > .5 * LEAST * hair.size:
            if subject is None:
                subject = _resized(_u2net(image, 'subject'), hair.shape[::-1])
            grown = np.maximum(grown, beyond * smoothstep(.5, .8, subject))
    for face in faces[:HEADS]:
        own = _hidden_wig(lab, classes, face)
        if own is not None:
            grown = np.maximum(grown, _joined(_alike(lab, lab[own], .12) * may_be, own))
    return grown


def _eyes(image, faces):
    """The openings of the eyes: they keep their colour when the skin round them gets another. (Lips go with the skin:
    left out they stood out lilac in a face that had become warm.)"""
    from .portrait_landmarks import face_outlines
    h, w = image.shape[:2]
    mask = np.zeros((h, w), np.float32)
    for pair in face_outlines(image, faces)[1]:
        for opening in pair:
            if opening is not None:
                cv2.fillPoly(mask, [np.round(np.asarray(opening, np.float32) * (w, h) * 16).astype(np.int32)], 1., cv2.LINE_AA, 4)
    return cv2.GaussianBlur(mask, (0, 0), .8)


class _Guide:
    """A guided filter over the colours of a picture (He et al.): the statistics that all parts share."""

    def __init__(self, image):
        self.image = as_float(image)
        self.radius = max(2, round(RADIUS * max(image.shape[:2])))
        r, g, b = (self.image[..., c] for c in range(3))
        self.mean = tuple(map(self.box, (r, g, b)))
        mr, mg, mb = self.mean
        rr, rg, rb = self.box(r * r) - mr * mr + FLATNESS, self.box(r * g) - mr * mg, self.box(r * b) - mr * mb
        gg, gb, bb = self.box(g * g) - mg * mg + FLATNESS, self.box(g * b) - mg * mb, self.box(b * b) - mb * mb + FLATNESS
        # The inverse of the symmetric 3 x 3 matrix of every place, by its cofactors.
        a, b, c = gg * bb - gb * gb, rb * gb - rg * bb, rg * gb - rb * gg
        d, e, f = rr * bb - rb * rb, rb * rg - rr * gb, rr * gg - rg * rg
        share = 1 / np.maximum(rr * a + rg * b + rb * c, 1e-12)
        self.inverse = tuple(plane * share for plane in (a, b, c, d, e, f))

    def box(self, plane):
        side = 2 * self.radius + 1
        return cv2.blur(plane, (side, side))

    def planes(self, mask):
        """(a, b, c, d): at each place the part is a·red + b·green + c·blue + d."""
        mean = self.box(mask)
        cr, cg, cb = (self.box(self.image[..., c] * mask) - self.mean[c] * mean for c in range(3))
        a, b, c, d, e, f = self.inverse
        x, y, z = a * cr + b * cg + c * cb, b * cr + d * cg + e * cb, c * cr + e * cg + f * cb
        rest = mean - x * self.mean[0] - y * self.mean[1] - z * self.mean[2]
        return tuple(self.box(plane) for plane in (x, y, z, rest))


class Outline:
    """Where one part is, for a frame of any size of the photo it was found on."""

    def __init__(self, planes, mask):
        h, w = mask.shape
        self.planes = tuple(Image.fromarray(plane.astype(np.float32)) for plane in planes)
        rows, columns = (np.flatnonzero((mask > .02).any(axis)) for axis in (1, 0))
        reach = 2 * max(2, round(RADIUS * max(h, w))) + 2       # as far as the filter carries the part
        self.top, self.bottom = max(0, rows[0] - reach) / h, min(h, rows[-1] + 1 + reach) / h
        self.left, self.right = max(0, columns[0] - reach) / w, min(w, columns[-1] + 1 + reach) / w

        self.strands = None

    def take(self, strands):
        """Follow coloured hair to its tips, beyond where the network saw it."""
        self.strands = strands
        top, bottom, left, right = strands.box
        self.top, self.bottom = min(self.top, top), max(self.bottom, bottom)
        self.left, self.right = min(self.left, left), max(self.right, right)

    def columns(self, width):
        return int(self.left * width), min(width, int(np.ceil(self.right * width)))

    def rows(self, guide, shape, y, stop):
        """(first column, the part's share of the pixels y..stop from there on), or None where there is none of it.
        `guide`: those rows of the frame (sRGB)."""
        there = self.shares(guide, shape, y, stop)
        return there and there[:2]

    def shares(self, guide, shape, y, stop):
        """`rows`, with what `Strands.rows` says of the rim or None."""
        h, w = shape
        if stop <= self.top * h or y >= self.bottom * h:
            return None
        x0, x1 = self.columns(w)
        plane = self.planes[0]
        window = (x0 * plane.width / w, y * plane.height / h, x1 * plane.width / w, min(plane.height, stop * plane.height / h))
        a, b, c, d = (np.asarray(item.resize((x1 - x0, stop - y), Image.Resampling.BILINEAR, box=window))
                      for item in self.planes)
        colours = as_float(guide[:, x0:x1])
        share = a * colours[..., 0] + b * colours[..., 1] + c * colours[..., 2] + d
        share = smoothstep(LOW, HIGH, share).astype(np.float32)
        if self.strands is None:
            return x0, share, None
        share, *rim = self.strands.rows(guide, share, x0, shape, y, stop)
        return x0, share.astype(np.float32), rim


def _mean_of(values, chosen, *sigmas):
    """At each place the mean of the `chosen` ones near it, further away the wider the sigma."""
    chosen = chosen.astype(np.float32)
    overall = (values * chosen[..., None]).sum((0, 1)) / max(float(chosen.sum()), 1.)
    total, weight = overall[None, None] * 1e-4, 1e-4
    for sigma in sigmas:
        share = 1. if sigma == sigmas[0] else .03
        total = total + cv2.GaussianBlur(values * chosen[..., None], (0, 0), sigma) * share
        weight = weight + cv2.GaussianBlur(chosen, (0, 0), sigma)[..., None] * share
    return (total / weight).astype(np.float32)


class Strands:
    """The edge of coloured hair, told by its colour: a pixel there is part hair and part what is behind it, and on the
    line between those two colours its place is the share of the hair. What lies off that line (a red ribbon beside a
    pink wig) is neither. Only where the two colours differ enough; elsewhere the guided outline stays."""

    def __init__(self, image, mask, share, eyes):
        h, w = mask.shape
        lab = rgb_to_lab(as_float(image))
        hairy = (mask > .5).astype(np.uint8)
        inside, outside = (cv2.distanceTransform(side, cv2.DIST_L2, 5) for side in (hairy, 1 - hairy))
        core = (inside > 3) & (share > .9)
        if core.sum() < ENOUGH:
            core = hairy > 0
        # What is worn in it (a ribbon the network took for hair) is narrow and has another colour than the hair round it.
        wide = _mean_of(lab, core, 45)[..., 1:]
        apart = np.linalg.norm(lab[..., 1:] - wide, axis=-1) / np.maximum(np.linalg.norm(wide, axis=-1), .06) > .5
        apart &= cv2.morphologyEx(apart.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))) == 0
        core &= ~cv2.dilate(apart.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        # The deeper inside the surer: at a blurred edge the first pixels are part wall already.
        core = core * np.clip((inside - 2) / 14, .02, 1).astype(np.float32)
        hair = _mean_of(lab, core, 12, 45)
        colour = np.hypot(hair[..., 1], hair[..., 2])
        ab = lab[..., 1:] / self.shade(lab[..., 0], hair[..., 0])[..., None]
        alike = (ab * hair[..., 1:]).sum(-1) / np.maximum(colour, 1e-3) ** 2
        # (skin beside a pink wig has much of its hue: it counts as what is behind from a few pixels on)
        behind = ((outside > 2) & (outside < 60) & ((alike < .4) | (outside > 5) & (mask < .05)) & (eyes < .5)).astype(np.float32)
        behind = _mean_of(lab, behind * np.clip(outside / 10, 0, 1), 7, 30)[..., 1:]
        line = hair[..., 1:] - behind
        length = np.hypot(line[..., 0], line[..., 1])
        a, b = (line[..., k] / np.maximum(length, 1e-3) ** 2 for k in (0, 1))
        self.maps = {'a': a, 'b': b, 'c': -(a * behind[..., 0] + b * behind[..., 1]),
                     'light': hair[..., 0],
                     **{name: hair[..., k] / np.maximum(colour, 1e-3) ** 2 for name, k in (('u', 1), ('v', 2))},
                     'strong': smoothstep(.06, .09, colour)}
        across = np.maximum(colour, 1e-3)
        p, q = -line[..., 1] / np.maximum(length, 1e-3) / across, line[..., 0] / np.maximum(length, 1e-3) / across
        self.maps |= {'p': p, 'q': q, 'r': -(p * behind[..., 0] + q * behind[..., 1])}
        certain = smoothstep(.06, .09, colour) * smoothstep(.06, .09, length)
        near = (1 - smoothstep(12, 22, outside)) * (1 - eyes)
        amount = self._amount(lab, self.maps)[0]
        linked = ((amount * near * certain > .12) | (hairy > 0)).astype(np.uint8)
        _, pieces = cv2.connectedComponents(linked, connectivity=8)
        joined = np.isin(pieces, np.unique(pieces[hairy > 0])) & (linked > 0)
        near *= cv2.GaussianBlur(cv2.dilate(joined.astype(np.float32), np.ones((5, 5), np.uint8)), (0, 0), 1.)
        self.maps |= {'near': near * certain, 'rim': (1 - smoothstep(5, 13, inside)) * certain}
        self.maps = {name: Image.fromarray(plane.astype(np.float32)) for name, plane in self.maps.items()}
        self.core = core            # (how sure it is that a pixel is hair alone)
        rows, columns = (np.flatnonzero(((near * certain) > .02).any(axis)) for axis in (1, 0))
        self.box = (rows[0] / h, (rows[-1] + 1) / h, columns[0] / w, (columns[-1] + 1) / w) if len(rows) else None

    @staticmethod
    def shade(light, hair):
        """Hair in the shade has its colour weaker by as much as it is darker."""
        return np.clip(light / np.maximum(hair, .05), .3, 1.)

    def _amount(self, lab, maps):
        """(share of the hair, how dark it is, how far it is something of another hue) of each pixel."""
        shade = self.shade(lab[..., 0], maps['light'])
        # (at most to the hair's own colourfulness: near black a blue is as blue as it can be already)
        colour = np.hypot(lab[..., 1], lab[..., 2])
        more = np.clip(1 / (colour * np.hypot(maps['u'], maps['v']) + 1e-6), 1., 1 / shade)
        x, y = lab[..., 1] * more, lab[..., 2] * more
        along = maps['a'] * x + maps['b'] * y + maps['c']
        across = np.abs(maps['p'] * x + maps['q'] * y + maps['r'])
        lit = smoothstep(.015, .04, colour)      # (black has no hue to go by)
        # As colourful as the hair and of another hue: not the hair, whatever is behind it.
        ahead, aside = maps['u'] * x + maps['v'] * y, np.abs(maps['u'] * y - maps['v'] * x)
        vivid = np.hypot(ahead, aside)
        other = smoothstep(.42, .65, aside) * smoothstep(.8, 1.1, vivid) * maps['strong'] * lit
        other = np.where(ahead < 0, np.maximum(other, smoothstep(.5, .8, vivid) * maps['strong']), other)
        return np.clip((along - .08) / .8, 0, 1) * (1 - smoothstep(.35, .7, across)) * lit * (1 - other), shade, other

    def rows(self, guide, share, x0, shape, y, stop):
        """For the pixels of `share`: (their share of the part, how far the rim's rule holds, the hair's share by its
        colour, shade)."""
        h, w = shape
        width = share.shape[1]
        plane = self.maps['a']
        window = (x0 * plane.width / w, y * plane.height / h, (x0 + width) * plane.width / w, min(plane.height, stop * plane.height / h))
        maps = {name: np.asarray(item.resize((width, stop - y), Image.Resampling.BILINEAR, box=window))
                for name, item in self.maps.items()}
        amount, shade, off = self._amount(rgb_to_lab(as_float(guide[:, x0:x0 + width])), maps)
        rim, near = maps['rim'], maps['near']
        inner = (share + (np.maximum(share, amount) - share) * near) * (1 - off)
        return inner * (1 - rim) + amount * near * rim, rim, amount * near, shade


class OneOutline:
    """An outline, of one person only: `share` (0..1) says which pixels are his."""

    def __init__(self, outline, share):
        self.outline, self.own = outline, Image.fromarray(share)
        self.strands = None if outline.strands is None else _Core(cv2.resize(share, outline.strands.core.shape[::-1]) * outline.strands.core)

    def rows(self, guide, shape, y, stop):
        there = self.shares(guide, shape, y, stop)
        return there and there[:2]

    def shares(self, guide, shape, y, stop):
        there = self.outline.shares(guide, shape, y, stop)
        if there is None:
            return None
        x0, share, rim = there
        return x0, share * _window((self.own,), shape, x0, share.shape[1], y, stop)[..., 0], rim


@dataclass(frozen=True, eq=False)
class _Core:
    core: np.ndarray        # (what `_shift` asks of Strands)


_TELLING = Lock()


@dataclass(frozen=True, eq=False)
class Parts:
    """The parts of the person on one photo: only those it shows."""
    outlines: dict          # {part: Outline}
    picture: np.ndarray     # the frame they were found on, at WORK
    # 'people': who is on it, once somebody has asked; 'skin': (the skin of a face, other skin) of `picture`, by the network
    held: dict = field(default_factory=dict)

    def of(self, place, known=False):
        """Those of the one person at a place (`who`); with None the parts of everybody, as they are. `known`: only when the
        persons have been told apart already, else None (for the interface thread)."""
        if place is None:
            return self
        with _TELLING:
            if 'people' not in self.held:
                if known:
                    return None
                from . import one_person
                from .portrait_segments import segment_portrait
                from .retouch import detect_faces
                faces = detect_faces(self.picture)
                self.held['people'] = one_person.find(self.picture, faces, segment_portrait(self.picture, faces))
            people = self.held['people']
        number = people.match((place,)).get(place)
        if number is None:
            return Parts({}, self.picture)
        own = people.share(number, people.labels.shape, .05)
        outlines = {part: OneOutline(outline, own) for part, outline in self.outlines.items()
                    if (self.share(part) * own > .5).mean() >= LEAST / 4}
        return Parts(outlines, self.picture, {'skin': self.held['skin']} if 'skin' in self.held else {})

    def share(self, part):
        """The part's share of each pixel of `picture`."""
        shape = self.picture.shape[:2]
        whole = np.zeros(shape, np.float32)
        x0, found = self.outlines[part].rows(self.picture, shape, 0, shape[0])
        whole[:, x0:x0 + found.shape[1]] = found
        return whole

    def core(self, part):
        """The pixels a fit is made from: those of the part alone, without its edge where it is wide enough to have
        one to spare. None: the photo does not show the part."""
        if part not in self.outlines:
            return None
        share = self.share(part)
        for least, side in ((.9, 7), (.9, 3), (.9, 1), (.6, 1)):
            inner = cv2.erode((share > least).astype(np.uint8), np.ones((side, side), np.uint8), borderValue=1)
            if inner.sum() >= ENOUGH:
                return inner.astype(bool)
        return None


def look(image):
    """The parts on a picture (uint16 RGB of any size)."""
    from .retouch import detect_faces
    small = resize_photo(image, WORK)
    faces = detect_faces(small)
    classes = _classes(small, faces)
    hair = _hair_taken_for_clothes(small, classes, faces)
    kept = 1 - _eyes(small, faces) if len(faces) else np.ones_like(hair)
    masks = {'skin': (classes[..., 2] + classes[..., 3]) * kept, 'hair': hair,
             'clothes': np.minimum(classes[..., 4] + classes[..., 5], 1 - hair)}
    guide, outlines = _Guide(small), {}
    for part, mask in masks.items():
        if (mask > .5).mean() >= LEAST:
            planes = guide.planes(mask.astype(np.float32))
            if part == 'skin':
                # (their outline is that of the face's own mesh; the white of an eye has too much of the skin's colour for the
                # filter)
                planes = tuple(plane * kept for plane in planes)
            outlines[part] = Outline(planes, mask)
    parts = Parts(outlines, small, {'skin': (classes[..., 3] > .6, classes[..., 2] > .6)})
    if 'hair' in outlines:
        strands = Strands(small, hair, parts.share('hair'), 1 - kept)
        if strands.box is not None:
            outlines['hair'].take(strands)
    return parts


def known(frame, portrait, strokes, analysis):
    """`on_photo` when somebody has asked for it before, else None. For the interface thread."""
    from . import light_scene
    return light_scene.found(frame, '_match_parts', None, portrait, strokes, analysis)


def on_photo(frame, portrait, strokes, analysis, **options):
    """The parts of a photo: on the frame and with the retouching that decide where things are (light_scene.py), so
    that the preview, the 100 % view, the export and the fit have the same."""
    from . import light_scene
    return light_scene.found(frame, '_match_parts', look, portrait, strokes, analysis, **options)


# --- the fit ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class PartFit:
    part: str
    match: object           # color.Match
    shown: bool = True      # False: the reference does not show this part, the match is of the whole photos


class Reference:
    """The parts of one reference photo or of several with their weights."""

    def __init__(self, images, weights=None):
        weights = [1.] * len(images) if weights is None else weights
        self.photos = tuple((look(image), float(weight)) for image, weight in zip(images, weights) if weight > 0)

    def pixels(self, part=None):
        """The pixels of a part (of everything) in all the photos that show it, each photo's by its weight, as an
        image of one column; None where none does."""
        chosen = [(photo.picture, photo.core(part) if part else np.ones(photo.picture.shape[:2], bool), weight)
                  for photo, weight in self.photos]
        chosen = [item for item in chosen if item[1] is not None]
        if not chosen:
            return None
        total = sum(weight for *_, weight in chosen)
        taken = []
        for picture, mask, weight in chosen:
            places = np.flatnonzero(mask)
            wanted = max(1, round(SAMPLES * weight / total))
            taken.append(picture.reshape(-1, 3)[places[np.linspace(0, len(places) - 1, wanted).astype(int)]])
        return np.concatenate(taken)[:, None]


def _still_skin(match):
    """The match of the skin, with the colour it leads to held where skin can be: near the skin's own hue, neither grey
    nor glaring. The reference's skin stands in another light, or is a hand and a neck in the shade: from pink skin to
    its brown at the lightness of the pink is olive grey."""
    if match.chroma is None:
        return match
    rows = match.chroma.copy()
    own, to = rows[:, 1:3], rows[:, 1:3] + rows[:, 3:5]
    middle = np.median(own, axis=0)
    # (white make-up, a blown forehead: no hue of its own, then that of the skin as a whole or of skin)
    base = np.where(np.hypot(*own.T)[:, None] > .025, own, middle if np.hypot(*middle) > .025 else (.032, .035))
    hue, strength = np.degrees(np.arctan2(base[:, 1], base[:, 0])), np.hypot(*base.T)
    turn = (np.degrees(np.arctan2(to[:, 1], to[:, 0])) - hue + 180) % 360 - 180
    hue = np.radians(hue + SKIN_TURN * np.tanh(turn / SKIN_TURN))
    size = np.clip(np.hypot(*to.T), SKIN_PALE * strength, np.maximum(SKIN_RICH * strength, .05))
    rows[:, 3:5] = np.column_stack((np.cos(hue) * size, np.sin(hue) * size)) - own
    return replace(match, chroma=rows)


def fit(whole, photo, reference, mode):
    """`whole`, the match of the whole photo, with a fit for each part the photo shows, from the pixels of that part in
    both photos ('aligned': the places it covers in both). In 'scene' too the parts are fitted as a palette: what that
    mode allows itself moves the colour of a wig by 0.2 to 1.6 (OKLab x100), which nobody sees.
    A part the reference does not show gets the palette of the whole reference, fitted for the whole photo."""
    fits = []
    everything = None
    for part in PARTS:
        own = photo.core(part)
        if own is None:
            continue
        if mode == 'aligned':
            other = reference.photos[0][0]
            try:
                fits.append(PartFit(part, fit_match(photo.picture, other.picture, mode, (own, other.core(part)))))
            except (ValueError, AttributeError):        # (too few places in common, another shape)
                fits.append(PartFit(part, replace(whole, parts=None), False))
            continue
        pixels = reference.pixels(part)
        if pixels is None:
            if everything is None:
                everything = fit_match(photo.picture, reference.pixels(), 'distribution')
            fits.append(PartFit(part, everything, False))
        else:
            found = fit_match(photo.picture, pixels, 'distribution', (own, None), REACH[part])
            fits.append(PartFit(part, _still_skin(found) if part == 'skin' else found))
    return replace(whole, parts=tuple(fits))


def match_of(match, part):
    """The match that colours a part: its own fit, or that of the whole photo."""
    return next((item.match for item in match.parts or () if item.part == part), match)


# --- the picture -----------------------------------------------------------------------------------------------------

def _own_colour(match, cube):
    """How far each colour of a cube's lattice is made of the part's own colour (0..1), from the medians the fit notes
    for five ranges of lightness.

    A hair at the edge of a pink wig is half pink and half sky, a highlight on it half pink and half lamp. The fit
    moves every colour of that lightness by the whole way from pink to turquoise, which gave the sky's half a rim
    more turquoise than the wig itself. So a colour goes as far as it has the part's own in it. A part without a colour
    (a white wig) cannot be told that way and moves whole."""
    axis = np.linspace(0, 1, len(cube), dtype=np.float32)
    lab = rgb_to_lab(np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), axis=-1))
    own = np.stack([np.interp(lab[..., 0], match.chroma[:, 0], match.chroma[:, k]) for k in (1, 2)], axis=-1)
    strength = np.hypot(own[..., 0], own[..., 1])
    there = (lab[..., 1:] * own).sum(-1) / np.maximum(strength, 1e-4) ** 2
    share = np.clip(there / WHOLLY, 0, 1)
    return (1 + (share - 1) * smoothstep(.03, .06, strength))[..., None].astype(np.float32)


class PartCubes(dict):
    """{part: colour cube}, and whose parts they are for (`who`)."""
    who = None


def cubes(match, parts, tone, chroma, protect, fine=None, size=None, *, film=None):
    """{part: colour cube}. 保護膚色 knows skin by its colour. On hair and clothes, which the outline has set apart from the
    skin already, it would only hold back brown, blond and leather."""
    made, plain = PartCubes(), None
    made.who = who(parts)
    for part in parts:
        if part not in PARTS:
            continue
        own = match_of(match, part)
        made[part] = cube = build_cube(own, tone, chroma, protect if part == 'skin' else 0., fine, size, film=film)
        if part != 'clothes' and own is not match and own.chroma is not None:       # (clothes are many materials)
            if plain is None or len(plain) != len(cube):
                plain = build_cube(None, tone, chroma, protect, fine, len(cube), film=film)
            made[part] = plain + (cube - plain) * _own_colour(own, cube)
    return made


@dataclass(frozen=True, eq=False)
class RegionPlan:
    """What `render_color` needs to colour the parts only. The cube it is called with is the edit without the match."""
    layers: tuple           # (Outline, cube, shift of coloured hair or None) of each part that is on the photo

    def mix(self, pixels, guide, plain, shape, y, stop, guard=None, kept=None):
        """The rows y..stop: `plain` (the edit without the match) with the match laid on the parts. `pixels`: the
        rows as they enter the cube; `guide`: as they are in the photo. `guard`: a GuardPlan, `kept` its rows."""
        found = [(cube, shift, *there) for outline, cube, shift in self.layers
                 if (there := outline.shares(guide, shape, y, stop)) is not None]
        if not found:
            return plain
        x0 = min(start for _, _, start, _, _ in found)
        window = np.s_[:, x0:max(start + share.shape[1] for _, _, start, share, _ in found)]
        entering, below = pixels[window], plain[window]
        colours = np.zeros(below.shape, np.float32)
        total = np.zeros(below.shape[:2], np.float32)
        for cube, shift, start, share, rim in found:
            there = np.s_[:, start - x0:start - x0 + share.shape[1]]
            some = share > 0                    # (only these are looked up: a part fills a third of its rows and columns)
            amount = share[some]
            matched = apply_cube(entering[there][some][None], cube)[0]
            if rim is not None and shift is not None:
                # A pixel that is part hair does not go through the hair's cube: the hair in it gets the shift of the sure
                # hair beside it, weaker where it is dark. Hair alone goes through the cube.
                held, own, shade = (plane[some] for plane in rim)
                mixed = held * (1 - smoothstep(.8, 1., own))
                part = mixed > 0
                near = _window(shift, shape, start, share.shape[1], y, stop)[some][part] * shade[part][:, None]
                before = below[there][some][part]
                # (`amount` of the shift is what comes out below; in OKLab, where the share was measured)
                own = np.maximum(amount[part], 1e-3)[:, None]
                whole = before + (lab_to_rgb(rgb_to_lab(np.clip(before, 0, 1)) + near * own) - before) / own
                matched[part] += (whole - matched[part]) * mixed[part][:, None]
            colours[there][some] += matched * amount[:, None]
            total[there][some] += amount
        some = total > 0
        amount, before = total[some], below[some]
        after = colours[some] / amount[:, None]                 # (the parts among each other)
        if guard is not None:
            after = guard.mix(as_float(entering[some])[None], after[None], before[None],
                              None if kept is None else kept[window][some][None])[0]
        out = plain.copy()
        out[window][some] = before + (after - before) * np.minimum(amount, 1.)[:, None]
        return out

    def whole(self, image, cube):
        """A small copy of the photo through `cube` and the match on the parts (for the maps of glow and haze)."""
        return self.mix(image, image, apply_cube(image, cube), image.shape[:2], 0, image.shape[0])


def _window(planes, shape, x0, width, y, stop):
    h, w = shape
    box = (x0 * planes[0].width / w, y * planes[0].height / h, (x0 + width) * planes[0].width / w,
           min(planes[0].height, stop * planes[0].height / h))
    return np.stack([np.asarray(plane.resize((width, stop - y), Image.Resampling.BILINEAR, box=box)) for plane in planes], axis=-1)


def _shift(found, outline, cube, plain):
    """What the match does to the sure hair near each place (OKLab), for the pixels at its edge."""
    if outline.strands is None:
        return None
    size = tuple(max(1, side // 2) for side in found.picture.shape[1::-1])
    small = cv2.resize(found.picture, size, interpolation=cv2.INTER_AREA)
    sure = cv2.resize(outline.strands.core, size, interpolation=cv2.INTER_AREA)
    core = sure > .01
    if not core.any():
        return None
    moved = np.zeros((*core.shape, 3), np.float32)
    pixels = small[core][None]
    moved[core] = rgb_to_lab(np.clip(apply_cube(pixels, cube)[0], 0, 1)) - rgb_to_lab(np.clip(apply_cube(pixels, plain)[0], 0, 1))
    return tuple(Image.fromarray(plane) for plane in np.moveaxis(_mean_of(moved, sure * core, 6, 20), -1, 0).copy())


def plan(found, part_cubes, plain):
    """`found`: the Parts of the photo, or None while they are not known (a drag before the first settled preview).
    `plain`: the cube of the edit without the match."""
    if found is not None:
        found = found.of(getattr(part_cubes, 'who', None))
    return RegionPlan(tuple((found.outlines[part], cube, _shift(found, found.outlines[part], cube, plain))
                            for part, cube in part_cubes.items() if found is not None and part in found.outlines))
