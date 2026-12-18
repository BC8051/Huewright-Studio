"""Dense face geometry: 478-point mesh, head pose, per-side visibility and semantic regions."""
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import face_topology as T, models

SIDE = 256


@dataclass(eq=False)
class Face:
    mesh: np.ndarray                 # 478x3: x, y image pixels; z in the same pixel scale (smaller = nearer)
    score: float                     # mesh model face probability
    box: np.ndarray                  # x0, y0, x1, y1
    roll: float
    yaw: float
    pitch: float
    visibility: dict                 # {'left': 0..1, 'right': 0..1}
    agreement: float | None          # mean distance to RTMW face points / interocular; None when unavailable
    confidence: float
    source: str = 'mesh'             # 'mesh' or 'sparse' (RTMW 68 points only)
    reasons: tuple = ()
    sparse: np.ndarray | None = None  # 68x2 iBUG points when available

    @property
    def interocular(self):
        return float(np.linalg.norm(self.mesh[263, :2] - self.mesh[33, :2]))

    @property
    def size(self):
        return float(max(self.box[2] - self.box[0], self.box[3] - self.box[1]))


def _predict(rgb, center, angle, side):
    to_model = cv2.getRotationMatrix2D((float(center[0]), float(center[1])), angle, SIDE / side)
    to_model[:, 2] += SIDE / 2 - np.asarray(center, np.float64)
    roi = cv2.warpAffine(rgb, to_model, (SIDE, SIDE), flags=cv2.INTER_LINEAR if side < 2 * SIDE else cv2.INTER_AREA)
    net = models.session('face_mesh')
    out = net.run(None, {net.get_inputs()[0].name: np.ascontiguousarray(roi.astype(np.float32)[None] / 255)})
    raw = out[0].reshape(478, 3).astype(np.float32)
    inverse = cv2.invertAffineTransform(to_model)
    xy = cv2.transform(raw[None, :, :2], inverse)[0]
    logit = float(np.ravel(out[1])[0])
    mesh = np.column_stack((xy, raw[:, 2] * side / SIDE)).astype(np.float32)
    return mesh, 1 / (1 + np.exp(-np.clip(logit, -60, 60)))


def _roi_from_mesh(mesh):
    eyes = mesh[263, :2] - mesh[33, :2]
    angle = float(np.degrees(np.arctan2(eyes[1], eyes[0])))
    low, high = mesh[:, :2].min(0), mesh[:, :2].max(0)
    return (low + high) / 2, angle, 1.5 * float(max(high - low))


def head_pose(mesh):
    """Roll/yaw/pitch in degrees. Yaw > 0: nose toward image right. Pitch > 0: looking up.

    Yaw blends mesh depth with a 2D nose-offset ratio, because mesh depth alone under-reads strong turns.
    """
    x = mesh[263] - mesh[33]
    y = mesh[152] - mesh[10]
    roll = float(np.degrees(np.arctan2(x[1], x[0])))
    yaw_depth = float(np.degrees(np.arctan2(x[2], np.hypot(x[0], x[1]))))
    axis = x[:2] / max(1e-5, np.linalg.norm(x[:2]))
    nose = float((mesh[4, :2] - mesh[234, :2]) @ axis)
    width = float((mesh[454, :2] - mesh[234, :2]) @ axis)
    ratio = np.clip(2 * nose / max(1e-5, width) - 1, -1, 1)
    yaw_flat = float(np.degrees(np.arcsin(ratio)))
    yaw = yaw_flat if yaw_depth * yaw_flat < 0 else .5 * (yaw_depth + yaw_flat)
    pitch = float(np.degrees(np.arctan2(-y[2], np.hypot(y[0], y[1]))))
    return roll, yaw, pitch


def _visibility(yaw):
    # The side turned away is foreshortened first, then self-occluded.
    hidden = float(np.clip((abs(yaw) - 28) / 30, 0, 1))
    far = 'left' if yaw > 0 else 'right'
    return {far: 1 - hidden, ('right' if far == 'left' else 'left'): 1.}


def from_sparse(rgb, ibug, scores, *, refine=True):
    """Fit the mesh from RTMW's 68 face points (the body<->face association comes from the same person)."""
    good = scores >= .35
    if good.sum() < 30:
        return None
    pts = ibug[good]
    low, high = pts.min(0), pts.max(0)
    extent = float(max(high - low))
    if extent < 14:
        return None
    eyes = ibug[42:48].mean(0) - ibug[36:42].mean(0)
    angle = float(np.degrees(np.arctan2(eyes[1], eyes[0])))
    up = np.array((np.sin(np.radians(angle)), -np.cos(np.radians(angle))), np.float32)
    center = (low + high) / 2 + up * .12 * extent
    return fit(rgb, center, angle, 1.72 * extent, sparse=ibug, sparse_scores=scores, refine=refine)


def from_detector(rgb, row):
    """Fit from a YuNet row (x, y, w, h, 5 landmarks) for faces whose body was not found."""
    x, y, w, h = row[:4]
    eyes = row[6:8] - row[4:6]
    if eyes[0] < 0:
        eyes = -eyes
    angle = float(np.degrees(np.arctan2(eyes[1], eyes[0])))
    return fit(rgb, np.array((x + .5 * w, y + .47 * h), np.float32), angle, 1.5 * max(w, h))


