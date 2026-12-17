"""Creative Rays P7 parameters: one flat, bounded, JSON-replayable record.

Schema `tonerelay.p7.rays/1` = every P6 field (same meaning, same bounds) plus the P7 fields
marked NEW. Every field is clamped to its range, unknown fields are rejected, and
`from_json(to_json(p)) == p` exactly. A P6 record (`tonerelay.p6.rays/1`) loads with the P7 fields at
their defaults (`from_json(..., allow_p6=True)`).

Coordinates: x, y in image fractions (0..1 inside the frame, -2..3 allowed: off-frame sources).
Angles in degrees, image convention (0 = +x, 90 = +y down).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, replace

SCHEMA = 'tonerelay.p7.rays/1'
SCHEMA_P6 = 'tonerelay.p6.rays/1'

MODES = ('auto', 'manual', 'both')
GOBOS = ('none', 'window', 'blinds', 'leaves', 'iris')
BLENDS = ('add', 'screen')
COLOR_MODES = ('natural', 'creative')

BOUNDS = {
    # ---- P6 (unchanged) ----
    'mode': MODES, 'x': (-2., 3.), 'y': (-2., 3.), 'direction': (-360., 360.),
    'divergence': (0., 1.), 'spread': (2., 360.), 'cone_softness': (0., 1.),
    'source_size': (0., .5), 'source_ev': (-6., 6.),
    'gobo': GOBOS, 'gobo_cols': (1, 12), 'gobo_rows': (1, 12), 'gobo_bar': (0., .4),
    'gobo_aspect': (.2, 5.), 'gobo_angle': (-180., 180.),
    'threshold': (0., 1.), 'knee': (.005, .5), 'hdr_boost': (0., 8.),
    'source_chroma': (0., 1.), 'chroma_gate': (0., 1.),
    'length': (0., 1.), 'decay': (0., 4.), 'distance_falloff': (0., 4.),
    'beam_count': (0, 96), 'beam_width': (0., 1.), 'texture': (0., 1.), 'shimmer': (0., 1.), 'seed': (0, 2 ** 31 - 1),
    'intensity_ev': (-10., 8.), 'density': (0., 1.), 'haze': (0., 1.), 'glow': (0., 1.),
    'temperature': (1500., 15000.), 'tint': (-1., 1.), 'softness': (0., 1.),
    'dark_keep': (0., 1.), 'dark_level': (.01, .6), 'subject_protect': (0., 1.),
    'fg_mix': (0., 1.), 'depth_cut': (0., 1.), 'feather': (0., 1.),
    'opacity': (0., 1.), 'blend': BLENDS, 'shoulder': (0., 1.),
    'physical_mix': (0., 1.),
    # ---- NEW in P7 ----
    # beam structure
    'irregularity': (0., 1.),      # beam spacing: 0 = even, 1 = clustered (gamma-gap process)
    'width_var': (0., 1.),         # per-beam width spread (log-normal)
    'length_var': (0., 1.),        # per-beam length spread (per-ray decay)
    'beam_gaps': (0., 1.),         # local occlusion of beams by an unseen medium (2-D, emitter side)
    'medium': (0., 1.),            # density variation of the air along the beams (2-D, multiplicative)
    'medium_scale': (0., 1.),      # size of medium patches (0 fine → 1 large)
    'separation': (0., 1.),        # beam vs veil: remove the local floor under beams
    'falloff_power': (0., 3.),     # long-distance attenuation (1 + 4 r)^-k on top of exp falloff
    # colour
    'color_mode': COLOR_MODES,
    'light_hue': (0., 360.), 'light_sat': (0., 1.),   # creative mode only
    'material_protect': (0., 1.),  # saturated materials: added light → illumination of the material
    # protection
    'veil_dark_keep': (0., 1.),    # dark keep for the veil/haze part (beams use dark_keep)
    'near_veil': (0., 1.),         # share of veil allowed on near depth (beams use fg_mix)
    'fg_dark_keep': (0., 1.),      # dark AND near (audience silhouettes, dark foliage close up)
    'depth_trust': (0., 1.),       # scales every depth-driven effect (weak/wrong AI depth → lower)
    'occlude_feather': (0., 1.),   # softens occluders before they cast ray shadows
}

INTS = {'gobo_cols', 'gobo_rows', 'beam_count', 'seed'}
P7_FIELDS = ('irregularity', 'width_var', 'length_var', 'beam_gaps', 'medium', 'medium_scale', 'separation',
             'falloff_power', 'color_mode', 'light_hue', 'light_sat', 'material_protect', 'veil_dark_keep',
             'near_veil', 'fg_dark_keep', 'depth_trust', 'occlude_feather')


@dataclass(frozen=True)
class Rays:
    mode: str = 'auto'
    x: float = .5
    y: float = .1
    direction: float = 90.
    divergence: float = 1.
    spread: float = 360.
    cone_softness: float = .5
    source_size: float = .03
    source_ev: float = 0.
    gobo: str = 'none'
    gobo_cols: int = 2
    gobo_rows: int = 2
    gobo_bar: float = .08
    gobo_aspect: float = .7
    gobo_angle: float = 0.
    threshold: float = .62
    knee: float = .12
    hdr_boost: float = 1.5
    source_chroma: float = .3
    chroma_gate: float = 1.
    length: float = .75
    decay: float = .8
    distance_falloff: float = .3
    beam_count: int = 16
    beam_width: float = .3
    texture: float = .3
    shimmer: float = .25
    seed: int = 7
    intensity_ev: float = 0.
    density: float = .5
    haze: float = .08
    glow: float = .2
    temperature: float = 5600.
    tint: float = 0.
    softness: float = .25
    dark_keep: float = .5
    dark_level: float = .14
    subject_protect: float = .85
    fg_mix: float = .35
    depth_cut: float = .62
    feather: float = .5
    opacity: float = 1.
    blend: str = 'add'
    shoulder: float = 1.
    physical_mix: float = 0.
    # P7
    irregularity: float = .6
    width_var: float = .5
    length_var: float = .35
    beam_gaps: float = .25
    medium: float = .3
    medium_scale: float = .5
    separation: float = .5
    falloff_power: float = .4
    color_mode: str = 'natural'
    light_hue: float = 30.
    light_sat: float = 0.
    material_protect: float = .6
    veil_dark_keep: float = .85
    near_veil: float = .2
    fg_dark_keep: float = .6
    depth_trust: float = 1.
    occlude_feather: float = .3

    def validated(self) -> 'Rays':
        out = {}
        for f in fields(self):
            v = getattr(self, f.name)
            b = BOUNDS[f.name]
            if isinstance(b[0], str):
                if v not in b:
                    raise ValueError(f'{f.name}={v!r} not in {b}')
                out[f.name] = v
                continue
            if f.name in INTS:
                v = int(round(float(v)))
                out[f.name] = int(min(max(v, b[0]), b[1]))
            else:
                v = float(v)
                if v != v:
                    raise ValueError(f'{f.name} is NaN')
                out[f.name] = float(min(max(v, b[0]), b[1]))
        return Rays(**out)

    def to_dict(self):
        return {'schema': SCHEMA, **asdict(self.validated())}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(',', ':'))

    @staticmethod
    def from_json(text, allow_p6=True) -> 'Rays':
        raw = json.loads(text) if isinstance(text, (str, bytes)) else dict(text)
        schema = raw.pop('schema', SCHEMA)
        if schema not in (SCHEMA,) + ((SCHEMA_P6,) if allow_p6 else ()):
            raise ValueError(f'wrong schema {schema!r}')
        names = {f.name for f in fields(Rays)}
        unknown = set(raw) - names
        if unknown:
            raise ValueError(f'unknown fields: {sorted(unknown)}')
        return Rays(**raw).validated()

    def with_(self, **kw) -> 'Rays':
        return replace(self, **kw).validated()


DEFAULTS = Rays()
