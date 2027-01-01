"""Settings of a photo made at random, every field of every room among them, for the tests of what is stored (round_trips.py, damaged.py, wander.py).

    settings(rng)       an EditSettings with each part set with some chance, all values within what the panels allow
    flat(state)         {where: value} of it, tables as digests: two are the same settings when these are
    untouched(state)    the dataclass fields `settings` never sets (a field added later is noticed there)"""
from dataclasses import fields, is_dataclass, replace
from hashlib import sha256

import numpy as np

from tone_relay import colour_mist, creative_rays, eye_look, glow2, denoise_order, geometry, match_region, one_person, relight, scene_effects, sky
from tone_relay.ai_masks import AI_MASK_LABELS
from tone_relay.camera_updates import Colours
from tone_relay.color import Color, GradeWheel, Match, PointColor, fit_match
from tone_relay.content_guard import ContentGuard
from tone_relay.crop import FULL
from tone_relay.curves import Curves, Levels
from tone_relay.edit_state import EditSettings
from tone_relay.film import BUILTINS, Film, FilmPreset
from tone_relay.film_negative import Negative
from tone_relay.imaging import MASK_OPERATIONS, MASK_PART_MODES, LightMask, MaskPart, Optics
from tone_relay.lens_blur import SHAPES, Correction, LensBlur
from tone_relay.lut_input import CubeLook
from tone_relay.optical_diffusion import DIFFUSION_MODES
from tone_relay.portrait_v2 import studio as v2
from tone_relay.raw_engine import LOOKS, RAW_METHODS, RawOptions
from tone_relay.removal import Selection
from tone_relay.reshape import FACE_CONTROLS, Reshape
from tone_relay.retouch import Retouch, Stroke
from tone_relay.same_scene import PAIRING_RULE, ROUTE_VERSION, SCHEMA, decode_digest


def _u(rng, low=0., high=1.):
    """A slider's value: two decimals mostly, sometimes an end of the range or a number with all its digits."""
    kind = rng.random()
    value = low if kind < .05 else high if kind < .1 else rng.uniform(low, high)
    return float(value if kind > .8 else min(max(round(value, 2), low), high))


def _sliders(rng, kind, names, low=0., high=1., share=.4):
    return {name: _u(rng, low, high) for name in names if rng.random() < share}


def _place(rng, digits=5):
    return tuple(round(float(value), digits) for value in rng.random(2))


def _points(rng, count=6):
    return tuple(tuple(map(float, rng.random(2))) for _ in range(rng.integers(1, count + 1)))


def _one(rng, options):
    return options[int(rng.integers(len(options)))]


def grade(rng):
    signed = ('contrast', 'highlights', 'shadows', 'warmth', 'tint', 'saturation', 'vibrance', 'whites', 'blacks', 'balance')
    values = _sliders(rng, Color, signed, -1.)
    if rng.random() < .7:
        values['exposure'] = _u(rng, -5., 5.)
    if rng.random() < .3:
        values['hsl'] = tuple(tuple(_u(rng, -1.) for _ in range(3)) for _ in range(8))
    if rng.random() < .3:
        values['neutral_balance'] = tuple(_u(rng, .32, 3.15) for _ in range(3))
    if rng.random() < .3:
        values['curves'] = Curves(**{name: tuple((float(x), _u(rng)) for x in np.linspace(0, 1, rng.integers(2, 9)))
                                     for name in ('luma', 'rgb', 'red', 'green', 'blue') if rng.random() < .5})
    if rng.random() < .3:
        values['levels'] = tuple(Levels(_u(rng, 0, .4), _u(rng, .5, 1.), _u(rng, .1, 3.5), _u(rng), _u(rng)) for _ in range(5))
    if rng.random() < .3:
        values['wheels'] = tuple(GradeWheel(_u(rng, 0, 359), _u(rng), _u(rng, -1.)) for _ in range(4))
        values['blending'] = _u(rng)
    if rng.random() < .3:
        values['points'] = tuple(PointColor(_u(rng, 0, 360), _u(rng), _u(rng), tuple(map(int, rng.integers(0, 256, 3))), _u(rng, 1, 180), _u(rng, .01, 1),
                                            _u(rng, .01, 1), _u(rng, -180, 180), _u(rng, -1), _u(rng, -1)) for _ in range(rng.integers(1, 9)))
    return Color(**values)


