"""Portable photo adjustments and the local folder editor's catalog."""
from hashlib import sha1
from base64 import b64decode, b64encode
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, timedelta
from dataclasses import asdict, dataclass, fields, replace
from functools import cache
import json
import math
import os
from pathlib import Path
import sqlite3
from threading import Lock, local
from time import monotonic, sleep, time, time_ns
from unicodedata import normalize
import zlib

import numpy as np

from . import (albums, camera_updates, cameras, colour_mist, denoise_order, eye_look, frame_change, glow2, lens_checked, lens_curves, mask_grade, one_person,
               open_rules, photo_copies, photo_prints, snapshots)
from . import colour_range, object_select, people_select
from .ai_masks import AI_MASK_LABELS, SCENE_KINDS
from .color import Color, GradeWheel, Match, PointColor
from .crop import FULL as CROP_FULL, valid as valid_crop
from .geometry import Geometry, decode as decode_geometry, encode as encode_geometry
from .curves import Curves, Levels
from .film import BUILTINS, Film, FilmPreset
from .film_negative import NEGATIVE_MODES, Negative
from .imaging import (BRUSH_STROKES, FULL_NAME_XMP, MASK_GRADES, MASK_OPERATIONS, MASK_PART_MODES, MASK_SHAPES, RAW_EXTS, LightMask, MaskPart,
                      Optics)
from .lut_input import CubeLook
from .optical_diffusion import DIFFUSION_MODES
from .lens_blur import decode_lens
from .creative_rays import decode_rays
from .portrait_v2.studio import decode as decode_v2
from .raw_engine import COLOUR_FIELDS, LEGACY, LENS_CORRECTIONS, LOOKS, RAW_METHODS, RawOptions
from .reshape import Reshape
from .sky import decode as decode_sky, encode as encode_sky
from .scene_effects import decode as decode_effects, encode as encode_effects
from .relight import RELIGHT_LIMITS, _bounded, decode_studio_lighting
from .retouch import EYE_LOOK, METHOD as RETOUCH_METHOD, Retouch, Stroke, needs_method
from .removal import decode_selection
from .same_scene import decode_digest, load_record
from .content_guard import ContentGuard, decode as decode_guard, encode as encode_guard
from .match_region import PARTS as MATCH_PARTS, PartFit, clean as clean_regions, who as who_of
from .scene_match import SceneStyle

MAX_STATE = 12 * 1024 * 1024
MODES = ('scene', 'distribution', 'aligned')


@dataclass(frozen=True, eq=False)
class EditSettings:
    grade: Color = Color()
    optics: Optics = Optics()
    portrait: Retouch = Retouch()
    strokes: tuple[Stroke, ...] = ()
    match: Match | None = None
    tone: int = 65
    chroma: int = 85
    skin: int = 40
    match_mode: str = 'scene'
    fitted_mode: str | None = None
    film: Film = Film()
    raw: RawOptions = LEGACY
    negative: Negative = Negative()
    # Same-scene precise match evidence (tonerelay.colormatch.p1/1). The cube lives in match.lut.
    match_p1: dict | None = None
    # Optional content-preserving soft style mode (P2). None = off.
    match_guard: ContentGuard | None = None
    # 2.5: the crop, (left, top, right, bottom) as fractions of the frame (crop.py). A window on the finished
    # picture: nothing else in the settings is measured from it.
    crop: tuple = CROP_FULL
    # 2.5: turns, mirror, straighten and the Geometry sliders (geometry.py): one transform of the finished
    # picture, applied before the crop. Like the crop, nothing else in the settings is measured from it.
    geometry: Geometry = Geometry()
    # 3.1: the lens correction is off because the photo was edited before there was one for its file
    # (frame_change.keep_lens), not because anybody chose that: the window says so, and pasting these settings onto
    # another photo does not switch that photo's correction off (copy_settings.chosen).
    lens_kept: bool = False
    # 3.3: the parts of the person the reference match is for (match_region.PARTS); () is the whole photo.
    match_regions: tuple[str, ...] = ()

    @classmethod
    def from_edit(cls, photo):
        return cls(**{item.name: getattr(photo, item.name) for item in fields(cls)})

    def changes(self):
        return {item.name: getattr(self, item.name) for item in fields(self)}

    def says_the_same(self, other):
        """Whether two sets of settings are the same once stored and read (the class compares by identity: a match
        carries tables; and a record that was read has 0 where a new one has 0.0, so each goes through a reading
        first)."""
        def stored(state):
            return encode_state(decode_state(encode_state(state)), frame=False)
        return other is not None and stored(self) == stored(other)


def _pack_table(array):
    if array is None:
        return None
    dtype = '<f4' if array.dtype.itemsize <= 4 else '<f8'
    value = np.ascontiguousarray(array, dtype=dtype)
    return (value.shape, dtype, b64encode(value).decode('ascii'))


def _load_table(data):
    if data is None:
        return None
    dimensions, dtype, payload = data
    if (dtype not in ('<f4', '<f8') or not 1 <= len(dimensions) <= 4
            or any(type(n) is not int or not 1 <= n <= 800 for n in dimensions)
            or math.prod(dimensions) > 3 * 64**3):
        raise ValueError('不支援的色表大小。')
    binary = b64decode(payload, validate=True)
    array = np.frombuffer(binary, dtype=dtype).reshape(dimensions)
    if not np.isfinite(array).all():
        raise ValueError('無效的色表。')
    return array


def _pack_match(match, regions=()):
    """`regions`: the parts it is used for. Without any, its fits for parts are left out: the record of a photo matched
    as a whole is the one of earlier versions, also when parts had been tried on it."""
    if match is None:
        return None
    result = {name: _pack_table(getattr(match, name)) for name in ('luminance', 'chroma', 'coefficients')}
    if match.support:
        result['support'] = tuple(_pack_table(item) for item in match.support)
    if match.scene:
        scene = match.scene
        result['scene'] = {name: _pack_table(getattr(scene, name))
                           for name in ('gains', 'hue_adjustments', 'light_x', 'light_y')}
        result['scene']['confidence'] = scene.confidence
        result['scene']['chroma_falloff'] = scene.chroma_falloff
    if match.lut:
        lut = match.lut
        result['lut'] = {'name': lut.name, **{name: _pack_table(getattr(lut, name))
                                             for name in ('table', 'low', 'high')}}
    if regions and match.parts is not None:
        result['parts'] = [{'part': fit.part, 'match': _pack_match(fit.match), 'shown': fit.shown} for fit in match.parts]
    return result


def _load_parts(data):
    """The fits for parts of the person. Unreadable ones are as if they had not been made: the parts then get the match of
    the whole photo."""
    if not isinstance(data, list):
        return None
    try:
        fits = {item['part']: PartFit(item['part'], _load_fit(item['match']), item['shown'] is True)
                for item in data[:len(MATCH_PARTS)] if item['part'] in MATCH_PARTS and item['match'] is not None}
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    return tuple(fits.values())


def _load_match(data):
    if data is None:
        return None
    match = _load_fit(data)
    return replace(match, parts=_load_parts(data['parts'])) if 'parts' in data else match


def _load_fit(data):
    if 'lut' in data:
        return Match(lut=_load_cube(data['lut']))
    if 'scene' in data:
        item = data['scene']
        gains, hue, x, y = (_load_table(item[k]) for k in ('gains', 'hue_adjustments', 'light_x', 'light_y'))
        if (gains.shape != (6, 3) or hue.shape != (8, 2) or x.ndim != 1
                or x.shape != y.shape or not np.all(np.diff(x) > 0)):
            raise ValueError('無效的跨場景記錄。')
        return Match(scene=SceneStyle(gains, hue, x, y, _number(item['confidence'], 0, 1),
                                      _number(item.get('chroma_falloff', .68), 0, 1)))
    if data.get('coefficients') is not None:
        coeff = _load_table(data['coefficients'])
        support = tuple(_load_table(item) for item in data['support'])
        if coeff.shape != (10, 3) or len(support) != 2 or any(item.shape != (3,) for item in support):
            raise ValueError('無效的像素對應記錄。')
        return Match(coefficients=coeff, support=support)
    luma = _load_table(data['luminance'])
    chroma = _load_table(data['chroma'])
    if luma.ndim != 2 or luma.shape[0] != 2 or chroma.ndim != 2 or chroma.shape[1] != 9:
        raise ValueError('無效的色彩分佈記錄。')
    return Match(luminance=luma, chroma=chroma)


def _load_cube(item):
    table, low, high = (_load_table(item[name]) for name in ('table', 'low', 'high'))
    n = len(table)
    if not (2 <= n <= 64 and table.shape == (n, n, n, 3)
            and low.shape == high.shape == (3,) and (high > low).all()):
        raise ValueError('無效的 LUT 結構。')
    return CubeLook(str(item['name'])[:255], table, low, high)


def _pack_film(film):
    preset = film.preset
    if preset is None:
        return None
    result = {item.name: getattr(film, item.name) for item in fields(Film) if item.name != 'preset'}
    result['key'] = preset.key
    if preset.key not in BUILTINS:
        look = preset.look
        result.update(title=preset.title, credit=preset.credit,
                      look={'name': look.name, **{key: _pack_table(getattr(look, key))
                                                for key in ('table', 'low', 'high')}})
    return result


def _load_film(data):
    if not data:
        return Film()
    key = data['key']
    preset = BUILTINS.get(key)
    if preset is None:
        if 'look' not in data:
            return Film()
        preset = FilmPreset(str(key)[:80], str(data['title'])[:128], '自訂',
                            str(data['credit'])[:128], look=_load_cube(data['look']))
    values = _fields(Film, data, ('preset', 'paper'),
                     {**dict.fromkeys(('amount', 'grain', 'grain_size', 'halation', 'vignette'), (0., 1.)),
                      'exposure': (-2., 2.)})
    paper = data.get('paper', 'stock')
    return Film(preset, paper=paper if paper in preset.papers else 'stock', **values)


def _number(value, minimum=-1., maximum=1.):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('無效的調整數值。')
    return min(maximum, max(minimum, number))


def _fields(kind, data, exclude=(), limits=None):
    limits = limits or {}
    return {item.name: _number(data[item.name], *limits.get(item.name, (-1., 1.))) for item in fields(kind)
            if item.name not in exclude and item.name in data}


def _pair(value):
    x, y = value
    return _number(x, 0, 1), _number(y, 0, 1)


def _reach(value):
    """A point of a gradient: its handles may lie outside the frame (2.8; _pair until then)."""
    x, y = value
    return _number(x, -1, 2), _number(y, -1, 2)


def _strokes(value):
    """The strokes of a brush: ((radius, erase, ((x, y), ...)), ...)."""
    strokes = []
    for radius, erase, points in list(value or ())[-BRUSH_STROKES:]:
        points = tuple(_reach(point) for point in list(points)[:4000])
        if points:
            strokes.append((_number(radius, .0005, .5), bool(erase), points))
    return tuple(strokes)


def _mask_kind(kind):
    """The kind of a mask or of a mask's part as this version knows it, or None. 3.3: one person's (`people_select.py`)."""
    if not isinstance(kind, str):       # (a damaged record: a list or a table there ended the reading of the whole photo)
        return None
    if kind in MASK_SHAPES or dict.__contains__(AI_MASK_LABELS, kind):
        return kind
    return people_select.clean(kind) or colour_range.clean(kind) or object_select.clean(kind)


def _mask_parts(value):
    return tuple(MaskPart(_mask_kind(p['kind']), p['mode'] if p.get('mode') in MASK_PART_MODES else 'add',
                          _reach(p.get('start', (.5, .5))), _reach(p.get('end', (.75, .5))),
                          _number(p.get('feather', .5), 0, 1), bool(p.get('inverted')), _strokes(p.get('strokes')),
                          _bounded(p.get('angle'), 0., (-180., 180.)))
                 for p in list(value or ())[:16] if isinstance(p, dict) and _mask_kind(p.get('kind')))


