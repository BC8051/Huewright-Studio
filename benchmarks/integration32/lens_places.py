"""Does what lies on a photo still lie on the same thing after a change of the lens correction? Measured in the pictures themselves.

    python lens_places.py <RAW...>

Pieces of the picture developed one way are looked for in the picture developed the other way, round the place `lens_move` says. Printed:
how far the pieces moved at most and how far beside that place they were found (median, nine in ten), in pixels of a frame 1560 px long."""
from dataclasses import replace
import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2                                                  # noqa: E402
import numpy as np                                          # noqa: E402

from tone_relay import lens_move, lens_sources              # noqa: E402
from tone_relay.imaging import load_photo                   # noqa: E402
from tone_relay.raw_engine import LEGACY                    # noqa: E402

HALF, ROOM = 24, 14


def beside(before, after, bend):
    """[(moved, off)] for pieces with enough detail in both directions."""
    height, width = before.shape
    found = []
    for y in np.linspace(HALF + 2, height - HALF - 3, 17).astype(int):
        for x in np.linspace(HALF + 2, width - HALF - 3, 25).astype(int):
            piece = before[y - HALF:y + HALF + 1, x - HALF:x + HALF + 1]
            gx, gy = cv2.Sobel(piece, cv2.CV_32F, 1, 0), cv2.Sobel(piece, cv2.CV_32F, 0, 1)
            if min(np.linalg.eigvalsh([[(gx * gx).mean(), (gx * gy).mean()], [(gx * gy).mean(), (gy * gy).mean()]])) < 120:
                continue
            place = np.array(((x + .5) / width, (y + .5) / height))
            there = place if bend is None else np.array(bend.point(tuple(place)))
            nx, ny = there * (width, height) - .5
            left, top = int(round(nx)) - HALF - ROOM, int(round(ny)) - HALF - ROOM
            window = after[max(top, 0):top + 2 * (HALF + ROOM) + 1, max(left, 0):left + 2 * (HALF + ROOM) + 1]
            if top < 0 or left < 0 or window.shape != (2 * (HALF + ROOM) + 1,) * 2:
                continue
            match = cv2.matchTemplate(window, piece, cv2.TM_CCOEFF_NORMED)
            _, best, _, (mx, my) = cv2.minMaxLoc(match)
            if best < .93 or not (0 < mx < match.shape[1] - 1 and 0 < my < match.shape[0] - 1):
                continue
            fine = []
            for a, b, c in ((match[my, mx - 1], best, match[my, mx + 1]), (match[my - 1, mx], best, match[my + 1, mx])):
                fine.append((a - c) / (2 * (a - 2 * b + c)) if a - 2 * b + c else 0.)
            found.append((float(np.hypot(*((there - place) * (width, height)))), float(np.hypot(left + HALF + mx + fine[0] - nx, top + HALF + my + fine[1] - ny))))
    return found


def main(*paths):
    for path in map(Path, paths):
        _, key, title = lens_sources.for_choice(path)
        frames = {}

        def frame(raw):
            if raw not in frames:
                photo = load_photo(path, 1560, raw_options=raw)
                frames[raw] = (photo.image[..., 1] >> 8).astype(np.uint8), photo.size
            return frames[raw]
        off = replace(LEGACY, lens_correction='off')
        ways = {'all of the file': (off, replace(LEGACY, lens_correction='always')), 'distortion 45': (off, replace(off, distortion=45.)),
                'file, distortion -40': (LEGACY, replace(LEGACY, distortion=-40.))}
        if key:
            ways['Lensfun'] = off, replace(LEGACY, lens_profile=key)
            ways['file to Lensfun, distortion 30'] = LEGACY, replace(LEGACY, lens_profile=key, distortion=30.)
        for name, (was, now) in ways.items():
            (before, size), (after, _) = frame(was), frame(now)
            bend = lens_move.between(path, was, now, size)
            found = np.array(beside(before, after, bend) or [(0, 0)])
            print(f'{path.name:22} {name:32} {len(found):4} pieces, moved up to {found[:, 0].max():5.1f} px, beside {np.median(found[:, 1]):.2f} (nine in ten {np.quantile(found[:, 1], .9):.2f})'
                  + ('' if bend is not None else ' (nothing moves)'), flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:])
