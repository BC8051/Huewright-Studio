"""Retouching one person of a photo that shows several (3.2).

A person is remembered by a place in the photo, a point in fractions of the developed frame, the one strokes and
masks are placed in: turns, mirror, straightening, perspective and the crop come after the retouching (`geometry.py`,
`crop.py`), so they move no place. No face is recognised: whoever stands at the place is meant.

What a person has of his own is kept beside the settings for everybody:

    Retouch.people          skin, blemishes, eyes, teeth, make-up, hair: only what differs from everybody's
    Reshape.people          the shape of his face, all of it: `Retouch.shape` itself is for the main person only
    PortraitV2.people       portrait V2 with the shape of the body, all of it, for the same reason

each ((place, ((name, value), ...)), ...). Three lists, not one, because the code that asks whether something changes the
shape of a photo or uses portrait V2 (the lamps' scene, Lens Blur, the preview, the export) compares `Retouch.shape` and
`Retouch.v2`, and is right without knowing of persons. () everywhere is a photo as before 3.2, to the bit.

`find` tells the persons of a photo apart: the faces of the detector, the bodies of `people.detect_people` (heads seen
from behind, masks), and between persons that touch the edges in the picture. It runs once per photo, on a frame of one
size, and is kept with the rest of the analysis: preview, 100 % view and export have the same persons.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np

from . import eye_look
from .imaging import resize_photo
from .portrait_landmarks import face_axes

SIDE = 1250             # px of the long side on which persons are told apart: that of the retouching's maps
MOST = 32               # persons with settings of their own that a record keeps
# The sliders of `Retouch` that can be one person's. The others are of the photo: its backdrop, stray hair (which is taken out
# of the backdrop), clothes (where persons overlap, a sleeve cannot be told from the next one's), and what is found with the
# pose, which is known of the main person only (hands, collarbones).
LOCAL = ('smooth', 'skin_even', 'skin_relief', 'local_dodge', 'local_burn', 'cool_skin', 'redness', 'acne', 'shine', 'eye_light',
         'eye_detail', 'eye_white', 'eye_veins', 'under_eye_tone', 'under_eye_relief', 'redeye', 'teeth_white', 'lips', 'blush',
         'eye_makeup', 'hair_light', 'face_form', *eye_look.NAMES)
# What needs a face, and what needs skin: the panel says so for a person without.
OF_THE_FACE = ('acne', 'eye_light', 'eye_detail', 'eye_white', 'eye_veins', 'under_eye_tone', 'under_eye_relief', 'redeye',
               'teeth_white', 'lips', 'blush', 'eye_makeup', 'face_form', *eye_look.NAMES)
OF_THE_SKIN = ('smooth', 'skin_even', 'skin_relief', 'local_dodge', 'local_burn', 'cool_skin', 'redness', 'shine')
LEAST_BODY = .003       # of the frame: a smaller body without a face is a passer-by far behind
# Places are kept in steps of a hundred thousandth of the frame, so that they are the same text after they were stored.
DIGITS = 5


@dataclass(frozen=True)
class Person:
    place: tuple            # (x, y) in fractions of the frame: the middle of the face, or a point well inside the body
    face: int | None        # which of the analysis' faces, or None where no face was found
    box: tuple              # (left, top, right, bottom) of the face or of the body in fractions
    skin: float = 0.        # how much visible skin he has, as a share of the frame

    @property
    def size(self):
        return self.box[2] - self.box[0], self.box[3] - self.box[1]


@dataclass(frozen=True, eq=False)
class People:
    persons: tuple          # of Person, from left to right
    labels: np.ndarray      # uint8: whose a pixel is, the number in `persons` from 1; 0: nobody's

    def at(self, place):
        """Number of the person at a place somebody pointed at, or None."""
        h, w = self.labels.shape
        x, y = min(max(int(place[0] * w), 0), w - 1), min(max(int(place[1] * h), 0), h - 1)
        own = self.labels[y, x]
        return int(own) - 1 if own else None

    def match(self, places):
        """{place: number of the person who stands there}. Each person answers to one place, the nearest to him: a face
        whose middle is near enough, or the person the place lies on."""
        pairs = []
        for place in places:
            under = self.at(place)
            for number, person in enumerate(self.persons):
                away = np.hypot((place[0] - person.place[0]) / max(person.size[0], 1e-6),
                                (place[1] - person.place[1]) / max(person.size[1], 1e-6))
                if number == under or person.face is not None and away < .6:
                    pairs.append((float(away) if person.face is not None or number != under else min(float(away), .5), place, number))
        found = {}
        for _, place, number in sorted(pairs, key=lambda pair: pair[0]):
            if place not in found and number not in found.values():
                found[place] = number
        return found

    def share(self, number, shape, beyond=0.):
        """How far each pixel of a frame of `shape` is this person's (0..1). It is 0 on every pixel of somebody else, at any
        size: the soft edge lies on his own side. `beyond`: what is nobody's and as near as that (in long sides) to a
        person is his as well."""
        labels = extended(self.labels, beyond) if beyond else self.labels
        own = (labels == number + 1).astype(np.uint8)
        others = ((labels != number + 1) & (labels > 0)).astype(np.uint8)
        if others.any():
            own &= 1 - cv2.dilate(others, np.ones((3, 3), np.uint8))
        soft = cv2.GaussianBlur(own.astype(np.float32), (0, 0), 1.) * own
        if soft.shape != tuple(shape):
            soft = cv2.resize(soft, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
            if others.any():
                near = cv2.resize(others.astype(np.float32), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
                soft[near > 0] = 0
        return soft


# --- the settings ------------------------------------------------------------------------------------------------------

def stored(value, names, least=0.):
    """A list of persons out of a record; what makes no sense is left out."""
    from math import isfinite
    people = {}
    for item in value if isinstance(value, (list, tuple)) else ():
        try:
            (x, y), values = item
            place = float(x), float(y)
            own = {str(name): float(number) for name, number in values}
        except (TypeError, ValueError, OverflowError):
            continue
        if all(map(isfinite, place)):
            people[tuple(round(min(max(v, 0.), 1.), DIGITS) for v in place)] = tuple(sorted((name, min(max(number, least), 1.)) for name, number in own.items()
                                         if name in names and isfinite(number)))
    return tuple(sorted(people.items()))[:MOST]


def face_names():
    from .reshape import FACE_CONTROLS
    return tuple(name for name, _ in FACE_CONTROLS)


def places(portrait):
    """The places of everybody who has something of his own."""
    return tuple(sorted({place for people in (portrait.people, portrait.shape.people, portrait.v2.people) for place, _ in people}))


def seen(portrait, place, main=False, main_v2=False):
    """The retouch as it is for the person at a place: what the sliders show while he is chosen. `main`: he is the one whose
    face `Retouch.shape` shapes; `main_v2`: the one portrait V2 is for when it is for the main person."""
    if place is None:
        return portrait
    own = dict(portrait.people).get(place, ())
    shape, faces = portrait.shape, dict(portrait.shape.people)
    if place in faces:
        shape = replace(shape, **{**dict.fromkeys(face_names(), 0.), **dict(faces[place])})
    elif not main:
        shape = replace(shape, **dict.fromkeys(face_names(), 0.))
    return replace(portrait, **dict(own), shape=shape, v2=portrait.v2.seen(place, main_v2))


def _with(people, place, values):
    """The list with other values for one person; None: he has nothing of his own any more."""
    kept = {**dict(people), place: values}
    if values is None:
        del kept[place]
    return tuple(sorted(kept.items()))


def kept(portrait, place, shown, main=False, main_v2=False):
    """`portrait` with what `shown`, the retouch as it is to be for the person at `place` (`seen`, with a slider moved), has of
    his own. A setting that is as everybody's is not his. None: `shown` is for everybody."""
    if place is None:
        return replace(shown, people=portrait.people, shape=replace(shown.shape, people=portrait.shape.people),
                       v2=replace(shown.v2, people=portrait.v2.people))
    before = seen(replace(portrait, people=(), shape=replace(portrait.shape, people=())), place, main)
    own = tuple(sorted((name, getattr(shown, name)) for name in LOCAL if getattr(shown, name) != getattr(portrait, name)))
    face = tuple(sorted((name, getattr(shown.shape, name)) for name in face_names() if getattr(shown.shape, name)))
    alike = all(getattr(shown.shape, name) == getattr(before.shape, name) for name in face_names())
    return replace(portrait, people=_with(portrait.people, place, own or None),
                   shape=replace(portrait.shape, people=_with(portrait.shape.people, place, None if alike else face)),
                   v2=portrait.v2.kept(place, shown.v2, main_v2))


