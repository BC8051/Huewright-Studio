"""Measure the unmodified Studio kernel with a continuous slope and a point."""
import hashlib
import json
import platform
from pathlib import Path

import numpy as np


def slope(h=144, w=512):
    y, x = np.mgrid[:h, :w].astype('f')
    z = (.85*x/(w-1) + .15*y/(h-1)).astype('f')
    chart = .5 + .23*np.sin(1.14*x) + .24*np.cos(.68*y + .23*x)
    return np.repeat(chart[..., None], 3, axis=2), z


def digest(a):
    return hashlib.sha256(a.tobytes()).hexdigest()


def main():
    import cv2
    from tone_relay.lens_blur import LensBlur, render_lens, signed_coc
    from tone_relay.color import srgb_to_linear
    cv2.setNumThreads(1)
    image, z = slope()
    s = LensBlur(enabled=True, mode='manual', low=.73, high=.73, amount=1., boost=0.)
    assert render_lens(image, None, LensBlur(enabled=True, amount=0)) is image
    coc = signed_coc(z, (s.low, s.high))*image.shape[1]*.023
    a = render_lens(image, z, s)
    b = render_lens(image, z, s, live=True)
    delta = np.abs(a-b)
    record = dict(input=digest(image), depth=digest(z), settled=digest(a), live=digest(b),
                  max_coc_step_px=float(abs(np.diff(coc, axis=1)).max()),
                  preview_mae=float(delta.mean()), preview_max=float(delta.max()),
                  preview_p99=float(np.percentile(delta, 99)), cv=cv2.__version__,
                  numpy=np.__version__, python=platform.python_version(),
                  os=platform.system(), machine=platform.machine(), spots=[])
    for target in (2.4, 4.8, 6.7, 8.2):
        z.fill(s.low - target/(.023*z.shape[1]))
        image.fill(0)
        image[72, 256] = 1.
        for live in (False, True):
            psf = srgb_to_linear(render_lens(image, z, s, live=live))[..., 0]
            y, x = np.mgrid[:144, :512]
            # For a uniform disc E[r^2] = R^2/2. No pixel-footprint correction.
            diam = 2*np.sqrt(2*np.sum(psf*((y-72)**2+(x-256)**2))/psf.sum())
            record['spots'].append(dict(requested_px=2*target, measured_px=float(diam),
                                        live=live, energy=float(psf.sum())))
    print('LB0_JSON '+json.dumps(record, sort_keys=True, allow_nan=False), flush=True)


if __name__ == '__main__':
    main()
