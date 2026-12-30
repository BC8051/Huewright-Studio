"""Local portrait masks, texture-preserving adjustments and 16-bit brushes."""
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .portrait_v2.studio import PortraitV2
from .ai_masks import person_probability
from .color import (as_float, channel_max, exposure_luminance, linear_to_srgb, smoothstep,
                    srgb_to_linear, to_u16)
from .flyaway_repair import repair_flyaways
from .flyaways import detect_flyaways
from .imaging import LUMA, resize_photo, scale_map
from .portrait_landmarks import face_axes, face_outlines, upright_score
from .portrait_segments import PortraitSegments, at_shape, segment_portrait
from .portrait_pose import BodyPose, primary_pose
from .reshape import Reshape, portrait_warp
from .removal import RepairError, Selection, apply_selection
from .stray_hair import clear_stray_hair, plan_stray_hair
from .surfaces import even_backdrop, smooth_cloth
from . import eye_look, eye_veins, face_form, one_person, skin_steps

ASSETS = Path(__file__).with_name('assets')
UNPROCESSED_HAIR = object()
# How a photo is retouched, kept with its settings (`Retouch.method`). 1: as in 3.0.1 and before. 2: stray hair,
# blemishes, red eyes, local dodge and burn and the skin of small faces as corrected afterwards. A photo that was
# retouched with 1 keeps 1, and with it every pixel, until the user asks for 2 (`edit_state.decode_state`).
METHOD = 2

@dataclass(frozen=True)
class Retouch:
    smooth: float = 0.
    redness: float = 0.
    acne: float = 0.
    redeye: float = 0.
    shine: float = 0.
    eye_light: float = 0.
    eye_white: float = 0.
    backdrop: float = 0.
    cool_skin: float = 0.
    flyaway: float = 0.
    skin_even: float = 0.
    skin_relief: float = 0.
    hand_soft: float = 0.
    teeth_white: float = 0.
    eye_detail: float = 0.
    lips: float = 0.
    blush: float = 0.
    eye_makeup: float = 0.
    hair_light: float = 0.
    collar_light: float = 0.
    shape: Reshape = Reshape()
    # Studio 2.4: Portrait V2 sliders (tone_relay/portrait_v2/studio.py). Not part of the 2.3.3 retouch pipeline.
    v2: PortraitV2 = PortraitV2()
    hair_search: float = 0.
    hair_protect: float = 0.
    hair_blend: float = 0.
    hair_grain: float = 0.
    under_eye_tone: float = 0.
    under_eye_relief: float = 0.
    local_dodge: float = 0.
    local_burn: float = 0.
    backdrop_even: float = 0.   # surfaces.even_backdrop
    cloth_even: float = 0.      # surfaces.smooth_cloth
    # 3.3: eye_veins.py, the same with both methods. Not written into a record at 0 (`edit_state._pack_portrait`).
    eye_veins: float = 0.
    face_form: float = 0.       # 3.2: 臉部立體, face_form.py; likewise the same with both methods, and not written at 0
    # 3.2: 眼影, 眼線, 睫毛, 虹膜顏色 (eye_look.py); the same again. `eye_makeup` above is another, older slider.
    eye_shadow: float = 0.
    eye_shadow_colour: float = 0x9c5a62 / 0xffffff
    eye_shadow_size: float = .5
    eye_liner: float = 0.
    eye_liner_length: float = .4
    eye_lashes: float = 0.
    iris_tint: float = 0.
    iris_colour: float = 0x5f86b0 / 0xffffff
    eye_left_off: float = 0.
    eye_right_off: float = 0.
    method: int = METHOD        # not a slider: which of the algorithms above
    # 3.2: ((place, ((name, value), ...)), ...): what persons have of their own (one_person.py). Not written while it is empty.
    people: tuple = ()

    @property
    def in_use(self):
        """Whether anything is set. (`method` alone changes nothing.)"""
        return replace(self, method=METHOD) != Retouch()

    @property
    def hair_geometry(self):
        return self.flyaway, self.hair_search, self.hair_protect, self.method

    @property
    def needs_pose(self):
        return self.shape.body_active or bool(self.hand_soft or self.collar_light)

@dataclass(frozen=True)
class Stroke:
    kind: str
    points: tuple
    radius: float
    strength: float
    source: tuple[float, float] | None = None
    selection: Selection | None = None

@dataclass
class Analysis:
    faces: np.ndarray
    person: np.ndarray | None
    segments: PortraitSegments | None = None
    pose: BodyPose | None = None
    pose_checked: bool = False
    lips: tuple[np.ndarray | None, ...] = ()
    eyes: tuple[tuple[np.ndarray | None, np.ndarray | None], ...] = ()
    # What the steps of method 2 found on this photo, by name. It is found once, on a frame of one fixed size, and
    # used by the preview, the 100 % view and the export alike (they are all handed the same Analysis).
    found: dict = field(default_factory=dict)
    # 3.2: the frame it was made of, reduced, for what is looked for only when somebody asks (`one_person.of`).
    source: np.ndarray | None = None

def _model_bytes(name):
    return np.frombuffer((ASSETS / name).read_bytes(), dtype=np.uint8)

def _upright_faces(detector, reduced_by_side, turns):
    """Faces of the photo turned `turns` quarter turns to the left, in the coordinates of the unturned photo."""
    for input_side, reduced in reduced_by_side:
        reduced = np.ascontiguousarray(np.rot90(reduced, turns))
        h, w = reduced.shape[:2]
        pixels = np.zeros((input_side, input_side, 3), dtype=np.uint8)
        pixels[:h, :w] = reduced[..., ::-1]
        detector.setInputSize((input_side, input_side))
        _, found = detector.detect(pixels)
        if found is None:
            continue
        faces = found[(found[:, 0] + found[:, 2] * .5 < w) & (found[:, 1] + found[:, 3] * .5 < h)].copy()
        if not len(faces):
            continue
        faces[:, :14:2] /= w
        faces[:, 1:14:2] /= h
        for _ in range(turns):                  # one turn back: (x, y) of the turned photo is (1 - y, x) here
            turned = faces.copy()
            faces[:, 0], faces[:, 1] = 1 - (turned[:, 1] + turned[:, 3]), turned[:, 0]
            faces[:, 2], faces[:, 3] = turned[:, 3], turned[:, 2]
            faces[:, 4:14:2], faces[:, 5:14:2] = 1 - turned[:, 5:14:2], turned[:, 4:14:2]
        return faces
    return np.empty((0, 15), dtype=np.float32)