def released(portrait, place):
    """The person at `place` as everybody else again."""
    return replace(portrait, people=_with(portrait.people, place, None),
                   shape=replace(portrait.shape, people=_with(portrait.shape.people, place, None)),
                   v2=replace(portrait.v2, people=_with(portrait.v2.people, place, None)))


def on_another(portrait, own):
    """These settings for another photo, whose retouch is `own`. Its persons stand elsewhere: whom the settings of a single
    person were for is not there, so they stay behind, and that photo keeps those of its own persons."""
    if not places(portrait) and not places(own):
        return portrait
    return replace(portrait, people=own.people, shape=replace(portrait.shape, people=own.shape.people),
                   v2=replace(portrait.v2, people=own.v2.people))


def moved(portrait, point):
    """The places taken to another frame (`frame_change`). `point`: (x, y) before -> (x, y) now."""
    def there(people):
        return tuple(sorted((tuple(round(min(max(v, 0.), 1.), DIGITS) for v in point(place)), values) for place, values in people))
    return replace(portrait, people=there(portrait.people), shape=replace(portrait.shape, people=there(portrait.shape.people)),
                   v2=replace(portrait.v2, people=there(portrait.v2.people)))


# --- on a photo ---------------------------------------------------------------------------------------------------------

def known(analysis):
    """The persons of an analysed photo when they have been told apart, else None. For the interface thread."""
    return analysis.found.get('people') if analysis is not None else None


