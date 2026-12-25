"""Studio 2.5: geometry - rotate, flip, straighten and Lightroom's Geometry panel.

Owner 2026-12-24: "Lightroom 的那個 geometry 一些功能也幫我全部做進去". A photo's geometry is one projective
transform of the finished picture: quarter turns, a mirror, the crop tool's straighten angle, and the panel's
Vertical, Horizontal, Rotate, Aspect, Scale and offsets. Like the crop it is a view of the finished picture:
masks, strokes and lights stay positions in the frame as it was developed; the canvas draws the frame through the
transform and an export warps the finished frame, then cuts the crop out of it.

Everything here is numbers (NumPy, OpenCV); the canvas turns `matrix` into a painter transform.

Coordinates: `matrix(g, width, height)` maps a point of the source frame, in pixels with (0, 0) at the corner of
the first pixel, to the same kind of point in the output frame, whose size it also returns (the sides swap for an
odd number of quarter turns). The perspective is that of a camera turned about its centre: Vertical is its pitch,
Horizontal its yaw, with a fixed focal length of one frame diagonal; the centre of the frame stays where it is
and keeps its size.
"""
from dataclasses import dataclass, fields, replace
from math import cos, exp, log, radians, sin, tan

import cv2
import numpy as np

from .crop import drag

UPRIGHTS = ('off', 'auto', 'level', 'vertical', 'full', 'guided')
PITCH = 30.                     # degrees of camera pitch / yaw at Vertical / Horizontal = 100
STRETCH = 2.                    # width over height (or its inverse) at Aspect = 100
SHIFT = .5                      # of the frame's side at an offset of 100
# (field, lowest, highest, plain)
LIMITS = (('angle', -45., 45., 0.), ('vertical', -100., 100., 0.), ('horizontal', -100., 100., 0.),
          ('rotate', -10., 10., 0.), ('aspect', -100., 100., 0.), ('scale', 50., 150., 100.),
          ('x', -100., 100., 0.), ('y', -100., 100., 0.))
WHITE = {np.dtype(np.uint8): 255, np.dtype(np.uint16): 65535}


@dataclass(frozen=True)
class Geometry:
    turns: int = 0              # quarter turns to the right, after the mirror
    flip: bool = False          # mirrored left to right
    angle: float = 0.           # the crop tool's straighten angle, degrees, positive turns the picture to the right
    vertical: float = 0.        # Lightroom's Geometry sliders
    horizontal: float = 0.
    rotate: float = 0.
    aspect: float = 0.
    scale: float = 100.
    x: float = 0.
    y: float = 0.
    constrain: bool = False     # keep the crop inside the picture
    upright: str = 'off'        # the Upright mode that set the sliders last (a label; the sliders hold the result)
    guides: tuple = ()          # Guided Upright: up to four lines ((x0, y0), (x1, y1)) in fractions of the frame

    @property
    def plain(self):
        """True when the picture is drawn as it was developed."""
        return not (self.turns or self.flip) and not self.warped

    @property
    def warped(self):
        """True when more than turns and a mirror is asked for (pixels are resampled)."""
        return any(getattr(self, name) != plain for name, _, _, plain in LIMITS)


def decode(data):
    """Geometry from a stored record (a dict, or nothing), every value made safe."""
    if not isinstance(data, dict):
        return Geometry()
    values = {}
    for name, low, high, plain in LIMITS:
        try:
            value = float(data.get(name, plain))
        except (TypeError, ValueError):
            value = plain
        values[name] = min(max(value, low), high) if np.isfinite(value) else plain
    try:
        turns = int(data.get('turns', 0)) % 4
    except (TypeError, ValueError):
        turns = 0
    guides = []
    for line in (data.get('guides') or ())[:4]:
        try:
            (x0, y0), (x1, y1) = line
            points = tuple(min(max(float(value), 0.), 1.) for value in (x0, y0, x1, y1))
        except (TypeError, ValueError):
            continue
        if all(np.isfinite(value) for value in points):
            guides.append(((points[0], points[1]), (points[2], points[3])))
    return Geometry(turns, bool(data.get('flip', False)), **values, constrain=bool(data.get('constrain', False)),
                    upright=data.get('upright') if data.get('upright') in UPRIGHTS else 'off', guides=tuple(guides))


def turned(g, quarter):
    """`g` after the picture, as it is seen, is turned `quarter` quarter turns to the right."""
    return replace(g, turns=(g.turns + quarter) % 4)


