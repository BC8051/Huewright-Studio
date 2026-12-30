"""Sample only, not part of the program: 臉部立體, more form in a face by light and shade alone.

    python benchmarks/portrait_samples/relief.py PHOTO [PHOTO ...] --out FOLDER [--strength 50 100] [--sheet]

No pixel moves. Every pixel of the skin of a face gets an exposure (a factor on its linear light), so its hue stays. The
exposure is a smooth map drawn on the face mesh (`face_mesh_v2.onnx`, in the repository, Apache-2.0):

1. Where: planes that catch light (forehead, bridge of the nose, cheekbones, chin) and planes in shade (temples, sides of
   the nose, below the cheekbones, along the jaw) are drawn in the space of the mesh, so they turn with the head, and only
   the triangles that face the camera are seen.
2. The light of this photo: the brightness of the skin at the points of the mesh against their normals (`light_of`). The
   side away from the light gets no highlight and the deeper shade; the side towards it the other way round; and what the
   photo's own light models is drawn a little further.
3. Limits: skin only (`match_region`, the outline follows the photo's own edges), without eyes, brows, lips and nostrils;
   what is nearly white or nearly black is left alone; it fades out towards the outline of the face."""
import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path

import cv2
import numpy as np

from common import (FINDING, as_float, cut, lab, meshes, polygon, read, resize_photo, save, sheet, srgb_to_linear, to_u16)
from tone_relay import match_region
from tone_relay.color import channel_max, exposure_luminance, linear_to_srgb, smoothstep
from tone_relay.imaging import LUMA
from tone_relay.portrait_v2 import face_topology as T

LIGHT, SHADE = .44, .82         # stops at strength 100 where a plane is fully drawn
FORM = .22                      # how much further the photo's own modelling is taken, of its size in stops
GRID = 420                      # px across the face on which the map is drawn
# Lines on the mesh: (points, reach as a share of the width of the face, weight at each point or one for all)
LIT = (((151, 9), .110, .80), ((108, 151, 337), .090, .50),                                     # forehead
       ((168, 6, 197, 195, 5), .032, 1.), ((4,), .036, .7),                                     # bridge, tip
       ((116, 117, 118, 119), .055, (.8, 1., .9, .5)), ((345, 346, 347, 348), .055, (.8, 1., .9, .5)),   # cheekbones
       ((50, 101), .055, (.6, .5)), ((280, 330), .055, (.6, .5)),
       ((199,), .060, .80))                                                                     # chin
DIM = (((54, 21, 162), .080, .85), ((284, 251, 389), .080, .85),                                # temples
       ((234, 93, 177, 147, 187), .070, (.7, .95, .9, .65, .25)),                               # under the cheekbones
       ((454, 323, 401, 376, 411), .070, (.7, .95, .9, .65, .25)),
       ((132, 58, 172, 136, 150), .068, .85), ((361, 288, 397, 365, 379), .068, .85),           # jaw
       ((149, 176, 148, 152, 377, 400, 378), .034, .45),
       ((245, 188, 174, 236, 198), .022, (.7, .9, .9, .7, .5)),                                 # sides of the nose
       ((465, 412, 399, 456, 420), .022, (.7, .9, .9, .7, .5)),
       ((103, 67, 10, 297, 332), .050, .40), ((18,), .040, .35))                                # hairline, under the lip


@dataclass(eq=False)
class Relief:
    """The exposure of one face, in stops at strength 100, on a grid laid over a window of the photo."""
    box: tuple
    stops: np.ndarray
    light: np.ndarray                   # stops of brightness per unit normal: x right, y down, z towards the camera
    note: str = ''
    parts: dict = field(default_factory=dict)


def frontal(mesh):
    """The mesh turned to face the camera, one unit wide: only for joining its points to triangles."""
    across = mesh[454] - mesh[234]
    wide = float(np.linalg.norm(across))
    x = across / wide
    down = mesh[152] - mesh[10]
    y = down - (down @ x) * x
    y /= np.linalg.norm(y)
    centre = mesh[:468].mean(axis=0)
    return np.stack(((mesh - centre) @ x, (mesh - centre) @ y), axis=1) / wide, wide


