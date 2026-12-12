"""Own native image buffers before crossing decoder and GUI lifetimes."""
import numpy as np


def owned_rgb16(values, *, force=False):
    """Return native, aligned, C-contiguous RGB16 with a NumPy-owned buffer.

    Use force=True before returning data from an external decoder whose
    lifetime is shorter than that of the returned image.
    """
    values = np.asarray(values)
    if (values.ndim != 3 or values.shape[2] != 3
            or min(values.shape[:2]) < 1 or values.dtype.kind != 'u'
            or values.dtype.itemsize != 2):
        raise ValueError('Expected a non-empty RGB16 image.')
    if (force or not values.flags.owndata or not values.flags.c_contiguous
            or not values.flags.aligned or values.dtype != np.dtype(np.uint16)):
        return np.array(values, dtype=np.uint16, order='C', copy=True)
    return values
