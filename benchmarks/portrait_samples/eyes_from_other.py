"""Sample only, not part of the program: 閉眼修復, the open eyes of another frame of the same scene.

    python benchmarks/portrait_samples/eyes_from_other.py SHUT.jpg OPEN.jpg --out FOLDER

Nothing is made up: the pixels of the eyes and lids come from the second photo (OPEN), which must show the same person a
moment earlier or later. No generative model; the networks are the program's own (faces, face mesh, person parts).

1. Judge (`judge`): glasses, hair across the eyes, heads turned differently, a face that is too small, light that falls
   differently, eyes that are not open in the second photo: then it says so and does nothing.
2. Align (`fit_eye`): for each eye an affine map from the points of the mesh around it, never from the lids themselves;
   then refined on the picture (ECC) on the skin around the eye.
3. Cut (`seam`): the eye with its lids and lashes, up to a path through the skin around it along which both photos differ
   least; hair of the photo stays in front.
4. Match: colour and brightness by a smooth field measured on the skin around the cut; grain by the difference in grain.
"""
import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path

import cv2
import numpy as np

from common import as_float, cut, facemesh, linear_to_lab, meshes, polygon, read, save, sheet, srgb_to_linear
from tone_relay import match_region
from tone_relay.color import linear_to_srgb, smoothstep, to_u16
from tone_relay.imaging import LUMA
from tone_relay.portrait_v2 import face_topology as T

EYE_PX = 26                     # the least width of an eye in either photo
TURNED = 9., 17.                # degrees between the two heads (turn and nod): weak from the first, refused from the second
SMALLER = .60, .38              # size of the face in the second photo over that in the first
LIGHT = .28, .55                # stops by which the light on the skin around the eye differs from place to place
OPEN, SHUT = .17, .15           # height over width of an open eye; below `SHUT` the first photo's eye is shut
SEAM = 4., 9.                   # OKLab x 100 between the two photos along the cut (90th percentile): weak, refused
GLASSES, HAIR = .40, .06        # share of the network's "accessories" (95th percentile), of hair over the eye
CELL = 220                      # px across an eye on which the alignment and the seam are worked out

# Points of the mesh around each eye that a blink does not move: the bridge and side of the nose, the corners, the
# cheekbone, below the eye, the temple. Not the lids, and the brows with little weight: they rise with the eye.
STILL = {'right': ((168, 6, 197, 122, 196, 193, 245, 244, 188, 174), (133, 33, 130, 243), (228, 229, 230, 231, 232, 233),
                   (35, 143, 111, 117, 118, 119, 120, 121, 116, 50, 101, 100, 47, 126), (105, 66, 107, 55, 70, 46, 63)),
         'left': ((168, 6, 197, 351, 419, 417, 465, 464, 412, 399), (362, 263, 359, 463), (448, 449, 450, 451, 452, 453),
                  (265, 372, 340, 346, 347, 348, 349, 350, 345, 280, 330, 329, 277, 355), (334, 296, 336, 285, 300, 276, 293))}
WEIGHT = (1., 1.2, .8, 1., .15)


@dataclass
class Verdict:
    grade: str = '可以用'                # 可以用 / 勉強 / 不行
    reasons: list = field(default_factory=list)
    numbers: dict = field(default_factory=dict)

    def weak(self, why):
        if self.grade != '不行':
            self.grade = '勉強'
        if why not in self.reasons:
            self.reasons.append(why)

    def refuse(self, why):
        self.grade = '不行'
        if why not in self.reasons:
            self.reasons.append(why)


def openness(face, side):
    m = facemesh.metrics(face)
    return m[f'{side}_eye_height'] / max(1e-3, m[f'{side}_eye_width'])


def is_shut(face):
    return max((openness(face, side) for side in ('right', 'left') if face.visibility[side] >= .35), default=1.) < SHUT


def eye_width(face, side):
    ring = face.mesh[list(T.EYE[side]), :2]
    return float(np.linalg.norm(ring[8] - ring[0]))