# What a mask got in 3.3, as a record would have it at its default.
MASK_ADDED = {**dict.fromkeys(mask_grade.DETAILS, 0.), 'wheels': tuple(asdict(wheel) for wheel in mask_grade.WHEELS)}


# And with the mask page of 3.3 (mask_page.py): its name, the eye, 總量, 白色 and 黑色, the whole of it turned round.
MASK_PAGE_ADDED = dict(name='', hidden=False, amount=1., whites=0., blacks=0., flipped=False, hue=0., angle=0., number=0)
MASK_ADDED.update(MASK_PAGE_ADDED)


def _mask_page_added(data):
    name, number = data.get('name'), data.get('number')
    number = number if type(number) is int and 0 < number <= 9999 else 0        # (mask_numbers.py: 0 is "its place")
    return dict(number=number, name=name[:60] if isinstance(name, str) else '', hidden=data.get('hidden') is True,
                flipped=data.get('flipped') is True, amount=_bounded(data.get('amount'), 1., (0., 2.)),
                whites=_bounded(data.get('whites'), 0., (-1., 1.)), blacks=_bounded(data.get('blacks'), 0., (-1., 1.)),
                hue=_bounded(data.get('hue'), 0., (-1.8, 1.8)), angle=_bounded(data.get('angle'), 0., (-180., 180.)))


def _mask_added(data):
    """Those settings of a stored mask; the default for one that is not there or makes no sense."""
    wheels, limits = data.get('wheels'), {'hue': (0., 359.), 'saturation': (-1., 1.), 'luminance': (-1., 1.)}
    if isinstance(wheels, list) and len(wheels) == 4 and all(isinstance(wheel, dict) for wheel in wheels):
        wheels = tuple(GradeWheel(**{key: _bounded(wheel.get(key), 0., limit) for key, limit in limits.items()})
                       for wheel in wheels)
    else:
        wheels = mask_grade.WHEELS
    return dict(wheels=wheels, **{key: _bounded(data.get(key), 0., (-1., 1.)) for key in mask_grade.DETAILS},
                **_mask_page_added(data))


def _load_grade(data):
    default = Color()
    special = ('hsl', 'curves', 'levels', 'wheels', 'points', 'neutral_balance')
    values = _fields(Color, data, special, {'exposure': (-5., 5.), 'blending': (0., 1.)})
    curves = {}
    for item in fields(Curves):
        if item.name in data.get('curves', {}):
            points = tuple(_pair(p) for p in data['curves'][item.name])
            if (2 <= len(points) <= 32
                    and all(q[0] > p[0] for p, q in zip(points, points[1:]))):
                curves[item.name] = points
    hsl = tuple(tuple(_number(v) for v in group) for group in data.get('hsl', default.hsl))
    balance = tuple(_number(v, .25, 4.) for v in data.get('neutral_balance', default.neutral_balance))
    levels = tuple(Levels(**_fields(Levels, item, limits={'gamma': (.1, 3.5), 'white': (.01, 1.)}))
                   for item in data.get('levels', ()))
    wheels = tuple(GradeWheel(**_fields(GradeWheel, item, limits={'hue': (0., 359.)}))
                   for item in data.get('wheels', ()))
    points = []
    for point in data.get('points', ())[:8]:
        numbers = _fields(PointColor, point, ('swatch',),
                          {'hue': (0., 360.), 'hue_range': (1., 180.), 'hue_shift': (-180., 180.),
                           'chroma_range': (.01, 1.), 'luminance_range': (.01, 1.)})
        swatch = tuple(round(_number(v, 0, 255)) for v in point['swatch'])
        if len(swatch) == 3:
            points.append(PointColor(**numbers, swatch=swatch))
    return Color(**values, curves=Curves(**curves),
                 neutral_balance=balance if len(balance) == 3 else default.neutral_balance,
                 hsl=hsl if len(hsl) == 8 and all(len(row) == 3 for row in hsl) else default.hsl,
                 levels=levels if len(levels) == 5 and all(x.white > x.black for x in levels) else default.levels,
                 wheels=wheels if len(wheels) == 4 else default.wheels, points=tuple(points))


# Feature levels this build understands, written into an edit only when it uses something newer than 2.4.0,
# so edits that do not are encoded exactly as before. 2.4.0 ignores the key (it cannot be changed any more);
# later builds read it and tell the user when an edit came from a newer Huewright.
# lens 2: auto_focus / falloff / subject_select / grain (2.4.1 development)
# masks 2: a mask of brush strokes, and masks with components added, subtracted or intersected (2.8)
# masks 3: 紋理, 清晰度 and 色彩分級 of a mask (mask_grade.py); an earlier build leaves them out
# masks 4: a mask that is hidden or turned round as a whole, its 總量, 白色, 黑色 and 色相 (mask_page.py); an earlier build
#   shows a hidden mask, and leaves the others out (a name alone needs no level: nothing is drawn by it)
# portrait 2: retouched with the corrected steps (`Retouch.method`); an earlier build shows its own
# lighting 2: the lamps of version 2 (relight2.py)
# eye_veins 1: 眼白血絲 (eye_veins.py); an earlier build leaves them
# face_form 1: 臉部立體 (face_form.py); an earlier build leaves it out
# eye_look 1: 眼影, 眼線, 睫毛, 虹膜顏色 (eye_look.py); an earlier build leaves them out
# look 2: the RAW look 'adaptive' (adaptive_tone.py); an earlier build shows 'standard'
# glow 2: glow, halation, bloom and black mist of version 2 (glow2.py); an earlier build shows its own
# selections 2: AI selections found before the noise reduction (denoise_order.py); an earlier build finds them after it in the file
# lens_manual 1: the manual vignetting of the loaded frame (lens_manual.py); an earlier build leaves it out
# lens_profile 1: lens numbers that are not the file's (lens_sources.py); an earlier build does not correct the lens then
# camera_colours 1: colours from a downloaded data file (camera_updates.py); an earlier build has those it knows
# match 2: a reference match on parts of the person (match_region.py); an earlier build lays it on the whole photo
# colour_mist 1: 藍柔, 橘柔 and 綠柔 (colour_mist.py); an earlier build draws 黑柔擴散 of the same strength
# people 1: settings of single persons, or a match on one person (one_person.py); an earlier build leaves them out, and lays
#   that match on everybody
FEATURES = {'lens': 2, 'masks': 4, 'portrait': RETOUCH_METHOD, 'lighting': 2, 'look': 2, 'glow': glow2.VERSION, 'match': 2,
            'eye_veins': 1, 'selections': denoise_order.VERSION, 'lens_manual': 1, 'lens_profile': 1, 'camera_colours': 1,
            'people': 1, 'face_form': 1, 'sky': 1, 'scene_effects': 1, 'eye_look': 1, 'colour_mist': 1}


def feature_levels(state):
    lens = state.optics.lens
    newer = (getattr(lens, 'auto_focus', 1) != 1 or getattr(lens, 'falloff', 1) != 1
             or getattr(lens, 'subject_select', 1) != 1 or getattr(lens, 'grain', 1) != 1)
    levels = {'lens': 2} if newer else {}
    if any(mask.parts or mask.kind == 'brush' or set(mask.ai_kinds) & set(SCENE_KINDS[1:]) for mask in state.optics.masks):
        levels['masks'] = 2
    if any(mask.texture or mask.clarity or mask_grade.graded(mask) for mask in state.optics.masks):
        levels['masks'] = 3
    if any(mask.hidden or mask.flipped or mask.amount != 1. or mask.whites or mask.blacks or mask.hue
           or any(shape.kind == 'radial' and shape.angle for shape in (mask, *mask.parts)) for mask in state.optics.masks):
        levels['masks'] = 4
    if any(people_select.is_kind(kind) or colour_range.is_kind(kind) or object_select.is_kind(kind) for mask in state.optics.masks for kind in mask.ai_kinds):
        levels['masks'] = 4             # 3.3: a selection of one person or of a colour; an earlier version leaves such a mask out
    if state.portrait.method > 1 and needs_method(state.portrait, state.strokes):
        levels['portrait'] = state.portrait.method
    if state.optics.light_model != 1:
        levels['lighting'] = 2
    if state.raw.look == 'adaptive':
        levels['look'] = 2
    if state.optics.glow_model != 1 and glow2.differs(state.optics, state.film):
        levels['glow'] = glow2.VERSION
    if state.optics.denoise_order != 1 and denoise_order.mixes(state.optics):
        levels['selections'] = denoise_order.VERSION
    if state.match is not None and state.match_regions:
        levels['match'] = 2
    if state.portrait.eye_veins:
        levels['eye_veins'] = 1
    if state.raw.vignetting:
        levels['lens_manual'] = 1
    if state.raw.lens_profile not in ('', 'file'):
        levels['lens_profile'] = 1
    if state.raw.camera_colours:
        levels['camera_colours'] = 1
    if state.optics.sky.active:
        levels['sky'] = 1
    if state.optics.scene_effects.active:
        levels['scene_effects'] = 1
    if colour_mist.active(state.optics):
        levels['colour_mist'] = 1
    if state.portrait.face_form:
        levels['face_form'] = 1
    if eye_look.used(state.portrait):
        levels['eye_look'] = 1
    if one_person.places(state.portrait) or state.match is not None and who_of(state.match_regions) is not None:
        levels['people'] = 1
    return levels


def newer_features(data):
    """Features in decoded settings that this build does not know, e.g. {'lens': 3}."""
    features = data.get('features', {}) if isinstance(data, dict) else {}
    if not isinstance(features, dict):
        return {}
    newer = {k: v for k, v in features.items() if isinstance(v, int) and v > FEATURES.get(k, 0)}
    if isinstance(data, dict) and _made(data) > frame_change.VERSION:
        # Made on a frame of a later version, whose marks this one does not know: written again here it would pass
        # for one of this version (`frame_change.keep_lens`).
        newer['frame'] = _made(data)
    return newer


def digest_as_read(raw, negative):
    """`same_scene.decode_digest` of develop settings as they are after they were stored and read. Numbers at the end
    of their range come back as integers, and the digest is taken from their text: a match made after a change of
    the develop settings was refused as soon as the program was started again (until 3.0.1)."""
    state = decode_state(encode_state(EditSettings(raw=raw, negative=negative)))
    return decode_digest(state.raw, state.negative)


def _pack_portrait(portrait, strokes):
    """A record names the retouching method only where the picture depends on it and it is not the first one: a
    photo of an earlier version, and one without retouching, are encoded exactly as before."""
    packed = asdict(portrait)
    if portrait.method <= 1 or not needs_method(portrait, strokes):
        del packed['method']
    for name in ('eye_veins', 'face_form'):
        if not getattr(portrait, name):
            del packed[name]
    for name, default in EYE_LOOK.items():
        if getattr(portrait, name) == default:
            del packed[name]
    for holder in (packed, packed['shape'], packed['v2']):
        if not holder['people']:
            del holder['people']
    return packed


def _load_method(portrait, retouch, strokes):
    """The method of a stored retouch. A record that names none was made with the first one."""
    method = portrait.get('method')
    if isinstance(method, int) and not isinstance(method, bool) and method >= 1:
        return replace(retouch, method=min(method, RETOUCH_METHOD))
    return replace(retouch, method=1) if needs_method(retouch, strokes) else retouch


def _pack_raw(raw):
    packed = asdict(raw)
    if raw.adaptive == RawOptions().adaptive:       # (left out at its default, for the same reason as in `_pack_optics`)
        del packed['adaptive']
    if raw.lens_known == lens_checked.NOW:
        del packed['lens_known']
    if not raw.vignetting:
        del packed['vignetting'], packed['vignetting_midpoint']
    for name in ('lens_profile', 'lens_numbers', 'lens_settled', *COLOUR_FIELDS):
        if not packed[name] or name == 'lens_settled':
            del packed[name]
    return packed


