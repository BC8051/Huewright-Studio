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

from dataclasses import dataclass, replace

import cv2
import numpy as np
from PIL import Image

from .ai_masks import _resized, _u2net
from .color import Reach, apply_cube, as_float, build_cube, fit_match, rgb_to_lab, smoothstep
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
SAMPLES = 23000             # pixels of the reference a fit is made from (color.sample_pixels)


def clean(value):
    """The parts a stored or given setting names, in their order; () is the whole photo."""
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(part for part in PARTS if part in value)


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

    def columns(self, width):
        return int(self.left * width), min(width, int(np.ceil(self.right * width)))

    def rows(self, guide, shape, y, stop):
        """(first column, the part's share of the pixels y..stop from there on), or None where there is none of it.
        `guide`: those rows of the frame (sRGB)."""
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
        return x0, smoothstep(LOW, HIGH, share).astype(np.float32)


@dataclass(frozen=True, eq=False)
class Parts:
    """The parts of the person on one photo: only those it shows."""
    outlines: dict          # {part: Outline}
    picture: np.ndarray     # the frame they were found on, at WORK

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
    return Parts(outlines, small)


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
            fits.append(PartFit(part, fit_match(photo.picture, pixels, 'distribution', (own, None), REACH[part])))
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


def cubes(match, parts, tone, chroma, protect, fine=None, size=None, *, film=None):
    """{part: colour cube}. 保護膚色 knows skin by its colour. On hair and clothes, which the outline has set apart from the
    skin already, it would only hold back brown, blond and leather."""
    made, plain = {}, None
    for part in parts:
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
    layers: tuple           # (Outline, cube) of each part that is on the photo

    def mix(self, pixels, guide, plain, shape, y, stop, guard=None, kept=None):
        """The rows y..stop: `plain` (the edit without the match) with the match laid on the parts. `pixels`: the
        rows as they enter the cube; `guide`: as they are in the photo. `guard`: a GuardPlan, `kept` its rows."""
        found = [(cube, *there) for outline, cube in self.layers
                 if (there := outline.rows(guide, shape, y, stop)) is not None]
        if not found:
            return plain
        x0 = min(start for _, start, _ in found)
        window = np.s_[:, x0:max(start + share.shape[1] for _, start, share in found)]
        entering, below = pixels[window], plain[window]
        colours = np.zeros(below.shape, np.float32)
        total = np.zeros(below.shape[:2], np.float32)
        for cube, start, share in found:
            there = np.s_[:, start - x0:start - x0 + share.shape[1]]
            some = share > 0                    # (only these are looked up: a part fills a third of its rows and columns)
            amount = share[some]
            colours[there][some] += apply_cube(entering[there][some][None], cube)[0] * amount[:, None]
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


def plan(found, part_cubes):
    """`found`: the Parts of the photo, or None while they are not known (a drag before the first settled preview)."""
    return RegionPlan(tuple((found.outlines[part], cube) for part, cube in part_cubes.items()
                            if found is not None and part in found.outlines))
