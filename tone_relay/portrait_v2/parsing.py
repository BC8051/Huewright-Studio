"""Human parsing (clothes, limbs, hair, accessories) on one person crop.

Two backends produce the same 18 ATR-style labels:

* ``segformer`` (2.4.0 default): SegFormer-B2 clothes, a research download whose terms are non-commercial.
* ``mediapipe`` (2.4.1 candidate): the MediaPipe Selfie Multiclass model ToneRelay already ships as
  ``assets/portrait.onnx`` (Apache-2.0, no extra download). It has six classes (background, hair, body skin,
  face skin, clothes, accessories); the person's RTMW keypoints split body skin into arms and legs, clothes into
  upper and lower garments, and accessories into hat, glasses, shoes and bag.

Select with ``TONERELAY_PORTRAIT_V2_PARSER`` (``segformer`` or ``mediapipe``). Comparison and limits:
docs/studio/PORTRAIT-V2-PARSER-2.4.1.md.
"""
import os

import cv2
import numpy as np

from . import models

LABELS = ('background', 'hat', 'hair', 'sunglasses', 'upper_clothes', 'skirt', 'pants', 'dress', 'belt',
          'left_shoe', 'right_shoe', 'face', 'left_leg', 'right_leg', 'left_arm', 'right_arm', 'bag', 'scarf')
INDEX = {name: i for i, name in enumerate(LABELS)}
SOFT_CLOTH = ('upper_clothes', 'skirt', 'pants', 'dress', 'scarf')
RIGID = ('hat', 'sunglasses', 'belt', 'left_shoe', 'right_shoe', 'bag')
SKIN = ('face', 'left_leg', 'right_leg', 'left_arm', 'right_arm')
MEAN = np.array((.485, .456, .406), np.float32)
STD = np.array((.229, .224, .225), np.float32)
BACKENDS = ('segformer', 'mediapipe')


def backend():
    chosen = os.environ.get('TONERELAY_PORTRAIT_V2_PARSER', 'segformer').strip().lower()
    return chosen if chosen in BACKENDS else 'segformer'


def _padded(shape, box, pad):
    h, w = shape[:2]
    x0, y0, x1, y1 = box
    px, py = pad * (x1 - x0), pad * (y1 - y0)
    x0, y0 = max(0, int(x0 - px)), max(0, int(y0 - py))
    x1, y1 = min(w, int(np.ceil(x1 + px))), min(h, int(np.ceil(y1 + py)))
    return x0, y0, x1, y1