def _pack_optics(optics):
    data = asdict(optics)
    # (left out at their defaults: records, and the names of kept thumbnails taken from them, stay as they were)
    for name in ('light_model', 'light_ambient', 'glow_model', 'denoise_order', 'diffusion_ring'):
        if data[name] == getattr(Optics(), name):
            del data[name]
    if optics.sky.active:
        data['sky'] = encode_sky(optics.sky)
    else:
        del data['sky']
    if optics.scene_effects.active:
        data['scene_effects'] = encode_effects(optics.scene_effects)
    else:
        del data['scene_effects']
    for mask in data['masks']:
        for name in MASK_ADDED:
            if mask[name] == MASK_ADDED[name]:
                del mask[name]
        for part in mask['parts']:
            if not part['angle']:
                del part['angle']
    return data


def encode_state(state, frame=True, path=None):
    """`frame`: with the marks of a stored record: by what version it was made (`frame_change`), and that the lens
    correction is off for the sake of the edits. Without them it says how the photo looks, no more. `path`: the photo a stored
    record is for; its ending decides about the first mark (`frame_change.version_for`)."""
    settings = state.changes()
    del settings['lens_kept']
    if not state.match_regions:         # (left out at its default, for the same reason as in `_pack_optics`)
        del settings['match_regions']
    settings.update(grade=asdict(state.grade), optics=_pack_optics(state.optics),
                    portrait=_pack_portrait(state.portrait, state.strokes),
                    strokes=[asdict(s) for s in state.strokes], match=_pack_match(state.match, state.match_regions),
                    film=_pack_film(state.film), raw=_pack_raw(state.raw), negative=asdict(state.negative),
                    match_guard=encode_guard(state.match_guard), geometry=encode_geometry(state.geometry))
    if state.match_p1 is not None and state.match_p1.get('decode') == decode_digest(state.raw, state.negative):
        # A same-scene match that holds now is stored so that it holds when it is read.
        settings['match_p1'] = {**state.match_p1, 'decode': digest_as_read(state.raw, state.negative)}
    levels = feature_levels(state)
    if levels:
        settings['features'] = levels
    if frame:
        settings['frame'] = frame_change.version_for(path)
        if state.lens_kept and state.raw.lens_correction == 'off':
            settings['lens_kept'] = True
        if path is not None and frame_change.lens_is_open(state, path):
            settings['lens_open'] = True
    payload = json.dumps({'version': 1, 'settings': settings}, separators=(',', ':'),
                         allow_nan=False, default=lambda value: value.item())
    return zlib.compress(payload.encode('utf-8'), 3)


def look_digest(state, path=None):
    """A name for exactly these settings (the thumbnail of an edited photo is kept under it). It is taken from
    the settings as the catalog gives them back (limits applied, numbers as it reads them), so the next session
    finds the same name for what this one saved. `path`: the photo, whose camera may be developed in other colours
    than before 3.0.1 (`cameras.renewed`); the name of every other photo's stays what it was.

    3.1 corrects the lens of files it was not corrected for (`frame_change.lens_corrected`): the pictures kept of
    those show none, whatever the settings said. They stay the pictures of the photo without a correction."""
    colours = camera_updates.named(path, state.raw) if path is not None else ''
    state = decode_state(encode_state(state))
    lens = ''
    if path is not None and frame_change.lens_corrected(path):
        if state.raw.lens_correction == 'off':
            state = frame_change.with_lens(state, 'embedded')
        else:
            lens = 'lens 3.2' if frame_change.lens_corrected(path, 2) else 'lens 3.1'
    name = encode_state(state, frame=False) + lens.encode('ascii')
    return sha1(name + (cameras.renewed(path) + colours).encode('utf-8') if path is not None else name).hexdigest()


def _decode_kelvin(value):
    k = round(_number(value, 0, 25000))
    return k if 1667 <= k <= 25000 else 0


def _settings_of(encoded):
    """The settings in a stored record, as they were written."""
    unpacker = zlib.decompressobj()
    payload = unpacker.decompress(encoded, MAX_STATE)
    if not unpacker.eof or unpacker.unused_data or unpacker.unconsumed_tail:
        raise ValueError('Huewright 設定大小超出範圍。')
    raw = json.loads(payload)
    if raw.get('version') != 1:
        raise ValueError('這個 Huewright 設定版本不受支援。')
    return raw['settings']


def _garbled(encoded):
    """Whether the bytes of a stored record are damaged: not one that this version cannot read because it is newer."""
    try:
        json.loads(zlib.decompress(encoded))
    except (zlib.error, ValueError, TypeError):
        return True
    return False


def _made(data):
    """What `frame` says in a record (`frame_change.VERSION`); 0 for one from 3.0.0 or earlier."""
    made = data.get('frame')
    return made if type(made) is int else int(bool(made))


def made_by(encoded):
    """What `frame` says in a stored record (`frame_change.keep_lens`)."""
    return _made(_settings_of(encoded))


def decode_state(encoded, notes=None, path=None):
    """notes, when given, collects features this build does not understand (see FEATURES). `path`: the photo the
    record is for; what a version before 3.0.1 placed on a frame that has since lost its empty margin is then taken
    to where it belongs (`frame_change.carry_over`), and an edited photo of an earlier version keeps its picture where
    the lens is corrected since (`frame_change.keep_lens`)."""
    data = _settings_of(encoded)
    if notes is not None:
        notes.update(newer_features(data))
    optics = data.get('optics', {})
    masks = tuple(LightMask(_mask_kind(m['kind']), _reach(m['start']), _reach(m['end']), _number(m['exposure'], -4, 4),
                            _number(m['feather'], 0, 1), bool(m['inverted']),
                            operation=m.get('operation') if m.get('operation') in MASK_OPERATIONS else 'none',
                            operand=(_mask_kind(m.get('operand')) if isinstance(m.get('operand'), str) and m.get('operand') in AI_MASK_LABELS else None) or '',
                            strokes=_strokes(m.get('strokes')), parts=_mask_parts(m.get('parts')),
                            **{key: _number(m.get(key, 0.)) for key in MASK_GRADES[1:]}, **_mask_added(m))
                  for m in optics.get('masks', ())[:12] if _mask_kind(m['kind']))
    optics_limits = {**RELIGHT_LIMITS,
                     **dict.fromkeys(('bloom', 'bloom_threshold', 'bloom_knee', 'bloom_radius',
                                      'diffusion_amount', 'diffusion_radius'), (0., 1.))}
    studio_lights, light_shafts = decode_studio_lighting(optics)
    portrait = data.get('portrait', {})
    develop = data.get('raw', {})
    negative = data.get('negative', {})
    shape = portrait.get('shape', {})
    strokes = tuple(Stroke(s['kind'], tuple(_pair(p) for p in s['points'][:4096]),
                           _number(s['radius'], .0001, .25), _number(s['strength'], 0, 1),
                           _pair(s['source']) if s.get('source') is not None else None,
                           decode_selection(s['selection']) if s['kind'] == 'region' else None)
                    for s in data.get('strokes', ())[:2000] if s['kind'] in
                    ('ai_remove', 'heal', 'clone', 'dodge', 'burn', 'teeth', 'pupil', 'liquify', 'hair_keep', 'region'))
    lens_blur, rays = decode_lens(optics.get('lens')), decode_rays(optics.get('rays'))
    retouch = Retouch(**_fields(Retouch, portrait, ('shape', 'v2', 'method', 'eye_veins', 'face_form', 'people', *EYE_LOOK)), v2=decode_v2(portrait.get('v2')),
                      eye_veins=_bounded(portrait.get('eye_veins'), 0., (0., 1.)),
                      face_form=_bounded(portrait.get('face_form'), 0., (0., 1.)),
                      **{name: _bounded(portrait.get(name), default, (0., 1.)) for name, default in EYE_LOOK.items()},
                      people=tuple(item for item in one_person.stored(portrait.get('people'), one_person.LOCAL) if item[1]),
                      shape=Reshape(**_fields(Reshape, shape, ('protect_clothes', 'people')),
                                    protect_clothes=bool(shape.get('protect_clothes', True)),
                                    people=one_person.stored(shape.get('people'), one_person.face_names(), -1.)))
    retouch = _load_method(portrait, retouch, strokes)
    # A record made before the develop corrected the lens (2.5.0-dev.1 and earlier) says nothing about it. What it
    # placed on the photo (masks, strokes, lights, the sampled film base) and what it set for features that read
    # the photo's geometry was placed on the uncorrected picture, and correcting the distortion would move the
    # picture under it: such a record gets the vignetting only. A record with none of that gets the default.
    placed = bool(masks or strokes or studio_lights or light_shafts != decode_studio_lighting({})[1]
                  or negative.get('sample') is not None
                  or lens_blur != decode_lens(None) or rays != decode_rays(None) or retouch.in_use)
    state = EditSettings(
        _load_grade(data.get('grade', {})),
        Optics(**_fields(Optics, optics, ('masks', 'studio_lights', 'light_shafts',
                                         'diffusion_mode', 'diffusion_scope', 'lens', 'rays', 'denoise_detail',
                                         'light_model', 'light_ambient', 'glow_model', 'denoise_order', 'sky', 'scene_effects',
                                         'diffusion_ring'), optics_limits),
               lens=lens_blur, rays=rays, sky=decode_sky(optics.get('sky')), scene_effects=decode_effects(optics.get('scene_effects')),
               # A record from before the detail setting: its denoised photo stays as it was (0); a photo that
               # never used the denoise has the default, so that it does not count as edited.
               denoise_detail=_number(optics.get('denoise_detail', 0. if optics.get('denoise') else Optics().denoise_detail), 0, 1),
               masks=masks, studio_lights=studio_lights, light_shafts=light_shafts,
               # (a later version than this build knows is drawn as the latest it knows; `newer_features` says so)
               light_model=2 if studio_lights and _bounded(optics.get('light_model'), 1, (1, 99)) >= 2 else 1,
               light_ambient=_bounded(optics.get('light_ambient'), 0., (0., 1.)) if studio_lights else 0.,
               diffusion_mode=optics['diffusion_mode'] if optics.get('diffusion_mode') in (*DIFFUSION_MODES, *colour_mist.MODES)
               else 'black_mist',
               diffusion_ring=_bounded(optics.get('diffusion_ring'), 0., (0., 1.)),
               diffusion_scope=optics['diffusion_scope'] if optics.get('diffusion_scope') in AI_MASK_LABELS else ''),
        retouch,
        strokes, _load_match(data.get('match')),
        *(round(_number(data.get(key, value), 0, 100)) for key, value in (('tone', 65), ('chroma', 85), ('skin', 40))),
        data.get('match_mode') if data.get('match_mode') in MODES else 'scene',
        data.get('fitted_mode') if data.get('fitted_mode') in MODES else None,
        _load_film(data.get('film')),
        RawOptions(develop.get('engine') if develop.get('engine') in ('legacy', 'fp32', 'native_f') else 'legacy',
                   develop.get('method') if develop.get('method') in RAW_METHODS else 'auto',
                   _number(develop.get('recovery', .8), 0, 1), _number(develop.get('shadows', 0), 0, 1),
                   _number(develop.get('noise', 0), 0, 1),
                   _decode_kelvin(develop.get('wb_kelvin', 0)),
                   _number(develop.get('colour_noise', .25), 0, 1), _number(develop.get('luma_noise', 0.), 0, 1),
                   _number(develop.get('hot_pixels', .25), 0, 1), _number(develop.get('sharpen', .4), 0, 1.5),
                   # A record keeps the look it names. One that names none (or an unknown one) is 'standard',
                   # whatever the look of a new photo is (`RawOptions.look`): it keeps its pixels.
                   develop.get('look') if develop.get('look') in LOOKS else 'standard',
                   _number(develop.get('false_colour', .5), 0, 1),
                   develop.get('lens_correction') if develop.get('lens_correction') in LENS_CORRECTIONS
                   else 'vignetting' if placed else 'embedded',
                   _number(develop.get('ai_denoise', 0.), 0, 1),
                   _number(develop.get('distortion', 0.), -100, 100),
                   _number(develop.get('adaptive', 1.), 0, 2), lens_checked.NOW, *_lens_choice(develop),
                   vignetting=_number(develop.get('vignetting', 0.), -100, 100),
                   vignetting_midpoint=_number(develop.get('vignetting_midpoint', 50.), 0, 100) if develop.get('vignetting') else 50.,
                   camera_colours=develop['camera_colours'] if camera_updates.pack_is_known(develop.get('camera_colours')) else ''),
        Negative(negative.get('mode') if negative.get('mode') in NEGATIVE_MODES else 'off',
                 _pair(negative['sample']) if negative.get('sample') is not None else None,
                 _number(negative.get('exposure', 0.), -3, 3), _number(negative.get('contrast', 1.), .5, 2.)),
        _load_match_p1(data.get('match_p1')),
        _load_guard(data.get('match_guard')),
        valid_crop(data.get('crop', CROP_FULL)),
        decode_geometry(data.get('geometry')),
        match_regions=clean_regions(data.get('match_regions')),
    )
    if _bounded(optics.get('glow_model'), 1, (1, 99)) >= glow2.VERSION and glow2.has_glow(state.optics, state.film):
        state = replace(state, optics=replace(state.optics, glow_model=glow2.VERSION))
    if _bounded(optics.get('denoise_order'), 1, (1, 99)) >= denoise_order.VERSION and denoise_order.mixes(state.optics):
        state = replace(state, optics=replace(state.optics, denoise_order=denoise_order.VERSION))
    made = _made(data)
    if made >= 2 and data.get('lens_kept') is True and state.raw.lens_correction == 'off':
        state = replace(state, lens_kept=True)
    state = frame_change.settle_lens(state, data.get('lens_open') is True)
    if path is None:
        return state
    if made > 2:
        return frame_change.keep_list(state, path, _bounded(develop.get('lens_known'), made, (3, made)))
    return frame_change.keep_lens(state if made else frame_change.carry_over(state, path), path, made)


