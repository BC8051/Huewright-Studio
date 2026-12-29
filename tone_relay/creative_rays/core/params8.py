"""Creative Rays P8 parameters: a scene = several lights + shared protection / output settings.

Schemas `tonerelay.p8.light/1`, `tonerelay.p8.scene/1`. Every field bounded and clamped, unknown fields
rejected, JSON round trip exact. Coordinates as P6/P7 (image fractions, −2..3 = off-frame); angles in
degrees, image convention (0 = +x, 90 = +y down).

Physical meaning (2.5-D single-scattering approximation, see light8.py): `density` scales the
scattering coefficient σs of the air, `haze` the view-path extinction σt used for depth-aware
transmittance, `extinction` the Beer-Lambert loss along the beam, `phase_g` the Henyey-Greenstein
asymmetry, `angular_size` the source's angular diameter (penumbra). All are *photographic controls on an
estimate from one photo*, not measured physical quantities.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, replace

LIGHT_SCHEMA = 'tonerelay.studio.rays.light/2'
SCENE_SCHEMA = 'tonerelay.studio.rays.scene/2'
# Studio 2.4: P8 research scenes (schema /1) are still read; they carry no kelvin_model and keep the P8 colour.
P8_LIGHT_SCHEMAS = ('tonerelay.p8.light/1', LIGHT_SCHEMA)
P8_SCENE_SCHEMAS = ('tonerelay.p8.scene/1', SCENE_SCHEMA)

MODES = ('window', 'forest', 'backlight', 'stage', 'top_column', 'smoke', 'ambient')
EMITTERS = ('auto', 'photo', 'gobo', 'cone', 'both')   # auto: photo inside the frame, gobo outside
GOBOS = ('none', 'window', 'blinds', 'leaves', 'iris')
COLOR_MODES = ('natural', 'creative', 'custom')   # Studio 2.4 adds 'custom' (colour wheel)
KELVIN_MODELS = ('p8', 'cie')                      # 'p8' = P8 three-wavelength colour (presets); 'cie' = Planckian locus

LIGHT_BOUNDS = {
    'mode': MODES, 'enabled': (0, 1), 'emitter': EMITTERS,
    'x': (-2., 3.), 'y': (-2., 3.), 'direction': (-360., 360.), 'toward_camera': (-1., 1.),
    'divergence': (0., 1.), 'spread': (2., 360.), 'cone_softness': (0., 1.),
    'source_size': (0., .5), 'angular_size': (0., 20.), 'penumbra': (0., 3.),
    'gobo': GOBOS, 'gobo_cols': (1, 12), 'gobo_rows': (1, 12), 'gobo_bar': (0., .4), 'gobo_aspect': (.2, 5.),
    'gobo_angle': (-180., 180.),
    'threshold': (0., 1.), 'knee': (.005, .5), 'hdr_boost': (0., 8.), 'source_chroma': (0., 1.),
    'occluder_dark': (0., 1.),
    'length': (0., 1.), 'beam_count': (0, 96), 'irregularity': (0., 1.), 'beam_width': (0., 1.),
    'beam_softness': (0., 1.), 'texture': (0., 1.), 'length_var': (0., 1.),
    'separation': (0., 1.), 'density': (0., 4.), 'haze': (0., 4.), 'auto_density': (-1., 4.), 'auto_haze': (-1., 4.), 'auto_surface': (-1., 2.),
    'auto_density_var': (-1., 1.), 'auto_threshold': (-1., 1.), 'extinction': (0., 4.), 'phase_g': (-.2, .95),
    'density_var': (0., 1.), 'density_scale': (0., 1.), 'ground_fog': (0., 1.),
    'air': (0., 2.), 'surface': (0., 2.), 'subject_light': (0., 1.), 'silhouette_keep': (0., 1.),
    'temperature': (1500., 15000.), 'tint': (-1., 1.), 'color_mode': COLOR_MODES, 'light_hue': (0., 360.),
    'light_sat': (0., 1.), 'kelvin_model': KELVIN_MODELS,
    'intensity_ev': (-6., 6.), 'auto_strength': (0, 1), 'target': (.002, .08),
    'seed': (0, 2 ** 31 - 1), 'beam_rule': (1, 2),
}
SCENE_BOUNDS = {
    'subject_protect': (0., 1.), 'depth_trust': (0., 1.), 'depth_near': (.02, 1.), 'dark_keep': (0., 1.),
    'dark_level': (.01, .6), 'matte': (0, 1), 'material_protect': (0., 1.), 'fog_dim': (0., 1.),
    'shoulder': (0., 1.), 'opacity': (0., 1.), 'feather': (0., 1.), 'look': ('natural', 'dramatic'),
    'subject_rule': (1, 2),
}
# Studio 3.1: fields that 3.0.1 and before do not know. They refuse a scene with an unknown field, and the photo then has no
# light at all. These are written beside the scene, {"scene": <as 3.0.1 writes it>, "more": {...}}, and only when they
# are used: `from_json` of every released version reads the "scene" of such a record and draws it without them.
MORE_SCENE = ('subject_rule',)
MORE_LIGHT = ('auto_surface', 'auto_density_var', 'auto_threshold', 'beam_rule')
INTS = {'subject_rule', 'beam_rule', 'enabled', 'gobo_cols', 'gobo_rows', 'beam_count', 'seed', 'auto_strength', 'matte'}


def _clamp(obj, bounds):
    out = {}
    for f in fields(obj):
        if f.name == 'lights':
            continue
        v = getattr(obj, f.name)
        b = bounds[f.name]
        if isinstance(b[0], str):
            if v not in b:
                raise ValueError(f'{f.name}={v!r} not in {b}')
            out[f.name] = v
        elif f.name in INTS:
            out[f.name] = int(min(max(int(round(float(v))), b[0]), b[1]))
        else:
            v = float(v)
            if v != v:
                raise ValueError(f'{f.name} is NaN')
            out[f.name] = float(min(max(v, b[0]), b[1]))
    return out


@dataclass(frozen=True)
class Light:
    mode: str = 'window'
    enabled: int = 1
    emitter: str = 'gobo'
    x: float = .1
    y: float = .2
    direction: float = 30.
    toward_camera: float = 0.
    divergence: float = 0.
    spread: float = 360.
    cone_softness: float = .5
    source_size: float = .1
    angular_size: float = .6
    penumbra: float = 1.
    gobo: str = 'window'
    gobo_cols: int = 3
    gobo_rows: int = 2
    gobo_bar: float = .08
    gobo_aspect: float = .7
    gobo_angle: float = 0.
    threshold: float = .7
    knee: float = .1
    hdr_boost: float = 1.5
    source_chroma: float = .2
    occluder_dark: float = .5
    length: float = .85
    beam_count: int = 0
    irregularity: float = .6
    beam_width: float = .3
    beam_softness: float = .5
    texture: float = 0.
    length_var: float = .2
    separation: float = .3
    density: float = 1.
    haze: float = 1.
    extinction: float = .4
    phase_g: float = .3
    density_var: float = .35
    density_scale: float = .5
    ground_fog: float = 0.
    air: float = 1.
    surface: float = .5
    subject_light: float = .3
    silhouette_keep: float = .4
    temperature: float = 5400.
    tint: float = 0.
    color_mode: str = 'natural'
    light_hue: float = 30.
    light_sat: float = 0.
    kelvin_model: str = 'p8'
    intensity_ev: float = 0.
    auto_strength: int = 1
    target: float = .018
    seed: int = 7
    # Studio 2.8.1: the density and haze the automatic strength is solved at; below 0: at the light's own (P8).
    # Solved at its own, it brought the contrast back to the target after every change of the two sliders, which
    # then did next to nothing (and at density 0 tripled the light on the surfaces).
    auto_density: float = -1.
    auto_haze: float = -1.
    # Studio 3.1: the same for the three sliders added then: solved at the slider's own value, more light on the ground took
    # light out of the air, and an uneven haze made the whole light darker (up to 5 times, from one end to the other).
    auto_surface: float = -1.
    auto_density_var: float = -1.
    auto_threshold: float = -1.
    beam_rule: int = 1          # 1: P8; 2 (Studio 3.1): engine.reach, no white dots where a near-parallel beam begins

    def validated(self) -> 'Light':
        return Light(**_clamp(self, LIGHT_BOUNDS))

    def with_(self, **kw) -> 'Light':
        return replace(self, **kw).validated()

    def to_dict(self):
        data = {'schema': LIGHT_SCHEMA, **asdict(self.validated())}
        for name in ('auto_density', 'auto_haze'):      # (written only when used: earlier versions refuse new fields)
            if data[name] < 0:
                del data[name]
        for name in MORE_LIGHT:                         # (`Scene.more`)
            del data[name]
        return data

    @staticmethod
    def from_dict(raw) -> 'Light':
        raw = dict(raw)
        if raw.pop('schema', LIGHT_SCHEMA) not in P8_LIGHT_SCHEMAS:
            raise ValueError('wrong light schema')
        unknown = set(raw) - {f.name for f in fields(Light)}
        if unknown:
            raise ValueError(f'unknown light fields: {sorted(unknown)}')
        return Light(**raw).validated()


@dataclass(frozen=True)
class Scene:
    lights: tuple = field(default_factory=lambda: (Light(),))
    subject_protect: float = .9
    depth_trust: float = 1.
    depth_near: float = .12
    dark_keep: float = .25
    dark_level: float = .12
    matte: int = 1
    material_protect: float = .5
    fog_dim: float = 0.
    shoulder: float = 1.
    opacity: float = 1.
    feather: float = .5
    look: str = 'natural'
    subject_rule: int = 1       # 1: a matte below 2 % of the picture is ignored (P8); 2: light8.subject_parts

    def validated(self) -> 'Scene':
        if not 1 <= len(self.lights) <= 4:
            raise ValueError('1..4 lights')
        return Scene(lights=tuple(l.validated() for l in self.lights), **_clamp(self, SCENE_BOUNDS))

    def with_(self, **kw) -> 'Scene':
        return replace(self, **kw).validated()

    def with_light(self, i, **kw) -> 'Scene':
        ls = list(self.lights)
        ls[i] = ls[i].with_(**kw)
        return replace(self, lights=tuple(ls)).validated()

    def to_dict(self):
        """The scene as 3.0.1 and before know it (see `more`)."""
        v = self.validated()
        d = {k: getattr(v, k) for k in SCENE_BOUNDS if k not in MORE_SCENE}
        return {'schema': SCENE_SCHEMA, **d, 'lights': [l.to_dict() for l in v.lights]}

    def more(self):
        """The fields of 3.1 that are used: {field: value, 'lights': [{field: value} for each light]}, or {}."""
        v = self.validated()
        data = {k: getattr(v, k) for k in MORE_SCENE if getattr(v, k) != getattr(Scene, k)}
        lights = [{k: getattr(l, k) for k in MORE_LIGHT if getattr(l, k) != getattr(Light, k)} for l in v.lights]
        return {**data, 'lights': lights} if any(lights) else data

    def to_json(self):
        scene, more = self.to_dict(), self.more()
        return json.dumps({'scene': scene, 'more': more} if more else scene, sort_keys=True, separators=(',', ':'))

    @staticmethod
    def from_json(text) -> 'Scene':
        raw = json.loads(text) if isinstance(text, (str, bytes)) else dict(text)
        more = raw.get('more') if 'scene' in raw else None
        raw = dict(raw.get('scene', raw))
        if raw.pop('schema', SCENE_SCHEMA) not in P8_SCENE_SCHEMAS:
            raise ValueError('wrong scene schema')
        lights = tuple(Light.from_dict(l) for l in raw.pop('lights'))
        unknown = set(raw) - set(SCENE_BOUNDS)
        if unknown:
            raise ValueError(f'unknown scene fields: {sorted(unknown)}')
        if isinstance(more, dict):      # (what a later version adds here is left out: the light is drawn without it)
            raw.update({k: more[k] for k in MORE_SCENE if k in more})
            extra = more.get('lights')
            if isinstance(extra, list) and all(isinstance(item, dict) for item in extra):
                lights = tuple(replace(light, **{k: item[k] for k in MORE_LIGHT if k in item})
                               for light, item in zip(lights, extra + [{}] * len(lights)))
        return Scene(lights=lights, **raw).validated()
