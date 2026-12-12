"""Local semantic skin and hair segmentation."""
from dataclasses import dataclass
from pathlib import Path
from threading import local

import cv2
import numpy as np

from .color import as_float, smoothstep
from .imaging import resize_photo

MODEL = Path(__file__).with_name('assets') / 'portrait.onnx'
THREAD_MODEL = local()

@dataclass(frozen=True)
class PortraitSegments:
    skin: np.ndarray
    hair: np.ndarray
    background: np.ndarray
    protected: np.ndarray
    face_skin: np.ndarray | None = None
    body_skin: np.ndarray | None = None
    clothes: np.ndarray | None = None

def _read_net():
    if not hasattr(THREAD_MODEL, 'net'):
        data = np.frombuffer(MODEL.read_bytes(), dtype=np.uint8)
        THREAD_MODEL.net = cv2.dnn.readNetFromONNX(data)
    return THREAD_MODEL.net

def _segment_rgb(img):
    rgb = cv2.resize(as_float(img), (256, 256), interpolation=cv2.INTER_AREA)
    net = _read_net()
    # MediaPipe's input metadata specifies (RGB byte - 127.5) / 127.5.
    net.setInput(np.ascontiguousarray((rgb * 2 - 1)[None]))
    logits = net.forward()[0]
    if logits.shape != (256, 256, 6):
        raise ValueError('人物分割模型回傳的尺寸不符合預期。')
    probs = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
    return probs / probs.sum(axis=-1, keepdims=True)

def segment_portrait(image, faces):
    working = resize_photo(image, 900)
    h, w = working.shape[:2]
    profile = cv2.resize(_segment_rgb(working), (w, h), interpolation=cv2.INTER_LINEAR)
    for face in sorted(faces, key=lambda box: box[2] * box[3], reverse=True)[:4]:
        x, y, fw, fh = face[:4] * [w, h, w, h]
        if not (21 <= min(fw, fh) and fw < .38 * w):
            continue
        # Re-evaluate small heads with a tighter crop. A feathered boundary
        # keeps the full-image model's result along the outside of the crop.
        x0, x1 = max(0, round(x - fw * .55)), min(w, round(x + fw * 1.55))
        y0, y1 = max(0, round(y - fh * .69)), min(h, round(y + fh * 1.62))
        if x1 - x0 < 24 or y1 - y0 < 24:
            continue
        new = cv2.resize(_segment_rgb(working[y0:y1, x0:x1]), (x1-x0, y1-y0))
        xx = np.linspace(-1, 1, x1-x0, dtype=np.float32)[None, :]
        yy = np.linspace(-1, 1, y1-y0, dtype=np.float32)[:, None]
        ease = (1 - smoothstep(.70, 1., np.maximum(abs(xx), abs(yy))))[..., None]
        profile[y0:y1, x0:x1] += (new - profile[y0:y1, x0:x1]) * ease
    return PortraitSegments(
        (profile[..., 2] + profile[..., 3]).copy(), profile[..., 1].copy(),
        profile[..., 0].copy(), (profile[..., 4] + profile[..., 5]).copy(),
        face_skin=profile[..., 3].copy(), body_skin=profile[..., 2].copy(),
        clothes=profile[..., 4].copy(),
    )

def at_shape(mask, shape):
    return cv2.resize(mask, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)

def hair_cleanup_mask(image, segments, amount):
    """Return the current repair mask for callers that only need the overlay."""
    from .flyaways import detect_flyaways

    plan = detect_flyaways(image, segments, amount)
    return plan.preview_mask(image.shape[:2]) if plan is not None else np.zeros(image.shape[:2], dtype=np.uint8)
