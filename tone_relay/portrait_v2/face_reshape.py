"""Feature reshaping driven by the 478-point mesh.

Each control moves a group of mesh vertices in the face's own axes (u: along the eye line, v: down the face,
unit: inter-ocular distance). Vertices of neighbouring features stay as anchors, so an eye edit cannot drag the
brow and a nose edit cannot drag the mouth. A side turned away from the camera is not edited.
"""
from dataclasses import dataclass, fields

import cv2
import numpy as np

from . import face_topology as T, warp

# name -> (label, has left/right)
CONTROLS = {
    'face_width': ('臉寬', False), 'cheekbones': ('顴骨', True), 'jaw': ('下頜', True), 'v_shape': ('V 臉', True),
    'chin_length': ('下巴長度', False), 'chin_width': ('下巴寬度', False),
    'brow_height': ('眉毛高度', True), 'brow_tilt': ('眉毛傾斜', True), 'brow_spacing': ('眉距', False), 'brow_thickness': ('眉毛粗細', True),
    'eye_size': ('眼睛大小', True), 'eye_width': ('眼寬', True), 'eye_height': ('眼高', True), 'eye_distance': ('眼距', False),
    'eye_tilt': ('眼睛傾斜', True), 'eye_position': ('眼睛上下', True),
    'nose_size': ('鼻子大小', False), 'nose_width': ('鼻翼寬度', False), 'nose_bridge': ('鼻樑寬度', False), 'nose_length': ('鼻子長度', False),
    'nose_tip': ('鼻尖位置', False),
    'mouth_size': ('嘴巴大小', False), 'mouth_width': ('嘴寬', False), 'mouth_height': ('嘴高', False), 'upper_lip': ('上唇厚度', False),
    'lower_lip': ('下唇厚度', False), 'smile': ('嘴角上揚', True), 'philtrum': ('人中長度', False),
}
GROUP_OF = {'face_width': 'face_shape', 'cheekbones': 'face_shape', 'jaw': 'face_shape', 'v_shape': 'face_shape', 'chin_length': 'face_shape',
            'chin_width': 'face_shape', 'brow_height': 'brows', 'brow_tilt': 'brows', 'brow_spacing': 'brows', 'brow_thickness': 'brows',
            'eye_size': 'eyes', 'eye_width': 'eyes', 'eye_height': 'eyes', 'eye_distance': 'eyes', 'eye_tilt': 'eyes', 'eye_position': 'eyes',
            'nose_size': 'nose', 'nose_width': 'nose', 'nose_bridge': 'nose', 'nose_length': 'nose', 'nose_tip': 'nose',
            'mouth_size': 'mouth', 'mouth_width': 'mouth', 'mouth_height': 'mouth', 'upper_lip': 'mouth', 'lower_lip': 'mouth',
            'smile': 'mouth', 'philtrum': 'mouth'}


def default_params():
    """{control: value} or {control: [left, right]}, all zero. Values are -1..1."""
    return {name: ([0., 0.] if sided else 0.) for name, (_, sided) in CONTROLS.items()}


def is_identity(params):
    return not params or all(not np.any(v) for v in params.values())


def _sets():
    eye = {s: set(T.EYE[s]) | set(T.IRIS[s]) for s in ('left', 'right')}
    brow = {s: set(T.BROW[s]) for s in ('left', 'right')}
    lips = set(T.LIPS_OUTER) | set(T.LIPS_INNER)
    nose = set(T.NOSE) | set(T.NOSE_BRIDGE) | set(T.NOSE_TIP) | set(T.NOSTRIL['left']) | set(T.NOSTRIL['right'])
    return eye, brow, lips, nose


EYE, BROW, LIPS, NOSE = _sets()
OVAL = set(T.OVAL)


class Frame:
    """Face-local axes measured from the mesh (so roll and manual corrections are followed)."""

    def __init__(self, face):
        m = face.mesh[:, :2].astype(np.float64)
        self.m = m
        u = m[263] - m[33]
        self.unit = float(np.linalg.norm(u))
        self.u = u / max(self.unit, 1e-6)
        self.v = np.array((-self.u[1], self.u[0]))
        if (m[152] - m[10]) @ self.v < 0:
            self.v = -self.v
        self.mid = .5 * (m[168] + m[2])
        self.height = float((m[152] - m[10]) @ self.v)
        self.visibility = face.visibility

    def local(self, pts):
        d = pts - self.mid
        return np.column_stack((d @ self.u, d @ self.v))

    def world(self, uv):
        return uv[:, :1] * self.u + uv[:, 1:] * self.v


GUARD = .10        # inter-ocular units over which an edit fades out before reaching a protected feature


