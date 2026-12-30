"""角色色彩範本 (3.2): the colours of a character - the wig, the costume, the skin - taken from one finished photo, kept under a
name, and laid on other photos.

What is kept
------------
Of the skin and the hair the `color.Colours`: how light its pixels are at eleven steps, and for five of them, from dark to
light, the middle colour and how far the colours vary round it. 36 numbers. Of the clothes, which are many materials, a
`Palette`: at most sixteen colours and how much of the clothes each one is. No pixel, no place, nothing of the photo, its name
or its settings: the photo cannot be made from it again, so the file can be given to anybody.

They are measured on the FINISHED picture, with the photo's own grade, film look and match: that is what the user has worked on.
Where the parts are is found on the picture the preview, the view at 100 % and the file share (`match_region.on_photo`).

How it is laid on a photo
-------------------------
As a match on parts (`Match.parts`, `EditSettings.match_regions`): the photo's record holds the finished fit, not the template,
so a template can be changed or removed and no photo changes. The match enters the colour pipeline before the photo's own grade. A
photo with a warm film look would therefore get the template's colours and the look on top of them: `fit` looks at what the
grade makes of the part and asks for so much more or less, until the finished colours are those of the template at full strength.
The strength sliders say how far of that way the photo goes.

Hair and skin are one material each: how their colours are spread in the photo is brought to how they are in the template
(`color.fit_match`, 'distribution'). For a costume that is wrong as soon as the two photos do not show the same share of each
material: with the skirt out of the frame, a black bodice went as brown as the jacket. The clothes are therefore not given the
template's spread but its LIGHT: one gain for each channel, and a little veil, under which each colour of the costume comes to
lie on some colour of the palette; the skin and the hair of the two photos say the same thing about the light and are asked
too. What is left between a material and the nearest colour of the palette is then taken away as far as it is small.

The light of the place is not asked for. The colours of a template are what the wig is to look like, in every hall: with the
white balance of the photo taken into account a wig would stay as different as the lamps are. See
docs/studio/COLOUR-TEMPLATES-3.2.md.

A file from somebody else is untrusted: `read` takes numbers within their limits and a short plain name, and nothing else.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from itertools import count
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import NamedTuple
import unicodedata
from uuid import uuid4

import cv2
import numpy as np

from .ai_masks import _resized, _u2net
from .color import (QUANTILES, TONES, Colours, Match, apply_cube, as_float, build_cube, fit_match, fit_pairs, lab_to_linear,
                    lab_to_rgb, linear_to_lab, rgb_to_lab, srgb_to_linear)
from .match_region import ENOUGH, PARTS, REACH, PartFit, _still_skin, at, cubes, on_photo, who
from .photo_copies import path_of

_LOG = logging.getLogger(__name__)
SUFFIX = '.hwcolor'
KIND, VERSION = 'huewright character colours', 1
MOST_BYTES = 64 * 1024      # of a file; one with three parts has about 2 KB
NAME = 60                   # characters of a name
MOST = 500                  # templates in the folder that are read
SAMPLES = 6000              # pixels of a part the grade is tried on
OUTSIDE = .10               # lightness beyond the part's own where the shift of its colour has ended
STEPS = 4                   # how often `fit` looks at what the grade makes of it


MATERIALS = 16              # colours of a palette
LIGHTS = np.log(2) * np.array([[1, 1, 1], [.5, 0, -.5], [-.25, .5, -.25]])      # brighter, warmer, greener: log gains of R, G, B
VEIL = .05                  # linear light added at most (a lens turned to the sun) or taken away
WEIGHTS = np.array([.6, 1.4, 1.4])      # of L, a, b in the distance of two materials: a fold is darker, not another material
ALIKE = .05                 # OKLab: a material this far from the nearest colour of the palette counts half
EASY = np.array([4e-5, 8e-5, 1.2e-4, 1e-4])     # what a light costs: of two that fit as well, the smaller one

PAINTED, WHITE = .45, .20   # `painted`: natural logarithms; lightness of a face above that of the neck
SEEN = .03                  # OKLab: a change, or a difference, that is seen
ONE_COLOUR = .05            # OKLab: two places of one colour, for `beside`
SPILT, LOST = .02, .35      # of a part: from here on `beside` says so; more than that is not spilt, the network has lost the person


class TemplateError(ValueError):
    """Why a file is not taken, as a sentence for the user."""


class Palette(NamedTuple):
    """The colours of clothes: the middles of the groups their pixels fall into."""
    colours: np.ndarray     # (n, 3) OKLab
    shares: np.ndarray      # (n,): how much of the clothes each one is; together 1

    @classmethod
    def of(cls, lab):
        lab = lab[::max(1, len(lab) // SAMPLES)]
        middles = [np.median(lab, axis=0)]
        away = ((lab - middles[0]) ** 2).sum(-1)
        while len(middles) < MATERIALS:     # (each new one where the others are furthest away, but not at a stray pixel)
            middles.append(lab[np.argmax(np.where(away > np.quantile(away, .98), 0, away))])
            away = np.minimum(away, ((lab - middles[-1]) ** 2).sum(-1))
        middles = np.array(middles, np.float64)
        for _ in range(12):
            group = ((lab[:, None] - middles) ** 2).sum(-1).argmin(1)
            middles = np.array([lab[group == i].mean(0) if (group == i).any() else middles[i] for i in range(MATERIALS)])
        shares = np.bincount(((lab[:, None] - middles) ** 2).sum(-1).argmin(1), minlength=MATERIALS) / len(lab)
        kept = shares > .004
        return cls(middles[kept], shares[kept] / shares[kept].sum())


@dataclass(frozen=True, eq=False)
class Template:
    name: str
    parts: dict             # {part: Colours, of the clothes a Palette}
    id: str = field(default_factory=lambda: uuid4().hex)        # the name of its file

    def swatches(self):
        """{part: (r, g, b)}: the middle colour of each part, 0..255."""
        return {part: swatch(self.parts[part]) for part in PARTS if part in self.parts}


def swatch(colours):
    if isinstance(colours, Palette):        # (where most of the clothes are, not a middle between two materials)
        near = np.exp(-((colours.colours[:, None] - colours.colours) ** 2).sum(-1) / (2 * ALIKE ** 2)) @ colours.shares
        lab = colours.colours[None, np.argmax(near)].astype(np.float32)
    else:
        lab = np.array([_middle(colours)], np.float32)
    return tuple(int(v) for v in np.rint(np.clip(lab_to_rgb(lab)[0], 0, 1) * 255))


def _middle(colours):
    return np.array([colours.light[len(colours.light) // 2], *colours.centres[len(colours.centres) // 2]])


# --- measured ------------------------------------------------------------------------------------------------------------

def measure(found, finished):
    """{part: Colours} of the parts of a photo (`match_region.Parts`, of one person or of everybody) in its finished picture
    (uint16 RGB of any size, not turned or cropped yet)."""
    h, w = found.picture.shape[:2]
    small = finished if finished.shape[:2] == (h, w) else cv2.resize(finished, (w, h), interpolation=cv2.INTER_AREA)
    parts = {}
    for part in PARTS:
        own = found.core(part)
        if own is not None:
            parts[part] = _kept((Palette if part == 'clothes' else Colours).of(rgb_to_lab(as_float(small[own]))))
    return parts


def painted(found):
    """Whether the skin of the face has another colour than that of the neck and the arms: white make-up, a painted face. The
    skin of a template would wash it off, and be wrong as a template. False where there is no other skin to compare with."""
    own, kinds = found.core('skin'), found.held.get('skin')
    if own is None or kinds is None:
        return False
    face, body = (own & kind for kind in kinds)
    if min(face.sum(), body.sum()) < ENOUGH:
        return False
    colours = [np.median(as_float(found.picture[there]), axis=0) for there in (face, body)]
    # Red and blue against green: the same skin has the same in the shade and, against each other, under any lamp.
    first, second = (np.log((srgb_to_linear(colour) + .004)[[0, 2]] / (srgb_to_linear(colour)[1] + .004)) for colour in colours)
    if np.linalg.norm(first - second) > PAINTED:
        return True
    (light, *pale), (other, *skin) = (rgb_to_lab(colour[None])[0].tolist() for colour in colours)
    return light - other > WHITE and np.hypot(*pale) / max(light, .05) < .6 * np.hypot(*skin) / max(other, .05)


def measure_each(found, finished, image, analysis=None):
    """([(None, colours of everybody, `painted`), (number, those of that person), ...], the `one_person.People`): the persons only when the
    photo shows several faces. `image`, `analysis`: the photo and what is known of its faces; the analysis is made here when the
    page of the portraits was never opened."""
    from . import one_person
    from .retouch import analyze, detect_faces
    measured = [(None, measure(found, finished), painted(found))]
    faces = analysis.faces if analysis is not None else detect_faces(found.picture)
    if len(faces) < 2:
        return measured, None
    people = one_person.of(analysis if analysis is not None else analyze(image), image)
    for number, person in enumerate(people.persons):
        own = found.of(person.place)
        parts = measure(own, finished)
        if parts:
            measured.append((number, parts, painted(own)))
    return measured, people


# --- laid on a photo ------------------------------------------------------------------------------------------------------

def fit(template, photo, grade=None, film=None):
    """The Match that gives the parts of `photo` (match_region.Parts) the colours of the template in the finished picture."""
    after = _After(grade, film)
    pixels = {}
    for part in PARTS:
        own = photo.core(part) if part in template.parts else None
        if own is not None:
            places = np.flatnonzero(own)
            pixels[part] = own, photo.picture.reshape(-1, 3)[places[::max(1, len(places) // SAMPLES)]]
    fits = []
    for part, (own, colours) in pixels.items():
        if part == 'clothes':
            others = [(np.median(after.lab(pixels[other][1]), axis=0), _middle(template.parts[other]))
                      for other in ('skin', 'hair') if other in pixels]
            fits.append(PartFit(part, _fit_clothes(template.parts[part], colours, others, after)))
        else:
            fits.append(PartFit(part, _fit_spread(template.parts[part], photo.picture, part, own, colours, after)))
    return replace(nothing(photo.picture), parts=tuple(fits))


class _After:
    """What the photo's grade and film make of colours, with a match at full strength or without one."""

    def __init__(self, grade, film):
        self.settings = dict(fine=grade, film=film)
        self.plain = build_cube(None, 1., 1., 0., **self.settings)

    def lab(self, pixels, match=None):
        cube = self.plain if match is None else build_cube(match, 1., 1., 0., **self.settings)
        return rgb_to_lab(np.clip(apply_cube(pixels[:, None], cube), 0, 1)[:, 0])


