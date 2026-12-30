"""Twice the size from a RAW as the program develops it, where no larger truth exists: what a user would get.

    python real.py <folder with ONNX files> <picture.jpg> <title> <model=heading>[,...] <RAW:left:top=words>...

The places are in pixels of the developed photo, 256 on a side go in; the middle of the result is shown pixel for pixel."""
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]
from quality import enlarger  # noqa: E402
from sheets import CELL, GAP, HEAD, SIDE, font  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402


def main(folder, target, title, columns, *rows):
    columns, rows = [item.split('=', 1) for item in columns.split(',')], [item.rsplit('=', 1) for item in rows]
    page = Image.new('RGB', (len(columns) * (CELL + GAP) + GAP, HEAD + len(rows) * (CELL + SIDE)), 'white')
    draw = ImageDraw.Draw(page)
    draw.text((GAP + 4, 8), title, '#191919', font(25, 'Bold'))
    photos, parts = {}, []
    for place, _ in rows:
        path, left, top = place.rsplit(':', 2)
        if path not in photos:
            photos[path] = load_photo(Path(path)).image
        parts.append(np.ascontiguousarray(photos[path][int(top):int(top) + 256, int(left):int(left) + 256].astype(np.float32) / 65535))
    for at, (name, heading) in enumerate(columns):
        x, enlarge = GAP + at * (CELL + GAP), enlarger(name, folder, 2)
        for line, words in enumerate(heading.split('/')):
            draw.text((x + 4, 50 + 23 * line), words, '#191919' if line == 0 else '#666666', font(18 if line == 0 else 15, 'Bold' if line == 0 else 'Regular'))
        for down, part in enumerate(parts):
            made = np.rint(np.clip(enlarge(part), 0, 1) * 255).astype(np.uint8)
            begin = (made.shape[0] - CELL) // 2
            page.paste(Image.fromarray(made[begin:begin + CELL, begin:begin + CELL]), (x, HEAD + down * (CELL + SIDE)))
    for down, (_, words) in enumerate(rows):
        draw.text((GAP + 4, HEAD + down * (CELL + SIDE) + CELL + 3), words, '#444444', font(17))
    page.save(target, quality=88)
    print(target, page.size, Path(target).stat().st_size // 1024, 'KB')


if __name__ == '__main__':
    main(*sys.argv[1:])