def mirrored(g, vertical=False):
    """`g` after the picture, as it is seen, is mirrored left to right (or top to bottom)."""
    # A mirror after k turns is k turns the other way after the mirror; top-to-bottom is a half turn more.
    return replace(g, flip=not g.flip, turns=((2 if vertical else 0) - g.turns) % 4)


def turn_crop(crop, quarter):
    """A crop (fractions of the output frame) after the picture is turned `quarter` quarter turns to the right."""
    x0, y0, x1, y1 = crop
    for _ in range(quarter % 4):
        x0, y0, x1, y1 = 1 - y1, x0, 1 - y0, x1
    return x0, y0, x1, y1


def mirror_crop(crop, vertical=False):
    x0, y0, x1, y1 = crop
    return (x0, 1 - y1, x1, 1 - y0) if vertical else (1 - x1, y0, 1 - x0, y1)


def _camera(pitch, yaw, roll, focal):
    """The picture of a camera turned by these angles (radians) about its centre, in centred pixels."""
    rx = np.array([[1, 0, 0], [0, cos(pitch), -sin(pitch)], [0, sin(pitch), cos(pitch)]])
    ry = np.array([[cos(yaw), 0, sin(yaw)], [0, 1, 0], [-sin(yaw), 0, cos(yaw)]])
    rz = np.array([[cos(roll), -sin(roll), 0], [sin(roll), cos(roll), 0], [0, 0, 1]])
    k = np.diag([focal, focal, 1.])
    return k @ rz @ rx @ ry @ np.linalg.inv(k)


def focal_length(width, height):
    return float(np.hypot(width, height))


def matrix(g, width, height):
    """(3x3 matrix from source pixels to output pixels, (output width, output height))."""
    width, height = float(width), float(height)
    centre = np.array([[1, 0, width / 2], [0, 1, height / 2], [0, 0, 1.]])
    m = np.eye(3)
    if g.warped:
        # (Lightroom's directions: a negative Vertical widens the top, a negative Horizontal the left side.)
        m = _camera(radians(-g.vertical / 100 * PITCH), radians(g.horizontal / 100 * PITCH),
                    radians(g.angle + g.rotate), focal_length(width, height))
        m = m / m[2, 2]
        # The centre of the frame stays where it is and keeps its size.
        m = np.array([[1, 0, -m[0, 2]], [0, 1, -m[1, 2]], [0, 0, 1.]]) @ m
        jacobian = m[:2, :2] - np.outer(m[:2, 2], m[2, :2])
        keep = 1 / np.sqrt(abs(np.linalg.det(jacobian)))
        m = np.diag([keep, keep, 1.]) @ m
        stretch = exp(g.aspect / 100 * log(STRETCH) / 2)
        size = g.scale / 100
        m = np.array([[size * stretch, 0, g.x / 100 * SHIFT * width],
                      [0, size / stretch, g.y / 100 * SHIFT * height], [0, 0, 1.]]) @ m
    m = centre @ m @ np.linalg.inv(centre)
    if g.flip:
        m = np.array([[-1, 0, width], [0, 1, 0], [0, 0, 1.]]) @ m
    for _ in range(g.turns % 4):                    # a quarter turn to the right: (x, y) -> (height - y, x)
        m = np.array([[0, -1, height], [1, 0, 0], [0, 0, 1.]]) @ m
        width, height = height, width
    return m, (width, height)


def unit_matrix(g, width, height):
    """`matrix` between fractions of the source frame and fractions of the output frame."""
    m, (out_width, out_height) = matrix(g, width, height)
    return np.diag([1 / out_width, 1 / out_height, 1.]) @ m @ np.diag([float(width), float(height), 1.])


def output_size(g, size):
    """(width, height) of the output frame of a (width, height) source."""
    return (size[1], size[0]) if g.turns % 2 else (size[0], size[1])


def apply_pixels(image, g, fill=None):
    """A finished frame (rows, columns, channels) drawn through the geometry. Turns and the mirror alone move
    pixels without resampling; anything else is resampled (bicubic) and what lies outside the picture is `fill`
    (white, as Lightroom leaves it, unless given)."""
    if g.plain:
        return image
    if not g.warped:
        out = image[:, ::-1] if g.flip else image
        return np.ascontiguousarray(np.rot90(out, -(g.turns % 4)))
    height, width = image.shape[:2]
    m, (out_width, out_height) = matrix(g, width, height)
    half = np.array([[1, 0, .5], [0, 1, .5], [0, 0, 1.]])           # OpenCV counts from the centre of a pixel
    m = np.linalg.inv(half) @ m @ half
    if fill is None:
        fill = WHITE.get(image.dtype, 1.)
    channels = 1 if image.ndim == 2 else image.shape[2]
    return cv2.warpPerspective(image, m, (round(out_width), round(out_height)), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(fill,) * min(channels, 4))


