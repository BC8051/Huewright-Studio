"""Lens Blur. Coordinates are normalized in the edited frame, with 1 nearest."""
from dataclasses import dataclass, replace
import math

import cv2
import numpy as np

from .color import as_float, linear_to_srgb, srgb_to_linear, to_u16

SHAPES = ('circle', 'bubble', 'five', 'ring', 'anamorphic')
STYLES = {
    'natural': (.32, 'circle', .10, .12),
    'soft': (.43, 'circle', 0., .04),
    'portrait': (.78, 'circle', .24, .18),
    'night': (.64, 'circle', .12, .72),
    'bubble': (.64, 'bubble', 0., .44),
    'five': (.60, 'five', 0., .35),
    'ring': (.62, 'ring', 0., .32),
    'anamorphic': (.70, 'anamorphic', .08, .38),
    'cat_eye': (.73, 'circle', .94, .38),
}


@dataclass(frozen=True)
class Correction:
    mode: str
    points: tuple
    size: float = .06  # diameter as a fraction of shorter side
    feather: float = .6
    flow: float = 1.
    amount: float = 1.
    auto_mask: bool = True


@dataclass(frozen=True)
class LensBlur:
    enabled: bool = False
    amount: float = .5
    shape: str = 'circle'
    cat_eye: float = 0.
    boost: float = .2
    mode: str = 'subject'
    low: float = .55
    high: float = .8
    region: tuple = (.5, .5, .5, .5)
    strokes: tuple[Correction, ...] = ()
    depth_model: str = ''
    subject_model: str = ''
    alpha_model: str = ''
    renderer: int = 1
    foreground: float = 1.
    background: float = 1.
    gradient: tuple = ()   # far-to-near direction in edited coordinates
    full_plane: bool = False
    planes: tuple = ()     # optional rear start, rear end and matte depth
    layers: bool = False   # F5 research: multi-layer premultiplied compositor

    @property
    def active(self):
        return self.enabled and self.amount > 0

    def preset(self, key):
        amount, shape, eye, boost = STYLES[key]
        return replace(self, enabled=True, amount=amount, shape=shape, cat_eye=eye, boost=boost)


def decode_lens(data):
    """Bound catalog data. Never reinterpret an unknown renderer as v1."""
    if not data:
        return LensBlur()
    if type(data.get('renderer', 1)) is not int or data.get('renderer', 1) not in (1, 2):
        raise ValueError('Unknown Lens Blur renderer')

    def unit(value):
        x = float(value)
        if not math.isfinite(x):
            raise ValueError('Invalid Lens Blur value')
        return max(0., min(1., x))

    default = LensBlur()
    strokes = []
    for item in data.get('strokes', ()):
        if item.get('mode') not in ('focus', 'blur', 'erase'):
            continue
        points = tuple((unit(x), unit(y)) for x, y in item['points'])
        if points:
            strokes.append(Correction(item['mode'], points, max(.001, unit(item['size'])),
                                      unit(item['feather']), unit(item['flow']),
                                      unit(item['amount']), bool(item['auto_mask'])))
    region = tuple(map(unit, data.get('region', default.region)))
    low, high = sorted((unit(data.get('low', default.low)), unit(data.get('high', default.high))))
    gradient = tuple(unit(v) for v in data.get('gradient', ()))
    if gradient and (len(gradient) != 4 or math.dist(gradient[:2], gradient[2:]) < .025):
        raise ValueError('Invalid focus gradient')
    full = data.get('full_plane', False)
    if type(full) is not bool or (full and (not gradient or data.get('renderer') != 2)):
        raise ValueError('Invalid Lens Blur full-plane mode')
    planes = data.get('planes', ())
    if not isinstance(planes, (list, tuple)):
        raise ValueError('Invalid Lens Blur surfaces')
    if planes and (len(planes) != 3 or data.get('renderer') != 2 or not data.get('alpha_model')
                   or any(type(v) not in (int, float) for v in planes)
                   or not 0 <= planes[0] <= planes[1] <= planes[2] <= 1):
        raise ValueError('Invalid Lens Blur surface depths')
    layers = data.get('layers', False)
    if type(layers) is not bool or (layers and (data.get('renderer') != 2 or planes)):
        raise ValueError('Invalid Lens Blur layer mode')
    return LensBlur(enabled=data.get('enabled') is True, amount=unit(data.get('amount', .5)), layers=layers,
                    renderer=data.get('renderer', 1), gradient=gradient, full_plane=full, planes=tuple(planes),
                    foreground=unit(data.get('foreground', 1)), background=unit(data.get('background', 1)),
                    shape=data['shape'] if data.get('shape') in SHAPES else 'circle',
                    cat_eye=unit(data.get('cat_eye', 0)), boost=unit(data.get('boost', .2)),
                    mode=data['mode'] if data.get('mode') in ('subject', 'manual', 'area') else 'subject',
                    low=low, high=high, region=region if len(region) == 4 else default.region,
                    strokes=tuple(strokes), **{key: str(data.get(key, ''))[:80] for key in
                                               ('depth_model', 'subject_model', 'alpha_model')})


