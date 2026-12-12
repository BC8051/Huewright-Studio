"""Local person suggestions. Detection and pose masks run separately for each ROI.

No face embeddings, photo metadata, network requests or edits are performed here.
Coordinates are normalized in the oriented image presented by the editor.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import file_digest
import math

import cv2
import numpy as np

from .portrait_pose import ASSETS, _landmarks, _people


@dataclass(frozen=True, eq=False)
class Person:
    id: int
    mask: np.ndarray
    confidence: float
    pin: tuple[float, float]
    protected: bool
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True, eq=False)
class _Instance:
    confidence: float
    mask: np.ndarray
    x: int
    y: int
    area: int

    @property
    def region(self):
        return np.s_[self.y:self.y+self.mask.shape[0], self.x:self.x+self.mask.shape[1]]


@lru_cache(maxsize=8)
def _check_weight(path, size, mtime, expected):
    with path.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError(f'Invalid SHA-256 · {path.name}')


def _verify_weights():
    from .builtin_models import FILES
    for prefix in ('person_detection', 'pose_estimation'):
        path = ASSETS / (prefix + '_mediapipe_2023mar.onnx')
        stat = path.stat()
        _check_weight(path, stat.st_size, stat.st_mtime_ns, FILES[path.name]['sha256'])


def _tiles(h, w):
    yield (0, 0, w, h)
    # Tiled runs use the source pixels, never a 224px global thumbnail.
    # Bound work on panoramas and avoid rechecking the whole short axis.
    for fraction in (.62, .34):
        side = max(112, round(fraction * max(h, w)))
        if side >= max(h, w):
            continue
        axes = []
        for length in (w, h):
            gap = max(length - side, 0)
            steps = math.ceil(gap / (.74 * side))
            axes.append(np.linspace(0, gap, steps + 1, dtype=int))
        for y in axes[1]:
            for x in axes[0]:
                yield (x, y, min(w, x+side), min(h, y+side))


def _segment(rgb, anchors, confidence):
    # Refit a full pose against the original image, even for tile-edge detections.
    # Only retain the occupied rectangle for each pending instance.
    h, w = rgb.shape[:2]
    x, y = anchors[0]
    radius = float(np.linalg.norm(anchors[0] - anchors[1]))
    margin = round(radius * 1.45)
    x0, y0 = max(0, int(x)-margin), max(0, int(y)-margin)
    x1, y1 = min(w, int(x)+margin), min(h, int(y)+margin)
    if min(x1-x0, y1-y0) < 16:
        return None
    pose = _landmarks(rgb[y0:y1, x0:x1], anchors - np.array([x0, y0], np.float32))
    if pose is None or not np.isfinite(pose.mask).all():
        return None
    valid = pose.visibility >= .48
    if valid.sum() < 5 or not valid[[11, 12, 23, 24]].any():
        return None
    support = np.uint8(pose.mask >= .5)
    area = cv2.countNonZero(support)
    if area < 50:
        return None
    left, top, width, height = cv2.boundingRect(support)
    # Keep soft contours without retaining a full photo copy.
    left, top = max(0, left-2), max(0, top-2)
    mask = pose.mask[top:top+height+4, left:left+width+4].copy()
    return _Instance(float(confidence), mask, x0+left, y0+top, area)


def _overlap(a, b):
    x, y = max(a.x, b.x), max(a.y, b.y)
    x1 = min(a.x+a.mask.shape[1], b.x+b.mask.shape[1])
    y1 = min(a.y+a.mask.shape[0], b.y+b.mask.shape[0])
    if x >= x1 or y >= y1:
        return 0
    ma = a.mask[y-a.y:y1-a.y, x-a.x:x1-a.x]
    mb = b.mask[y-b.y:y1-b.y, x-b.x:x1-b.x]
    return int(((ma >= .5) & (mb >= .5)).sum())


def _distinct(candidates):
    chosen = []
    for candidate in sorted(candidates, key=lambda c: c.confidence * c.area**.27, reverse=True):
        for index, old in enumerate(chosen):
            overlap = _overlap(candidate, old)
            fraction = overlap / min(candidate.area, old.area)
            if fraction >= .82 and overlap / max(candidate.area, old.area) >= .75:
                # Average repeated observations of the same person. Do not extend
                # the preferred contour to a weak, partly overlapping fragment.
                x, y = max(old.x, candidate.x), max(old.y, candidate.y)
                right = min(old.x+old.mask.shape[1], candidate.x+candidate.mask.shape[1])
                bottom = min(old.y+old.mask.shape[0], candidate.y+candidate.mask.shape[0])
                a = old.mask.copy()
                common = a[y-old.y:bottom-old.y, x-old.x:right-old.x]
                b = candidate.mask[y-candidate.y:bottom-candidate.y, x-candidate.x:right-candidate.x]
                common += (b-common) * (.4 * candidate.confidence)
                chosen[index] = replace(old, mask=a, area=int((a >= .5).sum()))
                break
            if fraction >= .60 or (candidate.area < .30 * old.area and fraction >= .38):
                break
        else:
            chosen.append(candidate)
    return chosen


def _instances(rgb, candidates):
    h, w = rgb.shape[:2]
    # Constrain the sum of the returned float32 masks to 192 MiB.
    selected = _distinct(candidates)[:min(32, (192 << 20) // (h*w*4))]
    if not selected:
        return []
    owner = np.zeros((h, w), np.uint8)
    best = np.zeros((h, w), np.float32)
    for number, obj in enumerate(selected, 1):
        weight = obj.mask * (.88 + .12 * obj.confidence)
        region = obj.region
        won = (weight > best[region]) & (obj.mask > .05)
        owner[region][won] = number
        best[region][won] = weight[won]

    detail = np.abs(cv2.Laplacian(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), cv2.CV_32F))
    results, ranks = [], []
    for number, obj in enumerate(selected, 1):
        visible = np.where(owner[obj.region] == number, obj.mask, 0)
        solid = np.uint8(visible >= .5)
        area = cv2.countNonZero(solid)
        if area < max(45, .20 * obj.area):
            continue
        # Place the pin deep inside the visible mask, including for a bent pose.
        distance = cv2.distanceTransform(np.pad(solid, 1), cv2.DIST_L2, 3)
        _, _, _, (ix, iy) = cv2.minMaxLoc(distance)
        x, y = (ix-1+obj.x) / (w-1), (iy-1+obj.y) / (h-1)
        left, top, dx, dy = cv2.boundingRect(solid)
        bounds = ((obj.x+left)/w, (obj.y+top)/h, (obj.x+left+dx)/w, (obj.y+top+dy)/h)
        mask = np.zeros((h, w), np.float32)
        mask[obj.region] = visible
        results.append(Person(len(results)+1, mask, obj.confidence, (x, y), False, bounds))
        sharpness = min(1., cv2.mean(detail[obj.region], mask=solid)[0] / .09)
        centrality = 1. - math.hypot(x-.5, y-.5) * math.sqrt(2)
        ranks.append((area, .16 * centrality + .16 * sharpness + .12 * obj.confidence))
    if not results:
        return []
    largest = max(area for area, _ in ranks)
    scores = [.56 * math.sqrt(area / largest) + extra for area, extra in ranks]
    # Keep co-dominant subjects too. This is an editable suggestion, never a deletion.
    cutoff = .85 * max(scores)
    return [replace(p, protected=score >= cutoff) for p, score in zip(results, scores)]


def detect_people(rgb, progress=None, cancelled=None):
    """Return independent masks for a bounded editor preview, with left/top origin.

    Input uint8 or uint16 RGB, output masks of the same dimensions, [0, 1] float32.
    Returns no partial result when cancelled. Progress reports completed detector
    tiles and pose runs, including the final mask reconciliation.
    """
    if (rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype not in (np.uint8, np.uint16)
            or max(rgb.shape[:2]) > 2048):
        raise ValueError('Expected RGB uint8/uint16 preview up to 2048 px')
    h, w = rgb.shape[:2]
    if min(h, w) < 48 or (cancelled and cancelled()):
        return []
    _verify_weights()
    image = rgb.astype(np.float32) / np.float32(np.iinfo(rgb.dtype).max)
    tiles = list(dict.fromkeys(_tiles(h, w)))
    proposals = []
    for i, (x0, y0, x1, y1) in enumerate(tiles):
        if cancelled and cancelled():
            return []
        tile = image[y0:y1, x0:x1]
        for points, score in _people(tile, threshold=.44, with_scores=True):
            anchors = points + np.array((x0, y0), np.float32)
            radius = float(np.linalg.norm(anchors[0] - anchors[1]))
            if np.isfinite(anchors).all() and math.isfinite(score) and 14 < radius < max(h, w)*1.5:
                proposals.append((anchors, float(score), radius))
        if progress:
            progress(i+1, len(tiles) + 49)
    unique = []
    for anchors, score, radius in sorted(proposals, key=lambda p: -p[1]):
        if any(abs(radius-r) < .25 * r and np.linalg.norm(anchors[0]-a[0]) < .16 * r
               for a, r, _ in unique):
            continue
        unique.append((anchors, radius, score))
        if len(unique) >= 48:
            break
    candidates = []
    for i, (anchors, _, confidence) in enumerate(unique):
        if cancelled and cancelled():
            return []
        person = _segment(image, anchors, confidence)
        if person is not None:
            candidates.append(person)
        if progress:
            progress(len(tiles)+i+1, len(tiles)+len(unique)+1)
    if cancelled and cancelled():
        return []
    result = _instances(image, candidates)
    if progress:
        progress(len(tiles)+len(unique)+1, len(tiles)+len(unique)+1)
    return result