def _fit_spread(target, picture, part, own, pixels, after):
    """Skin or hair: the spread of its colours to that of the template."""
    wanted, best = target, None
    ends = np.quantile(rgb_to_lab(as_float(pixels))[:, 0], (.005, .995))
    for _ in range(STEPS):
        made = fit_match(picture, wanted, 'distribution', (own, None), REACH[part])
        if part == 'skin':
            made = _still_skin(made)
        made = _own_light(made, *ends)
        got = Colours.of(after.lab(pixels, made))
        off = _apart(got, target)
        if best is None or off < best[0]:
            best = off, made
        wanted = Colours(np.maximum.accumulate(np.clip(wanted.light + target.light - got.light, 0, 1)),
                         np.clip(wanted.centres + target.centres - got.centres, -.4, .4), target.spreads)
    return best[1]


def _own_light(match, dark, light):
    """The match, without a shift of the colour of what is much darker or lighter than the part itself: the sun behind black hair
    became as blue as the hair had become less brown."""
    rows = match.chroma
    first, last = rows[:1].copy(), rows[-1:].copy()
    first[0, 0], last[0, 0] = min(dark, first[0, 0]) - 1e-4, max(light, last[0, 0]) + 1e-4
    none_below, none_above = first.copy(), last.copy()
    none_below[0, 3:] = none_above[0, 3:] = 0
    none_below[0, 0] -= OUTSIDE
    none_above[0, 0] += OUTSIDE
    return replace(match, chroma=np.concatenate((none_below, first, rows, last, none_above)))


