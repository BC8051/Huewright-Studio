"""One traceable coordinate system for every portrait feature.

Analysis results are stored in ORIENTED pixels: the upright image the editor shows before any crop
(RAW/EXIF orientation already applied). Every other space is reached through a named 3x3 matrix, so a point
picked in a preview maps to the same sub-pixel place in the full-resolution export.

Spaces: sensor -> oriented -> (crop, rotate, mirror) -> view -> preview.  `normalized` is oriented / (w-1, h-1),
the convention of the 2.3.3 portrait code. `roi(...)` builds detection/model crops.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np


def _mat(a, b, c, d, e, f):
    return np.array(((a, b, c), (d, e, f), (0, 0, 1)), np.float64)


def exif_matrix(orientation, width, height):
    """Sensor pixel -> oriented pixel for EXIF orientation 1..8. (width, height) are the SENSOR dimensions."""
    w, h = width - 1, height - 1
    return {
        1: _mat(1, 0, 0, 0, 1, 0), 2: _mat(-1, 0, w, 0, 1, 0), 3: _mat(-1, 0, w, 0, -1, h), 4: _mat(1, 0, 0, 0, -1, h),
        5: _mat(0, 1, 0, 1, 0, 0), 6: _mat(0, -1, h, 1, 0, 0), 7: _mat(0, -1, h, -1, 0, w), 8: _mat(0, 1, 0, -1, 0, w),
    }[int(orientation)]


def oriented_size(orientation, width, height):
    return (height, width) if int(orientation) >= 5 else (width, height)


def crop_matrix(x, y):
    return _mat(1, 0, -x, 0, 1, -y)


def rotation_matrix(degrees, center):
    m = cv2.getRotationMatrix2D((float(center[0]), float(center[1])), float(degrees), 1.)
    return np.vstack((m, (0, 0, 1)))


def mirror_matrix(width):
    return _mat(-1, 0, width - 1, 0, 1, 0)


def scale_matrix(src_size, dst_size):
    """Pixel-centre preserving resize: corner pixels map to corner pixels, as cv2.resize samples."""
    sx, sy = dst_size[0] / src_size[0], dst_size[1] / src_size[1]
    return _mat(sx, 0, .5 * sx - .5, 0, sy, .5 * sy - .5)


def roi_matrix(center, angle, side, out):
    """Oriented -> model ROI (rotated square crop), the transform used for face/pose model inputs."""
    m = cv2.getRotationMatrix2D((float(center[0]), float(center[1])), float(angle), out / side)
    m[:, 2] += out / 2 - np.asarray(center, np.float64)
    return np.vstack((m, (0, 0, 1)))


def apply(matrix, points):
    pts = np.asarray(points, np.float64).reshape(-1, 2)
    out = pts @ matrix[:2, :2].T + matrix[:2, 2]
    return out.reshape(np.shape(points)).astype(np.float64)


@dataclass
class Frame:
    """A chain of named spaces. `stages[i]` maps space i -> space i+1."""
    spaces: list = field(default_factory=lambda: ['oriented'])
    stages: list = field(default_factory=list)
    sizes: dict = field(default_factory=dict)

    def push(self, name, matrix, size=None):
        self.spaces.append(name)
        self.stages.append(np.asarray(matrix, np.float64))
        if size is not None:
            self.sizes[name] = tuple(size)
        return self

    def matrix(self, src, dst):
        i, j = self.spaces.index(src), self.spaces.index(dst)
        m = np.eye(3)
        if i <= j:
            for stage in self.stages[i:j]:
                m = stage @ m
            return m
        for stage in self.stages[j:i]:
            m = stage @ m
        return np.linalg.inv(m)

    def map(self, points, src, dst):
        return apply(self.matrix(src, dst), points)

    def describe(self):
        return [{'from': a, 'to': b, 'matrix': m.round(9).tolist()} for a, b, m in zip(self.spaces, self.spaces[1:], self.stages)]


def photo_frame(sensor_size, orientation=1, *, crop=None, rotate=0., mirror=False, preview_long_side=None):
    """Build sensor -> oriented -> view -> preview for a photo. `crop` is (x, y, w, h) in oriented pixels."""
    ow, oh = oriented_size(orientation, *sensor_size)
    frame = Frame(spaces=['sensor'], sizes={'sensor': tuple(sensor_size)})
    frame.push('oriented', exif_matrix(orientation, *sensor_size), (ow, oh))
    view = np.eye(3)
    size = (ow, oh)
    if rotate:
        view = rotation_matrix(rotate, ((ow - 1) / 2, (oh - 1) / 2)) @ view
    if crop is not None:
        view = crop_matrix(crop[0], crop[1]) @ view
        size = (crop[2], crop[3])
    if mirror:
        view = mirror_matrix(size[0]) @ view
    frame.push('view', view, size)
    if preview_long_side:
        s = preview_long_side / max(size)
        psize = (max(1, round(size[0] * s)), max(1, round(size[1] * s)))
        frame.push('preview', scale_matrix(size, psize), psize)
    return frame


def to_normalized(points, size):
    return np.asarray(points, np.float64) / (size[0] - 1, size[1] - 1)


def from_normalized(points, size):
    return np.asarray(points, np.float64) * (size[0] - 1, size[1] - 1)


def through_warp(points, offsets, size):
    """Where edited-image points come from in the source, for a backward map stored as normalised offsets (H x W x 2)."""
    pts = np.asarray(points, np.float32).reshape(-1, 2)
    gh, gw = offsets.shape[:2]
    gx = pts[:, 0] / max(1, size[0] - 1) * (gw - 1)
    gy = pts[:, 1] / max(1, size[1] - 1) * (gh - 1)
    sample = cv2.remap(offsets, gx[None].astype(np.float32), gy[None].astype(np.float32), cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_REPLICATE)[0]
    return pts + sample * (size[0] - 1, size[1] - 1)
