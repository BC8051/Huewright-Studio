"""Head size, shoulder width and neck width.

The width controls in `body_reshape` move a measured outline. These three cannot be done that way: a head is scaled as
a whole, shoulders carry the arms with them, and the neck's outline borders the head and the shoulders instead of
the background. Each is therefore written as a motion model (scale about a pivot, shift along the shoulder line,
scale across the neck axis) times a weight that says how much every pixel of the person takes part. The weight comes
from the part-ownership raster and the skeleton, is carried a little way into the background so the surroundings give
way smoothly, and is zero on other people. The result is one dense backward field, limited so it cannot fold.

Nothing is offered when the parts it needs were not found; the reason is reported instead.
"""
import cv2
import numpy as np

from . import warp
from .parsing import INDEX
from .surface import PART

# value 1.0 = this change (not calibrated against any product)
CONTROLS = {'head_size': .15,      # head and hair scaled by this fraction about the top of the neck
            'shoulders': .14,      # each shoulder moves out by this fraction of the half shoulder width
            'neck': .22}           # neck width changes by this fraction
MIN_MOVE = .6                      # analysis px: below this nothing visible happens and the control says so
GRID = 480                         # field samples along the longer side of the region


def _smooth(a, b, x):
    t = np.clip((x - a) / max(b - a, 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


def _geometry(person):
    """Skeleton landmarks the three controls share, or (None, reason)."""
    if person.keypoints is None or person.mask is None or person.parts is None or person.frame is None:
        return None, 'not analysed (no body skeleton)'
    pts, ok = person.keypoints, person.keypoint_scores >= .30
    if not (ok[5] and ok[6]):
        return None, 'both shoulders are needed and were not found'
    left, right = pts[5].astype(np.float32), pts[6].astype(np.float32)
    mid = (left + right) / 2
    half = float(np.linalg.norm(left - right)) / 2
    face = [i for i in range(5) if ok[i]]
    if person.face is not None and getattr(person.face, 'source', '') == 'mesh':
        head = person.face.mesh[:, :2].mean(0).astype(np.float32)
    elif len(face) >= 2:
        head = pts[face].mean(0).astype(np.float32)
    else:
        return None, 'the head was not found'
    up = head - mid
    length = float(np.linalg.norm(up))
    if length < 12:
        return None, 'the head is too small in the picture'
    return {'left': left, 'right': right, 'mid': mid, 'half': half, 'head': head, 'up': up / length, 'neck': length, 'ok': ok, 'pts': pts}, None


def state(person):
    """control -> {'editable', 'reasons'}."""
    g, why = _geometry(person)
    out = {}
    for name in CONTROLS:
        reasons = [] if g is not None else [why]
        if g is not None:
            parts = person.parts
            own = person.mask >= .5
            if name == 'head_size' and int(((parts == PART['head']) & own).sum()) < 80:
                reasons.append('the head is not visible enough')
            if name == 'shoulders':
                if g['half'] < 8:
                    reasons.append('the shoulders are too narrow in the picture (side view or small): nothing visible would change')
                if 'axis' not in person.orientation:
                    reasons.append('the trunk was not measured')
            if name == 'neck':
                neck = (parts == PART['neck']) & own
                if int(neck.sum()) < 60:
                    reasons.append('the neck is not visible (covered by hair, clothing or the chin)')
        out[name] = {'editable': not reasons, 'reasons': reasons}
    return out


def _along_bone(xx, yy, a, b):
    d = b - a
    return np.clip(((xx - a[0]) * d[0] + (yy - a[1]) * d[1]) / max(float(d @ d), 1e-6), 0, 1)


def field(person, params, hold_objects=True):
    """(Field or None, report) for head size, shoulder width and neck width of one person."""
    values = {name: float(np.clip((params or {}).get(name, 0.) or 0., -1, 1)) for name in CONTROLS}
    if not any(values.values()):
        return None, {}
    availability = state(person)
    report = {name: {'applied': False, 'sections': 0, 'held': {}, 'reason': '; '.join(availability[name]['reasons'])}
              for name, v in values.items() if v and not availability[name]['editable']}
    active = {name: v for name, v in values.items() if v and availability[name]['editable']}
    if not active:
        return None, report
    g, _ = _geometry(person)
    width, height = person.frame
    wx0, wy0, wx1, wy1 = person.window
    reach = int(np.ceil(max(.5 * g['neck'], .3 * person.orientation.get('length', g['neck']), 16.)))
    x0, y0, x1, y1 = max(0, wx0 - reach), max(0, wy0 - reach), min(width, wx1 + reach), min(height, wy1 + reach)
    step = max(1., max(x1 - x0, y1 - y0) / GRID)
    gw, gh = max(8, int(round((x1 - x0) / step))), max(8, int(round((y1 - y0) / step)))
    xs = np.linspace(x0, x1, gw, dtype=np.float32)
    ys = np.linspace(y0, y1, gh, dtype=np.float32)
    xx, yy = np.meshgrid(xs, ys)

    def lift(raster, nearest=False, fill=0):
        """A window raster on the field grid."""
        return cv2.remap(raster, xx - wx0, yy - wy0, cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=fill)
    own = lift(person.mask.astype(np.float32)) >= .5
    parts = lift(person.parts, nearest=True)
    parts[~own] = 0
    others = lift(person.others.astype(np.uint8), nearest=True) > 0 if person.others is not None else np.zeros(own.shape, bool)
    if hold_objects and getattr(person, 'objects', None) is not None:
        others |= lift(person.objects.astype(np.uint8), nearest=True) > 0     # detected objects are left alone like neighbours
    hair = lift((person.parsing == INDEX['hair']).astype(np.uint8), nearest=True) > 0 if person.parsing is not None else np.zeros(own.shape, bool)
    hair &= own
    rel_x, rel_y = xx - g['mid'][0], yy - g['mid'][1]
    a = (rel_x * g['up'][0] + rel_y * g['up'][1]) / g['neck']                 # 0 = shoulder line, 1 = centre of the head
    cell = (x1 - x0) / (gw - 1)

    def spread(weight, band):
        """Carry a weight defined on the person's own pixels into the background: nearest body pixel's weight, fading
        to zero over `band` px. Other people get exactly zero."""
        outside = (~own).astype(np.uint8)
        dist, label = cv2.distanceTransformWithLabels(outside, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        seeds = np.zeros(int(label.max()) + 1, np.float32)
        seeds[label[own]] = weight[own]
        out = np.where(own, weight, seeds[label] * (1 - _smooth(0., band / cell, dist)))
        out[others] = 0
        out = cv2.GaussianBlur(out.astype(np.float32), (0, 0), max(1., .06 * g['neck'] / cell))
        # The smoothing must not leak motion into a neighbour: fade out again over two cells at their outline.
        return out * (1 - cv2.GaussianBlur(cv2.dilate(others.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 2.))

    forward = np.zeros(own.shape + (2,), np.float32)                          # where each pixel should go (analysis px)
    measures = {}
    if 'head_size' in active:
        scale = 1 + CONTROLS['head_size'] * active['head_size']
        pivot = g['mid'] + g['up'] * (.35 * g['neck'])
        member = np.isin(parts, (PART['head'], PART['neck'])) | hair
        weight = spread(member * _smooth(.15, .55, a), .45 * g['neck'])
        forward[..., 0] += (scale - 1) * (xx - pivot[0]) * weight
        forward[..., 1] += (scale - 1) * (yy - pivot[1]) * weight
        hand_near = bool((np.isin(parts, (PART['left_hand'], PART['right_hand'])) & (a > .2)).sum() > 20)
        measures['head_size'] = {'scale': scale, 'held': {'a hand at the head': 1} if hand_near else {}}
    if 'shoulders' in active:
        info = person.orientation
        axis, length = np.asarray(info['axis'], np.float32), float(info['length'])
        shift = CONTROLS['shoulders'] * active['shoulders'] * g['half']
        t = (rel_x * axis[0] + rel_y * axis[1]) / length                      # down the trunk from the shoulder line
        trunk = np.isin(parts, (PART['torso'], PART['neck']))
        for side, joint, arm, fore, hand, elbow, wrist in (('left', g['left'], 'left_upper_arm', 'left_forearm', 'left_hand', 7, 9),
                                                           ('right', g['right'], 'right_upper_arm', 'right_forearm', 'right_hand', 8, 10)):
            out = (joint - g['mid']) / max(g['half'], 1e-3)
            lateral = np.clip((rel_x * out[0] + rel_y * out[1]) / g['half'], 0, 1)
            weight = np.zeros(own.shape, np.float32)
            fall = np.where(t >= 0, np.exp(-.5 * (t / .14) ** 2), np.exp(-.5 * (t / .10) ** 2))
            weight[trunk] = (lateral * fall)[trunk]
            # The arm goes with its shoulder and stays where the hand is: full at the shoulder, nothing at the wrist.
            e = g['pts'][elbow] if g['ok'][elbow] else None
            w = g['pts'][wrist] if g['ok'][wrist] else None
            upper = parts == PART[arm]
            weight[upper] = (1 - .5 * _along_bone(xx, yy, joint, e))[upper] if e is not None else 1.
            lower = parts == PART[fore]
            weight[lower] = (.5 * (1 - _along_bone(xx, yy, e, w)))[lower] if e is not None and w is not None else .25
            weight[parts == PART[hand]] = 0
            weight = spread(weight, .25 * length)
            forward[..., 0] += shift * out[0] * weight
            forward[..., 1] += shift * out[1] * weight
        measures['shoulders'] = {'shift': shift, 'held': {}}
    if 'neck' in active:
        scale = 1 + CONTROLS['neck'] * active['neck']
        across = np.array((-g['up'][1], g['up'][0]), np.float32)
        lateral = rel_x * across[0] + rel_y * across[1]
        neck = parts == PART['neck']
        half = float(np.percentile(np.abs(lateral[neck]), 90)) if neck.any() else 0.
        centre = float(np.median(lateral[neck])) if neck.any() else 0.
        lateral = lateral - centre
        level = _smooth(.02, .12, a) * (1 - _smooth(.38, .55, a))            # between the shoulder line and the jaw
        member = own & ~np.isin(parts, [PART[n] for n in ('left_upper_arm', 'right_upper_arm', 'left_forearm', 'right_forearm', 'left_hand', 'right_hand')])
        weight = spread(member * level * (1 - _smooth(1.0, 1.8, np.abs(lateral) / max(half, 1.))), max(8., 1.2 * half))
        forward[..., 0] += (scale - 1) * lateral * across[0] * weight
        forward[..., 1] += (scale - 1) * lateral * across[1] * weight
        covered = float((hair & neck).sum() / max(1, neck.sum()))
        measures['neck'] = {'scale': scale, 'half_width': half, 'held': {'hair over the neck': 1} if covered > .3 else {}}
    # (Other people were given zero weight before the weight was smoothed: a hard cut here would tear the picture.)
    # Fade to zero at the border of the region so nothing outside it moves.
    edge = np.minimum.outer(np.minimum(np.arange(gh), np.arange(gh)[::-1]), np.minimum(np.arange(gw), np.arange(gw)[::-1]))
    forward *= np.clip(edge / max(2., .04 * max(gw, gh)), 0, 1)[..., None].astype(np.float32)
    roi = (float(x0), float(y0), float(x1), float(y1))

    def backward(k):
        """Backward offsets for the forward motion k x `forward`: source(q) = q - m(source), two fixed-point steps."""
        gx, gy = np.meshgrid(np.arange(gw, dtype=np.float32), np.arange(gh, dtype=np.float32))
        off = -k * forward
        for _ in range(3):
            off = -k * cv2.remap(forward, gx + off[..., 0] / cell, gy + off[..., 1] / ((y1 - y0) / (gh - 1)), cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
        return off

    k = 1.
    for _ in range(7):
        offsets = backward(k)
        det = float(warp.jacobian(offsets, roi).min())
        if det >= .30:
            break
        k *= .75
    result = warp.Field(roi, offsets.astype(np.float32), det, float(k), 'dense')
    moved = float(np.linalg.norm(forward, axis=2).max()) * k
    for name in active:
        report[name] = dict(measures[name], applied=moved >= MIN_MOVE, sections=1, limited=float(k), dense=True)
        if moved < MIN_MOVE:
            report[name]['reason'] = 'too small in the picture for a visible change'
    return (result if moved >= MIN_MOVE else None), report