def _apart(first, second):
    """How far two `Colours` are from each other (OKLab)."""
    return float(np.abs(first.light - second.light)[2:-2].mean() + np.linalg.norm(first.centres - second.centres, axis=1).mean())


def _lit(linear, lights):
    """Linear RGB (n, 3) under each of the lights (brighter, warmer, greener, veil), (m, 4): OKLab (m, n, 3)."""
    lit = linear * np.exp(lights[:, :3] @ LIGHTS)[:, None] + lights[:, 3, None, None] * VEIL
    return linear_to_lab(np.clip(lit, 0, 1.2).reshape(-1, 3).astype(np.float32)).reshape(len(lights), -1, 3)


def _light(own, target, others):
    """The light under which the colours of a costume (a `Palette`, finished) lie on those of the template. `others`: a colour
    of the photo and the one of the template that is the same thing (the skin, the hair)."""
    linear = lab_to_linear(own.colours.astype(np.float32))
    pairs = [(lab_to_linear(first[None].astype(np.float32)), second) for first, second in others]

    def cost(lights):
        def far(squares):               # (a material the other photo does not show must not pull)
            return squares / (1 + squares / ALIKE ** 2)
        away = ((_lit(linear, lights)[:, :, None] - target.colours) ** 2 * WEIGHTS).sum(-1)
        total = far(away.min(2)) @ own.shares + .35 * far(away.min(1)) @ target.shares + lights ** 2 @ EASY
        for first, second in pairs:
            total += .3 * far(((_lit(first, lights)[:, 0] - second) ** 2 * WEIGHTS).sum(-1))
        return total
    # Tried from many lights at once, and from the ones that the skin and the hair name, then downhill from the best of them.
    starts = [[bright, warm, 0, 0] for bright in (-1.5, -.8, -.4, 0, .4, .8, 1.5) for warm in (-1.2, -.6, 0, .6, 1.2)]
    for first, second in pairs:
        gain = np.log(np.maximum(lab_to_linear(second[None].astype(np.float32)), .002) / np.maximum(first, .002))[0]
        starts.append([*np.clip(np.linalg.solve(LIGHTS.T, gain), -2.5, 2.5), 0])
    lights = np.array(starts, np.float64)
    costs = cost(lights)
    order = np.argsort(costs, kind='stable')[:8]
    lights, costs = lights[order], costs[order]
    ways, step = np.vstack([np.eye(4), -np.eye(4)]), .25
    while step > .004:
        tried = np.clip(lights[:, None] + ways * step, [-3, -3, -3, -1], [3, 3, 3, 1])
        found = cost(tried.reshape(-1, 4)).reshape(len(lights), -1)
        best = found.argmin(1)
        better = found.min(1) < costs - 1e-9
        lights = np.where(better[:, None], tried[np.arange(len(lights)), best], lights)
        costs = np.where(better, found.min(1), costs)
        if not better.any():
            step /= 2
    return lights[costs.argmin()]


