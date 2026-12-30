"""Bounded, cancellable processing of a collection of source photos."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
from threading import Lock
from typing import Callable

import numpy as np

from .crop import FULL as CROP_FULL
from .geometry import Geometry
from .color import Color, Match, build_cube, fit_match
from .colour_template import ForBatch
from .edit_state import EditSettings
from .exports import Formats, OUTPUT_SUFFIXES, export_photo, export_targets, photo_stem, planned_tails
from .film import Film
from .failures import describe
from .film_negative import Negative
from .imaging import Optics, RAW_EXTS, load_photo
from .lut_input import CubeLook
from .raw_engine import LEGACY, RawOptions
from .retouch import Analysis, Retouch
from .scene_match import SceneSample, sample_scene
from . import match_region, same_scene as same

@dataclass(frozen=True)
class BatchPhoto:
    source: Path
    preview: np.ndarray | None
    grade: Color
    optics: Optics
    portrait: Retouch
    strokes: tuple
    analysis: Analysis | None
    match: Match | None
    tone: float
    chroma: float
    protect: float
    match_mode: str = 'scene'
    fitted_mode: str | None = None
    film: Film = Film()
    raw: RawOptions = LEGACY
    negative: Negative = Negative()
    match_p1: dict | None = None
    match_guard: object = None
    # The photo's crop and geometry (crop.py, geometry.py): applied to the finished picture of an export.
    crop: tuple = CROP_FULL
    geometry: Geometry = Geometry()
    # The lens is not corrected for the sake of older edits (`EditSettings.lens_kept`): written into a DNG.
    lens_kept: bool = False
    # The parts of the person the match is for (match_region.py); () is the whole photo.
    match_regions: tuple = ()

@dataclass(frozen=True)
class SameSceneBatch:
    """Template for the same-scene route: references only, never a cube or another photo's record."""
    paths: tuple = ()
    images: tuple = ()
    weights: tuple | None = None
    cube_size: int = 33

    def materialise(self, size):
        frames = self.images or tuple(load_photo(path, size).image for path in self.paths)
        files = tuple(same.file_sha256(path) for path in self.paths)
        return frames, files

@dataclass(frozen=True)
class BatchReference:
    pixels: np.ndarray | CubeLook | SceneSample | ForBatch      # (ForBatch: 角色色彩範本)
    mode: str
    anchor: BatchPhoto
    tone: float
    chroma: float
    protect: float
    same_scene: SameSceneBatch | None = None
    # With parts of the person chosen on the anchor: where their colours are taken from (match_region.Reference), made
    # on the batch's worker.
    parts: Callable | None = None

@dataclass(frozen=True)
class BatchProgress:
    done: int
    text: str

@dataclass
class BatchResult:
    photo: BatchPhoto
    fit: Match | None = None
    outputs: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    match_p1: dict | None = None
    strength: tuple | None = None

def _pixels(entry, size):
    if entry.preview is not None:
        return entry.preview
    return load_photo(entry.source, size, raw_options=entry.raw, negative=entry.negative).image

def _plan_matcher(reference, size):
    match_whole = _plan_whole(reference, size)
    if (match_whole is None or reference.parts is None or not reference.anchor.match_regions
            or isinstance(reference.pixels, CubeLook)):
        return match_whole
    where = reference.parts()

    def on_parts(photo):
        found = match_region.on_photo(photo.preview, photo.portrait, photo.strokes, photo.analysis, strict=False)
        found = found.of(match_region.who(photo.match_regions))
        return match_region.fit(match_whole(photo), found, where, reference.mode)
    if reference.mode == 'aligned':         # (one calibration, from the anchor, as for the whole photo)
        match = on_parts(replace(reference.anchor, preview=_pixels(reference.anchor, size)))
        return lambda _photo: match
    return on_parts

def _plan_whole(reference, size):
    if reference is None:
        return None
    if isinstance(reference.pixels, ForBatch):
        return reference.pixels.match
    if isinstance(reference.pixels, CubeLook):
        match = Match(lut=reference.pixels)
        return lambda _photo: match
    if reference.mode == 'aligned':
        # The currently selected original is the paired calibration image.
        match = fit_match(_pixels(reference.anchor, size), reference.pixels, 'aligned')
        return lambda _photo: match
    if reference.mode == 'scene':
        statistics = (reference.pixels if isinstance(reference.pixels, SceneSample) else sample_scene(reference.pixels))
        return lambda photo: fit_match(_pixels(photo, size), statistics, 'scene')
    return lambda photo: fit_match(_pixels(photo, size), reference.pixels, 'distribution')

