"""Photographic presets, each in a natural and a dramatic look.

A preset is a full engine parameter set (emitter, geometry, texture statistics, separation,
protection, colour), not a colour filter. P6's nine presets are kept (same emitter / geometry choices)
with P7 texture, separation and protection settings; `apply(name, look='natural'|'dramatic', …)`
places the source and applies the look.

natural  — beams read as light in the air of the photo: moderate intensity, high separation (no fog),
           veil kept out of darks and near depth, material colour protected, black-body light colour.
dramatic — stronger, longer, more defined beams, more haze and glow, creative colour allowed where it
           makes sense (stage). Still no blanket brightening: separation stays on.
"""
from __future__ import annotations

from .params import Rays

COMMON = dict(irregularity=.6, width_var=.55, length_var=.35, beam_gaps=.25, medium=.3, medium_scale=.5,
              separation=.55, falloff_power=.4, material_protect=.65, veil_dark_keep=.85, near_veil=.15,
              fg_dark_keep=.6, depth_trust=1., occlude_feather=.3)

PRESETS = {
    'forest_sun': dict(mode='auto', divergence=1., threshold=.84, knee=.12, hdr_boost=2., length=.9, decay=1.6,
                       texture=.45, beam_count=18, beam_width=.15, shimmer=.25, density=1., haze=0., glow=.05,
                       temperature=4600., dark_keep=.85, dark_level=.22, source_chroma=.1, chroma_gate=1.,
                       softness=.2, intensity_ev=-1.2, distance_falloff=.5, subject_protect=.8, fg_mix=.25,
                       irregularity=.7, length_var=.4, beam_gaps=.3, medium=.35, separation=.6,
                       spread=240., cone_softness=.7),
    'leaf_beams': dict(mode='both', gobo='leaves', source_size=.09, source_ev=-1., divergence=1., threshold=.78,
                       knee=.1, hdr_boost=2., length=.9, decay=1., texture=.4, beam_count=30, beam_width=.12,
                       shimmer=.35, density=.9, haze=.02, glow=.1, temperature=4900., dark_keep=.8, dark_level=.2,
                       source_chroma=.05, softness=.12, intensity_ev=-1.2, distance_falloff=.2, fg_mix=.25,
                       irregularity=.75, width_var=.65, length_var=.45, beam_gaps=.35, spread=240., cone_softness=.7),
    'window_light': dict(mode='both', gobo='window', source_size=.12, source_ev=-.5, gobo_cols=3, gobo_rows=2,
                         gobo_bar=.1, gobo_aspect=.7, divergence=.04, threshold=.55, knee=.1, length=.85, decay=.8,
                         texture=.12, beam_count=7, shimmer=.15, density=.55, haze=.04, glow=0., temperature=5400.,
                         dark_keep=.55, dark_level=.1, source_chroma=.2, softness=.15, intensity_ev=-1.,
                         distance_falloff=0., fg_mix=.3, irregularity=.5, length_var=.2, beam_gaps=.15,
                         medium=.35, separation=.5, veil_dark_keep=.95, fg_dark_keep=.75),
    'stained_glass': dict(mode='auto', divergence=.35, threshold=.55, knee=.12, hdr_boost=1.5, length=.8, decay=.9,
                          texture=.1, beam_count=8, shimmer=.1, density=.6, haze=.04, glow=.1, temperature=6000.,
                          source_chroma=1., chroma_gate=.3, dark_keep=.5, dark_level=.12, softness=.2,
                          intensity_ev=-1., distance_falloff=.1, length_var=.25, beam_gaps=.15,
                          material_protect=.5),
    'portrait_backlight': dict(mode='both', gobo='none', source_size=.05, source_ev=-.5, divergence=1.,
                               threshold=.8, knee=.1, hdr_boost=2., length=.75, decay=1.5, texture=.5,
                               beam_count=14, beam_width=.22, shimmer=.25, density=1., haze=.02, glow=.18,
                               temperature=4200., dark_keep=.7, dark_level=.18, subject_protect=.95, fg_mix=.15,
                               source_chroma=.15, softness=.22, intensity_ev=-1.1, distance_falloff=.35,
                               irregularity=.75, width_var=.6, length_var=.45, beam_gaps=.3, medium=.35,
                               separation=.65, material_protect=.75, veil_dark_keep=.95),
    'stage_spot': dict(mode='manual', gobo='iris', source_size=.02, divergence=1., spread=34., cone_softness=.45,
                       length=1., decay=.5, texture=.3, beam_count=10, beam_width=.35, shimmer=.35, density=.5,
                       haze=.08, glow=.3, temperature=6800., dark_keep=.6, dark_level=.2, intensity_ev=-.1,
                       distance_falloff=.25, subject_protect=.6, fg_mix=.2, irregularity=.55, length_var=.25,
                       medium=.45, medium_scale=.4, separation=.45, veil_dark_keep=.9, fg_dark_keep=.85,
                       material_protect=.7),
    'dreamy_soft': dict(mode='auto', divergence=1., threshold=.55, knee=.15, length=.75, decay=1.2, texture=.15,
                        beam_count=10, density=.3, haze=.35, glow=.7, softness=.7, temperature=5000., tint=-.1,
                        dark_keep=.4, dark_level=.12, subject_protect=.7, blend='screen', intensity_ev=-.3,
                        distance_falloff=.4, separation=.15, veil_dark_keep=.6, beam_gaps=.1, medium=.2),
    'cinematic_diagonal': dict(mode='manual', gobo='leaves', source_size=.2, divergence=.12, length=1., decay=1.2,
                               texture=.5, beam_count=9, beam_width=.3, shimmer=.55, density=.8, haze=.04, glow=0.,
                               temperature=4000., dark_keep=.5, dark_level=.12, intensity_ev=-.4, source_ev=0.,
                               softness=.35, distance_falloff=.5, fg_mix=.3, irregularity=.8, width_var=.7,
                               length_var=.4, beam_gaps=.3),
    'night_fog': dict(mode='both', gobo='none', source_size=.015, divergence=1., threshold=.8, knee=.1, length=.7,
                      decay=1.4, texture=.2, beam_count=12, shimmer=.45, density=.4, haze=.25, glow=.45,
                      temperature=3300., dark_keep=.35, dark_level=.1, intensity_ev=-3., distance_falloff=.8,
                      separation=.3, veil_dark_keep=.5, medium=.5, medium_scale=.6),
}