def parts_of(image, face):
    """The network's six classes around a face: (window origin, scale, planes)."""
    size = face.size
    h, w = image.shape[:2]
    x0, y0 = np.maximum(0, np.floor(face.box[:2] - (.45 * size, .55 * size))).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil(face.box[2:] + (.45 * size, .5 * size))).astype(int)
    k = min(1., 900 / max(x1 - x0, y1 - y0))
    part = cv2.resize(image[y0:y1, x0:x1], (round((x1 - x0) * k), round((y1 - y0) * k)), interpolation=cv2.INTER_AREA)
    planes = cv2.resize(match_region._read(part), (part.shape[1], part.shape[0]), interpolation=cv2.INTER_LINEAR)
    return (x0, y0), k, planes


def around(face, side):
    m = face.mesh[:, :2]
    return cv2.convexHull(np.float32(np.concatenate([m[list(T.EYE[side])], m[list(T.EYE_BAG[side])], m[list(T.BROW[side])]])))[:, 0]


def judge(first, second, face, other, covered=True):
    """Whether the eyes of `other` (in photo `second`) can go into `face` (in `first`). `covered`: look for glasses and
    hair with the network, which knows real people only (animated characters often have "accessories" for it)."""
    out = Verdict()
    sides = [s for s in ('right', 'left') if min(face.visibility[s], other.visibility[s]) >= .35]
    if not sides:
        out.refuse('兩張都要看得到同一隻眼睛')
        return out, ()
    if len(sides) == 1 and min(abs(face.yaw), abs(other.yaw)) < 62:     # (one eye open and the other still shut)
        out.refuse('頭轉得太多，只換得到一隻眼睛')
    widths = [(eye_width(face, s), eye_width(other, s)) for s in sides]
    out.numbers['eye_px'] = [[round(a), round(b)] for a, b in widths]
    if min(min(pair) for pair in widths) < EYE_PX:
        out.refuse(f'臉太小：眼睛寬不到 {EYE_PX} 像素')
    ratio = float(np.mean([b / a for a, b in widths]))
    out.numbers['size_ratio'] = round(ratio, 2)
    if ratio < SMALLER[1]:
        out.refuse('睜眼那張的臉小太多，放大會糊')
    elif ratio < SMALLER[0]:
        out.weak('睜眼那張的臉比較小，眼睛會比臉軟')
    turn, nod = other.yaw - face.yaw, other.pitch - face.pitch
    out.numbers['turned_deg'] = [round(turn, 1), round(nod, 1), round(other.roll - face.roll, 1)]
    if max(abs(turn), .8 * abs(nod)) > TURNED[1]:
        out.refuse(f'兩張的頭部角度差太多（左右 {turn:+.0f}°、上下 {nod:+.0f}°）')
    elif max(abs(turn), .8 * abs(nod)) > TURNED[0]:
        out.weak(f'頭部角度有差（左右 {turn:+.0f}°、上下 {nod:+.0f}°）')
    opened = [openness(other, s) for s in sides]
    before = [openness(face, s) for s in sides]
    out.numbers['open'] = [[round(a, 2), round(b, 2)] for a, b in zip(before, opened)]
    if min(opened) < OPEN:
        out.refuse('另一張的眼睛也沒有張開')
    for image, one, name in ((first, face, '這張'), (second, other, '另一張')) if covered else ():
        origin, k, planes = parts_of(image, one)
        for side in sides:
            zone = polygon(planes.shape[:2], around(one, side), origin, k) > .5
            ring = one.mesh[list(T.EYE[side]), :2]
            middle, wide = ring.mean(0), eye_width(one, side)
            eye = np.zeros(planes.shape[:2], np.uint8)
            cv2.ellipse(eye, tuple(int(v) for v in (middle - origin) * k), (max(2, int(.55 * wide * k)), max(2, int(.24 * wide * k))),
                        one.roll, 0, 360, 1, -1)
            if not zone.any() or not eye.any():
                continue
            worn, hair = float(np.quantile(planes[..., 5][zone], .95)), float((planes[..., 1][eye > 0] > .5).mean())
            if worn > GLASSES and f'{name}有眼鏡或遮到眼睛的東西' not in out.reasons:
                out.refuse(f'{name}有眼鏡或遮到眼睛的東西')
            if hair > HAIR and f'{name}的頭髮蓋到眼睛' not in out.reasons:
                out.refuse(f'{name}的頭髮蓋到眼睛')
    return out, tuple(sides)


