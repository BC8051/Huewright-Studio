"""Whether the eyes of a face may be shut (3.2, orders 4-10; docs/studio/GROUPS-3.2.md), from the lids' contour of the face mesh.

    seen = look(path, found)            # `Lids` of the faces `eyes.find` has found, None for a photo that cannot be read
    may_be_shut(lids)                   # by itself
    may_be_shut(lids, own)              # `own`: how far this face opens its eyes in the other photos of its group (`own_state`)

When in doubt the answer is no. A mark that is wrong is worse than one that is missing: the first is believed.

What is measured is how high the opening between the lids is, by its width. The model draws a shut eye not quite shut (.05 to .17 in what it was
measured with), and a narrow eye that is open lies at .11 to .23: one limit for everybody would mark who laughs, or has narrow eyes. So a face is
held against itself where a group has it with open eyes; alone, only lids that lie flat on each other count.

Not judged at all: a small or uncertain face, a head turned or bent, an eye that something covers. Dark glasses are seen as open eyes, which
is no mark either. Lowered lids of somebody who looks down look like shut ones, and may be marked."""
from dataclasses import dataclass
import json
from statistics import median

import numpy as np

from . import eyes
from .portrait_landmarks import EYE_OPENINGS

VERSION = 1             # of `look`: raise it when it measures otherwise, and what was kept is measured again
SURE = 12.              # of the face mesh (its logit)
WIDE = 16.              # pixels an eye has at least from corner to corner
TURNED, BENT = 20., 21.         # degrees, as the mesh gives them (a head turned by 45 has 27 to 39 there, one bent by 20 has 13 to 31)
HALF = .6               # of the better half of the face, known by itself (`eyes._halves`): below, both eyes lie under something
LINE = .72              # how light the darkest place of an eye is beside its skin: shut lids meet in a dark line, a hand has none
FLAT = .08, .10         # alone: the mean of both eyes, and the wider one
OWN, LOW = .55, .15     # in a group: of how far the face opens them itself, and never above this
OPEN = .17              # an open state is at least this
WITNESSES = 2           # photos of the group that show it


@dataclass(frozen=True)
class Lids:
    """One face. `box`: as `eyes.Face`; `gaps`: the opening of each eye by its width; `clear`: whether it can be judged at all."""
    box: tuple
    gaps: tuple
    clear: bool

    @property
    def gap(self):
        return sum(self.gaps) / 2


def _angles(points):
    """(turned, bent) of the head in degrees; bent: the forehead nearer to the camera than the chin."""
    across, down = points[454] - points[234], points[152] - points[10]
    return (abs(float(np.degrees(np.arctan2(across[2], np.hypot(*across[:2]))))),
            abs(float(np.degrees(np.arctan2(down[2], np.hypot(*down[:2]))))))


def _line(image, outline):
    """How light the darkest place between the lids is, by the skin under the eye (1: as light as the skin)."""
    a, b = outline[0], outline[8]
    width = float(np.hypot(*(b - a)))
    along = (b - a) / width
    down = np.array((-along[1], along[0]))
    down = down if down[1] > 0 else -down
    middle, low = (outline[4] + outline[12]) / 2, outline[12]
    grey = lambda place: float(np.asarray(eyes._square(image, tuple(place), .08 * width, 8)[0], np.float32).mean())
    lines = [grey(middle + step * width * down + side * width * along) for step in np.linspace(-.14, .14, 9) for side in (-.12, 0., .12)]
    skin = median(grey(low + .34 * width * down + side * width * along) for side in (-.3, 0., .3))
    return min(lines) / max(skin, 1.)


