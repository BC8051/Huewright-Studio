"""Reshape the person as a layer of their own, over a background that does not move.

A warp of the whole picture drags the surroundings along with the body: a handrail bends, steps tilt. Here the same
fields are applied to the person only. The person (their matte) is carried by the fields and laid over a background
plate, which is the photo itself everywhere except where the person used to be. Where the body gets narrower, a strip
of background that the camera never saw comes into view; it is filled in from the background beside it. That fill is
an estimate: it is smooth, so across a strip a few pixels wide it passes, across a wide strip or over a busy
background it shows as a soft patch. With `repair` (the LaMa model Huewright already ships for background repair) the
strip is rebuilt by that model instead, window by window, at the analysis frame's resolution.

Pixels the fields do not move are returned exactly as they were.
"""
import cv2
import numpy as np

from . import warp

FILL_SIGMAS = (2., 5., 12., 30., 80.)     # analysis px: scales at which the hidden background is estimated
MATTE = (.30, .70)                        # instance probability mapped to layer opacity 0..1
EDGE = 1.6                                # analysis px: rounding of the matte's outline
ACTIVE = (.05, .40)                       # analysis px of motion over which the layer result takes over from the photo
REACH = 24                                # analysis px beyond a field's region that its soft border can reach (6 dilate + blur)


def _smooth(a, b, x):
    t = np.clip((x - a) / max(b - a, 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


def matte(people, size):
    """Opacity (float32 0..1, analysis frame `size` = (width, height)) of the people being reshaped, taken together."""
    out = np.zeros((size[1], size[0]), np.float32)
    for person in people:
        if person.mask is None:
            continue
        x0, y0, x1, y1 = person.window
        out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], person.mask)
    # The instance mask has the stair-steps of the network's grid; on a 40 MP photo each step is several pixels and the
    # layer's edge would show them. Rounding the edge first trades them for a slightly soft outline.
    return _smooth(MATTE[0], MATTE[1], cv2.GaussianBlur(out, (0, 0), EDGE))


