"""Studio 2.8: the thumbnail of a photo as edited, made without showing the photo.

Until 2.8 an edited photo's thumbnail was the settled preview of the photo on screen. A photo that got its
settings without being shown (settings pasted onto a selection, a selection reset, a catalog whose kept picture
was trimmed) carried the badge but the plain thumbnail until it was opened. The window now makes such a
thumbnail in the background (`MainWindow._background_look`), with what is here:

`plan`     decides per photo whether its settings can be drawn cheaply, and with which settings;
`render`   draws them: the file loaded small (`imaging.load_photo`), the settled preview's own renderer
           (`preview.PreviewRenderer`), then geometry and crop as an export applies them;
`view`     the last step alone (geometry, crop, size), shared with the thumbnail made from the preview;
`shown`    geometry and crop alone, at the size given: what the histogram counts.

Nothing here touches Qt; `render` runs in a pool job.
"""
from concurrent.futures import CancelledError
from dataclasses import replace

import cv2
import numpy as np

from .crop import crop_pixels
from .geometry import apply_pixels as apply_geometry
from .imaging import load_photo, render_mask_requests
from .photo_copies import file_of
from . import relight2
from .relight import shaft_uses_depth, studio_needs_depth
from .retouch import Retouch, has_retouch

SIDE = 168              # the thumbnail's longer side (the film strip and the grid ask for this size)
SOURCE_SIDE = 520       # the photo is loaded and drawn at this size: three times the thumbnail
WARP_SIDE = 420         # a straightened or perspective picture is resampled at this size (as since 2.5)
MODEL_STROKES = ('ai_remove', 'region')     # strokes that are filled in by a network (LaMa)


def shown(pixels, geometry, crop):
    """A finished frame, or a regular sample of one (every nth row and column), as the photo is shown and
    exported: through its geometry, then inside its crop. The array itself when there is neither. What a
    straightened or perspective picture leaves empty is white, as in the export."""
    return crop_pixels(apply_geometry(pixels, geometry), crop)


def view(pixels, geometry, crop, side=SIDE):
    """A finished frame as the photo is shown: through its geometry, inside its crop, at most `side` long."""
    height, width = pixels.shape[:2]
    if not geometry.plain:                          # (on a small copy: the thumbnail needs no more, the preview of a collage does)
        scale = min(1., max(WARP_SIDE, side) / max(height, width))
        pixels = apply_geometry(cv2.resize(pixels, (max(1, round(width * scale)), max(1, round(height * scale))),
                                           interpolation=cv2.INTER_AREA), geometry)
    shown = crop_pixels(pixels, crop)
    height, width = shown.shape[:2]
    scale = side / max(height, width)
    return (cv2.resize(shown, (max(1, round(width * scale)), max(1, round(height * scale))),
                       interpolation=cv2.INTER_AREA) if scale < 1 else np.ascontiguousarray(shown))


def plan(settings):
    """(settings to draw, '') when a photo's settings can be drawn in the background, else (None, why not).

    Left out of the drawing, because a 168 px picture of a 520 px frame cannot show them and they cost a
    network run each: the AI denoise (`Optics.denoise`) and the AI RAW denoise (`RawOptions.ai_denoise`).
    Not drawn at all (the plain thumbnail stays, with the badge, until the photo is opened), because the picture
    would be visibly another one without them and they need a model or an analysis of the photo: Lens Blur,
    Creative Rays, another sky, scene effects, portrait retouch (it needs the face analysis made when the photo is opened), Portrait V2,
    AI masks (also as the area of a diffusion), lights and light shafts that need the depth or the subject,
    AI spot removal and removed regions, a content guard with protected regions, and a match on parts of the
    person."""
    optics = settings.film.apply_optics(settings.optics)
    if optics.lens.active:
        return None, 'lens blur'
    if optics.rays.active:
        return None, 'creative rays'
    if optics.sky.active:
        return None, 'sky'                  # (the scene model finds where the photo's own sky is)
    if optics.scene_effects.active:
        return None, 'scene effects'        # (what is near and what is far is found by a model)
    if settings.portrait.v2.active:
        return None, 'portrait v2'
    if has_retouch(settings.portrait, ()):
        return None, 'portrait retouch'
    if any(stroke.kind in MODEL_STROKES for stroke in settings.strokes):
        return None, 'ai removal'
    if relight2.needs_subject(optics) or any(mask.is_ai for mask in render_mask_requests(optics, include_overlays=True)):
        return None, 'ai mask'
    if optics.relight or studio_needs_depth(optics) or shaft_uses_depth(optics.light_shafts):
        return None, 'depth'
    if settings.match_guard is not None and settings.match is not None and settings.match_guard.spatial:
        return None, 'content guard'
    if settings.match_regions and settings.match is not None:
        return None, 'match on parts'
    drawn = settings
    if settings.optics.denoise:
        drawn = replace(drawn, optics=replace(drawn.optics, denoise=0.))
    if settings.raw.ai_denoise:
        drawn = replace(drawn, raw=replace(drawn.raw, ai_denoise=0.))
    return drawn, ''


def _match(path, settings):
    """The match to draw: a same-scene record that no longer fits the file is refused, as in the editor."""
    record = settings.match_p1
    if record is None or record.get('status') != 'same-scene-paired':
        return settings.match
    from . import same_scene
    try:
        digest = same_scene.file_sha256(file_of(path))
    except OSError:
        digest = None
    refused = same_scene.problem(record, settings.match, file_sha=digest,
                                 decode=same_scene.decode_digest(settings.raw, settings.negative))
    return None if refused else settings.match


def render(path, settings, *, side=SIDE, source_side=SOURCE_SIDE, cancelled=lambda: False):
    """The photo at `path` with `settings`, as its thumbnail: uint16 RGB, at most `side` long. `settings` are
    the photo's own; what `plan` leaves out is left out here. Raises ValueError for settings `plan` refuses and
    CancelledError as soon as `cancelled()` is true between two steps."""
    drawn, why = plan(settings)
    if drawn is None:
        raise ValueError(f'not drawn in the background: {why}')

    def step(*_):
        if cancelled():
            raise CancelledError('background thumbnail stopped')

    step()
    photo = load_photo(path, source_side, raw_options=drawn.raw, negative=drawn.negative, progress=step)
    step()
    match = _match(path, settings)
    step()
    from . import colour_range
    from .preview import PreviewRenderer
    optics = colour_range.on_frame(drawn.optics, drawn.raw, drawn.negative, colour_range.as_shot_of(photo), path)
    colour = match, drawn.tone / 100, drawn.chroma / 100, drawn.skin / 100, drawn.grade, drawn.match_guard
    # The portrait settings are plain here (`plan`), so no analysis is asked for; what is left of them is how a healed
    # spot is filled (`method`). The renderer is the settled preview's, so the thumbnail is the picture the preview
    # would give at this size. The colour step stays on the CPU: at this size it costs nothing, and the graphics
    # device is left to the photo on screen.
    pixels = PreviewRenderer(scopes=False, gpu=False).render(
        photo.image, colour, optics, Retouch(method=drawn.portrait.method), tuple(drawn.strokes), None, drawn.film,
        frame_shape=photo.size[::-1], progress=step)[0]
    step()
    return view(pixels, drawn.geometry, drawn.crop, side)
