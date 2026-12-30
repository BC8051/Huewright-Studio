"""Landmark-guided local portrait warping at the original image size."""
from dataclasses import dataclass
from threading import Lock

import cv2
import numpy as np

from .color import smoothstep
from .portrait_pose import lower_leg_segments

FACE_CONTROLS = (
    ('face_width', '臉部寬度'), ('face_length', '臉部長度'), ('cheeks', '顴骨寬度'),
    ('jaw', '下顎寬度'), ('chin', '下巴長度'), ('eyes', '眼睛大小'), ('eye_spacing', '眼距'),
    ('nose', '鼻翼寬度'), ('nose_length', '鼻子長度'), ('mouth', '嘴巴大小'), ('smile', '嘴角高度'),
)
BODY_CONTROLS = (
    ('body', '整體身形'), ('head', '頭部大小'), ('height', '身高'), ('torso', '上身長度'),
    ('contour', '身形線條'),
    ('neck', '脖子寬度'), ('neck_length', '脖子長度'), ('shoulders', '肩寬'), ('shoulder_line', '肩線高度'),
    ('arms', '手臂寬度'), ('bust', '胸部豐盈'), ('bust_width', '胸圍寬度'),
    ('waist', '腰部寬度'), ('waist_length', '腰部長度'),
    ('hips', '臀部大小'), ('hip_lift', '臀線高度'),
    ('thighs', '大腿寬度'), ('calves', '小腿寬度'), ('legs', '腿長'),
)


@dataclass(frozen=True)
class Reshape:
    face_width: float = 0.
    face_length: float = 0.
    cheeks: float = 0.
    jaw: float = 0.
    chin: float = 0.
    eyes: float = 0.
    eye_spacing: float = 0.
    nose: float = 0.
    nose_length: float = 0.
    mouth: float = 0.
    smile: float = 0.
    body: float = 0.
    head: float = 0.
    height: float = 0.
    torso: float = 0.
    contour: float = 0.
    neck: float = 0.
    neck_length: float = 0.
    shoulders: float = 0.
    shoulder_line: float = 0.
    arms: float = 0.
    bust: float = 0.
    bust_width: float = 0.
    waist: float = 0.
    waist_length: float = 0.
    hips: float = 0.
    hip_lift: float = 0.
    thighs: float = 0.
    calves: float = 0.
    legs: float = 0.
    protect_clothes: bool = True
    # 3.2: ((place, ((name, value), ...)), ...): persons whose face has a shape of its own (one_person.py). What stands
    # above is for the main person only, as it always was. Not written into a record while it is empty.
    people: tuple = ()

    @property
    def body_active(self):
        return any(getattr(self, name) for name, _ in BODY_CONTROLS if name != 'head')


def _length(vector):
    return float(np.hypot(vector[0], vector[1]))


def _axis(vector):
    return vector / max(1.e-5, _length(vector))


def _perpendicular(axis):
    return np.array((-axis[1], axis[0]), dtype=np.float32)


def _primary_face(faces, pose):
    if not len(faces):
        return None
    if pose is not None and pose.visible(0):
        center = pose.points[0]
        distance = (faces[:, :2] + faces[:, 2:4] / 2 - center) ** 2
        best = int(np.argmin(distance.sum(axis=1)))
        if np.sqrt(distance[best].sum()) < max(.08, 1.1 * faces[best, 2]):
            return faces[best]
    return faces[int(np.argmax(faces[:, 2] * faces[:, 3]))]


def length_legs(segments, *, allow_crop=True):
    visible = tuple(leg for leg in segments if leg.hip is not None and leg.end[1] - leg.hip[1] > .085)
    complete = tuple(leg for leg in visible if not leg.cropped)
    return complete or (visible if allow_crop else ())


def _length_span(segments, height):
    start = np.mean([leg.hip[1] for leg in segments]) * height
    stop = max(leg.end[1] for leg in segments) * height
    return start, stop


def _torso_front(pose, *, hips_in_frame=True):
    """Unit normal of the torso in the pose model's metric space (x to the right, z away from the camera).

    `hips_in_frame=False` also answers for a half-length portrait: the model still places the hips of a person
    whose waist is below the frame, and the direction the chest faces needs no more than that."""
    if pose.world is None or (hips_in_frame and not pose.visible(23, 24)):
        return None
    shoulders = pose.world[[11, 12]]
    down = pose.world[[23, 24]].mean(axis=0) - shoulders.mean(axis=0)
    front = np.cross(shoulders[1] - shoulders[0], down)
    length = np.linalg.norm(front)
    return front / length if np.isfinite(length) and length > .018 else None


