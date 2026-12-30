"""臉部立體 (3.2): more form in a face, by light and shade alone. The owner saw the samples and wanted it (2026-12-30).

No pixel moves. Every pixel of the skin of a face gets an exposure (a factor on its linear light), so its hue stays:

1. Where: planes that catch light (forehead, bridge of the nose, cheekbones, chin) and planes in shade (temples, sides of the
   nose, below the cheekbones, along the jaw) are drawn on the face mesh, so they turn with the head, and only the triangles
   that face the camera are seen.
2. The light of this photo: the brightness of the skin at the points of the mesh against their normals (`light_of`). The side
   away from the light gets no highlight and the deeper shade, the side towards it the other way round; and what the photo's
   own light models is drawn a little further.
3. Limits: skin only (`match_region`, whose outline follows the photo's own edges), without eyes, brows, lips and nostrils;
   what is nearly white or nearly black is left alone; it fades out towards the outline of the face.

It is the opposite of AI 局部加亮／壓暗, which makes the skin even. Both retouching methods have it, the same. The map of a face is
found once for a photo, on the shared frame (`skin_steps._found`), and laid on the pixels at hand: preview, 100 % view and file
have the same light. The samples and how they were made: docs/studio/PORTRAIT-SAMPLES-3.2.md.
"""
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from . import match_region
from .color import as_float, smoothstep, srgb_to_linear
from .imaging import LUMA, scale_map
from .portrait_landmarks import _landmarker
from .portrait_v2 import face_topology as T
from .skin_steps import _found

LEAST = 40                      # px of the shared frame: a smaller face is left as it is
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


@dataclass(frozen=True, eq=False)
class Relief:
    """The exposure of one face, in stops at strength 100, on a grid laid over a window of the photo."""
    face: int                           # which of the analysis' faces
    box: tuple                          # the window in fractions of the frame: left, top, right, bottom
    stops: Image.Image


@dataclass(frozen=True, eq=False)
class Form:
    """What a photo has of it: the reliefs, and the outline of the skin they stay on."""
    reliefs: tuple = ()
    skin: object = None                 # match_region.Outline
    small: bool = False                 # there are faces, all of them too small


def _predict(image, center, angle, side):
    """(478 x 3 points in pixels of `image`, the nearer the smaller the third; how sure the model is)."""
    from .portrait_landmarks import SIDE
    turn = cv2.getRotationMatrix2D(tuple(map(float, center)), angle, SIDE / side)
    turn[:, 2] += SIDE / 2 - np.asarray(center, np.float64)
    net = _landmarker()
    net.setInput(np.ascontiguousarray(as_float(cv2.warpAffine(image, turn, (SIDE, SIDE), flags=cv2.INTER_LINEAR))[None]))
    points, sure = net.forward(('Identity', 'Identity_1'))
    points = points.reshape(478, 3).astype(np.float32)
    flat = cv2.transform(np.ascontiguousarray(points[None, :, :2]), cv2.invertAffineTransform(turn))[0]
    mesh = np.column_stack((flat, points[:, 2] * side / SIDE))
    sure = 1 / (1 + np.exp(-np.clip(float(sure.ravel()[0]), -60, 60)))
    return mesh, sure if np.isfinite(mesh).all() else 0.


def _fit(image, center, angle, side):
    """`_predict`, and once more on a window that follows the mesh, which tightens small and tilted faces."""
    mesh, sure = _predict(image, center, angle, side)
    if sure > .5:
        eyes, low, high = mesh[263, :2] - mesh[33, :2], mesh[:, :2].min(0), mesh[:, :2].max(0)
        again, better = _predict(image, (low + high) / 2, np.degrees(np.arctan2(eyes[1], eyes[0])), 1.5 * float(max(high - low)))
        if better >= sure - .05:
            return again, better
    return mesh, sure


