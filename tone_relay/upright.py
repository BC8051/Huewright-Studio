"""Studio 2.5: Upright - find the camera's tilt in a photo and give the Geometry sliders that undo it.

Lightroom's Upright has Auto, Level, Vertical, Full and Guided. Here each of them finds straight lines (in the
photo, or the ones the user drew), takes the point where the lines that should be vertical (or horizontal) meet,
and solves the camera turn of geometry.py - pitch (Vertical), yaw (Horizontal), roll (Rotate) - that sends that
point to infinity straight up (or to the side). The result is put on the sliders, where it can be adjusted.

  level     the roll only: the lines near vertical and near horizontal are made so
  vertical  roll and pitch: the lines that should be vertical become vertical and parallel
  full      roll, pitch and yaw: the horizontals become horizontal and parallel as well
  auto      `vertical` when the photo has enough vertical lines, else `level`
  guided    as `full`, `vertical` or the horizontal counterpart, from two to four drawn lines

This is Huewright's own method, not Adobe's: the results will not be identical to Lightroom's.
"""
from math import atan2, degrees, hypot, radians, sqrt

import cv2
import numpy as np

from .geometry import PITCH, focal_length

WORK = 1000                 # the photo is read at this size (longest side)
LEAN = radians(28)          # how far from upright a line may lean and still count as vertical (or horizontal)
AGREE = radians(1.6)        # how closely a line must point at a meeting point to support it
ROLL_MOST = 10.             # the Rotate slider's range
TURN_MOST = PITCH           # the Vertical / Horizontal sliders' range, as a camera angle


def segments(image):
    """Straight line segments of a finished frame: (n, 4) of x0, y0, x1, y1 in pixels of a copy whose longest
    side is WORK, and that copy's (width, height)."""
    height, width = image.shape[:2]
    scale = min(1., WORK / max(height, width))
    grey = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    if grey.dtype != np.uint8:
        grey = (grey >> 8).astype(np.uint8) if grey.dtype == np.uint16 else np.clip(grey * 255, 0, 255).astype(np.uint8)
    if scale < 1:
        grey = cv2.resize(grey, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)
    found = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(grey)[0]
    lines = np.zeros((0, 4)) if found is None else found.reshape(-1, 4).astype(float)
    size = grey.shape[1], grey.shape[0]
    least = max(24., .04 * hypot(*size))
    return lines[np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1]) >= least], size


def _rays(lines, width, height):
    """Segment ends as directions from the camera (centred, in focal lengths), and each segment's length."""
    focal = focal_length(width, height)
    a = np.column_stack([(lines[:, 0] - width / 2) / focal, (lines[:, 1] - height / 2) / focal, np.ones(len(lines))])
    b = np.column_stack([(lines[:, 2] - width / 2) / focal, (lines[:, 3] - height / 2) / focal, np.ones(len(lines))])
    return a, b, np.hypot(a[:, 0] - b[:, 0], a[:, 1] - b[:, 1])


def _split(lines):
    """Which segments lean little enough to count as vertical, and which as horizontal."""
    angle = np.arctan2(lines[:, 3] - lines[:, 1], lines[:, 2] - lines[:, 0])
    from_vertical = np.abs(np.abs(angle) - np.pi / 2)
    from_horizontal = np.minimum(np.abs(angle), np.pi - np.abs(angle))
    return from_vertical <= LEAN, from_horizontal <= LEAN


def _support(point, a, b, length):
    """The segments that point at a meeting point (a direction from the camera), as a mask."""
    middle = (a + b) / 2
    along = b[:, :2] - a[:, :2]
    # The direction, in the picture, from the segment's middle towards the point (which may be at infinity).
    towards = point[:2][None, :] * middle[:, 2:3] - middle[:, :2] * point[2]
    cross = np.abs(along[:, 0] * towards[:, 1] - along[:, 1] * towards[:, 0])
    size = np.hypot(along[:, 0], along[:, 1]) * np.hypot(towards[:, 0], towards[:, 1])
    return cross <= np.sin(AGREE) * np.maximum(size, 1e-12)


def _fit(a, b, weight):
    """The direction all these segments point at best (least squares on their lines)."""
    lines = np.cross(a, b)
    lines /= np.maximum(np.linalg.norm(lines, axis=1, keepdims=True), 1e-12)
    lines = lines * weight[:, None]
    return np.linalg.eigh(lines.T @ lines)[1][:, 0]           # (the direction the lines agree on least: their meet)


def meeting_point(a, b, length, tries=400, seed=5):
    """The direction (unit 3-vector from the camera) most of these segments point at, with the length of the
    segments that do; None with fewer than three segments or no agreement."""
    count = len(a)
    if count < 3:
        return None
    chance = np.random.default_rng(seed)
    lines = np.cross(a, b)
    best, most = None, 0.
    pairs = chance.integers(0, count, (tries, 2))
    for i, j in pairs:
        if i == j:
            continue
        point = np.cross(lines[i], lines[j])
        size = np.linalg.norm(point)
        if size < 1e-12:
            continue
        mask = _support(point / size, a, b, length)
        total = float(length[mask].sum())
        if total > most:
            best, most = mask, total
    if best is None or best.sum() < 3:
        return None
    point = _fit(a[best], b[best], length[best])
    mask = _support(point, a, b, length)
    if mask.sum() >= 3:
        point = _fit(a[mask], b[mask], length[mask])
    return point / np.linalg.norm(point), float(length[mask].sum()) if mask.sum() >= 3 else most