def chest_available(pose):
    if pose is None or not pose.visible(11, 12):
        return False
    left, right = pose.points[[11, 12]]
    x, y = center = (left + right) * .5
    if not (0 <= x <= 1 and 0 <= y < .94):
        return False
    if _length(right-left) > .025:
        return True
    front = _torso_front(pose)
    return bool(front is not None and abs(front[0]) > .50
                and _length(pose.points[[23, 24]].mean(axis=0) - center) > .085)


def _toward_feet(pose, points, shoulder, down):
    """`down` (square to the shoulder line) turned to point from the shoulders to the feet. The shoulder line
    alone cannot say which side the head is on: 2.8.0 took the lower side of the picture, so on a person lying
    down, upside down, or in a photo not yet turned upright, the neck sliders worked on the chest."""
    for body in (shoulder - points[0], points[[23, 24]].mean(axis=0) - shoulder):     # the nose, else the hips
        along = float(body @ down)
        if np.isfinite(along) and abs(along) > .18 * _length(body):
            return -down if along < 0 else down
    return down


def facing_away(pose):
    """The person's back is to the camera (the torso normal points away from it). 胸部豐盈 rounds the chest out
    from its middle; on a back that is a hump between the shoulder blades (2.8.0 offered it there)."""
    if pose is None:
        return False
    front = _torso_front(pose, hips_in_frame=False)
    return bool(front is not None and front[2] > .15)


@dataclass(frozen=True, eq=False)
class _ChestRegion:
    center: np.ndarray
    across: np.ndarray
    span: float
    torso_length: float
    profile: float


def _front_silhouette(pose, size, base, down, anterior, torso_length):
    travel = np.linspace(0., .59 * torso_length, 35, dtype=np.float32)
    levels = np.array((-.045, 0., .045), dtype=np.float32) * torso_length
    samples = base + travel[None, :, None] * anterior + levels[:, None, None] * down
    coords = samples / size * (np.array(pose.mask.shape[::-1], dtype=np.float32) - 1)
    support = cv2.remap(pose.mask, np.ascontiguousarray(coords[..., 0], dtype=np.float32),
                        np.ascontiguousarray(coords[..., 1], dtype=np.float32), cv2.INTER_LINEAR)
    contiguous = np.logical_and.accumulate(support > .44, axis=1)
    reach = travel[np.maximum(0, contiguous.sum(axis=1) - 1)]
    return max(float(np.median(reach)), .24 * torso_length)


def _chest_region(pose, size):
    if not chest_available(pose):
        return None
    points = pose.points * size
    left, right = points[[11, 12]]
    shoulder = (left + right) * .5
    shoulder_axis = right - left
    if shoulder_axis[0] < 0:
        shoulder_axis = -shoulder_axis
    span = max(4., _length(shoulder_axis))
    down = _toward_feet(pose, points, shoulder, _perpendicular(_axis(shoulder_axis)))
    length = span * 1.17
    front = _torso_front(pose)
    if pose.visible(23, 24):
        torso = points[[23, 24]].mean(axis=0) - shoulder
        if _length(torso) > 5:
            down = _axis(torso)
            length = _length(torso)
    elif (front := _torso_front(pose, hips_in_frame=False)) is not None:
        # A turned person cut at the waist (2.8.0: the chest was put at the armpit). The two shoulders nearly
        # coincide in the picture, so neither their line nor their distance says where the chest is; the hips
        # the model places below the frame do. A person facing the camera keeps the shoulder-based frame.
        turned = float(smoothstep(.24, .79, abs(front[0]) / max(1e-6, float(np.hypot(front[0], front[2])))))
        torso = points[[23, 24]].mean(axis=0) - shoulder
        if turned and np.isfinite(torso).all() and _length(torso) > 5:
            down = _axis(down * (1 - turned) + _axis(torso) * turned)
            length += (_length(torso) - length) * turned
    across = -_perpendicular(down)
    base = shoulder + down * (.36 * length)
    lateral = float(front[:2] @ across) if front is not None else 0.
    profile = float(smoothstep(.24, .79, abs(lateral)))
    if profile:
        anterior = across * np.sign(lateral)
        base += down * (.028 * length * profile)
        reach = _front_silhouette(pose, size, base, down, anterior, length)
        base += anterior * (profile * min(.51 * reach, .26 * length))
        span += (max(.20 * length, min(.28 * length, .75 * reach)) - span) * profile
    return _ChestRegion(base, across, span, length, profile)


