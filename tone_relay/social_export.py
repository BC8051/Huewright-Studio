"""The pictures made of several finished photos (3.2): a collage of two to nine, and before and after. For a worker; no Qt.

Each photo goes the way of every export, at full size and with its own edit (`exports.export_targets`), and is laid into its
place the moment it is finished. One full-size photo at a time and the sheet are in memory, never more. The edits and the photos
are only read.

These two belong to the photos that were chosen for them, not to a preset: a collage is nothing without its photos and the way
each lies in its place, and before-and-after computes every photo twice, against the rule that an export of several versions
computes it once. A border, which any photo can have, is part of a preset (`export_presets.Preset.frame`).
"""
from . import social_layout
from .batch import BatchPhoto, as_edited
from .color import Color
from .exports import Formats, Target, _delivered, export_picture, export_targets
from .failures import describe
from .imaging import Optics
from .output_finish import Sharpening
from .retouch import Retouch

WHOLE = Formats(tiff=True)              # any type that is made from the finished picture: no file is written
SCREEN = Sharpening('screen', .6)       # for photos that are reduced for a screen, as the presets for social media have it


def without_edit(photo):
    """The photo before it was edited, cut and turned as it is now: only so do the two pictures show the same. What develops a
    RAW or turns a negative stays too: without that there is no picture."""
    return BatchPhoto(photo.source, photo.preview, Color(), Optics(), Retouch(), (), None, None, photo.tone, photo.chroma, photo.protect,
                      raw=photo.raw, negative=photo.negative, crop=photo.crop, geometry=photo.geometry, lens_kept=photo.lens_kept)


def finished(photo, take, progress=lambda _s: None):
    """Give `take` the photo as an export has it, at full size. It is only read, and gone when this returns."""
    cube, state = as_edited(photo)
    outcome, = export_targets(photo.source, (Target(None, '', WHOLE, take=take),), cube, photo.optics, photo.portrait, photo.strokes,
                              photo.analysis, None, progress, state=state, light_frame=photo.preview)
    _delivered(outcome)


def collage(photos, layout, long_edge, target, progress=lambda _s: None, *, sharpening=SCREEN):
    """The files of a collage. `photos` (`batch.BatchPhoto`) in the order of `layout.cells`. A photo that cannot be computed is
    the end of it, with its name: a sheet with a hole is of no use."""
    if len(photos) != len(layout.cells):
        raise ValueError('拼圖的照片數量和格數不同。')
    sheet = social_layout.blank(*social_layout.sheet_size(layout.ratio, long_edge), layout.colour)
    places = social_layout.boxes(layout, sheet.shape[1], sheet.shape[0])
    for number, (photo, box, cell) in enumerate(zip(photos, places, layout.cells), 1):
        _one(photo, lambda image: social_layout.put(sheet, box, image, cell, sharpening=sharpening), progress,
             f'拼圖 {number}/{len(photos)} · {photo.source.name}')
    return export_picture(sheet, target, progress)


def before_after(photo, pair, long_edge, target, progress=lambda _s: None, *, marks=(None, None), sharpening=SCREEN):
    """The files of the photo before and after its edit on one sheet. `marks`: a label for each (`output_finish.Watermark`)."""
    held = {}

    def lay(which):
        def take(image):
            if not held:                        # (the size is known with the first of the two)
                size, held['places'] = social_layout.pair_plan(image.shape[1], image.shape[0], pair, long_edge)
                held['sheet'] = social_layout.blank(*size, pair.colour)
            social_layout.put(held['sheet'], held['places'][which], image, sharpening=sharpening, mark=marks[which])
        return take
    for which, (one, said) in enumerate(((without_edit(photo), '前後對照 1/2 · 修圖前'), (photo, '前後對照 2/2 · 修圖後'))):
        _one(one, lay(which), progress, said)
    return export_picture(held['sheet'], target, progress)


def _one(photo, take, progress, heading):
    try:
        finished(photo, take, lambda text: progress(f'{heading} · {text}'))
    except (OSError, ValueError, MemoryError) as error:
        raise ValueError(f'「{photo.source.name}」無法處理：{describe(error)}') from None


def shown(photo, side, *, analyse=True):
    """(the photo with its edit, whether all of it could be drawn) for the window's preview: at most `side` pixels, cut and turned.
    What the edit needs and is not there (a model that was not installed) leaves the photo as it was developed."""
    from .imaging import load_photo
    from .look_thumbnail import view
    from .preview import PreviewRenderer
    from .retouch import analyze, analyze_pose, has_retouch
    from . import colour_range
    from .imaging import as_shot_kelvin
    from .scene_effects import facing
    frame, size = photo.preview, None
    if frame is None:
        loaded = load_photo(photo.source, side if photo.crop == (0., 0., 1., 1.) else 2 * side, raw_options=photo.raw, negative=photo.negative)
        frame, size = loaded.image, loaded.size[::-1]
    pixels, whole = frame, True
    try:
        analysis = photo.analysis
        if analysis is None and analyse and has_retouch(photo.portrait, photo.strokes):
            analysis = analyze(frame)
            if photo.portrait.needs_pose:
                analysis = analyze_pose(frame, analysis)
        colour = photo.match, photo.tone, photo.chroma, photo.protect, photo.grade, photo.match_guard, photo.match_regions
        optics = colour_range.on_frame(facing(photo.optics, photo.geometry), photo.raw, photo.negative,
                                       lambda: as_shot_kelvin(photo.source, photo.raw), photo.source)
        pixels = PreviewRenderer(scopes=False, gpu=False).render(frame, colour, optics, photo.portrait,
                                                                 tuple(photo.strokes), analysis, photo.film, frame_shape=size or frame.shape[:2])[0]
    except (OSError, ValueError, MemoryError, RuntimeError):
        whole = False
    return view(pixels, photo.geometry, photo.crop, side), whole

