"""Edits made on a frame that was another one than it is now (3.0.1, 3.1).

Up to 3.0.0 the lossless files of a few cameras (Sony A7 V, A1 II, RX1R III; Fujifilm X-T30 III, X-M5) were developed
with an empty margin at the right and the bottom. The margin is gone (`cameras.CameraRaw`), and with it every fraction
of the frame that an edit had stored means another place. `carry_over` takes the masks, strokes, repairs, lights and
crop of such a record to the new frame, so that they lie on the same things in the picture as before.

A record says whether it needs that: from 3.0.1 on every one carries `frame` (`edit_state.encode_state`). One
without it, for a photo whose frame did change, is converted when it is read (`edit_state.decode_state` with the
photo's path) and stored in the new fractions with the next edit.

3.1 takes the lens's distortion and vignetting out of Sony, Nikon Z and Panasonic files (`lens_makers`), which moves
the picture by up to a twentieth of the frame. Every record up to 3.0.1 asks for that correction, which had no
effect on these files. `keep_lens` holds an edited photo to the picture it had: its correction is switched off. A
photo without edits gets the correction. See docs/studio/LENS-CORRECTION-3.1.md. 3.2 does the same for Canon's CR3 and for the
files of Olympus and OM System (docs/studio/LENS-CORRECTION-3.2.md).
"""
from base64 import b64encode
from dataclasses import dataclass, replace
from functools import lru_cache
import json
import logging
from pathlib import Path
import zlib

import cv2
import numpy as np

from . import cameras, geometry, lens_checked, match_region, object_select, one_person, people_select, raw_container, sky
from .crop import FULL, valid

_LOG = logging.getLogger(__name__)
# What `frame` says in a stored record. 1: made by 3.0.1, on the frame without the empty margin; 2 (3.1): by a version
# that corrects the lens of every maker whose files say how. A record without it is from 3.0.0 or earlier. 3 (3.2): by one that reads
# Canon's and Olympus' numbers too; only the records of their files have it (`version_for`): 3.1.0 warns of settings of a newer
# version wherever it finds a number it does not know, and all other records are what they were.
VERSION = 3
NOT_RAW = frozenset('.jpg .jpeg .png .tif .tiff .webp .heic .heif .hif .dng'.split())     # (they are as they were)
# Files whose lens correction is what it was in 3.0.1: a RAF had it, the others are of makers whose lens data are not
# read (`lens_makers`). Every other ending may be a file that is corrected since 3.1.
SAME_LENS = NOT_RAW | frozenset('.raf .cr2 .crw .pef .srw .x3f .3fr .fff .iiq .erf .mrw .dcr .kdc .mos .mef .gpr'.split())
SINCE_32 = frozenset('.cr3 .orf .ori'.split())          # read since 3.2; until then they were among the files above


@dataclass(frozen=True)
class Change:
    """The frame before and after, as it is seen (turned): `was` and `now` are (width, height); `left` and `top` how
    much of the old frame lies before the new one (a margin at the sensor's far edges can be anywhere once the
    photo is turned)."""
    was: tuple
    now: tuple
    left: int = 0
    top: int = 0

    def point(self, place):
        return ((place[0] * self.was[0] - self.left) / self.now[0], (place[1] * self.was[1] - self.top) / self.now[1])

    @property
    def short(self):
        """What a length in short sides of the old frame is multiplied by."""
        return min(self.was) / min(self.now)

    @property
    def long(self):
        return max(self.was) / max(self.now)

    # (for each other kind of change: `lens_move.Bend`)
    def runs(self, points, reach):
        return _runs(points, self, reach)

    def selection(self, selection):
        return _selection(selection, self)

    def crop(self, crop, shape):
        return _crop(crop, shape, self)


def turned(was, now, flip):
    """The `Change` for a sensor frame of `was` (width, height) of which `now` is left at the top left, seen as LibRaw
    turns it by `flip`."""
    left, top = (was[0] - now[0] if flip & 1 else 0), (was[1] - now[1] if flip & 2 else 0)
    return Change(was[::-1], now[::-1], top, left) if flip & 4 else Change(tuple(was), tuple(now), left, top)


def change_of(path):
    """The `Change` between the frame 3.0.0 made of this photo and the one made now, or None for the same."""
    path = Path(path)
    try:
        state = path.stat()
        return _change_of(str(path), state.st_size, state.st_mtime_ns)
    except OSError:
        return None


