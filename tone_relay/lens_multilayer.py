"""F5 multi-layer Lens Blur compositor. Opt-in research path, CPU reference.

Layers are ordered far -> near. Each has coverage (alpha) and a per-pixel
relative inverse depth, so a subject keeps relief, a forward prop keeps its
own nearer depth, and a bystander keeps the far depth it was seen at.

Pipeline, all in linear light with premultiplied alpha:
1. Peel the observation near -> far. I = a F + (1 - a) R. The premultiplied
   aF is solved against a local estimate of R from clear neighbours; R is
   what the farther layers show. Hidden parts are filled by push-pull from visible
   samples of the same layer, never with black and never with the occluder.
2. Render each layer by depth-sliced scatter (each emitter spreads with its
   own circle of confusion; adjacent slices share a partition of unity), on
   premultiplied colour and coverage together.
3. Composite far -> near with the 'over' operator using the blurred coverage.

This removes the two halo sources of single-sheet gather: sharp foreground
colour leaking into a blurred background, and blurred background showing
through an opaque, focused foreground.
"""
import math

import cv2
import numpy as np


def push_pull(values, weight, levels=10):
    """Fill pixels with weight 0 from weighted neighbours at coarser scales."""
    v = np.asarray(values, np.float32)
    w = np.asarray(weight, np.float32)
    vw = v * (w[..., None] if v.ndim == 3 else w)
    pyramid = [(vw, w)]
    for _ in range(levels):
        a, b = pyramid[-1]
        if min(b.shape) < 4:
            break
        pyramid.append((cv2.pyrDown(a), cv2.pyrDown(b)))
    acc, wacc = pyramid[-1]
    for a, b in reversed(pyramid[:-1]):
        up = cv2.pyrUp(acc, dstsize=b.shape[::-1])
        wup = cv2.pyrUp(wacc, dstsize=b.shape[::-1])
        # Keep observed evidence, top up only what is missing at this scale.
        lack = np.clip(1 - b, 0, 1)
        acc = a + (up * (lack[..., None] if a.ndim == 3 else lack))
        wacc = b + wup * lack
    out = acc / np.maximum(wacc[..., None] if acc.ndim == 3 else wacc, 1e-8)
    return np.where((w > 0)[..., None] if v.ndim == 3 else w > 0, v, out).astype(np.float32)


def _local_mean(rgb, mask, radius):
    side = (2 * radius + 1,) * 2
    m = mask.astype(np.float32)
    s = cv2.blur(m, side)
    return cv2.blur(rgb * m[..., None], side) / np.maximum(s, 1e-6)[..., None], s


def peel(rgb, alpha, radius=12):
    """Split I into the premultiplied foreground P = aF and the remainder behind.

    P = I - (1 - a) B is well conditioned for thin strands (error (1-a)|dB|),
    whereas straight F = P / a amplifies noise by 1/a. Only P is rendered.
    """
    a = np.clip(np.asarray(alpha, np.float32), 0, 1)
    solid, clear = a >= .98, a <= .02
    b_est, b_sup = _local_mean(rgb, clear, radius)
    b_est = np.where((b_sup > 1e-4)[..., None], b_est, push_pull(rgb, clear.astype('f')))
    x = a[..., None]
    premul = np.clip(rgb - (1 - x) * b_est, 0, rgb)
    premul = np.where(solid[..., None], rgb, np.where(clear[..., None], 0, premul))
    remainder = np.where(clear[..., None], rgb, b_est)
    # Behind an opaque occluder nothing was observed: fill from what was seen.
    seen = np.clip((.98 - a) / .96, 0, 1)
    remainder = push_pull(remainder, seen)
    return premul.astype(np.float32), remainder.astype(np.float32)


def decompose(rgb, alphas):
    """Premultiplied colours for layers far -> near. Index 0 is the opaque backing."""
    colors = [None] * len(alphas)
    rest = np.asarray(rgb, np.float32)
    for i in range(len(alphas) - 1, 0, -1):
        colors[i], rest = peel(rest, alphas[i])
    colors[0] = rest
    return colors


def _slices(radius, limit):
    from .bokeh_renderer import nodes_for
    nodes = nodes_for(limit, False, True)
    for i, node in enumerate(nodes):
        left = nodes[i - 1] if i else -1.
        right = nodes[i + 1] if i + 1 < len(nodes) else node + 1.
        mass = np.clip(np.minimum((radius - left) / max(node - left, 1e-6),
                                  (right - radius) / max(right - node, 1e-6)), 0, 1)
        if mass.any():
            yield node, mass.astype(np.float32)