def mesh_of(frame, face):
    """The mesh of one of `detect_faces`' faces in pixels of the frame, or None. The model sees 256 px: a larger face is
    reduced first, or its texture would make a pattern. In a profile the line through the two "eyes" is not its roll."""
    h, w = frame.shape[:2]
    x, y, wide, tall = face[:4] * (w, h, w, h)
    if min(wide, tall) < LEAST:
        return None
    x0, y0 = np.maximum(0, np.floor((x - wide, y - tall))).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil((x + 2 * wide, y + 2 * tall))).astype(int)
    scale = min(1., 400 / max(wide, tall))
    size = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
    part = np.ascontiguousarray(cv2.resize(frame[y0:y1, x0:x1], size, interpolation=cv2.INTER_AREA))
    unit = np.array((size[0] / (x1 - x0), size[1] / (y1 - y0)))
    middle = (np.array((x + .5 * wide, y + .47 * tall)) - (x0, y0)) * unit
    eyes = (face[6:8] - face[4:6]) * (w, h) * unit
    eyes = -eyes if eyes[0] < 0 else eyes
    side = 1.5 * max(wide * unit[0], tall * unit[1])
    mesh, sure = _fit(part, middle, float(np.degrees(np.arctan2(eyes[1], eyes[0]))), side)
    if sure < .5:
        mesh, sure = max((_fit(part, middle, roll, side) for roll in (0., -25., 25.)), key=lambda one: one[1])
    if sure < .5:
        return None
    return np.column_stack((mesh[:, :2] / unit + (x0, y0), mesh[:, 2] / unit[0])).astype(np.float64)


def _polygon(shape, points, origin, scale):
    mask = np.zeros(shape, np.uint8)
    cv2.fillPoly(mask, [np.round((np.asarray(points, np.float64) - origin) * scale * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    return mask.astype(np.float32) / 255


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


def _skin(frame, outline, x0, y0, x1, y1):
    """The share of the skin in the pixels of a window of the frame."""
    there, share = outline.rows(frame[y0:y1], frame.shape[:2], y0, y1), np.zeros((y1 - y0, x1 - x0), np.float32)
    if there:
        first, found = there
        left, right = max(x0, first), min(x1, first + found.shape[1])
        if left < right:
            share[:, left - x0:right - x0] = found[:, left - first:right - first]
    return share


def relief_of(frame, index, mesh, outline):
    """The Relief of a face, or None where too little of its skin is seen."""
    faces = triangles(mesh)
    _, wide = frontal(mesh)
    low, high = mesh[:, :2].min(0), mesh[:, :2].max(0)
    pad = .10 * float(max(high - low))
    h, w = frame.shape[:2]
    x0, y0 = np.maximum(0, np.floor(low - pad)).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil(high + pad)).astype(int)
    if min(x1 - x0, y1 - y0) < 8:
        return None
    scale = min(1., GRID / wide)
    size = max(8, round((x1 - x0) * scale)), max(8, round((y1 - y0) * scale))
    shape, unit = size[::-1], wide * scale
    normals = normals_of(mesh, faces)
    lit, dim = line_weight(mesh, wide, LIT), line_weight(mesh, wide, DIM)
    middle_line = np.abs(frontal(mesh)[0][:468, :1])                    # distance from the middle of the face, in widths
    values = np.column_stack((lit, dim, normals, middle_line))
    planes, seen = drawn(mesh, faces, values, (x0, y0), scale, shape)

    rgb = as_float(cv2.resize(frame[y0:y1, x0:x1], size, interpolation=cv2.INTER_AREA))
    own = cv2.resize(_skin(frame, outline, x0, y0, x1, y1), size, interpolation=cv2.INTER_AREA)
    keep_out = np.zeros(shape, np.float32)
    m2 = mesh[:, :2]
    for side in ('left', 'right'):
        for ring, grow in ((T.EYE[side], .030), (T.BROW[side], .012), (T.NOSTRIL[side], .008)):
            one = _polygon(shape, cv2.convexHull(np.float32(m2[list(ring)]))[:, 0], (x0, y0), scale)
            k = 2 * max(1, round(grow * unit)) + 1
            keep_out = np.maximum(keep_out, cv2.dilate(one, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))))
    lips = _polygon(shape, m2[list(T.LIPS_OUTER)], (x0, y0), scale)
    k = 2 * max(1, round(.012 * unit)) + 1
    keep_out = np.maximum(keep_out, cv2.dilate(lips, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))))

    # Tone of the skin without its texture, in stops, against the bright side of this face.
    tone = np.log2(np.maximum(srgb_to_linear(rgb) @ LUMA, np.float32(.0015)))
    known = own * seen * (1 - keep_out)
    if known.sum() < .06 * unit * unit:
        return None
    broad = spread(tone, known + 1e-3, .045 * unit)
    level = broad[known > .5]
    bright = float(np.quantile(level, .80))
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
    return Relief(index, (x0 / w, y0 / h, x1 / w, y1 / h), Image.fromarray(stops.astype(np.float32)))


