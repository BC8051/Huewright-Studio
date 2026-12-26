"""Source-aligned repair selections. Only confirmed regions enter the edit stack."""
from base64 import b64decode, b64encode
from dataclasses import dataclass, replace
from hashlib import sha256
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import zlib

import cv2
import numpy as np

from .background import restore_region
from .color import as_float, smoothstep, to_u16
from .lama import RepairError
from .model_store import LAMA_COMPACT, LAMA_FP32, ModelStore, store

LIMIT = 1800
METHODS = ('lama', 'heal', 'clone', 'solid', 'blur')
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Selection:
    width: int
    height: int
    alpha: str
    method: str
    model: str = ''
    color: tuple = (245, 245, 245)
    seed: int = 9137
    candidates: tuple = ()

    def regenerate(self):
        """Change context and donor grain. Keep the eight latest choices."""
        variants = self.candidates or (self.seed,)
        seed = (variants[-1] + 7) % 2**32
        return replace(self, seed=seed, candidates=(*variants[-7:], seed))


    @classmethod
    def make(cls, mask, method, color=(245, 245, 245), seed=9137):
        if mask.ndim != 2 or mask.dtype != np.uint8 or max(mask.shape) > LIMIT:
            raise ValueError('Invalid selection mask')
        version = ''
        if method == 'lama':
            manager = store()
            model = manager.active('inpaint') if manager else LAMA_COMPACT
            if model is None:
                raise ValueError('請先在模型庫安裝 LaMa。')
            version = model.version
        return cls(mask.shape[1], mask.shape[0], b64encode(
            zlib.compress(np.ascontiguousarray(mask), 3)).decode('ascii'), method, version, color, seed)

    def mask(self):
        if (type(self.width) is not int or type(self.height) is not int
                or min(self.width, self.height) < 1 or max(self.width, self.height) > LIMIT
                or self.method not in METHODS or not isinstance(self.alpha, str)
                or (self.method == 'lama' and self.model not in (LAMA_COMPACT.version, LAMA_FP32.version))
                or type(self.seed) is not int or not 0 <= self.seed <= 2**32 - 1
                or len(self.candidates) > 8 or (self.candidates and self.seed not in self.candidates)
                or any(type(seed) is not int or not 0 <= seed < 2**32 for seed in self.candidates)
                or len(self.color) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in self.color)):
            raise ValueError('Invalid repair selection')
        size = self.width * self.height
        data = zlib.decompressobj()
        raw = data.decompress(b64decode(self.alpha, validate=True), size + 1)
        if len(raw) != size or not data.eof or data.unused_data or data.unconsumed_tail:
            raise ValueError('Invalid repair mask size')
        return np.frombuffer(raw, np.uint8).reshape(self.height, self.width)


def decode_selection(item):
    region = Selection(**{**item, 'color': tuple(item['color']),
                          'candidates': tuple(item.get('candidates', ()))})
    region.mask()
    return region


def encircled(points, radius):
    """What one stroke goes round, as (x, y, bool array) in mask pixels, or None.

    The painted line counts, not the pointer's own thin track: a ring that looks closed is closed (until 2.8 the
    track had to cross itself to the pixel, and most rings drawn by hand stayed hollow). A ring whose ends nearly
    meet is closed too: up to a tenth of its length or one more tip between the ends, never more than a quarter."""
    points = np.asarray(points, np.int32)
    if len(points) < 3:
        return None
    x, y, w, h = cv2.boundingRect(points)
    pad = radius + 2
    band = np.zeros((h + 2 * pad, w + 2 * pad), np.uint8)
    local = points - np.array((x - pad, y - pad), np.int32)
    cv2.polylines(band, [local], False, 1, 2 * radius)
    along = np.concatenate(([0.], np.cumsum(np.hypot(*np.diff(local, axis=0).T))))
    length = along[-1]
    steps = np.linspace(0, length, 257)
    even = np.column_stack([np.interp(steps, along, local[:, axis]) for axis in (0, 1)])
    # An END has to come near the other end's quarter of the line (the ends may run past each other). The nearest
    # places of the two quarters, whichever they were, joined the arms of a V half-way down and filled its point.
    joins = []
    for end, others in ((even[0], even[-65:]), (even[-1], even[:65])):
        gaps = np.hypot(*(others - end).T)
        joins.append((gaps.min(), end, others[gaps.argmin()]))
    gap, end, other = min(joins, key=lambda join: join[0])
    if gap <= min(length / 4, max(4 * radius, length / 10)):
        cv2.line(band, tuple(np.rint(end).astype(int).tolist()), tuple(np.rint(other).astype(int).tolist()), 1, 1)
    # The padding is a certain outside; four-connected flooding does not leak through a diagonal line.
    cv2.floodFill(band, None, (0, 0), 1, flags=4)
    inside = band == 0
    return (x - pad, y - pad, inside) if inside.any() else None