@lru_cache(maxsize=512)
def _change_of(name, _size, _modified):
    make, model = raw_container.identity(name)
    entry = cameras.entry_of(make, model)
    if not model or ('area' not in entry if entry is not None else cameras.known(make, model)):
        return None                         # nearly every photo ends here, after a few small reads
    from .imaging import open_raw
    import rawpy
    try:
        with open_raw(name) as raw:
            sizes = raw.sizes
            was = sizes.width, sizes.height
            now = cameras.listed_area(entry, *was)
            if now is None:                     # not listed, or more than one kind of file has this size: measured
                raw.unpack()
                now = raw.calibrated(name).calibration.size
            return turned(was, tuple(now), sizes.flip) if now and tuple(now) != was else None
    except (rawpy.LibRawIOError, rawpy.LibRawUnsufficientMemoryError) as error:
        raise OSError(str(error)) from error        # (as an OSError: not an answer to keep, `change_of`)
    except (rawpy.LibRawError, ValueError):
        return None


@lru_cache(maxsize=512)
def _kelvin(name, _size, _modified, asked):
    make, model = raw_container.identity(name)
    if cameras.known(make, model) and cameras.entry_of(make, model) is None:
        return asked                        # nearly every photo ends here
    from .imaging import _as_shot_wb, _kelvin_gains, open_raw
    import rawpy
    try:
        with open_raw(name) as raw:
            raw.unpack()
            gains = _kelvin_gains(raw, _as_shot_wb(raw, name), asked)       # what 3.0.0 made of it
            raw.calibrated(name)
            if gains is None or raw.calibration.matrix is None:
                return asked
            shot = _as_shot_wb(raw, name)
            tried = [round(1e6 / mired) for mired in range(40, 600, 2)]     # 25000 K down to 1670 K
            best = None
            for kelvin in tried:
                now = _kelvin_gains(raw, shot, kelvin)
                if now is not None:
                    apart = sum(abs(np.log(now[i] / gains[i])) for i in (0, 2))
                    best = min(best or (apart, kelvin), (apart, kelvin))
            return best[1] if best is not None else asked
    except (rawpy.LibRawIOError, rawpy.LibRawUnsufficientMemoryError) as error:
        raise OSError(str(error)) from error        # (asked again next time, as in `_change_of`)
    except (rawpy.LibRawError, ValueError):
        return asked


def same_warmth(state, path):
    """The settings with the colour temperature that looks as the stored one did, for a camera that has another
    matrix since 3.0.1. The number of a temperature is worked out from the matrix (the A7 V's daylight frame read
    6300 K as shot and reads 8350 K now), so the stored number would mean another, much cooler picture."""
    asked = state.raw.wb_kelvin
    if not asked:
        return state
    try:
        stat = Path(path).stat()
        kelvin = _kelvin(str(path), stat.st_size, stat.st_mtime_ns, asked)
    except OSError:
        return state
    return replace(state, raw=replace(state.raw, wb_kelvin=kelvin)) if kelvin != asked else state


def _within(point):
    return tuple(min(max(value, 0.), 1.) for value in point)


def _clipped(a, b, across=0., down=0.):
    """The part (0 to 1 along it, from and to) of the line a-b inside the frame widened by `across` and `down`, or
    None."""
    first, last = 0., 1.
    for start, end, low, high in ((a[0], b[0], -across, 1 + across), (a[1], b[1], -down, 1 + down)):
        way = end - start
        if not way:
            if not low <= start <= high:
                return None
            continue
        near, far = sorted(((low - start) / way, (high - start) / way))
        first, last = max(first, near), min(last, far)
    return (first, last) if first <= last else None


def _between(a, b, part):
    return a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part


def _runs(points, change, reach):
    """What is left of a stroke's path in the new frame, as one or more paths. `reach`: the brush's radius in pixels
    of the frame. What lay in the margin, further than the brush reaches, is left out; a stroke that went through
    it and came back is two strokes then (joined, it would cross a part of the picture it never touched)."""
    across, down = reach / change.now[0], reach / change.now[1]
    moved = [change.point(point) for point in points]
    if len(moved) == 1:
        moved *= 2
    runs, going = [], False
    for a, b in zip(moved, moved[1:]):
        part = _clipped(a, b, across, down)
        if part is None:
            going = False
            continue
        if not going or part[0] > 0:
            runs.append([_between(a, b, part[0])])
        runs[-1].append(_between(a, b, part[1]))
        going = part[1] == 1
    return [run[:1] if len(points) == 1 else run for run in runs]