def _brush(rng):
    return tuple((_u(rng, .0005, .5), bool(rng.integers(2)), _points(rng)) for _ in range(rng.integers(1, 5)))


def _mask(rng):
    def shape():
        kind = _one(rng, ('linear', 'radial', 'brush', *AI_MASK_LABELS))
        return kind, dict(strokes=_brush(rng)) if kind == 'brush' else {}
    kind, more = shape()
    parts = []
    for _ in range(rng.integers(0, 4)):
        what, strokes = shape()
        parts.append(MaskPart(what, _one(rng, MASK_PART_MODES), (_u(rng, -1, 2), _u(rng, -1, 2)), (_u(rng, -1, 2), _u(rng, -1, 2)), _u(rng), bool(rng.integers(2)), **strokes))
    if rng.random() < .4:
        more['wheels'] = tuple(GradeWheel(_u(rng, 0, 359), _u(rng), _u(rng, -1.)) for _ in range(4))
    operation = _one(rng, MASK_OPERATIONS)
    return LightMask(kind, (_u(rng, -1, 2), _u(rng, -1, 2)), (_u(rng, -1, 2), _u(rng, -1, 2)), _u(rng, -4, 4), _u(rng), bool(rng.integers(2)),
                     operation=operation, operand=_one(rng, tuple(AI_MASK_LABELS)) if operation != 'none' else '', parts=tuple(parts),
                     **_sliders(rng, LightMask, ('contrast', 'highlights', 'shadows', 'saturation', 'temperature', 'tint', 'texture', 'clarity'), -1.), **more)


def _lamp(rng):
    limits = relight.STUDIO_LIGHT_LIMITS
    values = {name: _u(rng, *limits[name]) for name in limits}
    return relight.StudioLight(kind=_one(rng, relight.STUDIO_LIGHT_KINDS), **{**values, 'temperature': round(values['temperature'])},
                               color=tuple(_u(rng) for _ in range(3)), scope=_one(rng, relight.STUDIO_LIGHT_SCOPES), enabled=bool(rng.integers(2)), use_depth=bool(rng.integers(2)))


def _shafts(rng):
    values = {name: _u(rng, *limits) for name, limits in relight.SHAFT_LIMITS.items()}
    values.update({name: round(values[name]) for name in ('count', 'seed', 'temperature')})
    return relight.LightShafts(**values, color=tuple(_u(rng) for _ in range(3)), scope=_one(rng, relight.SHAFT_SCOPES), mask_mode=_one(rng, relight.SHAFT_MASK_MODES),
                               engine=_one(rng, ('procedural', 'studio23')), **{name: bool(rng.integers(2)) for name in (
                                   'enabled', 'legacy', 'parallel', 'use_depth', 'protect_subject', 'window_aperture')})


def _lens(rng):
    low, high = sorted((_u(rng), _u(rng)))
    strokes = tuple(Correction(_one(rng, ('focus', 'blur', 'erase')), _points(rng), _u(rng, .001), _u(rng), _u(rng), _u(rng), bool(rng.integers(2)))
                    for _ in range(rng.integers(0, 3)))
    return LensBlur(bool(rng.integers(2)), _u(rng), _one(rng, SHAPES), _u(rng), _u(rng), _one(rng, ('subject', 'manual', 'area')), low, high,
                    tuple(_u(rng) for _ in range(4)), strokes, 'depth', 'subject', 'alpha', 1, _u(rng), _u(rng), _u(rng), int(rng.integers(1, 3)), int(rng.integers(1, 3)),
                    int(rng.integers(1, 5)), int(rng.integers(1, 3)))