def close_along_edge(points, box, reach):
    """The way along the edge of the shown photo that closes a stroke whose two ends lie at that edge, as a list of
    points (empty: the stroke is not closed). `points`: the stroke in pixels of the screen; `box`: left, top, right,
    bottom of the shown photo; `reach`: how near the edge an end has to be.

    Owner, 2026-12-26: the edge counts as part of a ring (what stands against the edge can only be half encircled).
    Both ends on one side, or on two sides that meet in a corner; and the stroke has to bulge into the photo: a wire
    painted from edge to edge, or a line across a corner, is a line (area over the square of the way along the
    edge: half a circle .39, a quarter circle in a corner .20, a straight cut across a corner .125, a wire that
    sags by a tenth .07; the limit is .16)."""
    points = np.asarray(points, np.float64)
    if len(points) < 3:
        return []
    left, top, right, bottom = box

    def sides(p):
        return [name for name, near in (('l', p[0] - left), ('t', p[1] - top), ('r', right - p[0]), ('b', bottom - p[1]))
                if near <= reach]

    def on(p, side):
        return {'l': (left, p[1]), 't': (p[0], top), 'r': (right, p[1]), 'b': (p[0], bottom)}[side]

    corners = {frozenset('lt'): (left, top), frozenset('tr'): (right, top), frozenset('rb'): (right, bottom),
               frozenset('bl'): (left, bottom)}
    first, last = points[0], points[-1]
    ways = []
    for a in sides(last):
        for b in sides(first):
            if a == b:
                ways.append([on(last, a), on(first, b)])
            elif frozenset((a, b)) in corners:
                ways.append([on(last, a), corners[frozenset((a, b))], on(first, b)])
    best = None
    for way in ways:
        ring = np.vstack((points, way))
        along = float(np.hypot(*np.diff(np.asarray(way), axis=0).T).sum())
        x, y = ring[:, 0], ring[:, 1]
        area = abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2
        if along > 2 * reach and area >= .16 * along * along and (best is None or along < best[0]):
            best = along, way
    return [] if best is None else [tuple(map(float, p)) for p in best[1]]


def fill_encircled(mask, points, radius, value):
    found = encircled(points, radius)
    if found is None:
        return
    x, y, inside = found
    left, top = max(0, x), max(0, y)
    target = mask[top:max(0, y + inside.shape[0]), left:max(0, x + inside.shape[1])]
    target[inside[top - y:top - y + target.shape[0], left - x:left - x + target.shape[1]]] = value


def spot_selection(shape, points, radius):
    h, w = shape
    scale = min(1., LIMIT / max(h, w))
    h, w = max(1, round(h * scale)), max(1, round(w * scale))
    points = np.rint(np.array(points) * [w - 1, h - 1]).astype(np.int32)
    radius = max(2, round(radius * min(w, h)))
    mask = np.zeros((h, w), np.uint8)
    cv2.polylines(mask, [points], False, 255, radius * 2, lineType=cv2.LINE_8)
    cv2.circle(mask, tuple(points[0]), radius, 255, -1)
    cv2.circle(mask, tuple(points[-1]), radius, 255, -1)
    fill_encircled(mask, points, radius, 255)
    if mask.all():
        raise RepairError('請在選區周圍留一些背景。')
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    mask = np.rint(255 * smoothstep(0, max(1.6, min(7., radius * .22)), distance)).astype(np.uint8)
    return Selection.make(mask, 'lama')


