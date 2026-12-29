"""What `eyes.find` finds in a folder of photos, as contact sheets to look at, and how long it takes.

    python benchmarks/eyes31/measure.py <folder of photos> <folder for the sheets>

Writes `photos-*.jpg` (each photo with its faces, the place it answers with, the camera's focus point) and `eyes-*.jpg`
(what lies around each place, so that right and wrong can be counted). Pictures of people do not belong in the repository:
the sheets stay where they are written. The counts of docs/studio/CULLING-3.1.md were made with them.
"""
from collections import Counter
from pathlib import Path
import sys
from time import perf_counter

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import eyes                                     # noqa: E402
from tone_relay.imaging import PHOTO_EXTS                       # noqa: E402

COLOURS = {'faces': (255, 0, 0), 'camera': (255, 255, 0), 'focus': (0, 160, 255), 'none': (200, 0, 255)}


def label(cell, text):
    for colour, width in (((0, 0, 0), 3), ((255, 255, 255), 1)):
        cv2.putText(cell, text, (3, 12), cv2.FONT_HERSHEY_PLAIN, .9, colour, width)
    return cell


def photo_cell(path, found, name, side=300):
    scale = side / max(found.size)
    size = max(1, round(found.size[0] * scale)), max(1, round(found.size[1] * scale))
    cell = np.full((side, side, 3), 40, np.uint8)
    cell[:size[1], :size[0]] = eyes.crop(path, (.5, .5), *size, scale)[:side, :side]
    place = lambda x, y: (round(x * size[0]), round(y * size[1]))   # noqa: E731
    for index, face in enumerate(found.faces):
        cv2.rectangle(cell, place(*face.box[:2]), place(*face.box[2:]), (0, 255, 0) if not index else (255, 200, 0), 1)
    if found.focus:
        cv2.drawMarker(cell, place(*found.focus), (0, 160, 255), cv2.MARKER_CROSS, 9, 1)
    cv2.circle(cell, place(*found.point), 5, COLOURS[found.source], 1)
    return label(cell, f'{name} {found.source}')


def eye_cell(path, found, name, side=170):
    radius = found.faces[0].eyes[0].radius if found.faces and found.faces[0].eyes else found.span / 3
    cell = eyes.crop(path, found.point, side, side, side / max(16., radius * min(found.size) * 6.4))
    cv2.drawMarker(cell, (side // 2, side // 2), (0, 255, 0), cv2.MARKER_CROSS, 8, 1)
    return label(cell, name + ('' if found.faces and found.faces[0].eyes else ' C'))


def write(cells, folder, name, across, each):
    for start in range(0, len(cells), each):
        part = cells[start:start + each]
        part += [np.zeros_like(part[0])] * (-len(part) % across)
        sheet = np.vstack([np.hstack(part[at:at + across]) for at in range(0, len(part), across)])
        cv2.imwrite(str(folder / f'{name}-{start // each}.jpg'), sheet[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 90])


def main():
    folder, out = map(Path, sys.argv[1:3])
    out.mkdir(parents=True, exist_ok=True)
    paths = sorted(path for path in folder.iterdir() if path.suffix.lower() in PHOTO_EXTS)
    times, counts, photos, around, names = [], Counter(), [], [], []
    for index, path in enumerate(paths):
        began = perf_counter()
        found = eyes.find(path)
        times.append((perf_counter() - began) * 1e3)
        if found is None:
            counts['no picture'] += 1
            continue
        counts[found.source if found.source != 'faces' or found.faces[0].eyes else 'faces, no eye'] += 1
        names.append(f'{index} {path.name} {found.source} {found.point[0]:.4f} {found.point[1]:.4f}')
        photos.append(photo_cell(path, found, str(index)))
        if found.source == 'faces':
            around.append(eye_cell(path, found, str(index)))
    write(photos, out, 'photos', 6, 30)
    if around:
        write(around, out, 'eyes', 10, 90)
    (out / 'names.txt').write_text('\n'.join(names), encoding='utf-8')
    print(f'{len(paths)} photos: {dict(counts)}')
    print(f'find: median {np.median(times):.0f} ms, nine of ten below {np.percentile(times, 90):.0f} ms, longest {max(times):.0f} ms')


if __name__ == '__main__':
    main()