def _falloff(m, indexes, sigma, blocked=(), guard=0.):
    """Weight of every mesh vertex for a group: 1 on the group, Gaussian with distance, and fading to exactly 0
    at protected features, so the edit thins out before a neighbour instead of stopping at a cliff."""
    idx = np.fromiter(indexes, int)
    d = np.linalg.norm(m[:, None] - m[idx][None], axis=2).min(1)
    w = np.exp(-.5 * (d / max(sigma, 1e-6)) ** 2)
    w[idx] = 1.
    if blocked:
        stop = np.fromiter(blocked, int)
        if guard > 0:
            t = np.clip(np.linalg.norm(m[:, None] - m[stop][None], axis=2).min(1) / guard, 0, 1)
            w *= t * t * (3 - 2 * t)
        w[stop] = 0.
    return w


def _side(params, name, side):
    value = params.get(name, 0.)
    if isinstance(value, (list, tuple)):
        return float(value[0 if side == 'left' else 1])
    return float(value)


def vertex_displacement(face, params, blocked=()):
    """478 x 2 displacement (analysis px) requested by `params`. Pure geometry.

    `blocked` lists mesh vertices that must not move (glasses, a hand on the face); edits fade out before them.
    """
    f = Frame(face)
    m, unit = f.m, f.unit
    uv = f.local(m)
    d = np.zeros((478, 2))

    def gate(side):
        vis = f.visibility[side]
        return 0. if vis < .35 else min(1., vis)

    def add(weight, duv):
        d[:] += f.world(duv) * weight[:, None]

    others_of_eye = lambda s: BROW['left'] | BROW['right'] | NOSE | LIPS | EYE['right' if s == 'left' else 'left']
    for side in ('left', 'right'):
        g = gate(side)
        sign = 1. if side == 'left' else -1.                       # subject-left is +u
        ring = np.fromiter(T.EYE[side], int)
        c = uv[ring].mean(0)
        rel = uv - c
        w = _falloff(m, EYE[side], .16 * unit, others_of_eye(side), GUARD * unit)
        size, width, height = (_side(params, k, side) * g for k in ('eye_size', 'eye_width', 'eye_height'))
        add(w, np.column_stack((rel[:, 0] * (.22 * size + .25 * width), rel[:, 1] * (.22 * size + .40 * height))))
        tilt = np.radians(12.) * _side(params, 'eye_tilt', side) * g * sign
        add(w, np.column_stack((rel[:, 0] * (np.cos(tilt) - 1) - rel[:, 1] * np.sin(tilt), rel[:, 0] * np.sin(tilt) + rel[:, 1] * (np.cos(tilt) - 1))))
        shift = np.array((sign * .06 * unit * float(params.get('eye_distance', 0.)) * g, -.05 * unit * _side(params, 'eye_position', side) * g))
        add(w, np.broadcast_to(shift, (478, 2)))
        # Brows: eyes, the other brow and the nose are anchors.
        bw = _falloff(m, BROW[side], .10 * unit, EYE['left'] | EYE['right'] | NOSE | BROW['right' if side == 'left' else 'left'], GUARD * unit)
        b = np.fromiter(T.BROW[side], int)
        bc = uv[b].mean(0)
        brel = uv - bc
        btilt = np.radians(10.) * _side(params, 'brow_tilt', side) * g * sign
        add(bw, np.column_stack((brel[:, 0] * (np.cos(btilt) - 1) - brel[:, 1] * np.sin(btilt),
                                 brel[:, 0] * np.sin(btilt) + brel[:, 1] * (np.cos(btilt) - 1) + brel[:, 1] * .45 * _side(params, 'brow_thickness', side) * g)))
        add(bw, np.broadcast_to(np.array((sign * .05 * unit * float(params.get('brow_spacing', 0.)) * g,
                                          -.07 * unit * _side(params, 'brow_height', side) * g)), (478, 2)))
        # Mouth corner.
        corner = T.POINTS[f'{side}_mouth_corner']
        cw = _falloff(m, (corner,), .13 * unit, NOSE | EYE['left'] | EYE['right'], GUARD * unit)
        add(cw, np.broadcast_to(np.array((sign * .015 * unit, -.07 * unit)) * _side(params, 'smile', side) * g, (478, 2)))
        # Contour, one side at a time: cheekbone, jaw and V-shape act on the oval and fade inward.
        contour = [i for i in T.OVAL if (uv[i, 0] > 0) == (side == 'left')]
        inner = EYE['left'] | EYE['right'] | BROW['left'] | BROW['right'] | NOSE | LIPS
        for name, lo, hi, gain in (('cheekbones', -.05, .32, .10), ('jaw', .30, .78, .11), ('v_shape', .45, 1.02, .12)):
            level = uv[:, 1] / max(f.height, 1e-6) + .42            # 0 at the forehead top, ~1 at the chin
            rows = [i for i in contour if lo <= level[i] <= hi]
            if not rows:
                continue
            cwt = _falloff(m, rows, .20 * unit, inner, GUARD * unit)
            amount = _side(params, name, side) * g
            if name == 'v_shape':
                amount = amount * np.clip((level - lo) / (hi - lo), 0, 1)
            add(cwt, np.column_stack((uv[:, 0] * gain * amount, np.zeros(478))))
    # Whole-face width: both sides of the contour.
    inner = EYE['left'] | EYE['right'] | BROW['left'] | BROW['right'] | NOSE | LIPS
    fw = _falloff(m, OVAL, .22 * unit, inner, GUARD * unit)
    add(fw, np.column_stack((uv[:, 0] * .10 * float(params.get('face_width', 0.)), np.zeros(478))))
    # Chin.
    chin = (152, 148, 377, 176, 400, 175, 199, 171, 396)
    cw = _falloff(m, chin, .22 * unit, LIPS | NOSE, GUARD * unit)
    cc = uv[list(chin)].mean(0)
    add(cw, np.column_stack(((uv[:, 0] - cc[0]) * .30 * float(params.get('chin_width', 0.)),
                             np.full(478, .12 * unit * float(params.get('chin_length', 0.))))))
    # Nose: the mouth and eyes are anchors.
    nw = _falloff(m, NOSE, .10 * unit, LIPS | EYE['left'] | EYE['right'] | BROW['left'] | BROW['right'], GUARD * unit)
    nc = uv[list(T.NOSE)].mean(0)
    nrel = uv - nc
    top = uv[168, 1]
    down = np.clip((uv[:, 1] - top) / max(uv[2, 1] - top, 1e-6), 0, 1.2)        # 0 at the nasion, 1 at the base
    size = float(params.get('nose_size', 0.))
    add(nw, np.column_stack((nrel[:, 0] * (.20 * size + .32 * float(params.get('nose_width', 0.)) * down ** 1.5
                                           + .35 * float(params.get('nose_bridge', 0.)) * np.clip(1 - down, 0, 1)),
                             nrel[:, 1] * .16 * size + .10 * unit * float(params.get('nose_length', 0.)) * down)))
    tw = _falloff(m, T.NOSE_TIP, .07 * unit, LIPS | EYE['left'] | EYE['right'], GUARD * unit)
    add(tw, np.broadcast_to(np.array((0., -.05 * unit * float(params.get('nose_tip', 0.)))), (478, 2)))
    # Mouth: the nose is an anchor; the chin follows only through the falloff.
    mw = _falloff(m, LIPS, .12 * unit, NOSE | EYE['left'] | EYE['right'], GUARD * unit)
    mc = uv[list(T.LIPS_OUTER)].mean(0)
    mrel = uv - mc
    msize = float(params.get('mouth_size', 0.))
    add(mw, np.column_stack((mrel[:, 0] * (.18 * msize + .22 * float(params.get('mouth_width', 0.))),
                             mrel[:, 1] * (.18 * msize + .35 * float(params.get('mouth_height', 0.)))
                             + .07 * unit * float(params.get('philtrum', 0.)))))
    upper = [i for i in (185, 40, 39, 37, 0, 267, 269, 270, 409)]
    lower = [i for i in (146, 91, 181, 84, 17, 314, 405, 321, 375)]
    uw = _falloff(m, upper, .035 * unit, NOSE | set(T.LIPS_INNER) | set(lower), .02 * unit)
    lw = _falloff(m, lower, .035 * unit, NOSE | set(T.LIPS_INNER) | set(upper), .02 * unit)
    add(uw, np.broadcast_to(np.array((0., -.035 * unit * float(params.get('upper_lip', 0.)))), (478, 2)))
    add(lw, np.broadcast_to(np.array((0., .035 * unit * float(params.get('lower_lip', 0.)))), (478, 2)))
    if len(blocked):
        stop = np.fromiter(blocked, int)
        t = np.clip(np.linalg.norm(m[:, None] - m[stop][None], axis=2).min(1) / (GUARD * unit), 0, 1)
        d *= (t * t * (3 - 2 * t))[:, None]
        d[stop] = 0.
    return d.astype(np.float32)


