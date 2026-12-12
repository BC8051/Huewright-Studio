"""Offline MediaPipe body landmarks and a mask for the main visible person."""
from dataclasses import dataclass, replace
from pathlib import Path
from threading import local

import cv2
import numpy as np

from .imaging import resize_photo

ASSETS = Path(__file__).with_name('assets')
MODELS = local()


@dataclass(frozen=True, eq=False)
class BodyPose:
    points: np.ndarray
    visibility: np.ndarray
    mask: np.ndarray
    presence: np.ndarray | None = None
    world: np.ndarray | None = None

    def visible(self, *indexes):
        return bool(np.all(self.visibility[list(indexes)] >= .50))


@dataclass(frozen=True, eq=False)
class LowerLeg:
    hip: np.ndarray | None
    knee: np.ndarray
    end: np.ndarray
    cropped: bool = False


def _in_frame(point):
    return bool(np.all((point >= 0) & (point <= 1)))


def _silhouette_along(pose, start, stop, samples):
    points = start + np.asarray(samples, dtype=np.float32)[:, None] * (stop - start)
    indexes = np.rint(points.clip(0, 1) * (np.array(pose.mask.shape[::-1]) - 1)).astype(int)
    return pose.mask[indexes[:, 1], indexes[:, 0]]


def _find_crop_end(pose, knee, hip, predicted_ankle, scale, minimum):
    if hip is None:
        return None
    upper = (knee - hip) * scale
    femur = np.linalg.norm(upper)
    if femur < minimum:
        return None
    predicted = (predicted_ankle - knee) * scale
    candidates = (predicted, upper) if not _in_frame(predicted_ankle) else (upper, predicted)
    for vector in candidates:
        length = np.linalg.norm(vector)
        if not np.isfinite(length) or length < minimum:
            continue
        direction = vector / (length * scale)
        bounds = tuple((1 - k) / d if d > 0 else -k / d
                       for k, d in zip(knee, direction) if abs(d) > 1e-6)
        limit = min(bounds, default=0.)
        if not max(minimum, .24 * femur) <= limit <= 1.20 * femur:
            continue
        end = np.clip(knee + limit * direction, 0, 1)
        support = _silhouette_along(pose, knee, end, (.10, .25, .40, .55, .70, .85, .97))
        if np.count_nonzero(support >= .45) >= 6 and support[-1] >= .52:
            return end
    return None


def lower_leg_segments(pose):
    """Resolve ankles, foot-backed endpoints, or a contiguous shin cut by the frame."""
    if pose is None:
        return ()
    scale = np.maximum(1, np.array(pose.mask.shape[::-1], dtype=np.float32) - 1)
    minimum = max(4., float(max(scale)) * .021)
    segments = []
    for hip_id, knee_id, ankle, heel, toe in ((23, 25, 27, 29, 31), (24, 26, 28, 30, 32)):
        hip, knee, end, heel_point, toe_point = pose.points[[hip_id, knee_id, ankle, heel, toe]]
        if not _in_frame(knee):
            continue
        heel_seen = pose.visible(heel) and _in_frame(heel_point)
        toe_seen = pose.visible(toe) and _in_frame(toe_point)
        if not pose.visible(knee_id):
            # Require other reliable joints to corroborate a partly occluded knee.
            if not (pose.visibility[knee_id] >= .32 and pose.visible(hip_id)
                    and (pose.visible(ankle) or heel_seen or toe_seen)
                    and _silhouette_along(pose, knee, knee, (0.,))[0] >= .55):
                continue
        hip = hip if pose.visible(hip_id) and _in_frame(hip) else None
        if pose.visible(ankle) and _in_frame(end) and np.linalg.norm((end - knee) * scale) >= minimum:
            segments.append(LowerLeg(hip, knee, end))
            continue
        if heel_seen or toe_seen:
            # Infer an ankle just above a visible heel or the forefoot.
            foot = heel_point if heel_seen else toe_point
            restored = knee + (.90 if heel_seen else .80) * (foot - knee)
            if (_in_frame(restored) and np.linalg.norm((restored - knee) * scale) >= minimum
                    and _silhouette_along(pose, knee, restored, (.80,))[0] >= .42):
                segments.append(LowerLeg(hip, knee, restored))
                continue
        if (pose.presence is not None and pose.presence[ankle] >= .66 and pose.visibility[ankle] >= .31
                and _in_frame(end) and np.linalg.norm((end - knee) * scale) >= minimum):
            support = _silhouette_along(pose, knee, end, (.25, .52, .82, .98))
            if np.all(support >= .56):
                segments.append(LowerLeg(hip, knee, end))
                continue
        cropped = _find_crop_end(pose, knee, hip, end, scale, minimum)
        if cropped is not None:
            segments.append(LowerLeg(hip, knee, cropped, cropped=True))
    return tuple(segments)