BEND = .22                      # of the frame's half diagonal, at a Distortion of 100
DISTORT_ROWS = 256              # rows bent at a time (the maps of a whole frame would take a few hundred MB)


def distortion_map(amount, width, height, xs, ys):
    """Where the bent frame takes its pixels from: source positions (x, y) for output positions (pixel
    centres, arrays). A positive `amount` (Lightroom's Distortion, -100 to 100) takes out barrel distortion: the
    middle is drawn smaller against the corners. The frame stays filled: it is enlarged just enough for that."""
    bend = -amount / 100 * BEND
    cx, cy = (width - 1) / 2, (height - 1) / 2
    reach = float(cx * cx + cy * cy) or 1.
    factor = lambda x, y: 1 + bend * ((x * x + y * y) / reach - 1)        # 1 at the corners
    # With the middle drawn smaller the middles of the sides would reach outside the frame: scale to stay inside.
    fill = 1 / max(1., factor(cx, 0.), factor(0., cy))
    dx, dy = xs - cx, ys - cy
    scale = fill * factor(dx, dy)
    return cx + dx * scale, cy + dy * scale


def distort(image, amount):
    """A frame (rows, columns, channels) bent by Lightroom's manual Distortion `amount`; itself at 0."""
    if not amount:
        return image
    height, width = image.shape[:2]
    out = np.empty_like(image)
    xs = np.arange(width, dtype=np.float32)[None, :]
    for top in range(0, height, DISTORT_ROWS):
        ys = np.arange(top, min(top + DISTORT_ROWS, height), dtype=np.float32)[:, None]
        map_x, map_y = distortion_map(amount, width, height, xs, ys)
        out[top:top + ys.shape[0]] = cv2.remap(image, np.ascontiguousarray(np.broadcast_to(map_x, (ys.shape[0], width)), np.float32),
                                               np.ascontiguousarray(map_y, np.float32), cv2.INTER_CUBIC,
                                               borderMode=cv2.BORDER_REPLICATE).reshape(ys.shape[0], width, *image.shape[2:])
    return out


def _radial(amount, width, height):
    """The radial rule of `distortion_map` for a frame: f(r2) = what an output position's distance from the centre
    is multiplied by to find its source, r2 being that distance squared over the half diagonal squared."""
    bend = -amount / 100 * BEND
    cx, cy = (width - 1) / 2, (height - 1) / 2
    reach = float(cx * cx + cy * cy) or 1.
    fill = 1 / max(1., 1 + bend * (cx * cx / reach - 1), 1 + bend * (cy * cy / reach - 1))
    return lambda r2: fill * (1 + bend * (r2 - 1))


REDISTORT_STEPS = 8192          # entries of the look-up table over the squared radius (under 0.1 px at 40 MP)


