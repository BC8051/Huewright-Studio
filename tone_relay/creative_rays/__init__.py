"""Creative Rays (Studio 2.4): the P8 volumetric light engine as a nondestructive Studio edit.

The engine in `core/` is the Creative Rays P8 research engine (Huewright Lighting Lab,
research/creative-rays-p8 @ 79f63a4) with three documented Studio changes (see core/VENDOR.md):
a 'custom' colour-wheel colour, an optional CIE Planckian Kelvin model and a colour-keyed
automatic-strength cache. With the P8 presets (kelvin_model 'p8') the output is bit-identical
to P8.

Pipeline position (see docs/studio/STUDIO-2.4-PIPELINE.md): the light field is solved from the
photo *before* colour grading and Lens Blur (the same image the depth and subject models see),
and composited on the graded frame before film grain. Depth and subject come from the Studio's
own pinned models (Depth Anything V2 Small, BiRefNet Lite / U²-Net-P); they are never re-inferred
from a processed frame.
"""
from __future__ import annotations

import colorsys
from concurrent.futures import CancelledError
import json
import logging
import math
import threading
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

SCHEMA = 'tonerelay.studio.rays/1'
MAX_LIGHTS = 4
KELVIN_RANGE = (2000, 12000)
KELVIN_PRESETS = ((3200, '鎢絲燈暖光'), (4500, '中性偏暖'), (5600, '日光閃燈'), (6500, '中性偏冷'), (8500, '冷色環境光'))
COLOR_PRESETS = (('#ffb46b', '琥珀'), ('#ff4d4d', '紅'), ('#ff9de2', '粉紫'), ('#9b6bff', '紫'),
                 ('#4d7cff', '藍'), ('#4dd8ff', '青'), ('#7dff9b', '綠'), ('#fff4d6', '暖白'))
MODES = ('window', 'forest', 'backlight', 'stage', 'top_column', 'smoke', 'ambient')
MODE_NAMES = {'window': '窗戶斜射光', 'forest': '森林穿透光', 'backlight': '逆光太陽', 'stage': '舞台聚光燈',
              'top_column': '頂部光柱', 'smoke': '室內煙霧光', 'ambient': '柔和環境光'}
LOOKS = ('natural', 'dramatic')
_LOG = logging.getLogger(__name__)


def _core():
    from .core import light8, modes, params8
    return light8, modes, params8


@lru_cache(maxsize=64)
def _scene(text):
    _, _, params8 = _core()
    return params8.Scene.from_json(text)


@dataclass(frozen=True)
class RaysEdit:
    """Stored in Optics.rays. `scene` is the canonical engine JSON (1–4 lights)."""
    enabled: bool = False
    scene: str = ''

    @property
    def active(self):
        return bool(self.enabled and self.scene)

    def parsed(self):
        return _scene(self.scene) if self.scene else None

    def with_scene(self, scene):
        return replace(self, scene=scene.validated().to_json())


def default_scene(mode='window', look='natural'):
    _, modes, _ = _core()
    return modes.scene_for(mode, look)


def preset_light(mode, look='natural'):
    _, modes, _ = _core()
    return modes.light_for(mode, look, beam_rule=2)


def new_edit(mode='window', look='natural'):
    # (3.1: small subjects are protected too, and beams begin without white dots. Rays that a photo has already keep the rules
    # they were made with)
    return RaysEdit(True, default_scene(mode, look).with_(subject_rule=2).with_light(0, beam_rule=2).to_json())


def idle_controls(light):
    """The names of the light's fields that change nothing in the picture as the light is: not a list per mode but what the
    engine reads (light8.to_rays7, engine.scatter_stage). Measured for every mode and look: docs/studio/RELIGHT-V2.md."""
    from .core.light8 import resolved_emitter
    emitter, idle = resolved_emitter(light), set()
    if emitter == 'photo':                                  # the bright areas have their own size and shape
        idle.add('source_size')
    if emitter not in ('photo', 'both'):
        idle.add('threshold')
    if light.texture <= 0.:                                 # streaks are drawn into lamps only
        idle |= {'beam_count', 'beam_width'}
    elif not light.beam_count:
        idle.add('beam_width')
    if light.divergence >= 1. and light.spread >= 359.5:    # from one point to all sides: there is no direction
        idle.add('direction')
    return idle