def fit(rgb, center, angle, side, *, sparse=None, sparse_scores=None, refine=True):
    mesh, score = _predict(rgb, center, angle, side)
    if refine and score > .5:
        # Second pass on a mesh-aligned crop: the usual tracking refinement, it tightens small or tilted faces.
        again, better = _predict(rgb, *_roi_from_mesh(mesh))
        if better >= score - .05:
            mesh, score = again, better
    if not np.isfinite(mesh).all():
        return None
    reasons = []
    agreement = None
    if sparse is not None:
        keys = [k for k in T.IBUG_CHECK if sparse_scores is None or sparse_scores[k] >= .5]
        if len(keys) >= 5:
            inter = max(2., float(np.linalg.norm(sparse[36:42].mean(0) - sparse[42:48].mean(0))))
            delta = np.linalg.norm(mesh[[T.IBUG_CHECK[k] for k in keys], :2] - sparse[keys], axis=1)
            agreement = float(np.median(delta) / inter)
    roll, yaw, pitch = head_pose(mesh)
    low, high = mesh[:, :2].min(0), mesh[:, :2].max(0)
    confidence = float(score)
    if agreement is not None:
        confidence *= float(np.clip(1.35 - 2.2 * agreement, .15, 1))
        if agreement > .22:
            reasons.append('mesh disagrees with whole-body face points')
    if max(high - low) < 40:
        confidence *= .8
        reasons.append('small face: under 40 px')
    if abs(yaw) > 55:
        confidence *= .75
        reasons.append('strong profile: far side not visible')
    if score < .5:
        reasons.append('mesh model not confident this is a face')
    return Face(mesh, float(score), np.concatenate((low, high)).astype(np.float32), roll, yaw, pitch,
                _visibility(yaw), agreement, confidence, reasons=tuple(reasons), sparse=sparse)


def _poly(mesh, indexes):
    return mesh[list(indexes), :2]


def regions(face, *, min_visibility=.35):
    """Named polygons/polylines measured from the mesh. Hidden-side features are returned as not editable."""
    mesh = face.mesh
    out = {}

    def add(name, indexes, kind='polygon', side=None):
        vis = 1. if side is None else face.visibility[side]
        out[name] = {'points': _poly(mesh, indexes), 'kind': kind, 'source': 'mesh', 'side': side,
                     'visibility': vis, 'editable': bool(vis >= min_visibility),
                     'confidence': float(face.confidence * (vis if side else 1.))}

    add('face_oval', T.OVAL)
    add('forehead', T.FOREHEAD)
    add('jawline', T.JAWLINE, 'polyline')
    add('midline', T.MIDLINE, 'polyline')
    add('nose', T.NOSE)
    add('nose_bridge', T.NOSE_BRIDGE, 'polyline')
    add('nose_tip', T.NOSE_TIP, 'polyline')
    add('philtrum', T.PHILTRUM)
    add('lips_outer', T.LIPS_OUTER)
    add('lips_inner', T.LIPS_INNER)
    add('upper_lip', T.UPPER_LIP)
    add('lower_lip', T.LOWER_LIP)
    for side in ('left', 'right'):
        add(f'{side}_eye', T.EYE[side], side=side)
        add(f'{side}_upper_lid', T.UPPER_LID[side], 'polyline', side)
        add(f'{side}_lower_lid', T.LOWER_LID[side], 'polyline', side)
        add(f'{side}_brow', T.BROW[side], side=side)
        add(f'{side}_iris', T.IRIS[side][1:], side=side)
        add(f'{side}_under_eye', T.UNDER_EYE[side], side=side)
        add(f'{side}_eye_bag', T.EYE_BAG[side], side=side)
        add(f'{side}_cheek', T.CHEEK[side], side=side)
        add(f'{side}_nostril', T.NOSTRIL[side], side=side)
        add(f'{side}_nasolabial', T.NASOLABIAL[side], 'polyline', side)
    return out