def pose_guides(pose, shape):
    if pose is None:
        return (), ()
    joints = pose.points
    pairs = ((11,12), (11,13), (13,15), (12,14), (14,16), (11,23), (12,24), (23,24),
             (23,25), (24,26))
    lines = tuple((joints[a], joints[b]) for a, b in pairs if pose.visible(a, b))
    lines += tuple((leg.knee, leg.end) for leg in lower_leg_segments(pose))
    markers = []
    size = np.array(shape[::-1], dtype=np.float32) - 1
    chest = _chest_region(pose, size)
    if chest is not None:
        markers.append(('胸部', chest.center / size))
    if pose.visible(23, 24):
        markers.append(('臀部', joints[[23,24]].mean(axis=0)))
    for hip, knee in ((23,25), (24,26)):
        if pose.visible(hip, knee):
            markers.append(('大腿', joints[[hip,knee]].mean(axis=0)))
    return lines, tuple(markers)


class _Deformation:
    def __init__(self, height, width):
        self.size = np.array((width - 1, height - 1), dtype=np.float32)
        self.x, self.y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
        self.dx = np.zeros_like(self.x)
        self.dy = np.zeros_like(self.y)

    def oval(self, center, axis, radii, width=0., height=0., shift=(0., 0.)):
        if not (width or height or shift[0] or shift[1]) or min(radii) < 2:
            return
        side = _perpendicular(axis)
        x, y = self.x - center[0], self.y - center[1]
        a, b = x * axis[0] + y * axis[1], x * side[0] + y * side[1]
        influence = np.maximum(1 - (a / radii[0]) ** 2 - (b / radii[1]) ** 2, 0) ** 2
        self.dx -= (axis[0] * a * width + side[0] * b * height + shift[0]) * influence
        self.dy -= (axis[1] * a * width + side[1] * b * height + shift[1]) * influence

    def limb(self, joints, valid, a, b, amount, thickness=.28):
        if amount and valid(a, b):
            self.limb_between(joints[a], joints[b], amount, thickness)

    def limb_between(self, start, stop, amount, thickness):
        vector = stop - start
        length = _length(vector)
        self.oval((start + stop) * .5, _perpendicular(_axis(vector)),
                  (length * thickness, length * .72), width=amount)


def _face_geometry(grid, face, cfg):
    left, top, width, height = face[:4] * np.tile(grid.size, 2)
    eye1, eye2, nose, mouth1, mouth2 = face[4:14].reshape(5, 2) * grid.size
    if min(width, height) < 8:
        return
    eye_axis = _axis(eye2 - eye1)
    axis = eye_axis if eye_axis[0] >= 0 else -eye_axis
    down = _perpendicular(axis)
    center = np.array([left + width / 2, top + height / 2], dtype=np.float32)
    eye_center = (eye1 + eye2) * .5
    mouth = (mouth1 + mouth2) * .5
    # A head that lies on its side or is upside down (the detector finds those since 2.8.1): the mouth says which way
    # is down, and the box of a head on its side is as wide as the face is tall.
    if face[10:14].any() and float((mouth - eye_center) @ down) < 0:
        axis, down = -axis, -down
    if abs(down[0]) > abs(down[1]):
        width, height = height, width
    grid.oval(center, axis, (width * .80, height * .77),
              width=.35 * cfg.face_width, height=.27 * cfg.face_length)
    grid.oval(eye_center + down * .22 * height, axis, (width * .71, height * .26), width=.33 * cfg.cheeks)
    grid.oval(mouth + down * .06 * height, axis, (width * .79, height * .28), width=.38 * cfg.jaw)
    grid.oval(mouth + down * .18 * height, axis, (width * .36, height * .25),
              shift=down * (.09 * height * cfg.chin))
    grid.oval(center - down * height * .20, axis, (width * 1.09, height * .92),
              .28 * cfg.head, .28 * cfg.head)
    for eye in (eye1, eye2):
        grid.oval(eye, axis, (width * .23, height * .21), .36 * cfg.eyes, .42 * cfg.eyes,
                  shift=(eye - eye_center) * .18 * cfg.eye_spacing)
    grid.oval(nose, axis, (width * .26, height * .25), .38 * cfg.nose, .28 * cfg.nose_length)
    grid.oval(mouth, axis, (width * .41, height * .20), .32 * cfg.mouth, .23 * cfg.mouth)
    for corner in (mouth1, mouth2):
        grid.oval(corner, axis, (width * .19, height * .14), shift=-down * (.055 * height * cfg.smile))