def parse(rgb, box, *, side=512, pad=.08, keypoints=None, scores=None):
    """Return (uint8 label map, float32 confidence, (x, y) origin) for the padded box.

    `keypoints` / `scores` (COCO-WholeBody 133, analysis px) are used by the ``mediapipe`` backend only."""
    if backend() == 'mediapipe':
        return _parse_mediapipe(rgb, box, pad=pad, keypoints=keypoints, scores=scores)
    x0, y0, x1, y1 = _padded(rgb.shape, box, pad)
    crop = rgb[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    scale = side / max(ch, cw)
    nw, nh = max(32, round(cw * scale / 32) * 32), max(32, round(ch * scale / 32) * 32)
    resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    tensor = ((resized.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1)[None]
    logits = models.session('parsing_b2').run(None, {'pixel_values': np.ascontiguousarray(tensor)})[0][0]
    # Decide labels on a grid of at most 1024 px, then enlarge the label map: 18 float planes at crop size are not needed.
    k = min(1., 1024 / max(ch, cw))
    gw, gh = max(1, round(cw * k)), max(1, round(ch * k))
    logits = cv2.resize(logits.transpose(1, 2, 0), (gw, gh), interpolation=cv2.INTER_LINEAR)
    logits -= logits.max(axis=2, keepdims=True)
    prob = np.exp(logits)
    prob /= prob.sum(axis=2, keepdims=True)
    labels, conf = prob.argmax(2).astype(np.uint8), prob.max(2).astype(np.float32)
    if k < 1:
        labels = cv2.resize(labels, (cw, ch), interpolation=cv2.INTER_NEAREST)
        conf = cv2.resize(conf, (cw, ch), interpolation=cv2.INTER_LINEAR)
    return labels, conf, (x0, y0)


# ------------------------------------------------------------------------------------------- MediaPipe backend
MP_BACKGROUND, MP_HAIR, MP_BODY, MP_FACE, MP_CLOTHES, MP_OTHER = range(6)
_VISIBLE = .3
_GRID = 768                           # decide labels on at most this many px per side, like the SegFormer path


def _windows(length, side):
    if length <= side * 1.15:
        return [0]
    stride = max(1, int(side * .62))
    starts = list(range(0, length - side, stride)) + [length - side]
    return sorted(set(starts))


def _multiclass(crop):
    """Six-class probabilities at crop size: square windows along the long side (the model is 256 x 256), so a
    standing person is not squeezed into a third of the model's width."""
    from ..portrait_segments import _segment_rgb
    h, w = crop.shape[:2]
    side = min(h, w)
    acc = np.zeros((h, w, 6), np.float32)
    weight = np.zeros((h, w), np.float32)
    ramp = np.minimum(np.arange(side) + 1, np.arange(side)[::-1] + 1).astype(np.float32)
    feather = np.clip(np.minimum.outer(ramp, ramp) / max(1., side * .18), .05, 1.)
    for y in _windows(h, side):
        for x in _windows(w, side):
            tile = crop[y:y + side, x:x + side]
            probs = cv2.resize(_segment_rgb(tile), (side, side), interpolation=cv2.INTER_LINEAR)
            acc[y:y + side, x:x + side] += probs * feather[..., None]
            weight[y:y + side, x:x + side] += feather
    return acc / np.maximum(weight, 1e-6)[..., None]


def _refine_head(crop, probs, points, valid):
    head = [i for i in range(5) if valid[i]]
    if len(head) < 2:
        return
    pts = points[head]
    centre = pts.mean(axis=0)
    size = max(8., float(np.ptp(pts, axis=0).max()) * 2.2, float(np.linalg.norm(pts - centre, axis=1).max()) * 3.)
    h, w = probs.shape[:2]
    x0, x1 = int(max(0, centre[0] - size)), int(min(w, centre[0] + size))
    y0, y1 = int(max(0, centre[1] - size * 1.1)), int(min(h, centre[1] + size * .9))
    if x1 - x0 < 24 or y1 - y0 < 24 or (x1 - x0) * (y1 - y0) > .6 * h * w:
        return
    from ..portrait_segments import _segment_rgb
    from ..color import smoothstep
    new = cv2.resize(_segment_rgb(crop[y0:y1, x0:x1]), (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
    xx = np.linspace(-1, 1, x1 - x0, dtype=np.float32)[None, :]
    yy = np.linspace(-1, 1, y1 - y0, dtype=np.float32)[:, None]
    ease = (1 - smoothstep(.70, 1., np.maximum(abs(xx), abs(yy))))[..., None]
    probs[y0:y1, x0:x1] += (new - probs[y0:y1, x0:x1]) * ease


def _segment_distance(px, py, a, b):
    d = b - a
    length = float(d @ d)
    t = np.clip(((px - a[0]) * d[0] + (py - a[1]) * d[1]) / max(length, 1e-6), 0, 1)
    return np.hypot(px - (a[0] + t * d[0]), py - (a[1] + t * d[1]))


def _nearest(px, py, chains, points, valid):
    """Index of the nearest chain (list of keypoint index paths) for each pixel; inf where no chain is visible."""
    best = np.full(px.shape, np.inf, np.float32)
    which = np.full(px.shape, -1, np.int16)
    for index, chain in enumerate(chains):
        for a, b in zip(chain[:-1], chain[1:]):
            if not (valid[a] and valid[b]):
                continue
            dist = _segment_distance(px, py, points[a], points[b])
            closer = dist < best
            best[closer], which[closer] = dist[closer], index
        for a in chain:
            if valid[a] and not any(valid[b] for b in chain if b != a):
                dist = np.hypot(px - points[a][0], py - points[a][1])
                closer = dist < best
                best[closer], which[closer] = dist[closer], index
    return which, best


def _parse_mediapipe(rgb, box, *, pad=.08, keypoints=None, scores=None):
    x0, y0, x1, y1 = _padded(rgb.shape, box, pad)
    crop = rgb[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    k = min(1., _GRID / max(ch, cw))
    gw, gh = max(1, round(cw * k)), max(1, round(ch * k))
    grid = cv2.resize(crop, (gw, gh), interpolation=cv2.INTER_AREA) if k < 1 else crop
    if keypoints is not None and scores is not None:
        points = (np.asarray(keypoints, np.float32) - (x0, y0)) * k
        valid = np.asarray(scores) >= _VISIBLE
    else:
        points, valid = np.zeros((133, 2), np.float32), np.zeros(133, bool)
    probs = _multiclass(grid)
    _refine_head(grid, probs, points, valid)
    cls = probs.argmax(2)
    conf = probs.max(2).astype(np.float32)
    labels = np.zeros((gh, gw), np.uint8)
    labels[cls == MP_HAIR] = INDEX['hair']
    labels[cls == MP_FACE] = INDEX['face']

    # Body skin: the nearest limb; neck and chest skin go with the face (2.4.0 SegFormer has no torso-skin class).
    ys, xs = np.nonzero(cls == MP_BODY)
    if len(ys):
        px, py = xs.astype(np.float32), ys.astype(np.float32)
        chains = ([5, 7, 9], [6, 8, 10], [11, 13, 15], [12, 14, 16], [0, 1, 2, 3, 4], [5, 6, 12, 11, 5])
        which, _ = _nearest(px, py, chains, points, valid)
        names = ('left_arm', 'right_arm', 'left_leg', 'right_leg', 'face', 'face')
        out = np.full(len(ys), INDEX['face'], np.uint8)
        hands = [np.where(valid[91:112])[0] + 91, np.where(valid[112:133])[0] + 112]
        for index, name in enumerate(names):
            out[which == index] = INDEX[name]
        # A forearm across the chest is nearer the torso outline than its own bones: arms win within reach.
        span = float(np.linalg.norm(points[5] - points[6])) if valid[5] and valid[6] else 0.
        if span:
            arm, reach = _nearest(px, py, chains[:2], points, valid)
            close = (reach < .32 * span) & (arm >= 0)
            out[close] = np.where(arm[close] == 0, INDEX['left_arm'], INDEX['right_arm'])
        for side, picked in zip(('left_arm', 'right_arm'), hands):
            if len(picked):
                near = np.min(np.hypot(px[:, None] - points[picked, 0], py[:, None] - points[picked, 1]), axis=1)
                out[near < 1.5 * max(4., float(np.ptp(points[picked], axis=0).max()))] = INDEX[side]
        if not valid[:17].any():            # no pose: keep skin as one class the skin tools still treat as skin
            out[:] = INDEX['left_arm']
        labels[ys, xs] = out

    # Clothes: below the hips is a lower garment (only with a knee in view); a skirt when the gap between the
    # knees is covered too.
    ys, xs = np.nonzero(cls == MP_CLOTHES)
    if len(ys):
        out = np.full(len(ys), INDEX['upper_clothes'], np.uint8)
        # Half-length portraits: the pose model still guesses hips at the bottom edge; without a visible knee
        # there is no lower garment to speak of, so everything stays upper clothing.
        if valid[11] and valid[12] and (valid[13] or valid[14]):
            hips = (points[11] + points[12]) / 2
            if valid[5] and valid[6]:
                shoulders = (points[5] + points[6]) / 2
                axis = hips - shoulders
                torso = float(np.linalg.norm(axis))
            else:
                axis, torso = np.array((0., 1.), np.float32), max(8., float(np.linalg.norm(points[11] - points[12])) * 1.6)
            axis = axis / max(1e-6, np.linalg.norm(axis))
            along = (xs - hips[0]) * axis[0] + (ys - hips[1]) * axis[1]
            lower = along > -.08 * torso
            skirt = False
            if valid[13] and valid[14]:
                gap = ((points[13] + points[14]) / 2 + hips) / 2
                gx, gy = int(round(gap[0])), int(round(gap[1]))
                if 0 <= gx < gw and 0 <= gy < gh:
                    patch = cls[max(0, gy - 2):gy + 3, max(0, gx - 2):gx + 3]
                    skirt = bool((patch == MP_CLOTHES).mean() > .6)
            out[lower] = INDEX['skirt' if skirt else 'pants']
        labels[ys, xs] = out

    # Accessories: glasses at the eyes, hat above them, shoes at the feet, anything else a bag.
    ys, xs = np.nonzero(cls == MP_OTHER)
    if len(ys):
        px, py = xs.astype(np.float32), ys.astype(np.float32)
        out = np.full(len(ys), INDEX['bag'], np.uint8)
        eyes = [i for i in (1, 2) if valid[i]]
        if eyes:
            centre = points[eyes].mean(axis=0)
            span = float(np.linalg.norm(points[1] - points[2])) if len(eyes) == 2 else 0.
            span = span or max(6., float(np.linalg.norm(points[eyes[0]] - points[0])) * 1.8 if valid[0] else 12.)
            head = span * 2.4
            near_eyes = (np.abs(py - centre[1]) < .45 * span) & (np.abs(px - centre[0]) < 1.25 * span)
            above = (py < centre[1] - .3 * span) & (np.hypot(px - centre[0], py - centre[1]) < head)
            out[above] = INDEX['hat']
            out[near_eyes] = INDEX['sunglasses']
        for side, ids in (('left_shoe', (15, 17, 18, 19)), ('right_shoe', (16, 20, 21, 22))):
            picked = [i for i in ids if valid[i]]
            if picked:
                hip = 11 if side == 'left_shoe' else 12
                reach = max(6., .25 * float(np.linalg.norm(points[hip] - points[picked[0]]))) if valid[hip] else 12.
                near = np.min(np.hypot(px[:, None] - points[picked, 0], py[:, None] - points[picked, 1]), axis=1)
                out[near < reach] = INDEX[side]
        labels[ys, xs] = out

    if k < 1:
        labels = cv2.resize(labels, (cw, ch), interpolation=cv2.INTER_NEAREST)
        conf = cv2.resize(conf, (cw, ch), interpolation=cv2.INTER_LINEAR)
    return labels, conf, (x0, y0)