def detect_faces(image):
    """Rows of (x, y, width, height, right eye, left eye, nose, mouth corners, score) in fractions of the photo.

    The detector only knows upright heads: on a head that lies on its side or is upside down it still reports a
    face (score about 0.8 to 0.9) but puts the eyes and the mouth where they would be on an upright one. So the
    photo is tried at all four quarter turns and each face is taken from the turn that scores highest, which is
    the one where it stands upright (2.8.0 QA: 30 of 30 turned portraits; an upright face keeps its row)."""
    detector = cv2.FaceDetectorYN.create('onnx', _model_bytes('face.onnx'), np.empty(0, np.uint8), (640, 640), .77, .3, 80)
    reduced = [(side, (resize_photo(image, side) >> 8).astype(np.uint8)) for side in (640, 352)]
    # One group per face: every reading of it, the unturned photo's first.
    groups = [[(face, 0)] for face in _upright_faces(detector, reduced, 0)]
    for turns in (1, 2, 3):
        for face in _upright_faces(detector, reduced, turns):
            centre = face[:2] + face[2:4] * .5
            for group in groups:
                other = group[0][0]
                if np.all(np.abs(centre - (other[:2] + other[2:4] * .5)) < .5 * np.maximum(face[2:4], other[2:4])):
                    group.append((face, turns))
                    break
            else:
                groups.append([(face, turns)])
    faces = []
    for group in groups:
        # The higher score usually has the head upright (0.94 against 0.90 or less), and the unturned photo's
        # reading is only given up for a clearly better one. Near 45 degrees the scores of two or more readings
        # lie close and in any order, so the contour model, which is shown the head as each reading has it,
        # decides where it is sure (measured: 12 to 23 for the true reading, 3 or less for the others).
        rank = lambda item: item[0][14] + (.02 if item[1] == 0 else 0.)   # noqa: E731
        group.sort(key=rank, reverse=True)
        chosen = group[0][0]
        if len(group) > 1:
            scores = [upright_score(image, face) for face, _ in group]
            if all(score is not None for score in scores) and max(scores) >= scores[0] + 4:
                chosen = group[int(np.argmax(scores))][0]
        faces.append(chosen)
    return np.array(faces, dtype=np.float32).reshape(-1, 15)


def analyze(image):
    faces = detect_faces(image)
    person = person_probability(image)
    lips, eyes = face_outlines(image, faces)
    analysis = Analysis(faces, person, segment_portrait(image, faces), lips=lips, eyes=eyes,
                        source=resize_photo(image, one_person.SIDE))
    skin_steps.small_faces(image, analysis)             # (now, for the mask on screen and `faces_without_skin`)
    return analysis


def analyze_pose(image, analysis):
    if analysis.pose_checked:
        return analysis
    pose = primary_pose(image, person=analysis.person, faces=analysis.faces)
    return replace(analysis, pose=pose, pose_checked=True)

def _ellipse(mask, center, axes, value=1., angle=0.):
    x, y = center
    xrad, yrad = axes
    if min(xrad, yrad) < 1:
        return
    cv2.ellipse(mask, (round(x), round(y)), (max(1, round(xrad)), max(1, round(yrad))),
                float(angle), 0, 360, value, -1, lineType=cv2.LINE_8)


def _face_frame(face, width, height):
    """Head roll from the detector's eye centres: (angle in degrees, unit vector along the eyes, unit vector
    down the face). 2.4.0 drew every feature ellipse upright, so tilted heads got eye and mouth masks beside the
    features (owner report: mouth and eye masks in the wrong place)."""
    return face_axes(face, width, height)[:3]


@dataclass(frozen=True)
class FeatureMasks:
    eyes: np.ndarray
    pupils: np.ndarray
    mouth: np.ndarray


def _fill_outline(mask, outline, width, height, grow):
    points = np.round(np.asarray(outline, np.float32) * (width, height)).astype(np.int32)
    if len(points) < 3 or cv2.contourArea(points.astype(np.float32)) < 2:
        return False
    local = np.zeros_like(mask)
    cv2.fillPoly(local, [points], 1., lineType=cv2.LINE_AA)
    if grow >= 1:
        side = 2 * int(round(grow)) + 1
        local = cv2.dilate(local, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side)))
    np.maximum(mask, local, out=mask)
    return True


def feature_masks(shape, analysis):
    """Eye openings, pupils and mouth for the feature effects (eye whites, red-eye, eye detail, teeth, lip
    colour). Face Mesh contours when the analysis has them, else ellipses turned with the head roll."""
    h, w = shape
    eyes = np.zeros(shape, np.float32)
    pupils = np.zeros_like(eyes)
    mouth = np.zeros_like(eyes)
    for index, face in enumerate(analysis.faces):
        angle, along, down, fw, fh = face_axes(face, w, h)
        ex1, ey1, ex2, ey2, _, _, mx1, my1, mx2, my2 = face[4:14] * np.tile((w, h), 5)
        eye_distance = max(1., np.hypot(ex1 - ex2, ey1 - ey2))
        eye_size = max(1., eye_distance * .14)
        openings = analysis.eyes[index] if index < len(analysis.eyes) else (None, None)
        for (ex, ey), opening in zip(((ex1, ey1), (ex2, ey2)), openings):
            region = np.zeros_like(eyes)
            if opening is None or not _fill_outline(region, opening, w, h, eye_size * .12):
                _ellipse(region, (ex, ey), (eye_size, eye_size * .53), angle=angle)
            np.maximum(eyes, region, out=eyes)
            pupil = np.zeros_like(eyes)
            _ellipse(pupil, (ex, ey), (eye_size * .67, eye_size * .62), angle=angle)
            if opening is not None:
                # Keep the pupil gate inside the visible opening (no red-eye edits on the lids).
                pupil *= cv2.dilate(region, np.ones((3, 3), np.uint8))
            np.maximum(pupils, pupil, out=pupils)
        outline = analysis.lips[index] if index < len(analysis.lips) else None
        if outline is None or not _fill_outline(mouth, outline, w, h, eye_size * .10):
            centre = np.array(((mx1 + mx2) / 2, (my1 + my2) / 2), np.float32) + down * fh * .009
            span = np.hypot(mx1 - mx2, my1 - my2)
            mouth_angle = angle
            if span > 1:
                corners = np.array((mx2 - mx1, my2 - my1), np.float32)
                if corners[0] < 0:
                    corners = -corners
                mouth_angle = float(np.degrees(np.arctan2(corners[1], corners[0])))
            _ellipse(mouth, centre, (max(fw * .07, span * .55), fh * .065), angle=mouth_angle)
    return FeatureMasks(cv2.GaussianBlur(eyes, (0, 0), .95), cv2.GaussianBlur(pupils, (0, 0), .8), mouth)