def protected_clothing(shape, segments, lower_legs=()):
    if segments is None or segments.clothes is None:
        return np.zeros(shape, dtype=bool)
    clothes = cv2.resize(segments.clothes, shape[::-1], interpolation=cv2.INTER_LINEAR) >= .28
    if not lower_legs or not clothes.any():
        return clothes
    # Stockings or boots separate from the skirt should move with their shin.
    # Only release a component when virtually all of it is within the lower-leg bands.
    y, x = np.ogrid[:shape[0], :shape[1]]
    size = np.array((shape[1] - 1, shape[0] - 1), np.float32)
    lower = np.zeros_like(clothes)
    for leg in lower_legs:
        knee, end = leg.knee * size, leg.end * size
        along = _axis(end - knee)
        length = _length(end - knee)
        u, v = x - knee[0], y - knee[1]
        distance = u * along[0] + v * along[1]
        side = abs(u * along[1] - v * along[0])
        lower |= (distance >= -.12 * length) & (distance <= 1.40 * length) & (side <= .58 * length + 2)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(clothes.astype(np.uint8), connectivity=8)
    below = np.bincount(labels[clothes & lower], minlength=count)
    footwear = below >= .97 * stats[:, cv2.CC_STAT_AREA]
    footwear[0] = False
    return clothes & ~footwear[labels]


def _clothes_distance(shape, parts, lower_legs):
    clothes = protected_clothing(shape, parts, lower_legs)
    if not clothes.any():
        return None
    # Freeze garment pixels and a margin for the interpolation footprint.
    # Distances also bound where a moved thigh pixel can sample from.
    locked = cv2.dilate(clothes.astype(np.uint8), np.ones((3, 3), np.uint8))
    return cv2.distanceTransform(1 - locked, cv2.DIST_L2, 5)


def _leg_travel(dx, dy, distance):
    """How much of a leg movement may stay so that no moved pixel is taken from a garment."""
    return np.minimum(1, np.maximum(0, (distance - 1.4) * .62) / np.maximum(np.hypot(dx, dy), 1e-5))


def _limit_leg_warp(legs, distance):
    if distance is None:
        return
    fade = smoothstep(1.4, max(4., min(legs.x.shape) * .032), distance)
    fade *= _leg_travel(legs.dx, legs.dy, distance)
    legs.dx *= fade
    legs.dy *= fade


def _protected_thighs(grid, points, visible, amount, garment_distance):
    mixture = np.zeros_like(grid.x)
    moved_x = np.zeros_like(grid.x)
    moved_y = np.zeros_like(grid.y)
    positions = np.linspace(-.32, 1.32, 70, dtype=np.float32)
    for hip, knee in ((23, 25), (24, 26)):
        if not visible(hip, knee):
            continue
        start, end = points[[hip, knee]]
        direction = end - start
        length = _length(direction)
        if length < 5:
            continue
        along = direction / length
        across = _perpendicular(along)
        x, y = grid.x - start[0], grid.y - start[1]
        t = (x * along[0] + y * along[1]) / length
        sideways = x * across[0] + y * across[1]
        influence = (smoothstep(-.20, .22, t) * (1. - smoothstep(.85, 1.25, t))
                     * (1. - smoothstep(.19, .52, abs(sideways) / length)))
        if garment_distance is not None:
            # Give both sides of a cross-section the same clearance from the hem.
            # A longer transition keeps the visible thigh from pinching at the boundary.
            offsets = np.linspace(-.29, .29, 9, dtype=np.float32)
            samples = start + length * (positions[:, None, None] * along + offsets[None, :, None] * across)
            rows = np.ascontiguousarray(samples[..., 1])
            cols = np.ascontiguousarray(samples[..., 0])
            sampled = cv2.remap(garment_distance, cols, rows, cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_REPLICATE).min(axis=1)
            allowance = smoothstep(max(2.5, .055 * length), max(5., .36 * length), sampled)
            influence *= np.interp(t, positions, allowance, left=0., right=0.).astype(np.float32)
        displacement = -.29 * amount * sideways * influence
        moved_x += displacement * across[0]
        moved_y += displacement * across[1]
        mixture += influence
    overlap = np.maximum(1., mixture)
    grid.dx += moved_x / overlap
    grid.dy += moved_y / overlap