def small_subject(image, subject):
    """Whether the matte is one that lights made before 3.1 ignore, and holds a subject that `subject_rule` 2 protects."""
    if subject is None:
        return False
    light8, _, _ = _core()
    known = light8._inputs(image, light8.Aux8(subject=subject), light8.PARTS, 2)
    return bool(known['keep'] is not None and known['small'])


def encode_rays(edit):
    return {'schema': SCHEMA, 'enabled': bool(edit.enabled), 'scene': edit.scene}


def decode_rays(data):
    """An unreadable record turns the tool off; it never blocks the catalog."""
    if not data:
        return RaysEdit()
    try:
        if isinstance(data, dict) and data.get('schema', SCHEMA) != SCHEMA:
            raise ValueError('unsupported rays schema')
        text = data['scene'] if isinstance(data, dict) else str(data)
        if not text:
            return RaysEdit(bool(data.get('enabled', False)) if isinstance(data, dict) else False, '')
        scene = _scene(text if isinstance(text, str) else json.dumps(text))
        return RaysEdit(bool(data.get('enabled', True)) if isinstance(data, dict) else True, scene.to_json())
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        _LOG.warning('Creative Rays record ignored: %s', error)
        return RaysEdit()


# ------------------------------------------------------------------ light list operations
def set_light(edit, index, **fields):
    scene = edit.parsed()
    return edit.with_scene(scene.with_light(index, **fields))


def set_scene(edit, **fields):
    return edit.with_scene(edit.parsed().with_(**fields))


def add_light(edit, mode=None, look=None):
    scene = edit.parsed()
    if len(scene.lights) >= MAX_LIGHTS:
        return edit
    mode = mode or scene.lights[-1].mode
    light = preset_light(mode, look or scene.look)
    # A second light starts beside the first one, not on top of it.
    light = light.with_(x=min(3., light.x + .2 * len(scene.lights)), seed=light.seed + 11 * len(scene.lights))
    return edit.with_scene(replace(scene, lights=scene.lights + (light,)))


def duplicate_light(edit, index):
    scene = edit.parsed()
    if len(scene.lights) >= MAX_LIGHTS:
        return edit
    light = scene.lights[index]
    light = light.with_(x=min(3., light.x + .08), y=min(3., light.y + .08), seed=light.seed + 101)
    return edit.with_scene(replace(scene, lights=scene.lights + (light,)))


# ------------------------------------------------------------------ lamp beam width (stage, top column)
# The engine has no single "width": a cone lamp is cut by `spread`, and a near-parallel column is cut by
# `spread` AND by the size of its source disc, so widening one alone stops at the other (measured: the top
# column stays about 60 px of 600 wide for any spread above 30° while source_size is .08). These helpers move
# what has to move together. Nothing in core/ changes; the values are ordinary Light fields.
COLUMN_SPREAD_PER_PERCENT = 1.8        # band width = spread / 180 of the frame diagonal → 1 % = 1.8°
COLUMN_SOURCE_PER_SPREAD = .08 / 18.   # the top-column preset's own proportion (source .08 at spread 18°)
WIDTH_RANGE = {'column': (1., 100.), 'cone': (2., 160.)}


def has_beam_width(light):
    """Lamps whose beam the user shapes: the cone emitters (舞台聚光燈, 頂部光柱)."""
    return light is not None and light.emitter == 'cone'


def beam_kind(light):
    """'column' (near-parallel band, width in % of the frame diagonal) or 'cone' (opening angle in degrees):
    the engine's own split at divergence .5."""
    return 'column' if light.divergence < .5 else 'cone'


def beam_width(light):
    return light.spread / COLUMN_SPREAD_PER_PERCENT if beam_kind(light) == 'column' else light.spread