def make_masks(shape, faces):
    h, w = shape
    skin = np.zeros(shape, np.float32)
    eyes = np.zeros_like(skin)
    pupils = np.zeros_like(skin)
    for face in faces:
        x, y, fw, fh = face[:4] * [w, h, w, h]
        ex1, ey1, ex2, ey2, _, _, mx1, my1, mx2, my2 = face[4:14] * np.tile((w, h), 5)
        local = np.zeros_like(skin)
        _ellipse(local, (x + fw * .50, y + fh * .51), (fw * .43, fh * .44))
        eye_distance = max(1., np.hypot(ex1 - ex2, ey1 - ey2))
        eye_size = max(1., eye_distance * .14)
        for ex, ey in ((ex1, ey1), (ex2, ey2)):
            _ellipse(local, (ex, ey - eye_size * .30), (eye_size * 1.26, eye_size * 1.05), 0.)
            _ellipse(eyes, (ex, ey), (eye_size, eye_size * .53))
            _ellipse(pupils, (ex, ey), (eye_size * .67, eye_size * .62))
        _ellipse(local, ((mx1 + mx2) / 2, (my1 + my2) / 2 + fh * .015),
                 (max(eye_size, abs(mx2 - mx1) * .70), max(1., fh * .075)), 0.)
        sigma = max(0.75, min(fw, fh) * .026)
        np.maximum(skin, cv2.GaussianBlur(local, (0, 0), sigma), out=skin)
    return skin, cv2.GaussianBlur(eyes, (0, 0), .95), cv2.GaussianBlur(pupils, (0, 0), .8)

def _feature_feather(mask, center, radii, axis):
    x, y = center
    rx, ry = radii
    side = int(np.ceil(max(rx, ry))) + 1
    left, right = max(0, int(x)-side), min(mask.shape[1], int(x)+side+1)
    top, bottom = max(0, int(y)-side), min(mask.shape[0], int(y)+side+1)
    if left >= right or top >= bottom or min(rx, ry) <= 1:
        return
    u = np.arange(left, right, dtype=np.float32)[None, :] - x
    v = np.arange(top, bottom, dtype=np.float32)[:, None] - y
    a, b = (axis[0]*u+axis[1]*v)/rx, (axis[0]*v-axis[1]*u)/ry
    region = mask[top:bottom, left:right]
    np.maximum(region, 1-smoothstep(.26, 1., a*a+b*b), out=region)


def _refine_feature_border(skin, protect, facial, occlusion, contour, opposite_corner, *,
                           recovery, band):
    h, w = skin.shape
    contour = contour * np.array((w, h), dtype=np.float32)
    width = float(np.linalg.norm(contour[opposite_corner] - contour[0]))
    if width < 3.5:
        return False
    padding = max(3, int(np.ceil((band[1] + .03) * width)))
    lx, ly = np.floor(contour.min(axis=0)).astype(int) - padding
    rx, ry = np.ceil(contour.max(axis=0)).astype(int) + padding + 1
    left, top, right, bottom = max(0, lx), max(0, ly), min(w, rx), min(h, ry)
    if min(right-left, bottom-top) < 3:
        return False
    roi = np.s_[top:bottom, left:right]
    outline = np.zeros((bottom-top, right-left), dtype=np.uint8)
    fixed = np.rint((contour - (left, top)) * 16).astype(np.int32)
    cv2.fillPoly(outline, [fixed], 1, shift=4)
    if not outline.any():
        return False
    outside = cv2.distanceTransform(1 - outline, cv2.DIST_L2, 5)
    np.maximum(protect[roi], 1 - smoothstep(0., max(1.4, .035 * width), outside), out=protect[roi])

    # Fill only gaps next to the contour that connect to neighboring facial skin.
    radius = min(34, max(2, round(recovery * width)))
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
    connected = cv2.morphologyEx(facial[roi], cv2.MORPH_CLOSE, disk)
    connected = cv2.GaussianBlur(connected, (0, 0), max(.60, .13 * radius))
    margin = 1 - smoothstep(band[0] * width, band[1] * width, outside)
    fill = margin * smoothstep(.29, .76, connected) * (1 - smoothstep(.20, .59, occlusion[roi]))
    np.maximum(skin[roi], fill, out=skin[roi])
    return True


def skin_selection(shape, analysis, method=1):
    if analysis.segments is None:
        return np.zeros(shape, dtype=np.float32)
    parts = analysis.segments
    semantic = at_shape(parts.skin, shape)
    other = np.maximum(at_shape(parts.hair, shape), at_shape(parts.protected, shape))
    background = at_shape(parts.background, shape)
    skin = smoothstep(.24, .79, semantic)
    skin *= (1-smoothstep(.25, .72, other)) * (1-smoothstep(.25, .71, background))
    skin = cv2.GaussianBlur(skin, (0, 0), max(.8, min(shape)*.008))
    skin *= smoothstep(.05, .29, semantic) * (1-smoothstep(.44, .74, np.maximum(other, background)))

    h, w = shape
    facial = at_shape(parts.face_skin, shape) if parts.face_skin is not None else semantic
    hair = at_shape(parts.hair, shape)
    clothes = at_shape(parts.clothes, shape) if parts.clothes is not None else np.zeros_like(hair)
    occlusion = np.maximum(np.maximum(hair, clothes), background)
    protect = np.zeros(shape, dtype=np.float32)
    for index, face in enumerate(analysis.faces):
        x, y, fw, fh = face[:4] * [w, h, w, h]
        ex1, ey1, ex2, ey2, _, _, mx1, my1, mx2, my2 = face[4:14] * np.tile((w, h), 5)
        axis = np.array((ex2-ex1, ey2-ey1), dtype=np.float32)
        length = np.linalg.norm(axis)
        axis = axis/length if length > 1 else (1., 0.)
        if axis[0] < 0:
            axis = -axis
        across, tall = face_axes(face, w, h)[3:]     # the box's sides, swapped for a head that lies on its side
        left, right = max(0, int(x)), min(w, int(x + fw + 1))
        top, bottom = max(0, int(y)), min(h, int(y + fh + 1))
        if min(right-left, bottom-top) >= 12:
            roi = np.s_[top:bottom, left:right]
            # Close small gaps in facial skin around the eyelids and makeup.
            # Keep the recovery inside the face and away from occluding hair.
            radius = min(34, max(2, round(.075 * min(fw, fh))))
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
            continuous = cv2.morphologyEx(facial[roi], cv2.MORPH_CLOSE, kernel)
            continuous = cv2.GaussianBlur(continuous, (0, 0), max(.65, radius*.24))
            within = np.zeros_like(continuous)
            _feature_feather(within, (x + fw*.5-left, y + fh*.52-top), (across*.52, tall*.55), axis)
            recovered = (smoothstep(.20, .71, continuous) * within
                         * (1 - smoothstep(.20, .63, occlusion[roi])))
            np.maximum(skin[roi], recovered, out=skin[roi])

        openings = analysis.eyes[index] if index < len(analysis.eyes) else (None, None)
        for (ex, ey), opening in zip(((ex1, ey1), (ex2, ey2)), openings):
            if opening is None or not _refine_feature_border(
                    skin, protect, facial, occlusion, opening, 8, recovery=.32, band=(.16, .52)):
                _feature_feather(protect, (ex, ey-fh*.005), (across*.148, tall*.052), axis)
        outline = analysis.lips[index] if index < len(analysis.lips) else None
        if outline is None or not _refine_feature_border(
                skin, protect, facial, occlusion, outline, 10, recovery=.26, band=(.18, .36)):
            mouth = ((mx1+mx2)*.5, (my1+my2)*.5+fh*.006)
            lip_axis = np.array((mx2-mx1, my2-my1), dtype=np.float32)
            span = np.linalg.norm(lip_axis)
            if span > 1:
                lip_axis /= span
            else:
                lip_axis = axis
            _feature_feather(protect, mouth, (max(across*.11, span*.56), tall*.049), lip_axis)
    skin = np.ascontiguousarray(skin*(1-protect), dtype=np.float32)
    return skin if method < 2 else skin_steps.with_small_faces(skin, analysis)

