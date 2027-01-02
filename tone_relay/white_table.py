"""How the colours of a RAW change with its white balance (3.3), for the selections of `colour_range.py`.

The white balance is made in the camera's colours, before the tone curve and the gamut, so that no matrix takes a developed frame
back to another one: on a test RAW a selection kept 0.3 to 0.8 of itself that way. Here the photo is developed twice at the
preview's size, with the one and with the other white balance, and what every colour became is read from the pairs of pixels:
a table over the colour cube, of differences from that matrix, which also fills the colours the photo does not have. The same
selection then keeps 0.99 after a change of some hundred Kelvin, about 0.9 after a very large one; what one of the two frames
has clipped cannot be told apart. The table depends on the photo and its options alone: preview, 100 % view and file have one.
"""
from collections import OrderedDict
from concurrent.futures import CancelledError
from dataclasses import replace
from hashlib import blake2s
import logging
from pathlib import Path
from threading import Lock

import numpy as np

from .color import as_float, linear_to_srgb, srgb_to_linear

_LOG = logging.getLogger(__name__)
SIDE = 1560                 # px the two developments are made at (the preview's)
GRID = 32
STEPS = 4
FILL = 12                   # how many cells a colour reaches into those the photo has no pixel of
SOURCES, TABLES = 256, 12   # kept: photos that can be developed again, tables (0.4 MB each)
_sources, _tables = OrderedDict(), OrderedDict()
_lock, _making = Lock(), Lock()


def token(path, raw):
    """The name of a photo with its RAW options, whatever their white balance; the photo can then be developed by it."""
    raw = replace(raw, wb_kelvin=0, ai_denoise=0.)
    try:
        stat = Path(path).stat()
        state = stat.st_size, stat.st_mtime_ns
    except OSError:
        state = None
    name = blake2s(repr((str(path), state, raw)).encode(), digest_size=6).hexdigest()
    with _lock:
        _sources[name] = str(path), raw
        _sources.move_to_end(name)
        while len(_sources) > SOURCES:
            _sources.popitem(last=False)
    return name


def _matrix(image, frame, picked):
    from .imaging import kelvin_matrix
    turn = kelvin_matrix(frame, picked)
    return image if turn is None else linear_to_srgb(np.clip(srgb_to_linear(image) @ turn.T, 0, 1))


def _corners(colours):
    place = np.clip(colours, 0, 1) * (GRID - 1)
    low = np.minimum(place.astype(np.int32), GRID - 2)
    part = (place - low).astype(np.float32)
    for corner in range(8):
        up = (corner >> 2) & 1, (corner >> 1) & 1, corner & 1
        weight = np.ones(len(low), np.float32)
        for axis in range(3):
            weight *= part[:, axis] if up[axis] else 1 - part[:, axis]
        yield ((low[:, 0] + up[0]) * GRID + low[:, 1] + up[1]) * GRID + low[:, 2] + up[2], weight


def _read(table, colours):
    out = np.zeros_like(colours)
    for at, weight in _corners(colours):
        out += table[at] * weight[:, None]
    return out


def _spread(values):
    cube = values.reshape(GRID, GRID, GRID, -1)
    for axis in range(3):
        wide = np.concatenate([np.take(cube, [0], axis), cube, np.take(cube, [-1], axis)], axis)
        cube = (.25 * np.take(wide, range(GRID), axis) + .5 * np.take(wide, range(1, GRID + 1), axis)
                + .25 * np.take(wide, range(2, GRID + 2), axis))
    return cube.reshape(GRID ** 3, -1).astype(np.float32)


def fitted(colours, apart):
    """The table that gives `apart` (n, 3) at `colours` (n, 3)."""
    corners = list(_corners(colours))
    weights = sum(np.bincount(at, weight, GRID ** 3) for at, weight in corners).astype(np.float32)[:, None]
    have = np.minimum(weights / 8, 1)       # (a cell of a few pixels is half its neighbours')
    table = np.zeros((GRID ** 3, 3), np.float32)
    for _ in range(STEPS):
        left = apart - _read(table, colours)
        total = np.stack([sum(np.bincount(at, weight * left[:, channel], GRID ** 3) for at, weight in corners)
                          for channel in range(3)], 1).astype(np.float32)
        around, near = total, weights
        filled, known = np.zeros_like(table), np.zeros_like(weights, bool)
        for _ in range(FILL):
            around, near = _spread(around), _spread(near)
            new = ~known & (near > 1e-3)
            filled, known = np.where(new, around / np.maximum(near, 1e-6), filled), known | new
        table += have * total / np.maximum(weights, 1e-6) + (1 - have) * filled
    return table


def _made(name, picked, frame, progress):
    from .imaging import load_photo
    with _lock:
        path, raw = _sources[name]

    def developed(kelvin):
        return as_float(load_photo(path, SIDE, raw_options=replace(raw, wb_kelvin=kelvin), progress=progress).image)[::2, ::2, :3].reshape(-1, 3)
    now, then = developed(frame), developed(picked)
    return fitted(now, then - _matrix(now, frame, picked))


def back(image, name, picked, frame, *, make=True, progress=None):
    """A frame (float 0..1) developed at `frame` Kelvin, as it would be at `picked`. `make` False: with the table if it is there
    already (the interface thread), else by the matrix alone. `progress`: called while the photo is developed; it may raise."""
    key = name, picked, frame
    near = _matrix(image, frame, picked)
    with _lock:
        table = _tables.get(key)
    if table is None and make:
        with _making:                       # (the preview and the 100 % view ask at once: made once)
            with _lock:
                table = _tables.get(key)
            if table is None:
                try:
                    table = _made(name, picked, frame, progress)
                except CancelledError:
                    raise
                except Exception as error:  # noqa: BLE001 - the matrix is left, for every view and the file alike
                    _LOG.warning('No table between %s K and %s K: %s', picked, frame, error)
                    return near
                with _lock:
                    _tables[key] = table
                    while len(_tables) > TABLES:
                        _tables.popitem(last=False)
    if table is None:
        return near
    return np.clip(near + _read(table, image.reshape(-1, 3)).reshape(image.shape), 0, 1)
