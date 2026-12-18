"""Model-free Lens Blur timing: original code against the native core, same input.

    python benchmarks/lens_native_bench.py OUT.json [--sides 520 1560 2560] [--repeat 2]

The image is a deterministic synthetic scene (texture, highlights, a sharp
slab and a depth ramp), so every platform renders exactly the same pixels.
Results are for the machine that runs this (a hosted CI runner is a shared
VM, not a physical Mac or PC) and are recorded with its CPU description.
"""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import platform
from time import perf_counter

import cv2
import numpy as np

from tone_relay import lens_native
from tone_relay.lens_blur import LensBlur, render_lens


def scene(side):
    h, w = round(side * 2 / 3), side
    rng = np.random.default_rng(1)
    base = cv2.resize(rng.random((max(2, h // 8), max(2, w // 8), 3)).astype(np.float32), (w, h),
                      interpolation=cv2.INTER_CUBIC)
    image = (np.clip(base, 0, 1) * 52000).astype(np.uint16)
    for y, x in rng.integers(0, (h, w), (max(4, side // 40), 2)):
        image[y:y + 3, x:x + 3] = 65535
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    depth = np.clip(.1 + .8 * yy / h, 0, 1).astype(np.float32)
    depth[h // 4:3 * h // 4, w // 3:2 * w // 3] = .55
    return image, depth


def cpu_name():
    try:
        if platform.system() == 'Darwin':
            import subprocess
            return subprocess.run(['sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True).stdout.strip()
        if platform.system() == 'Linux':
            for line in open('/proc/cpuinfo'):
                if line.startswith('model name'):
                    return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


def timed(fn, repeat):
    fn()
    ts = []
    for _ in range(repeat):
        t = perf_counter()
        out = fn()
        ts.append(perf_counter() - t)
    return out, ts


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out', type=Path)
    p.add_argument('--sides', type=int, nargs='*', default=[520, 1560, 2560])
    p.add_argument('--repeat', type=int, default=2)
    a = p.parse_args()
    cv2.setNumThreads(max(1, os.cpu_count() or 1))
    base = LensBlur(enabled=True, amount=.65, mode='manual', low=.5, high=.6)
    rows = []
    for side in a.sides:
        image, depth = scene(side)
        live = side <= 600
        sweep = [float(v) for v in np.linspace(.3, .9, 5)] if side <= 1600 else [.65]
        for amount in sweep:
            s = replace(base, amount=amount)
            lens_native._reset(False)
            ref, t0 = timed(lambda: render_lens(image, depth, s, live=live), a.repeat)
            lens_native._reset(True)
            out, t1 = timed(lambda: render_lens(image, depth, s, live=live), a.repeat)
            d = np.abs(out.astype(np.int32) - ref.astype(np.int32))
            rows.append(dict(side=side, live=live, amount=amount, original_s=min(t0), native_s=min(t1),
                             max_code=int(d.max()), mean_code=float(d.mean())))
            print(json.dumps(rows[-1]), flush=True)
    summary = {}
    for side in a.sides:
        r = [x for x in rows if x['side'] == side]
        summary[side] = dict(original_p50=float(np.median([x['original_s'] for x in r])),
                             native_p50=float(np.median([x['native_s'] for x in r])),
                             max_code=max(x['max_code'] for x in r))
    report = dict(host=dict(system=platform.system(), machine=platform.machine(), cpu=cpu_name(),
                            cpus=os.cpu_count(), python=platform.python_version(), opencv=cv2.__version__,
                            ci=os.environ.get('GITHUB_ACTIONS') == 'true', runner=os.environ.get('RUNNER_NAME')),
                  native=lens_native.status(), summary=summary, rows=rows)
    a.out.write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps(summary))
    if not report['native']['active'] or any(x['max_code'] > 2 for x in rows):
        raise SystemExit('native core inactive or outside the RGB16 gate')


if __name__ == '__main__':
    main()