def region_of_interest(face, frame_size=None):
    low, high = face.mesh[:, :2].min(0), face.mesh[:, :2].max(0)
    pad = .45 * float(max(high - low))
    x0, y0, x1, y1 = low[0] - pad, low[1] - pad, high[0] + pad, high[1] + pad
    return (float(x0), float(y0), float(x1), float(y1))


def anchors(face, roi, others=(), extra=None):
    """Fixed points: a ring outside the head-and-hair zone, other people's faces inside the ROI, and occluders."""
    # The ring follows the hull of the whole mesh: on a profile the nose reaches beyond the face oval.
    hull = cv2.convexHull(face.mesh[:, :2].astype(np.float32))[:, 0]
    c = face.mesh[list(T.OVAL), :2].mean(0)
    steps = np.linspace(0, 1, 6, endpoint=False)
    dense = np.concatenate([hull[i] + steps[:, None] * (hull[(i + 1) % len(hull)] - hull[i]) for i in range(len(hull))])
    ring = c + (dense - c) * 1.5
    pts = [ring]
    x0, y0, x1, y1 = roi
    for other in others:
        m = other.mesh[::6, :2]
        keep = (m[:, 0] > x0) & (m[:, 0] < x1) & (m[:, 1] > y0) & (m[:, 1] < y1)
        if keep.any():
            pts.append(m[keep])
    if extra is not None and len(extra):
        pts.append(np.asarray(extra, np.float32))
    return np.concatenate(pts).astype(np.float32)


