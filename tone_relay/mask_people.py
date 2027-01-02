"""3.3: what the mask page needs to know of the persons of a photo — the ONE place it asks.

    persons(image, analysis)            the persons, each with a picture and the parts that were found of him
    matte(image, analysis, person, parts)   what 整個人, or those parts, cover: the red tint of the person's page
    mask_for(person, parts, number)     the mask 建立 makes

Until the selection of persons of 3.3 is in the program (its own module, with a mask kind of its own), these are answered
with what 3.2 has: `one_person.of` tells the persons apart, and the mask of one person is the selection 「AI 人物」 inside
an ellipse around him — kinds every version since 2.8 reads. No part of a person is known this way (`Found.parts` is
empty, and the page then offers 整個人 only). The three functions run off the interface thread, but `mask_for`."""
from dataclasses import dataclass

import cv2
import numpy as np

from .i18n import tr
from .imaging import LightMask, MaskPart

try:                                # 3.3: the selection of persons, once it is in the program (feature/3.3-people)
    from . import people_select as _select
except ImportError:
    _select = None

# (name, what the page calls it), in the order of the page
PARTS = (('face_skin', '臉部皮膚'), ('body_skin', '身體皮膚'), ('brows', '眉毛'), ('sclera', '眼白'), ('iris', '虹膜與瞳孔'),
         ('lips', '嘴唇'), ('teeth', '牙齒'), ('hair', '頭髮'), ('clothes', '衣服'))
PICTURE = 128           # px of a person's picture


@dataclass(frozen=True, eq=False)
class Found:
    number: int             # from 0, left to right
    place: tuple            # (x, y) in fractions of the frame: what a record remembers him by
    box: tuple              # (left, top, right, bottom) of all of him, in fractions
    picture: np.ndarray     # uint8 RGB, square: his face, or the top of his body where no face was found
    parts: tuple = ()       # the names of `PARTS` that were found of him


def _picture(image, box):
    h, w = image.shape[:2]
    cx, cy = (box[0] + box[2]) / 2 * w, (box[1] + box[3]) / 2 * h
    side = max((box[2] - box[0]) * w, (box[3] - box[1]) * h) * 1.35
    side = max(8., min(side, w, h))
    x0 = int(round(min(max(cx - side / 2, 0), w - side)))
    y0 = int(round(min(max(cy - side / 2, 0), h - side)))
    crop = image[y0:y0 + int(side), x0:x0 + int(side)]
    if crop.dtype == np.uint16:
        crop = (crop >> 8).astype(np.uint8)
    return cv2.resize(crop, (PICTURE, PICTURE), interpolation=cv2.INTER_AREA)


def persons(image, analysis=None):
    """(the analysis, the persons of the photo). `analysis`: the one the window has of this photo, or None to make one."""
    if _select is not None:
        return analysis, tuple(_select.persons(image, analysis))
    from . import one_person
    from .retouch import analyze
    if analysis is None:
        analysis = analyze(image)
    people = one_person.of(analysis, image)
    found = []
    height, width = people.labels.shape
    for number, person in enumerate(people.persons):
        ys, xs = np.nonzero(people.labels == number + 1)
        if len(xs):
            extent = (xs.min() / width, ys.min() / height, (xs.max() + 1) / width, (ys.max() + 1) / height)
        else:
            extent = person.box
        if person.face is not None:
            shown = person.box
        else:                       # the top of the body, as wide as it is
            top = min(extent[3], extent[1] + (extent[2] - extent[0]) * width / max(height, 1))
            shown = extent[0], extent[1], extent[2], top
        found.append(Found(number, tuple(person.place), tuple(float(v) for v in extent), _picture(image, shown)))
    return analysis, tuple(found)


def matte(image, analysis, person, parts=()):
    """How far each pixel is this person's (0 to 1), at the size the persons were told apart at."""
    if _select is not None:
        return _select.matte(image, analysis, person, tuple(parts))
    from . import one_person
    people = one_person.of(analysis, image)
    return people.share(person.number, people.labels.shape)


def mask_for(person, parts=(), number=None):
    """The mask of this person. `number`: what the list calls him (人物 N)."""
    if _select is not None:
        from dataclasses import replace
        mask = _select.mask_for(person, tuple(parts))
        return replace(mask, name=f'{tr("人物")} {number + 1}') if number is not None and not parts else mask
    left, top, right, bottom = person.box
    cx, cy = (left + right) / 2, (top + bottom) / 2
    rx, ry = (right - left) / 2 * 1.12 + .01, (bottom - top) / 2 * 1.08 + .01
    around = MaskPart('radial', 'intersect', (round(cx, 5), round(cy, 5)), (round(cx + rx, 5), round(cy + ry, 5)), feather=.12)
    name = f'{tr("人物")} {(person.number if number is None else number) + 1}'
    return LightMask('person', (.5, .5), (.75, .5), exposure=0., feather=0., parts=(around,), name=name)
