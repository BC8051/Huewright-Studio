"""Light Lab (2.8 QA study L3): three experimental light-effect prototypes. OFF by default.

Nothing here runs unless the environment variable HUEWRIGHT_LIGHT_LAB names it (comma separated):

  rays3d   Creative Rays lamps (舞台聚光燈, 頂部光柱) are rendered as single scattering in a depth volume
           (off-frame window sun only with rays3d-sun: not good enough yet, see lamp_from_light): the light has a depth, the depth map casts shadows into the
           air, the beam stops at surfaces and leaves a pool of light with cast shadows on them.
  psfglow  光暈 (glow) is an energy-conserving convolution with a long-tailed lens point-spread
           (sum of Gaussians) on reconstructed highlights, in colour, instead of a thresholded
           white screen layer.
  (suggest_sources() is a plain function: bright areas of the photo that can carry a light.)

With the variable unset the Studio's pixels are unchanged (tests/test_light_lab28.py). These are
research prototypes for the owner's review, not product code: no schema, no UI, no native core.

Geometry (rays3d). Depth Anything gives relative inverse depth n in 0..1 (1 = near). It is read as
disparity δ = 1/FAR + n·(1 − 1/FAR) (nearest thing at 1 unit, farthest at FAR units) under a pinhole
camera with focal 1.1 × diagonal (the Creative Rays convention). A point of the view ray of pixel p
at disparity a, joined to a light that projects to pixel L with disparity δl, projects on the image
line p → L; at the fraction w of that line its disparity is (1 − w)·a + w·δl (perspective-correct
interpolation). The scene blocks it there when that disparity lies between the surface's disparity
D(q) and the disparity of the surface's assumed back side. So one photo-sized resampling of the depth
map per step w serves every depth slice of the volume ("epipolar" shadow test), and the result is a
froxel volume of in-scattered light that is read at each pixel's own depth: things in front of a
beam stay in front of it.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

import cv2
import numpy as np

ENV = 'HUEWRIGHT_LIGHT_LAB'
LUMA = np.array([.2126, .7152, .0722], np.float32)
FAR = 12.          # depth of the farthest thing, in units of the nearest (relative depth has no scale)
FOCAL = 1.1        # × diagonal


def enabled(name):
    return name in {part.strip() for part in os.environ.get(ENV, '').split(',') if part.strip()}


def _smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0., 1.)
    return t * t * (3. - 2. * t)


def _to_linear(u):
    v = u.astype(np.float32) / (65535. if u.dtype == np.uint16 else 255.) if u.dtype.kind == 'u' else u.astype(np.float32)
    return np.where(v <= .04045, v / 12.92, np.power((np.maximum(v, 0.) + .055) / 1.055, 2.4)).astype(np.float32)


def _to_srgb(v):
    v = np.clip(v, 0., 1.)
    return np.where(v <= .0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - .055).astype(np.float32)


# ============================================================================ light sources in the photo
def suggest_sources(image, depth=None, limit=4):
    """Bright areas that can carry a light, best first: dicts with x, y (image fractions), radius
    (fraction of the diagonal), kind ('point' = lamp / sun, 'area' = window / sky gap), clipped (share
    of the area at the top of the range) and score. `depth` (nearness) favours far areas for 'area'."""
    lin = _to_linear(image)
    h, w = lin.shape[:2]
    s = 256. / max(h, w)
    small = cv2.resize(lin, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    peak = _to_srgb(small.max(-1))
    luma = _to_srgb(small @ LUMA)
    level = max(.72, float(np.percentile(luma, 97)))
    mask = (luma >= min(level, .97)).astype(np.uint8)
    if not mask.any():
        return []
    count, labels, stats, centres = cv2.connectedComponentsWithStats(mask, connectivity=8)
    sh, sw = mask.shape
    diag = math.hypot(sw, sh)
    near = None if depth is None else cv2.resize(np.asarray(depth, np.float32), (sw, sh), interpolation=cv2.INTER_AREA)
    background = float(np.median(luma))
    found = []
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < 3:
            continue
        sel = labels == i
        weight = small[sel] @ LUMA
        ys, xs = np.nonzero(sel)
        cx, cy = float((xs * weight).sum() / weight.sum()), float((ys * weight).sum() / weight.sum())
        radius = math.sqrt(area / math.pi) / diag
        clipped = float((peak[sel] > .985).mean())
        contrast = float(luma[sel].mean()) - background
        far = 1. if near is None else float(1. - near[sel].mean())
        kind = 'point' if radius < .035 else 'area'
        score = contrast * (.5 + clipped) * (.4 + .6 * far) * min(1., radius / .01) * (1. if kind == 'point' else min(1., .08 / radius) + .5)
        found.append(dict(x=(cx + .5) / sw, y=(cy + .5) / sh, radius=radius, kind=kind, clipped=clipped, score=float(score),
                          box=tuple(float(v) for v in ((stats[i, 0]) / sw, stats[i, 1] / sh, (stats[i, 0] + stats[i, 2]) / sw,
                                                       (stats[i, 1] + stats[i, 3]) / sh))))
    found.sort(key=lambda item: -item['score'])
    return found[:limit]


# ============================================================================ glow with a lens point-spread
PSF_SIGMAS = (1., 2., 4., 8., 16., 32.)        # × the base radius


def psf_weights(falloff=2.2):
    """Weights of the Gaussians whose sum falls off roughly as r^-falloff over 1.5 decades (a lens's
    scatter has a long tail, not one Gaussian). Each Gaussian carries energy ∝ σ^(2−falloff)."""
    w = np.array([s ** (2. - falloff) for s in PSF_SIGMAS], np.float64)
    return (w / w.sum()).astype(np.float32)


def psf_glow_field(lin, radius, falloff=2.2, headroom=3.):
    """(boost (h, w): how much brighter than the file the scene is taken to be at each pixel,
    spread (h, w, 3): that scene estimate convolved with the point-spread)."""
    peak = lin.max(-1)
    top = _smooth(.94, .999, _to_srgb(peak))
    side = max(lin.shape[:2])
    core = cv2.GaussianBlur(top, (0, 0), max(.8, side * .0025))
    boost = (1. + headroom * top * core).astype(np.float32)
    scene = lin * boost[..., None]
    base = max(.6, side * (.0010 + .0060 * float(np.clip(radius, 0., 1.))))
    spread = np.zeros_like(scene)
    level, scale = scene, 1.
    for sigma, weight in zip(PSF_SIGMAS, psf_weights(falloff)):
        target = base * sigma
        while target / scale > 6. and min(level.shape[:2]) > 16:           # pyramid: wide kernels on a smaller image
            level = cv2.resize(level, (max(8, level.shape[1] // 2), max(8, level.shape[0] // 2)), interpolation=cv2.INTER_AREA)
            scale *= 2.
        blurred = cv2.GaussianBlur(level, (0, 0), max(.5, target / scale), borderType=cv2.BORDER_REFLECT)
        if scale > 1.:
            blurred = cv2.resize(blurred, (scene.shape[1], scene.shape[0]), interpolation=cv2.INTER_CUBIC)
        spread += weight * blurred
    return boost, np.maximum(spread, 0.)


def psf_glow_apply(lin, boost_rows, spread_rows, amount, halation=0.):
    """out = (1 − k)·scene + k·(scene ⊛ psf): light is moved, not added (energy is conserved before the
    display clip; the restored highlight itself is white on the display). `halation` adds the film-base
    reflection: a red-orange copy of the spread, strongest on dark surroundings."""
    k = .18 * float(amount)
    out = np.minimum((1. - k) * lin * boost_rows[..., None] + k * spread_rows, 1.)
    if halation:
        red = (spread_rows @ LUMA)[..., None] * np.array([.80, .22, .05], np.float32)
        out = out + .35 * float(halation) * red * (1. - np.clip(out, 0., 1.))
    return out


# ============================================================================ rays in a depth volume
@dataclass(frozen=True)
class Lamp3D:
    kind: str = 'point'            # 'point' (lamp, spot) or 'sun' (parallel light)
    x: float = .5                  # point: where the lamp is seen (image fractions, may be off-frame)
    y: float = .1
    nearness: float | None = None  # point: its depth as nearness 0 (far) .. 1 (near); None = a little in front of
    #                                what the photo shows there (or the scene's middle distance when off-frame)
    direction: float = 90.         # image angle of the beam axis (point: spot axis; sun: where the light travels)
    toward_camera: float = 0.      # −1 .. 1 out-of-plane part of that axis (as Creative Rays)
    cone: float = 360.             # point: full opening angle in degrees (360 = bare bulb)
    cone_softness: float = .4
    g: float = .5                  # Henyey–Greenstein asymmetry
    extinction: float = .05        # σt per depth unit (air between the camera and the light path)
    falloff: float = 1.            # point: 0 = none, 1 = inverse square
    dust: float = .35              # density variation of the air (3-D value noise)
    air: float = 1.
    surface: float = 1.
    holes: float = 0.              # sun: bright far pixels of the photo (window panes, sky gaps) are openings; a ray
    #                                that leaves through one is outside and is not tested again. With holes > 0 the
    #                                scene is solid behind every surface (walls do not let the sun through).
    seed: int = 7


def _value_noise3(x, y, z, seed):
    """Smooth 3-D value noise in −1..1 (two octaves), deterministic."""
    rng = np.random.default_rng(seed)
    table = rng.uniform(-1., 1., (16, 16, 16)).astype(np.float32)
    out = np.zeros(np.broadcast_shapes(x.shape, y.shape, z.shape), np.float32)
    for octave, gain in ((1., .65), (2.3, .35)):
        fx, fy, fz = x * octave, y * octave, z * octave
        ix, iy, iz = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64), np.floor(fz).astype(np.int64)
        tx, ty, tz = fx - ix, fy - iy, fz - iz
        tx, ty, tz = (t * t * (3. - 2. * t) for t in (tx, ty, tz))
        acc = 0.
        for dx in (0, 1):
            for dy in (0, 1):
                for dz in (0, 1):
                    wgt = (tx if dx else 1. - tx) * (ty if dy else 1. - ty) * (tz if dz else 1. - tz)
                    acc = acc + wgt * table[(ix + dx) & 15, (iy + dy) & 15, (iz + dz) & 15]
        out += gain * acc
    return out


def volume_light(near, lamp, *, photo=None, work=320, slices=24, steps=36, thickness=.35, focal=FOCAL, far=FAR):
    """Froxel single scattering of one lamp in the depth map `near` (nearness 0..1).

    Returns dict(cum=(K, h, w) in-scattered light from the camera to the far side of each slice, edges=(K+1,)
    slice depths, surf=(h, w) light arriving on the visible surface (visibility × cosine × falloff),
    vis_surface, size=(w, h)). Scalar light; colour and strength are applied in the composite."""
    H, W = near.shape
    s = min(1., work / max(H, W))
    w, h = max(8, round(W * s)), max(8, round(H * s))
    n = np.clip(cv2.resize(np.asarray(near, np.float32), (w, h), interpolation=cv2.INTER_AREA), 0., 1.)
    n = cv2.GaussianBlur(n, (0, 0), .6)
    disp = (1. / far + n * (1. - 1. / far)).astype(np.float32)
    z = 1. / disp
    D = math.hypot(w, h)
    f = focal * D
    cx, cy = w / 2., h / 2.
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) + .5
    rx, ry = (xx - cx) / f, (yy - cy) / f
    ray_len = np.sqrt(rx * rx + ry * ry + 1.)
    a = math.radians(lamp.direction)
    tc = float(np.clip(lamp.toward_camera, -.98, .98))
    s2 = math.sqrt(1. - tc * tc)
    axis = np.array([s2 * math.cos(a), s2 * math.sin(a), -tc], np.float32)       # the way the light travels
    edges = np.geomspace(.25, far * 1.02, slices + 1).astype(np.float32)
    mid = np.sqrt(edges[:-1] * edges[1:])
    a_k = (1. / mid)[:, None, None]
    if lamp.kind == 'sun':
        uz = float(-axis[2])
        uz = math.copysign(max(abs(uz), .03), uz if uz else 1.)
        Lx, Ly = cx + f * float(-axis[0]) / uz, cy + f * float(-axis[1]) / uz     # vanishing point of the way to the sun
        sign = 1. if uz > 0 else -1.
        dl = 0.
        Lpos = None
    else:
        Lx, Ly = lamp.x * w, lamp.y * h
        if lamp.nearness is None:
            inside = 0 <= Lx < w and 0 <= Ly < h
            here = float(n[int(np.clip(Ly, 0, h - 1)), int(np.clip(Lx, 0, w - 1))]) if inside else float(np.median(n))
            # a lamp seen against the sky is not at infinity: no farther than the scene's far-middle distance
            ln = max(min(1., here + .06), float(np.percentile(n, 35))) if inside else here
        else:
            ln = float(np.clip(lamp.nearness, 0., 1.))
        dl = 1. / far + ln * (1. - 1. / far)
        sign = 1.
        zl = 1. / dl
        Lpos = np.array([(Lx - cx) / f * zl, (Ly - cy) / f * zl, zl], np.float32)
    # ---- shadow test along the image line p → L (or away from the antisolar point)
    vx, vy = sign * (Lx - xx), sign * (Ly - yy)
    with np.errstate(divide='ignore', invalid='ignore'):
        tx = np.where(vx > 0, (w - .5 - xx) / vx, np.where(vx < 0, (.5 - xx) / vx, np.inf))
        ty = np.where(vy > 0, (h - .5 - yy) / vy, np.where(vy < 0, (.5 - yy) / vy, np.inf))
    reach = np.minimum(np.minimum(tx, ty), 1. if sign > 0 else 8.).astype(np.float32)
    reach = np.maximum(reach, 0.)
    rng = np.random.default_rng(lamp.seed)
    jitter = rng.random((h, w), dtype=np.float32)
    holes = None
    if photo is not None and lamp.holes > 0:
        lum = _to_srgb(cv2.resize(_to_linear(photo), (w, h), interpolation=cv2.INTER_AREA) @ LUMA)
        holes = lamp.holes * _smooth(.70, .92, lum) * _smooth(.55, .25, n)
    vis = np.ones((slices, h, w), np.float32)
    vis_s = np.ones((h, w), np.float32)
    solid = holes is not None
    out_k = np.zeros((slices, h, w), bool) if solid else None       # the ray has left the scene through an opening
    out_s = np.zeros((h, w), bool) if solid else None
    a_s = disp * 1.04                                   # the surface point, lifted a little off the surface
    for j in range(steps):
        tau = reach * ((j + jitter) / steps)
        wj = sign * tau
        qx, qy = xx + tau * vx, yy + tau * vy
        Dq = cv2.remap(disp, qx - .5, qy - .5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        back = Dq / (1. + thickness * (1. + 2. * Dq))    # far side of the occluder (thicker when near)
        inv = 1. / np.maximum(1. - wj, 1e-4)
        guard = _smooth(.006, .03, tau * np.hypot(vx, vy) / D)   # no self-shadow in the first pixels of the line
        lo, hi = (back - wj * dl) * inv, (Dq * .97 - wj * dl) * inv
        if not solid:
            vis *= 1. - guard[None] * ((a_k > lo[None]) & (a_k < hi[None]))
            vis_s *= 1. - guard * ((a_s > lo) & (a_s < hi))
            continue
        hole = cv2.remap(holes, qx - .5, qy - .5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        behind_k, behind_s = a_k < hi[None], a_s < hi                 # the ray is behind what the photo shows there
        vis *= 1. - (guard * (1. - hole))[None] * (behind_k & ~out_k)
        vis_s *= 1. - guard * (1. - hole) * (behind_s & ~out_s)
        out_k |= behind_k & (hole > .5)[None]
        out_s |= behind_s & (hole > .5)
    # ---- light arriving at every froxel and at the surface
    def arriving(px_, py_, pz_):
        if Lpos is None:
            to_cam = -np.stack([px_, py_, pz_], -1) / np.maximum(np.sqrt(px_ * px_ + py_ * py_ + pz_ * pz_), 1e-6)[..., None]
            cos = to_cam @ axis
            return np.ones_like(px_), cos, np.broadcast_to(-axis, px_.shape + (3,)), np.ones_like(px_)
        lx, ly, lz = px_ - Lpos[0], py_ - Lpos[1], pz_ - Lpos[2]
        dist = np.maximum(np.sqrt(lx * lx + ly * ly + lz * lz), 1e-4)
        ldir = np.stack([lx, ly, lz], -1) / dist[..., None]                      # the way the light travels there
        ref = .8 * float(Lpos[2])
        atten = 1. / (1. + lamp.falloff * (dist / max(ref, 1e-3)) ** 2)
        cone = np.ones_like(dist)
        if lamp.cone < 359.:
            half = math.radians(lamp.cone * .5)
            soft = max(1e-3, lamp.cone_softness * half)
            ang = np.arccos(np.clip(ldir @ axis, -1., 1.))
            cone = _smooth(half + .5 * soft, half - soft, ang)
        to_cam = -np.stack([px_, py_, pz_], -1) / np.maximum(np.sqrt(px_ * px_ + py_ * py_ + pz_ * pz_), 1e-6)[..., None]
        cos = np.sum(ldir * to_cam, -1)
        return atten, cos, -ldir, cone
    g = float(np.clip(lamp.g, -.2, .95))
    cum = np.zeros((slices, h, w), np.float32)
    run = np.zeros((h, w), np.float32)
    for k in range(slices):
        t = float(mid[k])
        px_, py_, pz_ = rx * t, ry * t, np.full_like(rx, t)
        atten, cos, _, cone = arriving(px_, py_, pz_)
        phase = (1. - g * g) / np.power(np.maximum(1. + g * g - 2. * g * cos, 1e-4), 1.5)
        phase = phase / (1. + .12 * phase)                                         # soft cap of the forward peak
        dens = 1.
        if lamp.dust > 0:
            dens = np.exp(.9 * lamp.dust * _value_noise3(px_ * 1.7 + 3.1, py_ * 1.7 + 1.3, pz_ * .9 + .7, lamp.seed))
        v = cv2.GaussianBlur(vis[k], (0, 0), .8)
        step = float(edges[k + 1] - edges[k]) * ray_len
        run = run + v * atten * cone * phase * dens * np.exp(-lamp.extinction * t * ray_len) * step
        cum[k] = run
    # ---- surface: normals from the depth map, Lambert, the same shadow test
    zs = cv2.GaussianBlur(z, (0, 0), 1.2)
    Px, Py = rx * zs, ry * zs
    dxx, dxy, dxz = (cv2.Sobel(c, cv2.CV_32F, 1, 0, ksize=3) for c in (Px, Py, zs))
    dyx, dyy, dyz = (cv2.Sobel(c, cv2.CV_32F, 0, 1, ksize=3) for c in (Px, Py, zs))
    nx, ny, nz = dxy * dyz - dxz * dyy, dxz * dyx - dxx * dyz, dxx * dyy - dxy * dyx
    nn = np.maximum(np.sqrt(nx * nx + ny * ny + nz * nz), 1e-9)
    normal = np.stack([nx, ny, nz], -1) / nn[..., None]
    normal = np.where((normal[..., 2:3] > 0), -normal, normal)                    # facing the camera
    atten, _, to_light, cone = arriving(rx * z, ry * z, z)
    lambert = np.clip(np.sum(normal * to_light, -1), 0., 1.)
    far_fade = _smooth(.02, .10, n)                                               # the sky is not a surface
    surf = cv2.GaussianBlur(vis_s, (0, 0), .8) * lambert * atten * cone * far_fade
    return dict(cum=cum, edges=edges, surf=surf.astype(np.float32), vis_surface=vis_s, size=(w, h), disp_range=(1. / far, 1.))


def read_volume(vol, near, size, far=FAR):
    """Air light at every pixel of a (height, width) frame: the volume read at the pixel's own depth."""
    H, W = size
    n = np.clip(cv2.resize(np.asarray(near, np.float32), (W, H), interpolation=cv2.INTER_LINEAR), 0., 1.)
    z = 1. / (1. / far + n * (1. - 1. / far))
    edges = vol['edges']
    K = len(edges) - 1
    kf = np.log(np.maximum(z, edges[0]) / edges[0]) / math.log(edges[-1] / edges[0]) * K     # position among the edges
    kf = np.clip(kf, 0., K).astype(np.float32)
    air = np.zeros((H, W), np.float32)
    prev = np.zeros((H, W), np.float32)
    for k in range(K):
        cur = cv2.resize(vol['cum'][k], (W, H), interpolation=cv2.INTER_LINEAR)
        frac = np.clip(kf - k, 0., 1.)
        air += (cur - prev) * frac
        prev = cur
    surf = cv2.resize(vol['surf'], (W, H), interpolation=cv2.INTER_LINEAR)
    return air, surf