def optics(rng, film):
    values = _sliders(rng, Optics, ('glow', 'halation', 'radius', 'threshold', 'vignette_midpoint', 'vignette_feather', 'grain', 'grain_size', 'denoise',
                                    'bloom', 'bloom_threshold', 'bloom_knee', 'bloom_radius', 'relight', 'relight_radius', 'relight_distance', 'relight_shadows',
                                    'diffusion_amount', 'diffusion_radius', 'denoise_detail'), share=.25)
    values.update(_sliders(rng, Optics, ('vignette', 'texture', 'clarity', 'dehaze', 'relight_warmth'), -1., share=.25))
    values.update(_sliders(rng, Optics, ('relight_x', 'relight_y'), -1., 2., share=.2))
    values.update(diffusion_mode=_one(rng, (*DIFFUSION_MODES, *colour_mist.MODES)), diffusion_scope=_one(rng, ('', *AI_MASK_LABELS)))
    values.update(_sliders(rng, Optics, ('diffusion_ring',), share=.25))
    if rng.random() < .45:
        values['masks'] = tuple(_mask(rng) for _ in range(rng.integers(1, 5)))
    if rng.random() < .25:
        values.update(studio_lights=tuple(_lamp(rng) for _ in range(rng.integers(1, 5))), light_model=int(rng.integers(1, 3)), light_ambient=_u(rng))
    if rng.random() < .2:
        values['light_shafts'] = _shafts(rng)
    if rng.random() < .3:
        values['lens'] = _lens(rng)
    if rng.random() < .3:
        edit = creative_rays.RaysEdit(bool(rng.integers(2))).with_scene(creative_rays.default_scene(_one(rng, creative_rays.MODES), _one(rng, creative_rays.LOOKS)))
        for _ in range(rng.integers(0, 3)):
            edit = creative_rays.add_light(edit, _one(rng, creative_rays.MODES))
        values['rays'] = edit
    if rng.random() < .3:
        gaps = tuple(_place(rng) for _ in range(rng.integers(0, 4)))
        values['sky'] = sky.SkyEdit(bytes(rng.bytes(32)).hex(), _one(rng, ('sky.jpg', '雲 & <海>.png', "a'b\"c.tif")), mirrored=bool(rng.integers(2)), gaps=gaps,
                                    **{name: _u(rng, *limits) for name, limits in sky.LIMITS.items()})
    if rng.random() < .3:
        # (at a strength of 0 nothing falls and none is written, as decided in scene_effects.py)
        values['scene_effects'] = replace(scene_effects.start(_one(rng, scene_effects.KINDS)), colour=_one(rng, ('', '#a0b1c2')), seed=int(rng.integers(1, 999_999)),
                                          face=bool(rng.integers(2)), **{name: _u(rng, *limits) or .01 for name, limits in scene_effects.LIMITS.items()})
    made = Optics(**values)
    return replace(made, glow_model=int(rng.integers(1, 3)) if glow2.has_glow(made, film) else 1, denoise_order=int(rng.integers(1, 3)) if denoise_order.mixes(made) else 1)


def _people(rng, names, low=0., least=1):
    return tuple(sorted({_place(rng): tuple(sorted((name, _u(rng, low)) for name in names if rng.random() < .3)) for _ in range(rng.integers(least, 4))}.items()))


def portrait(rng):
    if rng.random() < .4:
        return Retouch()
    own = ('shape', 'v2', 'method', 'people')
    values = _sliders(rng, Retouch, [item.name for item in fields(Retouch) if item.name not in own], share=.3)
    if rng.random() < .4:
        values['people'] = _people(rng, one_person.LOCAL)
    if rng.random() < .5:
        shape = _sliders(rng, Reshape, [item.name for item in fields(Reshape) if item.name not in ('people', 'protect_clothes')], -1., share=.3)
        shape['protect_clothes'] = bool(rng.integers(2))
        values['shape'] = Reshape(**shape, **({'people': _people(rng, [name for name, _ in FACE_CONTROLS], -1.)} if rng.random() < .4 else {}))
    if rng.random() < .5:
        skin = {name for name, _ in v2.SKIN}
        def own_values():
            return tuple(sorted((name, _u(rng, 0. if name in skin else -1.)) for name in v2.known_controls() if rng.random() < .2))
        values['v2'] = v2.PortraitV2(bool(rng.integers(2)), own_values(), _one(rng, ('main', 'all')),
                                     tuple(sorted({_place(rng): own_values() for _ in range(rng.integers(0, 3))}.items())))
    return Retouch(**values, method=int(rng.integers(1, 3)))


