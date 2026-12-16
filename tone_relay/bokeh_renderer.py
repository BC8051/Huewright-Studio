"""Aperture integration in linear light. All spatial coordinates refer to the full frame."""
from functools import lru_cache
import math

import cv2
import numpy as np

from .lens_convolve import correlate, layout_ok, native_nodes, node_blend, node_prepare, node_resolve


@lru_cache(maxsize=384)
def aperture(shape, radius, dx=0., dy=0.):
    """Area-sample a pupil. Off-axis mechanical clipping acts in the radial direction."""
    side = 2 * math.ceil(radius) + 1
    grid = (np.arange(side * 4, dtype=np.float32) + .5 - 2 * side) / (4 * radius)
    x, y = np.meshgrid(grid, grid)
    rho = np.hypot(x, y)
    if dx or dy:
        # Intersection of displaced stops, normalized along the tangential axis.
        offset = min(.77, .64 * math.hypot(dx, dy))
        radial = (x * dx + y * dy) / math.hypot(dx, dy)
        rho = np.sqrt(rho**2 + 2 * abs(radial) * offset + offset**2)
    if shape == 'anamorphic':
        rho = np.sqrt(rho**2 + 2.45 * x**2)
    elif shape == 'five':
        angle = (np.arctan2(y, x) + math.pi/2) % (2 * math.pi/5) - math.pi/5
        rho *= np.cos(angle) / math.cos(math.pi/5)
    elif shape not in ('circle', 'ring', 'bubble'):
        raise ValueError('Unknown bokeh pupil')
    transmission = (rho <= 1).astype(np.float32)
    if shape == 'ring':
        transmission *= rho >= .7
    elif shape == 'bubble':
        transmission *= .22 + .78 * rho**8
    kernel = transmission.reshape(side, 4, side, 4).mean((1, 3))
    if kernel.sum() == 0:
        kernel[side//2, side//2] = 1
    kernel /= kernel.sum()
    kernel.setflags(write=False)
    return kernel


def _integrate(data, shape, radius, eye, frame, origin, step, precise=False):
    if precise and shape == 'circle' and not eye:
        from .lens_pupil import circle
        return correlate(data, circle(radius))

    def convolve(patch, dx=0., dy=0.):
        return correlate(patch, aperture(shape, radius, dx, dy))

    if not eye:
        return convolve(data)
    # Bilinear partition of unity across a frame-anchored pupil lattice.
    # Convolve just the support of each tent, including the kernel halo.
    def supports(n, length, start):
        coords = ((np.arange(n, dtype=np.float32) + .5) * step + start) / length * 6 - 3
        for i in range(-3, 4):
            weight = np.maximum(0., 1. - abs(coords - i))
            indices = np.flatnonzero(weight)
            if indices.size:
                lo, hi = indices[0], indices[-1] + 1
                a, b = max(0, lo - math.ceil(radius)), min(n, hi + math.ceil(radius))
                yield i * eye / 3, slice(a, b), slice(lo-a, hi-a), slice(lo, hi), weight[lo:hi]

    result = np.zeros_like(data)
    columns = list(supports(data.shape[1], frame[1], origin[1]))
    for dy, y, cy, oy, wy in supports(data.shape[0], frame[0], origin[0]):
        for dx, x, cx, ox, wx in columns:
            patch = convolve(data[y, x], dx, dy)
            result[oy, ox] += patch[cy, cx] * (wy[:, None] * wx)[..., None]
    return result


def _radiance(rgb, radii, boost):
    if not boost:
        return rgb
    peak = rgb.max(axis=2)
    # Compact maxima only. A flat bright surface, even with a straight dark
    # boundary, must not become a dense field of emitters.
    surround = cv2.boxFilter(peak, -1, (13, 13), borderType=cv2.BORDER_REPLICATE)
    isolated = np.clip((peak - surround - .48) * 3.2, 0., 1.)
    bright = np.clip((peak - .68) * 4., 0., 1.)
    weight = isolated * bright * np.minimum(1., abs(radii) / 3)
    return rgb * (1. + boost * 8. * weight[..., None])


def _filter_layer(data, radius, settings, frame, origin, live):
    # Powers of two keep neighbouring tiles on the same sampling grid.
    step = 2 ** max(0, int(math.log2(max(1., radius / (4 if live else 8)))))
    h, w = data.shape[:2]
    if step > 1:
        data = cv2.copyMakeBorder(data, 0, -h % step, 0, -w % step, cv2.BORDER_REPLICATE)
        # OpenCV's integer-area fast path only accepts up to four channels.
        size = (data.shape[1] // step, data.shape[0] // step)
        data = np.dstack((cv2.resize(data[..., :4], size, interpolation=cv2.INTER_AREA),
                          cv2.resize(data[..., 4], size, interpolation=cv2.INTER_AREA)))
    blurred = _integrate(data, settings.shape, radius/step, settings.cat_eye, frame, origin, step, settings.renderer == 2)
    if step > 1:
        blurred = cv2.resize(blurred, None, fx=step, fy=step, interpolation=cv2.INTER_LINEAR)[:h, :w]
    return blurred


def _support(radii, left, right, node, split, live):
    # Bound work to emitters that can contribute to this radius. Include
    # two halos for filtered cumulative visibility under foreground spill.
    inside = (radii > left) & (radii < right)
    selection = None
    if split is not None:
        idx, _, front, rear, _, _ = split
        selection = ((front > left) & (front < right)) | ((rear > left) & (rear < right))
        inside[idx] = selection
    x, y, w, h = cv2.boundingRect(inside.view(np.uint8))
    if not w:
        return None
    step = 2 ** max(0, int(math.log2(max(1., abs(node) / (4 if live else 8)))))
    pad = 2 * math.ceil(abs(node)) + 4*step
    x0, y0 = max(0, x-pad)//step*step, max(0, y-pad)//step*step
    roi = np.s_[y0:y+h+pad, x0:x+w+pad]
    return roi, y0, x0


def nodes_for(radius, live, precise):
    # The central disk stays entirely inside one pixel until r=.5.
    # Use the same footprint grid for halo calculation and compositing.
    if precise:
        nodes = [0., .5, .8, 1.2, 2.] if live else [0., .5, .625, .8, 1., 1.25, 1.5, 1.75, 2.]
        ratio = 1.65 if live else 1.24
    else:
        nodes = [0., 1., 2.]
        ratio = 1.85 if live else 1.42
    while nodes[-1] < radius:
        nodes.append(nodes[-1] * ratio)
    return nodes


def composite(rgb, radii, settings, frame, origin, *, live=False, split=None):
    """Split each emitter between adjacent signed CoC samples.

    The fifth channel tracks all surfaces up to this plane. Nearer surfaces
    do not darken the far radiance estimate. The final near layer can spill
    outward across focused detail while a fully sharp occluder blocks the rear.
    """
    far, near = float(radii.min()), float(radii.max())
    if split is not None:
        idx, opacity, front, rear, fg, bg = split
        far = min(far, float(rear.min()))
        near = max(near, float(front.max()))
    nodes = nodes_for(max(-far, near), live, settings.renderer == 2)
    nodes = [-r for r in nodes[:0:-1]] + nodes
    composite_rgb = np.zeros_like(rgb)
    light = _radiance(rgb, radii, settings.boost)
    coverage = np.zeros_like(radii, dtype=bool)
    fast = (split is None and radii.dtype == np.float32 and light.dtype == np.float32
            and layout_ok(light, radii) and native_nodes())
    for i, node in enumerate(nodes):
        left = nodes[i-1] if i else node - 1
        right = nodes[i+1] if i+1 < len(nodes) else node + 1
        if far >= right or near <= left:
            continue
        support = _support(radii, left, right, node, split, live)
        if support is None:
            continue
        roi, y0, x0 = support
        result, valid = composite_rgb[roi], coverage[roi]

        def basis(values):
            total = np.clip((right - values) / (right - node), 0., 1.)
            return np.minimum(total, np.maximum((values - left) / (node - left), 0.)), total

        if fast and node:
            # Same float32 operations as below, fused into three native passes.
            data = node_prepare(light[roi], radii[roi], left, node, right)
            layer = _filter_layer(data, abs(node), settings, frame, (origin[0]+y0, origin[1]+x0), live)
            color, alpha, missing = node_resolve(layer, valid)
            if node > 0 and missing and valid.any():
                missing = ~valid & (alpha > 0) & (alpha < .9999)
                side = 2 * math.ceil(node) + 1
                known = cv2.boxFilter(valid.astype(np.float32), -1, (side, side))
                extend = cv2.boxFilter(result, -1, (side, side))
                fill = missing & (known > 1e-5)
                result[fill] = extend[fill] / known[fill, None]
                valid |= fill
            node_blend(result, valid, color, alpha)
            continue
        mass, tail = basis(radii[roi])
        if split is not None:
            keep = ((idx[0] >= y0) & (idx[0] < y0 + mass.shape[0]) &
                    (idx[1] >= x0) & (idx[1] < x0 + mass.shape[1]))
            points = idx[0][keep] - y0, idx[1][keep] - x0
            fm, ft = basis(front[keep])
            bm, bt = basis(rear[keep])
            a = opacity[keep]
            mass[points] = a*fm + (1.-a)*bm
            tail[points] = a*ft + (1.-a)*bt
            contribution = fg[keep]*fm[:, None] + bg[keep]*bm[:, None]
        if not node:
            color = rgb[roi]
            if split is not None:
                color = color.copy()
                color[points] = contribution / np.maximum(mass[points][:, None], 1e-7)
            alpha = mass / np.maximum(tail, 1e-7)
        else:
            data = np.empty((*mass.shape, 5), np.float32)
            np.multiply(light[roi], mass[..., None], out=data[..., :3])
            if split is not None:
                data[..., :3][points] = contribution
            data[..., 3], data[..., 4] = mass, tail
            position = origin[0]+y0, origin[1]+x0
            layer = _filter_layer(data, abs(node), settings, frame, position, live)
            density = np.maximum(layer[..., 3], 0.)
            alpha = np.clip(density / np.maximum(layer[..., 4], 1e-6), 0., 1.)
            color = layer[..., :3] / np.maximum(density[..., None], 1e-6)
            color[density < 1e-6] = 0.
            alpha[density < 1e-6] = 0.
        # Under an overlapping foreground, extend available background only
        # across the footprint. Never put black into an unseen region.
        missing = ~valid & (alpha > 0) & (alpha < .9999)
        if node > 0 and missing.any() and valid.any():
            side = 2 * math.ceil(node) + 1
            known = cv2.boxFilter(valid.astype(np.float32), -1, (side, side))
            extend = cv2.boxFilter(result, -1, (side, side))
            fill = missing & (known > 1e-5)
            result[fill] = extend[fill] / known[fill, None]
            valid |= fill
        alpha[~valid & (alpha > 0)] = 1.
        result += (color - result) * alpha[..., None]
        valid |= alpha > 0
    composite_rgb[~coverage] = rgb[~coverage]
    return np.maximum(composite_rgb, 0.)
