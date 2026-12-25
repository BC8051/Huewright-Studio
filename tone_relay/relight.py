"""Display-linear lights and a screen-space approximation of volume scattering."""
from dataclasses import dataclass, fields
from math import cos, isfinite, pi, radians, sin
from threading import local
from weakref import ref

import cv2
import numpy as np

from .color import channel_max, exposure_luminance, smoothstep, srgb_to_linear

RELIGHT_LIMITS = dict.fromkeys((
    'relight', 'relight_x', 'relight_y', 'relight_radius', 'relight_distance', 'relight_shadows',
), (0., 1.))
RELIGHT_LIMITS.update(relight_x=(-1., 2.), relight_y=(-1., 2.))


def light_field(depth, optics):
    """Evaluate diffuse lighting on an approximate surface in image coordinates."""
    h, w = depth.shape
    side = max(h, w)
    x = (np.arange(w, dtype=np.float32) + .5 - w * optics.relight_x) / side
    y = (np.arange(h, dtype=np.float32) + .5 - h * optics.relight_y) / side
    # Preserve depth transitions while reducing small slope artifacts. At a
    # discontinuity the surface orientation is unreliable, so use a facing normal.
    height = cv2.bilateralFilter(depth, 7, .085, 2.) * .34
    dx = cv2.Sobel(height, cv2.CV_32F, 1, 0, ksize=3, scale=side / 8)
    dy = cv2.Sobel(height, cv2.CV_32F, 0, 1, ksize=3, scale=side / 8)
    slope = np.hypot(dx, dy)
    certainty = 1 / (1 + (slope / 1.8)**2)
    nx, ny = -dx * certainty, -dy * certainty
    normal_length = np.sqrt(1 + nx**2 + ny**2)

    z = .39 + .75 * optics.relight_distance - height
    distance_sq = x[None, :]**2 + y[:, None]**2 + z**2
    cosine = (z - nx * x[None, :] - ny * y[:, None]) / (normal_length * np.sqrt(distance_sq))
    radius = .15 + .85 * optics.relight_radius
    falloff = radius**2 / (radius**2 + distance_sq)
    # Finish with a sub-pixel smoothing pass on the model grid, independent
    # of the output tile size.
    return cv2.GaussianBlur(np.clip(cosine, 0., 1.) * falloff, (0, 0), .85)


def apply_light(rgb, field, optics):
    """Boost diffuse light in linear RGB while keeping clipped whites neutral."""
    stops = optics.relight * (3.5 * field - .85 * optics.relight_shadows * (1 - field))
    warm = optics.relight_warmth * optics.relight * field
    gain = np.exp2(stops[..., None] + warm[..., None] * np.array([.76, -.08, -.92], np.float32))
    peak = np.clip(channel_max(rgb), 0., 1.)
    mapped = exposure_luminance(peak, channel_max(gain), knee=.58)
    boosted = rgb * gain
    new_peak = channel_max(boosted)
    boosted *= np.divide(mapped, new_peak, out=np.ones_like(new_peak), where=new_peak > 1e-7)[..., None]
    # Reduce color tint near saturation without blurring image texture.
    neutral = rgb * np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 1e-7)[..., None]
    protection = np.clip((peak - .65) / .35, 0., 1.)[..., None]
    return boosted + protection * (neutral - boosted)


STUDIO_LIGHT_KINDS = ('point', 'directional', 'spot', 'softbox', 'ring')
STUDIO_LIGHT_SCOPES = ('all', 'near', 'far', 'subject', 'background')
SHAFT_SCOPES = ('all', 'near', 'far', 'background')
SHAFT_MASK_MODES = ('none', 'protect', 'restore')
SHAFT_FIELD_SIZE = 768
MAX_STUDIO_LIGHTS = 4
STUDIO_LIGHT_LIMITS = {
    **dict.fromkeys(('distance', 'strength', 'size', 'softness'), (0., 1.)),
    'x': (-1., 2.), 'y': (-1., 2.),
    'azimuth': (0., 359.), 'tilt': (0., 75.), 'cone': (5., 85.), 'temperature': (2000., 10000.),
}
SHAFT_LIMITS = {
    **dict.fromkeys(('amount', 'spread', 'density', 'width', 'spacing', 'softness', 'haze',
                     'occlusion', 'depth_fade', 'anisotropy', 'particles'), (0., 1.)),
    'x': (-1., 2.), 'y': (-1., 2.), 'length': (.05, 3.), 'count': (1, 16), 'seed': (0, 9999),
    'azimuth': (0., 359.), 'temperature': (2000., 10000.),
    'mask_x': (0., 1.), 'mask_y': (0., 1.), 'mask_rx': (.025, 1.), 'mask_ry': (.025, 1.),
}
_COLOR_WAVELENGTHS_NM = np.array([610., 545., 460.], np.float64)
_PLANCK_FACTORS = 1.4387769e7 / _COLOR_WAVELENGTHS_NM


