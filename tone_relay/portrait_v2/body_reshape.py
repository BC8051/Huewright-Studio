"""Body reshape driven by the measured body surface (P7).

Every control moves the silhouette edges that `surface` measured for its region, perpendicular to the part's axis.
Edges that touch an arm, another part of the same body, another person or the frame stay where they are, and
everything that is not being edited (other parts, joints, the head, hands, rigid accessories, other people, the
background ring) is pinned with zero-displacement anchors. One backward field per person is built with `warp.build`.

A control whose region was not measured is not applied; `availability` says why, so the UI can show a disabled
slider with its reason instead of a slider that silently does nothing.
"""
from dataclasses import dataclass, field as dc_field

import cv2
import numpy as np

from . import warp
from .parsing import INDEX, RIGID
from .surface import PART, PARTS

AMPLITUDE = .30      # value 1.0 changes the measured width by this fraction (not calibrated against any product)
# name -> (two-sided, regions it drives)
CONTROLS = {
    'upper_arms': (True, ('left_upper_arm', 'right_upper_arm')),
    'forearms': (True, ('left_forearm', 'right_forearm')),
    'chest': (False, ('chest',)),
    'waist': (False, ('waist',)),
    'hips': (False, ('hips',)),
    'torso': (False, ('torso',)),
    'thighs': (True, ('left_thigh', 'right_thigh')),
    'calves': (True, ('left_calf', 'right_calf')),
}
TRUNK = ('chest', 'waist', 'hips', 'torso')
NOT_IMPLEMENTED = {}                               # every listed control now has an engine; kept so callers need not change
# Controls that change lengths, not widths. They work on whole rows of the picture (see `stature_field`).
STATURE = {'leg_length': .12, 'height': .06}       # value 1.0 lengthens the legs / the body below the shoulders by this fraction
HEADROOM = (.45, 2.2)                              # the strip above the head may be squeezed to / stretched to this x its height
UPRIGHT = 22.                                      # degrees from vertical the hip-to-ankle line may lean
TRUNK_SIGMA = {'chest': .11, 'waist': .12, 'hips': .12}
BAND_MIN, BAND_MOVE, BAND_WIDTH = 12., 4., .8   # background band beyond a moved outline: px, x displacement, x half-width
STILL = tuple(PART[n] for n in ('head', 'left_hand', 'right_hand', 'left_foot', 'right_foot'))


def default_params():
    from . import body_dense
    return dict({name: [0., 0.] if pair else 0. for name, (pair, _) in CONTROLS.items()}, **{name: 0. for name in STATURE},
                **{name: 0. for name in body_dense.CONTROLS})


def is_identity(params):
    return not any(np.any(np.asarray(v, np.float32)) for v in (params or {}).values())


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-6 else np.zeros(2, np.float32)