def _skin_blur(luminance, skin, sigma):
    present = cv2.GaussianBlur(skin, (0, 0), sigma)
    linear = cv2.GaussianBlur(luminance * skin, (0, 0), sigma)
    return np.where(present > .02, linear / np.maximum(present, .02), luminance)

def _guided_skin(lightness, skin, sigma):
    mean = _skin_blur(lightness, skin, sigma)
    power = _skin_blur(lightness*lightness, skin, sigma)
    variance = np.maximum(power - mean*mean, 0)
    edge = variance/(variance+.022**2)
    return _skin_blur(edge, skin, sigma)*lightness + _skin_blur((1-edge)*mean, skin, sigma)

def _local_skin_exposure(rgb, skin, safe, faces, dodge, burn, scale):
    """Estimate small illumination irregularities without filtering the output signal."""
    if not (one_person.used(dodge) or one_person.used(burn)) or not np.any(safe > .1):
        return np.zeros_like(skin)
    face_radius = max(faces[:, 2] * skin.shape[1], default=120 * scale)
    sigma = float(np.clip(face_radius * .029, 2 * scale, 11 * scale))
    light = srgb_to_linear(rgb) @ LUMA
    detail = np.log2(np.maximum(light, np.float32(.006)))
    local = _skin_blur(detail, skin, sigma)
    reference = _skin_blur(local, skin, sigma * 3.1)
    delta = reference - local
    # Limit corrections across strong contrast, where a visible edge is more
    # likely than uneven skin illumination. Keep the existing feature mask.
    magnitude = np.abs(delta)
    gate = smoothstep(.035, .10, magnitude) * (1 - smoothstep(.50, .95, magnitude))
    confidence = smoothstep(.43, .91, skin) * safe
    amount = np.where(delta >= 0, dodge, burn)
    return (np.clip(delta, -.40, .40) * gate * confidence * amount).astype(np.float32)


def _blemish_guard(shape, analysis, features, reach):
    """Where the automatic blemish removal must not heal: eyes with their lids, lashes and corners, eyebrows,
    nostrils and the mouth, grown by `reach` px (the largest spot it paints). Dark lash roots, brow hairs and
    nostrils look like blemishes to the detector, and a healed spot beside the eye painted skin over its corner
    (2.8.0 QA)."""
    h, w = shape
    guard = np.maximum(features.eyes, features.mouth)
    for face in analysis.faces:
        angle, along, down, _, _ = face_axes(face, w, h)
        size = np.array((w, h), np.float32)
        eyes = face[4:8].reshape(2, 2) * size
        distance = max(1., float(np.linalg.norm(eyes[1] - eyes[0])))
        for eye in eyes:
            _ellipse(guard, eye, (.36 * distance, .20 * distance), angle=angle)                       # lids, lashes
            _ellipse(guard, eye - down * (.33 * distance), (.50 * distance, .17 * distance), angle=angle)   # brow
        _ellipse(guard, face[8:10] * size + down * (.10 * distance), (.33 * distance, .13 * distance), angle=angle)
    side = 2 * int(np.ceil(reach)) + 1
    return cv2.dilate(np.uint8(guard > .1), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))) > 0


def _spot_strokes(detection, dimensions, max_radius, limit, amount):
    height, width = dimensions
    mask = np.asarray(detection, dtype=np.uint8)
    n, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    candidates = []
    short = min(width, height)
    for k in range(1, n):
        x, y, w, h, area = stats[k]
        if not (1 <= area < max_radius**2 * 1.7 and max(w, h) < max_radius and min(w, h) * 3.5 >= max(w, h)):
            continue
        if x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1:
            continue
        cx, cy = centroids[k]
        coordinate = (cx / width, cy / height)
        radius = (np.hypot(w, h) * .55 + 1.0) / short
        candidates.append((int(area), Stroke('heal', (coordinate,), radius, amount)))
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [stroke for _, stroke in candidates[:limit]]


def _speck_strokes(luma, fg, scale, amount):
    shape = luma.shape
    if not .018 < np.mean(fg > .5) < .94:
        return []
    forbidden = cv2.dilate((fg > .15).astype(np.uint8), np.ones((17, 17), np.uint8))
    base = cv2.GaussianBlur(luma, (0, 0), 5 * scale)
    smoother = cv2.GaussianBlur(base, (0, 0), 20 * scale)
    quiet = cv2.GaussianBlur(np.abs(base - smoother), (0, 0), 15 * scale)
    difference = np.abs(luma - base)
    speck = (difference > (.041 - amount * .012)) & (quiet < .025) & (forbidden == 0)
    speck = cv2.dilate(speck.astype(np.uint8), np.ones((3, 3), np.uint8))
    return _spot_strokes(speck, shape, max(8, max(shape) * .018), 45, amount)