def relative_map(values, semantics):
    """Adapt *registered* device planes. Reject holes and ambiguous units."""
    data = np.asarray(values, np.float32)
    if data.ndim != 2 or not data.size or not np.isfinite(data).all():
        raise ValueError('Invalid depth plane')
    if semantics == 'metric':
        if data.min() <= 0:
            raise ValueError('Expected positive metric depth')
        data = 1. / data
    elif semantics not in ('disparity', 'inverse'):
        raise ValueError('Unknown depth convention')
    lo, hi = np.percentile(data, (.5, 99.5))
    if hi <= lo:
        raise ValueError('No usable depth variation')
    return np.clip((data - float(lo)) / float(hi - lo), 0., 1.).astype(np.float32)


def focus_range(depth, settings, subject=None):
    if settings.mode == 'manual':
        return settings.low, settings.high
    h, w = depth.shape
    if settings.mode == 'area':
        x, y, u, v = settings.region
        # Include a small neighbourhood for a single click. Keep the click at
        # the centre of the sample even at the last pixel of the frame.
        a, b = sorted((round(x * (w - 1)), round(u * (w - 1))))
        c, d = sorted((round(y * (h - 1)), round(v * (h - 1))))
        rx, ry = max(0, 2 - (b - a) // 2), max(0, 2 - (d - c) // 2)
        values = depth[max(0, c-ry):d+ry+1, max(0, a-rx):b+rx+1]
        weights = np.ones_like(values)
        if x == u and y == v:
            weights = np.exp(-((values - depth[c, a]) / .065)**2)
    else:
        values = depth
        weights = np.ones_like(depth) if subject is None else cv2.resize(subject, (w, h))**3
        if weights.max() < .05:
            weights = .1 + depth**2
        else:
            count, labels, stats, _ = cv2.connectedComponentsWithStats((weights > .18).astype(np.uint8))
            if count > 1:
                main = 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])
                weights = weights * (labels == main)
    # Fit the dominant depth cluster, excluding outliers and bystanders.
    hist = np.histogram(values, 128, (0, 1), weights=weights)[0]
    peak = (np.convolve(hist, np.hanning(19), 'same').argmax() + .5) / 128
    # Retain contiguous shoulder depth. Exclude isolated depth clusters.
    reach = .14
    if settings.mode == 'subject':
        smooth = np.convolve(hist, np.ones(5), 'same')
        occupied = np.flatnonzero(smooth > .008*smooth.max())
        for group in np.split(occupied, np.flatnonzero(np.diff(occupied) > 3) + 1):
            if group.size and group[0] <= int(peak*128) <= group[-1]:
                hist[:group[0]] = 0
                hist[group[-1]+1:] = 0
                reach = .32
                break
    hist[np.abs((np.arange(128) + .5) / 128 - peak) > reach] = 0
    cdf = np.cumsum(hist)
    low, high = (np.searchsorted(cdf, cdf[-1] * np.array([.08, .92])) + .5) / 128
    return max(0., float(low) - .04), min(1., float(high) + .04)