def paint_selection_brush(changes, points, radius, value, *, fill_loops=False):
    """Paint one add/subtract stroke in source-mask pixels, not viewport pixels."""
    cv2.polylines(changes, [points], False, value, 2 * radius)
    cv2.circle(changes, tuple(points[0]), radius, value, -1)
    cv2.circle(changes, tuple(points[-1]), radius, value, -1)
    if fill_loops:              # (this stroke alone: older strokes do not close it)
        fill_encircled(changes, points, radius, value)


def compose_mask(base, changes, people, keep, grow, feather):
    """Manual keeps and protected people always win, including at feathered edges."""
    remove = base.copy()
    protected = np.zeros_like(base)
    for person in people:
        if person.id in keep:
            protected[person.mask >= .20] = 255
        else:
            remove[person.mask >= .42] = 255
    remove[changes > 0] = 255
    remove[changes < 0] = 0
    if grow:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * abs(grow) + 1,) * 2)
        remove = (cv2.dilate if grow > 0 else cv2.erode)(remove, kernel)
    if feather:
        smooth = cv2.GaussianBlur(remove, (2 * feather + 1,) * 2, max(.5, feather * .5))
        remove = np.minimum(remove, smooth)  # feather inside the confirmed footprint
    if keep:
        protected = cv2.dilate(protected, np.ones((3, 3), np.uint8))
    remove[(protected != 0) | (changes < 0)] = 0
    return remove, protected


def _pinned_model_path(version):
    known = LAMA_FP32 if version == LAMA_FP32.version else LAMA_COMPACT
    manager = store() or ModelStore(Path(__file__).with_name('assets') / 'models')
    location = manager.location(known)
    name = known.files[0].name
    if location is not None:
        return location / name
    bundled = manager.assets if known.bundled else manager.assets / 'models' / known.family / known.version
    if any((folder / name).exists() for folder in (manager.directory(known), bundled)):
        raise RepairError(f'LaMa 權重未通過完整性檢查（{version}）。請在模型庫修復此版本。')
    raise RepairError(f'這筆修復需要 LaMa（{version}）。請在模型庫安裝此版本。')


def _cached_fill(region, mask, selection, progress):
    """Cache *only* selected output pixels, content-addressed by input, mask and model."""
    manager = store()
    path = None
    keep = mask > 0
    size = int(np.count_nonzero(keep)) * 6
    if manager and size <= 96 * 1024 * 1024:
        key = sha256(str(('tr23-r1', region.shape, selection.model, selection.seed)).encode())
        key.update(np.ascontiguousarray(region))
        key.update(np.ascontiguousarray(mask))
        path = manager.root.parent / 'repairs-v1' / (key.hexdigest() + '.rgb16')
        try:
            if path.stat().st_size == size + 32:
                with path.open('rb') as fp:
                    digest = fp.read(32)
                    raw = fp.read(size)
                    if len(raw) == size and sha256(raw).digest() == digest:
                        return np.frombuffer(raw, '<u2').reshape(-1, 3)
        except OSError:
            pass
    result = restore_region(region, mask, progress=progress,
                            required_model=_pinned_model_path(selection.model), seed=selection.seed)
    rgb = to_u16(result[keep])
    if path:
        temp = None
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            payload = np.ascontiguousarray(rgb.astype('<u2', copy=False))
            with NamedTemporaryFile(dir=path.parent, delete=False) as fp:
                temp = Path(fp.name)
                fp.write(sha256(payload).digest())
                fp.write(payload)
            os.replace(temp, path)
        except OSError:
            _LOG.warning('Could not persist this repair to the local cache.')
        finally:
            if temp:
                temp.unlink(missing_ok=True)
    return rgb


