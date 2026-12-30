"""換天空: the sky in a gap the network took for part of a person (between the hair and the neck, under an arm), 3.2.

Pointed at by a click. From that place a region of one colour grows, over single hairs that cross it; how far the colour may
be from that of the place is found out by itself: as far as the region stays the size of a gap. `sky.Area` then
treats it as sky that the network had found: its edge is made as every other edge, with the old sky taken out.

Only by hand. Gaps found without a click took white clothes, white flowers and pale skin for a white sky (measured:
docs/studio/SKY-3.2.md)."""
import cv2
import numpy as np

MOST = 24                   # places on a photo
LARGEST = .12               # of the frame: what is larger is no gap
STEPS = (.03, .045, .06, .08, .11, .15)      # how far (sRGB, the channel furthest off) a pixel may be from the place
LEAP = 2.2                  # times as large with the next step: it has run out of the gap
NEAR = 4                    # px of the 1560 px frame: a click on a hair in the gap means the sky beside it


def decode(value):
    """Stored places, made safe."""
    if not isinstance(value, (list, tuple)):
        return ()
    found = []
    for place in value[:MOST]:
        if (isinstance(place, (list, tuple)) and len(place) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in place)):
            found.append((round(float(place[0]), 5), round(float(place[1]), 5)))
    return tuple(found)


def _pixel(place, shape):
    h, w = shape
    return min(int(place[0] * w), w - 1), min(int(place[1] * h), h - 1)


def grow(colours, place, old, grain=0.):
    """The region (bool) of the sky's colour at a place (fractions) of `colours` (H x W x 3, sRGB 0..1), or None where there
    is no such region. `old`: the old sky's colour there (three numbers): of the pixels at the place the one most like it counts."""
    h, w = colours.shape[:2]
    unit = max(h, w) / 1560
    x, y = _pixel(place, (h, w))
    r = max(1, round(NEAR * unit))
    left, top = max(0, x - r), max(0, y - r)
    smooth = cv2.GaussianBlur(colours[max(0, top - 8):y + r + 9, max(0, left - 8):x + r + 9], (0, 0), max(.6, .8 * unit))
    around = smooth[top - max(0, top - 8):, left - max(0, left - 8):][:y + r + 1 - top, :x + r + 1 - left]
    off = np.abs(around - np.asarray(old, np.float32)).max(-1)
    sy, sx = np.unravel_index(int(off.argmin()), off.shape)
    colour, seed = around[sy, sx], (left + int(sx), top + int(sy))
    distance = np.abs(colours - colour).max(-1)
    bridge = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(1, round(2 * unit)) + 1,) * 2)
    best, size = None, 0
    for step in STEPS:
        like = (distance < step + grain).astype(np.uint8)
        # (over a strand of up to four pixels)
        joined = cv2.dilate(like, bridge)
        if not joined[seed[1], seed[0]]:
            continue
        mask = np.zeros((h + 2, w + 2), np.uint8)
        cv2.floodFill(joined, mask, seed, 2, flags=4)
        region = (joined == 2) & (like > 0)
        count = int(region.sum())
        if count > LARGEST * h * w or best is not None and size > 30 * unit * unit and count > LEAP * size:
            break
        best, size = region, count
    return best if size >= 6 * unit * unit else None