def strokes(rng):
    found = []
    for _ in range(rng.integers(0, 5)):
        kind = _one(rng, ('ai_remove', 'heal', 'clone', 'dodge', 'burn', 'teeth', 'pupil', 'liquify', 'hair_keep', 'region'))
        chosen = None
        if kind == 'region':
            mask = np.zeros((40, 60), np.uint8)
            mask[5:20, 10:40] = 255
            chosen = Selection.make(mask, _one(rng, ('heal', 'clone', 'solid', 'blur')), tuple(map(int, rng.integers(0, 256, 3))), int(rng.integers(1, 9999)))
            chosen = chosen.regenerate() if rng.integers(2) else chosen
        found.append(Stroke(kind, _points(rng, 20), _u(rng, .0001, .25), _u(rng), _place(rng) if kind == 'clone' else None, chosen))
    return tuple(found)


def _cube(rng, name='look', size=9):
    return CubeLook(name, rng.random((size, size, size, 3)).astype(np.float32), np.zeros(3, np.float32), np.ones(3, np.float32))


def _fit(rng):
    """As the program makes them, of two small pictures: one that was only thrown together is refused for its colours by Camera Raw's table."""
    kind = rng.integers(4)
    if kind == 3:
        return Match(lut=_cube(rng, '對色'))
    rows = np.mgrid[0:24, 0:32].sum(0)[..., None] / 56
    source, reference = (np.clip((rows * rng.uniform(.5, .9, 3) + rng.uniform(.02, .1, 3) + rng.normal(0, .03, (24, 32, 3))) * 255, 0, 255).astype(np.uint8) for _ in range(2))
    return fit_match(source, reference, ('scene', 'distribution', 'aligned')[kind])


def film(rng):
    if rng.random() < .5:
        return Film()
    preset = _one(rng, tuple(BUILTINS.values())) if rng.random() < .7 else FilmPreset('own-1', '自己的', '自訂', 'me', look=_cube(rng, 'x'))
    return Film(preset, _u(rng), _u(rng, -2, 2), _one(rng, tuple(preset.papers)), _u(rng, -1), _u(rng, -1), _u(rng, -1), _u(rng), _u(rng), _u(rng), _u(rng))


def raw(rng):
    values = _sliders(rng, RawOptions, ('recovery', 'shadows', 'noise', 'colour_noise', 'luma_noise', 'hot_pixels', 'false_colour', 'ai_denoise'), share=.3)
    values.update(engine=_one(rng, ('legacy', 'fp32', 'native_f')), method=_one(rng, RAW_METHODS), look=_one(rng, LOOKS), sharpen=_u(rng, 0, 1.5), adaptive=_u(rng, 0, 2),
                  wb_kelvin=int(rng.integers(1700, 25000)) if rng.random() < .3 else 0, lens_correction=_one(rng, ('embedded', 'embedded', 'always', 'vignetting', 'off')))
    if rng.random() < .3:
        values['distortion'] = _u(rng, -100, 100)
    if rng.random() < .3:
        values.update(vignetting=_u(rng, -100, 100) or 1., vignetting_midpoint=_u(rng, 0, 100))
    if rng.random() < .3:
        profile = _one(rng, ('file', 'lcp:Lens 24-70 <mk "2">', '~lcp:Lens 50', 'lensfun:透鏡'))
        values.update(lens_profile=profile, lens_numbers='1|' + ','.join(str(int(v)) for v in rng.integers(-20, 20, 32)) + '|' + ','.join(str(int(v)) for v in rng.integers(700, 1000, 32)))
    if rng.random() < .15:
        values['camera_colours'] = Colours((7034, -1690, -590, -5614, 13029, 2867, -1290, 1959, 6920), 512, True, '2026.12.30').text
    return RawOptions(**values)


