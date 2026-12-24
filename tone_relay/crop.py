"""Studio 2.5: crop (Lightroom's C).

Owner 2026-12-24: all three batches of the Lightroom plan, crop among them. A crop is a window on the photo:
`(left, top, right, bottom)` as fractions of the frame, kept in the photo's settings. Nothing else of the edit
moves - masks, strokes and lights stay in the coordinates of the whole frame; the canvas shows the window and an
export cuts it out of the finished picture. Turns, straighten and perspective are in geometry.py: they are
applied to the finished picture first, and the crop is a window of their result.
"""
import numpy as np

FULL = (0., 0., 1., 1.)
LEAST = .03                     # the smallest side of a crop, as a fraction of the frame's
# (shown, ratio of width to height; 'original' = the photo's own, None = free)
# 2.8: the proportions of the usual film frames too (owner: 135 and 120). 3 : 2 is 135 and 6x9, 1 : 1 is 6x6,
# 4 : 3 is 6x4.5, 6x8 and the half frame; the others have a row of their own, lying and standing.
ASPECTS = (('原始比例', 'original'), ('自由', None), ('1 : 1', 1.), ('4 : 5', .8), ('5 : 4', 1.25), ('3 : 2', 1.5),
           ('2 : 3', 2 / 3), ('16 : 9', 16 / 9), ('9 : 16', 9 / 16),
           ('4 : 3', 4 / 3), ('3 : 4', 3 / 4), ('7 : 6（6×7）', 7 / 6), ('6 : 7（6×7）', 6 / 7),
           ('2 : 1（6×12）', 2.), ('1 : 2（6×12）', .5), ('3 : 1（6×17）', 3.), ('1 : 3（6×17）', 1 / 3),
           ('65 : 24（135 寬幅）', 65 / 24), ('24 : 65（135 寬幅）', 24 / 65))


def valid(crop):
    """A stored crop made safe: four finite fractions in order, at least LEAST apart, or the whole frame."""
    try:
        x0, y0, x1, y1 = (float(value) for value in crop)
    except (TypeError, ValueError):
        return FULL
    if not all(np.isfinite(value) for value in (x0, y0, x1, y1)):
        return FULL
    x0, y0, x1, y1 = (min(max(value, 0.), 1.) for value in (x0, y0, x1, y1))
    if x1 - x0 < LEAST or y1 - y0 < LEAST:
        return FULL
    return x0, y0, x1, y1


def crop_pixels(image, crop):
    """The part of a finished frame (rows, columns, ...) inside the crop; the frame itself when it is whole."""
    crop = valid(crop)
    if crop == FULL:
        return image
    height, width = image.shape[:2]
    left, top = round(crop[0] * width), round(crop[1] * height)
    right, bottom = max(left + 1, round(crop[2] * width)), max(top + 1, round(crop[3] * height))
    return np.ascontiguousarray(image[top:bottom, left:right])


def cropped_size(size, crop):
    """(width, height) in pixels of a frame of `size` after the crop."""
    crop = valid(crop)
    left, top = round(crop[0] * size[0]), round(crop[1] * size[1])
    return max(1, round(crop[2] * size[0]) - left), max(1, round(crop[3] * size[1]) - top)


def to_ratio(crop, ratio):
    """The largest window of this ratio (width over height, in fractions of the frame) inside `crop`, centred."""
    x0, y0, x1, y1 = crop
    width, height = x1 - x0, y1 - y0
    if width / height > ratio:
        width = height * ratio
    else:
        height = width / ratio
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2


def drag(start, handle, dx, dy, ratio=None):
    """The crop after a handle of `start` moved by (dx, dy) (fractions of the frame). `handle`: 'move', a side
    ('l', 'r', 't', 'b') or a corner ('tl', 'tr', 'bl', 'br'); `ratio`: width over height to hold, in fractions
    of the frame, or None. The result stays inside the frame and at least LEAST wide and high."""
    x0, y0, x1, y1 = start
    if handle == 'move':
        dx, dy = min(max(dx, -x0), 1 - x1), min(max(dy, -y0), 1 - y1)
        return x0 + dx, y0 + dy, x1 + dx, y1 + dy
    if 'l' in handle:
        x0 = min(max(x0 + dx, 0.), x1 - LEAST)
    if 'r' in handle:
        x1 = max(min(x1 + dx, 1.), x0 + LEAST)
    if 't' in handle:
        y0 = min(max(y0 + dy, 0.), y1 - LEAST)
    if 'b' in handle:
        y1 = max(min(y1 + dy, 1.), y0 + LEAST)
    if not ratio:
        return x0, y0, x1, y1
    # Hold the ratio about what the handle leaves in place: the opposite corner, or the middle of the far side.
    width, height = x1 - x0, y1 - y0
    if len(handle) == 2 or handle in 'lr':
        height = width / ratio
    else:
        width = height * ratio
    ax = x1 if 'l' in handle else x0 if 'r' in handle else None            # the side that stays, if any
    ay = y1 if 't' in handle else y0 if 'b' in handle else None
    cx, cy = (start[0] + start[2]) / 2, (start[1] + start[3]) / 2
    room_x = (ax if 'l' in handle else 1 - ax) if ax is not None else 2 * min(cx, 1 - cx)
    room_y = (ay if 't' in handle else 1 - ay) if ay is not None else 2 * min(cy, 1 - cy)
    shrink = min(1., room_x / width, room_y / height)
    width, height = width * shrink, height * shrink
    if width < LEAST or height < LEAST:
        return start
    x0, x1 = ((ax - width, ax) if 'l' in handle else (ax, ax + width)) if ax is not None else (cx - width / 2, cx + width / 2)
    y0, y1 = ((ay - height, ay) if 't' in handle else (ay, ay + height)) if ay is not None else (cy - height / 2, cy + height / 2)
    return x0, y0, x1, y1