def _network(name):
    if not hasattr(MODELS, name):
        model = ASSETS / f'{name}_mediapipe_2023mar.onnx'
        setattr(MODELS, name, cv2.dnn.readNetFromONNX(np.frombuffer(model.read_bytes(), np.uint8)))
    return getattr(MODELS, name)


def _sigmoid(values):
    return 1 / (1 + np.exp(-np.clip(values, -60, 60)))


def _anchors():
    anchors = []
    for side, repeats in ((28, 2), (14, 2), (7, 6)):
        axis = (np.arange(side, dtype=np.float32) + .5) / side
        x, y = np.meshgrid(axis, axis)
        anchors.append(np.repeat(np.column_stack((x.ravel(), y.ravel())), repeats, axis=0))
    return np.concatenate(anchors)


ANCHORS = _anchors()


def _people(rgb, *, with_scores=False, threshold=.51):
    height, width = rgb.shape[:2]
    scale = 224 / max(height, width)
    size = max(1, round(width * scale)), max(1, round(height * scale))
    fitted = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
    left, top = (224 - size[0]) // 2, (224 - size[1]) // 2
    model_input = np.zeros((224, 224, 3), np.float32)
    model_input[top:top + size[1], left:left + size[0]] = fitted * 2 - 1
    net = _network('person_detection')
    net.setInput(np.ascontiguousarray(model_input.transpose(2, 0, 1)[None]))
    locations, confidence = net.forward(net.getUnconnectedOutLayersNames())
    locations = locations.reshape(-1, 12)
    scores = _sigmoid(confidence.ravel())
    candidates = np.flatnonzero((scores > threshold) & np.all(locations[:, 2:4] > 0, axis=1))
    if not len(candidates):
        return ()
    offset = np.array((left, top), dtype=np.float32)
    anchors = ANCHORS[candidates] * 224
    boxes = locations[candidates, :4].copy()
    boxes[:, :2] += anchors - offset - boxes[:, 2:4] / 2
    boxes /= scale
    keep = cv2.dnn.NMSBoxes(boxes.tolist(), scores[candidates].tolist(), threshold, .32, top_k=12)
    keep = np.asarray(keep).ravel().astype(np.intp)
    points = locations[candidates[keep], 4:].reshape(-1, 4, 2)
    mapped = (points + anchors[keep, None] - offset) / scale
    if with_scores:
        return tuple(zip(mapped, scores[candidates[keep]]))
    return mapped


def _landmarks(rgb, detection):
    center, upper = detection[:2]
    direction = upper - center
    radius = float(np.hypot(*direction))
    height, width = rgb.shape[:2]
    if not 14 < radius < 1.5 * max(height, width):
        return None
    angle = np.degrees(np.arctan2(direction[1], direction[0])) + 90
    transform = cv2.getRotationMatrix2D(tuple(map(float, center)), angle, 128 / radius)
    transform[:, 2] += 128 - center
    roi = cv2.warpAffine(rgb, transform, (256, 256), flags=cv2.INTER_LINEAR)
    net = _network('pose_estimation')
    net.setInput(np.ascontiguousarray(roi[None]))
    landmarks, confidence, mask, _, world_landmarks = net.forward(net.getUnconnectedOutLayersNames())
    if float(confidence.flat[0]) < .55:
        return None
    nose_to_toes = landmarks.reshape(39, 5)[:33]
    inverse = cv2.invertAffineTransform(transform)
    xy = cv2.transform(np.ascontiguousarray(nose_to_toes[None, :, :2]), inverse)[0]
    if not np.isfinite(xy).all():
        return None
    points = xy / np.array((width - 1, height - 1), dtype=np.float32)
    visibility, presence = _sigmoid(nose_to_toes[:, 3:]).T
    in_frame = np.all((points >= 0) & (points <= 1), axis=1)
    certainty = np.minimum(visibility, presence) * in_frame
    probability = cv2.warpAffine(_sigmoid(mask.reshape(256, 256)), inverse, (width, height))
    if np.count_nonzero(probability > .65) < 45:
        return None
    world = world_landmarks.reshape(39, 3)[:33].copy()
    # Undo the ROI rotation without translating or scaling the metric landmarks.
    world[:, :2] = world[:, :2] @ (inverse[:, :2].T * (128 / radius))
    return BodyPose(points, certainty, probability, presence * in_frame, world)


