"""How near the photo comes to the camera's JPEG, before and after its colours were taken from it (CIEDE2000).

    python measure.py <RAW file>... [--sheet <folder>]

The two pictures are laid over each other as `same_scene` laid them, reduced to a quarter so that sharpness and grain say nothing, and
compared where they overlap."""
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'benchmarks' / 'wide_gamut32')]
from lost import ciede2000, lab  # noqa: E402
from tone_relay import camera_look, colour_spaces, same_scene  # noqa: E402
from tone_relay.color import apply_cube, build_cube  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402

PREVIEW = 1560


def main(paths, sheet=None):
    print(f'{"file":22s} {"found":20s} {"dE before":>9s} {"after":>6s}   {"p95 before":>10s} {"after":>6s}   overlap  residual')
    for path in map(Path, paths):
        source = load_photo(path, PREVIEW).image
        try:
            camera = camera_look.picture(path, PREVIEW)
        except ValueError as error:
            print(f'{path.name:22s} {error}')
            continue
        route = same_scene.analyse(source, (camera,))
        entry = route.references[0]
        if route.status != 'same-scene-paired':
            print(f'{path.name:22s} {route.status:20s} {entry["note"]}  ecc {entry["ecc"]} texture {entry["texture"]} noise {entry["noise"]} residual {entry["paired_residual"]}')
            continue
        pairing = same_scene.register(source, camera)
        there = np.rint(np.clip(same_scene._warp(camera, pairing.warp, source.shape), 0, 1) * 65535).astype(np.uint16)
        inside = same_scene._warp_valid(camera, pairing.warp, source.shape)
        made = np.rint(np.clip(apply_cube(source, build_cube(same_scene.make_match(route), 1., 1., 0.)), 0, 1) * 65535).astype(np.uint16)
        small = lambda image: lab(colour_spaces.decode(cv2.resize(image, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA) / 65535.))
        within = cv2.resize(inside.astype(np.uint8), None, fx=.25, fy=.25, interpolation=cv2.INTER_NEAREST) > 0
        wanted = small(there)
        before, after = (ciede2000(small(image), wanted)[within] for image in (source, made))
        print(f'{path.name:22s} {route.status:20s} {before.mean():9.2f} {after.mean():6.2f}   {np.quantile(before, .95):10.2f} {np.quantile(after, .95):6.2f}   {entry["coverage"]:7.2f}  {entry["paired_residual"]}', flush=True)
        if sheet:
            strip = np.hstack([(image >> 8).astype(np.uint8) for image in (source, made, there)])
            cv2.imwrite(str(Path(sheet) / f'{path.stem}.jpg'), cv2.resize(strip, None, fx=.42, fy=.42, interpolation=cv2.INTER_AREA)[..., ::-1])


if __name__ == '__main__':
    given = sys.argv[1:]
    folder = given[given.index('--sheet') + 1] if '--sheet' in given else None
    main([item for item in given if item not in ('--sheet', folder)], folder)