def _smooth(a, b, x):
    t = np.clip((np.asarray(x, np.float32) - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _raster(person, raster, point, fill=0):
    x0, y0, x1, y1 = person.window
    x, y = int(round(float(point[0]) - x0)), int(round(float(point[1]) - y0))
    if raster is None or not (0 <= x < raster.shape[1] and 0 <= y < raster.shape[0]):
        return fill
    return raster[y, x]


def _side_state(person, section, side, part_ids):
    """'' when this silhouette edge is free to move, otherwise what holds it."""
    blocked = getattr(section, side + '_blocked')
    if blocked:
        return {'arm': 'an arm', 'person': 'another person', 'frame': 'the frame edge'}.get(blocked, blocked)
    edge = getattr(section, side)
    mid = (section.left + section.right) / 2
    out = edge - mid
    n = float(np.linalg.norm(out))
    if n < 1.5:
        return 'too thin to measure'
    out = out / n
    # The edge itself may be an arm lying on the trunk (the trunk outline is allowed to pass through arms).
    own = int(_raster(person, person.parts, edge - 1.5 * out))
    if own and own not in part_ids:
        return PARTS[own].replace('_', ' ')
    for d in (2.5, 4.5):
        q = edge + d * out
        if _raster(person, person.others, q, False):
            return 'another person'
        other = int(_raster(person, person.parts, q))
        if other and other not in part_ids and float(_raster(person, person.mask, q, 0.)) >= .5:
            return PARTS[other].replace('_', ' ')
    return ''


def _inner_edge(person, mid, edge, part):
    """Where the trunk itself ends on the way from `mid` to an arm-covered `edge`: (boundary, far side of the arm).

    None when the arm lies across the trunk (less than 55 % of the half-width is trunk): that is occlusion, not contact.
    """
    span = edge - mid
    n = int(np.linalg.norm(span))
    if n < 4 or person.parts is None:
        return None
    x0, y0 = person.window[:2]
    line = np.rint(mid[None] + np.linspace(0, 1, n + 1)[:, None] * span[None] - (x0, y0)).astype(int)
    h, w = person.parts.shape
    line[:, 0] = line[:, 0].clip(0, w - 1)
    line[:, 1] = line[:, 1].clip(0, h - 1)
    own = person.parts[line[:, 1], line[:, 0]] == part
    if not own[0]:
        return None
    gaps = np.flatnonzero(~own)
    last = n if not len(gaps) else int(gaps[0]) - 1
    # Parsing specks: accept a short gap when the trunk continues behind it.
    if len(gaps) and own[gaps[0]:gaps[0] + 4].any() and own[min(n, gaps[0] + 3):].mean() > .6:
        rest = np.flatnonzero(~own[gaps[0] + 3:])
        last = n if not len(rest) else int(gaps[0] + 3 + rest[0]) - 1
    if last >= n or last < .55 * n:
        return None
    return mid + span * (last / n), edge


def straight_lines(rgb8, person, scale=1., *, min_fraction=.16):
    """Long straight edges around one person that are not part of the body: props, door frames, railings.

    `rgb8` is the photo, `scale` its px per analysis px. Returns K x 2 x 2 segments in analysis px. These are what a
    width edit visibly bends, so `plan` holds any outline that would drag one sideways and `build_field` pins them.
    """
    x0, y0, x1, y1 = person.window
    pad = .15 * max(x1 - x0, y1 - y0)
    fw, fh = person.frame if person.frame else (rgb8.shape[1] / scale, rgb8.shape[0] / scale)
    ax0, ay0, ax1, ay1 = max(0., x0 - pad), max(0., y0 - pad), min(float(fw), x1 + pad), min(float(fh), y1 + pad)
    crop = rgb8[int(ay0 * scale):int(np.ceil(ay1 * scale)), int(ax0 * scale):int(np.ceil(ax1 * scale))]
    if crop.size == 0:
        return np.zeros((0, 2, 2), np.float32)
    k = min(1., 1024. / max(crop.shape[:2]))
    gray = cv2.cvtColor(cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else crop, cv2.COLOR_RGB2GRAY)
    found = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    if found is None:
        return np.zeros((0, 2, 2), np.float32)
    seg = found.reshape(-1, 2, 2) / (k * scale) + np.array((ax0, ay0), np.float32)
    length = np.linalg.norm(seg[:, 1] - seg[:, 0], axis=1)
    seg = seg[length >= min_fraction * max(x1 - x0, y1 - y0)]
    keep = []
    for a, b in seg:
        # Mostly outside this person's own mask (a seam or stripe on the clothes moves with the body).
        pts = a[None] + np.linspace(0, 1, 16)[:, None] * (b - a)[None]
        own = np.mean([float(_raster(person, person.mask, q, 0.)) >= .5 for q in pts])
        keep.append(own < .5)
    return seg[np.asarray(keep, bool)].astype(np.float32) if len(seg) else seg.astype(np.float32)


def _person_near(person, edge, out, radius):
    """True when another detected person lies within `radius` beyond this outline: moving it would drag them."""
    if person.others is None:
        return False
    return any(_raster(person, person.others, edge + d * out, False) for d in np.arange(2., radius + 1., 2.))


def _object_near(person, edge, out, radius):
    """True when a detected object (a bag, an umbrella, a chair ...) lies within `radius` of this outline point, in any
    direction: the sections above and below a held outline must not drag the object either."""
    objects = getattr(person, 'objects', None)
    if objects is None:
        return False
    cache = person.__dict__.get('_object_distance')
    if cache is None or cache[0] is not objects:
        cache = (objects, cv2.distanceTransform((~objects).astype(np.uint8), cv2.DIST_L2, 3))
        person.__dict__['_object_distance'] = cache
    return float(_raster(person, cache[1], edge, 1e6)) < radius + 1


MIN_MOVE = .6        # analysis px: a smaller change cannot be seen, so the control reports that instead of "applied"


def _line_near(lines, point, direction, radius):
    """True when a straight segment that this sideways move would bend passes within `radius` of `point`."""
    if lines is None or not len(lines):
        return False
    a, b = lines[:, 0], lines[:, 1]
    ab = b - a
    t = np.clip(((point - a) * ab).sum(1) / np.maximum(1e-6, (ab * ab).sum(1)), 0, 1)
    dist = np.linalg.norm(a + t[:, None] * ab - point, axis=1)
    # A line that runs along the move direction is only compressed along itself and stays straight.
    cos = np.abs((ab / np.maximum(1e-6, np.linalg.norm(ab, axis=1))[:, None]) @ direction)
    return bool(np.any((dist < radius) & (cos < .90)))


@dataclass(eq=False)
class Plan:
    """Control points of one person's body edit."""
    points: np.ndarray                 # N x 2 moved silhouette points (analysis px)
    displacement: np.ndarray           # N x 2
    regions: list                      # region name of every moved point
    fixed: np.ndarray                  # M x 2 pinned points that belong to the edited sections (centres, held edges)
    report: dict = dc_field(default_factory=dict)   # control -> {'applied', 'sections', 'held', 'reasons'}


def _limb_gain(t):
    return _smooth(0., .30, t) * (1 - _smooth(.74, 1., t))


def _trunk_gain(person, params):
    """Width gain along the torso axis (t = 0 shoulders, 1 hips) from all active trunk controls."""
    active = {}
    for name in TRUNK:
        value = float(params.get(name, 0.) or 0.)
        region = person.regions.get(name)
        if value and region is not None and region.editable:
            active[name] = (value, region)

    def gain(t):
        g = 0.
        for name, (value, region) in active.items():
            if name == 'torso':
                g = g + value * _smooth(.08, .22, t) * (1 - _smooth(1.0, 1.16, t))
            else:
                level = region.evidence.get('level_t', {'chest': .34, 'waist': .72, 'hips': 1.}[name])
                g = g + value * np.exp(-.5 * ((t - level) / TRUNK_SIGMA[name]) ** 2)
        return g
    return active, gain


def availability(person):
    """control -> {'editable': bool, 'reasons': [...]} (two-sided controls: per side under 'left'/'right')."""
    out = {}
    for name, (pair, regions) in CONTROLS.items():
        sides = {}
        for region_name in regions:
            region = person.regions.get(region_name)
            if region is None:
                sides[region_name] = {'editable': False, 'reasons': ['not analysed (no body skeleton)']}
            else:
                sides[region_name] = {'editable': bool(region.editable),
                                      'reasons': list(region.reasons) or ([] if region.editable else ['not measurable'])}
        if pair:
            out[name] = {'left': sides[regions[0]], 'right': sides[regions[1]],
                         'editable': any(s['editable'] for s in sides.values())}
        else:
            out[name] = sides[regions[0]]
    for name, why in NOT_IMPLEMENTED.items():
        out[name] = {'editable': False, 'reasons': [why]}
    out.update(stature_state(person))
    from . import body_dense
    out.update(body_dense.state(person))
    return out


def _stature_rows(person):
    """Rows (analysis px) the length controls work between, or (None, reason).

    top: top of the person (hair included); neck: shoulder line; hip: hip line; foot: the ankles, or the bottom of the
    frame when the legs run out of it. Measured from the skeleton and the mask, never assumed.
    """
    if person.keypoints is None or person.mask is None or person.frame is None:
        return None, 'not analysed (no body skeleton)'
    pts, ok = person.keypoints, person.keypoint_scores >= .30
    width, height = person.frame
    if not (ok[5] and ok[6] and ok[11] and ok[12]):
        return None, 'shoulders or hips were not found'
    neck, hip = float(pts[[5, 6], 1].mean()), float(pts[[11, 12], 1].mean())
    hip_mid = pts[[11, 12]].mean(0)
    if hip - neck < 12:
        return None, 'the body is not upright in the picture (shoulders are not above the hips)'
    knees, ankles = [i for i in (13, 14) if ok[i]], [i for i in (15, 16) if ok[i]]
    if not knees:
        return None, 'the legs are not visible'
    low = pts[ankles].mean(0) if ankles else pts[knees].mean(0)
    lean = float(np.degrees(np.arctan2(abs(low[0] - hip_mid[0]), max(low[1] - hip_mid[1], 1e-3))))
    if low[1] - hip_mid[1] < .35 * (hip - neck) or lean > UPRIGHT:
        return None, 'the legs do not run down the picture (sitting, lying or strongly leaning): stretching rows would distort them'
    lean_trunk = float(np.degrees(np.arctan2(abs(hip_mid[0] - pts[[5, 6], 0].mean()), hip - neck)))
    if lean_trunk > UPRIGHT + 8:
        return None, 'the trunk leans too far for a row stretch'
    x0, y0, _, _ = person.window
    rows = np.nonzero((person.mask >= .5).any(1))[0]
    if not len(rows):
        return None, 'no silhouette'
    top = float(y0 + rows[0])
    foot = float(min(height, pts[ankles, 1].max())) if len(ankles) == 2 else float(height)
    if foot - hip < 12:
        return None, 'the legs are not visible'
    if top < 6:
        return None, 'the head touches the top of the frame: there is no strip above it to take up the change'
    return {'top': top, 'neck': max(neck, top + 4), 'hip': hip, 'foot': foot, 'cut': len(ankles) < 2}, None


def stature_state(person):
    rows, why = _stature_rows(person)
    return {name: {'editable': rows is not None, 'reasons': [] if rows is not None else [why]} for name in STATURE}


def stature_field(person, params):
    """(Field or None, report) for leg length and height.

    These cannot be done by moving an outline: the body has to become longer. The rows between the hips and the feet
    (leg length), or between the shoulders and the feet (height), are stretched; the feet stay where they are, the
    upper body moves up as a whole, and the strip of picture above the head is squeezed to take up the difference,
    so the frame keeps its size and nothing is cropped. It is a change of whole rows: horizontal and vertical lines
    stay straight, but everything else standing in those rows (another person, furniture) is stretched with them.
    """
    values = {name: float(np.clip((params or {}).get(name, 0.) or 0., -1, 1)) for name in STATURE}
    if not any(values.values()):
        return None, {}
    rows, why = _stature_rows(person)
    if rows is None:
        return None, {name: {'applied': False, 'sections': 0, 'held': {}, 'reason': why} for name, v in values.items() if v}
    width, height = person.frame
    top, neck, hip, foot = rows['top'], rows['neck'], rows['hip'], rows['foot']

    def knots(k):
        body = 1 + k * STATURE['height'] * values['height']
        legs = body * (1 + k * STATURE['leg_length'] * values['leg_length'])
        out_hip = foot - (foot - hip) * legs
        out_neck = out_hip - (hip - neck) * body
        return out_neck - (neck - top), out_neck, out_hip

    k = 1.
    for _ in range(12):                                   # scale the request back until the strip above the head can take it
        out_top, out_neck, out_hip = knots(k)
        if HEADROOM[0] * top <= out_top <= HEADROOM[1] * top:
            break
        k *= .8
    else:
        return None, {name: {'applied': False, 'sections': 0, 'held': {}, 'reason': 'no room above the head'} for name, v in values.items() if v}
    source = np.array((0., top, neck, hip, foot, height), np.float32)
    output = np.array((0., out_top, out_neck, out_hip, foot, height), np.float32)
    gh = int(min(max(64, height), 1024))
    ys = np.linspace(0, height, gh, dtype=np.float32)
    offsets = np.zeros((gh, 8, 2), np.float32)
    offsets[..., 1] = (np.interp(ys, output, source) - ys)[:, None]
    slopes = np.diff(source) / np.maximum(np.diff(output), 1e-3)
    field = warp.Field((0., 0., float(width), float(height)), offsets, float(1 / slopes.max()), float(k), 'rows')
    moved = float(top - out_top)
    report = {}
    for name, v in values.items():
        if v:
            report[name] = {'applied': abs(moved) >= MIN_MOVE, 'sections': 1, 'held': {}, 'rows': [round(float(x), 1) for x in (out_top, out_neck, out_hip, foot)],
                            'shift': round(moved, 1), 'limited': float(k), 'whole_rows': True, 'feet_out_of_frame': bool(rows['cut'])}
    return field, report


def plan(person, params, lines=None, hold_objects=True):
    """Turn slider values into moved silhouette points. Nothing is invented for regions that were not measured."""
    params = dict(default_params(), **(params or {}))
    points, disp, names, fixed, report = [], [], [], [], {}

    def note(control, **kw):
        entry = report.setdefault(control, {'applied': False, 'sections': 0, 'held': {}, 'reasons': []})
        for k, v in kw.items():
            if k == 'reasons':
                entry['reasons'] += [r for r in v if r not in entry['reasons']]
            elif k == 'held':
                for what in v:
                    entry['held'][what] = entry['held'].get(what, 0) + 1
            elif k == 'sections':
                entry['sections'] += v
            else:
                entry[k] = v
        return entry

    def commit(control, region_name, rows, minimum=3):
        """Accept a region's moved edges only when enough of them are free; otherwise nothing of it moves."""
        count = sum(1 for r in rows if r[0] == 'edge')
        if count < minimum:
            return 0
        if max(float(np.linalg.norm(r[2])) for r in rows if r[0] == 'edge') < MIN_MOVE:
            note(control, reasons=[f'{region_name}: too small in the picture for a visible change'])
            return -1
        for kind, point, d in rows:
            if kind in ('pin', 'outside'):
                fixed.append(point)
            else:
                points.append(point)
                disp.append(d)
                names.append(region_name)
        return count

    def outside(edge, out, d, half):
        """Pin in the background beyond a moved outline: the background gives way inside this band only."""
        q = edge + out * max(BAND_MIN, BAND_MOVE * float(np.linalg.norm(d)), BAND_WIDTH * half)
        if float(_raster(person, person.mask, q, 0.)) >= .5 or _raster(person, person.others, q, False):
            return []          # lands on a body: that body's own pins hold it
        return [('outside', q, None)]

    def move(control, section, scale, part_ids, only=None, follow=False):
        """Scale one cross-section about its midpoint. Returns rows: ('edge' | 'carry' | 'pin', point, displacement)."""
        mid = (section.left + section.right) / 2
        rows = [('pin', mid, None)]
        for side in ('left', 'right'):
            edge = getattr(section, side)
            if only not in (None, side):
                rows.append(('pin', edge, None))
                continue
            held = _side_state(person, section, side, part_ids)
            if held and follow and getattr(section, side + '_blocked') not in ('person', 'frame') and held != 'another person':
                # An arm (or hand) resting against the trunk: move the trunk/arm boundary and carry the arm with it.
                inner = _inner_edge(person, mid, edge, part_ids[0])
                if inner is not None:
                    boundary, far = inner
                    d = (boundary - mid) * (scale - 1)
                    size = float(np.linalg.norm(d))
                    if size > 0 and _line_near(lines, far + d, d / size, max(10., 3.5 * size)):
                        rows.append(('pin', edge, None))
                        note(control, held=['a straight object or line'])
                        continue
                    if _person_near(person, far, _unit(far - mid), max(10., 3.5 * size)):
                        rows.append(('pin', edge, None))
                        note(control, held=['another person'])
                        continue
                    if hold_objects and _object_near(person, far, _unit(far - mid), max(10., 3.5 * size)):
                        rows.append(('pin', edge, None))
                        note(control, held=['an object'])
                        continue
                    rows.append(('edge', boundary, d))
                    for f in (.5, 1.):
                        rows.append(('carry', boundary + f * (far - boundary), d))
                    rows += outside(far, _unit(far - mid), d, float(np.linalg.norm(far - mid)))
                    note(control, carried=report.get(control, {}).get('carried', 0) + 1)
                    continue
            if held:
                rows.append(('pin', edge, None))
                note(control, held=[held])
                continue
            d = (edge - mid) * (scale - 1)
            size = float(np.linalg.norm(d))
            if size > 0 and (_line_near(lines, edge, d / size, max(10., 3.5 * size))
                             or _line_near(lines, edge + d, d / size, max(10., 3.5 * size))):
                rows.append(('pin', edge, None))
                note(control, held=['a straight object or line'])
                continue
            if _person_near(person, edge, _unit(edge - mid), max(10., 3.5 * size)):
                rows.append(('pin', edge, None))
                note(control, held=['another person'])
                continue
            # A thing the person holds or leans on would be bent with the outline; the outline stays there instead.
            if hold_objects and _object_near(person, edge, _unit(edge - mid), max(10., 3.5 * size)):
                rows.append(('pin', edge, None))
                note(control, held=['an object'])
                continue
            rows.append(('edge', edge, d))
            rows += outside(edge, _unit(edge - mid), d, float(np.linalg.norm(edge - mid)))
        return rows

    # ---- limbs and neck -----------------------------------------------------------------------------------
    for control, (pair, regions) in CONTROLS.items():
        if control in TRUNK:
            continue
        values = params[control] if pair else [params[control]]
        for value, region_name in zip(values, regions):
            value = float(value)
            if not value:
                continue
            region = person.regions.get(region_name)
            if region is None or not region.editable:
                note(control, reasons=[f'{region_name}: ' + '; '.join(region.reasons if region is not None and region.reasons
                                                                       else ('not measurable',))])
                continue
            ids = (PART[region_name],)
            seen = [s for s in region.sections if s.visible]
            ts = np.array([s.t for s in seen], np.float32)
            span = (ts - ts.min()) / max(1e-6, ts.max() - ts.min()) if len(ts) > 1 else np.full(len(ts), .5)
            gains = _limb_gain(.08 + .84 * span)
            rows = [r for sec, g in zip(seen, gains) if g > .02 for r in move(control, sec, 1 + AMPLITUDE * value * float(g), ids)]
            moved = commit(control, region_name, rows)
            if moved > 0:
                note(control, applied=True, sections=moved)
            elif moved == 0:
                note(control, reasons=[f'{region_name}: its outline touches other parts along its whole length'])

    # ---- trunk: one continuous width profile along the torso axis ------------------------------------------
    active, gain = _trunk_gain(person, params)
    for name in TRUNK:
        value = float(params.get(name, 0.) or 0.)
        region = person.regions.get(name)
        if value and (region is None or not region.editable):
            note(name, reasons=['; '.join(region.reasons) if region is not None and region.reasons else 'not measurable'])
    if active:
        info = person.orientation
        ids = (PART['torso'],)
        turned = info.get('frontness', 1.) < .62
        facing = info.get('facing', 0.)
        front = ('right' if facing > 0 else 'left') if turned and facing else None
        key = '+'.join(active)
        rows = []
        for sec in info.get('torso_sections', ()):
            if not sec.visible:
                continue
            g = float(gain(sec.t))
            if abs(g) < .02:
                continue
            # A turned chest is only edited on its anterior outline; the back stays.
            chest_share = 0.
            if front and 'chest' in active:
                level = active['chest'][1].evidence.get('level_t', .34)
                chest_share = abs(active['chest'][0] * np.exp(-.5 * ((sec.t - level) / TRUNK_SIGMA['chest']) ** 2)) / max(1e-6, abs(g))
            only = front if chest_share > .5 else None
            scale = 1 + AMPLITUDE * float(np.clip(g, -1.3, 1.3)) * (2. if only else 1.)
            # Below the hip joints the outline of the hips is thigh-owned; it is still the hip outline.
            here = ids + ((PART['left_thigh'], PART['right_thigh']) if sec.t >= .85 else ())
            rows += move(key, sec, scale, here, only, follow=True)
        moved = commit(key, 'torso', rows)
        entry = report.pop(key, {'held': {}})
        for name in active:
            note(name, applied=moved > 0, sections=max(0, moved), held=[k for k, n in entry['held'].items() for _ in range(n)],
                 carried=entry.get('carried', 0),
                 reasons=entry.get('reasons', []) if moved else ['arms or other people cover the trunk outline on both sides'])
    as_array = lambda rows: np.asarray(rows, np.float32).reshape(-1, 2)
    return Plan(as_array(points), as_array(disp), names, as_array(fixed), report)


def _anchors(person, moved, targets, reach, roi, active_regions, face_points=None, lines=None, hold_objects=True):
    """Zero-displacement points for everything that must not move."""
    x0, y0, x1, y1 = roi
    rows = []
    # Sections of every region that is not being edited: centre and both edges.
    for name, region in person.regions.items():
        if name in active_regions or name in ('torso', 'chest', 'waist', 'hips', 'shoulders'):
            continue
        for s in region.sections:
            if s.visible:
                rows += [s.left, s.right, (s.left + s.right) / 2]
    if 'torso' not in active_regions:
        for s in person.orientation.get('torso_sections', ()):
            if s.visible:
                rows += [s.left, s.right, (s.left + s.right) / 2]
    if person.keypoints is not None:
        rows += [person.keypoints[i] for i in range(5, 17) if person.keypoint_scores[i] >= .3]
    if face_points is not None:
        rows += list(face_points)
    # Rasters: head, hands, feet, rigid accessories and other people, sampled on a coarse lattice.
    wx0, wy0, wx1, wy1 = person.window
    step = max(4, int(round(max(x1 - x0, y1 - y0) / 48)))
    ys, xs = np.mgrid[max(wy0, int(y0)):min(wy1, int(y1)):step, max(wx0, int(x0)):min(wx1, int(x1)):step]
    if ys.size:
        ly, lx = ys - wy0, xs - wx0
        keep = np.zeros(ys.shape, bool)
        if person.parts is not None:
            keep |= np.isin(person.parts[ly, lx], STILL)
        if person.parsing is not None:
            keep |= np.isin(person.parsing[ly, lx], [INDEX[n] for n in RIGID]) & (person.mask[ly, lx] >= .5)
        if person.others is not None:
            keep |= person.others[ly, lx]
        if hold_objects and getattr(person, 'objects', None) is not None:
            keep |= person.objects[ly, lx]
        rows += list(np.stack((xs[keep], ys[keep]), -1).astype(np.float32))
    if lines is not None:
        for a, b in lines:
            n = max(2, int(np.linalg.norm(b - a) / 10))
            rows += list(a[None] + np.linspace(0, 1, n)[:, None] * (b - a)[None])
    # Ring on the ROI border.
    n = 14
    t = np.linspace(0, 1, n, endpoint=False)
    rows += list(np.concatenate((np.stack((x0 + t * (x1 - x0), np.full(n, y0)), -1), np.stack((np.full(n, x1), y0 + t * (y1 - y0)), -1),
                                 np.stack((x1 - t * (x1 - x0), np.full(n, y1)), -1), np.stack((np.full(n, x0), y1 - t * (y1 - y0)), -1))))
    pts = np.asarray(rows, np.float32).reshape(-1, 2)
    pts = pts[(pts[:, 0] >= x0) & (pts[:, 0] <= x1) & (pts[:, 1] >= y0) & (pts[:, 1] <= y1)]
    if len(pts) and len(moved):
        # An anchor right next to a moving edge would demand an impossible gradient; the edge wins there.
        keep = np.ones(len(pts), bool)
        for group in (moved, targets):
            d = np.linalg.norm(pts[:, None] - group[None], axis=2)
            keep &= (d >= reach[None]).all(1)
        pts = pts[keep]
    return pts


def build_field(person, params, *, method='piecewise', face_points=None, lines=None, hold_objects=True):
    """(Field or None, report). The report lists, per control, whether it was applied and what held edges back."""
    params = {k: v for k, v in (params or {}).items() if k in CONTROLS}
    if is_identity(params) or not person.regions:
        return None, {}
    p = plan(person, params, lines, hold_objects)
    if not len(p.points) or not np.any(p.displacement):
        return None, p.report
    size = np.linalg.norm(p.displacement, axis=1)
    targets = p.points + p.displacement
    both = np.concatenate((p.points, targets))
    pad = max(24., 4. * float(size.max()), .12 * float(np.ptp(both, axis=0).max()))
    roi = (float(both[:, 0].min() - pad), float(both[:, 1].min() - pad), float(both[:, 0].max() + pad), float(both[:, 1].max() + pad))
    reach = np.maximum(8., 3. * size)
    # Pins that belong to the edited sections are kept even when they are close (a thin limb's centre line).
    own_reach = np.maximum(3., 1.6 * size)
    fixed = p.fixed
    if len(fixed):
        keep = np.ones(len(fixed), bool)
        for group in (p.points, targets):
            keep &= (np.linalg.norm(fixed[:, None] - group[None], axis=2) >= own_reach[None]).all(1)
        fixed = fixed[keep]
    other = _anchors(person, p.points, targets, reach, roi, set(p.regions), face_points, lines, hold_objects)
    points = np.concatenate((p.points, fixed, other)).astype(np.float32)
    displacement = np.concatenate((p.displacement, np.zeros_like(fixed), np.zeros_like(other))).astype(np.float32)
    points, keep = np.unique(np.round(points, 2), axis=0, return_index=True)
    grid = int(np.clip(max(roi[2] - roi[0], roi[3] - roi[1]) / 5, warp.GRID, 400))
    field = warp.build(points, displacement[keep], roi, method=method, grid=grid)
    for entry in p.report.values():
        if entry['applied'] and field.limited < 1:
            entry['limited'] = field.limited
    return field, p.report
