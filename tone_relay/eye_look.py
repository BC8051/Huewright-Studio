"""眼影、眼線、睫毛、虹膜顏色 (3.2): make-up for the eyes, drawn by the shape of each eye. No pixel moves.

(眼妝, `Retouch.eye_makeup`, is another and older slider: a faint tint in two ellipses, the same for every photo. It stays.)

Where: `find` looks once, on the shared frame (`skin_steps._found`), for every eye that is seen: its two corners, the line of the
upper lashes, the lower lid, the brow, the iris. The face mesh knows them to about a tenth of an eye; the line of the lashes is
then sought in the picture itself, from corner to corner (`_lash_line`). All of it is kept in units of the eye, its length being 1:
a line is as thick as fits the eye, whatever the size of the photo, and preview, 100 % view and file have the same.

On what: skin, and nothing that lies on it or beside it. The network says where hair and background are. What is thinner than half
an eye and does not look like the skin round it - a strand of hair, the rim of a pair of glasses, a jewel, the brow - is told from
the pixels at hand (`_bare`). The eye itself lies under the line of the lashes: no shadow, no liner goes there.

How it looks: powder takes the colour of the skin to its own and leaves what makes the skin a surface: every pixel keeps its ratio to
the skin around it, and what is burnt out stays so. Ink covers. The iris gets another hue and, when it is dark, more light, as with
a lens; its pattern, the pupil and the reflections stay.
"""
from dataclasses import dataclass
from weakref import ref

import cv2
import numpy as np

from .color import as_float, lab_to_linear, linear_to_lab, linear_to_srgb, smoothstep, srgb_to_linear, to_u16
from .eye_veins import iris_of
from .portrait_landmarks import EYE_OPENINGS, face_axes
from .portrait_segments import at_shape
from .skin_steps import _FINDING, IRIS, _found

BROWS = ((46, 53, 52, 65, 55), (276, 283, 282, 295, 285))       # the lower edge, from the outer end to the inner
CLEAR = .17             # stops from the lid down to the lashes, in the middle of all places: with less nobody knows where the lashes are
# The settings in `Retouch`, all numbers 0..1. Strengths, and what a strength has beside it (a colour is one number, `packed`; the
# eye on the left of an upright face, or on the right, can be left out).
AMOUNTS = ('eye_shadow', 'eye_liner', 'eye_lashes', 'iris_tint')
CHOICES = ('eye_shadow_colour', 'eye_shadow_size', 'eye_liner_length', 'iris_colour', 'eye_left_off', 'eye_right_off')
NAMES = AMOUNTS + CHOICES
LEAST = 9.              # px of an eye's length on the shared frame: a smaller one is left alone
CLOSED = .11            # area of the opening by its length squared: below it is shut, as for 眼白血絲
X = np.linspace(-.75, 1.05, 73)         # where the curves are known: the inner corner is at -.5, the outer at .5
FLOOR = .004            # of linear light, under the logarithms
BESIDE = .9             # stops: how much darker than the white the lighter half of an iris is
BLURRED = .050         # of the eye's length: the sigma of the lashes' edge from which a face is out of focus, and gets nothing drawn on it
SHADE, INK = .85, .93   # how much of the skin's colour powder replaces at 100, and ink


@dataclass(frozen=True, eq=False)
class Eye:
    """One eye. Points in fractions of the frame, curves in units of the eye: x from the inner corner (-.5) to the outer (.5), y down
    the face."""
    face: int               # which of the analysis' faces
    side: int               # 0: on the left of an upright face as the developed frame shows it, 1: on the right
    inner: tuple
    outer: tuple
    down: tuple             # unit vector, in pixels
    upper: np.ndarray       # y of the lashes' line at X
    lower: np.ndarray
    brow: np.ndarray
    iris: tuple | None      # (x, y, radius), None: not to be seen
    closed: bool


@dataclass(frozen=True, eq=False)
class Eyes:
    eyes: tuple = ()
    why: str = ''           # why there is none: 'small', 'covered', 'none'


# --- finding -------------------------------------------------------------------------------------------------------------

def _grid(size, x0, x1, y0, y1):
    """(x, y) of the pixels of a window in units of the eye, `size` pixels to a unit."""
    x = x0 + (np.arange(round((x1 - x0) * size)) + .5) / size
    y = y0 + (np.arange(round((y1 - y0) * size)) + .5) / size
    return np.meshgrid(x.astype(np.float32), y.astype(np.float32))