def redistort(image, shown, wanted):
    """The frame bent by the Distortion `wanted`, made from the frame already bent by `shown` (2.8: what the
    canvas shows while the slider is dragged; the photo is loaded again when it is let go).

    Both bends are rules of the distance from the centre alone, so the picture bent by `wanted` takes its pixel at
    radius r from the unbent frame at b(r), which the frame bent by `shown` holds at the radius s with a(s) = b(r):
    a is inverted through a table. An approximation in two ways: the pixels are interpolated a second time, and
    what `shown` pushed out of the frame is not there to come back (the border repeats)."""
    if shown == wanted or min(image.shape[:2]) < 2:
        return image
    height, width = image.shape[:2]
    a, b = _radial(shown, width, height), _radial(wanted, width, height)
    # a's radius rule s * a(s^2) rises up to about 1.36 half diagonals at the strongest bend: the table ends before.
    held = np.linspace(0., 1.3, 4097)
    r2 = np.linspace(0., 1., REDISTORT_STEPS)
    r = np.sqrt(r2)
    source = np.interp(r * b(r2), held * a(held * held), held)
    scale = np.empty_like(r2)
    scale[1:] = source[1:] / r[1:]
    scale[0] = b(0.) / a(0.)                    # (the limit at the centre)
    scale = scale.astype(np.float32)
    cx, cy = (width - 1) / 2, (height - 1) / 2
    reach = float(cx * cx + cy * cy) or 1.
    out = np.empty_like(image)
    dx = np.arange(width, dtype=np.float32)[None, :] - np.float32(cx)
    dx2 = dx * dx
    for top in range(0, height, DISTORT_ROWS):
        dy = np.arange(top, min(top + DISTORT_ROWS, height), dtype=np.float32)[:, None] - np.float32(cy)
        index = ((dx2 + dy * dy) * np.float32((REDISTORT_STEPS - 1) / reach) + np.float32(.5)).astype(np.int32)
        np.clip(index, 0, REDISTORT_STEPS - 1, out=index)
        factor = scale[index]
        out[top:top + dy.shape[0]] = cv2.remap(image, cx + dx * factor, cy + dy * factor, cv2.INTER_LINEAR,
                                               borderMode=cv2.BORDER_REPLICATE).reshape(dy.shape[0], width, *image.shape[2:])
    return out


def picture(g, width, height):
    """The four corners of the picture in fractions of the output frame (the frame's corners, in order), or None
    when a corner lies behind the camera."""
    m = unit_matrix(g, width, height)
    corners = np.array([[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1.]]) @ m.T
    if np.any(corners[:, 2] <= 1e-6):
        return None
    return corners[:, :2] / corners[:, 2:]


def _inside(quad, points, slack=1e-9):
    """Whether every point lies in the convex quadrilateral."""
    edges = np.roll(quad, -1, axis=0) - quad
    sides = [edges[i, 0] * (points[:, 1] - quad[i, 1]) - edges[i, 1] * (points[:, 0] - quad[i, 0]) for i in range(4)]
    sides = np.array(sides)
    return bool(np.all(sides >= -slack) or np.all(sides <= slack))


def constrained(crop, g, width, height, least=.03):
    """`crop` (fractions of the output frame) made to lie inside the picture: unchanged when it does, else shrunk
    about its centre, which moves into the picture first if it has to. The crop keeps its proportions."""
    quad = picture(g, width, height)
    if quad is None:
        return crop
    x0, y0, x1, y1 = crop
    corners = lambda box: np.array([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]])
    if _inside(quad, corners(crop)):
        return crop
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if not _inside(quad, np.array([[cx, cy]])):
        cx, cy = quad.mean(axis=0)
        cx, cy = min(max(cx, 0.), 1.), min(max(cy, 0.), 1.)
    half_w, half_h = (x1 - x0) / 2, (y1 - y0) / 2
    reach = min(1., cx / half_w, (1 - cx) / half_w, cy / half_h, (1 - cy) / half_h)    # stay inside the frame too
    box = lambda k: (cx - half_w * k, cy - half_h * k, cx + half_w * k, cy + half_h * k)
    low, high = 0., reach
    for _ in range(40):
        middle = (low + high) / 2
        if _inside(quad, corners(box(middle))):
            low = middle
        else:
            high = middle
    result = box(low)
    if result[2] - result[0] < least or result[3] - result[1] < least:
        return crop
    return result


def drag_crop(start, handle, dx, dy, ratio, g, width, height):
    """`crop.drag`, kept inside the picture: a straightened photo leaves white corners in its frame, and a crop
    drawn over one of them was exported with it. The handle stops at the picture's edge and slides along it. A
    crop that is not inside to begin with is dragged freely."""
    quad, moved = picture(g, width, height), drag(start, handle, dx, dy, ratio)
    if quad is None:
        return moved

    def inside(box):
        return _inside(quad, np.array([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]), 1e-6)

    if inside(moved) or not inside(start):
        return moved

    def furthest(step):
        low, high = 0., 1.
        for _ in range(24):
            middle = (low + high) / 2
            low, high = (middle, high) if inside(drag(start, handle, *step(middle), ratio)) else (low, middle)
        return low
    dx *= furthest(lambda part: (dx * part, 0.))
    dy *= furthest(lambda part: (dx, dy * part))
    return drag(start, handle, dx, dy, ratio)


def encode(g):
    data = {item.name: getattr(g, item.name) for item in fields(g)}
    data['guides'] = [[list(a), list(b)] for a, b in g.guides]
    return data