@dataclass(frozen=True)
class StudioLight:
    kind: str = 'point'
    x: float = .38
    y: float = .30
    distance: float = .28
    strength: float = .65
    size: float = .35
    azimuth: float = 0.
    tilt: float = 0.
    cone: float = 35.
    softness: float = .50
    temperature: int = 6500
    color: tuple[float, float, float] = (1., 1., 1.)
    scope: str = 'all'
    enabled: bool = True
    use_depth: bool = True

    @property
    def active(self):
        return bool(self.enabled and self.strength)

    @property
    def needs_depth(self):
        return self.use_depth or self.scope in ('near', 'far')


@dataclass(frozen=True)
class LightShafts:
    amount: float = 0.
    x: float = .38
    y: float = .18
    azimuth: float = 90.
    spread: float = .50
    density: float = .55
    temperature: int = 6500
    scope: str = 'all'
    enabled: bool = True
    legacy: bool = False
    length: float = .87
    width: float = .55
    count: int = 5
    spacing: float = .77
    softness: float = .54
    haze: float = .08
    occlusion: float = 1.
    depth_fade: float = .58
    anisotropy: float = .36
    particles: float = .08
    seed: int = 23
    parallel: bool = False
    color: tuple[float, float, float] = (1., 1., 1.)
    engine: str = 'procedural'
    use_depth: bool = False
    protect_subject: bool = False
    window_aperture: bool = False
    mask_mode: str = 'none'
    mask_x: float = .5
    mask_y: float = .5
    mask_rx: float = .17
    mask_ry: float = .24

    @property
    def active(self):
        return bool(self.enabled and self.amount and self.density)

    @property
    def procedural(self):
        return self.engine == 'procedural' and not self.legacy


# A preset is one atomic edit. Its parameters stay editable without an
# implicit reset when a saved image is loaded, or another tab is selected.
SHAFT_PRESETS = (
    ('森林自然光束', LightShafts(amount=.52, x=.19, y=.04, azimuth=57, spread=.28, count=5,
                                width=.43, spacing=.78, temperature=5550, particles=.18, softness=.69)),
    ('室內窗光', LightShafts(amount=.54, x=.12, y=.16, azimuth=38, spread=.15, count=3,
                            width=.72, density=.67, softness=.60, parallel=True,
                            window_aperture=True, temperature=5650, haze=.13)),
    ('電影感體積光', LightShafts(amount=.66, x=.81, y=.05, azimuth=126, spread=.22, count=4,
                                length=1.1, density=.78, width=.40, softness=.62, temperature=5200)),
    ('舞台聚光燈', LightShafts(amount=.72, x=.5, y=.03, azimuth=90, spread=.18, count=1,
                               width=.72, softness=.45, density=.70, temperature=7450)),
    ('日系逆光人像', LightShafts(amount=.32, x=.71, y=.05, azimuth=116, spread=.66, count=2,
                              haze=.60, density=.66, width=.84, temperature=5400, softness=.94,
                              mask_mode='protect', mask_x=.5, mask_y=.44, mask_rx=.16, mask_ry=.21)),
    ('柔和環境光', LightShafts(amount=.23, x=.35, y=.01, azimuth=76, spread=.9, count=1,
                             haze=.56, width=1., density=.47, softness=1., particles=0.)),
    ('平行光束', LightShafts(amount=.55, x=.63, y=.06, azimuth=110, spread=.24, count=5,
                           parallel=True, spacing=.76, softness=.65, particles=.04)),
)


def _bounded(value, default, bounds):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return default
    if isinstance(value, float) and not isfinite(value):
        return default
    lo, hi = bounds
    value = min(hi, max(lo, value))
    return round(value) if isinstance(default, int) else float(value)


def _settings_values(data, default, limits):
    return {f.name: _bounded(data.get(f.name), getattr(default, f.name), limits[f.name])
            for f in fields(default) if f.name in limits}