def of(analysis, image=None):
    """The persons of an analysed photo: told apart once, on the frame the analysis was made of (`image` for one that does not
    say), so that the window and the file have the same."""
    from .portrait_segments import segment_portrait
    from .skin_steps import _FINDING
    with _FINDING:
        held = analysis.found.get('people')
        if held is None:
            image = analysis.source if analysis.source is not None else image
            if image is None:
                return People((), np.zeros((1, 1), np.uint8))
            segments = analysis.segments if analysis.segments is not None else segment_portrait(image, analysis.faces)
            held = analysis.found['people'] = find(image, analysis.faces, segments)
        return held


class Amounts:
    """How strong each slider is on a frame: one number, or, where persons have their own, one for every pixel."""

    def __init__(self, cfg, analysis, shape, image=None):
        self.cfg, self.shape = cfg, tuple(shape)
        self.people = None
        self.own = {}               # {number of the person: his Retouch}
        if cfg.people:
            self.people = of(analysis, image)
            values = dict(cfg.people)
            self.own = {number: replace(cfg, **dict(values[place])) for place, number in self.people.match(values).items()}
        self.shares, self.fields = {}, {}

    def __call__(self, read, kind=np.float32):
        """`read`: the name of a slider, or a function of a Retouch. Where nobody differs it is the very number."""
        if (read, kind) in self.fields:
            return self.fields[read, kind]
        value = (lambda cfg: getattr(cfg, read)) if isinstance(read, str) else read
        base, own = value(self.cfg), {number: value(cfg) for number, cfg in self.own.items()}
        if all(number == base for number in own.values()):
            return base
        field = np.full(self.shape, base, kind)
        for number, other in own.items():
            if other != base:
                if number not in self.shares:
                    self.shares[number] = self.people.share(number, self.shape)
                field += self.shares[number].astype(kind) * kind(other - base)
        self.fields[read, kind] = field
        return field

    def of_face(self, index, name):
        """The slider for one of the analysis' faces."""
        for number, cfg in self.own.items():
            if self.people.persons[number].face == index:
                return getattr(cfg, name)
        return getattr(self.cfg, name)

    def groups(self, name):
        """[(value, whether it is the one for a place)]: each value of a slider with the places it holds for, those of
        everybody first. For what is done spot by spot."""
        def for_everybody(place):
            return self.people is None or self.people.at(place) not in self.own
        found = [(getattr(self.cfg, name), for_everybody)]
        for number, cfg in self.own.items():
            found.append((getattr(cfg, name), lambda place, number=number: self.people.at(place) == number))
        return [(value, holds) for value, holds in found if value > 0]


