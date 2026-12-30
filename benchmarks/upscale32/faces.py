"""Does an enlarged face still have its shape? The 478 points of the program's own face mesh, on the photo and on what `quality.py` made of it.

    python faces.py <folder with pictures> <folder with the results of quality.py> <2 or 4> [picture numbers]

Printed for every model: how far the points of the eyes, the mouth and the whole face moved, in per cent of the distance between the eyes. The
mesh looks at both through the same window. A small number says that nothing moved; it does not say that the skin, the lashes or the look are the same."""
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import portrait_landmarks as mesh  # noqa: E402
from tone_relay.retouch import detect_faces  # noqa: E402

EYES, MOUTH = [point for ring in mesh.EYE_OPENINGS for point in ring], list(mesh.OUTER_LIP)


def main(pictures, results, scale, numbers='14,27,72,99,5,1'):
    read = lambda path: np.ascontiguousarray(cv2.imread(str(path))[..., ::-1].astype(np.uint16) * 257)
    windows = []
    for number in numbers.split(','):
        image = read(Path(pictures) / f'{number}.png')
        height, width = image.shape[:2]
        for face in detect_faces(image):
            if face[2] * width < 60:
                continue
            center, angle, side, _, _ = mesh._window(face, width, height)
            points, score = mesh._predict_mesh(image, mesh._landmarker(), center, angle, side)
            if score > 3:
                apart = np.linalg.norm(points[[33, 133]].mean(0) - points[[263, 362]].mean(0))
                windows.append((number, center, angle, side, points, apart))
    print(f'{len(windows)} faces, {min(w[-1] for w in windows):.0f} to {max(w[-1] for w in windows):.0f} pixels between the eyes')
    for folder in sorted((Path(results) / f'x{scale}').iterdir()):
        moved = []
        for number, center, angle, side, points, apart in windows:
            if not (folder / f'{number}.png').exists():
                break
            made, _ = mesh._predict_mesh(read(folder / f'{number}.png'), mesh._landmarker(), center, angle, side)
            away = np.linalg.norm(made - points, axis=1) / apart * 100
            moved.append((away[EYES].mean(), away[MOUTH].mean(), away.mean()))
        if len(moved) == len(windows):
            print(f'x{scale} {folder.name:90s} eyes {np.mean([m[0] for m in moved]):5.2f} %  mouth {np.mean([m[1] for m in moved]):5.2f} %  all {np.mean([m[2] for m in moved]):5.2f} %'
                  f'   the worst face {max(m[2] for m in moved):5.2f} %')


if __name__ == '__main__':
    main(*sys.argv[1:])
