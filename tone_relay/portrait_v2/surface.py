"""Body surface fusion: skeleton + instance mask + parsing -> per-part ownership, cross-sections and control regions.

Everything is computed in a reduced working frame of one person and returned in image pixels.
A region that cannot be measured is returned with `editable=False` and a reason, never with a guessed position.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

from .parsing import INDEX

L_SH, R_SH, L_EL, R_EL, L_WR, R_WR, L_HIP, R_HIP, L_KN, R_KN, L_AN, R_AN = 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
PARTS = ('background', 'head', 'neck', 'torso', 'left_upper_arm', 'right_upper_arm', 'left_forearm', 'right_forearm',
         'left_hand', 'right_hand', 'left_thigh', 'right_thigh', 'left_calf', 'right_calf', 'left_foot', 'right_foot')
PART = {name: i for i, name in enumerate(PARTS)}
ARMS = tuple(PART[n] for n in ('left_upper_arm', 'right_upper_arm', 'left_forearm', 'right_forearm', 'left_hand', 'right_hand'))
MIN_SCORE = .30
# Chest point between shoulders (0) and hips (1). ANSUR II (acromion to trochanterion): women 0.334 +- 0.044, men 0.277 +- 0.031.
# The engine does not know sex or build, so this is a prior, never reported as a measurement.
CHEST_PRIOR_T = .34


@dataclass(eq=False)
class Section:
    """One cross-section of a part, perpendicular to its axis."""
    t: float
    center: np.ndarray           # axis point, image px
    left: np.ndarray | None      # silhouette edge on the -normal side
    right: np.ndarray | None     # silhouette edge on the +normal side
    visible: bool
    arm_cover: float = 0.        # fraction of the torso span covered by an arm (torso sections only)
    left_blocked: str = ''       # what ends the span on each side: '', 'arm', 'person', 'frame'
    right_blocked: str = ''

    @property
    def width(self):
        return None if self.left is None or self.right is None else float(np.linalg.norm(self.right - self.left))


@dataclass(eq=False)
class Region:
    name: str
    center: np.ndarray | None
    axis: np.ndarray | None              # unit vector along the part
    normal: np.ndarray | None            # unit vector across the part
    half_width: float = 0.
    half_length: float = 0.
    left_edge: np.ndarray | None = None  # polyline of measured silhouette points
    right_edge: np.ndarray | None = None
    visibility: float = 0.
    confidence: float = 0.
    editable: bool = False
    reasons: tuple = ()
    evidence: dict = field(default_factory=dict)   # which numbers are measured and which are priors
    sections: tuple = ()


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-6 else np.array((0., 1.), np.float32)


def _segment_distance(xx, yy, a, b):
    d = b - a
    length2 = float(d @ d)
    if length2 < 1e-6:
        return np.hypot(xx - a[0], yy - a[1])
    t = np.clip(((xx - a[0]) * d[0] + (yy - a[1]) * d[1]) / length2, 0, 1)
    return np.hypot(xx - (a[0] + t * d[0]), yy - (a[1] + t * d[1]))


def orientation(points, scores):
    """Describe how the torso faces the camera from 2D evidence. Returns a dict with measured cues."""
    ok = scores >= MIN_SCORE
    out = {'view': 'unknown', 'frontness': 0., 'facing': 0., 'facing_source': '', 'back': False}
    if not (ok[L_SH] and ok[R_SH]):
        return out
    shoulder = .5 * (points[L_SH] + points[R_SH])
    if ok[L_HIP] and ok[R_HIP]:
        hip = .5 * (points[L_HIP] + points[R_HIP])
        down = hip - shoulder
        length = float(np.linalg.norm(down))
        out['hips'] = True
    else:
        length = 1.25 * float(np.linalg.norm(points[L_SH] - points[R_SH]))
        down = np.array((0., max(length, 1.)), np.float32)
        length = float(np.linalg.norm(down))
        out['hips'] = False
    if length < 4:
        return out
    axis = _unit(down)
    normal = np.array((-axis[1], axis[0]), np.float32)
    if normal[0] < 0:
        normal = -normal                       # +normal points toward image right
    span = float((points[L_SH] - points[R_SH]) @ normal)
    frontness = float(np.clip(abs(span) / (.62 * length), 0, 1)) if out['hips'] else 1.
    # A subject facing the camera has their left shoulder on the image right.
    face_seen = float(np.mean(scores[[0, 1, 2]]))
    back = bool(span < 0 and frontness > .45 and face_seen < .45)
    if span < 0 and frontness > .45 and face_seen >= .45:
        back = False                            # arms crossed or twisted; shoulders swapped, face still visible
    out.update(axis=axis, normal=normal, length=length, shoulder=shoulder, span=span, frontness=frontness, back=back)
    cues = []
    if ok[0]:
        ears = [points[i] for i in (3, 4) if ok[i]]
        ref = np.mean(ears, axis=0) if ears else shoulder
        cues.append(('nose', float((points[0] - ref) @ normal), 1.))
    for toe, heel in ((17, 19), (20, 22)):
        if scores[toe] >= MIN_SCORE and scores[heel] >= MIN_SCORE:
            cues.append(('foot', float((points[toe] - points[heel]) @ normal), .6))
    if cues:
        vote = sum(np.sign(v) * w * min(1., abs(v) / (.04 * length)) for _, v, w in cues)
        out['facing'] = float(np.sign(vote)) if abs(vote) > .25 else 0.
        out['facing_source'] = '+'.join(sorted({c[0] for c in cues}))
    out['view'] = 'back' if back else 'front' if frontness > .62 else 'profile' if frontness < .30 else 'three_quarter'
    return out


def ownership(points, scores, mask, parsing, origin, others=None):
    """Label each pixel of the person's mask crop with the body part that owns it.

    points: 133x2 image px; mask: bool crop at `origin`; parsing: label map on the same crop (or None).
    """
    h, w = mask.shape
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    p = points - np.asarray(origin, np.float32)
    ok = scores >= MIN_SCORE
    info = orientation(points, scores)
    length = info.get('length') or .3 * max(h, w)
    # Expected half-widths relative to torso length: only the tie-breaker between neighbouring bones.
    bones = []

    def bone(name, a, b, radius):
        if ok[a] and ok[b]:
            bones.append((PART[name], p[a], p[b], radius * length))

    bone('left_upper_arm', L_SH, L_EL, .115)
    bone('right_upper_arm', R_SH, R_EL, .115)
    bone('left_forearm', L_EL, L_WR, .09)
    bone('right_forearm', R_EL, R_WR, .09)
    bone('left_thigh', L_HIP, L_KN, .17)
    bone('right_thigh', R_HIP, R_KN, .17)
    bone('left_calf', L_KN, L_AN, .12)
    bone('right_calf', R_KN, R_AN, .12)
    for name, ankle, toe, heel in (('left_foot', L_AN, 17, 19), ('right_foot', R_AN, 20, 22)):
        if ok[ankle] and scores[toe] >= MIN_SCORE:
            bones.append((PART[name], p[heel] if scores[heel] >= MIN_SCORE else p[ankle], p[toe], .07 * length))
    for name, wrist, block in (('left_hand', L_WR, slice(91, 112)), ('right_hand', R_WR, slice(112, 133))):
        good = scores[block] >= MIN_SCORE
        if ok[wrist] and good.sum() >= 6:
            bones.append((PART[name], p[wrist], p[block][good].mean(0), .075 * length))
    best = np.full((h, w), np.inf, np.float32)
    label = np.zeros((h, w), np.uint8)
    head_disc = None

    def claim(index, distance):
        better = distance < best
        label[better] = index
        best[better] = distance[better]

    if ok[L_SH] and ok[R_SH]:
        shoulder = .5 * (p[L_SH] + p[R_SH])
        if ok[L_HIP] and ok[R_HIP]:
            hip = .5 * (p[L_HIP] + p[R_HIP])
            quad = np.array((p[L_SH], p[R_SH], p[R_HIP], p[L_HIP]), np.float32)
            inside = np.zeros((h, w), np.uint8)
            cv2.fillConvexPoly(inside, np.rint(cv2.convexHull(quad)).astype(np.int32), 1)
            spine = _segment_distance(xx, yy, shoulder, hip + .12 * (hip - shoulder))
            # In profile the quad collapses, so the spine capsule carries the torso depth.
            depth = (.24 + .10 * (1 - info['frontness'])) * length
            claim(PART['torso'], np.where(inside > 0, 0., spine / depth))
        elif 'axis' in info:
            # Hips hidden or cut off: the trunk still exists below the shoulders, along the estimated axis.
            spine = _segment_distance(xx, yy, shoulder, shoulder + info['axis'] * length)
            claim(PART['torso'], spine / (.5 * max(abs(info['span']), .5 * length)))
        heads = [p[i] for i in range(5) if ok[i]]
        if heads:
            head = np.mean(heads, axis=0)
            radius = max(.20 * length, 1.1 * max((np.linalg.norm(q - head) for q in heads), default=0.))
            head_disc = np.hypot(xx - head[0], yy - head[1]) / radius
            # A head or neck claim reaches only as far as a head or neck can.
            claim(PART['head'], np.where(head_disc < 2., head_disc, np.inf))
            neck = _segment_distance(xx, yy, shoulder, head) / (.11 * length)
            claim(PART['neck'], np.where(neck < 2.5, neck + .35, np.inf))
    for index, a, b, radius in bones:
        claim(index, _segment_distance(xx, yy, a, b) / radius)
    if parsing is not None:
        # Parsing settles what geometry cannot: bare arms/legs, hair and headwear.
        side_parts = {
            'left_arm': ('left_upper_arm', 'left_forearm', 'left_hand'), 'right_arm': ('right_upper_arm', 'right_forearm', 'right_hand'),
            'left_leg': ('left_thigh', 'left_calf', 'left_foot'), 'right_leg': ('right_thigh', 'right_calf', 'right_foot'),
        }
        dist = {}
        for index, a, b, radius in bones:
            dist[index] = _segment_distance(xx, yy, a, b) / radius
        arm_like = (parsing == INDEX['left_arm']) | (parsing == INDEX['right_arm'])
        leg_like = (parsing == INDEX['left_leg']) | (parsing == INDEX['right_leg'])
        for region, names in ((arm_like, side_parts['left_arm'] + side_parts['right_arm']),
                              (leg_like, side_parts['left_leg'] + side_parts['right_leg'])):
            options = [PART[n] for n in names if PART[n] in dist]
            if options and region.any():
                stack = np.stack([dist[i] for i in options])
                # Parsing's own left/right is unreliable on turned bodies; the skeleton decides the side.
                label[region] = np.asarray(options, np.uint8)[stack.argmin(0)][region]
        # Hair, hats and the face belong to the head only near the head: long hair lying on the chest or back
        # must not turn the torso under it into 'head'.
        if head_disc is not None:
            for name in ('hair', 'hat', 'face', 'sunglasses'):
                label[(parsing == INDEX[name]) & (head_disc < 1.9)] = PART['head']
        else:
            for name in ('hat', 'face', 'sunglasses'):
                label[parsing == INDEX[name]] = PART['head']
        for name in ('left_shoe', 'right_shoe'):
            shoe = parsing == INDEX[name]
            options = [i for i in (PART['left_foot'], PART['right_foot']) if i in dist]
            if options and shoe.any():
                stack = np.stack([dist[i] for i in options])
                label[shoe] = np.asarray(options, np.uint8)[stack.argmin(0)][shoe]
    label[~mask] = 0
    if parsing is None:
        label[best > 3.2] = 0          # too far from every bone to be attributed without parsing
    return label, info


def _march(label, mask, start, direction, limit, allowed, others=None):
    """Walk from `start` along `direction`; return (distance to the last allowed pixel, what stopped the walk)."""
    h, w = label.shape
    steps = np.arange(0, max(2, int(limit)), dtype=np.float32)
    xs = np.rint(start[0] + steps * direction[0]).astype(int)
    ys = np.rint(start[1] + steps * direction[1]).astype(int)
    inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    if not inside[0]:
        return None, 'frame'
    last = len(steps) if inside.all() else int(np.argmin(inside))
    values = label[ys[:last], xs[:last]]
    good = np.isin(values, allowed) & mask[ys[:last], xs[:last]]
    # Tolerate 2 px gaps so a parsing speck does not end the span early.
    gap = 0
    reach = -1
    for i, g in enumerate(good):
        if g:
            reach, gap = i, 0
        else:
            gap += 1
            if gap > 2:
                break
    if reach < 0:
        return None, ''
    end = reach + 1
    if end >= last:
        return float(reach), 'frame'
    stop = values[end]
    if stop in ARMS and not np.isin(stop, allowed):
        return float(reach), 'arm'
    if others is not None and others[ys[end], xs[end]]:
        return float(reach), 'person'
    return float(reach), ''


def sections(label, mask, a, b, part, *, count=11, start=0., stop=1., reach=None, through=(), others=None, origin=(0, 0)):
    """Measure cross-sections of `part` between crop points a and b. `through` lists parts the walk may cross."""
    axis = b - a
    length = float(np.linalg.norm(axis))
    if length < 3:
        return ()
    unit = axis / length
    normal = np.array((-unit[1], unit[0]), np.float32)
    if normal[0] < 0:
        normal = -normal
    allowed = np.array((part,) + tuple(through), np.uint8)
    reach = reach or .9 * length
    offset = np.asarray(origin, np.float32)
    out = []
    for t in np.linspace(start, stop, count):
        center = a + t * axis
        xi, yi = int(round(center[0])), int(round(center[1]))
        seen = 0 <= xi < label.shape[1] and 0 <= yi < label.shape[0] and mask[yi, xi] and label[yi, xi] in allowed
        if not seen:
            # The axis point may sit just outside a thin limb; look for the part within a few pixels.
            found = None
            for d in range(1, max(3, int(.12 * reach))):
                for sign in (1, -1):
                    q = center + sign * d * normal
                    qx, qy = int(round(q[0])), int(round(q[1]))
                    if 0 <= qx < label.shape[1] and 0 <= qy < label.shape[0] and mask[qy, qx] and label[qy, qx] == part:
                        found = q
                        break
                if found is not None:
                    break
            if found is None:
                out.append(Section(float(t), center + offset, None, None, False))
                continue
            walk_from = found
        else:
            walk_from = center
        dl, why_l = _march(label, mask, walk_from, -normal, reach, allowed, others)
        dr, why_r = _march(label, mask, walk_from, normal, reach, allowed, others)
        if dl is None or dr is None:
            out.append(Section(float(t), center + offset, None, None, False))
            continue
        left, right = walk_from - dl * normal, walk_from + dr * normal
        cover = 0.
        if through:
            n = max(2, int(dl + dr))
            line = np.rint(left[None] + np.linspace(0, 1, n)[:, None] * (right - left)[None]).astype(int)
            line[:, 0] = line[:, 0].clip(0, label.shape[1] - 1)
            line[:, 1] = line[:, 1].clip(0, label.shape[0] - 1)
            cover = float(np.isin(label[line[:, 1], line[:, 0]], through).mean())
        out.append(Section(float(t), center + offset, left + offset, right + offset, True, cover, why_l, why_r))
    return tuple(out)


def _edges(secs, side):
    pts = [getattr(s, side) for s in secs if s.visible]
    return np.array(pts, np.float32) if pts else None


def _limb_region(name, secs, a, b, score, origin):
    offset = np.asarray(origin, np.float32)
    axis = _unit(b - a)
    normal = np.array((-axis[1], axis[0]), np.float32)
    if normal[0] < 0:
        normal = -normal
    seen = [s for s in secs if s.visible]
    visibility = len(seen) / max(1, len(secs))
    reasons = []
    if visibility < .45:
        reasons.append('mostly hidden or outside the person mask')
    widths = np.array([s.width for s in seen], np.float32) if seen else np.zeros(0, np.float32)
    blocked = np.mean([bool(s.left_blocked or s.right_blocked) for s in seen]) if seen else 0.
    if blocked > .5:
        reasons.append('silhouette touches another part or person on most of its length')
    mids = np.array([(s.left + s.right) / 2 for s in seen], np.float32) if seen else None
    center = mids.mean(0) if mids is not None else None
    confidence = float(np.clip(score, 0, 1) * visibility * (1 - .5 * blocked))
    return Region(name, center, axis, normal, float(np.median(widths) / 2) if len(widths) else 0.,
                  float(np.linalg.norm(b - a) / 2), _edges(secs, 'left'), _edges(secs, 'right'), float(visibility),
                  confidence, bool(visibility >= .45 and len(widths) >= 3), tuple(reasons),
                  {'center': 'midpoint of measured silhouette edges', 'width': 'median measured cross-section',
                   'axis': 'skeleton joints'}, secs)


def analyze(points, scores, mask, parsing, origin, others=None):
    """Return (label map, orientation info, dict of Region). All Region geometry is in image pixels."""
    label, info = ownership(points, scores, mask, parsing, origin)
    p = points - np.asarray(origin, np.float32)
    ok = scores >= MIN_SCORE
    regions = {}
    limbs = (('left_upper_arm', L_SH, L_EL), ('right_upper_arm', R_SH, R_EL), ('left_forearm', L_EL, L_WR),
             ('right_forearm', R_EL, R_WR), ('left_thigh', L_HIP, L_KN), ('right_thigh', R_HIP, R_KN),
             ('left_calf', L_KN, L_AN), ('right_calf', R_KN, R_AN))
    for name, a, b in limbs:
        if not (ok[a] and ok[b]):
            regions[name] = Region(name, None, None, None, reasons=('joint not detected',))
            continue
        length = float(np.linalg.norm(p[b] - p[a]))
        secs = sections(label, mask, p[a], p[b], PART[name], count=9, start=.12, stop=.92, reach=.8 * length,
                        others=others, origin=origin)
        regions[name] = _limb_region(name, secs, points[a], points[b], float(min(scores[a], scores[b])), origin)
    if 'axis' not in info:
        for name in ('chest', 'waist', 'hips', 'torso', 'shoulders', 'neck'):
            regions[name] = Region(name, None, None, None, reasons=('shoulders not detected',))
        return label, info, regions
    axis, normal, length = info['axis'], info['normal'], info['length']
    shoulder = info['shoulder'] - np.asarray(origin, np.float32)
    hip = shoulder + axis * length
    arms = ARMS
    # Outer silhouette of the trunk: the walk may pass through arms lying on the torso, and records when it does.
    outer = sections(label, mask, shoulder, hip, PART['torso'], count=25, start=.05, stop=1.18, reach=1.1 * length,
                     through=arms, others=others, origin=origin)
    # Torso-only extent: stops at the first arm pixel.
    inner = sections(label, mask, shoulder, hip, PART['torso'], count=25, start=.05, stop=1.18, reach=1.1 * length,
                     others=others, origin=origin)
    info['torso_sections'] = outer
    if others is not None:
        # Is the chest stretch of the torso axis inside someone else's mask?
        ts = np.linspace(.16, .56, 9)
        pts = np.rint(shoulder[None] + ts[:, None] * (hip - shoulder)[None]).astype(int)
        ok = (pts[:, 0] >= 0) & (pts[:, 0] < others.shape[1]) & (pts[:, 1] >= 0) & (pts[:, 1] < others.shape[0])
        info['chest_behind_other'] = bool(ok.any() and others[pts[ok, 1], pts[ok, 0]].mean() > .5)
    base_conf = float(np.clip(min(scores[L_SH], scores[R_SH]), 0, 1))
    hips_seen = info['hips']

    def band(secs, lo, hi):
        return [s for s in secs if lo <= s.t <= hi and s.visible]

    def trunk_region(name, lo, hi, prior_t, pick):
        chosen = band(outer, lo, hi)
        reasons = []
        if info['back'] and name == 'chest':
            return Region(name, None, axis, normal, reasons=('back view: chest not visible',), evidence={'view': 'back'})
        if not hips_seen and name != 'chest':
            return Region(name, None, axis, normal, reasons=('hips not detected: trunk length unknown',))
        if len(chosen) < 2:
            return Region(name, None, axis, normal, reasons=('torso silhouette not measurable here',))
        widths = np.array([s.width for s in chosen])
        best = chosen[int(pick(widths))] if pick else min(chosen, key=lambda s: abs(s.t - prior_t))
        cover = float(np.mean([s.arm_cover for s in chosen]))
        edge_arm = float(np.mean([s.left_blocked == 'arm' or s.right_blocked == 'arm' for s in chosen]))
        neighbour = float(np.mean([s.left_blocked == 'person' or s.right_blocked == 'person' for s in chosen]))
        center = (best.left + best.right) / 2
        half = best.width / 2
        if cover > .45:
            reasons.append('arm covers much of this area')
        if neighbour > .4:
            reasons.append('another person touches this silhouette')
        confidence = base_conf * (1 - .6 * cover) * (1 - .5 * neighbour) * (1. if hips_seen else .7)
        return Region(name, center, axis, normal, float(half), float((hi - lo) * length / 2),
                      _edges(chosen, 'left'), _edges(chosen, 'right'), float(1 - cover), float(confidence),
                      bool(confidence > .25), tuple(reasons),
                      {'level_t': float(best.t), 'level': 'measured extremum' if pick else f'prior t={prior_t}',
                       'width': 'measured outer silhouette', 'arm_cover': cover, 'arm_at_edge': edge_arm,
                       'view': info['view']}, tuple(chosen))

    regions['waist'] = trunk_region('waist', .50, .90, .72, np.argmin)
    regions['hips'] = trunk_region('hips', .90, 1.18, 1.0, np.argmax)
    regions['torso'] = trunk_region('torso', .05, 1.0, .5, None)
    regions['chest'] = _chest(info, outer, inner, base_conf, trunk_region, origin)
    span = abs(info['span'])
    regions['shoulders'] = Region('shoulders', info['shoulder'], normal, axis, span / 2, .12 * length,
                                  visibility=1., confidence=base_conf, editable=bool(info['view'] in ('front', 'three_quarter', 'back')),
                                  reasons=() if info['view'] != 'profile' else ('profile: shoulder width not visible',),
                                  evidence={'width': 'shoulder joints'})
    heads = [points[i] for i in range(5) if ok[i]]
    if heads:
        head = np.mean(heads, axis=0)
        secs = sections(label, mask, shoulder, head - np.asarray(origin, np.float32), PART['neck'], count=7, start=.15, stop=.75,
                        reach=.5 * length, others=others, origin=origin)
        regions['neck'] = _limb_region('neck', secs, info['shoulder'], head, base_conf, origin)
    return label, info, regions


def _chest(info, outer, inner, base_conf, trunk_region, origin):
    """Chest/bust control region.

    Front view: centred between the measured torso edges at chest level.
    Profile: placed on the measured anterior surface (never on the arm), at the level where the front protrudes most.
    """
    axis, normal, length = info['axis'], info['normal'], info['length']
    if info['back']:
        return Region('chest', None, axis, normal, reasons=('back view: chest not visible',), evidence={'view': 'back'})
    lo, hi = .16, .56
    chosen = [s for s in outer if lo <= s.t <= hi and s.visible]
    if len(chosen) < 3:
        why = 'chest is hidden behind another person' if info.get('chest_behind_other') else 'torso silhouette not measurable at chest level'
        return Region('chest', None, axis, normal, reasons=(why,), evidence={'view': info['view']})
    frontness = info['frontness']
    cover = float(np.mean([s.arm_cover for s in chosen]))
    reasons = []
    evidence = {'view': info['view'], 'frontness': frontness, 'arm_cover': cover, 'width': 'measured outer silhouette'}
    front_center = None
    prior = min(chosen, key=lambda s: abs(s.t - CHEST_PRIOR_T))
    front_center = (prior.left + prior.right) / 2
    front_half = prior.width / 2
    if frontness >= .62:
        center, half, level = front_center, front_half, prior.t
        evidence['level'] = f'prior t={CHEST_PRIOR_T} (front view has no depth cue)'
        confidence = base_conf * (1 - .55 * cover)
        if cover > .45:
            reasons.append('arms cover the chest: only the visible outline is adjustable')
    else:
        facing = info['facing']
        if not facing:
            return Region('chest', front_center, axis, normal, float(front_half), float(.2 * length), visibility=float(1 - cover),
                          confidence=float(.2 * base_conf), editable=False,
                          reasons=('turned body but facing direction is unknown (no face or foot cue)',), evidence=evidence)
        side = 'right' if facing > 0 else 'left'
        # Torso-only sections stop at the first arm pixel, so an arm held in front is never read as chest.
        own = {round(s.t, 4): s for s in inner if s.visible}
        rows = [(s, own[round(s.t, 4)]) for s in chosen if round(s.t, 4) in own]
        if len(rows) < 2:
            return Region('chest', front_center, axis, normal, float(front_half), float(.2 * length), visibility=float(1 - cover),
                          confidence=float(.2 * base_conf), editable=False,
                          reasons=('an arm hides the torso at chest level',), evidence=evidence)
        reach = np.array([float((getattr(t, side) - o.center) @ normal) * facing for o, t in rows])
        free = np.array([getattr(t, side + '_blocked') != 'arm' for o, t in rows])
        if free.sum() >= 2:
            pick = int(np.flatnonzero(free)[np.argmax(reach[free])])
            # A real bust apex is a peak inside the chest band that stands out from both ends of it. When the largest
            # reach is simply the first or last row (a sloping front, a belly, a raised shoulder), nothing was measured:
            # use the prior level and say so. On OCHuman 72 of 157 "measured" levels were such end-of-range picks.
            ends = (reach[0], reach[-1])
            peak = 0 < pick < len(rows) - 1 and reach[pick] - max(ends) >= .012 * length
            if peak:
                evidence['level'] = 'measured: most anterior point of the torso outline'
            else:
                usable = np.flatnonzero(free)
                pick = int(usable[np.argmin([abs(rows[i][0].t - CHEST_PRIOR_T) for i in usable])])
                evidence['level'] = f'prior t={CHEST_PRIOR_T} (no distinct anterior peak in the outline)'
        else:
            pick = int(np.argmax(reach))
            reasons.append('an arm lies in front of the chest: anterior surface hidden')
            evidence['level'] = 'arm-occluded: torso extent behind the arm'
        apex = rows[pick][0]
        depth = max(reach[pick], 1.)
        profile_center = apex.center + normal * facing * (.58 * depth)
        profile_half = max(.42 * depth, .10 * length)
        w = float(np.clip((frontness - .30) / .32, 0, 1))      # 0 = profile, 1 = front
        center = profile_center * (1 - w) + front_center * w
        half = profile_half * (1 - w) + front_half * w
        level = apex.t
        evidence.update(anterior_reach=float(depth), facing=float(facing), facing_source=info['facing_source'],
                        arm_at_front=float(np.mean(~free)))
        confidence = base_conf * (1 - .5 * float(np.mean(~free))) * (1 - .3 * cover)
    evidence['level_t'] = float(level)
    return Region('chest', center, axis, normal, float(half), float(.20 * length), _edges(chosen, 'left'), _edges(chosen, 'right'),
                  float(1 - cover), float(confidence), bool(confidence > .25), tuple(reasons), evidence, tuple(chosen))


def leg_state(points, scores):
    """Flags that decide whether leg-length tools are meaningful for this pose."""
    ok = scores >= MIN_SCORE
    out = {'seated_or_foreshortened': False, 'crossed': False, 'cropped': False, 'reasons': []}
    ratios = []
    for hip, knee, ankle in ((L_HIP, L_KN, L_AN), (R_HIP, R_KN, R_AN)):
        if ok[hip] and ok[knee] and ok[ankle]:
            thigh = np.linalg.norm(points[knee] - points[hip])
            calf = np.linalg.norm(points[ankle] - points[knee])
            ratios.append(thigh / max(calf, 1e-3))
            down = points[knee] - points[hip]
            if abs(down[0]) > 1.2 * abs(down[1]):
                out['seated_or_foreshortened'] = True
        elif ok[hip] and ok[knee]:
            out['cropped'] = True
    if ratios and min(ratios) < .62:
        out['seated_or_foreshortened'] = True
    if all(ok[[L_HIP, R_HIP, L_KN, R_KN, L_AN, R_AN]]):
        def cross(a, b, c, d):
            def side(p, q, r):
                return np.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]))
            return side(a, b, c) != side(a, b, d) and side(c, d, a) != side(c, d, b)
        segs = ((L_HIP, L_KN), (L_KN, L_AN)), ((R_HIP, R_KN), (R_KN, R_AN))
        out['crossed'] = any(cross(points[a], points[b], points[c], points[d]) for a, b in segs[0] for c, d in segs[1])
    if out['seated_or_foreshortened']:
        out['reasons'].append('thigh foreshortened or horizontal: leg length is not measurable in 2D')
    if out['crossed']:
        out['reasons'].append('legs cross: left/right leg edits overlap')
    if out['cropped']:
        out['reasons'].append('lower leg outside the frame')
    return out