def background(work, opacity):
    """The analysis frame with the people taken out: (plate float32, how far the estimate reached 0..1).

    Only background pixels vote (a rim around the people is left out too, where their colour bleeds into the edge)."""
    grown = cv2.dilate(opacity, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    weight = (grown < .02).astype(np.float32)
    source = work.astype(np.float32)
    plate = np.zeros_like(source)
    have = np.zeros(weight.shape, np.float32)
    for sigma in FILL_SIGMAS:
        k = min(1., 3. / sigma)
        small = lambda p: cv2.resize(p, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else p
        norm = cv2.GaussianBlur(small(weight), (0, 0), sigma * k)
        value = cv2.GaussianBlur(small(source * weight[..., None]), (0, 0), sigma * k) / np.maximum(norm, 1e-4)[..., None]
        if k < 1:
            size = (weight.shape[1], weight.shape[0])
            norm, value = cv2.resize(norm, size, interpolation=cv2.INTER_LINEAR), cv2.resize(value, size, interpolation=cv2.INTER_LINEAR)
        share = np.clip((norm - .06) / .25, 0, 1) * (1 - have)
        plate += value * share[..., None]
        have += share
    plate += source * (1 - have)[..., None]
    return plate, grown


WINDOW, STRIDE = 512, 384                 # analysis px: size and spacing of the windows given to the repair model


def lama_repair(rgb, hole):
    """Repair one 512 x 512 window with the LaMa model Huewright already ships for background repair (Apache-2.0).

    `rgb` float32 0..1, `hole` bool. Returns float32 0..1, or None when the model is not installed or cannot run."""
    try:
        from .. import lama
        return lama.inpaint_patch(rgb, hole.astype(np.uint8))
    except Exception:                       # no model, no runtime, out of memory: the smooth estimate stays
        return None


def _feather():
    ramp = np.minimum(np.arange(WINDOW) + 1, np.arange(WINDOW)[::-1] + 1).astype(np.float32)
    return np.clip(np.minimum.outer(ramp, ramp) / 48., .02, 1.)


def merged(cache, plate):
    """`plate` with every repaired window that is in `cache`, for a drag frame: no search for what this very edit
    reveals (that is the settled render's business), and the blend is redone only when a window was added."""
    windows = [(key, value) for key, value in list(cache.items()) if isinstance(key, tuple) and value is not None]
    held = cache.get('merged')
    if held is not None and held[0] == len(windows):
        return held[1]
    if not windows:
        return plate
    feather = _feather()
    acc = np.zeros_like(plate)
    total = np.zeros(plate.shape[:2], np.float32)
    for (x, y), result in windows:
        th, tw = result.shape[:2]
        weight = feather[:th, :tw]
        acc[y:y + th, x:x + tw] += result * weight[..., None]
        total[y:y + th, x:x + tw] += weight
    done = total > 0
    out = plate.copy()
    out[done] = acc[done] / total[done][:, None]
    cache['merged'] = (len(windows), out)
    return out


def refine(work, plate, grown, need, repair, cache=None, progress=None, cancelled=lambda: False, waiting=None):
    """Replace the smooth background estimate by a repaired one where it will actually be seen.

    The frame is cut into overlapping windows; only windows that contain needed pixels are repaired, each once
    (`cache` keeps them: the hidden background does not depend on the slider values, only on where the person is).
    Returns (plate, windows repaired now, windows that failed).

    `repair` None with a `waiting` list: nothing is repaired now; windows already in `cache` are used, the others
    keep the smooth estimate and are appended to `waiting` (the interactive preview shows the edit at once and the
    repair follows on a worker)."""
    h, w = need.shape
    ys, xs = np.nonzero(need)
    if not len(ys) or (repair is None and waiting is None):
        return plate, 0, 0
    cache = {} if cache is None else cache
    hole = grown > .02
    acc = np.zeros_like(plate)
    total = np.zeros((h, w), np.float32)
    feather = _feather()
    starts = lambda lo, hi, size: sorted({int(np.clip(v, 0, max(0, size - WINDOW))) for v in range((lo // STRIDE) * STRIDE, hi + 1, STRIDE)})
    wanted = [(x, y) for y in starts(int(ys.min()), int(ys.max()), h) for x in starts(int(xs.min()), int(xs.max()), w)
              if need[y:y + WINDOW, x:x + WINDOW].any()]
    made = failed = 0
    for i, (x, y) in enumerate(wanted):
        if cancelled():
            break
        if (x, y) not in cache and repair is None:
            waiting.append((x, y))
            continue
        if (x, y) not in cache:
            tile = work[y:y + WINDOW, x:x + WINDOW].astype(np.float32) / 255.
            mask = hole[y:y + WINDOW, x:x + WINDOW]
            th, tw = mask.shape
            if (th, tw) != (WINDOW, WINDOW):                      # a frame smaller than one window
                pad = (0, WINDOW - th, 0, WINDOW - tw)
                tile = cv2.copyMakeBorder(tile, *pad, cv2.BORDER_REFLECT_101)
                mask = cv2.copyMakeBorder(mask.astype(np.uint8), *pad, cv2.BORDER_REFLECT_101) > 0
            # Too little real background in the window to go by: the model would invent the whole picture.
            result = repair(np.ascontiguousarray(tile), mask) if mask.mean() < .85 else None
            cache[(x, y)] = None if result is None else (np.clip(result[:th, :tw], 0, 1) * 255.).astype(np.float32)
            made += result is not None
            failed += result is None
            if progress:
                progress(i + 1, len(wanted))
        result = cache[(x, y)]
        if result is None:
            continue
        th, tw = result.shape[:2]
        weight = feather[:th, :tw]
        acc[y:y + th, x:x + tw] += result * weight[..., None]
        total[y:y + th, x:x + tw] += weight
    done = total > 0
    out = plate.copy()
    out[done] = acc[done] / total[done][:, None]
    return out, made, failed


def composite(image, fields, people, work, scale=1., *, interpolation=cv2.INTER_CUBIC, repair=None, cache=None, info=None, fine=None,
              opacity=None, defer=False, only_plate=False, cached_only=False):
    """`fields` applied to `people` only: (x0, y0, patch) in image px, or None when nothing moves.

    `image` is the full-resolution photo (any dtype), `work` the uint8 analysis frame, `scale` image px per analysis px.
    `opacity`: the people's opacity on the analysis frame when the caller keeps one per photo (the background plate
    and its repaired windows then serve every frame size; without it, it is derived from `fine` or the instance
    masks). `defer`: use repaired windows that are in `cache` and leave the rest to a later call (`info` gets
    `windows_waiting`). `only_plate`: repair what this edit reveals and return None (the later call).
    `cached_only` (a drag): every repaired window in `cache` is used and nothing is looked for or counted."""
    fields = [f for f in fields if f is not None and np.any(f.offsets)]
    if not fields:
        return None
    h, w = image.shape[:2]
    wh, ww = work.shape[:2]
    # `fine` = (matte, matte px per analysis px) from matting.build: a closer outline with real transparency. The
    # analysis-resolution copy is used for the background plate; the pixels are composited with the fine one.
    detail, ms = fine if fine is not None else (None, 1.)
    if opacity is None:
        opacity = (cv2.resize(detail, (ww, wh), interpolation=cv2.INTER_AREA) if detail is not None
                   else matte(people, (ww, wh)))
    if not opacity.any():
        return warp.apply_chain(image, fields, scale, interpolation=interpolation)
    key = ('plate', opacity.shape, float(opacity.sum()))
    if cache is not None and cache.get('key') != key:
        cache.clear()
        cache['key'] = key
    if cache is not None and 'plate' in cache:
        plate, grown = cache['plate']
    else:
        plate, grown = background(work, opacity)
        if cache is not None:
            cache['plate'] = (plate, grown)
    # Where anything moves at all (analysis grid), a little beyond, with a soft border. A field is zero outside its
    # region, so this is worked out in the box around the fields only (2.5): a face edit on a whole-body photo used
    # to walk the whole analysis frame for every drag frame. Outside the box `active` is exactly zero.
    bx0 = max(0, int(np.floor(min(f.roi[0] for f in fields))) - REACH)
    by0 = max(0, int(np.floor(min(f.roi[1] for f in fields))) - REACH)
    bx1 = min(ww, int(np.ceil(max(f.roi[2] for f in fields))) + REACH + 1)
    by1 = min(wh, int(np.ceil(max(f.roi[3] for f in fields))) + REACH + 1)
    if bx1 <= bx0 or by1 <= by0:
        return None
    cols, rows = np.arange(bx0, bx1, dtype=np.float32), np.arange(by0, by1, dtype=np.float32)
    ax, ay = warp.chain_source(fields, cols, rows, 1.)
    motion = np.hypot(ax - cols[None], ay - rows[:, None])
    near = cv2.GaussianBlur(cv2.dilate(_smooth(ACTIVE[0], ACTIVE[1], motion), np.ones((13, 13), np.uint8)), (0, 0), 3.)
    ys, xs = np.nonzero(near > .004)
    if not len(ys):
        return None
    ys, xs = ys + by0, xs + bx0
    active = np.zeros((wh, ww), np.float32)
    active[by0:by1, bx0:bx1] = near
    if repair is not None and cached_only:
        plate = merged(cache, plate) if cache is not None else plate
    elif repair is not None:
        # Background that actually comes into view: the person was there, is not (fully) there any more, and it moves.
        now = cv2.remap(opacity, ax, ay, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        need = np.zeros((wh, ww), bool)
        need[by0:by1, bx0:bx1] = (grown[by0:by1, bx0:bx1] > .02) & (now < .98) & (near > .004)
        waiting = [] if defer else None
        plate, made, failed = refine(work, plate, grown, need, None if defer else repair, cache, waiting=waiting)
        if info is not None:
            info.update(revealed_px=int(need.sum()), windows_repaired=made, windows_failed=failed,
                        windows_waiting=len(waiting or ()))
    if only_plate:
        return None
    to_px = lambda v: (v + .5) * scale - .5
    x0, y0 = max(0, int(np.floor(to_px(xs.min() - 1)))), max(0, int(np.floor(to_px(ys.min() - 1))))
    x1, y1 = min(w, int(np.ceil(to_px(xs.max() + 1))) + 1), min(h, int(np.ceil(to_px(ys.max() + 1))) + 1)
    top = 255. if image.dtype == np.uint8 else 65535. if image.dtype == np.uint16 else 1.
    level = top / 255.
    patch = np.empty((y1 - y0, x1 - x0) + image.shape[2:], image.dtype)
    step = 1024
    for ty in range(y0, y1, step):
        for tx in range(x0, x1, step):
            bx, by = min(x1, tx + step), min(y1, ty + step)
            cols, rows = np.arange(tx, bx, dtype=np.float32), np.arange(ty, by, dtype=np.float32)
            original = image[ty:by, tx:bx]
            hx = np.broadcast_to(((cols + .5) / scale - .5)[None], (len(rows), len(cols))).astype(np.float32)      # this pixel on the analysis frame
            hy = np.broadcast_to(((rows + .5) / scale - .5)[:, None], (len(rows), len(cols))).astype(np.float32)
            a = cv2.remap(active, hx, hy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            if float(a.max()) <= .004:
                patch[ty - y0:by - y0, tx - x0:bx - x0] = original
                continue
            sx, sy = warp.chain_source(fields, cols, rows, scale)
            mx, my = (sx + .5) * scale - .5, (sy + .5) * scale - .5
            lx, ly = max(0, int(mx.min()) - 3), max(0, int(my.min()) - 3)
            rx, ry = min(w, int(mx.max()) + 4), min(h, int(my.max()) + 4)
            moved = cv2.remap(image[ly:ry, lx:rx], mx - lx, my - ly, interpolation, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
            if detail is not None:
                cover = cv2.remap(detail, (sx + .5) * ms - .5, (sy + .5) * ms - .5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)[..., None]
            else:
                cover = cv2.remap(opacity, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)[..., None]    # the person, where they are now
            was = _smooth(.02, .30, cv2.remap(grown, hx, hy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))[..., None]   # where they were
            hidden = cv2.remap(plate, hx, hy, cv2.INTER_LINEAR if cached_only else cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE) * level      # a smooth plate: bilinear is enough for a drag frame
            behind = original.astype(np.float32) * (1 - was) + hidden * was
            result = moved * cover + behind * (1 - cover)
            a = np.where(a > .004, a, 0.)[..., None]
            out = np.clip(np.rint(result * a + original.astype(np.float32) * (1 - a)) if top > 1 else result * a + original * (1 - a), 0, top)
            out = out.astype(image.dtype)
            untouched = a[..., 0] == 0
            out[untouched] = original[untouched]                                   # exactly, not merely to rounding
            patch[ty - y0:by - y0, tx - x0:bx - x0] = out
    return x0, y0, patch