def _fit_clothes(target, pixels, others, after):
    """Clothes: the light of the template, then each material to the nearest colour of the palette."""
    before = after.lab(pixels)
    own = Palette.of(before)
    light = _light(own, target, others)[None]
    goal = _lit(lab_to_linear(before), light)[0]
    lit = _lit(lab_to_linear(own.colours.astype(np.float32)), light)[0]
    away = ((lit[:, None] - target.colours) ** 2 * WEIGHTS).sum(-1)
    near = np.exp(-away / (2 * .02 ** 2)) * target.shares + 1e-12
    rest = (near @ target.colours / near.sum(1, keepdims=True) - lit) / (1 + away.min(1, keepdims=True) / ALIKE ** 2)
    belongs = np.exp(-((before[:, None] - own.colours) ** 2).sum(-1) / (2 * ALIKE ** 2)) * own.shares + 1e-9
    goal += belongs @ rest / belongs.sum(1, keepdims=True)
    # The match comes before the grade: what has to enter it, so that `goal` comes out.
    entering = rgb_to_lab(as_float(pixels))
    wanted, best = entering + goal - before, None
    for _ in range(STEPS):
        made = fit_pairs(entering, wanted)
        got = after.lab(pixels, made)
        off = float(np.linalg.norm(got - goal, axis=1).mean())
        if best is None or off < best[0]:
            best = off, made
        wanted = np.clip(wanted + goal - got, [0, -.4, -.4], [1, .4, .4])
    return best[1]


