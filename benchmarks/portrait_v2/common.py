"""Shared helpers for Portrait V2 benchmarks: run the 2.3.3 path and the V2 path on the same pixels."""
import cv2
import numpy as np

from tone_relay import portrait_landmarks as legacy_mesh
from tone_relay.reshape import _chest_region
from tone_relay.retouch import analyze, analyze_pose

# MediaPipe Pose (33) index for each COCO-17 joint.
MP_TO_COCO = (0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
SIGMAS = np.array((.26, .25, .25, .35, .35, .79, .79, .72, .72, .62, .62, 1.07, 1.07, .87, .87, .89, .89)) / 10


def read_rgb(path):
    bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
    return np.ascontiguousarray(bgr[..., ::-1])


def oks(pred, truth, area):
    labelled = truth[:, 2] > 0
    if not labelled.any():
        return 0.
    d2 = ((pred - truth[:, :2]) ** 2).sum(1)
    return float(np.exp(-d2 / (2 * max(area, 1.) * (2 * SIGMAS) ** 2))[labelled].mean())


def legacy(rgb, *, pose=True):
    """2.3.3 analysis exactly as the desktop requests it. Returns the Analysis and pixel-space extras."""
    image = rgb.astype(np.uint16) * 257
    result = analyze(image)
    if pose:
        result = analyze_pose(image, result)
    h, w = rgb.shape[:2]
    out = {'analysis': result, 'faces': result.faces[:, :14] * np.tile((w, h), 7) if len(result.faces) else np.zeros((0, 14))}
    if pose and result.pose is not None:
        size = np.array((w - 1, h - 1), np.float32)
        points = result.pose.points * size
        out['coco'] = points[list(MP_TO_COCO)]
        out['coco_visibility'] = result.pose.visibility[list(MP_TO_COCO)]
        out['mask'] = cv2.resize(result.pose.mask, (w, h), interpolation=cv2.INTER_LINEAR)
        chest = _chest_region(result.pose, size)
        out['chest'] = None if chest is None else chest.center
    return out


def legacy_face_mesh(rgb, face):
    """The 478-point mesh as 2.3.3 computes it internally (one pass on the detector ROI). `face` is a pixel row."""
    x, y, w, h = face[:4]
    if min(w, h) < 22:
        return None
    eyes = face[6:8] - face[4:6]
    eyes = eyes if eyes[0] >= 0 else -eyes
    angle = float(np.degrees(np.arctan2(eyes[1], eyes[0])))
    decoded, score = legacy_mesh._predict_mesh(rgb.astype(np.uint16) * 257, legacy_mesh._landmarker(),
                                               np.array((x + .5 * w, y + .47 * h), np.float32), angle, 1.5 * max(w, h))
    return decoded if score >= .85 else None
