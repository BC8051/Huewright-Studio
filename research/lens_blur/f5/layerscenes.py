"""F5-B failure families as analytic layered scenes (development data).

Each sheet carries straight linear RGB, coverage and an affine inverse depth,
so the independent ray oracle in charts.oracle can integrate visibility on
every aperture ray. Values above 1 are scene-linear highlights.
"""
import numpy as np

from ..charts import Chart, Sheet

W, H = 384, 256


def _uv():
    y, x = np.mgrid[:H, :W].astype('f')
    return x, y, x / (W - 1), y / (H - 1)


def _plain(rgb, alpha, z):
    return Sheet(np.broadcast_to(np.asarray(rgb, 'f'), (H, W, 3)).copy(),
                 np.broadcast_to(np.asarray(alpha, 'f'), (H, W)).copy(),
                 np.broadcast_to(np.asarray(z, 'f'), (H, W)).copy())


def _line(x, y, x0, y0, x1, y1, width):
    """Anti-aliased coverage of a segment of the given full width (px)."""
    dx, dy = x1 - x0, y1 - y0
    t = np.clip(((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy), 0, 1)
    d = np.hypot(x - x0 - t * dx, y - y0 - t * dy)
    return np.clip(width / 2 + .5 - d, 0, 1)


def _ellipse(u, v, cx, cy, rx, ry, soft=1.5):
    r = np.sqrt(((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2)
    px = soft / (min(rx, ry) * min(W, H))
    return np.clip((1 - r) / px + .5, 0, 1)


def _background(seed, z=.06, lights=9, scale=1.):
    x, y, u, v = _uv()
    rng = np.random.default_rng(seed)
    t = .5 + .18 * np.cos(.11 * x + .07 * y) + .12 * np.sin(.05 * y - .03 * x) + .07 * np.cos(.31 * x)
    rgb = np.stack([.18 * t + .05, .24 * t + .06, .32 * t + .08], -1) * scale
    for _ in range(lights):
        cx, cy = rng.uniform(.05, .95) * W, rng.uniform(.05, .6) * H
        col = rng.choice([[4., 2.6, 1.2], [1.4, 2.2, 4.], [3.2, 3., 2.6]])
        rgb[(x - cx) ** 2 + (y - cy) ** 2 < 2.2] = col
    return Sheet(rgb.astype('f'), np.ones((H, W), 'f'), np.full((H, W), z, 'f'))


def _head(cx=.5, cy=.55, skin=(.62, .42, .33)):
    x, y, u, v = _uv()
    face = _ellipse(u, v, cx, cy, .085, .2)
    body = _ellipse(u, v, cx, cy + .42, .2, .26)
    a = np.maximum(face, body)
    rgb = np.empty((H, W, 3), 'f')
    rgb[:] = skin
    rgb[body > face] = (.2, .16, .3)
    # Texture on the face so that focus leakage is measurable.
    rgb *= (1 + .12 * np.sin(x * .9) * np.sin(y * .7))[..., None]
    return rgb, a


def _strands(cx, top, count, spread, length, width, seed):
    x, y, u, v = _uv()
    rng = np.random.default_rng(seed)
    a = np.zeros((H, W), 'f')
    for i in range(count):
        x0 = cx * W + rng.uniform(-spread, spread) * W
        y0 = top * H + rng.uniform(-6, 6)
        ang = rng.uniform(-2.4, -.7) if x0 < cx * W else rng.uniform(-2.4 + 1.7, -.7 + 1.7)
        x1, y1 = x0 + np.cos(ang) * length * rng.uniform(.6, 1), y0 + np.sin(ang) * length * rng.uniform(.6, 1)
        a = np.maximum(a, _line(x, y, x0, y0, x1, y1, width * rng.uniform(.5, 1.2)))
    return a


def scenes():
    x, y, u, v = _uv()

    # 1. White wig whose horn tip crosses a dark window bar of the background.
    bg = _background(1, lights=6)
    bar = (_line(x, y, .36 * W, 0, .36 * W, H, 5) + _line(x, y, 0, .3 * H, W, .3 * H, 5)).clip(0, 1)
    bg.rgb = bg.rgb * (1 - bar[..., None]) + bar[..., None] * np.array([.03, .025, .02], 'f')
    bg.rgb[(u > .36) & (v < .3)] *= 2.2  # bright window pane
    rgb, a = _head()
    wig = np.maximum(_ellipse(u, v, .5, .42, .12, .14), _strands(.5, .32, 90, .1, 60, .9, 2))
    horn = np.maximum(_line(x, y, .44 * W, .3 * H, .37 * W, .1 * H, 3), _line(x, y, .56 * W, .3 * H, .63 * W, .1 * H, 3))
    cov = np.maximum(np.maximum(a, wig), horn)
    col = np.where((wig > a)[..., None] | (horn > 0)[..., None], np.array([.92, .9, .88], 'f'), rgb)
    yield Chart('wig-window', .84, [bg, Sheet(col.astype('f'), cov.astype('f'), np.full((H, W), .84, 'f'))])

    # 2. Backlit fine hair: bright rim strands against a bright sky.
    bg = _background(3, scale=2.4, lights=4)
    rgb, a = _head(skin=(.25, .17, .14))
    hair = _strands(.5, .4, 140, .12, 70, .6, 4)
    cov = np.maximum(a, hair)
    col = np.where((hair > a)[..., None], np.array([3.2, 2.7, 1.9], 'f'), rgb)
    yield Chart('backlit-hair', .84, [bg, Sheet(col.astype('f'), cov.astype('f'), np.full((H, W), .84, 'f'))])

    # 3. Staff held forward: its depth rises toward the camera along its length.
    bg = _background(5)
    rgb, a = _head(cx=.42)
    person = Sheet(rgb, a.astype('f'), np.full((H, W), .7, 'f'))
    staff = _line(x, y, .5 * W, .95 * H, .78 * W, .08 * H, 4)
    tip = _ellipse(u, v, .78, .08, .02, .03)
    cov = np.maximum(staff, tip)
    col = np.where((tip > 0)[..., None], np.array([3.5, 3., 1.5], 'f'), np.array([.4, .26, .12], 'f'))
    zs = (.7 + .25 * (1 - v)).astype('f')       # near at the top tip
    yield Chart('staff-forward', .7, [bg, person, Sheet(np.broadcast_to(col, (H, W, 3)).astype('f').copy(), cov.astype('f'), zs)])

    # 4. Glasses: opaque thin frame and 15% tinted lenses, on the face plane.
    bg = _background(7)
    rgb, a = _head()
    face = Sheet(rgb, a.astype('f'), np.full((H, W), .8, 'f'))
    rings = np.zeros((H, W), 'f')
    lens = np.zeros((H, W), 'f')
    for cx in (.465, .535):
        r = np.hypot((u - cx) * W, (v - .5) * H)
        rings = np.maximum(rings, np.clip(1.6 - abs(r - 12), 0, 1))
        lens = np.maximum(lens, (r < 12).astype('f') * .15)
    bridge = _line(x, y, .48 * W, .5 * H, .52 * W, .5 * H, 2)
    cov = np.maximum(np.maximum(rings, bridge), lens)
    col = np.where((np.maximum(rings, bridge) > 0)[..., None], np.array([.02, .02, .03], 'f'), np.array([.5, .7, .9], 'f'))
    yield Chart('glasses', .8, [bg, face, Sheet(np.broadcast_to(col, (H, W, 3)).astype('f').copy(), cov.astype('f'), np.full((H, W), .81, 'f'))])

    # 5. Near window frame / railing in front of a focused person.
    bg = _background(9)
    rgb, a = _head()
    person = Sheet(rgb, a.astype('f'), np.full((H, W), .62, 'f'))
    rail = np.clip(_line(x, y, 0, .72 * H, W, .66 * H, 7) + _line(x, y, .3 * W, 0, .27 * W, H, 6), 0, 1)
    yield Chart('rail-front', .62, [bg, person, _plain([.7, .55, .35], rail, .97)])

    # 6. Bystander behind the subject must stay blurred.
    bg = _background(11)
    rgb2, a2 = _head(cx=.66, cy=.6, skin=(.5, .38, .3))
    by = Sheet(rgb2, a2.astype('f'), np.full((H, W), .3, 'f'))
    rgb, a = _head(cx=.47)
    hair = _strands(.47, .4, 60, .08, 45, .8, 12)
    cov = np.maximum(a, hair)
    col = np.where((hair > a)[..., None], np.array([.15, .3, .9], 'f'), rgb)
    yield Chart('bystander', .85, [bg, by, Sheet(col.astype('f'), cov.astype('f'), np.full((H, W), .85, 'f'))])

    # 7. Hand/prop reaching forward from a focused subject, ending in a highlight.
    bg = _background(13)
    rgb, a = _head(cx=.4)
    person = Sheet(rgb, a.astype('f'), np.full((H, W), .65, 'f'))
    arm = _line(x, y, .45 * W, .7 * H, .9 * W, .45 * H, 14)
    glint = _ellipse(u, v, .9, .45, .012, .018)
    cov = np.maximum(arm, glint)
    col = np.where((glint > 0)[..., None], np.array([5., 4.4, 3.6], 'f'), np.array([.6, .4, .32], 'f'))
    za = (.65 + .33 * (u - .45) / .45).astype('f')   # affine for the oracle
    yield Chart('reach-forward', .65, [bg, person, Sheet(np.broadcast_to(col, (H, W, 3)).astype('f').copy(), cov.astype('f'), za)])