@dataclass(frozen=True, eq=False)
class ForBatch:
    """A template for many photos: what a batch has in the place of a reference photo."""
    template: Template
    regions: tuple                          # the parts it is laid on
    strengths: tuple                        # 亮度匹配, 色彩匹配, 保護膚色 (0..1)
    # {photo's path (`path_of` for the second and third version of one file): (its Match, what `beside` says, its parts)}
    done: dict = field(default_factory=dict)
    without: list = field(default_factory=list)         # paths of the photos that show none of the parts

    def match(self, photo):
        """The Match of a `batch.BatchPhoto` with its pixels, or None: it shows none of the parts."""
        found = on_photo(photo.preview, photo.portrait, photo.strokes, photo.analysis, strict=False).of(who(photo.match_regions))
        made = fit(self.template, found, photo.grade, photo.film)
        if not made.parts:
            self.without.append(photo.source)
            return None
        regions = at(without_paint(self.regions, photo.match_regions, painted(found)), who(photo.match_regions))
        entry = made, beside(found, made, regions, self.strengths), regions
        # (a photo and its virtual copies have one source, and may be worked on at the same time)
        next(number for number in count() if self.done.setdefault(path_of(photo.source, number), entry) is entry)
        return made

    def regions_of(self, match):
        """The parts the photo got this match on."""
        return next(regions for made, _, regions in self.done.values() if made is match)


def without_paint(regions, own, paint):
    """The parts a template is laid on: not the skin where the face is `painted`, unless it was chosen on this photo (`own`)."""
    kept = tuple(part for part in regions if part != 'skin')
    return kept if paint and kept and 'skin' in regions and 'skin' not in own else regions


def only_parts(match):
    """Whether a match was made by `fit`: it has something for parts of the person and nothing for the whole photo."""
    return (match is not None and bool(match.parts) and match.luminance is not None and match.luminance.shape == (2, 2)
            and np.array_equal(match.luminance, [[0, 1], [0, 1]]) and not match.chroma[:, 1:].any())