def _repair(region, alpha, stroke, neural, progress):
    """Blend native pixels in place. A coarse contextual pass guides large holes."""
    selection = stroke.selection
    keep = alpha > 0
    if keep.all() or not keep.any():
        return
    if selection.method == 'lama' and neural:
        repaired = _cached_fill(region, alpha, selection, progress)
    else:
        # Fast preview / local healing. The settled render will use pinned weights.
        repaired = to_u16(restore_region(region, alpha, neural=False)[keep])
    old = region[keep]
    weight = alpha[keep, None].astype(np.float32) * (stroke.strength / 255)
    region[keep] = np.rint(old + (repaired.astype(np.float32) - old) * weight).astype(np.uint16)


def _repair_tiles(image, alpha, stroke, neural, progress):
    """Process large masks in bounded native tiles with overlapping context.

    Produce a low-frequency guide for interiors with no clean 512px donor.
    Reconstruct edges at sensor resolution, fading residuals over tile margins.
    """
    h, w = alpha.shape
    if w * h <= 2_000_000 and max(w, h) <= 1920:
        _repair(image, alpha, stroke, neural, progress)
        return
    ratio = min(1., 1080 / max(w, h))
    small = (max(1, round(w * ratio)), max(1, round(h * ratio)))
    guide = cv2.resize(image, small, interpolation=cv2.INTER_AREA)
    coarse = cv2.resize(alpha, small, interpolation=cv2.INTER_AREA)
    # Composite opacity once, after reconstruction at native resolution.
    if np.any(coarse):
        _repair(guide, np.uint8(coarse > 0) * 255, replace(stroke, strength=1.), neural, progress)
    output = image.copy()
    boxes = []
    for y in range(0, h, 768):
        for x in range(0, w, 768):
            if np.any(alpha[y:y+768, x:x+768]):
                boxes.append((x, y))
    for number, (x, y) in enumerate(boxes):
        if progress:
            progress(number, len(boxes))
        y0, x0 = max(0, y-112), max(0, x-112)
        y1, x1 = min(h, y+880), min(w, x+880)
        block = image[y0:y1, x0:x1]
        local = alpha[y0:y1, x0:x1]
        v, u = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        low = cv2.remap(guide, (u+.5)*small[0]/w-.5, (v+.5)*small[1]/h-.5,
                        cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        # Include full-context details wherever enough surrounding donors exist.
        if np.count_nonzero(local) < local.size * .47:
            patch = block.copy()
            # Keep outer tile progress stable while allowing the caller to stop
            # between the model passes inside this tile.
            checkpoint = (lambda _done, _total: progress(number, len(boxes))) if progress else None
            _repair(patch, np.uint8(local > 0) * 255, replace(stroke, strength=1.), neural, checkpoint)
            dx = np.minimum(u-x if x else 80, x+767-u if x+768<w else 80)
            dy = np.minimum(v-y if y else 80, y+767-v if y+768<h else 80)
            blend = np.clip(np.minimum(dx, dy)/80, 0., 1.)[..., None]
            low = np.rint(low+(patch.astype(np.float32)-low)*blend).astype(np.uint16)
        # Write non-overlapping cores cut from overlapping context. Feather to
        # the common guide at each internal boundary for an exact handoff.
        inside = (local > 0) & (u >= x) & (u < x+768) & (v >= y) & (v < y+768)
        weight = local[inside, None].astype(np.float32) * (stroke.strength / 255)
        prior = block[inside]
        output[y0:y1, x0:x1][inside] = np.rint(
            prior + (low[inside].astype(np.float32)-prior)*weight).astype(np.uint16)
    if progress:
        progress(len(boxes), len(boxes))
    image[:] = output


def apply_selection(image, stroke, neural=True, progress=None):
    selection = stroke.selection
    if selection is None or stroke.strength <= 0:
        return
    h, w = image.shape[:2]
    # Nearest sampling keeps protected pixels strictly out of the support.
    alpha = cv2.resize(selection.mask(), (w, h), interpolation=cv2.INTER_NEAREST_EXACT)
    x, y, width, height = cv2.boundingRect(alpha)
    if not width:
        return
    if selection.method in ('lama', 'heal'):
        margin = max(32, min(224, max(width, height)//2 + selection.seed % 23))
        box = np.s_[max(y-margin, 0):min(y+height+margin, h),
                    max(x-margin, 0):min(x+width+margin, w)]
        _repair_tiles(image[box], alpha[box], stroke, neural, progress)
        return
    if selection.method == 'clone':
        if not stroke.points or stroke.source is None:
            return
        dx, dy = np.rint((np.array(stroke.source) - stroke.points[0]) * [w - 1, h - 1]).astype(int)
        source = image.copy()
    elif selection.method == 'blur':
        # Mask-normalised defocus avoids ghosting bright foreground into the background.
        ratio = min(1., LIMIT / max(w, h))
        size = max(1, round(w*ratio)), max(1, round(h*ratio))
        sample = as_float(cv2.resize(image, size, interpolation=cv2.INTER_AREA))
        a = cv2.resize(alpha, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255.
        sigma = max(1, min(size)/65)
        smooth = cv2.GaussianBlur(sample * a[..., None], (0, 0), sigma)
        donor = to_u16(smooth / np.maximum(.001, cv2.GaussianBlur(a, (0, 0), sigma)[..., None]))
        back = cv2.resize(donor, (w, h), interpolation=cv2.INTER_LINEAR)
    for row in range(y, y+height, 128):
        part = np.s_[row:min(y+height, row+128), x:x+width]
        target = image[part]
        strength = alpha[part].astype(np.float32) * (stroke.strength / 255)
        if selection.method == 'clone':
            xx = np.arange(x, x+width) + dx
            yy = np.arange(row, row+len(target)) + dy
            strength *= ((xx >= 0) & (xx < w))[None, :] & ((yy >= 0) & (yy < h))[:, None]
            donor = source[np.clip(yy, 0, h-1)[:, None], np.clip(xx, 0, w-1)[None, :]]
        elif selection.method == 'blur':
            donor = back[part]
        else:
            donor = np.array(selection.color, np.float32) * 257.
        target[:] = np.rint(target + (np.float32(donor)-target)*strength[..., None]).astype(np.uint16)


def write_cutout(path, pixels, mask, warp=None, backdrop=None, geometry=None, crop=None):
    """Export an independent 16-bit sRGB PNG. Refuse to replace any existing file. `geometry` and `crop` are the
    photo's own, applied as in every other export (until 2.8 the PNG had the whole, unturned frame); what a
    straightened picture leaves empty is background."""
    from .crop import crop_pixels
    from .exports import _publish, _png_chunk, _stage, SRGB_PROFILE
    from .geometry import apply_pixels
    h, w = pixels.shape[:2]
    if path.suffix.lower() != '.png':
        raise ValueError('PNG')
    alpha = cv2.resize(mask, (w, h), interpolation=cv2.INTER_LINEAR)
    if warp is not None:
        alpha = warp.apply(alpha)
    if geometry is not None:
        pixels, alpha = apply_pixels(pixels, geometry), apply_pixels(alpha, geometry, 255)
    if crop is not None:
        pixels, alpha = crop_pixels(pixels, crop), crop_pixels(alpha, crop)
    h, w = pixels.shape[:2]
    if backdrop is None:
        bgra = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGRA)
        bgra[..., 3] = np.uint16(255-alpha) * 257
        bgra[alpha == 255, :3] = 0
    else:
        bh, bw = backdrop.shape[:2]
        scale = min(bh / h, bw / w)
        cw, ch = max(1, round(w * scale)), max(1, round(h * scale))
        x0, y0 = (bw - cw)//2, (bh - ch)//2
        fitted = cv2.resize(backdrop[y0:y0+ch, x0:x0+cw], (w, h))
        bgra = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)
        for y in range(0, h, 128):
            a = alpha[y:y+128, :, None].astype(np.float32) / 255
            prior = bgra[y:y+128]
            donor = fitted[y:y+len(a), :, ::-1]
            prior[:] = np.rint(prior + (np.float32(donor)-prior)*a).astype(np.uint16)
    ok, encoded = cv2.imencode('.png', bgra, [cv2.IMWRITE_PNG_COMPRESSION, 4])
    if not ok:
        raise ValueError('PNG')
    with _stage(path.parent) as directory:
        target = directory / path.name
        data = memoryview(encoded).cast('B')
        with target.open('wb') as stream:
            stream.write(data[:33])
            stream.write(_png_chunk(b'iCCP', b'sRGB ICC\0\0' + zlib.compress(SRGB_PROFILE.tobytes())))
            stream.write(data[33:])
        _publish([target], path.parent)


def dust_candidates(source, limit=40):
    """Suggest small compact dark anomalies on smooth surroundings, never auto-apply."""
    h, w = source.shape[:2]
    gray = cv2.cvtColor(as_float(source), cv2.COLOR_RGB2GRAY)
    result = np.zeros((h, w), np.uint8)
    if min(h, w) < 24:
        return result, 0
    radius = max(4, round(min(h, w) * .006))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1,) * 2)
    residual = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(np.uint8(residual > .045))
    # Crowds of tiny high-contrast details are rarely sensor dust. Bound CPU
    # cost even on foliage and noise by visiting only plausible components.
    areas = stats[1:, cv2.CC_STAT_AREA]
    valid = np.flatnonzero((areas >= 3) & (areas <= 3*radius**2)) + 1
    valid = valid[np.argsort(areas[valid-1])[::-1]][:400]
    proposals = []
    for component in valid:
        x, y, dx, dy, area = stats[component]
        if (min(x, y, w-x-dx, h-y-dy) < 4 or max(dx, dy) > 2*min(dx, dy)
                or area < .48 * dx * dy):
            continue
        sub = np.s_[y-4:y+dy+4, x-4:x+dx+4]
        defect = np.uint8(labels[sub] == component)
        surround = gray[sub][cv2.dilate(defect, np.ones((5, 5), np.uint8)) == 0]
        if not len(surround) or float(np.std(surround)) > .028:
            continue
        contrast = float(surround.mean() - gray[sub][defect > 0].mean())
        if contrast >= .05:
            proposals.append((contrast, sub, defect))
    for _, sub, defect in sorted(proposals, key=lambda p: -p[0])[:limit]:
        result[sub] |= cv2.dilate(defect, np.ones((3, 3), np.uint8)) * 255
    return result, min(limit, len(proposals))


def select_at(source, point, *, gpu):
    """Run the selected subject model around a click and keep only its component."""
    from .ai_masks import subject_probability, _refine_edges
    h, w = source.shape[:2]
    x, y = np.rint(np.array(point) * [w-1, h-1]).astype(int)
    radius = max(72, round(min(w, h)*.31))
    x0, y0 = max(x-radius, 0), max(y-radius, 0)
    crop = source[y0:y+radius+1, x0:x+radius+1]
    probability, provider, model = subject_probability(crop, gpu=gpu)
    matte = _refine_edges(crop, probability, soft_edge=True)
    prob = cv2.resize(matte, crop.shape[1::-1])
    _, labels = cv2.connectedComponents(np.uint8(prob >= .42))
    hit = labels[y-y0, x-x0]
    result = np.zeros((h, w), np.uint8)
    if hit:
        chosen = np.uint8(labels == hit)
        if np.mean(chosen) <= .9:
            result[y0:y0+len(crop), x0:x0+crop.shape[1]] = chosen*255
    return result, model.version, provider
