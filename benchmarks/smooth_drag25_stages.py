"""Where the colour pipeline spends its time, and what the native colour core changes (Studio 2.5 smooth drag).

usage: PYTHONPATH=. python benchmarks/smooth_drag25_stages.py PHOTO OUT.json

Every native result is compared with the NumPy result; `identical` must be true. Times are medians in
milliseconds on the machine that runs the script (threads = color_native.workers()).
"""
import json, os, platform, sys
from dataclasses import replace
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np

from tone_relay import color_native
from tone_relay.color import Color, apply_cube, build_cube, to_u16
from tone_relay.imaging import Optics, load_photo, render_color, resize_photo
from tone_relay.widgets import photo_image


def timed(call, repeats=7):
    call()
    times = []
    for _ in range(repeats):
        start = perf_counter()
        result = call()
        times.append(perf_counter() - start)
    return round(median(times) * 1000, 2), result


def switched(on, call, repeats=7):
    color_native.set_enabled(on)
    try:
        return timed(call, repeats)
    finally:
        color_native.set_enabled(True)


photo = load_photo(sys.argv[1])
full = photo.image
preview = resize_photo(full, 1560)
grade = replace(Color(), exposure=.6, contrast=18)
cube = build_cube(None, .65, .85, .4, grade)
report = dict(photo=Path(sys.argv[1]).name, native=list(full.shape[:2][::-1]), preview=list(preview.shape[:2][::-1]),
              machine=platform.machine(), system=platform.system(), cpus=os.cpu_count(),
              core=color_native.status(), stages={})
stages = report['stages']

for name, image in (('preview', preview), ('full', full)):
    repeats = 7 if name == 'preview' else 2
    slow, expected = switched(False, lambda: to_u16(apply_cube(image, cube)), repeats)
    fast, got = switched(True, lambda: color_native.lut(image, cube, 'u16'), repeats)
    stages[f'cube_{name}'] = dict(numpy_ms=slow, native_ms=fast, identical=bool(np.array_equal(expected, got)))
    slow, expected = switched(False, lambda: render_color(image, cube, use_gpu=False), repeats)
    fast, got = switched(True, lambda: render_color(image, cube, use_gpu=False), repeats)
    stages[f'render_color_{name}'] = dict(numpy_ms=slow, native_ms=fast, identical=bool(np.array_equal(expected, got)))

slow, expected = switched(False, lambda: photo_image(preview))
fast, got = switched(True, lambda: photo_image(preview))
same = expected.constBits().tobytes() == got.constBits().tobytes()
stages['screen_image_preview'] = dict(numpy_ms=slow, native_ms=fast, identical=bool(same))

for label, args in (('basic_33', (None, .65, .85, .4, grade)),
                    ('identity_33', (None, .65, .85, .4, Color()))):
    stages[f'build_cube_{label}'] = dict(ms=timed(lambda: build_cube(*args))[0])

# Stages that follow the cube (already OpenCV / NumPy float maths): cost of one settled preview frame each.
effects = dict(texture=dict(texture=.5), clarity=dict(clarity=.5), dehaze=dict(dehaze=.5), vignette=dict(vignette=.5),
               grain=dict(grain=.5), glow=dict(glow=.5), halation=dict(halation=.5), bloom=dict(bloom=.5))
for label, fields in effects.items():
    optics = replace(Optics(), **fields)
    stages[f'effect_{label}_preview'] = dict(ms=timed(lambda: render_color(preview, cube, optics, use_gpu=False), 3)[0])

Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(stages, ensure_ascii=False, indent=1))
