"""Do the faces and eyes that a Fujifilm camera writes into its files lie where the eyes are? (Not used by the program.)

    python benchmarks/eyes31/camera_faces.py <folder of RAF or JPEG files with people> [<folder for pictures>]

The numbers are in the maker's note: 0x4100 faces found, 0x4103 their boxes, 0x4200 to 0x4203 the parts found (1 face,
2 left eye, 3 right eye, 7 body, 8 head) with their boxes, in pixels. None of the files that could be reached for 3.1 had
any (126 RAF of raw.pixls.us), so `eyes_camera` leaves them out. This prints, for each file that has them, how far the
camera's eyes lie from those `eyes.find` sees, in widths of an eye, for both readings of the numbers: in pixels of the
JPEG inside the file and of the full-size picture. Only numbers are printed; no file is sent anywhere.
"""
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import eyes, eyes_camera                        # noqa: E402
from tone_relay.lens_makers import _File                        # noqa: E402


def numbers(path):
    with open(path, 'rb') as opened:
        file = _File(opened)
        magic = file.bytes(0, 16)
        maker, note = eyes_camera._note(file, magic) or ('', None)
        if maker != 'fujifilm':
            return None
        exif = eyes_camera._exif(file, magic)[1]
        full = tuple((exif.numbers(tag) or (0,))[0] for tag in (0xA002, 0xA003))
        return full, {tag: note.numbers(tag) for tag in (0x4100, 0x4103, 0x4200, 0x4201, 0x4203)}


def main():
    pictures = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    for path in sorted(Path(sys.argv[1]).iterdir()):
        if path.suffix.lower() not in ('.raf', '.jpg', '.jpeg'):
            continue
        try:
            jpeg, read = eyes_camera.jpeg(path), numbers(path)
        except eyes_camera._UNREADABLE:
            continue
        if jpeg is None or read is None or not (any(read[1][0x4100]) or any(read[1][0x4200])):
            continue
        full, tags = read
        found = eyes.find(path)
        boxes = np.array(tags[0x4203] or tags[0x4103], float)
        boxes = boxes[:len(boxes) // 4 * 4].reshape(-1, 4)
        kinds = tags[0x4201] or (1,) * len(boxes)
        print(f'{path.name}: JPEG {jpeg.width}x{jpeg.height}, picture {full[0]}x{full[1]}, turned {jpeg.orientation}, '
              f'faces {tags[0x4100]}, parts {tags[0x4200]} {kinds}, boxes {boxes.astype(int).tolist()}')
        for name, size in (('in pixels of the JPEG', (jpeg.width, jpeg.height)), ('of the full-size picture', full)):
            if not all(size) or found is None or not found.faces:
                continue
            places = [eyes_camera.turned((box[0] + box[2]) / 2 / size[0], (box[1] + box[3]) / 2 / size[1], jpeg.orientation)
                      for kind, box in zip(kinds, boxes) if kind in (2, 3)]
            seen = [eye for face in found.faces for eye in face.eyes]
            w, h = found.size
            away = [min(np.hypot((x - eye.x) * w, (y - eye.y) * h) / (2 * eye.radius * min(w, h)) for eye in seen)
                    for x, y in places] if seen else []
            print(f'    eyes {name}: ' + (', '.join(f'{value:.2f}' for value in away) or 'none') + ' widths of an eye away')
            if pictures is not None:
                pictures.mkdir(parents=True, exist_ok=True)
                small = eyes.crop(path, (.5, .5), round(w * 1200 / max(w, h)), round(h * 1200 / max(w, h)), 1200 / max(w, h))
                for box in boxes:
                    corners = [eyes_camera.turned(x / size[0], y / size[1], jpeg.orientation) for x, y in (box[:2], box[2:])]
                    cv2.rectangle(small, *((round(x * small.shape[1]), round(y * small.shape[0])) for x, y in corners), (0, 255, 0), 2)
                cv2.imwrite(str(pictures / f'{path.stem} {name}.jpg'), small[..., ::-1])


if __name__ == '__main__':
    main()