def beam_width_fields(light, value):
    """Light fields for a beam of this width (same units as beam_width)."""
    kind = beam_kind(light)
    low, high = WIDTH_RANGE[kind]
    value = min(max(float(value), low), high)
    if kind == 'cone':
        return {'spread': value}
    spread = value * COLUMN_SPREAD_PER_PERCENT
    return {'spread': spread, 'source_size': min(.5, max(.005, spread * COLUMN_SOURCE_PER_SPREAD))}


def remove_light(edit, index):
    scene = edit.parsed()
    if len(scene.lights) <= 1:
        return replace(edit, enabled=False)
    lights = scene.lights[:index] + scene.lights[index + 1:]
    return edit.with_scene(replace(scene, lights=lights))


def change_mode(edit, index, mode, look=None):
    """New mode for one light: its preset parameters, keeping position, direction, intensity and colour."""
    scene = edit.parsed()
    old = scene.lights[index]
    fresh = preset_light(mode, look or scene.look)
    keep = dict(x=old.x, y=old.y, direction=old.direction, intensity_ev=old.intensity_ev, enabled=old.enabled)
    if old.color_mode == 'custom' or old.kelvin_model == 'cie':
        keep.update(color_mode=old.color_mode, temperature=old.temperature, kelvin_model=old.kelvin_model,
                    light_hue=old.light_hue, light_sat=old.light_sat, tint=old.tint)
    return edit.with_scene(scene.with_light(index, **{**_asdict(fresh), **keep}))


def reset_colour(edit, index):
    """Back to this light's preset colour (the mode's own temperature / gel), position untouched."""
    scene = edit.parsed()
    fresh = preset_light(scene.lights[index].mode, scene.look)
    return set_light(edit, index, color_mode=fresh.color_mode, temperature=fresh.temperature, tint=fresh.tint,
                     light_hue=fresh.light_hue, light_sat=fresh.light_sat, kelvin_model=fresh.kelvin_model)


def preset_temperature(mode, look='natural'):
    return preset_light(mode, look).temperature


def _asdict(light):
    from dataclasses import asdict
    return asdict(light)


# ------------------------------------------------------------------ colour helpers (UI)
def light_rgb(light):
    """Display colour of a light (encoded sRGB 0..1), for swatches and handles."""
    from .core.color import light_colour, linear_to_srgb
    c = np.asarray(light_colour(light), np.float32)
    c = c / max(float(c.max()), 1e-6)
    return tuple(float(v) for v in linear_to_srgb(c))


def kelvin_shown(light):
    """Kelvin the slider shows. A P8 preset colour is shown as its nearest Planckian CCT, so switching it
    to the CIE model at that value keeps the colour within the reported Δuv."""
    if light.kelvin_model == 'cie':
        return float(light.temperature)
    return equivalent_cie_kelvin(float(light.temperature))


@lru_cache(maxsize=512)
def equivalent_cie_kelvin(p8_kelvin):
    from .core.color import cie_kelvin_rgb, kelvin_rgb
    target = _uv(kelvin_rgb(p8_kelvin))
    best, error = p8_kelvin, 1e9
    lo, hi = 1667., 25000.
    for _ in range(3):
        grid = np.geomspace(lo, hi, 64)
        errors = [math.dist(_uv(cie_kelvin_rgb(t)), target) for t in grid]
        k = int(np.argmin(errors))
        if errors[k] < error:
            best, error = float(grid[k]), errors[k]
        lo, hi = float(grid[max(0, k - 1)]), float(grid[min(len(grid) - 1, k + 1)])
    return round(best / 10.) * 10.


def p8_kelvin_offset(p8_kelvin):
    """Δuv between the P8 colour and its CIE equivalent (documented precision of the P8 model)."""
    from .core.color import cie_kelvin_rgb, kelvin_rgb
    return math.dist(_uv(kelvin_rgb(p8_kelvin)), _uv(cie_kelvin_rgb(equivalent_cie_kelvin(p8_kelvin))))


def _uv(rgb):
    r, g, b = rgb
    x = .4124564 * r + .3575761 * g + .1804375 * b
    y = .2126729 * r + .7151522 * g + .0721750 * b
    z = .0193339 * r + .1191920 * g + .9503041 * b
    d = x + 15 * y + 3 * z
    return 4 * x / d, 6 * y / d