def _down(direction):
    """The direction with its y pointing down the picture (a meeting point of verticals has two signs)."""
    return direction if direction[1] >= 0 else -direction


def _right(direction):
    return direction if direction[0] >= 0 else -direction


def _sliders(pitch=0., yaw=0., roll=0.):
    """Slider values for a camera turn (radians), or None when it is more than the sliders can give."""
    pitch, yaw, roll = degrees(pitch), degrees(yaw), degrees(roll)
    if abs(pitch) > TURN_MOST or abs(yaw) > TURN_MOST or abs(roll) > ROLL_MOST * 1.5:
        return None
    return {'vertical': round(-pitch / PITCH * 100, 1), 'horizontal': round(yaw / PITCH * 100, 1),
            'rotate': round(min(max(roll, -ROLL_MOST), ROLL_MOST), 1)}


def solve_vertical(down):
    """Pitch and roll that send the verticals' meeting point straight down to infinity."""
    x, y, z = _down(down)
    return _sliders(pitch=atan2(-z, y), roll=atan2(x, sqrt(y * y + z * z)))


def solve_horizontal(side):
    """Yaw and roll that send the horizontals' meeting point sideways to infinity."""
    x, y, z = _right(side)
    return _sliders(yaw=atan2(z, x), roll=atan2(-y, sqrt(x * x + z * z)))


def solve_full(down, side):
    """The camera turn that makes verticals vertical and horizontals horizontal. The verticals are taken as
    found; the horizontals' meeting point is moved the little it takes to be square to them."""
    down, side = _down(down), _right(side)
    forward = np.cross(side, down)
    if np.linalg.norm(forward) < 1e-9:
        return None
    forward /= np.linalg.norm(forward)
    if forward[2] < 0:
        forward = -forward
    side = np.cross(down, forward)
    turn = np.array([side, down, forward])             # sends side, down, forward to the x, y and z axes
    pitch = np.arcsin(min(max(turn[2, 1], -1.), 1.))
    return _sliders(pitch=pitch, yaw=atan2(-turn[2, 0], turn[2, 2]), roll=atan2(-turn[0, 1], turn[1, 1]))


def solve_level(lines):
    """The roll that makes the lines near vertical and near horizontal so (their weighted median lean)."""
    if len(lines) < 3:
        return None
    angle = np.arctan2(lines[:, 3] - lines[:, 1], lines[:, 2] - lines[:, 0])
    lean = (angle + np.pi / 4) % (np.pi / 2) - np.pi / 4        # from the nearer of vertical and horizontal
    keep = np.abs(lean) <= radians(ROLL_MOST * 1.5)
    if keep.sum() < 3:
        return None
    length = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1])[keep]
    order = np.argsort(lean[keep])
    middle = lean[keep][order][np.searchsorted(np.cumsum(length[order]), length.sum() / 2)]
    return _sliders(roll=-middle)


def solve(image, mode):
    """Slider values (vertical, horizontal, rotate) that make a finished frame upright in `mode`, or None when
    the photo does not have the lines for it."""
    lines, (width, height) = segments(image)
    if mode == 'level':
        return solve_level(lines)
    upright, level = _split(lines)
    a, b, length = _rays(lines, width, height)
    enough = .6 * hypot(width, height) / focal_length(width, height)       # 0.6 of a diagonal of agreeing lines
    down = meeting_point(a[upright], b[upright], length[upright])
    side = meeting_point(a[level], b[level], length[level]) if mode == 'full' else None
    down = down[0] if down is not None and down[1] >= enough else None
    side = side[0] if side is not None and side[1] >= enough else None
    found = None
    if mode == 'full' and down is not None and side is not None:
        found = solve_full(down, side)
    if found is None and down is not None and mode in ('vertical', 'full', 'auto'):
        found = solve_vertical(down)
    if found is None and mode == 'auto':
        found = solve_level(lines)
    return found


def from_guides(guides, width, height):
    """Slider values from lines the user drew along things that should be vertical or horizontal (fractions of
    the developed frame). Two or more of a kind give that kind's meeting point; one gives its direction."""
    if len(guides) < 2:
        return None
    lines = np.array([[x0 * width, y0 * height, x1 * width, y1 * height] for (x0, y0), (x1, y1) in guides], float)
    a, b, _ = _rays(lines, width, height)
    tall = np.abs(lines[:, 3] - lines[:, 1]) >= np.abs(lines[:, 2] - lines[:, 0])

    def meet(mask):
        if mask.sum() == 0:
            return None
        if mask.sum() == 1:                                   # one line: its direction, met at infinity
            along = (b[mask][0] - a[mask][0])
            return np.array([along[0], along[1], 0.]) / hypot(along[0], along[1])
        point = _fit(a[mask], b[mask], np.ones(int(mask.sum())))
        return point / np.linalg.norm(point)

    down, side = meet(tall), meet(~tall)
    if down is not None and side is not None:
        return solve_full(down, side)
    return solve_vertical(down) if down is not None else solve_horizontal(side)
