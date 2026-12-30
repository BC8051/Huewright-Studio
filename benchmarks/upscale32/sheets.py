"""The pictures side by side for docs/studio/UPSCALE-3.2.md, from the results of `quality.py`.

    python sheets.py <folder with pictures> <folder with results> <picture.jpg> <2 or 4> <title> <column>[,<column>...] <row>[,<row>...]

A column is `name=heading` (`truth` for the photo itself), a row `number:left:top:side=words`, in pixels of the photo."""
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = '/usr/share/fonts/opentype/noto/NotoSansCJK-{}.ttc'
CELL, GAP, HEAD, SIDE = 264, 6, 104, 34


def font(size, weight='Regular'):
    return ImageFont.truetype(FONT.format(weight), size, index=3)       # (3: the Traditional Chinese one)


def main(pictures, results, target, scale, title, columns, rows):
    columns, rows = [item.split('=', 1) for item in columns.split(',')], [item.split('=', 1) for item in rows.split(',')]
    page = Image.new('RGB', (len(columns) * (CELL + GAP) + GAP, HEAD + len(rows) * (CELL + SIDE)), 'white')
    draw = ImageDraw.Draw(page)
    draw.text((GAP + 4, 8), title, '#191919', font(25, 'Bold'))
    for at, (name, heading) in enumerate(columns):
        x = GAP + at * (CELL + GAP)
        for line, words in enumerate(heading.split('/')):
            draw.text((x + 4, 50 + 23 * line), words, '#191919' if line == 0 else '#666666', font(18 if line == 0 else 15, 'Bold' if line == 0 else 'Regular'))
        for down, (place, _) in enumerate(rows):
            number, left, top, side = map(int, place.split(':'))
            path = Path(pictures) / f'{number}.png' if name == 'truth' else Path(results) / f'x{scale}' / name / f'{number}.png'
            crop = cv2.imread(str(path))[top:top + side, left:left + side, ::-1]
            shown = cv2.resize(np.ascontiguousarray(crop), (CELL, CELL), interpolation=cv2.INTER_NEAREST if CELL % side == 0 else cv2.INTER_CUBIC)
            page.paste(Image.fromarray(shown), (x, HEAD + down * (CELL + SIDE)))
    for down, (_, words) in enumerate(rows):
        draw.text((GAP + 4, HEAD + down * (CELL + SIDE) + CELL + 3), words, '#444444', font(17))
    page.save(target, quality=88)
    print(target, page.size, Path(target).stat().st_size // 1024, 'KB')


if __name__ == '__main__':
    main(*sys.argv[1:])
