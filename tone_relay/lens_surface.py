"""Optional surface analysis for Lens Blur. Inverse depth is near-positive."""
import numpy as np


def fit_surface(depth):
    """Undo percentile saturation only for a single, well-supported plane.

    Exclude clipped tails from the fit. Reject object edges, incomplete
    support and bowed or discontinuous predictions. Do not guess direction.
    """
    z = np.asarray(depth, dtype=np.float32)
    if z.ndim != 2 or not z.size or not np.isfinite(z).all() or z.min() < 0 or z.max() > 1:
        raise ValueError('Invalid relative disparity')
    h, w = z.shape
    if min(h, w) < 16 or z.min() > .001 or z.max() < .999:
        return z, False
    if max(float(abs(np.diff(z, axis=k)).max()) for k in (0, 1)) > .075:
        return z, False
    # A bounded sample lattice avoids a full-resolution least-squares matrix.
    y, x = np.ogrid[0:h:max(1, h//80), 0:w:max(1, w//80)]
    sample = z[y, x]
    valid = (sample > .002) & (sample < .998)
    if valid.mean() < .70:
        return z, False
    u, v = np.broadcast_arrays(x / (w - 1), y / (h - 1))
    design = np.column_stack((u[valid], v[valid], np.ones(valid.sum())))
    coeff, _, rank, _ = np.linalg.lstsq(design, sample[valid], rcond=None)
    if rank != 3:
        return z, False
    a, b, c = map(float, coeff)
    far = min(a, 0) + min(b, 0) + c
    span = abs(a) + abs(b)
    if not (1.01 < span < 1.8 and far < 0 < 1 < far + span):
        return z, False
    yy, xx = np.ogrid[:h, :w]
    fitted = (xx * (a / (w-1)) + yy * (b / (h-1)) + c).astype('f')
    error = abs(np.clip(fitted, 0, 1) - z)
    if error.mean() > .025 or np.percentile(error, 99) > .065 or error.max() > .11:
        return z, False
    # Restore the entire observed support. The sign stays that of the fit.
    return np.clip((fitted - far) / span, 0, 1), True


def ambiguous_texture(image, depth):
    """Advice only. A bowl in a nearly stationary texture has no reliable slope sign."""
    import cv2
    from .color import as_float
    if min(depth.shape) < 32 or min(image.shape[:2]) < 48:
        return False
    z = cv2.resize(depth, (9, 9), interpolation=cv2.INTER_AREA)
    center = z[3:6, 3:6].mean()
    # Opposite margins on one axis are both nearer than the center.
    if max(min(axis[:2].mean(), axis[-2:].mean()) for axis in (z, z.T)) < center+.20:
        return False
    gray = cv2.cvtColor(as_float(image), cv2.COLOR_RGB2GRAY)
    size = (7, 7)
    mean = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    square = cv2.resize(gray**2, size, interpolation=cv2.INTER_AREA)
    sd = np.sqrt(np.maximum(0, square-mean**2))
    contrast = sd.mean()
    return bool(contrast > .035 and np.ptp(mean) < .65*contrast and np.ptp(sd) < .35*contrast)


def ramp(shape, endpoints, *, full=False):
    """User-specified receding plane, far → near in displayed pixel coordinates."""
    h, w = shape
    points = np.asarray(endpoints, dtype='d')
    if (points.shape != (4,) or not np.isfinite(points).all() or
            points.min() < 0 or points.max() > 1 or min(h, w) < 2):
        raise ValueError('Invalid Lens Blur plane')
    x0, y0, x1, y1 = points * (w-1, h-1, w-1, h-1)
    dx, dy = x1-x0, y1-y0
    dist2 = dx*dx + dy*dy
    if dist2 < (.02 * min(h, w))**2:
        raise ValueError('Drag from far to near')
    y, x = np.ogrid[:h, :w]
    if full:
        # The gesture encodes a direction in display pixels. Normalize
        # the projections of the two extreme corners, independent of origin
        # and drag length. Do not clip plateaus into an oblique surface.
        sx, sy = dx*(w-1), dy*(h-1)
        offset = min(sx, 0.) + min(sy, 0.)
        projection = (x*dx+y*dy-offset)/(abs(sx)+abs(sy))
    else:
        projection = ((x-x0)*dx+(y-y0)*dy) / dist2
    return np.clip(projection, 0, 1).astype('f')
