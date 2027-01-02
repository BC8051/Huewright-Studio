"""A selection by colour (3.3): 顏色範圍 beside 亮度範圍 and 深度範圍.

The photographer clicks on a colour of the photo; what has that colour is selected, more or less of it with the range. No
model is asked. Like the selection of one person (`people_select.py`) it is an AI-mask kind that says in its name what it
selects, so that a mask, a mask's part, a record and the copied settings carry it without a field of their own:

    colour@0.8120,0.3340,0.2010/0.35        the colour (R, G, B of the developed frame, 0..1) and the range (0..1)

The colour itself is kept, not the place that was clicked: the selection is the same in the preview, the 100 % view and the
export, does not move with the lens correction, and means the same colour on the photo it is pasted onto. An earlier version
leaves such a mask out as it leaves out every kind it does not know.

The white balance of a RAW is made in its development, before the selection is found: after a change of it the developed frame has
other colours, and a mask would select something else (owner 2027-01-02 18:44: it shall not). So a colour picked on a frame
developed with another than the camera's white balance says which (`RawOptions.wb_kelvin`; nothing: as shot),

    colour@0.8120,0.3340,0.2010/0.35/5000

and a frame with another white balance than the colour's is taken back to the colour's before the two are compared. The frame's
own is told by whoever renders it (`on_frame`): the optics that are rendered then carry `...|5000>3200#photo`, which no record
does. How the one frame becomes the other is read from the photo itself (`white_table.py`).

Colours are compared in CIE Lab: the hue counts most, how colourful half and how light a third (a red dress in the light
and in the shade is one dress); a sampled grey selects greys of its lightness, since a grey has nothing else.
"""
from dataclasses import replace
from math import isfinite

import cv2
import numpy as np

from . import white_table
from .color import as_float, smoothstep

PREFIX = 'colour@'
LABEL = '顏色範圍'
DEFAULT = .35               # the range a new selection has
NARROW, WIDE = 7., 70.      # Lab units up to which a colour is the sampled one, at range 0 and 1
LIGHTNESS = .33             # how much a difference of lightness counts beside one of colour
HUE = .8                    # Lab units a degree of hue counts
SIDE = 1536                 # px of the long side the selection is kept at (`ai_masks.MATTE_SIDE`)


KELVIN = 1667, 25000       # what a RAW can be developed with (`RawOptions`)


def kind_of(colour, amount=DEFAULT, kelvin=0):
    """`kelvin`: the white balance the frame was developed with (`RawOptions.wb_kelvin`), 0 as shot."""
    r, g, b = (min(max(float(v), 0.), 1.) for v in colour)
    return f'{PREFIX}{r:.4f},{g:.4f},{b:.4f}/{min(max(float(amount), 0.), 1.):.2f}' + (f'/{int(kelvin)}' if kelvin else '')


def parse(kind):
    """((r, g, b), range) of a colour kind; None for anything else, and for what makes no sense."""
    known = _read(kind)
    return known[:2] if known else None


def _read(kind):
    """((r, g, b), range, the Kelvin it was picked at or 0, (the colour's Kelvin, the frame's, the photo) of `on_frame` or None), or None."""
    if not isinstance(kind, str) or not kind.startswith(PREFIX) or len(kind) > 80:
        return None
    stored, _, apart = kind[len(PREFIX):].partition('|')
    colour, _, rest = stored.partition('/')
    amount, slash, kelvin = rest.partition('/')
    try:
        values = tuple(float(value) for value in colour.split(','))
        amount = float(amount)
        kelvin = int(kelvin) if slash else 0
        between, _, photo = apart.partition('#')
        between = tuple(int(value) for value in between.split('>')) if apart else None
    except ValueError:
        return None
    if slash and not KELVIN[0] <= kelvin <= KELVIN[1]:
        return None
    if between is not None and (len(between) != 2 or not all(KELVIN[0] <= value <= KELVIN[1] for value in between)):
        return None
    if len(values) != 3 or not all(isfinite(value) and 0 <= value <= 1 for value in (*values, amount)):
        return None
    return values, amount, kelvin, between and (*between, photo)


def is_kind(kind):
    return parse(kind) is not None


def clean(kind):
    """The kind as this version writes it, or None."""
    known = _read(kind)
    return kind_of(*known[:3]) if known else None


def with_range(kind, amount):
    """The same colour with another range (the slider of the mask page)."""
    known = _read(kind)
    return kind_of(known[0], amount, known[2]) if known else kind


def stored(kind):
    """The kind without what `on_frame` added to it."""
    return kind.partition('|')[0] if is_kind(kind) else kind


def as_shot_of(photo):
    """The Kelvin of a developed `imaging.Photo` as shot; None where its white balance cannot be changed."""
    white = getattr(photo, 'as_shot_wb', None)
    return white.kelvin if white is not None and white.adjustable else None


def _told(kind, raw, as_shot, path):
    known = _read(kind)
    if known is None or known[2] == raw.wb_kelvin:
        return stored(kind)
    kelvin = as_shot() if callable(as_shot) else as_shot
    if kelvin is None:
        return stored(kind)
    picked, frame = known[2] or kelvin, raw.wb_kelvin or kelvin
    return stored(kind) + (f'|{picked}>{frame}#{white_table.token(path, raw)}' if picked != frame else '')


def _each(optics, change):
    if not any(is_kind(kind) for mask in optics.masks for kind in mask.ai_kinds):
        return optics
    masks = tuple(replace(mask, kind=change(mask.kind), operand=change(mask.operand),
                          parts=tuple(replace(part, kind=change(part.kind)) if is_kind(part.kind) else part for part in mask.parts))
                  for mask in optics.masks)
    return optics if masks == optics.masks else replace(optics, masks=masks)


def on_frame(optics, raw, negative, as_shot, path):
    """`optics` to be rendered on a frame developed with these options: its colours know the white balance of the frame.
    `path`: the photo's file. `as_shot`: the Kelvin of the photo as shot (`as_shot_of`), or a function that finds it out, asked only when it is needed."""
    if negative is not None and negative.mode != 'off':     # (the frame of a negative is turned over: nothing to take back)
        return optics
    return _each(optics, lambda kind: _told(kind, raw, as_shot, path))


def as_stored(optics):
    """`optics` without what `on_frame` told them: for a drag, which draws with the selections that are there already."""
    return _each(optics, stored)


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


def matte(image, kind, *, make=True, progress=None):
    """The selection on a frame: float32 (height, width) 0..1 at SIDE; None: not a colour kind. `make`, `progress`: as
    `white_table.back` has them."""
    known = _read(kind)
    if known is None:
        return None
    colour, amount, _, between = known
    h, w = image.shape[:2]
    scale = min(1., SIDE / max(h, w))
    small = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA) if scale < 1 else image
    small = as_float(small)[..., :3]
    if between is not None:                 # (the frame as it would be with the white balance the colour was picked at)
        picked, frame, photo = between
        small = white_table.back(small, photo, picked, frame, make=make, progress=progress)
    lab = _lab(small)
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


def mask_for(colour, amount=DEFAULT, kelvin=0):
    """The mask that selects a colour: without feather, as the other selections of this kind are made."""
    from .imaging import LightMask
    return LightMask(kind_of(colour, amount, kelvin), (.5, .5), (.75, .5), exposure=0., feather=0.)


def part_for(colour, amount=DEFAULT, mode='add', kelvin=0):
    """The same as a component of a mask (加入 / 減去 / 相交)."""
    from .imaging import MaskPart
    return MaskPart(kind_of(colour, amount, kelvin), mode, feather=0.)