def scatter(premul, alpha, radius, settings, frame, origin):
    """Depth-sliced scatter of a premultiplied layer. Returns (rgb, coverage)."""
    from .bokeh_renderer import _filter_layer
    r = np.abs(radius).astype(np.float32)
    limit = float(r.max(initial=0))
    if limit <= .5:
        return premul, alpha
    acc = np.zeros((*alpha.shape, 5), np.float32)
    data = np.dstack([premul, alpha, np.ones_like(alpha)])
    for node, mass in _slices(r, limit):
        values = data * mass[..., None]
        if node:
            values = _filter_layer(values, node, settings, frame, origin, False)
        acc += values
    # Slice kernels of different size do not sum exactly to one where the
    # radius changes. Normalize by the blurred partition of unity.
    density = np.maximum(acc[..., 4], 1e-6)
    return acc[..., :3] / density[..., None], np.clip(acc[..., 3] / density, 0, 1)


def scatter_ordered(premul, alpha, radius, settings, frame, origin):
    """Signed depth slices of one layer, composited far -> near ('over').

    Summing slices (scatter) lets a heavily blurred far slice wash over a thin
    nearer object of the same layer: a horn tip, a rail, a spectacle frame.
    Here each slice's coverage is normalized by the blurred 'surfaces up to
    this plane' mass, as in the R2 compositor, and then placed over the
    farther slices. Returns premultiplied rgb and coverage.
    """
    from .bokeh_renderer import _filter_layer, nodes_for
    r = np.asarray(radius, np.float32)
    far, near = float(r.min()), float(r.max())
    if max(-far, near) <= .5:
        return premul, alpha
    nodes = nodes_for(max(-far, near), False, True)
    nodes = [-x for x in nodes[:0:-1]] + nodes
    out = np.zeros_like(premul)
    cov = np.zeros_like(alpha)
    for i, node in enumerate(nodes):
        left = nodes[i - 1] if i else node - 1
        right = nodes[i + 1] if i + 1 < len(nodes) else node + 1
        if far >= right or near <= left:
            continue
        total = np.clip((right - r) / (right - node), 0., 1.)
        mass = np.minimum(total, np.maximum((r - left) / (node - left), 0.))
        if not mass.any():
            continue
        data = np.dstack([premul * mass[..., None], alpha * mass, total]).astype(np.float32)
        if node:
            data = _filter_layer(data, abs(node), settings, frame, origin, False)
        a_k = np.maximum(data[..., 3], 0)
        w = np.clip(a_k / np.maximum(data[..., 4], 1e-6), 0, 1)
        color = np.where((a_k > 1e-6)[..., None], data[..., :3] / np.maximum(a_k, 1e-6)[..., None], 0)
        # Premultiplied 'over': this slice in front of everything farther.
        out = color * w[..., None] + out * (1 - w)[..., None]
        cov = w + cov * (1 - w)
    return out, np.clip(cov, 0, 1)


ORDERED = True   # False reproduces the first F5 summed-slice scatter
GUIDED_BACKING = True   # False reproduces F5 before the F5.1 fix
MATTE_CONSISTENCY = False   # rejected on dev families (F5.1), kept for replay
MATTE_TOL = .08


def gather(rgb, radius, settings, frame, origin):
    """Baseline: each OUTPUT pixel averages with its own radius (no occlusion)."""
    from .bokeh_renderer import _filter_layer
    r = np.abs(radius).astype(np.float32)
    limit = float(r.max(initial=0))
    out = np.zeros_like(rgb)
    data = np.dstack([rgb, np.ones(rgb.shape[:2], np.float32), np.ones(rgb.shape[:2], np.float32)])
    for node, mass in _slices(r, limit):
        layer = data if not node else _filter_layer(data, node, settings, frame, origin, False)
        out += layer[..., :3] * mass[..., None]
    return out


