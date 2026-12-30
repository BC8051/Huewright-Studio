"""What lies on a photo stays on the same things when the correction of its lens changes (3.2): masks, brushes, repairs, lights, the crop.

Their places are fractions of the frame as it is developed, and a correction of the distortion moves the picture in that frame, by up to a
twentieth of it near the edges. Both corrections are rules of the distance from the centre, so where a point of one picture is in
the other is one too: `Bend`, which `frame_change.moved` takes as it takes the margin that went away in 3.0.1.

Only the photographer's own change of the correction moves anything, together with it and in the same step of the history. A record that
is read keeps its picture and its places."""
from base64 import b64encode
from dataclasses import dataclass, field, replace
import zlib

import cv2
import numpy as np

from . import frame_change, geometry, lens_profile, lens_sources
from .crop import FULL, valid
from .frame_change import Change, _overhang

FAR = 1.5                       # radii are looked at to here, in half diagonals of the frame: a brush can reach out of it
STEPS = 6001
_RADII = np.linspace(0., FAR, STEPS)


@dataclass(frozen=True, eq=False)
class Bend(Change):
    """The same frame with another correction: a point `_RADII` from the centre was drawn by the lens at `before` in the old picture and
    at `after` in the new one (all in half diagonals)."""
    before: tuple = ()
    after: tuple = ()
    maps: dict = field(default_factory=dict, repr=False)            # {(height, width) of a repair's mask: where it is read}

    def _placed(self, x, y, back=False):
        width, height = self.was
        half = float(np.hypot(width, height)) / 2
        x, y = np.asarray(x, np.float64) * width - width / 2, np.asarray(y, np.float64) * height - height / 2
        radius = np.hypot(x, y) / half
        first, second = (self.after, self.before) if back else (self.before, self.after)
        to = np.interp(np.interp(radius, _RADII, first), second, _RADII)
        share = np.where(radius > 1e-9, to / np.maximum(radius, 1e-9), 1.)
        return (x * share + width / 2) / width, (y * share + height / 2) / height

    def point(self, place):
        x, y = self._placed(*place)
        return float(x), float(y)

    def runs(self, points, reach):
        return [[self.point(point) for point in points]]        # (nothing of the picture has gone: a path stays whole)

    def selection(self, selection):
        """A repair's stored mask."""
        mask = selection.mask()
        if mask.shape not in self.maps:
            height, width = mask.shape
            rows, columns = np.mgrid[:height, :width]
            x, y = self._placed((columns + .5) / width, (rows + .5) / height, back=True)
            self.maps[mask.shape] = np.float32(x * width - .5), np.float32(y * height - .5)
        moved = cv2.remap(mask, *self.maps[mask.shape], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return replace(selection, alpha=b64encode(zlib.compress(np.ascontiguousarray(moved), 3)).decode('ascii'))

    def crop(self, crop, shape):
        """The crop around what it showed. It keeps its proportions, and its corners stay on the picture where they were on it."""
        if crop == FULL:
            return crop
        matrix, _ = geometry.matrix(shape, *self.was)
        size = geometry.output_size(shape, self.was)
        x0, y0, x1, y1 = crop
        there = np.array([[x0, x1, x1, x0], [y0, y0, y1, y1], [1.] * 4]) * [[size[0]], [size[1]], [1.]]
        on = np.linalg.inv(matrix) @ there
        x, y = self._placed(on[0] / on[2] / self.was[0], on[1] / on[2] / self.was[1])
        on = matrix @ np.array([x * self.was[0], y * self.was[1], [1.] * 4])
        x, y = on[0] / on[2] / size[0], on[1] / on[2] / size[1]
        if not np.all(np.isfinite([x, y])):
            return crop
        grown = float(np.sqrt(_area(x, y) / ((x1 - x0) * (y1 - y0))))
        width, height = grown * (x1 - x0), grown * (y1 - y0)
        shrink = min(1., 1 / width, 1 / height)
        picture = geometry.picture(shape, *self.was)
        inside = picture is not None and _overhang(crop, picture) <= 1e-6

        def box(share):
            w, h = width * share, height * share
            left, top = (min(max(float(centre.mean()) - side / 2, 0.), 1 - side) for centre, side in ((x, w), (y, h)))
            return left, top, left + w, top + h
        for _ in range(40):             # (a straightened photo: no white corner that was not there)
            if not inside or _overhang(box(shrink), picture) <= 1e-6:
                break
            shrink *= .99
        return valid(box(shrink))


def _area(x, y):
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2


def _drawn(tables, amount, width, height):
    """Where the lens drew the points at `_RADII`: through the manual distortion, which is done last, and the lens correction."""
    half = float(np.hypot(width, height)) / 2
    radii = _RADII if not amount else _RADII * geometry._radial(amount, width, height)(np.square(_RADII))
    if tables is not None and tables.distortion is not None:
        radii = radii * lens_profile.source_factor(tables, width, height, np.square(radii * half))
    return np.maximum.accumulate(radii)


def between(path, was, now, size):
    """The `Bend` from the picture developed with `was` to the one with `now` (RawOptions), or None when nothing moves. `size`: (width,
    height) of the photo as it is seen. Reads the file unless only the manual distortion differs: for a worker then."""
    if same_lens(was, now):
        tables = None, None             # (the lens is under the manual distortion in both: it takes no part)
    else:
        tables = tuple(_tables(path, raw, size) for raw in (was, now))
    drawn = [_drawn(one, raw.distortion, *size) for one, raw in zip(tables, (was, now))]
    if np.abs(drawn[0] - drawn[1])[_RADII <= 1].max() * float(np.hypot(*size)) / 2 < .25:       # (a quarter of a pixel)
        return None
    return Bend(tuple(size), tuple(size), before=drawn[0], after=drawn[1])


def same_lens(was, now):
    """Whether two develops correct the lens alike, as far as that is known without the file."""
    return lens_sources.Asked.of(was) == lens_sources.Asked.of(now)


def _tables(path, raw, size):
    if path is None:
        return None
    tables, _ = lens_sources.look(path, lens_sources.Asked.of(raw))
    if tables is None or tables.distortion is None:
        return None
    full = size
    if tables.reference > 0:
        from .imaging import open_raw
        with open_raw(path) as file:
            full = file.sizes.width, file.sizes.height
    return lens_profile.placed(tables, full, *size)


def matters(was, now):
    """Whether two develops may show the picture in another place."""
    return was.distortion != now.distortion or not same_lens(was, now)


def _size(path):
    """(width, height) of a photo that is not open, as it is seen."""
    from .imaging import RAW_EXTS, load_photo, open_raw
    if path.suffix.lower() not in RAW_EXTS:
        return load_photo(path, 256).size
    with open_raw(path) as file:
        size = file.sizes.width, file.sizes.height
        return size[::-1] if file.sizes.flip & 4 else size


PLACES = 'optics', 'strokes', 'portrait', 'match_regions', 'negative', 'geometry', 'crop'      # the settings that have places in them


def follow(state, path, was, now, size=None, left=()):
    """(the `Bend` or None, {setting: moved}) for the settings `state` of a photo whose develop went from `was` to `now`. `left`: the
    settings that are not to be touched. For a worker."""
    bend = between(path, was, now, size or _size(path))
    return bend, {} if bend is None else moved(state, bend, left)


def moved(state, bend, left=()):
    from .edit_state import decode_state, encode_state
    there = decode_state(encode_state(frame_change.moved(state, bend)))        # (within the limits a stored record has)
    return {name: getattr(there, name) for name in PLACES if name not in left and getattr(there, name) != getattr(state, name)}


def places(optics):
    """What of a photo's optics lies on the picture."""
    return (optics.masks, optics.studio_lights, optics.relight, optics.relight_x, optics.relight_y, optics.light_shafts, optics.lens,
            optics.rays.scene, optics.sky.gaps)
