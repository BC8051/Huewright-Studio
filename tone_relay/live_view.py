"""Interactive (drag) frames at the resolution the photo is shown at (2.4.1).

2.4.0 rendered every drag frame from a 520 px copy with a 17-division cube and showed the settled result only
after release; on a HiDPI screen the settled view then waited for a full-size render. The owner's report: not
as smooth as Lightroom, the picture loses resolution while dragging and visibly re-renders afterwards.

`colour_frame()` covers the common case, an edit whose only stage after retouch is the colour cube (basic
tone and colour, curves, mixer, grading, colour match, film look without spatial effects). The frame is the
settled render's own input (`preview.BaseFrame`) through the settled cube with the native core
(`color_native`), so it is the settled result, at the settled size. When the photo is drawn larger than the
preview (HiDPI, zoom) and the full-size frame is in memory, the visible part is rendered at device pixels
instead (`Region`). Everything else keeps `PreviewRenderer(live=True)`, now on the base frame at an adaptive
size (`Pace`).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from time import perf_counter

import cv2
import numpy as np

from . import color_native
from .color import apply_cube, srgb_to_linear, linear_to_srgb, to_u16


def colour_only(optics, film, guard_active, lens_view):
    """True when render_color() would only apply the cube to the base frame (denoise is part of the base)."""
    effective = film.apply_optics(optics) if film is not None else optics
    if guard_active or (lens_view and effective.lens.enabled):
        return False
    return not replace(effective, denoise=0.).active


def is_identity(cube):
    axis = np.linspace(0., 1., len(cube), dtype=np.float32)
    return all(np.all(cube[..., c] == axis.reshape(tuple(len(cube) if j == c else 1 for j in range(3))))
               for c in range(3))


@dataclass(frozen=True)
class KelvinPreview:
    """Provisional RAW white-balance change (see imaging.quick_kelvin_preview) applied to a base frame at its
    full size, so a temperature drag keeps its resolution; the settled frame still comes from the RAW decoder."""
    matrix: tuple

    @classmethod
    def between(cls, from_kelvin, to_kelvin):
        from .imaging import kelvin_matrix
        matrix = kelvin_matrix(from_kelvin, to_kelvin)
        return None if matrix is None else cls(tuple(map(tuple, matrix.tolist())))

    def apply(self, image):
        return color_native.linear_matrix(image, np.asarray(self.matrix, np.float32))


class DisplaySource:
    """The visible part of a base frame resampled to device pixels (widgets.view_tile geometry); kept while the
    view and the base are unchanged, so a drag only pays for the cube."""

    def __init__(self):
        self.key = self.holder = self.image = None

    def get(self, base_image, spec):
        if self.key != spec or self.holder is not base_image:
            from .widgets import tile_pixels
            self.image = tile_pixels(base_image, spec)
            self.key, self.holder = spec, base_image
        return self.image


def _qimage(width, height):
    from PySide6.QtGui import QColorSpace, QImage
    image = QImage(width, height, QImage.Format.Format_RGBX64)
    if image.isNull():
        raise MemoryError('Could not allocate the preview image.')
    image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
    rows = np.frombuffer(image.bits(), np.uint16).reshape(height, image.bytesPerLine() // 2)
    return image, np.lib.stride_tricks.as_strided(rows, (height, width, 4), (image.bytesPerLine(), 8, 2))


def colour_frame(image, cube):
    """RGB16 `image` through `cube` as (QImage RGBX64, RGB16 pixels or None).

    With the native core the QImage buffer is written directly (no intermediate copies) and pixels is None;
    without it the NumPy path returns both."""
    h, w = image.shape[:2]
    identity = is_identity(cube)
    if color_native.available():
        qimage, rows = _qimage(w, h)
        done = color_native.pack_rgbx(image, rows) if identity else color_native.lut(image, cube, 'rgbx', out=rows)
        del rows
        if done is not None:
            return qimage, None
    from .widgets import photo_image
    pixels = np.ascontiguousarray(image) if identity else to_u16(apply_cube(image, cube))
    return photo_image(pixels), pixels


def frame_image(pixels):
    """RGB16 pixels as a detached RGBX64 QImage (made on the worker thread, not while painting)."""
    from .widgets import photo_image
    return photo_image(pixels)


def histogram_counts(image, cube, stride=4):
    """The pixels Histogram.set_values() would count on the frame `image` becomes (every 4th pixel), through
    the cube: the histogram follows the drag and equals the settled one."""
    sample = np.ascontiguousarray(image[::stride, ::stride])
    if is_identity(cube):
        return sample
    mapped = color_native.lut(sample, cube, 'u16')
    return mapped if mapped is not None else to_u16(apply_cube(sample, cube))


class Pace:
    """Chooses the drag frame size for edits that need more than the cube, from measured frame times.

    Starts at the full base size; when frames take longer than `slow` seconds it steps down, and steps back up
    when a frame at the smaller size finishes well inside the budget. Never below 520 px (the 2.4.0 size)."""
    STEPS = (1., .75, .5, .34)

    def __init__(self, budget=.085, slow=.14, region_limit=.2):
        # region_limit: a zoomed-in frame at full resolution is kept down to 5 frames a second before a softer,
        # faster frame takes over (the owner's priority is that the picture does not lose resolution).
        self.budget, self.slow, self.region_limit = budget, slow, region_limit
        self.level = 0
        self.signature = None
        self.cost = None                 # seconds per megapixel, smoothed

    def side(self, full_side, signature):
        if signature != self.signature:
            self.signature, self.level, self.cost = signature, 0, None
        return None if self.level == 0 else max(520, int(full_side * self.STEPS[self.level]))

    def fits(self, pixels, signature):
        """Whether a frame of `pixels` is expected inside the slow limit at the measured cost (a region of the
        full-size frame for a zoomed-in view). True until a frame with these stages has been measured."""
        if signature != self.signature or self.cost is None:
            return pixels <= 12_000_000
        return pixels <= 12_000_000 and self.cost * pixels / 1e6 <= self.region_limit

    def record(self, seconds, pixels):
        per_mp = seconds / max(pixels / 1e6, 1e-3)
        self.cost = per_mp if self.cost is None else .6 * self.cost + .4 * per_mp
        if seconds > self.slow and self.level < len(self.STEPS) - 1:
            self.level += 1
        elif self.level and seconds < self.budget * .45:
            # Would the next larger size still fit? Area grows with the square of the side.
            larger = (self.STEPS[self.level - 1] / self.STEPS[self.level]) ** 2
            if seconds * larger < self.budget:
                self.level -= 1


def whole_view(spec):
    """A widgets.TileSpec that shows the whole photo at device pixels (fit view)."""
    return spec is not None and spec.grid is not None and spec.rel == (0, 0, *spec.grid)


class Stopwatch:
    def __init__(self):
        self.start = perf_counter()

    def seconds(self):
        return perf_counter() - self.start
