"""One person of a photo as a selection: all of him, or parts of him (3.3).

The mask page shows the people of a photo as round pictures; a click makes a mask of that person, or of his face skin, body
skin, brows, whites of the eyes, irises, lips, teeth, hair or clothes. It is an aid, as Lightroom's is: it may take a hand for
the neighbour's. What it must have is a clean edge (hair, a wig's strands, a hat, fingers).

Who is who comes from the scene model the program has since 2.8 (EoMT Small, COCO panoptic): it answers with one query for
every person, which `scene.persons_of` keeps apart. Measured on the owner's 25 two-person photos it tells the two apart on all
25; what 3.2 had for the retouching of one person (`one_person.find`: faces, the pose model, a watershed) does on 16, and is
what is used when the scene model is not installed. The finder is a function, `FINDERS`, so another can take its place.

The edge comes from the fine subject network (BiRefNet Lite) run on the person's own crop, as for 'AI 人物', and counts only on
and close to the person's own cells; without that network the scene model's cells are drawn to the photo's own edges by a
guided filter. Between two people each pixel of the edge is shared in the proportion of their own cells.

A person is remembered by a place, as `one_person.py` does: a point in fractions of the developed frame, the middle of the
face or a point well inside the body. No face is recognised. The selection is an AI selection like 'AI 人物', and its kind
says whom and what:

    person@0.41230,0.33810/whole            the whole person at that place
    person@0.41230,0.33810/hair+clothes     his hair and his clothes

so that everything that carries the kind of an AI selection (a mask, a mask's part, an operand, the copied settings, the cache
of mattes) carries a person without a field of its own: a record has nothing new in it while no person is selected, and an
earlier version leaves such a mask out as it leaves out every kind it does not know.

Everything is found once per photo on frames of fixed sizes and kept with the photo's other AI selections: the preview, the
100 % view and the export are handed the same mattes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from threading import RLock

import cv2
import numpy as np

from .color import as_float, smoothstep

PREFIX = 'person@'
PARTS = ('whole', 'face_skin', 'body_skin', 'brows', 'sclera', 'iris', 'lips', 'teeth', 'hair', 'clothes')
TITLES = {'whole': '整個人', 'face_skin': '臉部皮膚', 'body_skin': '身體皮膚', 'brows': '眉毛', 'sclera': '眼白',
          'iris': '虹膜與瞳孔', 'lips': '嘴唇', 'teeth': '牙齒', 'hair': '頭髮', 'clothes': '衣服'}
LABEL = 'AI 人物 · 單人'
DIGITS = 5                  # a place is kept in hundred thousandths of the frame, as `one_person` keeps it
WORK = 1560                 # px of the long side on which faces and their contours are found (`skin_steps.WORK`)
CLASSES = 900               # px of the long side on which skin, hair and clothes are told apart (`match_region.WORK`)
PICTURE = 900               # px of the long side of the frame the round pictures are cut from
MOST = 12                   # people of one photo
NEAR = .2                   # of the frame: a place that lies on nobody means the nearest person no further away than this
LEAST = .0004               # of the frame: less of a large part (skin, hair, clothes) is no part
LEAST_FEATURE = 12.         # px at the matte's size: less of a brow, an eye, lips or teeth is nothing to select
_LOCK = RLock()


def resize_photo(image, side):
    from .imaging import resize_photo as resized            # (imaging.py reads the kinds of this module: not at the top)
    return resized(image, side)
# Face Mesh: the opening of the mouth, along the upper lip and back along the lower.
FEATURES = ('brows', 'sclera', 'iris', 'lips', 'teeth')            # of a face: from its contour model
INNER_LIP = (78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95)


# --- the kind ----------------------------------------------------------------------------------------------------------

def _rounded(place):
    return tuple(round(min(max(float(v), 0.), 1.), DIGITS) for v in place)


def kind_of(place, parts=('whole',)):
    """The kind of the selection of `parts` of the person at `place`. With 'whole' the other parts say nothing more."""
    chosen = [part for part in PARTS if part in tuple(parts)]
    if 'whole' in chosen or not chosen:
        chosen = ['whole']
    x, y = _rounded(place)
    return f'{PREFIX}{x:.{DIGITS}f},{y:.{DIGITS}f}/{"+".join(chosen)}'


def parse(kind):
    """((x, y), parts) of a person's kind; None for anything else, and for what makes no sense."""
    if not isinstance(kind, str) or not kind.startswith(PREFIX) or len(kind) > 160:
        return None
    where, _, what = kind[len(PREFIX):].partition('/')
    try:
        x, y = (float(value) for value in where.split(','))
    except ValueError:
        return None
    parts = tuple(what.split('+'))
    if not (isfinite(x) and isfinite(y) and 0 <= x <= 1 and 0 <= y <= 1) or not parts or len(set(parts)) != len(parts) \
            or any(part not in PARTS for part in parts):
        return None
    return (x, y), parts