def backdrop_specks(small, analysis, amount):
    """The specks of the backdrop on a frame of 1250 px, for `skin_steps.specks`."""
    shape = small.shape[:2]
    if analysis.person is None or not np.any(analysis.person > .65):
        return []
    fg = cv2.resize(analysis.person, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
    return _speck_strokes(np.sum(as_float(small) * LUMA, axis=-1), fg, max(0.55, max(shape) / 1200), amount)


def _under_eye(rgb, light, skin, eyes, analysis, tones, reliefs):
    """Match lower-lid shadows to nearby cheek skin without replacing facial detail. `tones`, `reliefs`: a number, or a list with one
    for each face."""
    height, width = light.shape
    layer = np.zeros_like(rgb)
    tones, reliefs = (item if isinstance(item, list) else [item] * len(analysis.faces) for item in (tones, reliefs))
    for face, tone, relief in zip(analysis.faces, tones, reliefs):
        if not (tone or relief):
            continue
        left, right = face[4:8].reshape(2, 2) * [width, height]
        _, direction, down, fw, fh = face_axes(face, width, height)
        if np.linalg.norm(right - left) < 7 or min(fw, fh) < 18:
            continue
        for eye in (left, right):
            center = eye + down * (.085 * fh)
            reach = .31 * max(fw, fh)
            x0, y0 = np.maximum(0, np.floor(center - reach)).astype(int)
            x1, y1 = np.minimum([width, height], np.ceil(center + reach)).astype(int)
            if x0 >= x1 or y0 >= y1:
                continue
            ys, xs = np.ogrid[y0:y1, x0:x1]
            dx, dy = xs - eye[0], ys - eye[1]
            u = (dx * direction[0] + dy * direction[1]) / max(.145 * fw, 1.)
            v = (dx * down[0] + dy * down[1]) / max(fh, 1.)
            region = np.s_[y0:y1, x0:x1]
            matte = skin[region] * (1 - smoothstep(.07, .64, eyes[region]))
            donor = (np.abs(u) < .95) & (v > .165) & (v < .255) & (matte > .60)
            if np.count_nonzero(donor) < 12:
                continue
            weight = (1 - smoothstep(.26, 1., np.hypot(u, (v - .087) / .059))) * matte
            zone = light[region]
            reference = np.median(rgb[region][donor], axis=0)
            shadow = np.clip(reference @ LUMA - zone, 0., .16)
            warm = reference - (reference @ LUMA) - (rgb[region] - zone[..., None])
            delta = tone * (shadow[..., None] * .47 + np.clip(warm, -.022, .022) * .35)
            if relief:
                broad = cv2.GaussianBlur(zone, (0, 0), max(.7, fh * .016))
                wide = cv2.GaussianBlur(zone, (0, 0), max(1.4, fh * .04))
                delta += np.clip(wide - broad, -.037, .037)[..., None] * (.75 * relief)
            layer[region] += delta * weight[..., None]
    return layer


def _feature_effects(rgb, light, skin, eyes, analysis, cfg, amount):
    """`amount`: the one_person.Amounts of `cfg`: a slider is a number, or one for every pixel."""
    eye_detail, hair_light, teeth_white, lips, blush, eye_makeup, tone, relief = map(amount, (
        'eye_detail', 'hair_light', 'teeth_white', 'lips', 'blush', 'eye_makeup', 'under_eye_tone', 'under_eye_relief'))
    if not any(map(one_person.used, (cfg.hand_soft, teeth_white, eye_detail, lips, blush, eye_makeup, hair_light,
                                     cfg.collar_light, tone, relief))):
        return []
    height, width = light.shape
    layer = (_under_eye(rgb, light, skin, eyes, analysis, *([amount.of_face(index, name) for index in range(len(analysis.faces))]
                                                            for name in ('under_eye_tone', 'under_eye_relief')))
             if one_person.used(tone) or one_person.used(relief) else np.zeros_like(rgb, dtype=np.float32))
    red, green, blue = np.moveaxis(rgb, -1, 0)
    if one_person.used(eye_detail):
        detail = np.clip(light - cv2.GaussianBlur(light, (0, 0), 1.1), -.045, .045)
        layer += (detail * eyes * eye_detail * .70)[..., None]
    if one_person.used(hair_light) and analysis.segments is not None:
        hair = smoothstep(.51, .82, at_shape(analysis.segments.hair, light.shape))
        lift = amount(lambda cfg: .10 * cfg.hair_light) * hair * smoothstep(.05, .46, light)
        layer += (1 - rgb) * lift[..., None]
    if any(map(one_person.used, (teeth_white, lips, blush, eye_makeup))):
        cheeks, eye_shadow = (np.zeros_like(light) for _ in range(2))
        for face in analysis.faces:
            ex, ey, fx, fy = face[4:8] * (width, height, width, height)
            angle, along, down, fw, fh = face_axes(face, width, height)
            middle = np.array(((ex + fx) / 2, (ey + fy) / 2), np.float32)
            for eye in (np.array((ex, ey), np.float32), np.array((fx, fy), np.float32)):
                outward = -.060 if float((eye - middle) @ along) < 0 else .060
                _ellipse(cheeks, eye + along * outward * fw + down * fh * .23, (fw * .16, fh * .11), angle=angle)
                _ellipse(eye_shadow, eye - down * fh * .053, (fw * .135, fh * .052), angle=angle)
        mouth = cv2.GaussianBlur(feature_masks(light.shape, analysis).mouth, (0, 0), max(.65, min(light.shape) / 780))
        teeth = mouth * smoothstep(.50, .77, light) * (1 - smoothstep(.07, .20, np.maximum(red-green, green-blue)))
        layer += (teeth_white * teeth)[..., None] * (.32 * (light[..., None] - rgb) + .16 * (1 - rgb))
        colour = lips * mouth * smoothstep(.025, .145, red - green) * (1 - smoothstep(.64, .86, light))
        layer += colour[..., None] * np.array([.092, -.044, -.006], np.float32)
        colour = cv2.GaussianBlur(cheeks, (0, 0), max(1., min(light.shape) / 192)) * skin * blush
        layer += colour[..., None] * np.array([.094, -.036, -.009], np.float32)
        shade = cv2.GaussianBlur(eye_shadow, (0, 0), max(.8, min(light.shape) / 385))
        layer += (shade * (1-eyes) * eye_makeup)[..., None] * np.array([.009, -.060, -.030], np.float32)
    pose = analysis.pose
    if pose is not None and (cfg.hand_soft or cfg.collar_light):
        joints = pose.points * [width, height]
        region = np.zeros_like(light)
        for wrist, middle, elbow in ((15, 19, 13), (16, 20, 14)):
            if cfg.hand_soft and pose.visible(wrist, elbow):
                direction = joints[middle] - joints[wrist] if pose.visible(middle) else (joints[wrist] - joints[elbow]) * .34
                hand = joints[wrist] + .58 * direction
                radius = max(2., np.hypot(*direction))
                _ellipse(region, hand, (.70 * radius, .77 * radius))
        if cfg.hand_soft:
            zone = skin * cv2.GaussianBlur(region, (0, 0), 1.1)
            texture = np.clip(_skin_blur(light, zone, 2.5) - light, -.048, .048)
            layer += (texture * zone * cfg.hand_soft * .78)[..., None]
        if cfg.collar_light and pose.visible(11, 12):
            clavicle = np.zeros_like(light)
            shoulder_span = np.hypot(*(joints[11] - joints[12]))
            center = (joints[11] + joints[12]) * .5
            for shoulder in joints[[11, 12]]:
                anchor = center + (shoulder - center) * .53 + [0, -.025 * shoulder_span]
                _ellipse(clavicle, anchor, (.22 * shoulder_span, .044 * shoulder_span))
            shine = cv2.GaussianBlur(clavicle, (0, 0), max(.7, shoulder_span * .029))
            layer += (.068 * cfg.collar_light * shine * skin)[..., None]
    return [Image.fromarray(plane.copy()) for plane in np.moveaxis(layer, -1, 0)]

def _adjustment_maps(small, analysis, cfg, photo=None):
    """`photo`: the frame `small` was reduced from, for the steps that look for something on it (method 2)."""
    shape = small.shape[:2]
    photo = small if photo is None else photo
    rgb = as_float(small)
    luma = np.sum(rgb * LUMA, axis=-1)
    amount = one_person.Amounts(cfg, analysis, shape, photo)
    smooth, skin_even, skin_relief, acne = map(amount, ('smooth', 'skin_even', 'skin_relief', 'acne'))
    features = feature_masks(shape, analysis)
    eyes, pupils = features.eyes, features.pupils
    if cfg.method >= 2:
        skin_steps.small_faces(photo, analysis)
    skin = skin_selection(shape, analysis, cfg.method)
    safe_skin = skin * smoothstep(.095, .24, luma) * (1 - smoothstep(.87, .98, luma))
    if analysis.person is not None and np.any(analysis.person > .65):
        fg = cv2.resize(analysis.person, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
        # (the person model does not see a small face far behind either)
        safe_skin *= smoothstep(.1, .6, fg if cfg.method < 2 else skin_steps.with_small_faces(fg, analysis))
    else:
        fg = np.ones(shape, dtype=np.float32)

    scale = max(0.55, max(shape) / 1200)
    channels = np.moveaxis(rgb, -1, 0)
    red, green, blue = channels
    redness = red - (green + blue) * .5
    red_amount = np.zeros_like(luma)
    if one_person.used(amount('redness')):
        excess = redness - _skin_blur(redness, skin, 11*scale)
        red_amount = np.clip(excess, 0, .105) * smoothstep(.012, .052, excess) * safe_skin * amount('redness') * .70
    shine = np.zeros_like(luma)
    if one_person.used(amount('shine')):
        level = np.maximum(0, luma - _skin_blur(luma, skin, 13*scale) - .028)
        shine = np.minimum(.17, level) * safe_skin * smoothstep(.48, .86, luma) * amount('shine')
    white = eyes * (1 - pupils) * smoothstep(.28, .63, luma)
    if cfg.method >= 2:
        pupil_gate = (skin_steps.red_eye_gate(photo, analysis, rgb) if one_person.used(amount('redeye')) else
                      np.zeros_like(luma))
    else:
        pupil_redness = np.minimum(red - green, red - blue)
        pupil_gate = pupils * smoothstep(.14, .27, pupil_redness)
        pupil_gate *= smoothstep(.38, .60, red)
        pupil_gate *= 1 - smoothstep(.55, .81, np.maximum(green, blue))

    # Compare two masked spatial frequencies to soften uneven skin tone
    # while keeping fine pores and excluding samples from outside the skin.
    smooth_delta = np.zeros_like(luma)
    if any(map(one_person.used, (smooth, skin_even, skin_relief))):
        base = _guided_skin(luma, skin, 5.1*scale)
        if one_person.used(smooth):
            fine = _skin_blur(luma, skin, 1.05*scale)
            smooth_delta += .042*np.tanh((base-fine)/.042)*smooth*.82
        if one_person.used(skin_even) or one_person.used(skin_relief):
            broad = _guided_skin(luma, skin, 12*scale)
            smooth_delta += .057*np.tanh((broad-base)/.057)*amount(lambda cfg: cfg.skin_even*.60-cfg.skin_relief*.41)
        smooth_delta *= safe_skin
    cold = safe_skin * amount('cool_skin') * smoothstep(.19,.38,luma) * (1 - smoothstep(.74,.94,luma))
    colour = None
    if cfg.method >= 2:
        local_exposure, colour = skin_steps.local_light(rgb, skin, safe_skin, analysis, amount('local_dodge', np.float64),
                                                        amount('local_burn', np.float64), scale)
        if np.any(pupil_gate):
            shade = skin_steps.pupil_shade(rgb, pupil_gate * amount('redeye'))
            colour = shade if colour is None else colour + shade
    else:
        local_exposure = _local_skin_exposure(rgb, skin, safe_skin, analysis.faces, amount('local_dodge', np.float64),
                                              amount('local_burn', np.float64), scale)
    strength_maps = [smooth_delta, cold, red_amount, shine, eyes * amount('eye_light') * .085,
                     white * amount('eye_white'), pupil_gate * amount('redeye'), local_exposure]
    auto = []
    if one_person.used(acne) and cfg.method >= 2:
        for value, holds in amount.groups('acne'):
            auto += [stroke for stroke in skin_steps.blemishes(photo, analysis, value) if holds(stroke.points[0])]
    elif one_person.used(acne) and len(analysis.faces):
        high_luma = cv2.GaussianBlur(luma, (0, 0), 2.9 * scale) - luma
        high_red = redness - cv2.GaussianBlur(redness, (0, 0), 3.8 * scale)
        reach = max(7, max(shape) * .014)
        guard = _blemish_guard(shape, analysis, features, reach)
        for value, holds in amount.groups('acne'):
            spots = (high_luma > .032 - .010 * value) & (high_red > .023 - value * .008) & (safe_skin > .70) & ~guard
            spots = cv2.dilate(spots.astype(np.uint8), np.ones((3, 3), np.uint8))
            auto += [stroke for stroke in _spot_strokes(spots, shape, reach, 35, value) if holds(stroke.points[0])]
    if cfg.backdrop > 0:
        auto += (_speck_strokes(luma, fg, scale, cfg.backdrop) if cfg.method < 2 else
                 skin_steps.specks(photo, analysis, cfg.backdrop))
    effects = _feature_effects(rgb, luma, skin, eyes, analysis, cfg, amount)
    if cfg.backdrop_even or cfg.cloth_even or colour is not None:
        layer = (even_backdrop(rgb, analysis.segments, analysis.person, cfg.backdrop_even)
                 + smooth_cloth(rgb, analysis.segments, analysis.person, analysis.faces, cfg.cloth_even))
        if colour is not None:
            layer += colour
        planes = np.moveaxis(layer, -1, 0)
        effects = [Image.fromarray((np.asarray(own) + plane if effects else plane).astype(np.float32))
                   for own, plane in zip(effects or planes, planes)]
    return [Image.fromarray(a.astype(np.float32)) for a in strength_maps] + effects, auto

def _auto_adjust(image, maps, veins=(), form=None):
    """`veins`: [(parts of `eye_veins.vessels`, amount)], taken out first: what 淡眼白紅 leaves of their red would be too much
    for it. `form`: the `face_form.Laid` of 臉部立體, whose light is added to that of AI 局部加亮／壓暗."""
    h, w = image.shape[:2]
    out = np.empty_like(image)
    for y in range(0, h, 128):
        stop = min(h, y + 128)
        smooth_delta, cold, red, shine, bright, eye_white, pupil, local_exposure = [
            scale_map(m, (h, w), y, stop) for m in maps[:8]]
        rgb = as_float(image[y:stop])
        for parts, amount in veins:
            eye_veins.paste(rgb, y, parts, amount)
        rgb += smooth_delta[..., None]
        if np.any(cold):
            light = rgb @ LUMA
            gray = light[..., None]
            cooler = (gray - rgb) * .15
            cooler += (1 - gray) * np.array([.019,.040,.074], dtype=np.float32)
            rgb += cooler * cold[..., None]
        rgb[..., 0] -= red * .74
        rgb[..., 1] += red * .19
        rgb[..., 2] += red * .28
        rgb -= shine[..., None]
        rgb += (1 - rgb) * bright[..., None]
        luma = rgb @ LUMA
        rgb = rgb * (1 - .40 * eye_white[..., None]) + luma[..., None] * (.41 * eye_white[..., None])
        pupil_target = np.minimum(luma, (rgb[..., 1] + rgb[..., 2]) * .44)[..., None]
        rgb += (pupil_target - rgb) * pupil[..., None]
        if len(maps) > 8:
            rgb += np.stack([scale_map(m, (h, w), y, stop) for m in maps[8:]], axis=-1)
        lit = form.rows(image, y, stop) if form is not None else None
        if lit is not None:
            local_exposure = local_exposure + lit
        active = np.abs(local_exposure) > 1e-6
        if np.any(active):
            pixels = srgb_to_linear(np.clip(rgb[active], 0., 1.))
            peak = channel_max(pixels)
            gain = np.exp2(local_exposure[active])
            mapped = exposure_luminance(peak, gain)
            factor = np.divide(mapped, peak, out=gain, where=peak > 1e-7)
            rgb[active] = linear_to_srgb(pixels * factor[..., None])
        out[y:stop] = to_u16(rgb)
    return out

def _apply_stroke(image, stroke, *, neural=True, progress=None, method=1):
    if stroke.kind == 'region':
        return apply_selection(image, stroke, neural, progress)
    if not stroke.points or stroke.strength <= 0:
        return
    if stroke.kind == 'heal' and method >= 2:
        return skin_steps.Healer(image).heal(stroke)
    h, w = image.shape[:2]
    points = np.rint(np.array(stroke.points) * [w - 1, h - 1]).astype(np.int32)
    radius = max(2, round(stroke.radius * min(w, h)))
    halo = max(5, min(radius, 80))
    if stroke.kind == 'ai_remove':
        halo = max(36, min(radius * 3, 180))
    x0, y0 = np.maximum(points.min(axis=0) - radius - halo, 0)
    x1, y1 = np.minimum(points.max(axis=0) + radius + halo + 1, [w, h])
    mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    offsets = np.ascontiguousarray(points - [x0, y0], dtype=np.int32)
    cv2.polylines(mask, [offsets], False, 255, 2 * radius, lineType=cv2.LINE_8)
    cv2.circle(mask, tuple(offsets[0]), radius, 255, -1)
    cv2.circle(mask, tuple(offsets[-1]), radius, 255, -1)
    if not mask.any() or mask.all():
        return
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    region = image[y0:y1, x0:x1]
    if stroke.kind in ('ai_remove', 'heal'):
        from .background import restore_region

        rgb = as_float(region)
        alpha = smoothstep(0, max(1.6, min(7., radius * .22)), distance) * stroke.strength
        adjusted = restore_region(rgb, mask, neural=neural and stroke.kind == 'ai_remove', progress=progress)
    elif stroke.kind == 'clone' and stroke.source is not None:
        sx, sy = np.rint(np.array(stroke.source) * [w - 1, h - 1]).astype(np.int32)
        dx, dy = (sx, sy) - points[0]
        xx = np.arange(x0, x1) + dx
        yy = np.arange(y0, y1) + dy
        valid = (xx[None, :] >= 0) & (xx[None, :] < w) & (yy[:, None] >= 0) & (yy[:, None] < h)
        alpha = smoothstep(0, max(2, radius * .65), distance) * stroke.strength * valid
        rgb = as_float(region)
        adjusted = as_float(image[np.clip(yy, 0, h - 1)[:, None], np.clip(xx, 0, w - 1)[None, :]])
    else:
        rgb = as_float(region)
        alpha = smoothstep(0, max(2, radius * .68), distance) * stroke.strength
        luma = rgb @ LUMA
        if stroke.kind == 'dodge':
            adjusted = rgb + (1 - rgb) * .30 * np.sqrt(np.clip(luma, 0, 1))[..., None]
        elif stroke.kind == 'burn':
            adjusted = rgb * .72
        elif stroke.kind == 'teeth':
            light = smoothstep(.25, .71, luma)[..., None]
            adjusted = rgb + light * ((luma[..., None] - rgb) * .64 + (1 - rgb) * .18)
        elif stroke.kind == 'pupil':
            red = np.minimum(rgb[..., 0] - rgb[..., 1], rgb[..., 0] - rgb[..., 2])
            alpha *= smoothstep(.05, .20, red)
            adjusted = np.repeat(np.minimum(luma, (rgb[..., 1] + rgb[..., 2]) * .42)[..., None], 3, axis=-1)
        else:
            return
    region[:] = to_u16(rgb + (adjusted - rgb) * alpha[..., None])

EYE_LOOK = {name: getattr(Retouch(), name) for name in eye_look.NAMES}         # none of it


def needs_method(cfg, strokes):
    """Whether the picture depends on `Retouch.method`: any effect but the reshaping, Portrait V2, 眼白血絲, 臉部立體 and the
    make-up of eye_look.py, or a spot healed by hand (it is filled like an automatic one)."""
    return (replace(cfg, shape=Reshape(), v2=PortraitV2(), eye_veins=0., face_form=0., **EYE_LOOK).in_use
            or bool(cfg.shape.people) or any(stroke.kind == 'heal' for stroke in strokes))


def on_the_window(cfg):
    """Whether a file of a photo that was never opened has to be analysed on the frame the window would show, so that it gets what
    the photo gets once it is opened. The first retouching method did it on the full-size frame and keeps every pixel; reshaping
    alone names no method. What is newer than both methods has none either."""
    return bool(cfg.method >= 2 and needs_method(cfg, ()) or cfg.eye_veins > 0 or cfg.face_form > 0 or eye_look.used(cfg)
                or one_person.places(cfg))


def look_first(cfg, analysis, shaded=False):
    """Whether eyes, spots and the form of a face have to be looked for on the window's frame before the full-size one is retouched. What is
    looked for is kept in the analysis by who asks first (`skin_steps._found`): in the window the preview, but in the file of a photo that
    was never opened the full-size frame, which is developed or shaded otherwise. For photos with something of 3.2 (`shaded`: the manual
    vignetting); a retouch of 3.1.0 keeps every pixel of such a file."""
    if not (shaded and cfg.in_use or cfg.face_form or eye_look.used(cfg) or one_person.places(cfg)):
        return False
    asks = lambda name: getattr(cfg, name) or any(own == name and value for _, his in cfg.people for own, value in his)     # noqa: E731
    names = {'face_form': asks('face_form'), 'eyes': asks('eye_veins'), 'eye_look': eye_look.used(cfg)}
    if cfg.method >= 2:
        names.update({'spots': asks('acne'), 'red eyes': asks('redeye'), ('specks', float(cfg.backdrop)): cfg.backdrop})
    return any(wanted and (analysis is None or name not in analysis.found) for name, wanted in names.items())


def look_on(frame, cfg, analysis):
    """Let everything `look_first` is about be found on this frame. (By retouching it: so each step is asked as the preview asks it.)"""
    render_retouch(frame, replace(cfg, flyaway=0., hair_search=0., hair_protect=0., hair_grain=0., hair_blend=0.), (), analysis,
                   reshape=False, detect_pose=False)


def has_retouch(cfg, strokes):
    active = replace(cfg, hair_search=0., hair_protect=0., hair_grain=0., hair_blend=0., v2=PortraitV2())
    return active.in_use or any(stroke.kind != 'hair_keep' for stroke in strokes)


def plan_hair(image, analysis, cfg, strokes):
    kept = tuple(s for s in strokes if s.kind == 'hair_keep')
    if cfg.method >= 2:
        return plan_stray_hair(image, analysis, cfg.flyaway, search=cfg.hair_search, protect=cfg.hair_protect,
                               exclusions=kept)
    return detect_flyaways(image, analysis.segments, cfg.flyaway, analysis.person, search=cfg.hair_search,
                           protect=cfg.hair_protect, exclusions=kept)


def _veins(image, cfg, analysis):
    """[(parts, amount)] of 眼白血絲: `eye_veins.vessels`, those of each person with the amount that is his."""
    if not cfg.eye_veins and not any(name == 'eye_veins' for _, own in cfg.people for name, _ in own):
        return ()
    parts, size = eye_veins.vessels(image, analysis), image.shape[1::-1]
    if not cfg.people:
        return ((parts, cfg.eye_veins),) if parts else ()
    middle = lambda box: ((box[0] + box[2]) / 2 / size[0], (box[1] + box[3]) / 2 / size[1])        # noqa: E731
    found = [([part for part in parts if holds(middle(part[0]))], value)
             for value, holds in one_person.Amounts(cfg, analysis, (1, 1), image).groups('eye_veins')]
    return tuple(item for item in found if item[0])


def retouch_warp(shape, cfg, strokes, analysis):
    faces = analysis.faces if analysis is not None else np.empty((0, 15), dtype=np.float32)
    pose = analysis.pose if analysis is not None else None
    manual = tuple(stroke for stroke in strokes if stroke.kind == 'liquify')
    segments = analysis.segments if analysis is not None else None
    return portrait_warp(shape, cfg.shape, faces, pose, manual, segments=segments,
                         people=(lambda size: one_person.shaped(cfg.shape, analysis, size)) if cfg.shape.people else None)


def render_retouch(image, cfg=Retouch(), strokes=(), analysis=None, *, reshape=True, detect_pose=True,
                   hair_plan=UNPROCESSED_HAIR, fast=False, progress=None, skipped=None):
    """`skipped`: a list. A stored repair that cannot be made (its LaMa version is not installed, the model cannot
    run) is then left out and its reason added to the list, for a picture on screen. Without the list the error
    is raised: an export, and the check of a repair before it is stored."""
    if not has_retouch(cfg, strokes):
        return image
    own = replace(cfg, shape=Reshape(), flyaway=0., hair_search=0., hair_protect=0., hair_grain=0., hair_blend=0.)
    local = own.in_use
    if local or cfg.flyaway or cfg.shape != Reshape():
        if analysis is None:
            # (persons are told apart on a frame of the preview's size, whatever the size of this one)
            seen = resize_photo(image, skin_steps.WORK) if one_person.places(cfg) else image
            analysis = analyze(seen)
        if cfg.needs_pose and detect_pose:
            analysis = analyze_pose(image, analysis)
    if not cfg.flyaway:
        hair_plan = None
    elif hair_plan is UNPROCESSED_HAIR:
        hair_plan = plan_hair(image, analysis, cfg, strokes)
    brush = [stroke for stroke in strokes if stroke.kind not in ('liquify', 'hair_keep')]
    veins = _veins(image, cfg, analysis)
    look = eye_look.used(cfg)
    if replace(own, eye_veins=0., **EYE_LOOK).in_use:
        small = resize_photo(image, 1250)
        maps, auto = _adjustment_maps(small, analysis, cfg, image)
        result = _auto_adjust(image, maps, veins, face_form.laid(image, cfg, analysis))
    else:
        auto = []
        result = image.copy() if brush or hair_plan is not None or veins or look else image
        for parts, amount in veins:
            for (x0, y0, x1, y1), change in parts:
                part = as_float(result[y0:y1, x0:x1])
                result[y0:y1, x0:x1] = to_u16(part + amount * change)
    if look:
        eye_look.paint(result, image, cfg, analysis)

    def hair_progress(done, total):
        progress('重建背景', done, total)

    if cfg.method >= 2:
        clear_stray_hair(result, hair_plan, cfg.flyaway, feathering=cfg.hair_blend, grain=cfg.hair_grain)
    else:
        repair_flyaways(result, hair_plan, cfg.flyaway, neural=not fast, feathering=cfg.hair_blend,
                        grain=cfg.hair_grain, progress=hair_progress if progress is not None else None)
    if progress is not None and (auto or brush):
        progress('套用筆刷修飾…')
    healer = None
    if cfg.method >= 2:
        healer = skin_steps.Healer(result)
        healer.heal_all(auto)
        auto = []
    for stroke in (*auto, *brush):
        if healer is not None:
            if stroke.kind == 'heal' and stroke.points and stroke.strength > 0:
                healer.heal(stroke)
                continue
            healer.changed()
        try:
            _apply_stroke(result, stroke, neural=not fast, method=cfg.method,
                          progress=(lambda done, total: progress('LaMa · 局部修補', done, total)) if progress else None)
        except RepairError as error:
            if skipped is None:
                raise
            skipped.append(str(error))
    warp = retouch_warp(image.shape[:2], cfg, strokes, analysis) if reshape else None
    return warp.apply(result) if warp is not None else result