def _lash_line(tone, size, x0, y0, model, closed):
    """The model's curve moved to where the lashes begin in the picture. `tone`: log2 brightness in a window that begins at
    (x0, y0). From corner to corner the way with the clearest step from light skin to something dark under it, not far from the
    model and without jumps; of a shut eye the darkest line."""
    columns = np.linspace(-.44, .46, 19)
    away = np.arange(-15, 16) * .01
    soft = cv2.GaussianBlur(tone, (0, 0), .012 * size)

    def at(x, y):
        return cv2.remap(soft, np.float32((x - x0) * size - .5), np.float32((y - y0) * size - .5), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    y = np.interp(columns, X, model)[:, None] + away[None]
    x = np.broadcast_to(columns[:, None], y.shape)
    over = np.mean([at(x, y - d) for d in (.02, .035, .05, .065)], axis=0)
    under = np.mean([at(x, y + d) for d in (.0, .012, .025, .035)], axis=0)
    score = np.clip(over - under, 0, 1.3)
    if closed:
        beyond = np.mean([at(x, y + d) for d in (.06, .075, .09)], axis=0)
        score = np.minimum(score, np.clip(beyond - under, 0, 1.3) + .35)
    clear = score
    score = score - 14. * away[None] ** 2
    total, came = score[0].copy(), []
    jump = 260. * (away[:, None] - away[None]) ** 2
    for row in score[1:]:
        way = total[None] - jump
        came.append(way.argmax(axis=1))
        total = row + way.max(axis=1)
    path = [int(total.argmax())]
    for back in reversed(came):
        path.append(int(back[path[-1]]))
    path = path[::-1]
    shift = away[path]
    clear = np.quantile(clear[np.arange(len(path)), path], (.35, .5, .65, .8))
    clear = float(clear[1])
    shift = np.convolve(np.pad(shift, 2, mode='edge'), (.1, .2, .4, .2, .1), mode='valid')
    return model + np.interp(X, columns, shift), clear


def _curve(points, fall):
    """y at X through points of the mesh (x rising); beyond the ends it goes on with slope `fall` (inner, outer)."""
    x, y = points[:, 0], points[:, 1]
    order = np.argsort(x)
    x, y = x[order], y[order]
    found = np.interp(X, x, y)
    found = np.where(X < x[0], y[0] - (X - x[0]) * -fall[0], np.where(X > x[-1], y[-1] + (X - x[-1]) * fall[1], found))
    return np.convolve(np.pad(found, 3, mode='edge'), np.array((1, 3, 6, 7, 6, 3, 1)) / 27, mode='valid')


def _darker(tone, size, x0, y0, centre, radius, upper, lower):
    """Whether there is an iris in this circle: darker than what is seen of the eye beside it, and on both sides of its middle: a
    circle that lies half on the white is no place for a colour."""
    turn = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    values, halves = [], []
    for reaches in ((.55, .70, .82), (1.18, 1.32, 1.5)):
        x, y = (np.concatenate([centre[k] + r * radius * f(turn) for r in reaches]) for k, f in ((0, np.cos), (1, np.sin)))
        open_ = (y > np.interp(x, X, upper) + .05) & (y < np.interp(x, X, lower) - .02) & (np.abs(x) < .46)
        level = cv2.remap(tone, np.float32((x - x0) * size - .5)[None], np.float32((y - y0) * size - .5)[None], cv2.INTER_LINEAR)[0]
        values.append(level[open_])
        sides = [open_ & (side > .35) for side in (np.tile(np.cos(turn), 3), np.tile(-np.cos(turn), 3))]
        halves.append([float(np.median(level[side])) for side in sides if side.sum() >= 4])
    if len(values[0]) < 12:
        return False
    if len(values[1]) >= 6 and np.median(values[0]) > np.median(values[1]) - .12:
        return False
    return not (halves[0] and halves[1]) or max(halves[0]) < max(halves[1]) - BESIDE


def _blur(tone, size, x0, y0, upper):
    """The sigma of the edge from the lid to the lashes, in the middle of all places, in units of the eye."""
    level = cv2.GaussianBlur(np.exp2(tone), (0, 0), .012 * size)
    steps = np.linspace(-.16, .16, 65)
    x = np.linspace(-.35, .40, 31)[:, None]
    y = np.interp(x[:, 0], X, upper)[:, None] + steps[None]
    level = cv2.remap(level, np.float32((x + 0 * y - x0) * size - .5), np.float32((y - y0) * size - .5), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    fall = -np.diff(level, axis=1).min(axis=1) / (steps[1] - steps[0])
    return float(np.median((level.max(axis=1) - level.min(axis=1)) / np.maximum(2.507 * fall, 1e-6)))


def _eye(frame, logs, index, side, mesh):
    points = mesh[list(EYE_OPENINGS[side])]
    outer, inner = points[0], points[8]
    across = outer[:2] - inner[:2]
    length = float(np.linalg.norm(across))
    # Turned away from the camera, or behind the nose: the eye is foreshortened, or its outer corner lies much deeper.
    deep = float(np.linalg.norm(outer - inner))
    h, w = frame.shape[:2]
    if length < LEAST or length < .42 * deep or not all(0 <= x < w and 0 <= y < h for x, y in (inner[:2], outer[:2])):
        return None
    along = across / length
    down = np.array((-along[1], along[0]))
    if down @ (mesh[152, :2] - mesh[10, :2]) < 0:
        down = -down
    middle = (inner[:2] + outer[:2]) / 2

    def own(q):
        return np.stack(((q[:, :2] - middle) @ along / length, (q[:, :2] - middle) @ down / length), axis=1)
    ring = own(points)
    closed = cv2.contourArea(np.ascontiguousarray(ring, np.float32)) < CLOSED
    upper = _curve(ring[[0, 1, 2, 3, 4, 5, 6, 7, 8]], (0., .12))
    lower = _curve(ring[[8, 9, 10, 11, 12, 13, 14, 15, 0]], (0., -.12))
    brow = _curve(own(mesh[list(BROWS[side])]), (0., .25))
    size = 128.
    x0, x1, y0, y1 = -.85, 1.15, -1.1, .7
    to_frame = np.float32(((along[0] * length / size, down[0] * length / size, 0), (along[1] * length / size, down[1] * length / size, 0)))
    to_frame[:, 2] = middle + along * length * (x0 + .5 / size) + down * length * (y0 + .5 / size)
    view = cv2.warpAffine(logs, to_frame, (round((x1 - x0) * size), round((y1 - y0) * size)), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)
    tone = view @ np.float32((.3, .6, .1))
    upper, clear = _lash_line(tone, size, x0, y0, upper, closed)
    if clear < CLEAR or _blur(tone, size, x0, y0, upper) > BLURRED:
        return None
    lower = np.maximum(lower, upper + .01) if not closed else upper + .03
    brow = np.minimum(brow, upper - .16)
    iris = None
    turn = mesh[454] - mesh[234]
    if not closed and abs(turn[2]) < 1.3 * np.hypot(*turn[:2]):       # (52 degrees: further round the iris is no circle any more)
        rim = own(mesh[list(IRIS[side])])
        centre, radius = rim[0], float(np.linalg.norm(rim[1:] - rim[0], axis=1).mean())
        if radius * length >= 3.:
            pixels = (np.array(centre) - (x0, y0)) * size - .5
            curve = (np.vstack((ring[8::-1][::1], ring[15:8:-1]))[::-1] - (x0, y0)) * size - .5       # (16 points; 0 and 8 are the corners)
            found, size_found = iris_of(view, pixels, radius * size, curve)
            centre, radius = (found + .5) / size + (x0, y0), min(size_found / size, 1.25 * radius)
        inside = np.interp(centre[0], X, upper) - .3 * radius < centre[1] < np.interp(centre[0], X, lower) + .5 * radius
        inside = inside and _darker(tone, size, x0, y0, centre, radius, upper, lower)
        iris = (float(centre[0]), float(centre[1]), radius) if inside and abs(centre[0]) < .5 else None
    share = lambda q: ((q[0] + .5) / w, (q[1] + .5) / h)                # noqa: E731
    return Eye(index, side, share(inner), share(outer), tuple(down), upper, lower, brow, iris, bool(closed))


def _mesh(frame, face):
    """The mesh of a face in pixels of the frame, or None. `face_form.mesh_of` takes a head for upright or leaning; whoever lies, or
    hangs, is turned upright here first, by the detector's eyes and mouth."""
    from .face_form import _fit, mesh_of
    h, w = frame.shape[:2]
    roll, _, _, wide, tall = face_axes(face, w, h)
    if min(wide, tall) < 22:
        return None
    middle, side = np.array(((face[0] + face[2] / 2) * w, (face[1] + face[3] * .48) * h)), 1.5 * max(wide, tall)
    x0, y0 = np.maximum(0, np.floor(middle - side)).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil(middle + side)).astype(int)
    scale = min(1., 400 / max(wide, tall))
    size = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
    part = np.ascontiguousarray(cv2.resize(frame[y0:y1, x0:x1], size, interpolation=cv2.INTER_AREA))
    unit = np.array((size[0] / (x1 - x0), size[1] / (y1 - y0)))
    mesh, sure = _fit(part, (middle - (x0, y0)) * unit, roll, side * unit[0])
    if sure < .5:
        return mesh_of(frame, face)
    return np.column_stack((mesh[:, :2] / unit + (x0, y0), mesh[:, 2] / unit[0])).astype(np.float64)


def find(frame, analysis):
    """The Eyes of a photo."""
    if not len(analysis.faces):
        return Eyes(why='none')
    logs = np.log2(srgb_to_linear(as_float(frame)) + np.float32(FLOOR))
    eyes, small, covered, kept = [], False, False, []
    for index in sorted(range(len(analysis.faces)), key=lambda i: -analysis.faces[i][2] * analysis.faces[i][3]):
        mesh = _mesh(frame, analysis.faces[index])
        if mesh is None:
            continue
        low, high = mesh[:, :2].min(0), mesh[:, :2].max(0)
        if any(np.linalg.norm((low + high - other) / 2) < .3 * size for other, size in kept):       # (two readings of one head)
            continue
        kept.append((low + high, float(max(high - low))))
        lengths = [float(np.linalg.norm(mesh[ring[0], :2] - mesh[ring[8], :2])) for ring in EYE_OPENINGS]
        small |= max(lengths) < LEAST
        for side in (0, 1):
            if lengths[side] < .40 * lengths[1 - side]:                 # (a profile: only the near one is seen)
                continue
            eye = _eye(frame, logs, index, side, mesh)
            if eye is None:
                continue
            if analysis.segments is not None and _covered(eye, analysis.segments.protected):
                covered = True
                continue
            eyes.append(eye)
    return Eyes(tuple(eyes), '' if eyes else 'covered' if covered else 'small' if small else 'none')


def _covered(eye, worn):
    """Whether something is worn before the eye: dark glasses, a mask. (What is behind clear glasses is skin to the network.)"""
    h, w = worn.shape
    inner, outer = np.array(eye.inner) * (w, h) - .5, np.array(eye.outer) * (w, h) - .5
    length = np.linalg.norm(outer - inner)
    places = [(inner + outer) / 2 + length * (x * (outer - inner) / length + (np.interp(x, X, eye.upper) - up) * np.array(eye.down))
              for x in (-.3, -.1, .1, .3) for up in (.06, .12, .18)]
    return float(np.median([worn[min(max(round(y), 0), h - 1), min(max(round(x), 0), w - 1)] for x, y in places])) > .5


# --- on the pixels -------------------------------------------------------------------------------------------------------

BASE = 64               # pixels to a unit on which the skin round an eye is measured
WIDE, NARROW = .42, .16  # of a unit: the windows of two medians; what is thinner than half of one is not in it


@dataclass(frozen=True, eq=False)
class Window:
    """One eye on one frame: everything that does not depend on a slider."""
    eye: Eye
    box: tuple              # x0, y0, x1, y1 in pixels
    length: float           # of the eye in pixels
    x: np.ndarray           # of each pixel in units of the eye
    y: np.ndarray
    over: np.ndarray        # how far a pixel lies above the line of the lashes, in units (negative: below)
    skin: np.ndarray        # linear colour of the skin at each pixel, as if nothing lay on it
    level: float            # how bright that is as a whole
    bare: np.ndarray        # 0..1: skin with nothing on it
    inkable: np.ndarray     # 0..1: that, or something dark: lashes, a line that is there already
    free: np.ndarray        # 0..1: not hair, background or something worn
    soft: float             # how blurred the photo is at the lashes: sigma in pixels
    veil: float             # light that lies over everything, as with the sun in the lens: nothing in the eye is darker


def _at(curve, x):
    return np.interp(x, X, curve).astype(np.float32)


def _between(y, low, high):
    """`y` folded into low..high, as between two mirrors: the skin there stands in for what is beyond."""
    span = np.maximum(high - low, .04)
    t = np.mod(y - low, 2 * span)
    return low + np.where(t > span, 2 * span - t, t)


def _window(image, eye, segments):
    h, w = image.shape[:2]
    size = np.array((w, h), np.float64)
    inner, outer = np.array(eye.inner) * size - .5, np.array(eye.outer) * size - .5
    length = float(np.linalg.norm(outer - inner))
    along, down, middle = (outer - inner) / length, np.array(eye.down), (inner + outer) / 2
    top = float(eye.brow[(X > -.55) & (X < .7)].min()) - .06
    corners = np.array([middle + length * (a * along + b * down) for a in (-.70, 1.05) for b in (min(top, -.55), .50)])
    x0, y0 = np.maximum(np.floor(corners.min(0)), 0).astype(int)
    x1, y1 = np.minimum(np.ceil(corners.max(0)) + 1, size).astype(int)
    if min(x1 - x0, y1 - y0) < 4:
        return None
    px, py = np.meshgrid(np.arange(x0, x1, dtype=np.float32) - middle[0], np.arange(y0, y1, dtype=np.float32) - middle[1])
    x, y = np.float32((px * along[0] + py * along[1]) / length), np.float32((px * down[0] + py * down[1]) / length)
    view = as_float(image[y0:y1, x0:x1])
    logs = np.log2(srgb_to_linear(view) + np.float32(FLOOR))
    # The skin round the eye: a median over a window wider than twice what may lie on it, on a small turned copy. The eye itself
    # and the brow are not skin: the lid is mirrored into them.
    scale = min(1., BASE / length)
    small = cv2.resize(logs, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else logs
    a0, a1, b0, b1 = -.80, 1.15, min(top, -.6) - .1, .55
    gx, gy = _grid(BASE, a0, a1, b0, b1)
    upper, lower, brow = (_at(curve, gx) for curve in (eye.upper, eye.lower, eye.brow))
    above = _between(gy, brow + .05, upper - .035)
    gy = np.where(gy > (upper + lower) / 2, np.maximum(gy, 2 * (lower + .06) - gy), above)
    fx = (middle[0] + length * (gx * along[0] + gy * down[0]) - x0 + .5) * small.shape[1] / (x1 - x0) - .5
    fy = (middle[1] + length * (gx * along[1] + gy * down[1]) - y0 + .5) * small.shape[0] / (y1 - y0) - .5
    around = cv2.remap(small, np.float32(fx), np.float32(fy), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    levels = np.uint8(np.clip((around + 8) * 31, 0, 255))

    def median(wide):
        found = np.float32(cv2.medianBlur(levels, 2 * round(wide * BASE / 2) + 1)) / 31 - 8
        found = cv2.GaussianBlur(found, (0, 0), .16 * wide * BASE)
        return cv2.remap(found, (x - a0) * BASE - .5, (y - b0) * BASE - .5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    base, near = median(WIDE), median(NARROW)
    skin = np.maximum(np.exp2(base) - FLOOR, 1e-4)
    # What a pixel has that the skin beside it has not. A light or a shade as broad as the lid is one of the lid; what is thin has
    # to be much more like its surroundings.
    soft = cv2.GaussianBlur(logs, (0, 0), max(.35, .006 * length))
    tint = lambda stops: linear_to_lab(np.maximum(np.exp2(stops) - FLOOR, 0))[..., 1:]           # noqa: E731
    seen = tint(soft)
    broad, fine = ((soft - other) @ np.float32((.3, .6, .1)) for other in (base, near))
    # A fold of the lid and the light on it are thin as well, but they run along the lid; hair and rims cross it or lie further up.
    over = _at(eye.upper, x) - y
    across = _along_lid(fine, eye, x, length, along, down)
    strange = np.maximum(across, smoothstep(.20, .30, over))
    colour = np.maximum(smoothstep(.09, .15, np.linalg.norm(seen - tint(base), axis=-1)), smoothstep(.04, .08, np.linalg.norm(seen - tint(near), axis=-1)) * strange)
    lit, shaded = smoothstep(.40, .85, fine) * strange, smoothstep(.40, .85, -fine) * np.maximum(strange, smoothstep(1.5, 2.3, -fine))
    odd = np.maximum(np.maximum(smoothstep(1., 1.7, broad), lit), colour)
    thick = np.maximum(np.maximum(smoothstep(1., 1.7, broad), smoothstep(.75, 1.2, fine) * strange), colour)     # (ink covers a lit rim)
    # (at the lashes powder lies on dark ground too: without it a light line stood between them and the shadow)
    fold = smoothstep(.25, .60, -fine) * (1 - strange) * (1 - smoothstep(1.5, 2.3, -fine))
    dark = np.maximum(smoothstep(.9, 1.6, -broad) * (1 - fold), shaded) * smoothstep(.0, .06, np.abs(over))
    grown = lambda plane, r: cv2.GaussianBlur(cv2.dilate(plane, _disc(r * length)), (0, 0), max(.4, .5 * r * length))        # noqa: E731
    beside = np.zeros_like(broad)
    if segments is not None:
        u, v = (px + middle[0] + .5) * segments.hair.shape[1] / w - .5, (py + middle[1] + .5) * segments.hair.shape[0] / h - .5
        for plane in (segments.hair, segments.background, segments.protected):
            beside = np.maximum(beside, smoothstep(.35, .65, cv2.remap(plane.astype(np.float32), np.float32(u), np.float32(v), cv2.INTER_LINEAR)))
    zone = (np.abs(x) < .5) & (y < _at(eye.upper, x) - .04) & (y > _at(eye.brow, x) + .04)
    opening = (np.abs(x) < .5) & (over > -.35) & (over < .12)
    veil = .9 * max(0., float(np.quantile((np.exp2(soft) - FLOOR).min(axis=-1)[opening], .01)) - .02) if opening.any() else 0.
    skin = np.maximum(skin - np.float32(veil), 1e-4)
    level = float(np.median((skin @ np.float32((.2126, .7152, .0722)))[zone])) if zone.any() else .2
    return Window(eye, (x0, y0, x1, y1), length, x, y, over, skin, level,
                  (1 - grown(np.maximum(odd, dark), .010)) * (1 - beside), (1 - grown(thick, .008)) * (1 - beside), 1 - beside,
                  _softness(logs @ np.float32((.3, .6, .1)), eye, (along, down, middle - (x0, y0)), length), veil)


def _along_lid(plane, eye, x, length, along, down):
    """0 where the lines in `plane` run as the lid does, 1 where they cross it."""
    smooth = cv2.GaussianBlur(plane, (0, 0), max(.6, .012 * length))
    dx, dy = cv2.Sobel(smooth, cv2.CV_32F, 1, 0), cv2.Sobel(smooth, cv2.CV_32F, 0, 1)
    slope = _at(np.gradient(eye.upper, X), x)
    size = np.sqrt(1 + slope ** 2)
    # The change from one side of a line to the other: how much of it is along the lid.
    tangent = [(along[k] + slope * down[k]) / size for k in (0, 1)]
    wide = max(1., .03 * length)
    part = cv2.GaussianBlur(np.float32((dx * tangent[0] + dy * tangent[1]) ** 2), (0, 0), wide)
    whole = cv2.GaussianBlur(dx ** 2 + dy ** 2, (0, 0), wide)
    return smoothstep(.12, .40, part / np.maximum(whole, 1e-9))


def _softness(tone, eye, axes, length):
    """The sigma, in pixels, that would make a sharp edge as soft as the edge of the lashes is here. What is drawn gets as much:
    sharp lashes on a face out of focus lie before the photo."""
    along, down, middle = axes
    steps = np.linspace(-.16, .16, 65)
    x = np.linspace(-.30, .40, 24)[:, None]
    y = np.interp(x[:, 0], X, eye.upper)[:, None] + steps[None]
    px = middle[0] + length * (x * along[0] + y * down[0])
    py = middle[1] + length * (x * along[1] + y * down[1])
    level = np.exp2(cv2.remap(tone, np.float32(px), np.float32(py), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
    fall = -np.diff(level, axis=1).min(axis=1) / (.005 * length)
    height = level.max(axis=1) - level.min(axis=1)
    sigma = height / np.maximum(fall * 2.507, 1e-6)
    return float(np.clip(.85 * np.quantile(sigma, .12), 0, .20 * length))


def _disc(radius):
    side = 2 * max(1, round(radius)) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))


def _lit(colour, level):
    """What a colour picked on the screen is on this face: as picked in good light, darker where the face lies in the dark."""
    return srgb_to_linear(np.float32(colour)) * min(1.6, (max(level, 1e-4) / .35) ** .6)


def powder(window, size):
    """How dense eye shadow lies on each pixel (0..1). `size`: how far up it goes, 0..1."""
    eye, x, over = window.eye, window.x, window.over
    room = np.maximum(_at(eye.upper, x) - _at(eye.brow, x), .12)
    reach = (.42 + .55 * size) * room
    up = 1 - smoothstep(.30, 1., np.maximum(over, 0) / reach)
    ends = smoothstep(-.60, -.34, x) * (1 - smoothstep(.46 + .10 * size, .70 + .30 * size, x))
    # (the lashes are its lower edge; beside the corners there is none, and it fades out)
    edge = .012 + .10 * smoothstep(.42, .62, x) + .05 * (1 - smoothstep(-.56, -.46, x))
    return up * ends * (.72 + .28 * smoothstep(-.2, .45, x)) * smoothstep(-1., 1., (over - edge + .012) / edge)


def line(window, length, strength):
    """The share of each pixel that eyeliner covers."""
    eye, grid = window.eye, np.linspace(-.46, 1.02, 297)
    upper, wing = np.interp(grid, X, eye.upper), .36 * length
    thick = (.016 + .030 * smoothstep(-.4, .35, grid)) * (.6 + .4 * strength) * smoothstep(-.46, -.25, grid)
    bottom, top = upper + .010, upper - thick
    end = np.interp(.5, grid, upper)
    tip = .5 + max(wing, .02) * .90, end - max(wing, .02) * .44
    late = np.clip((grid - .30) / (tip[0] - .30), 0, 1)
    start = np.interp(.30, grid, top)
    top = np.where(grid > .30, start + (tip[1] - start) * (late ** 1.25) + .012 * wing * np.sin(np.pi * late), top)
    bottom = np.where(grid > .5, end + .010 + (tip[1] - end - .010) * np.clip((grid - .5) / (tip[0] - .5), 0, 1) ** .9, bottom)
    # Where the lid falls steeply towards the corner the line leaves it before: along the lid it would end as a thick wedge.
    on = np.clip((grid - .34) / (tip[0] - .34), 0, 1)
    straight = np.interp(.34, grid, bottom) * (1 - on) + tip[1] * on
    bottom = np.where(grid > .34, np.minimum(bottom, straight + .05 * (1 - on)), bottom)
    top = np.where(grid > .30, np.maximum(top, bottom - (.060 * (.6 + .4 * strength) + .012) * (1 - late ** 2)), top)
    top, bottom = (np.interp(window.x, grid, edge).astype(np.float32) for edge in (np.minimum(top, bottom), bottom))
    soft = max(1., .008 * window.length)
    cover = lambda away: np.clip(away * window.length / soft + .5, 0, 1)                        # noqa: E731
    return cover(window.y - top) * cover(bottom - window.y) * cover((window.x + .46)) * cover(tip[0] - window.x)


LASHES = 42


def lashes(window, strength):
    """The share of each pixel that lies under drawn lashes. The same ones for an eye every time."""
    eye, (h, w) = window.eye, window.x.shape
    fine = 4 if window.length < 150 else 2 if window.length < 400 else 1
    cover = np.zeros((h * fine, w * fine), np.uint8)
    # (from units of the eye to pixels of the window: solved from the pixels' own coordinates)
    steps = [[float(plane[0, -1] - plane[0, 0]) / max(1, w - 1), float(plane[-1, 0] - plane[0, 0]) / max(1, h - 1)] for plane in (window.x, window.y)]
    back = np.linalg.inv(np.array(steps))
    chance = np.random.default_rng(7 + eye.side).random((LASHES, 4))
    t = np.linspace(0, 1, 11)[:, None]
    up = 1. if eye.closed else -1.
    for i, (a, b, c, d) in enumerate(chance):
        u = (i + .5 + .6 * (a - .5)) / LASHES
        x = -.42 + .95 * u
        root = np.array((x, np.interp(x, X, eye.upper) + .004))
        long = (.115 + .125 * smoothstep(0., .85, u)) * (.70 + .42 * strength) * (.72 + .45 * b)
        # Every third stands a little towards its neighbours: lashes hold together in small bundles.
        lean = np.radians(-20 + 74 * u ** 1.1 + 7 * (c - .5) + (6., 0., -6.)[i % 3])
        bend = np.radians(30 if not eye.closed else -14)
        first, last = lean + .9 * bend, lean - .35 * bend
        mid = root + .55 * long * np.array((np.sin(first), up * np.cos(first)))
        tip = root + long * np.array((np.sin(last), up * np.cos(last)))
        path = (1 - t) ** 2 * root + 2 * t * (1 - t) * mid + t ** 2 * tip
        slope = np.gradient(path, axis=0)
        across = np.stack((-slope[:, 1], slope[:, 0]), 1) / np.maximum(np.linalg.norm(slope, axis=1, keepdims=True), 1e-9)
        wide = (.0068 + .0035 * d) * (.72 + .45 * strength) * (1 - t) ** .75 + .0008
        points = (np.vstack((path + across * wide, (path - across * wide)[::-1])) - (window.x[0, 0], window.y[0, 0])) @ back.T
        points = ((points + .5) * fine - .5) * 16
        x0, y0 = np.maximum(np.floor(points.min(0) / 16) - 2, 0).astype(int)
        x1, y1 = np.maximum(np.ceil(points.max(0) / 16) + 3, 0).astype(int)
        part = cover[y0:y1, x0:x1]
        if part.size:
            one = np.zeros_like(part)
            cv2.fillPoly(one, [np.round(points - (16 * x0, 16 * y0)).astype(np.int32)], 255, cv2.LINE_AA, 4)
            np.maximum(part, one, out=part)
    return (cv2.resize(cover, (w, h), interpolation=cv2.INTER_AREA) if fine > 1 else cover).astype(np.float32) / 255


def _iris(window, rgb, colour, amount):
    """The pixels of a window (linear) with another colour in the iris."""
    eye = window.eye
    if eye.iris is None:
        return rgb
    cx, cy, radius = eye.iris
    away = np.hypot(window.x - cx, window.y - cy) / radius
    under, above = -window.over, _at(eye.lower, window.x) - window.y
    inside = (1 - smoothstep(.90, 1.01, away)) * smoothstep(.012, .055, under) * smoothstep(-.03, .02, above)
    if not (inside > .5).any():
        return rgb
    lab = linear_to_lab(rgb)
    ring = (inside > .9) & (away > .48) & (away < .88) & (under > .07)
    if np.count_nonzero(ring) < 6:
        ring = inside > .5
    dark, bright = np.quantile(lab[..., 0][ring], (.25, .75))
    own = float(np.median(lab[..., 0][ring]))
    # Reflections, the white and a strand of hair are lighter than the iris; the pupil is darker, or in its middle.
    spare = 1 - smoothstep(own + .10 + .5 * (bright - own), own + .22 + .5 * (bright - own), lab[..., 0])
    pupil = smoothstep(.30, .42, away) * (1 - (1 - smoothstep(.55, .70, away)) * smoothstep(.05, .12, own - .5 * (own - dark) - lab[..., 0]))
    free = inside * spare * window.free * amount
    share = (free * pupil)[..., None]
    goal = linear_to_lab(_lit(colour, window.level)[None])[0]
    light = own + np.clip(.75 * (goal[0] - own), -.10, .24)
    # A dark eye shows no pattern of its own to keep: a faint one of rays, as a lens has, and the shade of the lid and of the rim.
    turn, plain = np.arctan2(window.y - cy, window.x - cx), 1 - smoothstep(.02, .06, float(bright - dark))
    rays = (np.sin(23 * turn + 1.3) + .8 * np.sin(37 * turn + 4.1) + .7 * np.sin(61 * turn + 2.2)) * smoothstep(.35, .55, away) * (1 - smoothstep(.75, .95, away))
    raised = max(0., light - own)
    new = np.empty_like(lab)
    new[..., 0] = (light + (lab[..., 0] - own) * 1.15 + .12 * plain * raised * rays - .55 * raised * smoothstep(.70, .98, away)
                   - .45 * raised * (1 - smoothstep(.02, .20, under)) + .15 * raised * smoothstep(.0, .6, (window.y - cy) / radius))
    new[..., 1:] = goal[1:] * np.clip(new[..., :1] / max(float(goal[0]), .05), .35, 1.25)
    # (round a pupil that hardly shows the old iris would stay as a brown ring)
    centre = free * (1 - smoothstep(.30, .42, away)) * smoothstep(-.02, .06, lab[..., 0] - own + .10)
    mixed = lab + (new - lab) * share
    mixed[..., 0] -= .6 * centre * np.maximum(mixed[..., 0] - own + .12, 0)
    mixed[..., 1:] *= (1 - .6 * centre)[..., None]
    return np.where((share > 0) | (centre[..., None] > 0), np.maximum(lab_to_linear(mixed), 0), rgb)


def windows(image, analysis):
    """[Window] of the eyes on a picture, kept for the last pictures of the photo (a drag's, the preview, the full size)."""
    with _FINDING:
        eyes = _found(analysis, 'eye_look', image, find)
        kept = analysis.found.setdefault('eye_windows', [])
        for source, own, found in kept:
            if source() is image and own is eyes:
                return found
        found = [window for window in (_window(image, eye, analysis.segments) for eye in eyes.eyes) if window is not None]
        kept.insert(0, (ref(image), eyes, found))
        del kept[2:]
        return found


def unpacked(number):
    """A colour kept as one number 0..1 (`packed`): sRGB 0..1."""
    whole = int(round(min(max(number, 0.), 1.) * 0xffffff))
    return tuple(((whole >> shift) & 255) / 255 for shift in (16, 8, 0))


def packed(rgb):
    red, green, blue = (int(round(min(max(v, 0.), 1.) * 255)) for v in rgb)
    return (red << 16 | green << 8 | blue) / 0xffffff


def used(cfg):
    """Whether a Retouch has any of it, for everybody or for one person."""
    return any(getattr(cfg, name) for name in AMOUNTS) or any(name in AMOUNTS and value for _, own in cfg.people for name, value in own)


def paint(result, image, cfg, analysis):
    """`result` (uint16, changed in place), the photo `image` after its other retouching, with the make-up of `cfg`."""
    from .one_person import Amounts
    amounts = Amounts(cfg, analysis, (1, 1), image)
    everybody, own = cfg, {amounts.people.persons[number].face: his for number, his in amounts.own.items()}
    for window in windows(image, analysis):
        cfg, eye = own.get(window.eye.face, everybody), window.eye
        if (cfg.eye_left_off, cfg.eye_right_off)[eye.side] >= .5 or not any(getattr(cfg, name) for name in AMOUNTS):
            continue
        x0, y0, x1, y1 = window.box
        before = as_float(result[y0:y1, x0:x1])
        plain = srgb_to_linear(before)
        # What is painted lies behind the haze, not before it.
        clear = rgb = np.maximum(plain - np.float32(window.veil), 0) if window.veil else plain
        if cfg.iris_tint and not eye.closed:
            rgb = _iris(window, rgb, unpacked(cfg.iris_colour), cfg.iris_tint)
        if cfg.eye_shadow:
            dense = powder(window, cfg.eye_shadow_size) * window.bare * (1 - smoothstep(.92, 1., before.min(axis=-1)))
            aim = _lit(unpacked(cfg.eye_shadow_colour), window.level) * (window.skin @ np.float32((.2126, .7152, .0722)) / max(window.level, 1e-4))[..., None]
            stops = np.log(np.clip((aim + .002) / (window.skin + .002), .03, 12.))
            rgb = rgb * np.exp(stops * (SHADE * cfg.eye_shadow * dense)[..., None])
        for cover, much in ((line(window, cfg.eye_liner_length, cfg.eye_liner), min(1., 1.4 * cfg.eye_liner)) if cfg.eye_liner else (None, 0.),
                            (lashes(window, cfg.eye_lashes), min(1., .35 + .65 * cfg.eye_lashes) * min(1., 8 * cfg.eye_lashes)) if cfg.eye_lashes else (None, 0.)):
            if cover is not None:
                if window.soft > .8:
                    cover = cv2.GaussianBlur(cover, (0, 0), float(np.sqrt(window.soft ** 2 - .4)))
                share = (INK * much * cover * window.inkable)[..., None]
                rgb = rgb + (np.minimum(rgb, .008 + .035 * window.skin) - rgb) * share
        moved = (rgb != clear).any(axis=-1)
        rgb = plain + (rgb - clear) if window.veil else rgb
        part = result[y0:y1, x0:x1]
        part[moved] = to_u16(linear_to_srgb(np.clip(rgb[moved], 0, 1)))
    return result


def note(analysis, cfg):
    """Why the make-up of the eyes does nothing on the photo: a sentence for the panel, or ''."""
    held = analysis.found.get('eye_look')
    if held is None or not any(getattr(cfg, name) for name in AMOUNTS):
        return ''
    eyes, why = held[1].eyes, held[1].why
    if not eyes:
        return {'small': '眼睛在照片裡太小，眼影、眼線、睫毛和虹膜都不會作用。', 'covered': '眼睛被墨鏡或面具遮住，不會作用。'}.get(
            why, '沒有找到看得清楚的眼睛，不會作用。')
    if cfg.iris_tint and all(eye.iris is None for eye in eyes):
        return '看不到虹膜（閉眼、側臉或太小），虹膜顏色不會作用。'
    return ''