def is_kind(kind):
    return parse(kind) is not None


def clean(kind):
    """The kind as this version writes it (places rounded, parts in their order), or None."""
    known = parse(kind)
    return kind_of(*known) if known else None


def moved(kind, point):
    """The kind with its place taken to another frame. `point`: (x, y) before -> (x, y) now. Other kinds as they are."""
    known = parse(kind)
    return kind_of(point(known[0]), known[1]) if known else kind


def title(kind):
    """What the selection is called (zh-TW; the interface translates it): 整個人, or 頭髮、衣服."""
    known = parse(kind)
    return '、'.join(TITLES[part] for part in known[1]) if known else ''


class Labels(dict):
    """The names of the AI selections by kind. The kinds of single persons are endless (one per place and parts), and so
    are those of `open`, [(whether a kind is one of them, their name)] (`colour_range.py`): they are known and named
    without being listed, so that a list of the kinds (a menu) shows the fixed ones only."""
    open = ()

    def named(self, kind):
        if is_kind(kind):
            return LABEL
        return next((name for known, name in self.open if known(kind)), None)

    def __contains__(self, kind):
        return dict.__contains__(self, kind) or self.named(kind) is not None

    def __missing__(self, kind):
        name = self.named(kind)
        if name is None:
            raise KeyError(kind)
        return name

    def get(self, kind, default=None):
        return self[kind] if kind in self else default


# --- the people of a photo ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Person:
    place: tuple            # (x, y) in fractions of the frame: the middle of the face, else a point well inside the body
    box: tuple              # (left, top, right, bottom) of the whole person in fractions
    face: tuple | None      # (left, top, right, bottom) of the face, or None where none was found
    sure: float = 1.        # how sure the finder is that this is a person
    # For the mask page (`persons`): the square picture for the list (uint8 RGB), and the parts that were found on him.
    picture: np.ndarray | None = field(default=None, compare=False, repr=False)
    parts: tuple = ()


@dataclass(eq=False)
class People:
    persons: tuple          # of Person, from left to right
    size: tuple             # (width, height) the mattes are kept at (`ai_masks.matte_size`)
    own: list               # per person: bool, whose each cell is (any size, all alike)
    shares: list            # per person: float32 0..1, the finder's own soft answer (same size)
    finder: str             # which of FINDERS found them
    frame: np.ndarray       # uint8 RGB, PICTURE px: what the round pictures are cut from
    faces: np.ndarray       # rows of `retouch.detect_faces` on the frame of WORK px
    face_of: tuple = ()     # per person: which of `faces`, or None
    fine: bool = False      # the whole mattes have the fine network's edges
    wholes: list | None = None          # per person: float32 (height, width), once somebody asked
    planes: list | None = None          # per person: {part: float32 plane of the matte's size}, where the part is on the photo
    parts: dict = field(default_factory=dict)       # {number: {part: float32}}, once somebody asked

    def at(self, place):
        """Number of the person a place lies on, or None."""
        if not self.persons:
            return None
        h, w = self.own[0].shape
        x, y = min(max(int(place[0] * w), 0), w - 1), min(max(int(place[1] * h), 0), h - 1)
        for number, own in enumerate(self.own):
            if own[y, x]:
                return number
        return None

    def match(self, place):
        """Number of the person meant by a place: whom it lies on, else the nearest no further than NEAR (a selection
        pasted onto the next photo of a series, where everybody stands a little elsewhere); None: nobody."""
        number = self.at(place)
        if number is not None:
            return number
        away = [float(np.hypot(place[0] - person.place[0], place[1] - person.place[1])) for person in self.persons]
        return int(np.argmin(away)) if away and min(away) <= NEAR else None

    def found(self, number):
        """The parts that were found on person `number`, in the order of PARTS without 'whole', once `planes_of` has looked.
        Judged on the finder's own cells, so that it is known before the fine network has run, and the same after."""
        if self.planes is None:
            return ()
        own = cv2.resize(self.own[number].astype(np.float32), self.size, interpolation=cv2.INTER_LINEAR)
        area = self.size[0] * self.size[1]
        return tuple(part for part in PARTS[1:] if part in self.planes[number]
                     and float((self.planes[number][part] * own).sum()) >= (LEAST_FEATURE if part in FEATURES else LEAST * area))

    def picture(self, number, side=96):
        """The square picture of a person for the list: uint8 RGB (side, side, 3). His face with some room, or the upper end of
        his body where no face was found."""
        person = self.persons[number]
        h, w = self.frame.shape[:2]
        if person.face is not None:
            x0, y0, x1, y1 = person.face
            half = .5 * 1.7 * max((x1 - x0) * w, (y1 - y0) * h)
            middle = (x0 + x1) / 2 * w, ((y0 + y1) / 2 - .06 * (y1 - y0)) * h
        else:
            x0, y0, x1, y1 = person.box
            half = .5 * min((x1 - x0) * w, (y1 - y0) * h)
            middle = (x0 + x1) / 2 * w, y0 * h + half
        half = max(4., min(half, .5 * min(w, h)))
        left = int(round(min(max(middle[0] - half, 0), w - 2 * half)))
        top = int(round(min(max(middle[1] - half, 0), h - 2 * half)))
        part = self.frame[top:top + int(round(2 * half)), left:left + int(round(2 * half))]
        return cv2.resize(part, (side, side), interpolation=cv2.INTER_AREA if part.shape[0] >= side else cv2.INTER_LINEAR)


