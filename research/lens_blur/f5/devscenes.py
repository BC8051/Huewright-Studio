"""F5 development scenes. Analytic pinhole geometry, never photographs.

Use these to choose parameters. The F4 charts stay as regressions and the
30 sealed H01-H30 scenes are never opened by this module. Focus planes are
off-centre so that a reversed slope is visible in the render.
"""
import numpy as np

from ..charts import Chart, Sheet

SS = 3  # supersampling per axis for analytic textures


def _grid(w, h):
    o = (np.arange(SS) + .5) / SS - .5
    y, x = np.mgrid[:h, :w].astype('d')
    return np.broadcast_arrays(x[..., None, None] + o[None, None, None, :],
                               y[..., None, None] + o[None, None, :, None])


def _texture(p, q, kind, seed):
    rng = np.random.default_rng(seed)
    if kind == 'bricks':
        row = np.floor(q * 4)
        col = np.floor(p * 2 + .5 * (row % 2))
        mortar = (np.abs((q * 4 + .5) % 1 - .5) < .06) | (np.abs((p * 2 + .5 * (row % 2) + .5) % 1 - .5) < .03)
        tone = .35 + .25 * np.sin(col * 12.9898 + row * 78.233) ** 2
        return np.where(mortar, .78, tone)
    if kind == 'tiles':
        u, v = np.floor(p * 3), np.floor(q * 3)
        joint = np.minimum(np.abs((p * 3 + .5) % 1 - .5), np.abs((q * 3 + .5) % 1 - .5)) < .05
        return np.where(joint, .15, .45 + .3 * ((u + v) % 2))
    # 'noise': band-limited sum of sinusoids, stationary statistics
    out = np.zeros_like(p)
    for _ in range(14):
        f = rng.uniform(2, 9)
        t = rng.uniform(0, np.pi)
        out += np.cos(2 * np.pi * f * (p * np.cos(t) + q * np.sin(t)) + rng.uniform(0, 6.3))
    return .5 + .07 * out


def _sheet_from(sample, z, w, h, color):
    t = sample.mean((2, 3))
    rgb = (t[..., None] * np.asarray(color)).astype('f')
    return Sheet(rgb, np.ones((h, w), 'f'), z.astype('f'))


def _ground(w, h, tilt, kind, seed, near=.96, far=.04, horizon=-.15):
    """Ground plane seen by a pinhole camera. Disparity is affine in image space."""
    X, Y = _grid(w, h)
    u, v = X / (w - 1), Y / (h - 1)
    a = np.clip((v - horizon + tilt * (u - .5)) / (1 - horizon + abs(tilt) / 2), 1e-3, None)
    inv = .05 + .9 * a          # proportional to disparity
    along = 1 / inv             # distance along the floor
    across = (u - .5) / inv
    tex = _texture(across * .7, along * .55, kind, seed)
    z = far + (near - far) * ((a.mean((2, 3)) - a.min()) / np.ptp(a.mean((2, 3))))
    return tex, z


def _orthographic(w, h, direction, kind, seed):
    """Constant projected texture scale on a slope: geometry unidentifiable from RGB."""
    X, Y = _grid(w, h)
    tex = _texture(X / 40, Y / 40, kind, seed)
    y, x = np.mgrid[:h, :w]
    u, v = x / (w - 1), y / (h - 1)
    dx, dy = direction
    ramp = u * dx + v * dy
    z = .04 + .92 * (ramp - ramp.min()) / np.ptp(ramp)
    return tex, z


def scenes(w=384, h=256):
    tex, z = _ground(w, h, 0., 'bricks', 1)
    yield Chart('dev-bricks-floor', .78, [_sheet_from(tex, z, w, h, (1., .78, .62))])
    tex, z = _ground(w, h, .5, 'tiles', 2)
    yield Chart('dev-tilted-tiles', .25, [_sheet_from(tex, z, w, h, (.82, .9, 1.))])
    # Wall receding to the right: transpose a ground plane.
    tex, z = _ground(h, w, -.2, 'bricks', 3)
    tex, z = tex.transpose(1, 0, 3, 2)[:, ::-1], z.T[:, ::-1]
    yield Chart('dev-wall-right', .3, [_sheet_from(tex, z, w, h, (.95, .85, .7))])
    tex, z = _orthographic(w, h, (.3, 1.), 'noise', 4)
    yield Chart('dev-ortho-noise', .75, [_sheet_from(tex, z, w, h, (.7, .8, .6))])
    tex, z = _orthographic(w, h, (-1., .2), 'tiles', 5)
    yield Chart('dev-ortho-tiles', .3, [_sheet_from(tex, z, w, h, (1., .9, .8))])
    # A standing person on a receding floor: a fronto-parallel opaque body.
    tex, z = _ground(w, h, 0., 'tiles', 6)
    floor = _sheet_from(tex, z, w, h, (.9, .85, .8))
    y, x = np.mgrid[:h, :w] / np.array([h - 1, w - 1])[:, None, None]
    body = (((x - .52) / .09) ** 2 + ((y - .62) / .32) ** 2 < 1) | (((x - .52) / .06) ** 2 + ((y - .26) / .08) ** 2 < 1)
    foot = float(z[min(h - 1, int(.94 * (h - 1))), int(.52 * (w - 1))])
    person = Sheet(np.broadcast_to(np.array([.62, .38, .3], 'f'), (h, w, 3)).copy(),
                   body.astype('f'), np.full((h, w), foot, 'f'))
    yield Chart('dev-floor-person', foot, [floor, person])