def find(frame, analysis):
    """The Form of a photo."""
    if not len(analysis.faces):
        return Form()
    meshes, kept = [], []
    for index in sorted(range(len(analysis.faces)), key=lambda i: -analysis.faces[i][2] * analysis.faces[i][3]):
        mesh = mesh_of(frame, analysis.faces[index])
        if mesh is None:
            continue
        low, high = mesh[:, :2].min(0), mesh[:, :2].max(0)
        if all(np.linalg.norm((low + high - other) / 2) > .3 * size for other, size in kept):       # (two readings of one head)
            kept.append((low + high, float(max(high - low))))
            meshes.append((index, mesh))
    if not meshes:
        h, w = frame.shape[:2]
        return Form(small=max(min(face[2] * w, face[3] * h) for face in analysis.faces) < LEAST)
    outline = match_region.look(frame).outlines.get('skin')
    if outline is None:
        return Form()
    found = (relief_of(frame, index, mesh, outline) for index, mesh in meshes)
    return Form(tuple(relief for relief in found if relief is not None), outline)


# --- on the pixels -----------------------------------------------------------------------------------------------------

class Laid:
    """The exposure of 臉部立體 for the rows of a frame. `strengths`: {face: how much of it}, `own`: {face: (how much more or less,
    which pixels of the frame are that person's, a map of any size)} for persons with a number of their own."""

    def __init__(self, form, strengths, own=None):
        self.form, self.strengths, self.own = form, strengths, own or {}

    def rows(self, image, y, stop):
        """Stops for the rows y..stop of `image` (the photo before it is retouched), or None where there are none."""
        h, w = image.shape[:2]
        total = None
        for relief in self.form.reliefs:
            much, more = self.strengths.get(relief.face, 0.), self.own.get(relief.face)
            if not much and more is None:
                continue
            left, top, right, bottom = (side * size for side, size in zip(relief.box, (w, h, w, h)))
            # (whole pixels inside the window; beyond them the map has run out)
            x0, x1 = int(np.ceil(left - 1e-6)), int(np.floor(right + 1e-6))
            y0, y1 = max(y, int(np.ceil(top - 1e-6))), min(stop, int(np.floor(bottom + 1e-6)))
            if x0 >= x1 or y0 >= y1:
                continue
            grid = relief.stops
            across, down = grid.width / (right - left), grid.height / (bottom - top)
            window = (max(0., (x0 - left) * across), max(0., (y0 - top) * down),
                      min(grid.width, (x1 - left) * across), min(grid.height, (y1 - top) * down))
            stops = np.asarray(grid.resize((x1 - x0, y1 - y0), Image.Resampling.BILINEAR, box=window))
            if more is not None:
                much = much + more[0] * scale_map(more[1], (h, w), y0, y1, slice(x0, x1))
            if total is None:
                total = np.zeros((stop - y, w), np.float32)
            total[y0 - y:y1 - y, x0:x1] += stops * much
        there = None if total is None else self.form.skin.rows(image[y:stop], (h, w), y, stop)
        if there is None:
            return None
        first, share = there
        out = np.zeros_like(total)
        out[:, first:first + share.shape[1]] = total[:, first:first + share.shape[1]] * share
        return out


def laid(image, cfg, analysis):
    """The Laid of a photo with these settings, or None: nothing to do."""
    from . import one_person
    if not cfg.face_form and not any(name == 'face_form' for _, own in cfg.people for name, _ in own):
        return None
    form = _found(analysis, 'face_form', image, find)
    if not form.reliefs:
        return None
    own = {}
    amounts = one_person.Amounts(cfg, analysis, (1, 1), image)
    for number, his in amounts.own.items():
        if his.face_form != cfg.face_form and amounts.people.persons[number].face is not None:
            own[amounts.people.persons[number].face] = (his.face_form - cfg.face_form,
                                                         Image.fromarray(amounts.people.share(number, amounts.people.labels.shape)))
    return Laid(form, {relief.face: cfg.face_form for relief in form.reliefs}, own)


def note(analysis):
    """Why 臉部立體 does nothing on the photo: a sentence for the panel, or ''."""
    held = analysis.found.get('face_form')
    if held is None or held[1].reliefs:
        return ''
    if held[1].small:
        return '臉在照片裡太小，臉部立體不會作用。'
    return '沒有找到可以加強的臉（背面、面具、整臉彩繪，或露出的皮膚太少），臉部立體不會作用。'