def signed_coc(depth, interval):
    """Signed normalized radius. Negative behind focus, positive in front."""
    low, high = interval
    return np.minimum(depth - low, 0.) + np.maximum(depth - high, 0.)


def map_radius(coc, settings):
    """C1 focus shoulder. Unmodified maximum and independently variable sides."""
    if settings.renderer == 1:
        return coc
    if settings.renderer != 2 or not (0 <= settings.foreground <= 1 and 0 <= settings.background <= 1):
        raise ValueError('Invalid Lens Blur version or falloff')
    t = np.minimum(abs(coc) / .045, 1.)
    return (np.maximum(coc, 0)*settings.foreground + np.minimum(coc, 0)*settings.background) * t*(2-t)


def sample_plane(plane, frame, box):
    """Pixel-centred sampling with global coordinates across tile boundaries."""
    y, x, end, right = box
    h, w = frame
    if plane.shape == frame:
        return plane[y:end, x:right]
    yy = (np.arange(y, end, dtype=np.float32) + .5) * (plane.shape[0] / h) - .5
    xx = (np.arange(x, right, dtype=np.float32) + .5) * (plane.shape[1] / w) - .5
    return cv2.remap(plane, *np.meshgrid(xx, yy), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def depth_view(depth, coc):
    """Diagnostic display only, never an export input."""
    near = np.array([1., .38, .08], np.float32)
    far = np.array([.15, .34, 1.], np.float32)
    view = far + depth[..., None] * (near - far)
    focused = np.array([.28, .98, .64], np.float32)
    return to_u16(np.where((abs(coc) < 1e-6)[..., None], focused, view * (1 - .45 * abs(coc[..., None]))))


def render_lens(image, depth, settings, *, subject=None, live=False, tile=768,
                progress=None, visualize=False, refine=None, opaque_only=False, prior=None):
    """Render RGB16 or float sRGB without changing input. No Qt or model dependency."""
    if not settings.enabled or not (settings.amount or visualize):
        return image
    from .bokeh_renderer import composite, nodes_for
    depth = np.asarray(depth, np.float32)
    if depth.ndim != 2 or not depth.size or not np.isfinite(depth).all() or depth.min() < 0 or depth.max() > 1:
        raise ValueError('Expected finite relative inverse depth in [0,1]')
    interval = focus_range(depth, settings, subject)
    if settings.planes and (settings.renderer != 2 or refine is None):
        raise ValueError('Expected a registered foreground and background')
    if (not visualize and not settings.strokes and not settings.planes and
            interval[0] <= depth.min() and interval[1] >= depth.max()):
        return image
    h, w = image.shape[:2]
    radius = max(h, w) * .023 * settings.amount
    # Align reduction grids to the frame origin. Cover the widest pupil,
    # resampling filter, local highlight detector and edge guidance support.
    extent = radius
    opaque_lab = settings.renderer == 2 and not live and refine is not None and opaque_only
    if opaque_lab and not settings.strokes:
        # Guided inverse depth is bounded by [0,1]. The smoothed focus
        # shoulder can only shrink the absolute signed radius. A brush can
        # push it to full scale so retain the full grid for painted frames.
        extent *= max(interval[0]*settings.background, (1-interval[1])*settings.foreground)
        extent += 1.e-4
    max_node = nodes_for(extent, live, settings.renderer == 2)[-1]
    scale = 2 ** max(0, int(math.log2(max(1., max_node / (4 if live else 8)))))
    pad = math.ceil(max_node + 3 * scale + 34)
    if opaque_lab:
        # The basic surface compositor still needs both visibility passes.
        # There is no matting search, mixed witness or secondary compositor.
        pad = 2*math.ceil(max_node) + 6*scale + 34
    elif settings.renderer == 2 and not live and refine is not None:
        # Two consecutive finite supports (32px reconstruction + visibility)
        # and the output PSF must fit inside the tile halo.
        pad += math.ceil(max_node + 3 * scale + 66)
    out = np.empty_like(image, dtype=np.uint16 if visualize else image.dtype)
    total = math.ceil(h / tile) * math.ceil(w / tile)
    count = 0
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            if progress:
                progress(count, total)
            bottom, right = min(h, y + tile), min(w, x + tile)
            top, left = max(0, y-pad)//scale*scale, max(0, x-pad)//scale*scale
            end, edge = min(h, math.ceil((bottom+pad)/scale)*scale), min(w, math.ceil((right+pad)/scale)*scale)
            box = top, left, end, edge
            rgb = as_float(image[top:end, left:edge])
            z = sample_plane(depth, (h, w), box)
            split = None
            if refine is not None:
                z, split = refine(rgb, z, (h, w), box)
            if settings.planes and split is None:
                raise ValueError('Missing foreground coverage')
            coc = signed_coc(z, interval)
            corrected = None
            if split is not None:
                opacity, fg, bg = split
                front, rear = signed_coc(fg, interval), signed_coc(bg, interval)
                if settings.strokes:
                    from .depth_refinement import correct
                    unpainted = front, rear
                    front = correct(image, rgb, front, box, settings.strokes)
                    rear = correct(image, rgb, rear, box, settings.strokes)
                    if settings.renderer == 2:
                        corrected = (front != unpainted[0]) | (rear != unpainted[1])
            if settings.strokes:
                from .depth_refinement import correct
                coc = correct(image, rgb, coc, box, settings.strokes)
            core = np.s_[y-top:bottom-top, x-left:right-left]
            if visualize in ('focus', 'foreground'):
                def mask(values):
                    return (abs(values) < 1e-6 if visualize == 'focus' else values > 0).astype('f')
                visible = mask(coc[core])
                if split is not None:
                    visible = opacity[core]*mask(front[core]) + (1-opacity[core])*mask(rear[core])
                output = to_u16(np.repeat(visible[..., None], 3, axis=2))
            elif visualize:
                output = depth_view(z[core], coc[core])
                if split is not None:
                    a = opacity[core][..., None]
                    output = np.rint(a * depth_view(fg[core], front[core]) +
                                     (1.-a) * depth_view(bg[core], rear[core])).astype(np.uint16)
            elif not np.any(coc) and split is None:
                output = image[y:bottom, x:right]
            else:
                linear = srgb_to_linear(rgb)
                coc = map_radius(coc, settings)
                explicit = bool(settings.planes) and not live
                if split is not None:
                    front, rear = map_radius(front, settings), map_radius(rear, settings)
                if prior is not None:
                    # F8: only add the blur the photograph does not already have.
                    from .lens_prior_blur import subtract
                    present = sample_plane(prior, (h, w), box)
                    coc = subtract(coc * radius, present) / radius
                    if split is not None:
                        front = subtract(front * radius, present) / radius
                        rear = subtract(rear * radius, present) / radius
                if split is not None and not explicit:
                    from .depth_refinement import emitters
                    split = emitters(linear, opacity, front * radius, rear * radius)
                if explicit:
                    # Use both known sheets, including behind a translucent
                    # foreground. Keep the same operator with and without paint.
                    from .lens_layers import layered
                    base = layered(linear, opacity, front*radius, rear*radius,
                                   settings, (h, w), (top, left), explicit=True)
                else:
                    base = composite(linear, coc * radius, settings, (h, w),
                                     (top, left), live=live, split=split)
                if settings.renderer == 2 and not live and not explicit and split is not None:
                    from .lens_layers import refine_coverage
                    base = refine_coverage(base, linear, opacity, front*radius, rear*radius,
                                           settings, (h, w), (top, left), corrected)
                output = linear_to_srgb(base[core])
                if image.dtype == np.uint16:
                    output = to_u16(output)
            out[y:bottom, x:right] = output
            count += 1
    if progress:
        progress(count, total)
    return out
