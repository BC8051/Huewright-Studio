"""Seven light-effect modes, each a full Light parameter set (natural + dramatic), not one shared recipe.

| mode        | emitter                       | geometry                               | physics emphasis                       |
|-------------|-------------------------------|----------------------------------------|----------------------------------------|
| window      | gobo (window frame), finite   | parallel (sun), 0.55° source → penumbra | surface pools strong, mild forward g   |
| forest      | photo: canopy gaps only       | radial from the sun's vanishing point   | forward g .6, density variation, no    |
|             |                               | (perspective of parallel sun rays)     | synthetic spokes; dark canopy blocks   |
| backlight   | photo: sun / bright sky       | radial                                  | strong forward g .78 glow; shafts only |
|             |                               |                                        | where real occluders exist             |
| stage       | cone (iris), small source     | radial cone 30°                         | dense haze, uneven smoke, beam texture |
| top_column  | cone, near-parallel           | vertical shaft, pool on the floor       | surface pool, moderate haze            |
| smoke       | photo highlights + cone       | radial                                  | thick multi-scale smoke, ground fog,   |
|             |                               |                                        | slight scene dimming (Beer-Lambert)    |
| ambient     | photo highlights              | radial, 8° source (no hard shafts)      | soft glow, low contrast, weak phase    |

`target` is the perceptual beam strength (band-pass ΔY′ p95, the P6/P7 'visible beam strength' V) the
automatic strength aims for; `intensity_ev` is then relative to that level. Dramatic: ×2.2 target,
more density variation and haze. Natural targets follow the strength of the P7 natural presets on
the 19 P7 scenes (V′ ≈ .03–.10, measured without blown pixels), dramatic ×1.5. Window mode uses emitter 'auto': the photo's own
bright window when the source handle is inside the frame (its real shape makes the shafts — no
synthetic frame rectangle), a gobo when it is outside.
"""
from __future__ import annotations

from .params8 import Light, Scene

MODES_ZH = {'window': '窗戶斜射光', 'forest': '森林穿透光', 'backlight': '逆光太陽', 'stage': '舞台聚光燈',
            'top_column': '頂部光柱', 'smoke': '室內煙霧光', 'ambient': '柔和環境光'}

BASE = {
    'window': dict(silhouette_keep=.2, emitter='auto', gobo='window', separation=.25, divergence=0., source_size=.12, angular_size=2.5, penumbra=1.,
                   toward_camera=-.15, phase_g=.35, density=1., haze=.8, extinction=.5, density_var=.35,
                   density_scale=.45, surface=.9, air=1., subject_light=.4, temperature=5200., length=.95,
                   threshold=.75, target=.045, length_var=.15),
    'forest': dict(silhouette_keep=.3, emitter='photo', gobo='none', separation=.35, divergence=1., spread=240., cone_softness=.7, angular_size=.55,
                   penumbra=1., toward_camera=.35, phase_g=.6, density=1., haze=1., extinction=.35,
                   density_var=.45, density_scale=.5, surface=.35, air=1., subject_light=.25, temperature=4800.,
                   threshold=.82, knee=.1, hdr_boost=2., source_chroma=.1, length=.95, target=.055, length_var=.3),
    'backlight': dict(silhouette_keep=.5, emitter='both', gobo='none', source_size=.03, divergence=1., angular_size=.55, penumbra=1.2, separation=.3,
                      toward_camera=.8, phase_g=.62, density=.8, haze=1., extinction=.4, density_var=.3,
                      density_scale=.55, surface=.1, air=1.2, subject_light=.2, temperature=4300., threshold=.82,
                      hdr_boost=2., source_chroma=.15, length=.8, target=.07, length_var=.3),
    'stage': dict(silhouette_keep=.75, emitter='cone', gobo='iris', separation=.55, divergence=1., spread=30., cone_softness=.4, source_size=.02,
                  angular_size=1.5, penumbra=.8, toward_camera=.2, phase_g=.5, density=1.4, haze=1.5,
                  extinction=.45, density_var=.5, density_scale=.4, texture=.25, beam_count=10, beam_width=.35,
                  surface=.6, air=1., subject_light=.35, temperature=6500., length=1., target=.06, length_var=.25),
    'top_column': dict(silhouette_keep=.4, emitter='cone', gobo='none', separation=.45, divergence=.15, spread=18., cone_softness=.5, source_size=.08,
                       angular_size=1., penumbra=.8, toward_camera=0., phase_g=.45, density=1.2, haze=1.2,
                       extinction=.4, density_var=.4, density_scale=.45, texture=.15, beam_count=8, surface=.8,
                       air=1., subject_light=.35, temperature=5600., length=1., target=.055, direction=90.),
    'smoke': dict(silhouette_keep=.3, emitter='both', gobo='none', separation=.1, divergence=1., source_size=.04, angular_size=2., penumbra=1.,
                  toward_camera=.3, phase_g=.4, density=1.6, haze=2.2, extinction=.6, density_var=.6,
                  density_scale=.6, ground_fog=.4, surface=.4, air=1., subject_light=.3, temperature=5000.,
                  threshold=.75, length=.85, target=.05),
    'ambient': dict(silhouette_keep=.3, emitter='photo', gobo='none', separation=0., divergence=1., angular_size=8., penumbra=1.5, toward_camera=.4,
                    phase_g=.2, density=.8, haze=1.5, extinction=.3, density_var=.25, density_scale=.6,
                    surface=.2, air=.9, subject_light=.2, temperature=5600., threshold=.7, length=.6,
                    target=.03),
}
SCENE_DEFAULTS = {
    'smoke': dict(fog_dim=.15),
}


def light_for(mode, look='natural', **kw) -> Light:
    d = dict(BASE[mode])
    d['mode'] = mode
    if look == 'dramatic':
        d['target'] = min(.08, d['target'] * 1.5)
        d['density_var'] = min(1., d['density_var'] + .1)
        d['haze'] = min(4., d['haze'] * 1.3)
        if mode in ('stage', 'top_column'):
            d['texture'] = min(1., d.get('texture', 0.) + .1)
            d['color_mode'], d['light_hue'], d['light_sat'] = 'creative', 210., .3
    elif look != 'natural':
        raise ValueError(look)
    d.update(kw)
    return Light(**d).validated()


def scene_for(mode, look='natural', light_kw=None, **scene_kw) -> Scene:
    s = dict(SCENE_DEFAULTS.get(mode, {}))
    s.update(scene_kw)
    return Scene(lights=(light_for(mode, look, **(light_kw or {})),), look=look, **s).validated()