def _arm_clearance(grid, pose, points, torso_length):
    """Distance of every pixel to the nearest arm (its bone thickened to the arm's width), or None without arms."""
    chest = grid
    clearance = None
    for first, last, fraction in ((11, 13, .115), (12, 14, .115), (13, 15, .086), (14, 16, .086)):
        if not pose.visible(first, last):
            continue
        start, end = points[[first, last]]
        segment = end - start
        length = _length(segment)
        if length < 3:
            continue
        direction = segment / length
        x, y = chest.x - start[0], chest.y - start[1]
        along = np.clip(x * direction[0] + y * direction[1], 0., length)
        gap = np.hypot(x - along * direction[0], y - along * direction[1]) - max(3., fraction * torso_length)
        clearance = gap if clearance is None else np.minimum(clearance, gap)
    return clearance


def _chest_travel(dx, dy, clearance):
    return np.minimum(1., .66 * np.maximum(0., clearance - 1.) / np.maximum(np.hypot(dx, dy), 1e-5))


def _guard_chest_arms(chest, pose, points, torso_length):
    clearance = _arm_clearance(chest, pose, points, torso_length)
    if clearance is not None:
        weight = smoothstep(1., max(3., .082 * torso_length), clearance)
        weight *= _chest_travel(chest.dx, chest.dy, clearance)
        chest.dx *= weight
        chest.dy *= weight


def _reshape_chest(grid, pose, points, cfg):
    region = _chest_region(pose, grid.size)
    if region is None:
        return
    chest = _Deformation(*grid.x.shape)
    center, across, span, length = region.center, region.across, region.span, region.torso_length
    if not facing_away(pose):
        chest.oval(center, across, (.62 * span, (.35 - .078 * region.profile) * length),
                   width=.29 * cfg.bust, height=.34 * cfg.bust)
    chest.oval(center, across, (.95 * span, (.31 - .045 * region.profile) * length),
               width=.57 * cfg.bust_width)
    _guard_chest_arms(chest, pose, points, length)
    grid.dx += chest.dx
    grid.dy += chest.dy