def _claim_stem(photo, suffix, reserved, tails=OUTPUT_SUFFIXES):
    base = photo_stem(photo.source, suffix)
    name = base
    serial = 2
    while any((name + tail).casefold() in reserved for tail in tails):
        count = f'_{serial:02d}'
        name = base[:len(base) - len(count) if len(base.encode('utf-8')) > 190 or len(base) > 96 - len(count) else len(base)] + count
        serial += 1
    reserved.update((name + tail).casefold() for tail in tails)
    return name

def _why(error, folder):
    """Why an export failed. Once the output folder is gone (deleted, its disk pulled out) the error names the file
    that was to be written, as if that were missing."""
    if isinstance(error, (OSError, ValueError)) and not os.path.isdir(folder):
        return f'找不到輸出資料夾「{Path(folder).name}」。它可能已被移動或刪除，或所在的磁碟沒有連接。'
    return describe(error)


def as_edited(photo):
    """(the colours as a cube, the settings) a photo is exported with when nothing but its own edit is asked for."""
    cube = build_cube(photo.match, photo.tone, photo.chroma, photo.protect, photo.grade, film=photo.film)
    return cube, EditSettings(photo.grade, photo.optics, photo.portrait, photo.strokes, photo.match, round(photo.tone * 100),
                              round(photo.chroma * 100), round(photo.protect * 100), photo.match_mode, photo.fitted_mode, photo.film,
                              photo.raw, photo.negative, photo.match_p1, photo.match_guard, photo.crop, photo.geometry, photo.lens_kept,
                              photo.match_regions)


def export_groups(photo, result, folder, stem, formats, cube, adobe_path, progress, state, *, render_workers=1,
                  developed=None, targets=()):
    """`targets` (`exports.Target`): the versions of this photo, in place of the one that `folder`, `stem` and `formats` say. They
    come from one computed picture; one that fails is named in `result.problems` and holds up none of the others."""
    if targets:
        for outcome in export_targets(photo.source, targets, cube, photo.optics, photo.portrait, photo.strokes, photo.analysis,
                                      adobe_path, progress, state=state, render_workers=render_workers, developed=developed,
                                      light_frame=photo.preview):
            result.outputs.extend(outcome.outputs)
            if outcome.error is not None:
                result.problems.append(f'版本「{outcome.target.name}」· {_why(outcome.error, outcome.target.destination)}')
        return
    suffix = photo.source.suffix.lower()
    if formats.raw_dng and suffix in RAW_EXTS:
        try:
            result.outputs.extend(export_photo(
                photo.source, folder, stem,
                Formats(raw_dng=True, embed_original=formats.embed_original),
                cube, adobe_path=adobe_path, progress=progress, state=state,
            ))
        except Exception as error:
            result.problems.append(f'保留 RAW 的 DNG · {_why(error, folder)}')

    rendered = replace(formats, raw_dng=False, embed_original=False)
    if rendered.any_output:
        try:
            result.outputs.extend(export_photo(
                photo.source, folder, stem,
                rendered,
                cube, photo.optics, photo.portrait, photo.strokes, photo.analysis,
                adobe_path, progress, state=state, render_workers=render_workers, developed=developed,
                light_frame=photo.preview,
            ))
        except Exception as error:
            result.problems.append(f'顯影匯出 · {_why(error, folder)}')

    if not result.outputs and not result.problems:
        result.problems.append('此來源適合匯出線性 DNG 或 TIFF。')