def _lens_choice(develop):
    """(lens_profile, lens_numbers) of a record (`lens_sources`); what cannot be read is as if it were not there."""
    profile, numbers = develop.get('lens_profile', ''), develop.get('lens_numbers', '')
    if not isinstance(profile, str) or len(profile) > 200:
        return '', ''
    return profile, numbers if profile and lens_curves.pack_is_known(numbers) else ''


def _load_match_p1(data):
    # An unreadable or unsupported record never blocks the catalog: match.lut still replays.
    try:
        return load_record(data)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def _load_guard(data):
    # An unreadable record turns the optional mode off; the global match still replays.
    try:
        return decode_guard(data)
    except (ValueError, TypeError):
        return None


class Signature(tuple):
    """(size, time) of a file: two are equal when those are. Beside them the number the file system knows the file by
    ('' where it has none), which stays with a file that is renamed: two frames of a burst that have changed names have
    each the size and time the other had (3.2, photo_prints.py). A number is given out again once its file is deleted: with
    it is the time the system noted of the file itself, which no program can set."""
    node = ''


def file_signature(path):
    stat = photo_copies.file_of(path).stat()
    signature = Signature((stat.st_size, stat.st_mtime_ns))
    if stat.st_ino:                     # (as text: some file systems have numbers SQLite cannot hold)
        signature.node = f'{stat.st_ino}.{stat.st_ctime_ns}'
    return signature


def same_file(stored, now):
    """Whether a photo is still the file its settings were stored for: the same size and time. A memory card or a
    disk formatted as FAT keeps local times, so the system gives every file on it another time after a journey or
    the change to summer time: a shift by whole quarters of an hour, up to a day, is the same file (every edit on
    such a disk was gone until 2.8.1)."""
    shift = abs(stored[1] - now[1])
    return stored[0] == now[0] and (not shift or (shift % QUARTER == 0 and shift <= 104 * QUARTER))


QUARTER = 900 * 10**9


def _kin(signature):
    """What files `same_file` can hold for one another have in common: nothing else has to be compared."""
    return signature[0], signature[1] % QUARTER


@dataclass(frozen=True)
class CatalogMark:
    rating: int = 0
    tag: str = ''
    flag: int = 0       # Lightroom's flags: 1 picked, -1 rejected, 0 none. Kept in a table of its own (2.5).

    def matches(self, minimum, tag, flag=None):
        return (self.rating >= minimum and tag.casefold() in self.tag.casefold()
                and (flag is None or self.flag == flag))


