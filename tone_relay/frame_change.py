"""Edits made on a frame that was larger than it is now (3.0.1).

Up to 3.0.0 the lossless files of a few cameras (Sony A7 V, A1 II, RX1R III; Fujifilm X-T30 III, X-M5) were developed
with an empty margin at the right and the bottom. The margin is gone (`cameras.CameraRaw`), and with it every fraction
of the frame that an edit had stored means another place. `carry_over` takes the masks, strokes, repairs, lights and
crop of such a record to the new frame, so that they lie on the same things in the picture as before.

A record says whether it needs that: from 3.0.1 on every one carries `frame` = 1 (`edit_state.encode_state`). One
without it, for a photo whose frame did change, is converted when it is read (`edit_state.decode_state` with the
photo's path) and stored in the new fractions with the next edit.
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

from . import cameras, geometry, raw_container
from .crop import FULL, valid

_LOG = logging.getLogger(__name__)
VERSION = 1                 # what `frame` says in a stored record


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
            now = (entry or {}).get('area', {}).get(f'{was[0]}x{was[1]}')
            if not now:                     # not listed, or more than one kind of file has this size: measured
                raw.unpack()
                now = raw.calibrated(name).calibration.size
            return turned(was, tuple(now), sizes.flip) if now and tuple(now) != was else None
    except (rawpy.LibRawError, OSError, ValueError):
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
    except (rawpy.LibRawError, OSError, ValueError):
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


def _path(points, change, reach):
    """A stroke's points in the new frame; those that lay in the margin, further than the brush reaches, are left
    out (all of them: an empty tuple)."""
    moved = [change.point(point) for point in points]
    return tuple(_within(point) for point in moved
                 if -reach <= point[0] <= 1 + reach and -reach <= point[1] <= 1 + reach)


def _brush(strokes, change):
    return tuple((radius * change.short, erase, tuple(change.point(point) for point in points))
                 for radius, erase, points in strokes)


def _mask(mask, change):
    values = dict(start=change.point(mask.start), end=change.point(mask.end), strokes=_brush(mask.strokes, change))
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
    points = _path(stroke.points, change, stroke.radius)
    if not points:
        return None
    return replace(stroke, points=points, radius=min(stroke.radius * change.short, .25),
                   source=_within(change.point(stroke.source)) if stroke.source is not None else None,
                   selection=_selection(stroke.selection, change) if stroke.selection is not None else None)


def _lens(lens, change):
    strokes = tuple(replace(item, points=points, size=min(item.size * change.short, 1.)) for item in lens.strokes
                    if (points := _path(item.points, change, item.size)))
    x0, y0, x1, y1 = lens.region
    region = (*_within(change.point((x0, y0))), *_within(change.point((x1, y1))))
    return replace(lens, strokes=strokes, region=region if lens.mode == 'area' else lens.region)


def _rays(rays, change):
    scene = json.loads(rays.scene)
    for light in scene.get('lights', ()):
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
    shift = np.array([[1, 0, -change.left], [0, 1, -change.top], [0, 0, 1.]])
    moved = new @ shift @ np.linalg.inv(old) @ corners
    xs, ys = np.sort(moved[0] / moved[2] / now[0]), np.sort(moved[1] / moved[2] / now[1])
    return valid(((xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2, (xs[2] + xs[3]) / 2, (ys[2] + ys[3]) / 2))


def moved(state, change):
    """The settings with everything that has a place in the frame taken over to the new one."""
    shape, negative = state.geometry, state.negative
    guides = tuple(tuple(_within(change.point(point)) for point in line) for line in shape.guides)
    return replace(
        state, optics=_optics(state.optics, change),
        strokes=tuple(filter(None, (_stroke(stroke, change) for stroke in state.strokes))),
        negative=replace(negative, sample=_within(change.point(negative.sample))) if negative.sample is not None else negative,
        geometry=replace(shape, guides=guides) if guides else shape,
        crop=_crop(state.crop, shape, change))


def placed(state):
    """Whether a record has anything with a place in the frame (most have not: their file is not looked at)."""
    optics, plain = state.optics, type(state.optics)()
    return bool(state.strokes or state.crop != FULL or state.negative.sample is not None or state.geometry.guides
                or optics.masks or optics.studio_lights or optics.light_shafts != plain.light_shafts
                or optics.lens != plain.lens or optics.rays.scene
                or (optics.relight, optics.relight_x, optics.relight_y) != (plain.relight, plain.relight_x, plain.relight_y))


def carry_over(state, path):
    """Settings from a record of 3.0.0 or earlier for the photo at `path`, in the fractions of its frame now."""
    if Path(path).suffix.lower() not in ('.arw', '.raf', '.nef', '.nrw', '.cr3', '.rw2', '.orf'):
        return state
    state = same_warmth(state, path)
    if not placed(state):
        return state
    change = change_of(path)
    if change is None:
        return state
    try:
        result = moved(state, change)
    except Exception:       # noqa: BLE001 - one odd record must not close a folder: it stays as it was stored
        _LOG.exception('edits of %s could not be taken to the new frame', Path(path).name)
        return state
    _LOG.info('edits of %s taken from a frame of %d x %d to %d x %d', Path(path).name, *change.was, *change.now)
    return result