def hex_to_hs(text):
    text = text.strip().lstrip('#')
    if len(text) == 3:
        text = ''.join(c * 2 for c in text)
    if len(text) != 6:
        raise ValueError('HEX color must have 6 digits')
    r, g, b = (int(text[i:i + 2], 16) / 255. for i in (0, 2, 4))
    return rgb_to_hs(r, g, b)


def rgb_to_hs(r, g, b):
    """Hue (deg) and saturation of an encoded sRGB colour. Its brightness is not used: intensity is its own
    control, so #402000 and #ff8000 give the same light colour."""
    h, s, v = colorsys.rgb_to_hsv(min(max(r, 0.), 1.), min(max(g, 0.), 1.), min(max(b, 0.), 1.))
    return (h * 360.) % 360., (s if v > 0 else 0.)


def hs_to_hex(hue, sat):
    r, g, b = colorsys.hsv_to_rgb((hue % 360.) / 360., min(max(sat, 0.), 1.), 1.)
    return '#%02x%02x%02x' % tuple(round(c * 255) for c in (r, g, b))


def hs_to_rgb255(hue, sat):
    r, g, b = colorsys.hsv_to_rgb((hue % 360.) / 360., min(max(sat, 0.), 1.), 1.)
    return tuple(round(c * 255) for c in (r, g, b))


# ------------------------------------------------------------------ native core / rendering
def status():
    """(available, text) for the backend line; never raises."""
    try:
        from .core import native
        info = native.info()
        return True, f"Creative Rays CPU · C core v{info['version']} · {info['threads']} threads"
    except Exception as error:      # noqa: BLE001 - shown to the user, tool disabled
        return False, 'Creative Rays 原生核心無法載入：{error}'.format(error=f'{type(error).__name__}: {error}')


QUALITY = {'live': 'drag', 'preview': 'preview', 'final': 'final'}


class _Slot:
    __slots__ = ('source', 'engine', 'aux_key', 'aux', 'lock', 'final')

    def __init__(self, source, final=False):
        self.source = source
        self.final = final
        self.lock = threading.Lock()
        self.engine = None
        self.aux_key = None
        self.aux = None


_LOCK = threading.Lock()
# Most recent first; strong reference to the analysed frame (identity check, no id reuse). 3.2: the light at the file's quality,
# which is worked out behind the preview (`prepare`), has a place and a lock of its own: the preview does not wait for it.
_SLOTS = []


def _slot(source, keep, final=False):
    with _LOCK:
        for i, slot in enumerate(_SLOTS):
            if slot.source is source and slot.final == final:
                _SLOTS.insert(0, _SLOTS.pop(i))
                return slot
        slot = _Slot(source, final)
        light8, _, _ = _core()
        slot.engine = light8.Engine8()
        if keep:
            _SLOTS.insert(0, slot)
            for kind, most in ((False, 3), (True, 2)):
                for old in [slot for slot in _SLOTS if slot.final == kind][most:]:
                    _SLOTS.remove(old)
        return slot


_NATIVE = None


def _native_ready():
    """False when the C core cannot be loaded or built here (the panel's backend line says why). A photo that
    carries a Creative Rays edit must still open, preview and export: before 2.8.1 the render raised."""
    global _NATIVE
    if _NATIVE is None:
        try:
            from .core import native
            native.lib()
            _NATIVE = True
        except Exception as error:      # noqa: BLE001 - missing library, no compiler, wrong architecture
            _LOG.warning('Creative Rays skipped, native core unavailable: %s: %s', type(error).__name__, error)
            _NATIVE = False
    return _NATIVE


def clear_cache():
    with _LOCK:
        _SLOTS.clear()


def _aux(slot, depth, subject):
    light8, _, _ = _core()
    key = (None if depth is None else (id(depth), depth.shape), None if subject is None else (id(subject), subject.shape))
    if slot.aux_key != key:
        slot.aux = light8.Aux8(depth=depth, subject=subject, rev=hash(key) & 0xffff)
        slot.aux_key = key
    return slot.aux