def _box(mask):
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    return xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h


def _inside(mask):
    """A point well inside a region, in fractions: the place a person without a face is remembered by."""
    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    y, x = np.unravel_index(int(depth.argmax()), depth.shape)
    return (x + .5) / mask.shape[1], (y + .5) / mask.shape[0]


def by_scene(image, known, progress=None):
    """The scene model's own queries: [(how sure, own cells, soft answer)], or None without the model."""
    from . import ai_masks, scene
    ai_masks.scene_key(known)
    if ai_masks.scene_scores(image, known, progress) is None:
        return None
    if '_scene_people' not in known:
        known['_scene_people'] = _with_loose_cells(scene.people(image, known['_scene_key']), known['_scene'])
    return known['_scene_people']


def _with_loose_cells(found, scores):
    """The people with the cells that are of a person by the model's classes and of nobody by its queries: a forearm over a
    table, a hat, a boot, which it answers with a query of their own that it is not sure of. A piece that touches somebody
    goes to one person, whole; one that touches nobody is left (somebody the model is not sure of)."""
    from . import scene
    if not found:
        return found
    shape = found[0][1].shape
    person = cv2.resize(scene.share(scores, 'person').astype(np.float32), shape[::-1], interpolation=cv2.INTER_LINEAR) > .4
    owner = np.zeros(shape, np.int32)
    for number, (_, own, _) in enumerate(found, 1):
        owner[own] = number
    loose = person & (owner == 0)
    if not loose.any():
        return found
    count, pieces = cv2.connectedComponents(loose.astype(np.uint8), connectivity=8)
    beside = [cv2.dilate(own.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0 for _, own, _ in found]
    given = np.zeros(shape, np.int32)
    for index in range(1, count):
        piece = pieces == index
        contact = [int((piece & near).sum()) for near in beside]
        if not max(contact):
            continue
        # Whose it is: the one whose own query saw the most of it, clearly; else the one it touches most.
        seen = [float(share[piece].mean()) for _, _, share in found]
        first, second = sorted(seen, reverse=True)[:2] if len(seen) > 1 else (seen[0], 0.)
        whose = int(np.argmax(seen)) if first >= .05 and first >= 1.5 * second and contact[int(np.argmax(seen))] else int(np.argmax(contact))
        given[piece] = whose + 1
    return [(sure, own | (given == number), np.maximum(share, (given == number).astype(np.float32)))
            for number, (sure, own, share) in enumerate(found, 1)]


def by_pose(image, known, progress=None):
    """What 3.2 tells persons apart with for the retouching (`one_person.find`): faces, the pose model, the edges between."""
    from . import one_person, retouch
    frame = resize_photo(image, WORK)
    analysis = retouch.analyze(frame)
    people = one_person.of(analysis, frame)
    return [(1., people.labels == number + 1, (people.labels == number + 1).astype(np.float32))
            for number in range(len(people.persons))]


FINDERS = (('scene', by_scene), ('pose', by_pose))      # the first that answers is used


def _faces(frame):
    from .retouch import detect_faces
    try:
        return np.asarray(detect_faces(frame), np.float32).reshape(-1, 15)
    except (cv2.error, OSError, ValueError):
        return np.zeros((0, 15), np.float32)


def find(image, known=None, *, progress=None, finders=None):
    """The people of a photo, found once and kept in `known` (the photo's cache of AI selections). Runs the scene model
    (about 2 s) and the face detector; not for the interface thread. The mattes come later, with `whole_of` and
    `parts_of`."""
    from . import ai_masks
    known = {} if known is None else known
    with _LOCK:
        ai_masks.scene_key(known)
        adopt(image, known)
        held = known.get('_people')
        if held is not None:
            return held
        if progress:
            progress('尋找人物…')
        found, name = None, ''
        for name, finder in (FINDERS if finders is None else finders):
            found = finder(image, known, progress)
            if found is not None:
                break
        found = [item for item in (found or ()) if item[1].any()][:MOST]
        found.sort(key=lambda item: _box(item[1])[0] + _box(item[1])[2])         # from left to right
        work = resize_photo(image, WORK)
        faces = _faces(work) if found else np.zeros((0, 15), np.float32)
        own = [item[1] for item in found]
        face_of = _faces_of(own, faces)
        persons = []
        for number, (sure, mask, _) in enumerate(found):
            face = None if face_of[number] is None else faces[face_of[number]]
            box = None if face is None else (float(face[0]), float(face[1]), float(face[0] + face[2]), float(face[1] + face[3]))
            place = _inside(mask) if face is None else ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            persons.append(Person(_rounded(place), tuple(map(float, _box(mask))), box, float(sure)))
        small = resize_photo(image, PICTURE)
        frame = (small >> 8).astype(np.uint8) if small.dtype == np.uint16 else np.ascontiguousarray(small)
        held = known['_people'] = People(tuple(persons), ai_masks.matte_size(image), own, [item[2] for item in found], name,
                                         frame, faces, tuple(face_of))
        return held


def _faces_of(own, faces):
    """Per person the face that lies on him: the largest of those whose middle he owns. A face belongs to one person."""
    chosen = [None] * len(own)
    for index in sorted(range(len(faces)), key=lambda i: -faces[i][2] * faces[i][3]):
        face = faces[index]
        for number, mask in enumerate(own):
            h, w = mask.shape
            x0, x1 = int((face[0] + .3 * face[2]) * w), int(np.ceil((face[0] + .7 * face[2]) * w))
            y0, y1 = int((face[1] + .3 * face[3]) * h), int(np.ceil((face[1] + .7 * face[3]) * h))
            middle = mask[max(y0, 0):max(y1, y0 + 1), max(x0, 0):max(x1, x0 + 1)]
            if chosen[number] is None and middle.size and middle.mean() >= .5:
                chosen[number] = index
                break
    return chosen


# --- the whole person ---------------------------------------------------------------------------------------------------

def _crops(people):
    """[(numbers of the persons, (left, top, right, bottom) in fractions)]: the windows the fine network is run on. Each person
    has his own, so that he fills it; two whose windows are almost the same share one."""
    windows = []
    for number, person in enumerate(people.persons):
        x0, y0, x1, y1 = person.box
        pad = max(.02, .12 * max(x1 - x0, y1 - y0))
        windows.append(([number], (max(0., x0 - pad), max(0., y0 - pad), min(1., x1 + pad), min(1., y1 + pad))))
    merged = True
    while merged:
        merged = False
        for i in range(len(windows)):
            for j in range(i + 1, len(windows)):
                a, b = windows[i][1], windows[j][1]
                both = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
                side = lambda box: max(box[2] - box[0], box[3] - box[1])
                if side(both) <= 1.25 * max(side(a), side(b)):
                    windows[i] = windows[i][0] + windows[j][0], both
                    del windows[j]
                    merged = True
                    break
            if merged:
                break
    return windows


def _shared(image, people):
    """Per person how far each pixel of the matte is his rather than another person's (0..1): his own cells, drawn to the
    photo's edges; what is nobody's belongs to the nearest."""
    from .ai_masks import _outline
    size = people.size
    if len(people.persons) == 1:
        return [np.ones(size[::-1], np.float32)]
    drawn = [_outline(image, own.astype(np.float32), size, low=.3, high=.7) for own in people.own]
    total = np.sum(drawn, axis=0)
    known = np.uint8(total > .05)
    first = np.argmax(drawn, axis=0)
    if known.any() and not known.all():
        _, nearest = cv2.distanceTransformWithLabels(1 - known, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        of = np.zeros(int(nearest.max()) + 1, np.int64)
        of[nearest[known > 0]] = first[known > 0]
        first = np.where(known > 0, first, of[nearest])
    return [np.where(known > 0, plane / np.maximum(total, 1e-6), first == number).astype(np.float32)
            for number, plane in enumerate(drawn)]


def whole_of(image, people, known=None, *, gpu=True, again=False, cutout=..., progress=None):
    """The matte of every person of the photo, all of him: a list of float32 (height, width) of `people.size`, in the order of
    `people.persons`. Made once and kept. `cutout`: the fine network for a crop (`ai_masks._cutout`), None for none."""
    from . import ai_masks, scene
    with _LOCK:
        if people.wholes is not None:
            return people.wholes
        size = people.size
        if not people.persons:
            people.wholes = []
            return people.wholes
        if cutout is ...:
            cutout = ai_masks._cutout(gpu, again)
        scores = (known or {}).get('_scene')
        height, width = image.shape[:2]
        rows, columns = people.own[0].shape
        cell = max(size) / max(rows, columns) * (4 if people.finder == 'scene' else 1)       # px of the matte to a cell of the finder
        cell = max(cell, max(size) / 256)
        shared = _shared(image, people)
        plain = [ai_masks._outline(image, share, size) for share in people.shares]
        other = None
        if scores is not None:
            # Another thing beside the person (a table, a sign, a cup): what the cutout takes of it is not the person.
            things = scores[list(scene.THINGS)].sum(0).astype(np.float32)
            other = smoothstep(.25, .55, ai_masks._resized(things, size))
        wholes = [None] * len(people.persons)
        fine = cutout is not None
        for numbers, (left, top, right, bottom) in (_crops(people) if cutout is not None else ()):
            x0, y0 = int(left * width), int(top * height)
            crop = image[y0:max(y0 + 1, round(bottom * height)), x0:max(x0 + 1, round(right * width))]
            a, b = round(x0 / width * size[0]), round(y0 / height * size[1])
            c = min(size[0], round((x0 + crop.shape[1]) / width * size[0]))
            d = min(size[1], round((y0 + crop.shape[0]) / height * size[1]))
            if min(crop.shape[:2]) < 32 or c - a < 8 or d - b < 8:
                continue
            if progress:
                progress('建立遮罩 · BiRefNet Lite')
            alpha = ai_masks._resized(np.asarray(cutout(crop), np.float32), (c - a, d - b))
            for number in numbers:
                mine = cv2.resize(people.own[number].astype(np.uint8) * 255, size, interpolation=cv2.INTER_LINEAR)[b:d, a:c] > 127
                if not mine.any() or (alpha[mine] > .5).mean() < .6:
                    continue                                    # another thing of the crop was cut out: the plain outline
                sure = smoothstep(.6, .85, ai_masks._resized(people.shares[number], size)[b:d, a:c])
                away = cv2.distanceTransform((~mine).astype(np.uint8), cv2.DIST_L2, 5)
                inside = cv2.distanceTransform(mine.astype(np.uint8), cv2.DIST_L2, 5)
                reach = 3. * cell
                gate = 1 - smoothstep(reach * .5, reach, away)
                if other is not None:
                    gate = gate * (1 - other[b:d, a:c] * smoothstep(.4 * cell, 1.1 * cell, away))
                # Inside, the finder fills what the cutout left out (a dark leg behind a table).
                core = smoothstep(cell, 2.2 * cell, inside) * sure
                fused = np.maximum(alpha * gate, core)
                # What the cutout passed over of him (a gloved hand on a dark table, a boot) keeps the plain outline: the
                # pieces of his cells it left out that are wider than a rim.
                side = 2 * max(1, round(.8 * cell)) + 1
                left_out = cv2.morphologyEx((mine & (alpha < .35)).astype(np.uint8), cv2.MORPH_OPEN,
                                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side)))
                if left_out.any():
                    side = 2 * max(1, round(1.5 * cell)) + 1
                    around = cv2.dilate(left_out, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))) > 0
                    fused = np.where(around, np.maximum(fused, plain[number][b:d, a:c]), fused)
                matte = np.zeros(size[::-1], np.float32)
                matte[b:d, a:c] = fused
                wholes[number] = matte
        for number in range(len(wholes)):
            if wholes[number] is None:
                fine = False
                wholes[number] = plain[number]
            wholes[number] = np.clip(wholes[number] * shared[number], 0., 1.).astype(np.float32)
        people.wholes, people.fine = wholes, fine
        return wholes