def decode_studio_lighting(optics_data):
    """Decode the optional settings inside schema-v1 edit records."""
    rows = optics_data.get('studio_lights', ())
    lights = []
    default = StudioLight()
    if isinstance(rows, (list, tuple)):
        for row in rows[:MAX_STUDIO_LIGHTS]:
            if not isinstance(row, dict) or row.get('kind') not in STUDIO_LIGHT_KINDS:
                continue
            scope = row.get('scope')
            color = row.get('color')
            if not isinstance(color, (tuple, list)) or len(color) != 3:
                color = default.color
            # Older records had only on-image sources. Keep their original bounds.
            bounds = STUDIO_LIGHT_LIMITS
            if 'enabled' not in row:
                bounds = dict(bounds, x=(0., 1.), y=(0., 1.))
            lights.append(StudioLight(
                kind=row['kind'], enabled=row.get('enabled') is not False,
                scope=scope if scope in STUDIO_LIGHT_SCOPES else 'all',
                color=tuple(_bounded(value, 1., (0., 1.)) for value in color),
                use_depth=row.get('use_depth') is not False,
                **_settings_values(row, default, bounds),
            ))
    shaft_row = optics_data.get('light_shafts')
    shafts = LightShafts()
    if isinstance(shaft_row, dict):
        scope = shaft_row.get('scope')
        values = _settings_values(shaft_row, shafts, SHAFT_LIMITS)
        color = shaft_row.get('color')
        if not isinstance(color, (tuple, list)) or len(color) != 3:
            color = shafts.color
        # The previous schema has no engine key. Preserve its exact renderer.
        legacy = shaft_row.get('legacy', values['amount'] > 0) is True
        engine = shaft_row.get('engine')
        if engine not in ('procedural', 'studio23'):
            engine = 'studio23' if values['amount'] else 'procedural'
        mask_mode = shaft_row.get('mask_mode')
        shafts = LightShafts(scope=scope if scope in SHAFT_SCOPES else
                             ('background' if legacy or engine == 'studio23' else shafts.scope),
                             enabled=shaft_row.get('enabled') is not False, legacy=legacy,
                             color=tuple(_bounded(v, 1., (0., 1.)) for v in color),
                             parallel=shaft_row.get('parallel') is True, engine=engine,
                             use_depth=shaft_row.get('use_depth') is True,
                             protect_subject=shaft_row.get('protect_subject') is True,
                             window_aperture=shaft_row.get('window_aperture') is True,
                             mask_mode=mask_mode if mask_mode in SHAFT_MASK_MODES else 'none', **values)
    return tuple(lights), shafts


def studio_active(optics):
    return optics.light_shafts.active or any(light.active for light in optics.studio_lights)


def studio_needs_depth(optics):
    shafts = optics.light_shafts
    return bool((shafts.active and not shafts.procedural)
                or any(light.active and light.needs_depth for light in optics.studio_lights))


def shaft_uses_depth(shafts):
    return shafts.active and shafts.procedural and (shafts.use_depth or shafts.scope in ('near', 'far'))


def shaft_uses_subject(shafts):
    return shafts.active and shafts.procedural and (shafts.protect_subject or shafts.scope == 'background')


def studio_needs_subject(optics):
    shafts = optics.light_shafts
    return bool((shafts.active and not shafts.procedural and shafts.scope == 'background')
                or any(light.active and light.scope in ('subject', 'background')
                       for light in optics.studio_lights))


def _lamp_color(temperature, color=(1., 1., 1.)):
    # Relative black-body power at three representative wavelengths.
    reference = np.expm1(_PLANCK_FACTORS / 6500.)
    gains = reference / np.expm1(_PLANCK_FACTORS / temperature)
    return (gains / gains.max()).astype(np.float32) * srgb_to_linear(color)


def _surface(depth):
    side = max(depth.shape)
    # Suppress high gradients at discontinuities where front-facing orientation
    # is more predictable than extrapolating a surface across an occlusion edge.
    height = cv2.bilateralFilter(depth, 7, .085, 2.) * .32
    gx = cv2.Sobel(height, cv2.CV_32F, 1, 0, ksize=3, scale=side / 8)
    gy = cv2.Sobel(height, cv2.CV_32F, 0, 1, ksize=3, scale=side / 8)
    certainty = 1. / (1. + (gx * gx + gy * gy) / (1.8 * 1.8))
    gx *= -certainty
    gy *= -certainty
    inv_length = 1. / np.sqrt(1. + gx * gx + gy * gy)
    return height, (gx * inv_length, gy * inv_length, inv_length)


def _axis(azimuth, tilt):
    a, t = radians(azimuth), radians(tilt)
    return (cos(a) * sin(t), sin(a) * sin(t), cos(t))


def _incoming(x, y, z, normal, radius):
    nx, ny, nz = normal
    distance_sq = x * x + y * y + z * z
    inv_distance = 1. / np.sqrt(distance_sq)
    diffuse = np.maximum((nx * x + ny * y + nz * z) * inv_distance, 0.)
    return diffuse * (radius * radius / (radius * radius + distance_sq)), inv_distance