def _body_geometry(grid, pose, cfg, segments):
    points = pose.points * grid.size
    valid = pose.visible
    mask = cv2.resize(pose.mask, grid.x.shape[::-1], interpolation=cv2.INTER_LINEAR)
    shoulder = (points[11] + points[12]) * .5
    hip = (points[23] + points[24]) * .5
    body = _length(hip - shoulder)
    if valid(11, 12):
        span = max(4., _length(points[11] - points[12]))
        across = _axis(points[12] - points[11])
        across = across if across[0] >= 0 else -across
        down = _toward_feet(pose, points, shoulder, _perpendicular(across))
        grid.oval(shoulder - down * .11 * span, across, (.86 * span, .37 * span), .32 * cfg.shoulders)
        for joint in points[[11, 12]]:
            grid.oval(joint, across, (.43 * span, .43 * span),
                      shift=-down * (.11 * span * cfg.shoulder_line))
        grid.oval(shoulder - down * .32 * span, across, (.40 * span, .46 * span),
                  width=.40 * cfg.neck, height=.28 * cfg.neck_length)
        if cfg.bust or cfg.bust_width:
            _reshape_chest(grid, pose, points, cfg)
        if valid(23, 24) and body > 5:
            down = _axis(hip - shoulder)
            across = np.array((down[1], -down[0]), dtype=np.float32)
            grid.oval((hip + shoulder) * .5, across, (span * 1.09, body * .93),
                      .26 * cfg.body, .30 * cfg.torso)
            grid.oval(shoulder + down * .70 * body, across, (.74 * span, .37 * body),
                      .48 * cfg.waist, .29 * cfg.waist_length)
            grid.oval(hip, across, (.88 * span, .44 * body), width=.42 * cfg.hips,
                      shift=-down * (.095 * body * cfg.hip_lift))
            if cfg.contour and down[1] > .87:
                _smooth_torso_edges(grid, mask, shoulder, hip, span, cfg.contour)
    reshape_legs = cfg.thighs or cfg.calves or cfg.legs
    legs = _Deformation(*grid.x.shape) if reshape_legs and cfg.protect_clothes else grid
    lower = lower_leg_segments(pose) if (reshape_legs or cfg.height) else ()
    locked = _clothes_distance(grid.x.shape, segments, lower) if legs is not grid else None
    for shoulder_id, elbow, wrist, thigh, knee, foot in ((11, 13, 15, 23, 25, 27), (12, 14, 16, 24, 26, 28)):
        grid.limb(points, valid, shoulder_id, elbow, .44 * cfg.arms)
        grid.limb(points, valid, elbow, wrist, .40 * cfg.arms)
        grid.limb(points, valid, thigh, knee, .12 * cfg.body, .44)
        grid.limb(points, valid, knee, foot, .10 * cfg.body, .33)
        if not cfg.protect_clothes:
            legs.limb(points, valid, thigh, knee, .45 * cfg.thighs, .44)
    if cfg.protect_clothes and cfg.thighs:
        _protected_thighs(legs, points, valid, cfg.thighs, locked)
    for leg in lower:
        if cfg.calves:
            strength = cfg.calves * (.35 if leg.cropped else .45)
            legs.limb_between(leg.knee * grid.size, leg.end * grid.size, strength, .39)
    for_length = length_legs(lower) if cfg.legs else ()
    if for_length:
        hips, feet = _length_span(for_length, grid.size[1])
        leg = feet - hips
        position = (grid.y - hips) / leg
        stretch = smoothstep(.0, .24, position) * (1 - smoothstep(.81, 1., position))
        amplitude = .062 if for_length[0].cropped else .115
        legs.dy += cfg.legs * amplitude * leg * stretch * (1 - position.clip(0, 1))
    for_height = length_legs(lower, allow_crop=False) if cfg.height else ()
    if for_height:
        _, feet = _length_span(for_height, grid.size[1])
        upper = max(0., float(shoulder[1] - .4 * body))
        grid.dy += cfg.height * .070 * (feet - upper) * np.clip((feet - grid.y) / max(1, feet - upper), 0, 1)

    if legs is not grid:
        _limit_leg_warp(legs, locked)
        grid.dx += legs.dx
        grid.dy += legs.dy

    distance = cv2.distanceTransform((mask < .52).astype(np.uint8), cv2.DIST_L2, 5)
    # A narrow transition permits a silhouette to move while protecting nearby lines.
    feather = 1 - smoothstep(0., max(4., .077 * min(grid.x.shape)), distance)
    grid.dx *= feather
    grid.dy *= feather


CLOTHES_HELD = ('thighs', 'calves', 'legs')


def clothes_held(shape, pose, segments, fields=CLOTHES_HELD, *, ratio=.15):
    """Leg controls that garment protection keeps (almost) still on this photo.

    With protection on, a thigh covered by trousers or a skirt is frozen by design, so 2.4.0's 大腿寬度 and
    小腿寬度 sliders simply did nothing on covered legs (owner report: body sliders sometimes have no effect).
    The editor uses this to say so next to the sliders. Each field is probed at +50 % on a small grid, with and
    without protection; a field is 'held' when the protected movement is under `ratio` of the unprotected one."""
    if pose is None:
        return ()
    held = []
    scale = min(1., 192 / max(shape))
    small = tuple(max(24, round(side * scale)) for side in shape)
    for name in fields:
        moved = []
        for protect in (True, False):
            grid = _Deformation(*small)
            _body_geometry(grid, pose, Reshape(**{name: .5}, protect_clothes=protect), segments)
            moved.append(float(np.hypot(grid.dx, grid.dy).sum()))
        if moved[1] > 1e-3 * small[0] * small[1] and moved[0] < ratio * moved[1]:
            held.append(name)
    return tuple(held)


def _smooth_torso_edges(grid, mask, shoulder, hip, span, amount):
    rows = np.arange(len(grid.y), dtype=np.float32)
    t = (rows - shoulder[1]) / max(1., hip[1] - shoulder[1])
    center = shoulder[0] + np.clip(t, 0, 1) * (hip[0] - shoulder[0])
    x = grid.x[0:1]
    silhouette = (mask > .60) & (abs(x - center[:, None]) < span * .73)
    width = mask.shape[1]
    y_weight = smoothstep(.10, .35, t) * (1 - smoothstep(.82, 1., t))
    valid = silhouette.any(axis=1) & (y_weight > 0)
    if np.count_nonzero(valid) < 7:
        return
    borders = (silhouette.argmax(axis=1), width - 1 - silhouette[:, ::-1].argmax(axis=1))
    for edge in borders:
        edge = np.interp(rows, rows[valid], edge[valid]).astype(np.float32)
        smooth = cv2.GaussianBlur(edge[:, None], (1, 0), 1., sigmaY=max(1.5, span * .05))[:, 0]
        shift = np.clip(smooth - edge, -span * .043, span * .043)
        support = 1 - smoothstep(0., max(3., .22 * span), abs(x - edge[:, None]))
        grid.dx -= (shift * y_weight * amount)[:, None] * support