# --- his parts ----------------------------------------------------------------------------------------------------------

def _drawn(size, scale, rings, holes=()):
    """Polygons (points in px of the frame they were found on; `scale`: to the matte) as a soft plane of the matte's size."""
    plane = np.zeros(size[::-1], np.float32)
    points = [np.asarray(ring, np.float64) * scale for ring in (*rings, *holes)]
    if not points:
        return plane
    every = np.concatenate(points)
    x0, y0 = np.maximum(np.floor(every.min(0)).astype(int) - 2, 0)
    x1, y1 = np.minimum(np.ceil(every.max(0)).astype(int) + 3, size)
    if x1 <= x0 or y1 <= y0:
        return plane
    times = 4                                                   # (drawn four times as large: an iris is a few pixels wide)
    large = np.zeros(((y1 - y0) * times, (x1 - x0) * times), np.uint8)
    place = lambda ring: np.round((ring - (x0, y0)) * times).astype(np.int32)
    for ring in points[:len(rings)]:
        cv2.fillPoly(large, [place(ring)], 255)
    for ring in points[len(rings):]:
        cv2.fillPoly(large, [place(ring)], 0)
    plane[y0:y1, x0:x1] = cv2.resize(large, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    return plane


def _circle(centre, radius, count=40):
    turn = np.linspace(0, 2 * np.pi, count, endpoint=False)
    return np.asarray(centre, np.float64) + radius * np.stack([np.cos(turn), np.sin(turn)], 1)


def _features(work, face, size):
    """{part: plane} of one face from its contour model: brows, sclera, iris, lips, teeth, and 'openings' (everything of the
    face that is not skin). {} where the model does not see the face (small, turned away)."""
    from .portrait_landmarks import EYE_OPENINGS, OUTER_LIP
    from .skin_steps import BROWS, IRIS, _mesh
    points = _mesh(work, face)
    if points is None:
        return {}
    scale = np.array(size, np.float64) / work.shape[1::-1]
    eyes = [points[list(ring)] for ring in EYE_OPENINGS]
    opening = _drawn(size, scale, eyes)
    discs = []
    for ring in IRIS:
        rim = points[list(ring)]
        discs.append(_circle(rim[0], float(np.linalg.norm(rim[1:] - rim[0], axis=1).mean())))
    iris = np.minimum(_drawn(size, scale, discs), opening)
    mouth = points[list(INNER_LIP)]
    found = {'brows': _drawn(size, scale, [points[list(ring)] for ring in BROWS]), 'iris': iris,
             'sclera': np.clip(opening - iris, 0., 1.), 'lips': _drawn(size, scale, [points[list(OUTER_LIP)]], [mouth])}
    inside = _drawn(size, scale, [mouth])
    found['openings'] = np.maximum.reduce([found['brows'], opening, found['lips'], inside])
    teeth = _teeth(work, mouth, inside, size)
    if teeth is not None:
        found['teeth'] = teeth
    return found


def _teeth(work, mouth, inside, size):
    """Where the open mouth shows teeth: light and without much colour beside the lips. None: the mouth is shut."""
    x0, y0 = np.maximum(np.floor(mouth.min(0)).astype(int), 0)
    x1, y1 = np.ceil(mouth.max(0)).astype(int) + 1
    part = as_float(work[y0:y1, x0:x1])
    if min(part.shape[:2]) < 3 or cv2.contourArea(mouth.astype(np.float32)) < 24:
        return None
    region = np.zeros(part.shape[:2], np.uint8)
    cv2.fillPoly(region, [np.round(mouth - (x0, y0)).astype(np.int32)], 1)
    light, dark = part.max(2), part.min(2)
    if not region.any():
        return None
    level = float(np.percentile(light[region > 0], 90))
    white = ((light >= .62 * level) & (light - dark <= .42 * np.maximum(light, 1e-3)) & (light > .16) & (region > 0))
    if white.sum() < .2 * region.sum():
        return None
    plane = np.zeros(work.shape[:2], np.float32)
    plane[y0:y0 + part.shape[0], x0:x0 + part.shape[1]] = cv2.GaussianBlur(white.astype(np.float32), (0, 0), .7)
    return np.minimum(cv2.resize(plane, size, interpolation=cv2.INTER_AREA), inside)


def _classes(image, faces, size):
    """(hair, face skin, body skin, clothes) of everybody on the photo, each float32 of the matte's size; together they are 1
    everywhere: a pixel of a person is of one of them. The network of the retouching, read as `match_region` reads it (a wig
    it took for clothes is hair), and drawn to the photo's edges."""
    from . import match_region
    from .ai_masks import _outline
    small = resize_photo(image, CLASSES)
    classes = match_region._classes(small, faces)
    hair = match_region._hair_taken_for_clothes(small, classes, faces) if len(faces) else classes[..., 1]
    planes = [hair, classes[..., 3] * (1 - hair), classes[..., 2] * (1 - hair),
              np.minimum(classes[..., 4] + classes[..., 5], 1 - hair)]
    total = np.maximum(np.sum(planes, axis=0), 1e-6)
    seen = np.uint8(total > .3)
    first = np.argmax(planes, axis=0)
    if seen.any() and not seen.all():           # (the strands the network calls backdrop are of the part next to them)
        _, nearest = cv2.distanceTransformWithLabels(1 - seen, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        of = np.zeros(int(nearest.max()) + 1, np.int64)
        of[nearest[seen > 0]] = first[seen > 0]
        first = np.where(seen > 0, first, of[nearest])
    radius = max(2, round(max(size) / 256 * 1.2))
    drawn = [_outline(image, np.where(seen > 0, plane / total, first == index).astype(np.float32), size, low=.3, high=.7,
                      radius=radius) for index, plane in enumerate(planes)]
    total = np.maximum(np.sum(drawn, axis=0), 1e-6)
    return [plane / total for plane in drawn]


def planes_of(image, people):
    """Per person {part: where the part is on the photo, float32 of the matte's size}: not yet cut to the person. Made once
    and kept; the scene model is not asked again and the fine network not at all (about 3 s)."""
    with _LOCK:
        if people.planes is None:
            size = people.size
            work = resize_photo(image, WORK)
            classes = _classes(image, people.faces, size) if people.persons else None
            planes = []
            for number in range(len(people.persons)):
                face = people.face_of[number]
                features = _features(work, people.faces[face], size) if face is not None else {}
                skin = 1 - features.pop('openings') if features else 1.
                own = {'hair': classes[0], 'face_skin': classes[1] * skin, 'body_skin': classes[2], 'clothes': classes[3], **features}
                if face is None:                    # (skin of a face nobody found is skin)
                    own['body_skin'] = own['body_skin'] + own.pop('face_skin')
                planes.append(own)
            people.planes = planes
        return people.planes


def parts_of(image, people, known=None, **options):
    """{number: {part: float32 matte}} of everybody: 'whole' and the parts that were found on him. Made once and kept."""
    with _LOCK:
        wholes = whole_of(image, people, known, **options)
        if len(people.parts) == len(people.persons):
            return people.parts
        planes = planes_of(image, people)
        for number, whole in enumerate(wholes):
            found = {'whole': whole}
            for part in people.found(number):
                plane = planes[number][part]
                found[part] = (np.minimum(plane, whole) if part in FEATURES else plane * whole).astype(np.float32)
            people.parts[number] = found
        return people.parts


# --- the selection ------------------------------------------------------------------------------------------------------

def matte_of(image, kind, known=None, **options):
    """The matte of a person's kind on a photo: float32 of `people.size`; zeros where nobody stands at the place or he has none
    of the parts. None: not a person's kind."""
    asked = parse(kind)
    if asked is None:
        return None
    place, parts = asked
    known = {} if known is None else known
    people = find(image, known, progress=options.get('progress'))
    number = people.match(place)
    empty = np.zeros(people.size[::-1], np.float32)
    if number is None:
        return empty
    if parts == ('whole',):
        return whole_of(image, people, known, **options)[number]
    found = parts_of(image, people, known, **options)[number]
    planes = [found[part] for part in parts if part in found]
    return np.maximum.reduce(planes) if planes else empty


# --- for the mask page --------------------------------------------------------------------------------------------------

_RECENT = []                # [(what the frame looks like, its cache)]: the last photos somebody asked about without a cache


def _cache_of(image, known=None):
    """The cache of AI selections to keep a photo's people in: the caller's, else one of this module's for the same frame
    (the page asks before the photo has a mask; the preview asks later with the cache of its own, and is given what the
    page found: `adopt`)."""
    if known is not None:
        adopt(image, known)
        return known
    mark = _mark(image)
    with _LOCK:
        for seen, cache in _RECENT:
            if seen == mark:
                return cache
        _RECENT.append((mark, {}))
        del _RECENT[:-3]
        return _RECENT[-1][1]


def _mark(image):
    from hashlib import sha1
    return image.shape, str(image.dtype), sha1(np.ascontiguousarray(image[::29, ::31]).tobytes()).hexdigest()


def adopt(image, known):
    """Hand a cache that has no people yet those this module found for the same frame."""
    if '_people' in known or not _RECENT:
        return
    mark = _mark(image)
    with _LOCK:
        for seen, cache in _RECENT:
            if seen == mark and cache is not known and cache.get('_people') is not None \
                    and known.get('_scene_key', cache.get('_scene_key')) == cache.get('_scene_key'):
                for name in ('_people', '_scene', '_scene_people', '_scene_key'):
                    if name in cache:
                        known.setdefault(name, cache[name])


def persons(image, analysis=None, known=None, *, progress=None):
    """The people of a photo for the mask page, from left to right: a tuple of Person with `.place`, `.box`, `.picture`
    (uint8 RGB, square: the face, or the upper body where no face was found) and `.parts` (the names of the parts that were
    found on him, of PARTS without 'whole'). Off the interface thread: it runs the scene model and the face models (a few
    seconds), not the fine network. `analysis` is not needed (the faces are found on a frame of this module's own size, so
    that the window and the file have the same). `known`: the photo's cache of AI selections (`PreviewJob.ai_cache`), so
    that the mask made next is not found twice; without it this module keeps the last photos itself."""
    from dataclasses import replace
    known = _cache_of(image, known)
    people = find(image, known, progress=progress)
    planes_of(image, people)
    return tuple(replace(person, picture=people.picture(number), parts=people.found(number))
                 for number, person in enumerate(people.persons))


def matte(image, analysis, person, parts=(), known=None, **options):
    """The selection of a person as the mask will have it: float32 (height, width) 0..1 at the size AI selections are kept
    at. All of him when `parts` is empty or has 'whole', else the union of those parts. Off the interface thread: the first
    call for a photo runs the fine network (BiRefNet Lite, where installed), later ones are looked up. `person`: a Person
    or a place."""
    place = person.place if isinstance(person, Person) else person
    return matte_of(image, kind_of(place, parts or ('whole',)), _cache_of(image, known), **options)


def mask_for(person, parts=()):
    """The mask that selects `parts` of a person (all of him when empty): a LightMask of an AI kind, without feather as the
    other AI selections are made."""
    from .imaging import LightMask
    place = person.place if isinstance(person, Person) else person
    return LightMask(kind_of(place, parts or ('whole',)), (.5, .5), (.75, .5), exposure=0., feather=0.)


def part_for(person, parts=(), mode='add'):
    """The same as a component of a mask (加入 / 減去 / 相交)."""
    from .imaging import MaskPart
    place = person.place if isinstance(person, Person) else person
    return MaskPart(kind_of(place, parts or ('whole',)), mode, feather=0.)


def everybody(people, parts=()):
    """The kinds that select `parts` of each of `people` (a tuple of Person): 所有人 is the first as a mask and the others as
    its added components."""
    return tuple(kind_of(person.place, parts or ('whole',)) for person in people)
