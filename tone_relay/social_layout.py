"""Pictures put together for social media at the export (3.2): a border or a wider sheet round a photo, a collage of two to
nine photos, before and after side by side. Pure functions on finished RGB16 pictures; no edit is touched, nothing is drawn
with Qt, and no file is read or written.

    framed(image, Frame(.04, '4:5', '#ffffff'), long_edge)      the photo on its sheet, `long_edge` pixels with the border
    collage = Collage(rows=(2, 3), cells=(Cell(),) * 5)
    sheet = blank(*sheet_size(collage.ratio, 2048), collage.colour)
    for box, cell, photo in zip(boxes(collage, *sheet_size(collage.ratio, 2048)), collage.cells, photos):
        put(sheet, box, photo, cell)                            one photo after the other: only the sheet stays in memory
    pair_plan(width, height, Pair(), 2048)                      where the two pictures of a before and after lie

Every width is a share, never a number of pixels: of the photo's short side for a border, of the sheet's for a collage. A
picture of 1080 pixels and one of 4096 look the same. Photos are reduced in linear light, as every export is
(`output_finish`). Colours are written '#rrggbb' in the colour space of the output, which is sRGB; `colour_of` is the one
place to change when there is another.
"""
from dataclasses import dataclass, field
import re

import cv2
import numpy as np

from .color import as_float, linear_to_srgb, srgb_to_linear, to_u16
from .output_finish import Sharpening, _dimensions, apply_watermark, sharpen_output

RATIOS = {'4:5': (4, 5), '1:1': (1, 1), '9:16': (9, 16)}        # width : height, for the sheet round a photo
SHEETS = {**RATIOS, '3:2': (3, 2)}                              # and for several photos, wide as well
PHOTO = 'photo'                                                 # the photo's own ratio: only the border is added
FEWEST, MOST = 2, 9                                             # photos of a collage
WIDEST = .25                                                    # a border, a gap
WHITE = '#ffffff'
# How many photos stand in each row. The first is the one that is offered.
ARRANGEMENTS = {2: ((2,), (1, 1)), 3: ((1, 2), (2, 1), (3,), (1, 1, 1)), 4: ((2, 2), (1, 3), (3, 1), (1, 2, 1)),
                5: ((2, 3), (3, 2), (1, 2, 2), (2, 1, 2)), 6: ((3, 3), (2, 2, 2), (1, 2, 3)), 7: ((2, 3, 2), (3, 4), (1, 3, 3)),
                8: ((3, 2, 3), (4, 4), (2, 2, 2, 2), (2, 3, 3)), 9: ((3, 3, 3), (4, 5), (2, 3, 4))}


def _share(value, usual, high=WIDEST):
    return min(high, max(0., float(value))) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else usual


def colour_name(value, usual=WHITE):
    return value.lower() if isinstance(value, str) and re.fullmatch('#[0-9a-fA-F]{6}', value) else usual


def colour_of(name):
    """The colour as the three numbers of an RGB16 pixel."""
    name = colour_name(name)
    return np.array([int(name[at:at + 2], 16) * 257 for at in (1, 3, 5)], np.uint16)


def blank(width, height, colour=WHITE):
    sheet = np.empty((height, width, 3), np.uint16)
    sheet[:] = colour_of(colour)
    return sheet


# ---- one photo on a sheet ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Frame:
    """A border of `border` times the photo's short side all round, and paper added until the sheet has the `ratio`."""
    border: float = 0.
    ratio: str = PHOTO
    colour: str = WHITE
    more: dict = field(default_factory=dict, hash=False)

    @property
    def active(self):
        return self.border > 0 or self.ratio in RATIOS

    def to_data(self):
        return {'border': self.border, 'ratio': self.ratio, 'colour': self.colour, **self.more}

    @classmethod
    def from_data(cls, data):
        """A frame, or None. A ratio of a later version is kept, and does nothing."""
        if not isinstance(data, dict):
            return None
        ratio = data.get('ratio')
        return cls(_share(data.get('border'), 0.), ratio if isinstance(ratio, str) else PHOTO, colour_name(data.get('colour')),
                   {name: value for name, value in data.items() if name not in ('border', 'ratio', 'colour')})


def _sheet(width, height, ratio):
    """The smallest sheet of the ratio (None: any) that holds this."""
    if ratio is None:
        return float(width), float(height)
    wide = ratio[0] / ratio[1]
    return (float(width), width / wide) if width > height * wide else (height * wide, float(height))