@dataclass(eq=False)
class Protection:
    """What must stay rigid on one face, and why. Built from parsing; the user can switch each item off."""
    blocked: tuple = ()             # mesh vertex indices
    anchor_points: np.ndarray | None = None
    glasses: bool = False
    hand: bool = False
    notes: tuple = ()


def glasses_zone(face):
    """Mesh vertices in the band a pair of glasses covers: brow line to under the eyes, across the face."""
    f = Frame(face)
    uv = f.local(f.m)
    brow = [i for s in ('left', 'right') for i in T.BROW[s]]
    under = [i for s in ('left', 'right') for i in T.EYE_BAG[s]]
    top, bottom = uv[brow, 1].min() - .04 * f.unit, uv[under, 1].max() + .02 * f.unit
    return tuple(int(i) for i in np.flatnonzero((uv[:, 1] >= top) & (uv[:, 1] <= bottom)))


def protection(person, *, glasses=None, hand=True):
    """Find glasses and hands on the face from the person's parsing. `glasses`: None = detect, True/False = forced."""
    from .parsing import INDEX
    face = person.face
    notes, blocked, points = [], set(), []
    labels = person.parsing
    x0, y0 = person.window[:2]
    mesh = face.mesh[:, :2]
    inside = None
    if labels is not None:
        xi = np.clip(np.rint(mesh[:, 0]).astype(int) - x0, 0, labels.shape[1] - 1)
        yi = np.clip(np.rint(mesh[:, 1]).astype(int) - y0, 0, labels.shape[0] - 1)
        inside = labels[yi, xi]
    found = False
    if glasses is None and labels is not None:
        zone = np.array(glasses_zone(face))
        bx0, by0 = np.floor(mesh[zone].min(0)).astype(int) - (x0, y0)
        bx1, by1 = np.ceil(mesh[zone].max(0)).astype(int) - (x0, y0)
        patch = labels[max(0, by0):max(0, by1), max(0, bx0):max(0, bx1)]
        found = bool(patch.size and (patch == INDEX['sunglasses']).mean() > .012)
    wearing = found if glasses is None else bool(glasses)
    if wearing:
        blocked.update(glasses_zone(face))
        notes.append('glasses: the eye band is kept rigid so the frame is not bent')
    covered = False
    if hand and inside is not None:
        on_hand = np.isin(inside, (INDEX['left_arm'], INDEX['right_arm']))
        if on_hand.sum() >= 4:
            covered = True
            blocked.update(int(i) for i in np.flatnonzero(on_hand))
            ys, xs = np.nonzero(np.isin(labels, (INDEX['left_arm'], INDEX['right_arm'])))
            roi = region_of_interest(face)
            keep = (xs + x0 > roi[0]) & (xs + x0 < roi[2]) & (ys + y0 > roi[1]) & (ys + y0 < roi[3])
            xs, ys = xs[keep], ys[keep]
            if len(xs):
                pick = np.linspace(0, len(xs) - 1, min(len(xs), 160)).astype(int)
                points.append(np.column_stack((xs[pick] + x0, ys[pick] + y0)).astype(np.float32))
            notes.append('a hand covers part of the face: that area is kept rigid')
    return Protection(tuple(sorted(blocked)), np.concatenate(points) if points else None, wearing, covered, tuple(notes))


def build_field(face, params, *, method='piecewise', others=(), protect=None):
    """One backward field for all active face controls of one person, or None when nothing is set."""
    if is_identity(params):
        return None
    blocked = protect.blocked if protect is not None else ()
    disp = vertex_displacement(face, params, blocked)
    if not np.any(disp):
        return None
    roi = region_of_interest(face)
    fixed = anchors(face, roi, others, protect.anchor_points if protect is not None else None)
    points = np.concatenate((face.mesh[:, :2], fixed)).astype(np.float32)
    displacement = np.concatenate((disp, np.zeros_like(fixed)))
    points, keep = np.unique(np.round(points, 2), axis=0, return_index=True)
    return warp.build(points, displacement[keep], roi, method=method)