def lamp_from_light(light, scene):
    """Creative Rays light → Lamp3D, or None when this prototype does not cover it (lights that take their
    shape from the photo's own highlights stay with the P8 engine)."""
    emitter = light.emitter
    inside = 0. <= light.x <= 1. and 0. <= light.y <= 1.
    if emitter == 'auto':
        emitter = 'photo' if inside else 'gobo'
    if emitter == 'cone':
        return Lamp3D('point', light.x, light.y, None, light.direction, light.toward_camera,
                      cone=max(8., light.spread),
                      cone_softness=light.cone_softness, g=light.phase_g, extinction=.03 + .04 * light.haze,
                      falloff=.6 * light.extinction / .45, dust=light.density_var, air=light.air * light.density,
                      surface=light.surface, seed=light.seed)
    if emitter == 'gobo' and light.divergence < .5 and enabled('rays3d-sun'):
        # Not good enough yet (measured 2026-12-25): a bright far wall reads as an opening, so the room fills with
        # light. It needs the window / sky classes of the scene model; kept for that work under its own name.
        return Lamp3D('sun', light.x, light.y, None, light.direction, light.toward_camera, g=light.phase_g,
                      extinction=.03 + .04 * light.haze, dust=light.density_var, air=light.air * light.density,
                      surface=light.surface, holes=1., seed=light.seed)
    return None


