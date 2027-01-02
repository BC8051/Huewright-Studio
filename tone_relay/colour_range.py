"""A selection by colour (3.3): 顏色範圍 beside 亮度範圍 and 深度範圍.

The photographer clicks on a colour of the photo; what has that colour is selected, more or less of it with the range. No
model is asked. Like the selection of one person (`people_select.py`) it is an AI-mask kind that says in its name what it
selects, so that a mask, a mask's part, a record and the copied settings carry it without a field of their own:

    colour@0.8120,0.3340,0.2010/0.35        the colour (R, G, B of the developed frame, 0..1) and the range (0..1)

The colour itself is kept, not the place that was clicked: the selection is the same in the preview, the 100 % view and the
export, does not move with the lens correction, and means the same colour on the photo it is pasted onto. An earlier version
leaves such a mask out as it leaves out every kind it does not know.

Colours are compared in CIE Lab: the hue counts most, how colourful half and how light a third (a red dress in the light
and in the shade is one dress); a sampled grey selects greys of its lightness, since a grey has nothing else.
"""
from math import isfinite

import cv2
import numpy as np

from .color import as_float, smoothstep

PREFIX = 'colour@'
LABEL = '顏色範圍'
DEFAULT = .35               # the range a new selection has
NARROW, WIDE = 7., 70.      # Lab units up to which a colour is the sampled one, at range 0 and 1
LIGHTNESS = .33             # how much a difference of lightness counts beside one of colour
HUE = .8                    # Lab units a degree of hue counts
SIDE = 1536                 # px of the long side the selection is kept at (`ai_masks.MATTE_SIDE`)


def kind_of(colour, amount=DEFAULT):
    r, g, b = (min(max(float(v), 0.), 1.) for v in colour)
    return f'{PREFIX}{r:.4f},{g:.4f},{b:.4f}/{min(max(float(amount), 0.), 1.):.2f}'


def parse(kind):
    """((r, g, b), range) of a colour kind; None for anything else, and for what makes no sense."""
    if not isinstance(kind, str) or not kind.startswith(PREFIX) or len(kind) > 64:
        return None
    colour, _, amount = kind[len(PREFIX):].partition('/')
    try:
        values = tuple(float(value) for value in colour.split(','))
        amount = float(amount)
    except ValueError:
        return None
    if len(values) != 3 or not all(isfinite(value) and 0 <= value <= 1 for value in (*values, amount)):
        return None
    return values, amount


def is_kind(kind):
    return parse(kind) is not None


def clean(kind):
    """The kind as this version writes it, or None."""
    known = parse(kind)
    return kind_of(*known) if known else None


def with_range(kind, amount):
    """The same colour with another range (the slider of the mask page)."""
    known = parse(kind)
    return kind_of(known[0], amount) if known else kind


def _lab(rgb):
    return cv2.cvtColor(np.ascontiguousarray(rgb, np.float32), cv2.COLOR_RGB2Lab)


def sample(image, place, radius=.004):
    """The colour at a place of the frame ((x, y) in fractions): (r, g, b) 0..1, the median of a small disc, so that one
    grain of noise or one hair does not decide. `radius` in long sides."""
    h, w = image.shape[:2]
    x, y = min(max(place[0], 0.), 1.) * (w - 1), min(max(place[1], 0.), 1.) * (h - 1)
    reach = max(1, round(radius * max(h, w)))
    x0, y0 = max(0, int(round(x)) - reach), max(0, int(round(y)) - reach)
    part = as_float(image[y0:int(round(y)) + reach + 1, x0:int(round(x)) + reach + 1])
    rows, columns = np.mgrid[:part.shape[0], :part.shape[1]]
    inside = np.hypot(columns + x0 - x, rows + y0 - y) <= reach + .5
    values = part[inside] if inside.any() else part.reshape(-1, 3)
    return tuple(float(v) for v in np.median(values[:, :3], axis=0))


def matte(image, kind):
    """The selection on a frame: float32 (height, width) 0..1 at SIDE; None: not a colour kind."""
    known = parse(kind)
    if known is None:
        return None
    colour, amount = known
    h, w = image.shape[:2]
    scale = min(1., SIDE / max(h, w))
    small = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA) if scale < 1 else image
    lab = _lab(as_float(small)[..., :3])
    aim = _lab(np.array(colour, np.float32).reshape(1, 1, 3))[0, 0]
    light, a, b = lab[..., 0] - aim[0], lab[..., 1], lab[..., 2]
    strong, own = np.hypot(a, b), float(np.hypot(aim[1], aim[2]))
    # A colour: its hue (in degrees, where the pixel has a hue to speak of), half of how colourful it is, a third of how light.
    turn = np.abs((np.degrees(np.arctan2(b, a) - np.arctan2(aim[2], aim[1])) + 180.) % 360. - 180.)
    as_colour = np.sqrt(np.square(HUE * turn * smoothstep(0., .3 * max(own, 1e-3), strong)) + np.square(.5 * (strong - own))
                        + np.square(LIGHTNESS * light))
    # A grey: how far from grey, and how light, in full.
    as_grey = np.sqrt(np.square(a - aim[1]) + np.square(b - aim[2]) + np.square(light))
    coloured = float(smoothstep(8., 25., np.float32(own)))
    apart = coloured * as_colour + (1 - coloured) * as_grey
    reach = NARROW + (WIDE - NARROW) * amount
    return (1 - smoothstep(.55 * reach, reach, apart)).astype(np.float32)


def mask_for(colour, amount=DEFAULT):
    """The mask that selects a colour: without feather, as the other selections of this kind are made."""
    from .imaging import LightMask
    return LightMask(kind_of(colour, amount), (.5, .5), (.75, .5), exposure=0., feather=0.)


def part_for(colour, amount=DEFAULT, mode='add'):
    """The same as a component of a mask (加入 / 減去 / 相交)."""
    from .imaging import MaskPart
    return MaskPart(kind_of(colour, amount), mode, feather=0.)