@dataclass(frozen=True, eq=False)
class PortraitWarp:
    offsets: np.ndarray

    def input_point(self, point):
        h, w = self.offsets.shape[:2]
        x, y = np.clip(point, 0, 1) * np.array([w - 1, h - 1])
        sample = cv2.remap(self.offsets, np.array([[x]], np.float32), np.array([[y]], np.float32),
                           cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0, 0]
        return tuple(np.clip(np.asarray(point) + sample, 0, 1))

    def apply(self, image):
        h, w = image.shape[:2]
        gh, gw = self.offsets.shape[:2]
        rows, cols = np.nonzero(np.any(self.offsets, axis=2))
        xmin = max(0, int((cols.min() - 1) * (w - 1) / (gw - 1)))
        xmax = min(w, int((cols.max() + 1) * (w - 1) / (gw - 1)) + 2)
        ymin = max(0, int((rows.min() - 1) * (h - 1) / (gh - 1)))
        ymax = min(h, int((rows.max() + 1) * (h - 1) / (gh - 1)) + 2)
        result = image.copy()
        for y0 in range(ymin, ymax, 112):
            for x0 in range(xmin, xmax, 4096):
                x1, y1 = min(xmax, x0 + 4096), min(ymax, y0 + 112)
                x, y = np.meshgrid(np.arange(x0, x1, dtype=np.float32), np.arange(y0, y1, dtype=np.float32))
                vectors = cv2.remap(self.offsets, x * ((gw - 1) / max(1, w - 1)),
                                    y * ((gh - 1) / max(1, h - 1)), cv2.INTER_LINEAR)
                x = np.clip(x + vectors[..., 0] * (w - 1), 0, w - 1)
                y = np.clip(y + vectors[..., 1] * (h - 1), 0, h - 1)
                left, top = int(x.min()), int(y.min())
                right, bottom = min(w, int(x.max()) + 2), min(h, int(y.max()) + 2)
                result[y0:y1, x0:x1] = cv2.remap(image[top:bottom, left:right], x - left, y - top,
                                                cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return result


STEEPEST = .74         # the steepest a single control's backward map may be (its own strength is scaled to this)
FOLD_GUARD = .86       # and the sum of all of them: below 1 no pixel can fold over (determinant > (1 - 0.86)^2)
CHEST = ('bust', 'bust_width')
_OF_THE_FACE = frozenset(name for name, _ in FACE_CONTROLS)


_LAST = {}             # control -> (key, pose, segments, dx, dy): a drag changes one control, the others are kept
_LAST_LOCK = Lock()


def _steepness(dx, dy):
    return max(float(np.max(abs(a) + abs(b))) for a, b in (np.gradient(dx), np.gradient(dy)))


def portrait_warp(shape, cfg, faces, pose, strokes=(), *, segments=None, people=None):
    """The backward map of every control and liquify stroke, on a grid of at most 512 px.

    Each control is limited by its own steepness and the limited fields are added. 2.8.0 added first and scaled
    the sum by its single steepest spot, so one strong control (身高, 腿長, 胸部豐盈 past about half way, on most
    photos) scaled every other slider down with it: with 身高 at 100 the waist, thigh and eye sliders kept 36 %
    of their movement. Only if the sum itself would come near folding is everything scaled together.

    `people`: a function of the size of the grid that returns the persons whose face has a shape of its own
    (`one_person.shaped`). They are moved each by itself, and nothing of the others moves with them."""
    if (cfg == Reshape() and not strokes) or min(shape) < 24:
        return None
    scale = min(1., 512 / max(shape))
    size = tuple(max(2, round(side * scale)) for side in shape)
    face = _primary_face(faces, pose)
    border = None

    def limited(grid):
        nonlocal border
        if border is None:
            distance_to_edge = np.minimum(np.minimum(grid.x, grid.size[0] - grid.x),
                                          np.minimum(grid.y, grid.size[1] - grid.y))
            border = smoothstep(0, max(3., min(grid.x.shape) * .045), distance_to_edge)
        grid.dx *= border
        grid.dy *= border
        # Bound the gradient of the backward map so overlapping changes cannot fold it over.
        ease = STEEPEST / max(STEEPEST, _steepness(grid.dx, grid.dy))
        return grid.dx * ease, grid.dy * ease

    total = _Deformation(*size)
    groups = {}
    persons = people(size) if people is not None and cfg.people else ()
    shaped_alone = face is not None and any(faces[index] is face or np.array_equal(faces[index], face) for index, *_ in persons)
    for name, _ in FACE_CONTROLS + BODY_CONTROLS:
        value = getattr(cfg, name)
        if not value or shaped_alone and name in _OF_THE_FACE:
            continue
        key = size, value, cfg.protect_clothes, None if face is None else face.tobytes()
        with _LAST_LOCK:
            kept = _LAST.get(name)
        if kept is not None and kept[0] == key and kept[1] is pose and kept[2] is segments:
            dx, dy = kept[3:]
        else:
            own = Reshape(**{name: value}, protect_clothes=cfg.protect_clothes)
            grid = _Deformation(*size)
            if pose is not None and own.body_active:
                _body_geometry(grid, pose, own, segments)
            if face is not None:
                _face_geometry(grid, face, own)
            dx, dy = limited(grid)
            with _LAST_LOCK:
                _LAST[name] = key, pose, segments, dx, dy
        total.dx += dx
        total.dy += dy
        for group in (CLOTHES_HELD, CHEST):
            if name in group:
                held = groups.setdefault(group, [0, 0., 0.])
                held[0] += 1
                held[1] = held[1] + dx
                held[2] = held[2] + dy
    if pose is not None:
        # Controls that keep clear of something (legs of garments, the chest of the arms) do so each for itself;
        # two of them together must still not reach it.
        for group, (count, dx, dy) in groups.items():
            if count < 2:
                continue
            if group is CLOTHES_HELD:
                reach = _clothes_distance(size, segments, lower_leg_segments(pose)) if cfg.protect_clothes else None
                keep = _leg_travel(dx, dy, reach) if reach is not None else None
            else:
                region = _chest_region(pose, total.size)
                reach = (_arm_clearance(total, pose, pose.points * total.size, region.torso_length)
                         if region is not None else None)
                keep = _chest_travel(dx, dy, reach) if reach is not None else None
            if keep is not None:
                total.dx -= dx * (1 - keep)
                total.dy -= dy * (1 - keep)
    manual = _Deformation(*size)
    for stroke in strokes:
        if len(stroke.points) < 2:
            continue
        points = np.asarray(stroke.points, dtype=np.float32) * manual.size
        radius = max(3., stroke.radius * min(manual.size))
        shift = (points[-1] - points[0]) * stroke.strength
        shift *= min(1., radius * .80 / max(1.e-5, _length(shift)))
        manual.oval(points[0] + shift * .40, np.array([1., 0.], np.float32),
                    (radius * 1.85, radius * 1.85), shift=shift)
    if np.any(manual.dx) or np.any(manual.dy):
        dx, dy = limited(manual)
        total.dx += dx
        total.dy += dy
    ease = FOLD_GUARD / max(FOLD_GUARD, _steepness(total.dx, total.dy))
    if persons:
        # What the rest of the edit does stays as it is without them: they give way where the two together would fold.
        total.dx, total.dy, ease = total.dx * ease, total.dy * ease, 1.
        for index, values, free in persons:
            dx, dy = np.zeros_like(total.dx), np.zeros_like(total.dy)
            for name, value in values.items():
                grid = _Deformation(*size)
                _face_geometry(grid, faces[index], Reshape(**{name: value}))
                grid.dx *= free
                grid.dy *= free
                own = limited(grid)
                dx, dy = dx + own[0], dy + own[1]
            for share in (1., .75, .5, .25, 0.):
                if share == 0 or _steepness(total.dx + share * dx, total.dy + share * dy) <= FOLD_GUARD:
                    total.dx += share * dx
                    total.dy += share * dy
                    break
    offsets = np.stack((total.dx, total.dy), axis=-1) / total.size * ease
    return PortraitWarp(offsets) if np.any(offsets) else None
