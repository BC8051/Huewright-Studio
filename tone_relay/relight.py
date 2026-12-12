"""Display-linear lights and scattering estimated from relative inverse depth."""
from dataclasses import dataclass, fields
from math import cos, isfinite, pi, radians, sin

import cv2
import numpy as np

from .color import exposure_luminance, smoothstep, srgb_to_linear

RELIGHT_LIMITS = dict.fromkeys((
    'relight', 'relight_x', 'relight_y', 'relight_radius', 'relight_distance', 'relight_shadows',
), (0., 1.))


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
    peak = np.clip(rgb.max(axis=-1), 0., 1.)
    mapped = exposure_luminance(peak, gain.max(axis=-1), knee=.58)
    boosted = rgb * gain
    new_peak = boosted.max(axis=-1)
    boosted *= np.divide(mapped, new_peak, out=np.ones_like(new_peak), where=new_peak > 1e-7)[..., None]
    # Reduce color tint near saturation without blurring image texture.
    neutral = rgb * np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 1e-7)[..., None]
    protection = np.clip((peak - .65) / .35, 0., 1.)[..., None]
    return boosted + protection * (neutral - boosted)


STUDIO_LIGHT_KINDS = ('point', 'directional', 'spot', 'softbox', 'ring')
STUDIO_LIGHT_SCOPES = ('all', 'near', 'far', 'subject', 'background')
SHAFT_SCOPES = ('all', 'near', 'far', 'background')
MAX_STUDIO_LIGHTS = 4
STUDIO_LIGHT_LIMITS = {
    **dict.fromkeys(('x', 'y', 'distance', 'strength', 'size', 'softness'), (0., 1.)),
    'azimuth': (0., 359.), 'tilt': (0., 75.), 'cone': (5., 85.), 'temperature': (2000., 10000.),
}
SHAFT_LIMITS = {
    **dict.fromkeys(('amount', 'x', 'y', 'spread', 'density'), (0., 1.)),
    'azimuth': (0., 359.), 'temperature': (2000., 10000.),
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


@dataclass(frozen=True)
class LightShafts:
    amount: float = 0.
    x: float = .38
    y: float = .18
    azimuth: float = 90.
    spread: float = .50
    density: float = .55
    temperature: int = 6500
    scope: str = 'background'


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
            lights.append(StudioLight(
                kind=row['kind'],
                scope=scope if scope in STUDIO_LIGHT_SCOPES else 'all',
                color=tuple(_bounded(value, 1., (0., 1.)) for value in color),
                **_settings_values(row, default, STUDIO_LIGHT_LIMITS),
            ))
    shaft_row = optics_data.get('light_shafts')
    shafts = LightShafts()
    if isinstance(shaft_row, dict):
        scope = shaft_row.get('scope')
        shafts = LightShafts(scope=scope if scope in SHAFT_SCOPES else shafts.scope,
                             **_settings_values(shaft_row, shafts, SHAFT_LIMITS))
    return tuple(lights), shafts


def studio_active(optics):
    return bool((optics.light_shafts.amount and optics.light_shafts.density)
                or any(light.strength for light in optics.studio_lights))


def studio_needs_subject(optics):
    return bool((optics.light_shafts.amount and optics.light_shafts.density
                 and optics.light_shafts.scope == 'background')
                or any(light.strength and light.scope in ('subject', 'background')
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


def _shaft_alpha(shafts, screen, near, subject):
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


def _normalised_matte(values, shape=None):
    pixels = np.asarray(values, dtype=np.float32)
    if pixels.ndim != 2 or not pixels.size or not np.isfinite(pixels).all():
        raise ValueError('Studio lighting needs a finite, nonempty 2D depth map or matte')
    pixels = np.clip(pixels, 0., 1.)
    if shape is not None and pixels.shape != shape:
        h, w = shape
        pixels = cv2.resize(pixels, (w, h), interpolation=cv2.INTER_LINEAR)
    return pixels


def studio_fields(depth, optics, *, subject=None):
    """Return three RGB gain maps and a shaft alpha map at depth resolution."""
    depth = _normalised_matte(depth)
    h, w = depth.shape
    if subject is not None:
        subject = _normalised_matte(subject, (h, w))
    if studio_needs_subject(optics) and subject is None:
        raise ValueError('Studio lighting scope needs a subject matte')
    screen = (np.arange(w, dtype=np.float32)[None, :] + .5,
              np.arange(h, dtype=np.float32)[:, None] + .5)
    near = smoothstep(.44, .76, depth)
    fields = np.ones((4, h, w), dtype=np.float32)
    lights = tuple(light for light in optics.studio_lights[:MAX_STUDIO_LIGHTS] if light.strength)
    if lights:
        surface = _surface(depth)
        for light in lights:
            irradiance = _illumination(light, surface, screen)
            irradiance = cv2.GaussianBlur(irradiance, (0, 0), .32 + min(h, w) * .008 * light.softness)
            irradiance *= (2.6 * light.strength) * _scope_weight(light.scope, near, subject)
            fields[:3] += irradiance[None, ...] * _lamp_color(light.temperature, light.color)[:, None, None]
    np.minimum(fields[:3], 10., out=fields[:3])
    shafts = optics.light_shafts
    fields[3] = _shaft_alpha(shafts, screen, near, subject) if shafts.amount and shafts.density else 0.
    return tuple(fields)


def apply_studio_light(rgb, planes, shafts):
    """Apply a tile of studio fields in display-linear RGB."""
    gain = np.stack(planes[:3], axis=-1)
    base = np.clip(rgb, 0., 1.)
    peak = base.max(axis=-1)
    lifted = base * gain
    lifted_peak = lifted.max(axis=-1)
    ratio = np.divide(lifted_peak, peak, out=np.ones_like(peak), where=peak > 1e-7)
    mapped = exposure_luminance(peak, ratio, knee=.58)
    norm = np.divide(mapped, lifted_peak, out=np.ones_like(peak), where=lifted_peak > 1e-7)
    lifted *= norm[..., None]
    neutral = base * np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 1e-7)[..., None]
    protection = smoothstep(.63, .99, peak)[..., None]
    lifted += protection * (neutral - lifted)
    if shafts.amount and shafts.density:
        scatter = planes[3][..., None] * _lamp_color(shafts.temperature)
        lifted += (1. - lifted) * (1. - .80 * protection) * scatter
    np.clip(lifted, 0., 1., out=lifted)
    np.copyto(lifted, base, where=(peak >= 1.)[..., None])
    unlit = np.all(gain == 1., axis=-1) & (planes[3] == 0.)
    np.copyto(lifted, rgb, where=unlit[..., None])
    return lifted
