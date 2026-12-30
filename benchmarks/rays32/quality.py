"""How far the preview of 創意光束 is from the file, and what the file's quality costs (3.2, 2-2).

    python benchmarks/rays32/quality.py <tree> <out.json> <photo> [--side 1560] [--modes forest smoke window backlight]

The light field of a photo is solved on a reduced frame: 1024 px and 14 samples for the preview, 1600 px and 18 for the file. For
every mode: the seconds of each (wall clock, and of the processor over all threads: on a busy machine only the second counts), and
greatest and mean difference in 1/255 between the finished pictures: of the preview's quality and of the file's quality on the
preview's frame, each against the file (rendered at full size, reduced to the preview's size), and against each other. 'none': the
same without rays, which is what reducing alone makes. With a photo of at most 1560 px the two frames are one and it is 0.
"""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from time import perf_counter, process_time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('tree')
    parser.add_argument('out')
    parser.add_argument('photo')
    parser.add_argument('--side', type=int, default=1560)
    parser.add_argument('--look', default='dramatic')
    parser.add_argument('--modes', nargs='+', default=['forest', 'smoke', 'window', 'backlight'])
    options = parser.parse_args()
    sys.path.insert(0, str(Path(options.tree).resolve()))
    import tone_relay
    assert Path(tone_relay.__file__).resolve().is_relative_to(Path(options.tree).resolve()), tone_relay.__file__
    import numpy as np
    from tone_relay import creative_rays
    from tone_relay.color import Color, build_cube
    from tone_relay.imaging import Optics, load_photo, render_color, resize_photo
    small, full = load_photo(options.photo, options.side).image, load_photo(options.photo).image
    cube = build_cube(None, .65, .85, .4, Color())

    def picture(frame, optics, inputs, quality):
        creative_rays.clear_cache()
        began, worked = perf_counter(), process_time()
        done = render_color(frame, cube, optics, ai_mattes={}, depth=None, rays_inputs=inputs, rays_quality=quality)
        return done, (round(perf_counter() - began, 2), round(process_time() - worked, 2))

    def apart(first, second):
        gap = np.abs(first.astype(np.float32) - second.astype(np.float32)) / 257
        return round(float(gap.max()), 1), round(float(gap.mean()), 3)
    inputs = creative_rays.analysis_inputs(small)
    large = creative_rays.analysis_inputs(full)
    result = {'frame': small.shape[:2], 'full': full.shape[:2], 'depth': inputs[0] is not None, 'subject': inputs[1] is not None}
    plain = {name: picture(frame, Optics(), None, 'final')[0] for name, frame in (('small', small), ('full', full))}
    side = max(small.shape[:2])
    result['none'] = apart(plain['small'], resize_photo(plain['full'], side))
    print(result)
    for mode in options.modes:
        optics = replace(Optics(), rays=creative_rays.new_edit(mode, options.look))
        file, spent = picture(full, optics, large, 'final')
        file = resize_photo(file, side)
        row, shown = {'file s': spent}, {}
        for quality in ('preview', 'final'):
            shown[quality], spent = picture(small, optics, inputs, quality)
            row[quality] = {'s (wall, processor)': spent, 'from the file (max, mean)': apart(shown[quality], file)}
        row['the two qualities (max, mean)'] = apart(shown['preview'], shown['final'])
        result[mode] = row
        print(mode, json.dumps(row), flush=True)
    Path(options.out).write_text(json.dumps(result, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