def render_layers(rgb, alphas, radii, settings, *, frame=None, origin=(0, 0), colors=None, boost=None):
    """Composite layers far -> near. radii are signed CoC in pixels per layer."""
    from .bokeh_renderer import _radiance
    rgb = np.asarray(rgb, np.float32)
    frame = frame or rgb.shape[:2]
    if len(alphas) != len(radii) or not alphas:
        raise ValueError('One radius field per layer')
    colors = colors or decompose(rgb, alphas)
    # Fraction of each layer actually observed: nearer layers hide the rest.
    seen = [None] * len(alphas)
    hidden = np.ones(rgb.shape[:2], np.float32)
    for i in range(len(alphas) - 1, -1, -1):
        seen[i] = hidden.copy()
        if i:
            hidden *= 1 - np.clip(alphas[i], 0, 1)
    out = None
    for i, (a, color, r) in enumerate(zip(alphas, colors, radii)):
        a = np.ones(rgb.shape[:2], np.float32) if i == 0 else np.clip(a, 0, 1).astype(np.float32)
        straight = color / np.maximum(a, .05)[..., None]
        gain = _radiance(straight, r, settings.boost if boost is None else boost) / np.maximum(straight, 1e-6)
        light = color * np.where(straight > 1e-6, gain, 1)
        # The opaque backing holds everything the matte missed (thin near
        # props, rails, frames), so its slices need depth order. A matte
        # layer is a smooth surface; ordering its split slices would count
        # one edge twice, so it keeps the coverage-exact summed scatter.
        spread = scatter_ordered if ORDERED and i == 0 else scatter
        prgb, cov = spread(light, a, r, settings, frame, origin)
        # Normalized convolution over observed samples: invented fill behind
        # an occluder only contributes where no observed sample is in reach.
        w = np.clip(seen[i], 0, 1)
        if w.min() < .999:
            wrgb, wcov = spread(light * w[..., None], a * w, r, settings, frame, origin)
            trust = np.clip(wcov / np.maximum(cov, 1e-6) * 4, 0, 1)[..., None]
            ratio = wrgb / np.maximum(wcov, 1e-6)[..., None] * cov[..., None]
            prgb = trust * ratio + (1 - trust) * prgb
        if out is None:
            # The backing sheet covers everything; renormalize slice coverage.
            out = prgb / np.maximum(cov, 1e-6)[..., None]
        else:
            out = prgb + (1 - cov)[..., None] * out
    return np.maximum(out, 0)


def split_instances(alpha, depth, focus_depth, *, tolerance=.12, min_area=.002):
    """Separate matte components whose own depth differs from the subject.

    A portrait matte can include a bystander. Assign each connected component
    of the matte its median model depth instead of the subject's depth.
    Returns (subject_alpha, other_alpha, other_depth).
    """
    a = np.asarray(alpha, np.float32)
    z = np.asarray(depth, np.float32)
    count, labels, stats, _ = cv2.connectedComponentsWithStats((a > .3).astype(np.uint8), connectivity=8)
    subject = np.zeros_like(a)
    other = np.zeros_like(a)
    other_depth = np.zeros_like(a)
    grow = cv2.dilate
    for i in range(1, count):
        if stats[i, 4] < min_area * a.size:
            mask = labels == i
            subject[mask] = 1   # tiny strands follow the subject
            continue
        mask = labels == i
        med = float(np.median(z[mask]))
        target = other if abs(med - focus_depth) > tolerance else subject
        target[mask] = 1
        if target is other:
            other_depth[mask] = med
    # Soft edges follow the nearest hard label.
    near = grow(subject, np.ones((5, 5), np.uint8))
    s_alpha = np.where((labels == 0) & (near > 0), a, a * subject)
    o_alpha = a * other
    return s_alpha.astype(np.float32), o_alpha.astype(np.float32), other_depth