def metrics(face):
    """Measurements used by tools and by the overlay; all in pixels or degrees, from mesh points."""
    m = face.mesh[:, :2]
    out = {}
    for side in ('left', 'right'):
        ring = T.EYE[side]
        outer, inner = m[ring[0]], m[ring[8]]
        top, bottom = m[T.POINTS[f'{side}_eye_top']], m[T.POINTS[f'{side}_eye_bottom']]
        vec = inner - outer if side == 'right' else outer - inner
        out[f'{side}_eye_width'] = float(np.linalg.norm(inner - outer))
        out[f'{side}_eye_height'] = float(np.linalg.norm(top - bottom))
        out[f'{side}_eye_tilt'] = float(np.degrees(np.arctan2(vec[1], vec[0])) - face.roll)
        iris = m[list(T.IRIS[side])]
        out[f'{side}_iris_radius'] = float(np.linalg.norm(iris[1:] - iris[0], axis=1).mean())
        brow = m[list(T.BROW[side][:5])]
        out[f'{side}_brow_eye_gap'] = float(np.linalg.norm(brow.mean(0) - m[list(ring)].mean(0)))
    out['eye_distance'] = float(np.linalg.norm(m[468] - m[473]))
    down = m[152] - m[10]
    length = float(np.linalg.norm(down))
    unit = down / max(1e-5, length)
    brow_level = float((.5 * (m[107] + m[336]) - m[10]) @ unit)
    nose_level = float((m[2] - m[10]) @ unit)
    out['upper_third'] = brow_level        # mesh top to brow line; true hairline needs the hair mask
    out['middle_third'] = nose_level - brow_level
    out['lower_third'] = length - nose_level
    out['mouth_width'] = float(np.linalg.norm(m[61] - m[291]))
    out['mouth_open'] = float(np.linalg.norm(m[13] - m[14]))
    corners = .5 * (m[61] + m[291])
    out['smile'] = float(((m[13] + m[14]) * .5 - corners) @ unit / max(1e-5, out['mouth_width']))
    out['eyes_closed'] = bool(max(out['left_eye_height'] / max(1e-5, out['left_eye_width']),
                                  out['right_eye_height'] / max(1e-5, out['right_eye_width'])) < .12)
    return out


def rasterize(shape, polygon, origin=(0, 0), value=255):
    mask = np.zeros(shape, np.uint8)
    cv2.fillPoly(mask, [np.rint(polygon - np.asarray(origin, np.float32)).astype(np.int32)], value, lineType=cv2.LINE_AA)
    return mask


def semantic_masks(face, rgb, parsing=None):
    """Face part masks in a crop around the face. Returns (dict name -> uint8 mask, origin, notes).

    Geometry is from the mesh; `parsing` (label map, origin) removes hair, glasses and hands that cover the face.
    """
    from .parsing import INDEX
    h, w = rgb.shape[:2]
    pad = .18 * face.size
    x0, y0 = max(0, int(face.box[0] - pad)), max(0, int(face.box[1] - pad))
    x1, y1 = min(w, int(face.box[2] + pad) + 1), min(h, int(face.box[3] + pad) + 1)
    shape, origin = (y1 - y0, x1 - x0), (x0, y0)
    reg = regions(face)
    masks = {}
    oval = rasterize(shape, reg['face_oval']['points'], origin)
    masks['face'] = oval
    for name in ('left_eye', 'right_eye', 'left_brow', 'right_brow', 'upper_lip', 'lower_lip', 'nose',
                 'left_iris', 'right_iris', 'left_under_eye', 'right_under_eye', 'left_nostril', 'right_nostril'):
        masks[name] = rasterize(shape, reg[name]['points'], origin) if reg[name]['editable'] else np.zeros(shape, np.uint8)
    inner = rasterize(shape, reg['lips_inner']['points'], origin)
    masks['lips'] = cv2.subtract(cv2.max(masks['upper_lip'], masks['lower_lip']), inner)
    masks['mouth_inner'] = inner
    notes = []
    for side in ('left', 'right'):
        masks[f'{side}_sclera'] = cv2.subtract(masks[f'{side}_eye'], masks[f'{side}_iris'])
        masks[f'{side}_iris'] = cv2.min(masks[f'{side}_iris'], masks[f'{side}_eye'])
    # Teeth are separated from the mouth cavity by colour inside the inner-lip polygon: a heuristic, flagged as such.
    patch = rgb[y0:y1, x0:x1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)
    bright = ((hsv[..., 2] > 105) & (hsv[..., 1] < 95)).astype(np.uint8) * 255
    masks['teeth'] = cv2.min(inner, bright)
    notes.append('teeth: colour heuristic inside inner lips')
    occlusion = np.zeros(shape, np.uint8)
    if parsing is not None:
        labels, (px, py) = parsing
        aligned = np.zeros(shape, np.uint8)
        ax0, ay0 = max(x0, px), max(y0, py)
        ax1, ay1 = min(x1, px + labels.shape[1]), min(y1, py + labels.shape[0])
        if ax1 > ax0 and ay1 > ay0:
            aligned[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] = labels[ay0 - py:ay1 - py, ax0 - px:ax1 - px]
            covered = (oval > 127) & (aligned != INDEX['face']) & (aligned != INDEX['background'])
            occlusion[covered] = 255
            masks['bangs'] = np.where((aligned == INDEX['hair']) & (oval > 127), 255, 0).astype(np.uint8)
            masks['glasses'] = np.where(aligned == INDEX['sunglasses'], 255, 0).astype(np.uint8)
            hand = (aligned == INDEX['left_arm']) | (aligned == INDEX['right_arm'])
            masks['hand_over_face'] = np.where(hand & (oval > 127), 255, 0).astype(np.uint8)
    masks['occlusion'] = occlusion
    skin = oval.copy()
    for name in ('left_eye', 'right_eye', 'left_brow', 'right_brow', 'left_nostril', 'right_nostril'):
        skin = cv2.subtract(skin, masks[name])
    skin = cv2.subtract(skin, cv2.max(masks['lips'], inner))
    masks['face_skin'] = cv2.subtract(skin, occlusion)
    return masks, origin, notes