def _whole(width, height, ratio, long_edge):
    """A sheet in whole pixels, and by how much it is smaller than asked for. The long side is exactly `long_edge` where that
    is a limit, and the other one follows from the ratio (4:5 with 1350 is 1080 x 1350)."""
    long = max(width, height)
    scale = min(1., long_edge / long) if long_edge else 1.
    long = max(1, round(long * scale))
    short = long * min(ratio) / max(ratio) if ratio is not None else min(width, height) * scale
    short = max(1, round(short))
    return ((long, short) if width >= height else (short, long)), scale


def frame_plan(width, height, frame, long_edge=0):
    """(width and height of the sheet, (left, top, width, height) of the photo on it) for a photo of this size."""
    border, ratio = frame.border * min(width, height), RATIOS.get(frame.ratio)
    if ratio is None:                               # the border is the same number of pixels on all four sides
        whole = max(width, height) + 2 * border
        scale = min(1., long_edge / whole) if long_edge else 1.
        edge = round(border * scale)
        photo = (width, height) if scale == 1. else _dimensions(height, width, max(1, min(long_edge, round(whole * scale)) - 2 * edge))
        return (photo[0] + 2 * edge, photo[1] + 2 * edge), (edge, edge, *photo)
    sheet, scale = _whole(*_sheet(width + 2 * border, height + 2 * border, ratio), ratio, long_edge)
    photo = (width, height)
    if scale < 1.:                                  # (from edge to edge on the side that decides: no line of paper is left)
        wide, high = sheet[0] - 2 * round(border * scale), sheet[1] - 2 * round(border * scale)
        photo = (wide, round(height * wide / width)) if wide * height <= high * width else (round(width * high / height), high)
        photo = max(1, photo[0]), max(1, photo[1])
    return sheet, ((sheet[0] - photo[0]) // 2, (sheet[1] - photo[1]) // 2, *photo)


def framed(image, frame, long_edge=0, watermark=None, *, sharpening=Sharpening()):
    """`output_finish.finish_output` with a sheet round it: reduced, sharpened, marked, all of it the photo's alone."""
    height, width = image.shape[:2]
    size, (left, top, wide, high) = frame_plan(width, height, frame, long_edge)
    sheet = blank(*size, frame.colour)
    sheet[top:top + high, left:left + wide] = apply_watermark(sharpen_output(resized(image, wide, high), sharpening), watermark)
    return sheet


# ---- several photos --------------------------------------------------------------------------------------------------------

def resized(image, width, height):
    """The picture at exactly this size, in linear light: averaged to make it smaller, smooth to make it larger."""
    if image.shape[:2] == (height, width):
        return image
    smaller = width * height <= image.shape[0] * image.shape[1]
    made = np.empty((height, width, 3), np.uint16)
    for channel in range(3):                        # (one at a time: a photo of 61 MP is 700 MB in floats)
        light = srgb_to_linear(as_float(image[..., channel]))
        light = cv2.resize(light, (width, height), interpolation=cv2.INTER_AREA if smaller else cv2.INTER_CUBIC)
        made[..., channel] = to_u16(linear_to_srgb(np.clip(light, 0., 1.)))
    return made


@dataclass(frozen=True)
class Cell:
    """How a photo lies in its place: cut to fill it, or whole with paper round it. `x`, `y`: which part of the photo is
    kept when it is cut, from its left or upper end (0) to the other (1)."""
    fill: bool = True
    x: float = .5
    y: float = .5


@dataclass(frozen=True)
class Collage:
    rows: tuple = (2,)
    cells: tuple = (Cell(), Cell())
    ratio: str = '4:5'
    gap: float = .015
    margin: float = .02
    colour: str = WHITE

    def __post_init__(self):
        if (not FEWEST <= len(self.cells) <= MOST or sum(self.rows) != len(self.cells) or min(self.rows) < 1
                or self.ratio not in SHEETS or not 0 <= self.gap <= WIDEST or not 0 <= self.margin <= WIDEST):
            raise ValueError('拼圖的設定超出範圍。')


def sheet_size(ratio, long_edge):
    wide, high = SHEETS[ratio]
    return _whole(wide * 1e5, high * 1e5, (wide, high), long_edge)[0]


def _shares(length, count, gap):
    """(start, length) of `count` parts of a line with `gap` pixels between them, which fill it to the last pixel."""
    room = max(count, length - gap * (count - 1))
    ends = [round(room * index / count) for index in range(count + 1)]
    return [(ends[index] + gap * index, ends[index + 1] - ends[index]) for index in range(count)]


def boxes(collage, width, height):
    """(left, top, width, height) of every photo on a sheet of this size, in the order of the photos."""
    short = min(width, height)
    gap, margin = round(collage.gap * short), round(collage.margin * short)
    # (margins and gaps never eat the photos: a cell keeps a pixel at least)
    margin = min(margin, (short - 1) // 4)
    gap = min(gap, (short - 2 * margin) // (2 * MOST))
    found = []
    for (top, high), count in zip(_shares(height - 2 * margin, len(collage.rows), gap), collage.rows):
        found += [(margin + left, margin + top, wide, high) for left, wide in _shares(width - 2 * margin, count, gap)]
    return found


def part(size, box, cell):
    """Which part of a photo of this `size` (width, height) comes to lie where: ((left, top, width, height) in the photo,
    (left, top, width, height) on the sheet)."""
    width, height = size
    left, top, wide, high = box
    if cell.fill:
        scale = max(wide / width, high / height)
        kept_wide, kept_high = max(1, min(width, round(wide / scale))), max(1, min(height, round(high / scale)))
        return (round((width - kept_wide) * min(1., max(0., cell.x))), round((height - kept_high) * min(1., max(0., cell.y))), kept_wide, kept_high), box
    scale = min(wide / width, high / height)
    shown_wide, shown_high = max(1, min(wide, round(width * scale))), max(1, min(high, round(height * scale)))
    return (0, 0, width, height), (left + (wide - shown_wide) // 2, top + (high - shown_high) // 2, shown_wide, shown_high)


def put(sheet, box, image, cell=Cell(), *, sharpening=Sharpening(), mark=None):
    """Lay a photo into its place. The photo is only read, and nothing of it is kept."""
    (left, top, wide, high), (x, y, width, height) = part((image.shape[1], image.shape[0]), box, cell)
    photo = sharpen_output(resized(image[top:top + high, left:left + wide], width, height), sharpening)
    sheet[y:y + height, x:x + width] = apply_watermark(photo, mark)


def moved(cell, size, box, by):
    """The cell after its photo was pulled by (x, y) pixels of the sheet the box is on."""
    width, height = size
    if not cell.fill:
        return cell
    scale = max(box[2] / width, box[3] / height)
    room = width * scale - box[2], height * scale - box[3]          # what sticks out, in pixels of the sheet
    place = [value - step / left if left > .5 else value for value, step, left in zip((cell.x, cell.y), by, room)]
    return Cell(True, *(min(1., max(0., value)) for value in place))


def reordered(items, start, end):
    """The items with the one at `start` put to `end`."""
    items = list(items)
    items.insert(end, items.pop(start))
    return tuple(items)


# ---- before and after --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pair:
    """The same photo twice, beside each other or one above the other, before first. Both whole and of the same size."""
    beside: bool = True
    ratio: str = PHOTO
    gap: float = .015
    margin: float = 0.
    colour: str = WHITE

    def __post_init__(self):
        if self.ratio not in (PHOTO, *SHEETS) or not 0 <= self.gap <= WIDEST or not 0 <= self.margin <= WIDEST:
            raise ValueError('前後對照的設定超出範圍。')


def pair_plan(width, height, pair, long_edge=0):
    """(width and height of the sheet, the places of the two pictures) for a photo of this size."""
    short = min(width, height)
    gap, margin, ratio = pair.gap * short, pair.margin * short, SHEETS.get(pair.ratio)
    many, down = (2, 1) if pair.beside else (1, 2)
    whole = many * width + (gap if pair.beside else 0) + 2 * margin, down * height + (0 if pair.beside else gap) + 2 * margin
    sheet, scale = _whole(*_sheet(*whole, ratio), ratio, long_edge)
    between, edge = round(gap * scale), round(margin * scale)
    if ratio is None:                               # the sheet is what the pictures take: no line of paper is left over
        size = [max(1, round(width * scale)), max(1, round(height * scale))]
        if scale < 1.:                              # (and its long side is what was asked for, to the pixel)
            along, long = 0 if pair.beside else 1, 0 if whole[0] >= whole[1] else 1
            for way in range(2):
                room, count = long_edge - 2 * edge, 2 if way == along else 1
                taken = between if way == along else 0
                if way == long or count * size[way] + taken > room:
                    size[way] = max(1, (room - taken) // count)
            if long == along and between:           # what two equal pictures leave over is between them
                between = max(0, long_edge - 2 * edge - 2 * size[along])
        wide, high = size
    else:
        room = sheet[0] - 2 * edge - (between if pair.beside else 0), sheet[1] - 2 * edge - (0 if pair.beside else between)
        fits = min(1., room[0] / (many * width), room[1] / (down * height))
        wide, high = max(1, int(width * fits + 1e-6)), max(1, int(height * fits + 1e-6))
    across, tall = many * wide + (between if pair.beside else 0), down * high + (0 if pair.beside else between)
    if ratio is None:
        sheet = across + 2 * edge, tall + 2 * edge
    left, top = (sheet[0] - across) // 2, (sheet[1] - tall) // 2
    second = (left + wide + between, top) if pair.beside else (left, top + high + between)
    return sheet, ((left, top, wide, high), (*second, wide, high))