def triangles(mesh):
    flat, _ = frontal(mesh)
    flat = flat[:468]
    low = flat.min(0) - .1
    points = ((flat - low) * 1000).astype(np.float32)
    plane = cv2.Subdiv2D((0, 0, int(points[:, 0].max()) + 200, int(points[:, 1].max()) + 200))
    keys = {}
    for i, point in enumerate(points):
        where = plane.insert((float(point[0]), float(point[1])))
        keys[where] = i
    corners = plane.getTriangleList().reshape(-1, 3, 2)
    distance = lambda p: np.argmin(((points - p) ** 2).sum(1))                                     # noqa: E731
    out = []
    span = points.max(0)
    for triangle in corners:
        if (triangle < 0).any() or (triangle > span + 1).any():
            continue
        a, b, c = (int(distance(p)) for p in triangle)
        if len({a, b, c}) == 3 and np.ptp(flat[[a, b, c]], axis=0).max() < .25:
            u, v = flat[b] - flat[a], flat[c] - flat[a]
            out.append((a, b, c) if u[0] * v[1] - u[1] * v[0] > 0 else (a, c, b))
    return np.array(out, np.int32)


def normals_of(mesh, faces):
    """Unit normals of the points, towards the camera positive in z."""
    points = mesh[:468] * (1, 1, -1)
    a, b, c = (points[faces[:, i]] for i in range(3))
    across = np.cross(b - a, c - a)
    normals = np.zeros((468, 3))
    for i in range(3):
        np.add.at(normals, faces[:, i], across)
    # The mesh is fine around the eyes, the nose and the mouth: what light does to a face is told by larger forms.
    _, wide = frontal(mesh)
    apart = np.linalg.norm(points[:, None] - points[None], axis=-1) / wide
    normals = np.exp(-np.square(apart / .055)) @ (normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-9))
    return normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-9)


def line_weight(mesh, wide, lines):
    """How far each point of the mesh lies in planes drawn as lines on it (0..1)."""
    points = mesh[:468]
    out = np.zeros(468)
    for indexes, reach, weight in lines:
        chain = mesh[list(indexes)]
        weight = np.broadcast_to(np.asarray(weight, np.float64), len(chain))
        for i in range(max(1, len(chain) - 1)):
            a, b = chain[i], chain[min(i + 1, len(chain) - 1)]
            along = b - a
            t = np.clip((points - a) @ along / max(float(along @ along), 1e-9), 0, 1)
            near = np.linalg.norm(points - a - t[:, None] * along, axis=1)
            own = weight[i] + t * (weight[min(i + 1, len(chain) - 1)] - weight[i])
            out = np.maximum(out, own * np.exp(-np.square(near / (reach * wide)) * .8))
    return out


def drawn(mesh, faces, values, origin, scale, shape):
    """Values at the points of the mesh, drawn as the camera sees them: the nearest triangle wins; (planes, seen)."""
    points = (mesh[:468, :2] - origin) * scale
    depth = np.full(shape, np.inf, np.float32)
    out = np.zeros((*shape, values.shape[1]), np.float32)
    seen = np.zeros(shape, np.float32)
    for a, b, c in faces:
        p, q, r = points[a], points[b], points[c]
        area = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        if area <= 1e-3:                                                # turned away from the camera
            continue
        x0, y0 = np.maximum(0, np.floor(np.minimum(np.minimum(p, q), r))).astype(int)
        x1, y1 = np.minimum((shape[1] - 1, shape[0] - 1), np.ceil(np.maximum(np.maximum(p, q), r))).astype(int)
        if x0 > x1 or y0 > y1:
            continue
        ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1]
        u = ((xs - p[0]) * (r[1] - p[1]) - (ys - p[1]) * (r[0] - p[0])) / area
        v = ((q[0] - p[0]) * (ys - p[1]) - (q[1] - p[1]) * (xs - p[0])) / area
        inside = (u >= -.02) & (v >= -.02) & (u + v <= 1.02)
        z = mesh[a, 2] + u * (mesh[b, 2] - mesh[a, 2]) + v * (mesh[c, 2] - mesh[a, 2])
        window = depth[y0:y1 + 1, x0:x1 + 1]
        inside &= z < window
        window[inside] = z[inside]
        value = values[a] + u[..., None] * (values[b] - values[a]) + v[..., None] * (values[c] - values[a])
        out[y0:y1 + 1, x0:x1 + 1][inside] = value[inside]
        seen[y0:y1 + 1, x0:x1 + 1][inside] = 1
    return out, seen


def spread(values, weight, sigma):
    total = cv2.GaussianBlur(weight, (0, 0), sigma)
    top = cv2.GaussianBlur(values * (weight if values.ndim == 2 else weight[..., None]), (0, 0), sigma)
    return top / np.maximum(total if values.ndim == 2 else total[..., None], 1e-4)


