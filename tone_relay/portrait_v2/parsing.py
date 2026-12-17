"""Human parsing (clothes, limbs, hair, accessories) on one person crop with SegFormer-B2."""
import cv2
import numpy as np

from . import models

LABELS = ('background', 'hat', 'hair', 'sunglasses', 'upper_clothes', 'skirt', 'pants', 'dress', 'belt',
          'left_shoe', 'right_shoe', 'face', 'left_leg', 'right_leg', 'left_arm', 'right_arm', 'bag', 'scarf')
INDEX = {name: i for i, name in enumerate(LABELS)}
SOFT_CLOTH = ('upper_clothes', 'skirt', 'pants', 'dress', 'scarf')
RIGID = ('hat', 'sunglasses', 'belt', 'left_shoe', 'right_shoe', 'bag')
SKIN = ('face', 'left_leg', 'right_leg', 'left_arm', 'right_arm')
MEAN = np.array((.485, .456, .406), np.float32)
STD = np.array((.229, .224, .225), np.float32)


def parse(rgb, box, *, side=512, pad=.08):
    """Return (uint8 label map, float32 confidence, (x, y) origin) for the padded box."""
    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = box
    px, py = pad * (x1 - x0), pad * (y1 - y0)
    x0, y0 = max(0, int(x0 - px)), max(0, int(y0 - py))
    x1, y1 = min(w, int(np.ceil(x1 + px))), min(h, int(np.ceil(y1 + py)))
    crop = rgb[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    scale = side / max(ch, cw)
    nw, nh = max(32, round(cw * scale / 32) * 32), max(32, round(ch * scale / 32) * 32)
    resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    tensor = ((resized.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1)[None]
    logits = models.session('parsing_b2').run(None, {'pixel_values': np.ascontiguousarray(tensor)})[0][0]
    # Decide labels on a grid of at most 1024 px, then enlarge the label map: 18 float planes at crop size are not needed.
    k = min(1., 1024 / max(ch, cw))
    gw, gh = max(1, round(cw * k)), max(1, round(ch * k))
    logits = cv2.resize(logits.transpose(1, 2, 0), (gw, gh), interpolation=cv2.INTER_LINEAR)
    logits -= logits.max(axis=2, keepdims=True)
    prob = np.exp(logits)
    prob /= prob.sum(axis=2, keepdims=True)
    labels, conf = prob.argmax(2).astype(np.uint8), prob.max(2).astype(np.float32)
    if k < 1:
        labels = cv2.resize(labels, (cw, ch), interpolation=cv2.INTER_NEAREST)
        conf = cv2.resize(conf, (cw, ch), interpolation=cv2.INTER_LINEAR)
    return labels, conf, (x0, y0)