def measure(image, known):
    """`Lids` of one face as `eyes` has worked it out (`_Known`), in a uint8 RGB picture."""
    height, width = image.shape[:2]
    row = known.row
    box = tuple(float(v) for v in (row[0], row[1], row[0] + row[2], row[1] + row[3]))
    points = known.points * (width, height, width) if len(known.points) else known.points
    if not len(points) or known.sure < SURE:
        return Lids(box, (1., 1.), False)
    gaps, wide, outlines = [], [], []
    for ring in EYE_OPENINGS:
        outline = points[list(ring)]
        across = float(np.linalg.norm(outline[8] - outline[0]))
        gaps.append(float(np.mean([np.linalg.norm(outline[at] - outline[16 - at]) for at in range(2, 7)])) / max(across, 1e-6))
        wide.append(across)
        outlines.append(outline[:, :2])
    turned, bent = _angles(points)
    clear = min(wide) >= WIDE and turned <= TURNED and bent <= BENT and max(gaps) - min(gaps) <= .09
    if clear and sum(gaps) / 2 <= LOW:                  # (only what may be marked is asked whether something covers it)
        halves = known.halves if known.halves is not None else eyes._halves(image, known)
        clear = float(max(halves)) >= HALF and max(_line(image, outline) for outline in outlines) <= LINE
    return Lids(box, tuple(round(gap, 4) for gap in gaps), bool(clear))


def look(path, found, cancelled=None):
    """`Lids` for the faces of `found` (eyes.Found), in its order. None: the photo could not be read, or it was cancelled. For a
    worker: the picture of the camera is decoded, a tenth of a second or two."""
    def check():
        if cancelled is not None and cancelled():
            raise eyes._Cancelled

    if found is None or not found.faces:
        return ()
    try:
        check()
        photo = eyes._photo(path)
        if photo is None:
            return None
        seen, whole, _ = eyes._to_search(photo, check)
        detail = eyes._as_seen(whole, photo.orientation) if whole is not None else seen
        lids = []
        for face in found.faces:
            check()
            longer = max((face.box[2] - face.box[0]) * seen.shape[1], (face.box[3] - face.box[1]) * seen.shape[0])
            image = seen if longer >= eyes.READINGS[-1] else detail
            known = eyes._taken_again(image, face, (image.shape[1], image.shape[0])) if len(face.eyes) == 2 else None
            lids.append(measure(image, known) if known is not None else Lids(face.box, (1., 1.), False))
        return tuple(lids)
    except eyes._Cancelled:
        return None
    except eyes._UNREADABLE:
        return None


def may_be_shut(lids, own=None):
    """Whether both eyes of this face may be shut. `own`: see `own_state`; None where the group does not say."""
    if not lids.clear:
        return False
    if lids.gap <= FLAT[0] and max(lids.gaps) <= FLAT[1]:
        return True
    return own is not None and lids.gap <= LOW and lids.gap <= OWN * own


def _same_face(one, other):
    """The same place and size in two photos of one group: who it is, is not asked."""
    (a, b, c, d), (e, f, g, h) = one, other
    wide, high = max(c - a, g - e), max(d - b, h - f)
    return (abs(a + c - e - g) < wide and abs(b + d - f - h) < high
            and .6 < (c - a) / max(g - e, 1e-9) < 1.67 and .6 < (d - b) / max(h - f, 1e-9) < 1.67)


def own_state(lids, others):
    """How far the face opens its eyes in the other photos of its group (`others`: their `look`s): the middle of the upper half of
    what was seen there. None where fewer than `WITNESSES` photos show it open."""
    gaps = []
    for photo in others:
        near = [face for face in photo or () if face.clear and _same_face(face.box, lids.box)]
        if near:
            gaps.append(max(face.gap for face in near))
    open_ = sorted(gap for gap in gaps if gap >= OPEN)
    if len(open_) < WITNESSES:
        return None
    return median(open_[len(open_) // 2:])


def judged(looks):
    """For the photos of one group, or a single one: [(faces whose eyes may be shut, faces that could be judged, faces)] in their order."""
    answers = []
    for at, faces in enumerate(looks):
        others = [other for place, other in enumerate(looks) if place != at]
        shut = sum(may_be_shut(face, own_state(face, others)) for face in faces or ())
        answers.append((shut, sum(face.clear for face in faces or ()), len(faces or ())))
    return answers


def written(lids):
    return json.dumps([[face.box, face.gaps, face.clear] for face in lids])


def read(text):
    return tuple(Lids(tuple(map(float, box)), tuple(map(float, gaps)), bool(clear)) for box, gaps, clear in json.loads(text))