def fit_points(p, q, w):
    """The affine map p -> q (2 x 3) that fits best, fitted again without the points that lie off."""
    a = np.column_stack((p, np.ones(len(p))))
    weight = np.asarray(w, np.float64)
    keep = np.ones(len(p))
    for _ in range(4):
        m = a * (weight * keep)[:, None]
        solved = np.linalg.solve(m.T @ a + 1e-6 * np.eye(3), m.T @ q)
        off = np.linalg.norm(q - a @ solved, axis=1)
        scale = np.median(off) + 1e-3
        keep = 1 / (1 + np.square(off / (2.5 * scale)))
    return solved.T, float(np.sqrt(np.average(np.square(off), weights=weight * keep)))


def fit_eye(face, other, side):
    """Affine map from the first photo to the second around one eye, from the points a blink does not move."""
    a, b, w = [], [], []
    middle = face.mesh[list(T.EYE[side]), :2].mean(0)
    wide = eye_width(face, side)
    for part, weight in zip(STILL[side], WEIGHT):
        for i in part:
            near = np.exp(-np.square(np.linalg.norm(face.mesh[i, :2] - middle) / (1.5 * wide)))
            a.append(face.mesh[i, :2]), b.append(other.mesh[i, :2]), w.append(weight * near)
    move, off = fit_points(np.float64(a), np.float64(b), w)
    # Six numbers from points on a face that may also smile: held near the turn, size and place of the whole eye pair.
    both = [i for s in ('right', 'left') for part in STILL[s][:3] for i in part]
    whole, _ = cv2.estimateAffinePartial2D(face.mesh[both, :2], other.mesh[both, :2], method=cv2.LMEDS)
    if whole is not None:
        turn = whole[:, :2]
        change = np.linalg.inv(turn) @ move[:, :2]
        u, s, v = np.linalg.svd(change)
        s = np.clip(s, .86, 1.16)
        linear = turn @ (u @ np.diag(s) @ v)
        move = np.column_stack((linear, move @ np.append(middle, 1) - linear @ middle))
    return move, off / wide


@dataclass
class Cell:
    """A square window around one eye, turned upright: the frame in which everything is worked out."""
    to_photo: np.ndarray            # 2 x 3, from the cell to the first photo
    to_other: np.ndarray            # 2 x 3, from the cell to the second photo
    side: int
    unit: float                     # px of the cell to the width of the eye


def join(a, b):
    """First `b`, then `a` (both 2 x 3)."""
    full = np.vstack((a, (0, 0, 1))) @ np.vstack((b, (0, 0, 1)))
    return full[:2]