def _subject_region(person, faces, shape):
    """Find the visible foreground connected to the main face, if available."""
    if person is None:
        return None
    height, width = shape
    probability = cv2.resize(person, (width, height), interpolation=cv2.INTER_LINEAR)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    foreground = cv2.morphologyEx((probability >= .48).astype(np.uint8), cv2.MORPH_CLOSE, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(foreground, 8)
    if count <= 1:
        return None
    index = int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) + 1
    face = None
    for row in sorted(faces, key=lambda item: item[2] * item[3], reverse=True):
        box = row[:4] * np.array((width, height, width, height), dtype=np.float32)
        x, y = np.maximum(0, np.floor(box[:2]).astype(int))
        right, bottom = np.minimum((width, height), np.ceil(box[:2] + box[2:]).astype(int))
        patch = labels[y:bottom, x:right]
        if not patch.size:
            continue
        overlap = np.bincount(patch.ravel(), minlength=count)
        overlap[0] = 0
        selected = int(overlap.argmax())
        if overlap[selected] >= .18 * patch.size and box[3] >= 12.:
            face, index = box, selected
            break
    left, top, span, length, pixels = stats[index]
    if pixels < .006 * height * width or length < .11 * height:
        return None
    region = (labels == index).astype(np.uint8)
    padding = max(10, round(.09 * length))
    bounds = (max(0, left-padding), max(0, top-padding),
              min(width, left+span+padding), min(height, top+length+padding))
    margin = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    return cv2.dilate(region, margin).astype(bool), face, bounds


def _confirmed_person(pose, support, face):
    """Accept real model landmarks only when they fit the foreground evidence."""
    if pose is None:
        return None
    foreground = pose.mask > .62
    if np.count_nonzero(foreground & support) < .57 * np.count_nonzero(foreground):
        return None
    height, width = support.shape
    points = pose.points * np.array((width-1, height-1), dtype=np.float32)
    if face is not None:
        delta = (points[0] - (face[:2] + .5 * face[2:])) / np.maximum(1., face[2:])
        if not pose.visible(0) or np.max(np.abs(delta)) > .66:
            return None
    xy = np.rint(pose.points.clip(0, 1) * (width-1, height-1)).astype(int)
    checked = replace(pose, visibility=pose.visibility * support[xy[:, 1], xy[:, 0]])
    shoulders = np.linalg.norm(points[11]-points[12])
    if not checked.visible(11, 12) or shoulders < .016 * max(width, height):
        return None
    return checked


def _retry_pose(rgb, person, faces):
    subject = _subject_region(person, faces, rgb.shape[:2])
    if subject is None:
        return None
    support, face, (left, top, right, bottom) = subject
    # Zoom the first-stage detector into the visible subject. The landmarks
    # still run on the original image with those anchors mapped back.
    for detection in _people(rgb[top:bottom, left:right])[:3]:
        pose = _landmarks(rgb, detection + np.array((left, top), dtype=np.float32))
        if (confirmed := _confirmed_person(pose, support, face)) is not None:
            return confirmed
    if face is not None:
        # A cropped person can defeat the full-body detector. Use the face to
        # propose an upper-body crop to the landmark network. These are crop
        # anchors only; every actual joint still comes from the network.
        head = face[:2] + .5 * face[2:]
        for length in (2.8, 3.45, 2.05):
            center = head + np.array((0., length * face[3]), dtype=np.float32)
            upper = head - np.array((0., .62 * face[3]), dtype=np.float32)
            pose = _landmarks(rgb, np.stack((center, upper)))
            if (confirmed := _confirmed_person(pose, support, face)) is not None:
                return confirmed
    return None


def primary_pose(image, *, person=None, faces=()):
    if min(image.shape[:2]) < 48:
        return None
    rgb = (resize_photo(image, 720) >> 8).astype(np.float32) * (1 / 255)
    candidates = [pose for detection in _people(rgb)[:4]
                  if (pose := _landmarks(rgb, detection)) is not None]
    primary = max(candidates, key=lambda pose: np.count_nonzero(pose.mask > .65), default=None)
    if primary is not None and primary.visible(11, 12):
        return primary
    return _retry_pose(rgb, person, faces) or primary
