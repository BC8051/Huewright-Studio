"""Local eyelid and lip contours from MediaPipe Face Mesh V2."""
from pathlib import Path
from threading import local

import cv2
import numpy as np

from .color import as_float

MODEL = Path(__file__).with_name('assets') / 'face_mesh_v2.onnx'
SESSION = local()
SIDE = 256
# Follow the upper lip from left to right, then the lower lip back to the start.
OUTER_LIP = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291,
             375, 321, 405, 314, 17, 84, 181, 91, 146)
EYE_OPENINGS = (
    (33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7),
    (263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249),
)
EMPTY_CONTOURS = (None, (None, None))


def _landmarker():
    if not hasattr(SESSION, 'net'):
        SESSION.net = cv2.dnn.readNetFromONNX(np.frombuffer(MODEL.read_bytes(), dtype=np.uint8))
    return SESSION.net


def _predict_mesh(image, net, center, angle, side):
    to_model = cv2.getRotationMatrix2D(tuple(map(float, center)), angle, SIDE / side)
    to_model[:, 2] += SIDE / 2 - center
    roi = cv2.warpAffine(image, to_model, (SIDE, SIDE), flags=cv2.INTER_LINEAR)
    net.setInput(np.ascontiguousarray(as_float(roi)[None]))
    landmarks, face_logit = net.forward(('Identity', 'Identity_1'))
    xy = np.ascontiguousarray(landmarks.reshape(478, 3)[:, :2])
    decoded = cv2.transform(xy[None], cv2.invertAffineTransform(to_model))[0]
    score = float(face_logit.ravel()[0])
    return decoded, score if np.isfinite(decoded).all() and np.isfinite(score) else -np.inf


def _adjusted_roll(decoded, angle, face_height):
    # Estimate head roll from the face midline even if the first detector
    # placed one eye over makeup or hair.
    vertical = decoded[[152, 2, 14]] - decoded[[10, 168, 168]]
    vertical = vertical[np.linalg.norm(vertical, axis=1) > .065 * face_height]
    if len(vertical) < 2:
        return angle
    rolls = np.degrees(np.arctan2(-vertical[:, 0], vertical[:, 1]))
    delta = (rolls - angle + 180.) % 360. - 180.
    correction = float(np.median(delta))
    agrees = np.count_nonzero(abs(delta - correction) < 12) >= 2
    return angle + correction if agrees and 11 < abs(correction) < 78 else angle


def _eye_outlines(decoded, eyes, size, width, height):
    openings = [decoded[list(ring)] for ring in EYE_OPENINGS]
    centers = np.asarray([outline[[0, 8]].mean(axis=0) for outline in openings])
    if np.linalg.norm(centers - eyes) > np.linalg.norm(centers[::-1] - eyes):
        openings.reverse()
    valid = []
    for outline, approximate in zip(openings, eyes):
        span = float(np.linalg.norm(outline[8] - outline[0]))
        plausible = (.055 * width <= span <= .43 * width
                     and np.linalg.norm(outline.mean(axis=0) - approximate) <= .28 * height
                     and cv2.contourArea(outline) >= .006 * span**2)
        valid.append(outline / size if plausible else None)
    return tuple(valid)


def face_axes(face, width, height):
    """(roll in degrees, unit vector along the eyes, unit vector down the face, width across the face, height
    down the face), from the detector's eyes and mouth corners. The mouth decides which way is down, so the
    result holds for a head that lies on its side or is upside down (2.8.0 QA: such faces had their eye and mouth
    masks on the forehead and the nose)."""
    size = np.array((width, height), dtype=np.float32)
    eyes = face[4:8].reshape(2, 2) * size
    fw, fh = face[2:4] * size
    along = (eyes[1] - eyes[0]).astype(np.float32)
    norm = float(np.hypot(*along))
    if norm < 1:
        return 0., np.array((1., 0.), np.float32), np.array((0., 1.), np.float32), float(fw), float(fh)
    along /= norm
    if along[0] < 0:
        along = -along
    down = np.array((-along[1], along[0]), np.float32)
    mouth = face[10:14].reshape(2, 2).mean(axis=0) * size
    # (a face without mouth corners - all zero - is taken as upright, as before 2.8)
    if face[10:14].any() and float((mouth - eyes.mean(axis=0)) @ down) < 0:
        along, down = -along, -down
    if abs(down[0]) > abs(down[1]):         # the head lies on its side: the box is as wide as the face is tall
        fw, fh = fh, fw
    return float(np.degrees(np.arctan2(along[1], along[0]))), along, down, float(fw), float(fh)


def _window(face, w, h):
    """The model's window on one face: (centre, roll, side), with the face's width and height."""
    size = np.array((w, h), dtype=np.float32)
    x, y, box_w, box_h = face[:4] * np.tile(size, 2)
    angle, _, down, fw, fh = face_axes(face, w, h)
    # The window sits a little above the middle of the box (towards the forehead).
    up = -np.round(down)
    center = np.array((x + .50 * box_w, y + .50 * box_h), dtype=np.float32) + up * (.03 * fh)
    return center, angle, 1.50 * max(fw, fh), fw, fh


def upright_score(image, face):
    """How sure the contour model is that these landmarks describe a face (its logit), or None when it cannot
    say. It sees the head turned upright by the landmarks, so landmarks that have the head the wrong way up score
    low: `retouch.detect_faces` asks when the detector's own scores for two readings of a face are close."""
    h, w = image.shape[:2]
    if min(face[2] * w, face[3] * h) < 22:
        return None
    try:
        center, angle, side, _, _ = _window(face, w, h)
        return _predict_mesh(image, _landmarker(), center, angle, side)[1]
    except (cv2.error, OSError):
        return None


def _face_outlines(image, face, net):
    h, w = image.shape[:2]
    size = np.array((w, h), dtype=np.float32)
    if min(face[2:4] * size) < 22:
        return EMPTY_CONTOURS
    eyes = face[4:8].reshape(2, 2) * size
    center, angle, side, fw, fh = _window(face, w, h)
    decoded, score = _predict_mesh(image, net, center, angle, side)
    if score < .85:
        return EMPTY_CONTOURS

    lip = decoded[list(OUTER_LIP)]
    width = float(np.linalg.norm(lip[10] - lip[0]))
    mouth = face[10:14].reshape(2, 2).mean(axis=0) * size
    if (not .13 * fw <= width <= .67 * fw
            or np.linalg.norm(lip.mean(axis=0) - mouth) > .20 * fh
            or cv2.contourArea(lip) < .008 * width**2):
        lip = None
    else:
        lip = lip / size

    openings = _eye_outlines(decoded, eyes, size, fw, fh)
    roll = _adjusted_roll(decoded, angle, fh)
    if roll != angle:
        rotated, confidence = _predict_mesh(image, net, center, roll, side)
        if confidence >= max(.85, score - 6.):
            aligned = _eye_outlines(rotated, eyes, size, fw, fh)
            openings = tuple(new if new is not None else old for new, old in zip(aligned, openings))
    return lip, openings


def face_outlines(image, faces):
    if not len(faces):
        return (), ()
    try:
        net = _landmarker()
    except (cv2.error, OSError):
        # Keep portrait controls usable on machines that cannot load the optional contour model.
        return (), ()
    contours = [EMPTY_CONTOURS] * len(faces)
    largest = np.argsort(faces[:, 2] * faces[:, 3])[-6:]
    for index in largest:
        try:
            contours[index] = _face_outlines(image, faces[index], net)
        except cv2.error:
            continue
    lips, eyes = zip(*contours)
    return lips, eyes