def prepared(source, edit, depth, subject):
    """Whether the light of `edit` is there at the file's quality for the window's frame `source` (`prepare`). Never waits."""
    with _LOCK:
        slot = next((slot for slot in _SLOTS if slot.source is source and slot.final), None)
    if slot is None or not slot.lock.acquire(blocking=False):
        return False
    try:
        return slot.engine.solved(source, edit.parsed(), _aux(slot, depth, subject), QUALITY['final'])
    finally:
        slot.lock.release()


def prepare(source, edit, depth, subject, stopped):
    """Work the light out at the file's quality and keep it, for the next frames of the window. For a thread in the background;
    `stopped()` ends it before its next long step (CancelledError)."""
    if not edit.active or not _native_ready():
        return

    def step():
        if stopped():
            raise CancelledError('creative rays')
    slot = _slot(source, True, final=True)
    with slot.lock:
        step()
        slot.engine.field(source, edit.parsed(), _aux(slot, depth, subject), QUALITY['final'], step=step)


def render(graded, source, edit, *, depth=None, subject=None, quality='final', freeze_auto=False, keep=True):
    """Composite the edit's light on `graded` (H×W×3 uint16 sRGB). The light field is solved from
    `source` (the unprocessed frame the depth / subject maps belong to) and cached per source frame,
    so colour, intensity and opacity changes only re-run the composite."""
    if not edit.active:
        return graded
    if not _native_ready():
        return graded            # no native core on this machine: the photo is shown and exported without the light
    light8, _, _ = _core()
    scene = edit.parsed()
    slot = _slot(source, keep, final=quality == 'final')
    with slot.lock:
        return _render_locked(slot, graded, source, scene, depth, subject, quality, freeze_auto)


def _render_locked(slot, graded, source, scene, depth, subject, quality, freeze_auto):
    light8, _, _ = _core()
    result = slot.engine.field(source, scene, _aux(slot, depth, subject), QUALITY.get(quality, quality), freeze_auto=freeze_auto)
    out, _ = slot.engine.composite(np.ascontiguousarray(graded), result, scene, 'rgb16')
    return out


def analysis_inputs(image, cache=None, *, gpu=True, progress=None):
    """(depth nearness, subject alpha) at the frame's size, exactly as the P8 assist prepared them:
    Depth Anything V2 Small (518 px, p4/p96 scaling) resized cubic, and the subject model's raw
    probability resized linear (BiRefNet Lite when installed; otherwise the bundled U²-Net-P, which
    P8 never used). Either may be None (rays still render, with less occlusion help). Cached in the
    caller's AI cache, keyed by the frame object."""
    import cv2
    key = id(image), image.shape
    if cache is not None and cache.get('_rays_aux_key') == key and '_rays_aux' in cache:
        return cache['_rays_aux']
    h, w = image.shape[:2]
    depth = subject = None
    try:
        from ..depth import depth_map
        if progress:
            progress('創意光束 · 估計深度')
        d, _ = depth_map(image, gpu=gpu, cache=cache)
        depth = np.clip(cv2.resize(np.asarray(d, np.float32), (w, h), interpolation=cv2.INTER_CUBIC), 0, 1)
    except CancelledError:           # (the preview was given up: not an answer to be kept)
        raise
    except Exception as error:       # noqa: BLE001 - optional occlusion help
        _LOG.warning('Creative Rays: depth unavailable: %s', error)
    try:
        from ..ai_masks import subject_probability
        if progress:
            progress('創意光束 · 主體遮罩')
        probability, _, _ = subject_probability(image, gpu=gpu)
        subject = np.clip(cv2.resize(np.asarray(probability, np.float32), (w, h), interpolation=cv2.INTER_LINEAR), 0, 1)
    except CancelledError:
        raise
    except Exception as error:       # noqa: BLE001
        _LOG.warning('Creative Rays: subject matte unavailable: %s', error)
    result = depth, subject
    if cache is not None:
        cache['_rays_aux_key'], cache['_rays_aux'] = key, result
    return result
