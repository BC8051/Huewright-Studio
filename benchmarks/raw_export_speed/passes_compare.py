"""Three-pass against one-pass X-Trans develop on a folder of RAF: numbers and 100 % crops (Studio 2.5, 2026-12-22).

For every photo the product's `load_photo` develops the full frame twice (TONERELAY_XTRANS_PASSES=3, then 1), with
default RAW options and no edits. The report has the time of each develop and how far the 16-bit sRGB results are
apart; the sheet shows, per photo, the places where the two differ most, each as a pair at 200 % (nearest neighbour,
so one photo pixel is 2 x 2 screen pixels): left three passes, right one pass.

    python benchmarks/raw_export_speed/passes_compare.py FOLDER OUT [--crops 2] [--side 240]

The photos stay where they are; only OUT is written. Do not commit OUT when the photos are private.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2           # noqa: E402
import numpy as np   # noqa: E402

from tone_relay import libraw_threads   # noqa: E402
from tone_relay.imaging import load_photo   # noqa: E402


def develop(path, passes):
    os.environ['TONERELAY_XTRANS_PASSES'] = str(passes)
    start = time.perf_counter()
    image = load_photo(path).image
    return image, time.perf_counter() - start


def lab(rgb16):
    return cv2.cvtColor((rgb16.astype(np.float32) * (1 / 65535)), cv2.COLOR_RGB2Lab)


def measure(three, one):
    difference = np.abs(three.astype(np.int32) - one.astype(np.int32)).max(axis=2)
    squared = float(np.mean((three.astype(np.float32) - one.astype(np.float32)) ** 2))
    delta = np.zeros(difference.shape, np.float32)
    for start in range(0, len(three), 512):     # plain Lab distance, in stripes to bound memory
        part = lab(three[start:start + 512]) - lab(one[start:start + 512])
        delta[start:start + 512] = np.sqrt((part ** 2).sum(axis=2))
    numbers = {
        'psnr_db': None if squared == 0 else round(10 * np.log10(65535. ** 2 / squared), 2),
        'max_code_16bit': int(difference.max()),
        'changed_by_more_than_1_of_255_percent': round(100 * float((difference > 257).mean()), 4),
        'changed_by_more_than_4_of_255_percent': round(100 * float((difference > 4 * 257).mean()), 4),
        'delta_e76_mean': round(float(delta.mean()), 4),
        'delta_e76_p99': round(float(np.quantile(delta[::4, ::4], .99)), 3),
        'delta_e76_above_2_percent': round(100 * float((delta > 2).mean()), 4),
    }
    return numbers, delta


def worst_places(delta, count, side):
    """Top-left corners of the `count` non-overlapping side x side squares with the largest mean difference."""
    height, width = delta.shape
    rows, columns = height // side, width // side
    blocks = delta[:rows * side, :columns * side].reshape(rows, side, columns, side).mean(axis=(1, 3))
    places = []
    for index in np.argsort(blocks, axis=None)[::-1]:
        row, column = divmod(int(index), columns)
        if all(abs(row - r) > 1 or abs(column - c) > 1 for r, c in places):
            places.append((row, column))
        if len(places) == count:
            break
    return [(row * side, column * side, float(blocks[row, column])) for row, column in places]


def eight(rgb16):
    return ((rgb16.astype(np.uint32) + 128) // 257).astype(np.uint8)


def label(image, text):
    (width, height), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, .55, 1)
    cv2.rectangle(image, (0, 0), (width + 12, height + 12), (0, 0, 0), -1)
    cv2.putText(image, text, (6, height + 5), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 1, cv2.LINE_AA)


def main():
    parser = ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('folder', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--crops', type=int, default=2)
    parser.add_argument('--side', type=int, default=240)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    photos = sorted(path for path in args.folder.iterdir() if path.suffix.lower() == '.raf')
    report = {'cpus': os.cpu_count(), 'deterministic_parallel_xtrans': libraw_threads.wavefront(), 'photos': []}
    rows = []
    for path in photos:
        three, seconds3 = develop(path, 3)
        one, seconds1 = develop(path, 1)
        numbers, delta = measure(three, one)
        entry = {'photo': path.stem, 'size': list(three.shape[:2]), 'seconds_3_pass': round(seconds3, 2),
                 'seconds_1_pass': round(seconds1, 2), **numbers, 'crops': []}
        tiles = []
        for top, left, mean in worst_places(delta, args.crops, args.side):
            entry['crops'].append({'top': top, 'left': left, 'delta_e76_mean': round(mean, 3)})
            for image, name in ((three, '3-pass'), (one, '1-pass')):
                crop = eight(image[top:top + args.side, left:left + args.side])
                crop = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
                crop = np.ascontiguousarray(crop[..., ::-1])
                label(crop, f'{path.stem}  {name}')
                tiles.append(crop)
        rows.append(np.hstack(tiles))
        report['photos'].append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)
        del three, one, delta
    os.environ.pop('TONERELAY_XTRANS_PASSES', None)
    if rows:
        per_sheet = 4
        for number, start in enumerate(range(0, len(rows), per_sheet), start=1):
            cv2.imwrite(str(args.out / f'passes-crops-{number}.png'), np.vstack(rows[start:start + per_sheet]))
    (args.out / 'passes.json').write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