def look(image, move, side):
    """The cell's view of a photo, in linear light; reduced first where the photo is much finer."""
    fine = np.sqrt(abs(np.linalg.det(move[:, :2])))
    corners = np.array(((0, 0, 1), (side, 0, 1), (0, side, 1), (side, side, 1))) @ move.T
    h, w = image.shape[:2]
    x0, y0 = np.maximum(0, np.floor(corners.min(0)) - 8).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil(corners.max(0)) + 8).astype(int)
    part = srgb_to_linear(as_float(image[y0:y1, x0:x1]))
    if fine > 1.15:
        part = cv2.GaussianBlur(part, (0, 0), .42 * np.sqrt(fine * fine - 1))
    moved = move - np.array(((0, 0, x0), (0, 0, y0)))
    return cv2.warpAffine(part, moved, (side, side), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


def points_in(move, points):
    """Photo points in the cell."""
    return cv2.transform(np.float64(points)[None], cv2.invertAffineTransform(move))[0]


def zones(cell, face, other, side):
    """In the cell: (must, may), what has to come from the second photo (both eyes' openings, lashes and lids) and how far
    the cut may reach: up to the brows, to the nose, below the eye."""
    u, n = cell.unit, cell.side
    mine, theirs = points_in(cell.to_photo, face.mesh[:, :2]), points_in(cell.to_other, other.mesh[:, :2])
    ring = [mine[list(T.EYE[side])], theirs[list(T.EYE[side])]]
    for one in ring[:2]:                                                # (the lashes go on beyond the outer corner)
        ring.append(one[:1] + .16 * (one[:1] - one[8:9]))
    ring = np.concatenate(ring)
    eye = polygon((n, n), cv2.convexHull(np.float32(ring))[:, 0]) > .5
    grow = lambda mask, x, up, down: cv2.dilate(mask.astype(np.uint8), oval(x * u, up * u, down * u)) > 0     # noqa: E731
    must, may = grow(eye, .12, .20, .10), grow(eye, .36, .46, .36)
    brows = []
    for points in (mine, theirs):                                       # below the lower edge of both brows
        chain = points[list(T.BROW[side][5:])]
        chain = chain[np.argsort(chain[:, 0])]
        brows.append(np.interp(np.arange(n), chain[:, 0], chain[:, 1]))
    low = np.maximum(*brows) + .04 * u
    keep = np.arange(n)[:, None] > low[None]
    may &= keep | must
    top = points_in(cell.to_photo, face.mesh[[168, 6, 197], :2])        # not over the bridge of the nose
    xs = np.interp(np.arange(n), *(top[np.argsort(top[:, 1])].T[::-1]))
    inner = np.arange(n)[None] > xs[:, None] + .03 * u if mine[33 if side == 'right' else 263, 0] > xs.mean() \
        else np.arange(n)[None] < xs[:, None] - .03 * u
    return must & inner, (may | must) & inner


def oval(x, up, down):
    """A structuring element that reaches `up` px upwards, `down` px downwards and `x` px to both sides."""
    a, b, c = max(1, round(x)), max(1, round(up)), max(1, round(down))
    r = max(b, c)
    ys, xs = np.mgrid[-r:r + 1, -a:a + 1]
    # (dilation looks at the mirrored element: a point is reached from an eye below it when the element extends below)
    return np.uint8(np.square(xs / a) + np.square(ys / np.where(ys > 0, b, c)) <= 1)


def field_of(ratio, weight, u):
    """A smooth colour field over the cell from its values on the skin around the cut: near ones count most."""
    total, value = np.full(weight.shape, 1e-5, np.float32), np.median(ratio[weight > .5], axis=0)[None, None] * np.float32(1e-5)
    value = np.broadcast_to(value, ratio.shape).copy()
    for reach, share in ((.10, 1.), (.22, .15), (.50, .02)):
        total += share * cv2.GaussianBlur(weight, (0, 0), reach * u)
        value += share * cv2.GaussianBlur(ratio * weight[..., None], (0, 0), reach * u)
    return value / total[..., None]


def seam(cost, must, may):
    """The closed path around `must` inside `may` with the least cost, as a mask of what lies within it: a shortest path
    in polar coordinates about the middle of `must`."""
    ys, xs = np.nonzero(must)
    cy, cx = ys.mean(), xs.mean()
    rays, depth = 256, 160
    angle = np.arange(rays) * 2 * np.pi / rays
    reach = np.zeros((rays, 2))
    far = np.hypot(*must.shape)
    steps = np.arange(0, far, .5)
    for i, a in enumerate(angle):
        px = np.clip(np.round(cx + steps * np.cos(a)).astype(int), 0, must.shape[1] - 1)
        py = np.clip(np.round(cy + steps * np.sin(a)).astype(int), 0, must.shape[0] - 1)
        reach[i] = steps[np.flatnonzero(must[py, px])[-1]] + 1, steps[np.flatnonzero(may[py, px])[-1]]
    reach[:, 1] = np.maximum(reach[:, 1], reach[:, 0] + 1)
    part = np.linspace(0, 1, depth)
    radius = reach[:, :1] + part[None] * (reach[:, 1:] - reach[:, :1])
    seen = cv2.remap(cost.astype(np.float32), np.float32(cx + radius * np.cos(angle)[:, None]),
                     np.float32(cy + radius * np.sin(angle)[:, None]), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    seen = seen + .02 * np.abs(part - .5)[None]
    best = None
    step = 4
    for start in (0, rays // 2):                                        # (twice, so that the ends meet)
        rolled, rad = np.roll(seen, -start, 0), np.roll(radius, -start, 0)
        total = rolled[0] if best is None else rolled[0] + 1e3 * (np.arange(depth) != best[start])
        total, came = total.copy(), []
        for i in range(1, rays):
            options = np.full((2 * step + 1, depth), np.inf)
            for k in range(-step, step + 1):
                source = np.arange(depth) + k
                ok = (source >= 0) & (source < depth)
                options[k + step, ok] = total[source[ok]] + .01 * abs(k) + .15 * np.square((rad[i, ok] - rad[i - 1, source[ok]]) / 6)
            pick = options.argmin(0)
            came.append(np.arange(depth) + pick - step)
            total = options.min(0) + rolled[i]
        path = [int((total + (1e3 * (np.abs(np.arange(depth) - best[start]) > step) if best is not None else 0)).argmin())]
        for back in reversed(came):
            path.append(int(back[path[-1]]))
        best = np.roll(np.array(path[::-1]), start)
    r = radius[np.arange(rays), best]
    for _ in range(2):
        r = np.maximum((np.roll(r, 1) + 2 * r + np.roll(r, -1)) / 4, reach[:, 0])
    line = np.stack((cx + r * np.cos(angle), cy + r * np.sin(angle)), 1)
    return line


def grain(image, weight):
    """The size of the finest texture of each channel where `weight`, robust against edges."""
    fine = image - cv2.GaussianBlur(image, (0, 0), 1.)
    return 1.4826 * np.median(np.abs(fine[weight]), axis=0) if weight.sum() > 50 else np.zeros(3)


def move_eye(first, second, out, face, other, side, verdict, trace=None, strict=True):
    """Put one eye of the second photo into `out` (float, sRGB, a copy of the first)."""
    ring = face.mesh[list(T.EYE[side]), :2]
    wide, middle = eye_width(face, side), ring[[0, 8]].mean(0)
    move, off = fit_eye(face, other, side)
    axis = face.mesh[263, :2] - face.mesh[33, :2]
    angle = np.arctan2(axis[1], axis[0])
    n = 3 * CELL
    k = wide / CELL
    turn = np.array(((np.cos(angle), -np.sin(angle)), (np.sin(angle), np.cos(angle)))) * k
    to_photo = np.column_stack((turn, middle - turn @ (n / 2, n / 2)))
    cell = Cell(to_photo, join(move, to_photo), n, CELL)
    must, may = zones(cell, face, other, side)
    if not must.any():
        verdict.refuse('眼睛的範圍找不到')
        return
    mine = look(first, cell.to_photo, n)
    beyond = [float((must & (polygon((n, n), points_in(to, one.mesh[list(T.OVAL), :2])) < .5)).sum() / must.sum())
              for to, one in ((cell.to_photo, face), (cell.to_other, other))]
    verdict.numbers.setdefault('beyond_face', []).append([round(v, 3) for v in beyond])
    if max(beyond) > .04:
        verdict.weak('一隻眼睛貼著臉的輪廓')

    # Refine on the picture: the skin around the eye, which a blink leaves as it is.
    u = cell.unit
    near = cv2.dilate(np.uint8(may), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(.9 * u) | 1, int(.9 * u) | 1)))
    ring_mask = np.uint8((near > 0) & ~(cv2.dilate(np.uint8(must), np.ones((int(.10 * u), int(.10 * u)), np.uint8)) > 0))
    hidden = np.zeros((n, n), np.uint8)                                 # lids and brow move with the blink
    m = points_in(cell.to_photo, face.mesh[:, :2])
    t = points_in(cell.to_other, other.mesh[:, :2])
    lid = np.concatenate((m[list(T.BROW[side])], t[list(T.BROW[side])], m[list(T.EYE[side])], t[list(T.EYE[side])]))
    cv2.fillConvexPoly(hidden, cv2.convexHull(np.int32(lid)), 1)
    ring_mask[cv2.dilate(hidden, np.ones((int(.08 * u), int(.08 * u)), np.uint8)) > 0] = 0
    small = 2
    gray = lambda v: cv2.resize(plain(v, u), None, fx=1 / small, fy=1 / small, interpolation=cv2.INTER_AREA)      # noqa: E731
    warp = np.eye(2, 3, dtype=np.float32)
    theirs = look(second, cell.to_other, n)
    found = 0.
    try:
        found, warp = cv2.findTransformECC(gray(mine), gray(theirs), warp, cv2.MOTION_AFFINE,
                                           (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-5),
                                           cv2.resize(ring_mask, None, fx=1 / small, fy=1 / small, interpolation=cv2.INTER_NEAREST), 5)
    except cv2.error:
        found = 0.
    warp = warp.astype(np.float64)
    warp[:, 2] = small * warp[:, 2] + (small - 1) / 2 * (warp[:, :2].sum(1) - 1)
    corners = np.float64(((n / 2 - u / 2, n / 2), (n / 2 + u / 2, n / 2), (n / 2, n / 2 - u / 4), (n / 2, n / 2 + u / 4)))
    shift = np.linalg.norm(cv2.transform(corners[None], warp)[0] - corners, axis=1).max() / u
    used = found > .55 and shift < (.20 if found > .85 else .12)
    if used:                                                            # (not all the way: the ring says less about its middle)
        warp = np.eye(2, 3) + .7 * (warp - np.eye(2, 3))
        cell.to_other = join(cell.to_other, warp)
        theirs = look(second, cell.to_other, n)
        must, may = zones(cell, face, other, side)
    else:                                                               # (all eyes that were off by a tenth of their width)
        verdict.weak('皮膚上沒有足夠的細節可以確認對準')
    verdict.numbers.setdefault('align', []).append(dict(points=round(off, 3), picture=round(float(found), 2),
                                                        moved=round(float(shift), 3), used=bool(used)))

    # Colour: how far apart the two photos are on the skin around the cut, in stops.
    floor = np.float32(.0015)
    apart = np.log2(np.maximum(mine, floor)) - np.log2(np.maximum(theirs, floor))
    soft = cv2.GaussianBlur(apart, (0, 0), .03 * u)
    skin = (may & ~cv2.dilate(np.uint8(must), np.ones((5, 5), np.uint8)).astype(bool))
    wider = cv2.dilate(np.uint8(may), np.ones((int(.12 * u), int(.12 * u)), np.uint8)) > 0
    skin |= wider & ~may & (np.arange(n)[:, None] > n / 2)
    level = np.median(soft[skin], axis=0)
    odd = np.abs(soft - level).max(-1)
    weight = skin * (1 - smoothstep(.45, .9, odd)) * (1 - smoothstep(.12, .4, np.abs(apart - soft).max(-1)))
    weight = weight.astype(np.float32)
    if weight.sum() < 200:
        verdict.refuse('眼睛旁邊沒有可以對顏色的皮膚')
        return
    change = field_of(soft, weight, u)
    uneven = float(np.sqrt(np.average(np.square((soft - level) @ LUMA), weights=weight)))
    verdict.numbers.setdefault('light_uneven_stops', []).append(round(uneven, 2))
    verdict.numbers.setdefault('light_level_stops', []).append([round(float(v), 2) for v in level])
    if uneven > LIGHT[1]:
        verdict.refuse('兩張的光線差太多')
        return
    if uneven > LIGHT[0]:
        verdict.weak('光線有差')
    matched = np.exp2(np.log2(np.maximum(theirs, 0) + 1e-6) + change)

    # The cut.
    a, b = linear_to_srgb(np.clip(mine, 0, 1)), linear_to_srgb(np.clip(matched, 0, 1))
    cost = cv2.GaussianBlur(np.abs(a - b).max(-1), (0, 0), .012 * u)
    line = seam(cost, must, may)
    inside = np.zeros((n, n), np.uint8)
    cv2.fillPoly(inside, [np.round(line * 16).astype(np.int32)], 1, 8, 4)
    alpha = cv2.distanceTransform(np.pad(inside, 1), cv2.DIST_L2, 5)[1:-1, 1:-1] / u
    alpha = smoothstep(0., .075, alpha).astype(np.float32)

    step = 100 * np.linalg.norm(cv2.GaussianBlur(linear_to_lab(np.clip(mine, 0, 1)) - linear_to_lab(np.clip(matched, 0, 1)),
                                                 (0, 0), .015 * u), axis=-1)
    along = step[tuple(np.clip(np.round(line).astype(int), 0, n - 1).T[::-1])]
    verdict.numbers.setdefault('seam', []).append([round(float(np.median(along)), 2), round(float(np.quantile(along, .95)), 2)])
    if strict and np.quantile(along, .9) > SEAM[1]:
        verdict.refuse('接合的邊緣對不起來')
        return
    if np.quantile(along, .9) > SEAM[0]:
        verdict.weak('接合的邊緣看得出一點差別')

    # Back to the photo, at its own size: the second photo is read once, straight into the pixels of the first.
    box = cv2.transform(np.float64(line)[None], cell.to_photo)[0]
    h, w = first.shape[:2]
    x0, y0 = np.maximum(0, np.floor(box.min(0)) - 4).astype(int)
    x1, y1 = np.minimum((w, h), np.ceil(box.max(0)) + 5).astype(int)
    size = (int(x1 - x0), int(y1 - y0))
    from_photo = join(cv2.invertAffineTransform(cell.to_photo), np.array(((1, 0, x0), (0, 1, y0)), np.float64))
    lay = lambda plane: cv2.warpAffine(plane, from_photo, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,   # noqa: E731
                                       borderMode=cv2.BORDER_REPLICATE)
    a_full, change_full = lay(alpha), lay(change.astype(np.float32))
    direct = join(cell.to_other, from_photo)
    fine = np.sqrt(abs(np.linalg.det(direct[:, :2])))
    corner = np.array(((0, 0, 1), (size[0], 0, 1), (0, size[1], 1), (size[0], size[1], 1))) @ direct.T
    hh, ww = second.shape[:2]
    u0, v0 = np.maximum(0, np.floor(corner.min(0)) - 8).astype(int)
    u1, v1 = np.minimum((ww, hh), np.ceil(corner.max(0)) + 8).astype(int)
    part = srgb_to_linear(as_float(second[v0:v1, u0:u1]))
    if fine > 1.15:
        part = cv2.GaussianBlur(part, (0, 0), .42 * np.sqrt(fine * fine - 1))
    new = cv2.warpAffine(part, direct - np.array(((0, 0, u0), (0, 0, v0))), size, flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_REPLICATE)
    new = linear_to_srgb(np.clip(np.maximum(new, 0) * np.exp2(change_full), 0, 1))
    old = out[y0:y1, x0:x1]

    # Grain: the skin around the cut has it in both photos; what is missing is added, what is too much is taken off a little.
    test = lay(weight) > .8
    have, want = grain(new, test), grain(old, test)
    verdict.numbers.setdefault('grain', []).append([round(1e3 * float(v.mean()), 2) for v in (want, have)])
    if have.mean() > 1.25 * want.mean() and have.mean() > .002:
        s = min(.75, .45 * np.sqrt(np.square(have.mean() / max(want.mean(), 1e-4)) - 1))
        new = cv2.GaussianBlur(new, (0, 0), s)
    elif want.mean() > 1.1 * have.mean():
        lack = np.sqrt(np.maximum(np.square(want) - np.square(have), 0))
        noise = cv2.GaussianBlur(np.random.default_rng(7).normal(0, 1, new.shape).astype(np.float32), (0, 0), .45)
        size_of = grain(noise, np.ones(noise.shape[:2], bool))
        tone = np.sqrt(np.clip(new @ LUMA, .02, 1) / max(float(np.median((old @ LUMA)[test])), .05))
        new = new + noise / size_of * lack * np.clip(tone, .5, 1.4)[..., None]
    out[y0:y1, x0:x1] = old + (new - old) * a_full[..., None]
    if trace is not None:
        trace.append(dict(side=side, box=(int(x0), int(y0), int(x1), int(y1)), alpha=a_full, to_other=join(cell.to_other, cv2.invertAffineTransform(cell.to_photo)),
                          line=box, wide=wide))


def plain(linear, u):
    """Brightness without its level and its slow slopes, for comparing two photos in different light."""
    tone = np.log2(np.maximum(linear @ LUMA, np.float32(.002))).astype(np.float32)
    tone = cv2.GaussianBlur(tone, (0, 0), .008 * u) - cv2.GaussianBlur(tone, (0, 0), .25 * u)
    return np.clip(tone, -1.2, 1.2) + 2


def pair(face, others, shape, shape_other):
    """The face of the second photo that stands at the same place, in fractions of the frame."""
    middle = lambda f, s: (f.box[:2] + f.box[2:]) / 2 / s[::-1]                                     # noqa: E731
    size = lambda f, s: f.size / max(s)                                                             # noqa: E731
    if not others:
        return None
    cost = [np.linalg.norm(middle(face, np.array(shape)) - middle(o, np.array(shape_other)))
            + .5 * abs(np.log(size(face, shape) / size(o, shape_other))) for o in others]
    return others[int(np.argmin(cost))]


def repair(first, second, which=None, trace=None, covered=True, strict=True):
    """(the first photo with the open eyes of the second, a verdict for each face that was looked at)."""
    faces, others = meshes(first), meshes(second)
    if which is not None:
        faces = [faces[which]] if which < len(faces) else []
    else:
        faces = [f for f in faces if is_shut(f)]
    out = as_float(first).copy()
    verdicts = []
    for face in faces:
        other = pair(face, others, first.shape[:2], second.shape[:2])
        if other is None:
            verdict = Verdict()
            verdict.refuse('另一張找不到臉')
        else:
            verdict, sides = judge(first, second, face, other, covered)
            kept, own = out.copy(), []
            if verdict.grade != '不行':
                for side in sides:
                    move_eye(first, second, out, face, other, side, verdict, own, strict)
            if verdict.grade == '不行':
                out = kept
            if trace is not None:
                trace += own
        verdicts.append(verdict)
    return to_u16(np.clip(out, 0, 1)), verdicts


def eyes_box(face, pad=.55):
    m = face.mesh[:, :2]
    points = m[[33, 263, 105, 334, 50, 280]]
    lo, hi = points.min(0), points.max(0)
    wide = float(np.linalg.norm(m[263] - m[33]))
    c = (lo + hi) / 2
    return c[0] - (.5 + pad) * wide, c[1] - (.35 + .5 * pad) * wide, c[0] + (.5 + pad) * wide, c[1] + (.35 + .5 * pad) * wide


def compared(first, second, out, face, other, title, notes=(), width=2000):
    """閉眼, 睜眼, 結果 and the change side by side, and the eyes enlarged, on one labelled sheet."""
    window, theirs = eyes_box(face, .75), eyes_box(other, .75) if other is not None else eyes_box(face, .75)
    near = eyes_box(face, .16)
    size = lambda b, w: (w, round(w * (b[3] - b[1]) / (b[2] - b[0])))                                # noqa: E731
    change = np.uint8(np.clip(np.abs(as_float(out) - as_float(first)) * 3, 0, 1) * 255)
    top = [(cut(first, window, size(window, 800)), '原圖（閉眼）'), (cut(second, theirs, size(window, 800)), '同場另一張（睜眼）'),
           (cut(out, window, size(window, 800)), '結果'), (cut(change, window, size(window, 800)), '變化（放大 3 倍）')]
    low = [(cut(first, near, size(near, 1100)), '原圖，眼睛放大'), (cut(out, near, size(near, 1100)), '結果，眼睛放大')]
    return sheet([top, low], title, notes, width), top, low


def main():
    ask = argparse.ArgumentParser(description='閉眼修復 sample')
    ask.add_argument('shut', help='眼睛閉著、要修的照片')
    ask.add_argument('open', help='同一場、同一個人睜著眼睛的另一張')
    ask.add_argument('--out', default='eyes-samples')
    ask.add_argument('--face', type=int, help='只修第幾張臉（0 是最大的）；不寫就修所有閉眼的臉')
    given = ask.parse_args()
    first, second = read(given.shut), read(given.open)
    out, verdicts = repair(first, second, given.face)
    if not verdicts:
        print('這張沒有找到閉著的眼睛')
        return
    for i, one in enumerate(verdicts):
        print(f'臉 {i}：{one.grade}', '；'.join(one.reasons), json.dumps(one.numbers, ensure_ascii=False))
    if any(one.grade != '不行' for one in verdicts):
        path = Path(given.out) / f'{Path(given.shut).stem}_睜眼.jpg'
        save(path, out, 95)
        print(path)
        faces = meshes(first)
        face = faces[given.face] if given.face is not None else next(f for f in faces if is_shut(f))
        other = pair(face, meshes(second), first.shape[:2], second.shape[:2])
        save(path.with_name(f'{Path(given.shut).stem}_對照.jpg'), compared(first, second, out, face, other, Path(given.shut).stem)[0])


if __name__ == '__main__':
    main()