def settings(rng):
    look, develop = film(rng), raw(rng)
    values = dict(grade=grade(rng), film=look, raw=develop, optics=optics(rng, look), portrait=portrait(rng))
    values['strokes'] = strokes(rng) if rng.random() < .4 else ()
    if rng.random() < .3:
        values['negative'] = Negative(_one(rng, ('off', 'color', 'mono')), _place(rng) if rng.random() < .5 else None, _u(rng, -3, 3), _u(rng, .5, 2))
    if rng.random() < .5:
        values.update(match=_fit(rng), fitted_mode=_one(rng, ('scene', 'distribution', 'aligned', None)))
        if rng.random() < .5:
            parts = tuple(part for part in match_region.PARTS if rng.random() < .6) or ('hair',)
            values['match'] = replace(values['match'], parts=tuple(match_region.PartFit(part, _fit(rng), bool(rng.integers(2))) for part in parts))
            values['match_regions'] = match_region.at(parts, _place(rng) if rng.random() < .5 else None)
        if rng.random() < .4:
            sha = bytes(rng.bytes(32)).hex()
            values['match'] = replace(values['match'], lut=_cube(rng, 'Same-scene precise match'), luminance=None, chroma=None, coefficients=None, support=None, scene=None)
            values['match_p1'] = {'schema': SCHEMA, 'route_version': ROUTE_VERSION, 'pairing_rule': PAIRING_RULE, 'source_sha': sha, 'source_file': sha[::-1],
                                  'decode': decode_digest(develop, values.get('negative', Negative())), 'status': 'same-scene-paired',
                                  'references': [{'index': 0, 'weight': 1.}], 'cube': {'size': 33, 'sha256': sha, 'storage': 'match.lut'}, 'reasons': ['a']}
    if rng.random() < .3:
        values['match_guard'] = ContentGuard(*(_u(rng) for _ in fields(ContentGuard)))
    if rng.random() < .3:
        left, top = _u(rng, 0, .4), _u(rng, 0, .4)
        values['crop'] = left, top, _u(rng, .6, 1), _u(rng, .6, 1)
    if rng.random() < .3:
        values['geometry'] = geometry.Geometry(int(rng.integers(4)), bool(rng.integers(2)), **{name: _u(rng, low, high) for name, low, high, _ in geometry.LIMITS},
                                               constrain=bool(rng.integers(2)), upright=_one(rng, geometry.UPRIGHTS),
                                               guides=tuple((_place(rng), _place(rng)) for _ in range(rng.integers(0, 5))))
    kept = develop.lens_correction == 'off' and rng.random() < .5
    return EditSettings(**values, tone=int(rng.integers(101)), chroma=int(rng.integers(101)), skin=int(rng.integers(101)),
                        match_mode=_one(rng, ('scene', 'distribution', 'aligned')), lens_kept=bool(kept))


# Not compared: which list of lenses, and that the photo was edited, are found when a record is read; `view` follows from the geometry.
FOUND = ('.raw.lens_settled', '.raw.lens_known')


def flat(value, where='', found=None):
    found = {} if found is None else found
    if isinstance(value, np.ndarray):
        found[where] = sha256(np.ascontiguousarray(value, '<f8').tobytes()).hexdigest()[:16], value.shape
    elif is_dataclass(value):
        for item in fields(value):
            if where + '.' + item.name not in FOUND:
                flat(getattr(value, item.name), f'{where}.{item.name}', found)
    elif isinstance(value, (tuple, list)):
        found[where + '#'] = len(value)
        for index, item in enumerate(value):
            flat(item, f'{where}[{index}]', found)
    elif isinstance(value, dict):
        for name in sorted(value):
            flat(value[name], f'{where}.{name}', found)
    elif isinstance(value, bool) or not isinstance(value, (int, float, np.number)):
        found[where] = value
    else:
        found[where] = round(float(value), 9)
    return found


def differ(first, second):
    """[(where, one, the other)] of two flat ones."""
    return [(name, first.get(name, 'not there'), second.get(name, 'not there')) for name in sorted(first.keys() | second.keys()) if first.get(name) != second.get(name)]


def untouched(states):
    """The fields none of these settings has at anything but the default."""
    plain, seen, all_ = flat(EditSettings()), set(), set()
    for state in states:
        for name, value in flat(state).items():
            name = name.rstrip('#')
            all_.add(name)
            if name in plain and plain[name] != value or name not in plain:
                seen.add(name)
    return sorted(name for name in plain if name.rstrip('#') not in seen and not any(other.startswith(name.rstrip('#')) for other in seen))
