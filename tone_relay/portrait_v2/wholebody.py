"""RTMW whole-body keypoints (COCO-WholeBody 133) for one person box."""
import cv2
import numpy as np

from . import models

MEAN = np.array((123.675, 116.28, 103.53), np.float32)   # RGB
STD = np.array((58.395, 57.12, 57.375), np.float32)
BODY = slice(0, 17)
FEET = slice(17, 23)
FACE = slice(23, 91)
LEFT_HAND = slice(91, 112)
RIGHT_HAND = slice(112, 133)
NAMES = ('nose', 'left_eye', 'right_eye', 'left_ear', 'right_ear', 'left_shoulder', 'right_shoulder',
         'left_elbow', 'right_elbow', 'left_wrist', 'right_wrist', 'left_hip', 'right_hip', 'left_knee',
         'right_knee', 'left_ankle', 'right_ankle', 'left_big_toe', 'left_small_toe', 'left_heel',
         'right_big_toe', 'right_small_toe', 'right_heel')
SKELETON = ((5, 6), (5, 7), (7, 9), (6, 8), (8, 10), (5, 11), (6, 12), (11, 12), (11, 13), (13, 15),
            (12, 14), (14, 16), (15, 19), (15, 17), (16, 22), (16, 20))


def _input_size(key):
    shape = models.session(key).get_inputs()[0].shape
    return int(shape[3]), int(shape[2])     # width, height


def keypoints(rgb, box, *, key='wholebody_m', padding=1.25):
    """Return (133x2 image-pixel points, 133 scores). `rgb` is uint8."""
    width, height = _input_size(key)
    x0, y0, x1, y1 = map(float, box)
    center = np.array(((x0 + x1) / 2, (y0 + y1) / 2), np.float32)
    w, h = (x1 - x0) * padding, (y1 - y0) * padding
    aspect = width / height
    if w > h * aspect:
        h = w / aspect
    else:
        w = h * aspect
    to_model = np.array(((width / w, 0, width / 2 - center[0] * width / w),
                         (0, height / h, height / 2 - center[1] * height / h)), np.float32)
    roi = cv2.warpAffine(rgb, to_model, (width, height), flags=cv2.INTER_LINEAR)
    tensor = ((roi.astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None]
    simcc_x, simcc_y = models.session(key).run(None, {'input': np.ascontiguousarray(tensor)})
    px, py = simcc_x[0].argmax(1), simcc_y[0].argmax(1)
    score = np.minimum(simcc_x[0].max(1), simcc_y[0].max(1))
    points = np.stack((px, py), 1).astype(np.float32) / 2.
    points = points / (width, height) * (w, h) + center - np.array((w, h), np.float32) / 2
    return points.astype(np.float32), np.clip(score, 0, 1).astype(np.float32)