# dramatic look: relative changes applied on top of the natural preset
# (forest presets aim their rays downward: a 240° soft cone around `direction` removes the sideways /
#  upward spokes that a full 360° sun produced across the canopy in P6)
DRAMATIC = dict(d_intensity_ev=+.75, d_length=+.1, d_density=+.1, haze_mul=1.8, glow_mul=1.3, d_separation=+.1,
                d_texture=+.1)
DRAMATIC_EXTRA = {
    'stage_spot': dict(color_mode='creative', light_hue=205., light_sat=.35),
    'night_fog': dict(color_mode='creative', light_hue=28., light_sat=.25),
}

NAMES_ZH = {
    'forest_sun': '森林陽光', 'leaf_beams': '樹葉間光束', 'window_light': '室內窗光', 'stained_glass': '教堂彩窗',
    'portrait_backlight': '人像逆光', 'stage_spot': '舞台聚光燈', 'dreamy_soft': '夢幻柔光',
    'cinematic_diagonal': '電影感斜向光', 'night_fog': '夜間霧光',
}
LOOK_ZH = {'natural': '自然', 'dramatic': '戲劇化'}


def params_for(name, look='natural'):
    kw = dict(COMMON)
    kw.update(PRESETS[name])
    if look == 'dramatic':
        d = DRAMATIC
        kw['intensity_ev'] = kw.get('intensity_ev', 0.) + d['d_intensity_ev']
        kw['length'] = min(1., kw.get('length', .75) + d['d_length'])
        kw['density'] = min(1., kw.get('density', .5) + d['d_density'])
        kw['haze'] = min(1., kw.get('haze', .08) * d['haze_mul'])
        kw['glow'] = min(1., kw.get('glow', .2) * d['glow_mul'])
        kw['separation'] = min(1., kw.get('separation', .5) + d['d_separation'])
        kw['texture'] = min(1., kw.get('texture', .3) + d['d_texture'])
        kw.update(DRAMATIC_EXTRA.get(name, {}))
    elif look != 'natural':
        raise ValueError(look)
    return kw


def apply(name, x=None, y=None, direction=None, look='natural', **overrides) -> Rays:
    kw = params_for(name, look)
    for k, v in (('x', x), ('y', y), ('direction', direction)):
        if v is not None:
            kw[k] = v
    kw.update(overrides)
    return Rays(**kw).validated()
