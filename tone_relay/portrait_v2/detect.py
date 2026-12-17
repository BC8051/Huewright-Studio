"""Person instances (boxes + masks) from RTMDet-Ins, with source-pixel tiles for small, distant people.

The same network also outlines the other 79 COCO classes. Those instances (bags, umbrellas, bottles, chairs, phones,
animals ...) are returned on request so reshaping can leave them alone; nothing else uses them."""
from dataclasses import dataclass
import math

import cv2
import numpy as np

from . import models

MEAN = np.array((103.53, 116.28, 123.675), np.float32)   # BGR
STD = np.array((57.375, 57.12, 58.395), np.float32)
SIDE = 640
COCO = ('person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat', 'traffic light', 'fire hydrant', 'stop sign',
        'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse', 'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella',
        'handbag', 'tie', 'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat', 'baseball glove', 'skateboard',
        'surfboard', 'tennis racket', 'bottle', 'wine glass', 'cup', 'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple', 'sandwich', 'orange',
        'broccoli', 'carrot', 'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch', 'potted plant', 'bed', 'dining table', 'toilet', 'tv',
        'laptop', 'mouse', 'remote', 'keyboard', 'cell phone', 'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book', 'clock', 'vase',
        'scissors', 'teddy bear', 'hair drier', 'toothbrush')
# Not things to hold still: animals and toys are easily confused with costumes and fur, a tie is worn and bends with the body.
NOT_OBJECTS = ('bird', 'cat', 'dog', 'horse', 'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'teddy bear', 'tie')
OBJECT_SCORE = .40       # an object must be this certain before it holds anything still


@dataclass(eq=False)
class Instance:
    box: np.ndarray          # x0, y0, x1, y1 in image pixels
    score: float
    mask: np.ndarray         # float32 probability, cropped to `origin`
    origin: tuple            # (x, y) of the mask crop in the image
    tile: bool = False
    label: int = 0           # COCO class index (0 = person)

    @property
    def area(self):
        return float((self.mask >= .5).sum())

    def region(self):
        x, y = self.origin
        return np.s_[y:y + self.mask.shape[0], x:x + self.mask.shape[1]]


def _run(bgr, score_thr, objects=None):
    h, w = bgr.shape[:2]
    scale = min(SIDE / h, SIDE / w)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    canvas = np.full((SIDE, SIDE, 3), 114, np.uint8)
    canvas[:nh, :nw] = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    tensor = ((canvas.astype(np.float32) - MEAN) / STD).transpose(2, 0, 1)[None]
    dets, labels, masks = models.session('person_ins_s').run(None, {'input': np.ascontiguousarray(tensor)})
    dets, labels = dets[0], labels[0]
    masks = masks.reshape(-1, SIDE, SIDE)
    found = []
    for det, label, mask in zip(dets, labels, masks):
        if det[4] < (score_thr if label == 0 else OBJECT_SCORE) or (label != 0 and objects is None):
            continue
        box = np.clip(det[:4] / scale, 0, (w, h, w, h))
        x0, y0 = np.floor(box[:2]).astype(int)
        x1, y1 = np.ceil(box[2:]).astype(int)
        pad = max(4, round(.06 * max(x1 - x0, y1 - y0)))
        x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
        if x1 - x0 < 6 or y1 - y0 < 6:
            continue
        # Resample only the instance window of the 640 mask to image pixels.
        m = np.array(((scale, 0, x0 * scale), (0, scale, y0 * scale)), np.float32)
        crop = cv2.warpAffine(mask, m, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        if (crop >= .5).sum() < 24:
            continue
        inst = Instance(box.astype(np.float32), float(det[4]), crop.astype(np.float32), (int(x0), int(y0)), label=int(label))
        (found if label == 0 else objects).append(inst)
    return found


def _tiles(h, w, side):
    axes = []
    for length in (w, h):
        gap = max(length - side, 0)
        steps = math.ceil(gap / (.70 * side)) if gap else 0
        axes.append(np.linspace(0, gap, steps + 1, dtype=int))
    for y in axes[1]:
        for x in axes[0]:
            yield int(x), int(y), int(min(w, x + side)), int(min(h, y + side))


def _overlap(a, b):
    x0, y0 = max(a.origin[0], b.origin[0]), max(a.origin[1], b.origin[1])
    x1 = min(a.origin[0] + a.mask.shape[1], b.origin[0] + b.mask.shape[1])
    y1 = min(a.origin[1] + a.mask.shape[0], b.origin[1] + b.mask.shape[0])
    if x0 >= x1 or y0 >= y1:
        return 0.
    ma = a.mask[y0 - a.origin[1]:y1 - a.origin[1], x0 - a.origin[0]:x1 - a.origin[0]] >= .5
    mb = b.mask[y0 - b.origin[1]:y1 - b.origin[1], x0 - b.origin[0]:x1 - b.origin[0]] >= .5
    return float((ma & mb).sum())


def _touches_cut(inst, tile, shape):
    """A tile detection cut by an interior tile edge is a fragment of a larger person."""
    x0, y0, x1, y1 = tile
    h, w = shape
    bx0, by0, bx1, by1 = inst.box
    return ((bx0 <= x0 + 2 and x0 > 0) or (by0 <= y0 + 2 and y0 > 0)
            or (bx1 >= x1 - 2 and x1 < w) or (by1 >= y1 - 2 and y1 < h))


def detect_people(bgr, *, tiles=True, score_thr=.30, max_people=24, cancelled=lambda: False, objects=None):
    """Return distinct person instances, largest first. `bgr` is uint8.

    Pass a list as `objects` to also receive the non-person instances of the whole-image pass (no extra inference)."""
    h, w = bgr.shape[:2]
    found = _run(bgr, score_thr, objects)
    if tiles and max(h, w) > 1.5 * SIDE:
        side = max(SIDE, round(.56 * max(h, w)))
        for tile in _tiles(h, w, side):
            if cancelled():
                return []
            if (tile[2] - tile[0]) * (tile[3] - tile[1]) > .8 * h * w:
                continue
            for inst in _run(bgr[tile[1]:tile[3], tile[0]:tile[2]], max(score_thr, .40)):
                inst.box += np.array((tile[0], tile[1], tile[0], tile[1]), np.float32)
                inst.origin = (inst.origin[0] + tile[0], inst.origin[1] + tile[1])
                inst.tile = True
                if not _touches_cut(inst, tile, (h, w)):
                    found.append(inst)
    chosen = []
    # Whole-image detections win ties so a tile never replaces a complete person with a fragment.
    for inst in sorted(found, key=lambda i: (i.tile, -i.score * i.area ** .25)):
        area = inst.area
        duplicate = False
        for old in chosen:
            inter = _overlap(inst, old)
            if inter / max(1., min(area, old.area)) >= .70 and inter / max(1., max(area, old.area)) >= .35:
                duplicate = True
                break
            if inst.tile and inter / max(1., area) >= .80:
                duplicate = True      # a part of someone already found
                break
        if not duplicate:
            chosen.append(inst)
    chosen.sort(key=lambda i: -i.area)
    return chosen[:max_people]