def catalog_busy(error):
    """Whether another program (or another window) held the catalog longer than the wait: nothing is wrong with
    the catalog, and asking again later works."""
    return isinstance(error, sqlite3.OperationalError) and (getattr(error, 'sqlite_errorcode', 0) or 0) & 0xff in (
        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _key(path):
    """The photo's path as the catalog's key: the path itself. A name that is not valid Unicode (half a surrogate
    pair on NTFS, bytes of another encoding on Linux) gets an escaped one; SQLite refuses it, and one such file
    kept its whole folder from opening."""
    return str(path).encode('utf-8', 'backslashreplace').decode('utf-8')


def _gone(name, path, stored):
    """Whether the file a record was stored for (`stored`: its size and time) is at its path `name` no more, `path`
    being where the photo is now (None: whatever photo is asked about).

    Windows and macOS ignore the case of a name (macOS also how an accented letter is written): after IMG_1.JPG
    became IMG_1.jpg the old name still "exists", as the photo itself. And a name can have been given to another
    photo since (a renumbered series). In both cases the edits were offered to nobody."""
    if not os.path.lexists(name):
        return True
    try:
        if path is not None and _folded(name) == _folded(_key(path)) and os.path.samefile(name, _key(path)):
            return True
        return not same_file(stored, file_signature(Path(name)))
    except OSError:
        return False


def _left_file(name):
    """Whether there is a settings file beside the place of a photo that is gone (3.1, sidecar.py): the photo was there last.
    A photo that was renamed together with its file and then again without it has records under two names. (NAME.xmp is not that of a
    DNG or an ORI, FULL_NAME_XMP: beside NAME.ORI it is the file of NAME.ORF, another photo.)"""
    stem, ending = os.path.splitext(name)
    shared = ending.lower() in RAW_EXTS - FULL_NAME_XMP
    return any(map(os.path.isfile, (f'{name}.xmp', *((f'{stem}.xmp', f'{stem}.XMP') if shared else ()))))


def _folded(name):
    return normalize('NFC', name).casefold()


_TABLES = (('edits', """path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER, state BLOB"""),
           ('photo_marks', """path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER,
                       rating INTEGER CHECK(rating BETWEEN 0 AND 5), tag TEXT"""),
           # 2.5: flags and the photos the user deleted from the application (the files stay where they are).
           # New tables, so a catalog written by this version opens in an earlier one, which does not look at them.
           ('photo_flags', """path TEXT PRIMARY KEY, size INTEGER, modified INTEGER, revision INTEGER,
                       flag INTEGER CHECK(flag BETWEEN -1 AND 1)"""),
           ('deleted_photos', 'path TEXT PRIMARY KEY, deleted INTEGER'),
           # 2.8.1: settings that could not be read or belong to an earlier state of the file, as they were before a
           # new edit of the photo replaced them.
           ('unread_edits', """path TEXT, size INTEGER, modified INTEGER, revision INTEGER, state BLOB,
                       PRIMARY KEY (path, revision)"""),
           # 2.8.1: records that were brought over to a photo's new path (find_moved): not offered again.
           ('moved_photos', 'path TEXT PRIMARY KEY, became TEXT'),
           # 3.2: what the photo of a record looks like, for photos that size and time do not tell apart
           *photo_prints.TABLES,
           # 3.2: virtual copies. Not in the tables above: an earlier version would take their paths for renamed photos.
           *photo_copies.TABLES,
           # 3.2: edits under a name, which the user keeps; and albums
           *snapshots.TABLES,
           *albums.TABLES,
           # 3.2: rules for photos that are opened for the first time, and what each photo got from them
           *open_rules.TABLES)
# (a field of MovedRecord, its table)
_FOLLOWING = ('snapshots', snapshots.ROWS), ('albums', albums.ROWS), ('opened', open_rules.ROWS)
_DAMAGED = 11, 26           # SQLITE_CORRUPT, SQLITE_NOTADB


def _is_damage(error):
    """Whether an error says that the catalog is damaged. (Two of them say it in another way: a letter in the name of a column, on the first
    page of the file, which no version has ever changed.)"""
    return (isinstance(error, UnicodeDecodeError) or str(error).startswith('no such column')
            or (getattr(error, 'sqlite_errorcode', None) or 0) & 0xff in _DAMAGED)


@cache
def _columns(table):
    """The types of the columns of a table: what a sound row has there. None: anything, only the names and times have to be right."""
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute(f'CREATE TABLE {table} ({dict(_TABLES)[table]})')
        return tuple({'TEXT': str, 'INTEGER': int}[kind] if key or name == 'revision' else None
                     for _, name, kind, _, _, key in db.execute(f'PRAGMA table_info({table})'))


def _is_row(table, row):
    """Whether a row of a damaged catalog is one. (A page of which the end is missing gives rows with nothing in them, without an error.)"""
    kinds = _columns(table)
    return len(row) == len(kinds) and all(kind is None or isinstance(value, kind) for kind, value in zip(kinds, row))


def _connection(location, wait=5.):
    """Text with damaged letters in it is read all the same. (SQLite has no sums over its pages: one flipped bit in the tag of one photo
    was an error for the query, and none of the photos of its folder could be opened, until 3.2.)"""
    db = sqlite3.connect(location, timeout=wait)
    db.text_factory = lambda text: text.decode('utf-8', 'replace')
    return db


class _Asked(dict):
    """name -> path of the photos a query asks for. A row that answers to another name than one of these says that the catalog is
    damaged (its index has the name, the row another one)."""

    def __missing__(self, name):
        error = sqlite3.DatabaseError(f'the catalog has a row for {name!r}, which was not asked for')
        error.sqlite_errorcode = _DAMAGED[0]
        raise error


BACKUPS = 5                 # daily copies of the catalog that are kept
_COPY_PAGES, _COPY_LIMIT = 1024, 30.       # a copy goes in steps of 4 MB; seconds until it is given up


def _no_copies(names):
    """The tables of the photos have photos only (photo_copies.py)."""
    if any(map(photo_copies.number_of, names)):
        raise ValueError('A virtual copy is no photo of its own.')


def _has_copies(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name = 'photo_copies'").fetchone() is not None


def _copies(rows, path):
    """[(number, state, rating, tag, flag), ...] as stored -> (Copy, ...). One that nobody can read is left out."""
    found = []
    for number, payload, rating, tag, flag in rows:
        try:
            state = decode_state(payload, {}, path) if payload is not None else EditSettings()
            found.append(Copy(number, state, CatalogMark(rating, str(tag)[:80], flag)))
        except Exception:               # noqa: BLE001
            continue
    return tuple(found)


@dataclass(frozen=True)
class Copy:
    """A virtual copy of a photo as the catalog has it (photo_copies.py)."""
    number: int
    state: EditSettings
    mark: CatalogMark = CatalogMark()


@dataclass(frozen=True)
class MovedRecord:
    """What the catalog has of a photo under an earlier path."""
    old: str
    state: EditSettings | None
    mark: CatalogMark | None    # None: the photo has its own; only its virtual copies are brought
    revision: int = 0
    # 3.2: what the photo shows is another photo's, which had its name before (two have changed names): that photo's
    # fingerprint. It gives way to this record, also when this one has nothing (`old` is '' then: never edited).
    takes: str = ''
    there: bool = False         # at `old` is another photo by now
    own: str = ''               # the photo's own fingerprint, when it was read for this
    copies: tuple = ()          # its virtual copies (Copy)
    snapshots: tuple = ()       # and the snapshots of all of them, as stored (snapshots.ROWS.of_path)
    albums: tuple = ()          # and their places in albums
    opened: tuple = ()          # what the photo got when it was opened first (open_rules.py)
    kept: str = ''              # it was put aside when it gave way itself (photo_prints.Left): its fingerprint there


class EditStore(albums.AlbumStore, open_rules.RuleStore):
    """The catalog. A damaged file is put aside under another name and replaced by a new one with every record that
    can still be read (`recovered`: the file put aside and the number of edits brought over); before 2.8.1 the
    application went on without a catalog and lost every edit of the session without a word.

    3.0 (owner, 2026-12-26): a copy a day, five kept (`backup`). What a damaged catalog has lost and the newest
    copy that can be read still has is brought back with the repair (`refilled`: that copy and the number of
    edits it gave). Every edit is in this one file, and a record on a damaged page was gone for good."""

    def __init__(self, location):
        self.location = Path(location)
        self.location.parent.mkdir(parents=True, exist_ok=True)
        self.recovered = None
        self.refilled = None            # (the copy, edits taken from it) of the last repair that took any
        self.newer, self.unread = {}, set()
        self.saved_at = {}              # path -> when its settings were stored (ns): is a sidecar XMP later?
        self.marked_at = {}             # path -> when its rating, label and flag were stored (3.1: sidecar.py)
        self.changed = set()            # photos whose file is another one than their stored settings were made for
        self.prepared = False           # the tables are there
        self.contents = {}              # path -> (Signature, fingerprint) of the files read in this session (photo_prints)
        self.has_prints = True          # not a catalog of before 3.2 that may only be read
        # Whether the numbers the file system gives its files stay with a file that is renamed (moved_photos.numbers_stay).
        self.numbers_stay = lambda folder: True
        self.copies = {}                # path -> [Copy] of the photos read last (read_many), and the highest number there ever
        self.last_copy = {}             # was: a number is not given twice
        self.gone_copies = set()        # paths of copies that are deleted: with their next save
        self.with_snapshots = set()     # the photos read last that have a snapshot, or one of their copies has
        self.with_albums = set()        # and those that are in an album
        self.row_files = set()          # of both: where all of that is of a file of another size or time (`of_another`)
        self._start_rules()
        self.away = local()             # `files`: see reading_away
        self.due_rows = {}              # path -> MovedRecord whose snapshots and places in albums are to stand there with its next save
        self.brought = {}               # path -> (fingerprint, path): what stands there went along with that photo (bring_rows), and another one is due
        self.arrived = set()            # paths of photos that got their record from another path in this session: bind
        self.bound = {}                 # path -> (the fingerprint its next record is for, whether that is its file's): bind
        self._repair_lock = Lock()
        try:
            if self.location.is_file() and not self.location.stat().st_size and self.backups():
                self._repair()          # (cut to nothing by the system: for SQLite that is a new catalog, no damage)
        except (OSError, sqlite3.Error):
            pass
        try:
            self._run(lambda db: None)
        except sqlite3.OperationalError as error:
            if catalog_busy(error):
                # Locked by another program just now: the tables of a catalog that has any content are there, and are
                # looked at again with the next access. Taken for a catalog that cannot be used (until 2.8), a whole
                # session went by without a single edit being stored.
                if not self.location.stat().st_size:
                    raise
            else:                       # a catalog that may only be read still shows its edits
                self.prepared = True
                self._run(lambda db: [db.execute(f'SELECT 1 FROM {name} LIMIT 1') for name, _ in _TABLES[:4]])
                try:
                    self._run(lambda db: [db.execute(f'SELECT 1 FROM {name} LIMIT 1') for name, _ in (*photo_prints.TABLES,
                                                                                                    *photo_copies.TABLES,
                                                                                                    *snapshots.TABLES, *albums.TABLES,
                                                                                                    *open_rules.TABLES)])
                except sqlite3.OperationalError:
                    self.has_prints = False

    @staticmethod
    def _prepare(db):
        for name, columns in _TABLES:
            db.execute(f'CREATE TABLE IF NOT EXISTS {name} ({columns})')
        db.execute(albums.INDEX)

    def connect(self, wait=5.):
        """`wait`: seconds until a catalog that is locked is given up. The interface thread asks for less."""
        return _connection(self.location, wait)

    def _do(self, work, wait):
        with closing(self.connect(wait)) as db:
            if not self.prepared:
                with db:
                    self._prepare(db)
                self.prepared = True
            with db:
                return work(db)

    def _run(self, work, wait=5.):
        """work(connection) in one transaction, once more after a repair when the file turns out to be damaged."""
        repairs = self.recovered
        try:
            return self._do(work, wait)
        except (sqlite3.DatabaseError, UnicodeDecodeError) as error:
            if not _is_damage(error):
                raise
        with self._repair_lock:
            if self.recovered is repairs:           # (another thread may have repaired it meanwhile)
                self._repair()
        return self._do(work, wait)

    def _repair(self):
        """The new catalog is complete before the damaged one leaves its place: a full disk changes nothing."""
        moment = time_ns()
        aside = self.location.with_name(f'{self.location.stem}.damaged-{moment}{self.location.suffix}')
        fresh = self.location.with_name(f'{self.location.stem}.new-{moment}{self.location.suffix}')
        garbled = {}
        try:
            with closing(sqlite3.connect(fresh)) as db, db:
                self._prepare(db)
                for name, _ in _TABLES:
                    for row in self._salvage(self.location, name):
                        if name == 'edits' and _garbled(row[4]):
                            garbled[row[0]] = row           # (a page can be damaged in the middle of a record: no error)
                            continue
                        try:
                            db.execute(f'INSERT OR IGNORE INTO {name} VALUES ({",".join("?" * len(row))})', row)
                        except sqlite3.OperationalError:
                            raise
                        except sqlite3.Error:
                            continue
                kept, = db.execute('SELECT count(*) FROM edits').fetchone()
                refilled = self._refill(db, kept, garbled)
            for attempt in range(30):
                try:
                    os.replace(self.location, aside)
                    break
                except PermissionError:             # Windows: another thread or window reads it at this moment
                    if attempt == 29:
                        raise
                    sleep(.1)
            for ending in ('-journal', '-wal', '-shm'):
                extra = Path(f'{self.location}{ending}')
                if extra.exists():
                    os.replace(extra, f'{aside}{ending}')
            os.replace(fresh, self.location)
        finally:
            fresh.unlink(missing_ok=True)
        self.refilled = refilled
        self.recovered = aside, kept

    def _refill(self, db, kept, garbled=None):
        """Into the catalog being made again: every record of the newest daily copy that can be read which the
        damaged file no longer gave. What was salvaged stays as it is (it is the later state).

        A table the damaged file still gave whole gets nothing: what the copy has more there was taken out since.
        (A photo the user had taken back out of the deleted ones was among them again, gone from its folder.)

        `garbled`: {path: row} of the edits that came with damaged bytes. They get the copy's record too; their own row is
        kept among those that could not be read, or where it was when no copy has the photo."""
        lost = [name for name, _ in _TABLES if not self._whole(self.location, name)]
        try:
            return self._from_copies(db, kept, lost, garbled or {})
        finally:
            for path, row in (garbled or {}).items():
                known = db.execute('SELECT 1 FROM edits WHERE path = ?', (path,)).fetchone()
                db.execute(f'INSERT OR IGNORE INTO {"unread_edits" if known else "edits"} VALUES (?, ?, ?, ?, ?)', row)

    def _from_copies(self, db, kept, lost, garbled):
        for copy in self.backups() if lost or garbled else ():
            if all(next(self._salvage(copy, name), None) is None for name, _ in _TABLES):
                continue
            for row in self._salvage(copy, 'edits') if garbled else ():
                if row[0] in garbled and not _garbled(row[4]):
                    db.execute('INSERT OR IGNORE INTO edits VALUES (?, ?, ?, ?, ?)', row)
            for name in lost:
                for row in self._salvage(copy, name):
                    try:
                        db.execute(f'INSERT OR IGNORE INTO {name} VALUES ({",".join("?" * len(row))})', row)
                    except sqlite3.OperationalError:
                        raise
                    except sqlite3.Error:
                        continue
            total, = db.execute('SELECT count(*) FROM edits').fetchone()
            return (copy, total - kept) if total > kept else None
        return None

    @property
    def backup_folder(self):
        return self.location.parent / 'catalog-backups'

    def backups(self):
        """The daily copies, newest first. One that is dated after today was made while the clock was ahead: it comes
        last. (Five of those, and every new copy was the "oldest" and removed as soon as it was made. A day more
        than today is no error of the clock but a journey.)"""
        today = (date.today() + timedelta(days=1)).isoformat()
        try:
            return sorted(self.backup_folder.glob(f'{self.location.stem}-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                                                  f'{self.location.suffix}'),
                          key=lambda path: (path.stem[-10:] <= today, path.name), reverse=True)
        except OSError:
            return []

    def backup(self, day=None, keep=BACKUPS, stop=lambda: False):
        """Today's copy of the catalog, unless there is one: the file, or None when none was made (there is one, or
        the catalog has nothing in it, or what was copied does not pass SQLite's check: a damaged copy must not push
        a good one out). The `keep` newest stay. For a worker. The catalog is held for the time of a few pages, not
        for that of the whole copy (hundreds of MB on a slow disk): the interface thread waits for it a second at
        most, and then says that a photo could not be deleted. `stop()`: the window closes, no copy today."""
        day = day or date.today().isoformat()
        target = self.backup_folder / f'{self.location.stem}-{day}{self.location.suffix}'
        if target.exists() or not self.location.is_file():
            return None
        stage = target.with_name(f'.{target.name}.{time_ns()}.part')
        began = monotonic()

        def step(_status, _remaining, _total):
            if stop() or monotonic() - began > _COPY_LIMIT:     # (also a catalog that stays locked: SQLite asks on)
                raise sqlite3.OperationalError('the copy was given up')
            sleep(.005)

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            for left in target.parent.glob(f'.{self.location.stem}-*.part*'):   # (the program was ended during a copy)
                if abs(time() - left.stat().st_mtime) > 86400:
                    left.unlink(missing_ok=True)
            with closing(sqlite3.connect(self.location.absolute().as_uri() + '?mode=ro', uri=True, timeout=5.)) as source, \
                    closing(sqlite3.connect(stage)) as copy:
                if not any(source.execute(f'SELECT 1 FROM {name} LIMIT 1').fetchone()
                           for name in ((*photo_prints.RECORDS, 'albums', 'open_rules') if self.has_prints else photo_prints.RECORDS[:3])):
                    return None
                source.backup(copy, pages=_COPY_PAGES, progress=step, sleep=.05)
                if stop():
                    return None
                if copy.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    return None
            os.replace(stage, target)
        except (sqlite3.Error, OSError):     # (a full disk, a catalog that cannot be read: no copy today)
            return None
        finally:
            try:
                stage.unlink(missing_ok=True)
            except OSError:
                pass
        for old in [copy for copy in self.backups() if copy != target][max(0, keep - 1):]:
            try:
                old.unlink(missing_ok=True)
            except OSError:                 # (Windows: open in another program; removed another day)
                continue
        return target

    @staticmethod
    def _salvage(location, table):
        """The rows that can be read, from the first on and then from the last one back: what lies on either side
        of a damaged page."""
        for order in ('ASC', 'DESC'):
            try:
                with closing(_connection(location)) as db:
                    yield from (row for row in db.execute(f'SELECT * FROM {table} ORDER BY rowid {order}') if _is_row(table, row))
            except (sqlite3.Error, UnicodeDecodeError):
                continue
            else:
                return

    @staticmethod
    def _whole(location, table):
        """Whether every row of a table can be read."""
        try:
            with closing(_connection(location)) as db:
                return all(_is_row(table, row) for row in db.execute(f'SELECT * FROM {table} ORDER BY rowid'))
        except (sqlite3.Error, UnicodeDecodeError):
            return False

    def read_many(self, paths, wait=5.):
        return self._run(lambda db: self._read_many(db, paths), wait)

    @contextmanager
    def reading_away(self, files):
        """What this thread reads in here is read of these photos as well (path -> signature it had), though their files are not
        there: photos of an album whose disk is not connected."""
        self.away.files = files
        try:
            yield
        finally:
            self.away.files = {}

    def _now(self, path):
        return getattr(self.away, 'files', {}).get(photo_copies.file_of(path)) or file_signature(path)

    def _read_many(self, db, paths):
        loaded = {}
        self.newer = {}
        keys = _Asked((_key(path), path) for path in paths)
        names = tuple(keys)
        for start in range(0, len(names), 400):
            group = names[start:start + 400]
            placeholders = ','.join('?' for _ in group)
            for name, size, modified, payload, saved in db.execute(
                    f'SELECT path, size, modified, state, revision FROM edits WHERE path IN ({placeholders})', group):
                path = keys[name]
                self.saved_at[path] = saved
                try:
                    if not same_file((size, modified), self._now(path)):
                        self.changed.add(name)
                        continue
                except (OSError, TypeError):
                    continue
                try:
                    notes = {}
                    loaded[path] = decode_state(payload, notes, path)
                    if notes:
                        self.newer[path] = notes
                except Exception:       # noqa: BLE001 - one record nobody can read must not close the folder
                    self.unread.add(name)
        self._read_copies(db, keys)
        return loaded

    def _read_copies(self, db, keys):
        """The virtual copies of photos (`keys`: name -> path), into `copies`. One of a file that was changed since is there as an
        unedited one, and among the `changed`: its settings are asked about with those of the photo."""
        for path in keys.values():
            self.copies.pop(path, None)
        if self.has_prints:
            files = {}
            for held, table in ((self.with_snapshots, snapshots.ROWS), (self.with_albums, albums.ROWS)):
                held.difference_update(keys.values())
                for name, signatures in table.signatures(db, keys).items():
                    held.add(keys[name])
                    files.setdefault(keys[name], set()).update(signatures)
            self.row_files.difference_update(keys.values())
            self.row_files.update(path for path, signatures in files.items() if self._none_is(path, signatures))
            self._read_given(db, keys)
        for name, rows in (photo_copies.rows(db, keys) if self.has_prints else {}).items():
            path, found = keys[name], []
            self.last_copy[path] = max(self.last_copy.get(path, 0), rows[-1][0])
            for number, signature, _, payload, rating, tag, flag, deleted in rows:
                if deleted:
                    continue
                state, mark, copy = EditSettings(), CatalogMark(), _key(photo_copies.path_of(path, number))
                try:
                    if not same_file(signature, self._now(path)):
                        self.changed.add(copy)
                    else:
                        notes, mark = {}, CatalogMark(rating, str(tag)[:80], flag)
                        state = decode_state(payload, notes, path) if payload is not None else state
                        if notes:
                            self.newer[photo_copies.path_of(path, number)] = notes
                except OSError:
                    continue
                except Exception:       # noqa: BLE001 - as for the photos
                    self.unread.add(copy)
                found.append(Copy(number, state, mark))
            self.copies[path] = found

    def _none_is(self, path, signatures):
        try:
            now = self._now(path)
        except OSError:
            return False
        return not any(same_file(one, now) for one in signatures)

    def of_another(self, path, signature):
        """Whether all that the catalog has under the name of a photo beside its edits (copies, snapshots, places in albums, what the rules
        gave it) is of a file of another size or time. Another program has changed the photo since; or it is another photo, and the
        one that had this name before is to be looked for (`moved_search.Search`)."""
        rows, given, copies = path in self.with_snapshots or path in self.with_albums, self.given.get(path), self.copies.get(path, ())
        return (bool(rows or given or copies) and (not rows or path in self.row_files) and (given is None or not same_file(given.signature, signature))
                and all(_key(photo_copies.path_of(path, copy.number)) in self.changed for copy in copies))

    def _changed_copies(self, db, paths):
        """{path of a copy: Copy} as stored for an earlier state of the file, of the `changed` ones among `paths`."""
        wanted = {path for path in paths if photo_copies.number_of(path) and _key(path) in self.changed}
        found, files = {}, {_key(file): file for file in map(photo_copies.file_of, wanted)}
        for name, rows in (photo_copies.rows(db, files) if files else {}).items():
            for number, signature, _, payload, rating, tag, flag, _ in rows:
                path = photo_copies.path_of(files[name], number)
                try:
                    if path in wanted and not same_file(signature, self._now(path)):
                        found[path] = Copy(number, decode_state(payload, path=files[name]), CatalogMark(rating, str(tag)[:80], flag))
                except Exception:       # noqa: BLE001 - as in _read_many
                    continue
        return found

    def read_changed(self, paths, wait=5.):
        """The settings stored for photos whose file was changed since (`changed`), whatever the file is now: for
        the user who wants them all the same (3.0). Those that cannot be read are left out, and those stored for the
        file as it is (the photo shows them already; only its rating is of before)."""
        keys = _Asked((_key(path), path) for path in paths)
        names = tuple(name for name in keys if name in self.changed)

        def read(db):
            found = {}
            for start in range(0, len(names), 400):
                group = names[start:start + 400]
                for name, size, modified, payload in db.execute(
                        f'SELECT path, size, modified, state FROM edits WHERE path IN ({",".join("?" for _ in group)})', group):
                    try:
                        if not same_file((size, modified), self._now(keys[name])):
                            found[keys[name]] = decode_state(payload, path=keys[name])
                    except Exception:       # noqa: BLE001 - as in _read_many
                        continue
            found.update((path, copy.state) for path, copy in self._changed_copies(db, paths).items())
            return found
        return self._run(read, wait) if names else {}

    def read_marks(self, paths, wait=5.):
        return self._run(lambda db: self._read_marks(db, paths), wait)

    def read_changed_marks(self, paths, wait=5.):
        """Rating, tag and flag stored for photos whose file was changed since, as read_changed for the settings."""
        paths = [path for path in paths if _key(path) in self.changed]

        def read(db):
            return {**self._read_marks(db, paths, changed=True),
                    **{path: copy.mark for path, copy in self._changed_copies(db, paths).items() if copy.mark != CatalogMark()}}
        return self._run(read, wait) if paths else {}

    def _read_marks(self, db, paths, changed=False):
        """A mark stored for an earlier state of the file is left out, and the photo noted in `changed`, unless
        `changed` asks for those. (3.0: a photo that was only rated came up without its rating and without a word
        once another program had written a keyword into it. Lightroom keeps what was picked.)"""
        def counts(name, path, stored, says_something):
            if same_file(stored, self._now(path)):
                return True
            if says_something:
                self.changed.add(name)
            return changed

        keys = _Asked((_key(path), path) for path in paths)
        loaded = {}
        names = tuple(keys)
        for start in range(0, len(names), 400):
            group = names[start:start + 400]
            placeholders = ','.join('?' for _ in group)
            for name, size, modified, rating, tag, saved in db.execute(
                    f'SELECT path, size, modified, rating, tag, revision FROM photo_marks WHERE path IN ({placeholders})',
                    group):
                path = keys[name]
                self.marked_at[path] = saved
                try:
                    if (0 <= rating <= 5 and isinstance(tag, str)
                            and counts(name, path, (size, modified), bool(rating or tag))):
                        loaded[path] = CatalogMark(rating, tag[:80])
                except (OSError, TypeError):
                    continue
            for name, size, modified, flag in db.execute(
                    f'SELECT path, size, modified, flag FROM photo_flags WHERE path IN ({placeholders})', group):
                path = keys[name]
                try:
                    if flag in (-1, 1) and counts(name, path, (size, modified), True):
                        loaded[path] = replace(loaded.get(path, CatalogMark()), flag=flag)
                except (OSError, TypeError):
                    continue
        return loaded

    def find_moved(self, photos, wait=15., back=None, stop=lambda: False, brought=None, others=()):
        """`photos`: path -> signature of photos the catalog has nothing for. -> ({path: MovedRecord}, how many could
        not be told apart). A record counts when its file is gone from its path and had the same size and time. The
        same name settles it (another folder). Under another name it must be the only record for the only photo: an
        uncompressed RAW of a burst has the size, and on a memory card the time, of its neighbour.

        3.2: where several records or photos have one size and time, the content decides (moved_search.py). Records without
        a fingerprint (of before 3.2) are as they were.

        `back`: path -> signature of photos that have a record: see _came_back; and of those (3.2) the ones whose record
        was made for another photo that had this name before (`doubtful`). `stop()`: the window closes. `brought`: those of
        `photos` that show what a settings file says (sidecar.py) -> whether it was written here for a photo of this name:
        it can have stayed behind when the photos changed names. `others`: those of `photos` with something under their name that was
        made for another file (`of_another`)."""
        from .moved_search import Search            # (that module is built on this one)
        found, unsure = Search(self, photos, dict(back or {}), stop, brought, others=others).run(wait)
        # An earlier version that was the first to open a renamed photo has stored its edits under the new name, and knows of no
        # virtual copies, snapshots and albums: they are looked for by themselves. (Not said when that is unclear: the photo has its edits.)
        alone = self._without_copies({path: now for path, now in (back or {}).items() if path not in found}, wait)
        if alone:
            left, _ = Search(self, alone, {}, stop, copies=True).run(wait)
            found.update((path, replace(record, state=None, mark=None)) for path, record in left.items())
        return found, unsure

    # ---- the content of the photos (3.2, photo_prints.py) ----
    def _stays(self, node, signature, path):
        """Whether the file that is at `path` now is the one that had the number `node`."""
        return bool(node) and node == getattr(signature, 'node', '') and self.numbers_stay(Path(path).parent)

    def content(self, path, signature=None):
        """The fingerprint of a photo's file, read now (`signature`: what it must be); None when it cannot be read. For a
        worker. It is noted, to be stored with the next edits of this very file (`has_read`)."""
        try:
            now = file_signature(path)
            if signature is not None and not same_file(signature, now):
                return None
            text = photo_prints.fingerprint(path, now[0])
            if file_signature(path) != now:
                return None
        except OSError:
            return None
        self.contents[_key(path)] = now, text
        return text

    def has_read(self, path, signature):
        """Whether the fingerprint of this very file is known: it is stored with the edits then (`_prints_before`)."""
        now, _ = self.contents.get(_key(path), (None, None))
        return now is not None and now == tuple(signature) and now.node == getattr(signature, 'node', '')

    def doubtful(self, signatures, wait=5.):
        """{path: Print} of the photos (path -> signature) whose file can be another photo's than their record: it has not
        the number it had, and there is another photo of its size and time, among these or in the catalog, that can have
        had its name. No file is read, and none is asked for anything: in a folder where nothing
        has happened this is one look into a small table."""
        if not self.has_prints or not signatures:
            return {}
        keys = _Asked((_key(path), path) for path in signatures)
        held = self._run(lambda db: photo_prints.kept(db, keys), wait)
        changed = {keys[name]: row for name, row in held.items() if same_file(row.signature, signatures[keys[name]])
                   and not self._stays(row.node, signatures[keys[name]], name)}
        if not changed:
            return {}
        crowd = Counter(map(_kin, signatures.values()))
        elsewhere = self._run(lambda db: photo_prints.of_sizes(db, {signatures[path][0] for path in changed}), wait)
        crowd.update(_kin(signature) for name, signature in elsewhere.items() if name not in keys)
        return {path: row for path, row in changed.items() if crowd[_kin(signatures[path])] > 1}

    def unprinted(self, signatures, wait=5.):
        """The photos (path -> signature) with a record without a fingerprint, of which several here have one size and
        time: those of before 3.2, before they are renamed."""
        crowd = Counter(map(_kin, signatures.values()))
        names = {_key(path): path for path, signature in signatures.items() if crowd[_kin(signature)] > 1}
        if not names or not self.has_prints:
            return []
        bare = self._run(lambda db: photo_prints.recorded(db, names) - photo_prints.kept(db, names).keys(), wait)
        return [path for name, path in names.items() if name in bare]

    def make_prints(self, signatures, wait=15., stop=lambda: False):
        """The fingerprints of photos (path -> signature) whose edits or marks were stored: read now, unless there is one
        already (it stays: whether the file is another photo by now is for find_moved). For a worker, a few at a time."""
        if not self.has_prints:
            return
        names = {_key(path): path for path in signatures}
        held = self._run(lambda db: photo_prints.kept(db, names), wait)
        texts = {}
        for name, path in names.items():
            if stop():
                break
            row = held.get(name)
            if row is None or not self._stays(row.node, signatures[path], name):
                text = (self.contents[name][1] if self.has_read(path, signatures[path]) else
                        self.content(path, signatures[path]))
                if text is not None and (row is None or photo_prints.same_picture(text, row.text)):
                    texts[name] = signatures[path], text

        def write(db):
            for name, (signature, text) in texts.items():
                if any(same_file(stored, signature) for table in photo_prints.RECORDS
                       for stored in db.execute(f'SELECT size, modified FROM {table} WHERE path = ?'
                                                f'{photo_prints.WHERE.get(table, "")}', (name,))):
                    photo_prints.put(db, name, signature, text, getattr(signature, 'node', ''))
        if texts:
            self._run(write, wait)

    def _renew_prints(self, nodes, fresh):
        def write(db):
            photo_prints.renode(db, nodes)
            for name, (signature, text) in fresh.items():
                photo_prints.put(db, name, signature, text, getattr(signature, 'node', ''))
        if nodes or fresh:
            try:
                self._run(write)
            except sqlite3.OperationalError:        # (busy, or it may only be read: they are read once more another day)
                pass

    def _prints_before(self, db, files):
        """Before the records of these files (name -> signature) are stored: -> {name: (fingerprint, node)} that is to stand
        beside each of them. A record there that was made for another photo is put aside, not written over."""
        if not self.has_prints:
            return {}
        known = {name: self.contents[name][1] for name, signature in files.items() if self.has_read(name, signature)}
        bound = {name: self.bound[name] for name in files if name in self.bound}
        known.update((name, text) for name, (text, _) in bound.items())
        # (A photo that has no edits, but a snapshot, say, gets no record now. What it left behind was then offered to it again and again.)
        owners, beside = dict(self.brought.pop(name) for name in files if name in self.brought), {}
        owners.update((text, name) for name, text in known.items())
        for name, row in photo_prints.kept(db, files).items():
            if same_file(row.signature, files[name]):
                if name not in known:
                    beside[name] = row.text, row.node
                elif not photo_prints.same_picture(known[name], row.text):
                    photo_prints.put_aside(db, name, row, owners.get(row.text, ''))
            elif name in self.arrived:      # (a photo of another size or time had this name, and may not have been seen under its new one yet)
                # (What else is there is that one's only when it is `due`. Otherwise it came with this photo: bring_rows.)
                photo_prints.put_aside(db, name, row, owners.get(row.text, ''), all_of_it=name in self.due_rows)
        beside.update((name, (text, getattr(files[name], 'node', '') if bound.get(name, (text, True))[1] else ''))
                      for name, text in known.items())
        for name in files.keys() - beside.keys():
            photo_prints.drop(db, name)             # (of an earlier state of the file)
        self.arrived.difference_update(files)
        return beside

    def bind(self, texts, own=True):
        """{path: fingerprint}: the next records stored for these photos are for this content. `own` False: it is another
        photo's again (the user has taken it back that they were exchanged): that is asked about again."""
        self.bound.update((_key(path), (text, own)) for path, text in texts.items() if text)
        self.arrived.update(map(_key, texts))

    def _without_copies(self, signatures, wait):
        """Those of these photos (path -> signature) that never had a virtual copy, have no snapshot and are in no album, when there
        are any of these in the catalog."""
        names = {_key(path): path for path in signatures}

        def ask(db):
            if (db.execute('SELECT 1 FROM photo_copies WHERE deleted = 0 LIMIT 1').fetchone() is None
                    and not any(table.any(db) for _, table in _FOLLOWING)):
                return ()
            return names.keys() - photo_copies.known(db, names).union(*(table.among(db, names) for _, table in _FOLLOWING))
        return {names[name]: signatures[names[name]] for name in self._run(ask, wait)} if names and self.has_prints else {}

    # ---- snapshots (3.2, snapshots.py); `path`: of a photo or of a virtual copy ----
    @staticmethod
    def names_of(paths):
        """The photos of these paths, without their copies."""
        return {photo_copies.file_of(path) for path in paths}

    @staticmethod
    def _version(path):
        return _key(photo_copies.file_of(path)), photo_copies.number_of(path)

    def snapshots(self, path, wait=5.):
        """[Snapshot] of one version of a photo, the newest first."""
        return self._run(lambda db: snapshots.listed(db, *self._version(path)), wait) if self.has_prints else []

    def add_snapshot(self, path, signature, name, state):
        """Keep the settings `state` of the photo under a name. -> Snapshot"""
        file, number = self._version(path)
        payload = encode_state(state, path=photo_copies.file_of(path))

        def add(db):
            held = photo_prints.kept(db, [file]).get(file)
            made = snapshots.add(db, file, number, time_ns(), name, signature, payload)
            if held is not None and same_file(held.signature, signature):
                photo_prints.put(db, file, signature, held.text, held.node)     # (of the same photo as its record)
            elif self.has_read(photo_copies.file_of(path), signature):
                photo_prints.put(db, file, signature, self.contents[file][1], getattr(signature, 'node', ''))
            return snapshots.Snapshot(made, name)
        made = self._run(add)
        self.with_snapshots.add(photo_copies.file_of(path))
        self.row_files.discard(photo_copies.file_of(path))
        return made

    def _on_snapshot(self, path, work):
        file, _ = version = self._version(path)

        def do(db):
            held = photo_prints.kept(db, [file]).get(file)
            work(db, *version, time_ns())
            if held is not None:                # (the fingerprint holds for what was changed now, too)
                photo_prints.put(db, file, held.signature, held.text, held.node)
        self._run(do)

    def rename_snapshot(self, path, made, name):
        self._on_snapshot(path, lambda db, file, number, now: snapshots.rename(db, file, number, made, name, now))

    def delete_snapshot(self, path, made):
        self._on_snapshot(path, lambda db, file, number, now: snapshots.delete(db, file, number, made, now))

    def snapshot_state(self, path, made, wait=5.):
        """(the settings of a snapshot, what a newer version put into them), or None when it is not there any more. One that nobody
        can read raises, as decode_state does."""
        payload = self._run(lambda db: snapshots.state_of(db, *self._version(path), made), wait)
        notes = {}
        return None if payload is None else (decode_state(payload, notes, photo_copies.file_of(path)), notes)

    # ---- what goes with a photo wherever it goes (followers.py) ----
    @staticmethod
    def _bring_rows(db, name, signature, record):
        """The rows of `record` are at `name` now, and no longer where they were. (Under a name another photo has by now they are
        this one's as long as the fingerprint there is; once that photo is stored there they were put aside.)"""
        text = record.kept or record.own
        held = photo_prints.kept(db, [record.old]).get(record.old) if record.there else None
        here = not record.kept and (not record.there or held is not None and bool(text) and photo_prints.same_picture(held.text, text))
        for what, table in _FOLLOWING:
            rows = getattr(record, what)
            if record.old and record.old != name:
                table.leave(db, record.old, name, rows, text, here)
            table.bring(db, name, signature, rows)

    def bring_rows(self, photos):
        """{path: (signature, MovedRecord)}: the snapshots of a photo that was renamed or moved, and its places in albums, are
        under its new path."""
        def bring(db):
            for path, (signature, record) in photos.items():
                kept = photo_prints.kept(db, [_key(path), record.old])     # (before a place in an album leaves the former name: void without it)
                held, former = kept.get(_key(path)), kept.get(record.old)
                former = former if former is not None and same_file(former.signature, signature) else None
                if held is not None and not same_file(held.signature, signature):
                    # (The edits there are of another photo that had this name. Under its fingerprint this one's snapshots were not found again.)
                    photo_prints.put_aside(db, _key(path), held, all_of_it=False)
                    for table in ('edits', 'photo_marks', 'photo_flags'):
                        db.execute(f'DELETE FROM {table} WHERE path = ? AND size = ? AND modified = ?', (_key(path), *held.signature))
                    held = None
                self._bring_rows(db, _key(path), signature, record)
                if record.there and former is not None:
                    self.brought[record.old] = former.text, _key(path)
                if held is not None:
                    photo_prints.put(db, _key(path), held.signature, held.text, held.node)
                elif record.own:
                    photo_prints.put(db, _key(path), signature, record.own, getattr(signature, 'node', ''))
                elif former is not None:
                    photo_prints.put(db, _key(path), signature, former.text, '')        # (not read: where that matters it is)
                else:                       # (one that is there is of a photo that had this name before)
                    photo_prints.drop(db, _key(path))
        self._run(bring)
        self.row_files.difference_update(photos)
        self.with_snapshots.update(path for path, (_, record) in photos.items() if record.snapshots)
        self.with_albums.update(path for path, (_, record) in photos.items() if record.albums)

    def take_back_rows(self, photos):
        """{path: MovedRecord}: they were not brought there after all (the user has taken it back)."""
        for record in photos.values():
            self.brought.pop(record.old, None)
        self._run(lambda db: [table.take_back(db, _key(path), getattr(record, what), record.old)
                              for path, record in photos.items() for what, table in _FOLLOWING])

    def _candidates(self, db, sizes, copies=False):
        """What the catalog has of files of these sizes: (`_rows_like`, their fingerprints, the records without a place). `copies`:
        only the photos that have virtual copies or snapshots, or are in an album."""
        if copies:
            rows = {}
            for name, table in (*((table.table, table) for _, table in _FOLLOWING), ('photo_copies', photo_copies)):
                left = table.left_behind(db, sizes)
                brought = photo_prints.went_on(db, left.keys(), name)
                rows.update((path, row) for path, row in left.items() if path not in brought)
            return rows, photo_prints.kept(db, rows), []
        rows = self._rows_like(db, sizes)
        if not self.has_prints or not sizes:
            return rows, {}, []
        return rows, photo_prints.kept(db, rows), photo_prints.left(db, sizes)

    def _journeys(self, db, photos):
        """{path: the fingerprint of the place the photo was last at, '' without one} of the photos `_came_back` is about."""
        became = dict(db.execute('SELECT path, became FROM moved_photos')) if photos else {}
        ends = {}
        for path in photos:
            name, seen = _key(path), set()
            while name in became and name not in seen:
                seen.add(name)
                name = became[name]
            if name != _key(path):
                held = photo_prints.kept(db, [name]) if self.has_prints else {}
                ends[path] = held[name].text if held else ''
        return ends

    def _came_back(self, db, photos):
        """{path: MovedRecord} for photos that are again at a path they were brought over from: A's edits went to B
        (note_moved), the photo was edited there and is back at A. A's own record is the one from before the journey;
        the record of where it was last, whose file is gone, is the photo's (2.8 showed the old one and kept the
        later edits out of sight). Where A's record is the newer one or says the same, A is simply the photo's
        path again."""
        became = dict(db.execute('SELECT path, became FROM moved_photos')) if photos else {}
        found = {}
        for path, now in photos.items():
            own, seen = _key(path), set()
            name = own
            while name in became and name not in seen:      # (A to B to C and back to A: C has the last edits)
                seen.add(name)
                name = became[name]
            if name == own:
                continue
            rows = self._rows_like(db, {now[0]}, brought=True)
            last = rows.get(name)
            if last is None or not same_file(last[0], now) or not _gone(name, path, last[0]):
                continue
            mine = rows.get(own)
            if (mine is not None and same_file(mine[0], now)
                    and (mine[1] >= last[1] or self._say_the_same(self._stored(db, own), self._stored(db, name), path))):
                db.execute('DELETE FROM moved_photos WHERE path = ?', (own,))
                db.execute('INSERT OR REPLACE INTO moved_photos VALUES (?, ?)', (name, own))
            else:
                found[path] = self._moved_record(db, name, path, plain=True, signature=last[0])
        return found

    @staticmethod
    def _stored(db, name):
        """What the tables have for a path, as stored; the copies last."""
        return (db.execute('SELECT state FROM edits WHERE path = ?', (name,)).fetchone(),
                db.execute('SELECT rating, tag FROM photo_marks WHERE path = ?', (name,)).fetchone(),
                db.execute('SELECT flag FROM photo_flags WHERE path = ?', (name,)).fetchone(),
                [(number, state, rating, tag, flag) for number, _, _, state, rating, tag, flag, deleted
                 in photo_copies.rows(db, [name]).get(name, ()) if not deleted] if _has_copies(db) else [],
                [[row[:3 if what == 'snapshots' else 2] for row in table.of_path(db, name)] for what, table in _FOLLOWING]
                if _has_copies(db) else [])

    @staticmethod
    def _say_the_same(first, second, path):
        """Whether two records (`_stored`) say the same of the photo at `path`: also when one was written by an earlier
        version, whose bytes are others."""
        if first == second:
            return True
        if first[1:] != second[1:] or first[0] is None or second[0] is None:
            return False
        try:
            return decode_state(first[0][0], path=path).says_the_same(decode_state(second[0][0], path=path))
        except Exception:           # noqa: BLE001 - one nobody can read
            return False

    @staticmethod
    def _rows_like(db, sizes, brought=False):
        """{path: ((size, modified), revision)} of every record of a file of one of these sizes that was not brought
        over to another path or deleted (`brought`: of those that were, too)."""
        rows, sizes = {}, tuple(sizes)
        for start in range(0, len(sizes), 400):
            group = sizes[start:start + 400]
            for table in photo_prints.RECORDS if _has_copies(db) else photo_prints.RECORDS[:3]:
                newest, there = {'photo_copies': ('max(revision, marked)', 'deleted = 0 AND'),
                                 'photo_snapshots': ('revision', f'{snapshots.HERE} AND'),
                                 'album_photos': ('revision', f'{albums.ROWS.here} AND'),
                                 'opened_photos': ('revision', f'{open_rules.ROWS.here} AND')}.get(table, ('revision', ''))
                for name, size, modified, revision in db.execute(
                        f"""SELECT path, size, modified, {newest} FROM {table} WHERE {there} size IN ({','.join('?' * len(group))})
                            AND path NOT IN (SELECT path FROM deleted_photos)"""
                        + ('' if brought or table in photo_prints.RECORDS[3:] else ' AND path NOT IN (SELECT path FROM moved_photos)'), group):
                    if name not in rows or revision > rows[name][1]:
                        rows[name] = (size, modified), revision
        for name in () if brought or not _has_copies(db) else photo_prints.went_on(db, rows.keys()):
            del rows[name]
        return rows

    @staticmethod
    def _left_record(db, one, path):
        """A record that gave way to another photo's under its name (photo_prints.Left), for its photo at `path`."""
        rows = photo_prints.left_record(db, one.text, one.path)
        copies = _copies([row for row in rows if row[0]], path)
        _, payload, rating, tag, flag = rows[0] if rows and not rows[0][0] else (0, None, 0, '', 0)
        try:
            state = decode_state(payload, {}, path) if payload is not None else None
        except Exception:               # noqa: BLE001 - one record nobody can read
            return None
        return MovedRecord(one.path, state, CatalogMark(rating, str(tag)[:80], flag), one.revision, kept=one.text, copies=copies,
                           **{what: table.of_path(db, one.path, one.text) for what, table in _FOLLOWING})

    @staticmethod
    def _moved_record(db, name, path, revision=0, plain=False, signature=None):
        """The record stored under `name`, for the photo now at `path`. `plain`: a record without edits counts too (the photo was reset where it was last).
        `signature`: of its file. Each table has the row of the photo that was stored there last: one that was only rated stands beside the edits of
        another photo, which had the name before (and got them, with them, until 3.2, when its own name or folder changed)."""
        state, rating, tag, flag = None, 0, '', 0

        def mine(*of):
            return signature is None or same_file(of, signature)
        for payload, *of in db.execute('SELECT state, size, modified FROM edits WHERE path = ?', (name,)):
            if not mine(*of):
                continue
            try:
                state = decode_state(payload, {}, path)
            except Exception:           # noqa: BLE001 - one record nobody can read
                return None
        for stars, label, *of in db.execute('SELECT rating, tag, size, modified FROM photo_marks WHERE path = ?', (name,)):
            rating, tag = (stars, label) if mine(*of) else (0, '')
        for picked, *of in db.execute('SELECT flag, size, modified FROM photo_flags WHERE path = ?', (name,)):
            flag = picked if mine(*of) else 0
        mark = CatalogMark(rating, str(tag)[:80], flag)
        rows = [row for row in photo_copies.rows(db, [name]).get(name, ()) if mine(*row[1])] if _has_copies(db) else ()
        copies = _copies([(number, payload, rating, tag, flag) for number, _, _, payload, rating, tag, flag, deleted in rows if not deleted], path)
        away = {number for number, *_, deleted in rows if deleted}
        from .copy_settings import modified         # (that module is built on this one)
        empty = state is None or not modified(state)
        # (Not what a copy had that the user has deleted: its place in an album would be one of nothing at the new path.)
        kept = {what: tuple(row for row in table.of_path(db, name) if row[0] not in away) for what, table in _FOLLOWING} if _has_copies(db) else {}
        if (state is None if plain else empty) and mark == CatalogMark() and not copies and not any(kept.values()):
            return None
        return MovedRecord(name, state, mark, revision, copies=copies, **kept)

    def note_moved(self, pairs, wait=5., kept={}):
        """{earlier path: new path}: these records are not offered for a photo again, nor those that had been put aside
        (`kept`: {(fingerprint, earlier path): new path}). The record of the new path
        is the photo's from now on: if it was brought over to another path itself (the photo is back), that is
        forgotten, or its edits would be offered to nobody after the next change of name."""
        rows = tuple((str(old), _key(new)) for old, new in pairs.items())

        def note(db):
            left = {old for old, _ in rows}
            db.executemany('DELETE FROM moved_photos WHERE path = ?', ((new,) for _, new in rows if new not in left))
            db.executemany('INSERT OR REPLACE INTO moved_photos VALUES (?, ?)', rows)
            db.executemany('UPDATE left_records SET became = ? WHERE print = ? AND path = ?',
                           [(_key(new), text, name) for (text, name), new in kept.items()])
        self._run(note, wait)

    def forget_moved(self, pairs, wait=5., kept={}):
        """{earlier path: new path}: these records were not brought over after all (the user took it back): they are
        offered for the photo again."""
        rows = tuple((str(old), _key(new)) for old, new in pairs.items())

        def forget(db):
            db.executemany('DELETE FROM moved_photos WHERE path = ? AND became = ?', rows)
            db.executemany("UPDATE left_records SET became = '' WHERE print = ? AND path = ?", kept)
        self._run(forget, wait)

    def deleted(self, wait=5.):
        """{path: when} of the photos deleted from the application (nanoseconds since the epoch)."""
        return self._run(lambda db: {Path(name): when for name, when in
                                     db.execute('SELECT path, deleted FROM deleted_photos')}, wait)

    def set_deleted(self, paths, when, wait=5.):
        """Put photos among the deleted ones (`when`: nanoseconds since the epoch), or take them out (None)."""
        names = tuple(map(_key, paths))
        _no_copies(names)
        if when is None:
            self._run(lambda db: db.executemany('DELETE FROM deleted_photos WHERE path = ?',
                                                ((name,) for name in names)), wait)
        else:
            self._run(lambda db: db.executemany('INSERT OR REPLACE INTO deleted_photos VALUES (?, ?)',
                                                ((name, int(when)) for name in names)), wait)

    def save_many(self, records, *, marks=()):
        records, given = tuple(records), tuple(marks)
        edits = tuple((_key(path), *signature, revision, encode_state(state, path=path)) for path, signature, revision, state in records
                      if not photo_copies.number_of(path))
        marks = tuple((_key(path), signature, revision, info) for path, signature, revision, info in given
                      if not photo_copies.number_of(path))
        copies = self._of_copies(records, given)
        replaced = {name for name, *_ in edits if name in self.unread or name in self.changed}
        files = {_key(photo_copies.file_of(path)): signature for path, signature, *_ in (*records, *given)}

        due = {name: self.due_rows[name] for name in files if name in self.due_rows}

        def save(db):
            prints = self._prints_before(db, files)
            self._save_many(db, edits, marks, replaced)
            if any(copies):
                for name, path, number in copies[2]:
                    photo_copies.keep_unread(db, name, path, number)
                photo_copies.store(db, *copies[:2], time_ns())
            if self.has_prints:
                for name in files.keys() & self.bound.keys() & prints.keys():
                    for _, table in _FOLLOWING:
                        table.come_back(db, name, prints[name][0], taken_back=not self.bound[name][1])
                for name, record in due.items():
                    self._bring_rows(db, name, files[name], record)
                for _, table in _FOLLOWING:
                    table.follow_file(db, files)
            for name, (text, node) in prints.items():
                photo_prints.put(db, name, files[name], text, node)
        self._run(save)
        for name in files:
            self.bound.pop(name, None)
            self.due_rows.pop(name, None)
        replaced.update(name for name, _, _ in copies[2])
        self.unread -= replaced
        self.changed -= replaced

    def _of_copies(self, records, marks):
        """What is to be stored of virtual copies: (edits, marks, those whose earlier settings are kept), for photo_copies."""
        edits, given, kept = [], [], []
        for path, signature, revision, state in records:
            if number := photo_copies.number_of(path):
                name, file = _key(path), _key(photo_copies.file_of(path))
                edits.append((file, number, *signature, revision, encode_state(state, path=photo_copies.file_of(path)),
                              revision if name in self.gone_copies else 0))
                if name in self.unread or name in self.changed:
                    kept.append((name, file, number))
        for path, signature, revision, info in marks:
            if number := photo_copies.number_of(path):
                given.append((_key(photo_copies.file_of(path)), number, *signature, revision, info.rating, info.tag, info.flag))
        return edits, given, kept

    @staticmethod
    def _save_many(db, edits, marks, unread):
        _no_copies([row[0] for row in (*edits, *marks)])
        # Settings nobody could read, or of a file that was changed since, are kept as they were.
        db.executemany('INSERT OR IGNORE INTO unread_edits SELECT * FROM edits WHERE path = ?', ((name,) for name in unread))
        # The revision (the time of the change) keeps an older save that comes late from replacing a newer one. A
        # stored revision that lies in the future was written while the clock was ahead (set back since, or a
        # second system on the same machine): it does not hold up a change made now, which was dropped silently.
        now = time_ns()
        for table, rows in (('edits', edits),
                            ('photo_marks', [(name, *signature, revision, info.rating, info.tag)
                                             for name, signature, revision, info in marks]),
                            ('photo_flags', [(name, *signature, revision, info.flag)
                                             for name, signature, revision, info in marks])):
            values = {'edits': ('state',), 'photo_marks': ('rating', 'tag'), 'photo_flags': ('flag',)}[table]
            db.executemany(f'''INSERT INTO {table} VALUES (?, ?, ?, ?{', ?' * len(values)})
                               ON CONFLICT(path) DO UPDATE
                               SET size=excluded.size, modified=excluded.modified, revision=excluded.revision,
                                   {', '.join(f'{name}=excluded.{name}' for name in values)}
                               WHERE excluded.revision >= {table}.revision OR {table}.revision > ?''',
                           ((*row, now) for row in rows))
        # A record written for a photo that is there is that photo's: if the path was once left by another photo
        # whose edits were brought over to its new one (note_moved), that does not hold for this record.
        names = {row[0] for row in edits} | {row[0] for row in marks}
        for name, in db.execute('SELECT path FROM moved_photos').fetchall() if names else ():
            if name in names and os.path.lexists(name):
                db.execute('DELETE FROM moved_photos WHERE path = ?', (name,))
