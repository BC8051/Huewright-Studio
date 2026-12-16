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


def ramp(shape, endpoints):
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
    return np.clip(((x-x0)*dx + (y-y0)*dy) / dist2, 0, 1).astype('f')