def beside(found, match, regions, strengths):
    """What the user should look at: {part: share} where that much of the part is probably something of the same colour behind or
    beside the person, and visibly changes with it; {'edge': share} where hair and clothes have one colour and get two.

    A part's outline follows the colours of the photo. Of a wall in the colour of the costume it takes a piece along. Whether a pixel
    is the person's is asked of another network, which looks for the subject; that one leaves out boots and dark sleeves, so what it
    calls outside counts only where the photo goes on beyond the outline in the same colour. How often this is right:
    docs/studio/COLOUR-TEMPLATES-3.2.md."""
    regions = [part for part in PARTS if part in regions and part in found.outlines]
    if not regions:
        return {}
    h, w = found.picture.shape[:2]
    outside = _resized(_u2net(found.picture, 'subject'), (w, h)) < .5
    lab, plain = cv2.blur(rgb_to_lab(as_float(found.picture)), (3, 3)), build_cube(None, *strengths)
    laid, said = cubes(match, regions, *strengths), {}

    def moved(cube, places):
        pixels = found.picture[places][:, None]
        return (rgb_to_lab(np.clip(apply_cube(pixels, cube), 0, 1)) - rgb_to_lab(np.clip(apply_cube(pixels, plain), 0, 1)))[:, 0]
    for part, cube in laid.items():
        own = found.share(part) > .5
        size, taken = own.sum(), np.zeros((h, w), bool)
        count, pieces, areas, _ = cv2.connectedComponentsWithStats(
            cv2.morphologyEx((own & outside).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)))
        for index in range(1, count):
            if areas[index, cv2.CC_STAT_AREA] < .004 * size:
                continue
            piece = pieces == index
            beyond = lab[(cv2.dilate(piece.astype(np.uint8), np.ones((25, 25), np.uint8)) > 0) & ~own & outside]
            if len(beyond) < 40:
                continue
            here, there = lab[piece], beyond[::max(1, len(beyond) // 300)]
            some = here[::max(1, len(here) // 300)]
            near = np.sqrt(((some[:, None] - there) ** 2).sum(-1)).min(1) < SEEN
            if np.linalg.norm(np.median(here, 0) - np.median(beyond, 0)) < ONE_COLOUR and near.mean() >= .5:
                taken |= piece
        if SPILT * size <= taken.sum() <= LOST * size:
            share = float((np.linalg.norm(moved(cube, taken), axis=-1) > SEEN).sum() / size)
            if share >= SPILT:
                said[part] = share
    hair, clothes = (found.core(part) if part in found.outlines else None for part in ('hair', 'clothes'))
    if hair is not None and clothes is not None and {'hair', 'clothes'} & set(regions):
        if np.linalg.norm(np.median(lab[hair], 0) - np.median(lab[clothes], 0)) < ONE_COLOUR:
            shifts = [np.median(moved(laid[part], own), 0) if part in laid else np.zeros(3) for part, own in (('hair', hair), ('clothes', clothes))]
            apart = float(np.linalg.norm(shifts[0] - shifts[1]))
            if apart > SEEN:
                said['edge'] = apart
    return said


def nothing(picture):
    """The match of the whole photo beside those of the parts: none. (A version without parts reads the record as this.)"""
    middle = float(np.median(rgb_to_lab(as_float(picture[::8, ::8]))[..., 0]))
    return Match(luminance=np.array([[0., 1.], [0., 1.]]), chroma=np.array([[middle, *([0.] * 8)]]))


# --- as a file ------------------------------------------------------------------------------------------------------------

def _kept(colours):
    """The numbers as they are written (so that a template is the same before and after it was stored)."""
    if isinstance(colours, Palette):
        return Palette(np.round(colours.colours, 5), np.round(colours.shares, 5))
    return Colours(np.round(np.asarray(colours.light, np.float64), 5), np.round(np.asarray(colours.centres, np.float64), 5),
                   np.round(np.asarray(colours.spreads, np.float64), 8))


def clean_name(name):
    """A name for the list: one line, no control characters, at most `NAME` long; '' when nothing is left."""
    if not isinstance(name, str):
        return ''
    name = ''.join(' ' if char.isspace() else char for char in unicodedata.normalize('NFC', name[:4 * NAME])
                   if char.isspace() or unicodedata.category(char)[0] != 'C')
    return ' '.join(name.split())[:NAME].strip()


def _written(colours):
    if isinstance(colours, Palette):
        return {'palette': [[share, *colour] for share, colour in zip(colours.shares.tolist(), colours.colours.tolist())]}
    return {'light': colours.light.tolist(), 'centres': colours.centres.tolist(),
            'spreads': [[row[0][0], row[0][1], row[1][1]] for row in colours.spreads.tolist()]}


def write(template):
    parts = {part: _written(colours) for part, colours in template.parts.items()}
    return json.dumps({'kind': KIND, 'version': VERSION, 'name': template.name, 'parts': parts}, ensure_ascii=False, indent=1,
                      allow_nan=False).encode('utf-8')


def _numbers(value, shape, low, high):
    """An array of plain numbers of exactly this shape and range out of a file, or an error."""
    def taken(item, sizes):
        if sizes:
            if not isinstance(item, list) or len(item) != sizes[0]:
                raise ValueError('shape')
            return [taken(one, sizes[1:]) for one in item]
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not low <= item <= high:       # (NaN fails too)
            raise ValueError('number')
        return float(item)
    return np.array(taken(value, shape), np.float64)


def _colours(part, data):
    if part == 'clothes':
        rows = data['palette']
        if not isinstance(rows, list) or not 1 <= len(rows) <= MATERIALS:
            raise ValueError('shape')
        rows = _numbers(rows, (len(rows), 4), -.5, 1.)
        if rows[:, :2].min() < 0 or rows[:, 2:].max() > .5 or not .9 < rows[:, 0].sum() < 1.1:
            raise ValueError('range')
        return Palette(rows[:, 1:], rows[:, 0])
    light = _numbers(data['light'], (len(QUANTILES),), 0., 1.)
    if np.any(np.diff(light) < 0):
        raise ValueError('order')
    centres = _numbers(data['centres'], (len(TONES), 2), -.5, .5)
    flat = _numbers(data['spreads'], (len(TONES), 3), -.25, .25)
    if flat[:, (0, 2)].min() <= 0 or np.any(flat[:, 1] ** 2 > flat[:, 0] * flat[:, 2] * (1 + 1e-9)):
        raise ValueError('spread')
    return Colours(light, centres, flat[:, (0, 1, 1, 2)].reshape(-1, 2, 2))


def read(data, id=None):
    """The Template in the bytes of a file. Raises TemplateError with the reason."""
    if len(data) > MOST_BYTES:
        raise TemplateError('檔案太大，不是角色色彩範本。')
    def refused(_):
        raise ValueError('number')
    try:
        content = json.loads(data.decode('utf-8'), parse_constant=refused)
        if not isinstance(content, dict) or content.get('kind') != KIND:
            raise ValueError('kind')
    except (ValueError, RecursionError):
        raise TemplateError('這不是角色色彩範本的檔案，或檔案已損壞。') from None
    version = content.get('version')
    if type(version) is not int or version < 1:
        raise TemplateError('這不是角色色彩範本的檔案，或檔案已損壞。')
    if version > VERSION:
        raise TemplateError('這個範本來自較新版本的 Huewright，請更新後再匯入。')
    name, parts = clean_name(content.get('name')), content.get('parts')
    if not name:
        raise TemplateError('範本沒有可用的名稱。')
    try:
        found = {part: _colours(part, parts[part]) for part in PARTS if part in parts}
    except (ValueError, TypeError, KeyError, OverflowError):
        found = {}
    if not found:
        raise TemplateError('範本裡的顏色數值不正確。')
    return Template(name, found, **({'id': id} if id else {}))


def read_file(path, id=None):
    with Path(path).open('rb') as file:
        return read(file.read(MOST_BYTES + 1), id)


def write_file(path, template):
    """Whole or not at all: a crash or a full disk leaves the file that was there."""
    path = Path(path)
    handle, temporary = tempfile.mkstemp(prefix='.writing-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(handle, 'wb') as file:
            file.write(write(template))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


class Templates:
    """The user's templates: a folder with one file for each."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def _file(self, template):
        return self.folder / (template.id + SUFFIX)

    def all(self):
        """([Template] by name, [(file name, why it was left out)])."""
        found, problems = [], []
        try:
            files = sorted(self.folder.glob('*' + SUFFIX))[:MOST]
        except OSError as error:
            return [], [(self.folder.name, str(error))]
        for path in files:
            try:
                found.append(read_file(path, path.stem))
            except (TemplateError, OSError) as error:
                _LOG.warning('colour template %s left out: %s', path.name, error)
                problems.append((path.name, str(error)))
        return sorted(found, key=lambda item: (item.name.casefold(), item.id)), problems

    def free_name(self, name, but=None):
        """The name, with a number behind it when another template has it."""
        taken = {item.name.casefold() for item in self.all()[0] if item.id != but}
        name = clean_name(name)
        if name.casefold() not in taken:
            return name
        for number in range(2, MOST + 3):
            tail = f' {number}'
            if (other := name[:NAME - len(tail)] + tail).casefold() not in taken:
                return other
        raise TemplateError('範本太多，請先刪除不用的。')

    def save(self, template):
        self.folder.mkdir(parents=True, exist_ok=True)
        write_file(self._file(template), template)
        return template

    def remove(self, template):
        self._file(template).unlink(missing_ok=True)

    def take_in(self, path):
        """A template from a file of somebody else, under a name and a file of its own."""
        template = read_file(path)
        return self.save(replace(template, name=self.free_name(template.name), id=uuid4().hex))
