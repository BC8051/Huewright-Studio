"""Which photos of a list belong together: the same picture taken several times in a row (3.2, orders 4-10; docs/studio/GROUPS-3.2.md).

    looks = {path: look(thumbnail), ...}                # of the thumbnails that are there anyway
    found = grouped([Shot(path, taken, looks.get(path)), ...])          # ((path, path, ...), ...), each of two or more
    first(members, marks)                               # the one that stands for a group while it is folded

Two things must agree: the photos follow each other in time, and their thumbnails are alike. The longer the pause, the more alike they have
to be (`LIMITS`). What a photo is like is told by where it is lighter and darker, as ranks, so that a step of the exposure changes nothing;
and by where its edges lie, which tells one pose from the next before the same wall. A small move of the camera is allowed for.

Nothing here says which photo of a group is the best one, and nothing here knows files or Qt."""
from datetime import datetime
from typing import NamedTuple

import cv2
import numpy as np

SIDE = 48                       # the longer side of what is compared
REACH = .1                      # of it: how far a picture may have moved
TONE = .3                       # the share of the tones; the rest are the edges
# (up to this pause in seconds, at least this likeness). Measured (benchmarks/groups32/likeness.py): different pictures reach .30, another
# framing of the same scene .66 in one case of twenty; a picture taken twice, with a move and steps of up to 1.5 stops, .73 and more in 99 of 100.
LIMITS = (.5, .45), (2., .60), (30., .72), (120., .80)
TIMELESS = .80                  # neighbours in the list whose files do not say when they were taken
KIN = .40                       # to the first of the group: a chain of small steps does not lead anywhere
OPEN = 4                        # groups a photo may still join: two cameras of one shooting take turns


class Look(NamedTuple):
    """What a thumbnail is compared by, in 8 bits: 3 KB a photo (the answers differ by less than .002 from those of floats)."""
    tone: np.ndarray
    edge: np.ndarray


class Shot(NamedTuple):
    """`taken`: `Facts.taken`, the camera's clock as text, or None. In the order of the list's names."""
    path: object
    taken: str | None
    look: Look | None


def look(image):
    """`Look` of a thumbnail (RGB, uint8 or uint16), or None for one that is no picture."""
    if image is None or image.ndim != 3 or min(image.shape[:2]) < 8:
        return None
    image = image if image.dtype == np.uint8 else (image >> 8).astype(np.uint8)
    height, width = image.shape[:2]
    scale = SIDE / max(height, width)
    small = cv2.resize(image[..., :3], (max(8, round(width * scale)), max(8, round(height * scale))), interpolation=cv2.INTER_AREA)
    grey = small.astype(np.float32) @ np.float32((.299, .587, .114))
    order, tone = np.argsort(grey, axis=None, kind='stable'), np.empty(grey.size, np.float32)
    tone[order] = np.linspace(0, 1, grey.size, dtype=np.float32)
    flat = float(grey.max() - grey.min()) < 6               # (a lens cap, a white wall: the ranks would be of the noise)
    tone = np.zeros_like(grey) if flat else tone.reshape(grey.shape)
    soft = cv2.GaussianBlur(tone, (0, 0), 1.)
    edge = np.hypot(cv2.Sobel(soft, cv2.CV_32F, 1, 0), cv2.Sobel(soft, cv2.CV_32F, 0, 1))
    return Look(np.rint(tone * 255).astype(np.uint8), np.rint(cv2.GaussianBlur(edge, (0, 0), .8) * 90).clip(0, 255).astype(np.uint8))


def likeness(one, other):
    """-1 to 1. 0 for pictures of another shape (the camera was turned) and for empty ones."""
    if one is None or other is None or one.tone.shape != other.tone.shape or not one.tone.any() or not other.tone.any():
        return 0.
    height, width = one.tone.shape
    down, across = (min(max(2, round(REACH * SIDE)), side // 4) for side in (height, width))
    total = 0.
    for a, b in ((one, other), (other, one)):
        tone, edge = (cv2.matchTemplate(there, here[down:height - down, across:width - across], cv2.TM_CCOEFF_NORMED)
                      for here, there in zip(a, b))
        total += float((TONE * tone + (1 - TONE) * edge).max())
    return total / 2


def _seconds(taken):
    """(the moment in seconds, whether the camera wrote a part of the second)"""
    try:
        moment = datetime.fromisoformat(taken)
    except (TypeError, ValueError):
        return None, False
    return (moment - datetime(1970, 1, 1)).total_seconds(), bool(moment.microsecond)


def _limit(pause, exact):
    for longest, least in LIMITS:
        # (Without the part of a second two photos of one second may lie .0 or .9 s apart.)
        if pause <= longest and (exact or longest >= 1.):
            return least
    return None


def grouped(shots, stopped=lambda: False):
    """The groups: tuples of paths in the order of taking. A photo that belongs to none is not named."""
    timed, timeless = [], []
    for place, shot in enumerate(shots):
        moment, exact = _seconds(shot.taken)
        (timeless if moment is None else timed).append((moment, place, exact, shot))
    timed.sort(key=lambda entry: entry[:2])
    found, recent = [], []                          # `recent`: the groups that were added to last, the newest last
    for moment, _, exact, shot in timed:
        if stopped():
            return ()
        best = None
        for group in recent:
            last, was_exact, first_look, last_look, _ = group
            least = _limit(moment - last, exact and was_exact)
            if least is None:
                continue
            alike = likeness(shot.look, last_look)
            if alike >= least and (best is None or alike > best[0]) and likeness(shot.look, first_look) >= KIN:
                best = alike, group
        if best is None:
            group = [moment, exact, shot.look, shot.look, [shot.path]]
            found.append(group[4])
        else:
            group = best[1]
            recent.remove(group)
            group[0], group[1], group[3] = moment, exact, shot.look
            group[4].append(shot.path)
        recent = [*recent[1 - OPEN:], group]
    # Without a time only the neighbour in the list counts, and it has to be as alike as after a long pause.
    before = None
    for _, place, _, shot in timeless:
        if stopped():
            return ()
        if (before is not None and before[0] == place - 1 and likeness(shot.look, before[1]) >= TIMELESS
                and likeness(shot.look, before[2]) >= KIN):
            before[3].append(shot.path)
            before = place, shot.look, before[2], before[3]
        else:
            found.append([shot.path])
            before = place, shot.look, shot.look, found[-1]
    return tuple(tuple(group) for group in found if len(group) > 1)


def first(members, marks):
    """The photo that is seen while a group is folded, by what the user has said himself: one he has picked, else the one with the most
    stars, else the first; one he has rejected only when all are. `marks`: path -> (flag, stars)."""
    return max(members, key=lambda path: marks(path))           # (`max` keeps the first of equals)