def used(amount):
    """Whether a slider (a number or one for every pixel) does anything."""
    return bool(amount.any()) if isinstance(amount, np.ndarray) else bool(amount)


def shaped(shape, analysis, size):
    """[(face, Reshape, how far each pixel of a frame of `size` may move)] of the persons whose face has a shape of its own."""
    if not shape.people or analysis is None:
        return ()
    people, values = of(analysis), dict(shape.people)
    found = []
    for place, number in people.match(values).items():
        index = people.persons[number].face
        if index is None:
            continue
        others = cv2.resize(((people.labels > 0) & (people.labels != number + 1)).astype(np.float32), size[::-1],
                            interpolation=cv2.INTER_LINEAR) > 0
        width = max(4., analysis.faces[index][2] * size[1])
        free = cv2.distanceTransform((~others).astype(np.uint8), cv2.DIST_L2, 5) if others.any() else np.full(size, 1e3, np.float32)
        away = np.clip((free - 1.5) / (.3 * width), 0, 1)
        found.append((index, dict(values[place]), away * away * (3 - 2 * away)))
    return found


# --- telling them apart ------------------------------------------------------------------------------------------------

def _oval(shape, face, points, scale=1.):
    """The face as a filled polygon: the contour model's, or an ellipse from the detector's box."""
    from .skin_steps import FACE_OVAL
    h, w = shape
    mask = np.zeros(shape, np.uint8)
    if points is not None:
        ring = points[list(FACE_OVAL)]
        middle = ring.mean(axis=0)
        cv2.fillPoly(mask, [np.round(((ring - middle) * scale + middle) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        return mask
    angle, _, _, across, tall = face_axes(face, w, h)
    middle = ((face[0] + face[2] / 2) * w, (face[1] + face[3] / 2) * h)
    cv2.ellipse(mask, (round(middle[0] * 16), round(middle[1] * 16)),
                (max(16, round(across * .44 * scale * 16)), max(16, round(tall * .46 * scale * 16))), angle, 0, 360, 1, -1, cv2.LINE_8, 4)
    return mask


def _heads(rgb, faces):
    """[(index, contour points or None, face mask)] of the faces that are one, the largest first."""
    from .skin_steps import _mesh
    shape, heads = rgb.shape[:2], []
    for index in sorted(range(len(faces)), key=lambda i: -faces[i][2] * faces[i][3]):
        points = _mesh(rgb, faces[index])
        heads.append((index, points, _oval(shape, faces[index], points)))
    return heads


def _covers(body, mask):
    area = cv2.countNonZero(mask)
    return cv2.countNonZero((body[mask > 0] >= .5).astype(np.uint8)) / area if area else 0.


def find(image, faces, segments):
    """The persons on a picture. `faces`: rows of `retouch.detect_faces`; `segments`: PortraitSegments."""
    from .people import detect_people
    from .portrait_segments import at_shape
    small = resize_photo(image, SIDE)
    shape = h, w = small.shape[:2]
    heads = _heads(small, faces)
    bodies = [body for body in detect_people(small)] if min(h, w) >= 48 else []
    behind = at_shape(segments.background, shape)
    # Which body belongs to which face. One that covers two faces is two persons the pose model took for one.
    inside = [[number for number, (_, _, mask) in enumerate(heads) if _covers(body.mask, mask) >= .5] for body in bodies]
    drop, body_of, alone = set(), {}, []
    for index, own in zip(range(len(bodies)), inside):
        sure = [number for number in own if heads[number][1] is not None]
        if sure:            # a tattoo, a printed face: no contour, and on a person who has a face
            drop.update(number for number in own if heads[number][1] is None and faces[heads[number][0]][14] < .87)
        own = [number for number in own if number not in drop]
        if len(own) == 1 and own[0] not in body_of:
            body_of[own[0]] = index
        elif not own:
            alone.append(index)
    heads_kept = [number for number in range(len(heads)) if number not in drop]
    for index in list(alone):
        # A body without its head just below a face that has no body: they are one.
        x0, y0, x1, y1 = bodies[index].bbox
        for number in heads_kept:
            face = faces[heads[number][0]]
            middle = face[0] + face[2] / 2, face[1] + face[3] / 2
            if number not in body_of and x0 - .3 * face[2] < middle[0] < x1 + .3 * face[2] and y0 - 1.6 * face[3] < middle[1] < y0 + .6 * face[3]:
                body_of[number] = index
                alone.remove(index)
                break
    alone = [index for index in alone if _alone(bodies[index], bodies, behind, [heads[n][2] for n in heads_kept])]
    markers, owners, cost, skulls = _markers(small, faces, heads, heads_kept, bodies, body_of, alone, segments, behind)
    somebody = (behind < .5) | (markers > 1)
    for body in bodies:
        somebody |= body.mask >= .5
    seen = [None if index is None else bodies[index].mask >= .5 for _, index in owners]
    labels = _grown(small, markers, somebody, cost, skulls, seen)
    skin = at_shape(segments.skin, shape) > .5
    persons = []
    for value, (number, index) in enumerate(owners, 1):
        own = labels == value
        if number is not None:
            face = faces[heads[number][0]]
            place, which = (face[0] + face[2] / 2, face[1] + face[3] / 2), heads[number][0]
            box = face[0], face[1], face[0] + face[2], face[1] + face[3]
        else:
            place, box, which = bodies[index].pin, bodies[index].bbox, None
        persons.append(Person(tuple(round(float(min(max(v, 0.), 1.)), DIGITS) for v in place), which, tuple(map(float, box)),
                              float((own & skin).mean())))
    order = sorted(range(len(persons)), key=lambda i: persons[i].place)
    table = np.zeros(256, np.uint8)
    for new, old in enumerate(order, 1):
        table[old + 1] = new
    return People(tuple(persons[i] for i in order), table[labels])


def _alone(body, bodies, behind, faces):
    """Whether a body without a face is a person: large enough, not background, not a piece of somebody with a face."""
    solid = body.mask >= .5
    if solid.mean() < LEAST_BODY or behind[solid].mean() > .5:
        return False
    return not any(_covers(body.mask, mask) >= .25 for mask in faces)


def _markers(small, faces, heads, kept, bodies, body_of, alone, segments, behind):
    """The pixels whose owner is sure: (int32 marks: 1 for nobody, then a number for each person; [(head, body)] of the persons;
    how far each pixel is from each of them; how far from each head)."""
    from .portrait_segments import at_shape
    shape = h, w = small.shape[:2]
    marks = np.zeros(shape, np.int32)
    marks[behind > .92] = 1
    owners = [(number, body_of.get(number)) for number in kept] + [(None, index) for index in alone]
    ovals = {number: heads[number][2] for number in kept}
    hairy = at_shape(np.maximum(segments.hair, segments.skin), shape)
    column, row = np.arange(w, dtype=np.float32)[None], np.arange(h, dtype=np.float32)[:, None]
    away, skull, under = {}, {}, {}
    for number in kept:
        face = faces[heads[number][0]]
        size = max(4., .5 * (face[2] * w + face[3] * h))
        away[number] = cv2.distanceTransform(1 - ovals[number], cv2.DIST_L2, 5) / size
        # The head with its hair: an ellipse that goes further up than the face, 1 at its rim.
        _, along, down, across, tall = face_axes(face, w, h)
        x, y = (face[0] + face[2] / 2) * w, (face[1] + face[3] / 2) * h
        dx, dy = column - (x - .235 * tall * down[0]), row - (y - .235 * tall * down[1])
        skull[number] = np.hypot((dx * along[0] + dy * along[1]) / max(.62 * across, 2.), (dx * down[0] + dy * down[1]) / max(.69 * tall, 2.))
        # Below a head its body goes on: sideways counts, downwards hardly.
        under[number] = np.hypot((column - x) / size, np.where(row > y, .3, 1.) * (row - y) / size)
    # In one head and further out of every other by far: its hair, its ears.
    near = {}
    for number in kept:
        others = [skull[other] for other in kept if other != number]
        rest = np.minimum.reduce(others) if others else np.full(shape, 9., np.float32)
        near[number] = (skull[number] < 1.2) & (skull[number] < .8 * rest)
        for other in kept:
            if other != number:
                near[number] &= ovals[other] == 0
    solid = [body.mask >= .8 for body in bodies]
    k = 2 * max(1, round(.004 * max(shape))) + 1
    for value, (number, index) in enumerate(owners, 2):
        if index is not None:
            own = solid[index].copy()
            for other, mask in enumerate(solid):
                if other != index:
                    own &= bodies[other].mask < .3
            own = cv2.erode(own.astype(np.uint8), np.ones((k, k), np.uint8)) > 0
            for other in kept:                      # (nothing round the head of somebody else)
                if other != number:
                    own &= away[other] > .45
                    if number is not None:
                        own &= under[number] < .8 * under[other]
            marks[own] = value
    for value, (number, _) in enumerate(owners, 2):
        if number is None:
            continue
        marks[near[number] & (hairy > .6)] = value
        face = faces[heads[number][0]]
        _, along, down, across, tall = face_axes(face, w, h)
        # The neck and what is below it, for a body the pose model did not give.
        if number not in body_of and down[1] > .8:
            middle = np.array(((face[0] + face[2] / 2) * w, (face[1] + face[3] / 2) * h))
            strip = np.zeros(shape, np.uint8)
            cv2.line(strip, tuple(int(v) for v in middle + down * .6 * tall), tuple(int(v) for v in middle + (0, 1.5 * tall)), 1,
                     max(1, round(.35 * across)))
            own = (strip > 0) & (behind < .3)
            for other in kept:
                if other != number:
                    own &= away[other] > .3
            marks[own & (marks < 2)] = value
    cores = {number: _oval(shape, faces[heads[number][0]], heads[number][1], .8) > 0 for number in kept}
    several = sum(core.astype(np.uint8) for core in cores.values()) if cores else None
    for value, (number, _) in enumerate(owners, 2):
        if number is not None:
            marks[cores[number] & (several > 1)] = 0        # (one before the other: the edges between them decide)
            marks[cores[number] & (several == 1)] = value
    costs = []
    for number, index in owners:
        if number is not None:
            costs.append(under[number])
        else:
            x0, y0, x1, y1 = bodies[index].bbox
            size, (x, y) = max(4., .35 * (x1 - x0) * w), bodies[index].pin
            costs.append(np.hypot((column - x * w) / size, .5 * (row - y * h) / size))
    return marks, owners, costs, [skull.get(number) for number, _ in owners]


def _grown(small, markers, somebody, costs, skulls, seen):
    """uint8: whose each pixel is. From the marks outwards, stopping at the edges in the picture. What is `somebody` and was
    not reached (a hand further off) goes to the nearest; the hem of a person goes a little beyond him. `skulls`: how far each
    pixel is from each head (1: its rim) or None; `seen`: where the pose model saw each body, or None."""
    if not costs:
        return np.zeros(markers.shape, np.uint8)
    picture = cv2.bilateralFilter((small >> 8).astype(np.uint8) if small.dtype == np.uint16 else small, 5, 24, 3)
    marks = markers.copy()
    cv2.watershed(np.ascontiguousarray(picture[..., ::-1]), marks)
    marks[0], marks[-1], marks[:, 0], marks[:, -1] = marks[1], marks[-2], marks[:, 1], marks[:, -2]    # (it leaves the rim)
    owned = np.where((marks > 1) & somebody, marks - 1, 0).astype(np.uint8)
    left = somebody & (owned == 0)
    if left.any():
        every = np.stack(costs)
        first = every.argmin(axis=0)
        owned = np.where(left & (every.min(axis=0) < 4.), first + 1, owned).astype(np.uint8)
    # Between persons far apart one of them can grow through the crowd behind up to the ear of the other: what lies at a head
    # is of that head, unless the body of the other was seen there (an arm before the face).
    for number, skull in enumerate(skulls, 1):
        if skull is None:
            continue
        for other, (far, body) in enumerate(zip(skulls, seen), 1):
            if other != number:
                stray = (owned == other) & (skull < 1.6)
                if far is not None:
                    stray &= far > 2 * skull
                if body is not None:
                    stray &= ~body
                owned[stray] = number
    return extended(owned, .012)


def extended(labels, reach):
    """The labels, with what is nobody's and no further than `reach` (in long sides) from a person given to the nearest."""
    known = np.uint8(labels > 0)
    if not known.any():
        return labels
    distance, nearest = cv2.distanceTransformWithLabels(1 - known, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    of = np.zeros(int(nearest.max()) + 1, np.uint8)
    of[nearest[known > 0]] = labels[known > 0]
    return np.where(distance <= reach * max(labels.shape), of[nearest], 0).astype(np.uint8)