def composite(base_lin, air, surf, colour, gain_air, gain_surface, shoulder=.6):
    """base + base ⊙ surface light + air light, with a soft shoulder toward white."""
    colour = np.asarray(colour, np.float32)
    out = base_lin * (1. + gain_surface * surf[..., None] * colour) + gain_air * air[..., None] * colour
    knee = 1. - .5 * shoulder
    over = np.maximum(out - knee, 0.)
    span = 1. - knee
    return np.where(out > knee, knee + span * (1. - np.exp(-over / span)), out)


def render_rays3d(graded, scene, depth, quality='final'):
    """The Creative Rays scene's lamps that this prototype covers, composited on `graded` (uint16 sRGB).
    Returns None when it covers none of them (the caller then uses the P8 engine)."""
    if depth is None:
        return None
    from .creative_rays.core.color import light_colour
    lamps = [(light, lamp_from_light(light, scene)) for light in scene.lights if light.enabled]
    if not lamps or any(lamp is None for _, lamp in lamps):
        return None
    H, W = graded.shape[:2]
    field = {'drag': 512, 'live': 512, 'draft': 640, 'preview': 1024, 'final': 1600}.get(quality, 1024)
    s = min(1., field / max(H, W))
    fw, fh = max(8, round(W * s)), max(8, round(H * s))
    lin_small = _to_linear(cv2.resize(graded, (fw, fh), interpolation=cv2.INTER_AREA) if (fw, fh) != (W, H) else graded)
    add_air = np.zeros((fh, fw, 3), np.float32)
    add_surf = np.zeros((fh, fw, 3), np.float32)
    for light, lamp in lamps:
        vol = volume_light(depth, lamp, photo=graded)
        air, surf = read_volume(vol, depth, (fh, fw))
        colour = np.asarray(light_colour(light), np.float32)
        # Fixed photometric scale (no per-photo automatic contrast target): one stop on the slider is one stop of light.
        gain = 2. ** light.intensity_ev * scene.opacity
        add_air += air[..., None] * colour * ((.30 if lamp.kind == 'point' else .05) * lamp.air * gain)
        add_surf += surf[..., None] * colour * (2.4 * lamp.surface * gain)
    lin = _to_linear(graded)
    if (fw, fh) != (W, H):
        add_air = cv2.resize(add_air, (W, H), interpolation=cv2.INTER_LINEAR)
        add_surf = cv2.resize(add_surf, (W, H), interpolation=cv2.INTER_LINEAR)
    out = lin * (1. + add_surf) + add_air
    knee = 1. - .5 * scene.shoulder
    span = 1. - knee
    out = np.where(out > knee, knee + span * (1. - np.exp(-np.maximum(out - knee, 0.) / span)), out)
    return (np.clip(_to_srgb(out), 0., 1.) * 65535. + .5).astype(np.uint16)