def _area_illumination(light, x, y, z, normal, axis, radius):
    # Fixed quadrature on rectangular or circular emitters keeps preview and
    # export deterministic. Tilt the sampling plane perpendicular to the aim.
    a, tilt = radians(light.azimuth), radians(light.tilt)
    width = .03 + .29 * light.size
    if light.kind == 'softbox':
        offsets = ((-.64, -.40), (-.64, .40), (.64, -.40), (.64, .40))
    else:
        offsets = tuple((cos(i * pi / 4), sin(i * pi / 4)) for i in range(8))
    ax, ay, az = axis
    irradiance = np.zeros_like(z)
    for u, v in offsets:
        dx = x + width * (u * cos(a) * cos(tilt) - v * sin(a))
        dy = y + width * (u * sin(a) * cos(tilt) + v * cos(a))
        dz = np.maximum(z + width * u * sin(tilt), .045)
        diffuse, inv_distance = _incoming(dx, dy, dz, normal, radius)
        facing = np.clip((az * dz - ax * dx - ay * dy) * inv_distance, 0., 1.)
        irradiance += diffuse * facing
    return irradiance / len(offsets)


def _illumination(light, surface, screen):
    height, normal = surface
    h, w = height.shape
    side = max(h, w)
    ax, ay, az = axis = _axis(light.azimuth, light.tilt)
    if light.kind == 'directional':
        nx, ny, nz = normal
        return np.clip(nx * ax + ny * ay + nz * az, 0., 1.)
    px, py = screen
    x = (w * light.x - px) / side
    y = (h * light.y - py) / side
    z = .42 + .75 * light.distance - height
    radius = .18 + .9 * light.size
    if light.kind in ('softbox', 'ring'):
        return _area_illumination(light, x, y, z, normal, axis, radius)
    irradiance, inv_distance = _incoming(x, y, z, normal, radius)
    if light.kind == 'spot':
        edge = cos(radians(light.cone))
        inner = cos(radians(light.cone * (1. - .85 * max(.03, light.softness))))
        aim_cosine = (az * z - ax * x - ay * y) * inv_distance
        irradiance *= smoothstep(edge, inner, aim_cosine)
    return irradiance


def _scope_weight(scope, near, subject):
    if scope == 'near':
        return near
    if scope == 'far':
        return 1. - near
    if scope in ('subject', 'background'):
        if subject is None:
            raise ValueError('Studio lighting scope needs a subject matte')
        return subject if scope == 'subject' else 1. - subject
    return 1.


