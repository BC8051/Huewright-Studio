"""Builds the fixed part of the benchmark ONCE: photos/ (16-bit PNG, long edge 768), looks/ (65^3 cubes), set.json.

The film looks come from the program at commit e8dd25a (/home/claude/qa-match-eval); everything after that is read
from these files, so a branch under test cannot change the references or the ideal results.

    PYTHONPATH=/home/claude/qa-match-eval python build.py
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import common as C

HERE = Path(__file__).resolve().parent
SIDE = 768
PHOTOS = [  # name, file, group, mask
    *[(n, f'/home/claude/shots/in/{n}.jpg', 'kodak', None) for n in
      ('barn', 'chalet', 'forest-stream', 'harbor', 'lighthouse', 'parrots')],
    ('baseball', '/home/claude/fixtures/000000000872.jpg', 'fixture', None),
    ('cat', '/home/claude/fixtures/cat.hif', 'fixture', None),
    ('garden', '/home/claude/mb/set/adeS_07.png', 'public', None),
    ('flowers', '/home/claude/mb/set/adeN_03.png', 'public', None),
    ('library', '/home/claude/mb/set/adeN_01.png', 'public', None),
    *[(f'portrait{i}', f'/home/claude/mb/set/p3m_{k:02d}.png', 'portrait', f'/home/claude/mb/set/p3m_{k:02d}.gt.png')
      for i, k in enumerate((2, 12, 17, 15, 19), 1)],
]
# case (c): the reference shows a different scene with the same look
OTHER = {'barn': 'harbor', 'chalet': 'parrots', 'forest-stream': 'lighthouse', 'harbor': 'garden',
         'lighthouse': 'portrait1', 'parrots': 'forest-stream', 'baseball': 'chalet', 'cat': 'barn',
         'garden': 'library', 'flowers': 'baseball', 'library': 'flowers',
         'portrait1': 'portrait3', 'portrait2': 'chalet', 'portrait3': 'portrait2', 'portrait4': 'harbor',
         'portrait5': 'portrait4'}
QUICK = ['barn', 'parrots', 'harbor', 'library', 'portrait1', 'portrait2']
FILMS = {'film_portra400': 'portra400', 'film_velvia50': 'velvia50', 'film_vision500t': 'vision500t',
         'film_trix400_bw': 'trix400'}


def luma(rgb):
    return (C.srgb_to_linear(rgb) @ np.array([.2126, .7152, .0722]))[..., None]


def warm_teal(rgb):
    y = C.linear_to_srgb(luma(rgb))
    return rgb + (1 - y) ** 2 * 4 * y * np.array([-.11, .02, .10]) + y ** 2 * (1 - y) * 4 * np.array([.12, .03, -.12]) \
        + (1 - y) ** 3 * y * np.array([-.06, .02, .08]) * 4


def matte(rgb):
    grey = C.linear_to_srgb(luma(rgb))
    v = grey + (rgb - grey) * .80
    return .085 + .80 * v + .035 * v * v


def contrast(rgb):
    s = rgb * rgb * (3 - 2 * rgb)
    return rgb + (s - rgb) * .85


def desaturated(rgb):
    grey = C.linear_to_srgb(luma(rgb))
    return grey + (rgb - grey) * .40


def cast(rgb):
    lin = C.srgb_to_linear(rgb) * np.array([1.30, .96, .62])
    lin *= luma(rgb) / np.maximum(lin @ np.array([.2126, .7152, .0722]), 1e-6)[..., None]
    return C.linear_to_srgb(np.clip(lin, 0, 1))


def bw(rgb):
    return np.repeat(C.linear_to_srgb(luma(rgb)), 3, -1)


ANALYTIC = {'identity': lambda rgb: rgb, 'warm_teal': warm_teal, 'faded_matte': matte, 'high_contrast': contrast,
            'desaturated': desaturated, 'strong_cast': cast, 'black_white': bw}


def main():
    from tone_relay.film import BUILTINS, Film
    from tone_relay.imaging import load_photo
    (HERE / 'photos').mkdir(exist_ok=True)
    (HERE / 'looks').mkdir(exist_ok=True)
    axis = np.linspace(0, 1, 65)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1).reshape(-1, 3)
    looks = []
    for name, function in ANALYTIC.items():
        np.save(HERE / 'looks' / f'{name}.npy', np.clip(function(grid), 0, 1).reshape(65, 65, 65, 3).astype(np.float32))
        looks.append(name)
    for name, key in FILMS.items():
        table = Film.for_preset(BUILTINS[key]).transform(grid.astype(np.float32))
        np.save(HERE / 'looks' / f'{name}.npy', np.clip(table, 0, 1).reshape(65, 65, 65, 3).astype(np.float32))
        looks.append(name)
    photos = {}
    for name, path, group, mask in PHOTOS:
        if path.lower().endswith(('.raf', '.cr2', '.arw', '.hif')):
            image = C.to_u16(np.asarray(load_photo(path, SIDE).image, np.float32) /
                             (65535 if load_photo(path, SIDE).image.dtype == np.uint16 else 255))
        else:
            image = cv2.imread(path, cv2.IMREAD_COLOR)[..., ::-1]
            image = (image.astype(np.uint16) * 257)
        scale = SIDE / max(image.shape[:2])
        if scale < 1:
            image = cv2.resize(image, (round(image.shape[1] * scale), round(image.shape[0] * scale)),
                               interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(HERE / 'photos' / f'{name}.png'), np.ascontiguousarray(image[..., ::-1]))
        entry = dict(group=group, size=[image.shape[1], image.shape[0]], source=path, other=OTHER[name])
        if mask:
            alpha = cv2.imread(mask, cv2.IMREAD_GRAYSCALE)
            alpha = cv2.resize(alpha, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(HERE / 'photos' / f'{name}.alpha.png'), alpha)
            skin = C.skin_mask(image / 65535., alpha / 255.)
            entry['skin_share'] = round(float(skin.mean()), 4)
        photos[name] = entry
        print(name, entry)
    (HERE / 'set.json').write_text(json.dumps(dict(photos=photos, looks=looks, quick=QUICK, side=SIDE), indent=1))


if __name__ == '__main__':
    main()