def build_layers(image, depth, alpha, subject, settings, *, frame=None, refine_depth=True):
    """Automatic F5 layers from model outputs. Returns (alphas, depths, interval).

    The backing keeps model depth, with the surface behind the subject filled
    from visible background (not the subject's depth). The subject keeps its
    own per-pixel relief, so a forward prop is nearer than the face. A matte
    component whose depth differs from the focused subject becomes its own
    layer at its own depth (a bystander is not pulled into focus).
    """
    from .lens_blur import focus_range
    from .lens_confidence import automatic_depth
    h, w = frame or image.shape[:2]

    def grid(p, interp=cv2.INTER_LINEAR):
        return cv2.resize(np.asarray(p, np.float32), (w, h), interpolation=interp)

    sub = None if subject is None else grid(subject)
    if refine_depth:
        d, evidence = automatic_depth(image, np.asarray(depth, np.float32), subject)
    else:
        from .lens_confidence import DepthEvidence
        d, evidence = np.asarray(depth, np.float32), DepthEvidence('scene', 0., (), (), 0., 0., 0., None)
    d = np.clip(grid(d), 0, 1)
    a = np.clip(grid(alpha), 0, 1)
    interval = focus_range(d, settings, sub)
    focus = .5 * (interval[0] + interval[1])
    if MATTE_CONSISTENCY and sub is not None:
        a = consistent_matte(a, d, sub, interval)
    core = cv2.erode((a >= .9).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    clear = cv2.erode((a <= .05).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    # Mixed pixels carry blended depth; take each side from its pure samples.
    backing = push_pull(d, clear.astype(np.float32))
    front = push_pull(d, core.astype(np.float32)) if core.any() else d
    s_alpha, o_alpha, o_depth = split_instances(a, front, focus)
    o_depth = push_pull(o_depth, (o_alpha > .5).astype(np.float32)) if (o_alpha > .5).any() else backing
    alphas = [np.ones_like(a), o_alpha, s_alpha]
    depths = [backing, o_depth, front]
    if not o_alpha.any():
        alphas, depths = [alphas[0], alphas[2]], [depths[0], depths[2]]
    return alphas, depths, interval, evidence


def consistent_matte(alpha, depth, subject, interval, *, tol=MATTE_TOL):
    """Reconcile a portrait matte with depth and subject saliency.

    A matte value is treated as coverage, so a hole in the face would let the
    far backing (and its blur) show through, and a blob on the background
    would pin that background into focus. Fill holes only inside the
    matte's own closed support where saliency is high AND depth agrees with
    the focused range; remove matte only where depth is clearly behind the
    focused range AND saliency is low. Everything else is left untouched.
    """
    a = np.asarray(alpha, np.float32)
    z = np.asarray(depth, np.float32)
    s = np.asarray(subject, np.float32)
    lo, hi = interval
    k = max(3, round(.02 * max(a.shape)) | 1)
    support = cv2.morphologyEx((a > .5).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)) > 0
    agrees = (z >= lo - tol) & (z <= hi + tol)
    hole = support & (a < .5) & (s > .6) & agrees
    behind = (z < lo - 2 * tol) & (s < .3)
    out = a.copy()
    out[hole] = np.maximum(a[hole], s[hole])
    out[behind] = np.minimum(a[behind], s[behind])
    return out


def guided_alpha(guide, alpha, radius=6, eps=2e-3):
    """Edge-aware upsampling of a low-resolution matte (guided filter, He et al.).

    Recovers strand-scale transitions that bilinear upsampling smears, using
    the full-resolution photo as the guide. Output clipped to [0, 1].
    """
    g = np.asarray(guide, np.float32)
    if g.ndim == 3:
        g = g @ np.array([.2126, .7152, .0722], np.float32)
    p = cv2.resize(np.asarray(alpha, np.float32), g.shape[::-1], interpolation=cv2.INTER_LINEAR)
    k = (2 * radius + 1,) * 2
    mean = lambda x: cv2.blur(x, k)
    mg, mp = mean(g), mean(p)
    a = (mean(g * p) - mg * mp) / (mean(g * g) - mg * mg + eps)
    b = mp - a * mg
    q = mean(a) * g + mean(b)
    # Keep confident interiors exactly; only the transition band is refined.
    band = (cv2.dilate(p, np.ones((5, 5), np.uint8)) - cv2.erode(p, np.ones((5, 5), np.uint8))) > .02
    return np.clip(np.where(band, q, p), 0, 1).astype(np.float32)


def render_auto(image, depth, alpha, subject, settings, *, tile=1024, progress=None, refine_alpha=False,
                refine_depth=True, prior=None):
    """F5 opt-in entry: RGB16 or float sRGB in, same type out. Tiled CPU reference.

    Model planes may be at analysis resolution; they are resampled per tile
    on the full-frame pixel grid. The matte is guided-upsampled per tile.
    """
    import math
    from .color import as_float, linear_to_srgb, srgb_to_linear, to_u16
    from .lens_blur import map_radius, sample_plane, signed_coc
    h, w = image.shape[:2]
    grid = max(np.shape(alpha)[:2], np.shape(depth)[:2], key=max)
    if max(grid) < max(h, w):
        small = cv2.resize(image, grid[::-1], interpolation=cv2.INTER_AREA)
        alphas, depths, interval, evidence = build_layers(small, depth, alpha, subject, settings, frame=grid,
                                                          refine_depth=refine_depth)
    else:
        alphas, depths, interval, evidence = build_layers(image, depth, alpha, subject, settings,
                                                          refine_depth=refine_depth)
    radius = max(h, w) * .023 * settings.amount
    reach = float(max(abs(map_radius(signed_coc(z, interval), settings)).max() for z in depths)) * radius
    pad = int(math.ceil(2 * reach + 48))
    out = np.empty_like(image, dtype=np.uint16 if image.dtype == np.uint16 else np.float32)
    tiles = [(y, x) for y in range(0, h, tile) for x in range(0, w, tile)]
    for n, (y, x) in enumerate(tiles):
        if progress:
            progress(n, len(tiles))
        y1, x1 = min(h, y + tile), min(w, x + tile)
        top, left, bottom, right = max(0, y - pad), max(0, x - pad), min(h, y1 + pad), min(w, x1 + pad)
        box = (top, left, bottom, right)
        srgb = as_float(image[top:bottom, left:right])
        lin = srgb_to_linear(srgb)
        ta = [sample_plane(np.asarray(a, np.float32), (h, w), box) for a in alphas]
        if refine_alpha:
            ta = [ta[0]] + [guided_alpha(srgb, a) if a.any() else a for a in ta[1:]]
        tz = [sample_plane(np.asarray(z, np.float32), (h, w), box) for z in depths]
        if GUIDED_BACKING:
            # Align backing depth edges to image edges (the F3 refiner's first
            # step): thin near props the matte missed keep their own depth.
            from .depth_refinement import guided
            gray = cv2.cvtColor(srgb.astype(np.float32), cv2.COLOR_RGB2GRAY)
            tz[0] = guided(gray, tz[0], max(1, min(6, round(max(h, w) / 520))))
        radii = [map_radius(signed_coc(z, interval), settings) * radius for z in tz]
        if prior is not None:
            from .lens_prior_blur import subtract
            present = sample_plane(np.asarray(prior, np.float32), (h, w), box)
            radii = [subtract(r, present) for r in radii]
        res = linear_to_srgb(render_layers(lin, ta, radii, settings, frame=(h, w), origin=(top, left)))
        core = res[y - top:y1 - top, x - left:x1 - left]
        out[y:y1, x:x1] = to_u16(core) if image.dtype == np.uint16 else core
    if progress:
        progress(len(tiles), len(tiles))
    return out, dict(interval=interval, layers=len(alphas), evidence=evidence.mode, pad=pad)


def render_hybrid(image, depth, alpha, subject, settings, *, band_px=None, progress=None, prior=None):
    """F6 candidate: R2 everywhere, the F5 layered pass only near the matte edge.

    With correct depth R2 is the best renderer (F6 arena stage 3); the layered
    pass only pays off where the matte separates two depths. The band is
    every pixel within reach (2x the largest CoC + guard) of a matte
    transition. Focus is resolved once on the full frame so the crop and the
    full render share the same interval.
    """
    import math
    from .lens_blur import focus_range, render_lens, map_radius, signed_coc
    from .lens_confidence import automatic_depth
    from dataclasses import replace
    h, w = image.shape[:2]
    d_full, _ = automatic_depth(cv2.resize(image, depth.shape[::-1], interpolation=cv2.INTER_AREA)
                                if max(depth.shape) < max(h, w) else image, np.asarray(depth, np.float32), subject)
    d = np.clip(cv2.resize(d_full, (w, h)), 0, 1)
    sub = None if subject is None else cv2.resize(np.asarray(subject, np.float32), (w, h))
    lo, hi = focus_range(d, settings, sub)
    fixed = replace(settings, mode='manual', low=lo, high=hi)
    base = render_lens(image, d, replace(fixed, layers=False), subject=sub, progress=progress, prior=prior)
    a = np.clip(cv2.resize(np.asarray(alpha, np.float32), (w, h)), 0, 1)
    edge = ((a > .02) & (a < .98)) | (cv2.morphologyEx((a > .5).astype(np.uint8), cv2.MORPH_GRADIENT,
                                                       np.ones((3, 3), np.uint8)) > 0)
    if not edge.any():
        return base
    radius = max(h, w) * .023 * settings.amount
    reach = float(np.abs(map_radius(signed_coc(d, (lo, hi)), fixed)).max()) * radius
    band = band_px or int(math.ceil(2 * reach + 8))
    dist = cv2.distanceTransform((~edge).astype(np.uint8), cv2.DIST_L2, 3)
    weight = np.clip((band - dist) / max(4., band * .25), 0, 1).astype(np.float32)
    ys, xs = np.nonzero(weight > 0)
    pad = int(math.ceil(2 * reach + 48))
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    crop = image[y0:y1, x0:x1]
    layered_out, _ = render_auto(crop, d[y0:y1, x0:x1], a[y0:y1, x0:x1],
                                 None if sub is None else sub[y0:y1, x0:x1], fixed, refine_depth=False,
                                 prior=None if prior is None else prior[y0:y1, x0:x1])
    out = base.copy()
    wt = weight[y0:y1, x0:x1][..., None]
    out[y0:y1, x0:x1] = (wt * layered_out.astype(np.float32) + (1 - wt) * base[y0:y1, x0:x1].astype(np.float32)
                         + (.5 if image.dtype == np.uint16 else 0)).astype(image.dtype)
    return out
