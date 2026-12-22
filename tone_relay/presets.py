"""Preset browser helpers (Studio 2.5): small previews of a look on the current photo, and turning an imported
.xmp preset into slider values.

The previews apply the look alone to a small copy of the photo as decoded (not the edited photo), so they
show what each preset does and cost a few milliseconds each. They are computed off the interface thread.
"""
from dataclasses import fields, replace

import cv2
import numpy as np
from PySide6.QtGui import QImage

from .color import Color, as_float
from .film import Film

PRESET_THUMB = (88, 58)       # three across in the adjustment panel at its narrowest


def _chart():
    """A neutral ramp with a band of hues, used when no photo is open."""
    w, h = PRESET_THUMB
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    hue = np.concatenate([np.clip(np.abs(((x * 6 + shift) % 6) - 3) - 1, 0, 1) for shift in (0, 4, 2)], axis=2)
    grey = np.broadcast_to(x, (h, w, 3))
    return np.where(y < .5, .25 + .5 * hue * np.ones((h, 1, 1), np.float32), grey).astype(np.float32)


def preset_sample(image):
    """`image` (sRGB16 H×W×3, or None) cropped to the thumbnail's shape and reduced to its size, as float."""
    if image is None:
        return _chart()
    w, h = PRESET_THUMB
    ih, iw = image.shape[:2]
    scale = max(w / iw, h / ih)
    cw, ch = min(iw, max(1, round(w / scale))), min(ih, max(1, round(h / scale)))
    x, y = (iw - cw) // 2, (ih - ch) // 2
    small = cv2.resize(image[y:y + ch, x:x + cw], (w, h), interpolation=cv2.INTER_AREA)
    return as_float(small)


def preset_preview(sample, preset):
    """The preset's look on `sample` as a detached RGB888 QImage (safe to build on a worker thread)."""
    try:
        rgb = Film.for_preset(preset).transform(sample)
    except (OSError, ValueError, KeyError):
        rgb = sample
    pixels = np.ascontiguousarray(np.rint(np.clip(rgb, 0, 1) * 255).astype(np.uint8))
    h, w = pixels.shape[:2]
    return QImage(pixels.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def expand_preset(preset, grade, optics):
    """(grade, optics) with an expandable preset's values written over the current ones.

    Only what the preset sets is changed (every field in which its settings differ from a neutral edit), as a
    preset in the file's own program does; grain and vignette go to the effect sliders. The translation of the
    file's values to Huewright's controls is film._read_xmp's: close in intent, not the same arithmetic as the
    program the file was made for.
    """
    settings = preset.settings
    if settings is None:
        return grade, optics
    neutral = Color()
    changed = {item.name: getattr(settings, item.name) for item in fields(Color)
               if getattr(settings, item.name) != getattr(neutral, item.name)}
    grade = replace(grade, **changed)
    effects = {}
    if preset.grain:
        effects.update(grain=float(preset.grain), grain_size=float(preset.grain_size))
    if preset.vignette:
        effects.update(vignette=float(preset.vignette))
    return grade, replace(optics, **effects) if effects else optics