def _legacy_shaft_alpha(shafts, screen, near, subject):
    """Integrate an approximate beam in screen space with an occlusion mask."""
    h, w = near.shape
    px, py = screen
    source_x, source_y = shafts.x * w, shafts.y * h
    dx, dy = px - source_x, py - source_y
    distance = np.hypot(dx, dy)
    direction = radians(shafts.azimuth)
    cosine = (dx * cos(direction) + dy * sin(direction)) / np.maximum(distance, .001)
    half_angle = radians(7. + 69. * shafts.spread)
    cone = smoothstep(cos(half_angle), cos(.66 * half_angle), cosine)

    # Trace to the projected light source. An intervening foreground feature
    # can occlude the beam even where the destination pixel is background.
    occluder = near if subject is None else np.maximum(near, subject)
    blockage = np.zeros_like(near)
    for index in range(32):
        t = (index + .5) / 32
        y = np.broadcast_to(source_y + t * dy - .5, (h, w))
        x = np.broadcast_to(source_x + t * dx - .5, (h, w))
        sample = cv2.remap(occluder, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        np.maximum(blockage, sample, out=blockage)
    optical_depth = shafts.density * 3.2 * (distance / max(h, w))
    scattering = -np.expm1(-optical_depth) * np.exp(-.45 * optical_depth)
    alpha = cone * scattering * (1. - blockage) ** 1.6
    alpha = cv2.GaussianBlur(alpha, (0, 0), .85)
    alpha *= (1. - occluder) * _scope_weight(shafts.scope, near, subject)
    return np.clip(.70 * shafts.amount * alpha, 0., 1.)


_SURFACE_CACHE = local()


def _cached_surface(depth):
    # Preview workers reuse the same immutable depth plane until a portrait
    # edit, model or photo changes. Limit this to one 518px surface per worker.
    if depth.flags.writeable or max(depth.shape) > 518:
        return _surface(depth)
    cached = getattr(_SURFACE_CACHE, 'last', None)
    if cached is None or cached[0]() is not depth:
        cached = _SURFACE_CACHE.last = (ref(depth), _surface(depth))
    return cached[1]


def _shaft_visibility(shafts, near, subject, dx, dy, along, direction):
    """Account for silhouettes between the light entry and each depth pixel."""
    if not shafts.occlusion:
        return 1.
    h, w = near.shape
    # Absolute depth at the source is ambiguous in one photograph. A lamp
    # placed on a canopy should still emit through gaps. Trace from each
    # visible sample toward the source and weight nearer occluders higher.
    occluder = near if subject is None else np.maximum(near, subject)
    blockage = np.zeros_like(near)
    if shafts.parallel:
        path_x, path_y = along * cos(direction), along * sin(direction)
    else:
        path_x, path_y = dx, dy
    for t in np.linspace(.05, .94, 24):
        x = dx + (shafts.x * w - .5) - float(t) * path_x
        y = dy + (shafts.y * h - .5) - float(t) * path_y
        sample = cv2.remap(occluder, np.broadcast_to(x, near.shape), np.broadcast_to(y, near.shape),
                           cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        sample *= 1. - .80 * smoothstep(.65, .96, float(t))
        np.maximum(blockage, sample, out=blockage)
    return 1. - .94 * shafts.occlusion * blockage


def _shaft_alpha(shafts, screen, near, subject):
    """Artist-directed single-scattering approximation on the inverse-depth grid."""
    if shafts.legacy:
        return _legacy_shaft_alpha(shafts, screen, near, subject)
    h, w = near.shape
    size = max(h, w)
    px, py = screen
    dx, dy = px - shafts.x * w, py - shafts.y * h
    direction = radians(shafts.azimuth)
    along = dx * cos(direction) + dy * sin(direction)
    across = dy * cos(direction) - dx * sin(direction)
    optical_path = np.maximum(along, 0.) / size
    half_angle = radians(7. + 69. * shafts.spread)
    if shafts.parallel:
        offset = across / (.38 * size * sin(half_angle))
    else:
        offset = np.arctan2(across, np.maximum(along, .5)) / half_angle

    # Sample the closest opening in a row of slits. No unbounded per-ray
    # loops, procedural texture assets, or noise tied to output tile offsets.
    count = shafts.count
    pitch = 2. * (.26 + .74 * shafts.spacing) / count
    index = np.clip(np.rint(offset / pitch + .5 * (count - 1)), 0, count - 1).astype(np.int32)
    origin = (index.astype(np.float32) - .5 * (count - 1)) * pitch
    radius = (.045 + .45 * shafts.width) * (pitch if count > 1 else 2.)
    edge = np.abs(offset - origin) / radius
    beams = 1. - smoothstep(.85 - .77 * shafts.softness, 1.15 + .77 * shafts.softness, edge)
    generator = np.random.default_rng(shafts.seed)
    if count > 1 and not shafts.parallel:
        beams *= generator.uniform(.78, 1., count).astype(np.float32)[index]
    glow = .52 * shafts.haze * np.exp(-1.25 * offset**2)
    beams += (1. - beams) * glow
    beams *= smoothstep(0., max(.007, .026 * shafts.length), optical_path)
    beams *= 1. - smoothstep(.74 - .22 * shafts.softness, 1., optical_path / shafts.length)

    # Beer–Lambert transmission. Directionality uses a bounded, relative
    # Henyey–Greenstein lobe with a screen-space projected scattering cosine.
    tau = shafts.density * (1.25 + 1.5 * optical_path)
    scatter = -np.expm1(-tau) * np.exp(-optical_path * (.35 + .85 * shafts.depth_fade))
    g = .68 * shafts.anisotropy
    mu = np.clip(along / np.maximum(np.hypot(along, across), .5), -1., 1.)
    phase = (1. - g*g) / np.power(1. + g*g - 2. * g * mu, 1.5)
    scatter *= 2. * phase / (1. + phase)
    scatter *= _shaft_visibility(shafts, near, subject, dx, dy, along, direction)
    alpha = cv2.GaussianBlur(beams * scatter, (0, 0), .42 + .77 * shafts.softness)
    # Apply local holdout after blurring to avoid leaking into a face. Keep a
    # little atmospheric light on mid-depth surfaces even behind a dark edge.
    # Near-only scope deliberately includes near surfaces. Multiplying by
    # (1 - near) here would cancel that scope exactly on a binary depth edge.
    if shafts.scope != 'near':
        alpha *= 1. - shafts.occlusion * near
    alpha *= _scope_weight(shafts.scope, near, subject)
    if subject is not None and shafts.scope != 'background':
        alpha *= 1. - shafts.occlusion * subject
    if shafts.particles:
        dust = generator.random(near.shape, dtype=np.float32)
        alpha *= 1. + shafts.particles * (.12 * (dust - .5) + 1.25 * smoothstep(.988, 1., dust))
    return np.clip(.62 * shafts.amount * alpha, 0., .82)


def _normalised_matte(values, shape=None):
    pixels = np.asarray(values, dtype=np.float32)
    if pixels.ndim != 2 or not pixels.size or not np.isfinite(pixels).all():
        raise ValueError('Studio lighting needs a finite, nonempty 2D depth map or matte')
    if pixels.min() < 0. or pixels.max() > 1.:
        pixels = np.clip(pixels, 0., 1.)
    if shape is not None and pixels.shape != shape:
        h, w = shape
        pixels = cv2.resize(pixels, (w, h), interpolation=cv2.INTER_LINEAR)
    return pixels


def shaft_grid(frame_shape):
    """Use one bounded sampling grid for proxy, settled and native renders."""
    longest = max(frame_shape)
    return tuple(max(1, round(side * SHAFT_FIELD_SIZE / longest)) for side in frame_shape)


def shaft_entrance_shear(shafts):
    """Tilt the entrance of parallel beams toward a vertical window plane."""
    if not (shafts.procedural and shafts.parallel and shafts.window_aperture):
        return 0.
    angle = radians(shafts.azimuth)
    align = cos(angle)
    # Blend toward a perpendicular entrance for nearly vertical rays, where
    # an intersection with a vertical window is ill-conditioned.
    return sin(angle) * align / max(align**2, .18)


def _shaft_openings(shafts, offset, distance):
    """Soft, variably sized apertures with deterministic low-frequency density."""
    generator = np.random.default_rng(shafts.seed)
    count = shafts.count
    pitch = (1.32 + .72 * shafts.spacing) / max(1, count)
    centers = (np.arange(count) - (count - 1) * .5) * pitch
    if count > 1:
        centers += generator.uniform(-.28, .28, count) * pitch
    gains = generator.uniform(.58, 1., count)
    radii = generator.uniform(.74, 1.21, count) * (.20 + .49 * shafts.width) * pitch
    beam = np.zeros_like(offset)
    for center, radius, gain in zip(centers, radii, gains):
        spread = radius * (1. + .44 * shafts.softness + .36 * distance)
        core = np.abs(offset - center) / spread
        beam += gain * np.exp(-1.65 * core**2) * (1. - smoothstep(1.4, 2.25, core))
    # Two smooth fields vary the density longitudinally without per-pixel noise
    # or visible stipple. Their phases depend on the settings, not image size.
    first, second = generator.uniform(0., 2 * pi, 2)
    density = (np.sin(16. * distance + 2.9 * offset + first)
               + .45 * np.sin(31. * distance - 5.1 * offset + second))
    haze = shafts.haze * .34 * np.exp(-1.8 * offset**2) * (1. - smoothstep(.74, 1.35, np.abs(offset)))
    return (1. - np.exp(-beam) + haze) * (1. + (.07 + .16 * shafts.particles) * density)


def _shaft_holdouts(shafts, shape, depth, subject):
    if depth is not None:
        depth = smoothstep(.44, .83, _normalised_matte(depth, shape))
    if subject is not None:
        subject = _normalised_matte(subject, shape)
    manual = None
    if shafts.mask_mode != 'none':
        h, w = shape
        x = ((np.arange(w, dtype=np.float32)[None, :] + .5) / w - shafts.mask_x) / shafts.mask_rx
        y = ((np.arange(h, dtype=np.float32)[:, None] + .5) / h - shafts.mask_y) / shafts.mask_ry
        manual = 1. - smoothstep(.58, 1., np.hypot(x, y))
        if shafts.mask_mode == 'restore':
            depth = depth * (1. - manual) if depth is not None else None
            subject = subject * (1. - manual) if subject is not None else None
            manual = None
    return depth, subject, manual


def procedural_shaft_field(shafts, shape, *, depth=None, subject=None):
    """Compute optical opacity on a fixed image-space lattice without model inputs."""
    h, w = shape
    if not shafts.active:
        return np.zeros(shape, dtype=np.float32)
    size = max(h, w)
    x = np.arange(w, dtype=np.float32)[None, :] + .5 - shafts.x * w
    y = np.arange(h, dtype=np.float32)[:, None] + .5 - shafts.y * h
    azimuth = radians(shafts.azimuth)
    along = x * cos(azimuth) + y * sin(azimuth)
    across = y * cos(azimuth) - x * sin(azimuth)
    entrance = shaft_entrance_shear(shafts)
    distance = np.maximum((along - entrance * across) / size, 0.)
    span = radians(7. + 69. * shafts.spread)
    if shafts.parallel:
        offset = across / (.38 * size * sin(span))
    else:
        offset = np.arctan2(across, np.maximum(along, .5)) / span

    field = _shaft_openings(shafts, offset, distance)
    field *= smoothstep(0., .024 + .035 * shafts.softness, distance)
    field *= 1. - smoothstep(.57 - .24 * shafts.softness, 1., distance / shafts.length)
    # Single-scattering approximation. The entry term accounts for the path
    # length through haze. The exponential models transmission to the camera.
    path = shafts.density * (1.1 + 1.1 * distance)
    phase_cosine = np.clip(along / np.maximum(np.hypot(along, across), .5), 0., 1.)
    g = .55 * shafts.anisotropy
    phase = (1. - g*g) / np.power(1. + g*g - 2. * g * phase_cosine, 1.5)
    field *= (-np.expm1(-path) * np.exp(-distance * (.64 + 1.75 * shafts.depth_fade))
              * (2. * phase / (1. + phase)))
    depth, subject, manual = _shaft_holdouts(shafts, shape, depth, subject)
    if depth is not None or subject is not None:
        blocker = (np.maximum(depth, subject) if depth is not None and subject is not None else
                   depth if depth is not None else subject)
        shadow = _shaft_visibility(shafts, blocker, None, x, y, distance * size, azimuth)
        if shafts.occlusion:
            field *= cv2.GaussianBlur(shadow, (0, 0), max(.6, size * (.0017 + .0024 * shafts.softness)))
    if depth is not None:
        if shafts.scope == 'near':
            field *= depth
        else:
            field *= 1. - (1. if shafts.scope == 'far' else shafts.occlusion) * depth
    if subject is not None:
        field *= 1. - (1. if shafts.scope == 'background' else shafts.occlusion) * subject
    if manual is not None:
        field *= 1. - manual
    return np.clip(-np.expm1(-2.0 * shafts.amount * field), 0., 1.)


def apply_procedural_shafts(rgb, opacity, shafts):
    """Mix scene and scattered light in display-linear RGB, preserving range."""
    peak = channel_max(rgb)
    # Permit light in the air across a dark room while preserving the
    # underlying shadow detail and protecting the highlight shoulder.
    shadow = .12 + .88 * smoothstep(0., .092, peak)
    protected = shadow * (1. - smoothstep(.58, .985, peak))
    weight = (.77 * opacity * protected)[..., None]
    white = .84 * (.65 + .35 * _lamp_color(shafts.temperature)) * srgb_to_linear(shafts.color)
    return rgb + weight * (white - rgb)


def studio_fields(depth, optics, *, subject=None, include_shafts=True, frame_shape=None):
    """Return RGB gains and shaft alpha on the depth or fixed image grid."""
    if depth is None:
        if frame_shape is None or studio_needs_depth(optics):
            raise ValueError('Studio lighting needs a depth map for this edit')
        h, w = shaft_grid(frame_shape)
    else:
        depth = _normalised_matte(depth)
        h, w = depth.shape
    matte = subject
    if subject is not None:
        subject = _normalised_matte(subject, (h, w))
    if studio_needs_subject(optics) and subject is None:
        raise ValueError('Studio lighting scope needs a subject matte')
    screen = (np.arange(w, dtype=np.float32)[None, :] + .5,
              np.arange(h, dtype=np.float32)[:, None] + .5)
    near = smoothstep(.44, .76, depth) if depth is not None else None
    fields = np.ones((4, h, w), dtype=np.float32)
    lights = tuple(light for light in optics.studio_lights[:MAX_STUDIO_LIGHTS] if light.active)
    from . import relight_proto as proto
    if lights and proto.ACTIVE:
        # Audit prototypes (off unless HUEWRIGHT_RELIGHT_PROTO is set); see relight_proto.py.
        return _prototype_fields(proto, depth, optics, lights, subject, matte, near, screen, fields, include_shafts)
    if lights:
        surface = _cached_surface(depth) if any(light.needs_depth for light in lights) else None
        height = np.zeros((h, w), dtype=np.float32)
        flat = height, (0., 0., np.ones_like(height))
        for light in lights:
            irradiance = _illumination(light, surface if light.needs_depth else flat, screen)
            irradiance = cv2.GaussianBlur(irradiance, (0, 0), .32 + min(h, w) * .008 * light.softness)
            irradiance *= (2.6 * light.strength) * _scope_weight(light.scope, near, subject)
            fields[:3] += irradiance[None, ...] * _lamp_color(light.temperature, light.color)[:, None, None]
    np.minimum(fields[:3], 10., out=fields[:3])
    shafts = optics.light_shafts
    if shafts.active and include_shafts:
        fields[3] = (procedural_shaft_field(shafts, (h, w), depth=depth, subject=subject)
                     if shafts.procedural else _shaft_alpha(shafts, screen, near, subject))
    else:
        fields[3] = 0.
    return tuple(fields)


def _prototype_fields(proto, depth, optics, lights, subject, matte, near, screen, fields, include_shafts):
    """studio_fields with the audit prototypes. Returns seven planes when a highlight is added: the three gains,
    the shaft alpha and three planes of added light; apply_studio_light understands both."""
    h, w = fields.shape[1:]
    deep = depth is not None and any(light.needs_depth for light in lights)
    surface = None
    if deep:
        surface = proto.surface(depth, subject) if proto.on('normals') else _surface(depth)
    height = np.zeros((h, w), dtype=np.float32)
    flat = height, (0., 0., np.ones_like(height))
    edge = proto.on('edge') and matte is not None
    scoped = {'subject': np.zeros((6, h, w), np.float32), 'background': np.zeros((6, h, w), np.float32)}
    added = np.zeros((3, h, w), np.float32)
    cover = np.zeros((h, w), np.float32)
    for light in lights:
        shape = surface if light.needs_depth else flat
        irradiance = _illumination(light, shape, screen)
        seen = 1.
        if proto.on('shadows') and light.needs_depth:
            seen = proto.visibility(light, shape[0])
            irradiance = irradiance * seen
        sigma = .32 + min(h, w) * .008 * light.softness
        irradiance = cv2.GaussianBlur(irradiance, (0, 0), sigma) * (2.6 * light.strength)
        color = _lamp_color(light.temperature, light.color)[:, None, None]
        shine = None
        if proto.on('specular') and light.needs_depth:
            shine = proto.highlight(light, shape[1], shape[0], screen) * seen
            shine = cv2.GaussianBlur(shine, (0, 0), .6) * (proto.SPECULAR * 2.6 * light.strength)
        if edge and light.scope in scoped:
            scoped[light.scope][:3] += irradiance[None] * color
            if shine is not None:
                scoped[light.scope][3:] += shine[None] * color
            continue
        weight = _scope_weight(light.scope, near, subject)
        cover = np.maximum(cover, weight)
        fields[:3] += (irradiance * weight)[None] * color
        if shine is not None:
            added += (shine * weight)[None] * color
    if proto.on('ambient'):
        fields[:3] -= (1. - proto.AMBIENT) * cover
    planes = np.concatenate((fields, added))
    planes[3] = 0.
    shafts = optics.light_shafts
    if shafts.active and include_shafts:
        planes[3] = (procedural_shaft_field(shafts, (h, w), depth=depth, subject=subject)
                     if shafts.procedural else _shaft_alpha(shafts, screen, near, subject))
    if edge and (scoped['subject'].any() or scoped['background'].any()):
        # Cut the scoped light with the matte on the matte's own grid: the 518 px depth grid spreads the edge.
        fine = _normalised_matte(matte)
        longest = max(fine.shape)
        if longest > proto.EDGE_SIDE:
            ratio = proto.EDGE_SIDE / longest
            fine = cv2.resize(fine, (round(fine.shape[1] * ratio), round(fine.shape[0] * ratio)),
                              interpolation=cv2.INTER_AREA)
        size = fine.shape[::-1]
        up = lambda stack: np.stack([cv2.resize(p, size, interpolation=cv2.INTER_LINEAR) for p in stack])
        inside, outside = up(scoped['subject']), up(scoped['background'])
        planes = up(planes)
        planes[:3] += inside[:3] * fine + outside[:3] * (1. - fine)
        planes[4:] += inside[3:] * fine + outside[3:] * (1. - fine)
        if proto.on('ambient'):
            lit = (fine if scoped['subject'].any() else 0.) + ((1. - fine) if scoped['background'].any() else 0.)
            planes[:3] -= (1. - proto.AMBIENT) * np.clip(lit - up(cover[None])[0], 0., 1.)
    np.clip(planes[:3], 0., 10., out=planes[:3])
    if not proto.on('specular'):
        planes = planes[:4]
    return tuple(planes)


def apply_studio_light(rgb, planes, shafts):
    """Apply a tile of studio fields in display-linear RGB."""
    gain = np.stack(planes[:3], axis=-1)
    base = np.clip(rgb, 0., 1.)
    peak = channel_max(base)
    lifted = base * gain
    lifted_peak = channel_max(lifted)
    ratio = np.divide(lifted_peak, peak, out=np.ones_like(peak), where=peak > 1e-7)
    mapped = exposure_luminance(peak, ratio, knee=.58)
    norm = np.divide(mapped, lifted_peak, out=np.ones_like(peak), where=lifted_peak > 1e-7)
    lifted *= norm[..., None]
    neutral = base * np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 1e-7)[..., None]
    protection = smoothstep(.63, .99, peak)[..., None]
    lifted += protection * (neutral - lifted)
    if shafts.active and not shafts.procedural:
        scatter = planes[3][..., None] * _lamp_color(shafts.temperature, shafts.color)
        lifted += (1. - lifted) * (1. - .80 * protection) * scatter
    if len(planes) > 4:
        # Audit prototype: a highlight is light added to the picture (screen blend), not a gain on its colour.
        lifted += (1. - np.clip(lifted, 0., 1.)) * (1. - np.exp(-np.stack(planes[4:7], axis=-1)))
    np.clip(lifted, 0., 1., out=lifted)
    np.copyto(lifted, base, where=(peak >= 1.)[..., None])
    unlit = np.all(gain == 1., axis=-1) & (planes[3] == 0.)
    if len(planes) > 4:
        unlit &= planes[4] + planes[5] + planes[6] == 0.
    np.copyto(lifted, rgb, where=unlit[..., None])
    return apply_procedural_shafts(lifted, planes[3], shafts) if shafts.active and shafts.procedural else lifted