def process_batch(photos, reference=None, *, destination=None, suffix='_Huewright',
                  formats=None, adobe_path=None, preview_side=1560,
                  progress=lambda _event: None, cancelled=lambda: False, workers=1, keep_matched=False, names=None):
    """`keep_matched`: a photo that has a match of its own keeps it, with its strengths; the reference is for the
    others (a batch export; until 2.8 it overwrote matches tuned photo by photo). `names` (`export_presets.VersionNames`): the
    versions every photo is exported in, in place of `suffix` and `formats`; `destination` is the window's folder then."""
    if cancelled():
        return []
    matcher = _plan_matcher(reference, preview_side)
    precise = None
    if reference is not None and reference.same_scene is not None:
        precise = (*reference.same_scene.materialise(preview_side), reference.same_scene)
    folder = Path(destination).resolve() if destination is not None else None
    if folder is not None and (formats is None and names is None or not folder.is_dir()):
        raise ValueError('請選擇匯出格式與已存在的資料夾。')
    reserved = {item.name.casefold() for item in folder.iterdir()} if folder is not None and names is None else set()

    photos = tuple(photos)
    results = {}
    progress_lock = Lock()
    completed = 0

    def process_one(index, photo, stem, targets):
        heading = f'{index}/{len(photos)} · {photo.source.name}'
        def report(text):
            with progress_lock:
                progress(BatchProgress(completed, f'{heading}\n{text}'))
        own = keep_matched and (photo.match is not None or photo.match_p1 is not None)
        ref, match_photo, pair = (None, None, None) if own else (reference, matcher, precise)
        report('分析參考色調…' if match_photo else '準備匯出照片…')
        result = BatchResult(photo)
        try:
            regions = photo.match_regions if ref is None else match_region.for_photo(ref.anchor.match_regions, photo.match_regions)
            if regions and photo.preview is None:
                photo = replace(photo, preview=_pixels(photo, preview_side))     # (one frame: the parts are found on it once)
            record, cleared = photo.match_p1, False
            if pair is not None:
                # Each photo is registered and fitted from its own original.
                frames, files, spec = pair
                pixels = _pixels(photo, preview_side)
                route = same.analyse(pixels, frames, spec.weights, spec.cube_size, files=files, cancelled=cancelled)
                record = same.record(route, pixels, same.decode_digest(photo.raw, photo.negative),
                                     same.file_sha256(photo.source))
                result.match_p1 = record
                if route.status == 'same-scene-paired':
                    fit, result.strength = same.make_match(route), (1., 1., 0.)
                elif route.status == 'identity':
                    fit, cleared = None, True
                else:
                    fit = match_photo(photo) if match_photo is not None else None
            else:
                fit = match_photo(photo) if match_photo is not None else None
                if fit is not None:
                    record = None
                    if isinstance(ref.pixels, ForBatch):
                        regions = ref.pixels.regions_of(photo)
            settings = ref if ref is not None else photo
            tone, chroma, protect = result.strength or (settings.tone, settings.chroma, settings.protect)
            refitted = fit is not None or cleared
            applied = fit if refitted else photo.match
            cube = None
            if refitted or folder is not None:
                cube = build_cube(applied, tone, chroma, protect, photo.grade, film=photo.film)
            result.fit = fit
            # The content guard is a template setting: refitted photos take the anchor's.
            guard = (ref.anchor.match_guard if fit is not None and ref is not None
                     else photo.match_guard)
            if not refitted:
                regions = photo.match_regions
            if folder is not None:
                mode = ref.mode if refitted else photo.match_mode
                state = EditSettings(photo.grade, photo.optics, photo.portrait, photo.strokes,
                                     applied, round(tone*100), round(chroma*100), round(protect*100),
                                     mode, mode if refitted else photo.fitted_mode, photo.film,
                                     photo.raw, photo.negative, record, guard, photo.crop, photo.geometry,
                                     photo.lens_kept, regions)
                export_groups(photo, result, folder, stem, formats, cube, adobe_path, report, state, targets=targets)
        except Exception as error:
            result.problems.append(describe(error))
        return result

    def finish(index, result):
        nonlocal completed
        results[index] = result
        with progress_lock:
            completed += 1
            progress(BatchProgress(completed, f'{completed}/{len(photos)} · {result.photo.source.name}'))

    queue = iter(enumerate(photos, start=1))

    def next_photo():
        if cancelled():
            return None
        item = next(queue, None)
        if item is None:
            return None
        index, photo = item
        # The endings this export writes, as the dialog for one photo looks (free_stem): with every ending there is,
        # a TIFF or PNG exported as "scan.jpg" into its own folder was named "scan_02.jpg" for the file it came from.
        if names is not None:
            return index, photo, None, names.targets(photo.source, index - 1)
        stem = _claim_stem(photo, suffix, reserved, planned_tails(formats)) if folder is not None else None
        return index, photo, stem, ()

    workers = max(1, min(int(workers), 4, len(photos)))
    if workers == 1:
        while (item := next_photo()) is not None:
            finish(item[0], process_one(*item))
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            active = {}

            def submit():
                item = next_photo()
                if item is not None:
                    active[executor.submit(process_one, *item)] = item[0]

            for _ in range(workers):
                submit()
            while active:
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    finish(active.pop(future), future.result())
                for _ in done:
                    submit()
    return [results[index] for index in sorted(results)]