def _brush(strokes, change):
    return tuple((radius * change.short, erase, tuple(change.point(point) for point in points))
                 for radius, erase, points in strokes)


def _mask(mask, change):
    values = dict(start=change.point(mask.start), end=change.point(mask.end), strokes=_brush(mask.strokes, change))
    # 3.3: the selection of one person has his place in its kind (`people_select.py`)
    for name in ('kind', 'operand'):
        if people_select.is_kind(getattr(mask, name, '')):
            values[name] = people_select.moved(getattr(mask, name), change.point)
        elif object_select.is_kind(getattr(mask, name, '')):        # (and a thing the places it was pointed at with)
            values[name] = object_select.moved(getattr(mask, name), change.point)
    if getattr(mask, 'parts', ()):
        values['parts'] = tuple(_mask(part, change) for part in mask.parts)
    return replace(mask, **values)


def _selection(selection, change):
    """A repair's stored mask (a picture of the whole frame), cut to the new one."""
    mask = selection.mask()
    height, width = mask.shape
    size = (max(1, round(width * change.now[0] / change.was[0])), max(1, round(height * change.now[1] / change.was[1])))
    across, down = change.now[0] / size[0] * width / change.was[0], change.now[1] / size[1] * height / change.was[1]
    move = np.array([[across, 0, change.left * width / change.was[0] + (across - 1) / 2],
                     [0, down, change.top * height / change.was[1] + (down - 1) / 2]])
    moved = cv2.warpAffine(mask, move, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    alpha = b64encode(zlib.compress(np.ascontiguousarray(moved), 3)).decode('ascii')
    return replace(selection, width=size[0], height=size[1], alpha=alpha)


def _stroke(stroke, change):
    """The stroke in the new frame: none, one, or several (`_runs`). A clone copies from as far away as before."""
    first = change.point(stroke.points[0]) if stroke.points else None
    if stroke.selection is not None:            # a repair: its mask says where it is, the point is only its handle
        selection = change.selection(stroke.selection)
        runs = [[first]] if first is not None and selection.mask().any() else []
    else:
        selection, runs = None, change.runs(stroke.points, stroke.radius * min(change.was)) if first is not None else []
    found = []
    for run in runs:
        points, source = tuple(_within(point) for point in run), None
        if stroke.source is not None:
            source = change.point(stroke.source)
            source = _within((source[0] + points[0][0] - first[0], source[1] + points[0][1] - first[1]))
        found.append(replace(stroke, points=points, radius=min(stroke.radius * change.short, .25), source=source,
                             selection=selection))
    return found


def _lens(lens, change):
    strokes = tuple(replace(item, points=tuple(_within(point) for point in run), size=min(item.size * change.short, 1.))
                    for item in lens.strokes for run in change.runs(item.points, item.size / 2 * min(change.was)))
    x0, y0, x1, y1 = lens.region
    region = (*_within(change.point((x0, y0))), *_within(change.point((x1, y1))))
    return replace(lens, strokes=strokes, region=region if lens.region != type(lens)().region else lens.region)


def _rays(rays, change):
    scene = json.loads(rays.scene)
    for light in scene.get('scene', scene).get('lights', ()):       # (3.1 may write {'scene': ..., 'more': ...})
        if isinstance(light, dict) and 'x' in light and 'y' in light:
            light['x'], light['y'] = change.point((light['x'], light['y']))
    from .creative_rays import decode_rays, encode_rays
    moved = decode_rays({**encode_rays(rays), 'scene': json.dumps(scene)})
    return moved if moved.scene else rays


def _optics(optics, change):
    default = type(optics)()
    values = dict(masks=tuple(_mask(mask, change) for mask in optics.masks),
                  studio_lights=tuple(replace(light, **_place(light, change)) for light in optics.studio_lights))
    if (optics.relight_x, optics.relight_y) != (default.relight_x, default.relight_y) or optics.relight:
        values['relight_x'], values['relight_y'] = change.point((optics.relight_x, optics.relight_y))
    if optics.light_shafts != default.light_shafts:
        shafts = optics.light_shafts
        mask_x, mask_y = change.point((shafts.mask_x, shafts.mask_y))
        values['light_shafts'] = replace(shafts, **_place(shafts, change), mask_x=mask_x, mask_y=mask_y,
                                         mask_rx=shafts.mask_rx * change.was[0] / change.now[0],
                                         mask_ry=shafts.mask_ry * change.was[1] / change.now[1])
    if optics.lens != default.lens:
        values['lens'] = _lens(optics.lens, change)
    if optics.rays.scene:
        values['rays'] = _rays(optics.rays, change)
    return replace(optics, **values)


def _place(light, change):
    x, y = change.point((light.x, light.y))
    return dict(x=x, y=y)


def _crop(crop, shape, change):
    """The crop, a window of the finished picture (after `geometry`), around what it showed: its corners taken back
    into the old frame, and from the new one forward again."""
    if crop == FULL:
        return crop
    old, _ = geometry.matrix(shape, *change.was)
    new, _ = geometry.matrix(shape, *change.now)
    was, now = geometry.output_size(shape, change.was), geometry.output_size(shape, change.now)
    x0, y0, x1, y1 = crop
    corners = np.array([[x0 * was[0], x1 * was[0], x1 * was[0], x0 * was[0]],
                        [y0 * was[1], y0 * was[1], y1 * was[1], y1 * was[1]], [1., 1., 1., 1.]])
    whole = geometry.picture(shape, *change.was)
    shift = np.array([[1, 0, -change.left], [0, 1, -change.top], [0, 0, 1.]])
    moved = new @ shift @ np.linalg.inv(old) @ corners
    xs, ys = np.sort(moved[0] / moved[2] / now[0]), np.sort(moved[1] / moved[2] / now[1])
    box = (xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2, (xs[2] + xs[3]) / 2, (ys[2] + ys[3]) / 2
    if whole is not None and _overhang(crop, whole) <= 1e-6:
        box = _trimmed(box, geometry.picture(shape, *change.now))
    return valid(box)


def _edges(quad):
    """The lines around the picture, as (a, b, c): a x + b y + c is how far a point lies outside."""
    turn = np.sign(sum(quad[i - 1][0] * quad[i][1] - quad[i][0] * quad[i - 1][1] for i in range(4)))
    for (x0, y0), (x1, y1) in zip(quad, np.roll(quad, -1, axis=0)):
        a, b = turn * (y1 - y0), -turn * (x1 - x0)
        length = np.hypot(a, b) or 1.
        yield a / length, b / length, -(a * x0 + b * y0) / length


def _overhang(box, quad):
    return max(max(a * x + b * y + c for x in box[::2] for y in box[1::2]) for a, b, c in _edges(quad))


def _trimmed(box, quad):
    """A crop that lay inside the picture without the strips that lie outside it now: a straightened photo's crop
    reached into the empty margin, and would show the white corner that is there instead. Each side of the picture
    moves the side of the crop that faces it, and no other."""
    if quad is None:
        return box
    box = [min(max(value, 0.), 1.) for value in box]
    for a, b, c in _edges(quad):
        over = max(a * x + b * y + c for x in box[::2] for y in box[1::2])
        if over > 0:
            side = (2 if a > 0 else 0) if abs(a) >= abs(b) else (3 if b > 0 else 1)
            box[side] -= over / (a if abs(a) >= abs(b) else b)
    return tuple(box)


def _guide(line, change):
    """A line of the Guided Upright, cut off where it ran into the margin (its direction is what counts)."""
    a, b = (change.point(point) for point in line)
    part = _clipped(a, b)
    return (_within(_between(a, b, part[0])), _within(_between(a, b, part[1]))) if part is not None else None


def moved(state, change):
    """The settings with everything that has a place in the frame taken over to the new one."""
    shape, negative = state.geometry, state.negative
    guides = tuple(filter(None, (_guide(line, change) for line in shape.guides)))
    return replace(
        state, optics=sky.moved(_optics(state.optics, change), change.point),
        strokes=tuple(part for stroke in state.strokes for part in _stroke(stroke, change)),
        portrait=one_person.moved(state.portrait, change.point), match_regions=match_region.moved(state.match_regions, change.point),
        negative=replace(negative, sample=_within(change.point(negative.sample))) if negative.sample is not None else negative,
        geometry=replace(shape, guides=guides) if shape.guides else shape,
        crop=change.crop(state.crop, shape))


def placed(state):
    """Whether a record has anything with a place in the frame (most have not: their file is not looked at)."""
    optics, plain = state.optics, type(state.optics)()
    return bool(state.strokes or one_person.places(state.portrait) or match_region.who(state.match_regions) or state.crop != FULL or state.negative.sample is not None or state.geometry.guides
                or optics.masks or optics.studio_lights or optics.light_shafts != plain.light_shafts
                or optics.lens != plain.lens or optics.rays.scene or sky.places(optics)
                or (optics.relight, optics.relight_x, optics.relight_y) != (plain.relight, plain.relight_x, plain.relight_y))


def carry_over(state, path):
    """Settings from a record of 3.0.0 or earlier for the photo at `path`, in the fractions of its frame now."""
    if Path(path).suffix.lower() in NOT_RAW:
        return state
    state = same_warmth(state, path)
    if not placed(state):
        return state
    change = change_of(path)
    if change is None:
        return state
    try:
        from .edit_state import decode_state, encode_state
        result = decode_state(encode_state(moved(state, change)))       # within the limits a stored record has
    except Exception:       # noqa: BLE001 - one odd record must not close a folder: it stays as it was stored
        _LOG.exception('edits of %s could not be taken to the new frame', Path(path).name)
        return state
    _LOG.info('edits of %s taken from a frame of %d x %d to %d x %d', Path(path).name, *change.was, *change.now)
    return result


# ---- the lens corrections of 3.1 -------------------------------------------------------------------------------

def lens_corrected(path, made=1):
    """Whether files with this ending can have lens data that the version of a record (`made`, what its `frame` says) did not
    use. The file is not opened: for a folder of edited photos on a network drive that took minutes, every time it was opened.
    One that turns out to have no such data is the same picture with the correction and without."""
    ending = Path(path).suffix.lower()
    return ending in SINCE_32 if made == 2 else ending not in SAME_LENS


def version_for(path):
    """What `frame` says in a record that is written now for the photo at `path` (None: not known)."""
    return VERSION if path is not None and Path(path).suffix.lower() in SINCE_32 else 2


def with_lens(state, mode=None, kept=False, **options):
    """The settings with another lens correction that gives this photo the same picture. A same-scene match is stored
    with the digest of the develop settings it was made with (`same_scene.decode_digest`), and is refused when they
    are others: the digest goes along, so that a match that held still holds, and one that was refused still is."""
    from .edit_state import digest_as_read
    raw = replace(state.raw, lens_correction=state.raw.lens_correction if mode is None else mode, **options)
    record = state.match_p1
    if record is not None:
        was, now = (digest_as_read(options, state.negative) for options in (state.raw, raw))
        record = {**record, 'decode': {was: now, now: was}.get(record['decode'], record['decode'])}
    return replace(state, raw=raw, match_p1=record, lens_kept=kept)


def keep_lens(state, path, made=1):
    """Settings from a record of an earlier version (`made`) for the photo at `path`: an edited photo
    (`copy_settings.modified`, what the badge on its thumbnail says) keeps the picture it had, which is the one without a lens
    correction. ('always' came with 3.1: on a file whose numbers that version did not read it had no effect.)"""
    if state.raw.lens_correction == 'off' or not lens_corrected(path, made):
        return state
    from .copy_settings import modified         # (that module is built on edit_state)
    return with_lens(state, 'off', kept=True) if modified(state) else state


def keep_list(state, path, known):
    """Settings from a record of 3.2 or later: an edited photo keeps the list of checked lenses it was edited with
    (`RawOptions.lens_known`), as far as its file can have a lens that came to the list since."""
    from .copy_settings import modified
    if known >= lens_checked.NOW or Path(path).suffix.lower() not in SINCE_32 or not modified(state):
        return state
    return with_lens(state, kept=state.lens_kept, lens_known=known)


def settle_lens(state, still_open):
    """An edited photo takes no lens numbers that the photographer brings along later (`RawOptions.lens_settled`), but for one
    that got its settings without ever being developed (`still_open`: `lens_is_open` said so when it was stored)."""
    from .copy_settings import modified
    if state.raw.lens_settled or still_open or not modified(state):
        return state
    return replace(state, raw=replace(state.raw, lens_settled=True))


def lens_is_open(state, path):
    """Whether a record has to say that the photo has not been developed yet: it was edited by a paste, and what the photographer
    brought along for its lens is still to be looked for."""
    from .copy_settings import modified
    if state.raw.lens_settled or state.raw.lens_profile or Path(path).suffix.lower() in NOT_RAW - {'.dng'}:
        return False
    return bool(modified(state))