def light_of(normals, tone, weight):
    """Stops of brightness that the light of the photo gives per unit of the normal: a plane through (normal, tone),
    fitted twice, the second time without what lies far off it (a cast shadow, a gloss, make-up)."""
    chosen = weight > .4
    if chosen.sum() < 40:
        return np.zeros(3), 0.
    a = np.column_stack((normals[chosen], np.ones(chosen.sum())))
    b, w = tone[chosen], weight[chosen]
    keep = np.ones(len(b))
    for _ in range(4):
        m = a * (w * keep)[:, None]
        solved = np.linalg.solve(m.T @ a + np.diag((2., 2., 6., 1e-6)), m.T @ b)
        off = b - a @ solved
        spread_ = 1.4826 * np.median(np.abs(off)) + .03
        keep = 1 / (1 + np.square(off / (2 * spread_)))
    explained = 1 - np.average(np.square(off), weights=w) / max(np.average(np.square(b - np.average(b, weights=w)), weights=w), 1e-6)
    size = np.linalg.norm(solved[:2])
    return solved[:3] * min(1., 2.2 / max(size, 1e-6)), float(np.clip(explained, 0, 1))


def relief_of(image, face, skin):
    """`skin(x0, y0, x1, y1, size)`: the share of the skin in a window of the photo."""
    mesh = face.mesh.astype(np.float64)
    faces = triangles(mesh)
    _, wide = frontal(mesh)
    pad = .10 * face.size
    h, w = image.shape[:2]
    x0, y0 = np.maximum(0, np.floor(face.box[:2] - pad)).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil(face.box[2:] + pad)).astype(int)
    scale = min(1., GRID / wide)
    size = max(8, round((x1 - x0) * scale)), max(8, round((y1 - y0) * scale))
    shape, unit = size[::-1], wide * scale
    normals = normals_of(mesh, faces)
    lit, dim = line_weight(mesh, wide, LIT), line_weight(mesh, wide, DIM)
    middle_line = np.abs(frontal(mesh)[0][:468, :1])                    # distance from the middle of the face, in widths
    values = np.column_stack((lit, dim, normals, middle_line))
    planes, seen = drawn(mesh, faces, values, (x0, y0), scale, shape)

    rgb = as_float(cv2.resize(image[y0:y1, x0:x1], size, interpolation=cv2.INTER_AREA))
    own = skin(x0, y0, x1, y1, size)
    keep_out = np.zeros(shape, np.float32)
    m2 = mesh[:, :2]
    for side in ('left', 'right'):
        for ring, grow in ((T.EYE[side], .030), (T.BROW[side], .012), (T.NOSTRIL[side], .008)):
            one = polygon(shape, cv2.convexHull(np.float32(m2[list(ring)]))[:, 0], (x0, y0), scale)
            k = 2 * max(1, round(grow * unit)) + 1
            keep_out = np.maximum(keep_out, cv2.dilate(one, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))))
    lips = polygon(shape, m2[list(T.LIPS_OUTER)], (x0, y0), scale)
    k = 2 * max(1, round(.012 * unit)) + 1
    keep_out = np.maximum(keep_out, cv2.dilate(lips, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))))

    # Tone of the skin without its texture, in stops, against the bright side of this face.
    tone = np.log2(np.maximum(srgb_to_linear(rgb) @ LUMA, np.float32(.0015)))
    known = own * seen * (1 - keep_out)
    if known.sum() < .06 * unit * unit:
        return Relief((x0, y0, x1, y1), np.zeros(shape, np.float32), np.zeros(3), '看得到的皮膚太少')
    broad = spread(tone, known + 1e-3, .045 * unit)
    level = broad[known > .5]
    bright = float(np.quantile(level, .80))
    middle = float(np.median(level))
    at = np.clip(((m2[:468] - (x0, y0)) * scale).round().astype(int), 0, np.array(size) - 1)
    weight = known[at[:, 1], at[:, 0]] * (normals[:, 2] > .15)
    light, sure = light_of(normals, broad[at[:, 1], at[:, 0]], weight)

    # Where the light comes from, across the face: -1 a plane turned away from it .. 1 towards it.
    n = planes[..., 2:5]
    side = float(np.hypot(*light[:2]))
    lean = np.tanh((n[..., 0] * light[0] + n[..., 1] * min(light[1], 0.)) / .35)
    flat = 1 - smoothstep(.25, .9, side)                                # frontal light: all planes alike
    catches = smoothstep(-1.15, -.20, broad - bright)                   # (no highlight on the dark side)
    white = 1 - smoothstep(.80, .95, spread(rgb.max(axis=-1), known + 1e-3, .02 * unit))
    not_black = smoothstep(-3.4, -1.4, broad - bright) * smoothstep(-8.5, -6.5, broad)
    high = planes[..., 0] * catches * white * (.80 + .20 * np.clip(lean, -1, 1) * (1 - flat))
    low = planes[..., 1] * not_black * (.72 - .28 * lean * (1 - flat))
    form = FORM * ((n[..., 0] * light[0] + n[..., 1] * light[1]) - np.median((normals[weight > .4, :2] @ light[:2])))
    form = np.where(form > 0, .12 * np.tanh(form / .12) * catches * white, .24 * np.tanh(form / .24) * not_black) * sure
    up, down = LIGHT * high, form - SHADE * low
    # Towards the outline of the face the map runs out, or its edge would be a line.
    solid = cv2.morphologyEx(seen, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    border = np.pad(np.uint8(solid > .5), 1)
    if x0 == 0: border[:, 0] = border[:, 1]                                                         # noqa: E701
    if y0 == 0: border[0] = border[1]                                                               # noqa: E701
    if x1 == w: border[:, -1] = border[:, -2]                                                       # noqa: E701
    if y1 == h: border[-1] = border[-2]                                                             # noqa: E701
    inside = cv2.distanceTransform(border, cv2.DIST_L2, 5)[1:-1, 1:-1] / unit
    up = spread(up, solid, .018 * unit) * smoothstep(0., .085, inside)
    fine = np.exp(-np.square(planes[..., 5] / .16))                     # (the narrow shade beside the nose stays narrow)
    down = (spread(down, solid, .034 * unit) * (1 - fine) + spread(down, solid, .016 * unit) * fine) * smoothstep(0., .045, inside)
    stops = up + down
    stops *= 1 - cv2.GaussianBlur(keep_out, (0, 0), .016 * unit)
    return Relief((int(x0), int(y0), int(x1), int(y1)), stops.astype(np.float32), light,
                  '', dict(sure=sure, bright=bright, middle=middle, unit=unit / scale, seen=solid, own=own,
                       rings=[m2[list(r)] for r in (T.EYE['left'], T.EYE['right'], T.LIPS_OUTER)]))


def skin_reader(image):
    """The share of the skin in any window, from the program's own outline of the skin (`match_region.look`)."""
    small = resize_photo(image, FINDING)
    parts = match_region.look(small)
    outline = parts.outlines.get('skin')
    shape = image.shape[:2]

    def rows(y, stop):
        found = outline and outline.rows(image[y:stop], shape, y, stop)
        line = np.zeros((stop - y, shape[1]), np.float32)
        if found:
            line[:, found[0]:found[0] + found[1].shape[1]] = found[1]
        return line

    def window(x0, y0, x1, y1, size):
        return cv2.resize(rows(y0, y1)[:, x0:x1], size, interpolation=cv2.INTER_AREA)
    window.rows = rows
    return window


def find(image):
    skin = skin_reader(image)
    return [relief_of(image, face, skin) for face in meshes(image, least=60)], skin


def apply(image, reliefs, skin, strength):
    """The photo with `strength` (0..1) of the reliefs; also the exposure of each pixel in stops."""
    h, w = image.shape[:2]
    total = np.zeros((h, w), np.float32)
    for one in reliefs:
        x0, y0, x1, y1 = one.box
        total[y0:y1, x0:x1] += cv2.resize(one.stops, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
    out = image.copy()
    for y in range(0, h, 256):
        stop = min(h, y + 256)
        if not np.any(total[y:stop]):
            continue
        total[y:stop] *= skin.rows(y, stop) * strength
        active = np.abs(total[y:stop]) > 1e-4
        linear = srgb_to_linear(as_float(image[y:stop][active]))
        peak = channel_max(linear)
        gain = np.exp2(total[y:stop][active])
        factor = np.divide(exposure_luminance(peak, gain), peak, out=gain.copy(), where=peak > 1e-7)
        rows = out[y:stop]
        rows[active] = to_u16(linear_to_srgb(linear * factor[..., None]))
        out[y:stop] = rows
    return out, total


def numbers(image, out, reliefs):
    """What the result changes: outside the faces, in eyes and lips, in hue, and at most."""
    zone, kept = np.zeros(image.shape[:2], bool), np.zeros(image.shape[:2], bool)
    for one in reliefs:
        x0, y0, x1, y1 = one.box
        if 'seen' in one.parts:
            zone[y0:y1, x0:x1] |= cv2.resize(one.parts['seen'], (x1 - x0, y1 - y0)) > 0
        for ring in one.parts.get('rings', ()):
            kept[y0:y1, x0:x1] |= polygon((y1 - y0, x1 - x0), ring, (x0, y0)) > .5
    moved = np.any(image != out, axis=-1)
    a, b = lab(image), lab(out)
    chosen = moved & (np.hypot(a[..., 1], a[..., 2]) > .02)
    turn = np.degrees(np.arctan2(b[..., 2], b[..., 1]) - np.arctan2(a[..., 2], a[..., 1]))[chosen]
    turn = np.abs((turn + 180) % 360 - 180)
    luma = [np.maximum(srgb_to_linear(as_float(v)) @ LUMA, 1e-4) for v in (image, out)]
    ratio = np.log2(luma[1] / luma[0])
    ev = ratio[moved] if moved.any() else np.zeros(1)
    chroma = (np.hypot(b[..., 1], b[..., 2]) / np.maximum(np.hypot(a[..., 1], a[..., 2]), 1e-4) - 1)[chosen]
    return {'changed_outside_faces_px': int(np.count_nonzero(moved & ~zone)),
            'changed_px': int(moved.sum()),
            'eyes_lips_ev_max': round(float(np.abs(ratio[kept]).max()), 3) if kept.any() else 0.,
            'hue_shift_deg_median': round(float(np.median(turn)), 3) if len(turn) else 0.,
            'hue_shift_deg_p99': round(float(np.quantile(turn, .99)), 3) if len(turn) else 0.,
            'chroma_change_pct_median': round(100 * float(np.median(chroma)), 2) if len(chroma) else 0.,
            'ev_max': round(float(np.quantile(ev, .9995)), 3), 'ev_min': round(float(np.quantile(ev, .0005)), 3),
            'light': [[round(float(v), 2) for v in one.light] for one in reliefs],
            'notes': [one.note for one in reliefs if one.note]}


def change_picture(stops, limit=.7):
    """Exposure as a picture: orange brighter, blue darker, black unchanged; `limit` stops are full colour."""
    v = np.clip(stops / limit, -1, 1)[..., None]
    up, down = np.float32((1., .62, .12)), np.float32((.16, .50, 1.))
    return np.uint8(np.clip(np.where(v > 0, v * up, -v * down), 0, 1) * 255 + .5)


def view(image, reliefs, index=None, wide=.66):
    """The window of a sheet: around one face, or around all of them."""
    boxes = np.array([one.box for one in (reliefs if index is None else reliefs[index:index + 1])], np.float64)
    lo, hi = boxes[:, :2].min(0), boxes[:, 2:].max(0)
    middle, half = (lo + hi) / 2, wide * (hi - lo).max()
    half = min(half, max(image.shape[:2]) / 2)
    limit = np.array(image.shape[1::-1], np.float64)
    reach = np.minimum((half, half), limit / 2)                         # (the window stays within the photo)
    middle = np.clip(middle, reach, limit - reach)
    return (*(middle - reach), *(middle + reach))


def compared(image, reliefs, skin, title, notes=(), index=None, width=2000, wide=.66):
    """原圖, 強度 50, 強度 100 and the change, side by side on one labelled sheet; and the numbers."""
    half, _ = apply(image, reliefs, skin, .5)
    full, stops = apply(image, reliefs, skin, 1.)
    window = view(image, reliefs, index, wide)
    size = 1000, round(1000 * (window[3] - window[1]) / (window[2] - window[0]))
    show = [cut(picture, window, size) for picture in (image, half, full, change_picture(stops))]
    said = numbers(image, full, reliefs)
    return sheet([list(zip(show[:2], ('原圖', '強度 50'))),
                  list(zip(show[2:], ('強度 100', '變化（強度 100，放大顯示；橘＝加亮，藍＝壓暗，全亮＝0.7 EV）')))],
                 title, notes, width), said, show


def main():
    ask = argparse.ArgumentParser(description='臉部立體 sample')
    ask.add_argument('--sheet', action='store_true', help='另外存一張對照圖')
    ask.add_argument('photos', nargs='+')
    ask.add_argument('--out', default='relief-samples')
    ask.add_argument('--strength', type=float, nargs='*', default=[50, 100])
    given = ask.parse_args()
    for path in given.photos:
        image = read(path)
        reliefs, skin = find(image)
        if not reliefs:
            print(f'{Path(path).name}: 找不到夠大的臉（至少 60 px）')
            continue
        name = Path(path).stem
        for strength in given.strength:
            out, _ = apply(image, reliefs, skin, strength / 100)
            save(Path(given.out) / f'{name}_立體{strength:.0f}.jpg', out, 95)
        if given.sheet:
            save(Path(given.out) / f'{name}_對照.jpg', compared(image, reliefs, skin, name)[0])
        print(name, json.dumps(numbers(image, out, reliefs), ensure_ascii=False))


if __name__ == '__main__':
    main()
