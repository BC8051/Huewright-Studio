"""3.3: 紋理, 清晰度 and 色彩分級 of a mask against the global sliders, and their time.

    python benchmarks/portrait_cosplay/mask_items.py look PHOTOS...      # a mask over everything against the global slider
    python benchmarks/portrait_cosplay/mask_items.py time PHOTO [MP]     # one mask with each item

`time` with PYTHONPATH=<another tree> and `--plain` gives that tree's time of a mask without the new items."""
from dataclasses import replace
from pathlib import Path
import resource
import sys
from time import perf_counter, process_time

import cv2
import numpy as np

sys.path.insert(1, str(Path(__file__).resolve().parents[2]))        # (after PYTHONPATH's)
from tone_relay.color import Color, GradeWheel, build_cube              # noqa: E402
from tone_relay.imaging import LightMask, Optics, load_photo, render_color, resize_photo     # noqa: E402

WHOLE = LightMask('brush', (0., 0.), (1., 1.), exposure=0., inverted=True)
WHEELS = (GradeWheel(220., .5, -.2), GradeWheel(30., .3, .1), GradeWheel(50., .5, .2), GradeWheel(310., .15, 0.))


def eight(image):
    return np.rint(image / 257.).astype(np.int16)


def look(paths):
    """Differences in levels of 255: the largest channel of each pixel."""
    cases = [(f'{name} {value:+.1f}', {name: value}) for name in ('texture', 'clarity') for value in (-1., .5, 1.)]
    cases += [('wheels', dict(wheels=WHEELS)), ('wheels full', dict(wheels=(GradeWheel(200., 1., 0.),) * 4))]
    rows = {name: [] for name, _ in cases}
    for path in paths:
        image = resize_photo(load_photo(path).image, 1560)
        for name, values in cases:
            if 'wheels' in values:
                whole = render_color(image, build_cube(fine=Color(**values)), Optics(), use_gpu=False)
                fine = render_color(image, build_cube(fine=Color(**values), size=129), Optics(), use_gpu=False)
            else:
                whole = fine = render_color(image, build_cube(), Optics(**values), use_gpu=False)
            mine = render_color(image, build_cube(), Optics(masks=(replace(WHOLE, **values),)), use_gpu=False)
            moved, apart, exact = (np.abs(eight(a) - eight(b)).max(-1) for a, b in ((whole, image), (mine, whole), (mine, fine)))
            rows[name].append((moved.mean(), apart.mean(), (apart > 1).mean(), (apart > 4).mean(), apart.max(),
                               (exact > 1).mean(), exact.max()))
    print(f'{"":14}{"moves":>8}{"apart":>8}{">1":>9}{">4":>9}{"max":>6}   fine table: >1, max')
    for name, values in rows.items():
        a = np.array(values)
        print(f'{name:14}{a[:, 0].mean():8.2f}{a[:, 1].mean():8.3f}{a[:, 2].mean():9.3%}{a[:, 3].mean():9.4%}{a[:, 4].max():6.0f}'
              f'   {a[:, 5].mean():.3%} {a[:, 6].max():.0f}')


def seconds(image, optics, cube, workers=2):
    """The shortest of five, and its processor time (the clock's says little on a machine others use too)."""
    best = np.inf, np.inf
    for _ in range(5):
        start, spent = perf_counter(), process_time()
        render_color(image, cube, optics, use_gpu=False, workers=workers)
        best = min(best[0], perf_counter() - start), min(best[1], process_time() - spent)
    return f'{best[0]:.2f} s, {best[1]:.2f} s of processor'


def times(path, megapixels=24., plain=False):
    image = load_photo(path).image
    h, w = image.shape[:2]
    scale = (megapixels * 1e6 / (h * w)) ** .5
    image = cv2.resize(image, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    print('frame', image.shape)
    cube = build_cube(fine=Color(contrast=.1))
    half = LightMask('linear', (.35, .5), (.65, .5), exposure=0.)
    print(f'no mask            {seconds(image, Optics(), cube)} (the table alone)')
    print(f'exposure           {seconds(image, Optics(masks=(replace(half, exposure=.4),)), cube)}')
    print(f'saturation         {seconds(image, Optics(masks=(replace(half, saturation=.4),)), cube)}')
    if not plain:
        for name, mask in (('exposure+texture', dict(exposure=.4, texture=.5)), ('exposure+clarity', dict(exposure=.4, clarity=.5)),
                           ('exposure+wheels', dict(exposure=.4, wheels=WHEELS)), ('texture alone', dict(texture=.5)),
                           ('clarity alone', dict(clarity=.5)), ('wheels alone', dict(wheels=WHEELS)),
                           ('all four', dict(exposure=.4, texture=.5, clarity=.5, wheels=WHEELS))):
            print(f'{name:18} {seconds(image, Optics(masks=(replace(half, **mask),)), cube)}')
    print(f'peak {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB')


if __name__ == '__main__':
    options = [arg for arg in sys.argv[2:] if not arg.startswith('--')]
    if sys.argv[1] == 'look':
        look(options)
    else:
        times(options[0], *map(float, options[1:2]), plain='--plain' in sys.argv)
